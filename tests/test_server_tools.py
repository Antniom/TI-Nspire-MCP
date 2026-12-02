"""Non-GUI unit tests verifying MCP server registrations, schemas, resources, prompts,
and pure-logic GUI helpers."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from nspire_mcp.docs_index import DocsIndex
from nspire_mcp.gui.input import compute_window_click_coords, parse_key_chord
from nspire_mcp.gui.nspire import detect_lua_console_error, diff_console, validate_tns_path
from nspire_mcp.gui.win import WindowInfo
from nspire_mcp.server import create_server


EXPECTED_TOOLS: dict[str, set[str]] = {
    "lua_api_search": {"query", "limit"},
    "lua_api_get_section": {"id", "max_chars"},
    "lua_api_list_sections": {"prefix"},
    "lua_check_syntax": {"code"},
    "nspire_launch": set(),
    "nspire_status": set(),
    "nspire_screenshot": {"window"},
    "nspire_calculate": {"expression", "approximate"},
    "nspire_run_lua_script": {"code", "title", "new_page", "skip_syntax_check"},
    "nspire_get_console": set(),
    "nspire_get_script_source": set(),
    "nspire_send_keys": {"keys", "window"},
    "nspire_paste_text": {"text", "window"},
    "nspire_click": {"x", "y", "window", "relative"},
    "nspire_save_document": {"path"},
    "nspire_open_document": {"path"},
    "nspire_dismiss_dialog": set(),
}


def _make_fixture_docs(tmp_path: Path) -> DocsIndex:
    sections = [
        {
            "id": "api/2d-editor-library/setexpression",
            "title": "3.16 setExpression",
            "path": ["Chapter 3 2D Editor Library", "3.16 setExpression"],
            "doc": "api",
            "page_start": 25,
            "page_end": 25,
            "text": "Sets the 2D math expression.",
        }
    ]
    p = tmp_path / "sections.json"
    p.write_text(json.dumps(sections), encoding="utf-8")
    return DocsIndex(p)


def test_all_tools_registered_with_expected_schemas(tmp_path: Path) -> None:
    server = create_server(docs_index=_make_fixture_docs(tmp_path))
    tools = asyncio.run(server.list_tools())
    by_name = {t.name: t for t in tools}

    assert set(by_name.keys()) == set(EXPECTED_TOOLS.keys())

    for name, expected_params in EXPECTED_TOOLS.items():
        tool = by_name[name]
        assert tool.description and len(tool.description) > 20, f"Tool {name} needs an LLM description"
        schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", {})
        props = set(schema.get("properties", {}).keys())
        assert props == expected_params, f"Tool {name} params mismatch: {props} != {expected_params}"


def test_resources_and_prompt_registered(tmp_path: Path) -> None:
    server = create_server(docs_index=_make_fixture_docs(tmp_path))

    resources = asyncio.run(server.list_resources())
    resource_uris = {str(r.uri) for r in resources}
    assert "nspire://lua-api/toc" in resource_uris

    templates = asyncio.run(server.list_resource_templates())
    template_uris = {t.uri_template for t in templates}
    assert "nspire://lua-api/section/{+id}" in template_uris

    # Reading both static TOC and multi-segment section template works end-to-end.
    toc_contents = list(asyncio.run(server.read_resource("nspire://lua-api/toc")))
    assert toc_contents
    assert "api/2d-editor-library/setexpression" in str(toc_contents[0].content)

    sec_contents = list(
        asyncio.run(server.read_resource("nspire://lua-api/section/api/2d-editor-library/setexpression"))
    )
    assert sec_contents
    assert "3.16 setExpression" in str(sec_contents[0].content)

    # Prompt registration and rendering.
    prompts = asyncio.run(server.list_prompts())
    prompt_names = {p.name for p in prompts}
    assert "write_nspire_lua_script" in prompt_names

    prompt_res = asyncio.run(server.get_prompt("write_nspire_lua_script", {"goal": "bouncing ball"}))
    rendered_text = " ".join(getattr(m.content, "text", str(m.content)) for m in prompt_res.messages)
    for required_phrase in (
        "bouncing ball",
        "on.paint",
        "platform.window:invalidate()",
        "timer",
        "lua_api_search",
        "nspire_run_lua_script",
        "nspire_screenshot",
        "var.store",
    ):
        assert required_phrase in rendered_text


def test_non_gui_tool_calls_via_server(tmp_path: Path) -> None:
    server = create_server(docs_index=_make_fixture_docs(tmp_path))

    syn_res = asyncio.run(server.call_tool("lua_check_syntax", {"code": "local x = 1 + 2"}))
    assert not syn_res.is_error
    payload = json.loads(syn_res.content[0].text)
    assert payload["ok"] is True

    search_res = asyncio.run(server.call_tool("lua_api_search", {"query": "setExpression"}))
    assert not search_res.is_error
    hits = json.loads(search_res.content[0].text)
    assert hits and hits[0]["id"] == "api/2d-editor-library/setexpression"

    # Missing docs index produces clear build_docs.py error without crashing.
    missing_server = create_server(docs_index=DocsIndex(tmp_path / "missing.json"))
    miss_res = asyncio.run(missing_server.call_tool("lua_api_search", {"query": "drawString"}))
    assert miss_res.is_error is True
    assert "build_docs.py" in miss_res.content[0].text


def test_key_chord_validation_rejects_arbitrary_text() -> None:
    mods, vk = parse_key_chord("ctrl+i")
    assert mods == [0x11]
    assert vk == ord("I")

    assert parse_key_chord("enter") == ([], 0x0D)
    assert parse_key_chord("1") == ([], ord("1"))
    assert parse_key_chord("ctrl+shift+s")[1] == ord("S")

    for bad in ("", "hello", "=", "a+b", "ctrl+", "ctrl+ctrl", "ç", "3+4"):
        with pytest.raises(ValueError):
            parse_key_chord(bad)


def test_compute_window_click_coords_bounds_and_clamping() -> None:
    win = WindowInfo(
        hwnd=1,
        title="TI-Nspire",
        class_name="SunAwtFrame",
        pid=1234,
        rect=(100, 200, 500, 400),
        client_rect=(100, 200, 500, 400),
        dpi=96,
    )
    assert compute_window_click_coords(win, 0.0, 0.0, relative=True) == (100, 200)
    assert compute_window_click_coords(win, 1.0, 1.0, relative=True) == (499, 399)
    assert compute_window_click_coords(win, 400, 200, relative=False) == (499, 399)

    with pytest.raises(ValueError):
        compute_window_click_coords(win, float("nan"), 10, relative=False)


def test_console_diff_and_error_detection() -> None:
    before = "line 1\r\nline 2"
    after = "line 1\r\nline 2\r\nhello world\r\n2: ')' expected near '20'"
    diff = diff_console(before, after)
    assert diff == "hello world\n2: ')' expected near '20'"
    assert detect_lua_console_error(diff) == "2: ')' expected near '20'"
    assert detect_lua_console_error("1: boom") == "1: boom"
    assert detect_lua_console_error("hello world\nvalue = 42") is None


def test_diff_console_suffix_prefix_overlap_scrollback() -> None:
    # Old lines dropped from the top when console scrollback rolls over.
    before = "1: old error\nok 1\nok 2\nok 3"
    after = "ok 2\nok 3\nok 4\nok 5"
    diff = diff_console(before, after)
    assert diff == "ok 4\nok 5"
    assert detect_lua_console_error(diff) is None

    # Scrollback rollover with repeated leading lines still finds the longer suffix/prefix overlap.
    before_rep = "ok\nok\nold"
    after_rep = "ok\nold\nnew"
    assert diff_console(before_rep, after_rep) == "new"


def test_validate_tns_path(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        validate_tns_path("relative/file.tns")
    with pytest.raises(ValueError):
        validate_tns_path(str(tmp_path / "file.txt"))

    p = tmp_path / "demo.tns"
    assert validate_tns_path(str(p), must_exist=False) == p
    with pytest.raises(FileNotFoundError):
        validate_tns_path(str(p), must_exist=True)
