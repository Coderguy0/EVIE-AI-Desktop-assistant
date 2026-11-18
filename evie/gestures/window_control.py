from __future__ import annotations

import sys
import time

_MOD = "command" if sys.platform == "darwin" else "alt"


class WindowSwitcher:
    """Thumbs-up / pinky -> cycle through open windows (VS Code, browser, ...).

    Works like holding Alt and tapping Tab: the first gesture opens the switcher,
    each further gesture moves the selection, and when you stop for `hold` seconds
    the modifier is released and Windows switches to the highlighted window.
    """

    def __init__(self, hold: float = 1.5, cooldown: float = 0.45):
        self.hold = hold
        self.cooldown = cooldown
        self._down = False
        self._last = 0.0
        self._last_step = -1e9

    def step(self, direction: str, now: float | None = None) -> bool:
        """direction: 'next' or 'prev'. Returns False if swallowed by the cooldown."""
        now = time.monotonic() if now is None else now
        if now - self._last_step < self.cooldown:
            return False
        import pyautogui
        if not self._down:
            pyautogui.keyDown(_MOD)
            self._down = True
            time.sleep(0.05)
        if direction == "next":
            pyautogui.press("tab")
        else:
            pyautogui.hotkey("shift", "tab")
        self._last = self._last_step = now
        return True

    def tick(self, now: float | None = None) -> None:
        """Call every frame: releases the modifier after `hold` seconds of inactivity."""
        now = time.monotonic() if now is None else now
        if self._down and now - self._last > self.hold:
            self.release()

    def release(self) -> None:
        if self._down:
            import pyautogui
            pyautogui.keyUp(_MOD)
            self._down = False
