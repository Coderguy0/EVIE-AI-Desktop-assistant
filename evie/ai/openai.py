from __future__ import annotations

from .base import CloudProvider, post_json


class OpenAIProvider(CloudProvider):
    """ChatGPT / GPT models over plain REST."""

    name = "openai"
    URL = "https://api.openai.com/v1/chat/completions"

    def _complete(self, messages: list[dict]) -> str:
        body = {"model": self.model,
                "messages": [{"role": "system", "content": self.system_prompt}, *messages]}
        r = post_json(self.URL, "OpenAI", headers={"Authorization": f"Bearer {self.api_key}"}, json=body)
        return r.json()["choices"][0]["message"].get("content") or ""
