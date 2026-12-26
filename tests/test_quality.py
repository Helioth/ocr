"""Quality of the text, measured against the ground truth of the bench.

The layout (ocr_core.build_pages / ocr_layout) is run on the raw outputs of
PaddleOCR (settings of 1.1.1) frozen in tests/data/quality (strongly
degraded pages: skew, noise, stains, two columns, tables, lists, running
headers and footers, text aligned on the left only, a narrow side column,
a hanging numbered list, footnotes and a row of figures at the page
bottom; a document scanned sideways), with the dictionary verdicts frozen
too.  The
thresholds are those of bench/README.md with a margin: the test fails when
a change makes the delivered text worse, not when it differs.

With OCR_TESTS_PADDLE=1, an integration test also runs the real pipeline
(PaddleOCR, a few minutes on a CPU) on a degraded page and on the same page
upside down.  Without it, that test is skipped.
"""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "tests" / "data" / "quality"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bench"))

import ocr_core  # noqa: E402
from metrics import aggregate, page_scores, strip_page_markers  # noqa: E402

PADDLE_PYTHON = Path(os.environ.get("OCR_PADDLE_PYTHON") or Path.home() / "paddleocr" / ".venv" / "bin" / "python")


def frozen_known_words():
    data = json.loads((DATA / "dictionary.json").read_text(encoding="utf-8"))
    known = set(data["known"])
    return lambda words: {w for w in words if w in known}


def score_documents(known_words, levels=("fort", "tourne")):
    """{level: aggregate}, {(document, page): scores} of the frozen documents."""
    truth = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (DATA / "truth").glob("*.json")}
    rows, pages = {}, {}
    for folder in sorted((DATA / "raw").iterdir()):
        doc, level = folder.name.rsplit("_", 1)
        if level not in levels:
            continue
        raw = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("page-*.json"))]
        _analysed, texts = ocr_core.build_pages(raw, known_words)
        for n, text in enumerate(texts, 1):
            self_check = page_scores(truth[doc]["pages"][n - 1], text, truth[doc]["footers"][n - 1])
            rows.setdefault(level, []).append(self_check)
            pages[(folder.name, n)] = self_check
    return {level: aggregate(r) for level, r in rows.items()}, pages


class FrozenPagesTest(unittest.TestCase):
    """Strongly degraded pages, layout of the current code."""

    @classmethod
    def setUpClass(cls):
        cls.levels, cls.pages = score_documents(frozen_known_words())

    def test_characters(self):
        fort = self.levels["fort"]
        self.assertLessEqual(fort["CER"], 0.012, "1.1.1 measured 0.69 % (1.1.0: 0.78 % on A to D)")
        self.assertLessEqual(fort["WER"], 0.08, "1.1.1 measured 4.9 % (1.1.0: 5.5 % on A to D)")
        self.assertLessEqual(self.levels["tourne"]["CER"], 0.005, "1.1.1 measured 0.06 %")
        for key, scores in self.pages.items():
            self.assertLessEqual(scores["char_errors"] / scores["ref_chars"], 0.02, key)

    def test_reading_order(self):
        # Skew, two columns, address blocks, page scanned sideways: the
        # words must come in the order of the document (1.0.6: 75–95 %).
        for level, result in self.levels.items():
            self.assertGreaterEqual(result["order"], 0.99, level)
        for key, scores in self.pages.items():
            self.assertGreaterEqual(scores["lcs"] / scores["common"], 0.98, key)

    def test_structure(self):
        # Headings, paragraphs, list items, table rows, « Clé : valeur »
        # lines each start on their own line.
        # 1.1.1: breaks judged next to aligned words (bench/metrics.py,
        # breaks_found), so the precision threshold goes from 90 to 95 %,
        # the B4 target of the round-2 audit, and no page may fall below 90 %.
        for level, result in self.levels.items():
            self.assertGreaterEqual(result["brk_recall"], 0.97, level)
            self.assertGreaterEqual(result["brk_prec"], 0.95, level)
        for key, scores in self.pages.items():
            if scores["hyp_breaks"]:
                self.assertGreaterEqual(scores["good_breaks"] / scores["hyp_breaks"], 0.90, key)

    def test_no_running_header_footer_or_page_number_left(self):
        for key, scores in self.pages.items():
            self.assertEqual(scores["footers_left"], 0, key)

    def test_words_cut_at_a_line_end_are_joined(self):
        for key, scores in self.pages.items():
            self.assertEqual(scores["cut_words"], 0, key)

    def test_accents_misread_are_repaired(self):
        # Real misreadings of these pages (accents and letters), corrected by
        # the dictionaries alone (ocr_core.repair_words): every correction
        # gives a word of the document.
        texts = {}
        for folder in sorted((DATA / "raw").iterdir()):
            raw = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("page-*.json"))]
            pages, texts[folder.name] = ocr_core.build_pages(raw, frozen_known_words())
            words = {w.strip(".,;:!?()«»\"") for unit in self.truth_units(folder.name) for w in unit.split()}
            for page in pages:
                for wrong, right in page.word_fixes:
                    self.assertIn(right, words, f"{wrong} → {right}")
        c_fort = "".join(texts["C_note_interne_fort"])
        for wrong, right in (("lièu", "lieu"), ("survéillance", "surveillance"), ("dóssiers", "dossiers")):
            self.assertNotIn(wrong, c_fort)
            self.assertIn(right, c_fort)

    @staticmethod
    def truth_units(name):
        doc = name.rsplit("_", 1)[0]
        truth = json.loads((DATA / "truth" / f"{doc}.json").read_text(encoding="utf-8"))
        return [unit for page in truth["pages"] for unit in page]

    def test_without_dictionaries(self):
        # enchant-2 missing: hyphenated words are glued without checking,
        # the rest is unchanged; the quality stays close.
        levels, _pages = score_documents(None)
        self.assertLessEqual(levels["fort"]["CER"], 0.015)
        self.assertGreaterEqual(levels["fort"]["order"], 0.99)

    def test_no_double_space_and_no_impossible_character(self):
        truth_chars = set()
        for path in (DATA / "truth").glob("*.json"):
            truth_chars |= set("".join(u for page in json.loads(path.read_text())["pages"] for u in page))
        for folder in sorted((DATA / "raw").iterdir()):
            raw = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("page-*.json"))]
            _analysed, texts = ocr_core.build_pages(raw, frozen_known_words())
            for text in texts:
                self.assertNotIn("  ", text, folder.name)
                self.assertFalse([c for c in text if "\u2e80" <= c <= "\u9fff"], folder.name)


@unittest.skipUnless(os.environ.get("OCR_TESTS_PADDLE") == "1", "set OCR_TESTS_PADDLE=1 to run PaddleOCR (minutes)")
class RealEngineTest(unittest.TestCase):
    """The real pipeline on a degraded page, upright and upside down."""

    def convert(self, image):
        output = Path(self.folder) / "page.txt"
        output.unlink(missing_ok=True)
        threads = os.environ.get("OCR_TESTS_THREADS", "4")
        completed = subprocess.run(
            [str(PADDLE_PYTHON), str(ROOT / "ocr_pipeline.py"), str(image), "--json", "--no-llm",
             "--output", str(output), "--page-marker", "none", "--threads", threads],
            capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL,
            env=dict(os.environ, XDG_CACHE_HOME=str(Path(self.folder) / "cache")))
        self.assertEqual(completed.returncode, 0, completed.stdout[-2000:] + completed.stderr[-2000:])
        events = [json.loads(line) for line in completed.stdout.splitlines() if line.startswith("{")]
        return strip_page_markers(output.read_text(encoding="utf-8")), events

    def setUp(self):
        if not PADDLE_PYTHON.is_file():
            self.skipTest(f"PaddleOCR environment missing: {PADDLE_PYTHON}")
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = temporary.name
        truth = json.loads((DATA / "truth" / "B_proces_verbal.json").read_text(encoding="utf-8"))
        self.units, self.footers = truth["pages"][0], truth["footers"][0]

    def check(self, text):
        scores = page_scores(self.units, text, self.footers)
        result = aggregate([scores])
        self.assertLessEqual(result["CER"], 0.015)
        self.assertGreaterEqual(result["order"], 0.99)
        self.assertEqual(result["footers_left"], 0)

    def test_degraded_page(self):
        text, _events = self.convert(DATA / "B_proces_verbal_fort_p1.png")
        self.check(text)

    def test_page_upside_down(self):
        rotated = Path(self.folder) / "retournee.png"
        subprocess.run([str(PADDLE_PYTHON), "-c", "import sys; from PIL import Image; "
                        "Image.open(sys.argv[1]).rotate(180).save(sys.argv[2])",
                        str(DATA / "B_proces_verbal_fort_p1.png"), str(rotated)], check=True)
        text, events = self.convert(rotated)
        self.check(text)
        self.assertTrue(any("180" in e.get("message", "") for e in events if e["type"] == "log"),
                        "the rotation is reported")


if __name__ == "__main__":
    unittest.main()
