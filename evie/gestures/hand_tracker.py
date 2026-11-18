from __future__ import annotations

import cv2
import mediapipe as mp


class HandTracker:
    """Thin wrapper around MediaPipe Hands (your hand_module, tidied)."""

    def __init__(self, max_hands: int = 1, detect_conf: float = 0.7, track_conf: float = 0.7):
        self._mp_hands = mp.solutions.hands
        self._hands = self._mp_hands.Hands(
            static_image_mode=False,
            max_num_hands=max_hands,
            min_detection_confidence=detect_conf,
            min_tracking_confidence=track_conf,
        )
        self._draw = mp.solutions.drawing_utils
        self._results = None

    def process(self, img, draw: bool = True):
        self._results = self._hands.process(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
        if draw and self._results.multi_hand_landmarks:
            for hand in self._results.multi_hand_landmarks:
                self._draw.draw_landmarks(img, hand, self._mp_hands.HAND_CONNECTIONS)
        return img

    def landmarks(self, img, hand_no: int = 0) -> list:
        """21 (x, y) pixel tuples for the hand, or [] if none detected."""
        res = self._results
        if not res or not res.multi_hand_landmarks or hand_no >= len(res.multi_hand_landmarks):
            return []
        h, w = img.shape[:2]
        return [(int(p.x * w), int(p.y * h)) for p in res.multi_hand_landmarks[hand_no].landmark]

    def close(self) -> None:
        self._hands.close()
