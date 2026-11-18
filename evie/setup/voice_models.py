"""Offline speech model (Vosk) download. Small models, ~40 MB, run fine on a laptop CPU."""
from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path
from typing import Callable

import requests

from ..config import DATA_DIR

MODELS_DIR = DATA_DIR / "models"

# label shown in the wizard -> (folder name, download URL). Add languages here.
VOSK_MODELS = {
    "English (US)": ("vosk-model-small-en-us-0.15", "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"),
    "English (India)": ("vosk-model-small-en-in-0.4", "https://alphacephei.com/vosk/models/vosk-model-small-en-in-0.4.zip"),
}


def safe_extract(zip_path: Path, dest: Path) -> None:
    """Extract, refusing any entry that would land outside `dest` (zip-slip)."""
    dest = dest.resolve()
    with zipfile.ZipFile(zip_path) as z:
        for member in z.infolist():
            target = (dest / member.filename).resolve()
            if dest != target and dest not in target.parents:
                raise RuntimeError(f"unsafe path in model archive: {member.filename}")
        z.extractall(dest)


def ensure_vosk_model(label: str, on_progress: Callable[[float], None]) -> Path:
    folder, url = VOSK_MODELS[label]
    target = MODELS_DIR / folder
    if target.exists():
        return target
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        zpath = Path(tmp) / "model.zip"
        with requests.get(url, stream=True, timeout=(10, 60)) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length", 0))
            done = 0
            with open(zpath, "wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 16):
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        on_progress(min(0.95, done / total * 0.95))
        safe_extract(zpath, MODELS_DIR)
    if not target.exists():
        raise RuntimeError("model archive didn't contain the expected folder")
    on_progress(1.0)
    return target
