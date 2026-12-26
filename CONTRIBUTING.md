# Contributing

Thank you for your interest in OCR. This is a small project maintained in spare time: answers may take a while.

## Reporting a bug

Open an issue with the bug report form. The most useful thing you can attach is a page that shows the problem, **as long as it holds nothing private**. A page made for the purpose, printed and scanned, is perfect. The technical log (`~/.cache/ocr/last-run.log`) may quote your documents: read it before you share it.

## Setting up

```bash
git clone https://github.com/Helioth/ocr.git
cd ocr
./run_tests.sh
```

The tests need the system packages of the [README](README.md#installation), a virtual display (`xvfb-run`), and numpy and Pillow for the system Python; on Debian, Ubuntu and Linux Mint: `sudo apt install xvfb python3-numpy python3-pil`. On Fedora: `xorg-x11-server-Xvfb python3-numpy python3-pillow`; on Arch Linux: `xorg-server-xvfb python-numpy python-pillow`; on openSUSE: `xvfb-run python3-numpy python3-Pillow`. The tests need neither PaddleOCR nor Ollama: both are replaced by small fakes. The suite takes about a minute.

```bash
./run_tests.sh -k layout            # only some tests, in one process
OCR_TESTS_JOBS=1 ./run_tests.sh     # one test after the other
OCR_TESTS_PADDLE=1 ./run_tests.sh   # also through the real PaddleOCR, a few minutes
```

## Code

| File | Role |
| --- | --- |
| `ocr_app.py` | GTK 3 window (system Python) |
| `ocr_pipeline.py` | processing, run with the Python of PaddleOCR |
| `ocr_layout.py` | reading order, paragraphs, lists, tables |
| `ocr_core.py` | text rules, checks of the LLM suggestions |
| `ocr_language.py` | French and English: dictionaries, word lists, detection |
| `ocr_ollama.py` | Ollama client |
| `ocr_update.py` | update from GitHub |
| `ocr_system.py` | names of the system packages on each distribution |
| `bench/` | quality bench |
| `reference/ocr_script_v5.sh` | the French shell script this application replaced; the tests compare the footer rules with it, so it stays unchanged |

- Standard library only, except PyGObject for the window and the packages that PaddleOCR brings for the pipeline.
- `ocr_layout.py`, `ocr_core.py` and `ocr_language.py` import nothing outside the standard library.
- Interface, messages, comments and documentation are in English. French appears only as data: word lists, examples, the LLM prompt for French documents.
- Thresholds are named constants, with the measurement that justifies them.

## Changing a text or layout rule

A rule that repairs one document can damage ten others, so a change comes with:

1. a test that fails without it;
2. the scores of the [bench](bench/README.md) before and after. Replaying the layout on saved results takes seconds.

The first rule of the project: **when in doubt, leave the text as it was read.** A visible error is better than a plausible wrong word.

## Pull requests

One subject per pull request, with the tests passing. By contributing you agree that your work is published under the [MIT licence](LICENSE).

## Versions and releases

Versions follow [semantic versioning](https://semver.org): a patch repairs, a minor version adds or changes the output text noticeably, a major version breaks the command line or the JSON protocol.

A release is made of the version in `ocr_version.py`, its entry in `CHANGELOG.md`, a commit on `main`, and a tag `vX.Y.Z`. The update button follows `main`, so `main` must always work.
