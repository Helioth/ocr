#!/usr/bin/env python3
"""OCR pipeline: PDF in, text file out.

Runs with the Python interpreter of the PaddleOCR virtual environment
(``~/paddleocr/.venv/bin/python`` by default); the GUI starts it as a child
process.  It can also be used on its own::

    ~/paddleocr/.venv/bin/python ocr_pipeline.py document.pdf --model gemma3:4b

Steps (same processing as ``ocr_script.sh`` V5):

1. OCRmyPDF pre-processing: rasterise, deskew, clean.  Its Tesseract OCR is
   skipped (``--tesseract-timeout 0``): that text layer was never used, and
   skipping it halves the time while the page images stay pixel-identical.
   Tesseract still runs for the deskew angle detection;
2. rendering of each page to PNG at 300 DPI (pdftoppm);
3. PaddleOCR text recognition and layout reconstruction - the source of
   truth;
4. removal of classification footers and page numbers;
5. optional, conservative corrections of obvious OCR errors by a local LLM
   (Ollama), validated one by one;
6. assembly and atomic write of ``<name>.txt`` next to the PDF.

Progress is reported as JSON lines on the original standard output; every
other output (libraries, tools) goes to standard error.  Exit status: 0
success, 1 error, 2 invalid arguments, 130 cancelled.
"""

import argparse
import contextlib
import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import ocr_core
import ocr_ollama

DPI = 300
NUM_PREDICT = 2048
LLM_TIMEOUT = 1800.0
WORK_ROOT = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "ocr" / "work"

# Relative cost of each step (seconds per page, PaddleOCR initialisation
# once), used to weight the progress bar.  Measured on a 4-page scanned A4
# document, CPU only (12 threads, no GPU): OCRmyPDF 7 s, pdftoppm 1.2 s,
# PaddleOCR 48 s, gemma3:4b 55-80 s.  Only completed work advances the bar.
WEIGHT_PREPROCESS = 7.0
WEIGHT_RENDER = 1.2
WEIGHT_PADDLE_INIT = 3.0
WEIGHT_PADDLE = 48.0
WEIGHT_LLM = 70.0


class PipelineError(Exception):
    """A step failed; the message is shown to the user as is."""


class Cancelled(BaseException):
    """SIGTERM/SIGINT received.

    A BaseException, like KeyboardInterrupt, so that the ``except Exception``
    clauses that keep the document going never swallow a cancellation.
    """


class Reporter:
    """Writes the JSON-lines protocol to a dedicated file descriptor."""

    def __init__(self, stream):
        self.stream = stream
        self.total = 1.0
        self.done = 0.0
        self.kept_workdir = None

    def emit(self, kind, **fields):
        fields["type"] = kind
        self.stream.write(json.dumps(fields, ensure_ascii=False) + "\n")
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


def _tail(text, lines=15):
    return "\n".join((text or "").strip().splitlines()[-lines:])


def run_tool(args, what, timeout=None, env=None):
    """Run an external command; its output is relayed to stderr."""
    try:
        completed = subprocess.run(
            args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors="replace", timeout=timeout, env=env,
        )
    except FileNotFoundError:
        raise PipelineError(f"{what} : programme introuvable ({args[0]}).") from None
    except subprocess.TimeoutExpired:
        raise PipelineError(f"{what} : délai dépassé ({timeout} s).") from None
    sys.stderr.write(completed.stdout)
    sys.stderr.flush()
    if completed.returncode != 0:
        detail = _tail(completed.stdout)
        raise PipelineError(f"{what} a échoué (code {completed.returncode}).\n{detail}".rstrip())
    return completed.stdout


def pdf_page_count(pdf, what):
    output = run_tool(["pdfinfo", str(pdf)], what, timeout=60)
    for line in output.splitlines():
        if line.startswith("Pages:"):
            value = line.split(":", 1)[1].strip()
            if value.isdigit() and int(value) > 0:
                return int(value)
    raise PipelineError(f"{what} : nombre de pages introuvable ou nul.")


def check_tools():
    missing = [tool for tool in ("ocrmypdf", "unpaper", "pdfinfo", "pdftoppm") if shutil.which(tool) is None]
    if missing:
        raise PipelineError(
            "Programmes manquants : " + ", ".join(missing)
            + ".\nInstallation : sudo apt install ocrmypdf unpaper poppler-utils"
        )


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


def preprocess(source, target, jobs, work):
    # OCRmyPDF keeps its page images in $TMPDIR and does not remove them when
    # it is killed: pointing TMPDIR into the work folder makes the clean-up
    # of an interrupted run complete.
    temporary = work / "ocrmypdf-tmp"
    temporary.mkdir()
    run_tool(
        ["ocrmypdf", "--jobs", str(jobs), "--optimize", "1", "--force-ocr",
         "--deskew", "--clean-final", "--tesseract-timeout", "0",
         str(source), str(target)],
        "OCRmyPDF",
        env=dict(os.environ, TMPDIR=str(temporary)),
    )
    if not target.is_file() or target.stat().st_size == 0:
        raise PipelineError("OCRmyPDF n'a pas produit de PDF.")


def render_page(pdf, page, work):
    prefix = work / f"page-{page:04d}"
    run_tool(["pdftoppm", "-r", str(DPI), "-png", "-f", str(page), "-l", str(page),
              "-singlefile", str(pdf), str(prefix)], f"pdftoppm (page {page})", timeout=600)
    png = prefix.with_suffix(".png")
    if not png.is_file() or png.stat().st_size == 0:
        raise PipelineError(f"pdftoppm n'a pas produit l'image de la page {page}.")
    return png


def load_paddle(worker):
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
    return worker.call(lambda: PaddleOCR(
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        lang="fr",
    ))


def recognise(worker, ocr, png):
    result = worker.call(ocr.predict, str(png))
    if not result:
        return ""
    page = result[0]
    return ocr_core.reconstruct_layout(page["rec_texts"], page["rec_boxes"], page["rec_scores"])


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


def correct_page(model, text, num_ctx, checker):
    """LLM corrections for one page: ``(text, applied, rejected, problem)``.

    ``rejected`` lists the proposals that were not applied, with the reason.

    Raises ``ocr_ollama.OllamaError`` when Ollama itself fails.
    """
    answer = ocr_ollama.generate(
        model, ocr_core.build_prompt(text), schema=ocr_core.CORRECTIONS_SCHEMA,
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


def run(args, report):
    started = time.monotonic()
    source = Path(args.input).expanduser().resolve()
    output = Path(args.output).expanduser().resolve() if args.output else ocr_core.output_path_for(source)
    use_llm = args.model is not None
    total_stages = 6 if use_llm else 5

    # -- Checks -----------------------------------------------------------
    if not source.is_file():
        raise PipelineError(f"PDF introuvable : {source}")
    if output == source:
        raise PipelineError("Le fichier de sortie serait le PDF lui-même ; renomme le PDF en .pdf.")
    if not output.parent.is_dir() or not os.access(output.parent, os.W_OK):
        raise PipelineError(f"Impossible d'écrire dans le dossier {output.parent}")
    if output.exists() and not output.is_file():
        raise PipelineError(f"{output} existe et n'est pas un fichier : impossible d'y écrire le texte.")
    if output.exists() and not args.overwrite:
        raise PipelineError(f"Le fichier {output} existe déjà (option --overwrite pour le remplacer).")
    check_tools()
    if use_llm:
        args.model = check_model(args.model)

    pages = pdf_page_count(source, "Lecture du PDF (pdfinfo)")
    report.log(f"PDF : {source.name} — {pages} page(s)")
    report.log(f"Résultat : {output}")
    report.log("Correction LLM : " + (args.model if use_llm else "aucune (PaddleOCR seul)"))
    report.total = pages * (WEIGHT_PREPROCESS + WEIGHT_RENDER + WEIGHT_PADDLE
                            + (WEIGHT_LLM if use_llm else 0)) + WEIGHT_PADDLE_INIT

    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    prune_old_workdirs()
    work = Path(tempfile.mkdtemp(prefix=f"{time.strftime('%Y%m%d-%H%M%S')}-", dir=WORK_ROOT))
    # The GUI removes this folder itself if it ever has to kill the pipeline.
    report.emit("workdir", path=str(work))
    keep_work = False
    try:
        # -- 1. Pre-processing -------------------------------------------
        report.stage(1, total_stages, "Prétraitement OCRmyPDF (redressement, nettoyage)")
        preprocessed = work / "preprocessed.pdf"
        preprocess(source, preprocessed, jobs=max(1, min(4, (os.cpu_count() or 2) // 2)), work=work)
        check = pdf_page_count(preprocessed, "Lecture du PDF prétraité (pdfinfo)")
        if check != pages:
            raise PipelineError(f"Le PDF prétraité a {check} pages au lieu de {pages}.")
        report.advance(pages * WEIGHT_PREPROCESS)
        report.log(f"Prétraitement terminé ({preprocessed.stat().st_size / 1e6:.1f} Mo).")

        # -- 2. Rendering ------------------------------------------------
        report.stage(2, total_stages, f"Rendu des pages en images ({DPI} DPI)")
        images = []
        for page in range(1, pages + 1):
            images.append(render_page(preprocessed, page, work))
            report.advance(WEIGHT_RENDER)
        report.log(f"{pages} image(s) de page créée(s).")

        # -- 3. PaddleOCR ------------------------------------------------
        report.stage(3, total_stages, "Reconnaissance du texte (PaddleOCR)")
        report.log("Initialisation de PaddleOCR…")
        paddle_thread = PaddleThread()
        ocr = load_paddle(paddle_thread)
        report.advance(WEIGHT_PADDLE_INIT)
        raw_pages = []
        for page, png in enumerate(images, 1):
            text = recognise(paddle_thread, ocr, png)
            (work / f"page-{page:04d}.txt").write_text(text + "\n", encoding="utf-8")
            if not text.strip():
                report.warn(f"Page {page} : aucun texte reconnu (page blanche ou image seule).")
            else:
                report.log(f"Page {page}/{pages} reconnue ({len(text)} caractères).")
            raw_pages.append(text + "\n" if text else "")
            report.advance(WEIGHT_PADDLE)
        if not any(p.strip() for p in raw_pages):
            raise PipelineError("Aucun texte n'a été reconnu dans le document.")

        # -- 4. Cleaning -------------------------------------------------
        report.stage(4, total_stages, "Suppression des pieds de page et numéros de page")
        clean_pages = []
        footers = numbers = 0
        for page, text in enumerate(raw_pages, 1):
            clean, removed_footers, removed_numbers = ocr_core.clean_page(text)
            footers += removed_footers
            numbers += removed_numbers
            if text.strip() and not clean.strip():
                report.warn(f"Page {page} : vide après nettoyage (seulement un pied de page ?).")
            clean_pages.append(clean)
        report.log(f"Pieds de page supprimés : {footers} ; numéros de page supprimés : {numbers}.")

        # -- 5. LLM corrections ------------------------------------------
        final_pages = clean_pages
        total_applied = 0
        if use_llm:
            report.stage(5, total_stages, f"Corrections OCR par le LLM ({args.model})")
            num_ctx = ocr_core.context_size_for(clean_pages, NUM_PREDICT)
            report.log(f"Contexte du modèle : {num_ctx} jetons.")
            checker = SpellChecker()
            if checker.available:
                report.log("Dictionnaires : " + ", ".join(checker.dictionaries)
                           + " (seuls les mots inconnus peuvent être corrigés).")
            else:
                report.warn("Dictionnaires indisponibles (sudo apt install enchant-2 hunspell-fr hunspell-en-us) : "
                            "les corrections ne sont plus limitées aux mots inconnus.")
            final_pages = []
            llm_enabled = True
            for page, text in enumerate(clean_pages, 1):
                if not llm_enabled or not text.strip():
                    final_pages.append(text)
                    report.advance(WEIGHT_LLM)
                    continue
                report.log(f"Page {page}/{pages} : analyse par {args.model}…")
                page_started = time.monotonic()
                try:
                    corrected, applied, rejected, problem = correct_page(args.model, text, num_ctx, checker)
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
                    json.dumps({"applied": applied, "rejected": rejected}, ensure_ascii=False, indent=2),
                    encoding="utf-8")
                total_applied += len(applied)
                report.log(
                    f"Page {page}/{pages} : {len(applied)} correction(s) appliquée(s), "
                    f"{len(rejected)} écartée(s) ({time.monotonic() - page_started:.0f} s)."
                )
                final_pages.append(corrected)
                report.advance(WEIGHT_LLM)

        # -- 6. Assembly -------------------------------------------------
        report.stage(total_stages, total_stages, "Assemblage et écriture du fichier texte")
        document = ocr_core.join_pages(final_pages)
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
                footers=footers + len(leftovers), page_numbers=numbers,
                corrections=total_applied, seconds=round(time.monotonic() - started, 1),
            )
    except Cancelled:
        raise
    except BaseException:
        keep_work = not args.cleanup_on_error
        if keep_work:
            report.kept_workdir = str(work)
        raise
    finally:
        if not keep_work:
            shutil.rmtree(work, ignore_errors=True)


def prune_old_workdirs(max_age_days=7):
    """Delete work folders kept after failures more than a week ago."""
    limit = time.time() - max_age_days * 86400
    for entry in WORK_ROOT.iterdir():
        try:
            if entry.is_dir() and not entry.is_symlink() and entry.stat().st_mtime < limit:
                shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            pass


def parse_args(argv):
    parser = argparse.ArgumentParser(description="PDF → texte (OCRmyPDF + PaddleOCR + LLM local).")
    parser.add_argument("input", help="PDF à convertir")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--model", help="modèle Ollama pour les corrections OCR (ex. gemma3:4b)")
    group.add_argument("--no-llm", action="store_true", help="aucune correction LLM")
    parser.add_argument("--output", help="fichier texte (défaut : même nom que le PDF, en .txt)")
    parser.add_argument("--overwrite", action="store_true", help="remplacer le fichier texte existant")
    parser.add_argument("--cleanup-on-error", action="store_true",
                        help="supprimer aussi le dossier de travail en cas d'erreur")
    return parser.parse_args(argv)


def main(argv=None):
    # The protocol keeps the real stdout; anything else printed on stdout
    # (Python libraries or C code) is redirected to stderr.
    protocol = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    report = Reporter(protocol)
    install_signal_handlers()
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        run(args, report)
        return 0
    except Cancelled:
        report.emit("cancelled")
        if threading.active_count() > 1:
            # A PaddleOCR call is still running in its worker thread: do not
            # wait for it (the work folder is already removed).
            sys.stderr.flush()
            os._exit(130)
        return 130
    except PipelineError as exc:
        report.emit("error", message=str(exc), workdir=report.kept_workdir)
        return 1
    except Exception as exc:  # unexpected: report it, details on stderr
        import traceback
        traceback.print_exc()
        report.emit("error", message=f"Erreur inattendue : {type(exc).__name__} : {exc}",
                    workdir=report.kept_workdir)
        return 1


if __name__ == "__main__":
    sys.exit(main())
