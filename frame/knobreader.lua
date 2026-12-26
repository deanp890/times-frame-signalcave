-- Reads one input device (a knob or button) straight from the kernel and writes each key-down to /tmp/knobs at once (no buffering).
-- usage: lua knobreader.lua N   (N = the number in /dev/input/eventN)
local n = arg[1]
local names = {[114] = "KEY_VOLUMEDOWN", [115] = "KEY_VOLUMEUP", [119] = "KEY_PAUSE", [120] = "KEY_SCALE", [121] = "KEY_KPCOMMA", [122] = "KEY_HANGEUL"}
local f = assert(io.open(arg[2] or ("/dev/input/event" .. n), "rb")); f:setvbuf("no")      -- arg[2]: a file of recorded events, for testing
local out = assert(io.open("/tmp/knobs", "a")); out:setvbuf("no")
local log = assert(io.open("/tmp/knobs.log", "a")); log:setvbuf("no")
local function u16(b, i) return b:byte(i) + b:byte(i + 1) * 256 end
local function u32(b, i) return b:byte(i) + b:byte(i + 1) * 256 + b:byte(i + 2) * 65536 + b:byte(i + 3) * 16777216 end
while true do
  local b = f:read(16); if not b or #b < 16 then break end
  if u16(b, 9) == 1 then                                    -- a key or button
    local code, val = u16(b, 11), u32(b, 13)
    local name = names[code] or ("KEY_" .. code); local ts = string.format("%d.%06d", u32(b, 1), u32(b, 5))
    log:write(ts, " ", n, " ", name, " ", val == 1 and "DOWN" or val == 0 and "UP" or "REPEAT", "\n")
    if val == 1 then out:write(n, " ", name, " ", ts, "\n") end
  end
end
