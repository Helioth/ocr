# OCR

**Turn scanned documents, in French or in English, into clean, readable text, entirely on your own computer.**

OCR is a small GTK application for Linux. Drop PDF files or images on the window, press *Start OCR*, and each document gets a text file (`.txt`) or a Markdown file (`.md`) next to it. The recognition is done by [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR); what this project adds is everything around it: page cleaning, reading order, paragraphs, lists, tables, page headers and footers, words cut at a line end, and cautious corrections checked against dictionaries.

![The OCR window](docs/screenshot.png)

## French and English documents

The text rules are written and measured for documents **in French and in English**: dictionaries, words cut at a line end, abbreviations, accents, names after “Mme” or “Mr.”. The language is detected in each document; you can also choose it yourself. Words of the other language and foreign names are respected.

A document in a third language can be read if it uses the Latin alphabet, but nobody has measured how well. The interface is in English.

## Features

- **Several documents at once**, by drag and drop, file chooser or “Open with”. The engine is loaded once for the whole batch.
- **PDF, PNG, JPEG, TIFF, BMP and WebP.** Password-protected PDFs are supported.
- **Born-digital PDFs are not recognised again**: their exact text is taken as it is, page by page, in under a second per page.
- **Difficult pages**: skewed, upside-down, noisy, or with the other side showing through.
- **Layout**: columns, headings, paragraphs, lists, address blocks and tables come out in reading order. Page numbers and repeated headers and footers are removed, and the log shows what was taken out.
- **Corrections you can check**: misread accents, letters and digits are repaired only when a single known word fits. Every correction is written in the log.
- **Optional correction by a local language model** through [Ollama](https://ollama.com). Off by default, [for good reasons](#is-the-llm-correction-worth-it).
- **Command line** with readable or JSON output.

The steps and the reasons behind them are described in [docs/how-it-works.md](docs/how-it-works.md).

## Accuracy

Measured on synthetic pages: invented administrative documents, damaged the way a scanner would. The corpus generator is in [`bench/`](bench/README.md), so the figures can be reproduced.

**In French, 80 pages**

| Scan quality | Pages | Wrong characters |
| --- | --- | --- |
| Clean, 300 DPI | 18 | 0.04% |
| Light defects, 300 DPI | 8 | 0.01% |
| Average, 200 DPI | 18 | 0.28% |
| Poor, 150 DPI | 18 | 0.76% |
| Turned by 90° or 270° | 2 | 0.06% |
| Strong show-through, 200 DPI | 7 | 1.03% |
| Extreme, 150 DPI, faded and stained | 9 | 4.83% |
| **All pages** | **80** | **0.87%** |

**In English, 28 pages**

| Scan quality | Pages | Wrong characters |
| --- | --- | --- |
| Clean, 300 DPI | 8 | 0.44% |
| Average, 200 DPI | 8 | 0.58% |
| Poor, 150 DPI | 8 | 0.81% |
| Strong show-through, 200 DPI | 2 | 4.55% |
| Extreme, 150 DPI, faded and stained | 2 | 1.82% |
| **All pages** | **28** | **0.93%** |

Nearly half of the English errors are not misreadings: they come from one page header that the application cannot recognise as such, because it is printed only once. Without it the total is 0.50%, and 0.07% on clean pages. The English corpus is smaller than the French one, so its figures are less certain.

These figures come from synthetic pages. Real documents may do better or worse, and handwriting is not covered at all. Proofread anything that matters.

A scanned page takes about 45 seconds on a laptop processor with 4 threads and no graphics card, plus about 20 seconds to load the engine once per batch.

## Requirements

| Component | Needed for |
| --- | --- |
| Python 3 with GTK 3 (PyGObject), as `/usr/bin/python3` | the window |
| poppler command-line tools | reading PDF files |
| PaddleOCR 3.x in its own virtual environment | the recognition |
| `enchant-2` with a French and an English dictionary | joining cut words, corrections |
| Git | the update button |
| Ollama and a model (optional) | the LLM correction |

PaddleOCR takes about 1.5 GB of disk space with its models, and the first conversion downloads the models. PaddlePaddle publishes packages for Python 3.9 to 3.13 only. If your distribution ships a newer Python, as Fedora does, install one of these versions beside it and create the virtual environment with it; the window itself keeps using the system Python.

## Installation

**1. System packages**

```bash
# Debian, Ubuntu, Linux Mint
sudo apt install python3-gi gir1.2-gtk-3.0 python3-venv poppler-utils git enchant-2 hunspell-fr hunspell-en-us

# Fedora
sudo dnf install python3-gobject gtk3 poppler-utils git enchant2 hunspell-fr hunspell-en-US

# Arch Linux
sudo pacman -S python-gobject gtk3 poppler git enchant hunspell-fr hunspell-en_us

# openSUSE
sudo zypper install python3-gobject python3-gobject-Gdk typelib-1_0-Gtk-3_0 poppler-tools git enchant-tools myspell-fr_FR myspell-en_US
```

**2. PaddleOCR**

```bash
python3 -m venv ~/paddleocr/.venv
~/paddleocr/.venv/bin/pip install paddlepaddle==3.2.0 paddleocr==3.7.0
```

These are the versions the application was measured with; newer ones have not been tried.

For another location, set `OCR_PADDLE_PYTHON` to the Python of that environment, or the `paddle_python` key of `~/.config/ocr/settings.json`.

**3. The application**

```bash
git clone https://github.com/Helioth/ocr.git ~/Applications/OCR
bash ~/Applications/OCR/install.sh
```

`install.sh` checks the requirements, tells what is missing, and adds *OCR* to the application menu and to “Open with”. It writes a single file, `~/.local/share/applications/ocr.desktop`, and never installs packages.

To uninstall, delete that file, the application folder, `~/.config/ocr` and `~/.cache/ocr`.

## Usage

Start *OCR* from the application menu (Office), or run `ocr_app.py [files…]`.

- **Output**: next to each document by default, or in a folder of your choice. An existing file is replaced only after confirmation.
- **Language**: detected in each document, or imposed. Choose it yourself only when the text is very short.
- **Page markers**: `=== Page 2/5 ===` before each page, unless you turn them off.
- **Cancel** works at any time and leaves no partial file.
- **Log**: what was cleaned, straightened, removed or corrected, page by page. A page that was hard to read is reported.

### Command line

```bash
cd ~/Applications/OCR
PY=~/paddleocr/.venv/bin/python
$PY ocr_pipeline.py scan1.pdf scan2.jpg
$PY ocr_pipeline.py *.pdf --output-dir texts --markdown
$PY ocr_pipeline.py label.png --language en
$PY ocr_pipeline.py report.pdf --model gemma3:4b --overwrite
```

`--help` lists every option. In a terminal the progress is readable; otherwise, or with `--json`, each event is one JSON line. Exit codes: 0 success, 1 at least one failure, 2 invalid arguments, 130 cancelled.

For a protected PDF, prefer the `OCR_PDF_PASSWORD` variable to `--password`: other users of the computer can see the arguments of a running command.

### Is the LLM correction worth it?

Rarely. Once the dictionaries have done their work, few errors are left that a model could repair. With `gemma3:4b` on a laptop processor, poor pages went from 0.71% to 0.67% of wrong characters and average pages did not change, for 20 to 35 seconds more per page. English documents give the same picture (0.81% to 0.79% on poor pages). It may help on very bad scans: 1.82% to 1.65% on two extreme English pages, with one name damaged.

## Privacy

Documents are read on your computer and never uploaded. The network is used only to:

- download the PaddleOCR models, at the first conversion;
- contact GitHub, when you press *Update from GitHub*;
- talk to Ollama, at the address set by `OLLAMA_HOST` (this computer by default). Ollama's cloud models are not offered, because they would send your text to a server.

The technical log of the last batch is `~/.cache/ocr/last-run.log`. It can hold excerpts of your documents: read it before you attach it to a bug report. PDF passwords are never written to a log.

## Compatibility

| System | Status | What was checked |
| --- | --- | --- |
| Linux Mint 22.3, Cinnamon, x86-64 | **Tested** | daily use, real PaddleOCR, whole test suite |
| Fedora 45 | **Expected to work** | installer and test suite (window included) in a container, with a stand-in for PaddleOCR; the tests that need numpy and Pillow were not run there |
| openSUSE Tumbleweed | **Expected to work** | installer and the tests that need neither a window nor numpy and Pillow, in a container |
| Debian 13, Ubuntu 24.04 and 26.04, Arch Linux | **Expected to work** | nothing yet beyond the package names |
| Linux Mint MATE and Xfce, other GTK or Qt desktops, Wayland | **Expected to work** | nothing yet; the application uses only GTK 3 and freedesktop conventions |
| Python 3.14 or newer as the only Python | **Partially supported** | the window works, PaddleOCR needs an older Python beside it |
| ARM computers | **Unknown** | nothing |
| Alpine, NixOS, Windows, macOS | **Not supported** | |

A report from another system is welcome.

## Updating

*Update from GitHub*, in the *Versions* tab, shows the new version and its changes, then updates after confirmation. It refuses to touch a copy with local changes. By hand: `git pull --ff-only && bash install.sh`.

## Known limits

- No handwriting, no formulas, no text inside pictures or diagrams.
- Processor only: the application does not configure a graphics card.
- A capitalised word in the middle of a sentence is taken for a name and stays as it was read, even when it is wrong.
- On a very noisy page in small print, check the fine punctuation: a “;” may become a “:”.
- On a very damaged page, two columns separated by a narrow gap may be mixed.

## Contributing

Bug reports and improvements are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). For a security problem, see [SECURITY.md](SECURITY.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## Licence

[MIT](LICENSE). PaddleOCR and PaddlePaddle (Apache 2.0), poppler, enchant, the dictionaries and Ollama are separate projects with their own licences; none of them is included in this repository.
