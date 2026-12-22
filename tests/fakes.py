"""Test doubles: a fake Ollama server, fake command-line tools, fake PaddleOCR."""

import json
import os
import stat
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class _QuietServer(ThreadingHTTPServer):
    """No traceback on the test output when a client closes its connection early."""

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)


class FakeOllama:
    """Minimal Ollama API on 127.0.0.1 (random port).

    ``models``: names returned by /api/tags.
    ``responses``: list of answers for /api/generate, used in order (the last
    one is repeated).  An answer is a string (the generated text), a tuple
    ``(status, error_message)``, or ``TRUNCATED`` (the connection is closed
    in the middle of the body).  ``delay``: seconds to wait before answering
    /api/generate.  ``tags``: raw entries for /api/tags (instead of
    ``models``).  ``requests`` records the JSON payloads.
    """

    TRUNCATED = "truncated"

    def __init__(self, models=("gemma3:4b", "qwen3:0.6b"), responses=('{"corrections": []}',),
                 delay=0.0, tags=None):
        self.models = list(models)
        self.tags = tags
        self.responses = list(responses)
        self.delay = delay
        self.requests = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def _send(self, status, payload):
                body = json.dumps(payload).encode("utf-8")
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the client gave up (cancelled pipeline): nothing to report

            def do_GET(self):
                if self.path == "/api/tags":
                    tags = fake.tags if fake.tags is not None else [{"name": m, "model": m} for m in fake.models]
                    self._send(200, {"models": tags})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                fake.requests.append(payload)
                if self.path != "/api/generate":
                    self._send(404, {"error": "not found"})
                    return
                answer = fake.responses[min(len(fake.requests) - 1, len(fake.responses) - 1)]
                time.sleep(fake.delay)
                if answer == FakeOllama.TRUNCATED:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", "1000")
                    self.end_headers()
                    self.wfile.write(b'{"response": "{\\"corr')
                    self.wfile.flush()
                    self.close_connection = True
                    return
                if isinstance(answer, tuple):
                    self._send(answer[0], {"error": answer[1]})
                else:
                    self._send(200, {"model": payload.get("model"), "response": answer, "done": True})

        self.server = _QuietServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True  # do not wait for a delayed answer on shutdown
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()


def _write_executable(path, content):
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def make_fake_tools(folder, python):
    """Fake poppler tools, enchant-2 and a fake ``paddleocr`` module.

    Behaviour is driven by environment variables:
    FAKE_PAGES (page count, default 2), FAKE_PDFTOPPM_SLEEP (seconds),
    FAKE_PDFTOPPM_FAIL (pdftoppm exits with an error: "1" for every page,
    "2" (or more) for that page only),
    FAKE_PASSWORD (the PDF needs this opening password),
    FAKE_OWNER_ONLY=1 (the PDF has an owner password only: it opens without
    password, and like poppler, refuses any user password given),
    FAKE_TEXT_LAYER (JSON list: the text of each page in the PDF text layer;
    FAKE_TEXT_LAYER_OCR=1 makes it an earlier OCR layer, « GlyphLessFont »),
    FAKE_SCANNED_PAGES (JSON list of the pages that are a full-page image,
    for pdfimages; default: every page without FAKE_TEXT_LAYER, none with it),
    FAKE_MISSPELLED (JSON list of words unknown to the fake enchant-2),
    FAKE_ENCHANT_MISSING (comma-separated dictionaries reported missing),
    FAKE_PAGE_TEXTS (JSON list: the lines recognised on each page; a missing
    page has no text), FAKE_PADDLE_SLEEP (seconds per page in PaddleOCR),
    FAKE_PADDLE_ARGS (file where the PaddleOCR settings are written),
    FAKE_ORIENTATION (« wrong » or « right »: the page orientation classifier
    turns the pages by 180°, wrongly or rightly).
    The fake PaddleOCR lays the lines out on an A4 page at 300 DPI: one line
    every 90 px from the top, 20 px per character, except page numbers and
    classification references (« C2-Standard-C2-02 »), put in the footer.
    Like the real Paddle, it replaces the SIGTERM handler when it is imported
    and fails if it is called from a thread other than the one that created it.
    Returns ``(bin_dir, python_path_dir)``.
    """
    folder = Path(folder)
    bin_dir = folder / "bin"
    module_dir = folder / "modules"
    bin_dir.mkdir(parents=True)
    (module_dir / "paddleocr").mkdir(parents=True)
    header = f"#!{python}\nimport json, os, sys, time, shutil\n"
    password_check = """
args = sys.argv[1:]
password = args[args.index('-upw') + 1] if '-upw' in args else None
if os.environ.get('FAKE_PASSWORD') and password != os.environ['FAKE_PASSWORD'] \\
        or os.environ.get('FAKE_OWNER_ONLY') and password is not None:
    sys.stderr.write('Command Line Error: Incorrect password\\n')
    sys.exit(1)
"""
    _write_executable(bin_dir / "pdfinfo", header + password_check + """
path = args[-1]
if open(path, 'rb').read(4) != b'%PDF':
    sys.stderr.write('Syntax Error: Couldn\\'t find trailer dictionary\\n')
    sys.exit(1)
print('Producer: fake')
print('Pages:          ' + os.environ.get('FAKE_PAGES', '2'))
if '-f' in args:
    for page in range(int(args[args.index('-f') + 1]), int(args[args.index('-l') + 1]) + 1):
        print(f'Page {page:4d} size:  595.276 x 841.89 pts (A4)')
        print(f'Page {page:4d} rot:   0')
""")
    _write_executable(bin_dir / "pdfimages", header + password_check + """
default = '[]' if os.environ.get('FAKE_TEXT_LAYER') else json.dumps(list(range(1, int(os.environ.get('FAKE_PAGES', '2')) + 1)))
print('page   num  type   width height color comp bpc  enc interp  object ID x-ppi y-ppi size ratio')
print('--------------------------------------------------------------------------------------------')
for k, page in enumerate(json.loads(os.environ.get('FAKE_SCANNED_PAGES', default))):
    print(f'{page:4d} {k:5d} image    2480  3508  gray    1   8  jpeg   no      {8 + k:4d}  0   300   300  357K 9.4%')
""")
    _write_executable(bin_dir / "pdffonts", header + password_check + """
print('name                                 type              encoding         emb sub uni object ID')
print('------------------------------------ ----------------- ---------------- --- --- --- ---------')
if os.environ.get('FAKE_TEXT_LAYER'):
    name = 'GlyphLessFont' if os.environ.get('FAKE_TEXT_LAYER_OCR') else 'ABCDEF+LiberationSans'
    print(name.ljust(37) + 'TrueType          WinAnsi          yes yes no      12  0')
""")
    _write_executable(bin_dir / "pdftotext", header + password_check + """
from xml.sax.saxutils import escape
pages = json.loads(os.environ.get('FAKE_TEXT_LAYER', '[]'))
pages += [''] * (int(os.environ.get('FAKE_PAGES', '2')) - len(pages))
if '-bbox-layout' not in args:
    sys.stdout.write('\\f'.join(pages) + '\\f')
    sys.exit(0)
out = ['<html xmlns="http://www.w3.org/1999/xhtml"><body><doc>']
for page in pages:
    out.append('<page width="595" height="842"><flow><block>')
    for k, line in enumerate(l for l in page.split('\\n') if l.strip()):
        y = 80 + 14 * k
        out.append(f'<line xMin="70" yMin="{y}" xMax="{70 + 5 * len(line)}" yMax="{y + 10}">')
        x = 70
        for word in line.split():
            out.append(f'<word xMin="{x}" yMin="{y}" xMax="{x + 5 * len(word)}" yMax="{y + 10}">{escape(word)}</word>')
            x += 5 * len(word) + 5
        out.append('</line>')
    out.append('</block></flow></page>')
out.append('</doc></body></html>')
print('\\n'.join(out))
""")
    _write_executable(bin_dir / "enchant-2", header + """
dictionary = sys.argv[sys.argv.index('-d') + 1]
if dictionary in os.environ.get('FAKE_ENCHANT_MISSING', '').split(','):
    sys.stderr.write("Couldn't create a dictionary for " + dictionary + "\\n")
    sys.exit(1)
unknown = set(json.loads(os.environ.get('FAKE_MISSPELLED', '["intclligence", "l\\'lA"]')))
if dictionary.startswith('en'):
    unknown -= {'workflow'}
for word in sys.stdin.read().split():
    if word in unknown or (dictionary.startswith('fr') and word == 'workflow'):
        print(word)
""")
    _write_executable(bin_dir / "pdftoppm", header + password_check + """
time.sleep(float(os.environ.get('FAKE_PDFTOPPM_SLEEP', '0')))
page = args[args.index('-f') + 1]
if os.environ.get('FAKE_PDFTOPPM_FAIL') in ('1', page):
    sys.stderr.write('Syntax Error: fake failure\\n')
    sys.exit(99)
open(args[-1] + ('.png' if '-png' in args else '.ppm'), 'w').write('page ' + page)
""")
    (module_dir / "paddleocr" / "__init__.py").write_text("""
import json, os, re, signal, threading, time

signal.signal(signal.SIGTERM, signal.SIG_DFL)  # like Paddle's C++ handler: dies at once
FURNITURE = re.compile(r'^(\\d{1,3}|C\\d.*C\\d.*)$')


class Shape:
    shape = (3508, 2480, 3)


class PaddleOCR:
    def __init__(self, **kwargs):
        self.texts = json.loads(os.environ.get('FAKE_PAGE_TEXTS', '[]'))
        self.thread = threading.get_ident()
        if os.environ.get('FAKE_PADDLE_ARGS'):
            with open(os.environ['FAKE_PADDLE_ARGS'], 'w') as handle:
                json.dump(kwargs, handle)

    def predict(self, path, use_doc_orientation_classify=None):
        if threading.get_ident() != self.thread:
            raise RuntimeError('std::exception')  # oneDNN predictor used from another thread
        time.sleep(float(os.environ.get('FAKE_PADDLE_SLEEP', '0')))
        page = int(re.search(r'page-(\\d+)', path).group(1))
        lines = self.texts[page - 1] if page <= len(self.texts) else []
        # FAKE_ORIENTATION: the classifier turns the page by 180°, wrongly
        # (« wrong »: the page is upright) or rightly (« right »)
        turned = os.environ.get('FAKE_ORIENTATION') and use_doc_orientation_classify is not False
        upside_down = os.environ.get('FAKE_ORIENTATION') == ('wrong' if turned else 'right')
        if upside_down:
            lines = ['e s ur' for line in lines]
        boxes, body, footer = [], 0, 0
        for line in lines:
            if FURNITURE.match(line):
                y, footer = 3300 + 60 * footer, footer + 1
            else:
                y, body = 400 + 90 * body, body + 1
            boxes.append([300, y, 300 + 20 * len(line), y + 45])
        polys = [[[b[0], b[1]], [b[2], b[1]], [b[2], b[3]], [b[0], b[3]]] for b in boxes]
        return [{'rec_texts': lines, 'rec_boxes': boxes, 'rec_scores': [0.55 if upside_down else 0.99] * len(lines),
                 'rec_polys': polys, 'doc_preprocessor_res': {'angle': 180 if turned else 0, 'output_img': Shape()}}]
""", encoding="utf-8")
    return bin_dir, module_dir


def fake_env(bin_dir, module_dir, cache_dir, ollama_url=None, **extra):
    env = dict(os.environ)
    env["PATH"] = f"{bin_dir}{os.pathsep}{env.get('PATH', '')}"
    env["PYTHONPATH"] = str(module_dir)
    env["XDG_CACHE_HOME"] = str(cache_dir)
    env["OLLAMA_HOST"] = ollama_url or "http://127.0.0.1:9"
    env.update({key: str(value) for key, value in extra.items()})
    return env
