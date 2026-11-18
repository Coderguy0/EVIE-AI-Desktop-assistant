"""Pure gesture logic (no OpenCV / MediaPipe imports, so it's easy to test).

Landmarks are a list of 21 (x, y) pixel tuples indexed by MediaPipe landmark id.
"""
from __future__ import annotations

import math
from enum import Enum


class Gesture(str, Enum):
    NONE = "none"
    MOVE = "move"                # 1 finger  (index)
    CLICK = "click"              # 2 fingers (index + middle)
    SCROLL_UP = "scroll_up"      # 3 fingers
    SCROLL_DOWN = "scroll_down"  # 4 fingers (thumb tucked)
    PALM = "palm"                # open palm (thumb out) -> swipe switches tabs
    THUMB_UP = "thumb_up"        # thumbs up   -> next window
    PINKY = "pinky"              # pinky only  -> previous window


def fingers_up(lm) -> list[int]:
    """[thumb, index, middle, ring, pinky] -> 1 if extended.

    Fingers: tip above its PIP joint (assumes an upright hand).
    Thumb: tip farther from the pinky base than the thumb's IP joint, which
    works for left and right hands without needing handedness.
    """
    thumb = 1 if math.dist(lm[4], lm[17]) > math.dist(lm[3], lm[17]) * 1.1 else 0
    result = [thumb]
    for tip in (8, 12, 16, 20):
        result.append(1 if lm[tip][1] < lm[tip - 2][1] else 0)
    return result


def is_thumbs_up(lm) -> bool:
    """Thumb tip clearly ABOVE the thumb joints and the index knuckle.
    A relaxed fist (thumb resting at knuckle height) does not count."""
    palm = max(1.0, math.dist(lm[0], lm[9]))
    tip_y = lm[4][1]
    return tip_y < lm[3][1] and tip_y < lm[2][1] and tip_y < lm[5][1] - 0.25 * palm


def classify(fingers: list[int], lm=None) -> Gesture:
    t, i, m, r, p = fingers
    if i and m and r and p:
        return Gesture.PALM if t else Gesture.SCROLL_DOWN
    if i and m and r and not p:
        return Gesture.SCROLL_UP
    if i and m and not r and not p:
        return Gesture.CLICK
    if i and not (m or r or p):
        return Gesture.MOVE
    if not (i or m or r):
        if p:
            return Gesture.PINKY                      # thumb ignored, so a "shaka" works too
        if t and lm is not None and is_thumbs_up(lm):
            return Gesture.THUMB_UP
    return Gesture.NONE


class GestureDebouncer:
    """A gesture only counts after it's been seen N frames in a row (kills flicker)."""

    def __init__(self, frames: int = 3):
        self.frames = max(1, frames)
        self.current = Gesture.NONE
        self._candidate = Gesture.NONE
        self._count = 0

    def update(self, gesture: Gesture) -> Gesture:
        if gesture == self._candidate:
            self._count += 1
        else:
            self._candidate, self._count = gesture, 1
        if self._count >= self.frames:
            self.current = self._candidate
        return self.current
