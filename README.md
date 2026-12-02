# nspire-mcp

An MCP server (Python 3.11, stdio transport, official `mcp` SDK) that lets AI agents:

1. Search and read the official **TI-Nspire Lua Scripting API Reference** and **Writing Lua Scripts** guides locally (offline at runtime).
2. Check TI-Nspire Lua script syntax locally (including Lua 5.1 compatibility warnings).
3. Drive the installed **TI-Nspire CX Student Software** on Windows: evaluate Calculator expressions, push and execute Lua scripts in the Script Editor, read console output, take window-only screenshots, and open/save `.tns` documents.

## Requirements

- **Windows 10/11** with **TI-Nspire CX Student Software** installed at:
  `C:\Program Files\TI Education\TI-Nspire CX Student Software\TI-Nspire CX Student Software.exe`
  (overrideable via the `NSPIRE_EXE` environment variable).
- **Python 3.11** (virtual environment at `.venv`).

## Installation

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Build the Lua API Documentation Index

The MCP server never accesses the network at runtime. Build `docs/generated/sections.json` once before using the documentation tools:

```powershell
# Use local PDFs already placed in docs/generated/pdf/ (api.pdf and writing.pdf):
.\.venv\Scripts\python.exe scripts/build_docs.py --pdf-dir docs/generated/pdf

# Or download the official TI PDFs automatically into docs/generated/pdf/ and build:
.\.venv\Scripts\python.exe scripts/build_docs.py
```

## Registering with MCP Clients

### Claude Code

```powershell
claude mcp add nspire -- C:\Users\anton\Desktop\NSpire\.venv\Scripts\python.exe -m nspire_mcp
```

*(Replace `C:\Users\anton\Desktop\NSpire` with your local clone path.)*

### Generic MCP Client (`mcpServers` JSON)

```json
{
  "mcpServers": {
    "nspire": {
      "command": "C:\\Users\\anton\\Desktop\\NSpire\\.venv\\Scripts\\python.exe",
      "args": ["-m", "nspire_mcp"],
      "cwd": "C:\\Users\\anton\\Desktop\\NSpire"
    }
  }
}
```

## Safety: GUI control

Because TI-Nspire CX Student Software is a Java Swing desktop application with no UI Automation tree inside its canvas, GUI automation tools (`nspire_*` except read-only `nspire_status`) drive it using real Windows keyboard chords, mouse clicks, window focus, and the clipboard (which is saved and restored around operations).

- **Native confirmation gate**: On the first GUI tool call in a server process, `nspire-mcp` shows a native Windows confirmation dialog (`TI-Nspire MCP - permission required`) defaulting to **No**.
  - Clicking **Yes** grants GUI control for the lifetime of that MCP server process.
  - Clicking **No** (or closing the dialog) declines the call, returns an error instructing the agent not to retry automatically, and suppresses additional prompts for **60 seconds** so a looping agent cannot spam dialogs.
  - Read-only `nspire_status` and the documentation / Lua syntax tools do not trigger the dialog.
  - The AI agent cannot grant consent through any tool.
- **Hands off during active actions**: While a GUI action is running (a few seconds), avoid typing, clicking, using the clipboard, or moving/minimising/closing TI-Nspire windows. You can use your PC normally between actions.
- **Focus guard**: Before sending any keyboard chord, click, or clipboard paste, the driver verifies that the foreground window belongs to the TI-Nspire process. If focus cannot be brought to TI-Nspire or if you switch windows mid-operation, the action aborts immediately without sending input into another application.
- **Hard time limit**: Every GUI action has a time limit (default **15 s**, set `NSPIRE_MCP_ACTION_TIMEOUT_S` to change; launching the app gets extra time). When it runs out, the action stops before sending any further input, any Shift/Ctrl/Alt still held down is released, the clipboard is restored, and the tool returns a "timed out" error. If another action still holds the GUI, a new one waits at most the time limit and then fails with "Another TI-Nspire action is still running".
- **Log file**: Every run writes a debug log to `logs/nspire_mcp.log` in the repo (rotated at 1 MB, 3 backups; set `NSPIRE_MCP_LOG_DIR` to move it). It records each GUI action's start, end, duration and outcome, every key chord, and focus checks — check it first if something stalls. Code and clipboard contents are not logged.
- **Pre-granting consent via config**: If you prefer to grant GUI consent upfront in your MCP client configuration (skipping the per-process confirmation dialog), set the environment variable `NSPIRE_MCP_GUI_CONSENT=1`:

```json
{
  "mcpServers": {
    "nspire": {
      "command": "C:\\Users\\anton\\Desktop\\NSpire\\.venv\\Scripts\\python.exe",
      "args": ["-m", "nspire_mcp"],
      "cwd": "C:\\Users\\anton\\Desktop\\NSpire",
      "env": {
        "NSPIRE_MCP_GUI_CONSENT": "1"
      }
    }
  }
}
```

## Tools, Resources & Prompt

### Documentation Tools
| Tool | Description |
| --- | --- |
| `lua_api_search(query, limit=8)` | BM25 + exact-identifier search across title (×3), path, and text. Returns `{id, title, path, snippet}`. |
| `lua_api_get_section(id, max_chars=20000)` | Fetch full section text, breadcrumb path, source doc, and page range. |
| `lua_api_list_sections(prefix="")` | List table of contents (`{id, title}`), optionally filtered by slug prefix (e.g. `api/`, `writing/`). |

### Documentation Resources & Prompt
- Resource `nspire://lua-api/toc` — Plain-text table of contents of all indexed sections.
- Resource template `nspire://lua-api/section/{+id}` — Full text of a section by its slug ID (e.g. `nspire://lua-api/section/api/2d-editor-library/setexpression`).
- Prompt `write_nspire_lua_script(goal)` — Engineering guidance for event-driven TI-Nspire Lua (`on.paint`, `platform.window:invalidate()`, `timer`, `platform.apiLevel`, handheld ~318×212 sizing, Lua 5.1 rules, `var.store`/`var.recall`) and visual verification workflow.

### Lua Syntax Tool
| Tool | Description |
| --- | --- |
| `lua_check_syntax(code)` | Compiles via `lupa` `load(code, ..., "t")` without executing; returns `{ok, error?, line?, warnings}` with Lua 5.1 compatibility warnings (`//`, `goto`, `&`, `|`, `~`, `<<`, `>>`, `utf8.`). |

### Windows GUI Automation Tools
| Tool | Description |
| --- | --- |
| `nspire_launch()` | Launches TI-Nspire CX Student Software if not running (waits up to 60s) and returns main window info. |
| `nspire_status()` | Reports running state, main & Script Editor window titles/rects, open dialogs, and DPI scale (does not launch). |
| `nspire_screenshot(window="main")` | Window-only PNG screenshot of `"main"` or `"script_editor"`. |
| `nspire_calculate(expression, approximate=False)` | Evaluates a numeric expression on a Calculator page (exact Enter or approximate Ctrl+Enter) and reads back the result. |
| `nspire_run_lua_script(code, title="mcp_script", new_page=False, skip_syntax_check=False)` | Checks syntax, opens or reuses Script Editor, replaces code, runs `Ctrl+S` ("Set Script"), focuses the script page (`File -> Focus Script`), diffs console output, detects errors, and returns JSON + main-window screenshot. |
| `nspire_get_console()` | Reads the full accumulated Script Editor Console text. |
| `nspire_get_script_source()` | Reads the Lua source of the script on the page shown (Edit Script, copy, close; changes nothing). |
| `nspire_send_keys(keys, window="main")` | Low-level escape hatch sending validated named keys / single ASCII letter & digit chords (rejects arbitrary text). |
| `nspire_paste_text(text, window="main")` | Pastes Unicode text via clipboard (`CF_UNICODETEXT` + `Ctrl+V`), preserving and restoring prior clipboard text. |
| `nspire_click(x, y, window="main", relative=True)` | Left-clicks at `[0..1]` fractions of window rect (`relative=True`) or pixel offsets in screenshot space (`relative=False`). |
| `nspire_save_document(path)` | Saves the active document to an absolute `.tns` path via `Ctrl+S`. |
| `nspire_open_document(path)` | Opens an existing `.tns` document by absolute path via `Ctrl+O`. |
| `nspire_dismiss_dialog()` | Best-effort dismisses a foreground TI-Nspire modal dialog (`Enter` / `Escape`). |

## Running Tests

Non-GUI unit tests (docs index & builder, Lua syntax/5.1 warnings, GUI consent gate, focus PID guard, MCP server tool/resource/prompt registration, input/console helpers):

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## Limitations & Notes

- **Windows only**: Uses Win32 APIs (`pywin32` + `ctypes` `SendInput`), HiDPI Per-Monitor v2 awareness, clipboard `CF_UNICODETEXT`, and `mss`.
- **Non-CAS edition**: TI-Nspire CX Student Software (non-CAS) is numeric only; symbolic algebra such as `factor(x^2-5x+6)` fails with `Error: Variable is not defined`.
- **Console error detection heuristic**: TI-Nspire prints Lua errors (including user `error("boom")`) in the Script Editor Console as `<line>: <message>` (e.g. `1: boom`), so `nspire_run_lua_script` treats new console lines starting with `N:` (digits followed by `:`) as errors. Avoid `print()` lines beginning with `N:` if you do not want them flagged as errors.
- **Desktop focus & serialization**: Because Java Swing exposes no UI Automation tree inside the canvas, GUI tools bring TI-Nspire windows to the foreground, steal focus briefly, and are serialized behind a single global `threading.Lock` (one GUI action at a time).
- **Keyboard layout safety**: Never simulates character typing; all text entry goes through the Unicode clipboard + `Ctrl+V` (saving and restoring previous clipboard text).
- **Lua 5.1 vs 5.4**: `lupa` embeds Lua 5.4 while TI-Nspire runs Lua 5.1; `lua_check_syntax` adds a warning scan for Lua 5.2–5.4 operators and APIs.
- **No direct `.tns` binary generation**: `.tns` documents are opened and saved strictly through the TI-Nspire application.
- **No network at runtime**: All documentation queries run against the locally built `docs/generated/sections.json`.

## Plugin (Claude.ai, Cowork, Claude Code)

`python scripts/build_plugin.py` builds `dist/`: the plugin folder `dist/ti-nspire/`, the same zipped
as `dist/ti-nspire.plugin`, and `dist/ti-nspire-lua-skill.zip` (skill only, for Claude.ai). Plugin
sources live in `plugin/` (manifest, `.mcp.json`, launcher) and `skills/ti-nspire-lua/`. See
`plugin/README.md` for install steps per app.
