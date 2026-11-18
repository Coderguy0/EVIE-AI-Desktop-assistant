from __future__ import annotations

import sys
import time

import pyautogui

from .geometry import remap

pyautogui.PAUSE = 0          # default 0.1s pause makes the cursor feel laggy
# FAILSAFE stays ON: shove the real mouse into the TOP-LEFT corner and gesture control stops.


def screen_rect(mode: str) -> tuple[int, int, int, int]:
    """(left, top, width, height) of the area the cursor should cover."""
    if mode == "all" and sys.platform == "win32":
        import ctypes
        u = ctypes.windll.user32
        return u.GetSystemMetrics(76), u.GetSystemMetrics(77), u.GetSystemMetrics(78), u.GetSystemMetrics(79)
    w, h = pyautogui.size()
    return 0, 0, w, h


class MouseControl:
    def __init__(self, cam_w: int, cam_h: int, cfg):
        self.cam_w, self.cam_h = cam_w, cam_h
        self.mx, self.mt, self.mb = cfg.margin_x, cfg.margin_top, cfg.margin_bottom
        self.overshoot = cfg.edge_overshoot
        self.smoothing = max(1.0, cfg.mouse_smoothing)
        self.click_cooldown = cfg.click_cooldown
        self.scroll_amount = cfg.scroll_amount
        self.scroll_interval = cfg.scroll_interval
        self.sx, self.sy, self.sw, self.sh = screen_rect(cfg.screen_mode)
        self._px = self._py = 0.0
        self._have_prev = False
        self._last_click = 0.0
        self._last_scroll = 0.0

    def active_box(self) -> tuple[int, int, int, int]:
        """The camera region that maps onto the screen (x0, y0, x1, y1)."""
        return self.mx, self.mt, self.cam_w - self.mx, self.cam_h - self.mb

    def reset_move(self) -> None:
        """Call when leaving MOVE so the cursor doesn't jump from a stale position."""
        self._have_prev = False

    def move(self, x: int, y: int) -> None:
        x0, y0, x1, y1 = self.active_box()          # frame is mirrored by the engine
        tx = self.sx + remap(x, x0, x1, 0, self.sw - 1, self.overshoot)
        ty = self.sy + remap(y, y0, y1, 0, self.sh - 1, self.overshoot)
        if not self._have_prev:
            self._px, self._py = pyautogui.position()
            self._have_prev = True
        self._px += (tx - self._px) / self.smoothing
        self._py += (ty - self._py) / self.smoothing
        # stay 1px inside the edge so only a *physical* top-left shove trips the failsafe
        pyautogui.moveTo(
            min(self.sx + self.sw - 2, max(self.sx + 1, self._px)),
            min(self.sy + self.sh - 2, max(self.sy + 1, self._py)),
        )

    def click(self) -> bool:
        now = time.monotonic()
        if now - self._last_click < self.click_cooldown:
            return False
        pyautogui.click()
        self._last_click = now
        return True

    def scroll(self, direction: int) -> None:
        """direction: +1 up, -1 down."""
        now = time.monotonic()
        if now - self._last_scroll < self.scroll_interval:
            return
        pyautogui.scroll(direction * self.scroll_amount)
        self._last_scroll = now
