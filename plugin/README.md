# ti-nspire plugin

Write Lua apps for TI-Nspire CX / CX II calculators, and (on Windows) let Claude drive the
TI-Nspire CX Student Software to run, test and save them.

## What's inside

| Part | What it does | Where it works |
|---|---|---|
| Skill `ti-nspire-lua` | How to write TI-Nspire Lua: workflow, condensed API reference, pitfalls, two app templates (menu solver, tabbed editable table) | Claude.ai, Cowork, Claude Code |
| MCP server `nspire` | 17 tools: search the official Lua API guide, syntax-check Lua, launch TI-Nspire, run a script and read its console, screenshot, calculate, open/save .tns, read a page's Lua source | Cowork and Claude Code on Windows with TI-Nspire CX Student Software installed |

Claude.ai (web) cannot reach programs on your PC, so there you get the skill only: Claude writes the
script and tells you how to paste it into the Script Editor.

## Install

**Claude Code** — `claude --plugin-dir <path>\ti-nspire` for one session, or add the folder to a
local marketplace and `/plugin install ti-nspire`.

**Cowork / Claude desktop** — install `ti-nspire.plugin` from the app's plugin settings (upload /
install from file). *Untested so far:* whether the app starts the plugin's local `nspire` server on
your PC; if the tools don't appear there, the skill still works and Claude Code gets the full set.

**Claude.ai** — upload `ti-nspire-lua-skill.zip` as a custom skill (Settings → Capabilities → Skills;
the menu names may differ slightly).

### Requirements for the MCP server

- Windows 10/11 with TI-Nspire CX Student Software installed.
- Python 3.10+ on PATH as `python` (python.org installer, "Add to PATH").
- First start installs its packages (mcp, mss, pywin32, lupa) into
  `%LOCALAPPDATA%\nspire-mcp\venv-…`: about a minute, needs internet. If the client times out on
  that first start, restart it once the install has finished.

## Safety: Claude controls your mouse and keyboard

The GUI tools work by clicking and typing into TI-Nspire. Before the first one runs, a Windows
dialog asks for your consent; while Claude works, don't touch the mouse or keyboard. Every action
has a hard time limit and stops if TI-Nspire loses focus. Logs: `%LOCALAPPDATA%\nspire-mcp\logs`.
When the Claude desktop app starts the server, Windows redirects that folder to
`%LOCALAPPDATA%\Packages\Claude_…\LocalCache\Local\nspire-mcp` (the Python environment lives there
too in that case).

Environment variables: `NSPIRE_MCP_GUI_CONSENT=1` (skip the dialog), `NSPIRE_MCP_ACTION_TIMEOUT_S`
(default 15), `NSPIRE_MCP_LOG_DIR`, `NSPIRE_EXE` (path to the TI-Nspire executable if not found).

## Note on the bundled API guide

`docs/generated/sections.json` is text extracted from TI's *TI-Nspire Scripting API Reference
Guide* for the search tools. Fine for personal use; check TI's terms before publishing the plugin.
