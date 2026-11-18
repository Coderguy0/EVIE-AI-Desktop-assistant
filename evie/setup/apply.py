"""Turns the wizard's answers into a working configuration. No UI code here (so it's testable)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ..ai import CLOUD_PROVIDERS
from ..config import Config
from ..keystore import set_api_key
from . import providers
from .voice_models import ensure_vosk_model

Progress = Callable[[str, float], None]


class SetupError(Exception):
    """A problem with a human-readable message, safe to show in a dialog."""


@dataclass
class SetupChoices:
    wake_phrase: str
    address_as: str = "sir"
    stt_engine: str = "google"          # "google" | "vosk"
    vosk_lang: str = "English (US)"
    provider: str = "none"              # gemini | openai | anthropic | ollama | none
    model: str = ""
    api_key: str = ""


def apply_settings(cfg: Config, ch: SetupChoices, progress: Progress | None = None) -> Config:
    progress = progress or (lambda msg, frac: None)
    tasks: list[tuple[str, Callable[[Callable[[float], None]], None]]] = []

    if ch.provider in CLOUD_PROVIDERS:
        tasks.append(("Saving your API key to the system keychain", lambda p: _save_key(ch)))
    if ch.stt_engine == "vosk":
        tasks.append(("Downloading the offline voice model", lambda p: _vosk(cfg, ch, p)))
    if ch.provider == "ollama":
        tasks.append((f"Preparing local model {ch.model}", lambda p: _ollama(cfg, ch, p)))

    n = max(1, len(tasks))
    for i, (label, fn) in enumerate(tasks):
        progress(label, i / n)
        try:
            fn(lambda frac, i=i, label=label: progress(label, (i + min(1.0, max(0.0, frac))) / n))
        except SetupError:
            raise
        except Exception as e:
            raise SetupError(f"{label} failed: {e}") from e

    cfg.wake_phrases = [ch.wake_phrase.strip().lower()]
    cfg.address_as = ch.address_as.strip() or "sir"
    cfg.stt_engine = ch.stt_engine
    cfg.ai_provider = ch.provider
    cfg.ai_model = ch.model if ch.provider != "none" else ""
    cfg.setup_complete = True
    cfg.save()
    progress("All set", 1.0)
    return cfg


def _save_key(ch: SetupChoices) -> None:
    try:
        set_api_key(ch.provider, ch.api_key)
    except Exception as e:
        raise SetupError(
            "Couldn't store the key in your system keychain "
            f"({e.__class__.__name__}). As an alternative, set the {ch.provider.upper()}_API_KEY "
            "environment variable and run setup again."
        ) from e


def _vosk(cfg: Config, ch: SetupChoices, progress: Callable[[float], None]) -> None:
    cfg.vosk_model_path = str(ensure_vosk_model(ch.vosk_lang, progress))


def _ollama(cfg: Config, ch: SetupChoices, progress: Callable[[float], None]) -> None:
    host = cfg.ollama_host
    try:
        if providers.ollama_has(host, ch.model):
            return
    except providers.ProviderError as e:
        raise SetupError(f"{e}. Install/start Ollama, then run setup again.") from e
    try:
        providers.ollama_pull(host, ch.model, lambda status, frac: progress(frac or 0.0))
    except providers.ProviderError as e:
        raise SetupError(str(e)) from e
