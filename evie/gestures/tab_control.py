from __future__ import annotations

import time
from collections import deque


class SwipeTabControl:
    """Open palm + fast sideways swipe -> next / previous browser tab."""

    def __init__(self, cam_w: int, cfg):
        self.threshold = cfg.swipe_distance * cam_w
        self.window = cfg.swipe_window
        self.cooldown = cfg.swipe_cooldown
        self._hist: deque = deque()
        self._ready_at = 0.0

    def reset(self) -> None:
        self._hist.clear()

    def update(self, palm_x: float, now: float | None = None) -> str | None:
        """Feed the palm x each frame. Returns 'next', 'prev' or None."""
        now = time.monotonic() if now is None else now
        if now < self._ready_at:
            return None
        self._hist.append((now, palm_x))
        while now - self._hist[0][0] > self.window:
            self._hist.popleft()
        dx = palm_x - self._hist[0][1]
        if dx > self.threshold:
            direction = "next"
        elif dx < -self.threshold:
            direction = "prev"
        else:
            return None
        self._hist.clear()
        self._ready_at = now + self.cooldown
        return direction

    @staticmethod
    def press(direction: str) -> None:
        import pyautogui
        if direction == "next":
            pyautogui.hotkey("ctrl", "tab")
        else:
            pyautogui.hotkey("ctrl", "shift", "tab")
