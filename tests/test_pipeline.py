"""End-to-end tests of ocr_pipeline.py with fake tools, PaddleOCR and Ollama."""

import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT))

import ocr_core  # noqa: E402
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
        if "--human" not in args:
            command.append("--json")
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
                         "=== Page 1/2 ===\n\nDirective\nLes règles de l'lA s'appliquent (art. 12).\n\n"
                         "=== Page 2/2 ===\n\nSuite du texte avec intclligence.\n")
        self.assertEqual((done["pages"], done["footers"], done["page_numbers"], done["corrections"]), (2, 2, 2, 0))
        fractions = [e["fraction"] for e in events if e["type"] == "progress"]
        self.assertEqual(fractions, sorted(fractions))
        self.assertEqual(fractions[-1], 1.0)
        stages = [e["number"] for e in events if e["type"] == "stage"]
        self.assertEqual(stages, [1, 2, 3, 4])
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
        # Only the words unknown to the dictionaries and their passages are sent.
        self.assertIn("Mots à examiner : « l'lA »", requests[0]["prompt"])
        excerpts = requests[0]["prompt"].split("Extraits du document :")[1]
        self.assertIn("Les règles de l'lA s'appliquent (art. 12).", excerpts)
        self.assertNotIn("intclligence", excerpts)
        self.assertIn("Mots à examiner : « intclligence »", requests[1]["prompt"])
        self.assertNotIn("Risk", requests[0]["prompt"], "the prompt is not tied to one field")
        stages = [e["number"] for e in events if e["type"] == "stage"]
        self.assertEqual(stages, [1, 2, 3, 4, 5])

    def test_word_known_in_english_only_is_not_an_error(self):
        answer = json.dumps({"corrections": [{"find": "workflow", "replace": "flux"}]})
        pages = [["Le workflow d'ouverture"]]
        with FakeOllama(responses=[answer]) as ollama:
            code, events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama, pages=pages)
            self.assertEqual(ollama.requests, [], "a page without unknown word is not sent to the model")
        self.assertEqual(code, 0, err)
        self.assertIn("workflow", self.output.read_text(encoding="utf-8"))
        self.assertTrue(any("aucun mot suspect" in e.get("message", "") for e in events))

    def test_accent_misread_is_repaired_without_llm(self):
        # The fake dictionaries know every word but these: « lièu » has one known
        # form, « lieu »; « dü » two, « du » and « dû » (left as it is).
        misspelled = ({"lièu", "dü"} | ocr_core.accent_variants("lièu") | ocr_core.accent_variants("dü")) - {
            "lieu", "du", "dû"}
        code, events, err = self.run_pipeline("--no-llm", pages=[["Au lièu de la réunion, il est dü."]],
                                              FAKE_MISSPELLED=json.dumps(sorted(misspelled)))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "Au lieu de la réunion, il est dü.\n")
        self.assertTrue(any("accent corrigé : lièu → lieu" in e.get("message", "") for e in events))

    def test_without_dictionaries(self):
        # Without dictionaries the suspicious words cannot be found: the LLM
        # step is skipped (1.0.x sent the whole page and accepted any edit).
        answer = json.dumps({"corrections": [{"find": "règles", "replace": "règle"}]})
        with FakeOllama(responses=[answer]) as ollama:
            code, events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama,
                                                  FAKE_ENCHANT_MISSING="fr_CH,fr_FR,fr")
            self.assertEqual(ollama.requests, [])
        self.assertEqual(code, 0, err)
        warnings = [e["message"] for e in events if e.get("level") == "warning"]
        self.assertTrue(any("Dictionnaires indisponibles" in w and "étape sautée" in w for w in warnings), warnings)
        self.assertIn("Les règles de", self.output.read_text(encoding="utf-8"))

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
        self.assertIn("document lui-même", events[-1]["message"])

    def test_invalid_pdf_and_missing_file(self):
        self.pdf.write_bytes(b"not a pdf")
        code, events, _ = self.run_pipeline("--no-llm")
        self.assertEqual(code, 1)
        self.assertIn("n'est ni un PDF ni une image", events[-1]["message"])
        self.pdf.unlink()
        code, events, _ = self.run_pipeline("--no-llm")
        self.assertIn("introuvable", events[-1]["message"])

    def test_tool_failure_keeps_workdir_and_reports_output(self):
        code, events, _ = self.run_pipeline("--no-llm", FAKE_PDFTOPPM_FAIL=2)
        self.assertEqual(code, 1)
        error = events[-1]
        self.assertEqual(error["type"], "error")
        self.assertIn("pdftoppm (page 2) a échoué", error["message"])
        self.assertIn("fake failure", error["message"])
        self.assertTrue(Path(error["workdir"]).is_dir())
        self.assertTrue((Path(error["workdir"]) / "page-0001.json").is_file(), "page 1 is there for diagnosis")
        self.assertFalse((Path(error["workdir"]) / "page-0001.ppm").exists(), "page images are deleted once read")
        self.assertFalse(self.output.exists())

    def test_empty_work_folder_is_not_kept(self):
        # Nothing to diagnose when the first step fails: no folder left behind.
        code, events, _ = self.run_pipeline("--no-llm", FAKE_PDFTOPPM_FAIL=1)
        self.assertEqual(code, 1)
        self.assertIn("pdftoppm (page 1) a échoué", events[-1]["message"])
        self.assertIsNone(events[-1]["workdir"])
        self.assertEqual(self.workdirs(), [])

    def test_blank_page_is_reported_not_fatal(self):
        code, events, err = self.run_pipeline("--no-llm", pages=[["Page utile"], []])
        self.assertEqual(code, 0, err)
        self.assertTrue(any("aucun texte" in e.get("message", "") for e in events))
        self.assertEqual(self.output.read_text(encoding="utf-8"),
                         "=== Page 1/2 ===\n\nPage utile\n\n=== Page 2/2 ===\n")

    def test_no_text_at_all_is_an_error(self):
        code, events, _ = self.run_pipeline("--no-llm", pages=[[], []])
        self.assertEqual(code, 1)
        self.assertIn("Aucun texte", events[-1]["message"])

    def test_cancellation(self):
        process = self.run_pipeline("--no-llm", wait=False, FAKE_PDFTOPPM_SLEEP=30)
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
        self.assertTrue(self.wait_for_file("page-0001.ppm"), "the pipeline did not reach PaddleOCR")
        time.sleep(1.0)
        self.assert_cancelled_quickly(process)

    def test_cancellation_during_llm(self):
        with FakeOllama(delay=30) as ollama:
            process = self.run_pipeline("--model", "gemma3:4b", ollama=ollama, wait=False)
            self.assertTrue(self.wait_for_file("page-0002.json"), "the pipeline did not reach the LLM step")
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

    def test_paddleocr_settings(self):
        # Measured on the bench: page orientation on, detection on 1920 px;
        # document unwarping and per-line orientation lose text (audit A10).
        record = self.folder / "paddle.json"
        code, _events, err = self.run_pipeline("--no-llm", FAKE_PADDLE_ARGS=record)
        self.assertEqual(code, 0, err)
        settings = json.loads(record.read_text())
        self.assertEqual(settings, {"use_doc_orientation_classify": True, "use_doc_unwarping": False,
                                    "use_textline_orientation": False, "text_det_limit_type": "max",
                                    "text_det_limit_side_len": 1920, "lang": "fr"})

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
        code, events, err = self.run_pipeline("--model", "x", "--no-llm")
        self.assertEqual(code, 2)
        self.assertEqual(events, [])
        self.assertIn("--model", err)
        code, events, err = self.run_pipeline(str(self.pdf), "--output", str(self.output))
        self.assertEqual(code, 2)
        self.assertIn("--output-dir", err)

    def test_no_llm_by_default(self):
        with FakeOllama() as ollama:
            code, events, err = self.run_pipeline(ollama=ollama)
            self.assertEqual(ollama.requests, [])
        self.assertEqual(code, 0, err)
        self.assertIn("Correction LLM : aucune", [e.get("message") for e in events])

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

    # -- 1.1.0: several files, output folder, formats, text layer, images ---------

    def run_files(self, *args, pages=PAGES, **env):
        environment = fake_env(self.bin, self.modules, self.cache, None,
                               FAKE_PAGES=len(pages), FAKE_PAGE_TEXTS=json.dumps(pages), **env)
        result = subprocess.run([sys.executable, str(PIPELINE), *args], capture_output=True, env=environment,
                                cwd=ROOT, timeout=60)
        return result.returncode, result.stdout.decode(), result.stderr.decode()

    def test_several_files_and_output_folder(self):
        second = self.folder / "Deuxième.pdf"
        second.write_bytes(b"%PDF-1.4 fake")
        broken = self.folder / "cassé.pdf"
        broken.write_bytes(b"rien")
        target = self.folder / "textes"
        target.mkdir()
        code, out, err = self.run_files(str(self.pdf), str(broken), str(second), "--output-dir", str(target),
                                        "--json")
        self.assertEqual(code, 1, err)  # one file failed, the others are converted
        events = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([e["index"] for e in events if e["type"] == "file"], [1, 2, 3])
        self.assertEqual(sorted(p.name for p in target.iterdir()), ["Deuxième.txt", "Mon document.txt"])
        self.assertEqual(events[-1], {"type": "summary", "total": 3, "succeeded": 2, "failed": 1})
        self.assertEqual(sum(1 for e in events if e["type"] == "error"), 1)
        self.assertFalse(self.output.exists())

    def test_readable_output_for_a_person(self):
        code, out, err = self.run_files(str(self.pdf), "--human")
        self.assertEqual(code, 0, err)
        self.assertNotIn('"type"', out)
        self.assertIn("Étape 2/4 : Reconnaissance du texte (PaddleOCR)", out)
        self.assertRegex(out, rf"Terminé en \d+ s → {re.escape(str(self.output))} \(2 pages, \d+ caractères\)")
        self.pdf.write_bytes(b"pas un PDF")
        code, out, _err = self.run_files(str(self.pdf), "--human", "--overwrite")
        self.assertEqual(code, 1)
        self.assertIn("Échec : Mon document.pdf n'est ni un PDF ni une image", out)

    def test_markdown_and_page_markers(self):
        pages = [["Titre", "Poste      Montant", "Loyer      1'200"], ["Fin du texte."]]
        code, _events, err = self.run_pipeline("--markdown", pages=pages)
        self.assertEqual(code, 0, err)
        markdown = (self.folder / "Mon document.md").read_text(encoding="utf-8")
        self.assertTrue(markdown.startswith("*Page 1/2*\n\n"), markdown)
        self.assertIn("---\n\n*Page 2/2*\n\nFin du texte.\n", markdown)
        code, _events, err = self.run_pipeline("--page-marker", "formfeed")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.output.read_text(encoding="utf-8").count("\f"), 1)
        code, _events, err = self.run_pipeline("--page-marker", "none", "--overwrite")
        self.assertEqual(code, 0, err)
        self.assertNotIn("Page", self.output.read_text(encoding="utf-8"))

    def test_text_layer_of_a_digital_pdf_is_used(self):
        layer = ["Rapport annuel 2025\nLe texte exact de ce PDF numérique, sans OCR.", "Deuxième page du rapport, texte exact."]
        record = self.folder / "paddle.json"
        code, events, err = self.run_pipeline(FAKE_TEXT_LAYER=json.dumps(layer), FAKE_PADDLE_ARGS=record)
        self.assertEqual(code, 0, err)
        self.assertFalse(record.exists(), "PaddleOCR is not even loaded")
        text = self.output.read_text(encoding="utf-8")
        self.assertIn("Le texte exact de ce PDF numérique, sans OCR.", text)
        self.assertEqual(events[-1]["text_layer_pages"], 2)
        # ... unless the user asks for the OCR,
        code, events, err = self.run_pipeline("--text-layer", "ignore", "--overwrite",
                                              FAKE_TEXT_LAYER=json.dumps(layer), FAKE_PADDLE_ARGS=record)
        self.assertEqual(code, 0, err)
        self.assertIn("Directive", self.output.read_text(encoding="utf-8"))
        # ... or the text comes from an earlier OCR (unknown quality).
        record.unlink()
        code, events, err = self.run_pipeline("--overwrite", FAKE_TEXT_LAYER=json.dumps(layer),
                                              FAKE_TEXT_LAYER_OCR=1, FAKE_PADDLE_ARGS=record)
        self.assertEqual(code, 0, err)
        self.assertTrue(record.exists())
        self.assertTrue(any("OCR précédent" in e.get("message", "") for e in events))

    def test_password_protected_pdf(self):
        code, events, _ = self.run_pipeline(FAKE_PASSWORD="secret")
        self.assertEqual(code, 1)
        self.assertIn("protégé par un mot de passe d'ouverture", events[-1]["message"])
        code, events, _ = self.run_pipeline("--password", "faux", FAKE_PASSWORD="secret")
        self.assertIn("Mot de passe incorrect", events[-1]["message"])
        code, _events, err = self.run_pipeline("--password", "secret", FAKE_PASSWORD="secret")
        self.assertEqual(code, 0, err)
        self.assertIn("Directive", self.output.read_text(encoding="utf-8"))

    def test_password_is_not_used_when_the_pdf_opens_without(self):
        # An owner password only (copy or modification forbidden): poppler
        # opens the PDF without password but refuses a user password given
        # for another file of the same command.
        code, _events, err = self.run_pipeline(FAKE_OWNER_ONLY="1")
        self.assertEqual(code, 0, err)
        code, _events, err = self.run_pipeline("--password", "secret", "--overwrite", FAKE_OWNER_ONLY="1")
        self.assertEqual(code, 0, err)
        self.assertIn("Directive", self.output.read_text(encoding="utf-8"))

    def test_image_input(self):
        from PIL import Image
        image = self.folder / "Scan.jpg"
        Image.new("L", (40, 60), 255).save(image)
        code, out, err = self.run_files(str(image), "--json", pages=[["Texte de l'image scannée."]])
        self.assertEqual(code, 0, err)
        self.assertEqual((self.folder / "Scan.txt").read_text(encoding="utf-8"), "Texte de l'image scannée.\n")
        self.assertIn("Image JPEG : Scan.jpg — 1 page", out)

if __name__ == "__main__":
    unittest.main()
