"""Unit tests for `nspire_mcp.docs_index` over a small self-contained fixture."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from nspire_mcp.docs_index import MISSING_DOCS_MESSAGE, DocsIndex, _strip_section_number, tokenize


SAMPLE_SECTIONS = [
    {
        "id": "api/2d-editor-library/setexpression",
        "title": "3.16 setExpression",
        "path": ["Chapter 3 2D Editor Library", "3.16 setExpression"],
        "doc": "api",
        "page_start": 25,
        "page_end": 26,
        "text": (
            "3.16 setExpression\n"
            "Syntax: editor:setExpression(expr [, cursorPos])\n"
            "Sets the mathematical expression displayed inside the 2D math editor box "
            "and optionally places the cursor at cursorPos."
        ),
    },
    {
        "id": "api/graphics-library/gc-drawstring",
        "title": "5.12 gc:drawString",
        "path": ["Chapter 5 Graphics Library", "5.12 gc:drawString"],
        "doc": "api",
        "page_start": 58,
        "page_end": 58,
        "text": (
            "5.12 gc:drawString\n"
            "Syntax: gc:drawString(str, x, y [, position])\n"
            "Draws a UTF-8 string on the graphics context at coordinates (x, y). "
            + ("Additional rendering notes for baseline alignment and clipping. " * 10)
        ),
    },
    {
        "id": "api/graphics-library/gc-fillrect",
        "title": "5.14 gc:fillRect",
        "path": ["Chapter 5 Graphics Library", "5.14 gc:fillRect"],
        "doc": "api",
        "page_start": 60,
        "page_end": 60,
        "text": (
            "5.14 gc:fillRect\n"
            "Syntax: gc:fillRect(x, y, width, height)\n"
            "Fills a rectangle using the current color set by gc:setColorRGB."
        ),
    },
    {
        "id": "api/platform-library/window-invalidate",
        "title": "6.4 platform.window:invalidate",
        "path": ["Chapter 6 Platform Library", "6.4 platform.window:invalidate"],
        "doc": "api",
        "page_start": 80,
        "page_end": 80,
        "text": (
            "6.4 platform.window:invalidate\n"
            "Marks the script window dirty so that on.paint(gc) is called on the next repaint cycle."
        ),
    },
    {
        "id": "api/events/on-paint",
        "title": "2.1 on.paint",
        "path": ["Chapter 2 Event Handlers", "2.1 on.paint"],
        "doc": "api",
        "page_start": 12,
        "page_end": 12,
        "text": (
            "2.1 on.paint\n"
            "Called by the system whenever the canvas needs redrawing. Receives a gc graphics context. "
            "Use gc:drawString or gc:fillRect here."
        ),
    },
    {
        "id": "writing/page-001",
        "title": "Getting Started with TI-Nspire Lua",
        "path": ["Writing Lua Scripts Guide", "Page 1"],
        "doc": "writing",
        "page_start": 1,
        "page_end": 1,
        "text": (
            "TI-Nspire Lua scripts are event-driven. Define on.paint(gc) and call "
            "platform.window:invalidate() after modifying state."
        ),
    },
]


@pytest.fixture()
def fixture_index(tmp_path: Path) -> DocsIndex:
    sections_file = tmp_path / "sections.json"
    sections_file.write_text(json.dumps(SAMPLE_SECTIONS), encoding="utf-8")
    return DocsIndex(sections_file)


def test_tokenize_splits_colon_and_dot() -> None:
    tokens = tokenize("gc:drawString platform.window on.paint")
    assert "gc" in tokens
    assert "drawstring" in tokens
    assert "gc:drawstring" in tokens
    assert "platform" in tokens
    assert "window" in tokens
    assert "platform.window" in tokens
    assert "on" in tokens
    assert "paint" in tokens
    assert "on.paint" in tokens


def test_search_identifier_rankings(fixture_index: DocsIndex) -> None:
    assert fixture_index.is_available()

    res_ds = fixture_index.search("drawString", limit=3)
    assert res_ds
    assert res_ds[0]["id"] == "api/graphics-library/gc-drawstring"
    assert len(res_ds[0]["snippet"]) <= 330

    res_gc_ds = fixture_index.search("gc:drawString", limit=3)
    assert res_gc_ds[0]["id"] == "api/graphics-library/gc-drawstring"

    res_set = fixture_index.search("setExpression", limit=3)
    assert res_set[0]["id"] == "api/2d-editor-library/setexpression"

    res_pw = fixture_index.search("platform.window", limit=3)
    assert res_pw[0]["id"] == "api/platform-library/window-invalidate"

    res_paint = fixture_index.search("on.paint", limit=3)
    assert res_paint[0]["id"] == "api/events/on-paint"


def test_search_empty_query(fixture_index: DocsIndex) -> None:
    assert fixture_index.search("   ") == []


def test_get_section_and_truncation(fixture_index: DocsIndex) -> None:
    sec = fixture_index.get_section("api/2d-editor-library/setexpression")
    assert sec is not None
    assert sec["title"] == "3.16 setExpression"
    assert sec["page_start"] == 25
    assert sec["page_end"] == 26
    assert sec["truncated"] is False
    assert "setExpression" in sec["text"]

    # Case-insensitive fallback lookup
    sec_ci = fixture_index.get_section("API/2D-EDITOR-LIBRARY/SETEXPRESSION")
    assert sec_ci is not None
    assert sec_ci["id"] == sec["id"]

    # Truncation behavior
    short = fixture_index.get_section("api/graphics-library/gc-drawstring", max_chars=80)
    assert short is not None
    assert short["truncated"] is True
    assert "truncated" in short["text"]

    assert fixture_index.get_section("api/does-not-exist") is None


def test_list_sections_prefix_and_toc(fixture_index: DocsIndex) -> None:
    all_secs = fixture_index.list_sections()
    assert len(all_secs) == len(SAMPLE_SECTIONS)

    api_only = fixture_index.list_sections(prefix="api/graphics")
    assert [s["id"] for s in api_only] == [
        "api/graphics-library/gc-drawstring",
        "api/graphics-library/gc-fillrect",
    ]

    writing_only = fixture_index.list_sections(prefix="writing/")
    assert [s["id"] for s in writing_only] == ["writing/page-001"]

    toc_text = fixture_index.format_toc()
    assert "api/2d-editor-library/setexpression" in toc_text
    assert "3.16 setExpression" in toc_text


def test_missing_sections_file_handled_gracefully(tmp_path: Path) -> None:
    idx = DocsIndex(tmp_path / "does_not_exist.json")
    assert not idx.is_available()
    assert idx.search("drawString") == []
    assert idx.get_section("api/anything") is None
    assert idx.list_sections() == []
    assert "build_docs.py" in idx.format_toc()
    assert idx.missing_message() == MISSING_DOCS_MESSAGE


def test_build_docs_slug_preserves_2d_editor_library() -> None:
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "build_docs.py"
    spec = importlib.util.spec_from_file_location("build_docs_under_test", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert (
        mod.make_section_slug("api", ["2D Editor Library", "3.16 setExpression"], set())
        == "api/2d-editor-library/setexpression"
    )
    assert (
        mod.make_section_slug("api", ["Chapter 3 2D Editor Library", "3.16 setExpression"], set())
        == "api/2d-editor-library/setexpression"
    )
    assert (
        mod.make_section_slug("api", ["3. 2D Editor Library", "3.16 setExpression"], set())
        == "api/2d-editor-library/setexpression"
    )
    assert _strip_section_number("2D Editor Library") == "2D Editor Library"
    assert _strip_section_number("3.16 setExpression") == "setExpression"


def _load_build_docs_module():
    script_path = Path(__file__).resolve().parent.parent / "scripts" / "build_docs.py"
    spec = importlib.util.spec_from_file_location("build_docs_under_test_split", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_build_docs_emits_non_leaf_sections_with_intro_body_and_keeps_leaf_behaviour() -> None:
    mod = _load_build_docs_module()

    pages = [
        # Page 1: empty level-1 heading, then level-2 non-leaf with intro table, then level-3 leaf.
        (
            "Chapter 1 Standard Libraries\n"
            "1.1 Basic Library Functions\n"
            "Function | Description\n"
            "assert | Raises an error if condition is false\n"
            "\n"
            "1.1.1 assert\n"
            "Syntax: assert(v [, message])\n"
            "Checks that v is truthy."
        ),
        # Page 2: level-1 non-leaf with chapter intro table spilling onto page 3.
        (
            "Chapter 2 Script Editor\n"
            "Overview of the TI-Nspire Script Editor.\n"
            "Pane | Purpose\n"
            "Editor | Write Lua source code"
        ),
        # Page 3: spill of Chapter 2 intro, then level-2 non-leaf "Using the Toolbar" with body,
        # then level-3 leaf "Save Button".
        (
            "Console | View print() output and runtime errors\n"
            "\n"
            "Using the Toolbar\n"
            "The toolbar provides one-click access to common Script Editor commands.\n"
            "\n"
            "Save Button\n"
            "Runs Set Script (Ctrl+S) and updates the Lua page."
        ),
        # Page 4: non-leaf with multi-line heading and NO body text -> must NOT be emitted.
        (
            "Chapter 3\n"
            "Graphics Library\n"
            "3.1 gc:drawString\n"
            "Draws text on the graphics context."
        ),
        # Page 5: two leaf entries on the same page where the second heading is not found
        # -> leaf fallback keeps whole page in both.
        (
            "4.1 alpha\n"
            "Alpha body text and beta details combined on one page."
        ),
    ]

    toc = [
        [1, "Chapter 1 Standard Libraries", 1],
        [2, "1.1 Basic Library Functions", 1],
        [3, "1.1.1 assert", 1],
        [1, "Chapter 2 Script Editor", 2],
        [2, "Using the Toolbar", 3],
        [3, "Save Button", 3],
        [1, "Chapter 3 Graphics Library", 4],
        [2, "3.1 gc:drawString", 4],
        [2, "4.1 alpha", 5],
        [2, "4.2 missingHeading", 5],
    ]

    sections = mod._split_by_toc("api", toc, pages, set())
    by_id = {sec["id"]: sec for sec in sections}

    # Empty non-leaf containers must NOT be emitted.
    assert "api/standard-libraries" not in by_id
    assert "api/graphics-library" not in by_id

    # Non-leaf with intro table on the same page as its first child IS emitted without child text.
    basic = by_id["api/standard-libraries/basic-library-functions"]
    assert basic["title"] == "1.1 Basic Library Functions"
    assert basic["page_start"] == 1
    assert basic["page_end"] == 1
    assert "Function | Description" in basic["text"]
    assert "1.1.1 assert" not in basic["text"]

    # First child leaf keeps only its own text.
    leaf_assert = by_id["api/standard-libraries/basic-library-functions/assert"]
    assert "Syntax: assert(v [, message])" in leaf_assert["text"]
    assert "Function | Description" not in leaf_assert["text"]

    # Non-leaf spanning pages (including spill text before first child on page 3) IS emitted.
    ch2 = by_id["api/script-editor"]
    assert ch2["page_start"] == 2
    assert ch2["page_end"] == 3
    assert "Overview of the TI-Nspire Script Editor." in ch2["text"]
    assert "Console | View print() output" in ch2["text"]
    assert "Using the Toolbar" not in ch2["text"]

    # Nested non-leaf "Using the Toolbar" with body text IS emitted before its leaf child.
    toolbar = by_id["api/script-editor/using-the-toolbar"]
    assert "one-click access" in toolbar["text"]
    assert "Save Button" not in toolbar["text"]
    assert "Runs Set Script" in by_id["api/script-editor/using-the-toolbar/save-button"]["text"]

    # Child of empty multi-line heading chapter IS emitted normally.
    assert "Draws text on the graphics context." in by_id["api/graphics-library/gc-drawstring"]["text"]

    # Leaf behaviour preserved when second leaf heading is missing on a shared page.
    assert "Alpha body text" in by_id["api/graphics-library/alpha"]["text"]
    assert "Alpha body text" in by_id["api/graphics-library/missingheading"]["text"]
