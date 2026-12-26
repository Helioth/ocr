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
from fakes import FakeOllama, fake_env, make_fake_tools, synthetic_scan  # noqa: E402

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
        # The journal shows the text removed as headers and footers.
        messages = [e["message"] for e in events if e["type"] == "log"]
        self.assertIn("Text removed: “1” (pages 1, 2); “C2-Standard-C2-02” (pages 1, 2).", messages)
        self.assertEqual(done["removed"], [{"page": 1, "text": "1", "kind": "number"},
                                           {"page": 1, "text": "C2-Standard-C2-02", "kind": "running"},
                                           {"page": 2, "text": "2", "kind": "number"},
                                           {"page": 2, "text": "C2-Standard-C2-02", "kind": "running"}])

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
        self.assertTrue(any(e.get("message", "").startswith("Dictionaries: fr_CH, en_US") for e in events))
        self.assertIn("suggestion refused (would change a correct word): 'règles' → 'règle'", err)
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

    def test_language_of_the_document(self):
        english = [["This policy applies to all the employees of the company and to their guests."]]
        misspelled = json.dumps(["maison", "personnel"])
        cases = (((), english, "Language of the document: English (detected).", "Dictionaries: en_US, en_GB, fr_CH"),
                 ((), None, "Language of the document: French (detected).", "Dictionaries: fr_CH, en_US"),
                 (("--language", "fr"), english, None, "Dictionaries: fr_CH, en_US"),
                 (("--language", "en"), [["Invoice 2026-114"]], None, "Dictionaries: en_US, en_GB, fr_CH"))
        for options, pages, detected, dictionaries in cases:
            with self.subTest(options=options, detected=detected), FakeOllama(responses=['{"corrections": []}'] * 2) as ollama:
                code, events, err = self.run_pipeline("--model", "gemma3:4b", "--overwrite", *options, ollama=ollama,
                                                      FAKE_MISSPELLED=misspelled, **({"pages": pages} if pages else {}))
                self.assertEqual(code, 0, err)
                messages = [e.get("message", "") for e in events]
                self.assertEqual([m for m in messages if m.startswith("Language")], [detected] if detected else [])
                self.assertTrue(any(m.startswith(dictionaries + " (") for m in messages), messages)

    def test_word_known_in_english_only_is_not_an_error(self):
        answer = json.dumps({"corrections": [{"find": "workflow", "replace": "flux"}]})
        pages = [["Le workflow d'ouverture"]]
        with FakeOllama(responses=[answer]) as ollama:
            code, events, err = self.run_pipeline("--model", "gemma3:4b", ollama=ollama, pages=pages)
            self.assertEqual(ollama.requests, [], "a page without unknown word is not sent to the model")
        self.assertEqual(code, 0, err)
        self.assertIn("workflow", self.output.read_text(encoding="utf-8"))
        self.assertTrue(any("no suspicious word" in e.get("message", "") for e in events))

    def test_accent_misread_is_repaired_without_llm(self):
        # The fake dictionaries know every word but these: “lièu” has one known
        # form, “lieu”; “dü” two, “du” and “dû” (left as it is).
        misspelled = ({"lièu", "dü"} | ocr_core.accent_variants("lièu") | ocr_core.accent_variants("dü")
                      | ocr_core.confusion_variants("lièu") | ocr_core.confusion_variants("dü")) - {"lieu", "du", "dû"}
        code, events, err = self.run_pipeline("--no-llm", pages=[["Au lièu de la réunion, il est dü."]],
                                              FAKE_MISSPELLED=json.dumps(sorted(misspelled)))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.output.read_text(encoding="utf-8"), "Au lieu de la réunion, il est dü.\n")
        self.assertTrue(any("word corrected (accent or letter misread, checked in the dictionaries): lièu → lieu"
                            in e.get("message", "") for e in events))

    def test_page_turned_by_mistake_is_read_upright(self):
        # The orientation classifier may turn an upright page that has little
        # text; read upside down, it gives noise.  A turned page is also read
        # as it is, and the reading with more letters read with confidence wins.
        pages = [["Chiffres clés", "Le tableau ci-dessous compare les dossiers."]]
        for orientation, note in (("wrong", "read upright (it reads better so than turned by 180°)"),
                                  ("right", "page turned by 180°, set upright")):
            with self.subTest(orientation):
                code, events, err = self.run_pipeline("--no-llm", "--overwrite", pages=pages,
                                                      FAKE_ORIENTATION=orientation)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.output.read_text(encoding="utf-8"),
                                 "Chiffres clés\nLe tableau ci-dessous compare les dossiers.\n")
                messages = [e.get("message", "") for e in events]
                self.assertTrue(any(note in m for m in messages), messages)

    def test_page_rightly_turned_is_read_once(self):
        # A turned reading of many characters read with confidence is right:
        # the page is not read a second time (a document scanned sideways
        # would cost twice the time).  A short turned reading is checked.
        log = self.folder / "predict.log"
        long_page = [["Procès-verbal de la séance du comité de direction du 12 mars 2026",
                      "Le comité approuve les comptes de l'exercice et le budget de l'année suivante."]]
        for pages, calls in ((long_page, 1), ([["Chiffres clés", "Le tableau compare les dossiers."]], 2)):
            with self.subTest(calls=calls):
                log.unlink(missing_ok=True)
                code, events, err = self.run_pipeline("--no-llm", "--overwrite", pages=pages,
                                                      FAKE_ORIENTATION="right", FAKE_PREDICT_LOG=log)
                self.assertEqual(code, 0, err)
                self.assertEqual(len(log.read_text().splitlines()), calls)
                self.assertTrue(any("page turned by 180°, set upright" in e.get("message", "") for e in events))

    def test_very_noisy_page_is_cleaned_before_the_reading(self):
        # A badly damaged scan (150 DPI, grain, specks, JPEG 30) goes through a
        # 3 × 3 median filter before PaddleOCR, and the journal says so; an
        # ordinary scan is read as it is.
        log = self.folder / "predict.log"
        for name, scan, cleaned in (("noisy", dict(dpi=150, fade=0.48, noise=14, quality=30, specks=0.004), True),
                                    ("ordinary", dict(fade=0.1, noise=4, quality=80), False)):
            with self.subTest(name):
                image = self.folder / f"{name}.png"
                synthetic_scan(**scan).save(image)
                log.unlink(missing_ok=True)
                code, events, err = self.run_pipeline("--no-llm", "--overwrite", pages=[["Le texte de la page."]],
                                                      FAKE_PDFTOPPM_IMAGE=image, FAKE_PREDICT_LOG=log)
                self.assertEqual(code, 0, err)
                messages = [e.get("message", "") for e in events if e["type"] == "log"]
                notes = [m for m in messages if "median filter" in m]
                read = log.read_text().split()[0]
                if cleaned:
                    self.assertEqual(len(notes), 1, messages)
                    self.assertRegex(notes[0], r"^Page 1/1 read in .*; very noisy image \(grain \d+\.\d, "
                                               r"\d+\.\d isolated dots per 10,000 pixels\), cleaned beforehand "
                                               r"by a 3 × 3 median filter\.$")
                    self.assertTrue(read.endswith("-median.ppm"), read)
                else:
                    self.assertEqual(notes, [])
                    self.assertFalse(read.endswith("-median.ppm"), read)
                self.assertEqual(self.workdirs(), [])

    def test_numbered_list_with_a_gap(self):
        # “3.” missing: its place is read again; here the fake page image
        # cannot be opened, which must not cost the document.  The gap is
        # reported.
        pages = [["Règlement", "1. La salle est louée.", "2. Les demandes vont au greffe.",
                  "La location suit l'ordre des demandes.", "4. Le tarif est fixé."]]
        code, events, err = self.run_pipeline("--no-llm", pages=pages)
        self.assertEqual(code, 0, err)
        self.assertIn("4. Le tarif est fixé.", self.output.read_text(encoding="utf-8"))
        warnings = [e["message"] for e in events if e.get("level") == "warning"]
        self.assertIn("Page 1: the numbered list skips “3.” (number perhaps lost by the OCR); "
                      "check this passage.", warnings)
        self.assertIn("second reading of the numbers failed", err)
        self.assertEqual(self.workdirs(), [])
        # The count of page numbers removed stays a number (up to 1.1.2 it
        # took the text of this warning, and the interface failed on it).
        done = events[-1]
        self.assertEqual(done["type"], "done")
        self.assertEqual(done["page_numbers"], 0)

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
        self.assertTrue(any("Dictionaries not available" in w and "step skipped" in w for w in warnings), warnings)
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
        self.assertIn("unusable", warnings[0])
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
        self.assertIn("is not installed", events[-1]["message"])
        code, events, _ = self.run_pipeline("--model", "gemma3:4b")
        self.assertEqual(code, 1)
        self.assertIn("Ollama cannot be reached", events[-1]["message"])
        self.assertFalse(self.output.exists())

    def test_existing_output_requires_overwrite(self):
        self.output.write_text("ancien", encoding="utf-8")
        code, events, _ = self.run_pipeline("--no-llm")
        self.assertEqual(code, 1)
        self.assertIn("already exists", events[-1]["message"])
        self.assertEqual(self.output.read_text(encoding="utf-8"), "ancien")
        code, _events, err = self.run_pipeline("--no-llm", "--overwrite")
        self.assertEqual(code, 0, err)
        self.assertIn("Directive", self.output.read_text(encoding="utf-8"))

    def test_output_cannot_be_the_input(self):
        code, events, _ = self.run_pipeline("--no-llm", "--output", str(self.pdf))
        self.assertEqual(code, 1)
        self.assertIn("document itself", events[-1]["message"])

    def test_invalid_pdf_and_missing_file(self):
        self.pdf.write_bytes(b"not a pdf")
        code, events, _ = self.run_pipeline("--no-llm")
        self.assertEqual(code, 1)
        self.assertIn("is neither a PDF nor an image", events[-1]["message"])
        self.pdf.unlink()
        code, events, _ = self.run_pipeline("--no-llm")
        self.assertIn("File not found", events[-1]["message"])

    def test_tool_failure_keeps_workdir_and_reports_output(self):
        code, events, _ = self.run_pipeline("--no-llm", FAKE_PDFTOPPM_FAIL=2)
        self.assertEqual(code, 1)
        error = events[-1]
        self.assertEqual(error["type"], "error")
        self.assertIn("pdftoppm (page 2) failed", error["message"])
        self.assertIn("fake failure", error["message"])
        self.assertTrue(Path(error["workdir"]).is_dir())
        self.assertTrue((Path(error["workdir"]) / "page-0001.json").is_file(), "page 1 is there for diagnosis")
        self.assertFalse((Path(error["workdir"]) / "page-0001.ppm").exists(), "page images are deleted once read")
        self.assertFalse(self.output.exists())

    def test_empty_work_folder_is_not_kept(self):
        # Nothing to diagnose when the first step fails: no folder left behind.
        code, events, _ = self.run_pipeline("--no-llm", FAKE_PDFTOPPM_FAIL=1)
        self.assertEqual(code, 1)
        self.assertIn("pdftoppm (page 1) failed", events[-1]["message"])
        self.assertIsNone(events[-1]["workdir"])
        self.assertEqual(self.workdirs(), [])

    def test_blank_page_is_reported_not_fatal(self):
        code, events, err = self.run_pipeline("--no-llm", pages=[["Page utile"], []])
        self.assertEqual(code, 0, err)
        self.assertTrue(any("no text recognised" in e.get("message", "") for e in events))
        self.assertEqual(self.output.read_text(encoding="utf-8"),
                         "=== Page 1/2 ===\n\nPage utile\n\n=== Page 2/2 ===\n")

    def test_no_text_at_all_is_an_error(self):
        code, events, _ = self.run_pipeline("--no-llm", pages=[[], []])
        self.assertEqual(code, 1)
        self.assertIn("No text was recognised", events[-1]["message"])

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
        self.assertTrue(any("Incomplete" in w for w in warnings), warnings)
        self.assertIn("intclligence", self.output.read_text(encoding="utf-8"))

    def test_output_path_is_a_folder(self):
        self.output.mkdir()
        code, events, _ = self.run_pipeline("--no-llm", "--overwrite")
        self.assertEqual(code, 1)
        self.assertIn("is not a file", events[-1]["message"])
        self.assertEqual(self.workdirs(), [], "nothing must start")

    def test_paddleocr_settings(self):
        # Measured on the bench: page orientation on, detection on 1920 px with
        # lower thresholds (1.1.1: list numbers kept); document unwarping and
        # per-line orientation lose text (audit A10).
        record = self.folder / "paddle.json"
        code, _events, err = self.run_pipeline("--no-llm", FAKE_PADDLE_ARGS=record)
        self.assertEqual(code, 0, err)
        settings = json.loads(record.read_text())
        self.assertEqual(settings, {"use_doc_orientation_classify": True, "use_doc_unwarping": False,
                                    "use_textline_orientation": False, "text_det_limit_type": "max",
                                    "text_det_limit_side_len": 1920, "text_det_thresh": 0.2,
                                    "text_det_box_thresh": 0.45, "lang": "fr"})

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
        self.assertIn("LLM correction: none", [e.get("message") for e in events])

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

    def serve(self, jobs, *args, close=True, **env):
        """``ocr_pipeline.py --serve``: the documents are sent one per line on its input."""
        environment = fake_env(self.bin, self.modules, self.cache, None,
                               FAKE_PAGES=len(PAGES), FAKE_PAGE_TEXTS=json.dumps(PAGES), **env)
        process = subprocess.Popen([sys.executable, str(PIPELINE), "--serve", "--no-llm", *args],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=environment, cwd=ROOT, start_new_session=True)
        for job in jobs:
            process.stdin.write((json.dumps(job) + "\n").encode())
        process.stdin.flush()
        if close:  # end of the input: the process ends after the last document
            process.stdin.close()
            process.stdin = None
        return process

    def test_serve_keeps_paddleocr_loaded(self):
        # The GUI sends the documents of a batch to one process: PaddleOCR is
        # loaded once, each document ends with an "idle" event.
        second = self.folder / "Deuxième.pdf"
        second.write_bytes(b"%PDF-1.4 fake")
        self.output.write_text("ancien")
        jobs = [{"input": str(self.pdf), "output": str(self.folder / "un.txt")},
                {"input": str(self.folder / "absent.pdf"), "output": None},
                {"input": str(second), "output": str(self.output), "overwrite": True, "password": None}]
        process = self.serve(jobs)
        out, err = process.communicate(timeout=60)
        self.assertEqual(process.returncode, 0, err.decode())
        events = [json.loads(line) for line in out.decode().splitlines()]
        messages = [e.get("message", "") for e in events]
        self.assertEqual(sum(1 for m in messages if m.startswith("Loading PaddleOCR")), 1)
        self.assertEqual([e["type"] for e in events if e["type"] in ("file", "done", "error", "idle")],
                         ["file", "done", "idle", "file", "error", "idle", "file", "done", "idle"])
        self.assertIn("Directive", (self.folder / "un.txt").read_text(encoding="utf-8"))
        self.assertIn("Suite du texte", self.output.read_text(encoding="utf-8"))
        # A password travels in the request, never on the command line.
        process = self.serve([{"input": str(self.pdf), "output": str(self.folder / "deux.txt"),
                               "password": "secret"}], FAKE_PASSWORD="secret")
        out, err = process.communicate(timeout=60)
        self.assertEqual(process.returncode, 0, err.decode())
        self.assertTrue((self.folder / "deux.txt").is_file())

    def test_serve_cancellation(self):
        process = self.serve([{"input": str(self.pdf), "output": str(self.folder / "un.txt")}], close=False,
                             FAKE_PADDLE_SLEEP="30")
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and not any((self.cache / "ocr" / "work").glob("*/")):
            time.sleep(0.05)
        time.sleep(0.5)
        os.killpg(process.pid, signal.SIGTERM)
        out, _err = process.communicate(timeout=20)
        self.assertEqual(process.returncode, 130)
        self.assertEqual(json.loads(out.decode().splitlines()[-1]), {"type": "cancelled"})
        self.assertFalse((self.folder / "un.txt").exists())
        self.assertEqual(self.workdirs(), [])

    def test_readable_output_for_a_person(self):
        code, out, err = self.run_files(str(self.pdf), "--human")
        self.assertEqual(code, 0, err)
        self.assertNotIn('"type"', out)
        self.assertIn("Step 2/4: Recognising the text (PaddleOCR)", out)
        self.assertRegex(out, rf"Done in \d+ s → {re.escape(str(self.output))} \(2 pages, \d+ characters\)")
        self.pdf.write_bytes(b"pas un PDF")
        code, out, _err = self.run_files(str(self.pdf), "--human", "--overwrite")
        self.assertEqual(code, 1)
        self.assertIn("Failed: Mon document.pdf is neither a PDF nor an image", out)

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
        self.assertTrue(any("earlier OCR" in e.get("message", "") for e in events))

    def test_scanned_page_with_a_text_layer_is_read_by_the_ocr(self):
        # A scan stamped by a software, or carrying a copier's invisible
        # OCR: the text layer is partial or of unknown quality.
        stamp = ["COPIE CONFORME - 12.03.2026", "COPIE CONFORME - 12.03.2026"]
        record = self.folder / "paddle.json"
        code, events, err = self.run_pipeline(FAKE_TEXT_LAYER=json.dumps(stamp), FAKE_SCANNED_PAGES="[1, 2]",
                                              FAKE_PADDLE_ARGS=record)
        self.assertEqual(code, 0, err)
        self.assertTrue(record.exists(), "the pages are read by PaddleOCR")
        text = self.output.read_text(encoding="utf-8")
        self.assertIn("Les règles de l'lA s'appliquent", text)
        self.assertNotIn("COPIE CONFORME", text)
        self.assertEqual(events[-1]["text_layer_pages"], 0)
        warnings = [e["message"] for e in events if e.get("level") == "warning"]
        for n in (1, 2):
            self.assertTrue(any(w.startswith(f"Page {n}: full-page image whose embedded text differs from the "
                                             "reading of the OCR") for w in warnings), warnings)
        # Page by page: a digital page keeps its exact text, the scanned one is read.
        layer = ["Rapport annuel 2025\nLe texte exact de la première page.", "COPIE CONFORME"]
        code, events, err = self.run_pipeline("--overwrite", FAKE_TEXT_LAYER=json.dumps(layer),
                                              FAKE_SCANNED_PAGES="[2]")
        self.assertEqual(code, 0, err)
        text = self.output.read_text(encoding="utf-8")
        self.assertIn("Le texte exact de la première page.", text)
        self.assertIn("Suite du texte avec", text)
        self.assertNotIn("COPIE CONFORME", text)
        self.assertEqual(events[-1]["text_layer_pages"], 1)
        self.assertTrue(any("(page 1)" in e.get("message", "") for e in events))
        # "use" takes the text layer all the same, with a warning.
        code, events, err = self.run_pipeline("--overwrite", "--text-layer", "use",
                                              FAKE_TEXT_LAYER=json.dumps(stamp), FAKE_SCANNED_PAGES="[1, 2]")
        self.assertEqual(code, 0, err)
        self.assertIn("COPIE CONFORME", self.output.read_text(encoding="utf-8"))
        self.assertTrue(any("only the embedded text is used" in e["message"]
                            for e in events if e.get("level") == "warning"))

    def test_digital_page_on_a_background_image_keeps_its_text(self):
        # A letter drawn on a full-page letterhead image: its text layer agrees
        # with the OCR reading of the page, and is kept (exact).  A stamp on a
        # scan does not agree: the reading is kept.
        layer = ["COPIE CONFORME - 12.03.2026", "Suite du texte avec intclligence."]
        code, events, err = self.run_pipeline(FAKE_TEXT_LAYER=json.dumps(layer), FAKE_SCANNED_PAGES="[1, 2]")
        self.assertEqual(code, 0, err)
        messages = [e["message"] for e in events if e["type"] == "log"]
        self.assertIn("Page 2: embedded text used as it is: it agrees at 100% with the reading of the OCR "
                      "(digital page drawn on a background image).", messages)
        warnings = [m for e in events if e.get("level") == "warning" for m in [e["message"]]]
        self.assertTrue(any(w.startswith("Page 1: full-page image whose embedded text differs") for w in warnings))
        self.assertFalse(any(w.startswith("Page 2 :") for w in warnings), warnings)
        self.assertEqual(events[-1]["text_layer_pages"], 1)
        text = self.output.read_text(encoding="utf-8")
        self.assertIn("Les règles de l'lA s'appliquent", text)
        self.assertNotIn("COPIE CONFORME", text)

    def test_output_folder_that_does_not_exist(self):
        # --output-dir names a folder to fill: it is created.  --output into a
        # missing folder says so, instead of “lecture seule ?”.
        target = self.folder / "nouveau" / "sous-dossier"
        code, events, err = self.run_pipeline("--no-llm", "--output-dir", str(target))
        self.assertEqual(code, 0, err)
        self.assertIn("Directive", (target / "Mon document.txt").read_text(encoding="utf-8"))
        missing = self.folder / "absent" / "texte.txt"
        code, events, err = self.run_pipeline("--no-llm", "--output", str(missing))
        self.assertEqual(code, 1)
        self.assertIn(f"The folder {missing.parent} does not exist", events[-1]["message"])
        self.assertNotIn("lecture seule", events[-1]["message"])

    def test_short_digital_page_uses_its_text_layer(self):
        # A digital page with little text (no full-page image) is not a scan:
        # PaddleOCR is not loaded for it.
        record = self.folder / "paddle.json"
        code, events, err = self.run_pipeline(FAKE_TEXT_LAYER=json.dumps(["Annexe 3"]), FAKE_PADDLE_ARGS=record,
                                              pages=[["Annexe 3"]])
        self.assertEqual(code, 0, err)
        self.assertFalse(record.exists())
        self.assertIn("Annexe 3", self.output.read_text(encoding="utf-8"))

    def test_password_protected_pdf(self):
        code, events, err = self.run_pipeline(FAKE_PASSWORD="secret")
        self.assertEqual(code, 1)
        self.assertIn("protected by an opening password", events[-1]["message"])
        # The French message replaces poppler's: its raw line is not printed.
        self.assertNotIn("Command Line Error", err)
        code, events, err = self.run_pipeline("--password", "faux", FAKE_PASSWORD="secret")
        self.assertIn("Wrong password", events[-1]["message"])
        self.assertNotIn("Command Line Error", err)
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
        self.assertIn("JPEG image: Scan.jpg — 1 page", out)

    def test_noisy_image_is_cleaned_at_its_own_resolution(self):
        # The page copy of an image file has lost its resolution: it is read
        # from the file.  A damaged scan at 150 DPI is brought to 300 DPI and
        # filtered, not taken for a 75 DPI page (its size on an A4 page).
        image = self.folder / "Scan.png"
        synthetic_scan(native=True, dpi=150, fade=0.48, noise=14, quality=30, specks=0.004).save(image, dpi=(150, 150))
        log = self.folder / "predict.log"
        code, out, err = self.run_files(str(image), "--json", pages=[["Texte de l'image scannée."]],
                                        FAKE_PREDICT_LOG=log)
        self.assertEqual(code, 0, err)
        read, _classifier, size = log.read_text().split()
        self.assertRegex(read, r"page-0001-median\.p[gp]m$")  # grey: PGM
        self.assertEqual(size, "1240x1754")
        self.assertIn("3 × 3 median filter", out)

    def test_sixteen_bit_image_is_scaled_not_clipped(self):
        # 16-bit grey scan: paper 65535, ink 6000.  Clipped to 8 bits, every
        # pixel would be white (blank page, then “aucun texte reconnu”).
        import ocr_pipeline
        from PIL import Image, ImageDraw
        page = Image.new("I", (200, 100), 65535)
        ImageDraw.Draw(page).rectangle([20, 20, 120, 60], fill=6000)
        page.convert("I;16").save(self.folder / "Scan16.tif")
        work = self.folder / "work"
        work.mkdir()
        [converted] = ocr_pipeline.image_pages(self.folder / "Scan16.tif", work)
        with Image.open(converted) as grey:
            self.assertEqual(grey.mode, "L")
            self.assertEqual((grey.getpixel((5, 5)), grey.getpixel((50, 40))), (255, round(6000 * 255 / 65535)))
        # Float and 32-bit images are scaled by the range that holds them.
        for mode, paper in (("F", 1.0), ("I", 65535)):
            image = Image.new(mode, (4, 4), paper)
            image.putpixel((1, 1), 0)
            self.assertEqual(ocr_pipeline.eight_bit_grey(image).getextrema(), (0, 255), mode)


class LostListNumberTest(unittest.TestCase):
    """Second reading, at full resolution, of the place of a lost list number."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def raw(self, number_three=None):
        texts = ["1.", "La salle est louée.", "2.", "Les demandes vont au greffe.", "La location suit l'ordre.",
                 "4.", "Le tarif est fixé."]
        boxes = [[300, 500, 340, 540], [500, 500, 880, 540], [300, 620, 340, 660], [500, 620, 1060, 660],
                 [500, 740, 980, 780], [300, 860, 340, 900], [500, 860, 860, 900]]
        if number_three:
            texts.append(number_three)
            boxes.append([300, 740, 320, 780])
        polys = [[[a, b], [c, b], [c, d], [a, d]] for a, b, c, d in boxes]
        return {"texts": texts, "scores": [0.99] * len(texts), "boxes": boxes, "polys": polys, "angle": 0,
                "width": 1240, "height": 1754}

    def recover(self, raw, answer):
        import ocr_layout
        import ocr_pipeline
        from PIL import Image
        calls = []

        def page_image(number):
            path = self.work / f"page-{number}.png"
            Image.new("L", (raw["width"], raw["height"]), 255).save(path)
            return path

        def predict(path, **options):
            with Image.open(path) as crop:
                calls.append((crop.size, options))
                height = crop.size[1]
            # “3.” where the other numbers are (x 300-340 on the page), half-way down the place,
            # in the frame of the enlarged crop
            return [{"rec_texts": [answer], "rec_scores": [0.97],
                     "rec_boxes": [[120, height // 2 - 40, 200, height // 2 + 40]], "rec_polys": None}]

        pages, _texts = ocr_core.build_pages([raw])
        areas = ocr_layout.lost_number_areas(pages)
        found = ocr_pipeline.recover_list_numbers(areas, [raw], page_image, predict, self.work)
        return found, calls, ocr_core.build_pages([raw])

    def test_lost_number_is_read_again(self):
        raw = self.raw()
        found, calls, (pages, texts) = self.recover(raw, "3.")
        self.assertEqual(found, [(1, "3.")])
        [(size, options)] = calls
        self.assertEqual(options, {"use_doc_orientation_classify": False})
        self.assertEqual(raw["recovered"], ["3."])
        self.assertEqual([line for line in texts[0].splitlines() if line][1:4],
                         ["2. Les demandes vont au greffe.", "3. La location suit l'ordre.", "4. Le tarif est fixé."])
        self.assertEqual(list(self.work.iterdir()), [], "page image and crop deleted")

    def test_number_read_without_its_sign_is_completed(self):
        raw = self.raw(number_three="3")
        found, _calls, (_pages, texts) = self.recover(raw, "3.")
        self.assertEqual(found, [(1, "3.")])
        self.assertEqual(raw["texts"].count("3."), 1)
        self.assertNotIn("3", raw["texts"])
        self.assertIn("3. La location suit l'ordre.", texts[0])

    def test_other_readings_are_ignored(self):
        for answer in ("5.", "3)", "La", "8"):
            raw = self.raw()
            found, _calls, _result = self.recover(raw, answer)
            self.assertEqual(found, [], answer)
            self.assertNotIn("recovered", raw)


class NoiseTest(unittest.TestCase):
    """Measure of the noise of a page image, which decides the median filter."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def measure(self, image, dpi=300):
        import ocr_pipeline
        path = self.folder / "page.png"
        image.save(path)
        grain, specks = ocr_pipeline.page_noise(path, dpi)
        return grain, specks, ocr_pipeline.noisy_page(grain, specks)

    def test_pages_filtered_or_not(self):
        import ocr_pipeline
        for name, scan, noisy in (
                ("clean", {}, False),
                ("light scan", dict(fade=0.1, noise=4, quality=80), False),
                ("show-through, JPEG 40", dict(dpi=200, fade=0.2, noise=6, quality=40, bleed=0.25), False),
                ("black and white, clean", dict(fade=0.1, noise=6, binary=True), False),
                ("badly damaged, 150 DPI", dict(dpi=150, fade=0.48, noise=14, quality=30, specks=0.004), True),
                ("photocopy with specks", dict(fade=0.1, noise=6, binary=True, specks=0.004), True)):
            with self.subTest(name):
                grain, specks, decided = self.measure(synthetic_scan(**scan))
                self.assertEqual(decided, noisy, (grain, specks))
        grain, specks, _ = self.measure(synthetic_scan(fade=0.1, noise=6, binary=True, specks=0.004))
        self.assertGreaterEqual(specks, ocr_pipeline.SPECKLED_PAGE)  # the specks decide, not the grain alone
        grain, specks, _ = self.measure(synthetic_scan(dpi=150, fade=0.48, noise=14, quality=30))
        self.assertGreaterEqual(grain, ocr_pipeline.NOISY_PAGE)  # the grain decides, without specks

    def test_image_at_its_own_resolution(self):
        # The image file of a 150 DPI scan is measured as pdftoppm renders it at 300 DPI.
        scan = dict(dpi=150, fade=0.35, noise=12, quality=30)
        rendered = self.measure(synthetic_scan(**scan))
        native = self.measure(synthetic_scan(native=True, **scan), dpi=150)
        self.assertAlmostEqual(native[0], rendered[0], delta=0.1 * rendered[0])
        self.assertEqual(native[2], rendered[2])

    def test_resolution_of_an_image_file(self):
        import ocr_pipeline
        from PIL import Image
        page = Image.new("L", (1240, 1754), 255)
        page.save(self.folder / "stated.png", dpi=(150, 150))
        self.assertAlmostEqual(ocr_pipeline.image_dpi(self.folder / "stated.png"), 150, delta=0.5)
        page.save(self.folder / "unstated.png")  # an A4 page of this size: 150 DPI
        self.assertAlmostEqual(ocr_pipeline.image_dpi(self.folder / "unstated.png"), 150, delta=0.5)
        Image.new("L", (2480, 3508), 255).save(self.folder / "two.tif", save_all=True, dpi=(200, 200),
                                                append_images=[Image.new("L", (1240, 1754), 255)])
        self.assertAlmostEqual(ocr_pipeline.image_dpi(self.folder / "two.tif", 2), 200, delta=0.5)
        self.assertAlmostEqual(ocr_pipeline.image_dpi(self.folder / "two.tif", 5), 200, delta=0.5)  # no such frame
        Image.new("L", (2480, 3508), 255).save(self.folder / "plain.tif", save_all=True,
                                                append_images=[Image.new("L", (1240, 1754), 255)])
        self.assertAlmostEqual(ocr_pipeline.image_dpi(self.folder / "plain.tif", 2), 150, delta=0.5)

    def test_median_filter(self):
        import ocr_pipeline
        from PIL import Image
        path = self.folder / "page-0001.ppm"
        synthetic_scan(fade=0.1, noise=6, binary=True, specks=0.004).convert("RGB").save(path)
        cleaned = ocr_pipeline.median_filtered(path)
        self.assertEqual(cleaned.name, "page-0001-median.ppm")
        with Image.open(cleaned) as image:
            self.assertEqual(image.size, (1240, 1754))
        _grain, specks = ocr_pipeline.page_noise(cleaned)
        self.assertLess(specks, 1.0)
        # An image below 250 DPI is brought to 300 DPI first.
        synthetic_scan(dpi=150, native=True).save(path)
        with Image.open(ocr_pipeline.median_filtered(path, dpi=150)) as image:
            self.assertEqual(image.size, (1240, 1754))


if __name__ == "__main__":
    unittest.main()
