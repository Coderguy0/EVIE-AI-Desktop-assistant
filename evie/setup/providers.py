"""Talks to AI providers during setup: verifies the key and lists the models the key can use,
so we never hard-code model names that go out of date. Also Ollama helpers."""
from __future__ import annotations

import json
from typing import Callable

import requests

from ..ai.catalog import (  # noqa: F401  (re-exported for the wizard)
    ProviderError, default_model, list_models, newest_first, parse_anthropic, parse_gemini, parse_openai,
)

TIMEOUT = 15


# ---- Ollama ---------------------------------------------------------------------
def ollama_models(host: str) -> list[str]:
    """Installed model tags. Raises ProviderError if Ollama isn't reachable."""
    try:
        r = requests.get(f"{host.rstrip('/')}/api/tags", timeout=3)
        r.raise_for_status()
    except requests.RequestException as e:
        raise ProviderError("Ollama isn't running (or isn't installed)") from e
    return [m["name"] for m in r.json().get("models", [])]


def ollama_running(host: str) -> bool:
    try:
        ollama_models(host)
        return True
    except ProviderError:
        return False


def ollama_has(host: str, tag: str) -> bool:
    return any(m == tag or m == f"{tag}:latest" for m in ollama_models(host))


def ollama_pull(host: str, tag: str, on_progress: Callable[[str, float | None], None]) -> None:
    """Downloads a model, reporting (status, fraction 0..1 or None)."""
    try:
        with requests.post(f"{host.rstrip('/')}/api/pull", json={"model": tag, "name": tag, "stream": True},
                           stream=True, timeout=(5, None)) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                d = json.loads(line)
                if "error" in d:
                    raise ProviderError(f"Ollama couldn't download '{tag}': {d['error']}")
                total, done = d.get("total"), d.get("completed")
                on_progress(d.get("status", ""), (done / total) if total and done is not None else None)
    except requests.RequestException as e:
        raise ProviderError(f"lost connection to Ollama while downloading '{tag}'") from e
