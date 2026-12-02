"""Unit tests for `nspire_mcp.lua_tools` syntax checking and Lua 5.1 warning scan."""

from __future__ import annotations

from nspire_mcp.lua_tools import check_lua_syntax, scan_lua51_warnings


def test_valid_nspire_lua_passes_without_warnings() -> None:
    code = """
platform.apiLevel = "2.4"
local x = 10

function on.paint(gc)
    if x ~= 0 then
        gc:setColorRGB(0, 0, 0)
        gc:drawString("Hello // & | ~ << >> goto utf8.len", x, 20)
    end
end
"""
    result = check_lua_syntax(code)
    assert result["ok"] is True
    assert "error" not in result
    assert result["warnings"] == []


def test_syntax_error_reports_line_number() -> None:
    code = (
        "function on.paint(gc)\n"
        "    gc:drawString('hi', 10 20)\n"
        "end\n"
    )
    result = check_lua_syntax(code)
    assert result["ok"] is False
    assert "error" in result and result["error"]
    assert result.get("line") == 2


def test_check_syntax_never_executes_code() -> None:
    # An infinite loop or runtime error must NOT execute during syntax checking.
    code = """
while true do
    error("this must never execute")
end
"""
    result = check_lua_syntax(code)
    assert result["ok"] is True


def test_lua51_compatibility_warnings_detected() -> None:
    cases = [
        ("local a = 5 // 2", "//"),
        ("goto done\n::done::", "goto"),
        ("local a = 1 << 3", "<<"),
        ("local a = 8 >> 1", ">>"),
        ("local a = 7 & 3", "&"),
        ("local a = 4 | 1", "|"),
        ("local a = ~5", "~"),
        ("local a = 5 ~ 3", "~"),
        ("local n = utf8.len('abc')", "utf8."),
    ]
    for code, token in cases:
        res = check_lua_syntax(code)
        assert res["ok"] is True, f"Expected valid Lua 5.4 for {code!r}: {res}"
        assert any(token in w for w in res["warnings"]), (
            f"Expected warning mentioning {token!r} for {code!r}, got {res['warnings']}"
        )


def test_comments_and_strings_do_not_trigger_false_warnings() -> None:
    code = """
-- https://education.ti.com/docs // goto & | ~ << >> utf8.char
--[[
    multiline comment with // goto ::lbl:: & | ~ << >> utf8.len
]]
local s1 = "string with // & | ~ << >> goto utf8.codes"
local s2 = 'single quote // & | ~ << >> goto utf8.offset'
local s3 = [[
    long string // & | ~ << >> goto ::here:: utf8.len
]]
local s4 = [=[level-1 long string // & | ~ << >> goto utf8.len]=]
if s1 ~= s2 then
    return s3, s4
end
"""
    warnings = scan_lua51_warnings(code)
    assert warnings == []


def test_lua51_scanner_handles_crlf_and_cr_line_endings() -> None:
    # Escaped CRLF newline inside a short string must stay masked and not leak `//` or shift lines.
    safe_crlf = 'local s = "line1 \\\r\nline2 // & | ~ << >> goto"\r\nlocal x = 1\r\n'
    res_safe = check_lua_syntax(safe_crlf)
    assert res_safe["ok"] is True
    assert res_safe["warnings"] == []

    # Real Lua 5.3+ operator after CRLF string/comment must report the exact line number.
    bad_crlf = (
        "-- comment // ignored\r\n"
        'local s = "a \\\r\n'
        'b // still string"\r\n'
        "local q = 10 // 3\r\n"
    )
    warnings_crlf = scan_lua51_warnings(bad_crlf)
    assert len(warnings_crlf) == 1
    assert warnings_crlf[0].startswith("line 4:")
    assert "//" in warnings_crlf[0]

    # Standalone CR line comment must end at CR and not swallow the next line.
    bad_cr = "-- comment\rlocal q = 10 // 3"
    warnings_cr = scan_lua51_warnings(bad_cr)
    assert len(warnings_cr) == 1
    assert warnings_cr[0].startswith("line 2:")
    assert "//" in warnings_cr[0]
