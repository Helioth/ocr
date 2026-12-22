#!/usr/bin/env bash
# Runs the whole test suite with the system Python, in several processes at
# once (tests/parallel.py; OCR_TESTS_JOBS=1: in one process, one test after
# the other).  Arguments go to unittest discover, in one process
# (--durations 10, -k layout, -v…).  The GUI tests need a display: a virtual
# one (Xvfb) is used when xvfb-run is available.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PYTHONDONTWRITEBYTECODE=1
if [ $# -eq 0 ] && [ "${OCR_TESTS_JOBS:-}" != 1 ]; then
    command=(/usr/bin/python3 tests/parallel.py)
else
    command=(/usr/bin/python3 -m unittest discover -s tests -t . "$@")
fi
if command -v xvfb-run >/dev/null 2>&1; then
    exec xvfb-run -a "${command[@]}"
fi
echo "xvfb-run absent : les tests de l'interface utilisent l'affichage courant ou sont ignorés." >&2
exec "${command[@]}"
