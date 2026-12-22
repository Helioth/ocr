"""What is still shared with ocr_script.sh V5 must stay identical to it.

The Python programs embedded in reference/ocr_script_v5.sh (heredocs) are
extracted and run on many generated inputs; their output is compared with
ocr_core.  Since 1.1.0 this covers the page cleaning (``clean_page``) and
the classification footer pattern only: the V5 layout algorithm, which lost
the reading order of skewed and two-column pages, was replaced by
ocr_layout, whose quality is checked against the bench truth instead
(tests/test_quality.py).
"""

import contextlib
import io
import random
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ocr_core  # noqa: E402

SCRIPT = (ROOT / "reference" / "ocr_script_v5.sh").read_text(encoding="utf-8")


def heredoc_after(marker):
    start = SCRIPT.index(marker)
    body = SCRIPT[SCRIPT.index("<<'PYTHON'\n", start) + len("<<'PYTHON'\n"):]
    return body[:body.index("\nPYTHON\n")] + "\n"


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


def run_script(code, script, source, target, separate):
    """Output of the V5 script run on ``source``: in its own process like V5
    did (``separate``), or in this one (the same code, 50 times faster)."""
    if separate:
        return subprocess.run([sys.executable, str(script), str(source), str(target)],
                              capture_output=True, text=True, check=True).stdout
    output = io.StringIO()
    with mock.patch.object(sys, "argv", [str(script), str(source), str(target)]), \
            contextlib.redirect_stdout(output):
        exec(code, {"__name__": "__main__"})  # noqa: S102 - the program of the reference script
    return output.getvalue()


class V5ParityTest(unittest.TestCase):
    def test_clean_page_matches_v5(self):
        code = heredoc_after('CLEAN_SCRIPT="$WORK/clean_page.py"')
        compiled = compile(code, "clean_page.py", "exec")
        rng = random.Random(99)
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "clean_page.py"
            script.write_text(code, encoding="utf-8")
            for index in range(150):
                page = random_page(rng)
                source, target = Path(folder) / f"in{index}.txt", Path(folder) / f"out{index}.txt"
                source.write_text(page, encoding="utf-8")
                stdout = run_script(compiled, script, source, target, separate=index < 3)
                footers = int(re.search(r"FOOTERS_SUPPRIMES=(\d+)", stdout).group(1))
                numbers = int(re.search(r"NUMEROS_PAGE_SUPPRIMES=(\d+)", stdout).group(1))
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
