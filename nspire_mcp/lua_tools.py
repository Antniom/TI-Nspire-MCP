"""Lua syntax checking via lupa plus Lua 5.1 compatibility warnings for TI-Nspire.

TI-Nspire runs a Lua 5.1-based engine, whereas `lupa` embeds Lua 5.4 by default.
This module compiles scripts with Lua's `load(code, "=(nspire)", "t")` without
executing them, then runs a comment/string-aware scan for Lua 5.2–5.4 constructs
(`//`, `goto`, `&`, `|`, `~`, `<<`, `>>`, `utf8.`) that would fail on-device.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from lupa import LuaRuntime

LOGGER = logging.getLogger(__name__)

_LUA_LOCK = threading.Lock()
_LUA_RUNTIME: Any = None
_LUA_LOAD_CHECKER: Any = None

_ERROR_LINE_RE = re.compile(r":(\d+):")

# Lua 5.1 incompatibility patterns (applied to code with strings and comments masked out).
_GOTO_RE = re.compile(r"\bgoto\b|::\s*[A-Za-z_][A-Za-z0-9_]*\s*::")
_IDIV_RE = re.compile(r"//")
_SHL_RE = re.compile(r"<<")
_SHR_RE = re.compile(r">>")
_BIT_AND_RE = re.compile(r"&")
_BIT_OR_RE = re.compile(r"\|")
# Match `~` except when it is part of the valid Lua 5.1 not-equal operator `~=`.
_BIT_TILDE_RE = re.compile(r"~(?!=)")
_UTF8_RE = re.compile(r"\butf8\s*\.")


def _get_load_checker() -> Any:
    """Lazily initialize the thread-guarded Lua `load()` syntax-only checker."""
    global _LUA_RUNTIME, _LUA_LOAD_CHECKER
    if _LUA_LOAD_CHECKER is None:
        _LUA_RUNTIME = LuaRuntime(unpack_returned_tuples=True)
        # "t" mode forbids binary bytecode chunks; the returned function is never called.
        _LUA_LOAD_CHECKER = _LUA_RUNTIME.eval(
            """
            function(code)
                local fn, err = load(code, "=(nspire)", "t")
                if fn then
                    return true, ""
                else
                    return false, tostring(err)
                end
            end
            """
        )
    return _LUA_LOAD_CHECKER


def _match_long_bracket(code: str, pos: int) -> int | None:
    """If `code[pos:]` starts with `[=*[` return the number of `=` chars, else None."""
    n = len(code)
    if pos >= n or code[pos] != "[":
        return None
    j = pos + 1
    while j < n and code[j] == "=":
        j += 1
    if j < n and code[j] == "[":
        return j - pos - 1
    return None


def _strip_lua_strings_and_comments(code: str) -> str:
    """Replace Lua comments and string literals with spaces while preserving newlines.

    Normalizes CRLF/CR to LF first so escaped newlines (`\\\\\\r\\n`) and CR-only line
    endings cannot split strings/comments or shift compatibility warning line numbers.
    """
    code = code.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    i = 0
    n = len(code)

    while i < n:
        ch = code[i]

        # Comment: --[[ ... ]] or -- ...
        if ch == "-" and i + 1 < n and code[i + 1] == "-":
            eq_count = _match_long_bracket(code, i + 2)
            if eq_count is not None:
                close_seq = "]" + ("=" * eq_count) + "]"
                start_body = i + 2 + eq_count + 2
                end_idx = code.find(close_seq, start_body)
                stop = (end_idx + len(close_seq)) if end_idx != -1 else n
                for c in code[i:stop]:
                    out.append("\n" if c == "\n" else " ")
                i = stop
            else:
                nl = code.find("\n", i + 2)
                stop = nl if nl != -1 else n
                out.append(" " * (stop - i))
                i = stop
            continue

        # Long bracket string literal: [[ ... ]] or [=[ ... ]=]
        if ch == "[":
            eq_count = _match_long_bracket(code, i)
            if eq_count is not None:
                close_seq = "]" + ("=" * eq_count) + "]"
                start_body = i + eq_count + 2
                end_idx = code.find(close_seq, start_body)
                stop = (end_idx + len(close_seq)) if end_idx != -1 else n
                for c in code[i:stop]:
                    out.append("\n" if c == "\n" else " ")
                i = stop
                continue

        # Short string literal: "..." or '...'
        if ch in ('"', "'"):
            quote = ch
            out.append(" ")
            i += 1
            while i < n:
                c = code[i]
                if c == "\\":
                    out.append(" ")
                    if i + 1 < n:
                        out.append("\n" if code[i + 1] == "\n" else " ")
                        i += 2
                    else:
                        i += 1
                    continue
                if c == quote:
                    out.append(" ")
                    i += 1
                    break
                if c == "\n":
                    out.append("\n")
                    i += 1
                    break
                out.append(" ")
                i += 1
            continue

        out.append(ch)
        i += 1

    return "".join(out)


def scan_lua51_warnings(code: str) -> list[str]:
    """Scan Lua source for Lua 5.2–5.4 features that fail on TI-Nspire's Lua 5.1 runtime."""
    masked = _strip_lua_strings_and_comments(code)
    checks: list[tuple[re.Pattern[str], str]] = [
        (_IDIV_RE, "Integer division `//` is Lua 5.3+ and not supported in TI-Nspire Lua 5.1 (use math.floor(a / b))."),
        (_GOTO_RE, "`goto` / `::label::` is Lua 5.2+ and not supported in TI-Nspire Lua 5.1."),
        (_SHL_RE, "Bitwise shift `<<` is Lua 5.3+ and not supported in TI-Nspire Lua 5.1."),
        (_SHR_RE, "Bitwise shift `>>` is Lua 5.3+ and not supported in TI-Nspire Lua 5.1."),
        (_BIT_AND_RE, "Bitwise AND `&` is Lua 5.3+ and not supported in TI-Nspire Lua 5.1."),
        (_BIT_OR_RE, "Bitwise OR `|` is Lua 5.3+ and not supported in TI-Nspire Lua 5.1."),
        (_BIT_TILDE_RE, "Bitwise `~` (NOT/XOR) is Lua 5.3+ and not supported in TI-Nspire Lua 5.1 (only `~=` is valid)."),
        (_UTF8_RE, "The `utf8.` library is Lua 5.3+ and not available in TI-Nspire Lua 5.1."),
    ]

    warnings: list[str] = []
    lines = masked.splitlines()
    for pattern, message in checks:
        hit_lines: list[int] = []
        for lineno, line in enumerate(lines, start=1):
            if pattern.search(line):
                hit_lines.append(lineno)
        if hit_lines:
            if len(hit_lines) == 1:
                loc = f"line {hit_lines[0]}"
            else:
                preview = ", ".join(str(n) for n in hit_lines[:5])
                suffix = ", ..." if len(hit_lines) > 5 else ""
                loc = f"lines {preview}{suffix}"
            warnings.append(f"{loc}: {message}")
    return warnings


def check_lua_syntax(code: str) -> dict[str, Any]:
    """Check Lua syntax using lupa `load()` without executing the code.

    Returns:
        Dict with keys:
        - `ok`: bool
        - `error`: str (present when `ok` is False)
        - `line`: int (present when `ok` is False and a line number can be parsed)
        - `warnings`: list[str] (Lua 5.1 compatibility warnings; always present)
    """
    if not isinstance(code, str):
        return {"ok": False, "error": "code must be a string", "warnings": []}

    warnings = scan_lua51_warnings(code)

    with _LUA_LOCK:
        checker = _get_load_checker()
        ok, err_msg = checker(code)

    if ok:
        return {"ok": True, "warnings": warnings}

    error_text = str(err_msg).strip()
    result: dict[str, Any] = {"ok": False, "error": error_text, "warnings": warnings}
    match = _ERROR_LINE_RE.search(error_text)
    if match:
        result["line"] = int(match.group(1))
    return result
