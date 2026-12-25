-- Loads the real server plugin with a mock BeamMP API and exercises the ring
-- format (start = finish, laps via checkpoints, ke_lap, finish and points).
-- Run from a temporary directory that contains
-- Resources/Server/KunetskaEvents/{main.lua,settings.txt,finish_point.txt,admins.txt}
-- and a writable runtime/ directory. No game client is involved.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local sent = {}
local events = {}
local players = {}
local vehicles = {}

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
  TriggerClientEvent = function(pid, event, data) events[#events + 1] = { pid = pid, event = event, data = data } end,
  GetPlayerIdentifiers = function(pid)
    if pid == 0 then return { beammp = "111111", ip = "10.0.0.1" } end
    return { beammp = tostring(pid), ip = "10.0.0." .. tostring(pid) }
  end,
  GetPlayerVehicles = function(pid)
    if vehicles[pid] then return { [1] = "vehicle" } end
    return {}
  end,
  GetPositionRaw = function(pid) return vehicles[pid] end,
  IsPlayerGuest = function() return false end,
  IsPlayerConnected = function() return true end,
  DropPlayer = function() end,
}
Util = { JsonDecode = function() return false, "no json" end }
local printed = {}
print = function(msg) printed[#printed + 1] = tostring(msg) end
local real_rename = os.rename
os.rename = function(source, target)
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
  local f = io.open(path, "r")
  if not f then return "" end
  local content = f:read("*all") or ""
  f:close()
  return content
end

local function state_text() return read_file(runtime .. "state.json") end
local function state_phase() return state_text():match('"phase":"([^"]+)"') or "" end
local function state_num(key)
  return tonumber(state_text():match('"' .. key .. '":([%-%d%.]+)'))
end
local function part_text(pid)
  return state_text():match('"pid":' .. tostring(pid) .. ',"name":"[^"]*"[^}]*') or ""
end
local function part_num(pid, key)
  local segment = part_text(pid)
  return tonumber(segment:match('"' .. key .. '":([%-%d%.]+)'))
end
local function part_bool(pid, key)
  local segment = part_text(pid)
  return segment:match('"' .. key .. '":(%a+)') == "true"
end
local function events_text() return read_file(runtime .. "events.ndjson") end
local function last_event(kind)
  local found
  for line in events_text():gmatch("[^\n]+") do
    if line:find('"type":"' .. kind .. '"', 1, true) then found = line end
  end
  return found
end

local function chat_has(needle, from)
  for i = (from or 0) + 1, #sent do
    if sent[i]:find(needle, 1, true) then return true end
  end
  return false
end

local function count_events(name)
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == name then n = n + 1 end
  end
  return n
end

local function event_data(name, pid)
  local last = nil
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid) then
      last = tostring(ev.data or "")
    end
  end
  return last
end

local function split(data)
  local parts = {}
  for token in (tostring(data or "") .. "|"):gmatch("([^|]*)|") do
    parts[#parts + 1] = token
  end
  return parts
end

local function set_world(ids)
  players = {}
  vehicles = {}
  for index, pid in ipairs(ids) do
    players[pid] = "Player" .. tostring(pid)
    vehicles[pid] = {
      pos = { x = index * 20, y = 0, z = 0 },
      vel = { x = 0, y = 1, z = 0 },
    }
  end
end

local function start_race()
  local before = #events
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  for i = before + 1, #events do
    if events[i].event == "ke_pick_random_finish" then
      ke_onSendPos(events[i].pid, "0.00|0.00|0.00|Test Finish")
    end
  end
end

local function run_ticks(count)
  for _ = 1, count do
    advance(1)
    ke_onTick()
  end
end

local function write_settings(format, ringLaps, powerupMode)
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. format .. "\n"
    .. "ring_laps=" .. tostring(ringLaps or 3) .. "\n"
    .. "random_start=1\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=30\n"
    .. "checkpoints_enabled=0\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=" .. tostring(powerupMode or "off") .. "\n"
    .. "balance_enabled=0\n"
    .. "finish_radius=15\n"
  )
  f:close()
end

local function send_cmd(line)
  local f = assert(io.open(runtime .. "cmd.txt", "w"))
  assert(f, "cannot write cmd.txt")
  f:write(line .. "\n")
  f:close()
  advance(1)
  ke_onTick()
end

local function set_format(format)
  write_settings(format, 3)
  send_cmd("SET_RACE_FORMAT|" .. format)
end

local function pass_lap(pid, cpTotal, waitSec)
  ke_onCpTotal(pid, tostring(cpTotal))
  for i = 1, cpTotal do
    ke_onCheckpoint(pid, tostring(i) .. "|" .. tostring(cpTotal))
  end
  advance(waitSec or 2)
  ke_onLap(pid, "1|3")
end

-- ---------------------------------------------------------------------------
-- 1. Ring settings, prepare payload, start = finish, checkpoints on.
-- ---------------------------------------------------------------------------
set_world({ 0, 1 })
write_settings("ring", 3)
events = {}
sent = {}
start_race()
report("ring_no_random_start_picker", count_events("ke_pick_random_start") == 0,
  "picks=" .. tostring(count_events("ke_pick_random_start")))
run_ticks(8)
local prepare = nil
for _, ev in ipairs(events) do
  if ev.event == "ke_prepare" and ev.pid == 0 then prepare = ev end
end
local pp = split(prepare and prepare.data)
report("ring_prepare_payload_26", #pp >= 26 and pp[26] == "3",
  "len=" .. tostring(#pp) .. " p26=" .. tostring(pp[26]))
report("ring_prepare_checkpoints_on", pp[22] == "1", tostring(pp[22]))
report("ring_prepare_start_is_finish",
  pp[11] == "1" and tonumber(pp[12]) == 0 and tonumber(pp[13]) == 0 and tonumber(pp[14]) == 0,
  tostring(pp[11]) .. "|" .. tostring(pp[12]) .. "|" .. tostring(pp[13]) .. "|" .. tostring(pp[14]))
report("ring_state_running",
  state_phase() == "racing" and state_text():find('"race_format":"ring"', 1, true) ~= nil
    and state_text():find('"ring_laps":3', 1, true) ~= nil
    and state_text():find('"checkpoints_enabled":true', 1, true) ~= nil,
  state_text())

-- ---------------------------------------------------------------------------
-- 2. ke_lap is rejected without checkpoints and before the last CP.
-- ---------------------------------------------------------------------------
advance(1)
ke_onLap(0, "1|3")
report("ring_lap_rejected_no_cp", (part_num(0, "ring_laps_done") or 0) == 0
  and not part_bool(0, "finished"), part_text(0))
ke_onCpTotal(0, "4")
ke_onCheckpoint(0, "1|4")
ke_onCheckpoint(0, "2|4")
ke_onCheckpoint(0, "3|4")
advance(1)
ke_onLap(0, "1|3")
report("ring_lap_rejected_partial_cp", (part_num(0, "ring_laps_done") or 0) == 0
  and not part_bool(0, "finished"), part_text(0))

-- ke_arrived must not finish ring.
ke_onCheckpoint(0, "4|4")
advance(1)
ke_onArrived(0, "")
report("ring_arrived_ignored", not part_bool(0, "finished")
  and (part_num(0, "ring_laps_done") or 0) == 0, part_text(0))

-- ---------------------------------------------------------------------------
-- 3. Intermediate lap resets checkpoints and broadcasts ke_lap.
-- ---------------------------------------------------------------------------
advance(1)
events = {}
ke_onLap(0, "1|3")
local lap1_payload = event_data("ke_lap")
report("ring_intermediate_lap",
  (part_num(0, "ring_laps_done") or 0) == 1
    and (part_num(0, "cp_progress") or -1) == 0
    and not part_bool(0, "finished")
    and lap1_payload ~= nil
    and lap1_payload:match("^0|1|3|[%d%.]+|[%d%.]+$") ~= nil,
  tostring(lap1_payload) .. " | " .. part_text(0))

-- After the reset a lap cannot be claimed without checkpoints, even after
-- the ke_lap throttle window has passed.
advance(2)
ke_onLap(0, "2|3")
report("ring_lap_rejected_after_reset", (part_num(0, "ring_laps_done") or 0) == 1, part_text(0))
pass_lap(0, 4, 2)
report("ring_lap_two", (part_num(0, "ring_laps_done") or 0) == 2
  and (part_num(0, "cp_progress") or -1) == 0
  and not part_bool(0, "finished"), part_text(0))

-- ---------------------------------------------------------------------------
-- 4. Final lap finishes, second player finishes, results and points.
-- ---------------------------------------------------------------------------
events = {}
pass_lap(0, 4, 2)
report("ring_final_lap_finishes", part_bool(0, "finished")
  and (part_num(0, "ring_laps_done") or 0) == 3
  and (part_num(0, "finish_time") or 0) >= 5
  and state_phase() == "racing",
  part_text(0) .. " phase=" .. state_phase())
local final_payload = event_data("ke_lap")
report("ring_final_lap_event", final_payload ~= nil
  and final_payload:match("^0|3|3|[%d%.]+|[%d%.]+$") ~= nil, tostring(final_payload))

-- Finished player cannot add laps.
ke_onCpTotal(0, "4")
ke_onCheckpoint(0, "1|4")
advance(2)
ke_onLap(0, "3|3")
report("ring_finished_ignores_lap", (part_num(0, "ring_laps_done") or 0) == 3, part_text(0))

pass_lap(1, 4, 2)
pass_lap(1, 4, 2)
pass_lap(1, 4, 2)
report("ring_all_finished",
  state_phase() == "finished"
    and part_bool(1, "finished")
    and (part_num(1, "ring_laps_done") or 0) == 3,
  state_phase() .. " | " .. part_text(1))
local order = state_text():match('"finish_order":%[(.-)%]') or ""
report("ring_order_points",
  order:find('"place":1,"name":"Player0"', 1, true) ~= nil
    and order:find('"place":2,"name":"Player1"', 1, true) ~= nil
    and order:find('"score":11', 1, true) ~= nil
    and order:find('"score":9', 1, true) ~= nil,
  order)
local start_log = last_event("race_start") or ""
local end_log = last_event("race_end") or ""
report("ring_history_events",
  start_log:find('"format":"ring"', 1, true) ~= nil
    and end_log:find('"reason":"all_finished"', 1, true) ~= nil,
  start_log .. " || " .. end_log)

-- ---------------------------------------------------------------------------
-- 5. SET_RING_LAPS command clamps 2..5 and settings.txt loads ring_laps.
-- ---------------------------------------------------------------------------
send_cmd("SET_RING_LAPS|4")
local after4 = state_num("ring_laps")
send_cmd("SET_RING_LAPS|99")
local after99 = state_num("ring_laps")
send_cmd("SET_RING_LAPS|1")
local after1 = state_num("ring_laps")
report("ring_laps_command_clamp",
  after4 == 4 and after99 == 5 and after1 == 2,
  string.format("4->%s 99->%s 1->%s", tostring(after4), tostring(after99), tostring(after1)))

set_world({ 0, 1 })
write_settings("ring", 2)
events = {}
start_race()
run_ticks(8)
local prepare2 = nil
for _, ev in ipairs(events) do
  if ev.event == "ke_prepare" and ev.pid == 0 then prepare2 = ev end
end
local pp2 = split(prepare2 and prepare2.data)
report("ring_laps_from_settings",
  #pp2 >= 26 and pp2[26] == "2" and state_num("ring_laps") == 2,
  "p26=" .. tostring(pp2[26]) .. " state=" .. tostring(state_num("ring_laps")))
pass_lap(0, 4, 2)
pass_lap(0, 4, 2)
report("ring_two_lap_race_finishes", part_bool(0, "finished")
  and (part_num(0, "ring_laps_done") or 0) == 2, part_text(0))
ke_onChatMessage(0, "Player0", "/stoprace")

-- ---------------------------------------------------------------------------
-- 6. Ring lap-prefixed pickup ids from lap 2: the server keeps them separate
--    and sends the already-taken ids of the player's next lap on ke_lap.
-- ---------------------------------------------------------------------------
write_settings("ring", 3, "arcade")
set_world({ 0, 1 })
events = {}
start_race()
run_ticks(8)
ke_onPowerupClaim(0, "2:5|shield|20|0|0")
advance(2)
ke_onPowerupClaim(0, "7|shield|20|0|0")
local gotClaim2 = false
local gotClaim1 = false
for _, ev in ipairs(events) do
  if ev.event == "ke_powerup_granted" and ev.pid == 0 then
    if ev.data == "2:5|shield" then gotClaim2 = true end
    if ev.data == "7|shield" then gotClaim1 = true end
  end
end
ke_onCpTotal(0, "4")
for i = 1, 4 do ke_onCheckpoint(0, tostring(i) .. "|4") end
advance(2)
events = {}
ke_onLap(0, "1|3")
local takenForNextLap = {}
for _, ev in ipairs(events) do
  if ev.event == "ke_powerup_taken" and ev.pid == 0 then
    takenForNextLap[#takenForNextLap + 1] = tostring(ev.data)
  end
end
report("ring_next_lap_sends_only_next_lap_taken_ids",
  gotClaim2 and gotClaim1 and #takenForNextLap == 1
    and takenForNextLap[1] == "2:5",
  string.format("claim2=%s claim1=%s taken=%s",
    tostring(gotClaim2), tostring(gotClaim1), table.concat(takenForNextLap, ",")))
ke_onChatMessage(0, "Player0", "/stoprace")

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
