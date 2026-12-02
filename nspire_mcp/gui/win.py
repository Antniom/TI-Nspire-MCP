"""Win32 window discovery, focus management, geometry, and HiDPI awareness.

TI-Nspire CX Student Software is a Java Swing application whose top-level windows
use class `SunAwtFrame` (and modal dialogs may use `SunAwtDialog`). UI Automation
cannot inspect inside Swing canvases, so all window targeting uses Win32 APIs.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import sys
import time
from dataclasses import dataclass
from typing import Callable

from .errors import FOCUS_LOST_ERROR, NspireError

from .deadline import dsleep

LOGGER = logging.getLogger(__name__)

MAIN_WINDOW_CLASS = "SunAwtFrame"
DIALOG_WINDOW_CLASS = "SunAwtDialog"
DIALOG_WINDOW_CLASSES = frozenset({DIALOG_WINDOW_CLASS, "#32770"})
MAIN_TITLE_SUBSTRING = "TI-Nspire"
SCRIPT_EDITOR_TITLE = "Script Editor"

_DPI_INITIALIZED = False


@dataclass(frozen=True)
class WindowInfo:
    """Snapshot of a top-level Win32 window."""

    hwnd: int
    title: str
    class_name: str
    pid: int
    rect: tuple[int, int, int, int]          # (left, top, right, bottom) in physical screen px
    client_rect: tuple[int, int, int, int]   # (left, top, right, bottom) in physical screen px
    dpi: int

    @property
    def width(self) -> int:
        return max(0, self.rect[2] - self.rect[0])

    @property
    def height(self) -> int:
        return max(0, self.rect[3] - self.rect[1])

    @property
    def client_width(self) -> int:
        return max(0, self.client_rect[2] - self.client_rect[0])

    @property
    def client_height(self) -> int:
        return max(0, self.client_rect[3] - self.client_rect[1])

    @property
    def dpi_scale(self) -> float:
        return self.dpi / 96.0 if self.dpi > 0 else 1.0

    def to_dict(self) -> dict[str, object]:
        return {
            "hwnd": self.hwnd,
            "title": self.title,
            "class_name": self.class_name,
            "pid": self.pid,
            "rect": {
                "left": self.rect[0],
                "top": self.rect[1],
                "right": self.rect[2],
                "bottom": self.rect[3],
                "width": self.width,
                "height": self.height,
            },
            "dpi": self.dpi,
            "dpi_scale": round(self.dpi_scale, 4),
        }


def ensure_dpi_aware() -> None:
    """Make this process Per-Monitor DPI Aware v2 before any rect/screenshot/click math."""
    global _DPI_INITIALIZED
    if _DPI_INITIALIZED or sys.platform != "win32":
        return

    try:
        user32 = ctypes.windll.user32
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (DPI_AWARENESS_CONTEXT)-4
        set_ctx = user32.SetProcessDpiAwarenessContext
        set_ctx.argtypes = [ctypes.c_void_p]
        set_ctx.restype = wintypes.BOOL
        if set_ctx(ctypes.c_void_p(-4)):
            _DPI_INITIALIZED = True
            LOGGER.debug("Set Per-Monitor DPI Awareness v2")
            return
    except Exception as exc:
        LOGGER.debug("SetProcessDpiAwarenessContext failed/unavailable: %s", exc)

    try:
        shcore = ctypes.windll.shcore
        # PROCESS_PER_MONITOR_DPI_AWARE = 2
        res = shcore.SetProcessDpiAwareness(2)
        # S_OK (0) or E_ACCESSDENIED (already set, 0x80070005)
        if res == 0 or (res & 0xFFFFFFFF) == 0x80070005:
            _DPI_INITIALIZED = True
            LOGGER.debug("SetProcessDpiAwareness(2) succeeded (hr=0x%x)", res & 0xFFFFFFFF)
            return
    except Exception as exc:
        LOGGER.debug("SetProcessDpiAwareness(2) failed/unavailable: %s", exc)

    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception as exc:
        LOGGER.warning("Unable to set DPI awareness: %s", exc)
    _DPI_INITIALIZED = True


def get_window_dpi(hwnd: int) -> int:
    """Return the DPI for a given window handle (96 = 100% scale)."""
    ensure_dpi_aware()
    if sys.platform != "win32":
        return 96
    try:
        user32 = ctypes.windll.user32
        get_dpi = user32.GetDpiForWindow
        get_dpi.argtypes = [wintypes.HWND]
        get_dpi.restype = wintypes.UINT
        dpi = int(get_dpi(hwnd))
        if dpi > 0:
            return dpi
    except Exception:
        pass
    try:
        user32 = ctypes.windll.user32
        get_sys_dpi = user32.GetDpiForSystem
        get_sys_dpi.argtypes = []
        get_sys_dpi.restype = wintypes.UINT
        dpi = int(get_sys_dpi())
        if dpi > 0:
            return dpi
    except Exception:
        pass
    return 96


def get_system_dpi_scale() -> float:
    """Return system DPI scale factor (1.0 = 100%, 1.25 = 125%, 1.5 = 150%, etc.)."""
    ensure_dpi_aware()
    if sys.platform != "win32":
        return 1.0
    try:
        get_sys_dpi = ctypes.windll.user32.GetDpiForSystem
        get_sys_dpi.argtypes = []
        get_sys_dpi.restype = wintypes.UINT
        dpi = int(get_sys_dpi())
        if dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def get_window_info(hwnd: int) -> WindowInfo | None:
    """Build a fresh `WindowInfo` snapshot for `hwnd`, or None if invalid."""
    ensure_dpi_aware()
    import win32gui
    import win32process

    if not hwnd or not win32gui.IsWindow(hwnd):
        return None
    try:
        title = win32gui.GetWindowText(hwnd)
        class_name = win32gui.GetClassName(hwnd)
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        rect = win32gui.GetWindowRect(hwnd)
        cl, ct, cr, cb = win32gui.GetClientRect(hwnd)
        c_left, c_top = win32gui.ClientToScreen(hwnd, (cl, ct))
        c_right, c_bottom = win32gui.ClientToScreen(hwnd, (cr, cb))
        dpi = get_window_dpi(hwnd)
        return WindowInfo(
            hwnd=hwnd,
            title=title,
            class_name=class_name,
            pid=pid,
            rect=(int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])),
            client_rect=(int(c_left), int(c_top), int(c_right), int(c_bottom)),
            dpi=dpi,
        )
    except Exception as exc:
        LOGGER.debug("get_window_info(%s) failed: %s", hwnd, exc)
        return None


def enumerate_visible_windows() -> list[WindowInfo]:
    """Enumerate all visible top-level windows."""
    ensure_dpi_aware()
    import win32gui

    hwnds: list[int] = []

    def _cb(hwnd: int, _extra: object) -> bool:
        if win32gui.IsWindowVisible(hwnd):
            hwnds.append(hwnd)
        return True

    win32gui.EnumWindows(_cb, None)
    results: list[WindowInfo] = []
    for hwnd in hwnds:
        info = get_window_info(hwnd)
        if info is not None:
            results.append(info)
    return results


def find_main_window() -> WindowInfo | None:
    """Find the TI-Nspire CX Student Software main window (`SunAwtFrame`)."""
    candidates: list[WindowInfo] = []
    for win in enumerate_visible_windows():
        if win.class_name != MAIN_WINDOW_CLASS:
            continue
        title = win.title.strip()
        if title == SCRIPT_EDITOR_TITLE:
            continue
        if MAIN_TITLE_SUBSTRING.lower() in title.lower():
            candidates.append(win)

    if not candidates:
        return None
    # Prefer the largest visible window if multiple match.
    candidates.sort(key=lambda w: w.width * w.height, reverse=True)
    return candidates[0]


def find_script_editor_window() -> WindowInfo | None:
    """Find the separate top-level `Script Editor` window (`SunAwtFrame`)."""
    for win in enumerate_visible_windows():
        if win.class_name == MAIN_WINDOW_CLASS and win.title.strip() == SCRIPT_EDITOR_TITLE:
            return win
    return None


def find_nspire_dialogs(pid: int | None = None) -> list[WindowInfo]:
    """Find visible Swing or native dialog windows belonging to TI-Nspire."""
    if pid is None:
        main = find_main_window()
        if main is None:
            return []
        pid = main.pid

    dialogs: list[WindowInfo] = []
    for win in enumerate_visible_windows():
        if win.pid == pid and win.class_name in DIALOG_WINDOW_CLASSES:
            dialogs.append(win)
    return dialogs


def get_foreground_pid() -> int | None:
    """Return the process ID of the current foreground window, or None if unavailable."""
    ensure_dpi_aware()
    import win32gui
    import win32process

    fg_hwnd = win32gui.GetForegroundWindow()
    if not fg_hwnd:
        return None
    try:
        _, pid = win32process.GetWindowThreadProcessId(fg_hwnd)
        return int(pid) if pid else None
    except Exception as exc:
        LOGGER.debug("GetWindowThreadProcessId(fg_hwnd=%s) failed: %s", fg_hwnd, exc)
        return None


def assert_foreground_pid(expected_pid: int | None) -> None:
    """Abort with `NspireError` if `expected_pid` is given and focus left that process."""
    if expected_pid is None:
        return
    fg_pid = get_foreground_pid()
    if fg_pid != expected_pid:
        raise NspireError(FOCUS_LOST_ERROR)


def get_foreground_window_info() -> WindowInfo | None:
    """Return `WindowInfo` for the current foreground window."""
    ensure_dpi_aware()
    import win32gui

    hwnd = win32gui.GetForegroundWindow()
    return get_window_info(hwnd) if hwnd else None


def focus_window(hwnd: int, settle_s: float = 0.12) -> WindowInfo:
    """Restore (if minimized), bring `hwnd` to the foreground, verify foreground PID, and return fresh `WindowInfo`."""
    ensure_dpi_aware()
    import win32api
    import win32con
    import win32gui
    import win32process

    if not win32gui.IsWindow(hwnd):
        raise RuntimeError(f"Window handle {hwnd} is no longer valid.")

    _, target_pid = win32process.GetWindowThreadProcessId(hwnd)

    def _attempt_focus_once() -> None:
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            dsleep(0.15)

        fg_hwnd = win32gui.GetForegroundWindow()
        if fg_hwnd != hwnd:
            cur_tid = win32api.GetCurrentThreadId()
            fg_tid = win32process.GetWindowThreadProcessId(fg_hwnd)[0] if fg_hwnd else 0
            target_tid = win32process.GetWindowThreadProcessId(hwnd)[0]

            attached_fg = False
            attached_target = False
            try:
                if fg_tid and fg_tid != cur_tid:
                    try:
                        win32process.AttachThreadInput(cur_tid, fg_tid, True)
                        attached_fg = True
                    except Exception as exc:
                        LOGGER.debug("AttachThreadInput(fg_tid=%s) failed: %s", fg_tid, exc)
                if target_tid and target_tid != cur_tid and target_tid != fg_tid:
                    try:
                        win32process.AttachThreadInput(cur_tid, target_tid, True)
                        attached_target = True
                    except Exception as exc:
                        LOGGER.debug("AttachThreadInput(target_tid=%s) failed: %s", target_tid, exc)

                win32gui.BringWindowToTop(hwnd)
                win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
                try:
                    win32gui.SetForegroundWindow(hwnd)
                except Exception as exc:
                    LOGGER.debug("SetForegroundWindow(%s) failed: %s", hwnd, exc)
            finally:
                if attached_target:
                    try:
                        win32process.AttachThreadInput(cur_tid, target_tid, False)
                    except Exception:
                        pass
                if attached_fg:
                    try:
                        win32process.AttachThreadInput(cur_tid, fg_tid, False)
                    except Exception:
                        pass

        if settle_s > 0:
            dsleep(settle_s)

    def _foreground_matches_target_pid() -> bool:
        fg_now = win32gui.GetForegroundWindow()
        if not fg_now:
            return False
        try:
            _, fg_pid = win32process.GetWindowThreadProcessId(fg_now)
        except Exception:
            return False
        return int(fg_pid) == int(target_pid)

    focused = False
    for attempt in range(2):
        _attempt_focus_once()
        if _foreground_matches_target_pid():
            focused = True
            break
        if attempt == 0:
            LOGGER.debug(
                "Foreground window did not belong to pid %s after initial focus attempt; retrying once",
                target_pid,
            )

    if not focused:
        raise RuntimeError(
            "Could not bring TI-Nspire to the foreground (another window has focus). No input was sent."
        )

    info = get_window_info(hwnd)
    if info is None:
        raise RuntimeError(f"Window {hwnd} disappeared while focusing.")
    return info


def wait_for_window(
    finder: Callable[[], WindowInfo | None],
    timeout: float = 60.0,
    poll_interval: float = 0.25,
) -> WindowInfo | None:
    """Poll `finder()` until a window is returned or `timeout` seconds elapse."""
    deadline = time.monotonic() + timeout
    while True:
        win = finder()
        if win is not None:
            return win
        if time.monotonic() >= deadline:
            return None
        dsleep(poll_interval)
