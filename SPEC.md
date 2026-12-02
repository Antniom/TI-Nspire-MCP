# nspire-mcp — SPEC

An MCP server (Python, stdio, official `mcp` SDK / FastMCP, Python 3.11, venv at `.venv`)
that lets AI agents (1) look up the TI-Nspire Lua Scripting API and (2) drive the
installed **TI-Nspire CX Student Software** on Windows: evaluate expressions in a
Calculator page, push Lua scripts into the Script Editor, read the script console,
screenshot, and save documents.

Already installed in `.venv`: `mcp`, `pywinauto`, `mss`, `pillow`, `pywin32`, `pymupdf`, `lupa`.
Do not add other runtime deps unless essential (list them in `requirements.txt` anyway).

## Facts established by a manual spike on this machine (trust these)

- App exe: `C:\Program Files\TI Education\TI-Nspire CX Student Software\TI-Nspire CX Student Software.exe`.
  Treat that folder as read-only. Never decompile/modify its jars.
- It is a Java Swing app. Main window class `SunAwtFrame`, title like
  `Document1 - TI-Nspire™ CX Student Software` (prefix is the doc name; `*`/unsaved marks may vary).
  **UI Automation sees nothing inside the window** (only title bar). So all control is:
  win32 window find/focus + synthetic keyboard (SendInput) + clipboard + window screenshots.
- **Never type text with simulated keystrokes** (keyboard layout is Portuguese; punctuation breaks).
  All text entry = set clipboard (CF_UNICODETEXT) → Ctrl+V. Save and restore the user's
  previous clipboard text around each operation when possible.
- Edition is **non-CAS**: `factor(x^2-5x+6)` → error "Variable is not defined". Numeric only.
- Errors in Calculator pop up a **modal "Error" dialog inside the Swing canvas**; Enter dismisses it.
  After dismissing, the history shows the expression and `"Error: <message>"` as the result.
- Calculator flow that works (main window focused, Calculator page active):
  Ctrl+A (select entry line) → paste expr → Enter → wait ~1s → **Up** (selects last result) → Ctrl+C
  → clipboard holds the result as linear text, e.g. `3*√(2)+((1)/(7))`.
  Ctrl+Enter evaluates approximately (decimal) instead of exact. After reading, press Down
  (or End/Escape) to return to the entry line before next entry.
  If the result read back starts with `"Error:` treat it as an error; also detect the modal error
  (e.g. clipboard copy returns the pasted expression unchanged / still equals pre-copy sentinel) —
  use a sentinel clipboard value before Ctrl+C to know whether copy happened.
- New page in the doc: Ctrl+I opens the "add page" app chooser; pressing `1` adds Calculator.
  On a fresh empty document the chooser is already shown; `1` adds Calculator.
- Script Editor: main window menu **Insert → Script Editor → Insert Script** (no accelerator known).
  Opening it: focus main window, press Alt to activate the menu bar is NOT verified; reliable path is
  clicking. Implement menu navigation by clicking at coordinates **relative to the main window client
  area**, computed at runtime from a fresh window rect, with these measured offsets at 100%-DPI-normalised
  layout (verify & make them configurable constants):
  the menu bar is the first row under the title bar; menu items `File Edit View Insert Tools Window Help`.
  Prefer keyboard: try `Alt`, then `i` (Insert), then navigate with arrows (`Script Editor` is the
  13th row; submenu first item is `Insert Script`) and Enter. Implement keyboard first, fall back to clicks,
  and after each step verify by window enumeration (the Script Editor is a **separate top-level window**
  titled exactly `Script Editor`, class `SunAwtFrame`).
- Insert Script first shows a modal dialog "Script Title" with a text field focused → paste title → Enter.
- In the Script Editor window: the code editor has focus after the title dialog. Ctrl+A + Ctrl+V replaces
  code. **Ctrl+S = "Set Script"** (runs it in the document page). File→Close is Ctrl+W.
  Menus there: File(Close Ctrl+W, Set Script Ctrl+S, Print, Focus Script, Set Minimum API, Set Permissions, Exit),
  Edit(Undo, Redo, Cut, Copy, Paste, Find Ctrl+F, Replace Ctrl+R, Goto Line Ctrl+G, Set Script Title).
- The Script Editor has a **Console** tab pane at the bottom. Click inside it, Ctrl+A, Ctrl+C → full console
  text (lines `\r\n`). `print()` output goes there; Lua errors appear as e.g. `2: ')' expected near '20'`
  and the status bar shows `Error` vs `Running`. Layout: editor pane in top ~70% of window client area,
  console pane in the bottom ~15% (just above the status bar). Compute click points as fractions of the
  window rect, e.g. editor at (50% x, 40% y), console at (25% x, 88% y); make them constants.
  Tip: console accumulates; clear-before-run is not available, so `run_lua_script` should read console
  before and after and return only the new tail (diff by line count/prefix).
- Main window Ctrl+S = Save (Save As dialog for new docs, a Swing file chooser: paste full path into its
  filename field, Enter; handle the "replace?" confirmation). Ctrl+O = Open.
  Unverified: whether the exe accepts a `.tns` path as a command-line argument — implement `open_document`
  via Ctrl+O + paste path + Enter, and note command-line launch as a TODO.
- The display is HiDPI-scaled; make the process DPI-aware (`SetProcessDpiAwareness(2)` / per-monitor v2)
  before any rect/screenshot/click math.

## Package layout

```
nspire_mcp/
  __init__.py
  __main__.py          # python -m nspire_mcp  → runs stdio server
  server.py            # FastMCP app + tool registrations (thin)
  docs_index.py        # load/search the Lua API docs
  lua_tools.py         # syntax check with lupa (Lua 5.4 in lupa ≈ fine for syntax; note 5.1 diffs)
  gui/
    win.py             # find/focus windows, rects, DPI awareness, wait_for_window
    input.py           # SendInput keys/chords, clicks at window-relative coords
    clipboard.py       # get/set unicode text with retries; save/restore
    capture.py         # window-only screenshot (mss over the window rect) → PNG bytes
    nspire.py          # high-level app driver: launch, ensure_calculator, calculate, script editor ops, save/open
scripts/
  build_docs.py        # download PDFs, split into sections, write docs/ (see below)
tests/
  test_docs_index.py   # unit tests on docs search/get over a small fixture
  test_lua_tools.py
  test_server_tools.py # tools are registered with expected names/schemas (no GUI)
README.md              # install, build docs, register with Claude Code / other MCP clients, tool list, limitations
requirements.txt
.gitignore             # .venv, docs/generated/, __pycache__, *.png
```

All logging → **stderr** only (stdio protocol on stdout). No `print()` to stdout anywhere in the package.

A single global `threading.Lock` serialises every GUI tool (one GUI action at a time).
Every GUI tool: ensure app running (launch if not, wait up to 60s for main window), focus target window,
do the work, and on failure return a clear error string plus (where useful) a screenshot.

## Lua API documentation (the user explicitly wants this)

Source PDFs (TI, v6.0):
- API reference: `https://education.ti.com/download/en/ed-tech/59108CCE54484B76AF68879C217D47B2/C637693253EA4B8A9655453E7F07721A/TI-Nspire%20Lua%20Scripting%20API%20Reference%20Guide.pdf`
- Writing Lua Scripts guide: `https://education.ti.com/download/en/ed-tech/59108CCE54484B76AF68879C217D47B2/A9F5464C2BE94707B8C251A326669F65/TI-Nspire%20Writing%20Lua%20Scripts%20Guide.pdf`

`scripts/build_docs.py [--pdf-dir DIR]`: downloads both PDFs (or uses local copies in `--pdf-dir`,
files `api.pdf`, `writing.pdf`) into `docs/generated/pdf/`, then with PyMuPDF uses `doc.get_toc()`
(the API PDF has a full TOC: levels 1–3 with page numbers, e.g. `[2, '3.16 setExpression', 25]`)
to split text into one section per **leaf TOC entry** (text from its start page up to the next entry's start;
when two entries share a page, split the page text at the next entry's heading line if found, else
keep the whole page in both). Write `docs/generated/sections.json`:
`[{id, title, path:["Chapter 3 2D Editor Library","3.16 setExpression"], doc:"api"|"writing", page_start, page_end, text}]`
with stable slug ids (e.g. `api/2d-editor-library/setexpression`). Strip repeated page headers/footers
(lines that repeat on >50% of pages). The writing guide has no/short TOC: split by page or by its TOC if present.

The server never downloads at runtime; if `sections.json` is missing, doc tools return a message telling
the user to run `python scripts/build_docs.py`.

`docs_index.py`: load sections; search = simple BM25 or TF-IDF over title(weighted ×3)+path+text,
case-insensitive, also exact-substring boost for identifiers like `gc:drawString`, `platform.window`,
`on.paint` (split on `:` and `.` too). No heavy deps.

## Tools (names exact)

Docs:
- `lua_api_search(query: str, limit: int = 8)` → list of `{id, title, path, snippet}` (snippet ~300 chars around best hit).
- `lua_api_get_section(id: str, max_chars: int = 20000)` → full section text (+ title/path/pages).
- `lua_api_list_sections(prefix: str = "")` → table of contents (id + title), optionally filtered.
- MCP **resources**: `nspire://lua-api/toc` (TOC text) and `nspire://lua-api/section/{id}` (template).
- MCP **prompt** `write_nspire_lua_script(goal)`: guidance for writing Nspire Lua (event-driven `on.*` handlers,
  `on.paint(gc)` drawing, call `platform.window:invalidate()` to repaint, no blocking loops, use `timer`,
  `platform.apiLevel` (set via Script Editor "Set Minimum API"), screen ~318×212 handheld, Lua 5.1 semantics,
  `var.store/recall` to share with Calculator) and telling the agent to consult `lua_api_search` and
  then `run_lua_script` + `nspire_screenshot` to verify.

Lua:
- `lua_check_syntax(code: str)` → `{ok, error?, line?}` using lupa `load()` without executing. Note in the
  description that the device is Lua 5.1-ish (e.g. `goto`, integer division `//`, bitwise ops would fail on device);
  add a lightweight warning scan for `//`, `goto`, `&`, `|`, `~`, `<<`, `>>`, `utf8.` usage.

GUI:
- `nspire_launch()` → launches if needed, returns main window title.
- `nspire_status()` → running?, main/Script Editor window titles & rects, DPI scale.
- `nspire_screenshot(window: "main"|"script_editor" = "main")` → MCP Image (PNG) of that window only.
- `nspire_calculate(expression: str, approximate: bool = False)` → `{expression, result}` or error text.
  Ensures a Calculator page is current: if not sure, add a new page (Ctrl+I, then `1`) — keep track of
  whether *we* created a calculator page this session in driver state and reuse it.
- `nspire_run_lua_script(code: str, title: str = "mcp_script", new_page: bool = False)`:
  if no Script Editor window is open (or new_page), Insert → Script Editor → Insert Script, title dialog;
  else reuse the open editor. Replace code, Ctrl+S, wait ~1.5s, read console diff + detect `Error`.
  Returns `{status:"running"|"error", console_new: str, error?: str}` and the main-window screenshot as an image
  content item so the agent can see the render. Runs `lua_check_syntax` first and refuses (returns error) on syntax errors
  unless `skip_syntax_check=True`.
- `nspire_get_console()` → full console text of the Script Editor.
- `nspire_send_keys(keys: list[str], window="main")` → low-level escape hatch: each item is a chord like
  `"ctrl+i"`, `"enter"`, `"up"`, `"1"`, `"escape"`, `"tab"`. Only named keys / single ASCII letters & digits;
  reject anything else (text must go through `nspire_paste_text`).
- `nspire_paste_text(text: str, window="main")` → clipboard paste into focused control.
- `nspire_click(x: float, y: float, window="main", relative: bool=True)` → click; relative means fractions 0..1
  of the window rect; else pixels from window top-left in the screenshot's pixel space.
- `nspire_save_document(path: str)` and `nspire_open_document(path: str)` (absolute `.tns` paths; validate).
- `nspire_dismiss_dialog()` → press Enter/Escape on the foreground modal (best effort) and report.

Tool descriptions must be written for an LLM: what it does, when to use it, limitations (non-CAS, GUI focus is
stolen while running, one action at a time).

## Out of scope / do not do
- Do not generate `.tns` binaries directly (format is encrypted/undocumented here). Saving goes through the app.
- No network at runtime. No writes outside the repo except user-requested save paths and temp files.
- No `--yolo` style shell use from the server; no `subprocess` other than launching the app exe.

## Done when
- `python -m pytest -q` passes (non-GUI tests).
- `python scripts/build_docs.py --pdf-dir <dir>` produces sections.json with ≥150 sections; searching
  `drawString` returns the gc drawString section first or in top 3; `setExpression` → 3.16 section.
- Server starts over stdio and lists all tools above.
- README explains registration: `claude mcp add nspire -- <repo>\.venv\Scripts\python.exe -m nspire_mcp`
  and a generic JSON mcpServers snippet.
