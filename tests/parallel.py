"""Runs the whole test suite in several processes at once.

Most tests wait for the programs they start (the pipeline and its fake
tools, the interface): run one after the other, they leave the processor
idle.  The tests are dealt out one by one, in the order of discovery, to
OCR_TESTS_JOBS processes (4 by default); each process is an ordinary
unittest run of its share, in the environment the suite was started with.
The output of a process is shown in full when it fails, its last line
otherwise.  run_tests.sh uses it when it is given no argument.
"""

import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_JOBS = 4


def test_ids(suite):
    """Ids of the tests of ``suite``; a module that cannot be imported is
    given by its name, so that its process shows the error."""
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from test_ids(test)
        elif test.id().startswith("unittest.loader._FailedTest."):
            yield test.id().removeprefix("unittest.loader._FailedTest.")
        else:
            yield test.id()


def main():
    environment = dict(os.environ)  # before the test modules change it (test_gui does)
    jobs = max(1, int(environment.get("OCR_TESTS_JOBS") or DEFAULT_JOBS))
    started = time.monotonic()
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    ids = list(dict.fromkeys(test_ids(suite)))
    shares = [ids[k::jobs] for k in range(jobs) if ids[k::jobs]]
    processes = [subprocess.Popen([sys.executable, "-m", "unittest", *share], cwd=ROOT, env=environment,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                 for share in shares]
    ran, failed = 0, False
    for k, process in enumerate(processes, 1):
        output = process.communicate()[0]
        count = re.search(r"^Ran (\d+) tests?", output, re.MULTILINE)
        ran += int(count.group(1)) if count else 0
        lines = output.rstrip().splitlines()
        if process.returncode:
            failed = True
            print(f"--- processus {k}/{len(processes)} ---\n{output.rstrip()}", file=sys.stderr)
        else:
            print(f"processus {k}/{len(processes)} : {lines[-1] if lines else '?'}", file=sys.stderr)
    print(f"\n{ran} tests en {time.monotonic() - started:.1f} s ({len(processes)} processus) : "
          f"{'ÉCHEC' if failed else 'OK'}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
