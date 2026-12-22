"""tests/parallel.py: no test may go missing in silence."""

import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from tests import parallel

ROOT = Path(__file__).resolve().parents[1]

FAKE_SUITE = {
    "__init__.py": "",
    "test_alpha.py": """
        import unittest

        class Alpha(unittest.TestCase):
            def test_1(self): pass
            def test_2(self): pass
            def test_3(self): pass
    """,
    "test_beta.py": """
        import os
        import unittest

        class Beta(unittest.TestCase):
            def test_a(self): pass
            def test_b(self):
                if os.environ.get("FAKE_EXIT"):
                    os._exit(0)  # ends its process, quietly, with status 0
            def test_c(self): pass
            def test_d(self): pass
    """,
    "test_gamma.py": """
        import unittest
        raise unittest.SkipTest("outil absent")
    """,
}


class ParallelTest(unittest.TestCase):

    def setUp(self):
        if os.environ.get("OCR_PARALLEL_FAKE"):  # a runner that would ignore ROOT: no runs within runs
            self.skipTest("lancé par la suite factice")

    def run_fake_suite(self, **environment):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "tests").mkdir()
            for name, source in FAKE_SUITE.items():
                (Path(root) / "tests" / name).write_text(textwrap.dedent(source))
            env = {name: value for name, value in os.environ.items() if name != "FAKE_EXIT"}
            env.update(OCR_TESTS_JOBS="2", PYTHONDONTWRITEBYTECODE="1", OCR_PARALLEL_FAKE="1", **environment)
            done = subprocess.run([sys.executable, str(ROOT / "tests" / "parallel.py"), root], env=env,
                                  capture_output=True, text=True, timeout=60)
        return done.returncode, done.stderr

    def test_a_skipped_module_counts_as_one_skipped_test(self):
        status, report = self.run_fake_suite()
        self.assertEqual(status, 0, report)
        self.assertIn("module ignoré en entier : tests.test_gamma", report)
        self.assertIn("8 tests sur 8 attendus, dont 1 ignorés", report)
        self.assertTrue(report.rstrip().endswith(": OK"), report)

    def test_a_process_that_ends_early_fails_the_run(self):
        # dealt to 2 processes in the order of discovery, the first one gets
        # Alpha 1, Alpha 3, Beta b, Beta d: Beta d is lost with its process.
        status, report = self.run_fake_suite(FAKE_EXIT="1")
        self.assertEqual(status, 1, report)
        self.assertIn("processus 1/2 en échec : 4 tests attendus, aucun résumé unittest", report)
        self.assertIn("processus 2/2 : OK", report)
        self.assertTrue(report.rstrip().endswith(": ÉCHEC"), report)

    def test_fewer_tests_run_than_given_fails(self):
        ok, line, ran, skipped = parallel.check_process("..\nRan 2 tests in 0.01s\n\nOK\n", 0, 3)
        self.assertEqual((ok, line, ran), (False, "3 tests attendus, 2 lancés", 2))
        ok, line, ran, skipped = parallel.check_process("s..\nRan 3 tests in 0.01s\n\nOK (skipped=1)\n", 0, 3)
        self.assertEqual((ok, line, ran, skipped), (True, "OK (skipped=1)", 3, 1))
        ok, line, ran, skipped = parallel.check_process("F..\nRan 3 tests in 0.01s\n\nFAILED (failures=1)\n", 1, 3)
        self.assertEqual((ok, line), (False, "FAILED (failures=1)"))


if __name__ == "__main__":
    unittest.main()
