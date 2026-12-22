#!/usr/bin/env python3
"""Freeze bench pages for the quality test (tests/test_quality.py).

Copies, into tests/data/quality/, the raw PaddleOCR results of a few bench
documents (texts, scores, polygons: rounded, nothing else), their ground
truth, the verdicts of the dictionaries for the words the layout asks
about (so that the test does not depend on the dictionaries installed), and
the page image of the optional real-engine test.

    python3 bench/freeze_quality_data.py --raw RESULTS/v111

Run it again after a change of the PaddleOCR settings, with new raw
results of the same documents; never to make a failing test pass.
"""

import argparse
import json
import shutil
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent
ROOT = BENCH.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(BENCH))

from score import raw_pages, spell_checker  # noqa: E402

DEFAULT = ["A_directive_fort", "B_proces_verbal_fort", "C_note_interne_fort", "D_lettre_fort",
           "A_directive_tourne", "K_bulletin_fort", "L_reglement_fort", "M_rapport_fort"]
TARGET = ROOT / "tests" / "data" / "quality"
ENGINE_PAGE = "B_proces_verbal_fort_p1"


def slim(page):
    return {
        "texts": page["texts"],
        "scores": [round(float(s), 4) for s in page["scores"]],
        "boxes": [[int(round(v)) for v in box] for box in page["boxes"]],
        "polys": [[[int(round(x)), int(round(y))] for x, y in poly] for poly in page.get("polys") or []],
        "width": int(page["width"]), "height": int(page["height"]), "angle": page.get("angle"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--raw", required=True, help="raw results (bench/collect_raw.py)")
    parser.add_argument("--corpus", default=str(BENCH / "corpus"))
    parser.add_argument("--folders", default=",".join(DEFAULT))
    args = parser.parse_args()
    import ocr_core

    known = spell_checker()
    if known is None:
        sys.exit("enchant-2 and a French dictionary are needed to freeze the verdicts.")
    asked, accepted = set(), set()

    def recording(words):
        result = known(words)
        asked.update(words)
        accepted.update(result or ())
        return result

    for folder in (TARGET / "raw", TARGET / "truth"):
        if folder.exists():
            shutil.rmtree(folder)
    (TARGET / "truth").mkdir(parents=True)
    # Page image of the optional real-engine test (tests/test_quality.py, OCR_TESTS_PADDLE=1)
    shutil.copy(Path(args.corpus) / "img" / f"{ENGINE_PAGE}.png", TARGET / f"{ENGINE_PAGE}.png")
    docs = set()
    for name in args.folders.split(","):
        pages = raw_pages(Path(args.raw) / name)
        if not pages:
            sys.exit(f"No raw page in {Path(args.raw) / name}")
        folder = TARGET / "raw" / name
        folder.mkdir(parents=True)
        for n, page in enumerate(pages, 1):
            (folder / f"page-{n}.json").write_text(json.dumps(slim(page), ensure_ascii=False), encoding="utf-8")
        ocr_core.build_pages([slim(p) for p in pages], recording)
        docs.add(name.rsplit("_", 1)[0])
    for doc in sorted(docs):
        shutil.copy(Path(args.corpus) / "truth" / f"{doc}.json", TARGET / "truth" / f"{doc}.json")
    (TARGET / "dictionary.json").write_text(json.dumps(
        {"asked": sorted(asked), "known": sorted(accepted)}, ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{TARGET}: {len(args.folders.split(','))} documents, {len(asked)} words checked.")


if __name__ == "__main__":
    main()
