#!/usr/bin/env python3
"""Run the real tool on the PDFs of the bench corpus, like the interface:
one ``ocr_pipeline.py --serve`` process for the whole series, PaddleOCR
loaded once (OCR 1.1.1; up to 1.1.0, one process per document).

    python3 bench/run_tool.py --out RESULTS/tool [--levels moyen,fort] [--docs A,B]
                              [--threads 4] [--model gemma3:4b]

For each PDF: RESULTS/tool/<pdf name>/document.txt (the delivered text),
events.jsonl (the progress events) and run.json (pages, seconds from the
request to the end of the document: the first one includes the loading of
PaddleOCR, about 20 s); the raw
PaddleOCR results go to RESULTS/tool/raw/<pdf name>/page-N.json, so that a
layout change can be measured afterwards with ``score.py --raw`` without
running PaddleOCR again.  Score the delivered texts with:

    python3 bench/score.py --delivered RESULTS/tool

Run it with ``nice -n 19`` on a machine that is used for something else.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BENCH = Path(__file__).resolve().parent
ROOT = BENCH.parent
PADDLE_PYTHON = Path(os.environ.get("OCR_PADDLE_PYTHON") or Path.home() / "paddleocr" / ".venv" / "bin" / "python")
LEVELS = ["propre", "leger", "moyen", "fort", "tourne", "extreme", "transparence"]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--corpus", default=str(BENCH / "corpus"))
    parser.add_argument("--levels", default=",".join(LEVELS))
    parser.add_argument("--docs", default="A,B,C,D,K,L,M,N,O")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--model", help="Ollama model for the correction step (default: none)")
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()
    out = Path(args.out)
    levels, docs = args.levels.split(","), args.docs.split(",")
    pdfs = sorted(p for p in (Path(args.corpus) / "pdf").glob("*.pdf")
                  if p.stem.rsplit("_", 1)[1] in levels and p.stem.split("_")[0] in docs)
    if not pdfs:
        sys.exit("No PDF selected (make the corpus first: bench/make_corpus.py).")
    command = [str(PADDLE_PYTHON), str(ROOT / "ocr_pipeline.py"), "--serve", "--json",
               "--raw-dir", str(out / "raw"), "--threads", str(args.threads)]
    command += ["--model", args.model] if args.model else ["--no-llm"]
    server = None
    for pdf in pdfs:
        target = out / pdf.stem
        if args.skip_existing and (target / "document.txt").is_file():
            continue
        target.mkdir(parents=True, exist_ok=True)
        if server is None:
            server = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        started = time.monotonic()
        job = {"input": str(pdf), "output": str(target / "document.txt"), "overwrite": True}
        server.stdin.write(json.dumps(job) + "\n")
        server.stdin.flush()
        lines = []
        for line in server.stdout:
            lines.append(line)
            if line.startswith("{") and json.loads(line).get("type") == "idle":
                break
        else:  # the server ended: start a new one for the next document
            server.wait()
            server = None
        seconds = time.monotonic() - started
        (target / "events.jsonl").write_text("".join(lines), encoding="utf-8")
        events = [json.loads(line) for line in lines if line.startswith("{")]
        done = next((e for e in events if e.get("type") == "done"), None)
        run = {"pdf": pdf.name, "seconds": round(seconds, 1),
               "pages": done.get("pages") if done else None,
               "corrections": done.get("corrections") if done else None}
        (target / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
        failure = next((e.get("message", "") for e in events if e.get("type") == "error"), "le processus s'est arrêté")
        status = "ok" if done else "ÉCHEC : " + failure[-300:]
        per_page = f"{seconds / run['pages']:.0f} s/page" if run["pages"] else ""
        print(f"{pdf.stem}: {seconds:.0f} s {per_page} {status}", flush=True)
    if server is not None:
        server.stdin.close()
        server.wait()

if __name__ == "__main__":
    main()
