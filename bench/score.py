#!/usr/bin/env python3
"""Score OCR outputs of the bench corpus against the ground truth.

Two modes, standard library only (system Python):

    python3 bench/score.py --raw RESULTS/final [--levels moyen,fort] [--per-page] [--no-dict]
        re-runs the tool's layout (ocr_core.build_pages, current code) on raw
        PaddleOCR results (bench/collect_raw.py or ocr_pipeline.py --raw-dir)
        and scores each page: the way to measure a layout change in seconds;

    python3 bench/score.py --delivered RESULTS/tool
        scores the documents delivered by the tool (RESULTS/tool/<pdf>/document.txt,
        bench/run_tool.py): whole documents, page markers removed.

Columns: CER and WER (%), BoW-F1 (recognition, order-free), reading order,
recall / precision of the line breaks at unit boundaries (headings,
paragraphs, list items, table rows), footer lines left, seconds per page
(“cache” where images came from the cache of the bench: then the seconds
measure no reading, run.json or the raw pages say so with ``paddle_cache``).
"""

import argparse
import functools
import json
import statistics
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(BENCH.parent))

from metrics import aggregate, flat, page_scores, strip_page_markers  # noqa: E402

HEADING_KINDS = ("title", "subtitle", "h1", "h2")

LEVELS = ["propre", "leger", "moyen", "fort", "tourne", "extreme", "transparence"]


def load_truth(corpus):
    truth = {}
    for path in (corpus / "truth").glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        truth[data["name"]] = data
    return truth


def heading_units():
    """{document name: set of flattened headings}, from the contents of the corpus."""
    import corpus_content
    import corpus_content_en
    result = {}
    for doc in corpus_content.DOCUMENTS + corpus_content_en.DOCUMENTS:
        found = set()
        for block in doc["blocks"]:
            if block[0] in HEADING_KINDS:
                found.add(flat(block[1].replace("=", "")))
            elif block[0] == "cols":
                found.update(flat(b[1].replace("=", "")) for b in block[1] if b[0] in HEADING_KINDS)
        result[doc["name"]] = found
    return result


def markdown_headings(units, text, headings):
    """(truth headings on the page, of which marked “#”, “#” lines, of which true headings)."""
    import difflib
    marked = [flat(line.lstrip("#").strip()) for line in text.splitlines() if line.startswith("#")]

    def close(a, b):
        return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85

    on_page = [flat(u) for u in units if flat(u) in headings]
    found = sum(any(close(h, m) for m in marked) for h in on_page)
    right = sum(any(close(m, h) for h in headings) for m in marked)
    return len(on_page), found, len(marked), right


@functools.lru_cache(maxsize=None)
def spell_checker(language):
    """``known_words`` for the documents in ``language``, None without its dictionary."""
    import ocr_pipeline
    checker = ocr_pipeline.SpellChecker(language)
    return checker.known_words if checker.available else None


def language_of(pages):
    """Language of a document, detected as the tool does."""
    import ocr_language
    return ocr_language.detect(text for page in pages for text in page["texts"])


def raw_pages(folder):
    pages = []
    n = 1
    while (folder / f"page-{n}.json").is_file():
        pages.append(json.loads((folder / f"page-{n}.json").read_text(encoding="utf-8")))
        n += 1
    return pages


def score_raw(root, truth, levels, docs, use_dictionary, per_page, markdown, out_dir):
    import ocr_core
    rows, times, details = {}, {}, []
    headings, heading_counts = (heading_units() if markdown else {}), {}
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        doc, level = folder.name.rsplit("_", 1)
        if level not in levels or doc.split("_")[0] not in docs or doc not in truth:
            continue
        pages = raw_pages(folder)
        if not pages:
            continue
        language = language_of(pages)
        known = spell_checker(language) if use_dictionary else None
        _analysed, texts = ocr_core.build_pages(pages, known, markdown=markdown, language=language)
        for n, (text, units) in enumerate(zip(texts, truth[doc]["pages"]), 1):
            scores = page_scores(units, text, truth[doc]["footers"][n - 1])
            rows.setdefault(level, []).append(scores)
            details.append((folder.name, n, scores))
            if markdown:
                counts = markdown_headings(truth[doc]["pages"][n - 1], text, headings.get(doc, set()))
                total = heading_counts.setdefault(level, [0, 0, 0, 0])
                for k, value in enumerate(counts):
                    total[k] += value
            if out_dir:
                target = out_dir / folder.name
                target.mkdir(parents=True, exist_ok=True)
                (target / f"page-{n}.txt").write_text(text, encoding="utf-8")
        times.setdefault(level, []).extend(None if (p.get("paddle_cache") or {}).get("hits") else p["seconds"]
                                           for p in pages if p.get("seconds"))
    if markdown:
        print("| Markdown headings | level | headings of the document | marked “#” | “#” lines | right |")
        print("|---|---|---|---|---|---|")
        for level in levels:
            if level in heading_counts:
                on_page, found, marked, right = heading_counts[level]
                print(f"| | {level} | {on_page} | {found} ({100 * found / max(1, on_page):.0f} %) | {marked} "
                      f"| {right} ({100 * right / max(1, marked):.0f} %) |")
        print()
    return rows, times, details if per_page else []


def score_delivered(root, truth, levels, docs):
    rows, times = {}, {}
    for folder in sorted(p for p in root.iterdir() if p.is_dir()):
        document = folder / "document.txt"
        if not document.is_file():
            continue
        doc, level = folder.name.rsplit("_", 1)
        if level not in levels or doc.split("_")[0] not in docs or doc not in truth:
            continue
        units = [u for page in truth[doc]["pages"] for u in page]
        footers = [f for page in truth[doc]["footers"] for f in page]
        text = strip_page_markers(document.read_text(encoding="utf-8"))
        rows.setdefault(level, []).append(page_scores(units, text, footers))
        run = folder / "run.json"
        if run.is_file():
            info = json.loads(run.read_text(encoding="utf-8"))
            cached = (info.get("paddle_cache") or {}).get("hits")
            times.setdefault(level, []).append(None if cached else info["seconds"] / len(truth[doc]["pages"]))
    return rows, times


def print_table(title, rows, times, levels):
    print(f"| {title} | level | units | CER % | WER % | BoW-F1 % | order % | breaks R % | breaks P % "
          "| footers left | extra hyphens | s/page |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|")
    everything = []
    for level in levels + ["total"]:
        group = everything if level == "total" else rows.get(level)
        if not group:
            continue
        if level != "total":
            everything.extend(group)
        a = aggregate(group)
        t = times.get(level) if level != "total" else [x for lv in levels for x in times.get(lv, [])]
        # “cache”: some images came from the cache of the bench, the seconds measure no reading
        speed = "cache" if t and None in t else f"{statistics.mean(t):.0f}" if t else "–"
        print(f"| | {level} | {len(group)} | {100 * a['CER']:.2f} | {100 * a['WER']:.2f} | {100 * a['BoW_F1']:.1f} "
              f"| {100 * a['order']:.1f} | {100 * a['brk_recall']:.0f} | {100 * a['brk_prec']:.0f} "
              f"| {a['footers_left']} | {a['hyphens_kept']} | {speed} |")


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--raw", help="folder of raw PaddleOCR results (<pdf stem>/page-N.json)")
    mode.add_argument("--delivered", help="folder of delivered documents (<pdf stem>/document.txt)")
    parser.add_argument("--levels", default=",".join(LEVELS))
    parser.add_argument("--docs", default="A,B,C,D,K,L,M,N,O")
    parser.add_argument("--corpus", default=str(BENCH / "corpus"))
    parser.add_argument("--per-page", action="store_true")
    parser.add_argument("--no-dict", action="store_true", help="layout without dictionaries")
    parser.add_argument("--markdown", action="store_true", help="score the Markdown output")
    parser.add_argument("--save", help="raw mode: write the page texts into this folder")
    parser.add_argument("--title", default=None)
    args = parser.parse_args()
    truth = load_truth(Path(args.corpus))
    levels = [lv for lv in LEVELS if lv in args.levels.split(",")]
    docs = args.docs.split(",")
    if args.raw:
        rows, times, details = score_raw(Path(args.raw), truth, levels, docs, not args.no_dict, args.per_page,
                                         args.markdown, Path(args.save) if args.save else None)
        print_table(args.title or Path(args.raw).name, rows, times, levels)
        for name, n, scores in details:
            a = aggregate([scores])
            print(f"|   {name} p{n} | | | {100 * a['CER']:.2f} | {100 * a['WER']:.2f} | {100 * a['BoW_F1']:.1f} "
                  f"| {100 * a['order']:.1f} | {100 * a['brk_recall']:.0f} | {100 * a['brk_prec']:.0f} "
                  f"| {a['footers_left']} | {a['hyphens_kept']} | |")
    else:
        rows, times = score_delivered(Path(args.delivered), truth, levels, docs)
        print_table(args.title or Path(args.delivered).name, rows, times, levels)


if __name__ == "__main__":
    main()
