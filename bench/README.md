# Quality bench

The bench measures what the tool really delivers, page by page, against a known text: right characters, reading order, structure, headers and footers removed, time. Every setting of the tool was chosen from its measurements.

The corpus is **entirely synthetic**: invented administrative documents, in French and in English (fictitious names, amounts and references), rendered with ordinary office fonts, then damaged the way a scanner would. No real document is used or needed.

## Vocabulary

The identifiers of the documents and levels are French. They are part of file names and saved results, so they stay as they are.

| Level | Meaning | Damage |
| --- | --- | --- |
| `propre` | clean | 300 DPI, no defect |
| `leger` | light | 300 DPI, ±0.6°, slight blur, grey paper, noise, JPEG 80 |
| `moyen` | average | 200 DPI, ±1.5°, blur, uneven lighting, less contrast, show-through, stains, JPEG 45 |
| `fort` | poor | 150 DPI, ±2.8°, blur, very uneven lighting, low contrast, strong noise, JPEG 30; B, K and EB as 1-bit photocopies; page 2 of C upside down |
| `tourne` | turned | document A only: page 1 turned by 90°, page 2 by 270°, 4° skew |
| `extreme` | extreme | A, D, L, N, O, EA: 150 DPI, ±1.5°, faded ink, strong noise, 1,500 stains, JPEG 30 |
| `transparence` | show-through | C, M, N, EC: 200 DPI, ±1°, other side visible at 25% of its ink, JPEG 40 |

| Document | Contents |
| --- | --- |
| A `directive` | internal directive: numbered headings, bullets, a) b) c), amounts, acronyms, names with titles, classification footer |
| B `proces_verbal` | minutes: 4-column table, dashed lists, a page in two columns, cut words |
| C `note` | internal note: 1) 2) 3) lists, percentages, dates, “Page n sur 2” footer |
| D `lettre` | letter: sender and address blocks, right-aligned date, borderless table, running header |
| K | newsletter: ragged-right text beside a narrow side column |
| L `reglement` | regulations in Courier: 14 articles whose number stands far from the text |
| M `rapport` | annual report: year as a title, footnotes, table of figures, an almost empty page |
| N `rapport` | annual report in Garamond: old-style figures, automatic hyphenation, 45 numbers |
| O `journal` | one-page newspaper: narrow agenda on the right, list whose dashes are lost |

The English corpus is separate (`--language en`): two pages per document, at the levels `propre`, `moyen` and `fort`, plus one document at `extreme` and one at `transparence`.

| Document | Contents |
| --- | --- |
| EA `policy` | internal policy in British English: numbered headings, bullets, (a) (b) (c), amounts in pounds, names with titles, “Page n of 2” footer |
| EB `minutes` | minutes in American English: table, dashed lists, two columns, automatic hyphenation |
| EC `letter` | letter: address blocks, borderless table, contractions, borrowed words, header from page 2 on |
| ED `newsletter` | newsletter in Garamond: old-style figures, narrow side column, automatic hyphenation |

## Files

| File | Role |
| --- | --- |
| `corpus_content.py`, `corpus_content_en.py` | text and structure of the documents |
| `make_corpus.py` | rendering, damage, image-only PDFs, known text |
| `metrics.py` | metrics |
| `quick_set.py` | quick set of five pages |
| `run_tool.py` | runs the real tool, like the window does |
| `collect_raw.py` | raw results of PaddleOCR, with the settings of several versions |
| `score.py` | scores the delivered texts, or replays the layout on raw results |
| `add_ink.py` | adds the ink measure to raw results older than 1.1.3 |
| `run_llm.py` | measures the optional LLM correction |
| `freeze_quality_data.py` | freezes a few pages for `tests/test_quality.py` |

## Metrics

- **CER / WER**: edit distance in characters / words, as a share of the known text. Case, accents, digits and punctuation count; apostrophes, dashes, spaces and bullets are unified. The reading order counts.
- **BoW-F1**: recognised words, whatever their order.
- **Order**: share of the recognised words that are in the order of the document.
- **Breaks R / P**: recall and precision of the line breaks between headings, paragraphs, list items and table rows.
- **Footers left**: headers, footers and page numbers still in the text.
- **s/page**: seconds per page. Compare these only with each other: they were measured with 4 threads at low priority, often on a busy computer.

## Usage

You need the Python of PaddleOCR (numpy, OpenCV, Pillow), `img2pdf`, the hyphenation patterns `hyphen-fr` (and `hyphen-en-us`), and these fonts (Debian names): `fonts-crosextra-carlito fonts-liberation fonts-dejavu-core fonts-lato fonts-urw-base35 fonts-ebgaramond-extra`.

```bash
# 1. Corpus: 40 PDFs, 80 pages, about 3 minutes
~/paddleocr/.venv/bin/python bench/make_corpus.py --out bench/corpus

# 2. The real tool on the quick set: 5 pages, about 4 minutes
python3 bench/run_tool.py --out bench/results/quick --threads 4
python3 bench/score.py --delivered bench/results/quick --corpus bench/results/quick/corpus

#    On the whole corpus: about an hour
python3 bench/run_tool.py --out bench/results/tool --threads 4 --all
python3 bench/score.py --delivered bench/results/tool

# 3. A change of layout or text rule, replayed on the raw results in seconds
python3 bench/score.py --raw bench/results/tool/raw --per-page
python3 bench/score.py --raw bench/results/tool/raw --markdown
python3 bench/score.py --raw bench/results/tool/raw --no-dict

# 4. LLM correction (refuses to start if Ollama has another model loaded)
python3 bench/run_llm.py --raw bench/results/tool/raw --model gemma3:4b
```

The English corpus (14 PDFs, 28 pages) follows the same steps:

```bash
~/paddleocr/.venv/bin/python bench/make_corpus.py --language en --out bench/corpus/en
python3 bench/run_tool.py --out bench/results/en --threads 4 --all --corpus bench/corpus/en --docs EA,EB,EC,ED
python3 bench/score.py --raw bench/results/en/raw --corpus bench/corpus/en --docs EA,EB,EC,ED --per-page
```

`bench/corpus` and `bench/results` are ignored by Git.

### Quick set

| Page | Difficulties |
| --- | --- |
| L extreme p. 1 | stains, median filter, small list numbers read a second time |
| A tourne p. 1 | page scanned sideways |
| O moyen p. 1 | narrow side column, list without dashes |
| M transparence p. 3 | show-through, table of figures, page that the classifier wrongly turns |
| N fort p. 2 | accounts in old-style figures, hyphenation, median filter |

Read its results page by page: M transparence p. 3 is almost empty, has about 42% of wrong characters and dominates the total. `--set "<pdf>:<page>,…"` chooses other pages.

### Cache of the PaddleOCR results

Reading an image takes about 45 seconds, so the bench keeps the results of PaddleOCR. The cache is a measuring tool: the application uses it only if `OCR_PADDLE_CACHE` names a folder. `run_tool.py` and `collect_raw.py` turn it on (`~/.cache/ocr-bench/paddle` by default); `--no-cache` reads everything again.

- The key covers all that changes a reading: the bytes of the image after pre-processing, the options and settings, the versions of the libraries, the model files and the list of saved fields. A change of rendering, filter or setting therefore triggers new readings by itself; a change of layout or text rule does not need any.
- An entry that would not come back identical is not saved, and asking for a field that is not saved is an error, never a silent absence.
- Pages taken from the cache show “cache” instead of seconds: they say nothing about speed.

## Results

### French corpus

Layout replayed on the whole corpus (40 PDFs, 80 pages) with the raw results of 1.1.2. CER and WER in %. Versions 1.1.4 and 1.1.5 give the same scores on every page as 1.1.3, and 1.2.0 does not change the text rules. In 1.3.0, the texts of the 8 documents of `tests/data/quality` are identical, in text and in Markdown.

| Level | Pages | CER | WER | Breaks R / P | Footers left |
| --- | --- | --- | --- | --- | --- |
| propre | 18 | 0.04 | 0.26 | 100 / 100 | 0 |
| leger | 8 | 0.01 | 0.11 | 100 / 100 | 0 |
| moyen | 18 | 0.28 | 1.27 | 100 / 100 | 1 |
| fort | 18 | 0.76 | 4.54 | 100 / 100 | 1 |
| tourne | 2 | 0.06 | 0.53 | 100 / 100 | 0 |
| extreme | 9 | 4.83 | 16.74 | 100 / 98 | 0 |
| transparence | 7 | 1.03 | 1.59 | 98 / 100 | 0 |
| **total** | 80 | **0.87** | 3.44 | 100 / 100 | 2 |

- **Weakest document**: O extreme, about 16% in 1.1.2. The narrow gap between the article and the agenda disappears, and PaddleOCR finds boxes that cross it.
- **Footers left**: O moyen and O fort, a one-page document whose page number was not read. Nothing then tells that line from the text.
- **Numbers of N** (old-style figures), right out of 45 in 1.1.2: propre 45, moyen 42, fort 39, extreme 29, transparence 44.
- **Markdown** (1.1.0): 90 to 94% of the headings are marked `#`, and every `#` line is a real heading.

### English corpus

Layout replayed on the same raw results (14 PDFs, 28 pages) with 1.2.0, which applied the French rules to every document, and with 1.3.0. CER and WER in %.

| Level | Pages | CER 1.2.0 | CER 1.3.0 | WER 1.2.0 | WER 1.3.0 |
| --- | --- | --- | --- | --- | --- |
| propre | 8 | 0.57 | 0.44 | 1.22 | 0.74 |
| moyen | 8 | 0.66 | 0.58 | 2.02 | 1.54 |
| fort | 8 | 0.91 | 0.81 | 3.40 | 2.87 |
| extreme | 2 | 2.07 | 1.82 | 13.83 | 11.86 |
| transparence | 2 | 4.55 | 4.55 | 3.99 | 3.99 |
| **total** | 28 | **1.03** | **0.93** | 3.22 | 2.64 |

- Breaks R / P: 100 / 100 at every level. Reading order: 100%.
- **Header of the letter** (EC): printed only on page 2, it repeats nowhere, so nothing tells it from the text and it stays on the four scans. This single line makes 172 of the 369 wrong characters. Without it: total 0.50, propre 0.07, moyen 0.21, fort 0.44.
- **Damage done by the French rules.** 1.2.0 changed words that had been read right: “cross-cut” → “cross-eut”, “flat-rate” → “fiat-rate”, “part-time” → “part-tine”, and removed the dot of “Inc.”.
- **Corrections of 1.3.0**: every changed word is a word of the document.

### Progress by version

CER in %. The corpus grew with the versions, so compare only inside a row.

| Comparison | Pages | Before | After |
| --- | --- | --- | --- |
| 1.0.6 → 1.1.0, clean / average / poor, A to C | 24 | 9.47 / 9.58 / 39.55 | 0.01 / 0.09 / 0.80 |
| 1.1.0 → 1.1.1, clean / average / poor, K to M | 21 | 6.46 / 8.82 / 7.06 | 0.04 / 0.11 / 0.60 |
| 1.1.1 → 1.1.2, whole corpus | 80 | 1.87 | 0.93 |
| 1.1.2 → 1.1.3, whole corpus | 80 | 0.93 | 0.87 |

In 1.1.2 one document got slightly worse: B fort, a 1-bit photocopy, 0.62 → 0.68%, because of the median filter. In 1.1.3 no page did.

## Why these settings

### PaddleOCR

Documents A to C, layout of 1.1.0, time of PaddleOCR on a busy computer. The upside-down page is C fort p. 2.

| Setting | CER average | CER poor, upright | CER upside down | s/page | Decision |
| --- | --- | --- | --- | --- | --- |
| **Page orientation, detection at 1,920 px, no OCRmyPDF, 300 DPI** | **0.09** | **0.82** | **1.18** | **49** | adopted |
| 1.0.6: OCRmyPDF, full resolution, no orientation | 0.18 | 1.28 | 93.98 | 82 | dropped |
| OCRmyPDF and orientation, full resolution | – | 0.93 | 1.61 | 87 | OCRmyPDF brings nothing |
| No OCRmyPDF, full resolution, no orientation | 0.16 | 1.43 | – | 80 | |
| OCRmyPDF, detection at 1,920 px | 0.19 | 1.12 | – | 49 | |
| OCRmyPDF, detection at 1,280 px | 0.24 | 1.08 | – | 38 | damages clean pages |
| OCRmyPDF, 200 DPI | – | 1.16 | – | 60 | no better |
| OCRmyPDF, orientation of each line | – | 6.04 | – | 89 | keep off |
| OCRmyPDF, UVDoc unwarping | – | 4.52 | – | 91 | keep off |

Detection thresholds, measured on L (14 list numbers) at clean / average / poor:

| Setting | Numbers kept | CER of L | s/page | Decision |
| --- | --- | --- | --- | --- |
| 1,920 px, 0.3 / 0.6 | 14 / 14 / 12 | 0.07 / 0.33 / 0.93 | 40 | |
| 2,560 px | 14 / 14 / 13 | 0.00 / 0.46 / 0.93 | 51 | 28% slower |
| **1,920 px, 0.2 / 0.45** | **14 / 14 / 13** | **0.07 / 0.20 / 0.86** | **40** | adopted |

### Median filter

A page is filtered when the grain of the paper reaches 2.6 or when there are 20 isolated dots per 10,000 pixels. The grain is an Immerkær estimate on the page averaged at 75 DPI, taken on the white paper; an isolated dot is a dark pixel alone in its 5 × 5 window.

| Level | Grain | Isolated dots | Filtered |
| --- | --- | --- | --- |
| propre, leger | 0.00 to 0.82 | 0 to 1.7 | no |
| transparence | 1.14 to 1.19 | 0.8 to 1.6 | no |
| moyen, tourne | 2.03 to 2.15 | 3.2 to 12.2 | no |
| fort, grey scans | 3.02 to 3.25 | 3.5 to 10 | yes |
| fort, 1-bit photocopies | 1.5 to 7.2 | 38 to 117 | yes |
| extreme | 3.89 to 4.05 | 4.4 to 7.0 | yes |

Effect on the CER: extreme 7.62 → 4.88, fort 0.80 → 0.77. Filtering the show-through pages would make them worse (8.80 → 14.12): it thins the letters and makes the other side easier to read.

### Show-through

The text of the other side has 0.15 to 0.37 of the ink of the well-read lines of its page. Lines of the right side read with a confidence under 0.80, the only ones that may be dropped, have at least 0.92, except an isolated “7” (0.61). The threshold is at one half. On the 80 pages, 23 lines are dropped, all from the other side; none shares a word with the true text.

At 42% of the ink of the other side, PaddleOCR read it as real lines on almost every page, far beyond an ordinary scan. The level therefore uses 25%, which stays plainly visible.

### Dictionaries

- French, accents alone, in 1.1.0: poor pages 0.85 → 0.78%. On the raw results of eleven other settings: 88 corrections, all right.
- French, accents and letter confusions, in 1.1.1: 211 corrections over all the raw results, none wrong.
- English: on 85,000 words of technical documentation, 17 words are changed, nearly all of them identifiers or names in lower case (“runc”, “intl”, “walters”). On a real page, the words read with full confidence are never changed.
- English words cut at a line end: of 4,035 cuts, none keeps its hyphen wrongly. Of 499 compounds cut at their own hyphen, 32 lose it, all with an accepted joined form (“halfway”, “runtime”, “nonstandard”).
- French: of 1,519 typographic cuts at a line end, 5 hyphens are wrongly kept (0.3%, English words).

### LLM correction

`gemma3:4b`, processor only. French, documents A to D, layout of 1.1.1:

| Level | Pages sent | CER before → after | Useful / neutral / harmful | Refused | s per page sent |
| --- | --- | --- | --- | --- | --- |
| moyen | 7 of 8 | 0.08 → 0.08 | 0 / 0 / 0 | 14 | 21 |
| fort | 7 of 8 | 0.71 → 0.67 | 4 / 1 / 0 | 15 | 26 |

English, the four documents, layout of 1.3.0 before its last two rules (decades such as “19sos”, cuts whose hyphen is lost):

| Level | Pages sent | CER before → after | Useful / neutral / harmful | Refused | s per page sent |
| --- | --- | --- | --- | --- | --- |
| moyen | 6 of 8 | 0.60 → 0.58 | 2 / 0 / 0 | 10 | 28 |
| fort | 8 of 8 | 0.81 → 0.79 | 2 / 1 / 0 | 10 | 28 |
| extreme | 2 of 2 | 1.82 → 1.65 | 6 / 0 / 1 | 1 | 43 |

The harmful change is a misread name taken for another word (“Rochforo”, for “Rochford”, → “Rochefort”).

The unknown words are mostly names, so almost every page is sent for a very small gain. This is why the correction is off by default.
