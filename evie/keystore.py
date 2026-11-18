"""API key storage.

Keys live in the OS keychain (via `keyring`) or an environment variable.
They are never written to config.json or logs, and EVIE only ever sends them
to the provider the user picked.
"""
from __future__ import annotations

import os

SERVICE = "evie"


def get_api_key(provider: str) -> str | None:
    for name in (f"EVIE_{provider.upper()}_API_KEY", f"{provider.upper()}_API_KEY"):
        value = os.environ.get(name)
        if value:
            return value
    try:
        import keyring
        return keyring.get_password(SERVICE, provider)
    except Exception:
        return None


def set_api_key(provider: str, key: str) -> None:
    import keyring
    keyring.set_password(SERVICE, provider, key)


def delete_api_key(provider: str) -> None:
    import keyring
    keyring.delete_password(SERVICE, provider)
