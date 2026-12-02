"""Windows Unicode clipboard helpers with retries and save/restore context manager.

All text entry into TI-Nspire must go through CF_UNICODETEXT + Ctrl+V because
simulated character keystrokes break on non-US keyboard layouts (e.g. Portuguese).
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import logging
import sys
import time
import uuid
from typing import Iterator

from .deadline import dsleep

LOGGER = logging.getLogger(__name__)


def get_clipboard_text(retries: int = 12, delay: float = 0.05) -> str | None:
    """Read CF_UNICODETEXT from the Windows clipboard, or None if no text is present."""
    import win32clipboard
    import win32con

    last_err: Exception | None = None
    for _ in range(max(1, retries)):
        opened = False
        try:
            win32clipboard.OpenClipboard()
            opened = True
            if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                return None
            data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            if isinstance(data, str):
                return data.rstrip("\x00")
            return str(data) if data is not None else None
        except Exception as exc:
            last_err = exc
            time.sleep(delay)
        finally:
            if opened:
                try:
                    win32clipboard.CloseClipboard()
                except Exception:
                    pass

    LOGGER.warning("get_clipboard_text failed after %d retries: %s", retries, last_err)
    return None


def set_clipboard_text(text: str, retries: int = 12, delay: float = 0.05) -> None:
    """Write Unicode text to the Windows clipboard with retries against clipboard contention."""
    import win32clipboard
    import win32con

    last_err: Exception | None = None
    for _ in range(max(1, retries)):
        opened = False
        try:
            win32clipboard.OpenClipboard()
            opened = True
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
            return
        except Exception as exc:
            last_err = exc
            time.sleep(delay)
        finally:
            if opened:
                try:
                    win32clipboard.CloseClipboard()
                except Exception:
                    pass

    raise RuntimeError(f"Failed to set Windows clipboard after {retries} retries: {last_err}")


def make_sentinel() -> str:
    """Generate a unique sentinel string to detect whether Ctrl+C actually updated the clipboard."""
    return f"__NSPIRE_MCP_SENTINEL_{uuid.uuid4().hex}__"


def get_clipboard_sequence_number() -> int:
    """Return the Win32 clipboard sequence number without opening/locking the clipboard."""
    if sys.platform != "win32":
        return 0
    user32 = ctypes.windll.user32
    fn = user32.GetClipboardSequenceNumber
    fn.argtypes = []
    fn.restype = wintypes.DWORD
    return int(fn())


def wait_for_clipboard_change(
    sentinel: str,
    timeout: float = 0.5,
    poll_interval: float = 0.04,
    seq_before: int | None = None,
) -> tuple[bool, str | None]:
    """Poll the clipboard until it changes from `sentinel` or `timeout` expires.

    When `seq_before` is provided (from `get_clipboard_sequence_number()`), polls
    `GetClipboardSequenceNumber()` without locking the clipboard and only reads
    clipboard text after the sequence number advances.

    Returns:
        `(changed, text)` where `changed` is True iff a new value different from `sentinel` was read.
    """
    deadline = time.monotonic() + timeout
    if seq_before is not None and seq_before != 0:
        while True:
            seq_now = get_clipboard_sequence_number()
            if seq_now != seq_before:
                current = get_clipboard_text(retries=3, delay=0.02)
                if current != sentinel:
                    return True, current
                seq_before = seq_now
            if time.monotonic() >= deadline:
                return False, None
            dsleep(poll_interval)

    while True:
        current = get_clipboard_text(retries=3, delay=0.02)
        if current is not None and current != sentinel:
            return True, current
        if time.monotonic() >= deadline:
            return False, current
        dsleep(poll_interval)


@contextmanager
def preserve_clipboard() -> Iterator[None]:
    """Save the user's current Unicode clipboard text on entry and restore it on exit."""
    saved_text: str | None = None
    try:
        saved_text = get_clipboard_text(retries=5, delay=0.03)
    except Exception as exc:
        LOGGER.debug("Could not snapshot clipboard before GUI op: %s", exc)

    try:
        yield
    finally:
        if saved_text is not None:
            try:
                set_clipboard_text(saved_text, retries=6, delay=0.04)
            except Exception as exc:
                LOGGER.warning("Could not restore previous clipboard text: %s", exc)
