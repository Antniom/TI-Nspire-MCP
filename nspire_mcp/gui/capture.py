"""Window-only PNG screenshots via `mss` over a Win32 window rect."""

from __future__ import annotations

import logging

import mss
import mss.tools

from .win import ensure_dpi_aware

LOGGER = logging.getLogger(__name__)


def capture_window_png(rect: tuple[int, int, int, int]) -> bytes:
    """Capture only the given screen rectangle `(left, top, right, bottom)` as PNG bytes."""
    ensure_dpi_aware()
    left, top, right, bottom = rect
    width = int(right - left)
    height = int(bottom - top)
    if width <= 0 or height <= 0:
        raise ValueError(f"Cannot capture empty/invalid window rect: {rect}")

    region = {
        "left": int(left),
        "top": int(top),
        "width": width,
        "height": height,
    }
    with mss.mss() as sct:
        shot = sct.grab(region)
        png_bytes = mss.tools.to_png(shot.rgb, shot.size)
        if not isinstance(png_bytes, (bytes, bytearray)):
            raise RuntimeError("mss.tools.to_png did not return PNG bytes.")
        return bytes(png_bytes)
