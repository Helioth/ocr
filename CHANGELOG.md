# Changelog

The versions before 1.2.0 were written for private use, with a French interface. Their entries are summarised here; the measurements are in `bench/README.md` and the original notes, in French, are in the Git history.

## 1.3.1 — 2026-12-27

- **Arch Linux: dictionaries found.** `hunspell` was missing from the packages to install. Without it enchant opens no dictionary, so words cut at a line end were joined without one.
- **Tests on six distributions.** Every change is now tested on Debian 13, Ubuntu 24.04 and 26.04, Fedora, Arch Linux and openSUSE Tumbleweed.

## 1.3.0 — 2026-12-26

**Documents in English.** Up to now the French rules were applied to every document, and they damaged correct English words: “cross-cut” became “cross-eut”, “part-time” became “part-tine”.

- **Language detected in each document**, French or English, and written in the log. A *Language* choice in the window and `--language auto|fr|en` on the command line impose one. A batch may mix both languages.
- **English rules.** American and British dictionaries, abbreviations, titles, compounds, stains read as accents (“löck” → “lock”), ordinals and decades (“the Sth of May” → “the 5th of May”, “196os” → “1960s”), words glued together (“ofthe” → “of the”) or cut at a line end without their hyphen (“neigh bouring” → “neighbouring”). The optional LLM correction gets an English prompt.
- **English bench.** 28 synthetic pages: 0.93% of wrong characters, against 1.03% with 1.2.0. The details are in `bench/README.md`.
- **Amounts.** Zeros all read as letters after a thousands separator are repaired in both languages: “385,ooo” → “385,000”.
- **Markdown.** A line of an English address (“14 Quay Street”) is no longer marked as a heading.
- **Documents in French.** The text is unchanged on the documents compared.

## 1.2.0 — 2026-12-26

First public version. The text produced is the same as with 1.1.5, byte for byte, on the documents compared.

- **English everywhere.** Window, messages, logs, command-line help, installer and documentation are in English. OCR remains made for documents in French: recognition, dictionaries, typography and the LLM prompt have not changed.
- **Other distributions.** The advice shown when a package is missing now uses the names and the command of the distribution in use: apt, dnf, pacman or zypper. On another system the package is described in plain words.
- **Numbers and dates.** Decimal point in the messages, dates as 2026-12-26.
- **Log files renamed.** `~/.cache/ocr/last-run.log` for the window and `~/.cache/ocr/command-line.log` for the command line. The files with the former French names are no longer written and can be deleted.
- **Project.** MIT licence, contribution guide and security policy.

## 1.1.5 — 2026-12-22

- **Short sentence starts repaired again.** A capitalised word that starts a sentence can become a grammatical word of a closed list, whatever its length: “Volci le rapport” → “Voici le rapport”, “Dcpuis mars” → “Depuis mars”. In return, a name one OCR confusion away from such a word is changed at that place (“Elie a présenté” → “Elle a présenté”), unless the document has it elsewhere or the dictionary knows it.
- **Foreign accent in a title.** A capitalised word of at least 7 letters takes the French accent when the result is a French word: “le fonds Hópitaux” → “le fonds Hôpitaux”. Names keep theirs (“Martínez”).

## 1.1.4 — 2026-12-22

- **Foreign names are no longer changed into ordinary words.** Version 1.1.3 turned “Bašić” into “Basic” and “Mušić” into “Music”. A capitalised word is now corrected only where it starts a sentence, only towards a French word, and beyond an accent only from 7 letters.
- **Lines printed in pale grey are kept.** A pale line that looks printed (names, a plausible number) is no longer taken for the other side of the sheet.
- **Tests.** The parallel runner checks that every process ran exactly the tests it was given. Before, a test that ended its process took the following ones with it, and the suite still said “OK”.
- **Bench.** Results taken from the cache are no longer shown as a reading speed.
- **Known limit.** “Salle 4 O12” becomes “Salle 4 012”.

## 1.1.3 — 2026-12-22

- **The dot of abbreviations is kept.** Version 1.1.2 removed it before a lower-case letter (“etc. et” → “etc et”), contrary to what its notes said.
- **Dropped lines.** The ink of each line is measured. Only pale lines without known words are dropped; addresses, lines in another language and lists of names stay. The log gives the text of each dropped line and the reason. Strong show-through: 1.87% → 1.03% of wrong characters.
- **Batch that could stay blocked.** Restoring a lost list number no longer stops the following documents.
- **Lists, codes, foreign signs, footers.** “ISO9001” and “Salle O12” stay as they are, “penșion” → “pension”, “Annexes 1” is no longer taken for a footer.
- **Bench and tests.** Quick set of five pages (4 minutes instead of an hour), cache of the PaddleOCR results, test suite in 4 processes. Whole bench: 0.93% → 0.87%.

## 1.1.2 — 2026-12-22

- **Very noisy pages are cleaned before reading**, by a 3 × 3 median filter. Extreme pages: 7.6% → 4.9% of wrong characters.
- **Show-through**: text of the other side, read mirrored, is dropped (8.8% → 1.9%).
- **Words cut at a line end**: 0.3% of wrongly kept hyphens over 1,519 real cuts, instead of 20%.
- **Old-style figures** (Garamond, Georgia): letters read inside a number are corrected, “2o2s” → “2025”.
- **Stray dots, narrow columns, lists without dashes, running titles** are handled better.
- **A sideways page is read once** when its reading is plainly good.
- **A digital page on a background image** keeps its embedded text when it agrees at 99.5% with the reading.
- **Clearer messages** after a crash, and `--output-dir` creates the folder. Whole bench: 1.87% → 0.93%.

## 1.1.1 — 2026-12-22

- **Scanned PDFs that already hold text** are decided page by page: a scanned page is always read again.
- **Headers and footers** are removed without touching a row of figures, a year used as a title or footnotes.
- **Misread letters** are corrected with the dictionaries, names are preserved.
- **Ragged-right text, narrow side columns, small list numbers and stray dots** are handled better.
- **A page wrongly turned** by the orientation classifier is read again as it is, and the better reading is kept.
- **16-bit TIFF images** are read correctly instead of giving a blank page.
- **The engine is loaded once per batch.** The password of a PDF goes through the standard input, never the command line. On the new bench documents: 7.4% → 0.25%.

## 1.1.0 — 2026-12-22

- **Layout rewritten**: columns, headings, paragraphs, lists, address blocks, tables, words cut at a line end. Wrong characters: 9.5% → 0.01% on clean pages, 9.6% → 0.09% on average pages, 39.6% → 0.80% on very damaged ones.
- **Skewed, upside-down and sideways pages** are straightened.
- **Headers, footers and page numbers** are removed.
- **Several documents at once**, output folder, Markdown output, page markers, images, born-digital and protected PDFs.
- **The LLM correction becomes optional** and only looks at words unknown to the dictionaries.
- **Faster**: about 45 s per page instead of more than 80. OCRmyPDF is no longer used.
- **Command line** with several files per call and readable progress.

## 1.0.1 to 1.0.6 — 2026-12-18 to 2026-12-19

- The LLM correction becomes more cautious, step by step: whole words only, no change of punctuation, spacing, case or number of words, names after a title or an initial never touched.
- Words cut at a line end can be joined.
- After a crash, the intermediate files are kept for diagnosis.

## 1.0.0 — 2026-12-18

First version of the application, which replaces a shell script (`reference/ocr_script_v5.sh`): window, choice of the local model, immediate cancellation, progress, log, atomic writing of the text, update from GitHub.
