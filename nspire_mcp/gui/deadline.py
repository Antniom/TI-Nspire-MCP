"""Per-action time limit for GUI operations.

Every public driver method runs inside `gui_action(name)`, which:
- acquires the global GUI lock with a timeout (never waits forever on another action),
- sets a thread-local deadline that `check_deadline()` / `dsleep()` enforce,
- on any exit path releases held modifier keys and logs duration and outcome.

Every SendInput call and every sleep/poll in the GUI package goes through
`check_deadline()` / `dsleep()`, so an action that overruns stops sending input.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import contextmanager
from typing import Iterator

from .errors import NspireError

LOGGER = logging.getLogger(__name__)

DEFAULT_ACTION_TIMEOUT_S = 15.0
LAUNCH_ACTION_TIMEOUT_S = 75.0

GUI_LOCK = threading.Lock()

_local = threading.local()


class ActionTimeoutError(NspireError):
    """Raised when a GUI action exceeds its time limit."""


def action_timeout_s() -> float:
    raw = os.environ.get("NSPIRE_MCP_ACTION_TIMEOUT_S", "").strip()
    if raw:
        try:
            value = float(raw)
            if value > 0:
                return value
        except ValueError:
            LOGGER.warning("Ignoring invalid NSPIRE_MCP_ACTION_TIMEOUT_S=%r", raw)
    return DEFAULT_ACTION_TIMEOUT_S


def _current() -> tuple[float, str, float] | None:
    return getattr(_local, "deadline", None)


def remaining() -> float | None:
    """Seconds left in the current action, or None when no action is active."""
    cur = _current()
    if cur is None:
        return None
    return cur[0] - time.monotonic()


def check_deadline() -> None:
    """Raise ActionTimeoutError if the current action has run out of time."""
    cur = _current()
    if cur is None:
        return
    deadline, name, limit = cur
    if time.monotonic() >= deadline:
        raise ActionTimeoutError(
            f"TI-Nspire action '{name}' timed out after {limit:g} s and was aborted; "
            "no further input was sent."
        )


def extend_deadline(seconds: float) -> None:
    """Give the current action at least `seconds` more (used only while launching the app)."""
    cur = _current()
    if cur is None:
        return
    deadline, name, limit = cur
    new_deadline = max(deadline, time.monotonic() + seconds)
    _local.deadline = (new_deadline, name, limit + (new_deadline - deadline))


def dsleep(seconds: float) -> None:
    """Deadline-aware sleep: never sleeps past the deadline, then checks it."""
    if seconds <= 0:
        check_deadline()
        return
    rem = remaining()
    if rem is not None and seconds >= rem:
        # The sleep would reach the deadline: sleep what is left, then time out.
        time.sleep(max(0.0, rem))
        _local.deadline = (time.monotonic(), *_current()[1:])
        check_deadline()
    time.sleep(seconds)
    check_deadline()


def _release_modifiers() -> None:
    try:
        from .input import release_all_modifiers

        release_all_modifiers()
    except Exception as exc:  # pragma: no cover - best effort
        LOGGER.warning("Could not release modifier keys: %s", exc)


@contextmanager
def gui_action(name: str, timeout_s: float | None = None) -> Iterator[None]:
    """Run a GUI action under GUI_LOCK with a hard cooperative time limit."""
    limit = float(timeout_s) if timeout_s is not None else action_timeout_s()
    if _current() is not None:
        # Nested call inside an existing action: share the outer deadline and lock.
        yield
        return

    start = time.monotonic()
    if not GUI_LOCK.acquire(timeout=limit):
        raise NspireError(
            f"Another TI-Nspire action is still running (waited {limit:g} s for '{name}'). Try again shortly."
        )
    _local.deadline = (time.monotonic() + limit, name, limit)
    outcome = "ok"
    LOGGER.info("GUI action start: %s (limit %.1fs)", name, limit)
    try:
        from .win import snapshot_top_windows

        windows_before = snapshot_top_windows()
    except Exception:
        windows_before = None
    try:
        yield
    except ActionTimeoutError as exc:
        outcome = f"timeout: {exc}"
        raise
    except BaseException as exc:
        outcome = f"error: {type(exc).__name__}: {str(exc)[:200]}"
        raise
    finally:
        _local.deadline = None
        _release_modifiers()
        if windows_before is not None:
            try:
                from .win import log_window_changes, snapshot_top_windows

                log_window_changes(windows_before, snapshot_top_windows(), name)
            except Exception:
                pass
        GUI_LOCK.release()
        level = logging.WARNING if outcome != "ok" else logging.INFO
        LOGGER.log(level, "GUI action end: %s -> %s in %.2fs", name, outcome, time.monotonic() - start)
