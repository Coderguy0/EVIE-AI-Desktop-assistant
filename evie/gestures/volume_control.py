from __future__ import annotations

import math

import comtypes
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume


class VolumeControl:
    """Pinch thumb + index to set the system volume (Windows / pycaw).

    Must be created INSIDE the gesture thread: COM has to be initialised per thread.
    """

    def __init__(self, cfg):
        comtypes.CoInitialize()
        speakers = AudioUtilities.GetSpeakers()
        try:
            iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            self._vol = iface.QueryInterface(IAudioEndpointVolume)
        except AttributeError:               # newer pycaw wrapper object
            self._vol = speakers.EndpointVolume
        self.lo, self.hi = cfg.pinch_min, cfg.pinch_max
        self.smoothing = cfg.volume_smoothing
        self.level = self._vol.GetMasterVolumeLevelScalar()   # start from the real volume

    def update(self, lm) -> float:
        """lm: 21 (x, y) tuples. Returns the new level 0..1."""
        pinch = math.dist(lm[4], lm[8])
        palm = max(1.0, math.dist(lm[0], lm[9]))   # wrist -> middle knuckle: normalises for distance to camera
        target = (pinch / palm - self.lo) / (self.hi - self.lo)
        target = min(1.0, max(0.0, target))
        self.level += (target - self.level) * self.smoothing
        self._vol.SetMasterVolumeLevelScalar(self.level, None)
        return self.level

    def close(self) -> None:
        self._vol = None
        comtypes.CoUninitialize()
