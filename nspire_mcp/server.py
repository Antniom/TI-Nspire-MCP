"""FastMCP / MCPServer definition and thin tool, resource, and prompt registrations.

All logging goes to stderr; stdout is reserved strictly for the MCP stdio protocol.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any, Literal

try:
    from mcp.server.mcpserver import Image, MCPServer
except ImportError:  # pragma: no cover - fallback for mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[no-redef]
    from mcp.server.fastmcp import Image  # type: ignore[no-redef]

from mcp.types import CallToolResult, ContentBlock, TextContent

from .consent import ConsentDeniedError, GuiConsentGate, get_consent_gate
from .docs_index import DocsIndex
from .gui.nspire import NspireDriver, NspireError, get_driver
from .lua_tools import check_lua_syntax

LOGGER = logging.getLogger(__name__)

WindowTarget = Literal["main", "script_editor"]

_GUI_CONSENT_NOTICE = (
    " Before your first GUI action, warn the user in chat not to touch the keyboard, "
    "mouse or clipboard while TI-Nspire is being controlled; a Windows confirmation box "
    "will ask them to agree."
)

_DOCS_LOCK = threading.Lock()
_DOCS_INDEX: DocsIndex | None = None


def get_docs_index() -> DocsIndex:
    """Return the process-wide `DocsIndex` singleton."""
    global _DOCS_INDEX
    with _DOCS_LOCK:
        if _DOCS_INDEX is None:
            _DOCS_INDEX = DocsIndex()
        return _DOCS_INDEX


def set_docs_index(index: DocsIndex | None) -> None:
    """Override the `DocsIndex` instance (useful for testing)."""
    global _DOCS_INDEX
    with _DOCS_LOCK:
        _DOCS_INDEX = index


def _error_result(message: str, screenshot_png: bytes | None = None) -> CallToolResult:
    """Build an MCP error `CallToolResult`, optionally attaching a diagnostic PNG screenshot."""
    blocks: list[ContentBlock] = [TextContent(type="text", text=message)]
    if screenshot_png:
        blocks.append(Image(data=screenshot_png, format="png").to_image_content())
    return CallToolResult(content=blocks, is_error=True)


def _json_result(payload: Any, screenshot_png: bytes | None = None, *, is_error: bool = False) -> CallToolResult:
    """Build an MCP `CallToolResult` containing pretty JSON text plus an optional PNG image."""
    blocks: list[ContentBlock] = [
        TextContent(type="text", text=json.dumps(payload, ensure_ascii=False, indent=2))
    ]
    if screenshot_png:
        blocks.append(Image(data=screenshot_png, format="png").to_image_content())
    return CallToolResult(content=blocks, is_error=is_error)


def create_server(
    *,
    docs_index: DocsIndex | None = None,
    driver: NspireDriver | None = None,
    consent_gate: GuiConsentGate | None = None,
) -> MCPServer:
    """Create and configure the `nspire-mcp` MCP server instance."""
    server = MCPServer(
        name="nspire-mcp",
        instructions=(
            "Tools for looking up the TI-Nspire Lua Scripting API documentation and driving the "
            "installed TI-Nspire CX Student Software (non-CAS) on Windows. "
            "GUI tools control TI-Nspire using your keyboard, mouse and clipboard, steal desktop focus "
            "while running, and execute one at a time. "
            "Before your first GUI action (any nspire_* tool except read-only nspire_status), warn "
            "the user in chat not to touch the keyboard, mouse or clipboard while TI-Nspire is being "
            "controlled; a Windows confirmation box will ask them to agree. "
            "If the user declines, do not retry automatically — ask them in chat first."
        ),
        log_level="WARNING",
    )

    def _docs() -> DocsIndex:
        return docs_index if docs_index is not None else get_docs_index()

    def _drv() -> NspireDriver:
        return driver if driver is not None else get_driver()

    def _consent() -> GuiConsentGate:
        return consent_gate if consent_gate is not None else get_consent_gate()

    def _require_consent() -> CallToolResult | None:
        try:
            _consent().require_consent()
        except ConsentDeniedError as exc:
            return _error_result(str(exc))
        return None

    # ==================================================================
    # Documentation tools
    # ==================================================================

    @server.tool(
        name="lua_api_search",
        description=(
            "Search the local TI-Nspire Lua Scripting API Reference and Writing Lua Scripts guides. "
            "Use this before writing TI-Nspire Lua code to check exact method names, signatures, "
            "event handlers (e.g. `on.paint`, `gc:drawString`, `platform.window`, `setExpression`), "
            "and API levels. Returns up to `limit` matches with `{id, title, path, snippet}` — pass "
            "an `id` to `lua_api_get_section` for the complete reference text. "
            "Requires the local docs index (`python scripts/build_docs.py`); never accesses the network."
        ),
        structured_output=False,
    )
    def lua_api_search(query: str, limit: int = 8) -> CallToolResult:
        idx = _docs()
        if not idx.is_available():
            return _error_result(idx.missing_message())
        return _json_result(idx.search(query=query, limit=limit))

    @server.tool(
        name="lua_api_get_section",
        description=(
            "Fetch the full text of a TI-Nspire Lua documentation section by its slug `id` "
            "(obtained from `lua_api_search` or `lua_api_list_sections`). "
            "Returns title, breadcrumb path, source doc, page numbers, and full text "
            "(truncated to `max_chars`, default 20000). Never accesses the network."
        ),
        structured_output=False,
    )
    def lua_api_get_section(id: str, max_chars: int = 20000) -> CallToolResult:
        idx = _docs()
        if not idx.is_available():
            return _error_result(idx.missing_message())
        sec = idx.get_section(id, max_chars=max_chars)
        if sec is None:
            return _error_result(
                f"Section {id!r} not found. Use lua_api_search or lua_api_list_sections to find valid ids."
            )
        return _json_result(sec)

    @server.tool(
        name="lua_api_list_sections",
        description=(
            "List the table of contents (`{id, title}`) of the local TI-Nspire Lua API documentation. "
            "Optionally pass `prefix` (e.g. 'api/graphics', 'api/', or 'writing/') to filter by section id prefix."
        ),
        structured_output=False,
    )
    def lua_api_list_sections(prefix: str = "") -> CallToolResult:
        idx = _docs()
        if not idx.is_available():
            return _error_result(idx.missing_message())
        return _json_result(idx.list_sections(prefix=prefix))

    # ==================================================================
    # Documentation resources
    # ==================================================================

    @server.resource(
        "nspire://lua-api/toc",
        name="lua_api_toc",
        description="Plain-text table of contents of all indexed TI-Nspire Lua API documentation sections.",
        mime_type="text/plain",
    )
    def resource_lua_api_toc() -> str:
        return _docs().format_toc()

    @server.resource(
        "nspire://lua-api/section/{+id}",
        name="lua_api_section",
        description=(
            "Full text of a single TI-Nspire Lua API documentation section identified by its slug id "
            "(e.g. `nspire://lua-api/section/api/2d-editor-library/setexpression`)."
        ),
        mime_type="text/plain",
    )
    def resource_lua_api_section(id: str) -> str:
        idx = _docs()
        if not idx.is_available():
            return idx.missing_message()
        sec = idx.get_section(id)
        if sec is None:
            return f"Section {id!r} not found."
        path_str = " > ".join(sec.get("path", []))
        pages = f"p. {sec['page_start']}" if sec["page_start"] == sec["page_end"] else (
            f"pp. {sec['page_start']}-{sec['page_end']}"
        )
        return f"# {sec['title']}\nPath: {path_str}\nSource: {sec['doc']} ({pages})\n\n{sec['text']}"

    # ==================================================================
    # Prompt
    # ==================================================================

    @server.prompt(
        name="write_nspire_lua_script",
        description="Structured engineering guidance for writing and visually verifying a TI-Nspire Lua script.",
    )
    def write_nspire_lua_script(goal: str) -> str:
        return (
            f"Write a TI-Nspire Lua script to accomplish the following goal:\n\n"
            f"Goal: {goal}\n\n"
            "Follow TI-Nspire Lua platform rules strictly:\n"
            "1. **Event-driven architecture (`on.*` handlers)**: Register callbacks on the global `on` table "
            "(`on.paint(gc)`, `on.resize(width, height)`, `on.timer()`, `on.charIn(char)`, `on.arrowKey(key)`, "
            "`on.enterKey()`, `on.escapeKey()`, `on.mouseDown(x, y)`, `on.mouseMove(x, y)`, `on.mouseUp(x, y)`).\n"
            "2. **Rendering in `on.paint(gc)`**: Do ALL drawing inside `on.paint(gc)` using the `gc` graphics context "
            "(`gc:setColorRGB`, `gc:fillRect`, `gc:drawString`, `gc:drawLine`, etc.). Never cache `gc` across events. "
            "Whenever state changes, call `platform.window:invalidate()` to schedule a repaint.\n"
            "3. **No blocking loops**: Never busy-wait or block inside handlers. Use `timer.start(seconds)` and "
            "`on.timer()` (with `timer.stop()` when finished) for animations and periodic updates.\n"
            "4. **API level (`platform.apiLevel`)**: Declare the required level (e.g. `platform.apiLevel = '2.4'`) "
            "or note that the Script Editor menu File -> Set Minimum API controls the target level.\n"
            "5. **Handheld screen dimensions**: The handheld canvas is ~318x212 px (larger in desktop software). "
            "Query `platform.window:width()` and `platform.window:height()` (or track dimensions in `on.resize`) "
            "so layouts scale cleanly on both desktop and handheld.\n"
            "6. **Lua 5.1 semantics**: TI-Nspire runs a Lua 5.1-based engine — do NOT use Lua 5.2+ features such as "
            "`//` integer division (use `math.floor(a / b)`), `goto`/`::label::`, bitwise operators (`&`, `|`, `~`, "
            "`<<`, `>>`), or the `utf8.` library. Note `~=` is valid not-equal.\n"
            "7. **Sharing data with Calculator**: Use `var.store(name, value)` and `var.recall(name)` (and "
            "`var.monitor(name)` / `on.varChange`) to exchange values with TI-Nspire Calculator pages.\n\n"
            "Required verification workflow:\n"
            "- First, consult `lua_api_search` and `lua_api_get_section` for any API calls you are unsure about.\n"
            "- Check syntax locally with `lua_check_syntax` (fix any syntax errors or Lua 5.1 warnings).\n"
            "- Run the script in TI-Nspire with `nspire_run_lua_script` and inspect the returned console output "
            "and screenshot (call `nspire_screenshot` again after sending interaction keys/clicks if needed) "
            "to confirm there are no runtime errors and the visuals render as intended."
        )

    # ==================================================================
    # Lua syntax tool
    # ==================================================================

    @server.tool(
        name="lua_check_syntax",
        description=(
            "Check Lua script syntax locally using lupa's `load()` without executing the code. "
            "Returns `{ok, error?, line?, warnings}`. Because lupa embeds Lua 5.4 while TI-Nspire "
            "runs a Lua 5.1-based engine, this tool also scans for Lua 5.2–5.4 features that would "
            "fail on-device (`//`, `goto`, `&`, `|`, `~`, `<<`, `>>`, `utf8.`) and reports them in `warnings`. "
            "Use this before pushing scripts to TI-Nspire."
        ),
    )
    def lua_check_syntax(code: str) -> dict[str, Any]:
        return check_lua_syntax(code)

    # ==================================================================
    # Windows GUI tools (serialized by GUI_LOCK; steal desktop focus)
    # ==================================================================

    @server.tool(
        name="nspire_launch",
        description=(
            "Launch TI-Nspire CX Student Software on Windows if it is not already running, waiting "
            "up to 60 seconds for the main window to appear, and return the main window title and rect. "
            "Limitations: Windows-only; non-CAS edition; runs one GUI action at a time and may steal focus."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_launch() -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            return _drv().launch()
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_launch failed")
            return _error_result(f"Failed to launch TI-Nspire: {exc}")

    @server.tool(
        name="nspire_status",
        description=(
            "Check whether TI-Nspire CX Student Software is currently running without launching it. "
            "Returns running state, main window and Script Editor window titles/rects (if open), "
            "any open Swing dialogs, and the Windows HiDPI scale factor. "
            "Read-only: sends no keyboard, mouse, or clipboard input and does not require GUI consent."
        ),
        structured_output=False,
    )
    def nspire_status() -> Any:
        try:
            return _drv().status()
        except Exception as exc:
            LOGGER.exception("nspire_status failed")
            return _error_result(f"Failed to inspect TI-Nspire status: {exc}")

    @server.tool(
        name="nspire_screenshot",
        description=(
            "Capture a PNG screenshot of only the specified TI-Nspire window ('main' or 'script_editor'). "
            "Launches TI-Nspire if not running (for 'main') and brings the target window to the foreground. "
            "Limitations: steals desktop focus briefly; serialized one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_screenshot(window: WindowTarget = "main") -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            png_bytes = _drv().screenshot(window=window)
            return Image(data=png_bytes, format="png")
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_screenshot failed")
            return _error_result(f"Screenshot failed: {exc}")

    @server.tool(
        name="nspire_calculate",
        description=(
            "Evaluate an expression on a TI-Nspire Calculator page and return `{ok, expression, result, approximate}` "
            "(or error text if TI-Nspire reports an error). Launches the app if needed and creates a Calculator "
            "page once per session (reusing it on subsequent calls). Set `approximate=True` to evaluate via "
            "Ctrl+Enter (decimal) instead of Enter (exact). "
            "Limitations: installed software is **non-CAS** (numeric only — symbolic algebra like `factor(x^2-5x+6)` "
            "fails with 'Variable is not defined'); steals desktop focus while running; one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_calculate(expression: str, approximate: bool = False) -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            res = _drv().calculate(expression=expression, approximate=approximate)
            if not res.get("ok", True):
                return _json_result(res, is_error=True)
            return res
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_calculate failed")
            return _error_result(f"Calculation failed: {exc}")

    @server.tool(
        name="nspire_run_lua_script",
        description=(
            "Push a Lua script into the TI-Nspire Script Editor, run it via Ctrl+S ('Set Script'), "
            "read only the new console output appended by this run, detect Lua errors, and return both "
            "the JSON status (`{status: 'running'|'error', console_new, error?, warnings?}`) AND a "
            "main-window screenshot so you can visually verify the render. "
            "Reuses an already-open Script Editor window unless `new_page=True` (which opens Insert -> "
            "Script Editor -> Insert Script with `title`). Runs `lua_check_syntax` first and refuses to "
            "touch the GUI on syntax errors unless `skip_syntax_check=True`. "
            "Limitations: TI-Nspire runs Lua 5.1; steals desktop focus while running; one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_run_lua_script(
        code: str,
        title: str = "mcp_script",
        new_page: bool = False,
        skip_syntax_check: bool = False,
    ) -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            payload, png_bytes = _drv().run_lua_script(
                code=code,
                title=title,
                new_page=new_page,
                skip_syntax_check=skip_syntax_check,
            )
            # Keep is_error=False when we have a screenshot so MCP clients always display the image;
            # syntax-check rejections (no screenshot) are marked is_error=True.
            is_err = (payload.get("status") == "error") and (png_bytes is None)
            return _json_result(payload, screenshot_png=png_bytes, is_error=is_err)
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_run_lua_script failed")
            return _error_result(f"Running Lua script failed: {exc}")

    @server.tool(
        name="nspire_get_console",
        description=(
            "Read the full accumulated text of the TI-Nspire Script Editor Console pane. "
            "Use this to inspect `print()` output or Lua error messages. Requires the Script Editor "
            "window to be open. Limitations: steals desktop focus briefly; one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_get_console() -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            return _drv().get_console()
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_get_console failed")
            return _error_result(f"Reading Script Editor console failed: {exc}")

    @server.tool(
        name="nspire_get_script_source",
        description=(
            "Read the Lua source of the script on the currently shown page of the active TI-Nspire "
            "document (Insert > Script Editor > Edit Script, select all, copy, close the editor). "
            "Use it to study or modify an existing Lua app; open the .tns first with "
            "`nspire_open_document`. Nothing in the document is changed. Limitations: the page "
            "shown must hold a Lua script; steals desktop focus; one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_get_script_source() -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            return _drv().get_script_source()
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_get_script_source failed")
            return _error_result(f"Reading the script source failed: {exc}")

    @server.tool(
        name="nspire_send_keys",
        description=(
            "Low-level escape hatch: send a sequence of keyboard chords (e.g. `['ctrl+i', '1']`, "
            "`['up', 'enter']`, `['escape']`) to the 'main' or 'script_editor' TI-Nspire window. "
            "Only named keys (enter, tab, escape, space, backspace, delete, insert, up, down, left, right, "
            "home, end, pageup, pagedown, f1..f12, ctrl, alt, shift; the Windows key is not allowed) and single ASCII letters/digits "
            "(a-z, 0-9) are allowed — arbitrary text/punctuation is rejected because non-US keyboard layouts "
            "break synthetic typing (use `nspire_paste_text` for text). "
            "Limitations: steals desktop focus; one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_send_keys(keys: list[str], window: WindowTarget = "main") -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            return _drv().send_keys(keys=keys, window=window)
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_send_keys failed")
            return _error_result(f"Sending keys failed: {exc}")

    @server.tool(
        name="nspire_paste_text",
        description=(
            "Paste Unicode text into the currently focused control of the 'main' or 'script_editor' "
            "TI-Nspire window via the Windows clipboard (CF_UNICODETEXT + Ctrl+V), preserving and restoring "
            "the user's previous clipboard text. Always use this instead of `nspire_send_keys` for typing "
            "expressions, code, or punctuation. Limitations: steals desktop focus; one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_paste_text(text: str, window: WindowTarget = "main") -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            return _drv().paste_text(text=text, window=window)
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_paste_text failed")
            return _error_result(f"Pasting text failed: {exc}")

    @server.tool(
        name="nspire_click",
        description=(
            "Left-click inside the 'main' or 'script_editor' TI-Nspire window. "
            "When `relative=True` (default), `x` and `y` are fractions in [0.0, 1.0] of the window rect. "
            "When `relative=False`, `x` and `y` are pixel offsets from the window top-left in the exact "
            "pixel coordinate space of `nspire_screenshot`. "
            "Limitations: steals desktop focus and moves the mouse cursor; one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_click(
        x: float,
        y: float,
        window: WindowTarget = "main",
        relative: bool = True,
    ) -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            return _drv().click(x=x, y=y, window=window, relative=relative)
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_click failed")
            return _error_result(f"Click failed: {exc}")

    @server.tool(
        name="nspire_save_document",
        description=(
            "Save the active TI-Nspire document to an absolute `.tns` file path via Ctrl+S and the "
            "Swing Save As dialog (handling overwrite confirmation if the file already exists). "
            "The parent directory must already exist. Note: if the document already has a filename on disk, "
            "Ctrl+S saves in-place without opening Save As. "
            "Limitations: steals desktop focus; one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_save_document(path: str) -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            return _drv().save_document(path=path)
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_save_document failed")
            return _error_result(f"Saving document failed: {exc}")

    @server.tool(
        name="nspire_open_document",
        description=(
            "Open an existing TI-Nspire `.tns` document by absolute file path via Ctrl+O, pasting "
            "the path into the Swing Open dialog and pressing Enter. "
            "Limitations: steals desktop focus; one GUI action at a time."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_open_document(path: str) -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            return _drv().open_document(path=path)
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_open_document failed")
            return _error_result(f"Opening document failed: {exc}")

    @server.tool(
        name="nspire_dismiss_dialog",
        description=(
            "Best-effort dismiss a foreground modal dialog inside TI-Nspire (such as a Calculator "
            "Error popup or Swing prompt) by sending Enter and, if a dialog remains, Escape. "
            "Reports keys sent and whether dialogs remain. Limitations: steals desktop focus briefly."
            + _GUI_CONSENT_NOTICE
        ),
        structured_output=False,
    )
    def nspire_dismiss_dialog() -> Any:
        denied = _require_consent()
        if denied is not None:
            return denied
        try:
            return _drv().dismiss_dialog()
        except NspireError as exc:
            return _error_result(str(exc), exc.screenshot_png)
        except Exception as exc:
            LOGGER.exception("nspire_dismiss_dialog failed")
            return _error_result(f"Dismissing dialog failed: {exc}")

    return server


mcp = create_server()
