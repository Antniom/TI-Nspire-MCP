-------------------------------------------------------------------
-- TEMPLATE: tabbed app with an editable data grid + computed tabs
-- Structure distilled from a real TI-Nspire CX engineering app
-- (FEA engines and course data removed). Swap compute() for your
-- own engine and the COLUMNS list for your own inputs.
--
-- Tabs:  [ / ] or t switch tabs, or tap a tab.
-- Grid:  arrows move, Enter edits, digits type, Enter/arrow commits,
--        Esc cancels, buttons add/remove rows.
-- Text tabs: up/down scroll (w/s too on the "Copy" tab).
-- Hint bar: the bottom line of every screen says what to do right now
-- (each tab's hint(), changing with the selected cell) and, after an
-- action, what happened (say(text, "ok"|"error")).
-------------------------------------------------------------------

platform.apilevel = '2.0'

local keys = { left = "left", right = "right", up = "up", down = "down", enter = "enter" }

-- ======================== UI FRAMEWORK ========================
local ui = {}
ui.colors = {
  tabBg = { 215, 215, 215 }, tabActive = { 245, 245, 245 },
  tabBorder = { 130, 130, 130 }, text = { 30, 30, 30 },
}

local function setColor(gc, c) gc:setColorRGB(c[1], c[2], c[3]) end

local function invalidate()
  if platform and platform.window then platform.window:invalidate() end
end

-- ======================== HINT BAR ========================
-- Bottom of every screen. Shows feedback from the last action (say) or,
-- when there is none, the active tab's hint(app): what the keys do here and
-- what the selected thing means. Feedback clears on the next key or tap.
local HINT = { text = nil, kind = "info" }
local HINT_COLORS = { info = { 30, 60, 120 }, ok = { 0, 110, 40 }, error = { 190, 0, 0 } }
local function say(text, kind) HINT.text, HINT.kind = text, kind or "ok" end

-- Draws the bar on the bottom of a W x H window; returns its height.
local function drawHintBar(gc, W, H, text, kind)
  gc:setFont("sansserif", "r", 9)
  local words, lines, cur = {}, {}, ""
  for wd in tostring(text or ""):gmatch("%S+") do words[#words + 1] = wd end
  for _, wd in ipairs(words) do
    local try = cur == "" and wd or (cur .. " " .. wd)
    if gc:getStringWidth(try) > W - 8 and cur ~= "" then lines[#lines + 1] = cur; cur = wd
    else cur = try end
  end
  if cur ~= "" then lines[#lines + 1] = cur end
  while #lines > 2 do table.remove(lines) end -- keep hints short: 2 lines at most
  local lh = gc:getStringHeight("Ag")
  local bh = math.max(1, #lines) * lh + 2
  gc:setColorRGB(232, 236, 244); gc:fillRect(0, H - bh, W, bh)
  gc:setColorRGB(150, 160, 180); gc:drawLine(0, H - bh, W, H - bh)
  local c = HINT_COLORS[kind] or HINT_COLORS.info
  gc:setColorRGB(c[1], c[2], c[3])
  for i, l in ipairs(lines) do gc:drawString(l, 4, H - bh + 1 + (i - 1) * lh, "top") end
  return bh
end

-- Hit-test stack: render() registers clickable boxes, mouseDown looks them up.
local HITS = {}
local function clearHits() HITS = {} end
local function addHit(id, x, y, w, h, data)
  HITS[#HITS + 1] = { id = id, x = x, y = y, w = w, h = h, data = data }
end
local function hitAt(x, y)
  for i = #HITS, 1, -1 do
    local h = HITS[i]
    if x >= h.x and x <= h.x + h.w and y >= h.y and y <= h.y + h.h then return h end
  end
  return nil
end

local function trim(s) return (s or ""):match("^%s*(.-)%s*$") end

-- Number -> short string (4 decimals, no trailing zeros).
local function fmtCell(v)
  if v == nil then return "" end
  if type(v) == "string" then return v end
  local r = math.floor(v * 10000 + 0.5) / 10000
  if math.abs(r) < 1e-11 then r = 0 end
  if math.abs(r - math.floor(r + 0.5)) < 1e-11 then return tostring(math.floor(r + 0.5)) end
  local s = string.format("%.4f", r):gsub("0+$", ""):gsub("%.$", "")
  return s
end

local function asNum(s, default)
  local t = trim(s):gsub(",", "."):gsub("\226\136\146", "-") -- comma decimal, U+2212 minus
  if t == "" then return default end
  local v = tonumber(t)
  if v == nil then return default end
  return v
end

-- Draw text vertically centred in a box of height h. Measure instead of guessing an
-- offset: "top"-aligned size-9/10 text is ~16 px tall and a fixed y + 2 clips it.
local function drawInBox(gc, s, x, y, h)
  gc:drawString(s, x, y + math.floor((h - gc:getStringHeight(s)) / 2), "top")
end

local function drawButton(gc, x, y, w, h, label)
  gc:setColorRGB(235, 235, 235); gc:fillRect(x, y, w, h)
  gc:setColorRGB(80, 80, 80); gc:drawRect(x, y, w, h)
  gc:setColorRGB(20, 20, 20); gc:setFont("sansserif", "r", 9)
  drawInBox(gc, label, x + 4, y, h)
end

local function clipText(gc, s, maxW)
  s = tostring(s or "")
  if maxW <= 4 then return "" end
  if gc:getStringWidth(s) <= maxW then return s end
  while #s > 0 and gc:getStringWidth(s .. "...") > maxW do s = s:sub(1, -2) end
  return s == "" and "" or s .. "..."
end

-- Word-wrap one line; a leading "**" marks the line bold.
function ui.wrapText(gc, text, maxWidth)
  text = tostring(text or "")
  local bold = text:sub(1, 2) == "**"
  if bold then text = text:sub(3) end
  gc:setFont("sansserif", bold and "b" or "r", 10)
  local prefix = bold and "**" or ""
  if gc:getStringWidth(text) <= maxWidth then
    gc:setFont("sansserif", "r", 10)
    return { prefix .. text }
  end
  local lines, line = {}, ""
  for w in text:gmatch("%S+") do
    local test = (line == "") and w or (line .. " " .. w)
    if gc:getStringWidth(test) <= maxWidth then
      line = test
    else
      if line ~= "" then lines[#lines + 1] = prefix .. line end
      line = w
    end
  end
  if line ~= "" then lines[#lines + 1] = prefix .. line end
  gc:setFont("sansserif", "r", 10)
  return #lines > 0 and lines or { "" }
end

-- A tab is a table with `title` and either render(gc,x,y,w,h,app) for custom
-- drawing or getLines(app) returning text lines (auto-wrapped and scrollable).
-- Optional: handleKey(key,app), charIn(ch,app), backspaceKey(app),
-- escapeKey(app), handleMouseDown(x,y,app); return true when handled.
function ui.newApp(tabs)
  local app = { tabs = tabs, active = 1, tabHeight = 20, padding = 6,
    scrollY = {}, lineHeight = 14, width = 320, height = 240, cachedLines = {} }

  function app:tab() return self.tabs[self.active] end
  function app:resize()
    self.width, self.height = platform.window:width(), platform.window:height()
  end
  function app:clearCache() self.cachedLines = {} end

  function app:paint(gc)
    self:resize()
    gc:setColorRGB(255, 255, 255); gc:fillRect(0, 0, self.width, self.height)
    gc:setFont("sansserif", "r", 10)
    local tw = math.floor(self.width / #self.tabs)
    for i, t in ipairs(self.tabs) do
      setColor(gc, i == self.active and ui.colors.tabActive or ui.colors.tabBg)
      gc:fillRect((i - 1) * tw, 0, tw, self.tabHeight)
      setColor(gc, ui.colors.tabBorder); gc:drawRect((i - 1) * tw, 0, tw, self.tabHeight)
      setColor(gc, ui.colors.text); drawInBox(gc, t.title, (i - 1) * tw + 4, 0, self.tabHeight)
    end

    local t = self:tab()
    local hint = HINT.text or (t.hint and t:hint(self)) or "[ ]: change tab"
    local hintH = drawHintBar(gc, self.width, self.height, hint, HINT.text and HINT.kind or "info")
    gc:setFont("sansserif", "r", 10); setColor(gc, ui.colors.text)
    local cx, cy = self.padding, self.tabHeight + self.padding
    local cw, ch = self.width - 2 * self.padding, self.height - cy - self.padding - hintH
    if t.render then
      gc:clipRect("set", 0, 0, self.width, self.height - hintH)
      t:render(gc, cx, cy, cw, ch, self)
      gc:clipRect("reset")
      return
    end
    gc:clipRect("set", 0, 0, self.width, self.height - hintH)

    local lines = self.cachedLines[self.active]
    if not lines then
      lines = t.getLines and t:getLines(self) or {}
      self.cachedLines[self.active] = lines
    end
    local wrapped = {}
    for _, l in ipairs(lines) do
      for _, wl in ipairs(ui.wrapText(gc, l, cw)) do wrapped[#wrapped + 1] = wl end
    end
    local lh = self.lineHeight
    local maxScroll = math.max(0, #wrapped * lh - ch)
    local sy = math.min(self.scrollY[self.active] or 0, maxScroll)
    self.scrollY[self.active] = sy
    local first = math.floor(sy / lh) + 1
    local y0 = cy - (sy % lh)
    for i = first, #wrapped do
      local y = y0 + (i - first) * lh
      if y > cy + ch then break end
      local wl = wrapped[i]
      if wl:sub(1, 2) == "**" then
        gc:setFont("sansserif", "b", 10); gc:drawString(wl:sub(3), cx, y, "top")
        gc:setFont("sansserif", "r", 10)
      else
        gc:drawString(wl, cx, y, "top")
      end
    end
    gc:clipRect("reset")
  end

  function app:scroll(d)
    self.scrollY[self.active] = math.max(0, (self.scrollY[self.active] or 0) + d)
  end

  function app:keyDown(key)
    HINT.text = nil
    local t = self:tab()
    if t.handleKey and t:handleKey(key, self) then self:clearCache(); invalidate() return end
    if key == keys.left then self.active = math.max(1, self.active - 1)
    elseif key == keys.right then self.active = math.min(#self.tabs, self.active + 1)
    elseif key == keys.up then self:scroll(-self.lineHeight)
    elseif key == keys.down then self:scroll(self.lineHeight) end
    invalidate()
  end

  function app:charIn(ch)
    HINT.text = nil
    if ch == "]" or ch == "t" or ch == "T" then
      self.active = (self.active % #self.tabs) + 1; invalidate() return
    elseif ch == "[" then
      self.active = ((self.active - 2 + #self.tabs) % #self.tabs) + 1; invalidate() return
    end
    local t = self:tab()
    if t.charIn and t:charIn(ch, self) then self:clearCache(); invalidate() end
  end

  function app:backspaceKey()
    local t = self:tab()
    if t.backspaceKey and t:backspaceKey(self) then self:clearCache(); invalidate() end
  end

  function app:escapeKey()
    HINT.text = nil
    local t = self:tab()
    if t.escapeKey and t:escapeKey(self) then self:clearCache(); invalidate() end
  end

  function app:mouseDown(x, y)
    HINT.text = nil
    if y <= self.tabHeight then
      local i = math.floor(x / math.floor(self.width / #self.tabs)) + 1
      if i >= 1 and i <= #self.tabs then self.active = i; invalidate() return end
    end
    local t = self:tab()
    if t.handleMouseDown then t:handleMouseDown(x, y, self); self:clearCache(); invalidate() end
  end

  return app
end

function ui.bind(app)
  function on.paint(gc) app:paint(gc) end
  function on.arrowKey(k) app:keyDown(k) end
  function on.enterKey() app:keyDown("enter") end
  function on.charIn(ch) app:charIn(ch) end
  function on.backspaceKey() app:backspaceKey() end
  function on.escapeKey() app:escapeKey() end
  function on.mouseDown(x, y) app:mouseDown(x, y) end
  function on.resize() app:resize() end
  invalidate()
end

-- ======================== EDITABLE GRID ========================
-- cols: { {label=, w=, get=function(row)->value, set=function(row,text)->ok,msg} }
local function newGrid(cols)
  return { cols = cols, selRow = 1, selCol = 1, edit = nil }
end

local function gridDraw(gc, g, x, y, title, nRows)
  gc:setColorRGB(20, 20, 20); gc:setFont("sansserif", "b", 9)
  gc:drawString(title, x, y, "top")
  gc:setFont("sansserif", "r", 9)
  local RH, NUMW = 18, 18
  local hy = y + 14
  local totalW = NUMW
  for _, c in ipairs(g.cols) do totalW = totalW + c.w end
  gc:setColorRGB(240, 240, 240); gc:fillRect(x, hy, totalW, RH)
  gc:setColorRGB(110, 110, 110); gc:drawRect(x, hy, totalW, RH)
  gc:setColorRGB(20, 20, 20); gc:drawString("#", x + 5, hy + 2, "top")
  local cx = x + NUMW
  for _, c in ipairs(g.cols) do
    gc:drawRect(cx, hy, c.w, RH); gc:drawString(c.label, cx + 2, hy + 2, "top"); cx = cx + c.w
  end
  for r = 1, nRows do
    local ry = hy + r * RH
    gc:setColorRGB(170, 170, 170); gc:drawRect(x, ry, totalW, RH)
    gc:setColorRGB(20, 20, 20); gc:setFont("sansserif", "b", 9)
    gc:drawString(tostring(r), x + 4, ry + 2, "top"); gc:setFont("sansserif", "r", 9)
    cx = x + NUMW
    for ci, c in ipairs(g.cols) do
      local sel = (g.selRow == r and g.selCol == ci)
      if sel then gc:setColorRGB(225, 240, 255); gc:fillRect(cx + 1, ry + 1, c.w - 2, RH - 2) end
      gc:setColorRGB(120, 120, 120); gc:drawRect(cx, ry, c.w, RH)
      local text = (sel and g.edit ~= nil) and (g.edit .. "_") or fmtCell(c.get(r))
      gc:setColorRGB(15, 15, 15); gc:drawString(clipText(gc, text, c.w - 6), cx + 2, ry + 2, "top")
      if sel then gc:setColorRGB(30, 90, 170); gc:drawRect(cx, ry, c.w, RH) end
      addHit("cell", cx, ry, c.w, RH, { row = r, col = ci })
      cx = cx + c.w
    end
  end
  return hy + (nRows + 1) * RH -- bottom y
end

-- Returns true if committed (or nothing to commit); false + message if rejected.
local function gridCommit(g)
  if g.edit == nil then return true end
  local ok, msg = g.cols[g.selCol].set(g.selRow, g.edit)
  if ok then g.edit = nil end
  return ok, msg
end

-- ======================== YOUR DATA + ENGINE ========================
-- Example: weighted points -> centroid. Replace with your own model.
local MAX_ROWS = 8

local function defaultState()
  return { rows = { { x = 0, y = 0, w = 1 }, { x = 4, y = 0, w = 1 }, { x = 0, y = 3, w = 2 } } }
end

local state = defaultState()

local function compute(s)
  local sw, sx, sy = 0, 0, 0
  for _, r in ipairs(s.rows) do sw = sw + r.w; sx = sx + r.w * r.x; sy = sy + r.w * r.y end
  if sw == 0 then return nil, "Total weight is 0." end
  return { cx = sx / sw, cy = sy / sw, total = sw }
end

-- Numbers (and strings / lists / matrices) can go to math variables, so
-- Calculator pages can use them. Keyed or nested Lua tables cannot (keys are
-- dropped silently): keep app state in on.save.
local function publishResults()
  local res = compute(state)
  if res and var and var.store then
    var.store("tg_cx", res.cx)
    var.store("tg_cy", res.cy)
  end
end

-- ======================== TABS ========================
local function numberSetter(field, check)
  return function(row, text)
    local v = asNum(text, nil)
    if v == nil then return false, "\"" .. text .. "\" is not a number. Type digits, e.g. 2.5" end
    if check then
      local ok, msg = check(v)
      if not ok then return false, msg end
    end
    state.rows[row][field] = v
    publishResults()
    return true
  end
end

local grid = newGrid({
  -- hint: what this column means, its unit and an example; shown in the hint bar when selected.
  { label = "x", w = 50, get = function(r) return state.rows[r].x end, set = numberSetter("x"),
    hint = "x of the point (m), e.g. 4" },
  { label = "y", w = 50, get = function(r) return state.rows[r].y end, set = numberSetter("y"),
    hint = "y of the point (m), e.g. 3" },
  { label = "weight", w = 60, get = function(r) return state.rows[r].w end,
    set = numberSetter("w", function(v) return v >= 0, "Weight can't be negative: use 0 or more." end),
    hint = "how much the point counts (0 or more), e.g. 2" },
})

local dataTab = { title = "Data" }

function dataTab:render(gc, x, y, w, h, app)
  clearHits()
  gc:setColorRGB(20, 20, 20); gc:setFont("sansserif", "b", 10)
  gc:drawString("Points (x, y, weight)", x, y, "top")
  local bx = x + w - 104
  drawButton(gc, bx, y, 50, 18, "+Row"); addHit("add", bx, y, 50, 18)
  drawButton(gc, bx + 54, y, 50, 18, "-Row"); addHit("rem", bx + 54, y, 50, 18)
  gc:clipRect("set", x, y + 22, w, h - 22)
  gridDraw(gc, grid, x, y + 22, "Rows:", #state.rows)
  gc:clipRect("reset")
end

-- What to do right now on this tab: changes with editing and the selected column.
function dataTab:hint(app)
  local col = grid.cols[grid.selCol]
  if grid.edit ~= nil then
    return "Typing " .. col.label .. ": " .. col.hint .. ". Enter: save | Esc: cancel"
  end
  return "Row " .. grid.selRow .. ", " .. col.label .. ": " .. col.hint ..
    ". Enter: edit | Arrows: move | [ ]: tabs"
end

function dataTab:handleKey(key, app)
  if grid.edit ~= nil then
    local ok, msg = gridCommit(grid)
    if not ok then say(msg, "error") return true end
    say("Saved. Results updated on the Result tab.", "ok")
    if key == keys.enter then return true end
  end
  local r, c = grid.selRow, grid.selCol
  if key == keys.up then r = math.max(1, r - 1)
  elseif key == keys.down then r = math.min(#state.rows, r + 1)
  elseif key == keys.left then
    if c == 1 then return false end -- let the app switch tabs
    c = c - 1
  elseif key == keys.right then
    if c == #grid.cols then return false end
    c = c + 1
  elseif key == keys.enter then
    grid.edit = fmtCell(grid.cols[c].get(r)); return true
  else
    return false
  end
  grid.selRow, grid.selCol = r, c
  return true
end

function dataTab:charIn(ch, app)
  if ch:match("^[0-9%+%-%.,eE]$") or ch == "\226\136\146" then
    if grid.edit == nil then grid.edit = "" end
    grid.edit = grid.edit .. ch
    return true
  end
  return false
end

function dataTab:backspaceKey(app)
  if grid.edit ~= nil and #grid.edit > 0 then grid.edit = grid.edit:sub(1, -2) return true end
  return false
end

function dataTab:escapeKey(app)
  if grid.edit ~= nil then grid.edit = nil; say("Edit cancelled: the old value is kept.", "info") return true end
  return false
end

function dataTab:handleMouseDown(x, y, app)
  local hit = hitAt(x, y)
  if not hit then return end
  if hit.id == "cell" then
    if grid.edit ~= nil then gridCommit(grid) end
    grid.selRow, grid.selCol = hit.data.row, hit.data.col
  elseif hit.id == "add" then
    if #state.rows >= MAX_ROWS then say("At most " .. MAX_ROWS .. " rows.", "error")
    else state.rows[#state.rows + 1] = { x = 0, y = 0, w = 1 }; say("Row " .. #state.rows .. " added.", "ok") end
  elseif hit.id == "rem" then
    if #state.rows <= 1 then say("Keep at least 1 row.", "error")
    else
      state.rows[#state.rows] = nil
      grid.selRow = math.min(grid.selRow, #state.rows)
      say("Last row removed.", "ok")
    end
  end
  publishResults()
end

local function resultLines()
  local res, err = compute(state)
  if not res then return { "**Result", err } end
  return {
    "**Centroid",
    "x_c = sum(w*x) / sum(w) = " .. fmtCell(res.cx),
    "y_c = sum(w*y) / sum(w) = " .. fmtCell(res.cy),
    "Total weight = " .. fmtCell(res.total),
    "",
    "Stored as tg_cx and tg_cy for Calculator pages.",
  }
end

local resultTab = { title = "Result" }
function resultTab:getLines() return resultLines() end
function resultTab:hint() return "Up/Down: scroll | [ ]: tabs | Inputs are on the Data tab" end

-- Everything on one scrollable page (handy to copy out by hand).
local copyTab = { title = "Copy" }
function copyTab:getLines()
  local lines = { "**Input" }
  for i, r in ipairs(state.rows) do
    lines[#lines + 1] = i .. ": x=" .. fmtCell(r.x) .. "  y=" .. fmtCell(r.y) .. "  w=" .. fmtCell(r.w)
  end
  lines[#lines + 1] = ""
  for _, l in ipairs(resultLines()) do lines[#lines + 1] = l end
  return lines
end
function copyTab:hint() return "Everything on one page to copy | Up/Down or w/s: scroll | [ ]: tabs" end
function copyTab:charIn(ch, app)
  if ch == "s" or ch == "S" then app:scroll(app.lineHeight) return true end
  if ch == "w" or ch == "W" then app:scroll(-app.lineHeight) return true end
  return false
end

-- ======================== PERSISTENCE + START ========================
-- on.save/on.restore keep the Lua state inside the .tns document.
function on.save() return { rows = state.rows } end

function on.restore(t)
  if type(t) == "table" and type(t.rows) == "table" and #t.rows > 0 then
    state.rows = t.rows
  end
end

local app = ui.newApp({ dataTab, resultTab, copyTab })
ui.bind(app)

-- Publish once the page is active (after on.restore has brought back saved rows).
function on.activate() publishResults() end
