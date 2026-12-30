-- vidclip.lua: mpv script that vidclip loads: the keys that move the ends of the loop, and Enter to save them.
local out = mp.get_opt("clip-out")
-- 3:07:04.50, or 7:04.50 in the first hour
local function stamp(t)
  t = math.floor(t * 100 + 0.5) / 100
  local hours, minutes, seconds = math.floor(t / 3600), math.floor(t / 60) % 60, t % 60
  if hours > 0 then
    return string.format("%d:%02d:%05.2f", hours, minutes, seconds)
  end
  return string.format("%d:%05.2f", minutes, seconds)
end
local function show()
  local a, b = mp.get_property_number("ab-loop-a"), mp.get_property_number("ab-loop-b")
  mp.osd_message(
    string.format(
      "%s -> %s  (%.2fs)\nLeft/Right: move start   Down/Up: move end   with Shift: half as far\ni / o: start / end here   Enter: save   q: cancel",
      stamp(a),
      stamp(b),
      b - a
    ),
    6
  )
end
local function set(which, t)
  local a, b = mp.get_property_number("ab-loop-a"), mp.get_property_number("ab-loop-b")
  t = math.max(0, math.min(t, mp.get_property_number("duration") or t))
  if which == "a" then
    a = t
  else
    b = t
  end
  if b - a < 0.2 then
    return
  end
  mp.set_property_number("ab-loop-" .. which, t)
  -- replay the edge that just moved
  mp.commandv("seek", which == "a" and a or math.max(a, b - 1), "absolute+exact")
  show()
end
local function nudge(which, d)
  return function()
    set(which, mp.get_property_number("ab-loop-" .. which) + d)
  end
end
local function here(which)
  return function()
    set(which, mp.get_property_number("time-pos"))
  end
end
local rep = { repeatable = true }
mp.add_forced_key_binding("LEFT", "a-", nudge("a", -0.1), rep)
mp.add_forced_key_binding("RIGHT", "a+", nudge("a", 0.1), rep)
mp.add_forced_key_binding("DOWN", "b-", nudge("b", -0.1), rep)
mp.add_forced_key_binding("UP", "b+", nudge("b", 0.1), rep)
mp.add_forced_key_binding("Shift+LEFT", "a-fine", nudge("a", -0.05), rep)
mp.add_forced_key_binding("Shift+RIGHT", "a+fine", nudge("a", 0.05), rep)
mp.add_forced_key_binding("Shift+DOWN", "b-fine", nudge("b", -0.05), rep)
mp.add_forced_key_binding("Shift+UP", "b+fine", nudge("b", 0.05), rep)
mp.add_forced_key_binding("i", "a-here", here("a"))
mp.add_forced_key_binding("o", "b-here", here("b"))
-- mpv's own key for A-B loops, which would clear this one
mp.add_forced_key_binding("l", "keep-loop", function() end)
local function save()
  local a, b = mp.get_property_number("ab-loop-a"), mp.get_property_number("ab-loop-b")
  if not (a and b) then
    return
  end
  local f = assert(io.open(out, "w"))
  f:write(a, " ", b)
  f:close()
  mp.command("quit")
end
mp.add_forced_key_binding("ENTER", "save", save)
mp.add_forced_key_binding("KP_ENTER", "save-keypad", save)
mp.register_event("file-loaded", show)
