"""Detect the PC and suggest a local (Ollama) model that will actually run well."""
from __future__ import annotations

import platform
import subprocess
import sys
from dataclasses import dataclass


@dataclass
class Hardware:
    ram_gb: float | None = None
    gpu_name: str | None = None
    vram_gb: float | None = None
    unified_memory: bool = False        # Apple Silicon: GPU shares system RAM

    def summary(self) -> str:
        parts = [f"{self.ram_gb:.0f} GB RAM" if self.ram_gb else "RAM unknown"]
        if self.gpu_name and self.vram_gb:
            parts.append(f"{self.gpu_name} ({self.vram_gb:.0f} GB)")
        elif self.unified_memory:
            parts.append("Apple Silicon")
        else:
            parts.append("no dedicated NVIDIA GPU found")
        return ", ".join(parts)


@dataclass
class ModelOption:
    tag: str
    size_gb: float
    note: str
    fits: bool
    recommended: bool = False

    def label(self) -> str:
        flag = "  [recommended]" if self.recommended else "" if self.fits else "  [probably too heavy]"
        return f"{self.tag}  ({self.size_gb:g} GB) - {self.note}{flag}"


# (ollama tag, download GB, memory budget needed in GB, note) - edit freely; tags change over time.
MODELS = [
    ("llama3.2:1b", 1.3, 2, "tiny and very fast"),
    ("llama3.2:3b", 2.0, 4, "small, quick, good all-rounder"),
    ("llama3.1:8b", 4.9, 7, "noticeably smarter; wants a GPU"),
    ("qwen2.5:14b", 9.0, 12, "strong; needs a powerful GPU"),
]
CPU_ONLY_MAX_GB = 2.5   # on CPU only, bigger models answer too slowly for a voice assistant


def detect() -> Hardware:
    hw = Hardware()
    try:
        import psutil
        hw.ram_gb = psutil.virtual_memory().total / 2**30
    except Exception:
        pass
    if sys.platform == "darwin" and platform.machine() == "arm64":
        hw.unified_memory = True
        return hw
    try:
        flags = 0x08000000 if sys.platform == "win32" else 0      # CREATE_NO_WINDOW
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, creationflags=flags,
        ).stdout.strip().splitlines()
        if out:
            name, mib = [x.strip() for x in out[0].rsplit(",", 1)]
            hw.gpu_name, hw.vram_gb = name, float(mib) / 1024
    except Exception:
        pass
    return hw


def recommend(hw: Hardware) -> list[ModelOption]:
    """All models, with `fits` and exactly one `recommended` (the biggest that runs comfortably)."""
    if hw.vram_gb:
        budget, fast = hw.vram_gb, True
    elif hw.unified_memory and hw.ram_gb:
        budget, fast = hw.ram_gb * 0.6, True
    else:
        budget, fast = (hw.ram_gb or 8) * 0.5, False
    options = [ModelOption(tag, size, note, fits=budget >= need) for tag, size, need, note in MODELS]
    good = [o for o in options if o.fits and (fast or o.size_gb <= CPU_ONLY_MAX_GB)]
    (good[-1] if good else options[0]).recommended = True
    return options
