"""The layout and cleaning algorithms must stay identical to ocr_script.sh V5.

The Python programs embedded in reference/ocr_script_v5.sh (heredocs) are
extracted and run on many generated inputs; their output is compared with
ocr_core.
"""

import random
import re
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ocr_core  # noqa: E402

SCRIPT = (ROOT / "reference" / "ocr_script_v5.sh").read_text(encoding="utf-8")


def heredoc_after(marker):
    start = SCRIPT.index(marker)
    body = SCRIPT[SCRIPT.index("<<'PYTHON'\n", start) + len("<<'PYTHON'\n"):]
    return body[:body.index("\nPYTHON\n")] + "\n"


def v5_layout_module():
    """run_paddle.py without the PaddleOCR import and main loop."""
    code = heredoc_after('PYTHON_SCRIPT="$WORK/run_paddle.py"')
    code = code.replace("from paddleocr import PaddleOCR\n", "")
    code = code[:code.index('print("Initialisation de PaddleOCR...", flush=True)')]
    module = types.ModuleType("v5_layout")
    exec(compile(code, "run_paddle.py", "exec"), module.__dict__)
    return module


WORDS = ["Directive", "risque", "C2-Standard-C2-02", "12", "3", "l'IA", "Compliance", "C1 Public C1 02",
         "4.1", "", "  ", "Annexe", "C3 Confidentiel C3 2", "art. 5", "—", "C2 Interne C3 02"]


def random_page(rng):
    lines = []
    for _ in range(rng.randint(0, 14)):
        kind = rng.random()
        if kind < 0.2:
            lines.append("")
        elif kind < 0.35:
            lines.append(rng.choice(WORDS))
        else:
            lines.append(" ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 6))) + rng.choice(["", " ", "  "]))
    return "\n".join(lines) + rng.choice(["", "\n", "\n\n"])


class V5ParityTest(unittest.TestCase):
    def test_reconstruct_layout_matches_v5(self):
        v5 = v5_layout_module()
        rng = random.Random(1234)
        for _ in range(400):
            count = rng.randint(0, 25)
            texts = [rng.choice(WORDS + ["mot"] * 5) for _ in range(count)]
            boxes = []
            for _ in range(count):
                x1, y1 = rng.uniform(0, 2000), rng.uniform(0, 3000)
                boxes.append([x1, y1, x1 + rng.uniform(5, 600), y1 + rng.uniform(5, 60)])
            scores = [rng.random() for _ in range(count)]
            self.assertEqual(ocr_core.reconstruct_layout(texts, boxes, scores),
                             v5.reconstruct_layout(texts, boxes, scores))

    def test_clean_page_matches_v5(self):
        code = heredoc_after('CLEAN_SCRIPT="$WORK/clean_page.py"')
        rng = random.Random(99)
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "clean_page.py"
            script.write_text(code, encoding="utf-8")
            for index in range(150):
                page = random_page(rng)
                source, target = Path(folder) / f"in{index}.txt", Path(folder) / f"out{index}.txt"
                source.write_text(page, encoding="utf-8")
                result = subprocess.run([sys.executable, str(script), str(source), str(target)],
                                        capture_output=True, text=True, check=True)
                footers = int(re.search(r"FOOTERS_SUPPRIMES=(\d+)", result.stdout).group(1))
                numbers = int(re.search(r"NUMEROS_PAGE_SUPPRIMES=(\d+)", result.stdout).group(1))
                expected = target.read_text(encoding="utf-8")
                clean, got_footers, got_numbers = ocr_core.clean_page(page)
                # V5 always wrote a final newline, even for an empty page.
                self.assertEqual(clean or "\n", expected, repr(page))
                self.assertEqual((got_footers, got_numbers), (footers, numbers), repr(page))

    def test_footer_pattern_is_the_v5_pattern(self):
        pattern = re.search(r"footer_pattern = re\.compile\(\n(.*?)\n    re\.IGNORECASE", SCRIPT, re.DOTALL)
        joined = "".join(line.strip() for line in pattern.group(1).splitlines()).rstrip(",")
        literal = eval(joined)  # noqa: S307 - string literals copied from the reference script
        self.assertEqual(literal, ocr_core.FOOTER_PATTERN.pattern)


if __name__ == "__main__":
    unittest.main()
