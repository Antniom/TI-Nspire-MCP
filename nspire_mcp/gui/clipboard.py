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


CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_API: tuple[ctypes.WinDLL, ctypes.WinDLL] | None = None


def _api() -> tuple[ctypes.WinDLL, ctypes.WinDLL]:
    """Private user32/kernel32 handles with exact 64-bit-safe signatures.

    pywin32's SetClipboardData crashed this process with heap corruption (0xc0000374),
    so the clipboard is driven directly, following the documented ownership rules.
    """
    global _API
    if _API is None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wintypes.BOOL
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = wintypes.BOOL
        user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
        user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
        user32.GetClipboardData.argtypes = [wintypes.UINT]
        user32.GetClipboardData.restype = wintypes.HANDLE
        user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        user32.SetClipboardData.restype = wintypes.HANDLE
        kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalUnlock.restype = wintypes.BOOL
        kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalSize.restype = ctypes.c_size_t
        kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalFree.restype = wintypes.HGLOBAL
        _API = (user32, kernel32)
    return _API


def _read_unicode_text_locked(user32: ctypes.WinDLL, kernel32: ctypes.WinDLL) -> str | None:
    """Read CF_UNICODETEXT; the clipboard must already be open."""
    if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
        return None
    handle = user32.GetClipboardData(CF_UNICODETEXT)
    if not handle:
        return None
    ptr = kernel32.GlobalLock(handle)
    if not ptr:
        return None
    try:
        # Never read past the allocation, even if the owner forgot the terminator.
        max_chars = kernel32.GlobalSize(handle) // ctypes.sizeof(ctypes.c_wchar)
        raw = ctypes.wstring_at(ptr, max_chars) if max_chars else ""
    finally:
        kernel32.GlobalUnlock(handle)
    return raw.split("\x00", 1)[0]


def get_clipboard_text(retries: int = 12, delay: float = 0.05) -> str | None:
    """Read CF_UNICODETEXT from the Windows clipboard, or None if no text is present."""
    if sys.platform != "win32":
        return None
    user32, kernel32 = _api()
    for _ in range(max(1, retries)):
        if user32.OpenClipboard(None):
            try:
                return _read_unicode_text_locked(user32, kernel32)
            finally:
                user32.CloseClipboard()
        time.sleep(delay)
    LOGGER.warning("get_clipboard_text: clipboard stayed busy after %d retries", retries)
    return None


def set_clipboard_text(text: str, retries: int = 12, delay: float = 0.05) -> None:
    """Write Unicode text to the Windows clipboard with retries against clipboard contention."""
    if sys.platform != "win32":
        raise RuntimeError("Clipboard access requires Windows.")
    user32, kernel32 = _api()
    data = (text or "").replace("\x00", "")
    buf = ctypes.create_unicode_buffer(data)  # includes the terminating NUL
    size = ctypes.sizeof(buf)

    last_err = 0
    for _ in range(max(1, retries)):
        if not user32.OpenClipboard(None):
            last_err = ctypes.get_last_error()
            time.sleep(delay)
            continue
        try:
            if not user32.EmptyClipboard():
                last_err = ctypes.get_last_error()
                continue
            hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
            if not hmem:
                raise MemoryError("GlobalAlloc failed for clipboard text")
            ptr = kernel32.GlobalLock(hmem)
            if not ptr:
                kernel32.GlobalFree(hmem)
                raise MemoryError("GlobalLock failed for clipboard text")
            ctypes.memmove(ptr, buf, size)
            kernel32.GlobalUnlock(hmem)
            if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
                last_err = ctypes.get_last_error()
                kernel32.GlobalFree(hmem)  # still ours: the system did not take it
                continue
            return  # the system owns hmem now; never free it
        finally:
            user32.CloseClipboard()
        time.sleep(delay)

    raise RuntimeError(f"Failed to set Windows clipboard after {retries} retries (Win32 error {last_err})")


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
