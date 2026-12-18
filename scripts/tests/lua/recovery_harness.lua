-- Loads the real server plugin with a mock BeamMP API and exercises the
-- client-authorized stuck-car recovery request (ke_recover_req). Run from a
-- temporary directory that contains
-- Resources/Server/KunetskaEvents/{main.lua,admins.txt,...} and a writable
-- runtime/ directory. No game client is involved.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local sent = {}
local events = {}
local players = {}
local vehicles = {}
local registered = {}

MP = {
  RegisterEvent = function(event, handler) registered[event] = handler end,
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

local function reset_logs()
  sent = {}
  events = {}
end

local function event_count(name)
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

local function incident_count(kind)
  local n = 0
  for line in read_file(runtime .. "events.ndjson"):gmatch("[^\n]+") do
    if line:find('"type":"incident"', 1, true) and line:find('"kind":"' .. kind .. '"', 1, true) then
      n = n + 1
    end
  end
  return n
end

local function set_world(ids)
  players = {}
  vehicles = {}
  for index, pid in ipairs(ids) do
    players[pid] = "Player" .. tostring(pid)
    vehicles[pid] = {
      pos = { x = index * 20, y = 0, z = 0 },
      vel = { x = 0, y = 0, z = 0 },
    }
  end
end

local function write_settings(format, checkpoints, extra)
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. format .. "\n"
    .. "random_start=0\n"
    .. "bomzh_filter=1\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=120\n"
    .. "checkpoints_enabled=" .. (checkpoints and "1" or "0") .. "\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=off\n"
    .. "balance_enabled=0\n"
    .. "finish_radius=15\n"
    .. (extra or "")
  )
  f:close()
end

local function write_pool(content)
  local f = assert(io.open("Resources/Server/KunetskaEvents/active_pool.txt", "w"))
  f:write(content)
  f:close()
end

local function send_cmd(line)
  local f = assert(io.open(runtime .. "cmd.txt", "w"))
  f:write(line .. "\n")
  f:close()
  advance(1)
  ke_onTick()
end

local function stop_race()
  if state_phase() ~= "idle" then
    ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
    ke_onTick()
  end
end

local function setup(format, checkpoints, ids, extra)
  stop_race()
  set_world(ids or { 0 })
  write_settings(format, checkpoints, extra)
  send_cmd("SET_RACE_FORMAT|" .. format)
  os.remove(runtime .. "events.ndjson")
  reset_logs()
end

local function to_racing(maxTicks)
  for _ = 1, maxTicks or 20 do
    if state_phase() == "racing" then return true end
    advance(1)
    ke_onTick()
  end
  return state_phase() == "racing"
end

local function start_sprint_race(format, checkpoints, ids)
  setup(format or "sprint", checkpoints, ids)
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  return to_racing()
end

write_pool("covet|Ibishu Covet|base_a\n")

-- 0. Event registration is wired in ke_onInit.
report("recover_event_registered", registered["ke_recover_req"] == "ke_onRecoverReq",
  tostring(registered["ke_recover_req"]))

-- 1. Racing: first recovery is accepted, counted and leaves fairness untouched.
local raceOk = start_sprint_race("sprint", true)
report("race_reaches_racing", raceOk, state_phase())
reset_logs()
ke_onRecoverReq(0, "")
report("recover_ok_first",
  event_count("ke_recover_ok") == 1 and event_data("ke_recover_ok", 0) == "1"
    and event_count("ke_recover_denied") == 0
    and #sent == 0 and event_count("ke_penalty") == 0
    and event_count("ke_fairness_violation") == 0 and event_count("ke_disq") == 0,
  "ok=" .. tostring(event_count("ke_recover_ok")) .. " payload=" .. tostring(event_data("ke_recover_ok", 0))
    .. " chat=" .. tostring(#sent))
report("recover_state_fields_first",
  part_num(0, "recoveries") == 1 and part_num(0, "penalty_sec") == 0
    and part_num(0, "resets") == 0 and part_num(0, "drag_violations") == 0
    and part_num(0, "cut_count") == 0 and part_num(0, "cut_penalties") == 0
    and part_num(0, "repair_points") == 0 and not part_bool(0, "disq")
    and state_text():find('"dq_reason":null', 1, true) ~= nil,
  "recoveries=" .. tostring(part_num(0, "recoveries")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " resets=" .. tostring(part_num(0, "resets")))
report("recover_no_incidents_first",
  incident_count("cut") == 0 and incident_count("drag") == 0
    and incident_count("reset") == 0 and incident_count("dq") == 0,
  "cut=" .. tostring(incident_count("cut")) .. " drag=" .. tostring(incident_count("drag"))
    .. " reset=" .. tostring(incident_count("reset")) .. " dq=" .. tostring(incident_count("dq")))
_G.state_json_after_first = state_text()

-- 2. Immediate repeat hits the 5s cooldown and does not change state.
reset_logs()
ke_onRecoverReq(0, "")
report("recover_cooldown_denied",
  event_count("ke_recover_denied") == 1 and event_data("ke_recover_denied", 0) == "cooldown"
    and event_count("ke_recover_ok") == 0 and part_num(0, "recoveries") == 1,
  "denied=" .. tostring(event_data("ke_recover_denied", 0))
    .. " recoveries=" .. tostring(part_num(0, "recoveries")))

-- 3. After the cooldown the next recovery is accepted and increments the count.
advance(5)
reset_logs()
ke_onRecoverReq(0, "")
report("recover_ok_after_cooldown",
  event_count("ke_recover_ok") == 1 and event_data("ke_recover_ok", 0) == "2"
    and event_count("ke_recover_denied") == 0
    and part_num(0, "recoveries") == 2 and part_num(0, "penalty_sec") == 0
    and part_num(0, "resets") == 0 and part_num(0, "drag_violations") == 0
    and part_num(0, "cut_count") == 0 and not part_bool(0, "disq")
    and #sent == 0 and incident_count("cut") == 0 and incident_count("drag") == 0
    and incident_count("reset") == 0 and incident_count("dq") == 0
    and event_count("ke_penalty") == 0 and event_count("ke_fairness_violation") == 0,
  "payload=" .. tostring(event_data("ke_recover_ok", 0))
    .. " recoveries=" .. tostring(part_num(0, "recoveries"))
    .. " chat=" .. tostring(#sent))
_G.state_json_after_second = state_text()

-- 4. A non-participant in a racing phase is rejected.
reset_logs()
ke_onRecoverReq(99, "")
report("recover_non_participant_denied",
  event_count("ke_recover_denied") == 1 and event_data("ke_recover_denied", 99) == "unavailable"
    and event_count("ke_recover_ok") == 0 and part_num(0, "recoveries") == 2,
  "denied=" .. tostring(event_data("ke_recover_denied", 99)))

-- 5. A disqualified participant is rejected while the race is still running.
stop_race()
local dnfRaceOk = start_sprint_race("sprint", true, { 0, 99 })
advance(1)
ke_onDnf(0, "broken")
reset_logs()
ke_onRecoverReq(0, "")
report("recover_after_dnf_denied",
  dnfRaceOk and state_phase() == "racing" and part_bool(0, "disq")
    and event_count("ke_recover_denied") == 1
    and event_data("ke_recover_denied", 0) == "unavailable"
    and event_count("ke_recover_ok") == 0 and part_num(0, "recoveries") == 0,
  "phase=" .. state_phase() .. " disq=" .. tostring(part_bool(0, "disq"))
    .. " denied=" .. tostring(event_data("ke_recover_denied", 0)))
stop_race()

-- 6. A finished participant is rejected while the race is still running.
local finishRaceOk = start_sprint_race("sprint", true, { 0, 99 })
advance(6)
ke_onArrived(0, "")
reset_logs()
ke_onRecoverReq(0, "")
report("recover_after_finish_denied",
  finishRaceOk and state_phase() == "racing" and part_bool(0, "finished")
    and event_count("ke_recover_denied") == 1
    and event_data("ke_recover_denied", 0) == "unavailable"
    and event_count("ke_recover_ok") == 0,
  "phase=" .. state_phase() .. " finished=" .. tostring(part_bool(0, "finished"))
    .. " denied=" .. tostring(event_data("ke_recover_denied", 0)))
stop_race()

-- 7. Countdown and idle phases are rejected with not_racing.
setup("sprint", true)
ke_onChatMessage(0, players[0] or "Player0", "/race")
local countdownPhase = state_phase()
reset_logs()
ke_onRecoverReq(0, "")
report("recover_countdown_denied",
  countdownPhase == "countdown" and event_count("ke_recover_denied") == 1
    and event_data("ke_recover_denied", 0) == "not_racing"
    and event_count("ke_recover_ok") == 0,
  "phase=" .. countdownPhase .. " denied=" .. tostring(event_data("ke_recover_denied", 0)))
stop_race()
reset_logs()
ke_onRecoverReq(0, "")
report("recover_idle_denied",
  state_phase() == "idle" and event_count("ke_recover_denied") == 1
    and event_data("ke_recover_denied", 0) == "not_racing"
    and event_count("ke_recover_ok") == 0,
  "phase=" .. state_phase() .. " denied=" .. tostring(event_data("ke_recover_denied", 0)))

-- 8. Works in drag, derby and rally formats while racing.
start_sprint_race("sprint", true)
send_cmd("SET_RACE_FORMAT|drag")
advance(6)
reset_logs()
ke_onRecoverReq(0, "")
report("recover_works_in_drag_format",
  event_count("ke_recover_ok") == 1 and event_data("ke_recover_ok", 0) == "1"
    and part_num(0, "recoveries") == 1 and part_num(0, "penalty_sec") == 0,
  "payload=" .. tostring(event_data("ke_recover_ok", 0))
    .. " recoveries=" .. tostring(part_num(0, "recoveries")))
stop_race()

setup("derby", false, { 0, 99 })
ke_onChatMessage(0, players[0] or "Player0", "/derby")
local derbyOk = to_racing(40)
advance(6)
reset_logs()
ke_onRecoverReq(0, "")
report("recover_works_in_derby_format",
  derbyOk and event_count("ke_recover_ok") == 1 and event_data("ke_recover_ok", 0) == "1"
    and part_num(0, "recoveries") == 1 and part_num(0, "penalty_sec") == 0,
  "racing=" .. tostring(derbyOk) .. " payload=" .. tostring(event_data("ke_recover_ok", 0))
    .. " recoveries=" .. tostring(part_num(0, "recoveries")))
stop_race()

setup("rally", true)
ke_onChatMessage(0, players[0] or "Player0", "/race")
local pick = nil
for _ = 1, 10 do
  for _, ev in ipairs(events) do
    if ev.event == "ke_pick_random_finish" then pick = ev end
  end
  if pick then break end
  advance(1)
  ke_onTick()
end
if pick then
  ke_onSendPos(pick.pid, "10.00|20.00|30.00|rally finish|gravel")
end
local rallyOk = to_racing(20)
advance(6)
reset_logs()
ke_onRecoverReq(0, "")
report("recover_works_in_rally_format",
  rallyOk and event_count("ke_recover_ok") == 1 and event_data("ke_recover_ok", 0) == "1"
    and part_num(0, "recoveries") == 1 and part_num(0, "penalty_sec") == 0,
  "racing=" .. tostring(rallyOk) .. " payload=" .. tostring(event_data("ke_recover_ok", 0))
    .. " recoveries=" .. tostring(part_num(0, "recoveries")))
stop_race()

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
