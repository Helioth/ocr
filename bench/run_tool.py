#!/usr/bin/env python3
"""Run the real tool on the PDFs of the bench corpus, like the interface:
one ``ocr_pipeline.py --serve`` process for the whole series, PaddleOCR
loaded once (OCR 1.1.1; up to 1.1.0, one process per document).

    python3 bench/run_tool.py --out RESULTS/tool [--all [--levels moyen,fort] [--docs A,B]]
                              [--threads 4] [--model gemma3:4b] [--cache DIR | --no-cache]

By default only the quick set of five pages is read (bench/quick_set.py),
as one-page PDFs made in RESULTS/tool/corpus; ``--all`` reads the whole
corpus (80 pages, about an hour without the cache).

For each PDF: RESULTS/tool/<pdf name>/document.txt (the delivered text),
events.jsonl (the progress events) and run.json (pages, seconds from the
request to the end of the document: the first one includes the loading of
PaddleOCR, about 20 s; with the cache, ``paddle_cache``: images found in it
and read by PaddleOCR, the seconds being then no measure of speed); the raw
PaddleOCR results go to RESULTS/tool/raw/<pdf name>/page-N.json, so that a
layout change can be measured afterwards with ``score.py --raw`` without
running PaddleOCR again.  Score the delivered texts with:

    python3 bench/score.py --delivered RESULTS/tool --corpus RESULTS/tool/corpus   (quick set)
    python3 bench/score.py --delivered RESULTS/tool                                (--all)

Run it with ``nice -n 19`` on a machine that is used for something else.

PaddleOCR's results are taken from the cache of the bench (--cache, by
default OCR_PADDLE_CACHE or ~/.cache/ocr-bench/paddle) when the same image
was already read with the same settings and versions: a change to the
layout or to the text rules is measured in minutes.  --no-cache reads
every page again (needed after a change to the rendering, the
pre-processing, the PaddleOCR settings or versions: bench/README.md).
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
sys.path.insert(0, str(BENCH))
import quick_set  # noqa: E402
from collect_raw import CACHE_VARIABLE, default_cache  # noqa: E402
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
    parser.add_argument("--cache", default=default_cache(), help="cache of PaddleOCR results (bench/README.md)")
    parser.add_argument("--no-cache", action="store_true", help="read every page with PaddleOCR again")
    quick_set.add_arguments(parser)
    args = parser.parse_args()
    out = Path(args.out)
    environment = dict(os.environ)
    if args.no_cache:
        environment.pop(CACHE_VARIABLE, None)
    else:
        environment[CACHE_VARIABLE] = args.cache
    pdfs, corpus = quick_set.selected_pdfs(args, out)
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
                                      stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=environment)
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
        if done and "paddle_cache" in done:  # images found in the cache / read by PaddleOCR
            run["paddle_cache"] = done["paddle_cache"]
        (target / "run.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
        failure = next((e.get("message", "") for e in events if e.get("type") == "error"), "le processus s'est arrêté")
        status = "ok" if done else "ÉCHEC : " + failure[-300:]
        if run.get("paddle_cache", {}).get("hits"):
            per_page = "(lectures reprises du cache : pas une mesure de vitesse)"
        else:
            per_page = f"{seconds / run['pages']:.0f} s/page" if run["pages"] else ""
        print(f"{pdf.stem}: {seconds:.0f} s {per_page} {status}", flush=True)
    if server is not None:
        server.stdin.close()
        server.wait()
    print(f"score: python3 bench/score.py --delivered {out} --corpus {corpus}", flush=True)

if __name__ == "__main__":
    main()
