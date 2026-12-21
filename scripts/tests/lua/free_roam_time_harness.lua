-- Loads the real server plugin with a mock BeamMP API and checks the
-- free-roam night/dynasty time sync event (ke_froam_time). Run from a
-- temporary directory containing Resources/Server/KunetskaEvents/{main.lua,...}.
-- Set _G.KE_TIME_DISABLED = true before executing with modules.runtime time=0.
local timeDisabled = _G.KE_TIME_DISABLED == true
local fakeNow = 1000000
os.time = function() return fakeNow end
local function advance(seconds) fakeNow = fakeNow + seconds end

local sent = {}
local events = {}
local registered = {}
local names = { [0] = "Player0", [99] = "Player99" }
local identities = {
  [0] = { beammp = "111111" },
  [99] = { beammp = "222222" },
}

MP = {
  RegisterEvent = function(name, handler) registered[name] = handler end,
  CreateEventTimer = function() end,
  GetPlayers = function() return { [0] = "Player0", [99] = "Player99" } end,
  GetPlayerCount = function() return 2 end,
  GetPlayerName = function(pid) return names[pid] end,
  SendChatMessage = function(pid, msg) sent[#sent + 1] = { pid = pid, msg = tostring(msg) } end,
  TriggerClientEvent = function(pid, event, data)
    events[#events + 1] = { pid = pid, event = tostring(event), data = data }
  end,
  GetPlayerIdentifiers = function(pid) return identities[pid] end,
  GetPlayerVehicles = function() return {} end,
  GetPositionRaw = function() return nil end,
  IsPlayerGuest = function() return false end,
  IsPlayerConnected = function() return true end,
}
Util = { JsonDecode = function() return false, "no json" end }
print = function() end

local real_open = io.open
local real_rename = os.rename
io.open = function(path, ...)
  if path:match("^/tmp/kunetska_") then return nil end
  return real_open(path, ...)
end
os.rename = function(source, target)
  if source:match("^/tmp/kunetska_") then return nil end
  return real_rename(source, target)
end

dofile("Resources/Server/KunetskaEvents/main.lua")

local runtime = "Resources/Server/KunetskaEvents/runtime/"
local function runtimeExists(name)
  local f = real_open(runtime .. name, "r")
  if not f then return false end
  f:close()
  return true
end

local lines = {}
local failures = 0
local function report(name, ok, detail)
  if ok then
    lines[#lines + 1] = "PASS " .. name
  else
    failures = failures + 1
    lines[#lines + 1] = "FAIL " .. name .. " " .. tostring(detail or "")
  end
end

local function reset()
  sent = {}
  events = {}
end

local function countEvent(name)
  local n = 0
  for _, e in ipairs(events) do
    if e.event == name then n = n + 1 end
  end
  return n
end

local function lastEvent(name)
  local last = nil
  for _, e in ipairs(events) do
    if e.event == name then last = e end
  end
  return last
end

local function chatHas(needle)
  for _, item in ipairs(sent) do
    if item.msg:find(needle, 1, true) then return true end
  end
  return false
end

local function writeCmd(line)
  local f = assert(real_open(runtime .. "cmd.txt", "w"))
  f:write(line .. "\n")
  f:close()
  ke_onTick()
end

local function enableFreeRoam()
  writeCmd("SET_FROAM|1|1|100|25|30|fun|1")
end

local function noTimeEvents()
  return countEvent("ke_time_sync") == 0
    and countEvent("ke_night_track") == 0
    and countEvent("ke_dynasty_track") == 0
end

if timeDisabled then
  advance(50)
  enableFreeRoam()
  reset()
  ke_onFreeRoamTime(0, "night")
  local nightDisabled = noTimeEvents() and not runtimeExists("night.txt")
    and chatHas("Time module is disabled")
  reset()
  ke_onFreeRoamTime(99, "dynasty")
  local dynastyDisabled = noTimeEvents() and not runtimeExists("evening.txt")
    and chatHas("Time module is disabled")
  report("time_disabled_rejects_night", nightDisabled,
    "time=" .. tostring(countEvent("ke_time_sync"))
      .. " track=" .. tostring(countEvent("ke_night_track"))
      .. " file=" .. tostring(runtimeExists("night.txt")))
  report("time_disabled_rejects_dynasty", dynastyDisabled,
    "time=" .. tostring(countEvent("ke_time_sync"))
      .. " track=" .. tostring(countEvent("ke_dynasty_track"))
      .. " file=" .. tostring(runtimeExists("evening.txt")))
else
  report("froam_time_event_registered",
    registered["ke_froam_time"] == "ke_onFreeRoamTime",
    "handler=" .. tostring(registered["ke_froam_time"]))

  -- 1. Free-roam spheres off by default: the event must do nothing.
  advance(100)
  reset()
  ke_onFreeRoamTime(0, "night")
  report("froam_disabled_rejects", noTimeEvents() and not runtimeExists("night.txt"),
    "time=" .. tostring(countEvent("ke_time_sync"))
      .. " track=" .. tostring(countEvent("ke_night_track")))
  reset()
  ke_onFreeRoamTime(0, "dynasty")
  report("froam_disabled_rejects_dynasty",
    noTimeEvents() and not runtimeExists("evening.txt"),
    "time=" .. tostring(countEvent("ke_time_sync"))
      .. " track=" .. tostring(countEvent("ke_dynasty_track")))

  advance(10)
  enableFreeRoam()

  -- 2. Unknown kind and unknown player are ignored without consuming throttle.
  reset()
  ke_onFreeRoamTime(0, "bogus")
  ke_onFreeRoamTime(0, "")
  ke_onFreeRoamTime(4242, "night")
  report("unknown_kind_and_player_ignored", noTimeEvents() and #sent == 0,
    "events=" .. tostring(#events) .. " sent=" .. tostring(#sent))

  -- 3. Night in free roam: server syncs 00:00 and broadcasts the track.
  reset()
  ke_onFreeRoamTime(0, "night")
  local nightSync = lastEvent("ke_time_sync")
  local nightTrack = lastEvent("ke_night_track")
  report("froam_night_starts_time_and_track",
    nightSync ~= nil and tostring(nightSync.data):match("^00:00|") ~= nil
      and nightSync.pid == -1
      and nightTrack ~= nil and nightTrack.pid == -1
      and tostring(nightTrack.data):match("^%d+|%d+%-n%d+$") ~= nil
      and runtimeExists("night.txt") and chatHas("NIGHT ON THE TRACK"),
    "sync=" .. tostring(nightSync and nightSync.data)
      .. " track=" .. tostring(nightTrack and nightTrack.data)
      .. " file=" .. tostring(runtimeExists("night.txt")))

  -- 4. Throttle: an immediate second call is silent; after 10 s the call
  -- reaches startNightEvent and gets the "already running" broadcast.
  advance(2)
  reset()
  ke_onFreeRoamTime(0, "night")
  local throttledSilent = #events == 0 and not chatHas("already running")
  advance(9)
  ke_onFreeRoamTime(0, "night")
  local throttledReachedConflict = chatHas("Night is already running")
    and countEvent("ke_night_track") == 0
  report("froam_time_throttled_per_player",
    throttledSilent and throttledReachedConflict,
    "silent=" .. tostring(throttledSilent)
      .. " conflict=" .. tostring(throttledReachedConflict))

  -- Expire the night and verify the clock restores before the next case.
  advance(31)
  ke_onTick()
  report("froam_night_expires", not runtimeExists("night.txt"),
    "night_file=" .. tostring(runtimeExists("night.txt")))

  -- 5. Dynasty in free roam: server syncs 18:30 and broadcasts the track.
  advance(20)
  reset()
  ke_onFreeRoamTime(0, "dynasty")
  local eveningSync = lastEvent("ke_time_sync")
  local eveningTrack = lastEvent("ke_dynasty_track")
  report("froam_dynasty_starts_evening_and_track",
    eveningSync ~= nil and tostring(eveningSync.data):match("^18:30|") ~= nil
      and eveningSync.pid == -1
      and eveningTrack ~= nil and eveningTrack.pid == -1
      and tostring(eveningTrack.data):match("^%d+|%d+%-d%d+$") ~= nil
      and runtimeExists("evening.txt") and chatHas("DYNASTY! Evening on the track"),
    "sync=" .. tostring(eveningSync and eveningSync.data)
      .. " track=" .. tostring(eveningTrack and eveningTrack.data)
      .. " file=" .. tostring(runtimeExists("evening.txt")))

  advance(23)
  ke_onTick()
  report("froam_dynasty_expires", not runtimeExists("evening.txt"),
    "evening_file=" .. tostring(runtimeExists("evening.txt")))

  -- 6. A race blocks the free-roam time event.
  advance(20)
  ke_onSendPos(0, "100|100|0|test")
  ke_onChatMessage(0, "Player0", "/race")
  reset()
  ke_onFreeRoamTime(99, "night")
  local raceBlocked = noTimeEvents() and not runtimeExists("night.txt")
  ke_onChatMessage(0, "Player0", "/stoprace")
  for _ = 1, 5 do ke_onTick() end
  report("race_phase_rejects_froam_time", raceBlocked,
    "time=" .. tostring(countEvent("ke_time_sync"))
      .. " track=" .. tostring(countEvent("ke_night_track"))
      .. " file=" .. tostring(runtimeExists("night.txt")))

  -- 7. A duel also blocks the free-roam time event even in idle phase.
  advance(20)
  reset()
  ke_onChatMessage(0, "Player0", "/duel Player99")
  ke_onChatMessage(99, "Player99", "/accept")
  reset()
  ke_onFreeRoamTime(99, "dynasty")
  local duelBlocked = noTimeEvents() and not runtimeExists("evening.txt")
  ke_onChatMessage(0, "Player0", "/stoprace")
  report("duel_rejects_froam_time", duelBlocked,
    "time=" .. tostring(countEvent("ke_time_sync"))
      .. " track=" .. tostring(countEvent("ke_dynasty_track"))
      .. " file=" .. tostring(runtimeExists("evening.txt")))

  -- 8. Pending start and potato also block the event.
  advance(20)
  reset()
  writeCmd("SET_FROAM|1|1|100|25|30|fun|2")
  reset()
  ke_onFreeRoamTime(99, "night")
  report("froam_can_restart_after_events",
    countEvent("ke_night_track") == 1 and runtimeExists("night.txt"),
    "track=" .. tostring(countEvent("ke_night_track")))
end

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
