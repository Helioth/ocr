"""Test doubles: a fake Ollama server, fake command-line tools, fake PaddleOCR."""

import json
import os
import stat
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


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
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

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

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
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
    """Fake ocrmypdf/unpaper/pdfinfo/pdftoppm and a fake ``paddleocr`` module.

    Behaviour is driven by environment variables:
    FAKE_PAGES (page count, default 2), FAKE_OCRMYPDF_SLEEP (seconds),
    FAKE_MISSPELLED (JSON list of words unknown to the fake enchant-2),
    FAKE_ENCHANT_MISSING (comma-separated dictionaries reported missing),
    FAKE_OCRMYPDF_FAIL (exit with an error), FAKE_PAGE_TEXTS (JSON list: the
    lines recognised on each page; a missing page has no text),
    FAKE_TMPDIR_RECORD (file where ocrmypdf writes the TMPDIR it received),
    FAKE_PADDLE_SLEEP (seconds per page in PaddleOCR).
    Like the real Paddle, the fake PaddleOCR replaces the SIGTERM handler
    when it is imported and fails if it is called from a thread other than
    the one that created it.
    Returns ``(bin_dir, python_path_dir)``.
    """
    folder = Path(folder)
    bin_dir = folder / "bin"
    module_dir = folder / "modules"
    bin_dir.mkdir(parents=True)
    (module_dir / "paddleocr").mkdir(parents=True)
    header = f"#!{python}\nimport os, sys, time, shutil\n"
    _write_executable(bin_dir / "pdfinfo", header + """
path = sys.argv[-1]
if open(path, 'rb').read(4) != b'%PDF':
    sys.stderr.write('Syntax Error: Couldn\\'t find trailer dictionary\\n')
    sys.exit(1)
print('Producer: fake')
print('Pages:          ' + os.environ.get('FAKE_PAGES', '2'))
""")
    _write_executable(bin_dir / "ocrmypdf", header + """
time.sleep(float(os.environ.get('FAKE_OCRMYPDF_SLEEP', '0')))
if os.environ.get('FAKE_OCRMYPDF_FAIL'):
    print('PriorOcrFoundError: fake failure')
    sys.exit(6)
temporary = os.environ.get('TMPDIR', '/tmp')
if os.environ.get('FAKE_TMPDIR_RECORD'):
    open(os.environ['FAKE_TMPDIR_RECORD'], 'w').write(temporary)
open(os.path.join(temporary, 'ocrmypdf.io.fake'), 'w').write('page images')
shutil.copyfile(sys.argv[-2], sys.argv[-1])
""")
    _write_executable(bin_dir / "unpaper", header)
    _write_executable(bin_dir / "enchant-2", header + """
import json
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
    _write_executable(bin_dir / "pdftoppm", header + """
args = sys.argv[1:]
page = args[args.index('-f') + 1]
open(args[-1] + '.png', 'w').write('page ' + page)
""")
    (module_dir / "paddleocr" / "__init__.py").write_text("""
import json, os, re, signal, threading, time

signal.signal(signal.SIGTERM, signal.SIG_DFL)  # like Paddle's C++ handler: dies at once

class PaddleOCR:
    def __init__(self, **kwargs):
        self.texts = json.loads(os.environ.get('FAKE_PAGE_TEXTS', '[]'))
        self.thread = threading.get_ident()

    def predict(self, path):
        if threading.get_ident() != self.thread:
            raise RuntimeError('std::exception')  # oneDNN predictor used from another thread
        time.sleep(float(os.environ.get('FAKE_PADDLE_SLEEP', '0')))
        page = int(re.search(r'page-(\\d+)', path).group(1))
        lines = self.texts[page - 1] if page <= len(self.texts) else []
        boxes = [[10, 100 + 80 * i, 500, 130 + 80 * i] for i in range(len(lines))]
        return [{'rec_texts': lines, 'rec_boxes': boxes, 'rec_scores': [0.99] * len(lines)}]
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
