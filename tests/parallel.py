"""Runs the whole test suite in several processes at once.

Most tests wait for the programs they start (the pipeline and its fake
tools, the interface): run one after the other, they leave the processor
idle.  The tests are dealt out one by one, in the order of discovery, to
OCR_TESTS_JOBS processes (4 by default); each process is an ordinary
unittest run of its share, in the environment the suite was started with.
The output of a process is shown in full when it fails, its last line
otherwise.  run_tests.sh uses it when it is given no argument.

A process that ends without the unittest summary, or that ran another
number of tests than it was given, fails the run, named: a test that ends
the process (os._exit) would otherwise take the tests after it away in
silence.  A module skipped as a whole (unittest.SkipTest raised when it is
imported) counts as one skipped test, as in a run in one process.

    python3 tests/parallel.py [ROOT]    (ROOT: the folder holding tests/,
                                         the repository by default)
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
FAILED_MODULE = "unittest.loader._FailedTest."
SKIPPED_MODULE = "unittest.loader.ModuleSkipped."
# the end of a unittest run: « Ran 12 tests in 0.3s », a blank line, « OK… » or « FAILED… »
SUMMARY = re.compile(r"^Ran (\d+) tests? in [\d.]+s\n\n(OK|FAILED)\b(.*)$", re.MULTILINE)


def test_ids(suite):
    """Ids of the tests of ``suite``; a module that cannot be imported is
    given by its name, so that its process shows the error."""
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from test_ids(test)
        elif test.id().startswith(FAILED_MODULE):
            yield test.id().removeprefix(FAILED_MODULE)
        else:
            yield test.id()


def check_process(output, returncode, expected):
    """(ok, line to show, tests run, tests skipped) of one process given
    ``expected`` tests."""
    summaries = list(SUMMARY.finditer(output))
    if not summaries:
        return False, f"{expected} tests attendus, aucun résumé unittest (processus interrompu ?)", 0, 0
    last = summaries[-1]
    ran = int(last.group(1))
    skipped = re.search(r"skipped=(\d+)", last.group(3))
    skipped = int(skipped.group(1)) if skipped else 0
    if ran != expected:
        return False, f"{expected} tests attendus, {ran} lancés", ran, skipped
    return returncode == 0 and last.group(2) == "OK", output.rstrip().splitlines()[-1], ran, skipped


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    root = Path(argv[0]).resolve() if argv else ROOT
    environment = dict(os.environ)  # before the test modules change it (test_gui does)
    jobs = max(1, int(environment.get("OCR_TESTS_JOBS") or DEFAULT_JOBS))
    started = time.monotonic()
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root))
    ids = list(dict.fromkeys(test_ids(suite)))
    skipped_modules = [i.removeprefix(SKIPPED_MODULE) for i in ids if i.startswith(SKIPPED_MODULE)]
    ids = [i for i in ids if not i.startswith(SKIPPED_MODULE)]
    shares = [ids[k::jobs] for k in range(jobs) if ids[k::jobs]]
    processes = [subprocess.Popen([sys.executable, "-m", "unittest", *share], cwd=root, env=environment,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                 for share in shares]
    ran, skipped, failed = len(skipped_modules), len(skipped_modules), False
    for module in skipped_modules:
        print(f"module ignoré en entier : {module}", file=sys.stderr)
    for k, (process, share) in enumerate(zip(processes, shares), 1):
        output = process.communicate()[0]
        ok, line, process_ran, process_skipped = check_process(output, process.returncode, len(share))
        ran, skipped = ran + process_ran, skipped + process_skipped
        if ok:
            print(f"processus {k}/{len(processes)} : {line}", file=sys.stderr)
        else:
            failed = True
            print(f"--- processus {k}/{len(processes)} ---\n{output.rstrip()}\n"
                  f"--- processus {k}/{len(processes)} en échec : {line}", file=sys.stderr)
    expected = len(ids) + len(skipped_modules)
    counts = f"{ran} tests sur {expected} attendus" + (f", dont {skipped} ignorés" if skipped else "")
    print(f"\n{counts}, en {time.monotonic() - started:.1f} s ({len(processes)} processus) : "
          f"{'ÉCHEC' if failed or ran != expected else 'OK'}", file=sys.stderr)
    return 1 if failed or ran != expected else 0


if __name__ == "__main__":
    sys.exit(main())
