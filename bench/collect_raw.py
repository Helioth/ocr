#!/usr/bin/env python3
"""Run PaddleOCR on the corpus pages and keep its raw output (no layout).

Run with the PaddleOCR venv Python:
    nice -n 19 ~/paddleocr/.venv/bin/python bench/collect_raw.py --out RESULTS [--all [--levels moyen,fort]
        [--docs A,B]] [--variant v111] [--threads 4] [--cache DIR | --no-cache]

By default only the quick set of five pages is read (bench/quick_set.py,
about 4 minutes), scored with ``score.py --raw RESULTS/v111 --corpus
RESULTS/corpus``; ``--all`` reads the whole corpus (80 pages, an hour).

PaddleOCR's results are taken from the cache of the bench when the same
image was already read with the same settings and versions (--cache, see
bench/README.md); --no-cache reads every page again.

Each page is rendered as the tool renders it (pdftoppm, 300 DPI, no other
pre-processing) and given to PaddleOCR with the tool's settings (variant
« v111 », the default; « final » is the 1.1.0 one) or with the settings of an older variant, for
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
CACHE_VARIABLE = "OCR_PADDLE_CACHE"  # ocr_pipeline.PADDLE_CACHE_VARIABLE
sys.path.insert(0, str(BENCH))
import quick_set  # noqa: E402


def default_cache():
    """The cache of the bench: OCR_PADDLE_CACHE, or ocr-bench/paddle in the user's cache folder."""
    home = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return os.environ.get(CACHE_VARIABLE) or str(Path(home) / "ocr-bench" / "paddle")

BASE = dict(use_doc_orientation_classify=False, use_doc_unwarping=False, use_textline_orientation=False, lang="fr")
VARIANTS = {
    # settings of OCR 1.1.1 (ocr_pipeline.PADDLE_SETTINGS), page orientation checked (ocr_pipeline.read_page)
    "v111": dict(use_doc_orientation_classify=True, text_det_limit_type="max", text_det_limit_side_len=1920,
                 text_det_thresh=0.2, text_det_box_thresh=0.45),
    # settings of OCR 1.1.0
    "final": dict(use_doc_orientation_classify=True, text_det_limit_type="max", text_det_limit_side_len=1920),
    # settings of OCR 1.0.6 (without its OCRmyPDF pre-processing)
    "v106": {},
    "fullres_orient": dict(use_doc_orientation_classify=True),
    # OCR 1.1.1 trials: small isolated marks (list numbers, note numbers) at the 1 920 px limit
    "lim2240": dict(use_doc_orientation_classify=True, text_det_limit_type="max", text_det_limit_side_len=2240),
    "lim2560": dict(use_doc_orientation_classify=True, text_det_limit_type="max", text_det_limit_side_len=2560),
    "lowthr": dict(use_doc_orientation_classify=True, text_det_limit_type="max", text_det_limit_side_len=1920,
                   text_det_thresh=0.2, text_det_box_thresh=0.45),
}


CHECKED = {"v111"}  # variants whose page orientation is checked, as the tool does


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--variant", default="v111", choices=sorted(VARIANTS))
    parser.add_argument("--levels", default="propre,leger,moyen,fort,tourne,extreme,transparence")
    parser.add_argument("--docs", default="A,B,C,D,K,L,M,N,O")
    parser.add_argument("--corpus", default=str(BENCH / "corpus"))
    parser.add_argument("--threads", type=int, default=int(os.environ.get("BENCH_THREADS", "4")))
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--median", default="auto", choices=("auto", "always", "never"),
                        help="3 × 3 median filter: as the tool decides (auto), on every page, or never")
    parser.add_argument("--cache", default=default_cache(), help="cache of PaddleOCR results (bench/README.md)")
    parser.add_argument("--no-cache", action="store_true", help="read every page with PaddleOCR again")
    quick_set.add_arguments(parser)
    args = parser.parse_args()
    pdfs, corpus = quick_set.selected_pdfs(args, args.out)
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    if args.no_cache:
        os.environ.pop(CACHE_VARIABLE, None)
    else:
        os.environ[CACHE_VARIABLE] = args.cache
    import ocr_pipeline
    engine = ocr_pipeline.Engine(args.threads, settings=dict(BASE, **VARIANTS[args.variant]))
    predict = engine.predict  # PaddleOCR loaded at the first image not in the cache
    print(f"PaddleOCR {engine.settings}, cache {'off' if args.no_cache else args.cache}", flush=True)
    for pdf in pdfs:
        name = args.variant if args.median == "auto" else f"{args.variant}-median-{args.median}"
        target = Path(args.out) / name / pdf.stem
        if args.skip_existing and (target / "done").is_file():
            continue
        target.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run(["pdftoppm", "-r", "300", str(pdf), f"{folder}/page"], check=True)
            for n, png in enumerate(sorted(Path(folder).glob("page-*.ppm")), 1):
                started = time.monotonic()
                counts = (engine.cache.hits, engine.cache.misses) if engine.cache is not None else None
                grain, specks = ocr_pipeline.page_noise(png)
                filtered = args.median == "always" or (args.median == "auto" and ocr_pipeline.noisy_page(grain, specks))
                if filtered:
                    png = ocr_pipeline.median_filtered(png)
                if args.variant in CHECKED:
                    data = ocr_pipeline.read_page(predict, png)
                else:
                    data = ocr_pipeline.raw_result(predict(str(png))[0])
                data["seconds"] = round(time.monotonic() - started, 2)
                if counts is not None:  # found in the cache of the bench: no measure of speed
                    data["paddle_cache"] = {"hits": engine.cache.hits - counts[0],
                                            "misses": engine.cache.misses - counts[1]}
                timing = "cache" if data.get("paddle_cache", {}).get("hits") else f"{data['seconds']:.1f} s"
                data["median"] = filtered
                data["noise"] = {"grain": round(grain, 2), "specks": round(specks, 1)}
                (target / f"page-{n}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                print(f"{pdf.stem} p{n}: {timing}, {len(data['texts'])} lines, angle {data['angle']}{', median' if filtered else ''}"
                      f"{', turn of %s° rejected' % data['rejected_angle'] if data.get('rejected_angle') else ''}",
                      flush=True)
        (target / "done").write_text("")
    if engine.cache is not None:
        print(f"cache: {engine.cache.hits} images read from it, {engine.cache.misses} read by PaddleOCR", flush=True)
    print(f"score: python3 bench/score.py --raw {Path(args.out) / name} --corpus {corpus}", flush=True)


if __name__ == "__main__":
    main()
