"""Stand-in for ocr_pipeline.py used by the GUI tests.

Like the real pipeline with ``--serve``, it reads the documents to convert on
its input, one JSON line each ({"input", "output", "overwrite", "password"}),
and sends an "idle" event after each one; the end of its input ends it.  The
first document of a process logs « Initialisation de PaddleOCR… », as the
real engine does once per process.

FAKE_MODE: success (default), error, slow (runs until SIGTERM), crash (the
process dies with code 3), done_then_fail (writes the text, reports it, then
dies with code 1), stubborn (creates FAKE_WORKDIR, reports it and ignores
SIGTERM); crash also creates and reports FAKE_WORKDIR when it is set.  A
document whose name contains « echec » always fails (error mode).
FAKE_PASSWORD: if set, the document needs this password (given in its request).
FAKE_ARGV_FILE: if set, one JSON line per document is appended there: the
command line of the process (« argv »), its process id (« pid »), the
request without the password (« input », « output », « overwrite ») and
whether a password was given (« password_given »).
"""

import json
import os
import signal
import sys
import time


def emit(kind, **fields):
    fields["type"] = kind
    print(json.dumps(fields, ensure_ascii=False), flush=True)


def convert(job, first):
    """One document; returns None to go on, or the exit status of the process."""
    mode = os.environ.get("FAKE_MODE", "success")
    if "echec" in os.path.basename(job["input"]):
        mode = "error"
    output = job["output"]
    wanted = os.environ.get("FAKE_PASSWORD")
    if wanted and job.get("password") != wanted:
        given = bool(job.get("password"))
        emit("error", message="Mot de passe incorrect." if given else "Protégé par un mot de passe.",
             workdir=None, reason="bad_password" if given else "password")
        return None
    if mode == "stubborn":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        os.makedirs(os.environ["FAKE_WORKDIR"])
        emit("workdir", path=os.environ["FAKE_WORKDIR"])
        emit("progress", fraction=0.1)
        time.sleep(60)
        return 0
    emit("log", level="info", message="PDF : fake.pdf — 2 pages")
    emit("stage", number=2, total=4, label="Reconnaissance du texte (PaddleOCR)")
    if first:
        emit("log", level="info", message="Initialisation de PaddleOCR…")
    emit("progress", fraction=0.25)
    if mode == "slow":
        for _ in range(600):
            time.sleep(0.05)
        return 0
    if mode == "crash":
        if os.environ.get("FAKE_WORKDIR"):
            os.makedirs(os.environ["FAKE_WORKDIR"])
            emit("workdir", path=os.environ["FAKE_WORKDIR"])
        # the engine prints its loading messages on stderr too, in colour
        sys.stderr.write("\x1b[32mCreating model: ('PP-LCNet_x1_0_doc_ori', None)\x1b[0m\n"
                         "No ccache found. Please be aware that recompiling all source files may be required.\n"
                         "Traceback (most recent call last):\nRuntimeError: boum\n")
        sys.stderr.flush()
        if os.environ.get("FAKE_KILLED"):
            os.kill(os.getpid(), signal.SIGKILL)
        return 3
    if mode == "error":
        emit("log", level="warning", message="Page 2 : attention")
        emit("error", message="pdftoppm (page 1) a échoué (code 1).", workdir="/tmp/ocr-work-kept")
        return None
    emit("stage", number=4, total=4, label="Assemblage")
    emit("progress", fraction=1.0)
    with open(output, "w", encoding="utf-8") as handle:
        handle.write("texte\n")
    emit("done", output=output, pages=2, characters=6, footers=1, page_numbers=1, corrections=3, seconds=0.2)
    return 1 if mode == "done_then_fail" else None


def main():
    args = sys.argv[1:]
    if "--serve" not in args:
        sys.stderr.write("fake_pipeline: --serve expected\n")
        return 2

    def cancelled(*_):
        emit("cancelled")
        sys.exit(130)

    signal.signal(signal.SIGTERM, cancelled)
    first = True
    for line in sys.stdin:
        job = json.loads(line)
        if os.environ.get("FAKE_ARGV_FILE"):
            record = {"argv": args, "pid": os.getpid(), "input": job["input"], "output": job["output"],
                      "overwrite": job["overwrite"], "password_given": bool(job.get("password"))}
            with open(os.environ["FAKE_ARGV_FILE"], "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        status = convert(job, first)
        first = False
        if status is not None:
            return status
        emit("idle")
    return 0


if __name__ == "__main__":
    sys.exit(main())
