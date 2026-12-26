"""GUI tests (GTK3).  Need a display: run them through run_tests.sh (Xvfb)."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from fakes import FakeOllama  # noqa: E402

DISPLAY = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
_TEMP = tempfile.TemporaryDirectory()
# Module constants of ocr_app are computed at import time: isolate them first.
os.environ.update({
    "XDG_CONFIG_HOME": str(Path(_TEMP.name) / "config"),
    "XDG_CACHE_HOME": str(Path(_TEMP.name) / "cache"),
    "OCR_PIPELINE": str(HERE / "fake_pipeline.py"),
    "OCR_PADDLE_PYTHON": sys.executable,
})

if DISPLAY:
    import ocr_app  # sets the language of GTK before importing it
    import ocr_update
    from gi.repository import GLib, Gtk

MODELS = [  # (name, parameter size, families) as Ollama describes them
    ("qwen3:0.6b", "751.63M", ["qwen3"]),
    ("gemma3:4b", "3.9B", ["gemma3", "clip"]),
    ("llama3.2:3b", "3.2B", ["llama"]),
    ("qwen2.5-coder:7b", "7.6B", ["qwen2"]),
    ("glm-ocr:latest", "891.14M", ["glm4"]),
]
TAGS = [{"name": name, "model": name, "size": 1000,
         "details": {"parameter_size": size, "families": families}} for name, size, families in MODELS]


def pump(condition, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        if condition():
            return True
        time.sleep(0.01)
    return False


class FakeDrop:
    """Selection data of a drag and drop: file URIs."""

    def __init__(self, paths):
        self.uris = [GLib.filename_to_uri(str(p), None) for p in paths]

    def get_uris(self):
        return self.uris


@unittest.skipUnless(DISPLAY, "display required (use run_tests.sh)")
class GuiTest(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        _TEMP.cleanup()

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=_TEMP.name))
        self.pdf = self.folder / "rapport annuel.pdf"
        self.pdf.write_bytes(b"%PDF-1.4")
        self.output = self.folder / "rapport annuel.txt"
        self.argv_file = self.folder / "argv.jsonl"
        ocr_app.SETTINGS_FILE.unlink(missing_ok=True)
        self.ollama = FakeOllama(tags=TAGS).__enter__()
        self.addCleanup(self.ollama.__exit__, None, None, None)
        self.env = mock.patch.dict(os.environ, {"OLLAMA_HOST": self.ollama.url, "FAKE_MODE": "success",
                                                "FAKE_ARGV_FILE": str(self.argv_file)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.questions, self.messages, self.notifications, self.passwords = [], [], [], []
        self.answer = True
        self.folder_choice = None
        self.password_answers = []

    def window(self, *files, active=False):
        window = ocr_app.OcrWindow(initial_files=files)
        window.ask = lambda title, text, label: (self.questions.append((title, text, label)), self.answer)[1]
        window.inform = lambda title, text, error=False: self.messages.append((title, text, error))
        window.notify = lambda title, body: self.notifications.append((title, body))
        window.choose_folder = lambda title: self.folder_choice
        window.ask_password = lambda name, wrong=False: (self.passwords.append((name, wrong)),
                                                         self.password_answers.pop(0)
                                                         if self.password_answers else None)[1]
        window.is_active = lambda: active
        window.show_all()
        self.addCleanup(window.destroy)
        self.assertTrue(pump(lambda: not window.models_loading), "models not loaded")
        return window

    def run_to_end(self, window):
        window.start()
        self.assertTrue(pump(lambda: not window.running))

    def log_text(self, window):
        buffer = window.log_buffer
        return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)

    def runs(self):
        """The documents sent to the pipeline: its command line and the request (see fake_pipeline)."""
        return [json.loads(line) for line in self.argv_file.read_text().splitlines()]

    def states(self, window):
        return [row[ocr_app.COL_STATE] for row in window.store]

    # -- models ----------------------------------------------------------
    def test_model_menu_order_hints_and_default(self):
        window = self.window()
        rows = [(row[0], row[1]) for row in window.model_store]
        ids = [row[0] for row in rows]
        sep = ocr_app.SEPARATOR_ID
        self.assertEqual(ids, [ocr_app.NO_MODEL_ID, sep, "gemma3:4b", "llama3.2:3b",
                               sep, "glm-ocr:latest", "qwen2.5-coder:7b", "qwen3:0.6b"])
        labels = dict(rows)
        self.assertIn("recommended", labels[ocr_app.NO_MODEL_ID])
        self.assertIn("recommended for the correction", labels["gemma3:4b"])
        self.assertIn("3.9 billion parameters", labels["gemma3:4b"])
        self.assertIn("0.8 billion parameters", labels["qwen3:0.6b"])
        self.assertIn("0.9 billion parameters", labels["glm-ocr:latest"])
        self.assertIn("general-purpose", labels["llama3.2:3b"])
        self.assertIn("made for programming", labels["qwen2.5-coder:7b"])
        self.assertIn("images", labels["glm-ocr:latest"])
        self.assertIn("very small", labels["qwen3:0.6b"])
        for name in ("glm-ocr:latest", "qwen2.5-coder:7b", "qwen3:0.6b"):
            self.assertIn("not well suited", labels[name])
        self.assertEqual(window.selected_model(), ocr_app.NO_MODEL_ID, "no correction by default (measured)")
        tooltip = window.model_combo.get_tooltip_text()
        self.assertIn("0.71 to 0.67%", tooltip)  # the measure of bench/README.md, the duration of README.md
        self.assertIn("20 to 35 s more per page sent", tooltip)
        self.assertNotIn("minute", tooltip)
        self.assertFalse(window.start_button.get_sensitive(), "no document yet")

    def test_ollama_unreachable_offers_no_llm_only(self):
        with mock.patch.dict(os.environ, {"OLLAMA_HOST": "http://127.0.0.1:9"}):
            window = self.window(self.pdf)
        self.assertEqual([row[0] for row in window.model_store], [ocr_app.NO_MODEL_ID])
        self.assertIn("cannot be reached", self.log_text(window))
        self.assertTrue(window.start_button.get_sensitive())

    def test_model_list_failure_never_blocks(self):
        with mock.patch.object(ocr_app.ocr_ollama, "list_model_details", side_effect=RuntimeError("boum")):
            window = self.window(self.pdf)
        self.assertEqual([row[0] for row in window.model_store], [ocr_app.NO_MODEL_ID])
        self.assertIn("boum", self.log_text(window))
        self.assertTrue(window.start_button.get_sensitive())
        self.assertTrue(window.refresh_button.get_sensitive())

    def test_controls_disabled_while_models_load(self):
        release = threading.Event()

        def slow_list(*_args, **_kwargs):
            release.wait(10)
            return [{"name": "gemma3:4b", "parameters": 3.9, "families": [], "size": 1}]

        with mock.patch.object(ocr_app.ocr_ollama, "list_model_details", side_effect=slow_list):
            window = ocr_app.OcrWindow(initial_files=[self.pdf])
            self.addCleanup(window.destroy)
            window.show_all()
            pump(lambda: False, timeout=0.3)
            for widget in (window.model_combo, window.refresh_button, window.start_button):
                self.assertFalse(widget.get_sensitive())
            release.set()
            self.assertTrue(pump(lambda: not window.models_loading))
        self.assertTrue(window.model_combo.get_sensitive())
        self.assertTrue(window.start_button.get_sensitive())

    def test_chosen_model_is_remembered(self):
        window = self.window(self.pdf)
        window.model_combo.set_active_id("llama3.2:3b")
        self.run_to_end(window)
        self.assertEqual(json.loads(ocr_app.SETTINGS_FILE.read_text())["last_model"], "llama3.2:3b")
        self.assertEqual(self.window().selected_model(), "llama3.2:3b")

    def test_forced_no_model_is_not_remembered(self):
        ocr_app.save_settings({"settings_version": 2, "last_model": "llama3.2:3b"})
        with mock.patch.dict(os.environ, {"OLLAMA_HOST": "http://127.0.0.1:9"}):
            window = self.window(self.pdf)
        self.run_to_end(window)
        self.assertEqual(json.loads(ocr_app.SETTINGS_FILE.read_text())["last_model"], "llama3.2:3b")
        self.assertEqual(self.window().selected_model(), "llama3.2:3b")

    def test_settings_of_1_0_forget_the_imposed_model(self):
        ocr_app.save_settings({"last_model": "gemma3:4b", "last_folder": str(self.folder)})
        window = self.window()
        self.assertEqual(window.selected_model(), ocr_app.NO_MODEL_ID)
        self.assertIn("Since version 1.1.0", self.log_text(window))
        settings = json.loads(ocr_app.SETTINGS_FILE.read_text())
        self.assertEqual(settings["settings_version"], 2)
        self.assertEqual(settings["last_folder"], str(self.folder))
        self.assertNotIn("Since version", self.log_text(self.window()), "said once")

    # -- one document ----------------------------------------------------
    def test_successful_run(self):
        window = self.window(self.pdf)
        self.assertEqual(self.states(window), ["Waiting"])
        self.assertIn(str(self.output), window.store[0][ocr_app.COL_TOOLTIP])
        self.assertFalse(window.open_button.get_sensitive(), "no text yet")
        window.model_combo.set_active_id("llama3.2:3b")
        window.start()
        self.assertTrue(window.running)
        self.assertFalse(window.start_button.get_sensitive())
        self.assertFalse(window.add_button.get_sensitive())
        self.assertTrue(window.cancel_button.get_sensitive())
        self.assertTrue(pump(lambda: not window.running))
        self.assertEqual(window.progress.get_fraction(), 1.0)
        self.assertEqual(window.stage_label.get_text(), "Done.")
        self.assertEqual(self.states(window), ["Done"])
        log = self.log_text(window)
        self.assertIn("Done in", log)
        self.assertIn("2 pages, 6 characters, 3 LLM corrections; removed: 1 header or footer "
                      "and 1 page number.", log)
        self.assertNotIn("(s)", log)
        self.assertTrue(window.open_button.get_sensitive())
        self.assertTrue(window.start_button.get_sensitive())
        [run] = self.runs()
        self.assertEqual(run["argv"], ["--serve", "--json", "--page-marker", "line", "--text-layer", "auto",
                                       "--model", "llama3.2:3b"])
        self.assertEqual((run["input"], run["output"], run["overwrite"], run["password_given"]),
                         (str(self.pdf), str(self.output), False, False))
        self.assertEqual(self.messages, [])
        self.assertEqual(self.notifications[0][0], "Conversion finished")
        self.assertRegex(self.notifications[0][1], r"^1 document converted in 00:0\d\.$")
        self.assertIn("Recognising the text", ocr_app.RUN_LOG.read_text())

    def test_no_llm_by_default(self):
        window = self.window(self.pdf)
        self.run_to_end(window)
        self.assertEqual(self.runs()[0]["argv"][-1], "--no-llm")
        self.assertNotIn("correction", self.log_text(window).split("Done in")[1])

    def test_no_notification_when_the_window_is_in_front(self):
        window = self.window(self.pdf, active=True)
        self.run_to_end(window)
        self.assertEqual(self.notifications, [])

    def test_format_markers_text_layer_and_output_folder(self):
        target = self.folder / "textes"
        target.mkdir()
        window = self.window(self.pdf)
        window.format_combo.set_active_id("md")
        window.marker_check.set_active(False)
        window.text_layer_check.set_active(False)
        window.output_folder_button.set_filename(str(target))
        window.folder_radio.set_active(True)
        self.assertTrue(pump(lambda: window.output_folder() == target))
        self.assertIn(str(target / "rapport annuel.md"), window.store[0][ocr_app.COL_TOOLTIP])
        self.run_to_end(window)
        run = self.runs()[0]
        self.assertEqual(run["output"], str(target / "rapport annuel.md"))
        for option in (["--page-marker", "none"], ["--text-layer", "ignore"], ["--markdown"]):
            self.assertIn(" ".join(option), " ".join(run["argv"]))
        self.assertTrue((target / "rapport annuel.md").is_file())
        settings = json.loads(ocr_app.SETTINGS_FILE.read_text())
        self.assertEqual((settings["markdown"], settings["page_markers"], settings["use_text_layer"],
                          settings["output_mode"], settings["output_folder"]),
                         (True, False, False, "folder", str(target)))
        again = self.window()  # the options are kept
        self.assertTrue(again.markdown())
        self.assertFalse(again.marker_check.get_active())
        self.assertEqual(again.output_folder(), target)

    def test_language_of_the_documents(self):
        window = self.window(self.pdf)
        self.assertEqual(window.language(), "auto")
        window.language_combo.set_active_id("en")
        self.run_to_end(window)
        self.assertIn("--language en", " ".join(self.runs()[0]["argv"]))
        self.assertEqual(json.loads(ocr_app.SETTINGS_FILE.read_text())["language"], "en")
        self.assertEqual(self.window().language(), "en", "the choice is kept")
        ocr_app.save_settings({"settings_version": 2, "language": "xx"})
        self.assertEqual(self.window().language(), "auto", "a language of another version")

    def test_existing_output_needs_confirmation(self):
        self.output.write_text("ancien")
        window = self.window(self.pdf)
        self.assertTrue(window.open_button.get_sensitive(), "the text of the selected document exists")
        self.answer = False
        window.start()
        self.assertFalse(window.running)
        self.assertEqual(self.questions[0][0], "The text file already exists")
        self.assertEqual(self.questions[0][2], "_Replace")
        self.assertEqual(self.output.read_text(), "ancien")
        self.answer = True
        self.run_to_end(window)
        self.assertTrue(self.runs()[0]["overwrite"])

    def test_error_is_shown_after_the_buttons_are_updated(self):
        os.environ["FAKE_MODE"] = "error"
        window = self.window(self.pdf)
        seen = []
        window.inform = lambda title, text, error=False: seen.append(
            (title, text, error, window.cancel_button.get_sensitive(), window.start_button.get_sensitive()))
        self.run_to_end(window)
        self.assertEqual(window.stage_label.get_text(), "Failed.")
        self.assertEqual(seen, [("The conversion failed", "pdftoppm (page 1) failed (status 1).", True,
                                 False, True)])
        self.assertEqual(self.states(window), ["Failed"])
        log = self.log_text(window)
        self.assertIn("/tmp/ocr-work-kept", log)
        self.assertIn("Page 2 : attention", log)
        self.assertFalse(window.open_button.get_sensitive())
        self.assertEqual(self.notifications[0][0], "The conversion failed")
        self.assertRegex(self.notifications[0][1], r"^0 documents converted in 00:0\d, 1 failed\.$")

    def test_crash_shows_stderr_and_keeps_the_work_folder(self):
        os.environ["FAKE_MODE"] = "crash"
        workdir = ocr_app.WORK_ROOT / f"crash-{os.getpid()}-{time.monotonic_ns()}"
        os.environ["FAKE_WORKDIR"] = str(workdir)
        self.addCleanup(os.environ.pop, "FAKE_WORKDIR", None)
        window = self.window(self.pdf)
        self.run_to_end(window)
        message = self.messages[0][1]
        self.assertIn("unexpectedly: exit status 3.", message)
        self.assertIn("RuntimeError: boum", message)
        # the engine's loading messages and their colour codes stay in the technical log
        self.assertNotIn("\x1b", message + self.log_text(window))
        self.assertNotIn("Creating model", message + self.log_text(window))
        self.assertIn(f"technical log: {ocr_app.RUN_LOG}", message)
        self.assertTrue(workdir.is_dir(), "a crashed run keeps its files for diagnosis")
        self.assertIn(str(workdir), self.log_text(window))

    def test_process_killed_by_the_system(self):
        os.environ["FAKE_MODE"] = "crash"
        os.environ["FAKE_KILLED"] = "1"
        self.addCleanup(os.environ.pop, "FAKE_KILLED", None)
        window = self.window(self.pdf)
        self.run_to_end(window)
        message = self.messages[0][1]
        self.assertIn("killed by the system, often for lack of memory (SIGKILL)", message)
        self.assertNotIn("code -9", message)

    def test_written_text_counts_even_if_the_exit_is_disturbed(self):
        os.environ["FAKE_MODE"] = "done_then_fail"
        window = self.window(self.pdf)
        self.run_to_end(window)
        self.assertEqual(window.stage_label.get_text(), "Done.")
        self.assertEqual(self.messages, [])
        self.assertTrue(window.open_button.get_sensitive())

    def test_output_path_is_a_folder(self):
        self.output.mkdir()
        window = self.window(self.pdf)
        window.start()
        self.assertFalse(window.running)
        self.assertIn("is not a file", self.messages[0][1])

    def test_password_is_asked_and_kept_out_of_the_command_line(self):
        os.environ["FAKE_PASSWORD"] = "s3cret"
        self.addCleanup(os.environ.pop, "FAKE_PASSWORD", None)
        self.password_answers = ["faux", "s3cret"]
        window = self.window(self.pdf)
        self.run_to_end(window)
        self.assertEqual(self.passwords, [("rapport annuel.pdf", False), ("rapport annuel.pdf", True)])
        self.assertEqual(self.states(window), ["Done"])
        self.assertEqual(self.messages, [])
        self.assertEqual([run["password_given"] for run in self.runs()], [False, True, True])
        self.assertNotIn("s3cret", self.argv_file.read_text())  # not on the command line
        self.assertNotIn("s3cret", ocr_app.RUN_LOG.read_text())

    def test_password_refused(self):
        os.environ["FAKE_PASSWORD"] = "s3cret"
        self.addCleanup(os.environ.pop, "FAKE_PASSWORD", None)
        window = self.window(self.pdf)
        self.run_to_end(window)
        self.assertEqual(self.states(window), ["Failed — password"])
        self.assertEqual(self.messages[0][1], "Protected by a password.")

    # -- several documents -----------------------------------------------
    def test_dropped_files_are_converted_one_after_the_other(self):
        second = self.folder / "lettre.png"
        second.write_bytes(b"\x89PNG\r\n\x1a\n")
        failing = self.folder / "scan echec.pdf"
        failing.write_bytes(b"%PDF-1.4")
        other = self.folder / "notes.docx"
        other.write_bytes(b"PK")
        window = self.window()
        window.on_drop(window, None, 0, 0, FakeDrop([self.pdf, second, failing, other, self.pdf]), 0, 0)
        self.assertEqual([row[ocr_app.COL_NAME] for row in window.store],
                         ["rapport annuel.pdf", "lettre.png", "scan echec.pdf"])
        self.assertIn("notes.docx", self.log_text(window))
        self.run_to_end(window)
        self.assertEqual(self.states(window), ["Done", "Done", "Failed"])
        runs = self.runs()
        self.assertEqual([run["input"] for run in runs], [str(self.pdf), str(second), str(failing)])
        # One pipeline process for the whole batch: PaddleOCR is loaded once.
        self.assertEqual(len({run["pid"] for run in runs}), 1)
        self.assertEqual(self.log_text(window).count("Loading PaddleOCR"), 1)
        self.assertTrue(self.output.is_file())
        self.assertTrue((self.folder / "lettre.txt").is_file())
        self.assertEqual(window.stage_label.get_text(), "Done: 2 of 3 converted.")
        self.assertIn("2 documents converted, 1 failed", self.log_text(window))
        self.assertEqual(self.messages[0][0], "1 of 3 documents not converted")
        self.assertIn("scan echec.pdf: pdftoppm", self.messages[0][1])
        self.assertEqual(self.notifications[0][0], "Conversion finished with errors")
        # A second run only redoes what is not converted yet.
        self.argv_file.unlink()
        failing.rename(self.folder / "scan.pdf")
        window.tree.get_selection().unselect_all()
        self.assertFalse(window.remove_button.get_sensitive())
        window.remove_selected()  # nothing selected: no effect
        self.assertEqual(len(window.store), 3)
        window.tree.get_selection().select_path(Gtk.TreePath(2))
        window.remove_selected()
        window.add_files([self.folder / "scan.pdf"])
        self.run_to_end(window)
        self.assertEqual([run["input"] for run in self.runs()], [str(self.folder / "scan.pdf")])
        window.clear_list()
        self.assertEqual(len(window.store), 0)
        self.assertFalse(window.start_button.get_sensitive())

    def test_six_documents_visible_without_scrolling(self):
        paths = []
        for k in range(8):
            paths.append(self.folder / f"scan {k}.pdf")
            paths[-1].write_bytes(b"%PDF-1.4")
        window = self.window(*paths)
        self.assertTrue(pump(lambda: window.tree.get_visible_rect().height > 0))
        row = window.tree.get_background_area(Gtk.TreePath(0), window.tree.get_column(0)).height
        self.assertGreaterEqual(window.tree.get_visible_rect().height // row, 6)
        # ... and the journal keeps room for six lines.
        line = window.log_view.create_pango_layout("Ag").get_pixel_size()[1]
        self.assertGreaterEqual(window.log_view.get_visible_rect().height // line, 6)

    def test_a_dropped_folder_adds_its_documents(self):
        (self.folder / "b.jpg").write_bytes(b"\xff\xd8\xff")
        (self.folder / "readme.txt").write_text("x")
        window = self.window()
        window.on_drop(window, None, 0, 0, FakeDrop([self.folder]), 0, 0)
        self.assertEqual([row[ocr_app.COL_NAME] for row in window.store], ["b.jpg", "rapport annuel.pdf"])

    def test_read_only_folder_offers_another_one(self):
        locked = self.folder / "protégé"
        locked.mkdir()
        pdf = locked / "relevé.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        locked.chmod(0o555)
        self.addCleanup(locked.chmod, 0o755)
        elsewhere = self.folder / "ailleurs"
        elsewhere.mkdir()
        window = self.window(pdf)
        self.answer = False
        window.start()
        self.assertFalse(window.running)
        self.assertEqual(self.questions[0][0], "Folder not writable")
        self.assertEqual(self.questions[0][2], "Choo_se another folder…")
        self.answer, self.folder_choice = True, str(elsewhere)
        self.run_to_end(window)
        self.assertTrue((elsewhere / "relevé.txt").is_file())
        self.assertEqual(self.states(window), ["Done"])
        self.assertIn("cannot be written to", self.log_text(window))

    def test_cancel_stops_the_queue(self):
        os.environ["FAKE_MODE"] = "slow"
        second = self.folder / "deux.pdf"
        second.write_bytes(b"%PDF-1.4")
        window = self.window(self.pdf, second)
        window.start()
        self.assertTrue(pump(lambda: window.progress.get_fraction() > 0))
        self.assertAlmostEqual(window.progress.get_fraction(), 0.125, places=3)
        self.assertTrue(window.stage_label.get_text().startswith("Document 1/2 — Step 2/4"))
        window.cancel()
        self.assertFalse(window.cancel_button.get_sensitive())
        self.assertTrue(pump(lambda: not window.running, timeout=5))
        self.assertEqual(window.stage_label.get_text(), "Cancelled.")
        self.assertEqual(self.states(window), ["Cancelled", "Waiting"])
        self.assertEqual(self.messages, [])
        self.assertEqual(self.notifications, [])
        self.assertFalse(self.output.exists())
        self.assertEqual(len(self.runs()), 1)

    def test_close_while_running(self):
        os.environ["FAKE_MODE"] = "slow"
        window = self.window(self.pdf)
        window.start()
        self.assertTrue(pump(lambda: window.progress.get_fraction() > 0))
        process = window.process
        self.answer = False
        self.assertTrue(window.on_delete(), "refusing must keep the window open")
        self.assertIsNone(process.poll())
        self.answer = True
        self.assertFalse(window.on_delete())
        self.assertIsNotNone(process.poll(), "the conversion must be stopped")

    def test_killed_pipeline_work_folder_is_removed(self):
        os.environ["FAKE_MODE"] = "stubborn"
        workdir = ocr_app.WORK_ROOT / f"test-{os.getpid()}-{time.monotonic_ns()}"
        os.environ["FAKE_WORKDIR"] = str(workdir)
        self.addCleanup(os.environ.pop, "FAKE_WORKDIR", None)
        window = self.window(self.pdf)
        with mock.patch.object(ocr_app, "KILL_DELAY_MS", 300):
            window.start()
            self.assertTrue(pump(lambda: workdir.is_dir() and window.progress.get_fraction() > 0))
            window.cancel()
            self.assertTrue(pump(lambda: not window.running, timeout=10))
        self.assertEqual(window.stage_label.get_text(), "Cancelled.")
        self.assertFalse(workdir.exists(), "the GUI must remove the folder of a killed pipeline")

    # -- keyboard and language ---------------------------------------------
    def test_mnemonics(self):
        window = self.window(self.pdf)
        for button in (window.add_button, window.remove_button, window.clear_button, window.start_button,
                       window.cancel_button, window.open_button, window.folder_button, window.marker_check,
                       window.text_layer_check, window.update_button):
            self.assertTrue(button.get_use_underline(), button.get_label())
        labelled = {}

        def collect(widget):
            if isinstance(widget, Gtk.Label) and widget.get_mnemonic_widget() is not None:
                labelled[widget.get_label()] = widget.get_mnemonic_widget()
            if isinstance(widget, Gtk.Container):
                widget.forall(collect)

        collect(window)
        self.assertIs(labelled["Documents to convert (_PDF or images)"], window.tree)
        self.assertIs(labelled["Output _folder"], window.beside_radio)
        self.assertIs(labelled["Forma_t"], window.format_combo)
        self.assertIs(labelled["Lan_guage"], window.language_combo)
        self.assertIs(labelled["LLM correctio_n"], window.model_combo)
        self.assertIs(labelled["_Start OCR"], window.start_button)
        keys = [label.split("_")[1][0].lower() for label in labelled]
        self.assertEqual(len(keys), 15)
        self.assertEqual(len(keys), len(set(keys)), f"two controls share a shortcut: {sorted(keys)}")

    def test_dialogs_are_in_english(self):
        self.assertEqual(GLib.dgettext("gtk30", "_Cancel"), "_Cancel", "GTK's own labels follow LANGUAGE")
        window = ocr_app.OcrWindow()  # the real dialogs, not the stand-ins of self.window()
        self.addCleanup(window.destroy)
        self.assertTrue(pump(lambda: not window.models_loading))
        labels = []

        def fake_run(dialog):
            for response in (Gtk.ResponseType.CANCEL, Gtk.ResponseType.ACCEPT, Gtk.ResponseType.CLOSE):
                button = dialog.get_widget_for_response(response)
                if button is not None:
                    labels.append(button.get_label())
            return Gtk.ResponseType.CANCEL

        with mock.patch.object(Gtk.Dialog, "run", fake_run):
            window.inform("Title", "Text", error=True)
            window.ask("Title", "Text", "_Replace")
            self.assertIsNone(window.ask_password("a.pdf"))
            self.assertEqual(window.choose_files(), [])
            self.assertIsNone(window.choose_folder("Folder"))
        self.assertEqual(labels, ["_Close", "_Cancel", "_Replace", "_Cancel", "_Open",
                                  "_Cancel", "_Add", "_Cancel", "Choo_se"])

    # -- versions and update ---------------------------------------------
    def test_update_unexpected_errors_never_leave_the_window_busy(self):
        window = self.window()
        with mock.patch.object(ocr_update, "check", side_effect=RuntimeError("unexpected")):
            window.check_update()
            self.assertTrue(pump(lambda: not window.update_busy))
        self.assertIn("Unexpected error", self.messages[-1][1])
        self.assertTrue(window.update_button.get_sensitive())
        checked = ocr_update.UpdateCheck(branch="main", local="a", remote="b", commits=["x"], remote_version="1.2.0")
        with mock.patch.object(ocr_update, "check", return_value=checked), \
                mock.patch.object(ocr_update, "apply", side_effect=KeyError("y")):
            window.check_update()
            self.assertTrue(pump(lambda: not window.update_busy))
        self.assertIn("Unexpected error", self.messages[-1][1])
        self.assertTrue(window.update_button.get_sensitive())

    def test_update_installed_but_launcher_failed_still_offers_restart(self):
        window = self.window()
        checked = ocr_update.UpdateCheck(branch="main", local="a", remote="b", commits=["x"], remote_version="1.2.0")
        restarted = []
        window.restart = lambda: restarted.append(True)
        failure = ocr_update.UpdateError("install.sh : boum", code_updated=True)
        with mock.patch.object(ocr_update, "check", return_value=checked), \
                mock.patch.object(ocr_update, "apply", side_effect=failure):
            window.check_update()
            self.assertTrue(pump(lambda: not window.update_busy))
        self.assertIn("install.sh : boum", self.messages[-1][1])
        self.assertEqual(self.questions[-1][2], "_Restart")
        self.assertEqual(restarted, [True])
        self.assertIn("installed", window.update_status.get_text())

    def test_versions_tab(self):
        window = self.window()
        self.assertIn(ocr_app.APP_VERSION, window.version_label.get_text())
        buffer = window.changelog_view.get_buffer()
        text = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)
        self.assertIn(f"{ocr_app.APP_VERSION} —", text)
        self.assertNotIn("##", text)

    def test_update_flow(self):
        window = self.window()
        checked = ocr_update.UpdateCheck(branch="main", local="a" * 40, remote="b" * 40,
                                         commits=["1.2.0: something new"], remote_version="1.2.0")
        restarted = []
        window.restart = lambda: restarted.append(True)
        with mock.patch.object(ocr_update, "check", return_value=checked), \
                mock.patch.object(ocr_update, "apply", return_value="bbbbbbb") as apply:
            window.check_update()
            self.assertFalse(window.start_button.get_sensitive())
            self.assertTrue(pump(lambda: not window.update_busy))
        apply.assert_called_once()
        self.assertIn("→ 1.2.0", self.questions[0][0])
        self.assertIn("1.2.0: something new", self.questions[0][1])
        self.assertEqual(self.questions[1][2], "_Restart")
        self.assertEqual(restarted, [True])
        self.assertIn("1.2.0 installed", window.update_status.get_text())

    def test_update_declined_and_errors(self):
        window = self.window()
        checked = ocr_update.UpdateCheck(branch="main", local="a", remote="b", commits=["x"], remote_version="1.2.0")
        self.answer = False
        with mock.patch.object(ocr_update, "check", return_value=checked), \
                mock.patch.object(ocr_update, "apply") as apply:
            window.check_update()
            self.assertTrue(pump(lambda: not window.update_busy))
        apply.assert_not_called()
        with mock.patch.object(ocr_update, "check", side_effect=ocr_update.UpdateError("hors ligne")):
            window.check_update()
            self.assertTrue(pump(lambda: not window.update_busy))
        self.assertEqual(self.messages[-1][1], "hors ligne")
        up_to_date = ocr_update.UpdateCheck(branch="main", local="a", remote="a")
        with mock.patch.object(ocr_update, "check", return_value=up_to_date):
            window.check_update()
            self.assertTrue(pump(lambda: not window.update_busy))
        self.assertIn("Already up to date", window.update_status.get_text())


if __name__ == "__main__":
    unittest.main()
