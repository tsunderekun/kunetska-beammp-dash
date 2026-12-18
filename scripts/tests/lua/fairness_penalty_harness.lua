-- Loads the real server plugin with a mock BeamMP API and exercises the cut
-- penalties and Ctrl-nodegrabber drag rules. Run from a temporary directory
-- that contains Resources/Server/KunetskaEvents/{main.lua,admins.txt,...} and
-- a writable runtime/ directory. No game client is involved.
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

-- Force one racing tick that rewrites state.json (ke_onTick writes every 2nd).
local function snapshot()
  ke_onTick()
  ke_onTick()
end

local function reset_logs()
  sent = {}
  events = {}
end

local function chat_has(needle, from)
  for i = (from or 0) + 1, #sent do
    if sent[i]:find(needle, 1, true) then return true end
  end
  return false
end

local function event_count(name)
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == name then n = n + 1 end
  end
  return n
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

local function incident_has(needle)
  return read_file(runtime .. "events.ndjson"):find(needle, 1, true) ~= nil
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

local function write_settings(format, checkpoints)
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

local function setup(format, checkpoints, ids)
  stop_race()
  set_world(ids or { 0 })
  write_settings(format, checkpoints)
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

-- ---------------------------------------------------------------------------
-- 1. ke_cp_total is accepted in countdown/racing only from participants.
-- ---------------------------------------------------------------------------
local ok = start_sprint_race("sprint", true)
report("race_reaches_racing", ok, state_phase())
stop_race()
setup("sprint", true)
ke_onChatMessage(0, players[0] or "Player0", "/race")
local phaseBefore = state_phase()
ke_onCpTotal(0, "7")
report("cp_total_accept_countdown", phaseBefore == "countdown" and part_num(0, "cp_total") == 7,
  phaseBefore .. " cp_total=" .. tostring(part_num(0, "cp_total")))
ke_onCpTotal(99, "4")
report("cp_total_reject_non_participant", part_num(0, "cp_total") == 7, tostring(part_num(0, "cp_total")))
ke_onCpTotal(0, "bad")
report("cp_total_reject_malformed", part_num(0, "cp_total") == 7, tostring(part_num(0, "cp_total")))
to_racing()
ke_onCpTotal(0, "8")
report("cp_total_accept_racing", part_num(0, "cp_total") == 8, tostring(part_num(0, "cp_total")))
stop_race()
ke_onCpTotal(0, "5")
report("cp_total_reject_idle", state_phase() == "idle" and part_text(0) == "", state_phase())
stop_race()

-- ---------------------------------------------------------------------------
-- 2. Checkpoint sequence, duplicates, gap -> cut + 10s per skipped CP (max 60).
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", true)
ke_onCpTotal(0, "4")
ke_onCheckpoint(0, "1|4")
ke_onCheckpoint(0, "1|4")
report("cp_sequence_duplicate_ignored",
  part_num(0, "cp_progress") == 1 and part_num(0, "penalty_sec") == 0 and incident_count("cut") == 0,
  tostring(part_num(0, "cp_progress")) .. " pen=" .. tostring(part_num(0, "penalty_sec")))
ke_onCheckpoint(0, "3|4")
report("cp_skip_cut_penalty",
  part_num(0, "penalty_sec") == 10 and part_num(0, "cp_progress") == 3
    and part_num(0, "cut_count") == 1 and part_num(0, "cut_penalties") == 10
    and incident_count("cut") == 1 and incident_has('"detail":"checkpoint 1/4"')
    and event_count("ke_penalty") == 1,
  tostring(part_num(0, "penalty_sec")) .. " progress=" .. tostring(part_num(0, "cp_progress"))
    .. " cut=" .. tostring(incident_count("cut")))
stop_race()

start_sprint_race("sprint", true)
ke_onCpTotal(0, "8")
ke_onCheckpoint(0, "8|8")
report("cp_skip_penalty_cap_60",
  part_num(0, "penalty_sec") == 60 and part_num(0, "cut_penalties") == 60
    and part_num(0, "cp_progress") == 8 and incident_count("cut") == 1,
  tostring(part_num(0, "penalty_sec")))
stop_race()

-- ---------------------------------------------------------------------------
-- 3. ke_cut: each confirmed cut is punished after 2s cooldown; not once/race.
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", true)
ke_onCut(0, "2|5")
local firstPenalty = part_num(0, "penalty_sec")
local firstIncidents = incident_count("cut")
ke_onCut(0, "2|5")
report("ke_cut_penalty_and_throttle",
  firstPenalty == 40 and firstIncidents == 1 and part_num(0, "penalty_sec") == 40
    and incident_count("cut") == 1 and event_count("ke_penalty") == 1
    and incident_has('"detail":"checkpoint 1/5"'),
  tostring(firstPenalty) .. " incidents=" .. tostring(firstIncidents))
advance(2)
ke_onCut(0, "2|5")
report("ke_cut_repeats_after_cooldown",
  part_num(0, "penalty_sec") == 80 and incident_count("cut") == 2 and part_num(0, "cut_count") == 2,
  tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

-- ---------------------------------------------------------------------------
-- 4. ke_arrived with unfinished checkpoints is rejected and penalized.
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", true)
advance(6)
ke_onCpTotal(0, "4")
ke_onCheckpoint(0, "1|4")
reset_logs()
ke_onArrived(0, "")
local elapsedPen = part_num(0, "penalty_sec")
report("arrived_incomplete_cp_rejected",
  not part_bool(0, "finished") and part_num(0, "finish_time") == nil
    and elapsedPen == 30 and incident_count("cut") == 1 and event_count("ke_penalty") == 1
    and chat_has("Финиш отклонён", 0) and chat_has("1/4", 0),
  "finished=" .. tostring(part_bool(0, "finished")) .. " pen=" .. tostring(elapsedPen)
    .. " chat=" .. tostring(chat_has("Финиш отклонён", 0)))
report("arrived_rejection_no_finish_order",
  state_text():find('"finish_order":[]', 1, true) ~= nil, state_text())
stop_race()

-- ke_cut + ke_arrived within the 2s cooldown must not double-penalize.
start_sprint_race("sprint", true)
advance(6)
ke_onCpTotal(0, "4")
ke_onCheckpoint(0, "1|4")
ke_onCut(0, "2|4")
reset_logs()
ke_onArrived(0, "")
report("arrived_after_cut_no_double",
  not part_bool(0, "finished") and part_num(0, "penalty_sec") == 30
    and incident_count("cut") == 1 and event_count("ke_penalty") == 0
    and chat_has("Финиш отклонён", 0),
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

-- Old clients that never send ke_cp_total (cp_total == 0) are not blocked.
start_sprint_race("sprint", true)
advance(6)
reset_logs()
ke_onArrived(0, "")
report("arrived_without_cp_total_allowed",
  part_bool(0, "finished") and part_num(0, "finish_time") ~= nil,
  "finished=" .. tostring(part_bool(0, "finished")))
stop_race()

-- ---------------------------------------------------------------------------
-- 5. Honest finish after all checkpoints includes penalty_sec in finish_time.
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", true)
advance(6)
ke_onCpTotal(0, "4")
ke_onCheckpoint(0, "1|4")
ke_onCheckpoint(0, "3|4") -- skip CP 2 -> +10s
ke_onCheckpoint(0, "4|4")
local elapsed = tonumber(state_text():match('"elapsed":(%d+)')) or -1
reset_logs()
ke_onArrived(0, "")
local finishTime = part_num(0, "finish_time")
report("honest_finish_with_penalty",
  part_bool(0, "finished") and part_num(0, "penalty_sec") == 10
    and finishTime ~= nil and elapsed >= 6 and math.abs(finishTime - (elapsed + 10)) < 0.05,
  "finished=" .. tostring(part_bool(0, "finished")) .. " finish=" .. tostring(finishTime)
    .. " elapsed=" .. tostring(elapsed))
stop_race()

-- ---------------------------------------------------------------------------
-- 6. ke_nodegrab: +20s and drag incident per violation, 3rd -> DQ.
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", false)
advance(2)
reset_logs()
ke_onNodegrab(0, "1.5")
report("nodegrab_first_penalty",
  part_num(0, "penalty_sec") == 20 and part_num(0, "drag_violations") == 1
    and incident_count("drag") == 1 and incident_has("nodegrabber drag 1.5m")
    and event_count("ke_penalty") == 1 and not part_bool(0, "disq"),
  tostring(part_num(0, "penalty_sec")))
ke_onNodegrab(0, "1.5")
report("nodegrab_throttle",
  part_num(0, "penalty_sec") == 20 and part_num(0, "drag_violations") == 1
    and incident_count("drag") == 1,
  tostring(part_num(0, "penalty_sec")))
advance(1)
ke_onNodegrab(0, "2.0")
report("nodegrab_second_penalty",
  part_num(0, "penalty_sec") == 40 and part_num(0, "drag_violations") == 2
    and incident_count("drag") == 2 and not part_bool(0, "disq"),
  tostring(part_num(0, "penalty_sec")))
advance(1)
ke_onNodegrab(0, "")
report("nodegrab_third_disq",
  part_num(0, "penalty_sec") == 60 and part_num(0, "drag_violations") == 3
    and incident_count("drag") == 3 and incident_count("dq") == 1
    and part_bool(0, "disq") and event_count("ke_disq") == 1,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " disq=" .. tostring(part_bool(0, "disq"))
    .. " dq=" .. tostring(incident_count("dq")))
stop_race()

-- Outside racing (countdown/idle) nodegrab is ignored.
setup("sprint", false)
ke_onChatMessage(0, players[0] or "Player0", "/race")
advance(1)
ke_onTick()
reset_logs()
ke_onNodegrab(0, "2.0")
local countdownText = state_text()
report("nodegrab_ignored_outside_racing",
  countdownText:find('"phase":"countdown"', 1, true) ~= nil
    and countdownText:find('"penalty_sec":20', 1, true) == nil
    and incident_count("drag") == 0,
  countdownText)
stop_race()

-- Nodegrabber rule still applies in drag format (not a cut rule).
start_sprint_race("sprint", true)
send_cmd("SET_RACE_FORMAT|drag")
reset_logs()
ke_onNodegrab(0, "3.0")
report("nodegrab_works_in_drag_format",
  part_num(0, "penalty_sec") == 20 and part_num(0, "drag_violations") == 1
    and incident_count("drag") == 1,
  tostring(part_num(0, "penalty_sec")))
stop_race()

-- ---------------------------------------------------------------------------
-- 7. Route jump forward in ke_pos_update -> drag penalty, old dist kept.
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", false)
advance(13) -- leave the start grace window
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
report("pos_normal_decrement_accepted",
  part_num(0, "dist") == 480 and part_num(0, "penalty_sec") == 0
    and part_num(0, "drag_violations") == 0 and incident_count("drag") == 0,
  tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec")))
advance(1)
reset_logs()
ke_onPosUpdate(0, "100.0")
report("pos_route_jump_penalized",
  part_num(0, "dist") == 480 and part_num(0, "penalty_sec") == 20
    and part_num(0, "drag_violations") == 1 and incident_count("drag") == 1
    and incident_has("route jump -380m"),
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " drag=" .. tostring(incident_count("drag")))
stop_race()

-- A backward report (dist grows) is normal and never punished.
start_sprint_race("sprint", false)
advance(13)
ke_onPosUpdate(0, "200.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "260.0")
snapshot()
report("pos_backward_move_no_penalty",
  part_num(0, "dist") == 260 and part_num(0, "penalty_sec") == 0 and incident_count("drag") == 0,
  tostring(part_num(0, "dist")))
stop_race()

-- During the start grace window a jump is accepted without a drag penalty.
start_sprint_race("sprint", false)
advance(1)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "100.0")
snapshot()
report("pos_jump_in_grace_no_penalty",
  part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 0 and incident_count("drag") == 0,
  tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec")))
stop_race()

-- ---------------------------------------------------------------------------
-- 8. Derby and drag formats never get cut penalties.
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", true)
ke_onCpTotal(0, "5")
ke_onCheckpoint(0, "1|5")
send_cmd("SET_RACE_FORMAT|drag")
reset_logs()
ke_onCheckpoint(0, "3|5")
ke_onCut(0, "2|5")
report("drag_format_no_cut_penalty",
  part_num(0, "penalty_sec") == 0 and incident_count("cut") >= 1,
  "pen=" .. tostring(part_num(0, "penalty_sec")))
stop_race()

setup("derby", false, { 0, 99 })
ke_onChatMessage(0, players[0] or "Player0", "/derby")
local derbyOk = to_racing(40)
reset_logs()
ke_onCheckpoint(0, "3|5")
ke_onCut(0, "2|5")
report("derby_no_cut_penalty",
  derbyOk and part_num(0, "penalty_sec") == 0,
  "racing=" .. tostring(derbyOk) .. " pen=" .. tostring(part_num(0, "penalty_sec")))
stop_race()

setup("rally", true)
ke_onChatMessage(0, players[0] or "Player0", "/race")
-- Rally asks the client to pick a finish; answer it so the race can start.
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
reset_logs()
ke_onCpTotal(0, "5")
ke_onCheckpoint(0, "3|5")
report("rally_gets_cut_penalty",
  rallyOk and part_num(0, "penalty_sec") == 20 and incident_count("cut") == 1,
  "racing=" .. tostring(rallyOk) .. " pen=" .. tostring(part_num(0, "penalty_sec")))
stop_race()

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
