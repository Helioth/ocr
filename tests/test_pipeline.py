"""End-to-end tests of ocr_pipeline.py with fake tools, PaddleOCR and Ollama."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakes import FakeOllama, fake_env, make_fake_tools  # noqa: E402

PIPELINE = ROOT / "ocr_pipeline.py"
PAGES = [
    ["Directive", "Les règles de l'lA s'appliquent (art. 12).", "1", "C2-Standard-C2-02"],
    ["Suite du texte avec intclligence.", "2", "C2-Standard-C2-02"],
]


class PipelineTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.bin, self.modules = make_fake_tools(self.folder / "fake", sys.executable)
        self.cache = self.folder / "cache"
        self.pdf = self.folder / "Mon document.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 fake")
        self.output = self.folder / "Mon document.txt"

    def run_pipeline(self, *args, ollama=None, wait=True, pages=PAGES, **env):
        environment = fake_env(self.bin, self.modules, self.cache, ollama.url if ollama else None,
                               FAKE_PAGES=len(pages), FAKE_PAGE_TEXTS=json.dumps(pages), **env)
        command = [sys.executable, str(PIPELINE), str(self.pdf), *args]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=environment, cwd=ROOT, start_new_session=True)
        if not wait:
            return process
        out, err = process.communicate(timeout=60)
        return process.returncode, [json.loads(line) for line in out.decode().splitlines()], err.decode()

    def workdirs(self):
        root = self.cache / "ocr" / "work"
        return list(root.iterdir()) if root.is_dir() else []

    def test_without_llm(self):
        code, events, err = self.run_pipeline("--no-llm")
        self.assertEqual(code, 0, err)
        done = events[-1]
        self.assertEqual(done["type"], "done")
        self.assertEqual(Path(done["output"]), self.output)
        self.assertEqual(self.output.read_text(encoding="utf-8"),
                         "Directive\n\nLes règles de l'lA s'appliquent (art. 12).\n\n\n"
                         "Suite du texte avec intclligence.\n")
        self.assertEqual((done["pages"], done["footers"], done["page_numbers"], done["corrections"]), (2, 2, 2, 0))
        fractions = [e["fraction"] for e in events if e["type"] == "progress"]
        self.assertEqual(fractions, sorted(fractions))
        self.assertEqual(fractions[-1], 1.0)
        stages = [e["number"] for e in events if e["type"] == "stage"]
        self.assertEqual(stages, [1, 2, 3, 4, 5])
        self.assertEqual(self.workdirs(), [], "the work folder must be removed after a success")
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name.endswith(".part")], [])

    def test_with_llm_corrections(self):
        answers = [
            json.dumps({"corrections": [{"find": "l'lA", "replace": "l'IA"},
                                        {"find": "art. 12", "replace": "art. 13"},
                                        {"find": "règles", "replace": "règle"}]}),
            "```json\n" + json.dumps({"corrections": [{"find": "intclligence", "replace": "intelligence"}]}) + "\n```",
        ]
        with FakeOllama(responses=answers) as ollama:
            code, events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama)
            requests = ollama.requests
        self.assertEqual(code, 0, err)
        text = self.output.read_text(encoding="utf-8")
        self.assertIn("l'IA", text)
        self.assertIn("art. 12", text, "a correction that changes a number must be rejected")
        self.assertIn("règles", text, "a correct word must not be replaced")
        self.assertTrue(any(e.get("message", "").startswith("Dictionnaires : fr_CH, en_US") for e in events))
        self.assertIn("proposition écartée (modifierait un mot correct) : 'règles' → 'règle'", err)
        self.assertIn("intelligence", text)
        self.assertEqual(events[-1]["corrections"], 2)
        self.assertEqual(len(requests), 2)
        for request in requests:
            self.assertEqual(request["model"], "gemma3:4b")
            self.assertFalse(request["stream"])
            self.assertFalse(request["think"])
            self.assertEqual(request["options"]["temperature"], 0)
            self.assertIn("corrections", request["format"]["properties"])
        self.assertEqual(requests[0]["options"]["num_ctx"], requests[1]["options"]["num_ctx"])
        self.assertTrue(requests[0]["prompt"].endswith("Directive\n\nLes règles de l'lA s'appliquent (art. 12).\n"))
        stages = [e["number"] for e in events if e["type"] == "stage"]
        self.assertEqual(stages, [1, 2, 3, 4, 5, 6])

    def test_word_known_in_english_only_is_not_an_error(self):
        answer = json.dumps({"corrections": [{"find": "workflow", "replace": "flux"}]})
        pages = [["Le workflow d'ouverture"]]
        with FakeOllama(responses=[answer]) as ollama:
            code, _events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama, pages=pages)
        self.assertEqual(code, 0, err)
        self.assertIn("workflow", self.output.read_text(encoding="utf-8"))

    def test_without_dictionaries(self):
        answer = json.dumps({"corrections": [{"find": "règles", "replace": "règle"}]})
        with FakeOllama(responses=[answer]) as ollama:
            code, events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama,
                                                  FAKE_ENCHANT_MISSING="fr_CH,fr_FR,fr")
        self.assertEqual(code, 0, err)
        self.assertTrue(any("Dictionnaires indisponibles" in e.get("message", "") for e in events))
        self.assertIn("Les règle de", self.output.read_text(encoding="utf-8"))

    def test_model_name_without_tag(self):
        with FakeOllama(models=["mistral:latest"]) as ollama:
            code, events, err = self.run_pipeline("--model", "mistral", ollama=ollama)
            self.assertEqual(code, 0, err)
            self.assertEqual(ollama.requests[0]["model"], "mistral:latest")

    def test_unusable_answer_keeps_text(self):
        with FakeOllama(responses=["je ne sais pas"]) as ollama:
            code, events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama)
        self.assertEqual(code, 0, err)
        warnings = [e["message"] for e in events if e.get("level") == "warning"]
        self.assertEqual(len(warnings), 2)
        self.assertIn("inutilisable", warnings[0])
        self.assertIn("intclligence", self.output.read_text(encoding="utf-8"))

    def test_ollama_error_stops_llm_but_keeps_document(self):
        with FakeOllama(responses=[(500, "model requires more system memory")]) as ollama:
            code, events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama)
            self.assertEqual(len(ollama.requests), 1, "after a failure the next pages are not sent")
        self.assertEqual(code, 0, err)
        warnings = [e["message"] for e in events if e.get("level") == "warning"]
        self.assertTrue(any("more system memory" in w for w in warnings))
        self.assertTrue(self.output.is_file())

    def test_think_option_refused_is_retried_without(self):
        answers = [(400, 'registry.ollama.ai/library/x does not support thinking ("think" option)'),
                   '{"corrections": []}']
        with FakeOllama(responses=answers) as ollama:
            code, _events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama)
            self.assertEqual(code, 0, err)
            self.assertIn("think", ollama.requests[0])
            self.assertNotIn("think", ollama.requests[1])

    def test_missing_model_and_unreachable_ollama(self):
        with FakeOllama(models=["autre:1b"]) as ollama:
            code, events, _ = self.run_pipeline("--model", "gemma3:4b", ollama=ollama)
        self.assertEqual(code, 1)
        self.assertIn("n'est pas installé", events[-1]["message"])
        code, events, _ = self.run_pipeline("--model", "gemma3:4b")
        self.assertEqual(code, 1)
        self.assertIn("Ollama injoignable", events[-1]["message"])
        self.assertFalse(self.output.exists())

    def test_existing_output_requires_overwrite(self):
        self.output.write_text("ancien", encoding="utf-8")
        code, events, _ = self.run_pipeline("--no-llm")
        self.assertEqual(code, 1)
        self.assertIn("existe déjà", events[-1]["message"])
        self.assertEqual(self.output.read_text(encoding="utf-8"), "ancien")
        code, _events, err = self.run_pipeline("--no-llm", "--overwrite")
        self.assertEqual(code, 0, err)
        self.assertIn("Directive", self.output.read_text(encoding="utf-8"))

    def test_output_cannot_be_the_input(self):
        code, events, _ = self.run_pipeline("--no-llm", "--output", str(self.pdf))
        self.assertEqual(code, 1)
        self.assertIn("PDF lui-même", events[-1]["message"])

    def test_invalid_pdf_and_missing_file(self):
        self.pdf.write_bytes(b"not a pdf")
        code, events, _ = self.run_pipeline("--no-llm")
        self.assertEqual(code, 1)
        self.assertIn("pdfinfo", events[-1]["message"])
        self.pdf.unlink()
        code, events, _ = self.run_pipeline("--no-llm")
        self.assertIn("introuvable", events[-1]["message"])

    def test_tool_failure_keeps_workdir_and_reports_output(self):
        code, events, _ = self.run_pipeline("--no-llm", FAKE_OCRMYPDF_FAIL=1)
        self.assertEqual(code, 1)
        error = events[-1]
        self.assertEqual(error["type"], "error")
        self.assertIn("OCRmyPDF a échoué", error["message"])
        self.assertIn("PriorOcrFoundError", error["message"])
        self.assertTrue(Path(error["workdir"]).is_dir())
        self.assertFalse(self.output.exists())

    def test_blank_page_is_reported_not_fatal(self):
        code, events, err = self.run_pipeline("--no-llm", pages=[["Page utile"], []])
        self.assertEqual(code, 0, err)
        self.assertTrue(any("aucun texte" in e.get("message", "") for e in events))
        self.assertEqual(self.output.read_text(encoding="utf-8"), "Page utile\n")

    def test_no_text_at_all_is_an_error(self):
        code, events, _ = self.run_pipeline("--no-llm", pages=[[], []])
        self.assertEqual(code, 1)
        self.assertIn("Aucun texte", events[-1]["message"])

    def test_cancellation(self):
        process = self.run_pipeline("--no-llm", wait=False, FAKE_OCRMYPDF_SLEEP=30)
        deadline = time.monotonic() + 20
        while not self.workdirs() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(self.workdirs(), "the pipeline did not start")
        started = time.monotonic()
        os.killpg(process.pid, signal.SIGTERM)
        out, _err = process.communicate(timeout=20)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(process.returncode, 130)
        self.assertEqual(json.loads(out.decode().splitlines()[-1])["type"], "cancelled")
        self.assertEqual(self.workdirs(), [], "a cancelled run must not leave its work folder")
        self.assertFalse(self.output.exists())

    def wait_for_file(self, name, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if any((folder / name).exists() for folder in self.workdirs()):
                return True
            time.sleep(0.05)
        return False

    def assert_cancelled_quickly(self, process):
        started = time.monotonic()
        os.killpg(process.pid, signal.SIGTERM)
        out, _err = process.communicate(timeout=20)
        self.assertLess(time.monotonic() - started, 3, "the cancellation must not wait for the step to end")
        self.assertEqual(process.returncode, 130)
        self.assertEqual(json.loads(out.decode().splitlines()[-1])["type"], "cancelled")
        self.assertEqual(self.workdirs(), [], "a cancelled run must not leave its work folder")
        self.assertFalse(self.output.exists())

    def test_cancellation_during_paddleocr(self):
        # The fake PaddleOCR, like Paddle, replaces the SIGTERM handler on
        # import and spends 30 s per page: the pipeline must still stop at
        # once and clean up.
        process = self.run_pipeline("--no-llm", wait=False, FAKE_PADDLE_SLEEP=30)
        self.assertTrue(self.wait_for_file("page-0002.png"), "the pipeline did not reach PaddleOCR")
        time.sleep(1.0)
        self.assert_cancelled_quickly(process)

    def test_cancellation_during_llm(self):
        with FakeOllama(delay=30) as ollama:
            process = self.run_pipeline("--model", "gemma3:4b", ollama=ollama, wait=False)
            self.assertTrue(self.wait_for_file("page-0002.txt"), "the pipeline did not reach the LLM step")
            time.sleep(1.0)
            self.assert_cancelled_quickly(process)

    def test_truncated_ollama_answer_keeps_document(self):
        with FakeOllama(responses=[FakeOllama.TRUNCATED]) as ollama:
            code, events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama)
            self.assertEqual(len(ollama.requests), 1)
        self.assertEqual(code, 0, err)
        warnings = [e["message"] for e in events if e.get("level") == "warning"]
        self.assertTrue(any("incomplète" in w for w in warnings), warnings)
        self.assertIn("intclligence", self.output.read_text(encoding="utf-8"))

    def test_output_path_is_a_folder(self):
        self.output.mkdir()
        code, events, _ = self.run_pipeline("--no-llm", "--overwrite")
        self.assertEqual(code, 1)
        self.assertIn("n'est pas un fichier", events[-1]["message"])
        self.assertEqual(self.workdirs(), [], "nothing must start")

    def test_ocrmypdf_temporary_files_stay_in_the_work_folder(self):
        record = self.folder / "tmpdir.txt"
        code, _events, err = self.run_pipeline("--no-llm", FAKE_TMPDIR_RECORD=record)
        self.assertEqual(code, 0, err)
        self.assertTrue(Path(record.read_text()).is_relative_to(self.cache / "ocr" / "work"))
        self.assertEqual(self.workdirs(), [])

    def test_cancel_during_the_final_write_keeps_the_result(self):
        # SIGTERM arrives while the text file is being written: "done" must
        # still be reported (the file exists), then the cancellation.
        script = (
            "import os, signal, sys\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "import ocr_pipeline\n"
            "original = ocr_pipeline.write_atomically\n"
            "def write(path, text):\n"
            "    os.kill(os.getpid(), signal.SIGTERM)\n"
            "    original(path, text)\n"
            "ocr_pipeline.write_atomically = write\n"
            f"sys.exit(ocr_pipeline.main([{str(self.pdf)!r}, '--no-llm']))\n"
        )
        environment = fake_env(self.bin, self.modules, self.cache, None,
                               FAKE_PAGES=len(PAGES), FAKE_PAGE_TEXTS=json.dumps(PAGES))
        result = subprocess.run([sys.executable, "-c", script], capture_output=True, env=environment,
                                cwd=ROOT, timeout=60)
        kinds = [json.loads(line)["type"] for line in result.stdout.decode().splitlines()]
        self.assertEqual(kinds[-2:], ["done", "cancelled"], result.stderr.decode())
        self.assertEqual(result.returncode, 130)
        self.assertTrue(self.output.is_file())
        self.assertEqual(self.workdirs(), [])

    def test_bad_arguments(self):
        code, events, err = self.run_pipeline()  # neither --model nor --no-llm
        self.assertEqual(code, 2)
        self.assertEqual(events, [])
        self.assertIn("--model", err)

    def test_old_workdirs_are_pruned(self):
        old = self.cache / "ocr" / "work" / "20200101-000000-old"
        old.mkdir(parents=True)
        os.utime(old, (time.time() - 10 * 86400,) * 2)
        recent = self.cache / "ocr" / "work" / "recent"
        recent.mkdir()
        code, _events, err = self.run_pipeline("--no-llm")
        self.assertEqual(code, 0, err)
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())


if __name__ == "__main__":
    unittest.main()
