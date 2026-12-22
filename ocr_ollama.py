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


def _billions(value):
    """"3.9B" -> 3.9, "891.14M" -> 0.89; None when unknown."""
    text = str(value or "").strip().upper()
    factor = {"B": 1.0, "M": 0.001, "K": 0.000001}.get(text[-1:]) if text else None
    try:
        return round(float(text[:-1]) * factor, 3) if factor else None
    except ValueError:
        return None


def list_model_details(timeout=5.0, host=None):
    """Locally installed models, sorted by name: dicts with ``name``,
    ``parameters`` (billions, or None), ``families`` (list) and ``size`` (bytes).

    Ollama "cloud" models (which send the text to a remote server) are left
    out: the documents processed here must stay on this computer.
    """
    data = _request("/api/tags", timeout=timeout, host=host)
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list):
        raise OllamaError("Réponse d'Ollama inattendue pour la liste des modèles.")
    found = {}
    for entry in models:
        if not isinstance(entry, dict) or entry.get("remote_host") or entry.get("remote_model"):
            continue
        name = entry.get("name") or entry.get("model")
        if not isinstance(name, str) or not name or name.endswith("-cloud"):
            continue
        details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
        families = details.get("families") or ([details["family"]] if details.get("family") else [])
        found[name] = {"name": name, "parameters": _billions(details.get("parameter_size")),
                       "families": [str(f) for f in families if f],
                       "size": entry.get("size") if isinstance(entry.get("size"), int) else None}
    return [found[name] for name in sorted(found, key=str.lower)]


def list_models(timeout=5.0, host=None):
    """Names of the locally installed models (``name:tag``), sorted alphabetically."""
    return [model["name"] for model in list_model_details(timeout=timeout, host=host)]


# What a model is made for, guessed from its name and family: the correction
# step needs a general-purpose text model.  (kind, short French description)
_SPECIALISED = (
    (("embed",), "embedding", "plongements, ne génère pas de texte"),
    (("coder", "starcoder", "codellama", "codegemma", "codestral", "granite-code"), "code",
     "spécialisé en programmation"),
    (("functiongemma", "function"), "tool", "spécialisé en appels de fonctions"),
    (("reader-lm",), "tool", "spécialisé en conversion HTML"),
    (("-ocr", "ocr-", "-vl", "vision", "llava"), "vision", "spécialisé images"),
    (("omni",), "vision", "multimodal (images, son)"),
    (("thinking", "deepseek-r1", "qwq"), "reasoning", "modèle de raisonnement, lent"),
)
SMALL_MODEL_BILLIONS = 1.0


def describe_model(model):
    """``(kind, description)`` of a model from list_model_details().

    kind: "general" (suited to the correction), else "embedding", "code",
    "tool", "vision", "reasoning" or "small" (under 1 billion parameters).
    """
    base = model["name"].lower().split(":", 1)[0]
    families = [f.lower() for f in model.get("families") or []]
    if any("bert" in f for f in families):
        return "embedding", "plongements, ne génère pas de texte"
    for keys, kind, text in _SPECIALISED:
        if any(key in base for key in keys):
            return kind, text
    if base.startswith("code") or base.endswith("code"):
        return "code", "spécialisé en programmation"
    parameters = model.get("parameters")
    if parameters is not None and parameters < SMALL_MODEL_BILLIONS:
        return "small", "très petit (moins d'un milliard de paramètres)"
    return "general", "généraliste"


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
