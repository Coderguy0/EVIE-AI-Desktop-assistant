from __future__ import annotations

from ..config import Config
from ..keystore import get_api_key
from .base import AIAuthError, AIBusyError, AIError, AIOfflineError, AIProvider, ModelUnavailableError

__all__ = ["AIError", "AIAuthError", "AIBusyError", "AIOfflineError", "ModelUnavailableError", "AIProvider", "create_provider", "build_system_prompt", "CLOUD_PROVIDERS"]

CLOUD_PROVIDERS = ("gemini", "openai", "anthropic")


def build_system_prompt(cfg: Config) -> str:
    return (
        f"You are {cfg.assistant_name}, a voice assistant on the user's desktop computer. "
        "Your replies are spoken aloud: answer in one or two short sentences, plain text, "
        f"no markdown, no lists. Address the user as '{cfg.address_as}'.\n"
        "The APP (not you) can: open websites and installed apps, play music on YouTube, control media "
        "playback and volume, and run hand-gesture mouse control. "
        "YOU can only answer questions and chat using your own knowledge.\n"
        "You have NO access to the user's calendar, email, files, accounts, reminders, contacts or the "
        "live internet, and you cannot perform actions on the computer. Never claim to have done "
        "something you cannot do, never pretend to see personal data, and never offer to. If asked, say "
        "plainly that you can't do that yet. Do not finish with offers or follow-up questions unless the "
        "user asks for suggestions."
    )


def create_provider(cfg: Config) -> AIProvider | None:
    """Returns None when AI is disabled; raises AIError when it is misconfigured."""
    name = (cfg.ai_provider or "none").lower()
    if name == "none":
        return None
    prompt = build_system_prompt(cfg)

    if name in CLOUD_PROVIDERS:
        key = get_api_key(name)
        if not key:
            raise AIError(f"No {name} API key found. Run `python -m evie --setup` "
                          f"(or set the {name.upper()}_API_KEY environment variable).")
        if name == "gemini":
            from .gemini import GeminiProvider as cls
        elif name == "openai":
            from .openai import OpenAIProvider as cls
        else:
            from .anthropic import AnthropicProvider as cls
        return cls(key, cfg.ai_model or None, prompt)

    if name == "ollama":
        from .ollama import OllamaProvider
        return OllamaProvider(cfg.ollama_host, cfg.ai_model or None, prompt)

    raise AIError(f"Unknown AI provider '{cfg.ai_provider}'.")
