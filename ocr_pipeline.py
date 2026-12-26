#!/usr/bin/env python3
"""OCR pipeline: scanned PDF (or image) in, text file out.

Runs with the Python interpreter of the PaddleOCR virtual environment
(``~/paddleocr/.venv/bin/python`` by default); the GUI starts it as a child
process.  It can also be used on its own::

    ~/paddleocr/.venv/bin/python ocr_pipeline.py document.pdf [other.pdf …]

Steps, for each file:

1. reading: page count, existing text layer (a PDF “born digital” has
   exact text: it can be used instead of the OCR), rendering of the other
   pages at 300 DPI (pdftoppm, uncompressed images), or the image itself;
2. PaddleOCR text recognition: page orientation (0/90/180/270°) by
   PaddleOCR's classifier, text detection on the page reduced to 1920 px,
   recognition of each line on the full-resolution image;
3. layout (ocr_layout): skew, noise, running headers and footers, columns,
   paragraphs, lists, tables, words cut at a line end;
4. optional: conservative corrections of the words unknown to the
   dictionaries by a local LLM (Ollama), validated one by one;
5. assembly (page markers, plain text or Markdown) and atomic write of
   ``<name>.txt`` (or ``.md``) next to the document or in --output-dir.

Progress is reported as JSON lines on standard output when it is not a
terminal (or with --json), as readable text otherwise (or with
--human).  Exit status: 0 success, 1 error (at least one file), 2 invalid
arguments, 130 cancelled.
"""

import argparse
import contextlib
import difflib
import json
import math
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import ocr_core
import ocr_language
import ocr_layout
import ocr_ollama
import ocr_system

DPI = 300
NUM_PREDICT = 1024
LLM_TIMEOUT = 1800.0
CACHE_ROOT = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ocr"
WORK_ROOT = CACHE_ROOT / "work"
CLI_LOG = CACHE_ROOT / "command-line.log"

# PaddleOCR settings, chosen on the bench (bench/README.md):
# - page orientation classifier on: pages scanned upside down or sideways are
#   read (CER 94 % -> 1.2 % on such a page), no wrong rotation measured;
# - text detection on the page reduced to 1920 px (longest side): the same
#   lines are found, detection is 3 to 4 times faster, recognition still
#   reads the full-resolution image;
# - document unwarping and per-line orientation stay off: both lose text;
# - lower detection thresholds (1.1.1; PaddleOCR defaults 0.3 and 0.6): small
#   isolated marks such as list numbers left of a wide blank are kept more
#   often, at the same speed and with no new noise measured (bench/README.md).
#   A page turned by the classifier is checked (read_page).
PADDLE_SETTINGS = dict(
    use_doc_orientation_classify=True,
    use_doc_unwarping=False,
    use_textline_orientation=False,
    text_det_limit_type="max",
    text_det_limit_side_len=1920,
    text_det_thresh=0.2,
    text_det_box_thresh=0.45,
    lang="fr",
)

# Relative cost of each step (seconds per page, PaddleOCR initialisation
# once), used to weight the progress bar.  Measured on the bench corpus,
# CPU only: pdftoppm 1 s, PaddleOCR 30-50 s, layout < 0.1 s, targeted LLM
# corrections 0 s (page without unknown word) to 20 s.  Only completed work
# advances the bar.
WEIGHT_RENDER = 1.0
WEIGHT_PADDLE_INIT = 4.0
WEIGHT_PADDLE = 40.0
WEIGHT_TEXT_PAGE = 0.2
WEIGHT_LAYOUT = 0.5
WEIGHT_LLM = 15.0

# A page whose images cover this share of its area is a scan: its text layer,
# if any, is a stamp, a copier's or an earlier OCR, not the page's own text.
FULL_PAGE_IMAGE = 0.80
IMAGE_MAGIC = {
    b"\x89PNG": "PNG", b"\xff\xd8\xff": "JPEG", b"II*\x00": "TIFF", b"MM\x00*": "TIFF", b"BM": "BMP",
}


class PipelineError(Exception):
    """A step failed; the message is shown to the user as is.

    ``reason`` names the failures an interface can act on: "password" (the
    PDF needs its opening password), "bad_password".
    """

    def __init__(self, message, reason=None):
        super().__init__(message)
        self.reason = reason


class Cancelled(BaseException):
    """SIGTERM/SIGINT received.

    A BaseException, like KeyboardInterrupt, so that the ``except Exception``
    clauses that keep the document going never swallow a cancellation.
    """


# ---------------------------------------------------------------------------
# Progress reporting
# ---------------------------------------------------------------------------


class Reporter:
    """Progress of the pipeline: JSON lines (GUI, scripts) or plain text (terminal)."""

    def __init__(self, stream, human=False):
        self.stream = stream
        self.human = human
        self.total = 1.0
        self.done = 0.0
        self.kept_workdir = None

    def emit(self, kind, **fields):
        if self.human:
            self._print_human(kind, fields)
            return
        fields["type"] = kind
        self.stream.write(json.dumps(fields, ensure_ascii=False) + "\n")
        self.stream.flush()

    def _print_human(self, kind, fields):
        line = None
        if kind == "file":
            line = f"\n[{fields['index']}/{fields['total']}] {fields['path']}"
        elif kind == "stage":
            line = f"  Step {fields['number']}/{fields['total']}: {fields['label']}"
        elif kind == "log":
            prefix = "  Warning: " if fields.get("level") == "warning" else "    "
            line = prefix + fields.get("message", "")
        elif kind == "done":
            line = (f"  Done in {format_seconds(fields['seconds'])} → {fields['output']} "
                    f"({ocr_core.plural(fields['pages'], 'page')}, "
                    f"{ocr_core.plural(fields['characters'], 'character')})")
            if fields.get("paddle_cache"):
                line += (f"\n  PaddleOCR cache: {ocr_core.plural(fields['paddle_cache']['hits'], 'image')} reused, "
                         f"{fields['paddle_cache']['misses']} read by PaddleOCR")
        elif kind == "error":
            line = "  Failed: " + fields.get("message", "")
            if fields.get("workdir"):
                line += f"\n  Intermediate files kept: {fields['workdir']}"
            line += f"\n  Technical log: {CLI_LOG}"
        elif kind == "cancelled":
            line = "  Cancelled."
        elif kind == "summary":
            line = (f"\n{ocr_core.plural(fields['succeeded'], 'file converted', 'files converted')}, "
                    f"{fields['failed']} failed.")
        if line is not None:
            self.stream.write(line + "\n")
            self.stream.flush()

    def log(self, message, level="info"):
        self.emit("log", level=level, message=message)

    def warn(self, message):
        self.log(message, "warning")

    def stage(self, number, total, label):
        self.emit("stage", number=number, total=total, label=label)

    def advance(self, units):
        self.done = min(self.total, self.done + units)
        self.emit("progress", fraction=round(self.done / self.total, 4))


def format_seconds(seconds):
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes} min {seconds:02d} s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes:02d} min"


format_number = ocr_core.format_number


# ---------------------------------------------------------------------------
# Cancellation
# ---------------------------------------------------------------------------

_cancellation = {"deferred": False, "pending": False}


def _raise_cancelled(_signum, _frame):
    if _cancellation["deferred"]:
        _cancellation["pending"] = True
        return
    raise Cancelled()


@contextlib.contextmanager
def cancellation_deferred():
    """Hold back a cancellation until the block is done, then raise it.

    A flag rather than pthread_sigmask: the signal may be delivered to
    another thread (PaddleOCR's), and Python still runs the handler in the
    main thread whatever the main thread's signal mask.
    """
    _cancellation["deferred"] = True
    try:
        yield
    finally:
        _cancellation["deferred"] = False
        pending, _cancellation["pending"] = _cancellation["pending"], False
    if pending:
        raise Cancelled()


def install_signal_handlers():
    signal.signal(signal.SIGTERM, _raise_cancelled)
    signal.signal(signal.SIGINT, _raise_cancelled)


class PaddleThread:
    """The one thread in which PaddleOCR is created and always called.

    PaddleOCR spends tens of seconds per page in C++ code, and Python signal
    handlers only run in the main thread between bytecodes: called from the
    main thread, a SIGTERM would wait for the page to end.  The work is done
    here instead while the main thread waits in short slices, so that a
    cancellation is handled at once (the thread is then abandoned and the
    process exits right after the clean-up, see main()).  The Paddle
    predictor must stay in a single thread: its CPU back-end (oneDNN) fails
    with “std::exception” when called from another thread.
    """

    def __init__(self):
        self.tasks = queue.Queue()
        threading.Thread(target=self._loop, daemon=True, name="paddleocr").start()

    def _loop(self):
        while True:
            function, args, box, done = self.tasks.get()
            try:
                box["value"] = function(*args)
            except BaseException as exc:  # handed over to the main thread
                box["error"] = exc
            done.set()

    def call(self, function, *args):
        box, done = {}, threading.Event()
        self.tasks.put((function, args, box, done))
        while not done.wait(0.2):
            pass
        if "error" in box:
            raise box["error"]
        return box["value"]


# ---------------------------------------------------------------------------
# External tools
# ---------------------------------------------------------------------------


def _tail(text, lines=15):
    return "\n".join((text or "").strip().splitlines()[-lines:])


def run_tool(args, what, timeout=None, env=None, check=True):
    """Run an external command.

    The messages of a command that succeeds (warnings about a damaged PDF…)
    are relayed to stderr, the technical log.  Those of a command that fails
    are not: the failure is reported in plain words, with the useful detail (the
    caller words it when ``check`` is False, PipelineError carries the
    end of the output otherwise).
    """
    try:
        completed = subprocess.run(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, errors="replace", timeout=timeout, env=env,
        )
    except FileNotFoundError:
        raise PipelineError(f"{what}: program not found ({args[0]}).") from None
    except subprocess.TimeoutExpired:
        raise PipelineError(f"{what}: timed out ({timeout} s).") from None
    if completed.returncode == 0 and completed.stderr:
        sys.stderr.write(completed.stderr)
        sys.stderr.flush()
    if check and completed.returncode != 0:
        detail = _tail(completed.stderr or completed.stdout)
        raise PipelineError(f"{what} failed (status {completed.returncode}).\n{detail}".rstrip())
    return completed


def check_tools():
    missing = [tool for tool in ("pdfinfo", "pdftoppm", "pdftotext", "pdffonts", "pdfimages")
               if shutil.which(tool) is None]
    if missing:
        raise PipelineError("Missing programs: " + ", ".join(missing)
                            + ".\nTo install them: " + ocr_system.install_hint("poppler"))


def check_model(model):
    """Exact installed name of ``model`` (``name`` alone means ``name:latest``)."""
    try:
        installed = ocr_ollama.list_models()
    except ocr_ollama.OllamaError as exc:
        raise PipelineError(
            f"{exc}\nStart Ollama (“systemctl start ollama” or “ollama serve”), "
            "or do without the LLM corrections (“None”, option --no-llm)."
        ) from None
    for candidate in (model, model + ":latest"):
        if candidate in installed:
            return candidate
    raise PipelineError(f"The model “{model}” is not installed in Ollama.")


def input_kind(path):
    """"PDF", an image format name, or None."""
    with open(path, "rb") as handle:
        head = handle.read(16)
    if head.startswith(b"%PDF") or b"%PDF" in head:
        return "PDF"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "WEBP"
    return next((name for magic, name in IMAGE_MAGIC.items() if head.startswith(magic)), None)


def _password_args(password):
    return ["-upw", password] if password else []


def open_pdf(pdf, password=None):
    """Page count of ``pdf`` and the password to give to poppler for it.

    The PDF is first opened without password: one that only forbids copying
    or modification (owner password) opens so, and poppler would refuse the
    password meant for another file of the same command.
    """
    if password:
        try:
            return pdf_page_count(pdf), None
        except PipelineError as error:
            if error.reason != "password":
                raise
    return pdf_page_count(pdf, password), password


def pdf_page_count(pdf, password=None):
    completed = run_tool(["pdfinfo", *_password_args(password), str(pdf)], "pdfinfo", timeout=60, check=False)
    output = (completed.stdout or "") + (completed.stderr or "")
    if completed.returncode != 0:
        if "Incorrect password" in output:
            if password:
                raise PipelineError(f"Wrong password for {pdf.name}.", reason="bad_password")
            raise PipelineError(
                f"{pdf.name} is protected by an opening password. Give it (option --password "
                "on the command line) or save a copy without a password.", reason="password")
        raise PipelineError(f"{pdf.name} is not a valid PDF or it is damaged "
                            f"(pdfinfo: {_tail(output, 2)}).")
    for line in completed.stdout.splitlines():
        if line.startswith("Pages:"):
            value = line.split(":", 1)[1].strip()
            if value.isdigit() and int(value) > 0:
                return int(value)
    raise PipelineError(f"{pdf.name}: number of pages missing or zero.")


def inspect_text_layer(pdf, password=None):
    """Text already present in a PDF: ``{"pages": {n: characters}, "ocr_layer": bool}``.

    ``ocr_layer`` is True when the text comes from an earlier OCR (invisible
    “GlyphLessFont” of Tesseract / OCRmyPDF): its quality is unknown.
    Works with the system Python too (used by the GUI).
    """
    info = {"pages": {}, "ocr_layer": False}
    try:
        fonts = subprocess.run(["pdffonts", *_password_args(password), str(pdf)], capture_output=True,
                               text=True, errors="replace", timeout=60, stdin=subprocess.DEVNULL)
        text = subprocess.run(["pdftotext", *_password_args(password), "-enc", "UTF-8", str(pdf), "-"],
                              capture_output=True, text=True, errors="replace", timeout=120,
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return info
    font_lines = fonts.stdout.splitlines()[2:] if fonts.returncode == 0 else []
    info["ocr_layer"] = bool(font_lines) and all("GlyphLess" in line for line in font_lines)
    if text.returncode == 0:
        for number, page in enumerate(text.stdout.split("\f"), 1):
            characters = len("".join(page.split()))
            if characters:
                info["pages"][number] = characters
    return info


def page_image_coverage(pdf, pages, password=None):
    """Share of the area of each page covered by images: ``{page: 0.0-1.0}``.

    From ``pdfimages -list`` (size and resolution of every image drawn, no
    decoding) and the page sizes of ``pdfinfo``.  None if it cannot be known.
    """
    try:
        sizes = subprocess.run(["pdfinfo", *_password_args(password), "-f", "1", "-l", str(pages), str(pdf)],
                               capture_output=True, text=True, errors="replace", timeout=120,
                               stdin=subprocess.DEVNULL)
        listing = subprocess.run(["pdfimages", *_password_args(password), "-list", str(pdf)],
                                 capture_output=True, text=True, errors="replace", timeout=300,
                                 stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if sizes.returncode != 0 or listing.returncode != 0:
        return None
    areas = {}
    for match in re.finditer(r"^Page\s+(\d+) size:\s+([\d.]+) x ([\d.]+) pts", sizes.stdout, re.M):
        areas[int(match.group(1))] = float(match.group(2)) * float(match.group(3))
    coverage = {n: 0.0 for n in range(1, pages + 1)}
    for line in listing.stdout.splitlines()[2:]:
        fields = line.split()
        # page num type width height color comp bpc enc interp object-id(2) x-ppi y-ppi size ratio
        if len(fields) < 14 or not fields[0].isdigit() or fields[2] not in ("image", "stencil"):
            continue
        try:
            page, width, height = int(fields[0]), int(fields[3]), int(fields[4])
            x_ppi, y_ppi = float(fields[12]), float(fields[13])
        except ValueError:
            continue
        if page in coverage and areas.get(page) and x_ppi > 0 and y_ppi > 0:
            drawn = (width * 72 / x_ppi) * (height * 72 / y_ppi)
            coverage[page] = min(1.0, coverage[page] + drawn / areas[page])
    return coverage


def _page_list(numbers):
    """“page 3”, “pages 1, 2”, “pages 1-4, 7”."""
    numbers = sorted(set(numbers))
    runs = []
    for n in numbers:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    parts = [f"{a}-{b}" if b - a >= 2 else ", ".join(str(n) for n in range(a, b + 1)) for a, b in runs]
    return ("page " if len(numbers) == 1 else "pages ") + ", ".join(parts)


def text_layer_pages(info, pages, mode, coverage=None):
    """Pages whose text layer is used, and the messages that explain the choice.

    Returns ``(pages, logs, warnings, compared)``.  "ignore": none.  "use":
    every page with text.  "auto": every page with text, except those of an
    earlier OCR (invisible “GlyphLessFont”) and the pages covered by an
    image (over FULL_PAGE_IMAGE of the page), returned in ``compared``: such
    a page is a scan whose text is a stamp, a copier's OCR or an earlier
    one, of unknown quality and often partial, or a digital page drawn on a
    background image (a letterhead).  It is read by the OCR, and its text
    layer is kept only if it agrees with that reading (layer_agreement).
    ``coverage`` comes from page_image_coverage (None: unknown, no page
    counts as covered by an image).
    """
    with_text = {n for n in info["pages"] if n <= pages}
    scanned = {n for n, share in (coverage or {}).items() if share >= FULL_PAGE_IMAGE}
    logs, warnings = [], []
    if not with_text or mode == "ignore":
        if with_text:
            logs.append("The PDF already holds text: it is ignored (option “ignore”), "
                        "the pages are read by the OCR.")
        return set(), logs, warnings, set()
    if mode == "use":
        stamped = with_text & scanned
        if stamped:
            warnings.append(f"{_page_list(stamped).capitalize()}: scanned image of which only the embedded text "
                            "is used (option “use”); that text may be partial (stamp, OCR of a "
                            "copier).")
        return with_text, logs, warnings, set()
    if info["ocr_layer"]:
        logs.append("The PDF already holds the text of an earlier OCR: it is ignored, the pages are read "
                    "again by the OCR.")
        return set(), logs, warnings, set()
    compared = with_text & scanned
    if compared:
        logs.append(f"{_page_list(compared).capitalize()}: full-page image that also holds embedded "
                    "text; it is read by the OCR, and the embedded text is used only if it "
                    "agrees with that reading.")
    return with_text - scanned, logs, warnings, compared


# Share of the characters that the text layer of a page covered by an image
# and the OCR reading of the page must have in common for the layer to be
# kept: a digital page drawn on a letterhead image agrees with its reading
# almost character for character (the OCR misreads a few at most); a stamp
# or a copier's OCR does not, and a copier's OCR better than ours is not to
# be expected.
LAYER_AGREEMENT = 0.995


def layer_agreement(layer_text, ocr_text):
    """Share of characters common to the two texts of a page (spaces ignored)."""
    a, b = "".join(layer_text.split()), "".join(ocr_text.split())
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def text_layer_raw_pages(pdf, password=None):
    """Raw pages (same form as ``raw_result``) from the PDF text layer:
    one item per run of words of a line (``pdftotext -bbox-layout``)."""
    completed = run_tool(["pdftotext", *_password_args(password), "-bbox-layout", "-enc", "UTF-8",
                          str(pdf), "-"], "pdftotext", timeout=300)
    try:
        root = ElementTree.fromstring(completed.stdout)
    except ElementTree.ParseError as exc:
        raise PipelineError(f"Unreadable text layer ({exc}).") from None
    pages = []
    for page in root.iter():
        if not page.tag.endswith("page"):
            continue
        raw = {"texts": [], "scores": [], "boxes": [], "polys": None, "angle": None, "source": "pdf",
               "width": float(page.get("width", 0)), "height": float(page.get("height", 0))}
        for line in page.iter():
            if not line.tag.endswith("line"):
                continue
            words = [w for w in line if w.tag.endswith("word") and (w.text or "").strip()]
            if not words:
                continue
            height = max(float(w.get("yMax")) - float(w.get("yMin")) for w in words)
            runs = [[words[0]]]
            for previous, word in zip(words, words[1:]):
                if float(word.get("xMin")) - float(previous.get("xMax")) > 1.5 * height:
                    runs.append([word])
                else:
                    runs[-1].append(word)
            for run in runs:
                raw["texts"].append(" ".join(w.text.strip() for w in run))
                raw["scores"].append(1.0)
                raw["boxes"].append([min(float(w.get("xMin")) for w in run), min(float(w.get("yMin")) for w in run),
                                     max(float(w.get("xMax")) for w in run), max(float(w.get("yMax")) for w in run)])
        pages.append(raw)
    return pages


def render_page(pdf, page, work, password=None):
    """Page ``page`` rendered at 300 DPI, as an uncompressed PPM image.

    Same pixels as a PNG, but about 25 times faster to write: compressing a
    2480 × 3508 PNG took longer than half the PaddleOCR time of the page on
    a busy computer.  The image is deleted once the page is recognised.
    """
    prefix = work / f"page-{page:04d}"
    run_tool(["pdftoppm", *_password_args(password), "-r", str(DPI), "-f", str(page), "-l", str(page),
              "-singlefile", str(pdf), str(prefix)], f"pdftoppm (page {page})", timeout=600)
    image = prefix.with_suffix(".ppm")
    if not image.is_file() or image.stat().st_size == 0:
        raise PipelineError(f"pdftoppm did not produce the image of page {page}.")
    return image


def eight_bit_grey(frame):
    """A 16-bit, 32-bit or floating-point grey frame scaled to 8 bits.

    ``convert("L")`` clips such values at 255: a 16-bit scan (paper 65535,
    ink 6000) would become a white page.  16-bit images are scaled by their
    nominal range, the others by the smallest usual range that holds their
    largest value (0-1 for floats, 0-255, 0-65535, or that value).
    """
    if frame.mode.startswith("I;16"):
        frame, full = frame.convert("I"), 65535
    else:
        high = frame.getextrema()[1]
        full = next((top for top in ((1.0,) if frame.mode == "F" else ()) + (255, 65535) if high <= top), high)
    if full != 255:
        frame = frame.point(lambda value: value * (255 / full))
    return frame.convert("L")


def image_pages(source, work, only=None):
    """The frames of an image file as uncompressed PPM / PGM files (one page
    per frame); only frame ``only`` (1, 2…) when given."""
    try:
        from PIL import Image, ImageSequence
    except ImportError:
        raise PipelineError("Pillow is needed to read images (pip install pillow).") from None
    pages = []
    try:
        with Image.open(source) as image:
            for number, frame in enumerate(ImageSequence.Iterator(image), 1):
                if only is not None and number != only:
                    continue
                wide = frame.mode.startswith("I") or frame.mode == "F"
                grey = wide or frame.mode in ("1", "L", "LA")
                path = work / f"page-{number:04d}.{'pgm' if grey else 'ppm'}"
                (eight_bit_grey(frame) if wide else frame.convert("L" if grey else "RGB")).save(path)
                pages.append(path)
    except OSError as exc:
        raise PipelineError(f"Unreadable image: {source.name} ({exc}).") from None
    if not pages:
        raise PipelineError(f"Empty image: {source.name}.")
    return pages


# ---------------------------------------------------------------------------
# PaddleOCR
# ---------------------------------------------------------------------------


def load_paddle(worker, threads=None, settings=None):
    """Import PaddleOCR (main thread) and load its models in ``worker``, with
    ``settings`` (paddle_settings(threads) by default)."""
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    try:
        from paddleocr import PaddleOCR
    except ImportError as exc:
        raise PipelineError(
            f"PaddleOCR is not available for {sys.executable} ({exc}).\n"
            "The pipeline must be run with the Python of the PaddleOCR environment."
        ) from None
    # Importing Paddle installs its own C++ handler for SIGTERM, which kills
    # the process at once: no clean-up, no "cancelled" message.  Take it back.
    try:
        import paddle
        paddle.disable_signal_handler()
    except (ImportError, AttributeError):
        pass
    install_signal_handlers()
    settings = paddle_settings(threads) if settings is None else settings
    return worker.call(lambda: PaddleOCR(**settings))


def paddle_settings(threads=None, settings=None):
    """Settings given to PaddleOCR: ``settings`` (PADDLE_SETTINGS by
    default), with the number of CPU threads."""
    settings = dict(PADDLE_SETTINGS if settings is None else settings)
    if threads:
        settings["cpu_threads"] = int(threads)
    return settings


# ---------------------------------------------------------------------------
# Cache of PaddleOCR results: a measurement tool, off unless OCR_PADDLE_CACHE
# names a folder (bench/README.md).  A bench run spends 45 s per page in
# PaddleOCR; a change to the layout or to the text rules does not change
# what PaddleOCR reads, so the same images are not read again.
# ---------------------------------------------------------------------------

PADDLE_CACHE_VARIABLE = "OCR_PADDLE_CACHE"
# Changed by hand when the way a result is stored changes (2: OCR 1.1.4,
# model files and kept fields in the key).
PADDLE_CACHE_FORMAT = 2
# Packages whose version may change what PaddleOCR reads (models, image
# reading and resizing, numeric back-end).
PADDLE_PACKAGES = ("paddleocr", "paddlex", "paddlepaddle", "opencv-contrib-python", "opencv-python",
                   "opencv-python-headless", "numpy", "pillow")
# The parts of a PaddleOCR page result that the tool reads (raw_result,
# box_inks), the only ones the cache keeps.  A result restored from the
# cache refuses any other key (PaddleCacheFieldError): a new field read by
# the tool is noticed at once, not read as absent.  Both lists are in the
# key of the cache, with the model files (paddle_model_files).
PADDLE_RESULT_FIELDS = ("rec_texts", "rec_scores", "rec_boxes", "rec_polys", "doc_preprocessor_res")
PADDLE_PREPROCESSOR_FIELDS = ("angle", "output_img")


class PaddleCacheFieldError(RuntimeError):
    """A part of a PaddleOCR result that the cache does not keep was read."""


class _CachedResult(dict):
    """A result restored from the cache: only ``fields`` may be read."""

    def __init__(self, fields, values):
        super().__init__(values)
        self.fields = fields

    def _check(self, key):
        if key not in self.fields:
            raise PaddleCacheFieldError(
                f"“{key}” is not kept by the PaddleOCR cache: add it to PADDLE_RESULT_FIELDS or "
                "PADDLE_PREPROCESSOR_FIELDS and to PaddleCache._parts/_page (ocr_pipeline.py).")

    def __getitem__(self, key):
        self._check(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._check(key)
        return super().get(key, default)

    def __contains__(self, key):
        self._check(key)
        return super().__contains__(key)


def paddle_model_files():
    """Path, size and change time of the model files PaddleOCR loads from
    (``official_models`` in PADDLE_PDX_CACHE_HOME, ~/.paddlex by default;
    hidden download notes left out): a model downloaded again or replaced
    changes the key of the cache."""
    root = Path(os.environ.get("PADDLE_PDX_CACHE_HOME") or Path.home() / ".paddlex") / "official_models"
    files = []
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            relative = path.relative_to(root)
            if path.is_file() and not any(part.startswith(".") for part in relative.parts):
                info = path.stat()
                files.append([str(relative), info.st_size, info.st_mtime_ns])
    return files


class _ImageShape:
    """An image of which only the size was kept (an engine that gives no array)."""

    def __init__(self, shape):
        self.shape = tuple(shape)


class PaddleCache:
    """PaddleOCR results, by image: what ``predict`` returned for the exact
    bytes of an image file, with the same options, the same PaddleOCR
    settings, the same versions of the packages (PADDLE_PACKAGES) and the
    same model files (paddle_model_files).  ``hits`` and ``misses`` count
    the images found in it and those read by PaddleOCR.

    Only the parts of a result that the tool reads are kept (texts, scores,
    boxes, polygons, orientation and turned image, see raw_result and
    box_inks, PADDLE_RESULT_FIELDS), with their exact values and types; a
    restored result refuses any other key.  The turned image is kept
    as the turn of the input image that gives it, checked when it is stored,
    or whole when no turn gives it.  A result that would not come back the
    same (checked when it is stored) is not kept.
    """

    def __init__(self, folder, settings):
        from importlib import metadata
        versions = {}
        for name in PADDLE_PACKAGES:
            try:
                versions[name] = metadata.version(name)
            except metadata.PackageNotFoundError:
                pass
        self.folder = Path(folder).expanduser()
        self.identity = json.dumps({"format": PADDLE_CACHE_FORMAT, "settings": settings, "versions": versions,
                                    "fields": [PADDLE_RESULT_FIELDS, PADDLE_PREPROCESSOR_FIELDS],
                                    "models": paddle_model_files()}, sort_keys=True, default=str)
        self.hits = self.misses = 0

    @classmethod
    def from_environment(cls, settings):
        """The cache named by OCR_PADDLE_CACHE, or None (the default)."""
        folder = os.environ.get(PADDLE_CACHE_VARIABLE, "").strip()
        if not folder:
            return None
        try:
            import numpy  # noqa: F401
        except ImportError:
            print("PaddleOCR cache ignored: numpy is missing.", file=sys.stderr)
            return None
        print(f"PaddleOCR cache (measuring tool): {folder}", file=sys.stderr)
        return cls(folder, settings)

    def _file(self, path, options):
        import hashlib
        digest = hashlib.sha256()
        digest.update(json.dumps({"engine": self.identity, "options": options}, sort_keys=True, default=str).encode())
        digest.update(b"\0")
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        key = digest.hexdigest()
        return self.folder / key[:2] / f"{key}.npz"

    def load(self, path, options):
        """The stored result, or None."""
        import numpy
        file = self._file(path, options)
        try:
            with numpy.load(file, allow_pickle=False) as data:
                meta = json.loads(str(data["meta"]))
                result = [self._page(data, k, page, path) for k, page in enumerate(meta["pages"])]
        except Exception:  # absent or unreadable: read the image again
            self.misses += 1
            return None
        self.hits += 1
        return result

    def store(self, path, options, result):
        """Keep ``result`` (what predict returned for ``path``)."""
        import numpy
        try:
            arrays, pages = {}, []
            for k, page in enumerate(result):
                pages.append(self._parts(page, k, arrays, path))
            arrays["meta"] = numpy.array(json.dumps({"pages": pages}, ensure_ascii=False))
            stored = [self._page(arrays, k, page, path) for k, page in enumerate(pages)]
            if not all(_same_reading(a, b, path) for a, b in zip(result, stored)):
                print(f"PaddleOCR cache: result not kept, it would not come back identical ({path}).",
                      file=sys.stderr)
                return
            file = self._file(path, options)
            file.parent.mkdir(parents=True, exist_ok=True)
            temporary = file.with_name(f"{file.stem}.{os.getpid()}.tmp.npz")
            numpy.savez_compressed(temporary, **arrays)
            os.replace(temporary, file)
        except Exception as exc:  # the cache is never a reason to lose a document
            print(f"PaddleOCR cache: result not kept ({exc!r}).", file=sys.stderr)

    @staticmethod
    def _parts(page, k, arrays, path):
        import numpy
        polys = page.get("rec_polys")
        arrays[f"{k}.scores"] = numpy.asarray(page["rec_scores"])
        arrays[f"{k}.boxes"] = numpy.asarray(page["rec_boxes"])
        if polys is not None:
            polys = [numpy.asarray(poly) for poly in polys]
            arrays[f"{k}.poly_sizes"] = numpy.array([len(poly) for poly in polys], dtype=numpy.int64)
            arrays[f"{k}.polys"] = numpy.concatenate(polys) if polys else numpy.zeros((0, 2))
        part = {"texts": [str(t) for t in page["rec_texts"]], "polys": polys is not None, "pre": None}
        preprocessed = page.get("doc_preprocessor_res")
        if preprocessed:
            getter = preprocessed.get if hasattr(preprocessed, "get") else (lambda _key: None)
            angle, image = getter("angle"), getter("output_img")
            part["pre"] = {"angle": None if angle is None else int(angle), "image": None}
            if isinstance(image, numpy.ndarray):
                turn = _turn_of_input(path, image)
                if turn is None:
                    arrays[f"{k}.image"] = image
                    turn = {"stored": True}
                part["pre"]["image"] = turn
            elif image is not None and hasattr(image, "shape"):
                part["pre"]["image"] = {"shape": [int(v) for v in image.shape]}
        return part

    @staticmethod
    def _page(data, k, part, path):
        import numpy
        page = {"rec_texts": list(part["texts"]), "rec_scores": data[f"{k}.scores"], "rec_boxes": data[f"{k}.boxes"],
                "rec_polys": None}
        if part["polys"]:
            sizes = data[f"{k}.poly_sizes"]
            page["rec_polys"] = numpy.split(data[f"{k}.polys"], numpy.cumsum(sizes)[:-1]) if len(sizes) else []
        if part["pre"] is not None:
            image, kept = None, part["pre"]["image"]
            if kept and kept.get("stored"):
                image = data[f"{k}.image"]
            elif kept and "turns" in kept:
                image = numpy.ascontiguousarray(numpy.rot90(_input_image(path, kept["mode"]), kept["turns"]))
            elif kept and "shape" in kept:
                image = _ImageShape(kept["shape"])
            page["doc_preprocessor_res"] = _CachedResult(PADDLE_PREPROCESSOR_FIELDS,
                                                         {"angle": part["pre"]["angle"], "output_img": image})
        return _CachedResult(PADDLE_RESULT_FIELDS, page)


def _input_image(path, mode):
    """The pixels of an image file, as “RGB”, “BGR” (OpenCV's order) or “L”."""
    import numpy
    from PIL import Image
    with Image.open(path) as picture:
        pixels = numpy.asarray(picture.convert("L" if mode == "L" else "RGB"))
    return pixels[:, :, ::-1] if mode == "BGR" else pixels


def _turn_of_input(path, image):
    """``{"mode", "turns"}`` when ``image`` is the input image turned by
    quarter turns (numpy.rot90), else None."""
    import numpy
    for mode in ("BGR", "RGB", "L"):
        try:
            pixels = _input_image(path, mode)
        except (OSError, ValueError):
            return None
        if pixels.dtype != image.dtype or pixels.ndim != image.ndim:
            continue
        for turns in range(4):
            turned = numpy.rot90(pixels, turns)
            if turned.shape == image.shape and numpy.array_equal(turned, image):
                return {"mode": mode, "turns": turns}
    return None


def _same_reading(original, stored, path):
    """What the tool reads in two PaddleOCR page results is the same."""
    import numpy
    if raw_result(original, path) != raw_result(stored, path):
        return False
    images = []
    for page in (original, stored):
        preprocessed = page.get("doc_preprocessor_res") or {}
        images.append(preprocessed.get("output_img") if hasattr(preprocessed, "get") else None)
    if isinstance(images[0], numpy.ndarray):
        return (isinstance(images[1], numpy.ndarray) and images[0].dtype == images[1].dtype
                and numpy.array_equal(images[0], images[1]))
    return getattr(images[0], "shape", None) == getattr(images[1], "shape", None)


def _image_size(path):
    """(width, height) of a PNG or PNM (PPM, PGM) file, or (0, 0)."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(64)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
        if head[:2] in (b"P5", b"P6"):
            fields = re.sub(rb"#[^\n]*\n", b" ", head[2:]).split()
            return int(fields[0]), int(fields[1])
    except (OSError, ValueError, IndexError):
        pass
    return 0, 0


def raw_result(page, png=None):
    """Plain data of one PaddleOCR page result: texts, boxes, polygons,
    scores, page orientation angle and size of the image they refer to."""
    preprocessed = page.get("doc_preprocessor_res") or {}
    getter = preprocessed.get if hasattr(preprocessed, "get") else (lambda _key: None)
    image, angle = getter("output_img"), getter("angle")
    if image is not None and hasattr(image, "shape"):
        height, width = image.shape[:2]
    else:
        width, height = _image_size(png) if png else (0, 0)
        if angle in (90, 270):
            width, height = height, width
    polys = page.get("rec_polys")
    return {
        "texts": [str(t) for t in page["rec_texts"]],
        "scores": [round(float(s), 4) for s in page["rec_scores"]],
        "boxes": [[int(v) for v in box] for box in page["rec_boxes"]],
        "polys": None if polys is None else [[[int(x), int(y)] for x, y in poly] for poly in polys],
        "angle": None if angle is None or int(angle) < 0 else int(angle),
        "width": int(width), "height": int(height),
    }


EMPTY_RESULT = {"texts": [], "scores": [], "boxes": [], "polys": [], "angle": None, "width": 0, "height": 0}


# A page turned by the orientation classifier is read once more as it is,
# unless the turned reading is plainly right: at least TRUSTED_TURN_CHARS
# characters read with a mean score of TRUSTED_TURN_SCORE.  Measured: the
# pages rightly turned read at 0.983 to 0.999 (text, a table of figures,
# a damaged page upside down), a page wrongly turned at 0.77 (noise).
TRUSTED_TURN_SCORE = 0.95
TRUSTED_TURN_CHARS = 100


def plainly_read(raw):
    """A reading of many characters, read with confidence (mean score per character)."""
    texts, scores = raw.get("texts") or [], raw.get("scores") or []
    chars = sum(len(str(text)) for text in texts)
    if chars < TRUSTED_TURN_CHARS:
        return False
    return sum(len(str(text)) * float(score) for text, score in zip(texts, scores)) / chars >= TRUSTED_TURN_SCORE


# Very noisy pages are cleaned by a 3 × 3 median filter before PaddleOCR
# reads them: grain and specks no longer break the letters nor pass for
# signs.  Two measures, either one decides:
# - the grain of the paper, at the scale of the letter strokes: the page is
#   averaged down to NOISE_DPI (blocks of 4 × 4 pixels at 300 DPI); the
#   absolute response to the Laplacian-difference mask, divided by 6 and
#   multiplied by √(π/2), estimates the noise (Immerkær); it is averaged in
#   squares of 8 × 8 points (2.7 mm), and the grain is the value that only a
#   fifth of the squares are below: the blank paper, whatever the amount of
#   text.  Measured on the bench (bench/README.md): clean or ordinary scans
#   0 to 2.2 (the filter does not help them), show-through with JPEG 40 at
#   most 1.2 (it would thin their letters), badly damaged scans at 150 DPI
#   3.0 to 4.1: from NOISY_PAGE up;
# - the isolated specks of a black and white photocopy, whose paper has no
#   grain: dark pixels with at most 4 dark pixels in the 5 × 5 square around
#   them, per 10 000 pixels.  Measured: at most 12 on the other pages of the
#   bench (dark grains of the ordinary scans), 38 to 117 on the photocopies:
#   from SPECKLED_PAGE up.
# An image below 250 DPI is measured, and filtered, brought to 300 DPI, as
# pdftoppm renders the same scan in a PDF.
NOISE_DPI = 75
NOISY_PAGE = 2.6
SPECKLED_PAGE = 20.0


def _page_pixels(path, dpi):
    """Grey levels of a page image at 300 DPI or more (an image below 250 DPI is enlarged)."""
    import numpy
    from PIL import Image
    with Image.open(path) as image:
        grey = image.convert("L")
        if dpi < 250:
            grey = grey.resize((round(grey.width * DPI / dpi), round(grey.height * DPI / dpi)), Image.BILINEAR)
            dpi = DPI
    return numpy.asarray(grey, dtype=numpy.float32), dpi


def page_noise(path, dpi=DPI):
    """``(grain, specks)`` of a page image, the two measures above."""
    import numpy
    grey, dpi = _page_pixels(path, dpi)
    factor = max(1, round(dpi / NOISE_DPI))
    height, width = (grey.shape[0] // factor) * factor, (grey.shape[1] // factor) * factor
    if height < 20 * factor or width < 20 * factor:
        return 0.0, 0.0
    g = grey[:height, :width].reshape(height // factor, factor, width // factor, factor).mean(axis=(1, 3))
    response = numpy.abs(g[:-2, :-2] + g[:-2, 2:] + g[2:, :-2] + g[2:, 2:]
                         - 2 * (g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]) + 4 * g[1:-1, 1:-1])
    rows, columns = response.shape[0] // 8, response.shape[1] // 8
    squares = response[:rows * 8, :columns * 8].reshape(rows, 8, columns, 8).mean(axis=(1, 3))
    grain = float(numpy.percentile(squares, 20)) * math.sqrt(math.pi / 2) / 6
    paper = float(numpy.percentile(grey[::4, ::4], 90))
    dark = grey < 0.5 * paper
    counts = numpy.zeros((dark.shape[0] + 1, dark.shape[1] + 1), dtype=numpy.int32)
    counts[1:, 1:] = dark.cumsum(axis=0, dtype=numpy.int32).cumsum(axis=1, dtype=numpy.int32)
    around = counts[5:, 5:] - counts[:-5, 5:] - counts[5:, :-5] + counts[:-5, :-5]  # dark pixels in 5 × 5
    specks = float((dark[2:-2, 2:-2] & (around <= 4)).mean()) * 1e4
    return grain, specks


def noisy_page(grain, specks):
    return grain >= NOISY_PAGE or specks >= SPECKLED_PAGE


def image_dpi(path, frame=1):
    """Resolution of page ``frame`` (1, 2…) of an image file: its own when
    plausible, else that of an A4 page of its size."""
    from PIL import Image
    with Image.open(path) as image:
        try:
            image.seek(frame - 1)
        except (EOFError, ValueError):
            image.seek(0)
        stated = image.info.get("dpi")
        long_side = max(image.size)
    try:
        value = float(stated[0]) if stated else 0.0
    except (TypeError, ValueError, IndexError):
        value = 0.0
    return value if 100 <= value <= 1200 else max(50.0, long_side / 11.69)


def median_filtered(png, dpi=DPI):
    """A copy of the page image cleaned by a 3 × 3 median filter (next to it).

    An image below 250 DPI is first brought to 300 DPI (bilinear, as
    pdftoppm renders a scan of a PDF), so that the filter has the same
    effect, measured on the bench, whatever the source."""
    from PIL import Image, ImageFilter
    target = png.with_name(f"{png.stem}-median{png.suffix}")
    with Image.open(png) as image:
        if dpi < 250:
            scale = DPI / dpi
            image = image.resize((round(image.width * scale), round(image.height * scale)), Image.BILINEAR)
        image.filter(ImageFilter.MedianFilter(3)).save(target)
    return target


def read_page(predict, png):
    """Raw result of one page image, ``predict(path, **options)`` being
    PaddleOCR's.

    The orientation classifier sometimes turns an upright page that has
    little text (a table, a few lines): the page is then read upside down,
    as noise.  So a page it turns is also read as it is, unless the turned
    reading is plainly right (plainly_read), and the reading with more
    letters read with confidence (ocr_layout.reading_weight) is kept;
    ``rejected_angle`` records a turn that was not kept.
    """
    result = predict(str(png))
    if not result:
        return dict(EMPTY_RESULT)
    page, raw = result[0], raw_result(result[0], png)
    if raw["angle"] in (90, 180, 270) and not plainly_read(raw):
        upright = predict(str(png), use_doc_orientation_classify=False)
        if upright:
            plain = raw_result(upright[0], png)
            if ocr_layout.reading_weight(plain) > ocr_layout.reading_weight(raw):
                plain["rejected_angle"] = raw["angle"]
                page, raw = upright[0], plain
    inks = box_inks(page, png, raw)
    if inks is not None:
        raw["ink"] = inks
    return raw


# The text of the back of the sheet seen through the paper is pale: its ink
# is measured in each box, as the darkness of the 2nd percentile of the box
# (the darkest strokes) against the paper (90th percentile of the page), in
# share of the paper's lightness.  Measured on the bench (bench/README.md):
# the boxes read from the back of the sheet reach 0.15 to 0.37 of the ink of
# the well-read boxes of their page; the boxes of the front read below 0.80
# (the only ones that may be dropped) at least 0.92, faded or not, but for a
# lone “7” (0.61); the well-read ones at least 0.79 (lighter headers).
# ocr_layout.drop_garbled_boxes compares the two.
INK_PERCENTILE = 2
PAPER_PERCENTILE = 90


def box_inks(page, png, raw):
    """Ink of each box of ``raw`` (see above), measured in the image the
    boxes refer to: the image turned by PaddleOCR's classifier when it gives
    it, else ``png`` when the page was not turned.  None when it cannot be
    measured (no numpy, unreadable image)."""
    try:
        import numpy
        preprocessed = page.get("doc_preprocessor_res") or {}
        image = preprocessed.get("output_img") if hasattr(preprocessed, "get") else None
        if isinstance(image, numpy.ndarray):
            grey = image.astype(numpy.float32)
            grey = grey.mean(axis=2) if grey.ndim == 3 else grey
        elif not raw.get("angle"):
            from PIL import Image
            with Image.open(png) as picture:
                grey = numpy.asarray(picture.convert("L"), dtype=numpy.float32)
        else:
            return None
        paper = float(numpy.percentile(grey[::4, ::4], PAPER_PERCENTILE))
        if paper <= 0:
            return None
        inks = []
        for x1, y1, x2, y2 in raw["boxes"]:
            region = grey[max(0, y1):max(0, y2), max(0, x1):max(0, x2)]
            darkest = float(numpy.percentile(region, INK_PERCENTILE)) if region.size else None
            inks.append(None if darkest is None else round(max(0.0, paper - darkest) / paper, 3))
        return inks
    except (ImportError, OSError, ValueError, TypeError, AttributeError):
        return None


NUMBER_ZOOM = 2  # enlargement of the places read again for a lost list number


def recover_list_numbers(areas, raw_pages, page_image, predict, work):
    """Second reading of the places where a list number was lost.

    At 1 920 px, the detection sometimes misses a small mark left of a wide
    blank (“2.” before an article); the whole page at full resolution
    would cost twice the time.  ``areas`` (ocr_layout.lost_number_areas)
    are cut out of the page image at full resolution, enlarged NUMBER_ZOOM
    times (on a noisy scan the detection finds “7.” only so) and read
    again (``predict``, orientation unchanged); a box that starts with one of the
    missing numbers in the style of the list (“7.”, “7)”) gives that
    number, added to the raw page where it was found, or put in place of
    the same number read without its sign (“7”).  ``page_image(n)``
    gives the image of page n again (deleted after use).  Returns
    ``[(page number, “7.”)]``.
    """
    from PIL import Image
    recovered = []
    by_page = {}
    for index, style, missing, box in areas:
        raw = raw_pages[index]
        if raw.get("source") == "pdf" or raw.get("angle") not in (0, None):
            continue  # text of the PDF, or boxes in the frame of a turned image
        by_page.setdefault(index, []).append((style, missing, box))
    for index, wanted in sorted(by_page.items()):
        crops, image_path = [], None
        try:
            image_path = page_image(index + 1)
            with Image.open(image_path) as image:
                for k, (style, missing, box) in enumerate(wanted):
                    crop = work / f"page-{index + 1:04d}-margin-{k}.png"
                    part = image.crop(box)
                    part.resize((part.width * NUMBER_ZOOM, part.height * NUMBER_ZOOM), Image.LANCZOS).save(crop)
                    crops.append((crop, style, missing, box))
        except Exception as exc:  # an extra reading: never a reason to lose the document
            print(f"Page {index + 1}: second reading of the numbers failed ({exc!r}).", file=sys.stderr)
            for crop, *_rest in crops:
                crop.unlink(missing_ok=True)
            continue
        finally:
            if image_path is not None:
                image_path.unlink(missing_ok=True)
        raw = raw_pages[index]
        for crop, style, missing, (left, top, _right, _bottom) in crops:
            try:
                result = predict(str(crop), use_doc_orientation_classify=False)
                part = raw_result(result[0], crop) if result else EMPTY_RESULT
            except Exception as exc:
                print(f"Page {index + 1}: second reading of the numbers failed ({exc!r}).", file=sys.stderr)
                continue
            finally:
                crop.unlink(missing_ok=True)
            for text, score, (x1, y1, x2, y2) in zip(part["texts"], part["scores"], part["boxes"]):
                match = re.match(r"\s*(\d{1,2})\s*([.)])", text)
                if not match or match.group(2) != style or int(match.group(1)) not in missing \
                        or score < ocr_layout.MIN_SCORE:
                    continue
                token = f"{match.group(1)}{style}"
                # the number alone, when the box goes on into the text
                share = min(1.0, len(match.group().strip()) / max(1, len(text.strip())))
                x1, x2 = left + x1 / NUMBER_ZOOM, left + (x1 + (x2 - x1) * share) / NUMBER_ZOOM
                y1, y2 = top + y1 / NUMBER_ZOOM, top + y2 / NUMBER_ZOOM
                found = (x1, y1, x2, y2)
                covered = [k for k, other in enumerate(raw["boxes"])
                           if max(_overlap(found, other), _overlap(other, found)) > 0.5]
                if covered:
                    # Read before as the number without its sign (“4”, “4,”): the
                    # second reading, at a higher resolution, gives the sign.
                    k = covered[0]
                    if len(covered) > 1 or not re.fullmatch(rf"\s*{match.group(1)}\W?\s*", raw["texts"][k]):
                        continue
                    raw["texts"][k] = token
                    raw["scores"][k] = max(raw["scores"][k], round(float(score), 4))
                else:
                    raw["texts"].append(token)
                    raw["scores"].append(round(float(score), 4))
                    raw["boxes"].append([int(x1), int(y1), int(round(x2)), int(y2)])
                    if raw.get("polys") is not None:
                        raw["polys"].append([[int(x1), int(y1)], [int(round(x2)), int(y1)],
                                             [int(round(x2)), int(y2)], [int(x1), int(y2)]])
                raw.setdefault("recovered", []).append(token)
                missing.remove(int(match.group(1)))
                recovered.append((index + 1, token))
    return recovered


def _overlap(box, other):
    """Share of ``box`` covered by ``other`` (both [x1, y1, x2, y2])."""
    width = min(box[2], other[2]) - max(box[0], other[0])
    height = min(box[3], other[3]) - max(box[1], other[1])
    area = max(1.0, (box[2] - box[0]) * (box[3] - box[1]))
    return max(0.0, width) * max(0.0, height) / area


# ---------------------------------------------------------------------------
# Dictionaries and LLM
# ---------------------------------------------------------------------------


class SpellChecker:
    """Words unknown to the dictionaries of a document (enchant-2).

    ``language`` (ocr_language) gives the main dictionaries and those of the
    other language, for its words quoted in the document.  A word is
    "unknown" when no dictionary accepts it.  ``available`` is False when
    enchant-2 or every main dictionary is missing.
    """

    def __init__(self, language=ocr_language.FRENCH):
        self.language = language
        self.dictionaries, self.main = [], []
        if shutil.which("enchant-2"):
            for candidates in language.main_dictionaries + language.other_dictionaries:
                found = next((d for d in candidates if self._flagged(d, ["maison"]) is not None), None)
                if found:
                    self.dictionaries.append(found)
        self.main = [d for d in self.dictionaries if any(d in group for group in language.main_dictionaries)]
        if not self.main:
            self.dictionaries = []

    @property
    def available(self):
        return bool(self.dictionaries)

    @staticmethod
    def _flagged(dictionary, words):
        try:
            completed = subprocess.run(
                ["enchant-2", "-l", "-d", dictionary], input="\n".join(words) + "\n",
                capture_output=True, text=True, timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if completed.returncode != 0:
            return None
        return {line.strip() for line in completed.stdout.splitlines() if line.strip()}

    def known_words(self, words, main_only=False):
        """Subset of ``words`` known to at least one dictionary (to a main
        one with ``main_only``); None if the check failed."""
        words = set(words)
        unknown = self.unknown(words, main_only)
        return None if unknown is None else words - unknown

    def unknown(self, words, main_only=False):
        """Subset of ``words`` that no dictionary knows; None if the check failed.

        A word with a letter whose sign French never uses (“penșion”,
        “Dvořák”) is checked by the French dictionary alone: the English
        ones accept such words as pieces (“pen” + “ion”).  In an English
        document, a compound is known when an English dictionary knows each
        of its parts (``compound_parts``: “well-known”, not “cross-eut”)."""
        remaining = {w for w in words if w.casefold() not in self.language.extra_words}
        for dictionary in self.main if main_only else self.dictionaries:
            asked = {w for w in remaining if dictionary in ocr_language.FRENCH.main_dictionaries[0]
                     or not ocr_core.has_foreign_sign(w)}
            if self.language.compound_parts and dictionary not in self.main:
                asked = {w for w in asked if "-" not in w}  # “cross-eut”: “cross” and “eut” are French
            if not asked:
                continue
            parts = {w: self._parts(w) for w in asked}
            flagged = self._flagged(dictionary, sorted({part for word in parts.values() for part in word}))
            if flagged is None:
                return None
            remaining -= {w for w in asked if not flagged.intersection(parts[w])}
        return remaining

    def _parts(self, word):
        """What the dictionaries are asked for ``word``: its parts in a
        language where they tell (``compound_parts``), else the word."""
        if not self.language.compound_parts or "-" not in word:
            return [word]
        return [part for part in word.split("-") if part and part.casefold() not in self.language.extra_words]


def correct_page(model, text, words, num_ctx, checker):
    """LLM corrections for one page: ``(text, applied, rejected, problem)``.

    Only the excerpts around ``words`` (the words unknown to the
    dictionaries) are sent to the model.  ``rejected`` lists the proposals
    that were not applied, with the reason.

    Raises ``ocr_ollama.OllamaError`` when Ollama itself fails.
    """
    answer = ocr_ollama.generate(
        model, ocr_core.build_prompt(text, words, checker.language), schema=ocr_core.CORRECTIONS_SCHEMA,
        num_ctx=num_ctx, num_predict=NUM_PREDICT, timeout=LLM_TIMEOUT,
    )
    corrections, problem = ocr_core.parse_llm_response(answer)
    if corrections is None:
        return text, [], [], problem
    unknown = None
    if checker.available:
        unknown = checker.unknown(ocr_core.words_to_check(corrections))
        if unknown is None:
            return text, [], [], "the spelling check failed, no correction applied"
    corrected, applied, rejected = ocr_core.apply_corrections(text, corrections, unknown_words=unknown)
    return corrected, applied, rejected, None


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def write_atomically(path, text):
    """Write ``text`` to ``path`` through a temporary file in the same folder."""
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".part", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o666 & ~_umask())
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass
        raise


def _umask():
    mask = os.umask(0)
    os.umask(mask)
    return mask


def output_for(source, args, several):
    if args.output and not several:
        return Path(args.output).expanduser().resolve()
    folder = Path(args.output_dir).expanduser().resolve() if args.output_dir else None
    return ocr_core.output_path_for(source, markdown=args.markdown, folder=folder)


# ---------------------------------------------------------------------------
# One document
# ---------------------------------------------------------------------------


class Engine:
    """PaddleOCR, loaded at the first page that needs it, kept for the next files.

    Every reading goes through ``predict``: the page (read_page, with its
    orientation checks) and the places read again (recover_list_numbers).
    With the cache of the bench (PaddleCache, OCR_PADDLE_CACHE), an image
    already read is not read again, and PaddleOCR is loaded only for an
    image that is not in the cache; the messages stay the same.
    """

    def __init__(self, threads=None, settings=None):
        self.settings = paddle_settings(threads, settings)  # settings: PADDLE_SETTINGS by default
        self.worker = None
        self.ocr = None
        self.started = False
        self.cache = PaddleCache.from_environment(self.settings)

    def recognise(self, png, report):
        if not self.started:
            report.log("Loading PaddleOCR…")
            if self.cache is None:
                self._load()
            self.started = True
            report.advance(WEIGHT_PADDLE_INIT)
        return read_page(self.predict, png)

    def _load(self):
        if self.ocr is None:
            worker = PaddleThread()
            self.ocr = load_paddle(worker, settings=self.settings)
            self.worker = worker

    def predict(self, path, **options):
        """PaddleOCR's own result for one image."""
        if self.cache is not None:
            found = self.cache.load(path, options)
            if found is not None:
                return found
        self._load()
        result = self.worker.call(lambda: self.ocr.predict(path, **options))
        if self.cache is not None:
            self.cache.store(path, options, result)
        return result


# Causes of the lines dropped as not text of the page (ocr_layout.drop_garbled_boxes).
GARBLED_CAUSES = {
    "show-through": "text of the other side seen through the paper (pale ink, no known word)",
    "unreadable": "letters and digits without any known word (other side or stains read as text)",
}


def _page_notes(number, total, page):
    """Messages about one analysed page: ``(infos, warnings)``."""
    infos, warnings = [], []
    details = [ocr_core.plural(page.characters, "character")]
    if page.angle:
        details.append(f"page turned by {page.angle}°, set upright")
    if page.rejected_angle:
        details.append(f"read upright (it reads better so than turned by {page.rejected_angle}°)")
    if abs(page.skew) >= 0.3:
        details.append(f"skew of {format_number(abs(page.skew))}° compensated")
    if page.dropped:
        details.append(f"{ocr_core.plural(page.dropped, 'speck')} dropped")
    if page.garbled:
        details.append(ocr_core.plural(len(page.garbled), "line dropped", "lines dropped")
                       + " (not text of the page, see below)")
    if page.speck_dots:
        details.append(ocr_core.plural(page.speck_dots, "stray dot removed", "stray dots removed")
                       + " (speck read as a dot between two words)")
    if page.number_fixes:
        details.append(("numbers corrected" if len(page.number_fixes) > 1 else "number corrected")
                       + " (letter read for a digit): "
                       + ", ".join(f"{wrong} → {right}" for wrong, right in page.number_fixes))
    if page.word_fixes:
        details.append(("words corrected" if len(page.word_fixes) > 1 else "word corrected")
                       + " (accent or letter misread, checked in the dictionaries): "
                       + ", ".join(f"{wrong} → {right}" for wrong, right in page.word_fixes))
    infos.append(f"Page {number}/{total}: " + ", ".join(details) + ".")
    for cause, label in GARBLED_CAUSES.items():
        texts = [text for text, why in page.garbled if why == cause]
        if texts:
            infos.append(f"Page {number}: {ocr_core.plural(len(texts), 'line dropped', 'lines dropped')}, "
                         f"{label}: " + "; ".join(f"“{text}”" for text in texts) + ".")
    if not page.items:
        warnings.append(f"Page {number}: no text recognised (blank page or picture only).")
    elif page.mean_score and page.mean_score < ocr_layout.LOW_PAGE_SCORE:
        warnings.append(f"Page {number}: unreliable recognition (mean confidence "
                        f"{round(page.mean_score * 100)}%); check the text of this page.")
    return infos, warnings


def removed_lines_summary(removed, limit=5):
    """Journal lines that show the text removed as headers, footers and page
    numbers: the same line on several pages is shown once, with its pages."""
    if not removed:
        return []
    groups = {}
    for line in removed:
        key = (line["kind"], re.sub(r"\d+", "#", line["text"].casefold()))
        groups.setdefault(key, [line["text"], []])[1].append(line["page"])
    shown = []
    for (kind, _key), (text, numbers) in groups.items():
        if kind == "number" and len(groups) > limit:
            continue  # page numbers are counted already; the other lines matter more
        where = _page_list(numbers) if len(numbers) > 1 else f"page {numbers[0]}"
        shown.append(f"“{text}” ({where})")
    others = len(groups) - len(shown[:limit])
    message = "Text removed: " + "; ".join(shown[:limit])
    if others > 0:
        message += f"; and {ocr_core.plural(others, 'other line')} (full list in the JSON)"
    return [message + "."]


class Job:
    """One document being converted: what run() and its stages share."""

    def __init__(self, source, output, kind, args, work):
        self.source, self.output, self.kind, self.args, self.work = source, output, kind, args, work
        self.use_llm = args.model is not None
        self.stages = 5 if self.use_llm else 4
        self.pages, self.password = 0, None
        self.images = []                 # page images of an image file
        self.from_text, self.compared = set(), set()  # pages taken from the text layer / to compare with it
        self.scanned = []                # pages read by the OCR
        self.raw_pages, self.text_pages = [], []
        self.resolutions = {}            # page → resolution of the image read
        self.garbled = []                # lines dropped as not text of the page: {page, text, cause}
        self.cache, self.cache_start = None, (0, 0)  # cache of the bench and its counts when the job began

    def save_raw(self, n, raw):
        """Raw result of page ``n`` in the work folder (and in --raw-dir)."""
        (self.work / f"page-{n:04d}.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        if self.args.raw_dir:
            target = Path(self.args.raw_dir) / self.source.stem
            target.mkdir(parents=True, exist_ok=True)
            (target / f"page-{n}.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")


def run(source, args, report, engine, several=False):
    """Convert one document: checks, then the stages, in a work folder kept
    after a failure (unless --cleanup-on-error) and removed otherwise."""
    started = time.monotonic()
    output = output_for(source, args, several)
    kind = check_job(source, output, args)
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    prune_old_workdirs()
    work = Path(tempfile.mkdtemp(prefix=f"{time.strftime('%Y%m%d-%H%M%S')}-", dir=WORK_ROOT))
    # The GUI removes this folder itself if it ever has to kill the pipeline.
    report.emit("workdir", path=str(work))
    job = Job(source, output, kind, args, work)
    job.cache = getattr(engine, "cache", None)
    if job.cache is not None:
        job.cache_start = (job.cache.hits, job.cache.misses)
    keep_work = False
    try:
        read_stage(job, report, engine)
        recognition_stage(job, report, engine)
        checker, texts, removed = layout_stage(job, report, engine)
        total_applied = 0
        if job.use_llm:
            texts, total_applied = llm_step(args.model, texts, checker, report, work, job.stages)
        write_stage(job, report, texts, removed, total_applied, started)
    except Cancelled:
        raise
    except BaseException:
        # An empty folder tells nothing (password, invalid PDF): not kept.
        keep_work = not args.cleanup_on_error and any(work.iterdir())
        if keep_work:
            report.kept_workdir = str(work)
        raise
    finally:
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)


def check_job(source, output, args):
    """Checks before any work (input, output folder and file, tools, LLM
    model); creates the --output-dir folder.  Returns the input kind."""
    if not source.is_file():
        raise PipelineError(f"File not found: {source}")
    if output == source:
        raise PipelineError("The output file would be the document itself; choose another name.")
    if not output.parent.exists() and args.output_dir:
        try:  # --output-dir names a folder to fill: created like “mkdir -p”
            output.parent.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise PipelineError(f"The output folder {output.parent} cannot be created "
                                f"({error.strerror or error}).") from None
    if not output.parent.is_dir():
        raise PipelineError(f"The folder {output.parent} does not exist. "
                            "Choose an existing folder (option --output or --output-dir).")
    if not os.access(output.parent, os.W_OK):
        raise PipelineError(f"The folder {output.parent} cannot be written to (read-only?). "
                            "Choose another output folder (option --output-dir).")
    if output.exists() and not output.is_file():
        raise PipelineError(f"{output} exists and is not a file: the text cannot be written there.")
    if output.exists() and not args.overwrite:
        raise PipelineError(f"The file {output} already exists (option --overwrite to replace it).")
    kind = input_kind(source)
    if kind is None:
        raise PipelineError(f"{source.name} is neither a PDF nor an image (PNG, JPEG, TIFF, BMP, WEBP).")
    check_tools()
    if args.model is not None:
        args.model = check_model(args.model)
    return kind


def read_stage(job, report, engine):
    """1. Pages of the document, text layer and pages to read by the OCR."""
    args, source = job.args, job.source
    report.stage(1, job.stages, "Reading the document")
    layer_logs, layer_warnings = [], []
    if job.kind == "PDF":
        job.pages, job.password = open_pdf(source, args.password)
        info = inspect_text_layer(source, job.password)
        coverage = page_image_coverage(source, job.pages, job.password) if info["pages"] else None
        job.from_text, layer_logs, layer_warnings, job.compared = text_layer_pages(info, job.pages, args.text_layer,
                                                                                   coverage)
    else:
        job.images = image_pages(source, job.work)
        job.pages = len(job.images)
    report.log(f"{'PDF' if job.kind == 'PDF' else job.kind + ' image'}: {source.name} — "
               f"{ocr_core.plural(job.pages, 'page')}")
    report.log(f"Result: {job.output}")
    for message in layer_logs:
        report.log(message)
    for message in layer_warnings:
        report.warn(message)
    if job.from_text:
        which = "" if len(job.from_text) == job.pages else f" ({_page_list(job.from_text)})"
        report.log(f"Text of the PDF used as it is for {ocr_core.plural(len(job.from_text), 'page')}{which} "
                   "(born-digital: no OCR needed).")
    job.scanned = [n for n in range(1, job.pages + 1) if n not in job.from_text]
    report.log("LLM correction: " + (args.model if job.use_llm else "none"))
    report.total = (len(job.scanned) * (WEIGHT_RENDER + WEIGHT_PADDLE) + len(job.from_text) * WEIGHT_TEXT_PAGE
                    + job.pages * (WEIGHT_LAYOUT + (WEIGHT_LLM if job.use_llm else 0))
                    + (WEIGHT_PADDLE_INIT if job.scanned and not engine.started else 0))
    job.raw_pages = [None] * job.pages
    job.text_pages = text_layer_raw_pages(source, job.password) if job.from_text or job.compared else []
    for n in job.from_text:
        if n <= len(job.text_pages):
            job.raw_pages[n - 1] = job.text_pages[n - 1]
        report.advance(WEIGHT_TEXT_PAGE)


def recognition_stage(job, report, engine):
    """2. The scanned pages read by PaddleOCR, very noisy ones cleaned first."""
    report.stage(2, job.stages, "Recognising the text (PaddleOCR)")
    if not job.scanned:
        report.log("No page to recognise.")
    for n in job.scanned:
        recognise_page(job, n, report, engine)
    job.raw_pages = [r if r is not None else {"texts": [], "scores": [], "boxes": []} for r in job.raw_pages]


def recognise_page(job, n, report, engine):
    image = render_page(job.source, n, job.work, job.password) if job.kind == "PDF" else job.images[n - 1]
    report.advance(WEIGHT_RENDER)
    page_started = time.monotonic()
    try:
        job.resolutions[n] = DPI if job.kind == "PDF" else image_dpi(job.source, n)  # the page copy has lost it
        grain, specks = page_noise(image, job.resolutions[n])
    except (ImportError, OSError, ValueError) as exc:  # not measurable: PaddleOCR will say why
        print(f"Noise of page {n} not measured: {exc}", file=sys.stderr)
        grain, specks = 0.0, 0.0
    cleaned = noisy_page(grain, specks)
    if cleaned:
        filtered = median_filtered(image, job.resolutions[n])
        image.unlink(missing_ok=True)
        image = filtered
    counts = (job.cache.hits, job.cache.misses) if job.cache is not None else None
    raw = engine.recognise(image, report)
    raw["seconds"] = round(time.monotonic() - page_started, 1)
    if counts is not None:  # images of the page found in the cache of the bench: no measure of speed
        raw["paddle_cache"] = {"hits": job.cache.hits - counts[0], "misses": job.cache.misses - counts[1]}
    raw["noise"] = {"grain": round(grain, 2), "specks": round(specks, 1)}
    if cleaned:
        raw["median"] = True
    image.unlink(missing_ok=True)  # 26 MB a page; the recognised result is kept
    job.raw_pages[n - 1] = raw
    job.save_raw(n, raw)
    if raw.get("median"):
        report.log(f"Page {n}/{job.pages} read in {format_seconds(raw['seconds'])}; very noisy image "
                   f"(grain {format_number(grain)}, {format_number(specks)} isolated dots per "
                   "10,000 pixels), cleaned beforehand by a 3 × 3 median filter.")
    else:
        report.log(f"Page {n}/{job.pages} read in {format_seconds(raw['seconds'])}.")
    report.advance(WEIGHT_PADDLE)


def layout_stage(job, report, engine):
    """3. Layout of the pages, text layers compared, lost list numbers read
    again, notes on each page.  Returns ``(checker, texts, removed lines)``."""
    report.stage(3, job.stages, "Laying out (columns, paragraphs, lists, tables)")
    language = document_language(job, report)
    checker = SpellChecker(language)
    if not checker.available:
        report.warn(f"{language.name} dictionary not available ({ocr_system.install_hint('dictionaries')}): "
                    "words cut at a line end are joined without a check.")
    known = checker.known_words if checker.available else None
    analysed, texts = ocr_core.build_pages(job.raw_pages, known, markdown=job.args.markdown, language=language)
    adopt_text_layers(job, report, checker, analysed, texts)
    analysed, texts = recover_lost_numbers(job, report, engine, checker, analysed, texts)
    removed = [{"page": n, "text": text, "kind": kind}
               for n, page in enumerate(analysed, 1) for text, kind in page.furniture_lines]
    job.garbled = [{"page": n, "text": text, "cause": cause}
                   for n, page in enumerate(analysed, 1) for text, cause in page.garbled]
    numbers = sum(1 for line in removed if line["kind"] == "number")
    for n, page in enumerate(analysed, 1):
        infos, warnings = _page_notes(n, job.pages, page)
        for message in infos:
            report.log(message)
        for message in warnings:
            report.warn(message)
        report.advance(WEIGHT_LAYOUT)
    report.log(f"Removed: {ocr_core.plural(len(removed) - numbers, 'header or footer', 'headers or footers')}, "
               f"{ocr_core.plural(numbers, 'page number')}.")
    for message in removed_lines_summary(removed):
        report.log(message)
    for index, missing in ocr_layout.numbering_gaps(analysed):
        listed = ", ".join(f"“{n}.”" for n in missing)
        report.warn(f"Page {index + 1}: the numbered list skips {listed} (number{'s' if len(missing) > 1 else ''} "
                    "perhaps lost by the OCR); check this passage.")
    if not any(t.strip() for t in texts):
        raise PipelineError("No text was recognised in the document.")
    return checker, texts, removed


def document_language(job, report):
    """Language whose rules are applied to the document: the one asked for
    (--language), else the one its text is written in."""
    if job.args.language != "auto":
        return ocr_language.LANGUAGES[job.args.language]
    language = ocr_language.detect(text for raw in job.raw_pages for text in raw.get("texts") or [])
    report.log(f"Language of the document: {language.name} (detected).")
    return language


def adopt_text_layers(job, report, checker, analysed, texts):
    """Pages covered by an image that also hold a text layer: the layer is
    taken as it is (in place in ``analysed`` and ``texts``) when it agrees
    with the reading of the OCR (LAYER_AGREEMENT)."""
    markdown = job.args.markdown
    known = checker.known_words if checker.available else None
    for n in sorted(n for n in job.compared if n <= len(job.text_pages)):
        with_layer = job.raw_pages[:n - 1] + [job.text_pages[n - 1]] + job.raw_pages[n:]
        layer_analysed, layer_texts = ocr_core.build_pages(with_layer, known, markdown=markdown,
                                                          language=checker.language)
        share = layer_agreement(layer_texts[n - 1], texts[n - 1])
        percent = format_number(100 * share).removesuffix(".0")
        if share >= LAYER_AGREEMENT:  # this page only: the others keep their reading
            job.raw_pages[n - 1], analysed[n - 1], texts[n - 1] = with_layer[n - 1], layer_analysed[n - 1], \
                layer_texts[n - 1]
            job.from_text.add(n)
            job.scanned.remove(n)
            report.log(f"Page {n}: embedded text used as it is: it agrees at {percent}% with the "
                       "reading of the OCR (digital page drawn on a background image).")
        else:
            report.warn(f"Page {n}: full-page image whose embedded text differs from the reading of "
                        f"the OCR (agreement {percent}%: stamp, OCR of a copier or of a program); "
                        "the reading of the OCR is kept (on the command line, --text-layer use takes "
                        "the embedded text).")


def recover_lost_numbers(job, report, engine, checker, analysed, texts):
    """List numbers the OCR lost, read again in the margin of their list;
    returns ``(analysed, texts)``, laid out again when one is found."""
    areas = ocr_layout.lost_number_areas(analysed) if job.scanned and engine.started else []
    if not areas:
        return analysed, texts

    def page_image(number):
        if job.kind == "PDF":
            image = render_page(job.source, number, job.work, job.password)
        else:
            image = image_pages(job.source, job.work, only=number)[0]
        if not job.raw_pages[number - 1].get("median"):
            return image
        cleaned = median_filtered(image, job.resolutions.get(number, DPI))  # the image that was read
        image.unlink(missing_ok=True)
        return cleaned

    recovered = recover_list_numbers(areas, job.raw_pages, page_image, engine.predict, job.work)
    for number, token in recovered:
        report.log(f"Page {number}: list number “{token}” found by a second reading, "
                   "at full resolution, of the margin of the list.")
    if not recovered:
        return analysed, texts
    for n in sorted({number for number, _token in recovered}):
        job.save_raw(n, job.raw_pages[n - 1])
    known = checker.known_words if checker.available else None
    return ocr_core.build_pages(job.raw_pages, known, markdown=job.args.markdown, language=checker.language)


def write_stage(job, report, texts, removed, total_applied, started):
    """Last stage: pages joined, leftover footers removed, file written."""
    args, output = job.args, job.output
    report.stage(job.stages, job.stages, "Assembling and writing the file")
    document = ocr_core.join_pages(texts, marker=args.page_marker, markdown=args.markdown)
    document, leftovers = ocr_core.remove_footer_lines(document)
    for line in leftovers:
        report.warn(f"Leftover footer removed: {line.strip()}")
    if not document.strip():
        raise PipelineError("The final text is empty.")
    if output.exists() and not args.overwrite:
        raise PipelineError(f"The file {output} was created during the conversion; it is not replaced.")
    numbers = sum(1 for line in removed if line["kind"] == "number")
    extra = {}
    if job.cache is not None:  # the bench's cache served: the seconds are no measure of speed
        extra["paddle_cache"] = {"hits": job.cache.hits - job.cache_start[0],
                                 "misses": job.cache.misses - job.cache_start[1]}
    # A cancellation arriving now is held back until "done" is sent, so
    # that the GUI never reports "no file written" for a written file.
    with cancellation_deferred():
        write_atomically(output, document)
        report.emit(
            "done", output=str(output), pages=job.pages, characters=len(document),
            footers=len(removed) - numbers + len(leftovers), page_numbers=numbers,
            text_layer_pages=len(job.from_text),
            removed=removed + [{"page": None, "text": line.strip(), "kind": "classification"}
                               for line in leftovers],
            garbled=job.garbled,
            corrections=total_applied, seconds=round(time.monotonic() - started, 1), **extra,
        )


def llm_step(model, texts, checker, report, work, total_stages):
    """Targeted LLM corrections; returns ``(texts, applied count)``."""
    report.stage(4, total_stages, f"Correcting the text with the LLM ({model})")
    if not checker.available:
        report.warn(f"Dictionaries not available ({ocr_system.install_hint('dictionaries')}): "
                    "the words to correct cannot be chosen, step skipped.")
        report.advance(WEIGHT_LLM * len(texts))
        return texts, 0
    report.log("Dictionaries: " + ", ".join(checker.dictionaries)
               + " (only the words they do not know can be corrected).")
    suspects = []
    for text in texts:
        unknown = checker.unknown(ocr_core.words_of(text)) if text.strip() else set()
        suspects.append(ocr_core.suspicious_words(text, unknown or set()))
    prompts = [ocr_core.build_prompt(t, w, checker.language) for t, w in zip(texts, suspects) if w]
    num_ctx = ocr_core.context_size_for(prompts, NUM_PREDICT)
    report.log(f"Words unknown to the dictionaries: {sum(len(w) for w in suspects)}; only their passages "
               f"are sent to the model (context of {num_ctx} tokens).")
    result, total_applied, llm_enabled = [], 0, True
    for page, (text, words) in enumerate(zip(texts, suspects), 1):
        if not llm_enabled or not words:
            if llm_enabled and text.strip():
                report.log(f"Page {page}/{len(texts)}: no suspicious word, model not called.")
            result.append(text)
            report.advance(WEIGHT_LLM)
            continue
        report.log(f"Page {page}/{len(texts)}: {ocr_core.plural(len(words), 'suspicious word')} "
                   f"sent to {model}…")
        page_started = time.monotonic()
        try:
            corrected, applied, rejected, problem = correct_page(model, text, words, num_ctx, checker)
        except Exception as exc:  # noqa: BLE001 - never lose the OCR work for the LLM
            # Model unusable, Ollama stopped, out of memory, time-out,
            # truncated answer: the next pages would fail the same way.
            if not isinstance(exc, ocr_ollama.OllamaError):
                exc = f"unexpected error of the LLM ({type(exc).__name__}: {exc})"
            corrected, applied, rejected, problem = text, [], [], None
            llm_enabled = False
            report.warn(f"Page {page}: {exc}. Text kept without correction; "
                        "LLM corrections given up for the following pages.")
        if problem:
            report.warn(f"Page {page}: unusable answer from the model ({problem}). Text kept.")
        for item in applied:
            report.log(f"    “{item['find']}” → “{item['replace']}”")
        for item in rejected:  # technical log only
            print(f"Page {page}: suggestion refused ({item['reason']}): "
                  f"{item['find']!r} → {item['replace']!r}", file=sys.stderr)
        (work / f"page-{page:04d}-corrections.json").write_text(
            json.dumps({"words": words, "applied": applied, "rejected": rejected}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        total_applied += len(applied)
        report.log(f"Page {page}/{len(texts)}: {ocr_core.plural(len(applied), 'correction')} applied, "
                   f"{len(rejected)} refused ({format_seconds(time.monotonic() - page_started)}).")
        result.append(corrected)
        report.advance(WEIGHT_LLM)
    return result, total_applied


def prune_old_workdirs(max_age_days=7):
    """Delete work folders kept after failures more than a week ago."""
    limit = time.time() - max_age_days * 86400
    for entry in WORK_ROOT.iterdir():
        try:
            if entry.is_dir() and not entry.is_symlink() and entry.stat().st_mtime < limit:
                shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Scanned document (PDF or image) → text: PaddleOCR, layout, optional LLM correction.")
    parser.add_argument("inputs", nargs="*", metavar="FILE", help="PDFs or images (PNG, JPEG, TIFF…) to convert")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--model", help="Ollama model that corrects the words unknown to the dictionaries (e.g. gemma3:4b)")
    group.add_argument("--no-llm", action="store_true", help="no LLM correction (default)")
    parser.add_argument("--output", help="output file (with a single input file)")
    parser.add_argument("--output-dir", help="output folder (default: the folder of each document)")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing output file")
    parser.add_argument("--language", choices=("auto", *ocr_language.LANGUAGES), default="auto",
                        help="language of the documents, whose dictionary and rules correct the text: "
                             "detected in each document (auto, default), French (fr) or English (en)")
    parser.add_argument("--markdown", action="store_true", help="Markdown output (.md): headings, lists, tables")
    parser.add_argument("--page-marker", choices=ocr_core.PAGE_MARKERS, default="line",
                        help="page separation: a line “=== Page n/m ===” (default), a form feed "
                             "(formfeed) or nothing (none)")
    parser.add_argument("--text-layer", choices=("auto", "use", "ignore"), default="auto",
                        help="text already present in the PDF: used for born-digital pages, but not for "
                             "a scanned page nor if it comes from an earlier OCR (auto, default), always "
                             "used (use) or ignored (ignore)")
    parser.add_argument("--password", default=os.environ.get("OCR_PDF_PASSWORD") or None,
                        help="opening password of the PDF (or environment variable OCR_PDF_PASSWORD)")
    parser.add_argument("--threads", type=int, help="number of PaddleOCR computing threads")
    parser.add_argument("--raw-dir", help="save the raw results of PaddleOCR (measuring bench)")
    output_mode = parser.add_mutually_exclusive_group()
    output_mode.add_argument("--json", action="store_true", help="progress as JSON (one line per event)")
    output_mode.add_argument("--human", action="store_true", help="readable progress (default in a terminal)")
    parser.add_argument("--cleanup-on-error", action="store_true",
                        help="also delete the work folder after an error")
    parser.add_argument("--serve", action="store_true",
                        help="read the documents to convert on standard input, one JSON line per document "
                             "({\"input\": …, \"output\": …, \"overwrite\": …, \"password\": …}): PaddleOCR "
                             "stays loaded from one document to the next (used by the interface; implies --json)")
    args = parser.parse_args(argv)
    if args.serve:
        if args.inputs:
            parser.error("--serve reads the documents on standard input: no file argument")
        args.json, args.human = True, False
    elif not args.inputs:
        parser.error("give at least one file to convert")
    if args.output and len(args.inputs) > 1:
        parser.error("--output works with a single file only; use --output-dir for several")
    return args


def convert_file(source, args, report, engine, several=False):
    """Convert one file and report its outcome: True (written), False
    (failed, reported), None (cancelled: the process must stop)."""
    report.kept_workdir = None
    report.done = 0.0
    try:
        run(source, args, report, engine, several)
        return True
    except Cancelled:
        report.emit("cancelled")
        if threading.active_count() > 1:
            # A PaddleOCR call is still running in its worker thread: do
            # not wait for it (the work folder is already removed).
            sys.stderr.flush()
            os._exit(130)
        return None
    except PipelineError as exc:
        report.emit("error", message=str(exc), workdir=report.kept_workdir, reason=exc.reason)
    except Exception as exc:  # unexpected: report it, details on stderr
        import traceback
        traceback.print_exc()
        report.emit("error", message=f"Unexpected error: {type(exc).__name__}: {exc}",
                    workdir=report.kept_workdir)
    return False


def serve(args, report, engine):
    """Documents read on standard input, one JSON line each: ``{"input":
    path, "output": path or null, "overwrite": bool, "password": str or
    null}``.  Each one is converted like a file given on the command line,
    with the options of the command line; an "idle" event follows its
    outcome.  PaddleOCR stays loaded from one document to the next.  The
    end of the input ends the process (status 0); SIGTERM cancels the
    document in progress and ends it (130)."""
    count = 0
    try:
        while True:
            line = sys.stdin.readline()
            if not line:
                return 0
            if not line.strip():
                continue
            try:
                job = json.loads(line)
                source = Path(str(job["input"])).expanduser().resolve()
            except (ValueError, KeyError, TypeError):
                report.emit("error", message="Unreadable request (a JSON line with “input” is expected).")
                report.emit("idle")
                continue
            count += 1
            job_args = argparse.Namespace(**vars(args))
            job_args.output = job.get("output") or None
            job_args.overwrite = bool(job.get("overwrite"))
            job_args.password = job.get("password") or None
            report.emit("file", index=count, total=None, path=str(source))
            if convert_file(source, job_args, report, engine) is None:
                return 130
            report.emit("idle")
    except Cancelled:  # between two documents
        report.emit("cancelled")
        return 130


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    install_signal_handlers()
    try:
        args = parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    human = args.human or (not args.json and sys.stdout.isatty())
    # The protocol keeps the real stdout; anything else printed on stdout
    # (Python libraries or C code) is redirected to stderr - and, for a
    # person at a terminal, stderr itself goes to a log file.
    protocol = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    if human:
        try:
            CACHE_ROOT.mkdir(parents=True, exist_ok=True)
            log = os.open(CLI_LOG, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
            os.dup2(log, 2)
            os.close(log)
        except OSError:
            pass
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    report = Reporter(protocol, human=human)
    engine = Engine(args.threads)
    if args.serve:
        return serve(args, report, engine)
    sources = [Path(p).expanduser().resolve() for p in args.inputs]
    several = len(sources) > 1
    succeeded = failed = 0
    for index, source in enumerate(sources, 1):
        report.emit("file", index=index, total=len(sources), path=str(source))
        outcome = convert_file(source, args, report, engine, several)
        if outcome is None:
            return 130
        succeeded += outcome
        failed += not outcome
    if several:
        report.emit("summary", total=len(sources), succeeded=succeeded, failed=failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
