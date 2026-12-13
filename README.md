# NSpire Studio plugin (TI-Nspire)

A Claude plugin (Claude Code, Claude desktop / Cowork) for TI-Nspire CX / CX II work, built on
NSpire Studio instead of the TI-Nspire CX Student Software. Ask for a program; Claude writes it,
runs and tests it on an emulated handheld screen, saves it as a .tns and, if you want, puts it on
your calculator over USB in the folder you name.

| Part | What it does |
|---|---|
| Skill `nspire-studio-lua` | How to write TI-Nspire Lua: workflow, condensed API reference, pitfalls checked in the TI software, two app templates |
| MCP server `nspire-studio` | `server/nspire-studio.exe --mcp`: runs Lua scripts, renders the handheld screen as TI draws it, sends keys/clicks/timer ticks, evaluates on a Calculator page, opens TI's (encrypted) .tns files, saves .tns, searches the Lua API docs |

Unlike version 0.1 of this plugin (which drove TI's own software) it needs no TI software, no
Python and no consent dialog: nothing moves
the mouse, presses keys in other windows or touches the clipboard. If the NSpire Studio window is
open, the tools act on it live (port 47821, `NSPIRE_STUDIO_PORT` to change); otherwise they run
headless inside the server.

## Install

**Claude Code, from the marketplace**

```
/plugin marketplace add Antniom/Antonio_Coelho_AI_Stuff
/plugin install ti-nspire@antonio-coelho-ai-stuff
```

**Claude desktop / Cowork**: add the marketplace `Antniom/Antonio_Coelho_AI_Stuff` in the plugin
settings and install it (listed as `ti-nspire`).

**From a clone**: `claude --plugin-dir <path-to-clone>` for one session.

Windows only (the server is a Windows executable).

The plugin is the whole app: `server/nspire-studio.exe` is NSpire Studio itself. Nothing else needs
installing. The MCP server runs it headless, and the `nspire_open_window` tool opens its window
(with the current document) when the user wants to watch or edit by hand; from then on every tool
acts on that window. The window is started so that it outlives the MCP session where Windows
allows it; some clients run their servers in a job that closes everything with the session, and
then the window closes too.

### Other MCP clients (Antigravity, Cursor, VS Code, ...)

Unzip `nspire-studio.plugin` anywhere and point the client at the exe. Most clients take this
shape (Antigravity's `mcp_config.json`, Cursor's `mcp.json`, Claude desktop's config):

```json
{
  "mcpServers": {
    "nspire-studio": {
      "command": "C:\\path\\to\\nspire-studio\\server\\nspire-studio.exe",
      "args": ["--mcp"]
    }
  }
}
```

The tools work the same there. The skill (`skills/nspire-studio-lua`) is Claude's format; for
another assistant, give it `references/api.md` and `references/pitfalls.md` as context.

### What it uses from the computer

- **No TI-Nspire OS file is needed.** The Catalogue and Units lists are built in. Only
  `nspire_os_info`, `nspire_os_export_library` and `nspire_os_install_workspace` use an OS file
  (`NSPIRE_STUDIO_OS`, `Documents\NSpire Studio CX\Downloads`, or the TI-Nspire software's folder),
  because TI's example and library documents are inside it and are TI's to distribute.
- **TI's fonts**, when installed (Windows fonts or the TI-Nspire software), make the screenshots
  pixel-exact. Without them text is drawn with approximate widths; results are unaffected.

## Build

`server/nspire-studio.exe` is built from the NSpire Studio sources (Rust; not in this repository)
with `cargo build --release`, then copied here.

## Lua API documentation

`lua_api_search` uses a built-in summary of the API. It switches to TI's full guides when it finds
their index: `NSPIRE_DOCS_PATH`, `docs\sections.json` next to the exe, or the index the `ti-nspire`
plugin builds in `%LOCALAPPDATA%\nspire-mcp\docs\`.

## Tools

`nspire_open_window`, `nspire_status`, `nspire_launch`, `lua_check_syntax`, `nspire_run_lua_script`, `nspire_screenshot`,
`nspire_get_console`, `nspire_get_script_source`, `nspire_send_keys`, `nspire_paste_text`,
`nspire_click`, `nspire_step_timer`, `nspire_calculate`, `nspire_get_variables`,
`nspire_set_variable`, `nspire_open_document`, `nspire_save_document`, `nspire_list_pages`,
`nspire_select_page`, `nspire_add_page`, `nspire_get_page`, `nspire_set_graph`,
`nspire_set_cells`, `nspire_set_page_text`, `nspire_dismiss_dialog`, `lua_api_search`,
`lua_api_get_section`, `lua_api_list_sections`, `nspire_list_handhelds`,
`nspire_list_handheld_files`, `nspire_send_to_handheld`, `nspire_create_handheld_folder`,
`nspire_delete_handheld_item`, `nspire_get_handheld_file`,
`nspire_os_catalogue_search` and OS tools.

- **Sending to a calculator:** with a TI-Nspire CX / CX II plugged in by USB,
  `nspire_send_to_handheld` saves the document (or any .tns) into the folder you name, e.g.
  `/Physics/projectile.tns`, creating missing folders. It never replaces an existing file unless
  `overwrite: true`, and it reports success only after the calculator lists the file. The TI-Nspire
  software holds the USB port while it is open, so close it first. `nspire_delete_handheld_item`
  deletes a file or folder (a folder with contents only with `recursive: true`) and checks it is
  gone; it cannot be undone, so agents are told to delete only what the user asked for.
  `nspire_get_handheld_file` copies a file from the calculator to the computer (and can open it).
- **Headless or with the window:** all of this works without opening a window. "Make me a
  program and put it on my calculator" is `nspire_run_lua_script` then `nspire_send_to_handheld`
  with `save_copy_to` (copy on the computer) and `remote_path`. To watch it, ask the agent to open
  the window (`nspire_open_window`); the same tools then act on it. Windows only (WinUSB; the
  calculator's driver comes with the TI-Nspire software or TI Connect CE).
- **Catalogue and Units** lists are built in (from OS 6.4): no OS file needed.

- `nspire_set_page_text` sets a Notes page's text, a Program Editor page's code or a Python
  page's code. A program page starting with `Define name(...)=` is stored at once (as TI's Check
  Syntax & Store), so the Calculator and Lua can call it.
- `nspire_save_document` writes a TI-format .tns that TI-Nspire software and handhelds open: Lua,
  Notes, Calculator history, Graphs, Lists, Program and Python pages (Func pages are saved stored,
  so they work as soon as the file opens; Python pages are saved the way TI saves them and run
  there). Studio runs Python pages with the computer's Python, which lacks TI's modules
  (`ti_draw`, `ti_system`, ...): check those on the calculator. The Lua page keeps the level of
  its `platform.apilevel = '…'` line, which TI follows.
- On a Lua page the Menu key opens the script's `toolpalette` menu, drawn like TI's.
- `nspire_run_lua_script`, `nspire_send_keys` and `nspire_step_timer` return `speed`: an
  uncalibrated estimate of the heaviest handler's time on a CX II, with warnings when a handler
  may freeze the handheld or `on.timer` can't keep up. `handheld_speed_test.tns` (in the repo)
  measures the real numbers on a calculator.

## Pages other than Lua

The Calculator, Graphs and Lists & Spreadsheet pages work as on TI, and are linked the same way:

- A function graphed as f1 is `f1(x)` everywhere else, and `f2(x):=x+1` in the Calculator shows
  up on the Graphs page.
- A named column is a list variable (and assigning the list rewrites the column). Column formulas
  in the `=` row, such as `=hi*2` or `=a[]+1`, fill their column live.
- `nspire_send_keys` / `nspire_paste_text` drive these pages with the handheld's keys: the
  Calculator entry line, the Graphs entry line (tab), the Lists cursor and cell editing.
- Errors open TI's error box in the screenshot; enter, esc or `nspire_dismiss_dialog` closes it.
  A syntax error (or a CAS-only function) keeps the entry line and records nothing; other errors
  are recorded with the message as the result, as TI does.

## Licences

The server contains Chipmunk 5.3.4 (MIT, © Scott Lembcke; `licenses/chipmunk-LICENSE.txt`) and
Lua 5.1 (MIT, © Lua.org, PUC-Rio).
