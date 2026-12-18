#!/usr/bin/env bash
# Runs the whole test suite with the system Python. The GUI tests need a
# display: a virtual one (Xvfb) is used when xvfb-run is available.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
export PYTHONDONTWRITEBYTECODE=1
if command -v xvfb-run >/dev/null 2>&1; then
    exec xvfb-run -a /usr/bin/python3 -m unittest discover -s tests -t . "$@"
fi
echo "xvfb-run absent : les tests de l'interface utilisent l'affichage courant ou sont ignorés." >&2
exec /usr/bin/python3 -m unittest discover -s tests -t . "$@"
