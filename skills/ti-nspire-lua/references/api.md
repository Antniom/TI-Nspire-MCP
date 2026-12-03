# TI-Nspire Lua API — condensed reference

A working summary of the TI-Nspire scripting API (TI-Nspire Scripting API Reference Guide). "L" = the
`platform.apiLevel` that introduced it. When the `nspire` MCP tools are connected, `lua_api_search` /
`lua_api_get_section` return the full official text for any entry below.

## Contents
1. Script environment
2. Event handlers (`on.*`)
3. Graphics context (`gc`)
4. platform / window
5. Math variables (`var`)
6. Math server (`math.eval`)
7. Timer, cursor, clipboard, document, toolpalette
8. Strings, images, classes, D2Editor
9. Touch and physics (brief)

## 1. Script environment

- Lua 5.1. Not available: `io`, `os`, `file`, `debug`, `dofile`, `loadfile`, `module`, `package.*`.
  No files, no clock other than `timer.getMilliSecCounter()`.
- First line: `platform.apilevel = '2.0'` (documented as `platform.apiLevel`; both spellings appear
  in scripts). Without it the script uses the level it was created with. Common choices: `'2.0'`
  (wide compatibility, CX and CX II) or `'2.7'` (newest features, recent OS only).
- Screen of a full page on the handheld: about 318 × 212 px. Always read the real size from
  `platform.window:width()/height()` inside `on.paint` or `on.resize`; split screens and the desktop
  software give other sizes.
- The script runs top to bottom once at load, then everything happens in event handlers.

## 2. Event handlers (`on.*`)

Define a handler by assigning a function to `on.<name>`. The common ones (the guide also lists
`on.destroy`, `on.getSymbolList`, `on.createMathBox`, `on.propertiesChanged`):

| Handler | When |
|---|---|
| `on.construction()` | first, when the app is created (L2.0) |
| `on.create()` | after construction (older scripts) |
| `on.restore(t)` | document reopened; `t` is what `on.save` returned |
| `on.save()` | document saved / app copied — return a table of state |
| `on.resize(w, h)` | window size changed |
| `on.activate()` / `on.deactivate()` | page gains / loses the active state |
| `on.getFocus()` / `on.loseFocus()` | keyboard focus |
| `on.paint(gc)` | redraw — the only place with a valid `gc` |
| `on.timer()` | each `timer.start(period)` tick |
| `on.arrowKey(key)` | "up" / "down" / "left" / "right" (unless a specific handler below exists) |
| `on.arrowUp/Down/Left/Right()` | per-arrow alternatives |
| `on.enterKey()`, `on.returnKey()` | Enter / Return |
| `on.escapeKey()`, `on.tabKey()`, `on.backtabKey()` | Esc, Tab, Shift+Tab |
| `on.backspaceKey()`, `on.deleteKey()`, `on.clearKey()` | editing keys |
| `on.charIn(ch)` | any typed character (UTF-8; may be several bytes or a name like "sin") |
| `on.contextMenu()`, `on.help()` | context menu key, help |
| `on.mouseDown(x,y)`, `on.mouseUp(x,y)`, `on.mouseMove(x,y)` | pointer / touch |
| `on.rightMouseDown/Up(x,y)`, `on.grabDown/Up(x,y)` | right click, grab (hand) |
| `on.varChange(list)` | a `var.monitor`ed variable changed; return 0 to accept |
| `on.cut()`, `on.copy()`, `on.paste()` | Edit menu actions |
| `on.keyboardUp/Down()` | on-screen keyboard (touch, L2.2) |

There is no `on.keyDown`, `on.periodKey` or `on.negKey`: the period and the (−) key arrive in
`on.charIn` (the negative sign as U+2212 "−", bytes `\226\136\146`).

## 3. Graphics context (`gc`, inside `on.paint` only)

- `gc:setColorRGB(r, g, b)` — 0–255 each.
- `gc:setFont(family, style, size)` — family "sansserif" or "serif"; style "r", "b", "i", "bi";
  handheld sizes only 7, 9, 10, 11, 12, 24 (others are approximated). Returns the previous font.
- `gc:drawString(text, x, y [, align])` — align "top", "middle", "bottom", "baseline"; returns the x
  after the text. Use "top" so y is the top of the text box.
- `gc:getStringWidth(s)`, `gc:getStringHeight(s)` — measure with the current font.
- `gc:drawLine(x1,y1,x2,y2)`, `gc:drawRect(x,y,w,h)`, `gc:fillRect(x,y,w,h)`
- `gc:drawArc(x,y,w,h,start,arc)`, `gc:fillArc(...)` — angles in degrees.
- `gc:drawPolyLine({x1,y1,...})`, `gc:fillPolygon({x1,y1,...})`
- `gc:setPen(thickness, style)` — "thin"/"medium"/"thick", "smooth"/"dotted"/"dashed".
- `gc:clipRect("set", x,y,w,h)` / `gc:clipRect("reset")` — clip a scrolling region.
- `gc:drawImage(img, x, y)`

## 4. platform / window

- `platform.window:invalidate([x,y,w,h])` — request a repaint. Call it after every state change;
  drawing outside `on.paint` is not possible.
- `platform.window:width()/height()`, `platform.window:setFocus(bool)` (L2.0)
- `platform.window:setBackgroundColor(0xRRGGBB)` (L2.4)
- `platform.isColorDisplay()`, `platform.hw()` (L2.0), `platform.isDeviceModeRendering()`,
  `platform.isTabletModeRendering()` (L2.2)
- `platform.withGC(fn, ...)` (L2.0) — run `fn(..., gc)` with a temporary gc, e.g. to measure text
  outside `on.paint`.
- `platform.registerErrorHandler(fn(line, msg, callStack, locals))` (L2.0) — catch runtime errors;
  return true to suppress the default error dialog.

## 5. Math variables (`var`) — share values with Calculator, Graphs, Lists pages

- `var.store(name, value)` — numbers, strings and flat lists (`{1, 2, 3}`; `{1, "x"}` also works). Keyed
  tables lose their keys silently and nested tables return `"cannot store"` (see pitfalls.md); see `var.storeAt`
  for list/matrix elements. **Not** general Lua tables (nested, string keys, mixed). Returns `nil` on success or an error message (no exception),
  so check the return value when it matters.
- `var.recall(name)` → value, or `nil, err` if no Lua equivalent. `var.recallStr(name)` → string form.
- `var.storeAt(name, value, col [, row])`, `var.recallAt(name, col [, row])` (L2.0) — list/matrix
  elements.
- `var.list()` — names of all variables. `var.makeNumericList(name)` (L2.0).
- `var.monitor(name)` / `var.unmonitor(name)` + `on.varChange(names)` — react to other pages.
- Persist the app's own state with `on.save()` returning a table and `on.restore(t)`; that keeps Lua
  tables inside the .tns document. Call `document.markChanged()` so the user is asked to save.

## 6. Math server (`math.eval`) — uses the document's math engine

- `math.eval(expr)` → result as a Lua value, or `nil, err`. `math.evalStr(expr)` → string. (L2.0)
- `math.evalStr` writes negative numbers with "−" (U+2212): replace `^f` with "-" before
  `tonumber`.
- Not usable during script loading or in `on.restore`; call it from event handlers.
- `math.getEvalSettings()` / `math.setEvalSettings(t)` (L2.0) — angle mode, display digits, etc.
- With CAS software `math.evalStr` can return exact/symbolic forms; non-CAS returns numbers.

## 7. Timer, cursor, clipboard, document, toolpalette

- `timer.start(seconds)` (≥ 0.01), `timer.stop()`, `on.timer()`;
  `timer.getMilliSecCounter()` for elapsed time. Only one timer per script. Calling `timer.start`
  inside `on.timer` is allowed only as its last statement.
- `cursor.set(name)` ("default", "hand pointer", "crosshair", "hand open", "hand closed", …), `cursor.show()`,
  `cursor.hide()`.
- `clipboard.addText(s)`, `clipboard.getText()`.
- `document.markChanged()`.
- `toolpalette.register({ {"Menu", {"Item", fn}, {"Item 2", fn}}, ... })` — the page's Menu key;
  `fn(toolboxName, itemName)`. Call at top level (not in `on.paint`). Up to 15 menus × 30 items.
  `toolpalette.enable(menu, item, bool)`, `enableCut/Copy/Paste(bool)`.

## 8. Strings, images, classes, D2Editor

- `string.uchar(n, ...)` → UTF-8 string, `string.usub(s, i, j)` UTF-8-aware substring,
  `string.split(s [, delim])`. Standard `string.*` only knows the 26 Latin letters for case/classes.
- `image.new(data)` → image; `img:width()`, `img:height()`, `img:copy(w,h)` (scale),
  `img:rotate(deg)` (L2.0). Draw with `gc:drawImage`.
- `class([parent])` — simple OOP: `Button = class(Widget)`; `function Button:init(...) end`;
  `Button(...)` creates an instance.
- `D2Editor.newRichText()` — a native text box (text entry, math boxes):
  `:move(x,y)`, `:resize(w,h)`, `:setText(s)`, `:getText()`, `:setReadOnly(b)`, `:setFocus(b)`,
  `:setTextChangeListener(fn)`, `:createMathBox()` (L2.0), `:setExpression(s)`, `:getExpression()`.
  It draws itself; do not paint over it.

## 9. Touch and physics (brief)

- `touch.enabled()`, `touch.showKeyboard(b)`, `touch.isKeyboardVisible()` (L2.2) — iPad app only;
  safe no-ops elsewhere.
- `physics.*` (L2.0) — a Chipmunk 2D rigid-body engine: `physics.Space()`, `physics.Body(m, I)`,
  `physics.CircleShape`, `PolyShape`, `SegmentShape`, joints/springs, `space:step(dt)`. Drive the
  simulation from `on.timer`.
