#!/usr/bin/env python3
"""Quick set of the bench (« jeu rapide »): five pages of the corpus.

PaddleOCR takes 40 to 50 s a page on a CPU: the whole corpus (80 pages) is
an hour.  These five pages hold the difficulties of the corpus, and are the
default of collect_raw.py and run_tool.py (``--all`` for the whole corpus):

- L_reglement_extreme, page 1: scan at 150 DPI with specks and JPEG 30
  (the median filter is applied), a numbered list whose small numbers are
  read again at full resolution;
- A_directive_tourne, page 1: page scanned sideways (turned by 270°);
- O_journal_moyen, page 1: narrow side column, list without dashes;
- M_rapport_transparence, page 3: the back of the sheet seen through the
  paper, a table of figures, a turn wrongly proposed by the classifier
  (the page is read upright again);
- N_rapport_fort, page 2: table of accounts in old-style figures
  (Garamond), hyphenation, median filter.

Each page becomes a one-page PDF (pdfseparate) with its own truth, in a
small corpus of the same form (``pdf/<doc>_<level>.pdf``,
``truth/<doc>.json``), scored with ``score.py --corpus <that folder>``.
Being alone, a page loses what depends on the other pages (a running
footer repeated on every page stays): compare versions on the same set.
"""

import json
import subprocess
from pathlib import Path

QUICK_SET = (("L_reglement_extreme", 1), ("A_directive_tourne", 1), ("O_journal_moyen", 1),
             ("M_rapport_transparence", 3), ("N_rapport_fort", 2))


def parse(spec):
    """``"L_reglement_extreme:1,O_journal_moyen:1"`` → [(stem, page)]."""
    pages = []
    for item in filter(None, (part.strip() for part in spec.split(","))):
        stem, _, page = item.rpartition(":")
        pages.append((stem, int(page)))
    return pages


def make_quick_corpus(corpus, pages, target):
    """One-page PDFs and truths of ``pages`` [(stem, page)] of ``corpus``,
    written into ``target`` (made again each time).  Returns ``target``."""
    corpus, target = Path(corpus), Path(target)
    for sub, pattern in (("pdf", "*.pdf"), ("truth", "*.json")):  # the set of an earlier run goes
        (target / sub).mkdir(parents=True, exist_ok=True)
        for old in (target / sub).glob(pattern):
            old.unlink()
    chosen = {}
    for stem, page in pages:
        doc = stem.rsplit("_", 1)[0]
        if chosen.setdefault(doc, page) != page:
            raise ValueError(f"{doc} : une seule page par document dans le jeu rapide ({chosen[doc]} et {page}).")
        source = corpus / "pdf" / f"{stem}.pdf"
        if not source.is_file():
            raise FileNotFoundError(f"{source} absent (bench/make_corpus.py).")
        pdf = target / "pdf" / f"{stem}.pdf"
        pdf.unlink(missing_ok=True)
        subprocess.run(["pdfseparate", "-f", str(page), "-l", str(page), str(source), str(pdf)], check=True)
        truth = json.loads((corpus / "truth" / f"{doc}.json").read_text(encoding="utf-8"))
        truth.update(pages=[truth["pages"][page - 1]], footers=[truth["footers"][page - 1]],
                     source={"pdf": source.name, "page": page})
        (target / "truth" / f"{doc}.json").write_text(json.dumps(truth, ensure_ascii=False, indent=1),
                                                      encoding="utf-8")
    return target


def add_arguments(parser):
    """--all and --set of collect_raw.py and run_tool.py."""
    parser.add_argument("--all", action="store_true",
                        help="whole corpus (--docs, --levels) instead of the quick set of five pages")
    parser.add_argument("--set", help="pages of the quick set, « <pdf stem>:<page>,… » (default: QUICK_SET)")


def selected_pdfs(args, out):
    """``(pdfs, corpus)``: the PDFs to read and the corpus that scores them:
    the quick set, made in ``out``/corpus, unless ``--all``."""
    if args.all:
        pdfs = [p for p in sorted((Path(args.corpus) / "pdf").glob("*.pdf"))
                if p.stem.split("_")[0] in args.docs.split(",") and p.stem.rsplit("_", 1)[1] in args.levels.split(",")]
        return pdfs, Path(args.corpus)
    corpus = make_quick_corpus(args.corpus, parse(args.set) if args.set else QUICK_SET, Path(out) / "corpus")
    return sorted((corpus / "pdf").glob("*.pdf")), corpus
