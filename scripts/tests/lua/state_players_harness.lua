-- Server state.json / players.json write throttling: idle writes only on
-- change (or a missing state file), active phases stay fresh for the 15 s
-- freshness checks, players.json refreshes with players and caches
-- GetPlayerIdentifiers until the roster/connection changes.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local sent = {}
local events = {}
local players = {}
local vehicles = {}
local identCalls = {}

MP = {
  RegisterEvent = function() end,
  CreateEventTimer = function() end,
  GetPlayers = function() return players end,
  GetPlayerCount = function()
    local n = 0
    for _ in pairs(players) do n = n + 1 end
    return n
  end,
  GetPlayerName = function(pid) return players[pid] or ("Player" .. tostring(pid)) end,
  SendChatMessage = function(pid, msg) sent[#sent + 1] = tostring(msg) end,
  TriggerClientEvent = function(pid, event, data)
    events[#events + 1] = { pid = pid, event = event, data = data }
  end,
  GetPlayerIdentifiers = function(pid)
    identCalls[pid] = (identCalls[pid] or 0) + 1
    return { beammp = tostring(111111 + (tonumber(pid) or 0)),
             ip = "10.0.0." .. tostring((tonumber(pid) or 0) + 1) }
  end,
  GetPlayerVehicles = function(pid)
    if vehicles[pid] then return { [1] = "vehicle" } end
    return {}
  end,
  GetPositionRaw = function(pid) return vehicles[pid] end,
  IsPlayerGuest = function() return false end,
  IsPlayerConnected = function(pid) return players[pid] ~= nil end,
  DropPlayer = function() end,
}
Util = { JsonDecode = function() return false, "no json" end }
local printed = {}
print = function(msg) printed[#printed + 1] = tostring(msg) end

local stateWrites, playersWrites = 0, 0
local real_open, real_rename = io.open, os.rename
io.open = function(path, ...)
  if path:match("^/tmp/kunetska_") then return nil end
  local mode = ...
  if mode and tostring(mode):match("[wa+]") then
    if path:match("state%.json%.tmp%-") then stateWrites = stateWrites + 1 end
    if path:match("players%.json%.tmp%-") then playersWrites = playersWrites + 1 end
  end
  return real_open(path, ...)
end
os.rename = function(source, target)
  if source:match("^/tmp/kunetska_") then return nil end
  if source:match("%.tmp%-%d+%-%d+$") then os.remove(target) end
  return real_rename(source, target)
end
os.execute = function() return true end

dofile("Resources/Server/KunetskaEvents/main.lua")
local runtime = "Resources/Server/KunetskaEvents/runtime/"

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

local function read_file(path)
  local f = real_open(path, "rb")
  if not f then return "" end
  local content = f:read("*a") or ""
  f:close()
  return content
end

local function write_file(path, content)
  local f = real_open(path, "wb")
  if not f then return false end
  f:write(content)
  f:close()
  return true
end

local function append_file(path, content)
  local f = real_open(path, "ab")
  if not f then return false end
  f:write(content)
  f:close()
  return true
end

local function state_text() return read_file(runtime .. "state.json") end
local function players_text() return read_file(runtime .. "players.json") end
local function tick(n)
  for _ = 1, n or 1 do
    advance(0)
    ke_onTick()
  end
end
local function cmd(line)
  write_file(runtime .. "cmd.txt", line .. "\n")
  ke_onTick()
end

do
  -- 1. Idle: no periodic state/players rewrites.
  players = {}
  tick(2)
  local baseState, basePlayers = stateWrites, playersWrites
  tick(12)
  report("idle_state_not_rewritten_periodically",
    stateWrites == baseState and state_text():find('"phase":"idle"', 1, true) ~= nil,
    "writes=" .. tostring(stateWrites - baseState) .. " state=" .. state_text())
  report("idle_players_not_rewritten_when_empty",
    playersWrites == basePlayers,
    "writes=" .. tostring(playersWrites - basePlayers))

  -- A command that changes state marks state dirty and flushes once.
  local beforeCmd = stateWrites
  cmd("SET_COLLISION_MODE|penalty")
  tick(1)
  report("idle_command_change_writes_once",
    stateWrites - beforeCmd == 1
      and state_text():find('"collision_mode":"penalty"', 1, true) ~= nil,
    "writes=" .. tostring(stateWrites - beforeCmd) .. " state=" .. state_text())
  tick(6)
  report("idle_dirty_cleared_after_write",
    stateWrites - beforeCmd == 1,
    "writes=" .. tostring(stateWrites - beforeCmd))

  -- Missing state file is recreated once, then idle stays quiet.
  os.remove(runtime .. "state.json")
  local beforeMissing = stateWrites
  tick(1)
  local afterFirst = stateWrites - beforeMissing
  tick(6)
  report("idle_missing_state_recreated_once",
    afterFirst == 1 and stateWrites - beforeMissing == 1
      and state_text():find('"phase":"idle"', 1, true) ~= nil,
    "first=" .. tostring(afterFirst)
      .. " total=" .. tostring(stateWrites - beforeMissing))
end

do
  -- Idle/finished refresh state.json when the displayed clock changes, but a
  -- frozen idle clock stays quiet.
  players = {}
  tick(2)
  local beforeClock = stateWrites
  local textBeforeClock = state_text()
  advance(600)
  tick(1)
  local textAfterClock = state_text()
  report("idle_clock_change_writes_once",
    stateWrites - beforeClock == 1 and textAfterClock ~= textBeforeClock
      and textAfterClock:find('"phase":"idle"', 1, true) ~= nil,
    "writes=" .. tostring(stateWrites - beforeClock)
      .. " before=" .. textBeforeClock .. " after=" .. textAfterClock)
  local afterClockWrite = stateWrites
  tick(8)
  report("idle_same_clock_not_rewritten",
    stateWrites == afterClockWrite,
    "writes=" .. tostring(stateWrites - afterClockWrite))

  cmd("TIME_FREEZE|1")
  tick(2)
  local beforeFrozen = stateWrites
  advance(900)
  tick(6)
  report("idle_frozen_clock_not_rewritten",
    stateWrites == beforeFrozen
      and state_text():find('"time_frozen":true', 1, true) ~= nil,
    "writes=" .. tostring(stateWrites - beforeFrozen)
      .. " state=" .. state_text())
  cmd("TIME_FREEZE|0")
  tick(1)
end

do
  -- 2. players.json: identifiers cached per connection, refreshed on roster
  -- changes, periodic while players are online, quiet when empty.
  players = { [0] = "Alice", [1] = "Bob" }
  identCalls = {}
  local beforeJoin = playersWrites
  ke_onPlayerJoin(0)
  ke_onPlayerJoin(1)
  local text = players_text()
  report("players_json_fields_and_identifiers",
    playersWrites - beforeJoin == 2
      and text:find('"id":0', 1, true) ~= nil
      and text:find('"name":"Alice"', 1, true) ~= nil
      and text:find('"beammp":"111111"', 1, true) ~= nil
      and text:find('"ip":"10.0.0.1"', 1, true) ~= nil
      and text:find('"id":1', 1, true) ~= nil
      and identCalls[0] == 1 and identCalls[1] == 1,
    string.format("writes=%d calls=%s/%s text=%s",
      playersWrites - beforeJoin, tostring(identCalls[0]),
      tostring(identCalls[1]), text))

  -- Periodic 2 s refresh while players are online, without re-querying ids.
  local beforePeriodic = playersWrites
  tick(4)
  report("players_periodic_refresh_caches_identifiers",
    playersWrites - beforePeriodic == 1
      and identCalls[0] == 1 and identCalls[1] == 1
      and players_text():find('"updated":' .. tostring(os.time()), 1, true) ~= nil,
    string.format("writes=%d calls=%s/%s",
      playersWrites - beforePeriodic, tostring(identCalls[0]),
      tostring(identCalls[1])))

  -- Roster addition writes immediately and fetches only the new player's ids.
  players[2] = "Carol"
  local beforeAdd = playersWrites
  ke_onPlayerJoin(2)
  report("players_roster_add_updates_immediately",
    playersWrites - beforeAdd == 1
      and identCalls[2] == 1 and identCalls[0] == 1
      and players_text():find('"name":"Carol"', 1, true) ~= nil,
    string.format("writes=%d calls2=%s",
      playersWrites - beforeAdd, tostring(identCalls[2])))

  -- Disconnect removes the player; remaining cached ids are reused.
  players[1] = nil
  local beforeLeave = playersWrites
  ke_onPlayerDisconnect(1)
  local leaveText = players_text()
  report("players_roster_leave_updates_immediately",
    playersWrites - beforeLeave == 1
      and leaveText:find('"name":"Bob"', 1, true) == nil
      and leaveText:find('"name":"Alice"', 1, true) ~= nil
      and identCalls[0] == 1 and identCalls[2] == 1,
    string.format("writes=%d text=%s",
      playersWrites - beforeLeave, leaveText))

  -- Everyone leaves: one empty snapshot, then silence while empty.
  players[0] = nil
  players[2] = nil
  local beforeEmpty = playersWrites
  ke_onPlayerDisconnect(0)
  local emptyWrites = playersWrites - beforeEmpty
  tick(12)
  report("players_empty_written_once_then_quiet",
    emptyWrites >= 1 and playersWrites - beforeEmpty == emptyWrites
      and players_text():find('"players":[]', 1, true) ~= nil,
    string.format("empty=" .. tostring(emptyWrites)
      .. " total=" .. tostring(playersWrites - beforeEmpty)
      .. " text=" .. players_text()))
end

do
  -- 3. Ready / countdown / racing keep state.json fresh (15 s stale window).
  players = { [0] = "Alice", [1] = "Bob" }
  vehicles = {
    [0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } },
    [1] = { pos = { x = 20, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } },
  }
  cmd("SET_READY_CHECK|1")
  ke_onChatMessage(0, "Alice", "/race")
  local readyState = state_text()
  local raceId = readyState:match('"race_id":"([^"]*)"') or ""
  report("race_enters_ready_phase",
    readyState:find('"phase":"ready"', 1, true) ~= nil and raceId ~= "",
    readyState)
  local baseReady = stateWrites
  tick(4)
  local readyWrites = stateWrites - baseReady
  report("ready_phase_heartbeat_keeps_state_fresh",
    readyWrites >= 1 and readyWrites <= 3
      and state_text():find('"phase":"ready"', 1, true) ~= nil,
    "writes=" .. tostring(readyWrites) .. " state=" .. state_text())
  local baseReady2 = stateWrites
  tick(12)
  local readyWrites2 = stateWrites - baseReady2
  report("ready_phase_heartbeat_is_throttled",
    readyWrites2 >= 2 and readyWrites2 <= 4,
    "writes=" .. tostring(readyWrites2))

  -- Both ready -> countdown; countdown/racing tick writes stay at ~1/s.
  ke_onReady(0, raceId .. "|1")
  ke_onReady(1, raceId .. "|1")
  local countdownText = state_text()
  report("ready_all_starts_countdown",
    countdownText:find('"phase":"countdown"', 1, true) ~= nil,
    countdownText)
  local baseCountdown = stateWrites
  tick(4)
  local countdownWrites = stateWrites - baseCountdown
  report("countdown_state_written_periodically",
    countdownWrites >= 1 and countdownWrites <= 4
      and state_text():find('"phase":"countdown"', 1, true) ~= nil,
    "writes=" .. tostring(countdownWrites) .. " state=" .. state_text())
  -- Let the countdown finish into racing.
  local reachedRacing = false
  for _ = 1, 10 do
    tick(1)
    if state_text():find('"phase":"racing"', 1, true) ~= nil then
      reachedRacing = true
      break
    end
  end
  local baseRacing = stateWrites
  tick(4)
  local racingWrites = stateWrites - baseRacing
  report("racing_state_stays_fresh",
    reachedRacing and racingWrites >= 1 and racingWrites <= 4
      and state_text():find('"phase":"racing"', 1, true) ~= nil,
    string.format("racing=%s writes=%d state=%s",
      tostring(reachedRacing), racingWrites, state_text()))
end

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
