from __future__ import annotations

from .base import AIError, CloudProvider, post_json


class GeminiProvider(CloudProvider):
    """Google Gemini over plain REST (no SDK needed)."""

    name = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def _complete(self, messages: list[dict]) -> str:
        body = {
            "systemInstruction": {"parts": [{"text": self.system_prompt}]},
            "contents": [
                {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in messages
            ],
        }
        r = post_json(self.URL.format(model=self.model.removeprefix("models/")), "Gemini",
                      headers={"x-goog-api-key": self.api_key}, json=body)
        candidates = r.json().get("candidates") or []
        if not candidates:
            raise AIError("Gemini returned no answer (it may have been blocked).")
        parts = candidates[0].get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in parts)
