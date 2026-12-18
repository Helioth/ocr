"""Minimal Ollama HTTP client (standard library only).

Used by the GUI (list of installed models) and by the pipeline (corrections).
"""

import http.client
import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlsplit

DEFAULT_HOST = "http://127.0.0.1:11434"


class OllamaError(Exception):
    """Ollama could not be reached or answered with an error.

    ``status`` is the HTTP status code, or ``None`` for a network problem.
    """

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def base_url(host=None):
    """Server URL from ``host``, else ``$OLLAMA_HOST``, else the default.

    Same rules as the ``ollama`` command: without a scheme the port defaults
    to 11434; with ``http://`` or ``https://`` it defaults to 80 or 443.
    ``0.0.0.0`` / ``::`` (listen on all interfaces) are reached through the
    loopback address.
    """
    value = (host or os.environ.get("OLLAMA_HOST") or "").strip() or DEFAULT_HOST
    default_port = 11434
    if "://" in value:
        default_port = {"http": 80, "https": 443}.get(value.split("://", 1)[0].lower(), 11434)
    else:
        value = "http://" + value
    parts = urlsplit(value)
    name = parts.hostname or "127.0.0.1"
    if name in ("0.0.0.0", "::"):
        name = "127.0.0.1"
    if ":" in name:
        name = f"[{name}]"
    try:
        port = parts.port or default_port
    except ValueError:
        port = default_port
    return f"{parts.scheme}://{name}:{port}"


def _request(path, payload=None, timeout=10.0, host=None):
    """JSON request to Ollama; every failure becomes an ``OllamaError``."""
    try:
        server = base_url(host)
    except ValueError as exc:  # malformed OLLAMA_HOST
        raise OllamaError(f"Adresse d'Ollama invalide ({exc}).") from None
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        server + path, data=data, method="GET" if payload is None else "POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace").strip()
            detail = json.loads(detail).get("error", detail)
        except (ValueError, AttributeError, OSError, http.client.HTTPException):
            detail = ""
        raise OllamaError(f"Ollama a répondu {exc.code} : {detail or exc.reason}", exc.code) from None
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise OllamaError(f"Ollama injoignable à {server} ({reason})") from None
    except (http.client.HTTPException, ValueError) as exc:
        # Truncated or malformed HTTP answer, body that is not UTF-8...
        raise OllamaError(f"Réponse d'Ollama incomplète ou illisible ({type(exc).__name__}).") from None
    try:
        return json.loads(body)
    except ValueError:
        raise OllamaError("Réponse d'Ollama illisible (JSON invalide).") from None


def list_models(timeout=5.0, host=None):
    """Names of the locally installed models (``name:tag``), sorted alphabetically.

    Ollama "cloud" models (which send the text to a remote server) are left
    out: the documents processed here must stay on this computer.
    """
    data = _request("/api/tags", timeout=timeout, host=host)
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        raise OllamaError("Réponse d'Ollama inattendue pour la liste des modèles.")
    names = {m.get("name") or m.get("model") for m in models
             if isinstance(m, dict) and not m.get("remote_host") and not m.get("remote_model")
             and not str(m.get("name") or "").endswith("-cloud")}
    return sorted((n for n in names if isinstance(n, str) and n), key=str.lower)


def generate(model, prompt, *, schema=None, num_ctx=None, num_predict=2048,
             timeout=1800.0, host=None):
    """Deterministic, non-streamed generation; returns the response text.

    ``think`` is disabled: reasoning traces only cost time for this task.
    A model that refuses the ``think`` option is asked again without it.
    """
    options = {"temperature": 0, "num_predict": num_predict}
    if num_ctx:
        options["num_ctx"] = int(num_ctx)
    payload = {"model": model, "prompt": prompt, "stream": False,
               "think": False, "options": options}
    if schema is not None:
        payload["format"] = schema
    try:
        data = _request("/api/generate", payload, timeout=timeout, host=host)
    except OllamaError as exc:
        if exc.status != 400 or "think" not in str(exc).lower():
            raise
        payload.pop("think")
        data = _request("/api/generate", payload, timeout=timeout, host=host)
    if not isinstance(data, dict) or not isinstance(data.get("response"), str):
        raise OllamaError("Réponse d'Ollama sans texte généré.")
    return data["response"]
