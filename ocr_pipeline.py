#!/usr/bin/env python3
"""OCR pipeline: scanned PDF (or image) in, text file out.

Runs with the Python interpreter of the PaddleOCR virtual environment
(``~/paddleocr/.venv/bin/python`` by default); the GUI starts it as a child
process.  It can also be used on its own::

    ~/paddleocr/.venv/bin/python ocr_pipeline.py document.pdf [autre.pdf …]

Steps, for each file:

1. reading: page count, existing text layer (a PDF « born digital » has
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
terminal (or with --json), as readable French text otherwise (or with
--human).  Exit status: 0 success, 1 error (at least one file), 2 invalid
arguments, 130 cancelled.
"""

import argparse
import contextlib
import json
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
import ocr_layout
import ocr_ollama

DPI = 300
NUM_PREDICT = 1024
LLM_TIMEOUT = 1800.0
CACHE_ROOT = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ocr"
WORK_ROOT = CACHE_ROOT / "work"
CLI_LOG = CACHE_ROOT / "ligne-de-commande.log"

# PaddleOCR settings, chosen on the bench (bench/README.md):
# - page orientation classifier on: pages scanned upside down or sideways are
#   read (CER 94 % -> 1.2 % on such a page), no wrong rotation measured;
# - text detection on the page reduced to 1920 px (longest side): the same
#   lines are found, detection is 3 to 4 times faster, recognition still
#   reads the full-resolution image;
# - document unwarping and per-line orientation stay off: both lose text.
PADDLE_SETTINGS = dict(
    use_doc_orientation_classify=True,
    use_doc_unwarping=False,
    use_textline_orientation=False,
    text_det_limit_type="max",
    text_det_limit_side_len=1920,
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

# A page whose text layer has fewer characters is treated as a scan.
TEXT_LAYER_MIN_CHARS = 30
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
    """Progress of the pipeline: JSON lines (GUI, scripts) or French text (terminal)."""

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
            line = f"  Étape {fields['number']}/{fields['total']} : {fields['label']}"
        elif kind == "log":
            prefix = "  Attention : " if fields.get("level") == "warning" else "    "
            line = prefix + fields.get("message", "")
        elif kind == "done":
            line = (f"  Terminé en {format_seconds(fields['seconds'])} → {fields['output']} "
                    f"({ocr_core.plural(fields['pages'], 'page')}, "
                    f"{ocr_core.plural(fields['characters'], 'caractère')})")
        elif kind == "error":
            line = "  Échec : " + fields.get("message", "")
            if fields.get("workdir"):
                line += f"\n  Fichiers intermédiaires conservés : {fields['workdir']}"
            line += f"\n  Journal technique : {CLI_LOG}"
        elif kind == "cancelled":
            line = "  Annulé."
        elif kind == "summary":
            line = (f"\n{ocr_core.plural(fields['succeeded'], 'fichier converti', 'fichiers convertis')}, "
                    f"{ocr_core.plural(fields['failed'], 'échec')}.")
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


french_number = ocr_core.french_number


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
    with « std::exception » when called from another thread.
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
    """Run an external command; its output is relayed to stderr."""
    try:
        completed = subprocess.run(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, errors="replace", timeout=timeout, env=env,
        )
    except FileNotFoundError:
        raise PipelineError(f"{what} : programme introuvable ({args[0]}).") from None
    except subprocess.TimeoutExpired:
        raise PipelineError(f"{what} : délai dépassé ({timeout} s).") from None
    sys.stderr.write(completed.stderr)
    sys.stderr.flush()
    if check and completed.returncode != 0:
        detail = _tail(completed.stderr or completed.stdout)
        raise PipelineError(f"{what} a échoué (code {completed.returncode}).\n{detail}".rstrip())
    return completed


def check_tools():
    missing = [tool for tool in ("pdfinfo", "pdftoppm", "pdftotext", "pdffonts") if shutil.which(tool) is None]
    if missing:
        raise PipelineError("Programmes manquants : " + ", ".join(missing)
                            + ".\nInstallation : sudo apt install poppler-utils")


def check_model(model):
    """Exact installed name of ``model`` (``name`` alone means ``name:latest``)."""
    try:
        installed = ocr_ollama.list_models()
    except ocr_ollama.OllamaError as exc:
        raise PipelineError(
            f"{exc}\nDémarre Ollama (« systemctl start ollama » ou « ollama serve ») "
            "ou choisis « Aucun » pour se passer des corrections LLM."
        ) from None
    for candidate in (model, model + ":latest"):
        if candidate in installed:
            return candidate
    raise PipelineError(f"Le modèle « {model} » n'est pas installé dans Ollama.")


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
                raise PipelineError(f"Mot de passe incorrect pour {pdf.name}.", reason="bad_password")
            raise PipelineError(
                f"{pdf.name} est protégé par un mot de passe d'ouverture. Indique-le (option --password "
                "en ligne de commande) ou enregistre une copie sans mot de passe.", reason="password")
        raise PipelineError(f"{pdf.name} n'est pas un PDF valide ou il est endommagé "
                            f"(pdfinfo : {_tail(output, 2)}).")
    for line in completed.stdout.splitlines():
        if line.startswith("Pages:"):
            value = line.split(":", 1)[1].strip()
            if value.isdigit() and int(value) > 0:
                return int(value)
    raise PipelineError(f"{pdf.name} : nombre de pages introuvable ou nul.")


def inspect_text_layer(pdf, password=None):
    """Text already present in a PDF: ``{"pages": {n: characters}, "ocr_layer": bool}``.

    ``ocr_layer`` is True when the text comes from an earlier OCR (invisible
    « GlyphLessFont » of Tesseract / OCRmyPDF): its quality is unknown.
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


def text_layer_pages(info, pages, mode):
    """Pages whose text layer is used: with "use", every page with text; with
    "auto", the same unless the text comes from an earlier OCR; never with "ignore"."""
    if mode == "ignore" or (mode == "auto" and info["ocr_layer"]):
        return set()
    return {n for n, count in info["pages"].items() if count >= TEXT_LAYER_MIN_CHARS and n <= pages}


def text_layer_raw_pages(pdf, password=None):
    """Raw pages (same form as ``raw_result``) from the PDF text layer:
    one item per run of words of a line (``pdftotext -bbox-layout``)."""
    completed = run_tool(["pdftotext", *_password_args(password), "-bbox-layout", "-enc", "UTF-8",
                          str(pdf), "-"], "pdftotext", timeout=300)
    try:
        root = ElementTree.fromstring(completed.stdout)
    except ElementTree.ParseError as exc:
        raise PipelineError(f"Couche texte illisible ({exc}).") from None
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
        raise PipelineError(f"pdftoppm n'a pas produit l'image de la page {page}.")
    return image


def image_pages(source, work):
    """The frames of an image file as uncompressed PPM / PGM files (one page per frame)."""
    try:
        from PIL import Image, ImageSequence
    except ImportError:
        raise PipelineError("Pillow est nécessaire pour lire les images (pip install pillow).") from None
    pages = []
    try:
        with Image.open(source) as image:
            for number, frame in enumerate(ImageSequence.Iterator(image), 1):
                grey = frame.mode in ("1", "L", "I;16")
                path = work / f"page-{number:04d}.{'pgm' if grey else 'ppm'}"
                frame.convert("L" if grey else "RGB").save(path)
                pages.append(path)
    except OSError as exc:
        raise PipelineError(f"Image illisible : {source.name} ({exc}).") from None
    if not pages:
        raise PipelineError(f"Image vide : {source.name}.")
    return pages


# ---------------------------------------------------------------------------
# PaddleOCR
# ---------------------------------------------------------------------------


def load_paddle(worker, threads=None):
    """Import PaddleOCR (main thread) and load its models in ``worker``."""
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    try:
        from paddleocr import PaddleOCR
    except ImportError as exc:
        raise PipelineError(
            f"PaddleOCR n'est pas disponible pour {sys.executable} ({exc}).\n"
            "Le pipeline doit être lancé avec le Python de l'environnement PaddleOCR."
        ) from None
    # Importing Paddle installs its own C++ handler for SIGTERM, which kills
    # the process at once: no clean-up, no "cancelled" message.  Take it back.
    try:
        import paddle
        paddle.disable_signal_handler()
    except (ImportError, AttributeError):
        pass
    install_signal_handlers()
    settings = dict(PADDLE_SETTINGS)
    if threads:
        settings["cpu_threads"] = int(threads)
    return worker.call(lambda: PaddleOCR(**settings))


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


def recognise(worker, ocr, png):
    result = worker.call(ocr.predict, str(png))
    if not result:
        return {"texts": [], "scores": [], "boxes": [], "polys": [], "angle": None, "width": 0, "height": 0}
    return raw_result(result[0], png)


# ---------------------------------------------------------------------------
# Dictionaries and LLM
# ---------------------------------------------------------------------------


class SpellChecker:
    """Words unknown to the French and English dictionaries (enchant-2).

    A word is "unknown" when no dictionary accepts it.  ``available`` is
    False when enchant-2 or the French dictionary is missing.
    """

    FRENCH = ("fr_CH", "fr_FR", "fr")
    ENGLISH = ("en_US", "en_GB")

    def __init__(self):
        self.dictionaries = []
        if shutil.which("enchant-2"):
            for candidates in (self.FRENCH, self.ENGLISH):
                found = next((d for d in candidates if self._flagged(d, ["maison"]) is not None), None)
                if found:
                    self.dictionaries.append(found)
        if not self.dictionaries or self.dictionaries[0] not in self.FRENCH:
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

    def known_words(self, words):
        """Subset of ``words`` known to at least one dictionary; None if the check failed."""
        words = set(words)
        unknown = self.unknown(words)
        return None if unknown is None else words - unknown

    def unknown(self, words):
        """Subset of ``words`` that no dictionary knows; None if the check failed."""
        remaining = set(words)
        for dictionary in self.dictionaries:
            if not remaining:
                break
            flagged = self._flagged(dictionary, sorted(remaining))
            if flagged is None:
                return None
            remaining &= flagged
        return remaining


def correct_page(model, text, words, num_ctx, checker):
    """LLM corrections for one page: ``(text, applied, rejected, problem)``.

    Only the excerpts around ``words`` (the words unknown to the
    dictionaries) are sent to the model.  ``rejected`` lists the proposals
    that were not applied, with the reason.

    Raises ``ocr_ollama.OllamaError`` when Ollama itself fails.
    """
    answer = ocr_ollama.generate(
        model, ocr_core.build_prompt(text, words), schema=ocr_core.CORRECTIONS_SCHEMA,
        num_ctx=num_ctx, num_predict=NUM_PREDICT, timeout=LLM_TIMEOUT,
    )
    corrections, problem = ocr_core.parse_llm_response(answer)
    if corrections is None:
        return text, [], [], problem
    unknown = None
    if checker.available:
        unknown = checker.unknown(ocr_core.words_to_check(corrections))
        if unknown is None:
            return text, [], [], "vérification orthographique en échec, aucune correction appliquée"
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
    """PaddleOCR, loaded at the first page that needs it, kept for the next files."""

    def __init__(self, threads=None):
        self.threads = threads
        self.worker = None
        self.ocr = None

    def recognise(self, png, report):
        if self.ocr is None:
            report.log("Initialisation de PaddleOCR…")
            self.worker = PaddleThread()
            self.ocr = load_paddle(self.worker, self.threads)
            report.advance(WEIGHT_PADDLE_INIT)
        return recognise(self.worker, self.ocr, png)


def _page_notes(number, total, page):
    """Messages about one analysed page: ``(infos, warnings)``."""
    infos, warnings = [], []
    details = [ocr_core.plural(page.characters, "caractère")]
    if page.angle:
        details.append(f"page tournée de {page.angle}° redressée")
    if abs(page.skew) >= 0.3:
        details.append(f"inclinaison de {french_number(abs(page.skew))}° compensée")
    if page.dropped:
        details.append(f"{ocr_core.plural(page.dropped, 'tache écartée', 'taches écartées')}")
    if page.accent_fixes:
        details.append(("accents corrigés : " if len(page.accent_fixes) > 1 else "accent corrigé : ")
                       + ", ".join(f"{wrong} → {right}" for wrong, right in page.accent_fixes))
    infos.append(f"Page {number}/{total} : " + ", ".join(details) + ".")
    if not page.items:
        warnings.append(f"Page {number} : aucun texte reconnu (page blanche ou image seule).")
    elif page.mean_score and page.mean_score < ocr_layout.LOW_PAGE_SCORE:
        warnings.append(f"Page {number} : reconnaissance peu fiable (confiance moyenne "
                        f"{round(page.mean_score * 100)} %) ; vérifier le texte de cette page.")
    return infos, warnings


def run(source, args, report, engine, several=False):
    started = time.monotonic()
    output = output_for(source, args, several)
    use_llm = args.model is not None

    # -- Checks -----------------------------------------------------------
    if not source.is_file():
        raise PipelineError(f"Fichier introuvable : {source}")
    if output == source:
        raise PipelineError("Le fichier de sortie serait le document lui-même ; choisis un autre nom.")
    if not output.parent.is_dir() or not os.access(output.parent, os.W_OK):
        raise PipelineError(f"Impossible d'écrire dans le dossier {output.parent} (lecture seule ?). "
                            "Choisis un autre dossier de sortie (option --output-dir).")
    if output.exists() and not output.is_file():
        raise PipelineError(f"{output} existe et n'est pas un fichier : impossible d'y écrire le texte.")
    if output.exists() and not args.overwrite:
        raise PipelineError(f"Le fichier {output} existe déjà (option --overwrite pour le remplacer).")
    kind = input_kind(source)
    if kind is None:
        raise PipelineError(f"{source.name} n'est ni un PDF ni une image (PNG, JPEG, TIFF, BMP, WEBP).")
    check_tools()
    if use_llm:
        args.model = check_model(args.model)

    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    prune_old_workdirs()
    work = Path(tempfile.mkdtemp(prefix=f"{time.strftime('%Y%m%d-%H%M%S')}-", dir=WORK_ROOT))
    # The GUI removes this folder itself if it ever has to kill the pipeline.
    report.emit("workdir", path=str(work))
    keep_work = False
    total_stages = 5 if use_llm else 4
    try:
        # -- 1. Reading ---------------------------------------------------
        report.stage(1, total_stages, "Lecture du document")
        if kind == "PDF":
            pages, password = open_pdf(source, args.password)
            info = inspect_text_layer(source, password)
            from_text = text_layer_pages(info, pages, args.text_layer)
        else:
            images = image_pages(source, work)
            pages, info, from_text = len(images), {"pages": {}, "ocr_layer": False}, set()
            password = None
        report.log(f"{'PDF' if kind == 'PDF' else 'Image ' + kind} : {source.name} — {ocr_core.plural(pages, 'page')}")
        report.log(f"Résultat : {output}")
        if info["pages"] and not from_text:
            origin = "d'un OCR précédent" if info["ocr_layer"] else "du PDF"
            report.log(f"Le PDF contient déjà du texte ({origin}) : il est ignoré, les pages sont relues par l'OCR.")
        if from_text:
            report.log(f"Texte du PDF utilisé tel quel pour {ocr_core.plural(len(from_text), 'page')} "
                       "(document numérique : pas d'OCR nécessaire).")
        scanned = [n for n in range(1, pages + 1) if n not in from_text]
        report.log("Correction LLM : " + (args.model if use_llm else "aucune"))
        report.total = (len(scanned) * (WEIGHT_RENDER + WEIGHT_PADDLE) + len(from_text) * WEIGHT_TEXT_PAGE
                        + pages * (WEIGHT_LAYOUT + (WEIGHT_LLM if use_llm else 0))
                        + (WEIGHT_PADDLE_INIT if scanned and engine.ocr is None else 0))
        raw_pages = [None] * pages
        if from_text:
            text_pages = text_layer_raw_pages(source, password)
            for n in from_text:
                if n <= len(text_pages):
                    raw_pages[n - 1] = text_pages[n - 1]
                report.advance(WEIGHT_TEXT_PAGE)

        # -- 2. Recognition -------------------------------------------------
        report.stage(2, total_stages, "Reconnaissance du texte (PaddleOCR)")
        if not scanned:
            report.log("Aucune page à reconnaître.")
        for n in scanned:
            image = render_page(source, n, work, password) if kind == "PDF" else images[n - 1]
            report.advance(WEIGHT_RENDER)
            page_started = time.monotonic()
            raw = engine.recognise(image, report)
            raw["seconds"] = round(time.monotonic() - page_started, 1)
            image.unlink(missing_ok=True)  # 26 MB a page; the recognised result is kept
            raw_pages[n - 1] = raw
            (work / f"page-{n:04d}.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            if args.raw_dir:
                target = Path(args.raw_dir) / source.stem
                target.mkdir(parents=True, exist_ok=True)
                (target / f"page-{n}.json").write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
            report.log(f"Page {n}/{pages} lue en {format_seconds(raw['seconds'])}.")
            report.advance(WEIGHT_PADDLE)
        raw_pages = [r if r is not None else {"texts": [], "scores": [], "boxes": []} for r in raw_pages]

        # -- 3. Layout ----------------------------------------------------
        report.stage(3, total_stages, "Mise en page (colonnes, paragraphes, listes, tableaux)")
        checker = SpellChecker()
        if not checker.available:
            report.warn("Dictionnaires indisponibles (sudo apt install enchant-2 hunspell-fr hunspell-en-us) : "
                        "les mots coupés en fin de ligne sont recollés sans vérification.")
        analysed, texts = ocr_core.build_pages(raw_pages, checker.known_words if checker.available else None,
                                               markdown=args.markdown)
        furniture = numbers = 0
        for n, page in enumerate(analysed, 1):
            numbers += sum(1 for line in page.furniture if ocr_layout.is_page_number(line))
            furniture += sum(1 for line in page.furniture if not ocr_layout.is_page_number(line))
            infos, warnings = _page_notes(n, pages, page)
            for message in infos:
                report.log(message)
            for message in warnings:
                report.warn(message)
            report.advance(WEIGHT_LAYOUT)
        report.log(f"Retirés : {ocr_core.plural(furniture, 'en-tête ou pied de page', 'en-têtes ou pieds de page')}, "
                   f"{ocr_core.plural(numbers, 'numéro de page', 'numéros de page')}.")
        if not any(t.strip() for t in texts):
            raise PipelineError("Aucun texte n'a été reconnu dans le document.")

        # -- 4. LLM corrections ---------------------------------------------
        total_applied = 0
        if use_llm:
            texts, total_applied = llm_step(args.model, texts, checker, report, work, total_stages)

        # -- 5. Assembly --------------------------------------------------
        report.stage(total_stages, total_stages, "Assemblage et écriture du fichier")
        document = ocr_core.join_pages(texts, marker=args.page_marker, markdown=args.markdown)
        document, leftovers = ocr_core.remove_footer_lines(document)
        for line in leftovers:
            report.warn(f"Pied de page résiduel retiré : {line.strip()}")
        if not document.strip():
            raise PipelineError("Le texte final est vide.")
        if output.exists() and not args.overwrite:
            raise PipelineError(f"Le fichier {output} a été créé pendant le traitement ; il n'est pas remplacé.")
        # A cancellation arriving now is held back until "done" is sent, so
        # that the GUI never reports "no file written" for a written file.
        with cancellation_deferred():
            write_atomically(output, document)
            report.emit(
                "done", output=str(output), pages=pages, characters=len(document),
                footers=furniture + len(leftovers), page_numbers=numbers, text_layer_pages=len(from_text),
                corrections=total_applied, seconds=round(time.monotonic() - started, 1),
            )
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


def llm_step(model, texts, checker, report, work, total_stages):
    """Targeted LLM corrections; returns ``(texts, applied count)``."""
    report.stage(4, total_stages, f"Corrections OCR par le LLM ({model})")
    if not checker.available:
        report.warn("Dictionnaires indisponibles (sudo apt install enchant-2 hunspell-fr hunspell-en-us) : "
                     "corrections LLM impossibles à cibler, étape sautée.")
        report.advance(WEIGHT_LLM * len(texts))
        return texts, 0
    report.log("Dictionnaires : " + ", ".join(checker.dictionaries)
               + " (seuls les mots qu'ils ne connaissent pas peuvent être corrigés).")
    suspects = []
    for text in texts:
        unknown = checker.unknown(ocr_core.words_of(text)) if text.strip() else set()
        suspects.append(ocr_core.suspicious_words(text, unknown or set()))
    prompts = [ocr_core.build_prompt(t, w) for t, w in zip(texts, suspects) if w]
    num_ctx = ocr_core.context_size_for(prompts, NUM_PREDICT)
    report.log(f"Mots inconnus des dictionnaires : {sum(len(w) for w in suspects)} ; seuls leurs passages "
               f"sont soumis au modèle (contexte {num_ctx} jetons).")
    result, total_applied, llm_enabled = [], 0, True
    for page, (text, words) in enumerate(zip(texts, suspects), 1):
        if not llm_enabled or not words:
            if llm_enabled and text.strip():
                report.log(f"Page {page}/{len(texts)} : aucun mot suspect, pas d'appel au modèle.")
            result.append(text)
            report.advance(WEIGHT_LLM)
            continue
        report.log(f"Page {page}/{len(texts)} : {ocr_core.plural(len(words), 'mot suspect', 'mots suspects')} "
                   f"soumis à {model}…")
        page_started = time.monotonic()
        try:
            corrected, applied, rejected, problem = correct_page(model, text, words, num_ctx, checker)
        except Exception as exc:  # noqa: BLE001 - never lose the OCR work for the LLM
            # Model unusable, Ollama stopped, out of memory, time-out,
            # truncated answer: the next pages would fail the same way.
            if not isinstance(exc, ocr_ollama.OllamaError):
                exc = f"erreur inattendue du LLM ({type(exc).__name__} : {exc})"
            corrected, applied, rejected, problem = text, [], [], None
            llm_enabled = False
            report.warn(f"Page {page} : {exc}. Texte conservé sans correction ; "
                        "corrections LLM abandonnées pour les pages suivantes.")
        if problem:
            report.warn(f"Page {page} : réponse du modèle inutilisable ({problem}). Texte conservé.")
        for item in applied:
            report.log(f"    « {item['find']} » → « {item['replace']} »")
        for item in rejected:  # technical log only
            print(f"Page {page} : proposition écartée ({item['reason']}) : "
                  f"{item['find']!r} → {item['replace']!r}", file=sys.stderr)
        (work / f"page-{page:04d}-corrections.json").write_text(
            json.dumps({"words": words, "applied": applied, "rejected": rejected}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        total_applied += len(applied)
        report.log(f"Page {page}/{len(texts)} : {ocr_core.plural(len(applied), 'correction appliquée', 'corrections appliquées')}, "
                   f"{ocr_core.plural(len(rejected), 'écartée')} ({format_seconds(time.monotonic() - page_started)}).")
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
        description="Document numérisé (PDF ou image) → texte : PaddleOCR, mise en page, correction LLM facultative.")
    parser.add_argument("inputs", nargs="+", metavar="FICHIER", help="PDF ou images (PNG, JPEG, TIFF…) à convertir")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--model", help="modèle Ollama pour corriger les mots inconnus des dictionnaires (ex. gemma3:4b)")
    group.add_argument("--no-llm", action="store_true", help="aucune correction LLM (par défaut)")
    parser.add_argument("--output", help="fichier de sortie (un seul fichier en entrée)")
    parser.add_argument("--output-dir", help="dossier de sortie (défaut : le dossier de chaque document)")
    parser.add_argument("--overwrite", action="store_true", help="remplacer un fichier de sortie existant")
    parser.add_argument("--markdown", action="store_true", help="sortie Markdown (.md) : titres, listes, tableaux")
    parser.add_argument("--page-marker", choices=ocr_core.PAGE_MARKERS, default="line",
                        help="séparation des pages : ligne « === Page n/m === » (défaut), saut de page "
                             "(formfeed) ou aucune")
    parser.add_argument("--text-layer", choices=("auto", "use", "ignore"), default="auto",
                        help="texte déjà présent dans le PDF : utilisé s'il ne vient pas d'un OCR précédent "
                             "(auto, défaut), toujours utilisé (use) ou ignoré (ignore)")
    parser.add_argument("--password", default=os.environ.get("OCR_PDF_PASSWORD") or None,
                        help="mot de passe d'ouverture du PDF (ou variable d'environnement OCR_PDF_PASSWORD)")
    parser.add_argument("--threads", type=int, help="nombre de fils de calcul de PaddleOCR")
    parser.add_argument("--raw-dir", help="enregistrer les résultats bruts de PaddleOCR (banc de mesure)")
    output_mode = parser.add_mutually_exclusive_group()
    output_mode.add_argument("--json", action="store_true", help="progression en JSON (une ligne par événement)")
    output_mode.add_argument("--human", action="store_true", help="progression lisible (défaut dans un terminal)")
    parser.add_argument("--cleanup-on-error", action="store_true",
                        help="supprimer aussi le dossier de travail en cas d'erreur")
    args = parser.parse_args(argv)
    if args.output and len(args.inputs) > 1:
        parser.error("--output ne s'utilise qu'avec un seul fichier ; avec plusieurs, utiliser --output-dir")
    return args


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
    sources = [Path(p).expanduser().resolve() for p in args.inputs]
    several = len(sources) > 1
    succeeded = failed = 0
    for index, source in enumerate(sources, 1):
        report.emit("file", index=index, total=len(sources), path=str(source))
        report.kept_workdir = None
        report.done = 0.0
        try:
            run(source, args, report, engine, several)
            succeeded += 1
        except Cancelled:
            report.emit("cancelled")
            if threading.active_count() > 1:
                # A PaddleOCR call is still running in its worker thread: do
                # not wait for it (the work folder is already removed).
                sys.stderr.flush()
                os._exit(130)
            return 130
        except PipelineError as exc:
            failed += 1
            report.emit("error", message=str(exc), workdir=report.kept_workdir, reason=exc.reason)
        except Exception as exc:  # unexpected: report it, details on stderr
            import traceback
            traceback.print_exc()
            failed += 1
            report.emit("error", message=f"Erreur inattendue : {type(exc).__name__} : {exc}",
                        workdir=report.kept_workdir)
    if several:
        report.emit("summary", total=len(sources), succeeded=succeeded, failed=failed)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
