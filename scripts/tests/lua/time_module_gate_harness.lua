-- Verifies that disabled time module never revives stale night/evening
-- timers or broadcasts tracks from runtime/night.txt and evening.txt.
local results = {}
local failures = 0
local function report(name, ok, detail)
  if ok then
    results[#results + 1] = "PASS " .. name
  else
    failures = failures + 1
    results[#results + 1] = "FAIL " .. name .. " " .. tostring(detail or "")
  end
end

local events = {}
local sent = {}
local online = {}
local names = {}
MP = {
  RegisterEvent = function() end,
  CreateEventTimer = function() end,
  GetPlayers = function() return online end,
  GetPlayerCount = function() return 0 end,
  GetPlayerName = function(pid) return names[pid] or ("Player" .. tostring(pid)) end,
  SendChatMessage = function(pid, msg) sent[#sent + 1] = { pid = pid, msg = tostring(msg) } end,
  TriggerClientEvent = function(pid, event, data) events[#events + 1] = { pid = pid, event = event, data = data } end,
  GetPlayerIdentifiers = function() return {} end,
  GetPlayerVehicles = function() return {} end,
  GetPositionRaw = function() return nil end,
  IsPlayerGuest = function() return false end,
  IsPlayerConnected = function() return false end,
}
Util = { JsonDecode = function() return false, "no json" end }
local real_open = io.open
print = function() end

io.open = function(path, ...)
  if path:match("^/tmp/kunetska_") then return nil end
  return real_open(path, ...)
end

dofile("Resources/Server/KunetskaEvents/main.lua")

local runtime = "Resources/Server/KunetskaEvents/runtime/"
local function runtimeExists(name)
  local f = real_open(runtime .. name, "r")
  if not f then return false end
  f:close()
  return true
end
local function eventCount(name)
  local n = 0
  for _, e in ipairs(events) do
    if e.event == name then n = n + 1 end
  end
  return n
end
local function chatAny(needle)
  for _, e in ipairs(sent) do
    if e.msg:find(needle, 1, true) then return true end
  end
  return false
end

report("stale_time_files_removed",
  not runtimeExists("night.txt") and not runtimeExists("evening.txt"),
  "night=" .. tostring(runtimeExists("night.txt")) .. " evening=" .. tostring(runtimeExists("evening.txt")))
ke_onTick()
ke_onTick()
report("stale_track_broadcasts_absent",
  eventCount("ke_night_track") == 0 and eventCount("ke_dynasty_track") == 0
    and eventCount("ke_time_sync") == 0,
  "night=" .. tostring(eventCount("ke_night_track"))
    .. " dynasty=" .. tostring(eventCount("ke_dynasty_track"))
    .. " time=" .. tostring(eventCount("ke_time_sync")))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
