---
name: nspire-studio-lua
description: Write, fix, run and test Lua scripts (script apps) for TI-Nspire CX / CX II calculators with NSpire Studio, which runs them like the TI-Nspire Student Software in Handheld view without taking over the mouse or keyboard. Two proven app templates (menu-driven solver; tabbed app with an editable table) and a condensed API reference. Use this whenever the user wants a program, app, solver, formula sheet, menu, game or interactive tool "for the calculator", "for the Nspire", "para a calculadora", a .tns file, a Script Editor script, or mentions platform.apilevel, on.paint, gc:drawString, var.store or the TI-Nspire Lua API, even if they don't say "Lua". Also use it to read, modify or debug an existing .tns (Lua, Notes or Calculator pages).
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
   - Handheld font sizes 7, 9, 10, 11, 12, 24; `pcall` around solvers.
   - **Every program gets a hint bar** at the bottom of every screen (see "Hint bar" below). No
     exceptions: games, one-screen tools and menus too.
   - Text the user will read on the calculator: short lines (≈45 chars at size 9), ASCII-safe if the
     user's language has accents and the font may lack them.
4. **Verify** — pick the branch that matches the tools you have:
   - **With the `nspire-studio` MCP tools** (NSpire Studio): `lua_check_syntax` →
     `nspire_run_lua_script` (puts the code on a Lua page and runs it; returns the console output, any
     error and a screenshot) → `nspire_screenshot` shows the handheld screen pixel for pixel as the
     TI software draws it (320×240, tab bar included) → drive the app with `nspire_send_keys`
     (e.g. `["down","enter"]`, single characters go to `on.charIn`), `nspire_paste_text` and
     `nspire_click` (x, y as fractions of the 318×212 page, or pixels with `relative: false`) and
     screenshot again. Visit every screen and state (selection on each field, editing, a wrong
     value, a finished result) and read the hint bar each time: it must say what to do next. Timers do not run on their own here: `nspire_step_timer` fires `on.timer`
     `ticks` times, so animations are reproducible. `nspire_get_variables` lists the math variables
     the script stored; `nspire_calculate` evaluates on a Calculator page with the same variables.
     `lua_api_search` / `lua_api_get_section` give the official wording for any API question.
     To learn from an existing app: `nspire_open_document` on the .tns (TI's encrypted files work),
     `nspire_list_pages` / `nspire_select_page`, then `nspire_get_script_source`. Save with
     `nspire_save_document` to a new path; never over the user's original file without asking.
     If the NSpire Studio window is open, the tools act on it live; otherwise they run headless.
     Nothing takes over the mouse, keyboard or clipboard.
   - **Without them** (Claude.ai): check syntax with a Lua 5.1 interpreter if one is available
     (`luac -p file.lua`), walk through the handlers mentally for nil globals, then give the user the
     full script and these steps: open TI-Nspire → Insert → Script Editor → Insert Script → paste →
     Ctrl+S (Set Script) → close the editor → File → Save (.tns) → send to the calculator with
     TI-Nspire Computer Link / the Student Software's content tab.
5. **Put it on the calculator** when the user asks and one is plugged in by USB (`nspire-studio`
   tools). No window is needed: everything runs headless unless the user asks to see the app, then
   call `nspire_open_window` first and the same calls act on the window. The usual flow is
   `nspire_run_lua_script` → `nspire_send_to_handheld` with `remote_path` and `save_copy_to` (a
   copy on the computer, e.g. `Documents/NSpire Studio CX/<name>.tns`), which saves and sends in
   one call. In detail: `nspire_list_handhelds`, then `nspire_list_handheld_files` (`/` is My Documents) to see
   the folders, then `nspire_send_to_handheld` with `remote_path` such as `/Physics/projectile.tns`
   (the folder the user named; missing folders are created). It never replaces a file unless you pass
   `overwrite: true`, which needs the user's go-ahead for that file. `ok` means the calculator lists
   the file afterwards. If it says the USB port is locked, the TI-Nspire software is open: ask the
   user to close it. Tell the user where the file is (Home → My Documents → folder).
   `nspire_get_handheld_file` copies a file from the calculator to the computer (`save_to`;
   `open: true` also opens it, e.g. to read or improve the user's existing app).
   `nspire_delete_handheld_item` removes a file or folder, only one the user named and asked to
   delete (it cannot be undone; a folder with contents needs `recursive: true`).
6. **Deliver** the complete script (never a diff the user must merge by hand on a calculator), a
   one-line key guide (what Enter/Esc/arrows do), and which variables it publishes, if any.

## Modifying an existing app

Read the whole script first; keep its structure and naming. Big single-file apps often repeat one
framework across pages — change it consistently. When the user shares a .tns without the tools, ask
them to open it, Insert → Script Editor → Edit Script, select all, and paste the code into the chat.

## Hint bar (required in every program)

The user should never have to guess what to press or what to type. The last line(s) of every
screen explain the screen as it is right now:

- **Where:** a bar at the bottom of every screen (light background, thin line on top, size 9),
  1–2 lines, never blank. Content above it must not draw under it (clip to `H - barHeight`).
- **What it says depends on the state:**
  - Nothing selected / start of a screen: how to begin ("Enter: choose a topic | Esc: back").
  - A field or cell selected: what it means, its unit and an example value, then the keys
    ("Row 2, L: bar length (m), e.g. 2.5. Enter: edit | Arrows: move").
  - Editing: what is being typed, and "Enter: save | Esc: cancel".
  - Special cases explained where they happen (e.g. in a structures app, on a spring row it says
    how to enter K, with a worked example).
- **After every action, feedback** in place of the hint until the next key: green for done
  ("Saved. Results updated on the Result tab."), red for an error that says how to fix it
  (`"abc" is not a number. Type digits, e.g. 2.5`, "Weight can't be negative: use 0 or more.").
  Never a bare "Error" or a Lua message.
- **Wording:** the user's language; short words; keys as the user sees them (Enter, Esc, Tab,
  Arrows, [ ], menu, digits); separate key hints with " | " (the wrapper collapses spaces).
- Templates: `tabbed-grid.lua` has `HINT`, `say(text, "ok"|"error"|"info")`, `drawHintBar()`, a
  `hint(app)` per tab and a `hint` per column; `menu-solver.lua` has `drawFooter()` with the keys
  plus a per-field hint box and a red input error. Without a template, paste this:

```lua
local HINT = { text = nil, kind = "info" }   -- feedback from the last action; nil = screen hint
local HINT_COLORS = { info = { 30, 60, 120 }, ok = { 0, 110, 40 }, error = { 190, 0, 0 } }
local function say(text, kind) HINT.text, HINT.kind = text, kind or "ok" end
local function drawHintBar(gc, W, H, text, kind)   -- returns the bar height
  gc:setFont("sansserif", "r", 9)
  local lines, cur = {}, ""
  for wd in tostring(text or ""):gmatch("%S+") do
    local try = cur == "" and wd or (cur .. " " .. wd)
    if gc:getStringWidth(try) > W - 8 and cur ~= "" then lines[#lines + 1] = cur; cur = wd else cur = try end
  end
  if cur ~= "" then lines[#lines + 1] = cur end
  while #lines > 2 do table.remove(lines) end
  local lh = gc:getStringHeight("Ag"); local bh = math.max(1, #lines) * lh + 2
  gc:setColorRGB(232, 236, 244); gc:fillRect(0, H - bh, W, bh)
  gc:setColorRGB(150, 160, 180); gc:drawLine(0, H - bh, W, H - bh)
  local c = HINT_COLORS[kind] or HINT_COLORS.info; gc:setColorRGB(c[1], c[2], c[3])
  for i, l in ipairs(lines) do gc:drawString(l, 4, H - bh + 1 + (i - 1) * lh, "top") end
  return bh
end
-- in on.paint: local bh = drawHintBar(gc, W, H, HINT.text or screenHint(), HINT.text and HINT.kind or "info")
-- at the start of every key / mouse handler: HINT.text = nil  (then say(...) after the action)
```

## Style the templates follow

- Colour constants in one table; header bar coloured per topic group; selected row inverted.
- Hint bar at the bottom of every screen (rules above).
- Result lines use `=== title ===`, `>> highlight`, `---` separator, `**bold` (tabbed renderer).
- Show the formula with the numbers substituted, then the result — students copy the steps.
