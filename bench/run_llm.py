#!/usr/bin/env python3
"""Measure the optional LLM correction step on the bench.

    python3 bench/run_llm.py --raw RESULTS/tool/raw --model gemma3:4b [--levels leger,moyen,fort]
        [--docs EA,EB,EC,ED for the English corpus]

For each page: layout of the raw PaddleOCR result (as the tool does), then
the tool's own correction step (words unknown to the dictionaries sent to
the model with their context, every proposal validated by
ocr_core.apply_corrections), and the score before and after against the
ground truth.  Every applied correction is also judged alone: it repairs
(fewer character errors), changes nothing, or damages the text.

The script refuses to start when Ollama has another model loaded (a
benchmark may be running on the machine); --force skips that check.
--dry-run only lists the suspect words (no model is called).
"""

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

BENCH = Path(__file__).resolve().parent
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(BENCH.parent))

import ocr_core  # noqa: E402
import ocr_ollama  # noqa: E402
import ocr_pipeline  # noqa: E402
from metrics import flat, levenshtein, page_scores  # noqa: E402
from score import LEVELS, language_of, load_truth, raw_pages  # noqa: E402


def char_errors(units, text):
    return levenshtein(flat(" ".join(units)), flat(text))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--raw", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--levels", default="leger,moyen,fort")
    parser.add_argument("--docs", default="A,B,C,D")
    parser.add_argument("--corpus", default=str(BENCH / "corpus"))
    parser.add_argument("--out", help="JSON file for the details")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="count the suspect words, call no model")
    args = parser.parse_args()
    loaded = [] if args.dry_run else [m.get("name") for m in ocr_ollama._request("/api/ps").get("models", [])]
    if not args.force and any(name != args.model for name in loaded):
        sys.exit(f"Ollama already has another model loaded ({', '.join(loaded)}): a benchmark may be "
                 "running. Try again later (or --force).")
    checkers = {}
    truth = load_truth(Path(args.corpus))
    levels = [lv for lv in LEVELS if lv in args.levels.split(",")]
    results = []
    for folder in sorted(p for p in Path(args.raw).iterdir() if p.is_dir()):
        doc, level = folder.name.rsplit("_", 1)
        if level not in levels or doc.split("_")[0] not in args.docs.split(",") or doc not in truth:
            continue
        pages = raw_pages(folder)
        language = language_of(pages)
        checker = checkers.setdefault(language.code, ocr_pipeline.SpellChecker(language))
        if not checker.available:
            sys.exit(f"enchant-2 and a dictionary are needed ({language.name}).")
        _pages, texts = ocr_core.build_pages(pages, checker.known_words, language=language)
        for n, text in enumerate(texts, 1):
            units = truth[doc]["pages"][n - 1]
            unknown = checker.unknown(ocr_core.words_of(text)) or set()
            words = ocr_core.suspicious_words(text, unknown)
            entry = {"page": f"{folder.name} p{n}", "level": level, "words": words, "seconds": 0.0,
                     "before": char_errors(units, text), "chars": len(flat(" ".join(units))),
                     "applied": [], "rejected": 0, "problem": None}
            corrected = text
            if words and not args.dry_run:
                prompt = ocr_core.build_prompt(text, words, language)
                num_ctx = ocr_core.context_size_for([prompt], ocr_pipeline.NUM_PREDICT)
                started = time.monotonic()
                corrected, applied, rejected, problem = ocr_pipeline.correct_page(
                    args.model, text, words, num_ctx, checker)
                entry["seconds"] = round(time.monotonic() - started, 1)
                entry["rejected"], entry["problem"] = len(rejected), problem
                for item in applied:
                    alone = text.replace(item["find"], item["replace"], 1)
                    delta = char_errors(units, alone) - entry["before"]
                    entry["applied"].append({"find": item["find"], "replace": item["replace"], "delta": delta})
            entry["after"] = char_errors(units, corrected)
            entry["order_after"] = page_scores(units, corrected)["lcs"]
            results.append(entry)
            verdicts = " ".join(f"{a['find']!r}→{a['replace']!r}({a['delta']:+d})" for a in entry["applied"])
            print(f"{entry['page']}: {len(words)} suspects, {entry['seconds']} s, "
                  f"errors {entry['before']} → {entry['after']} {verdicts}", flush=True)
    print()
    print("| level | pages | calls | CER before % | CER after % | corrections: useful / neutral / harmful "
          "| refused | s per page sent | s per page (mean) |")
    print("|---|---|---|---|---|---|---|---|---|")
    for level in levels:
        rows = [r for r in results if r["level"] == level]
        if not rows:
            continue
        chars = sum(r["chars"] for r in rows)
        called = [r for r in rows if r["words"]]
        applied = [a for r in rows for a in r["applied"]]
        good = sum(a["delta"] < 0 for a in applied)
        bad = sum(a["delta"] > 0 for a in applied)
        mean_called = statistics.mean(r["seconds"] for r in called) if called else 0.0
        mean_all = sum(r["seconds"] for r in rows) / len(rows)
        print(f"| {level} | {len(rows)} | {len(called)} | {100 * sum(r['before'] for r in rows) / chars:.2f} "
              f"| {100 * sum(r['after'] for r in rows) / chars:.2f} | {good} / {len(applied) - good - bad} / {bad} "
              f"| {sum(r['rejected'] for r in rows)} | {mean_called:.0f} | {mean_all:.0f} |")
    if args.out:
        Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
