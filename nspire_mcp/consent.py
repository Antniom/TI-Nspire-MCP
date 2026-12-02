"""Process-lifetime user consent gate for Windows GUI automation tools.

Before any GUI tool (other than read-only `nspire_status`) touches the keyboard,
mouse, clipboard, or TI-Nspire windows, this module prompts the user with a native
Win32 `MessageBoxW` confirmation dialog (defaulting to No).

- Clicking Yes grants consent for the lifetime of the server process.
- Clicking No (or dismissing the dialog) remembers the refusal for 60 seconds so a
  looping agent cannot spam dialogs, and raises `ConsentDeniedError`.
- Setting environment variable `NSPIRE_MCP_GUI_CONSENT=1` pre-grants consent.
- Consent is intentionally never grantable through any MCP tool.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
import sys
import threading
import time
from typing import Callable

LOGGER = logging.getLogger(__name__)

# Win32 MessageBoxW flags and return codes.
MB_YESNO = 0x00000004
MB_ICONWARNING = 0x00000030
MB_DEFBUTTON2 = 0x00000100
MB_SETFOREGROUND = 0x00010000
MB_TOPMOST = 0x00040000

CONSENT_MB_FLAGS = (
    MB_YESNO | MB_ICONWARNING | MB_TOPMOST | MB_SETFOREGROUND | MB_DEFBUTTON2
)

IDYES = 6

# Pause after "Yes" so Windows finishes restoring the previous foreground window.
CONSENT_SETTLE_S = 1.0
IDNO = 7

CONSENT_ENV_VAR = "NSPIRE_MCP_GUI_CONSENT"
DEFAULT_REFUSAL_COOLDOWN_S = 60.0

CONSENT_TITLE = "TI-Nspire MCP - permission required"
CONSENT_TEXT = (
    "An AI agent wants to control TI-Nspire CX Student Software using your keyboard, mouse and clipboard.\n\n"
    "While it is working (a few seconds per action):\n"
    "- Do not type, click, or use the mouse.\n"
    "- Do not copy or paste anything (your clipboard is used and restored).\n"
    "- Do not move, resize, minimise, or close the TI-Nspire windows.\n\n"
    "You can use your PC normally between actions. Consent lasts until the MCP server restarts.\n\n"
    "Do you agree?"
)

CONSENT_DECLINED_ERROR = (
    "The user declined GUI control of TI-Nspire. "
    "Do not retry; ask the user in chat if they want to allow it, then call again."
)


class ConsentDeniedError(RuntimeError):
    """Raised when the user declines GUI control or is within the refusal cooldown."""


def _show_windows_message_box(
    text: str = CONSENT_TEXT,
    title: str = CONSENT_TITLE,
    flags: int = CONSENT_MB_FLAGS,
) -> int:
    """Display a native Windows MessageBoxW dialog and return its Win32 button ID."""
    if sys.platform != "win32":
        LOGGER.warning("Native Windows MessageBoxW is unavailable on platform %r; declining consent.", sys.platform)
        return IDNO
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    msgbox = user32.MessageBoxW
    msgbox.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
    msgbox.restype = ctypes.c_int
    return int(msgbox(None, text, title, flags))


class GuiConsentGate:
    """Thread-safe GUI consent manager with process-lifetime approval and refusal cooldown.

    Uses its own lock so only one confirmation dialog can appear at a time without
    ever holding `GUI_LOCK` while waiting for the user.
    """

    def __init__(
        self,
        *,
        cooldown_s: float = DEFAULT_REFUSAL_COOLDOWN_S,
        clock: Callable[[], float] = time.monotonic,
        message_box: Callable[[str, str, int], int] | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._granted: bool = False
        self._refused_until: float | None = None
        self._cooldown_s: float = float(cooldown_s)
        self._clock: Callable[[], float] = clock
        self._message_box: Callable[[str, str, int], int] | None = message_box

    @staticmethod
    def _is_env_pregranted() -> bool:
        return os.environ.get(CONSENT_ENV_VAR, "").strip() == "1"

    def require_consent(self) -> None:
        """Ensure the user has granted GUI consent, prompting if needed.

        Raises:
            ConsentDeniedError: If the user declines or declined within the cooldown window.
        """
        if self._is_env_pregranted():
            return

        with self._lock:
            if self._granted or self._is_env_pregranted():
                return

            now = self._clock()
            if self._refused_until is not None and now < self._refused_until:
                raise ConsentDeniedError(CONSENT_DECLINED_ERROR)

            box_fn = self._message_box if self._message_box is not None else _show_windows_message_box
            response = box_fn(CONSENT_TEXT, CONSENT_TITLE, CONSENT_MB_FLAGS)
            if response == IDYES:
                self._granted = True
                self._refused_until = None
                LOGGER.info("User granted GUI control consent for this server process.")
                if self._message_box is None:
                    # When the box closes Windows re-activates the previously active window a
                    # moment later; wait for that so it doesn't steal focus mid-action.
                    time.sleep(CONSENT_SETTLE_S)
                return

            self._refused_until = self._clock() + self._cooldown_s
            LOGGER.info(
                "User declined GUI control consent (response=%s); suppressing prompts for %.0fs.",
                response,
                self._cooldown_s,
            )
            raise ConsentDeniedError(CONSENT_DECLINED_ERROR)

    def reset(self) -> None:
        """Reset cached consent/refusal state (for unit tests)."""
        with self._lock:
            self._granted = False
            self._refused_until = None


_DEFAULT_GATE = GuiConsentGate()


def get_consent_gate() -> GuiConsentGate:
    """Return the process-wide `GuiConsentGate` singleton."""
    return _DEFAULT_GATE


def require_gui_consent() -> None:
    """Enforce GUI consent using the process-wide `GuiConsentGate`."""
    _DEFAULT_GATE.require_consent()
