from __future__ import annotations

import time
from abc import ABC, abstractmethod

from . import catalog


class AIError(Exception):
    """Anything that goes wrong talking to an AI backend."""


class AIAuthError(AIError):
    """The API key was rejected."""


class AIBusyError(AIError):
    """Transient: rate limit, overload, timeout. Worth retrying."""


class AIOfflineError(AIError):
    """No route to the provider (no internet)."""


class ModelUnavailableError(AIError):
    """The chosen model was retired / isn't available to this key."""


_MODEL_GONE = ("no longer available", "not found", "does not exist", "not supported",
               "deprecated", "decommission", "retired")


def http_error_text(response) -> str:
    """Best-effort readable message from an API error response."""
    try:
        data = response.json()
        err = data.get("error", data)
        if isinstance(err, dict):
            return str(err.get("message", err))[:200]
        return str(err)[:200]
    except Exception:
        return (response.text or "")[:200]


def check_response(r, who: str) -> None:
    """Turns an HTTP error into the right typed exception."""
    if r.ok:
        return
    text = http_error_text(r)
    low = text.lower()
    if r.status_code in (400, 403, 404) and "model" in low and any(k in low for k in _MODEL_GONE):
        raise ModelUnavailableError(text)
    if r.status_code in (401, 403) or (r.status_code == 400 and "api key" in low):
        raise AIAuthError(f"{who} rejected the API key.")
    if r.status_code in (408, 429, 500, 502, 503, 504, 529):
        raise AIBusyError(f"{who} is busy ({r.status_code}): {text}")
    raise AIError(f"{who} error {r.status_code}: {text}")


def post_json(url: str, who: str, **kwargs):
    import requests
    try:
        r = requests.post(url, timeout=60, **kwargs)
    except requests.Timeout as e:
        raise AIBusyError(f"{who} timed out") from e
    except requests.ConnectionError as e:
        raise AIOfflineError(f"Can't reach {who}") from e
    except requests.RequestException as e:
        raise AIError(f"{who}: {e}") from e
    check_response(r, who)
    return r


class AIProvider(ABC):
    """Common interface. A new provider only implements _complete()."""

    name = "base"
    max_busy_retries = 2

    def __init__(self, system_prompt: str, max_history: int = 20):
        self.system_prompt = system_prompt
        self.max_history = max_history          # keep this even (user/assistant pairs)
        self.history: list[dict] = []           # {"role": "user"|"assistant", "content": str}
        self.on_model_change = None             # callback(new_model) so the app can remember it

    @abstractmethod
    def _complete(self, messages: list[dict]) -> str:
        ...

    def _prepare(self) -> None:
        """Hook: runs before every request (e.g. to resolve a model)."""

    def _recover_model(self) -> None:
        raise AIError("The selected model isn't available.")

    def ask(self, text: str) -> str:
        self.history.append({"role": "user", "content": text})
        try:
            self._prepare()
            reply = (self._complete_with_retries() or "").strip()
            if not reply:
                raise AIError("empty response")
        except AIError:
            self.history.pop()
            raise
        except Exception as e:  # SDK/network errors -> one error type for the app
            self.history.pop()
            raise AIError(str(e)) from e
        self.history.append({"role": "assistant", "content": reply})
        self.history = self.history[-self.max_history:]
        return reply

    def _complete_with_retries(self) -> str:
        busy = recoveries = 0
        while True:
            try:
                return self._complete(self.history)
            except ModelUnavailableError:
                recoveries += 1
                if recoveries > 3:
                    raise
                self._recover_model()                      # switch to a working model, try again
            except AIBusyError:
                busy += 1
                if busy > self.max_busy_retries:
                    raise
                time.sleep(1.5 * busy)                     # 1.5s, then 3s

    def reset(self) -> None:
        self.history.clear()


class CloudProvider(AIProvider):
    """Shared by Gemini / OpenAI / Anthropic: no stale defaults. The model is resolved from the
    provider's LIVE list when none is set, and replaced automatically if it gets retired."""

    def __init__(self, api_key: str, model: str | None, system_prompt: str):
        super().__init__(system_prompt)
        self.api_key = api_key
        self.model = model or ""
        self._bad: set[str] = set()

    def _pick(self) -> str:
        try:
            models = catalog.list_models(self.name, self.api_key)
            return catalog.default_model(self.name, models, exclude=self._bad)
        except catalog.ProviderError as e:
            raise AIError(f"couldn't find a working {self.name} model: {e}") from e

    def _prepare(self) -> None:
        if not self.model:
            self._switch(self._pick(), announce=False)

    def _recover_model(self) -> None:
        self._bad.add(self.model)
        self._switch(self._pick())

    def _switch(self, new: str, announce: bool = True) -> None:
        if announce:
            print(f"[ai] model '{self.model}' isn't available any more - switching to '{new}'")
        self.model = new
        if self.on_model_change:
            self.on_model_change(new)
