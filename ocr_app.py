#!/usr/bin/env python3
"""OCR — GTK3 interface: choose a PDF and a local LLM, get a text file.

Runs with the system Python (/usr/bin/python3, which provides GTK3).  The
processing itself is done by ocr_pipeline.py, started as a child process
with the Python interpreter of the PaddleOCR environment.
"""

import collections
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk, Pango  # noqa: E402

import ocr_core  # noqa: E402
import ocr_ollama  # noqa: E402
import ocr_update  # noqa: E402
from ocr_version import APP_NAME, APP_VERSION, REPOSITORY  # noqa: E402

ROOT = Path(__file__).resolve().parent
ICON_DIR = ROOT / "assets" / "icons"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "ocr"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ocr"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
RUN_LOG = CACHE_DIR / "dernier-traitement.log"
DEFAULT_PADDLE_PYTHON = Path.home() / "paddleocr" / ".venv" / "bin" / "python"
PREFERRED_MODEL = "gemma3:4b"
NO_MODEL_ID = ""
NO_MODEL_LABEL = "Aucun — PaddleOCR seul, sans correction LLM"
KILL_DELAY_MS = 8000
CLOSE_WAIT_S = 3
WORK_ROOT = CACHE_DIR / "work"


# ---------------------------------------------------------------------------
# Settings and helpers
# ---------------------------------------------------------------------------


def load_settings():
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(settings):
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        temporary = SETTINGS_FILE.with_suffix(".tmp")
        temporary.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, SETTINGS_FILE)
    except OSError:
        pass  # settings are a convenience only


def paddle_python(settings):
    return Path(os.environ.get("OCR_PADDLE_PYTHON") or settings.get("paddle_python") or DEFAULT_PADDLE_PYTHON)


def pipeline_script():
    return Path(os.environ.get("OCR_PIPELINE") or ROOT / "ocr_pipeline.py")


def format_duration(seconds):
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60:02d}:{rest % 60:02d}"


def choose_model(models, saved):
    """Model to preselect: the last one used, else gemma3:4b, else the first."""
    if saved == NO_MODEL_ID or saved in models:
        return saved
    if PREFERRED_MODEL in models:
        return PREFERRED_MODEL
    return models[0] if models else NO_MODEL_ID


def markdown_to_buffer(buffer, text):
    """Very small Markdown renderer for CHANGELOG.md (headings, bullets, bold, code).

    The level-1 title is skipped: the frame around the view already names it.
    """
    buffer.set_text("")
    for name, props in (("h2", {"weight": Pango.Weight.BOLD, "scale": 1.15, "pixels-above-lines": 12,
                                "pixels-below-lines": 4}),
                        ("item", {"left-margin": 28, "indent": -16, "pixels-above-lines": 3}),
                        ("bold", {"weight": Pango.Weight.BOLD}),
                        ("code", {"family": "monospace"})):
        if buffer.get_tag_table().lookup(name) is None:
            buffer.create_tag(name, **props)
    for raw in text.splitlines():
        line, tags = raw, ()
        if raw.startswith("# "):
            continue
        if raw.startswith("## "):
            line, tags = raw[3:], ("h2",)
        elif raw.startswith("- "):
            line, tags = "•  " + raw[2:], ("item",)
        for index, part in enumerate(re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", line)):
            if not part:
                continue
            extra = ()
            if index % 2:
                extra, part = (("bold",), part[2:-2]) if part.startswith("**") else (("code",), part[1:-1])
            buffer.insert_with_tags_by_name(buffer.get_end_iter(), part, *(tags + extra))
        buffer.insert(buffer.get_end_iter(), "\n")


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------


class OcrWindow(Gtk.Window):
    def __init__(self, initial_pdf=None):
        super().__init__(title=f"{APP_NAME} {APP_VERSION}")
        self.set_default_size(780, 600)
        self._set_icons()
        self.settings = load_settings()
        self.process = None
        self.run_state = None
        self.timer_id = None
        self.kill_id = None
        self.update_busy = False
        self.models_loading = False
        self.models_error = None
        self.last_output = None
        self._pending_pdf = None

        notebook = Gtk.Notebook()
        notebook.append_page(self._build_conversion_page(), Gtk.Label(label="Conversion"))
        notebook.append_page(self._build_versions_page(), Gtk.Label(label="Versions"))
        self.add(notebook)
        self.connect("delete-event", self.on_delete)

        if initial_pdf:
            self.set_pdf(initial_pdf)
        self.refresh_models()
        self._update_buttons()

    # -- construction --------------------------------------------------
    def _set_icons(self):
        icons = []
        for size in (16, 24, 32, 48, 64, 128, 256):
            path = ICON_DIR / f"ocr-{size}.png"
            if path.is_file():
                try:
                    icons.append(GdkPixbuf.Pixbuf.new_from_file(str(path)))
                except GLib.Error:
                    pass
        if icons:
            self.set_icon_list(icons)

    def _build_conversion_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, border_width=14)

        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        page.pack_start(grid, False, False, 0)

        grid.attach(self._label("Fichier PDF"), 0, 0, 1, 1)
        self.file_button = Gtk.FileChooserButton(title="Choisir le PDF à convertir",
                                                 action=Gtk.FileChooserAction.OPEN)
        self.file_button.set_hexpand(True)
        pdf_filter = Gtk.FileFilter()
        pdf_filter.set_name("Documents PDF")
        pdf_filter.add_mime_type("application/pdf")
        pdf_filter.add_pattern("*.pdf")
        pdf_filter.add_pattern("*.PDF")
        self.file_button.add_filter(pdf_filter)
        folder = self.settings.get("last_folder")
        if folder and Path(folder).is_dir():
            self.file_button.set_current_folder(folder)
        self.file_button.connect("file-set", lambda *_: self._on_pdf_changed())
        grid.attach(self.file_button, 1, 0, 2, 1)

        grid.attach(self._label("Fichier texte"), 0, 1, 1, 1)
        self.output_label = Gtk.Label(label="—", xalign=0, selectable=True)
        self.output_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.output_label.get_style_context().add_class("dim-label")
        grid.attach(self.output_label, 1, 1, 2, 1)

        grid.attach(self._label("Modèle LLM"), 0, 2, 1, 1)
        self.model_combo = Gtk.ComboBoxText()
        self.model_combo.set_hexpand(True)
        self.model_combo.set_tooltip_text(
            "Modèle Ollama local qui corrige les erreurs OCR manifestes (10 au plus par page, "
            "jamais les nombres). « Aucun » garde le texte de PaddleOCR tel quel.")
        self.model_combo.connect("changed", lambda *_: self._update_buttons())
        grid.attach(self.model_combo, 1, 2, 1, 1)
        self.refresh_button = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        self.refresh_button.set_tooltip_text("Relire la liste des modèles installés dans Ollama")
        self.refresh_button.connect("clicked", lambda *_: self.refresh_models())
        grid.attach(self.refresh_button, 2, 2, 1, 1)

        actions = Gtk.Box(spacing=8)
        self.start_button = Gtk.Button(label="Lancer l'OCR")
        self.start_button.get_style_context().add_class("suggested-action")
        self.start_button.connect("clicked", lambda *_: self.start())
        self.cancel_button = Gtk.Button(label="Annuler")
        self.cancel_button.get_style_context().add_class("destructive-action")
        self.cancel_button.connect("clicked", lambda *_: self.cancel())
        self.open_button = Gtk.Button(label="Ouvrir le texte")
        self.open_button.connect("clicked", lambda *_: self._open(self.last_output))
        self.folder_button = Gtk.Button(label="Ouvrir le dossier")
        self.folder_button.connect("clicked", lambda *_: self._open(self.last_output.parent))
        actions.pack_start(self.start_button, False, False, 0)
        actions.pack_start(self.cancel_button, False, False, 0)
        actions.pack_end(self.folder_button, False, False, 0)
        actions.pack_end(self.open_button, False, False, 0)
        page.pack_start(actions, False, False, 0)

        stage_row = Gtk.Box(spacing=8)
        self.spinner = Gtk.Spinner()
        self.stage_label = Gtk.Label(label="Prêt.", xalign=0)
        self.stage_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.elapsed_label = Gtk.Label(label="", xalign=1)
        stage_row.pack_start(self.spinner, False, False, 0)
        stage_row.pack_start(self.stage_label, True, True, 0)
        stage_row.pack_end(self.elapsed_label, False, False, 0)
        page.pack_start(stage_row, False, False, 0)

        self.progress = Gtk.ProgressBar(show_text=True)
        self.progress.set_text("0 %")
        page.pack_start(self.progress, False, False, 0)

        frame = Gtk.Frame(label=" État ")
        self.log_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                     wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=6, right_margin=6)
        self.log_buffer = self.log_view.get_buffer()
        self.log_buffer.create_tag("time", foreground="#888888")
        self.log_buffer.create_tag("warning", foreground="#b35c00")
        self.log_buffer.create_tag("error", foreground="#c01c28", weight=Pango.Weight.BOLD)
        self.log_buffer.create_tag("success", foreground="#26a269", weight=Pango.Weight.BOLD)
        self.log_end = self.log_buffer.create_mark("end", self.log_buffer.get_end_iter(), False)
        scroller = Gtk.ScrolledWindow()
        scroller.add(self.log_view)
        frame.add(scroller)
        page.pack_start(frame, True, True, 0)
        return page

    def _build_versions_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, border_width=14)
        self.version_label = Gtk.Label(xalign=0, selectable=True)
        self.version_label.set_line_wrap(True)
        page.pack_start(self.version_label, False, False, 0)

        row = Gtk.Box(spacing=10)
        self.update_button = Gtk.Button(label="Mettre à jour depuis GitHub")
        self.update_button.get_style_context().add_class("suggested-action")
        self.update_button.set_tooltip_text(
            "Cherche une nouvelle version sur GitHub, affiche les changements et l'installe après confirmation.")
        self.update_button.connect("clicked", lambda *_: self.check_update())
        self.update_spinner = Gtk.Spinner()
        self.update_status = Gtk.Label(xalign=0)
        self.update_status.set_line_wrap(True)
        row.pack_start(self.update_button, False, False, 0)
        row.pack_start(self.update_spinner, False, False, 0)
        row.pack_start(self.update_status, True, True, 0)
        page.pack_start(row, False, False, 0)

        frame = Gtk.Frame(label=" Historique des versions ")
        self.changelog_view = Gtk.TextView(editable=False, cursor_visible=False,
                                           wrap_mode=Gtk.WrapMode.WORD, left_margin=10, right_margin=10,
                                           top_margin=6, bottom_margin=6)
        scroller = Gtk.ScrolledWindow()
        scroller.add(self.changelog_view)
        frame.add(scroller)
        page.pack_start(frame, True, True, 0)
        self.reload_versions()
        return page

    @staticmethod
    def _label(text):
        label = Gtk.Label(label=text, xalign=0)
        label.get_style_context().add_class("dim-label")
        return label

    # -- state ---------------------------------------------------------
    @property
    def running(self):
        return self.process is not None

    def selected_pdf(self):
        name = self.file_button.get_filename()
        return Path(name) if name else None

    def selected_model(self):
        model = self.model_combo.get_active_id()
        return None if model is None else model

    def set_pdf(self, path):
        path = Path(path).expanduser().resolve()
        self.file_button.set_filename(str(path))
        self._pending_pdf = path
        self._on_pdf_changed()

    def _on_pdf_changed(self):
        pdf = self._current_pdf()
        self._pending_pdf = pdf
        self.output_label.set_text(str(ocr_core.output_path_for(pdf)) if pdf else "—")
        self._update_buttons()

    def _current_pdf(self):
        # FileChooserButton.set_filename() is applied asynchronously; until
        # then the path given to set_pdf() is used.
        return self.selected_pdf() or self._pending_pdf

    def _update_buttons(self):
        idle = not self.running and not self.update_busy
        pdf = self._current_pdf()
        self.start_button.set_sensitive(idle and not self.models_loading and pdf is not None
                                        and self.selected_model() is not None)
        self.cancel_button.set_sensitive(self.running and not self.run_state.get("cancelling"))
        self.file_button.set_sensitive(not self.running)
        self.model_combo.set_sensitive(not self.running and not self.models_loading)
        self.refresh_button.set_sensitive(not self.running and not self.models_loading)
        has_output = self.last_output is not None and self.last_output.is_file()
        self.open_button.set_sensitive(has_output)
        self.folder_button.set_sensitive(has_output)
        self.update_button.set_sensitive(idle)

    # -- log -----------------------------------------------------------
    def log(self, message, level="info"):
        end = self.log_buffer.get_end_iter()
        self.log_buffer.insert_with_tags_by_name(end, time.strftime("%H:%M:%S "), "time")
        end = self.log_buffer.get_end_iter()
        if level in ("warning", "error", "success"):
            self.log_buffer.insert_with_tags_by_name(end, message + "\n", level)
        else:
            self.log_buffer.insert(end, message + "\n")
        self.log_buffer.move_mark(self.log_end, self.log_buffer.get_end_iter())
        self.log_view.scroll_mark_onscreen(self.log_end)

    # -- dialogs (replaced by the tests) -----------------------------------
    def ask(self, title, text, accept_label):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.NONE, text=title)
        dialog.format_secondary_text(text)
        dialog.add_button("Annuler", Gtk.ResponseType.CANCEL)
        dialog.add_button(accept_label, Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.ACCEPT

    def inform(self, title, text, error=False):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True,
                                   message_type=Gtk.MessageType.ERROR if error else Gtk.MessageType.INFO,
                                   buttons=Gtk.ButtonsType.CLOSE, text=title)
        dialog.format_secondary_text(text)
        dialog.run()
        dialog.destroy()

    # -- models --------------------------------------------------------
    def refresh_models(self):
        if self.running or self.models_loading:
            return
        self.models_loading = True
        self.model_combo.remove_all()
        self.model_combo.append(None, "Lecture des modèles Ollama…")
        self.model_combo.set_active(0)
        self._update_buttons()

        def worker():
            try:
                models, error = ocr_ollama.list_models(), None
            except Exception as exc:  # noqa: BLE001 - the window must always get an answer
                models, error = [], str(exc) or type(exc).__name__
            GLib.idle_add(self._models_loaded, models, error)

        threading.Thread(target=worker, daemon=True).start()

    def _models_loaded(self, models, error):
        self.models_loading = False
        self.models_error = error
        self.model_combo.remove_all()
        for model in models:
            self.model_combo.append(model, model)
        self.model_combo.append(NO_MODEL_ID, NO_MODEL_LABEL)
        self.model_combo.set_active_id(choose_model(models, self.settings.get("last_model")))
        if error:
            self.log(f"{error}. Seule l'option sans LLM est disponible ; "
                     "démarre Ollama puis actualise la liste (↻).", "warning")
        self._update_buttons()
        return False

    # -- run -----------------------------------------------------------
    def start(self):
        if self.running or self.update_busy:
            return
        pdf = self._current_pdf()
        model = self.selected_model()
        if pdf is None or model is None:
            return
        if not pdf.is_file():
            self.inform("PDF introuvable", str(pdf), error=True)
            return
        output = ocr_core.output_path_for(pdf)
        if output == pdf:
            self.inform("Nom de fichier inutilisable",
                        "Le fichier choisi a déjà l'extension .txt : le résultat le remplacerait.", error=True)
            return
        python = paddle_python(self.settings)
        if not os.access(python, os.X_OK):
            self.inform("PaddleOCR introuvable",
                        f"Python de l'environnement PaddleOCR absent : {python}\n"
                        "Voir le README (section Installation).", error=True)
            return
        if output.exists() and not output.is_file():
            self.inform("Fichier texte impossible à écrire",
                        f"{output} existe déjà et n'est pas un fichier (dossier ?).", error=True)
            return
        overwrite = False
        if output.exists():
            if not self.ask("Le fichier texte existe déjà",
                            f"{output}\n\nLe remplacer par le résultat de cette conversion ?", "Remplacer"):
                return
            overwrite = True

        if model or not self.models_error:
            # « Aucun » imposed by an unreachable Ollama is not a choice to remember.
            self.settings["last_model"] = model
        self.settings["last_folder"] = str(pdf.parent)
        save_settings(self.settings)

        command = [str(python), str(pipeline_script()), str(pdf), "--output", str(output)]
        command += ["--model", model] if model else ["--no-llm"]
        if overwrite:
            command.append("--overwrite")
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            log_file = open(RUN_LOG, "w", encoding="utf-8")
        except OSError:
            log_file = open(os.devnull, "w", encoding="utf-8")
        log_file.write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} — {' '.join(command)}\n")
        log_file.flush()
        try:
            self.process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                cwd=str(ROOT), start_new_session=True,
                env=dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8"),
            )
        except OSError as exc:
            log_file.close()
            self.inform("Lancement impossible", str(exc), error=True)
            return

        self.last_output = None
        self.run_state = {"output": output, "started": time.monotonic(), "result": None,
                          "error": None, "workdir": None, "cancelling": False,
                          "stderr": collections.deque(maxlen=25), "log_file": log_file,
                          "log_lock": threading.Lock()}
        self.log_buffer.set_text("")
        self.log(f"Conversion de {pdf}")
        self.progress.set_fraction(0)
        self.progress.set_text("0 %")
        self.stage_label.set_text("Démarrage…")
        self.spinner.start()
        self._tick()
        self.timer_id = GLib.timeout_add_seconds(1, self._tick)
        self._update_buttons()

        process, state = self.process, self.run_state
        readers = [threading.Thread(target=self._read_protocol, args=(process, state), daemon=True),
                   threading.Thread(target=self._read_stderr, args=(process, state), daemon=True)]
        for reader in readers:
            reader.start()

        def waiter():
            for reader in readers:
                reader.join()
            state["log_file"].close()
            code = process.wait()
            GLib.idle_add(self._finished, process, code)

        threading.Thread(target=waiter, daemon=True).start()

    def _read_protocol(self, process, state):
        for raw in iter(process.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip("\n")
            with state["log_lock"]:
                state["log_file"].write(line + "\n")
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError
            except ValueError:
                event = {"type": "log", "level": "info", "message": line}
            GLib.idle_add(self._handle_event, process, event)
        process.stdout.close()

    def _read_stderr(self, process, state):
        for raw in iter(process.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            with state["log_lock"]:
                state["log_file"].write(line + "\n")
            if line.strip():
                state["stderr"].append(line)
        process.stderr.close()

    def _handle_event(self, process, event):
        if process is not self.process:
            return False
        kind = event.get("type")
        state = self.run_state
        if kind == "log":
            self.log(str(event.get("message", "")), event.get("level", "info"))
        elif kind == "stage":
            self.stage_label.set_text(f"Étape {event.get('number')}/{event.get('total')} : {event.get('label')}")
            self.log(f"— {event.get('label')}")
        elif kind == "progress":
            fraction = max(0.0, min(1.0, float(event.get("fraction") or 0)))
            self.progress.set_fraction(fraction)
            self.progress.set_text(f"{int(fraction * 100)} %")
        elif kind == "done":
            state["result"] = event
        elif kind == "workdir":
            state["active_workdir"] = event.get("path")
        elif kind == "error":
            state["error"] = str(event.get("message") or "Erreur inconnue.")
            state["workdir"] = event.get("workdir")
        return False

    def _tick(self):
        if not self.running:
            self.timer_id = None
            return False
        self.elapsed_label.set_text(format_duration(time.monotonic() - self.run_state["started"]))
        return True

    def _finished(self, process, code):
        if process is not self.process:
            return False
        state = self.run_state
        self.process = None
        if self.kill_id:
            GLib.source_remove(self.kill_id)
            self.kill_id = None
        self.spinner.stop()
        elapsed = format_duration(time.monotonic() - state["started"])
        self.elapsed_label.set_text(elapsed)
        result = state["result"]
        if state["cancelling"] and code != 0:
            self._remove_abandoned_workdir(state)
        if result:  # the text file is written even if the exit was then disturbed
            self.last_output = Path(result["output"])
            self.progress.set_fraction(1)
            self.progress.set_text("100 %")
            self.stage_label.set_text("Terminé.")
            self.log(f"Terminé en {elapsed} : {self.last_output}", "success")
            self.log(f"{result.get('pages')} page(s), {result.get('characters')} caractères, "
                     f"{result.get('corrections')} correction(s) LLM, "
                     f"{result.get('footers')} pied(s) de page et {result.get('page_numbers')} "
                     "numéro(s) de page retirés.")
        elif state["cancelling"]:
            self.stage_label.set_text("Annulé.")
            self.log("Conversion annulée ; aucun fichier texte n'a été écrit.", "warning")
        else:
            message = state["error"]
            if not message:
                details = "\n".join(state["stderr"])
                message = f"Le traitement s'est arrêté de façon inattendue (code {code})."
                if details:
                    message += "\n" + details
            self.stage_label.set_text("Échec.")
            self.log(message, "error")
            kept = state["workdir"]  # kept on purpose by the pipeline
            if not kept and state.get("active_workdir") and Path(state["active_workdir"]).is_dir():
                kept = state["active_workdir"]  # left by a pipeline that died
            if kept:
                self.log(f"Fichiers intermédiaires conservés pour diagnostic : {kept}")
            self.log(f"Journal technique complet : {RUN_LOG}")
            self.inform("La conversion a échoué", message, error=True)
        self._update_buttons()
        return False

    @staticmethod
    def _remove_abandoned_workdir(state):
        """Remove the work folder of a cancelled pipeline that could not clean up (killed).

        A pipeline that died by itself (crash, out of memory) keeps its folder
        for diagnosis, like any other failure.

        Only a folder inside ~/.cache/ocr/work is ever removed, and never the
        one an error report asked to keep for diagnosis.
        """
        path = state.get("active_workdir")
        if not path or path == state.get("workdir"):
            return
        folder = Path(path)
        try:
            if folder.resolve().parent == WORK_ROOT.resolve() and folder.is_dir() and not folder.is_symlink():
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass

    def cancel(self):
        if not self.running or self.run_state["cancelling"]:
            return
        self.run_state["cancelling"] = True
        self.stage_label.set_text("Annulation…")
        self.log("Annulation demandée…", "warning")
        self._signal(signal.SIGTERM)
        process = self.process

        def force():
            self.kill_id = None
            if process is self.process:
                self._signal(signal.SIGKILL)
            return False

        self.kill_id = GLib.timeout_add(KILL_DELAY_MS, force)
        self._update_buttons()

    def _signal(self, number):
        try:
            os.killpg(self.process.pid, number)
        except (ProcessLookupError, PermissionError, AttributeError):
            pass

    def on_delete(self, *_args):
        if not self.running:
            return False
        if not self.ask("Une conversion est en cours", "L'interrompre et fermer OCR ?", "Interrompre et fermer"):
            return True
        process, state = self.process, self.run_state
        self._signal(signal.SIGTERM)
        try:
            process.wait(timeout=CLOSE_WAIT_S)
        except subprocess.TimeoutExpired:
            self._signal(signal.SIGKILL)
            process.wait()
        if process.returncode != 0:
            self._remove_abandoned_workdir(state)
        self.process = None  # the window is closing: ignore the late events
        return False

    @staticmethod
    def _open(path):
        if path is not None:
            subprocess.Popen(["xdg-open", str(path)], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)

    # -- versions and update -------------------------------------------
    def reload_versions(self):
        state = ocr_update.installed_state(ROOT)
        text = f"<b>{APP_NAME} {APP_VERSION}</b>"
        if state.commit:
            text += f" — commit {state.commit} du {state.date}"
        elif not state.is_git:
            text += " — installation hors Git : mise à jour intégrée indisponible"
        text += f"\nDépôt : {GLib.markup_escape_text(REPOSITORY)}"
        self.version_label.set_markup(text)
        try:
            changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        except OSError:
            changelog = "CHANGELOG.md introuvable."
        markdown_to_buffer(self.changelog_view.get_buffer(), changelog)

    def _set_update_busy(self, busy, status=""):
        self.update_busy = busy
        self.update_status.set_text(status)
        (self.update_spinner.start if busy else self.update_spinner.stop)()
        self._update_buttons()

    def check_update(self):
        if self.running or self.update_busy:
            return
        self._set_update_busy(True, "Recherche d'une nouvelle version sur GitHub…")

        def worker():
            try:
                result, error = ocr_update.check(ROOT), None
            except ocr_update.UpdateError as exc:
                result, error = None, str(exc)
            except Exception as exc:  # noqa: BLE001 - never leave the window busy
                result, error = None, f"Erreur inattendue : {type(exc).__name__} : {exc}"
            GLib.idle_add(self._update_checked, result, error)

        threading.Thread(target=worker, daemon=True).start()

    def _update_checked(self, checked, error):
        if error:
            self._set_update_busy(False, "Vérification impossible.")
            self.inform("Mise à jour impossible", error, error=True)
            return False
        if checked.ahead:
            self._set_update_busy(False, "Cette copie contient des changements pas encore publiés sur GitHub.")
            return False
        if not checked.available:
            self._set_update_busy(False, f"Déjà à jour (version {APP_VERSION}).")
            return False
        if checked.dirty:
            self._set_update_busy(False, "Mise à jour bloquée par des fichiers modifiés localement.")
            self.inform("Mise à jour impossible",
                        "Fichiers de l'application modifiés localement : " + ", ".join(checked.dirty[:8])
                        + "\nIls doivent être sauvegardés ou annulés avant la mise à jour.", error=True)
            return False
        target = checked.remote_version or "?"
        changes = "\n".join("•  " + subject for subject in checked.commits[:15])
        if len(checked.commits) > 15:
            changes += f"\n…et {len(checked.commits) - 15} autre(s)."
        if not self.ask(f"Nouvelle version disponible : {APP_VERSION} → {target}",
                        f"Changements :\n{changes}\n\nInstaller cette mise à jour ?", "Installer"):
            self._set_update_busy(False, "Mise à jour disponible, non installée.")
            return False
        self.update_status.set_text("Installation de la mise à jour…")

        def worker():
            result, failure, updated = None, None, False
            try:
                result, updated = ocr_update.apply(ROOT, checked), True
            except ocr_update.UpdateError as exc:
                failure, updated = str(exc), exc.code_updated
            except Exception as exc:  # noqa: BLE001 - never leave the window busy
                failure = f"Erreur inattendue : {type(exc).__name__} : {exc}"
            GLib.idle_add(self._update_applied, target, result, failure, updated)

        threading.Thread(target=worker, daemon=True).start()
        return False

    def _update_applied(self, version, commit, error, updated=True):
        if error and not updated:
            self._set_update_busy(False, "Échec de la mise à jour.")
            self.inform("Mise à jour impossible", error, error=True)
            return False
        if error:
            self._set_update_busy(False, f"Version {version} installée, mais le lanceur du menu n'a pas été "
                                         "réinstallé (relancer install.sh).")
            self.inform("Mise à jour installée avec un avertissement", error, error=True)
        else:
            self._set_update_busy(False, f"Version {version} installée (commit {commit}) ; "
                                         "redémarrage nécessaire.")
        try:
            changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
            markdown_to_buffer(self.changelog_view.get_buffer(), changelog)
        except OSError:
            pass
        if self.ask("Mise à jour installée",
                    f"La version {version} est installée. Redémarrer OCR maintenant pour l'utiliser ?",
                    "Redémarrer"):
            self.restart()
        return False

    def restart(self):
        if self.running:
            return
        os.execv(sys.executable, [sys.executable, str(ROOT / "ocr_app.py")])


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    GLib.set_prgname("ocr")
    GLib.set_application_name(APP_NAME)
    Gdk.set_program_class(APP_NAME)
    pdf = next((a for a in argv if not a.startswith("-")), None)
    window = OcrWindow(initial_pdf=pdf)
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
