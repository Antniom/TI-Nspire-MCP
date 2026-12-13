# TI-Nspire Lua pitfalls and patterns

Lessons from real TI-Nspire CX study apps and from running scripts in the desktop software.

## Things that silently break

- **`var.store` with a Lua table that is not a flat list.** Checked in TI-Nspire CX Student Software:
  `var.store("v", {a = 1})` returns nil (looks like success) but `var.recall("v")` gives an empty
  table: the keyed data is silently dropped. `var.store("v", {{a = 1}, {b = 2}})` returns the string
  `"cannot store"` and stores nothing. Flat lists work, mixed too: `{1, 2, 3}` and `{1, "x"}` come
  back intact. Keep app state (records, nested tables) in `on.save()` / `on.restore(t)`; use
  `var.store` to publish numbers, strings and flat lists to other pages.
- **Handlers that do not exist.** `on.keyDown`, `on.periodKey`, `on.negKey` are never called. Typed
  ".", "-" and the (−) key arrive in `on.charIn`.
- **The TI minus sign.** The negative key and `math.evalStr` use U+2212 "−" (`"\226\136\146"`).
  `tonumber("−3")` is `nil`. Normalise before parsing:
  `s = s:gsub("\226\136\146", "-"):gsub(",", ".")` (the comma handles decimal-comma locales).
- **Forgetting `platform.window:invalidate()`.** State changes but the screen does not update until
  something else repaints.
- **Using `gc` outside `on.paint`.** Store state, invalidate, and draw everything in `on.paint`.
  Use `platform.withGC` if you need to measure text elsewhere.
- **`math.eval` during load or in `on.restore`.** Not available there; call it from an event handler.
- **CAS functions on a non-CAS calculator.** `math.eval("zeros(x^2-3*x+2,x)")` returns `nil, 1040` on
  a CX II (non-CAS); a program that prints the result shows "nil". Use `polyRoots`, `nSolve`, `nInt`,
  `nDerivative`, `nfMin/nfMax` (see api.md §6) and always handle a nil result.
- **Slow handlers.** The handheld runs Lua far slower than a PC. NSpire Studio's results carry a
  `speed` field: an estimate (uncalibrated) of how long the heaviest handler takes on a CX II, with a
  warning past 0.5 s or when `on.timer` can't keep up with `timer.start`. Spread heavy work over timer
  ticks, cache `math.eval` results, and avoid per-pixel `math.eval` in `on.paint`.
- **Font sizes.** On the handheld only 7, 9, 10, 11, 12 and 24 exist. A size 8 that looks fine on the
  desktop gets substituted on the calculator and text may overlap.
- **Unavailable libraries.** No `io`, `os`, `debug`, `package`, `dofile`, `loadfile`. `os.time()` and
  `os.clock()` crash the script; use `timer.getMilliSecCounter()`.
- **Global name clashes.** Big single-file apps reuse names like `state`, `keys`, `gc`. Make helpers
  `local` and declare them before the code that calls them (a `local function` defined later is
  invisible to code above it, so the call hits a nil global).

## Screen and layout

- Design for 318 × 212 px but read the real size in `on.paint`/`on.resize`; the desktop software and
  split pages give other sizes.
- Header + footer + content: keep a fixed header (~14 px) and footer (~12 px) with key hints such as
  "ENTER=next  ESC=back". Users on a handheld need the hint.
- Long text: keep a list of lines plus a scroll offset; draw only visible lines; arrows scroll.
  Word-wrap with `gc:getStringWidth`. Clip scrolled regions with `gc:clipRect`.
- Tables: fixed column widths, 18 px rows, highlighted selected cell, `clipText` with "..." for
  overflow.
- Line conventions used by the templates' renderers: `=== title ===` (bold, coloured),
  `>> highlight`, `---` (separator), `**bold line`.

## Input on a calculator

- No text fields by default: keep an edit buffer string, append in `on.charIn`, trim in
  `on.backspaceKey`, commit on Enter or arrow, cancel on Esc. Draw the buffer with a trailing `_`.
- Validate on commit and show a message line instead of crashing. Wrap solver code in `pcall` and
  print the error on screen.
- Accept "3,5", "3.5", "−2", "1/4" where it makes sense (see `parseNum` in `menu-solver.lua`).
- Let the first typed key replace a default value; it is what users expect.
- Support both keys and touch/mouse: register clickable boxes during paint (a hit-test list) and look
  them up in `on.mouseDown`.
- A native text box alternative is `D2Editor.newRichText()`; it handles typing and math templates
  but is harder to lay out.

## Structure that scales

- One `state` table, one `on.paint` that dispatches on `state.screen` (menu / input / result …), or a
  tab framework where each tab provides `render` or `getLines` plus optional key handlers
  (`tabbed-grid.lua`).
- Keep the domain engine (formulas, matrices) separate from the UI; the templates mark the
  replaceable part.
- Table-driven content: menus, input fields `{label, default, hint}` and text pages as data tables,
  so adding a topic is adding a table entry.
- Several apps in one .tns: one script per page; each page's script is independent (no shared
  globals between pages). Share numbers through math variables (`var.store` / `var.recall` /
  `var.monitor`).

## Debugging

- Without the MCP tools: syntax-check locally if a Lua 5.1 interpreter is available (`luac -p`),
  then paste into Insert → Script Editor → Insert Script, press Ctrl+S (Set Script) and read the
  Console pane for `print` output and errors.
- `platform.registerErrorHandler` (L2.0) can show errors on screen instead of a dialog.
- `print(...)` goes to the Script Editor console only, never to the page.

## physics (checked on a CX II)

- **Static ground:** a shape made with a `nil` body is fixed in place. Add it with
  `space:addStaticShape(shape)`; `shape:body()` stays `nil`. Bodies resting on it never fall
  asleep on TI.
- **PolyShape winding:** vertices must go clockwise, or TI errors "polygon is concave or has a
  reversed winding". Fewer than 3 vertices: "bad argument #2 to 'PolyShape' (number of vertices
  must be >= 3)".
- **segmentQuery** calls your function twice for every shape it hits; count hits by shape, not by
  calls. `pointQuery` calls it once.
- **Collision callbacks:** `begin` and `preSolve` must return `true` to keep the collision;
  returning nothing rejects it. An error inside a callback propagates out of `space:step`.
- **Vect** has `+`, `-`, unary `-` and `==` only; scale with `v:mult(k)`, not `v*k`.
- **Infinity prints as `9ᴇ999`** on TI (`tostring(math.huge)` and `string.format("%g", ...)`
  give `9` + TI's ᴇ glyph + `999`); NaN prints as `undef`. Don't parse those strings as numbers.
