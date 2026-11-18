"""Finds and launches installed apps by (fuzzy) spoken name.

Windows: asks the Start menu (`Get-StartApps`), which covers classic programs AND Store apps,
exactly what Windows search sees. The list is cached so startup stays fast.
"""
from __future__ import annotations

import difflib
import json
import re
import subprocess
import sys
import threading
from pathlib import Path

from .config import DATA_DIR

# what people SAY -> what the Start menu calls it
ALIASES = {
    "vs code": "visual studio code", "vscode": "visual studio code", "visual studio": "visual studio code",
    "chrome": "google chrome", "edge": "microsoft edge", "word": "word", "excel": "excel",
    "powerpoint": "powerpoint", "power point": "powerpoint", "command prompt": "terminal",
    "cmd": "terminal", "explorer": "file explorer", "files": "file explorer", "my computer": "file explorer",
    "this pc": "file explorer", "settings": "settings",
}
_JUNK = ("uninstall", "readme", "release notes", "documentation", "license", "manual", "website")


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s.lower()).split())


def score(query: str, name: str) -> float:
    q, n = _norm(query), _norm(name)
    if not q or not n:
        return 0.0
    if q == n:
        return 1.0
    qt, nt = q.split(), n.split()
    if len(q) <= 2:                                   # "x", "go": too ambiguous for fuzzy matching
        return 0.0
    if set(qt) <= set(nt):                            # "code" -> "Visual Studio Code"
        return 0.9 - min(0.15, 0.02 * (len(nt) - len(qt)))
    return difflib.SequenceMatcher(None, q, n).ratio()


def best_match(query: str, entries, cutoff: float = 0.8):
    """entries: [(display name, launch id)]. Returns the best entry, or None if nothing is close."""
    best, best_score = None, 0.0
    for entry in entries:
        sc = score(query, entry[0])
        if sc > best_score:
            best, best_score = entry, sc
    return best if best_score >= cutoff else None


def scan_windows() -> list[tuple[str, str]]:
    cmd = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
           "Get-StartApps | ConvertTo-Json -Compress")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", cmd],
                         capture_output=True, text=True, encoding="utf-8", timeout=40,
                         creationflags=0x08000000).stdout.strip()                 # CREATE_NO_WINDOW
    data = json.loads(out) if out else []
    if isinstance(data, dict):
        data = [data]
    return [(d["Name"], d["AppID"]) for d in data if d.get("Name") and d.get("AppID")]


class AppIndex:
    def __init__(self, scan=None, cache_path: Path | None = None):
        self._scan = scan or (scan_windows if sys.platform == "win32" else (lambda: []))
        self.cache_path = cache_path or (DATA_DIR / "apps.json")
        self.entries: list[tuple[str, str]] = []
        self._ready = threading.Event()
        self._started = False

    def start(self) -> None:
        self._started = True
        threading.Thread(target=self._build, name="evie-apps", daemon=True).start()

    def _build(self) -> None:
        try:
            if self.cache_path.exists():                  # instant start from last time's list
                self.entries = [tuple(e) for e in json.loads(self.cache_path.read_text(encoding="utf-8"))]
                self._ready.set()
        except Exception:
            pass
        try:
            fresh = [e for e in self._scan() if not any(j in e[0].lower() for j in _JUNK)]
            if fresh:
                self.entries = fresh
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                self.cache_path.write_text(json.dumps(fresh), encoding="utf-8")
        except Exception as e:
            print(f"[apps] couldn't list installed apps: {e}")
        finally:
            self._ready.set()

    def find(self, query: str, wait: float = 4.0):
        if self._started:                       # never block on an index nobody started
            self._ready.wait(wait)
        return best_match(ALIASES.get(_norm(query), query), self.entries)

    def launch(self, entry) -> None:
        if sys.platform != "win32":
            raise NotImplementedError("launching apps by name is Windows-only for now")
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{entry[1]}"])
