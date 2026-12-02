"""Shared exception types for the TI-Nspire Windows GUI driver."""

from __future__ import annotations

FOCUS_LOST_ERROR = (
    "User activity detected: focus left TI-Nspire, aborted to avoid typing into another app."
)


class NspireError(RuntimeError):
    """GUI driver error carrying an optional diagnostic PNG screenshot."""

    def __init__(self, message: str, screenshot_png: bytes | None = None) -> None:
        super().__init__(message)
        self.screenshot_png = screenshot_png
