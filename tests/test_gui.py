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
    import gi

    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk

    import ocr_app
    import ocr_update


def pump(condition, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        if condition():
            return True
        time.sleep(0.01)
    return False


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
        self.argv_file = self.folder / "argv.json"
        ocr_app.SETTINGS_FILE.unlink(missing_ok=True)
        self.ollama = FakeOllama(models=["qwen3:0.6b", "gemma3:4b", "llama3.2:3b"]).__enter__()
        self.addCleanup(self.ollama.__exit__, None, None, None)
        self.env = mock.patch.dict(os.environ, {"OLLAMA_HOST": self.ollama.url, "FAKE_MODE": "success",
                                                "FAKE_ARGV_FILE": str(self.argv_file)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.questions, self.messages = [], []
        self.answer = True

    def window(self, pdf=None):
        window = ocr_app.OcrWindow(initial_pdf=pdf)
        window.ask = lambda title, text, label: (self.questions.append((title, text, label)), self.answer)[1]
        window.inform = lambda title, text, error=False: self.messages.append((title, text, error))
        window.show_all()
        self.addCleanup(window.destroy)
        self.assertTrue(pump(lambda: window.model_combo.get_active_id() not in (None,)
                             and window.model_combo.get_sensitive()), "models not loaded")
        return window

    def log_text(self, window):
        buffer = window.log_buffer
        return buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), False)

    def test_models_and_default_choice(self):
        window = self.window()
        ids = [row[1] for row in window.model_combo.get_model()]
        self.assertEqual(ids, ["gemma3:4b", "llama3.2:3b", "qwen3:0.6b", ocr_app.NO_MODEL_ID])
        self.assertEqual(window.selected_model(), "gemma3:4b")
        self.assertFalse(window.start_button.get_sensitive(), "no PDF selected yet")

    def test_ollama_unreachable_offers_no_llm_only(self):
        with mock.patch.dict(os.environ, {"OLLAMA_HOST": "http://127.0.0.1:9"}):
            window = self.window(self.pdf)
        self.assertEqual([row[1] for row in window.model_combo.get_model()], [ocr_app.NO_MODEL_ID])
        self.assertIn("injoignable", self.log_text(window))
        self.assertTrue(window.start_button.get_sensitive())

    def test_successful_run(self):
        window = self.window(self.pdf)
        self.assertEqual(window.output_label.get_text(), str(self.output))
        window.model_combo.set_active_id("llama3.2:3b")
        window.start()
        self.assertTrue(window.running)
        self.assertFalse(window.start_button.get_sensitive())
        self.assertTrue(window.cancel_button.get_sensitive())
        self.assertTrue(pump(lambda: not window.running))
        self.assertEqual(window.progress.get_fraction(), 1.0)
        self.assertEqual(window.stage_label.get_text(), "Terminé.")
        self.assertIn("Terminé", self.log_text(window))
        self.assertIn("3 correction(s) LLM", self.log_text(window))
        self.assertTrue(window.open_button.get_sensitive())
        self.assertTrue(window.start_button.get_sensitive())
        argv = json.loads(self.argv_file.read_text())
        self.assertEqual(argv, [str(self.pdf), "--output", str(self.output), "--model", "llama3.2:3b"])
        self.assertEqual(self.messages, [])
        settings = json.loads(ocr_app.SETTINGS_FILE.read_text())
        self.assertEqual(settings["last_model"], "llama3.2:3b")
        self.assertEqual(settings["last_folder"], str(self.folder))
        self.assertIn("Prétraitement OCRmyPDF", ocr_app.RUN_LOG.read_text())
        # the saved model is preselected next time
        self.assertEqual(self.window().selected_model(), "llama3.2:3b")

    def test_no_llm_option(self):
        window = self.window(self.pdf)
        window.model_combo.set_active_id(ocr_app.NO_MODEL_ID)
        window.start()
        self.assertTrue(pump(lambda: not window.running))
        self.assertEqual(json.loads(self.argv_file.read_text())[-1], "--no-llm")

    def test_existing_output_needs_confirmation(self):
        self.output.write_text("ancien")
        window = self.window(self.pdf)
        self.answer = False
        window.start()
        self.assertFalse(window.running)
        self.assertEqual(self.questions[0][2], "Remplacer")
        self.assertEqual(self.output.read_text(), "ancien")
        self.answer = True
        window.start()
        self.assertTrue(pump(lambda: not window.running))
        self.assertIn("--overwrite", json.loads(self.argv_file.read_text()))

    def test_error_is_shown(self):
        os.environ["FAKE_MODE"] = "error"
        window = self.window(self.pdf)
        window.start()
        self.assertTrue(pump(lambda: not window.running))
        self.assertEqual(window.stage_label.get_text(), "Échec.")
        self.assertEqual(self.messages[0][1], "OCRmyPDF a échoué (code 6).")
        self.assertTrue(self.messages[0][2])
        log = self.log_text(window)
        self.assertIn("/tmp/ocr-work-kept", log)
        self.assertIn("Page 2 : attention", log)
        self.assertFalse(window.open_button.get_sensitive())

    def test_crash_shows_stderr_and_keeps_the_work_folder(self):
        os.environ["FAKE_MODE"] = "crash"
        workdir = ocr_app.WORK_ROOT / f"crash-{os.getpid()}-{time.monotonic_ns()}"
        os.environ["FAKE_WORKDIR"] = str(workdir)
        self.addCleanup(os.environ.pop, "FAKE_WORKDIR", None)
        window = self.window(self.pdf)
        window.start()
        self.assertTrue(pump(lambda: not window.running))
        self.assertIn("inattendue (code 3)", self.messages[0][1])
        self.assertIn("RuntimeError: boum", self.messages[0][1])
        self.assertTrue(workdir.is_dir(), "a crashed run keeps its files for diagnosis")
        self.assertIn(str(workdir), self.log_text(window))

    def test_cancel(self):
        os.environ["FAKE_MODE"] = "slow"
        window = self.window(self.pdf)
        window.start()
        self.assertTrue(pump(lambda: window.progress.get_fraction() > 0))
        window.cancel()
        self.assertFalse(window.cancel_button.get_sensitive())
        self.assertTrue(pump(lambda: not window.running, timeout=5))
        self.assertEqual(window.stage_label.get_text(), "Annulé.")
        self.assertEqual(self.messages, [])
        self.assertFalse(self.output.exists())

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

    def test_model_list_failure_never_blocks(self):
        with mock.patch.object(ocr_app.ocr_ollama, "list_models", side_effect=RuntimeError("boum")):
            window = self.window(self.pdf)
        self.assertEqual([row[1] for row in window.model_combo.get_model()], [ocr_app.NO_MODEL_ID])
        self.assertIn("boum", self.log_text(window))
        self.assertTrue(window.start_button.get_sensitive())
        self.assertTrue(window.refresh_button.get_sensitive())

    def test_controls_disabled_while_models_load(self):
        release = threading.Event()

        def slow_list(*_args, **_kwargs):
            release.wait(10)
            return ["gemma3:4b"]

        with mock.patch.object(ocr_app.ocr_ollama, "list_models", side_effect=slow_list):
            window = ocr_app.OcrWindow(initial_pdf=self.pdf)
            self.addCleanup(window.destroy)
            window.show_all()
            pump(lambda: False, timeout=0.3)
            for widget in (window.model_combo, window.refresh_button, window.start_button):
                self.assertFalse(widget.get_sensitive())
            release.set()
            self.assertTrue(pump(lambda: not window.models_loading))
        self.assertTrue(window.model_combo.get_sensitive())
        self.assertTrue(window.start_button.get_sensitive())

    def test_forced_no_model_is_not_remembered(self):
        ocr_app.save_settings({"last_model": "llama3.2:3b"})
        with mock.patch.dict(os.environ, {"OLLAMA_HOST": "http://127.0.0.1:9"}):
            window = self.window(self.pdf)
        window.start()
        self.assertTrue(pump(lambda: not window.running))
        self.assertEqual(json.loads(ocr_app.SETTINGS_FILE.read_text())["last_model"], "llama3.2:3b")
        self.assertEqual(self.window().selected_model(), "llama3.2:3b")

    def test_written_text_counts_even_if_the_exit_is_disturbed(self):
        os.environ["FAKE_MODE"] = "done_then_fail"
        window = self.window(self.pdf)
        window.start()
        self.assertTrue(pump(lambda: not window.running))
        self.assertEqual(window.stage_label.get_text(), "Terminé.")
        self.assertEqual(self.messages, [])
        self.assertTrue(window.open_button.get_sensitive())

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
        self.assertEqual(window.stage_label.get_text(), "Annulé.")
        self.assertFalse(workdir.exists(), "the GUI must remove the folder of a killed pipeline")

    def test_output_path_is_a_folder(self):
        self.output.mkdir()
        window = self.window(self.pdf)
        window.start()
        self.assertFalse(window.running)
        self.assertIn("n'est pas un fichier", self.messages[0][1])

    def test_update_unexpected_errors_never_leave_the_window_busy(self):
        window = self.window()
        with mock.patch.object(ocr_update, "check", side_effect=RuntimeError("inattendu")):
            window.check_update()
            self.assertTrue(pump(lambda: not window.update_busy))
        self.assertIn("Erreur inattendue", self.messages[-1][1])
        self.assertTrue(window.update_button.get_sensitive())
        checked = ocr_update.UpdateCheck(branch="main", local="a", remote="b", commits=["x"], remote_version="1.1.0")
        with mock.patch.object(ocr_update, "check", return_value=checked), \
                mock.patch.object(ocr_update, "apply", side_effect=KeyError("y")):
            window.check_update()
            self.assertTrue(pump(lambda: not window.update_busy))
        self.assertIn("Erreur inattendue", self.messages[-1][1])
        self.assertTrue(window.start_button.get_sensitive() or window._current_pdf() is None)

    def test_update_installed_but_launcher_failed_still_offers_restart(self):
        window = self.window()
        checked = ocr_update.UpdateCheck(branch="main", local="a", remote="b", commits=["x"], remote_version="1.1.0")
        restarted = []
        window.restart = lambda: restarted.append(True)
        failure = ocr_update.UpdateError("install.sh : boum", code_updated=True)
        with mock.patch.object(ocr_update, "check", return_value=checked), \
                mock.patch.object(ocr_update, "apply", side_effect=failure):
            window.check_update()
            self.assertTrue(pump(lambda: not window.update_busy))
        self.assertIn("install.sh : boum", self.messages[-1][1])
        self.assertEqual(self.questions[-1][2], "Redémarrer")
        self.assertEqual(restarted, [True])
        self.assertIn("installée", window.update_status.get_text())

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
                                         commits=["1.1.0 : nouveauté"], remote_version="1.1.0")
        restarted = []
        window.restart = lambda: restarted.append(True)
        with mock.patch.object(ocr_update, "check", return_value=checked), \
                mock.patch.object(ocr_update, "apply", return_value="bbbbbbb") as apply:
            window.check_update()
            self.assertFalse(window.start_button.get_sensitive())
            self.assertTrue(pump(lambda: not window.update_busy))
        apply.assert_called_once()
        self.assertIn("→ 1.1.0", self.questions[0][0])
        self.assertIn("1.1.0 : nouveauté", self.questions[0][1])
        self.assertEqual(self.questions[1][2], "Redémarrer")
        self.assertEqual(restarted, [True])
        self.assertIn("1.1.0 installée", window.update_status.get_text())

    def test_update_declined_and_errors(self):
        window = self.window()
        checked = ocr_update.UpdateCheck(branch="main", local="a", remote="b", commits=["x"], remote_version="1.1.0")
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
        self.assertIn("Déjà à jour", window.update_status.get_text())


if __name__ == "__main__":
    unittest.main()
