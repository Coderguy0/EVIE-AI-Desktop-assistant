"""Pure math helpers (no hardware imports)."""
from __future__ import annotations


def remap(v: float, in_lo: float, in_hi: float, out_lo: float, out_hi: float, overshoot: float = 0.0) -> float:
    """Linear map with clamping. `overshoot` stretches the input range so the outer
    fraction of the box snaps to the output edges (so you can hit screen edges/corners
    without your hand reaching the very edge of the camera view)."""
    t = (v - in_lo) / float(in_hi - in_lo)
    t = (t - 0.5) * (1.0 + 2.0 * overshoot) + 0.5
    t = min(1.0, max(0.0, t))
    return out_lo + t * (out_hi - out_lo)
