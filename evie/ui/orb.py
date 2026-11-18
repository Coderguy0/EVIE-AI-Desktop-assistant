"""The orb's animation logic - pure Python (no Tk), so it can be unit-tested.

States:  standby (waiting for the wake phrase) | listening | thinking | speaking | starting
The orb 'vibrates' with the real microphone level while listening.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

STYLE = {                      # core colour, ring colours (inner -> outer)
    "standby":   ("#475569", ["#334155", "#283343"]),
    "listening": ("#3b82f6", ["#2563eb", "#1d4ed8"]),
    "thinking":  ("#8b5cf6", ["#7c3aed", "#6d28d9"]),
    "speaking":  ("#10b981", ["#059669", "#047857"]),
    "starting":  ("#f59e0b", ["#d97706", "#b45309"]),
}
DEFAULT_CAPTION = {"listening": "Listening...", "thinking": "Thinking...", "speaking": "Speaking...",
                   "starting": "Starting..."}
ERROR_COLOR = "#f87171"


@dataclass
class Frame:
    radius: float
    core: str
    rings: list = field(default_factory=list)        # [(radius, colour)]
    arc_start: float | None = None                    # spinner angle (degrees) for thinking/starting
    caption: str = ""
    caption_color: str = "#e5e7eb"
    gesture_text: str = ""
    gesture_busy: bool = False
    gesture_angle: float = 0.0


class OrbModel:
    def __init__(self, wake_phrase: str = "hey evie"):
        self.wake_phrase = wake_phrase
        self.state = "standby"
        self.caption: str | None = None
        self.level = 0.0                  # smoothed 0..1
        self._target = 0.0
        self._target_at = -1e9
        self._t = 0.0
        self.gesture_text = ""
        self.gesture_busy = False
        self._flash_text = ""
        self._flash_until = 0.0

    # ---- inputs (called from any thread) ----
    def set_state(self, state: str, caption: str | None = None) -> None:
        if state in STYLE:
            self.state, self.caption = state, caption

    def set_level(self, level: float, now: float) -> None:
        self._target, self._target_at = max(0.0, min(1.0, level)), now

    def set_gesture(self, text: str | None, busy: bool = False) -> None:
        self.gesture_text, self.gesture_busy = text or "", busy

    def flash(self, text: str, now: float, seconds: float = 3.5) -> None:
        self._flash_text, self._flash_until = text, now + seconds

    # ---- output ----
    def frame(self, now: float) -> Frame:
        dt = min(0.1, max(0.0, now - self._t))
        self._t = now
        target = self._target if now - self._target_at < 0.35 else 0.0     # stale mic data fades out
        k = 18.0 if target > self.level else 5.0                           # fast attack, slow release
        self.level += (target - self.level) * min(1.0, dt * k)

        st = self.state
        if st == "listening":
            r = 30 + 24 * self.level + 2.5 * self.level * math.sin(now * 45)     # the "vibration"
        elif st == "standby":
            r = 20 + 1.5 * math.sin(now * 1.6) + 6 * self.level
        elif st == "speaking":
            r = 30 + 5 * math.sin(now * 7) + 3 * math.sin(now * 11.3)
        else:
            r = 26 + 1.5 * math.sin(now * 3)
        core, ring_colors = STYLE[st]
        spread = 8 + 10 * self.level if st == "listening" else 9
        rings = [(r + spread * (i + 1), c) for i, c in enumerate(ring_colors)]
        spin = (now * 300) % 360 if st in ("thinking", "starting") else None

        if now < self._flash_until:
            caption, ccolor = self._flash_text, ERROR_COLOR
        else:
            caption = self.caption if self.caption is not None else DEFAULT_CAPTION.get(
                st, f'Say "{self.wake_phrase}"')
            ccolor = "#e5e7eb"
        return Frame(r, core, rings, spin, caption, ccolor, self.gesture_text, self.gesture_busy,
                     (now * 360) % 360)
