"""EVIE configuration.

Stored as plain JSON in ~/.evie/config.json. API keys are NEVER stored here
(see keystore.py). Phase 2's setup wizard will simply write this file.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

DATA_DIR = Path.home() / ".evie"
CONFIG_PATH = DATA_DIR / "config.json"
LOG_PATH = DATA_DIR / "conversation_log.txt"

DEFAULT_SITES = {
    "youtube": "https://www.youtube.com/",
    "linkedin": "https://www.linkedin.com/feed/",
    "instagram": "https://www.instagram.com/",
    "chatgpt": "https://chatgpt.com/",
    "claude": "https://claude.ai/",
    "gemini": "https://gemini.google.com/",
    "github": "https://github.com/",
    "gmail": "https://mail.google.com/",
    "google": "https://www.google.com/",
    "facebook": "https://www.facebook.com/",
    "twitter": "https://x.com/",
    "x": "https://x.com/",
    "reddit": "https://www.reddit.com/",
    "whatsapp": "https://web.whatsapp.com/",
    "telegram": "https://web.telegram.org/",
    "discord": "https://discord.com/app",
    "netflix": "https://www.netflix.com/",
    "spotify": "https://open.spotify.com/",
    "prime video": "https://www.primevideo.com/",
    "twitch": "https://www.twitch.tv/",
    "pinterest": "https://www.pinterest.com/",
    "amazon": "https://www.amazon.com/",
    "wikipedia": "https://en.wikipedia.org/",
    "stack overflow": "https://stackoverflow.com/",
    "maps": "https://www.google.com/maps",
    "drive": "https://drive.google.com/",
    "docs": "https://docs.google.com/document/",
    "sheets": "https://docs.google.com/spreadsheets/",
    "calendar": "https://calendar.google.com/",
    "meet": "https://meet.google.com/",
    "translate": "https://translate.google.com/",
    "outlook": "https://outlook.live.com/",
}


@dataclass
class GestureConfig:
    cam_width: int = 640
    cam_height: int = 480
    # mouse: the part of the camera image that maps onto the screen.
    # The bottom margin is big on purpose: your fingertip can't get near the bottom of
    # the frame without the rest of your hand leaving it, so a smaller box reaches the taskbar.
    margin_x: int = 100
    margin_top: int = 60
    margin_bottom: int = 150
    edge_overshoot: float = 0.05    # outer 5% of the box snaps to the screen edge
    screen_mode: str = "primary"    # "primary" | "all" (spans every monitor, Windows only)
    mouse_smoothing: float = 7.0    # higher = smoother but laggier
    click_cooldown: float = 0.6     # seconds between clicks
    scroll_amount: int = 40
    scroll_interval: float = 0.08   # seconds between scroll ticks
    stable_frames: int = 3          # frames a gesture must hold before it counts
    # open-palm swipe -> tab switch
    swipe_window: float = 0.5       # seconds in which the swipe must happen
    swipe_distance: float = 0.2     # fraction of frame width
    swipe_cooldown: float = 1.0
    # thumbs-up = next window, pinky = previous window (Alt+Tab held between gestures)
    switch_confirm_frames: int = 6  # hold thumbs-up/pinky this long before it counts (anti-misfire)
    switch_hold: float = 1.5        # seconds Alt stays held, so repeated gestures keep cycling
    switch_cooldown: float = 0.45
    # pinch volume (ratio of thumb-index distance to palm size)
    pinch_min: float = 0.15         # -> 0% volume
    pinch_max: float = 1.0          # -> 100% volume
    volume_smoothing: float = 0.3


@dataclass
class Config:
    assistant_name: str = "Evie"
    address_as: str = "sir"
    wake_phrases: list = field(default_factory=lambda: ["hey evie", "open up"])
    speech_rate: int = 175
    log_conversations: bool = False  # privacy first: off unless the user opts in
    session_timeout: int = 120       # seconds of silence before EVIE returns to standby
    setup_complete: bool = False     # False -> the setup wizard runs on next launch
    stt_engine: str = "google"       # "google" (online) | "vosk" (offline)
    vosk_model_path: str = ""
    # AI: "none" | "gemini" | "ollama"   (more providers plug in later)
    ai_provider: str = "none"
    ai_model: str = ""               # empty = provider default
    ollama_host: str = "http://localhost:11434"
    sites: dict = field(default_factory=lambda: dict(DEFAULT_SITES))
    camera_index: int = 0
    show_preview: bool = True        # the camera/skeleton window
    show_overlay: bool = True        # the floating status orb
    overlay_x: int = -1              # remembered position (-1 = default bottom-right corner)
    overlay_y: int = -1
    sounds: bool = True              # a short chime when the camera is ready
    preload_gestures: bool = True    # import the heavy vision libraries in the background at startup
    gestures: GestureConfig = field(default_factory=GestureConfig)

    @classmethod
    def load(cls) -> "Config":
        cfg = cls()
        if not CONFIG_PATH.exists():
            cfg.save()
            return cfg
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            print(f"[config] couldn't read {CONFIG_PATH} ({e}); using defaults")
            return cfg
        gest = raw.pop("gestures", None) or {}
        known = asdict(cfg)
        for k, v in raw.items():
            if k in known and k != "gestures":
                setattr(cfg, k, v)
        gknown = asdict(cfg.gestures)
        for k, v in gest.items():
            if k in gknown:
                setattr(cfg.gestures, k, v)
        return cfg

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
