"""Unit tests for the foreground PID focus guard in `gui/win.py`, `gui/input.py`, and `gui/nspire.py`."""

from __future__ import annotations

from contextlib import contextmanager
import sys
import types
from typing import Iterator

import pytest

import nspire_mcp.gui.input as input_mod
import nspire_mcp.gui.nspire as nspire_mod
import nspire_mcp.gui.win as win_mod
from nspire_mcp.gui.errors import FOCUS_LOST_ERROR, NspireError
from nspire_mcp.gui.win import WindowInfo


def _make_win(hwnd: int = 100, pid: int = 4242, title: str = "TI-Nspire") -> WindowInfo:
    return WindowInfo(
        hwnd=hwnd,
        title=title,
        class_name="SunAwtFrame",
        pid=pid,
        rect=(100, 100, 900, 700),
        client_rect=(100, 100, 900, 700),
        dpi=96,
    )


def _install_fake_win32(
    monkeypatch: pytest.MonkeyPatch,
    *,
    hwnd_to_tid_pid: dict[int, tuple[int, int]],
    fg_hwnd_box: list[int],
    on_set_foreground: object | None = None,
) -> dict[str, int]:
    """Install lightweight fake win32* modules into `sys.modules` for focus tests."""
    counts = {"set_fg": 0, "bring_top": 0}

    def set_foreground(hwnd: int) -> None:
        counts["set_fg"] += 1
        if callable(on_set_foreground):
            on_set_foreground(hwnd, counts["set_fg"])

    def bring_to_top(hwnd: int) -> None:
        counts["bring_top"] += 1

    fake_win32gui = types.SimpleNamespace(
        IsWindow=lambda h: h in hwnd_to_tid_pid,
        IsIconic=lambda h: False,
        ShowWindow=lambda h, cmd: True,
        GetForegroundWindow=lambda: fg_hwnd_box[0],
        BringWindowToTop=bring_to_top,
        SetForegroundWindow=set_foreground,
    )
    fake_win32process = types.SimpleNamespace(
        GetWindowThreadProcessId=lambda h: hwnd_to_tid_pid[h],
        AttachThreadInput=lambda t1, t2, attach: True,
    )
    fake_win32api = types.SimpleNamespace(GetCurrentThreadId=lambda: 9001)
    fake_win32con = types.SimpleNamespace(SW_RESTORE=9, SW_SHOW=5)

    monkeypatch.setitem(sys.modules, "win32gui", fake_win32gui)
    monkeypatch.setitem(sys.modules, "win32process", fake_win32process)
    monkeypatch.setitem(sys.modules, "win32api", fake_win32api)
    monkeypatch.setitem(sys.modules, "win32con", fake_win32con)
    monkeypatch.setattr(win_mod, "ensure_dpi_aware", lambda: None)
    monkeypatch.setattr(win_mod.time, "sleep", lambda _s: None)
    return counts


def test_focus_window_verifies_pid_and_retries_once(monkeypatch: pytest.MonkeyPatch) -> None:
    target_win = _make_win(hwnd=100, pid=4242)
    other_hwnd = 200
    fg = [other_hwnd]

    def switch_on_second_try(hwnd: int, attempt: int) -> None:
        if attempt == 1:
            # First attempt fails to steal foreground (another window keeps focus).
            fg[0] = other_hwnd
        else:
            # Retry succeeds.
            fg[0] = hwnd

    counts = _install_fake_win32(
        monkeypatch,
        hwnd_to_tid_pid={100: (10, 4242), 200: (20, 7777)},
        fg_hwnd_box=fg,
        on_set_foreground=switch_on_second_try,
    )
    monkeypatch.setattr(win_mod, "get_window_info", lambda h: target_win if h == 100 else None)

    info = win_mod.focus_window(100, settle_s=0.01)
    assert info == target_win
    assert counts["set_fg"] == 2


def test_focus_window_raises_runtime_error_when_other_window_keeps_focus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other_hwnd = 200
    fg = [other_hwnd]

    def fail_set_fg(_hwnd: int, _attempt: int) -> None:
        raise OSError("SetForegroundWindow rejected")

    counts = _install_fake_win32(
        monkeypatch,
        hwnd_to_tid_pid={100: (10, 4242), 200: (20, 7777)},
        fg_hwnd_box=fg,
        on_set_foreground=fail_set_fg,
    )
    monkeypatch.setattr(win_mod, "get_window_info", lambda h: _make_win(hwnd=h, pid=4242))

    with pytest.raises(RuntimeError) as exc_info:
        win_mod.focus_window(100, settle_s=0.01)

    assert str(exc_info.value) == (
        "Could not bring TI-Nspire to the foreground (another window has focus). No input was sent."
    )
    # Initial attempt + 1 retry = 2 total attempts.
    assert counts["set_fg"] == 2


def test_focus_window_accepts_same_pid_child_dialog(monkeypatch: pytest.MonkeyPatch) -> None:
    target_win = _make_win(hwnd=100, pid=4242)
    dialog_hwnd = 101
    fg = [200]

    def focus_shows_dialog(_hwnd: int, _attempt: int) -> None:
        # TI-Nspire owns a modal dialog (different hwnd, same pid).
        fg[0] = dialog_hwnd

    counts = _install_fake_win32(
        monkeypatch,
        hwnd_to_tid_pid={100: (10, 4242), 101: (10, 4242), 200: (20, 7777)},
        fg_hwnd_box=fg,
        on_set_foreground=focus_shows_dialog,
    )
    monkeypatch.setattr(win_mod, "get_window_info", lambda h: target_win if h == 100 else None)

    info = win_mod.focus_window(100, settle_s=0.01)
    assert info == target_win
    assert counts["set_fg"] == 1


def test_get_and_assert_foreground_pid_via_win32(monkeypatch: pytest.MonkeyPatch) -> None:
    fg = [100]
    _install_fake_win32(
        monkeypatch,
        hwnd_to_tid_pid={100: (10, 4242), 200: (20, 7777)},
        fg_hwnd_box=fg,
    )
    assert win_mod.get_foreground_pid() == 4242
    win_mod.assert_foreground_pid(4242)
    win_mod.assert_foreground_pid(None)

    fg[0] = 200
    assert win_mod.get_foreground_pid() == 7777
    with pytest.raises(NspireError) as exc_info:
        win_mod.assert_foreground_pid(4242)
    assert str(exc_info.value) == FOCUS_LOST_ERROR


def test_send_key_chord_aborts_without_sending_when_focus_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(win_mod, "get_foreground_pid", lambda: 9999)
    sent: list[object] = []
    monkeypatch.setattr(input_mod, "_send_inputs", lambda events, **_kw: sent.append(events))

    with pytest.raises(NspireError) as exc_info:
        input_mod.send_key_chord("ctrl+a", expected_pid=4242)

    assert str(exc_info.value) == FOCUS_LOST_ERROR
    assert sent == []


def test_send_keys_aborts_mid_sequence_when_user_switches_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pids = iter([4242, 9999])
    monkeypatch.setattr(win_mod, "get_foreground_pid", lambda: next(pids))
    monkeypatch.setattr(input_mod.time, "sleep", lambda _s: None)
    monkeypatch.setattr(input_mod, "_make_key_input", lambda vk, key_up=False: (vk, key_up))
    sent_batches: list[list[object]] = []
    monkeypatch.setattr(input_mod, "_send_inputs", lambda events, **_kw: sent_batches.append(list(events)))

    with pytest.raises(NspireError) as exc_info:
        input_mod.send_keys(["enter", "escape"], expected_pid=4242)

    assert str(exc_info.value) == FOCUS_LOST_ERROR
    # Only the first chord's down + up batches were sent; the second chord never fired.
    assert len(sent_batches) == 2


def test_click_helpers_abort_without_moving_or_clicking_when_focus_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(win_mod, "ensure_dpi_aware", lambda: None)
    monkeypatch.setattr(input_mod, "ensure_dpi_aware", lambda: None)
    monkeypatch.setattr(win_mod, "get_foreground_pid", lambda: 9999)

    def _fail_user32() -> object:
        raise AssertionError("SetCursorPos/user32 must not be touched when focus left TI-Nspire")

    monkeypatch.setattr(input_mod, "_get_user32", _fail_user32)
    monkeypatch.setattr(
        input_mod,
        "_send_inputs",
        lambda _events: (_ for _ in ()).throw(AssertionError("SendInput must not be called")),
    )

    with pytest.raises(NspireError) as exc1:
        input_mod.click_screen(250, 250, expected_pid=4242)
    assert str(exc1.value) == FOCUS_LOST_ERROR

    win = _make_win(hwnd=100, pid=4242)
    with pytest.raises(NspireError) as exc2:
        input_mod.click_window(win, 0.5, 0.5, relative=True, expected_pid=4242)
    assert str(exc2.value) == FOCUS_LOST_ERROR


def test_driver_paste_and_input_methods_abort_when_focus_leaves(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = _make_win(hwnd=100, pid=4242)
    driver = nspire_mod.NspireDriver()

    @contextmanager
    def fake_preserve_clipboard() -> Iterator[None]:
        yield

    monkeypatch.setattr(nspire_mod, "preserve_clipboard", fake_preserve_clipboard)
    monkeypatch.setattr(driver, "_resolve_target_window_unlocked", lambda _w: win)
    monkeypatch.setattr(nspire_mod, "focus_window", lambda _hwnd, settle_s=0.12: win)
    monkeypatch.setattr(win_mod, "get_foreground_pid", lambda: 8888)
    monkeypatch.setattr(input_mod, "ensure_dpi_aware", lambda: None)

    clipboard_writes: list[str] = []
    monkeypatch.setattr(nspire_mod, "set_clipboard_text", lambda text: clipboard_writes.append(text))
    sent_inputs: list[object] = []
    # Only count input that obeys the guard; deadline-exempt modifier key-ups (safety release
    # sent when every action ends) are allowed and ignored here.
    monkeypatch.setattr(
        input_mod,
        "_send_inputs",
        lambda events, enforce_deadline=True: sent_inputs.append(events) if enforce_deadline else None,
    )

    with pytest.raises(NspireError) as exc_paste:
        driver.paste_text("print('hi')")
    assert str(exc_paste.value) == FOCUS_LOST_ERROR
    assert clipboard_writes == []
    assert sent_inputs == []

    with pytest.raises(NspireError) as exc_keys:
        driver.send_keys(["enter"])
    assert str(exc_keys.value) == FOCUS_LOST_ERROR
    assert sent_inputs == []

    with pytest.raises(NspireError) as exc_click:
        driver.click(0.5, 0.5)
    assert str(exc_click.value) == FOCUS_LOST_ERROR
    assert sent_inputs == []
