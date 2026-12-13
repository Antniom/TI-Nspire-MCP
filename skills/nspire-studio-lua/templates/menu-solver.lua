-------------------------------------------------------------------
-- TEMPLATE: menu -> step-by-step input -> scrollable result
-- Structure distilled from a real TI-Nspire CX study app (data and
-- course content removed). Replace MODULES with your own topics.
--
-- Screens: "menu" | "input" | "result" | "viewer"
-- Keys:    arrows move, Enter = next/confirm, Esc = back,
--          digits / . / - / , / "a/b" type into the current field.
-- Hint bar: the bottom 2 lines of every screen say what to do right now
-- (the selected topic, the field being typed) and, after an action,
-- what happened (say(text, "ok"|"error")).
-------------------------------------------------------------------

platform.apilevel = '2.0'

-- Round to 4 decimals for display (used by the solve functions below).
local function r4(x) return math.floor(x * 10000 + 0.5) / 10000 end

-- ============================================================
--  MODULES (the only part you normally edit)
--  kind = "solver": asks fields one by one, then calls solve()
--  kind = "text":   shows a static list of lines (notes, theory)
--  desc: one line shown in the hint bar when the topic is selected
--  Each field: { label, default, hint }
-- ============================================================

local MODULES = {
  {
    title = "1. Quadratic equation",
    desc = "Roots of a*x^2 + b*x + c = 0, real or complex",
    group = 1,
    kind = "solver",
    fields = {
      { "a:", "1", "Coefficient of x^2. Ex: 1" },
      { "b:", "0", "Coefficient of x. Ex: -3" },
      { "c:", "0", "Constant term. Ex: 2" },
    },
    solve = function(v, L)
      local a, b, c = v[1], v[2], v[3]
      L("=== a*x^2 + b*x + c = 0 ===")
      L("a = " .. a .. "   b = " .. b .. "   c = " .. c)
      L("---")
      if a == 0 then
        if b == 0 then L(">> No unique solution (a = b = 0)") return end
        L(">> Linear: x = " .. r4(-c / b))
        return
      end
      local d = b * b - 4 * a * c
      L("Discriminant D = b^2 - 4ac = " .. r4(d))
      if d < 0 then
        local re, im = -b / (2 * a), math.sqrt(-d) / (2 * a)
        L(">> x = " .. r4(re) .. " +/- " .. r4(im) .. "i")
      else
        L(">> x1 = " .. r4((-b + math.sqrt(d)) / (2 * a)))
        L(">> x2 = " .. r4((-b - math.sqrt(d)) / (2 * a)))
      end
    end,
  },
  {
    title = "2. Right triangle",
    desc = "Hypotenuse, angles, area and perimeter from the two legs",
    group = 2,
    kind = "solver",
    fields = {
      { "Leg a:", "", "First leg. Ex: 3" },
      { "Leg b:", "", "Second leg. Ex: 4" },
    },
    solve = function(v, L)
      local a, b = v[1], v[2]
      local c = math.sqrt(a * a + b * b)
      L("=== Right triangle ===")
      L(">> Hypotenuse c = " .. r4(c))
      L("Angle A = " .. r4(math.deg(math.atan2(a, b))) .. " deg")
      L("Angle B = " .. r4(math.deg(math.atan2(b, a))) .. " deg")
      L("---")
      L("Area = " .. r4(a * b / 2))
      L("Perimeter = " .. r4(a + b + c))
    end,
  },
  {
    title = "3. Notes",
    desc = "Reference notes to read",
    group = 3,
    kind = "text",
    lines = {
      "=== NOTES ===",
      "Put reference text here, one string per line.",
      "Lines starting with === are titles,",
      ">> marks a highlighted line,",
      "--- draws a separator.",
      "---",
      "Keep lines short: the screen is ~318 px wide.",
    },
  },
}

-- ============================================================
--  LOOK AND LAYOUT
-- ============================================================

local APP_TITLE = "My Solver v1.0"

local groupColors = {
  { 40, 100, 150 },
  { 80, 140, 60 },
  { 180, 80, 40 },
  { 100, 70, 120 },
}

local COLORS = {
  bg = { 235, 232, 225 }, hdrT = { 255, 255, 255 }, selT = { 255, 255, 255 },
  text = { 15, 15, 15 }, subtext = { 80, 80, 80 },
  inputAct = { 195, 220, 255 }, inputBd = { 120, 130, 160 },
  resBg = { 248, 248, 240 }, footerBg = { 232, 236, 244 }, footerLine = { 150, 160, 180 },
  hintInfo = { 30, 60, 120 }, hintOk = { 0, 110, 40 },
  sepLine = { 160, 160, 180 }, helpBg = { 240, 248, 255 }, helpText = { 30, 60, 120 },
  error = { 170, 20, 20 },
}

-- Handheld font sizes are limited to 7, 9, 10, 11, 12 and 24 (desktop accepts any).
local FONT_SM, FONT_NR, FONT_HD = 7, 9, 9
-- Line heights are measured from the real font in on.paint (measureFonts): a fixed
-- 12-15 px is too small for size 9 and clips text. These are only starting values.
local LH, LH_SM, HDR_H, FOOTER_H, PAD = 17, 12, 18, 12, 2

-- ============================================================
--  STATE (inputs survive document save via on.save/on.restore)
-- ============================================================

local gc, W, H = nil, 318, 212

local state = {
  screen = "menu", menuSel = 1,
  inputs = {}, inputIdx = 1, untouched = {},
  result = {}, scroll = 0,
  saved = {}, -- saved[moduleIndex] = { "1", "2", ... } last inputs per module
}

-- Feedback from the last action, shown in the hint bar until the next key (nil = screen hint).
local HINT = { text = nil, kind = "info" }
local function say(text, kind) HINT.text, HINT.kind = text, kind or "ok" end

-- ============================================================
--  HELPERS
-- ============================================================

-- Accepts "3", "3.5", "3,5" (comma decimal), "1/4", "-2"; nil if invalid.
local function parseNum(s)
  if not s then return nil end
  s = s:gsub("%s", ""):gsub(",", "."):gsub("\226\136\146", "-") -- U+2212 minus
  if s == "" then return nil end
  local n = tonumber(s)
  if n then return n end
  local a, b = s:match("^(%-?[%d%.]+)/([%d%.]+)$")
  if a and b and tonumber(b) ~= 0 then return tonumber(a) / tonumber(b) end
  return nil
end

local function setC(c) gc:setColorRGB(c[1], c[2], c[3]) end

local function measureFonts()
  gc:setFont("sansserif", "b", FONT_NR)
  local th = gc:getStringHeight("Ag")
  gc:setFont("sansserif", "r", FONT_SM)
  local ts = gc:getStringHeight("Ag")
  gc:setFont("sansserif", "r", 9)
  local hs = gc:getStringHeight("Ag")
  LH, HDR_H = th, th + 2
  LH_SM, FOOTER_H = math.max(ts, 10), 2 * hs + 2 -- hint bar: 2 lines of size 9
end

local function visibleLines() return math.floor((H - HDR_H - FOOTER_H) / LH_SM) end

-- ============================================================
--  DRAWING
-- ============================================================

local function drawHeader(title, c)
  setC(c); gc:fillRect(0, 0, W, HDR_H)
  setC(COLORS.hdrT); gc:setFont("sansserif", "b", FONT_HD)
  gc:drawString(title, PAD, 1, "top")
end

-- Hint bar: feedback from the last action if any, else this screen's hint (wrapped, 2 lines).
local function drawFooter(txt)
  local kind = HINT.text and HINT.kind or "info"
  txt = HINT.text or txt
  setC(COLORS.footerBg); gc:fillRect(0, H - FOOTER_H, W, FOOTER_H)
  setC(COLORS.footerLine); gc:drawLine(0, H - FOOTER_H, W, H - FOOTER_H)
  setC(kind == "error" and COLORS.error or kind == "ok" and COLORS.hintOk or COLORS.hintInfo)
  gc:setFont("sansserif", "r", 9)
  local lh = gc:getStringHeight("Ag")
  local lines, cur = {}, ""
  for wd in tostring(txt):gmatch("%S+") do
    local try = cur == "" and wd or (cur .. " " .. wd)
    if gc:getStringWidth(try) > W - 2 * PAD and cur ~= "" then lines[#lines + 1] = cur; cur = wd
    else cur = try end
  end
  if cur ~= "" then lines[#lines + 1] = cur end
  for i = 1, math.min(2, #lines) do
    gc:drawString(lines[i], PAD, H - FOOTER_H + 1 + (i - 1) * lh, "top")
  end
end

local function drawMenu()
  setC(COLORS.bg); gc:fillRect(0, 0, W, H)
  drawHeader(APP_TITLE, groupColors[1])
  local y = HDR_H
  for i, m in ipairs(MODULES) do
    if i == state.menuSel then
      setC(groupColors[m.group]); gc:fillRect(0, y, W, LH)
      setC(COLORS.selT); gc:setFont("sansserif", "b", FONT_NR)
    else
      setC(COLORS.text); gc:setFont("sansserif", "r", FONT_NR)
    end
    gc:drawString(" " .. m.title, PAD, y, "top")
    y = y + LH
  end
  local m = MODULES[state.menuSel]
  drawFooter((m.desc or m.title) .. ". Enter: open | Up/Down: choose")
end

local function drawInput()
  local m = MODULES[state.menuSel]
  setC(COLORS.bg); gc:fillRect(0, 0, W, H)
  drawHeader(m.title, groupColors[m.group])
  local fi, nF = state.inputIdx, #m.fields
  local f = m.fields[fi]

  setC(COLORS.subtext); gc:setFont("sansserif", "r", FONT_SM)
  gc:drawString("Field " .. fi .. " of " .. nF, PAD, HDR_H + 2, "top")
  setC(COLORS.text); gc:setFont("sansserif", "b", FONT_NR)
  local ly = HDR_H + 2 + LH_SM
  gc:drawString(f[1], PAD, ly, "top")

  local iy = ly + LH + 1
  setC(COLORS.inputAct); gc:fillRect(PAD, iy, W - PAD * 2, LH + 4)
  setC(COLORS.inputBd); gc:drawRect(PAD, iy, W - PAD * 2, LH + 4)
  setC(COLORS.text); gc:setFont("sansserif", "b", FONT_NR)
  gc:drawString((state.inputs[fi] or "") .. "_", PAD + 3, iy + 1, "top")

  local hy = iy + LH + 8
  setC(COLORS.helpBg); gc:fillRect(0, hy, W, H - FOOTER_H - hy)
  setC(COLORS.helpText); gc:setFont("sansserif", "r", FONT_SM)
  gc:drawString(">> HINT:", PAD, hy + 1, "top")
  local y = hy + LH_SM + 1
  for line in ((f[3] or "") .. "\n"):gmatch("([^\n]*)\n") do
    if y < H - FOOTER_H - LH_SM then gc:drawString(line, PAD + 2, y, "top"); y = y + LH_SM end
  end
  drawFooter("Type " .. f[1]:gsub(":$", "") .. " (3,5 and 1/4 work too). Enter: " ..
    (fi < nF and "next field" or "solve") .. " | Esc: " .. (fi > 1 and "previous field" or "menu"))
end

local function drawLines(lines, title, c)
  setC(COLORS.resBg); gc:fillRect(0, 0, W, H)
  drawHeader(title, c)
  local vis = visibleLines()
  local first = state.scroll + 1
  local last = math.min(#lines, first + vis - 1)
  local y = HDR_H + 1
  for i = first, last do
    local line = lines[i] or ""
    if line == "---" then
      setC(COLORS.sepLine); gc:fillRect(PAD, y + LH_SM / 2 - 1, W - PAD * 2, 1)
    else
      if line:sub(1, 3) == "===" then setC(c); gc:setFont("sansserif", "b", FONT_SM)
      elseif line:sub(1, 2) == ">>" then setC(COLORS.helpText); gc:setFont("sansserif", "b", FONT_SM)
      else setC(COLORS.text); gc:setFont("sansserif", "r", FONT_SM) end
      gc:drawString(line, PAD, y, "top")
    end
    y = y + LH_SM
  end
  local more = #lines > last and "Down: more (" .. first .. "-" .. last .. " of " .. #lines .. ") | " or ""
  drawFooter(more .. "Enter or Esc: back to the menu")
end

-- ============================================================
--  FLOW
-- ============================================================

local function startModule(i)
  local m = MODULES[i]
  state.scroll = 0
  if m.kind == "text" then
    state.result = m.lines
    state.screen = "viewer"
    return
  end
  state.inputs, state.inputIdx = {}, 1
  local prev = state.saved[i]
  state.untouched = {}
  for k, f in ipairs(m.fields) do
    state.inputs[k] = (prev and prev[k]) or f[2]
    state.untouched[k] = true
  end
  state.screen = "input"
end

local function runSolver()
  local m = MODULES[state.menuSel]
  local values = {}
  for k, f in ipairs(m.fields) do
    local v = parseNum(state.inputs[k])
    if v == nil then
      state.inputIdx = k
      local typed = state.inputs[k] or ""
      say((typed == "" and "'" .. f[1]:gsub(":$", "") .. "' is empty" or
        "'" .. typed .. "' is not a number") .. ". Type a number, e.g. 2.5, 3,5 or 1/4", "error")
      return
    end
    values[k] = v
  end
  state.saved[state.menuSel] = state.inputs
  local out = {}
  local function L(s) out[#out + 1] = s or "" end
  -- pcall so a math error shows on screen instead of killing the app
  local ok, err = pcall(m.solve, values, L)
  if not ok then L("---"); L(">> Could not solve with these values. Check them and try again.") end
  state.result, state.scroll, state.screen = out, 0, "result"
  if ok then say("Solved. Your values are kept for next time.", "ok")
  else say("Could not solve: check the values (e.g. not all zero).", "error") end
end

-- ============================================================
--  EVENTS
-- ============================================================

function on.paint(g)
  gc, W, H = g, platform.window:width(), platform.window:height()
  measureFonts()
  local s = state.screen
  if s == "menu" then drawMenu()
  elseif s == "input" then drawInput()
  else
    local m = MODULES[state.menuSel]
    drawLines(state.result, s == "viewer" and m.title or "Result", groupColors[m.group])
  end
end

function on.arrowKey(key)
  HINT.text = nil
  local s = state.screen
  if s == "menu" then
    if key == "up" and state.menuSel > 1 then state.menuSel = state.menuSel - 1 end
    if key == "down" and state.menuSel < #MODULES then state.menuSel = state.menuSel + 1 end
  elseif s == "input" then
    local nF = #MODULES[state.menuSel].fields
    if key == "up" and state.inputIdx > 1 then state.inputIdx = state.inputIdx - 1 end
    if key == "down" and state.inputIdx < nF then state.inputIdx = state.inputIdx + 1 end
  else
    local maxScroll = math.max(0, #state.result - visibleLines())
    if key == "up" and state.scroll > 0 then state.scroll = state.scroll - 1 end
    if key == "down" and state.scroll < maxScroll then state.scroll = state.scroll + 1 end
  end
  platform.window:invalidate()
end

function on.enterKey()
  HINT.text = nil
  local s = state.screen
  if s == "menu" then
    startModule(state.menuSel)
  elseif s == "input" then
    if state.inputIdx < #MODULES[state.menuSel].fields then
      state.inputIdx = state.inputIdx + 1
    else
      runSolver()
    end
  else
    state.screen = "menu"
  end
  platform.window:invalidate()
end

function on.escapeKey()
  HINT.text = nil
  if state.screen == "input" and state.inputIdx > 1 then
    state.inputIdx = state.inputIdx - 1
  else
    state.screen = "menu"
  end
  platform.window:invalidate()
end

function on.charIn(ch)
  if state.screen ~= "input" then return end
  HINT.text = nil
  local fi = state.inputIdx
  -- the first key typed in a field replaces its pre-filled value
  if state.untouched[fi] then state.inputs[fi] = ""; state.untouched[fi] = false end
  state.inputs[fi] = (state.inputs[fi] or "") .. ch
  platform.window:invalidate()
end

function on.backspaceKey()
  if state.screen == "input" then
    local fi = state.inputIdx
    state.untouched[fi] = false
    state.inputs[fi] = (state.inputs[fi] or ""):sub(1, -2)
    platform.window:invalidate()
  end
end

-- var.store drops keyed tables and refuses nested ones; on.save/on.restore keeps them in the document.
function on.save()
  return { saved = state.saved, menuSel = state.menuSel }
end

function on.restore(t)
  if type(t) == "table" then
    state.saved = t.saved or {}
    state.menuSel = t.menuSel or 1
  end
end
