from __future__ import annotations

from .base import CloudProvider, post_json


class AnthropicProvider(CloudProvider):
    """Claude models over plain REST."""

    name = "anthropic"
    URL = "https://api.anthropic.com/v1/messages"
    VERSION = "2023-06-01"

    def _complete(self, messages: list[dict]) -> str:
        body = {"model": self.model, "max_tokens": 512, "system": self.system_prompt, "messages": messages}
        r = post_json(self.URL, "Anthropic",
                      headers={"x-api-key": self.api_key, "anthropic-version": self.VERSION}, json=body)
        return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")
