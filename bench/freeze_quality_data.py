#!/usr/bin/env python3
"""Freeze bench pages for the quality test (tests/test_quality.py).

Copies, into tests/data/quality/ (French) or tests/data/quality-en/
(English), the raw PaddleOCR results of a few bench
documents (texts, scores, polygons: rounded, nothing else), their ground
truth, the verdicts of the dictionaries for the words the layout asks
about (so that the test does not depend on the dictionaries installed), and
the page image of the optional real-engine test.

    python3 bench/freeze_quality_data.py --raw RESULTS/v111 [--language en]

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

DEFAULT = {
    "fr": ["A_directive_fort", "B_proces_verbal_fort", "C_note_interne_fort", "D_lettre_fort",
           "A_directive_tourne", "K_bulletin_fort", "L_reglement_fort", "M_rapport_fort"],
    "en": ["EA_policy_extreme", "EB_minutes_fort", "EC_letter_fort", "ED_newsletter_fort"],
}
TARGETS = {"fr": ROOT / "tests" / "data" / "quality", "en": ROOT / "tests" / "data" / "quality-en"}
ENGINE_PAGES = {"fr": "B_proces_verbal_fort_p1"}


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
    parser.add_argument("--language", choices=sorted(DEFAULT), default="fr")
    parser.add_argument("--folders", help="documents to freeze (default: those of the language)")
    args = parser.parse_args()
    import ocr_core
    import ocr_language

    language, target = ocr_language.LANGUAGES[args.language], TARGETS[args.language]
    folders = args.folders.split(",") if args.folders else DEFAULT[args.language]
    known = spell_checker(language)
    if known is None:
        sys.exit(f"enchant-2 and a dictionary ({language.name}) are needed to freeze the verdicts.")
    asked, accepted, main_accepted = set(), set(), set()

    def recording(words, main_only=False):
        result = known(words, main_only)
        asked.update(words)
        (main_accepted if main_only else accepted).update(result or ())
        return result

    for folder in (target / "raw", target / "truth"):
        if folder.exists():
            shutil.rmtree(folder)
    (target / "truth").mkdir(parents=True)
    # Page image of the optional real-engine test (tests/test_quality.py, OCR_TESTS_PADDLE=1)
    if args.language in ENGINE_PAGES:
        engine_page = ENGINE_PAGES[args.language]
        shutil.copy(Path(args.corpus) / "img" / f"{engine_page}.png", target / f"{engine_page}.png")
    docs = set()
    for name in folders:
        pages = raw_pages(Path(args.raw) / name)
        if not pages:
            sys.exit(f"No raw page in {Path(args.raw) / name}")
        folder = target / "raw" / name
        folder.mkdir(parents=True)
        for n, page in enumerate(pages, 1):
            (folder / f"page-{n}.json").write_text(json.dumps(slim(page), ensure_ascii=False), encoding="utf-8")
        ocr_core.build_pages([slim(p) for p in pages], recording, language=language)
        docs.add(name.rsplit("_", 1)[0])
    for doc in sorted(docs):
        shutil.copy(Path(args.corpus) / "truth" / f"{doc}.json", target / "truth" / f"{doc}.json")
    (target / "dictionary.json").write_text(json.dumps(
        {"asked": sorted(asked), "known": sorted(accepted), "main": sorted(main_accepted)},
        ensure_ascii=False, indent=0), encoding="utf-8")
    print(f"{target}: {len(folders)} documents, {len(asked)} words checked.")


if __name__ == "__main__":
    main()
