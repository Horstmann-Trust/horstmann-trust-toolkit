"""Minimal Ollama client — stdlib only, no dependencies."""
from __future__ import annotations

import json
import urllib.request
import urllib.error

DEFAULT_HOST = "http://localhost:11434"
DEFAULT_MODEL = "llama3.2"


def list_models(host: str = DEFAULT_HOST, timeout: float = 4.0) -> list:
    """Installed model names; [] if server unreachable."""
    try:
        with urllib.request.urlopen(f"{host}/api/tags",
                                    timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        return [m.get("name", "") for m in data.get("models", [])]
    except Exception:
        return []


def is_running(host: str = DEFAULT_HOST) -> bool:
    try:
        with urllib.request.urlopen(host, timeout=3.0):
            return True
    except Exception:
        return False


def generate(host: str, model: str, prompt: str,
             on_token=None, timeout: float = 600.0) -> str:
    """Stream a completion from /api/generate.

    on_token(chunk) is called per streamed fragment (for live display).
    Returns the full text.
    """
    body = json.dumps({
        "model": model,
        "prompt": prompt,
        "stream": True,
        "options": {"temperature": 0.3, "num_ctx": 32768},
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{host}/api/generate", data=body,
        headers={"Content-Type": "application/json"})
    out = []
    try:
        r = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as ex:
        detail = ex.read().decode("utf-8", "replace")
        hint = ""
        if ex.code == 404 and "not found" in detail.lower():
            hint = (f" — the model isn't installed. Download it first "
                    f"with:  ollama pull {model}")
        raise RuntimeError(f"Ollama error {ex.code}: {detail.strip()}"
                           f"{hint}") from ex
    except urllib.error.URLError as ex:
        raise RuntimeError(
            f"Cannot reach Ollama at {host} ({ex.reason}) — is it "
            f"running?") from ex
    with r:
        for line in r:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            chunk = obj.get("response", "")
            if chunk:
                out.append(chunk)
                if on_token:
                    on_token(chunk)
            if obj.get("done"):
                break
    return "".join(out)
