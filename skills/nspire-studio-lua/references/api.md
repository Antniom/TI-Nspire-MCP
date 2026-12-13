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
  in scripts). Without it, OS 6.x runs the script at 2.7; levels above 2.7 are capped at 2.7.
  Common choices: `'2.0'` (wide compatibility, CX and CX II) or `'2.7'` (newest features, recent
  OS only). Level 1.0 has no `require`. Features appear by level: `touch`, scroll height and
  `isTabletModeRendering` 2.2; resource-only `image.new` 2.3; `setBackgroundColor` 2.5;
  `string.pack/unpack`, `platform.getDeviceID`, `require "asi"` 2.7.
- Modules come only through `require`: `require "color"` returns the colour table and creates the
  global `color` (there is no `color` before it); `require "physics"` returns `true` and creates
  `physics`; `require "strict"` returns `true`. Anything else: "module 'x' not found:".
- `gc`, `platform.window` (metatable `Widget`) and D2Editor boxes are userdata, not tables: you
  cannot add fields to them. There is no `gc:begin()`/`gc:finish()`.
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
- `platform.window:setBackgroundColor(0xRRGGBB)` (L2.5)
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
- On an error both return `nil, code` (a number): 960 undefined variable, 1090 function not defined,
  1040 "needs the CAS". NSpire Studio models the CX II (non-CAS), which answers 1040 for `zeros`,
  `solve`, `cSolve`, `cZeros`, `expand`, `cFactor`, `limit`, `taylor`, `deSolve`, `comDenom`,
  `tCollect`, `tExpand`, `impDif`, `arcLen`, `series`, `dominantTerm`, `completeSquare`, `fMax`,
  `fMin`, `polyCoeffs`, `polyDegree`, `polyQuotient`, `polyRemainder`, `polyGcd`, and `d()` is
  undefined (960/1090). Use the numeric ones instead, which work on every model:
  `polyRoots({1,-3,2})` or `polyRoots(x^2-3*x+2,x)` → `{1,2}`; `nSolve(x^2=2,x)` (optional bounds);
  `nInt(f,x,a,b)` or `∫(f,x,a,b)`; `nDerivative(f,x=a[,2])` (exact when it can be: `nDerivative(x^2,x=1)`
  = 2); `nDeriv(f,x=a)`; `nfMin/nfMax(f,x[,a,b])`; `expr|x=3 and y=2` to substitute.
  Check `math.eval`'s result for nil before using it.
- `math.random` with `math.randomseed(n)` gives the same sequence on TI and in NSpire Studio.

## 7. Timer, cursor, clipboard, document, toolpalette

- `timer.start(seconds)` (≥ 0.01), `timer.stop()`, `on.timer()`;
  `timer.getMilliSecCounter()` for elapsed time. Only one timer per script. Calling `timer.start`
  inside `on.timer` is allowed only as its last statement.
- `cursor.set(name)` ("default", "hand pointer", "crosshair", "hand open", "hand closed", "text",
  "pointer", "zoom box", …; any other name is an error), `cursor.show()`,
  `cursor.hide()`.
- `clipboard.addText(s)`, `clipboard.getText()`.
- `document.markChanged()`.
- `toolpalette.register({ {"Menu", {"Item", fn}, {"Item 2", fn}}, ... })` — the page's Menu key
  opens a numbered list of the menus; right/enter or the menu's digit opens its items; enter or the
  item's digit calls `fn(menuName, itemName)`; esc/left go back. Disabled items are grey and skipped.
  NSpire Studio draws this menu like TI; test it with `nspire_send_keys(["menu","down","right","enter"])`;
  `fn(toolboxName, itemName)`. Call at top level: a palette registered inside a handler only takes
  effect after that handler returns. `toolpalette.enable` before any palette is an error. Up to 15 menus × 30 items.
  `toolpalette.enable(menu, item, bool)`, `enableCut/Copy/Paste(bool)`.

## 8. Strings, images, classes, D2Editor

- `string.uchar(n, ...)` → UTF-8 string, `string.usub(s, i, j)` UTF-8-aware substring,
  `string.split(s [, delim])`. Standard `string.*` only knows the 26 Latin letters for case/classes.
- `image.new(data)` → image; `img:width()`, `img:height()`, `img:copy(w,h)` (scale),
  `img:rotate(deg)` (L2.0). Draw with `gc:drawImage`. An image *string* works only below API 2.3;
  from 2.3 on `image.new` takes only a resource (`_R.IMG.name`, added in TI's Script Editor), which
  NSpire Studio cannot create — for images in a script made here, use `platform.apilevel = '2.2'`
  or lower, or draw with `gc` shapes.
- `class([parent])` — simple OOP: `Button = class(Widget)`; `function Button:init(...) end`;
  `Button(...)` creates an instance.
- `D2Editor.newRichText()` — a native text box (text entry, math boxes):
  `:move(x,y)`, `:resize(w,h)`, `:setText(s)`, `:getText()`, `:setReadOnly(b)`, `:setFocus(b)`,
  `:setTextChangeListener(fn)`, `:createMathBox()` (L2.0), `:setExpression(s)`, `:getExpression()`.
  It draws itself; do not paint over it.

## 9. Touch and physics (brief)

- `touch.enabled()`, `touch.showKeyboard(b)`, `touch.isKeyboardVisible()` (L2.2) — iPad app only;
  safe no-ops elsewhere.
- `physics.*` (L2.0, after `require "physics"`) — TI's binding of Chipmunk 5.3.4. NSpire Studio
  runs the same engine, so trajectories, collisions and joints match the calculator.
  - Classes are called: `physics.Vect(x, y)`, `physics.Body(mass, moment)`,
    `physics.CircleShape(body, r, offsetVect)`, `physics.SegmentShape(body, a, b, r)`,
    `physics.PolyShape(body, verts, offsetVect)`, `physics.Space()`, `physics.BB(l, b, r, t)`,
    joints (`PinJoint`, `SlideJoint`, `PivotJoint`, `GrooveJoint`, `DampedSpring`,
    `DampedRotarySpring`, `RotaryLimitJoint`, `RatchetJoint`, `GearJoint`, `SimpleMotor`).
  - Mass/moment helpers and `INFINITY` are in `physics.misc` (`momentForCircle`, `momentForBox`,
    `momentForPoly`, `momentForSegment`).
  - `space:addBody`, `addShape`, `addStaticShape`, `addConstraint`, `step(dt)`, `setGravity(v)`,
    `setDamping`, `addCollisionHandler(a, b, begin, preSolve, postSolve, separate)`,
    `pointQuery`, `segmentQuery`, `segmentQueryFirst`, `rehashStatic`.
  - Setters return the object, so calls chain: `body:setPos(v):setVel(w)`.
  - Drive the simulation from `on.timer` (`space:step(1/30)` per tick), then `invalidate()`.
