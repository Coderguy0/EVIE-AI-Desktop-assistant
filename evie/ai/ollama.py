from __future__ import annotations

import requests

from .base import AIError, AIOfflineError, AIProvider


class OllamaProvider(AIProvider):
    """Fully local: talks to the Ollama server on this machine. Nothing leaves the PC."""

    name = "ollama"
    DEFAULT_MODEL = "llama3.2"

    def __init__(self, host: str, model: str | None, system_prompt: str):
        super().__init__(system_prompt)
        self.host = host.rstrip("/")
        self.model = model or self.DEFAULT_MODEL

    def _complete(self, messages: list[dict]) -> str:
        payload = {
            "model": self.model,
            "stream": False,
            "messages": [{"role": "system", "content": self.system_prompt}, *messages],
        }
        try:
            r = requests.post(f"{self.host}/api/chat", json=payload, timeout=120)
            r.raise_for_status()
        except requests.ConnectionError as e:
            raise AIOfflineError(f"Can't reach Ollama at {self.host}. Is it running?") from e
        except requests.HTTPError as e:
            raise AIError(f"Ollama error: {e} (is the model '{self.model}' pulled?)") from e
        return r.json().get("message", {}).get("content", "")
