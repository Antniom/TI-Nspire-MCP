---
name: ti-nspire-lua
description: Write, fix and run Lua scripts (script apps) for TI-Nspire CX / CX II calculators and the TI-Nspire Student Software, with two proven app templates (menu-driven solver; tabbed app with an editable table) and a condensed API reference. Use this whenever the user wants a program, app, solver, formula sheet, menu, game or interactive tool "for the calculator", "for the Nspire", "para a calculadora", a .tns file, a Script Editor script, or mentions platform.apilevel, on.paint, gc:drawString, var.store or the TI-Nspire Lua API — even if they don't say "Lua". Also use it to read, modify or debug an existing .tns Lua app.
---

# TI-Nspire Lua apps

TI-Nspire script apps are single Lua 5.1 files that run inside a document page. The platform calls
event handlers (`on.paint`, `on.enterKey`, `on.charIn`, …); the script keeps state, calls
`platform.window:invalidate()`, and draws everything in `on.paint(gc)`. No `io`/`os`, a ~318×212 px
screen, keypad input. Most mistakes come from treating it like desktop Lua — read
`references/pitfalls.md` before writing anything non-trivial.

## Files in this skill

- `templates/menu-solver.lua` — menu → step-by-step numeric input with hints → scrollable result,
  plus static text pages (notes/theory). Best for formula solvers, exam helpers, calculators with
  several topics.
- `templates/tabbed-grid.lua` — tab bar, editable data grid (keys + touch), +Row/−Row buttons,
  computed result tabs, a "Copy" tab with everything on one page, results published to math
  variables. Best for engineering/data tools where the user enters a table and reads several outputs.
- `references/api.md` — condensed API: handlers, `gc`, `var`, `math.eval`, timer, toolpalette,
  D2Editor, image, physics, with API levels.
- `references/pitfalls.md` — what silently breaks, layout and input patterns, debugging.

Both templates were distilled from real student apps (a management-control solver and a 2D FEA
toolkit) with the course data removed. They run as-is, so start from one, keep its framework, and
replace the marked "your data/engine" parts.

## Workflow

1. **Pin down the app.** Which topics/screens, what the user types, what is computed and shown, and
   whether other pages (Calculator, Graphs) should see the results. Ask only what you cannot infer.
2. **Pick a template** (or none, for tiny scripts or games). Read it fully before editing; reuse its
   UI framework, number parsing and line-format conventions rather than rewriting them.
3. **Write the script.**
   - First line `platform.apilevel = '2.0'` unless the user needs a newer feature (check its level in
     `references/api.md`).
   - Everything `local`; helpers defined above their first use.
   - Domain logic in plain functions that return numbers/lines; UI only renders.
   - Numbers from the user go through one parser that accepts `,` decimals and the TI minus "−".
   - Persist with `on.save`/`on.restore`; `var.store` only for numbers, strings and flat lists
     (keyed or nested tables are lost).
   - Handheld font sizes 7, 9, 10, 11, 12, 24; key hints in a footer; `pcall` around solvers.
   - Text the user will read on the calculator: short lines (≈45 chars at size 9), ASCII-safe if the
     user's language has accents and the font may lack them.
4. **Verify** — pick the branch that matches the tools you have:
   - **With the `nspire` MCP tools** (TI-Nspire Student Software on Windows): `lua_check_syntax` →
     `nspire_run_lua_script` (pushes the code into the Script Editor and runs it) → read
     `console_new`/`error` → `nspire_screenshot` to see the page → drive it with `nspire_send_keys`
     (e.g. `["down","enter"]`) and screenshot again. Fix and rerun until the screens look right.
     `lua_api_search` / `lua_api_get_section` give the official wording for any API question.
     To learn from an existing app: `nspire_open_document` on the .tns, then
     `nspire_get_script_source` reads the Lua of the page shown. Save with `nspire_save_document`.
     The first GUI call shows a consent box on the user's PC; they must stay hands-off while the
     tools drive the app — tell them before you start.
   - **Without them** (Claude.ai, or no TI software): check syntax with a Lua 5.1 interpreter if one
     is available (`luac -p file.lua`), walk through the handlers mentally for nil globals, then give
     the user the full script and these steps: open TI-Nspire → Insert → Script Editor → Insert
     Script → paste → Ctrl+S (Set Script) → close the editor → File → Save (.tns) → send to the
     calculator with TI-Nspire Computer Link / the Student Software's content tab.
5. **Deliver** the complete script (never a diff the user must merge by hand on a calculator), a
   one-line key guide (what Enter/Esc/arrows do), and which variables it publishes, if any.

## Modifying an existing app

Read the whole script first; keep its structure and naming. Big single-file apps often repeat one
framework across pages — change it consistently. When the user shares a .tns without the tools, ask
them to open it, Insert → Script Editor → Edit Script, select all, and paste the code into the chat.

## Style the templates follow

- Colour constants in one table; header bar coloured per topic group; selected row inverted.
- Footer always shows the keys that work on this screen.
- Result lines use `=== title ===`, `>> highlight`, `---` separator, `**bold` (tabbed renderer).
- Show the formula with the numbers substituted, then the result — students copy the steps.
