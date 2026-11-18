"""Live model catalogs for the cloud providers. Used by the setup wizard AND at runtime,
so EVIE never depends on a hard-coded model name that a provider later retires."""
from __future__ import annotations

import re

import requests

TIMEOUT = 15


class ProviderError(Exception):
    pass


_GEMINI_SKIP = ("embedding", "tts", "image", "live", "audio", "aqa", "robotics", "computer-use")
_OPENAI_SKIP = ("audio", "realtime", "transcribe", "tts", "image", "embedding", "moderation",
                "whisper", "dall-e", "search", "codex", "davinci", "babbage", "instruct")


def parse_gemini(data: dict) -> list[str]:
    out = []
    for m in data.get("models", []):
        name = m.get("name", "").removeprefix("models/")
        if "generateContent" in m.get("supportedGenerationMethods", []) and name.startswith("gemini") \
                and not any(s in name for s in _GEMINI_SKIP):
            out.append(name)
    return sorted(out)


def parse_openai(data: dict) -> list[str]:
    out = []
    for m in data.get("data", []):
        mid = m.get("id", "")
        if mid.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4")) and not any(s in mid for s in _OPENAI_SKIP):
            out.append(mid)
    return sorted(out)


def parse_anthropic(data: dict) -> list[str]:
    return sorted(m["id"] for m in data.get("data", []) if m.get("id", "").startswith("claude"))


def _version(name: str) -> tuple:
    """'gemini-3.8-flash' -> (3, 8); dates like 20250219 / 2024-08-06 are ignored."""
    clean = re.sub(r"\d{4}-\d{2}-\d{2}|\d{6,8}", "", name)
    return tuple(n for n in (int(x) for x in re.findall(r"\d+", clean)) if n < 100)


def newest_first(models: list[str]) -> list[str]:
    return sorted(models, key=lambda m: (_version(m), m), reverse=True)


_PREFER = {"gemini": "flash", "openai": "mini", "anthropic": "haiku"}   # fast + cheap: right for voice
_AVOID = ("lite", "preview", "exp", "thinking", "-20")


def default_model(provider: str, models: list[str], exclude=()) -> str:
    """The NEWEST fast model in the live list (skipping any in `exclude`)."""
    pool = [m for m in models if m not in exclude]
    if not pool:
        raise ProviderError("no usable models left to try")
    if provider == "openai":
        pool = [m for m in pool if m.startswith("gpt-")] or pool
    want = _PREFER.get(provider, "")
    for avoid in (_AVOID, ()):                      # clean candidates first, then relax
        cands = [m for m in pool if want and want in m and not any(a in m for a in avoid)]
        if cands:
            return newest_first(cands)[0]
    return newest_first(pool)[0]


def _get(url: str, headers: dict | None = None) -> dict:
    try:
        r = requests.get(url, headers=headers, timeout=TIMEOUT)
    except requests.RequestException as e:
        raise ProviderError(f"can't reach the server ({e.__class__.__name__}) - check your internet") from e
    if r.status_code in (400, 401, 403):
        raise ProviderError("the key was rejected - double-check you copied all of it")
    if not r.ok:
        raise ProviderError(f"server returned {r.status_code}")
    return r.json()


def list_models(provider: str, key: str) -> list[str]:
    """Validates the key AND returns usable chat models, newest first. Raises ProviderError."""
    if provider == "gemini":
        models = parse_gemini(_get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                                   {"x-goog-api-key": key}))
    elif provider == "openai":
        models = parse_openai(_get("https://api.openai.com/v1/models", {"Authorization": f"Bearer {key}"}))
    elif provider == "anthropic":
        models = parse_anthropic(_get("https://api.anthropic.com/v1/models?limit=100",
                                      {"x-api-key": key, "anthropic-version": "2023-06-01"}))
    else:
        raise ValueError(provider)
    if not models:
        raise ProviderError("key accepted, but no chat models are available to it")
    return newest_first(models)
