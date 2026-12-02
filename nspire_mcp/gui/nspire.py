"""High-level Windows GUI automation driver for TI-Nspire CX Student Software.

Follows the ground-truth behaviors established against the real Java Swing app:
- All text entry goes through CF_UNICODETEXT clipboard + Ctrl+V (never simulated typing).
- A single global `GUI_LOCK` serializes every GUI operation.
- Every GUI operation (except `status` / `dismiss_dialog`) ensures the app is running,
  focuses the target window, performs the action, and attaches a screenshot on failure.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any, Literal

from ..lua_tools import check_lua_syntax
from .capture import capture_window_png
from .clipboard import (
    get_clipboard_sequence_number,
    make_sentinel,
    preserve_clipboard,
    set_clipboard_text,
    wait_for_clipboard_change,
)
from .deadline import (
    GUI_LOCK,
    LAUNCH_ACTION_TIMEOUT_S,
    dsleep,
    extend_deadline,
    gui_action,
)
from .errors import NspireError
from .input import click_screen, click_window, parse_key_chord, send_key_chord, send_keys
from .win import (
    WindowInfo,
    assert_foreground_pid,
    ensure_dpi_aware,
    find_main_window,
    find_nspire_dialogs,
    find_script_editor_window,
    focus_window,
    get_foreground_window_info,
    get_system_dpi_scale,
    get_window_info,
    wait_for_window,
)

LOGGER = logging.getLogger(__name__)

# Single global lock serializing all GUI actions (one GUI operation at a time).

# Executable path (read-only installation directory â€” never modify).
DEFAULT_NSPIRE_EXE = Path(
    r"C:\Program Files\TI Education\TI-Nspire CX Student Software\TI-Nspire CX Student Software.exe"
)

# Timing constants (seconds)
LAUNCH_TIMEOUT_S = 60.0
POST_LAUNCH_SETTLE_S = 4.0
CALC_EVAL_WAIT_S = 1.0
SCRIPT_TITLE_DIALOG = "Script Title"
# Point inside the Calculator work area (fractions of the main window): right of the
# Documents Toolbox, low in the page where a new page is empty. Measured at 1268x923.
CALC_FOCUS_CLICK_REL = (0.64, 0.78)
# File Name text field of the Swing Open dialog, as fractions of the dialog window.
OPEN_DIALOG_FILENAME_REL = (0.57, 0.76)
SCRIPT_RUN_WAIT_S = 1.5
CLIPBOARD_POLL_TIMEOUT_S = 1.5

# Configurable 100%-DPI-normalised menu offsets relative to the main window client area.
# Menu bar order: File | Edit | View | Insert | Tools | Window | Help

# Script Editor pane click coordinates as fractions of the Script Editor window rect.
# Editor occupies top ~70%, Console occupies bottom ~15% just above the status bar.
EDITOR_CLICK_REL: tuple[float, float] = (0.50, 0.40)
CONSOLE_CLICK_REL: tuple[float, float] = (0.25, 0.88)

WindowTarget = Literal["main", "script_editor"]

# Patterns that indicate a Lua compile/runtime error in the Script Editor console output.
_LUA_ERROR_LINE_RE = re.compile(
    r"(?:^\s*\d+\s*:\s+.+|stack traceback:|syntax error|runtime error|"
    r"attempt to |expected near|bad argument #|^error\s*:)",
    re.IGNORECASE,
)


def _launch_outside_job_via_wmi(exe_path: Path) -> int | None:
    """Start `exe_path` with WMI Win32_Process.Create; return its pid, or None on failure.

    The process is created by the WMI service, so it is not in this server's job object and
    is not part of its process tree; it inherits the user's normal environment.
    """
    try:
        import pythoncom
        import win32com.client
    except Exception as exc:
        LOGGER.warning("WMI launch unavailable (pywin32 COM import failed): %s", exc)
        return None
    pythoncom.CoInitialize()
    try:
        wmi = win32com.client.GetObject(r"winmgmts:\\.\root\cimv2")
        process_class = wmi.Get("Win32_Process")
        startup = wmi.Get("Win32_ProcessStartup").SpawnInstance_()
        startup.ShowWindow = 1  # SW_SHOWNORMAL
        method = process_class.Methods_("Create")
        params = method.InParameters.SpawnInstance_()
        params.CommandLine = f'"{exe_path}"'
        params.CurrentDirectory = str(exe_path.parent)
        params.ProcessStartupInformation = startup
        out = process_class.ExecMethod_("Create", params)
        if int(out.ReturnValue) != 0:
            LOGGER.warning("WMI Win32_Process.Create returned %s", out.ReturnValue)
            return None
        return int(out.ProcessId)
    except Exception as exc:
        LOGGER.warning("WMI launch failed: %s", exc)
        return None
    finally:
        pythoncom.CoUninitialize()


def _full_user_environment() -> dict[str, str]:
    """The logged-in user's normal Windows environment.

    MCP clients start stdio servers with a stripped environment (no TEMP/TMP, LOCALAPPDATA,
    ProgramData, ...). TI-Nspire's bundled JVM dies during startup without them, so build
    the user's default environment block and overlay anything this process has.
    """
    env: dict[str, str] = {}
    try:
        import win32con
        import win32process  # noqa: F401  (ensures pywin32 is importable)
        import win32profile
        import win32security
        import win32api

        token = win32security.OpenProcessToken(
            win32api.GetCurrentProcess(), win32con.TOKEN_QUERY | win32con.TOKEN_DUPLICATE
        )
        env.update({str(k): str(v) for k, v in win32profile.CreateEnvironmentBlock(token, False).items()})
    except Exception as exc:
        LOGGER.warning("Could not build the user's default environment block: %s", exc)
    for key, value in os.environ.items():
        env.setdefault(key, value)
    for key in ("TEMP", "TMP"):
        if not env.get(key):
            env[key] = os.path.join(env.get("LOCALAPPDATA", os.path.expanduser(r"~\AppData\Local")), "Temp")
    return env


def validate_tns_path(path: str, *, must_exist: bool = False) -> Path:
    """Validate an absolute `.tns` document path."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("Document path must be a non-empty string.")
    p = Path(path.strip())
    if not p.is_absolute():
        raise ValueError(f"Document path must be an absolute path, got: {path!r}")
    if p.suffix.lower() != ".tns":
        raise ValueError(f"Document path must have a .tns extension, got: {path!r}")
    if must_exist and not p.is_file():
        raise FileNotFoundError(f"TI-Nspire document not found: {p}")
    return p


def diff_console(before: str, after: str) -> str:
    """Return only the newly appended tail of the Script Editor console."""
    norm_before = before.replace("\r\n", "\n").replace("\r", "\n")
    norm_after = after.replace("\r\n", "\n").replace("\r", "\n")

    if norm_after == norm_before:
        return ""
    if not norm_before:
        return norm_after.strip("\n")
    if norm_after.startswith(norm_before):
        return norm_after[len(norm_before) :].lstrip("\n").rstrip("\n")

    before_lines = norm_before.splitlines()
    after_lines = norm_after.splitlines()

    # Find longest common prefix of lines.
    common = 0
    limit = min(len(before_lines), len(after_lines))
    while common < limit and before_lines[common] == after_lines[common]:
        common += 1

    if common == len(before_lines):
        return "\n".join(after_lines[common:]).strip("\n")

    # Suffix/prefix overlap: handles scrollback truncation when old lines drop from the top.
    best_overlap = 0
    for overlap in range(limit, 0, -1):
        if before_lines[-overlap:] == after_lines[:overlap]:
            best_overlap = overlap
            break

    if best_overlap > 0 and best_overlap >= common:
        return "\n".join(after_lines[best_overlap:]).strip("\n")

    if common > 0:
        return "\n".join(after_lines[common:]).strip("\n")

    if len(after_lines) > len(before_lines):
        return "\n".join(after_lines[len(before_lines) :]).strip("\n")

    return norm_after.strip("\n")


def detect_lua_console_error(console_new: str) -> str | None:
    """Inspect new console lines and return the first error message if a Lua error occurred."""
    if not console_new or not console_new.strip():
        return None
    for raw_line in console_new.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if _LUA_ERROR_LINE_RE.search(line):
            return line
    return None


class NspireDriver:
    """Stateful Windows GUI driver for TI-Nspire CX Student Software."""

    def __init__(self, exe_path: Path | str | None = None) -> None:
        if exe_path is None:
            env_exe = os.environ.get("NSPIRE_EXE")
            exe_path = Path(env_exe) if env_exe else DEFAULT_NSPIRE_EXE
        self.exe_path = Path(exe_path)
        self._calculator_page_ready: bool = False
        self._last_main_hwnd: int | None = None
        self._own_script_editor_hwnd: int | None = None

    # ------------------------------------------------------------------
    # Internal unlocked helpers (caller MUST hold GUI_LOCK)
    # ------------------------------------------------------------------

    def _safe_capture(self, win: WindowInfo | None) -> bytes | None:
        """Best-effort diagnostic screenshot without raising."""
        if win is None:
            return None
        try:
            fresh = get_window_info(win.hwnd) or win
            return capture_window_png(fresh.rect)
        except Exception as exc:
            LOGGER.debug("Diagnostic screenshot failed: %s", exc)
            return None

    def _ensure_running_unlocked(self, timeout: float = LAUNCH_TIMEOUT_S) -> WindowInfo:
        ensure_dpi_aware()
        win = find_main_window()
        if win is not None:
            if self._last_main_hwnd != win.hwnd:
                self._calculator_page_ready = False
                self._last_main_hwnd = win.hwnd
            return win

        if not self.exe_path.is_file():
            raise NspireError(
                f"TI-Nspire executable not found at {self.exe_path}. "
                "Verify TI-Nspire CX Student Software is installed or set NSPIRE_EXE."
            )

        LOGGER.info("Launching TI-Nspire CX Student Software: %s", self.exe_path)
        # Starting the JVM app is slow; give this action room for the launch only.
        extend_deadline(timeout + POST_LAUNCH_SETTLE_S + 10.0)
        # Only permitted subprocess call in the package (per SPEC).
        # Redirect stdio to DEVNULL so TI-Nspire never inherits the MCP stdio pipes.
        # Launch fully detached: outside the MCP client's job object (which can kill the JVM
        # during startup or when the server exits) and with its own working directory.
        base_flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        popen_kwargs: dict[str, Any] = dict(
            cwd=str(self.exe_path.parent),
            env=_full_user_environment(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        # Go through `cmd /c start`, which exits at once: MCP clients kill the server's whole
        # process tree on shutdown, and an orphaned app is not part of that tree, so the
        # user's TI-Nspire (and their document) survives the MCP server closing.
        cmd = [
            os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "cmd.exe"),
            "/d", "/c", "start", "", str(self.exe_path),
        ]
        # Preferred: WMI creates the process from a system service, so it is outside the MCP
        # client's kill-on-close job and survives the server exiting.
        wmi_pid = _launch_outside_job_via_wmi(self.exe_path)
        if wmi_pid is not None:
            LOGGER.info("TI-Nspire launched via WMI outside the MCP job (pid %s)", wmi_pid)
        else:
            try:
                proc = subprocess.Popen(
                    cmd, creationflags=base_flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **popen_kwargs
                )
            except OSError as exc:
                LOGGER.warning("Launch with CREATE_BREAKAWAY_FROM_JOB failed (%s); retrying without it", exc)
                proc = subprocess.Popen(cmd, creationflags=base_flags, **popen_kwargs)
            LOGGER.warning(
                "TI-Nspire launched via cmd start (pid %s); it may close when the MCP server exits",
                proc.pid,
            )

        win = wait_for_window(find_main_window, timeout=timeout, poll_interval=0.35)
        if win is None:
            raise NspireError(
                f"Timed out after {timeout:.0f}s waiting for TI-Nspire main window to appear."
            )

        dsleep(POST_LAUNCH_SETTLE_S)
        fresh = get_window_info(win.hwnd) or win
        self._calculator_page_ready = False
        self._last_main_hwnd = fresh.hwnd
        return fresh

    def _resolve_target_window_unlocked(self, window: WindowTarget) -> WindowInfo:
        main = self._ensure_running_unlocked()
        if window == "main":
            return main
        if window == "script_editor":
            se = find_script_editor_window()
            if se is None:
                raise NspireError(
                    "Script Editor window is not open. Run nspire_run_lua_script first to open it.",
                    screenshot_png=self._safe_capture(main),
                )
            return se
        raise ValueError(f"Unknown window target {window!r}; expected 'main' or 'script_editor'.")

    def _paste_text_unlocked(
        self,
        text: str,
        select_all: bool = False,
        expected_pid: int | None = None,
    ) -> None:
        assert_foreground_pid(expected_pid)
        set_clipboard_text(text)
        if select_all:
            send_key_chord("ctrl+a", after_s=0.08, expected_pid=expected_pid)
        send_key_chord("ctrl+v", after_s=0.14, expected_pid=expected_pid)

    def _ensure_calculator_page_unlocked(self, main: WindowInfo) -> None:
        if self._calculator_page_ready:
            return
        focus_window(main.hwnd)
        pid = main.pid
        # Dismiss any already-open page chooser on a fresh document before pressing Ctrl+I.
        send_key_chord("escape", after_s=0.20, expected_pid=pid)
        # Ctrl+I opens the "add page" app chooser; pressing `1` inserts a Calculator page.
        send_key_chord("ctrl+i", after_s=0.8, expected_pid=pid)
        send_key_chord("1", after_s=1.5, expected_pid=pid)
        # Verified live: after inserting a page, keyboard focus stays on the page thumbnail
        # in the left Documents Toolbox, so the first paste is lost. Click the empty lower
        # part of the new (empty) Calculator page to put focus on its entry line.
        fresh = get_window_info(main.hwnd) or main
        click_window(fresh, *CALC_FOCUS_CLICK_REL, relative=True, after_s=0.3, expected_pid=pid)
        self._calculator_page_ready = True

    def _close_script_editor_unlocked(self, se_win: WindowInfo) -> None:
        """Close a Script Editor window with WM_CLOSE (no keystrokes). If TI-Nspire asks a
        question (e.g. unsaved script changes), stop and leave the decision to the user."""
        import win32con
        import win32gui

        LOGGER.info("Closing Script Editor window %s before opening a fresh script", se_win.hwnd)
        win32gui.PostMessage(se_win.hwnd, win32con.WM_CLOSE, 0, 0)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if find_script_editor_window() is None:
                if self._own_script_editor_hwnd == se_win.hwnd:
                    self._own_script_editor_hwnd = None
                return
            if find_nspire_dialogs(se_win.pid):
                break
            dsleep(0.1)
        raise NspireError(
            "An existing Script Editor window could not be closed automatically (TI-Nspire may be "
            "asking about unsaved script changes). Nothing was answered or typed. Ask the user to "
            "close the Script Editor window, then try again.",
            screenshot_png=self._safe_capture(se_win),
        )

    def _open_script_editor_unlocked(self, main: WindowInfo, title: str) -> WindowInfo:
        """Open Insert -> Script Editor -> Insert Script and complete the Script Title dialog.

        Keyboard path verified live: Alt, I opens Insert with its first item selected; Up
        wraps to the last item (Python), Up again selects Script Editor (counting Down from
        the top is wrong because the disabled "Image..." row is skipped). Right opens the
        submenu with "Insert Script" first; Enter opens the "Script Title" dialog.
        The title is only pasted once that exact dialog is confirmed open.
        """
        pid = main.pid
        LOGGER.info("Opening Script Editor via Insert menu (Alt, I, Up, Up, Right, Enter)")
        focus_window(main.hwnd)
        send_key_chord("alt", after_s=0.25, expected_pid=pid)
        send_key_chord("i", after_s=0.4, expected_pid=pid)
        send_key_chord("up", after_s=0.1, expected_pid=pid)
        send_key_chord("up", after_s=0.15, expected_pid=pid)
        send_key_chord("right", after_s=0.3, expected_pid=pid)
        send_key_chord("enter", after_s=0.2, expected_pid=pid)

        def _title_dialog() -> WindowInfo | None:
            for w in find_nspire_dialogs(pid):
                if w.title.strip() == SCRIPT_TITLE_DIALOG:
                    return w
            return None

        dialog = wait_for_window(_title_dialog, timeout=4.0, poll_interval=0.15)
        if dialog is None:
            # Never paste blind: close whatever menu/dialog is open and report.
            for _ in range(3):
                send_key_chord("escape", after_s=0.15, expected_pid=pid)
            raise NspireError(
                "Could not open Insert -> Script Editor -> Insert Script (the 'Script Title' "
                "dialog did not appear). Nothing was typed. Make sure no other TI-Nspire dialog "
                "is open and the document is not read-only.",
                screenshot_png=self._safe_capture(main),
            )

        focus_window(dialog.hwnd, settle_s=0.15)
        self._paste_text_unlocked(title, select_all=True, expected_pid=pid)
        send_key_chord("enter", after_s=0.3, expected_pid=pid)

        se = wait_for_window(find_script_editor_window, timeout=5.0, poll_interval=0.2)
        if se is None:
            raise NspireError(
                "The Script Title dialog was completed but no Script Editor window appeared.",
                screenshot_png=self._safe_capture(main),
            )
        return se

    def _has_open_dialog_unlocked(self, main: WindowInfo) -> bool:
        """Return True if TI-Nspire currently shows a modal dialog or another foreground window."""
        if find_nspire_dialogs(main.pid):
            return True
        fg = get_foreground_window_info()
        return fg is not None and fg.pid == main.pid and fg.hwnd != main.hwnd

    def _wait_for_dialog_state_unlocked(
        self,
        main: WindowInfo,
        *,
        want_open: bool,
        timeout: float = 2.0,
        poll_interval: float = 0.1,
    ) -> bool:
        """Wait until `_has_open_dialog_unlocked(main)` equals `want_open` or timeout expires."""
        deadline = time.monotonic() + timeout
        while True:
            if self._has_open_dialog_unlocked(main) is want_open:
                return True
            if time.monotonic() >= deadline:
                return False
            dsleep(poll_interval)

    def _read_console_unlocked(self, se_win: WindowInfo) -> str:
        """Click inside the Script Editor Console pane and copy all text via Ctrl+A, Ctrl+C."""
        fresh_se = focus_window(se_win.hwnd)
        pid = fresh_se.pid
        click_window(
            fresh_se,
            CONSOLE_CLICK_REL[0],
            CONSOLE_CLICK_REL[1],
            relative=True,
            after_s=0.15,
            expected_pid=pid,
        )

        sentinel = make_sentinel()
        assert_foreground_pid(pid)
        set_clipboard_text(sentinel)
        seq_before = get_clipboard_sequence_number()
        send_key_chord("ctrl+a", after_s=0.10, expected_pid=pid)
        send_key_chord("ctrl+c", after_s=0.05, expected_pid=pid)

        changed, text = wait_for_clipboard_change(
            sentinel,
            timeout=CLIPBOARD_POLL_TIMEOUT_S,
            seq_before=seq_before,
        )
        if not changed or text is None:
            # Empty console leaves clipboard untouched.
            return ""
        return text.replace("\r\n", "\n").replace("\r", "\n")

    # ------------------------------------------------------------------
    # Public thread-safe GUI operations
    # ------------------------------------------------------------------

    def launch(self) -> dict[str, Any]:
        """Launch TI-Nspire CX Student Software if not already running and return main window info."""
        with gui_action("launch", timeout_s=LAUNCH_ACTION_TIMEOUT_S):
            win = self._ensure_running_unlocked()
            return {
                "running": True,
                "title": win.title,
                "window": win.to_dict(),
            }

    def status(self) -> dict[str, Any]:
        """Inspect whether TI-Nspire is running, window titles/rects, and DPI scale (does not launch)."""
        with gui_action("status"):
            ensure_dpi_aware()
            main = find_main_window()
            se = find_script_editor_window()
            dialogs = find_nspire_dialogs(main.pid) if main is not None else []
            dpi_scale = main.dpi_scale if main is not None else get_system_dpi_scale()
            return {
                "running": main is not None,
                "dpi_scale": round(dpi_scale, 4),
                "main_window": main.to_dict() if main is not None else None,
                "script_editor_window": se.to_dict() if se is not None else None,
                "open_dialogs": [d.to_dict() for d in dialogs],
                "calculator_page_ready": self._calculator_page_ready if main is not None else False,
            }

    def screenshot(self, window: WindowTarget = "main") -> bytes:
        """Focus the requested TI-Nspire window and return a window-only PNG screenshot."""
        with gui_action("screenshot"):
            target = self._resolve_target_window_unlocked(window)
            fresh = focus_window(target.hwnd, settle_s=0.18)
            return capture_window_png(fresh.rect)

    def _copy_after_keys_unlocked(
        self, keys: list[str], pid: int, label: str, retry: bool = True
    ) -> tuple[bool, str | None]:
        """Send `keys`, then Ctrl+C, and wait for the clipboard to change.

        The Swing app can take well over half a second to publish a copy, so wait up to
        CLIPBOARD_POLL_TIMEOUT_S and, when `retry`, press Ctrl+C once more before giving up.
        """
        sentinel = make_sentinel()
        assert_foreground_pid(pid)
        set_clipboard_text(sentinel)
        seq = get_clipboard_sequence_number()
        for key in keys:
            send_key_chord(key, after_s=0.15, expected_pid=pid)
        attempts = 2 if retry else 1
        for attempt in range(attempts):
            send_key_chord("ctrl+c", after_s=0.05, expected_pid=pid)
            changed, copied = wait_for_clipboard_change(
                sentinel, timeout=CLIPBOARD_POLL_TIMEOUT_S, seq_before=seq
            )
            LOGGER.debug(
                "copy %s attempt %d: changed=%s seq_before=%s seq_now=%s text=%r",
                label, attempt + 1, changed, seq, get_clipboard_sequence_number(),
                (copied or "")[:80],
            )
            if changed:
                return changed, copied
        return False, None

    def calculate(self, expression: str, approximate: bool = False) -> dict[str, Any]:
        """Evaluate a numeric expression on a Calculator page (non-CAS edition).

        Returns `{ok, expression, result, approximate}` on success, or raises `NspireError`
        (with screenshot if copy failed) / returns `{ok: False, expression, error}` if
        Calculator reports `"Error: ..."`.
        """
        if not isinstance(expression, str) or not expression.strip():
            raise ValueError("expression must be a non-empty string.")

        expr = expression.strip()
        with gui_action("calculate"), preserve_clipboard():
            main = self._ensure_running_unlocked()
            pid = main.pid
            self._ensure_calculator_page_unlocked(main)
            focus_window(main.hwnd)

            # Select entry line, paste expression, and evaluate.
            send_key_chord("ctrl+a", after_s=0.08, expected_pid=pid)
            self._paste_text_unlocked(expr, select_all=False, expected_pid=pid)
            send_key_chord("ctrl+enter" if approximate else "enter", after_s=0.05, expected_pid=pid)
            dsleep(CALC_EVAL_WAIT_S)

            # Read the last result from history (Up selects it, Ctrl+C copies it as text).
            changed, copied = self._copy_after_keys_unlocked(["up"], pid, label="last result")

            if not changed or copied is None:
                # Nothing copied: TI-Nspire is showing a modal Error box inside its canvas
                # (verified live: "Error / Syntax" for `1/0+`, "Variable is not defined", ...).
                LOGGER.info("Calculator copy unchanged; dismissing modal Error dialog")
                send_key_chord("enter", after_s=0.5, expected_pid=pid)

                # A syntax error leaves the rejected expression on the entry line and adds
                # nothing to history; a math error adds an "Error: ..." history entry.
                entry_changed, entry_copied = self._copy_after_keys_unlocked(
                    ["ctrl+a"], pid, label="entry line"
                )
                if entry_changed and entry_copied and entry_copied.strip():
                    send_key_chord("ctrl+a", after_s=0.08, expected_pid=pid)
                    send_key_chord("backspace", after_s=0.08, expected_pid=pid)
                    return {
                        "ok": False,
                        "expression": expr,
                        "error": (
                            "Syntax error: TI-Nspire rejected the expression and did not evaluate it "
                            f"(entry line was {entry_copied.strip()!r})."
                        ),
                        "approximate": approximate,
                    }

                changed, copied = self._copy_after_keys_unlocked(["up"], pid, label="error result")

            # Return cursor to the entry line so the next evaluation starts cleanly.
            send_key_chord("down", after_s=0.08, expected_pid=pid)
            send_key_chord("end", after_s=0.08, expected_pid=pid)

            if not changed or copied is None:
                raise NspireError(
                    f"Could not read Calculator result for {expr!r} (clipboard did not update). "
                    "Ensure a Calculator page is active and no dialog is blocking input.",
                    screenshot_png=self._safe_capture(main),
                )

            result_text = copied.strip()
            # Math errors are stored in history as a quoted string, e.g. "Error: Variable is not defined".
            unquoted = result_text.strip('"').strip()
            if unquoted.lower().startswith("error:"):
                return {
                    "ok": False,
                    "expression": expr,
                    "error": unquoted,
                    "approximate": approximate,
                }
            if result_text.lower().startswith("error:") or result_text.lower().startswith("error "):
                return {
                    "ok": False,
                    "expression": expr,
                    "error": result_text,
                    "approximate": approximate,
                }

            return {
                "ok": True,
                "expression": expr,
                "result": result_text,
                "approximate": approximate,
            }

    def run_lua_script(
        self,
        code: str,
        title: str = "mcp_script",
        new_page: bool = False,
        skip_syntax_check: bool = False,
    ) -> tuple[dict[str, Any], bytes | None]:
        """Push a Lua script into the Script Editor, run it (Ctrl+S), read console diff,
        and capture a main-window screenshot.

        Returns `(result_dict, screenshot_png_bytes)`.
        """
        if not isinstance(code, str):
            raise ValueError("code must be a string.")

        warnings: list[str] = []
        if not skip_syntax_check:
            check = check_lua_syntax(code)
            warnings = check.get("warnings", [])
            if not check.get("ok"):
                err_payload: dict[str, Any] = {
                    "status": "error",
                    "console_new": "",
                    "error": f"Syntax check failed (not sent to TI-Nspire): {check.get('error', 'syntax error')}",
                }
                if "line" in check:
                    err_payload["line"] = check["line"]
                if warnings:
                    err_payload["warnings"] = warnings
                return err_payload, None

        with gui_action("run_lua_script"), preserve_clipboard():
            main = self._ensure_running_unlocked()
            se_win = find_script_editor_window()

            # Reuse only a Script Editor this server opened (it is known to hold our script).
            # One left over from the user or a previous session may be empty or hold
            # someone else's script, so close it (window close, no keystrokes) and start fresh.
            reusable = (
                se_win is not None
                and not new_page
                and se_win.hwnd == self._own_script_editor_hwnd
            )
            if se_win is not None and not reusable:
                self._close_script_editor_unlocked(se_win)
                se_win = None

            if se_win is None:
                se_win = self._open_script_editor_unlocked(
                    main,
                    title=(title or "").strip() or "mcp_script",
                )
                self._own_script_editor_hwnd = se_win.hwnd

            # Running/focusing a script switches the main document away from Calculator.
            self._calculator_page_ready = False

            console_before = self._read_console_unlocked(se_win)

            # Focus the code editor pane, replace all code, and execute via Ctrl+S ("Set Script").
            fresh_se = focus_window(se_win.hwnd)
            se_pid = fresh_se.pid
            click_window(
                fresh_se,
                EDITOR_CLICK_REL[0],
                EDITOR_CLICK_REL[1],
                relative=True,
                after_s=0.15,
                expected_pid=se_pid,
            )
            if code:
                self._paste_text_unlocked(code, select_all=True, expected_pid=se_pid)
            else:
                send_key_chord("ctrl+a", after_s=0.08, expected_pid=se_pid)
                send_key_chord("backspace", after_s=0.08, expected_pid=se_pid)
            send_key_chord("ctrl+s", after_s=0.15, expected_pid=se_pid)

            # Switch the main document to this script's page via Script Editor File -> Focus Script:
            # Alt+F opens File menu with 'Close' highlighted; Down x3 -> Enter selects 'Focus Script'.
            send_key_chord("alt+f", after_s=0.25, expected_pid=se_pid)
            for _ in range(3):
                send_key_chord("down", after_s=0.06, expected_pid=se_pid)
            send_key_chord("enter", after_s=0.15, expected_pid=se_pid)

            dsleep(SCRIPT_RUN_WAIT_S)

            console_after = self._read_console_unlocked(fresh_se)
            console_new = diff_console(console_before, console_after)
            err_line = detect_lua_console_error(console_new)

            # Focus main window to capture the rendered Lua page.
            fresh_main = focus_window(main.hwnd, settle_s=0.25)
            png_bytes = self._safe_capture(fresh_main)

            payload: dict[str, Any] = {
                "status": "error" if err_line else "running",
                "console_new": console_new,
            }
            if err_line:
                payload["error"] = err_line
            if warnings:
                payload["warnings"] = warnings
            return payload, png_bytes

    def get_script_source(self) -> dict[str, Any]:
        """Open the shown page's script in the Script Editor (Edit Script), copy it, close."""
        with gui_action("get_script_source"), preserve_clipboard():
            main = self._ensure_running_unlocked()
            pid = main.pid
            existing = find_script_editor_window()
            if existing is not None:
                self._close_script_editor_unlocked(existing)
            focus_window(main.hwnd)
            # Insert menu -> Script Editor (2nd from bottom; disabled Image row is skipped)
            # -> submenu -> Edit Script (2nd item). Verified live.
            for chord in ("alt", "i", "up", "up", "right", "down", "enter"):
                send_key_chord(chord, after_s=0.2, expected_pid=pid)
            se_win = None
            wait_until = time.monotonic() + 5.0
            while time.monotonic() < wait_until:
                se_win = find_script_editor_window()
                if se_win is not None:
                    break
                dsleep(0.15)
            if se_win is None:
                for _ in range(3):
                    send_key_chord("escape", after_s=0.1, expected_pid=pid)
                raise NspireError(
                    "The Script Editor did not open (the shown page may not hold a Lua script).",
                    screenshot_png=self._safe_capture(get_window_info(main.hwnd) or main),
                )
            self._calculator_page_ready = False
            dsleep(0.6)
            fresh_se = focus_window(se_win.hwnd)
            click_window(
                fresh_se, EDITOR_CLICK_REL[0], EDITOR_CLICK_REL[1],
                relative=True, after_s=0.15, expected_pid=fresh_se.pid,
            )
            ok, source = self._copy_after_keys_unlocked(["ctrl+a"], fresh_se.pid, "script source")
            send_key_chord("ctrl+home", after_s=0.05, expected_pid=fresh_se.pid)
            self._close_script_editor_unlocked(fresh_se)
            if not ok or source is None:
                raise NspireError("Could not copy the script source from the Script Editor.")
            source = source.replace("\r\n", "\n")
            return {"source": source, "lines": source.count("\n") + 1}

    def get_console(self) -> str:
        """Read the full text of the Script Editor Console pane."""
        with gui_action("get_console"), preserve_clipboard():
            se_win = self._resolve_target_window_unlocked("script_editor")
            return self._read_console_unlocked(se_win)

    def send_keys(self, keys: list[str], window: WindowTarget = "main") -> dict[str, Any]:
        """Send validated key chords to the specified TI-Nspire window."""
        # Validate upfront before acquiring lock or stealing focus.
        if not isinstance(keys, list) or not keys:
            raise ValueError("keys must be a non-empty list of key chord strings.")
        for chord in keys:
            parse_key_chord(chord)

        with gui_action("send_keys"):
            target = self._resolve_target_window_unlocked(window)
            focus_window(target.hwnd)
            send_keys(keys, expected_pid=target.pid)
            return {"sent": keys, "window": window, "title": target.title}

    def paste_text(self, text: str, window: WindowTarget = "main") -> dict[str, Any]:
        """Paste Unicode text via the clipboard (Ctrl+V) into the focused control of `window`."""
        if not isinstance(text, str):
            raise ValueError("text must be a string.")
        with gui_action("paste_text"), preserve_clipboard():
            target = self._resolve_target_window_unlocked(window)
            focus_window(target.hwnd)
            self._paste_text_unlocked(text, select_all=False, expected_pid=target.pid)
            return {"pasted_chars": len(text), "window": window, "title": target.title}

    def click(
        self,
        x: float,
        y: float,
        window: WindowTarget = "main",
        relative: bool = True,
    ) -> dict[str, Any]:
        """Click inside `window` at relative fractions [0..1] or pixel offsets from top-left."""
        with gui_action("click"):
            target = self._resolve_target_window_unlocked(window)
            fresh = focus_window(target.hwnd)
            sx, sy = click_window(fresh, x, y, relative=relative, expected_pid=fresh.pid)
            return {
                "clicked_screen": {"x": sx, "y": sy},
                "window": window,
                "relative": relative,
                "title": fresh.title,
            }

    def save_document(self, path: str) -> dict[str, Any]:
        """Save the active TI-Nspire document to an absolute `.tns` path via Ctrl+S."""
        target_path = validate_tns_path(path, must_exist=False)
        if not target_path.parent.is_dir():
            raise ValueError(f"Parent directory does not exist: {target_path.parent}")

        existed_before = target_path.exists()
        prev_mtime_ns = target_path.stat().st_mtime_ns if existed_before else None

        with gui_action("save_document"), preserve_clipboard():
            main = self._ensure_running_unlocked()
            pid = main.pid
            focus_window(main.hwnd)

            send_key_chord("ctrl+s", after_s=0.20, expected_pid=pid)

            # Wait briefly for a Save As dialog, or for an in-place save to update target_path.
            dialog_opened = False
            saved_in_place = False
            detect_deadline = time.monotonic() + 1.5
            while time.monotonic() < detect_deadline:
                if self._has_open_dialog_unlocked(main):
                    dialog_opened = True
                    break
                if existed_before and target_path.is_file() and target_path.stat().st_mtime_ns != prev_mtime_ns:
                    saved_in_place = True
                    break
                dsleep(0.1)

            if saved_in_place:
                fresh_main = get_window_info(main.hwnd) or main
                return {
                    "saved": True,
                    "path": str(target_path),
                    "main_title": fresh_main.title,
                }

            if not dialog_opened:
                fresh_main = get_window_info(main.hwnd) or main
                raise NspireError(
                    f"Save As dialog did not appear after Ctrl+S for {target_path}. "
                    "Note: if the document was already saved under another filename, Ctrl+S saves "
                    "in place without opening Save As. Aborted before pasting path to avoid "
                    "modifying the active document.",
                    screenshot_png=self._safe_capture(fresh_main),
                )

            # Paste target path into the Swing Save As file chooser filename field and press Enter.
            self._paste_text_unlocked(str(target_path), select_all=True, expected_pid=pid)
            send_key_chord("enter", after_s=0.65, expected_pid=pid)

            # Handle "replace existing file?" confirmation dialog only if a dialog is actually open.
            if self._has_open_dialog_unlocked(main):
                send_key_chord("enter", after_s=0.65, expected_pid=pid)

            # Wait briefly for file to appear or update on disk.
            deadline = time.monotonic() + 3.0
            saved = False
            while time.monotonic() < deadline:
                if target_path.is_file():
                    if not existed_before or target_path.stat().st_mtime_ns != prev_mtime_ns:
                        saved = True
                        break
                dsleep(0.2)

            fresh_main = get_window_info(main.hwnd) or main
            if not saved:
                raise NspireError(
                    f"Save to {target_path} could not be confirmed on disk. "
                    "Note: if the document was already named on disk, Ctrl+S saves in place "
                    "without opening a Save As dialog. Inspect the attached screenshot.",
                    screenshot_png=self._safe_capture(fresh_main),
                )

            return {
                "saved": True,
                "path": str(target_path),
                "main_title": fresh_main.title,
            }

    def open_document(self, path: str) -> dict[str, Any]:
        """Open an existing `.tns` document via Ctrl+O + clipboard path paste + Enter."""
        # TODO: verify whether TI-Nspire CX Student Software.exe accepts a .tns path as a command-line argument.
        target_path = validate_tns_path(path, must_exist=True)

        with gui_action("open_document"), preserve_clipboard():
            main = self._ensure_running_unlocked()
            pid = main.pid
            focus_window(main.hwnd)

            send_key_chord("ctrl+o", after_s=0.20, expected_pid=pid)
            if not self._wait_for_dialog_state_unlocked(main, want_open=True, timeout=2.0):
                fresh_main = get_window_info(main.hwnd) or main
                raise NspireError(
                    f"Open dialog did not appear after Ctrl+O for {target_path}. "
                    "Aborted before pasting path to avoid modifying the active document.",
                    screenshot_png=self._safe_capture(fresh_main),
                )

            # The Swing file chooser opens with focus on the "Look In" combo, so a paste
            # goes nowhere. Click the File Name field (fixed position near the dialog
            # bottom), paste, and confirm the field holds the path before pressing Enter.
            dialog = next(
                (d for d in find_nspire_dialogs(pid) if d.title.strip() == "Open"),
                None,
            )
            if dialog is None:
                fresh_main = get_window_info(main.hwnd) or main
                raise NspireError(
                    "A dialog appeared after Ctrl+O but it is not TI-Nspire's Open dialog. "
                    "Nothing was typed.",
                    screenshot_png=self._safe_capture(fresh_main),
                )
            dialog = focus_window(dialog.hwnd, settle_s=0.15)
            click_window(dialog, *OPEN_DIALOG_FILENAME_REL, relative=True, expected_pid=pid)
            dsleep(0.15)
            self._paste_text_unlocked(str(target_path), select_all=True, expected_pid=pid)
            ok, field = self._copy_after_keys_unlocked(["ctrl+a"], pid, "open dialog file name")
            if not ok or (field or "").strip() != str(target_path):
                send_key_chord("escape", after_s=0.3, expected_pid=pid)
                fresh_main = get_window_info(main.hwnd) or main
                raise NspireError(
                    "Could not place the path in the Open dialog's File Name field "
                    f"(field read back {field!r}); the dialog was cancelled.",
                    screenshot_png=self._safe_capture(fresh_main),
                )
            send_key_chord("enter", after_s=0.50, expected_pid=pid)

            if not self._wait_for_dialog_state_unlocked(main, want_open=False, timeout=4.0):
                fresh_main = get_window_info(main.hwnd) or main
                raise NspireError(
                    f"Open dialog or error popup remained open after attempting to open {target_path}. "
                    "Inspect the attached screenshot.",
                    screenshot_png=self._safe_capture(fresh_main),
                )

            dsleep(0.5)
            self._calculator_page_ready = False
            fresh_main = get_window_info(main.hwnd) or main
            return {
                "opened": True,
                "path": str(target_path),
                "main_title": fresh_main.title,
            }

    def dismiss_dialog(self) -> dict[str, Any]:
        """Best-effort dismiss a foreground TI-Nspire modal dialog via Enter/Escape."""
        with gui_action("dismiss_dialog"):
            ensure_dpi_aware()
            main = find_main_window()
            if main is None:
                return {"dismissed": False, "detail": "TI-Nspire is not running."}

            pid = main.pid
            dialogs_before = find_nspire_dialogs(pid)
            fg = get_foreground_window_info()

            if dialogs_before:
                focus_window(dialogs_before[0].hwnd, settle_s=0.1)
            elif fg is None or fg.pid != pid:
                focus_window(main.hwnd, settle_s=0.1)

            sent: list[str] = ["enter"]
            send_key_chord("enter", after_s=0.35, expected_pid=pid)

            dialogs_mid = find_nspire_dialogs(pid)
            if dialogs_mid:
                focus_window(dialogs_mid[0].hwnd, settle_s=0.08)
                send_key_chord("escape", after_s=0.35, expected_pid=pid)
                sent.append("escape")

            dialogs_after = find_nspire_dialogs(pid)
            return {
                "dismissed": len(dialogs_after) < len(dialogs_before) or len(dialogs_before) == 0,
                "keys_sent": sent,
                "dialogs_before": [d.title for d in dialogs_before],
                "dialogs_remaining": [d.title for d in dialogs_after],
            }


_DRIVER_LOCK = threading.Lock()
_DEFAULT_DRIVER: NspireDriver | None = None


def get_driver() -> NspireDriver:
    """Return the process-wide singleton `NspireDriver` instance."""
    global _DEFAULT_DRIVER
    with _DRIVER_LOCK:
        if _DEFAULT_DRIVER is None:
            _DEFAULT_DRIVER = NspireDriver()
        return _DEFAULT_DRIVER
