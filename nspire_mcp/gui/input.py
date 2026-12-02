"""Win32 SendInput keyboard chords and DPI-aware mouse clicks.

Never types arbitrary text via keystrokes (Portuguese / non-US layouts mangle punctuation).
Only named control/navigation/function keys and single ASCII letters/digits are accepted;
all text entry must use `clipboard.set_clipboard_text` + `ctrl+v`.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import math
import time

from .win import WindowInfo, assert_foreground_pid, ensure_dpi_aware

from .deadline import check_deadline, dsleep

LOGGER = logging.getLogger(__name__)

_USER32: ctypes.WinDLL | None = None


def _get_user32() -> ctypes.WinDLL:
    global _USER32
    if _USER32 is None:
        _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    return _USER32

# SendInput constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
INPUT_HARDWARE = 2

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


MODIFIER_VKS: dict[str, int] = {
    "ctrl": 0x11,      # VK_CONTROL
    "control": 0x11,
    "alt": 0x12,       # VK_MENU
    "shift": 0x10,     # VK_SHIFT
}
# The Windows key is deliberately not allowed: Win+<key> are system shortcuts (resize,
# snap, switch apps...) that act on whatever window is in front, never on TI-Nspire.

NAMED_KEY_VKS: dict[str, int] = {
    **MODIFIER_VKS,
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "escape": 0x1B,
    "esc": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "bs": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "insert": 0x2D,
    "ins": 0x2D,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pgup": 0x21,
    "pagedown": 0x22,
    "pgdn": 0x22,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}

EXTENDED_VKS: frozenset[int] = frozenset(
    {
        0x21,  # PGUP
        0x22,  # PGDN
        0x23,  # END
        0x24,  # HOME
        0x25,  # LEFT
        0x26,  # UP
        0x27,  # RIGHT
        0x28,  # DOWN
        0x2D,  # INSERT
        0x2E,  # DELETE
        0x5B,  # LWIN
    }
)


def _token_to_vk(token: str) -> int:
    """Resolve a single key name or single ASCII letter/digit to a Win32 virtual key code."""
    key = token.strip().lower()
    if not key:
        raise ValueError("Empty key name in chord.")
    if key in NAMED_KEY_VKS:
        return NAMED_KEY_VKS[key]
    if len(key) == 1 and ("a" <= key <= "z" or "0" <= key <= "9"):
        return ord(key.upper())
    raise ValueError(
        f"Unsupported key {token!r}. Only named keys (e.g. enter, tab, escape, up, down, f1..f12, "
        "ctrl, alt, shift) and single ASCII letters/digits (a-z, 0-9) are allowed; "
        "use nspire_paste_text for typing text or punctuation."
    )


def parse_key_chord(chord: str) -> tuple[list[int], int]:
    """Parse and validate a key chord string like `'ctrl+i'`, `'ctrl+shift+s'`, or `'enter'`.

    Returns:
        `(modifier_vks, main_vk)` where `modifier_vks` are held while `main_vk` is tapped.
    """
    if not isinstance(chord, str) or not chord.strip():
        raise ValueError("Key chord must be a non-empty string.")

    parts = [p.strip().lower() for p in chord.split("+")]
    if any(not p for p in parts):
        raise ValueError(
            f"Invalid key chord {chord!r}. Use '+' only to combine modifiers with a key "
            "(e.g. 'ctrl+i'); use nspire_paste_text for literal '+' or text."
        )

    if len(parts) == 1:
        return [], _token_to_vk(parts[0])

    modifiers: list[int] = []
    for mod in parts[:-1]:
        if mod not in MODIFIER_VKS:
            raise ValueError(
                f"Invalid modifier {mod!r} in chord {chord!r}. Allowed modifiers: ctrl, alt, shift, win."
            )
        vk = MODIFIER_VKS[mod]
        if vk not in modifiers:
            modifiers.append(vk)

    main_vk = _token_to_vk(parts[-1])
    if main_vk in modifiers:
        raise ValueError(f"Duplicate modifier {parts[-1]!r} in chord {chord!r}.")
    return modifiers, main_vk


def _send_inputs(inputs: list[INPUT], enforce_deadline: bool = True) -> None:
    if enforce_deadline:
        check_deadline()
    LOGGER.debug("SendInput %d event(s)", len(inputs))
    user32 = _get_user32()
    send_input = user32.SendInput
    send_input.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    send_input.restype = wintypes.UINT

    arr = (INPUT * len(inputs))(*inputs)
    sent = send_input(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        err = ctypes.get_last_error()
        LOGGER.warning("SendInput sent %d/%d events (last_error=%s)", sent, len(inputs), err)


# Shift/Ctrl/Alt (generic + left/right). Never the Windows key: a stray Win key-up is
# treated by Windows as a Win press, which turns following arrow keys into Win+Up/Down
# and resizes whatever window is in front.
_MODIFIER_VKS = (0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5)


def _held_modifiers() -> list[int]:
    user32 = _get_user32()
    get_state = user32.GetAsyncKeyState
    get_state.argtypes = [ctypes.c_int]
    get_state.restype = ctypes.c_short
    return [vk for vk in _MODIFIER_VKS if get_state(vk) & 0x8000]


def release_all_modifiers() -> None:
    """Send key-up only for Shift/Ctrl/Alt keys that are actually held down.

    Ignores the action deadline. Sending key-ups for keys that are not down is not
    harmless (a lone Alt key-up activates the menu bar), so check the real state first.
    """
    held = _held_modifiers()
    if held:
        LOGGER.warning("Releasing modifier keys still held after action: %s", [hex(v) for v in held])
        _send_inputs([_make_key_input(vk, key_up=True) for vk in held], enforce_deadline=False)


MOUSEEVENTF_MOVE = 0x0001


def nudge_input_for_foreground() -> None:
    """Send a zero-pixel relative mouse move (invisible) so this process counts as the
    source of the last input event, which Windows requires for SetForegroundWindow."""
    mi = MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_MOVE, time=0, dwExtraInfo=0)
    _send_inputs([INPUT(type=INPUT_MOUSE, union=_INPUT_UNION(mi=mi))], enforce_deadline=False)


def _make_key_input(vk: int, key_up: bool = False) -> INPUT:
    user32 = _get_user32()
    map_vk = user32.MapVirtualKeyW
    map_vk.argtypes = [wintypes.UINT, wintypes.UINT]
    map_vk.restype = wintypes.UINT
    scan = int(map_vk(vk, 0))

    flags = 0
    if vk in EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    if key_up:
        flags |= KEYEVENTF_KEYUP

    ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=ki))


def send_key_chord(
    chord: str,
    hold_s: float = 0.02,
    after_s: float = 0.06,
    expected_pid: int | None = None,
) -> None:
    """Send a single validated keyboard chord via Win32 SendInput."""
    modifiers, main_vk = parse_key_chord(chord)
    assert_foreground_pid(expected_pid)
    LOGGER.debug("key chord %r", chord)

    down_events = [_make_key_input(vk, key_up=False) for vk in modifiers]
    down_events.append(_make_key_input(main_vk, key_up=False))
    up_events = [_make_key_input(main_vk, key_up=True)]
    up_events.extend(_make_key_input(vk, key_up=True) for vk in reversed(modifiers))

    _send_inputs(down_events)
    try:
        if hold_s > 0:
            dsleep(hold_s)
    finally:
        _send_inputs(up_events, enforce_deadline=False)

    if after_s > 0:
        dsleep(after_s)


def send_keys(
    chords: list[str],
    delay_s: float = 0.06,
    expected_pid: int | None = None,
) -> None:
    """Validate all chords upfront, then send them sequentially."""
    if not isinstance(chords, list) or not chords:
        raise ValueError("keys must be a non-empty list of key chords.")
    # Validate all chords before sending any input so partial invalid sequences never fire.
    for chord in chords:
        parse_key_chord(chord)
    for chord in chords:
        send_key_chord(chord, after_s=delay_s, expected_pid=expected_pid)


def _pid_at_point(x: int, y: int) -> int | None:
    """PID of the top-level window under screen point (x, y)."""
    user32 = _get_user32()
    wfp = user32.WindowFromPoint
    wfp.argtypes = [wintypes.POINT]
    wfp.restype = wintypes.HWND
    get_anc = user32.GetAncestor
    get_anc.argtypes = [wintypes.HWND, wintypes.UINT]
    get_anc.restype = wintypes.HWND
    gwtpid = user32.GetWindowThreadProcessId
    gwtpid.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    gwtpid.restype = wintypes.DWORD
    hwnd = wfp(wintypes.POINT(x, y))
    if not hwnd:
        return None
    root = get_anc(hwnd, 2) or hwnd  # GA_ROOT
    pid = wintypes.DWORD(0)
    gwtpid(root, ctypes.byref(pid))
    return pid.value or None


def click_screen(
    x: int,
    y: int,
    after_s: float = 0.1,
    expected_pid: int | None = None,
) -> tuple[int, int]:
    """Move cursor to physical screen pixel `(x, y)` and left-click via SendInput."""
    ensure_dpi_aware()
    assert_foreground_pid(expected_pid)
    user32 = _get_user32()
    set_pos = user32.SetCursorPos
    set_pos.argtypes = [ctypes.c_int, ctypes.c_int]
    set_pos.restype = wintypes.BOOL

    ix, iy = int(round(x)), int(round(y))
    if expected_pid is not None:
        # Never click a point owned by another app (e.g. a window that moved in front).
        owner = _pid_at_point(ix, iy)
        if owner != expected_pid:
            raise RuntimeError(
                f"Click at ({ix}, {iy}) aborted: that point belongs to another app (pid {owner}), "
                "not TI-Nspire."
            )
    if not set_pos(ix, iy):
        raise RuntimeError(f"SetCursorPos({ix}, {iy}) failed (last_error={ctypes.get_last_error()}).")
    dsleep(0.02)

    down = INPUT(
        type=INPUT_MOUSE,
        union=_INPUT_UNION(mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0)),
    )
    up = INPUT(
        type=INPUT_MOUSE,
        union=_INPUT_UNION(mi=MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0)),
    )
    _send_inputs([down])
    try:
        dsleep(0.025)
    finally:
        # Always release the button, even past the deadline: a held button turns the
        # user's next mouse move into a drag/resize of whatever is underneath.
        _send_inputs([up], enforce_deadline=False)
    if after_s > 0:
        dsleep(after_s)
    return ix, iy


def compute_window_click_coords(
    win: WindowInfo,
    x: float,
    y: float,
    relative: bool = True,
) -> tuple[int, int]:
    """Compute physical screen `(px, py)` for a click targeting `win`.

    Args:
        win: Target window geometry.
        x, y: If `relative=True`, fractions in `[0.0, 1.0]` of `win.rect`.
              If `relative=False`, pixel offsets from `win.rect` top-left (matching screenshot space).
    """
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError(f"Click coordinates must be finite numbers, got ({x}, {y}).")

    left, top, right, bottom = win.rect
    width = right - left
    height = bottom - top
    if width <= 0 or height <= 0:
        raise ValueError(f"Window {win.title!r} has invalid dimensions ({width}x{height}).")

    if relative:
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            raise ValueError(f"Relative click coordinates must be within [0.0, 1.0], got ({x}, {y}).")
        sx = min(right - 1, left + int(round(x * (width - 1))))
        sy = min(bottom - 1, top + int(round(y * (height - 1))))
    else:
        if x < 0 or y < 0 or x > width or y > height:
            raise ValueError(
                f"Pixel click coordinates ({x}, {y}) out of window bounds ({width}x{height})."
            )
        sx = min(right - 1, left + int(round(x)))
        sy = min(bottom - 1, top + int(round(y)))
    return sx, sy


def click_window(
    win: WindowInfo,
    x: float,
    y: float,
    relative: bool = True,
    after_s: float = 0.1,
    expected_pid: int | None = None,
) -> tuple[int, int]:
    """Click inside `win` using relative fractions `[0..1]` or pixel offsets from top-left."""
    sx, sy = compute_window_click_coords(win, x, y, relative=relative)
    return click_screen(sx, sy, after_s=after_s, expected_pid=expected_pid)
