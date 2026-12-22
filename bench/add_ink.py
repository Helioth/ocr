#!/usr/bin/env python3
"""Add the ink measure of OCR 1.1.3 to raw results collected before it.

Since 1.1.3 the tool measures the ink of each box (ocr_pipeline.box_inks),
which tells the back of a thin sheet seen through the paper (pale ink) from
the text of the page; raw results collected earlier (collect_raw.py,
``--raw-dir``) have no such measure, and their replay (``score.py --raw``)
then keeps the stricter rule without ink.  This script measures it without
PaddleOCR: each page is rendered as the tool renders it (pdftoppm, 300 DPI,
the median filter when the raw page says so), and the ink is measured in
that image, which is what PaddleOCR hands back for an upright page (checked
by the cache of the bench: same pixels, BGR).  A page that PaddleOCR turned
gets no measure (its turned image is not a quarter turn of the input).

    python3 bench/add_ink.py RAW CORPUS OUT      # RAW/<pdf stem>/page-N.json → OUT/…
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy  # noqa: E402

import ocr_pipeline  # noqa: E402


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    raw_root, corpus, out = map(Path, sys.argv[1:4])
    for folder in sorted(p for p in raw_root.iterdir() if p.is_dir()):
        pdf = corpus / "pdf" / f"{folder.name}.pdf"
        if not pdf.is_file():
            continue
        target = out / folder.name
        target.mkdir(parents=True, exist_ok=True)
        for page in sorted(folder.glob("page-*.json")):
            raw = json.loads(page.read_text(encoding="utf-8"))
            inks = None
            if not raw.get("angle") and raw.get("source") != "pdf":
                with tempfile.TemporaryDirectory() as work:
                    image = ocr_pipeline.render_page(pdf, int(page.stem.split("-")[1]), Path(work))
                    if raw.get("median"):
                        image = ocr_pipeline.median_filtered(image, ocr_pipeline.DPI)
                    pixels = ocr_pipeline._input_image(image, "BGR")
                    inks = ocr_pipeline.box_inks({"doc_preprocessor_res": {"output_img": numpy.asarray(pixels)}},
                                                 image, raw)
            if inks is not None:
                raw["ink"] = inks
            (target / page.name).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            print(f"{folder.name} {page.name}: {'encre mesurée' if inks else 'sans mesure'}", flush=True)
        if (folder / "done").exists():
            (target / "done").write_text("")


if __name__ == "__main__":
    main()
