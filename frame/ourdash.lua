-- Signal Cave dashboard drawn by our own program straight onto the frame's screen (Lua 5.1).
-- The CHIP serves the picture as raw screen bytes; the robot, glow, radar and status badges are pre-made pieces drawn on top.
local FB, STRIDE, D, T = "/dev/fb0", 3200, "/userdata/ours/anim/", "/tmp/"
local fb = assert(io.open(FB, "r+b")); fb:setvbuf("no")

local function rd(p) local f = io.open(p, "r"); if not f then return nil end local s = f:read("*a"); f:close(); return s end
local function wr(p, s) local f = io.open(p, "w"); if f then f:write(s); f:close() end end

local anims = {}
for l in io.lines(D .. "index.txt") do
  local n, w, h, c, dl, x, y = l:match("(%S+) (%d+) (%d+) (%d+) (%d+) (%d+) (%d+)")
  if n then anims[n] = {w = w + 0, h = h + 0, n = c + 0, x = x + 0, y = y + 0, f = assert(io.open(D .. n .. ".raw", "rb"))} end
end

local function draw(a, i)
  a.f:seek("set", (i % a.n) * a.w * a.h * 4)
  for r = 0, a.h - 1 do
    local row = a.f:read(a.w * 4)
    if not row then return end
    fb:seek("set", (a.y + r) * STRIDE + a.x * 4); fb:write(row)
  end
end

-- ---- the clock is drawn here, from pre-made digits, so it is never a minute behind the CHIP's picture
local clk = {slots = {}}
for l in io.lines(D .. "clock.txt") do
  local k, a, b, c, d = l:match("(%a) (%d+) (%d+) (%d+) ?(%d*)")
  if k == "S" then local s = tonumber(a); clk.slots[s] = {left = b + 0, w = c + 0, h = d + 0, f = assert(io.open(D .. "clock_" .. s .. ".raw", "rb"))}
  elseif k == "C" then clk.colon = {left = a + 0, w = b + 0, h = c + 0, f = assert(io.open(D .. "clock_c.raw", "rb"))} end
end
local function blit(f, off, w, h, x, y)
  f:seek("set", off)
  for r = 0, h - 1 do local row = f:read(w * 4); if not row then return end; fb:seek("set", (y + r) * STRIDE + x * 4); fb:write(row) end
end
local clk_shown = ""
local function clock(force)
  local t = os.date("%H%M"); if t == clk_shown and not force then return end
  local old = force and "" or clk_shown; clk_shown = t
  for i = 0, 3 do
    local slot = (i < 2) and i or i + 1; local s = clk.slots[slot]; local dg = tonumber(t:sub(i + 1, i + 1))
    if s and (force or old:sub(i + 1, i + 1) ~= t:sub(i + 1, i + 1)) then blit(s.f, dg * s.w * s.h * 4, s.w, s.h, s.left, 0) end
  end
  if force and clk.colon then blit(clk.colon.f, 0, clk.colon.w, clk.colon.h, clk.colon.left, 0) end
end

local function paint(path, y0)
  local f = io.open(path, "rb"); if not f then return false end
  fb:seek("set", (y0 or 0) * STRIDE)
  while true do local b = f:read(65536); if not b then break end; fb:write(b) end
  f:close(); return true
end

local function state()
  local s = rd(T .. "state.live") or ""
  local g = function(k) return s:match(k .. "=(%S*)") end
  return {radar = g("radar") or "idle", glow = g("glow") or "b", rs = g("rs") or "offline", bs = g("bs") or "offline"}
end

-- ---- screen brightness: night view (22:00-05:30) like Divoom's setting, top knob changes the current one, saved across restarts
local BR = "/userdata/ours/bright.txt"
local day, night, cur = 100, 14, -1
do local s = rd(BR); if s then local d, n = s:match("(%d+) (%d+)"); if d then day, night = d + 0, n + 0 end end end
local function is_night() local t = tonumber(os.date("%H")) * 60 + tonumber(os.date("%M")); return t >= 1320 or t < 330 end
local function setbl(p)
  p = math.max(3, math.min(100, p)); local v = math.floor(p * 255 / 100); local Dd = "/sys/kernel/debug/dispdbg/"
  wr(Dd .. "name", "lcd0"); wr(Dd .. "command", "setbl"); wr(Dd .. "param", tostring(v)); wr(Dd .. "start", "1"); cur = p
end
local function want() return is_night() and night or day end
local kf = io.open("/tmp/knobs", "r"); if kf then kf:seek("end") end          -- only events from now on, never replay old ones
local target, lastturn, dirty, tick = nil, -100, false, 0
local menu_event, menu_idle                            -- the settings menu (defined further down) gets the first look at every knob event
local function knobs()
  if not kf then kf = io.open("/tmp/knobs", "r"); if not kf then return end end
  kf:seek("cur", 0)
  while true do
    local l = kf:read("*l"); if not l then break end
    local n, c = l:match("(%d) (%S+)")
    if menu_event and menu_event(n, c) then
      -- handled by the menu
    elseif n == "2" and (c == "KEY_KPCOMMA" or c == "KEY_HANGEUL") then            -- top knob: brightness, finer steps; quick turning speeds up
      local fast = (tick - lastturn) <= 2; lastturn = tick
      local d = (c == "KEY_KPCOMMA") and 1 or -1; d = d * (fast and 4 or 2)
      if is_night() then night = math.max(3, math.min(100, night + d)) else day = math.max(3, math.min(100, day + d)) end
      target = want(); dirty = true
    end
  end
  if dirty and tick - lastturn > 10 then wr(BR, day .. " " .. night .. "\n"); dirty = false end
end
local function fade()                                  -- glide to the wanted level a few percent at a time
  if target and cur ~= target then local s = target - cur; if s > 6 then s = 6 elseif s < -6 then s = -6 end; setbl(cur + s) end
end
local function ui() knobs(); fade(); if menu_idle then menu_idle() end end

-- ---- back light: 26 colour LEDs. Signal Cave yellow, flashing red while the relay is offline (same rule as the screen's badge); softer at night
local hush = 0                                           -- while a sound plays the side light dims, so speaker and LEDs never peak together
local GLP = "/userdata/ours/glow.txt"
local gday, gnight, led_last = 40, 10, ""
do local s = rd(GLP); if s then local d, n = s:match("(%d+) (%d+)"); if d then gday, gnight = d + 0, n + 0 end end end
local lh = {}                                            -- one open handle per colour channel of every LED, written only when a value changes
for n = 0, 25 do
  lh[n] = {}
  for _, c in ipairs({"r", "g", "b"}) do
    local f = io.open("/sys/class/leds/sunxi_led" .. n .. c .. "/brightness", "w"); if f then f:setvbuf("no") end
    lh[n][c] = {f = f, v = -1}
  end
end
local function put(n, c, v)
  local h = lh[n][c]; if h.v == v or not h.f then return end
  h.f:seek("set", 0); h.f:write(tostring(v)); h.v = v
end
local function leds(r, g, b) for n = 0, 25 do put(n, "r", r); put(n, "g", g); put(n, "b", b) end end
local function uptime() local s = rd("/proc/uptime"); return s and tonumber(s:match("([%d.]+)")) or 0 end
local function backlight(relay_offline, tk)
  local night = is_night(); local sc = (night and gnight or gday) / 100; if uptime() < (hush or 0) then sc = sc * 0.3 end
  if relay_offline then                                  -- alarm: hard red flash, bright, so it cannot be mistaken for the calm yellow breath
    local al = (night and 0.5 or 1.0) * ((uptime() < hush) and 0.3 or 1)
    if math.floor(tk / 5) % 2 == 0 then leds(math.floor(255 * al), 0, 0) else leds(0, 0, 0) end
  else                                                   -- alive: a slow 5 s breath that never goes dark, drifting along the 26 LEDs
    local t = uptime()
    for n = 0, 25 do
      local k = 0.675 + 0.325 * math.sin(2 * math.pi * (t / 5 - n * 0.02))
      put(n, "r", math.floor(255 * sc * k)); put(n, "g", math.floor(140 * sc * k)); put(n, "b", 0)
    end
  end
end

-- ---- settings menu (top knob press opens it): screen brightness, side light, sound volume, restart dashboard, restart frame
local M = {open = false, sel = 0, confirm = false, edit = false, last = 0, lastpress = -10}
-- ---- bottom knob: extra pages 2-5 (drawn by the CHIP only when one is opened); press goes home, 60 s idle goes home
local CHIP = "http://" .. ((rd("/userdata/ours/chip.txt") or "192.168.0.11"):match("%S+")) .. ":8099"      -- chip.txt holds the address of the computer running signalcave.py
local P = {sel = 1, shown = 1, req = nil, fetchat = 0, reqtick = 0, refresh = 0, last = 0}
-- the last copy of each page is kept on the frame (compressed, ~100 KB each, in memory) and shown the instant the knob clicks; fresh numbers swap in when they arrive
local function pg_fetch(n)
  local g = "/tmp/pgc_" .. n
  os.execute("rm -f " .. g .. ".done; (curl -s -m 40 -o " .. g .. ".new " .. CHIP .. "/page/" .. n .. ".raw.gz && [ \"$(zcat " .. g .. ".new | wc -c)\" = 4096000 ] && mv " .. g .. ".new " .. g .. ".gz && touch " .. g .. ".done; rm -f " .. g .. ".new) >/dev/null 2>&1 &")
end
local function pg_start(n) pg_fetch(n); P.req = n; P.reqtick = tick end
local function paint_gz(path)
  local f = io.open(path, "rb"); if not f then return false end; f:close()
  local p = io.popen("zcat " .. path, "r"); if not p then return false end
  fb:seek("set", 0); local got = 0
  while true do local b = p:read(65536); if not b then break end; fb:write(b); got = got + #b end
  p:close(); return got == 4096000
end
local function page_show(n)
  local t0 = uptime()
  if paint_gz("/tmp/pgc_" .. n .. ".gz") then
    P.shown = n; P.refresh = tick; clock(true)
    local lf = io.open("/tmp/menu.log", "a"); if lf then lf:write(string.format("%.2f page %d painted in %.2f s\n", uptime(), n, uptime() - t0)); lf:close() end
    return true
  end
  return false
end
local function page_turn(dir)
  P.sel = (P.sel - 1 + dir) % 5 + 1; P.req = nil; P.fetchat = tick + 4; P.last = uptime()
  if P.sel > 1 then page_show(P.sel) end
end
local function page_home() P.sel = 1; P.req = nil; P.last = uptime() end
local mi, mf = {}, {}
do
  local f = assert(io.open(D .. "menu.txt", "r")); local a, b = f:read("*l"), f:read("*l"); f:close()
  local W, H, X0, Y0, NV = a:match("(%d+) (%d+) (%d+) (%d+) (%d+)")
  local R0, RS, TX, TW, TH, DW, DH = b:match("(%d+) (%d+) (%d+) (%d+) (%d+) (%d+) (%d+)")
  mi = {W = W + 0, H = H + 0, x = X0 + 0, y = Y0 + 0, nv = NV + 0, r0 = R0 + 0, rs = RS + 0, tx = TX + 0, tw = TW + 0, th = TH + 0, dw = DW + 0, dh = DH + 0}
  for v = 0, mi.nv - 1 do mf[v] = assert(io.open(D .. "menu_" .. v .. ".raw", "rb")) end
  mi.dig = assert(io.open(D .. "menu_digits.raw", "rb"))
end
local VOLP = "/userdata/ours/volume.txt"
local vol, volpend = 63, nil
do local s = rd(VOLP); if s and tonumber(s) then vol = tonumber(s) end end
local function applyvol(v) os.execute("amixer -q sset 'DAC volume' " .. math.floor(v * 0.6) .. "% >/dev/null 2>&1") end     -- the menu's 100% is a safe 60% of the speaker's range: more made the frame brown out on USB power
applyvol(vol)
local YELPX = "\0\196\255\255"
local function clamp(v, lo, hi) return math.max(lo, math.min(hi, v)) end
local function menu_vals() return {is_night() and night or day, is_night() and gnight or gday, vol} end
local function menu_draw()
  local v = M.confirm and (M.sel == 3 and 9 or 10) or (M.edit and 6 + M.sel) or M.sel
  blit(mf[v], 0, mi.W, mi.H, mi.x, mi.y)
  local vals = menu_vals()
  for i = 0, 2 do
    local val = vals[i + 1]; local fw = math.floor(mi.tw * val / 100); local by = mi.y + mi.r0 + i * mi.rs + 19
    if fw > 0 then local row = string.rep(YELPX, fw); for r = 0, mi.th - 1 do fb:seek("set", (by + r) * STRIDE + (mi.x + mi.tx) * 4); fb:write(row) end end
    local txt = tostring(val); local x = mi.x + mi.W - 26 - (#txt + 1) * mi.dw; local y = mi.y + mi.r0 + i * mi.rs + 12
    local set = (i == M.sel) and (M.edit and 22 or 11) or 0
    for k = 1, #txt do blit(mi.dig, (set + tonumber(txt:sub(k, k))) * mi.dw * mi.dh * 4, mi.dw, mi.dh, x + (k - 1) * mi.dw, y) end
    blit(mi.dig, (set + 10) * mi.dw * mi.dh * 4, mi.dw, mi.dh, x + #txt * mi.dw, y)
  end
end
local function menu_close()
  local f = io.open(T .. "bg.raw", "rb")
  if f then
    for r = 0, mi.H - 1 do
      f:seek("set", ((mi.y + r) * 800 + mi.x) * 4); local row = f:read(mi.W * 4)
      if row then fb:seek("set", (mi.y + r) * STRIDE + mi.x * 4); fb:write(row) end
    end
    f:close()
  end
  M.open = false; M.confirm = false; M.edit = false
end
local function mlog(s) local f = io.open("/tmp/menu.log", "a"); if f then f:write(string.format("%.2f ", uptime()), s, "\n"); f:close() end end
menu_event = function(n, c)
  local now = uptime()
  if n == "3" or M.open then mlog("event " .. n .. " " .. c .. " open=" .. tostring(M.open) .. " sel=" .. M.sel) end
  if n == "3" then                                          -- the buttons bounce: one press can arrive as several events, so count one per 0.7 s
    if now - M.lastpress < 0.7 then mlog("  ignored (bounce)"); return true end
    if c == "KEY_VOLUMEUP" or c == "KEY_VOLUMEDOWN" then M.lastpress = now end
  end
  if not M.open then
    if n == "1" and (c == "KEY_SCALE" or c == "KEY_PAUSE") then page_turn(c == "KEY_SCALE" and 1 or -1); mlog("page -> " .. P.sel); return true end
    if n == "3" and c == "KEY_VOLUMEDOWN" and P.sel > 1 then page_home(); mlog("page home"); return true end
  end
  if n == "3" and c == "KEY_VOLUMEUP" and P.sel > 1 then return true end    -- the settings menu belongs to the dashboard page
  if n == "3" and c == "KEY_VOLUMEUP" then                 -- top knob press: open; inside, select / go back / confirm
    if not M.open then M.open = true; M.sel = 0; M.confirm = false; M.edit = false; menu_draw()
    elseif M.edit then M.edit = false; menu_draw()
    elseif M.sel <= 2 then M.edit = true; menu_draw()
    elseif M.sel == 5 then menu_close()
    elseif M.confirm then
      if M.sel == 3 then wr("/tmp/restart_ok", "1"); menu_close(); os.exit(0) else os.execute("reboot") end
    else M.confirm = true; menu_draw() end
    M.last = now; return true
  end
  if not M.open then return false end
  M.last = now
  if n == "2" and (c == "KEY_KPCOMMA" or c == "KEY_HANGEUL") then
    local up = (c == "KEY_KPCOMMA")
    if not M.edit then M.sel = (M.sel + (up and 1 or -1)) % 6; M.confirm = false; menu_draw(); return true end
    local fast = (tick - lastturn) <= 2; lastturn = tick
    local d = (up and 1 or -1) * (fast and 4 or 2)
    if M.sel == 0 then
      if is_night() then night = clamp(night + d, 3, 100) else day = clamp(day + d, 3, 100) end; target = want(); dirty = true
    elseif M.sel == 1 then
      if is_night() then gnight = clamp(gnight + d, 2, 100) else gday = clamp(gday + d, 2, 100) end; wr(GLP, gday .. " " .. gnight .. "\n")
    elseif M.sel == 2 then vol = clamp(vol + d, 0, 100); volpend = tick end
    menu_draw(); return true
  end
  return true                                              -- the bottom knob does nothing while the menu is open
end
menu_idle = function()
  if M.open and uptime() - M.last > 15 then menu_close() end
  if P.sel > 1 and uptime() - P.last > 60 then page_home() end
  if volpend and tick - volpend > 4 then volpend = nil; wr(VOLP, tostring(vol) .. "\n"); applyvol(vol) end
end

local st, shown_ver, offline_drawn = state(), nil, false
local prev = {}                                            -- Recorded voice clips: the relay has one pair of clips, the bot another; once per outage each, once when back; never 22:00-07:00
local CLIP = {["voice-offline"] = 7.6, ["voice-return"] = 5.7, ["voice-bot-offline"] = 6.4, ["voice-bot-return"] = 3.3}      -- seconds; one clip at a time, the next waits for the end plus a 2 s gap
local busy_until, queue = 0, {}
local function say(name)
  busy_until = uptime() + CLIP[name] + 2; hush = busy_until
  os.execute("sh /userdata/ours/play.sh " .. name .. " >/dev/null 2>&1 &"); mlog("playing " .. name)
end
local function chime(who, down)                              -- who: "" for the relay, "bot-" for the bot
  local was = prev[who]; prev[who] = down
  if was == nil or was == down then return end
  local h = tonumber(os.date("%H")); local quiet = (h >= 22 or h < 7)
  local tf = io.open("/tmp/chime_test", "r"); if tf then tf:close(); quiet = false end        -- a one-off test switch; the file is removed afterwards
  mlog("chime " .. who .. (down and "offline" or "return") .. (quiet and " (quiet hours, silent)" or " (plays)"))
  if quiet then return end
  local off, name = "voice-" .. who .. "offline", "voice-" .. who .. (down and "offline" or "return")
  if not down then
    for i, q in ipairs(queue) do if q == off then table.remove(queue, i); mlog("back before the offline line was said: both dropped"); return end end
  end
  if uptime() < busy_until or #queue > 0 then queue[#queue + 1] = name; mlog("waiting: " .. name) else say(name) end
end
local function chime_tick() if #queue > 0 and uptime() >= busy_until then say(table.remove(queue, 1)) end end
-- one line every 10 minutes for the morning: uptime, memory left, how old the CHIP's last answer is, failed fetches, restarts so far
local function health()
  local mem = (rd("/proc/meminfo") or ""):match("MemAvailable:%s*(%d+)") or "?"
  local ff = io.popen("wc -c < /tmp/fetchfail 2>/dev/null"); local fails = ff and ff:read("*l") or "0"; if ff then ff:close() end
  local rs = io.popen("grep -cE 'took over|restarted' /userdata/ours/dash.log 2>/dev/null"); local rst = rs and rs:read("*l") or "?"; if rs then rs:close() end
  local f = io.open("/userdata/ours/health.log", "a")
  if f then f:write(string.format("%s up %ds mem_free %s MB chip_age %ss failed_fetches %s starts_logged %s\n", os.date("%d %b %H:%M"), math.floor(uptime()), math.floor((tonumber(mem) or 0) / 1024), tostring(os.time() - (tonumber(rd(T .. "chipok") or "0") or 0)), (fails or "0"):match("%d+") or "0", (rst or "?"))); f:close() end
  os.execute("for f in /userdata/ours/health.log /userdata/ours/dash.log; do [ $(wc -c < $f) -gt 100000 ] && tail -c 40000 $f > $f.t && mv $f.t $f; done; [ $(wc -c < /tmp/menu.log) -gt 100000 ] && rm -f /tmp/menu.log; [ $(wc -c < /tmp/knobs.log) -gt 200000 ] && : > /tmp/knobs.log; true")
end
setbl(want()); target = cur
while true do
  ui()
  if tick % 100 == 0 and not dirty and want() ~= target then target = want() end
  -- bottom-knob pages: wait for the picture to arrive from the CHIP, then paint it; refresh every 30 s; give up after 25 s
  if P.sel == 1 and P.shown ~= 1 then
    P.shown = 1; shown_ver = nil
  elseif P.sel > 1 then
    if not P.req and tick >= P.fetchat then pg_start(P.sel) end
    local dn = io.open("/tmp/pgc_" .. P.sel .. ".done", "r")
    if dn then dn:close(); os.execute("rm -f /tmp/pgc_" .. P.sel .. ".done"); if page_show(P.sel) then mlog("page " .. P.sel .. " fresh") end
    elseif P.shown ~= P.sel then
      if page_show(P.sel) then mlog("page " .. P.sel .. " from copy")
      elseif P.req == P.sel and tick - P.reqtick > 250 then mlog("page " .. P.sel .. " gave up"); page_home() end
    elseif tick - P.refresh > 300 then P.req = nil; P.fetchat = tick; P.refresh = tick end
  elseif tick == 100 or tick == 200 or tick == 300 or tick == 400 then pg_fetch(tick / 100 + 1)     -- fill the stored copies shortly after start
  elseif tick > 400 and tick % 2250 == 0 then pg_fetch(2 + math.floor(tick / 2250) % 4)               -- then one page every 3.75 min, so each is refreshed every 15 min
  end
  local ver = rd(T .. "bgver")
  if ver and ver ~= shown_ver and P.shown == 1 then
    if paint(T .. "bg.raw") then shown_ver = ver; st = state(); offline_drawn = false; clock(true); if M.open then menu_draw() end end
  end
  -- the CHIP has not answered for 2 minutes: say so plainly on the screen
  local ok = tonumber(rd(T .. "chipok") or "0") or 0
  local now = os.time()
  if ok < 1700000000 then ok = 0 end                      -- stamped before the frame's clock was set at power-on (1970): ignore, or the clock jump looks like a long silence
  -- the bot lives on the CHIP that feeds this frame: if the CHIP has been silent for 10 minutes, count the bot as offline here
  local eff_bs = (ok > 0 and now - ok > 600) and "offline" or st.bs
  local fk = rd("/tmp/fake_bs"); if fk then eff_bs = fk:match("%a+") or eff_bs end          -- test only: pretend the bot has this status
  if shown_ver and now > 1700000000 then chime("", st.rs == "offline"); chime("bot-", eff_bs == "offline"); chime_tick() end
  if shown_ver and P.shown ~= 1 then clock(false) end
  if shown_ver and P.shown == 1 then
    if now - ok > 120 and ok > 0 then
      if not offline_drawn then local f = io.open(D .. "chipoff.raw", "rb"); if f then fb:seek("set", 1216 * STRIDE); fb:write(f:read("*a")); f:close() end; offline_drawn = true end
    end
    clock(false)
    if not M.open then draw(anims.mybot_head, tick) end; ui()
    if not M.open then draw(anims["mybot_glow_" .. st.glow], tick) end
    draw(anims["radar4_" .. (st.radar == "wave" and "wave" or "idle")], tick); ui()
    draw(anims["status_" .. st.rs .. "_l"], tick)
    draw(anims["status_" .. eff_bs .. "_r"], tick)
  end
  if shown_ver then backlight(st.rs == "offline" or eff_bs == "offline", tick) end
  tick = tick + 1
  if tick == 30 or tick % 6000 == 0 then health() end
  if tick % 10 == 0 then wr(T .. "dash.alive", tostring(tick)) end
  os.execute("usleep 90000")
end
