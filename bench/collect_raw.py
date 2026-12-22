#!/usr/bin/env python3
"""Run PaddleOCR on the corpus pages and keep its raw output (no layout).

Run with the PaddleOCR venv Python:
    nice -n 19 ~/paddleocr/.venv/bin/python bench/collect_raw.py --out RESULTS [--levels moyen,fort]
        [--docs A,B] [--variant final] [--threads 4]

Each page is rendered as the tool renders it (pdftoppm, 300 DPI, no other
pre-processing) and given to PaddleOCR with the tool's settings (variant
« final », the default) or with the settings of an older variant, for
comparisons.  RESULTS/<variant>/<pdf stem>/page-N.json receives the texts,
boxes, polygons, scores, page orientation angle and image size: the same
data as « ocr_pipeline.py --raw-dir », so that a new layout algorithm is
measured offline (bench/score.py --raw) without running the OCR again.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BENCH = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH.parent))

BASE = dict(use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False, lang="fr")
VARIANTS = {
    # settings of OCR 1.1.0 (ocr_pipeline.PADDLE_SETTINGS)
    "final": dict(use_doc_orientation_classify=True, text_det_limit_type="max", text_det_limit_side_len=1920),
    # settings of OCR 1.0.6 (without its OCRmyPDF pre-processing)
    "v106": {},
    "fullres_orient": dict(use_doc_orientation_classify=True),
}


def raw_page(page, seconds):
    """JSON-ready raw result of one PaddleOCR page (see ocr_pipeline.raw_result)."""
    import ocr_pipeline
    return dict(ocr_pipeline.raw_result(page), seconds=round(seconds, 2))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--variant", default="final", choices=sorted(VARIANTS))
    parser.add_argument("--levels", default="propre,leger,moyen,fort,tourne")
    parser.add_argument("--docs", default="A,B,C,D")
    parser.add_argument("--corpus", default=str(BENCH / "corpus"))
    parser.add_argument("--threads", type=int, default=int(os.environ.get("BENCH_THREADS", "4")))
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()
    pdfs = [p for p in sorted((Path(args.corpus) / "pdf").glob("*.pdf"))
            if p.stem.split("_")[0] in args.docs.split(",") and p.stem.rsplit("_", 1)[1] in args.levels.split(",")]
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    from paddleocr import PaddleOCR
    params = dict(BASE, **VARIANTS[args.variant], cpu_threads=args.threads)
    ocr = PaddleOCR(**params)
    print(f"PaddleOCR {params}", flush=True)
    for pdf in pdfs:
        target = Path(args.out) / args.variant / pdf.stem
        if args.skip_existing and (target / "done").is_file():
            continue
        target.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["pdftoppm", "-r", "300", str(pdf), f"{folder}/page"], check=True)
            for n, png in enumerate(sorted(Path(folder).glob("page-*.ppm")), 1):
                started = time.monotonic()
                result = ocr.predict(str(png))
                seconds = time.monotonic() - started
                data = raw_page(result[0], seconds)
                (target / f"page-{n}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                print(f"{pdf.stem} p{n}: {seconds:.1f} s, {len(data['texts'])} lines, angle {data['angle']}",
                      flush=True)
        (target / "done").write_text("")


if __name__ == "__main__":
    main()
