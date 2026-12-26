# How it works

This page describes what happens to a document between the scan and the text file, and why. The measurements behind each choice are in [bench/README.md](../bench/README.md).

The text rules exist for French and for English. They were first written for French, which most of the examples come from; [Language of the document](#language-of-the-document) tells what changes in English.

## 1. Reading the document

- `pdfinfo` gives the number and the size of the pages.
- `pdffonts` and `pdftotext` tell whether the PDF already holds text; `pdfimages -list` tells which share of each page is covered by an image.
- **The decision is made page by page.** A page covered at 80% or more by an image is a scan: it is read by the OCR even if it also holds text. That embedded text is used only when it agrees at 99.5% or more with the reading of the OCR (a digital page drawn on a letterhead image). Otherwise (a stamp, the rough OCR of a copier) the reading of the OCR is kept and the log gives the agreement. `--text-layer use` forces the embedded text.
- The text of an earlier OCR (invisible font of Tesseract or OCRmyPDF) is ignored.
- The other pages are rendered at 300 DPI by `pdftoppm`, as uncompressed images: 25 times faster to write than PNG, same pixels. Each image is deleted as soon as the page is read.
- An image file counts as one page per frame. A 16-bit scan is scaled down to 8 bits, without clipping.

## 2. Recognition (PaddleOCR)

The engine is PP-OCRv6 through PaddleOCR 3.x, with `lang="fr"`. PaddleOCR loads the same recognition model for French and for English, so this setting does not favour either. The settings were chosen on the bench:

- **Noise.** Before the reading, the grain of the paper and the isolated black dots of each page are measured, in under a second. A very noisy page (grain of 2.6 or more, or 20 isolated dots or more per 10,000 pixels) goes through a 3 × 3 median filter. On the bench, the extreme pages go from 7.6% to 4.9% of wrong characters. Clean, average and show-through pages are not filtered: they would gain almost nothing. Known limit: on a photocopy in small print, the filter may change a “;” into a “:” or a comma into a full stop.
- **Orientation.** A page scanned upside down or sideways is set upright (94% of wrong characters → 1.2%). The classifier is sometimes wrong on an upright page with little text, so a page that it turns is also read as it is, and the better reading is kept. This second reading is skipped when the first one is plainly good (at least 100 characters, mean confidence of at least 95%).
- **Detection on a reduced image** (1,920 pixels on the longest side): same lines found, three times faster. Each line is then recognised at full resolution.
- **Lower detection thresholds** (0.2 and 0.45 instead of 0.3 and 0.6), so that small isolated marks such as list numbers are kept.
- **Lost list numbers.** When a numbered list skips a number (“1. 2. 4.”), the place where it should be is cut out at full resolution, enlarged twice and read again. A failure of this second reading never makes the document fail.
- No UVDoc unwarping and no per-line orientation: both make the text worse. No OCRmyPDF pre-processing since 1.1.0: no measured gain.

## 3. Layout (`ocr_layout.py`)

### Language of the document

The language decides which dictionary and which word lists the rules below use (`ocr_language.py`). It is detected in each document, on its whole text, by counting its most frequent grammatical words (“le”, “des”, “dans” or “the”, “of”, “with”). The log gives the result. `--language fr` or `--language en`, or the *Language* choice of the window, imposes one.

- A document with too few such words (a label, a plan) or in a third language gets the French rules.
- A document that mixes both languages gets the rules of the one it uses most. Correct words of the other one are recognised when its dictionary is installed.

What changes in English:

| | French | English |
| --- | --- | --- |
| Main dictionary | French | American and British together (“color” and “colour”) |
| Accents | misread ones are replaced with another accent (“survéillance”) | none is expected: a stain read as an accent is removed (“löck” → “lock”); borrowed words stay (“café”, “résumé”) |
| Compounds | the dictionary decides | known when each part is (“cross-cut”, “part-time”) |
| Hyphen at a line end | removed when the joined word exists | the same, but kept before “up”, “in”, “on”, “by”, “to”, “off” (“follow-up”) |
| Letter confusions | the list below | the same, and j/i, h/n, b/h |
| Ordinals, decades | – | “the Sth of May” → “the 5th of May”, “196os” → “1960s” |
| Missing space | – | restored between a function word and a determiner (“ofthe” → “of the”) |
| Abbreviations, titles | “art.”, “env.”, “M.”, “Mme” | “approx.”, “Dept.”, “Mr.”, “Dr.” |

### Steps

**Skew.** It is measured on the polygons of the detected lines and compensated by calculation; the image is not rotated.

**Noise.** Boxes with a very low confidence, tiny isolated signs and characters that cannot belong to a French or English text (ideograms read in stains) are dropped. So are lines that are not text of the page:

- a line read with a confidence under 0.80, almost without known words, is dropped when its ink is pale: less than half the ink of the well-read lines of the page. This is the other side of the sheet seen through the paper, which PaddleOCR reads mirrored (“29nnoz19q 29b 39vs”);
- a pale line that looks printed in grey stays: names, or a plausible number;
- without an ink measure, only a line of at least two words, half of them mixing letters and digits, without any plausible number, is dropped;
- an address, a line in another language or a list of names stays, even when badly read. The log gives the text of each dropped line and the reason.

**Stray dots.** A dot read on a stain is removed after an article (“la.”, “the.”), or between two words known to the dictionaries (“qui.suit”, “saison. d'estivage”). It is never removed after an abbreviation (“etc.”, “sept.”, “éd.”), in an address or a file name, or between numbers.

**Headers and footers.** They are removed without touching the real text:

- a number alone is a page number only if it follows the pages (same offset on at least two pages) or if it is the line closest to the edge;
- another line is removed only if it repeats in the same band on at least two pages and on half of the pages, away from the text;
- two footnotes that differ only by their number stay;
- on a one-page document, a line at the edge whose first or last cell is the page number, and which looks like a running title, is removed;
- everything removed is listed in the log.

**Columns and blocks.** A recursive XY cut reads two columns one after the other, including a narrow side column, while a two-column “key / value” table stays a table.

**Lines and paragraphs.** Paragraphs, list items (•, -, 1., a), 1)…), hanging lists, shifted blocks (address, date), tables (cells separated by tabs) and headings (Markdown) are recognised. In ragged-right text, a sentence that plainly goes on is not cut.

**Words cut at a line end.** They are joined with the dictionaries: “collabo- rateurs” → “collaborateurs”, but “porte- parole” → “porte-parole”. Of 1,519 real typographic cuts in French, 0.3% keep their hyphen wrongly; of 4,035 in English, none. In return, an English compound whose joined form also exists loses its hyphen when the line ends just there (“half-” / “way” → “halfway”).

**Digits read as letters.** Corrected inside numbers only (“2o2s” → “2025”, “I402” → “1402”, “212 ooo” → “212 000”, “385,ooo” → “385,000”). Codes and words stay as they are (“1er”, “A4”, “CO2”, “ISO9001”, “Salle O12”).

**Misread words, without any LLM.** An unknown word is replaced when a single known word is one change away:

- the change is an accent (“survéillance” → “surveillance”) or, for words of at least 4 letters, a usual OCR confusion (l/i, I/l, rn/m, cl/d, c/e, v/y, m/n, 0/o, 1/l, 1/i);
- nothing is done when two words are possible (“dü”: “du” or “dû”), nor for a word that the document shows elsewhere on a line read with full confidence;
- **a capitalised word is taken for a name and stays** (“Zürich”, “Bašić”, “Le Châble”). It is corrected only where it starts a sentence that goes on in lower case, only towards a word of the main dictionary, and only if it has at least 7 letters or becomes a grammatical word of a closed list (“Volci le rapport” → “Voici le rapport”);
- the price of this rule: at the start of such a sentence, a name one confusion away from a grammatical word becomes that word (“Elie a présenté” → “Elle a présenté”), unless the document also has the name elsewhere or the dictionary knows it;
- a sign that the language does not use is read as a misplaced accent or a stain (“clótures” → “clôtures”, “penșion” → “pension”); well-written foreign names stay (“Dvořák”, “Łódź”);
- known limit: a lower-case foreign word whose bare letters make a French word is still changed (“la pošta” → “la posta”).

The exact text of a born-digital PDF is never changed. Every correction is written in the log.

**French spacing.** Repeated spaces are reduced. In a document that puts a space before “; : ! ? %”, the spaces lost by the OCR are restored.

## 4. LLM correction (optional)

Off by default: see [Is the LLM correction worth it?](../README.md#is-the-llm-correction-worth-it). When a model is chosen, only the words unknown to the dictionaries are sent to it, with a few dozen characters of context; a page without such a word is not sent. The model answers with at most 10 `{"find", "replace"}` pairs per page, in a format forced by a JSON schema, at zero temperature.

Each suggestion is compared with the text word by word. It is applied only if:

- it is local (100 characters at most, no line break), and the replaced text appears once in the page and covers whole words;
- no number is added, removed or changed, and no word is added or removed;
- the punctuation stays the same, except stray characters such as `|` and the hyphen of a word cut at a line end;
- the case of the kept letters does not change;
- every changed word is unknown to the dictionaries of both languages, and every replacement is known to them and spelled almost the same (at most 2 letters changed, plus one per 8 letters);
- it touches neither an acronym, a brand name nor a word in capitals, nor a name introduced by a title or an initial (“M. Piguet”, “Mme Anne Piguet”, “J. Piguet”). Other presumed names are corrected only in two narrow cases;
- the spacing around it does not change, except a missing space that the OCR often drops (“art.12”).

The refused suggestions and the reason of each refusal are written in the technical log. Remaining risk: an unknown word at the start of a sentence, a line or a list item, including a name, may be replaced with a known word of close spelling.

The prompt sent to the model is written in the language of the document.

If `enchant-2` or the dictionary of the language is missing, the step is skipped and the log says so. If Ollama fails, the document is still produced: that page and the following ones keep the text of PaddleOCR.

## 5. Assembly

- A line `=== Page n/m ===` before each page of a document of several pages (or a form feed, or nothing: `--page-marker`).
- The last classification footers are removed.
- The file is written atomically: an interrupted conversion leaves no partial file.

Intermediate files are in `~/.cache/ocr/work/`. They are deleted after a success or a cancellation. After a failure they are kept for diagnosis, then deleted after 7 days.

## Protocol between the interface and the pipeline

The interface starts one process per batch, `ocr_pipeline.py --serve`. It reads the documents to convert on its standard input, one JSON line each:

```json
{"input": "/path/scan.pdf", "output": "/path/scan.txt", "overwrite": false, "password": null}
```

It answers with one JSON event per line (`file`, `stage`, `progress`, `log`, `done`, `error`, `cancelled`), then `idle` when a document is finished, and stops at the end of its input. The password of a PDF therefore never appears on a command line.
