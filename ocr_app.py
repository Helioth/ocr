#!/usr/bin/env python3
"""OCR — GTK3 interface: scanned PDFs (or images) in, text files out.

Runs with the system Python (/usr/bin/python3, which provides GTK3).  The
processing itself is done by ocr_pipeline.py, started as a child process
with the Python interpreter of the PaddleOCR environment, one document
after the other.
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

# The interface is in French: GTK's own labels (dialog buttons, the file
# chooser) must be too, whatever the language of the session.  The
# environment of the programs opened for the user (text editor, file
# manager, notifications) is left as it was.
ORIGINAL_ENVIRONMENT = dict(os.environ)
if not os.environ.get("LANGUAGE", "").startswith("fr"):
    os.environ["LANGUAGE"] = "fr_CH:fr"

import gi  # noqa: E402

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
SETTINGS_VERSION = 2
RUN_LOG = CACHE_DIR / "dernier-traitement.log"
DEFAULT_PADDLE_PYTHON = Path.home() / "paddleocr" / ".venv" / "bin" / "python"
PREFERRED_MODEL = "gemma3:4b"
NO_MODEL_ID = ""
NO_MODEL_LABEL = "Aucun — texte de PaddleOCR sans correction (conseillé)"
LOADING_ID = "__loading__"
SEPARATOR_ID = "__separator__"
KILL_DELAY_MS = 8000
CLOSE_WAIT_S = 3
LIST_ROWS = 6              # documents visible in the list without scrolling
LOG_LINES = 6              # journal lines visible without scrolling
WORK_ROOT = CACHE_DIR / "work"
LLM_TOOLTIP = (
    "Un modèle Ollama local peut relire les mots que les dictionnaires ne connaissent pas "
    "et corriger les erreurs de lecture manifestes (jamais les nombres).\n"
    "Mesure sur le banc de pages numérisées : le texte de PaddleOCR seul a moins de 0,1 % de caractères "
    "faux sur une page propre ou moyenne, moins de 1 % sur une page très abîmée ; avec gemma3:4b, "
    "les pages très abîmées passent de 0,71 à 0,67 % (aucune correction nuisible), les autres ne "
    "changent pas. D'où le choix par défaut « Aucun ».\n"
    "Durée indicative : 20 à 35 s de plus par page envoyée au modèle, avec gemma3:4b sur un processeur "
    "ordinaire.")

# Rows of the document list.
COL_PATH, COL_NAME, COL_STATE, COL_STATUS, COL_OUTPUT, COL_TOOLTIP = range(6)
WAITING, RUNNING, DONE, FAILED, CANCELLED = "waiting", "running", "done", "failed", "cancelled"
STATE_LABELS = {WAITING: "En attente", RUNNING: "En cours", DONE: "Terminé", FAILED: "Échec",
                CANCELLED: "Annulé"}


# ---------------------------------------------------------------------------
# Settings and helpers
# ---------------------------------------------------------------------------


def load_settings():
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        settings = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        settings = {}
    if settings and settings.get("settings_version", 1) < 2:
        # Up to 1.0.6 a model (gemma3:4b) was preselected and remembered at
        # each conversion: that was not a choice.  Since 1.1.0 the default
        # is no correction (measured benefit: see LLM_TOOLTIP).
        settings.pop("last_model", None)
        settings["model_default_changed"] = True
    settings["settings_version"] = SETTINGS_VERSION
    return settings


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
    """Model to preselect: the last one chosen if it is still installed, else none."""
    if saved in models:
        return saved
    return NO_MODEL_ID


def model_entries(details):
    """Rows of the model menu: ``(id, label)``, ``(SEPARATOR_ID, "")`` between groups.

    No correction first (the measured default), then the recommended model,
    the other general-purpose models, and last the models made for something
    else (code, images, very small…), each with what it is.
    """
    def size(model):
        value = model.get("parameters")
        if value is None:
            return ""
        number = ocr_core.french_number(value)
        # French: « milliard » stays singular below 2 (« 0,8 milliard », « 1,0 milliard »).
        return f", {number} {'milliard' if float(number.replace(',', '.')) < 2 else 'milliards'} de paramètres"

    general, other = [], []
    for model in details:
        kind, description = ocr_ollama.describe_model(model)
        if kind == "general":
            mark = " — recommandé pour la correction" if model["name"] == PREFERRED_MODEL else ""
            general.append((model["name"] != PREFERRED_MODEL, model["name"].lower(),
                            (model["name"], f"{model['name']} — généraliste{size(model)}{mark}")))
        else:
            other.append((model["name"].lower(),
                          (model["name"], f"{model['name']} — {description}{size(model)} : peu adapté")))
    rows = [(NO_MODEL_ID, NO_MODEL_LABEL)]
    for group in ([row for *_key, row in sorted(general)], [row for _key, row in sorted(other)]):
        if group:
            rows.append((SEPARATOR_ID, ""))
            rows.extend(group)
    return rows


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_ERROR_LINE = re.compile(r"Error|Exception|Traceback|Killed|Erreur|Segmentation|core dumped|abort", re.IGNORECASE)
_SIGNALS = {
    signal.SIGKILL: "arrêté de force par le système, souvent faute de mémoire",
    signal.SIGSEGV: "plantage du moteur de reconnaissance (erreur de segmentation)",
    signal.SIGABRT: "plantage du moteur de reconnaissance (abandon)",
    signal.SIGTERM: "arrêté par un autre programme",
    signal.SIGBUS: "plantage du moteur de reconnaissance (erreur de bus)",
}


def crash_message(code, stderr_lines, log_path):
    """Journal message for a pipeline process that stopped by itself.

    The process signal is said in words; of its last error output, only the
    lines that report an error are shown, without terminal colour codes
    (the engine prints its loading messages there too); the technical log
    keeps everything."""
    if code is not None and code < 0:
        try:
            name = signal.Signals(-code).name
        except ValueError:
            name = f"signal {-code}"
        reason = _SIGNALS.get(-code, f"arrêté par le signal {name}")
        reason = f"{reason} ({name})"
    else:
        reason = f"code de sortie {code}"
    message = f"Le traitement s'est arrêté de façon inattendue : {reason}."
    errors = [_ANSI.sub("", line).strip() for line in stderr_lines]
    errors = [line for line in errors if line and _ERROR_LINE.search(line)]
    if errors:
        message += "\n" + "\n".join(errors[-3:])
    return message + f"\nDétails dans le journal technique : {log_path}"


def path_from_uri(uri):
    try:
        filename, _host = GLib.filename_from_uri(uri)
        return Path(filename) if filename else None
    except (GLib.Error, TypeError):
        return None


def supported(path):
    return path.suffix.lower() in ocr_core.INPUT_SUFFIXES


def writable_folder(folder):
    return folder.is_dir() and os.access(folder, os.W_OK | os.X_OK)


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
    def __init__(self, initial_files=()):
        super().__init__(title=f"{APP_NAME} {APP_VERSION}")
        self.set_default_size(820, 800)
        self._set_icons()
        self.settings = load_settings()
        self.process = None             # the pipeline process of the batch (ocr_pipeline.py --serve)
        self.server_stderr = collections.deque(maxlen=25)
        self.run_state = None           # the document in progress
        self.batch = None
        self.timer_id = None
        self.kill_id = None
        self.update_busy = False
        self.models_loading = False
        self.models_error = None
        self.last_output = None
        self.closed = False
        self.plan_notes = []

        notebook = Gtk.Notebook()
        notebook.append_page(self._build_conversion_page(), Gtk.Label(label="Conversion"))
        notebook.append_page(self._build_versions_page(), Gtk.Label(label="Versions"))
        self.add(notebook)
        self.connect("delete-event", self.on_delete)
        self.connect("destroy", lambda *_: setattr(self, "closed", True))
        self.connect("focus-in-event", lambda *_: self.set_urgency_hint(False))
        # Files dropped anywhere on the window join the list.
        self.drag_dest_set(Gtk.DestDefaults.ALL, [], Gdk.DragAction.COPY)
        self.drag_dest_add_uri_targets()
        self.connect("drag-data-received", self.on_drop)

        if self.settings.pop("model_default_changed", False):
            self.log("Depuis la version 1.1.0, aucune correction LLM n'est choisie par défaut : "
                     "le gain mesuré est minime pour un coût élevé (survole le menu « Correction LLM »).")
            save_settings(self.settings)
        if initial_files:
            self.add_files(initial_files)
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

        # Documents to convert.
        self.store = Gtk.ListStore(str, str, str, str, str, str)
        self.tree = Gtk.TreeView(model=self.store, headers_visible=True)
        self.tree.set_tooltip_column(COL_TOOLTIP)
        name_renderer = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.MIDDLE)
        name_column = Gtk.TreeViewColumn("Document", name_renderer, text=COL_NAME)
        name_column.set_expand(True)
        self.tree.append_column(name_column)
        self.tree.append_column(Gtk.TreeViewColumn("État", Gtk.CellRendererText(), text=COL_STATE))
        self.tree.get_selection().set_mode(Gtk.SelectionMode.MULTIPLE)
        self.tree.get_selection().connect("changed", lambda *_: self._update_buttons())
        documents_label = Gtk.Label.new_with_mnemonic("Documents à convertir (_PDF ou images)")
        documents_label.set_xalign(0)
        documents_label.set_mnemonic_widget(self.tree)
        page.pack_start(documents_label, False, False, 0)
        # At least LIST_ROWS rows visible; the list grows with the window, like the journal.
        layout = self.tree.create_pango_layout("Ag")
        row_height = layout.get_pixel_size()[1] + 10
        self.list_scroller = Gtk.ScrolledWindow(min_content_height=(LIST_ROWS + 1) * row_height + 8,
                                                shadow_type=Gtk.ShadowType.IN)
        self.list_scroller.add(self.tree)
        page.pack_start(self.list_scroller, True, True, 0)

        list_actions = Gtk.Box(spacing=8)
        self.add_button = Gtk.Button.new_with_mnemonic("_Ajouter…")
        self.add_button.connect("clicked", lambda *_: self.add_files(self.choose_files()))
        self.remove_button = Gtk.Button.new_with_mnemonic("_Retirer")
        self.remove_button.connect("clicked", lambda *_: self.remove_selected())
        self.clear_button = Gtk.Button.new_with_mnemonic("_Vider la liste")
        self.clear_button.connect("clicked", lambda *_: self.clear_list())
        hint = Gtk.Label(label="ou glisse les fichiers sur cette fenêtre", xalign=0)
        hint.get_style_context().add_class("dim-label")
        for widget in (self.add_button, self.remove_button, self.clear_button, hint):
            list_actions.pack_start(widget, False, False, 0)
        page.pack_start(list_actions, False, False, 0)

        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        page.pack_start(grid, False, False, 0)

        self.beside_radio = Gtk.RadioButton(label="À côté de chaque document")
        self.folder_radio = Gtk.RadioButton(label="Dans ce dossier :", group=self.beside_radio)
        self.output_folder_button = Gtk.FileChooserButton(title="Dossier des fichiers texte",
                                                          action=Gtk.FileChooserAction.SELECT_FOLDER)
        self.output_folder_button.set_hexpand(True)
        folder = self.settings.get("output_folder")
        if folder and Path(folder).is_dir():
            self.output_folder_button.set_filename(folder)
        else:
            self.output_folder_button.set_current_folder(str(Path.home()))
        if self.settings.get("output_mode") == "folder" and folder and Path(folder).is_dir():
            self.folder_radio.set_active(True)
        for widget in (self.beside_radio, self.folder_radio):
            widget.connect("toggled", lambda *_: self._options_changed())
        self.output_folder_button.connect("selection-changed", lambda *_: self._options_changed())
        output_box = Gtk.Box(spacing=8)
        output_box.pack_start(self.beside_radio, False, False, 0)
        output_box.pack_start(self.folder_radio, False, False, 0)
        output_box.pack_start(self.output_folder_button, True, True, 0)
        grid.attach(self._label("Dossier de _sortie", self.beside_radio), 0, 0, 1, 1)
        grid.attach(output_box, 1, 0, 2, 1)

        self.format_combo = Gtk.ComboBoxText()
        self.format_combo.append("txt", "Texte (.txt)")
        self.format_combo.append("md", "Markdown (.md) : titres, listes et tableaux balisés")
        self.format_combo.set_active_id("md" if self.settings.get("markdown") else "txt")
        self.format_combo.connect("changed", lambda *_: self._options_changed())
        self.marker_check = Gtk.CheckButton.new_with_mnemonic("_Marquer le début de chaque page")
        self.marker_check.set_tooltip_text("Ligne « === Page 2/5 === » avant chaque page d'un document "
                                           "de plusieurs pages (Markdown : « *Page 2/5* »).")
        self.marker_check.set_active(self.settings.get("page_markers", True))
        format_box = Gtk.Box(spacing=12)
        format_box.pack_start(self.format_combo, False, False, 0)
        format_box.pack_start(self.marker_check, False, False, 0)
        grid.attach(self._label("_Format", self.format_combo), 0, 1, 1, 1)
        grid.attach(format_box, 1, 1, 2, 1)

        self.text_layer_check = Gtk.CheckButton.new_with_mnemonic(
            "Utiliser le texte _intégré aux PDF numériques (exact et immédiat) au lieu de l'OCR")
        self.text_layer_check.set_tooltip_text(
            "Un PDF créé par un logiciel (pas numérisé) contient déjà son texte exact : il est repris "
            "tel quel, page par page. Une page numérisée (image pleine page) est toujours relue par l'OCR, "
            "même si elle contient du texte (tampon, OCR d'un copieur ou d'un logiciel précédent).")
        self.text_layer_check.set_active(self.settings.get("use_text_layer", True))
        grid.attach(self.text_layer_check, 1, 2, 2, 1)

        self.model_store = Gtk.ListStore(str, str)
        self.model_combo = Gtk.ComboBox(model=self.model_store)
        self.model_combo.set_id_column(0)
        renderer = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END)
        self.model_combo.pack_start(renderer, True)
        self.model_combo.add_attribute(renderer, "text", 1)
        self.model_combo.set_row_separator_func(lambda model, row: model[row][0] == SEPARATOR_ID)
        self.model_combo.set_hexpand(True)
        self.model_combo.set_tooltip_text(LLM_TOOLTIP)
        self.model_combo.connect("changed", lambda *_: self._update_buttons())
        grid.attach(self._label("Correc_tion LLM", self.model_combo), 0, 3, 1, 1)
        grid.attach(self.model_combo, 1, 3, 1, 1)
        self.refresh_button = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        self.refresh_button.set_tooltip_text("Relire la liste des modèles installés dans Ollama")
        self.refresh_button.connect("clicked", lambda *_: self.refresh_models())
        grid.attach(self.refresh_button, 2, 3, 1, 1)

        actions = Gtk.Box(spacing=8)
        self.start_button = Gtk.Button.new_with_mnemonic("_Lancer l'OCR")
        self.start_button.get_style_context().add_class("suggested-action")
        self.start_button.connect("clicked", lambda *_: self.start())
        self.cancel_button = Gtk.Button.new_with_mnemonic("A_nnuler")
        self.cancel_button.connect("clicked", lambda *_: self.cancel())
        self.open_button = Gtk.Button.new_with_mnemonic("_Ouvrir le texte")
        self.open_button.connect("clicked", lambda *_: self._open(self._text_to_open()))
        self.folder_button = Gtk.Button.new_with_mnemonic("Ouvrir le _dossier")
        self.folder_button.connect("clicked", lambda *_: self._open(self._folder_to_open()))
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

        frame = Gtk.Frame(label=" Journal ")
        self.log_view = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                     wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=6, right_margin=6)
        self.log_buffer = self.log_view.get_buffer()
        self.log_buffer.create_tag("time", foreground="#888888")
        self.log_buffer.create_tag("warning", foreground="#b35c00")
        self.log_buffer.create_tag("error", foreground="#c01c28", weight=Pango.Weight.BOLD)
        self.log_buffer.create_tag("success", foreground="#26a269", weight=Pango.Weight.BOLD)
        self.log_end = self.log_buffer.create_mark("end", self.log_buffer.get_end_iter(), False)
        # At least LOG_LINES lines of the journal visible, whatever the number of documents.
        line_height = self.log_view.create_pango_layout("Ag").get_pixel_size()[1]
        scroller = Gtk.ScrolledWindow(min_content_height=LOG_LINES * line_height + 8)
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
        self.update_button = Gtk.Button.new_with_mnemonic("Mettre à _jour depuis GitHub")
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

        frame = Gtk.Frame(label=" Nouveautés de chaque version ")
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
    def _label(text, widget):
        label = Gtk.Label.new_with_mnemonic(text)
        label.set_xalign(0)
        label.set_mnemonic_widget(widget)
        label.get_style_context().add_class("dim-label")
        return label

    # -- state ---------------------------------------------------------
    @property
    def running(self):
        return self.batch is not None

    def selected_model(self):
        model = self.model_combo.get_active_id()
        return None if model in (None, LOADING_ID, SEPARATOR_ID) else model

    def markdown(self):
        return self.format_combo.get_active_id() == "md"

    def output_folder(self):
        """Chosen output folder, or None for « next to each document »."""
        if self.folder_radio.get_active():
            name = self.output_folder_button.get_filename()
            return Path(name) if name else None
        return None

    def files(self):
        return [Path(row[COL_PATH]) for row in self.store]

    def _rows(self):
        return list(self.store)

    def _row_for(self, path):
        return next((row for row in self.store if row[COL_PATH] == str(path)), None)

    def _set_state(self, path, status, detail=""):
        row = self._row_for(path)
        if row is not None:
            row[COL_STATUS] = status
            row[COL_STATE] = STATE_LABELS[status] + (f" — {detail}" if detail else "")

    def _set_output(self, path, output):
        row = self._row_for(path)
        if row is not None:
            row[COL_OUTPUT] = str(output) if output else ""
            tip = GLib.markup_escape_text(str(path))
            if output:
                tip += "\n→ " + GLib.markup_escape_text(str(output))
            row[COL_TOOLTIP] = tip

    def expected_output(self, path):
        return ocr_core.output_path_for(path, markdown=self.markdown(), folder=self.output_folder())

    def _selected_paths(self):
        model, paths = self.tree.get_selection().get_selected_rows()
        return [Path(model[p][COL_PATH]) for p in paths]

    def _text_to_open(self):
        """Text of the selected document (made now or before), else the last one written."""
        selected = self._selected_paths()
        if selected:
            row = self._row_for(selected[0])
            for candidate in (row[COL_OUTPUT], str(self.expected_output(selected[0]))):
                if candidate and Path(candidate).is_file():
                    return Path(candidate)
            return None
        return self.last_output if self.last_output and self.last_output.is_file() else None

    def _folder_to_open(self):
        text = self._text_to_open()
        return text.parent if text else None

    def _options_changed(self):
        self.output_folder_button.set_sensitive(self.folder_radio.get_active() and not self.running)
        if not self.running:
            for row in self._rows():
                if row[COL_STATUS] != DONE:
                    self._set_output(Path(row[COL_PATH]), self.expected_output(Path(row[COL_PATH])))
        self._update_buttons()

    def _update_buttons(self):
        idle = not self.running and not self.update_busy
        has_files = len(self.store) > 0
        self.start_button.set_sensitive(idle and not self.models_loading and has_files
                                        and self.selected_model() is not None)
        self.cancel_button.set_sensitive(self.running and self.run_state is not None
                                         and not self.run_state.get("cancelling"))
        for widget in (self.add_button, self.beside_radio, self.folder_radio, self.format_combo,
                       self.marker_check, self.text_layer_check):
            widget.set_sensitive(not self.running)
        self.output_folder_button.set_sensitive(not self.running and self.folder_radio.get_active())
        self.remove_button.set_sensitive(not self.running and bool(self._selected_paths()))
        self.clear_button.set_sensitive(not self.running and has_files)
        self.model_combo.set_sensitive(not self.running and not self.models_loading)
        self.refresh_button.set_sensitive(not self.running and not self.models_loading)
        has_text = self._text_to_open() is not None
        self.open_button.set_sensitive(has_text)
        self.folder_button.set_sensitive(has_text)
        self.update_button.set_sensitive(idle)

    # -- document list -------------------------------------------------
    def add_files(self, paths):
        """Add documents (a folder adds the PDFs and images it contains)."""
        added, refused = [], []
        for raw in paths or ():
            path = Path(raw).expanduser()
            try:
                path = path.resolve()
            except OSError:
                pass
            candidates = sorted((p for p in path.iterdir() if p.is_file() and supported(p)),
                                key=lambda p: p.name.lower()) if path.is_dir() else [path]
            for candidate in candidates:
                if not candidate.is_file() or not supported(candidate):
                    refused.append(candidate.name or str(candidate))
                elif self._row_for(candidate) is None:
                    self.store.append([str(candidate), candidate.name, STATE_LABELS[WAITING], WAITING, "", ""])
                    self._set_output(candidate, self.expected_output(candidate))
                    added.append(candidate)
        if refused:
            self.log("Ignoré (ni PDF ni image, ou introuvable) : " + ", ".join(refused), "warning")
        if added:
            self.settings["last_folder"] = str(added[-1].parent)
            selection = self.tree.get_selection()
            selection.unselect_all()
            selection.select_iter(self.store.get_iter(len(self.store) - 1))
        self._update_buttons()
        return added

    def remove_selected(self):
        if self.running:
            return
        for path in self._selected_paths():
            row = self._row_for(path)
            if row is not None:
                self.store.remove(row.iter)
        self._update_buttons()

    def clear_list(self):
        if not self.running:
            self.store.clear()
            self._update_buttons()

    def on_drop(self, _widget, _context, _x, _y, data, _info, _time):
        if self.running:
            self.log("Conversion en cours : les fichiers déposés sont ignorés.", "warning")
            return
        paths = [p for p in (path_from_uri(uri) for uri in data.get_uris() or []) if p is not None]
        self.add_files(paths)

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
        dialog.add_button("_Annuler", Gtk.ResponseType.CANCEL)
        dialog.add_button(accept_label, Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
        response = dialog.run()
        dialog.destroy()
        return response == Gtk.ResponseType.ACCEPT

    def inform(self, title, text, error=False):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True,
                                   message_type=Gtk.MessageType.ERROR if error else Gtk.MessageType.INFO,
                                   buttons=Gtk.ButtonsType.NONE, text=title)
        dialog.format_secondary_text(text)
        dialog.add_button("_Fermer", Gtk.ResponseType.CLOSE)
        dialog.run()
        dialog.destroy()

    def ask_password(self, name, wrong=False):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.NONE,
                                   text="Mot de passe incorrect" if wrong else "PDF protégé par un mot de passe")
        dialog.format_secondary_text(f"Mot de passe d'ouverture de « {name} » :")
        entry = Gtk.Entry(visibility=False, activates_default=True)
        dialog.get_message_area().pack_start(entry, False, False, 0)
        dialog.add_button("_Annuler", Gtk.ResponseType.CANCEL)
        dialog.add_button("_Ouvrir", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        dialog.show_all()
        response = dialog.run()
        password = entry.get_text()
        dialog.destroy()
        return password if response == Gtk.ResponseType.ACCEPT and password else None

    def choose_files(self):
        dialog = Gtk.FileChooserDialog(title="Ajouter des documents", transient_for=self,
                                       action=Gtk.FileChooserAction.OPEN, select_multiple=True)
        dialog.add_button("_Annuler", Gtk.ResponseType.CANCEL)
        dialog.add_button("_Ajouter", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        documents = Gtk.FileFilter()
        documents.set_name("PDF et images")
        for mime in ("application/pdf", "image/png", "image/jpeg", "image/tiff", "image/bmp", "image/webp"):
            documents.add_mime_type(mime)
        for suffix in sorted(ocr_core.INPUT_SUFFIXES):
            documents.add_pattern("*" + suffix)
            documents.add_pattern("*" + suffix.upper())
        dialog.add_filter(documents)
        folder = self.settings.get("last_folder")
        if folder and Path(folder).is_dir():
            dialog.set_current_folder(folder)
        files = dialog.get_filenames() if dialog.run() == Gtk.ResponseType.ACCEPT else []
        dialog.destroy()
        return files

    def choose_folder(self, title):
        dialog = Gtk.FileChooserDialog(title=title, transient_for=self,
                                       action=Gtk.FileChooserAction.SELECT_FOLDER, create_folders=True)
        dialog.add_button("_Annuler", Gtk.ResponseType.CANCEL)
        dialog.add_button("_Choisir", Gtk.ResponseType.ACCEPT)
        dialog.set_default_response(Gtk.ResponseType.ACCEPT)
        dialog.set_current_folder(str(Path.home()))
        folder = dialog.get_filename() if dialog.run() == Gtk.ResponseType.ACCEPT else None
        dialog.destroy()
        return folder

    def notify(self, title, body):
        """Desktop notification at the end of a conversion, when the window is not in front."""
        self.set_urgency_hint(True)
        if shutil.which("notify-send"):
            icon = ICON_DIR / "ocr-128.png"
            command = ["notify-send", "--app-name", APP_NAME]
            if icon.is_file():
                command += ["--icon", str(icon)]
            try:
                subprocess.Popen(command + [title, body], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, env=ORIGINAL_ENVIRONMENT)
            except OSError:
                pass

    # -- models --------------------------------------------------------
    def refresh_models(self):
        if self.running or self.models_loading:
            return
        self.models_loading = True
        self.model_store.clear()
        self.model_store.append([LOADING_ID, "Lecture des modèles Ollama…"])
        self.model_combo.set_active(0)
        self._update_buttons()

        def worker():
            try:
                models, error = ocr_ollama.list_model_details(), None
            except Exception as exc:  # noqa: BLE001 - the window must always get an answer
                models, error = [], str(exc) or type(exc).__name__
            GLib.idle_add(self._models_loaded, models, error)

        threading.Thread(target=worker, daemon=True).start()

    def _models_loaded(self, models, error):
        if self.closed:
            return False
        self.models_loading = False
        self.models_error = error
        self.model_store.clear()
        for row in model_entries(models):
            self.model_store.append(list(row))
        self.model_combo.set_active_id(choose_model([m["name"] for m in models], self.settings.get("last_model")))
        if error:
            self.log(f"{error}. Seule l'option sans LLM est disponible ; "
                     "démarre Ollama puis actualise la liste (↻).", "warning")
        self._update_buttons()
        return False

    # -- run -----------------------------------------------------------
    def _plan(self):
        """``[(path, output)]`` for the documents still to convert, or None if the user gave up.

        A folder that cannot be written to is replaced by another one, chosen
        by the user; existing text files are replaced only after confirmation.
        """
        rows = [row for row in self._rows() if row[COL_STATUS] != DONE] or self._rows()
        plan, folders = [], {}
        self.plan_notes = []
        for row in rows:
            path = Path(row[COL_PATH])
            if not path.is_file():
                self.inform("Document introuvable", str(path), error=True)
                return None
            output = self.expected_output(path)
            if output == path:
                self.inform("Nom de fichier inutilisable",
                            f"« {path.name} » a déjà l'extension du résultat : il serait remplacé.", error=True)
                return None
            folder = output.parent
            if folder not in folders:
                folders[folder] = folder
                if not writable_folder(folder):
                    if not self.ask("Dossier non modifiable",
                                    f"Impossible d'écrire le texte dans « {folder} » (dossier protégé ou "
                                    "absent).\n\nL'enregistrer dans un autre dossier ?",
                                    "_Choisir un autre dossier…"):
                        return None
                    chosen = self.choose_folder("Dossier où enregistrer le texte")
                    if not chosen:
                        return None
                    if not writable_folder(Path(chosen)):
                        self.inform("Dossier non modifiable", f"Impossible d'écrire dans « {chosen} ».",
                                    error=True)
                        return None
                    folders[folder] = Path(chosen)
                    self.plan_notes.append(f"« {folder} » n'est pas modifiable : texte enregistré dans "
                                           f"« {chosen} ».")
            output = folders[folder] / output.name
            if output.exists() and not output.is_file():
                self.inform("Fichier texte impossible à écrire",
                            f"{output} existe déjà et n'est pas un fichier (dossier ?).", error=True)
                return None
            if any(output == planned for _path, planned in plan):
                self.inform("Deux documents, un seul fichier texte",
                            f"Plusieurs documents donneraient « {output} ». Retire l'un d'eux ou change "
                            "le dossier de sortie.", error=True)
                return None
            plan.append((path, output))
        existing = [output for _path, output in plan if output.exists()]
        if existing:
            title = ("Le fichier texte existe déjà" if len(existing) == 1
                     else f"{len(existing)} fichiers texte existent déjà")
            listing = "\n".join(str(p) for p in existing[:8]) + ("\n…" if len(existing) > 8 else "")
            if not self.ask(title, f"{listing}\n\nLes remplacer par le résultat de cette conversion ?"
                            if len(existing) > 1 else f"{listing}\n\nLe remplacer par le résultat de cette "
                            "conversion ?", "_Remplacer"):
                return None
        return plan

    def start(self):
        if self.running or self.update_busy or not len(self.store):
            return
        model = self.selected_model()
        if model is None:
            return
        python = paddle_python(self.settings)
        if not os.access(python, os.X_OK):
            self.inform("PaddleOCR introuvable",
                        f"Python de l'environnement PaddleOCR absent : {python}\n"
                        "Voir le README (section Installation).", error=True)
            return
        plan = self._plan()
        if not plan:
            return

        if model or not self.models_error:
            # « Aucun » imposed by an unreachable Ollama is not a choice to remember.
            self.settings["last_model"] = model
        self.settings.update({"markdown": self.markdown(), "page_markers": self.marker_check.get_active(),
                              "use_text_layer": self.text_layer_check.get_active(),
                              "output_mode": "folder" if self.folder_radio.get_active() else "beside"})
        if self.output_folder():
            self.settings["output_folder"] = str(self.output_folder())
        save_settings(self.settings)

        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            log_file = open(RUN_LOG, "w", encoding="utf-8")
        except OSError:
            log_file = open(os.devnull, "w", encoding="utf-8")
        options = ["--page-marker", "line" if self.marker_check.get_active() else "none",
                   "--text-layer", "auto" if self.text_layer_check.get_active() else "ignore"]
        if self.markdown():
            options.append("--markdown")
        options += ["--model", model] if model else ["--no-llm"]
        self.batch = {"plan": collections.deque((path, output, None) for path, output in plan),
                      "count": len(plan), "finished": 0, "started": time.monotonic(),
                      "python": str(python), "options": options, "succeeded": [], "failed": [],
                      "cancelled": False, "log_file": log_file, "log_lock": threading.Lock()}
        for path, output in plan:
            self._set_state(path, WAITING)
            self._set_output(path, output)
        self.last_output = None
        self.log_buffer.set_text("")
        self.log(f"Conversion de {ocr_core.plural(len(plan), 'document')}"
                 + (f" avec la correction LLM ({model})." if model else ", sans correction LLM."))
        for note in self.plan_notes:
            self.log(note, "warning")
        self.progress.set_fraction(0)
        self.progress.set_text("0 %")
        self.stage_label.set_text("Démarrage…")
        self.spinner.start()
        self._tick()
        self.timer_id = GLib.timeout_add_seconds(1, self._tick)
        self._update_buttons()
        self._start_next()

    def _start_next(self):
        """Send the next document to the pipeline process of the batch.

        One process converts all the documents of a batch (``--serve``: a
        JSON line per document on its input), so that PaddleOCR is loaded
        once; it is started again only if it stopped (crash).  The password
        of a document travels in its request, never on a command line nor in
        the log.
        """
        batch = self.batch
        if batch is None:
            return
        if not batch["plan"] or batch["cancelled"]:
            self._batch_finished()
            return
        path, output, password = batch["plan"].popleft()
        if self.process is None and not self._start_server():
            self._set_state(path, FAILED)
            batch["failed"].append((path, f"Lancement impossible : {batch['launch_error']}"))
            batch["finished"] += 1
            GLib.idle_add(self._start_next)
            return
        process = self.process
        job = {"input": str(path), "output": str(output), "overwrite": output.exists(),  # confirmed in _plan()
               "password": password}
        with batch["log_lock"]:
            batch["log_file"].write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} — {path} → {output}"
                                    + (" (avec mot de passe)" if password else "") + "\n")
            batch["log_file"].flush()
        self.server_stderr.clear()
        self.run_state = {"path": path, "output": output, "password": password, "started": time.monotonic(),
                          "result": None, "error": None, "reason": None, "workdir": None,
                          "cancelling": batch["cancelled"], "stderr": self.server_stderr, "process": process,
                          "finished": False}
        self._set_state(path, RUNNING)
        self.log(f"{self._document_prefix()}{path}")
        self._update_buttons()
        try:
            process.stdin.write((json.dumps(job, ensure_ascii=False) + "\n").encode("utf-8"))
            process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass  # the process has stopped: _server_exited reports it for this document

    def _start_server(self):
        """Start the pipeline process of the batch; False if it cannot be launched."""
        batch = self.batch
        command = [batch["python"], str(pipeline_script()), "--serve", "--json", *batch["options"]]
        environment = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        with batch["log_lock"]:
            batch["log_file"].write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} — {' '.join(command)}\n")
            batch["log_file"].flush()
        try:
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, cwd=str(ROOT), start_new_session=True,
                                       env=environment)
        except OSError as exc:
            batch["launch_error"] = exc
            return False
        self.process = process
        self.server_stderr = collections.deque(maxlen=25)
        readers = [threading.Thread(target=self._read_protocol, args=(process, batch), daemon=True),
                   threading.Thread(target=self._read_stderr, args=(process, self.server_stderr, batch),
                                    daemon=True)]
        for reader in readers:
            reader.start()

        def waiter():
            for reader in readers:
                reader.join()
            code = process.wait()
            GLib.idle_add(self._server_exited, process, code)

        threading.Thread(target=waiter, daemon=True).start()
        return True

    def _stop_server(self):
        """End of the batch: the end of its input stops the pipeline process."""
        process, self.process = self.process, None
        if process is not None:
            try:
                process.stdin.close()
            except (BrokenPipeError, OSError):
                pass

    def _server_exited(self, process, code):
        """The pipeline process stopped: by itself after the batch, or during a
        document (cancelled, killed, crash): that document is then finished."""
        try:
            process.stdin.close()
        except (BrokenPipeError, OSError):
            pass
        if process is self.process:
            self.process = None
        state = self.run_state
        if not self.closed and state is not None and state["process"] is process and not state["finished"]:
            self._finished(process, code)
        return False

    def _document_prefix(self):
        batch = self.batch
        if batch is None or batch["count"] == 1:
            return ""
        return f"Document {batch['finished'] + 1}/{batch['count']} — "

    def _read_protocol(self, process, batch):
        for raw in iter(process.stdout.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip("\n")
            with batch["log_lock"]:
                batch["log_file"].write(line + "\n")
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError
            except ValueError:
                event = {"type": "log", "level": "info", "message": line}
            GLib.idle_add(self._handle_event, process, event)
        process.stdout.close()

    def _read_stderr(self, process, lines, batch):
        for raw in iter(process.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            with batch["log_lock"]:
                batch["log_file"].write(line + "\n")
            if line.strip():
                lines.append(line)
        process.stderr.close()

    def _handle_event(self, process, event):
        state = self.run_state
        if self.closed or state is None or state["process"] is not process or state["finished"]:
            return False
        kind = event.get("type")
        if kind == "idle":  # the document is finished, the process waits for the next one
            self._finished(process, 0 if state["result"] else 1)
        elif kind == "log":
            self.log(str(event.get("message", "")), event.get("level", "info"))
        elif kind == "stage":
            step = f"étape {event.get('number')}/{event.get('total')}"
            self.stage_label.set_text(f"{self._document_prefix()}{step[0].upper()}{step[1:]} : "
                                      f"{event.get('label')}")
            self._set_state(state["path"], RUNNING, step)
            self.log(f"— {event.get('label')}")
        elif kind == "progress":
            fraction = max(0.0, min(1.0, float(event.get("fraction") or 0)))
            overall = (self.batch["finished"] + fraction) / self.batch["count"]
            self.progress.set_fraction(overall)
            self.progress.set_text(f"{int(overall * 100)} %")
        elif kind == "done":
            state["result"] = event
        elif kind == "workdir":
            state["active_workdir"] = event.get("path")
        elif kind == "error":
            state["error"] = str(event.get("message") or "Erreur inconnue.")
            state["reason"] = event.get("reason")
            state["workdir"] = event.get("workdir")
        return False

    def _tick(self):
        if not self.running:
            self.timer_id = None
            return False
        self.elapsed_label.set_text(format_duration(time.monotonic() - self.batch["started"]))
        return True

    def _finished(self, process, code):
        """One document is finished: record its result, then go on with the next one."""
        state, batch = self.run_state, self.batch
        if state is None or state["process"] is not process or state["finished"]:
            return False
        state["finished"] = True
        if self.kill_id:
            GLib.source_remove(self.kill_id)
            self.kill_id = None
        path = state["path"]
        result = state["result"]
        if state["cancelling"] and code != 0:
            self._remove_abandoned_workdir(state)
        if result:  # the text file is written even if the exit was then disturbed
            self.last_output = Path(result["output"])
            self._set_state(path, DONE)
            self._set_output(path, self.last_output)
            batch["succeeded"].append(path)
            seconds = format_duration(time.monotonic() - state["started"])
            self.log(f"Terminé en {seconds} : {self.last_output}", "success")
            self.log(self._summary_of(result, with_llm="--model" in batch["options"]))
        elif state["cancelling"]:
            self._set_state(path, CANCELLED)
            self.log("Conversion annulée ; aucun fichier texte n'a été écrit pour ce document.", "warning")
        elif state["reason"] in ("password", "bad_password") and not batch["cancelled"]:
            password = self.ask_password(path.name, wrong=state["reason"] == "bad_password")
            if password:
                batch["plan"].appendleft((path, state["output"], password))
                GLib.idle_add(self._start_next)
                return False
            self._set_state(path, FAILED, "mot de passe")
            batch["failed"].append((path, state["error"]))
            self.log(state["error"], "error")
        else:
            message = state["error"]
            if not message:
                message = crash_message(code, list(state["stderr"]), RUN_LOG)
            self._set_state(path, FAILED)
            batch["failed"].append((path, message))
            self.log(message, "error")
            kept = state["workdir"]  # kept on purpose by the pipeline
            if not kept and state.get("active_workdir") and Path(state["active_workdir"]).is_dir():
                kept = state["active_workdir"]  # left by a pipeline that died
            if kept:
                self.log(f"Fichiers intermédiaires conservés pour diagnostic : {kept}")
        batch["finished"] += 1
        if batch["cancelled"]:
            self._batch_finished()
        else:
            self._start_next()
        return False

    @staticmethod
    def _summary_of(result, with_llm):
        parts = [ocr_core.plural(int(result.get("pages") or 0), "page"),
                 ocr_core.plural(int(result.get("characters") or 0), "caractère")]
        if result.get("text_layer_pages"):
            parts.append(ocr_core.plural(int(result["text_layer_pages"]), "page reprise", "pages reprises")
                         + " du texte du PDF")
        if with_llm:
            parts.append(ocr_core.plural(int(result["corrections"] or 0), "correction LLM", "corrections LLM"))
        removed = []
        if result.get("footers"):
            removed.append(ocr_core.plural(int(result["footers"]), "en-tête ou pied de page",
                                           "en-têtes ou pieds de page"))
        if result.get("page_numbers"):
            removed.append(ocr_core.plural(int(result["page_numbers"]), "numéro de page", "numéros de page"))
        text = ", ".join(parts)
        if removed:
            text += " ; retirés : " + " et ".join(removed)
        return text + "."

    def _batch_finished(self):
        batch = self.batch
        self.batch = None
        self.run_state = None
        self._stop_server()
        batch["log_file"].close()
        self.spinner.stop()
        elapsed = format_duration(time.monotonic() - batch["started"])
        self.elapsed_label.set_text(elapsed)
        succeeded, failed = batch["succeeded"], batch["failed"]
        for path, _output, _password in batch["plan"]:
            self._set_state(path, WAITING)  # not started (cancelled before)
        if batch["cancelled"]:
            self.stage_label.set_text("Annulé.")
        elif failed and not succeeded:
            self.stage_label.set_text("Échec.")
        elif failed:
            self.stage_label.set_text(f"Terminé : {len(succeeded)} sur {batch['count']} converti"
                                      f"{'s' if len(succeeded) > 1 else ''}.")
        else:
            self.stage_label.set_text("Terminé.")
            self.progress.set_fraction(1)
            self.progress.set_text("100 %")
        if batch["count"] > 1 and not batch["cancelled"]:
            self.log(f"{ocr_core.plural(len(succeeded), 'document converti', 'documents convertis')}"
                     + (f", {ocr_core.plural(len(failed), 'échec')}" if failed else "") + f" en {elapsed}.",
                     "warning" if failed else "success")
        if failed:
            self.log(f"Journal technique complet : {RUN_LOG}")
        # Buttons first: they must be right behind any dialog.
        self._update_buttons()
        if not batch["cancelled"] and not self.is_active():
            if failed:
                title = "Conversion terminée avec des erreurs" if succeeded else "La conversion a échoué"
            else:
                title = "Conversion terminée"
            self.notify(title, f"{ocr_core.plural(len(succeeded), 'document converti', 'documents convertis')}"
                        f" en {elapsed}" + (f", {ocr_core.plural(len(failed), 'échec')}" if failed else "") + ".")
        if failed:
            if len(failed) == 1 and batch["count"] == 1:
                self.inform("La conversion a échoué", failed[0][1], error=True)
            else:
                details = "\n".join(f"• {path.name} : {message.splitlines()[0]}" for path, message in failed[:10])
                self.inform(f"{len(failed)} document{'s' if len(failed) > 1 else ''} sur {batch['count']} "
                            f"non converti{'s' if len(failed) > 1 else ''}", details, error=True)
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
        if not self.running or self.batch["cancelled"]:
            return
        self.batch["cancelled"] = True
        self.stage_label.set_text("Annulation…")
        self.log("Annulation demandée…", "warning")
        if self.process is None or self.run_state is None or self.run_state["finished"]:
            return
        self.run_state["cancelling"] = True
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
        if not self.ask("Une conversion est en cours", "L'interrompre et fermer OCR ?", "_Interrompre et fermer"):
            return True
        process, state = self.process, self.run_state
        self.batch["cancelled"] = True
        if process is not None:
            self._signal(signal.SIGTERM)
            try:
                process.wait(timeout=CLOSE_WAIT_S)
            except subprocess.TimeoutExpired:
                self._signal(signal.SIGKILL)
                process.wait()
            if process.returncode != 0 and state is not None:
                self._remove_abandoned_workdir(state)
        self.process = self.run_state = None  # the window is closing: ignore the late events
        return False

    @staticmethod
    def _open(path):
        if path is not None:
            subprocess.Popen(["xdg-open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, env=ORIGINAL_ENVIRONMENT)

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
        if self.closed:
            return False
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
            others = len(checked.commits) - 15
            changes += f"\n…et {others} {'autres' if others > 1 else 'autre'}."
        if not self.ask(f"Nouvelle version disponible : {APP_VERSION} → {target}",
                        f"Changements :\n{changes}\n\nInstaller cette mise à jour ?", "_Installer"):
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
        if self.closed:
            return False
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
                    "_Redémarrer"):
            self.restart()
        return False

    def restart(self):
        if self.running:
            return
        os.execve(sys.executable, [sys.executable, str(ROOT / "ocr_app.py")], ORIGINAL_ENVIRONMENT)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    GLib.set_prgname("ocr")
    GLib.set_application_name(APP_NAME)
    Gdk.set_program_class(APP_NAME)
    window = OcrWindow(initial_files=[a for a in argv if not a.startswith("-")])
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
