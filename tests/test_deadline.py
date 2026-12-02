"""Tests for the per-action GUI time limit and file logging."""

from __future__ import annotations

import logging
import threading
import time

import pytest

from nspire_mcp import __main__ as entry
from nspire_mcp.gui import deadline as dl
from nspire_mcp.gui import input as gin


@pytest.fixture
def sent(monkeypatch):
    """Capture SendInput batches instead of touching the real keyboard."""
    calls: list[tuple[int, bool]] = []

    def fake_send(inputs, enforce_deadline=True):
        if enforce_deadline:
            dl.check_deadline()
        calls.append((len(inputs), enforce_deadline))

    monkeypatch.setattr(gin, "_send_inputs", fake_send)
    monkeypatch.setattr(gin, "assert_foreground_pid", lambda pid: None)
    # Pretend Ctrl is still physically held when actions end.
    monkeypatch.setattr(gin, "_held_modifiers", lambda: [0x11])
    return calls


def test_expired_deadline_blocks_input(sent):
    with pytest.raises(dl.ActionTimeoutError, match="timed out"):
        with dl.gui_action("t", timeout_s=0.05):
            time.sleep(0.08)
            gin.send_key_chord("ctrl+a", after_s=0)
    # Only the modifier release from gui_action's cleanup went out (deadline-exempt).
    assert sent == [(1, False)]


def test_key_up_sent_even_if_deadline_hits_mid_chord(sent):
    with pytest.raises(dl.ActionTimeoutError):
        with dl.gui_action("t", timeout_s=0.05):
            gin.send_key_chord("ctrl+a", hold_s=0.2, after_s=0)
    # down (enforced), up (exempt), modifier release (exempt)
    assert sent[0][1] is True
    assert sent[1] == (2, False)
    assert sent[-1] == (1, False)


def test_dsleep_never_overruns_deadline():
    start = time.monotonic()
    with pytest.raises(dl.ActionTimeoutError):
        with dl.gui_action("t", timeout_s=0.1):
            dl.dsleep(5.0)
    assert time.monotonic() - start < 1.0


def test_dsleep_without_action_is_plain_sleep():
    dl.dsleep(0.01)  # no deadline active -> no error


def test_extend_deadline_allows_launch():
    with dl.gui_action("t", timeout_s=0.05):
        dl.extend_deadline(1.0)
        dl.dsleep(0.1)
        assert dl.remaining() > 0.5


def test_lock_timeout_message(sent):
    hold = threading.Event()
    release = threading.Event()

    def holder():
        with dl.gui_action("holder", timeout_s=5):
            hold.set()
            release.wait(2)

    t = threading.Thread(target=holder)
    t.start()
    hold.wait(2)
    try:
        with pytest.raises(dl.NspireError, match="Another TI-Nspire action is still running"):
            with dl.gui_action("second", timeout_s=0.1):
                pass
    finally:
        release.set()
        t.join()
    assert not dl.GUI_LOCK.locked()


def test_lock_released_after_error(sent):
    with pytest.raises(ValueError):
        with dl.gui_action("t", timeout_s=1):
            raise ValueError("boom")
    assert not dl.GUI_LOCK.locked()


def test_env_timeout(monkeypatch):
    monkeypatch.setenv("NSPIRE_MCP_ACTION_TIMEOUT_S", "7.5")
    assert dl.action_timeout_s() == 7.5
    monkeypatch.setenv("NSPIRE_MCP_ACTION_TIMEOUT_S", "junk")
    assert dl.action_timeout_s() == dl.DEFAULT_ACTION_TIMEOUT_S


def test_log_file_created(tmp_path, monkeypatch):
    monkeypatch.setenv("NSPIRE_MCP_LOG_DIR", str(tmp_path))
    root = logging.getLogger()
    saved = list(root.handlers), root.level
    try:
        path = entry.configure_logging()
        logging.getLogger("nspire_mcp.test").debug("hello-log")
        for h in root.handlers:
            h.flush()
        assert path == tmp_path / "nspire_mcp.log"
        assert "hello-log" in path.read_text(encoding="utf-8")
    finally:
        for h in list(root.handlers):
            root.removeHandler(h)
            h.close()
        for h in saved[0]:
            root.addHandler(h)
        root.setLevel(saved[1])


def test_no_release_when_nothing_held(monkeypatch):
    calls = []
    monkeypatch.setattr(gin, "_send_inputs", lambda inputs, enforce_deadline=True: calls.append(len(inputs)))
    monkeypatch.setattr(gin, "_held_modifiers", lambda: [])
    gin.release_all_modifiers()
    assert calls == []


def test_windows_key_never_released_or_allowed():
    assert 0x5B not in gin._MODIFIER_VKS and 0x5C not in gin._MODIFIER_VKS
    with pytest.raises(ValueError):
        gin.parse_key_chord("win+up")
