"""Stand-in for ocr_pipeline.py used by the GUI tests.

FAKE_MODE: success (default), error, slow (runs until SIGTERM), crash,
done_then_fail (writes the text, reports it, then exits with code 1),
stubborn (creates FAKE_WORKDIR, reports it and ignores SIGTERM); crash
also creates and reports FAKE_WORKDIR when it is set.
FAKE_ARGV_FILE: if set, the command-line arguments are written there (JSON).
"""

import json
import os
import signal
import sys
import time


def emit(kind, **fields):
    fields["type"] = kind
    print(json.dumps(fields, ensure_ascii=False), flush=True)


def main():
    args = sys.argv[1:]
    if os.environ.get("FAKE_ARGV_FILE"):
        with open(os.environ["FAKE_ARGV_FILE"], "w", encoding="utf-8") as handle:
            json.dump(args, handle)
    mode = os.environ.get("FAKE_MODE", "success")
    output = args[args.index("--output") + 1]

    def cancelled(*_):
        emit("cancelled")
        sys.exit(130)

    signal.signal(signal.SIGTERM, cancelled)
    if mode == "stubborn":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        os.makedirs(os.environ["FAKE_WORKDIR"])
        emit("workdir", path=os.environ["FAKE_WORKDIR"])
        emit("progress", fraction=0.1)
        time.sleep(60)
        return 0
    emit("log", level="info", message="PDF : fake.pdf — 2 page(s)")
    emit("stage", number=1, total=5, label="Prétraitement OCRmyPDF")
    emit("progress", fraction=0.25)
    if mode == "slow":
        for _ in range(600):
            time.sleep(0.05)
        return 0
    if mode == "crash":
        if os.environ.get("FAKE_WORKDIR"):
            os.makedirs(os.environ["FAKE_WORKDIR"])
            emit("workdir", path=os.environ["FAKE_WORKDIR"])
        sys.stderr.write("Traceback (most recent call last):\nRuntimeError: boum\n")
        return 3
    if mode == "error":
        emit("log", level="warning", message="Page 2 : attention")
        emit("error", message="OCRmyPDF a échoué (code 6).", workdir="/tmp/ocr-work-kept")
        return 1
    emit("stage", number=5, total=5, label="Assemblage")
    emit("progress", fraction=1.0)
    with open(output, "w", encoding="utf-8") as handle:
        handle.write("texte\n")
    emit("done", output=output, pages=2, characters=6, footers=1, page_numbers=1, corrections=3, seconds=0.2)
    return 1 if mode == "done_then_fail" else 0


if __name__ == "__main__":
    sys.exit(main())
