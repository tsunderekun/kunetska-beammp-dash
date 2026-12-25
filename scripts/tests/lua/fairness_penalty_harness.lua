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
  part_num(0, "cp_progress") == 1 and part_num(0, "penalty_sec") == 0 and incident_count("cut") == 0
    and state_text():find('"dq_reason":null', 1, true) ~= nil,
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
stop_race()

-- First ke_cut with progress 0/5 charges all five remaining CPs (cap 6*perCp);
-- a repeated finish attempt after progress grows adds nothing.
start_sprint_race("sprint", true)
ke_onCpTotal(0, "5")
reset_logs()
ke_onCut(0, "1|5")
local firstCutPenalty = part_num(0, "penalty_sec")
local firstCutIncidents = incident_count("cut")
advance(2)
ke_onCut(0, "3|5")
report("cut_repeated_finish_attempt_no_double",
  firstCutPenalty == 50 and firstCutIncidents == 1
    and part_num(0, "penalty_sec") == 50 and part_num(0, "cut_count") == 1
    and part_num(0, "cut_penalties") == 50 and incident_count("cut") == 1
    and event_count("ke_penalty") == 1 and event_count("ke_fairness_violation") == 1
    and incident_has('"detail":"checkpoint 0/5"'),
  tostring(firstCutPenalty) .. " incidents=" .. tostring(firstCutIncidents)
    .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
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

-- ke_arrived after ke_cut on the same progress must not double-charge.
start_sprint_race("sprint", true)
advance(6)
ke_onCpTotal(0, "5")
reset_logs()
ke_onCut(0, "1|5")
local cutBeforeArrived = part_num(0, "penalty_sec")
advance(2)
reset_logs()
ke_onArrived(0, "")
report("cut_arrived_after_ke_cut_no_double",
  cutBeforeArrived == 50 and not part_bool(0, "finished")
    and part_num(0, "penalty_sec") == 50 and part_num(0, "cut_count") == 1
    and incident_count("cut") == 1 and event_count("ke_penalty") == 0
    and event_count("ke_fairness_violation") == 0 and chat_has("Финиш отклонён", 0),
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
    and part_bool(0, "disq") and event_count("ke_disq") == 1
    and state_text():find('"dq_reason":"nodegrabber_drag"', 1, true) ~= nil,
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
-- 7. Route jump forward in ke_pos_update -> cut penalty, new dist accepted.
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", true)
advance(13) -- leave the start grace window
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
report("pos_normal_decrement_accepted",
  part_num(0, "dist") == 480 and part_num(0, "penalty_sec") == 0
    and part_num(0, "cut_count") == 0 and incident_count("cut") == 0
    and part_num(0, "drag_violations") == 0 and incident_count("drag") == 0,
  tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec")))
advance(1)
reset_logs()
ke_onPosUpdate(0, "100.0")
report("pos_route_jump_penalized",
  part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 10
    and part_num(0, "cut_count") == 1 and part_num(0, "cut_penalties") == 10
    and part_num(0, "drag_violations") == 0
    and incident_count("cut") == 1 and incident_count("drag") == 0
    and incident_has("route jump -380m")
    and event_count("ke_penalty") == 1 and event_count("ke_fairness_violation") == 1
    and event_data("ke_fairness_violation", 0) == "cut|1|3|10|penalty"
    and tostring(event_data("ke_penalty", 0)):find("Резкий скачок", 1, true) ~= nil
    and chat_has("резко скачнул", 0) and not chat_has("Ctrl", 0),
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")) .. " drag=" .. tostring(incident_count("drag")))
advance(1)
ke_onPosUpdate(0, "90.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "80.0")
snapshot()
report("pos_route_jump_no_repeat",
  part_num(0, "dist") == 80 and part_num(0, "penalty_sec") == 10
    and part_num(0, "cut_count") == 1 and incident_count("cut") == 1
    and incident_count("drag") == 0 and event_count("ke_penalty") == 1,
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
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
  part_num(0, "dist") == 260 and part_num(0, "penalty_sec") == 0
    and incident_count("cut") == 0 and incident_count("drag") == 0,
  tostring(part_num(0, "dist")))
stop_race()

-- During the start grace window a jump is accepted without a penalty.
start_sprint_race("sprint", false)
advance(1)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "100.0")
snapshot()
report("pos_jump_in_grace_no_penalty",
  part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 0
    and incident_count("cut") == 0 and incident_count("drag") == 0,
  tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec")))
stop_race()

-- cut_limit=0 means no DQ, but the jump is still penalized exactly once.
setup("sprint", true, nil, "cut_mode=penalty\ncut_penalty_sec=10\ncut_limit=0\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local limitZeroOk = to_racing()
advance(13)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
advance(1)
reset_logs()
ke_onPosUpdate(0, "100.0")
snapshot()
report("pos_route_jump_limit_zero_single_penalty",
  limitZeroOk and part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 10
    and part_num(0, "cut_count") == 1 and not part_bool(0, "disq")
    and incident_count("cut") == 1 and incident_count("dq") == 0
    and event_count("ke_penalty") == 1,
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec")))
stop_race()

-- cut_mode=off logs the jump as a cut incident only and still updates dist.
setup("sprint", true, nil, "cut_mode=off\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local jumpOffOk = to_racing()
advance(13)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
advance(1)
reset_logs()
ke_onPosUpdate(0, "100.0")
snapshot()
report("pos_route_jump_cut_off_mode_logs_only",
  jumpOffOk and part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 0
    and part_num(0, "cut_count") == 0 and part_num(0, "cut_penalties") == 0
    and not part_bool(0, "disq") and incident_count("cut") == 1
    and incident_has("route jump -380m") and event_count("ke_penalty") == 0
    and event_count("ke_fairness_violation") == 0 and event_count("ke_disq") == 0,
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
stop_race()

-- Drag format never applies cut penalties; a jump only logs a cut incident.
start_sprint_race("sprint", true)
send_cmd("SET_RACE_FORMAT|drag")
advance(13)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
advance(1)
reset_logs()
ke_onPosUpdate(0, "100.0")
snapshot()
report("pos_route_jump_drag_format_no_penalty",
  part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 0
    and part_num(0, "cut_count") == 0 and part_num(0, "drag_violations") == 0
    and incident_count("cut") == 1 and incident_count("drag") == 0
    and incident_has("route jump -380m") and event_count("ke_penalty") == 0
    and not part_bool(0, "disq"),
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
stop_race()

-- Derby never applies cut penalties; a jump only logs a cut incident.
setup("derby", false, { 0, 99 })
ke_onChatMessage(0, players[0] or "Player0", "/race")
local derbyJumpOk = to_racing(40)
advance(13)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
advance(1)
reset_logs()
ke_onPosUpdate(0, "100.0")
snapshot()
report("pos_route_jump_derby_no_penalty",
  derbyJumpOk and part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 0
    and part_num(0, "cut_count") == 0 and part_num(0, "drag_violations") == 0
    and incident_count("cut") == 1 and incident_count("drag") == 0
    and incident_has("route jump -380m") and event_count("ke_penalty") == 0
    and not part_bool(0, "disq"),
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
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
ke_onChatMessage(0, players[0] or "Player0", "/race")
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

-- ---------------------------------------------------------------------------
-- 9. Fairness settings: defaults, settings.txt, commands and config request.
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", true)
reset_logs()
ke_onFairnessReq(0, "")
report("fairness_config_defaults_request",
  event_count("ke_fairness_config") == 1
    and event_data("ke_fairness_config", 0) == "penalty|10|3|penalty|20|3",
  tostring(event_data("ke_fairness_config", 0)))
reset_logs()
ke_onFairnessReq(99, "")
report("fairness_config_req_rejects_offline", event_count("ke_fairness_config") == 0,
  "events=" .. tostring(event_count("ke_fairness_config")))
stop_race()

setup("sprint", true, nil,
  "cut_mode=off\ncut_penalty_sec=25\ncut_limit=2\ndrag_mode=disq\ndrag_penalty_sec=35\ndrag_limit=4\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local customOk = to_racing()
reset_logs()
ke_onFairnessReq(0, "")
report("fairness_settings_loaded",
  customOk and event_data("ke_fairness_config", 0) == "off|25|2|disq|35|4",
  tostring(event_data("ke_fairness_config", 0)))
stop_race()

setup("sprint", true, nil,
  "cut_mode=penalty\ncut_penalty_sec=999\ncut_limit=99\ndrag_mode=penalty\ndrag_penalty_sec=1\ndrag_limit=-5\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local clampOk = to_racing()
reset_logs()
ke_onFairnessReq(0, "")
report("fairness_settings_clamped",
  clampOk and event_data("ke_fairness_config", 0) == "penalty|60|10|penalty|5|0",
  tostring(event_data("ke_fairness_config", 0)))
stop_race()

start_sprint_race("sprint", false)
reset_logs()
send_cmd("SET_CUT_MODE|disq")
local cmd1 = event_data("ke_fairness_config", -1)
send_cmd("SET_CUT_PENALTY|999")
local cmd2 = event_data("ke_fairness_config", -1)
send_cmd("SET_CUT_PENALTY|1")
local cmd3 = event_data("ke_fairness_config", -1)
send_cmd("SET_CUT_LIMIT|99")
local cmd4 = event_data("ke_fairness_config", -1)
send_cmd("SET_CUT_LIMIT|0")
local cmd5 = event_data("ke_fairness_config", -1)
send_cmd("SET_CUT_MODE|bogus")
local cmd6 = event_data("ke_fairness_config", -1)
report("fairness_commands_cut",
  cmd1 == "disq|10|3|penalty|20|3" and cmd2 == "disq|60|3|penalty|20|3"
    and cmd3 == "disq|5|3|penalty|20|3" and cmd4 == "disq|5|10|penalty|20|3"
    and cmd5 == "disq|5|0|penalty|20|3" and cmd6 == "disq|5|0|penalty|20|3",
  tostring(cmd1) .. " / " .. tostring(cmd2) .. " / " .. tostring(cmd3) .. " / "
    .. tostring(cmd4) .. " / " .. tostring(cmd5) .. " / " .. tostring(cmd6))
send_cmd("SET_DRAG_MODE|off")
local cmd7 = event_data("ke_fairness_config", -1)
send_cmd("SET_DRAG_PENALTY|500")
local cmd8 = event_data("ke_fairness_config", -1)
send_cmd("SET_DRAG_PENALTY|0")
local cmd9 = event_data("ke_fairness_config", -1)
send_cmd("SET_DRAG_LIMIT|99")
local cmd10 = event_data("ke_fairness_config", -1)
send_cmd("SET_DRAG_LIMIT|0")
local cmd11 = event_data("ke_fairness_config", -1)
report("fairness_commands_drag",
  cmd7 == "disq|5|0|off|20|3" and cmd8 == "disq|5|0|off|120|3"
    and cmd9 == "disq|5|0|off|5|3" and cmd10 == "disq|5|0|off|5|10"
    and cmd11 == "disq|5|0|off|5|0",
  tostring(cmd7) .. " / " .. tostring(cmd8) .. " / " .. tostring(cmd9) .. " / "
    .. tostring(cmd10) .. " / " .. tostring(cmd11))
stop_race()

-- ---------------------------------------------------------------------------
-- 10. Cut modes: off, custom penalty/limit DQ, disq immediate.
-- ---------------------------------------------------------------------------
setup("sprint", true, nil, "cut_mode=off\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local offRaceOk = to_racing()
advance(6)
ke_onCpTotal(0, "4")
ke_onCheckpoint(0, "1|4")
reset_logs()
ke_onArrived(0, "")
report("cut_off_finish_allowed_no_penalty",
  offRaceOk and part_bool(0, "finished") and part_num(0, "penalty_sec") == 0
    and not part_bool(0, "disq") and incident_count("cut") == 1
    and incident_has("checkpoint 1/4") and event_count("ke_penalty") == 0
    and event_count("ke_disq") == 0,
  "finished=" .. tostring(part_bool(0, "finished")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
stop_race()

setup("sprint", true, nil, "cut_mode=off\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local offGapOk = to_racing()
reset_logs()
ke_onCheckpoint(0, "3|4")
report("cut_off_gap_logs_only",
  offGapOk and part_num(0, "penalty_sec") == 0 and part_num(0, "cut_count") == 0
    and part_num(0, "cp_progress") == 3 and incident_count("cut") == 1
    and event_count("ke_penalty") == 0 and not part_bool(0, "disq"),
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

setup("sprint", true, nil, "cut_mode=penalty\ncut_penalty_sec=25\ncut_limit=2\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local customCutOk = to_racing()
reset_logs()
ke_onCut(0, "2|3")
local firstCustomPen = part_num(0, "penalty_sec")
local firstCustomViolation = event_data("ke_fairness_violation", 0)
local firstCustomDisq = part_bool(0, "disq")
advance(2)
-- A repeated ke_cut at the same progress is covered by cut_finish_charged;
-- trigger the second custom cut through a checkpoint gap instead.
ke_onCheckpoint(0, "3|3")
report("cut_custom_penalty_limit_dq",
  customCutOk and firstCustomPen == 50 and firstCustomViolation == "cut|1|2|50|penalty"
    and not firstCustomDisq and part_num(0, "penalty_sec") == 100
    and part_num(0, "cut_count") == 2 and incident_count("cut") == 2
    and event_count("ke_fairness_violation") == 2
    and event_data("ke_fairness_violation", 0) == "cut|2|2|50|disq"
    and incident_count("dq") == 1 and incident_has("cut limit exceeded")
    and part_bool(0, "disq") and event_count("ke_disq") == 1
    and state_text():find('"dq_reason":"cut_limit"', 1, true) ~= nil,
  "first=" .. tostring(firstCustomPen) .. " violation=" .. tostring(firstCustomViolation)
    .. " pen=" .. tostring(part_num(0, "penalty_sec")) .. " dq=" .. tostring(incident_count("dq")))
advance(2)
reset_logs()
ke_onCut(0, "2|3")
report("cut_disq_blocks_more_penalties",
  part_num(0, "penalty_sec") == 100 and part_num(0, "cut_count") == 2
    and incident_count("cut") == 2 and event_count("ke_penalty") == 0,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

setup("sprint", true, nil, "cut_mode=penalty\ncut_penalty_sec=25\ncut_limit=3\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local capOk = to_racing()
reset_logs()
ke_onCut(0, "1|12")
report("cut_penalty_custom_cap",
  capOk and part_num(0, "penalty_sec") == 150 and part_num(0, "cut_penalties") == 150
    and part_num(0, "cut_count") == 1
    and event_data("ke_fairness_violation", 0) == "cut|1|3|150|penalty",
  tostring(part_num(0, "penalty_sec")))
stop_race()

setup("sprint", true, nil, "cut_mode=disq\ncut_limit=5\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local disqCutOk = to_racing()
reset_logs()
ke_onCut(0, "2|4")
report("cut_disq_mode_immediate",
  disqCutOk and part_bool(0, "disq") and part_num(0, "penalty_sec") == 0
    and part_num(0, "cut_count") == 1 and incident_count("cut") == 1
    and incident_count("dq") == 1 and incident_has("cut disqualification")
    and event_data("ke_fairness_violation", 0) == "cut|1|5|0|disq"
    and event_count("ke_disq") == 1
    and state_text():find('"dq_reason":"cut"', 1, true) ~= nil,
  "disq=" .. tostring(part_bool(0, "disq")) .. " dq=" .. tostring(incident_count("dq"))
    .. " violation=" .. tostring(event_data("ke_fairness_violation", 0)))
stop_race()

setup("sprint", true, nil, "cut_mode=disq\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local disqGapOk = to_racing()
reset_logs()
ke_onCpTotal(0, "8")
ke_onCheckpoint(0, "8|8")
report("cut_disq_mode_checkpoint_gap",
  disqGapOk and part_bool(0, "disq") and part_num(0, "cut_count") == 1
    and incident_count("cut") == 1 and incident_has("checkpoint 0/8")
    and incident_has("cut disqualification") and event_count("ke_disq") == 1,
  "disq=" .. tostring(part_bool(0, "disq")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

-- ---------------------------------------------------------------------------
-- 11. Sector too fast between checkpoints (min speed / teleport detection).
-- ---------------------------------------------------------------------------
local function sector_setup(extra, waitSec)
  setup("sprint", true, nil, extra)
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  local ok = to_racing()
  advance(13)
  ke_onCpTotal(0, "5")
  ke_onPosUpdate(0, "1000.0")
  ke_onCheckpoint(0, "1|5")
  ke_onPosUpdate(0, "910.0")
  ke_onPosUpdate(0, "820.0")
  ke_onPosUpdate(0, "730.0")
  ke_onPosUpdate(0, "640.0")
  advance(waitSec or 2)
  return ok
end

-- dt=1 is ignored: integer os.time() can under-report a short sector.
local sectorShortOk = sector_setup("cut_mode=penalty\ncut_penalty_sec=10\ncut_limit=3\n", 1)
reset_logs()
ke_onCheckpoint(0, "2|5")
report("sector_short_dt_ignored",
  sectorShortOk and part_num(0, "penalty_sec") == 0 and part_num(0, "cut_count") == 0
    and part_num(0, "cp_progress") == 2 and incident_count("cut") == 0
    and event_count("ke_penalty") == 0,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

local sectorOk = sector_setup("cut_mode=penalty\ncut_penalty_sec=10\ncut_limit=3\n", 2)
reset_logs()
ke_onCheckpoint(0, "2|5")
report("sector_too_fast_penalty",
  sectorOk and part_num(0, "penalty_sec") == 10 and part_num(0, "cut_count") == 1
    and part_num(0, "cut_penalties") == 10 and part_num(0, "cp_progress") == 2
    and incident_count("cut") == 1 and incident_has("sector too fast 360m in 2s")
    and event_data("ke_fairness_violation", 0) == "cut|1|3|10|penalty"
    and event_count("ke_penalty") == 1,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

sector_setup("cut_mode=penalty\ncut_penalty_sec=10\ncut_limit=3\n", 2)
reset_logs()
ke_onCheckpoint(0, "3|5")
report("sector_gap_priority_single_violation",
  part_num(0, "penalty_sec") == 10 and part_num(0, "cut_count") == 1
    and incident_count("cut") == 1 and incident_has("checkpoint 1/5")
    and not incident_has("sector too fast"),
  "cut=" .. tostring(incident_count("cut")) .. " has_sector=" .. tostring(incident_has("sector too fast")))
stop_race()

local sectorDisqOk = sector_setup("cut_mode=disq\n", 2)
reset_logs()
ke_onCheckpoint(0, "2|5")
report("sector_too_fast_disq",
  sectorDisqOk and part_bool(0, "disq") and part_num(0, "cut_count") == 1
    and part_num(0, "penalty_sec") == 0 and incident_count("cut") == 1
    and incident_has("sector too fast") and incident_has("cut disqualification")
    and event_count("ke_disq") == 1
    and state_text():find('"dq_reason":"cut"', 1, true) ~= nil,
  "disq=" .. tostring(part_bool(0, "disq")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

local sectorOffOk = sector_setup("cut_mode=off\n", 2)
reset_logs()
ke_onCheckpoint(0, "2|5")
report("sector_too_fast_off",
  sectorOffOk and not part_bool(0, "disq") and part_num(0, "penalty_sec") == 0
    and part_num(0, "cut_count") == 0 and incident_count("cut") == 1
    and incident_has("sector too fast") and event_count("ke_penalty") == 0
    and event_count("ke_disq") == 0,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

-- A route jump resets the sector baseline; the next normal checkpoint must not
-- be punished again as "sector too fast".
start_sprint_race("sprint", true)
advance(13)
ke_onCpTotal(0, "5")
ke_onPosUpdate(0, "1000.0")
ke_onCheckpoint(0, "1|5")
reset_logs()
advance(1)
ke_onPosUpdate(0, "100.0")
advance(2)
ke_onPosUpdate(0, "40.0")
ke_onCheckpoint(0, "2|5")
report("sector_base_reset_after_route_jump",
  part_num(0, "dist") == 40 and part_num(0, "cp_progress") == 2
    and part_num(0, "penalty_sec") == 10 and part_num(0, "cut_count") == 1
    and part_num(0, "cut_penalties") == 10
    and incident_count("cut") == 1 and incident_has("route jump -900m")
    and not incident_has("sector too fast")
    and event_count("ke_penalty") == 1 and event_count("ke_fairness_violation") == 1,
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut"))
    .. " sector=" .. tostring(incident_has("sector too fast")))
stop_race()

-- ---------------------------------------------------------------------------
-- 12. Off-route shortcut event ke_offroute.
-- ---------------------------------------------------------------------------
start_sprint_race("sprint", true)
reset_logs()
ke_onOffroute(0, "150|55")
report("offroute_penalty_and_detail",
  part_num(0, "penalty_sec") == 10 and part_num(0, "cut_count") == 1
    and part_num(0, "cut_penalties") == 10 and incident_count("cut") == 1
    and incident_has("offroute shortcut 150|55")
    and event_data("ke_fairness_violation", 0) == "cut|1|3|10|penalty"
    and event_count("ke_penalty") == 1 and not part_bool(0, "disq"),
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " violation="
    .. tostring(event_data("ke_fairness_violation", 0)))
ke_onOffroute(0, "160|55")
report("offroute_throttled",
  part_num(0, "penalty_sec") == 10 and part_num(0, "cut_count") == 1
    and incident_count("cut") == 1,
  "pen=" .. tostring(part_num(0, "penalty_sec")))
advance(3)
ke_onOffroute(0, "170|55")
report("offroute_repeats_after_throttle",
  part_num(0, "penalty_sec") == 20 and part_num(0, "cut_count") == 2
    and incident_count("cut") == 2 and event_data("ke_fairness_violation", 0) == "cut|2|3|10|penalty",
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(part_num(0, "cut_count")))
stop_race()

setup("sprint", true, nil, "cut_mode=off\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local offRouteOk = to_racing()
reset_logs()
ke_onOffroute(0, "100|50")
report("offroute_off_mode_logs_only",
  offRouteOk and part_num(0, "penalty_sec") == 0 and part_num(0, "cut_count") == 0
    and not part_bool(0, "disq") and incident_count("cut") == 1
    and incident_has("offroute shortcut 100|50")
    and event_count("ke_penalty") == 0 and event_count("ke_fairness_violation") == 0,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(incident_count("cut")))
stop_race()

setup("sprint", true, nil, "cut_mode=disq\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local disqRouteOk = to_racing()
reset_logs()
ke_onOffroute(0, "100|50")
report("offroute_disq_mode",
  disqRouteOk and part_bool(0, "disq") and part_num(0, "penalty_sec") == 0
    and incident_count("cut") == 1 and incident_count("dq") == 1
    and event_data("ke_fairness_violation", 0) == "cut|1|3|0|disq"
    and event_count("ke_disq") == 1,
  "disq=" .. tostring(part_bool(0, "disq")) .. " violation="
    .. tostring(event_data("ke_fairness_violation", 0)))
stop_race()

setup("sprint", true)
reset_logs()
ke_onOffroute(0, "100|50")
report("offroute_ignored_outside_racing",
  incident_count("cut") == 0 and event_count("ke_penalty") == 0,
  "cut=" .. tostring(incident_count("cut")))

-- One off-route cut plus a following checkpoint gap must not double-penalize.
start_sprint_race("sprint", true)
ke_onCpTotal(0, "4")
reset_logs()
ke_onOffroute(0, "120|45")
ke_onCheckpoint(0, "2|4")
report("offroute_then_checkpoint_gap_single_penalty",
  part_num(0, "penalty_sec") == 10 and part_num(0, "cut_count") == 1
    and part_num(0, "cut_penalties") == 10 and part_num(0, "cp_progress") == 2
    and incident_count("cut") == 1 and incident_has("offroute shortcut 120|45")
    and not incident_has("checkpoint 0/4")
    and event_count("ke_penalty") == 1 and event_count("ke_fairness_violation") == 1,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(part_num(0, "cut_count"))
    .. " incidents=" .. tostring(incident_count("cut")))
ke_onCheckpoint(0, "4|4")
report("cut_since_cp_resets_after_checkpoint",
  part_num(0, "penalty_sec") == 20 and part_num(0, "cut_count") == 2
    and part_num(0, "cp_progress") == 4 and incident_count("cut") == 2
    and incident_has("checkpoint 2/4"),
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(part_num(0, "cut_count")))
stop_race()

-- Off-route followed by a normal next checkpoint penalizes the off-route once.
start_sprint_race("sprint", true)
ke_onCpTotal(0, "4")
reset_logs()
ke_onOffroute(0, "120|45")
ke_onCheckpoint(0, "1|4")
report("offroute_then_normal_checkpoint_no_double",
  part_num(0, "penalty_sec") == 10 and part_num(0, "cut_count") == 1
    and part_num(0, "cp_progress") == 1 and incident_count("cut") == 1
    and event_count("ke_penalty") == 1,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(part_num(0, "cut_count")))
stop_race()

-- Off-route cut already accounts for the only missing checkpoint in ke_cut.
start_sprint_race("sprint", true)
ke_onCpTotal(0, "4")
reset_logs()
ke_onOffroute(0, "120|45")
advance(2)
ke_onCut(0, "4|4")
report("offroute_then_ke_cut_no_double",
  part_num(0, "penalty_sec") == 10 and part_num(0, "cut_count") == 1
    and incident_count("cut") == 1 and event_count("ke_penalty") == 1,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " cut=" .. tostring(part_num(0, "cut_count")))
stop_race()

start_sprint_race("sprint", true)
advance(6)
ke_onCpTotal(0, "4")
reset_logs()
ke_onOffroute(0, "120|45")
advance(2)
ke_onArrived(0, "")
report("offroute_then_arrived_reduces_missing",
  not part_bool(0, "finished") and part_num(0, "penalty_sec") == 40
    and part_num(0, "cut_count") == 2 and incident_count("cut") == 2
    and event_count("ke_penalty") == 2 and chat_has("Финиш отклонён", 0),
  "finished=" .. tostring(part_bool(0, "finished")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(part_num(0, "cut_count")))
stop_race()

start_sprint_race("sprint", true)
ke_onCpTotal(0, "4")
ke_onCheckpoint(0, "1|4")
ke_onCheckpoint(0, "2|4")
ke_onCheckpoint(0, "3|4")
reset_logs()
ke_onOffroute(0, "120|45")
advance(2)
ke_onArrived(0, "")
report("offroute_then_arrived_missing_zero_no_double",
  not part_bool(0, "finished") and part_num(0, "penalty_sec") == 10
    and part_num(0, "cut_count") == 1 and incident_count("cut") == 1
    and event_count("ke_penalty") == 1 and chat_has("Финиш отклонён", 0),
  "finished=" .. tostring(part_bool(0, "finished")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(part_num(0, "cut_count")))
stop_race()

-- ---------------------------------------------------------------------------
-- 13. Drag modes: off, disq, custom penalty/limit, limit 0.
-- ---------------------------------------------------------------------------
setup("sprint", false, nil, "drag_mode=off\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local dragOffOk = to_racing()
advance(2)
reset_logs()
ke_onNodegrab(0, "2.0")
report("drag_off_nodegrab_ignored",
  dragOffOk and part_num(0, "penalty_sec") == 0 and part_num(0, "drag_violations") == 0
    and incident_count("drag") == 0 and not part_bool(0, "disq")
    and event_count("ke_penalty") == 0 and event_count("ke_fairness_violation") == 0,
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " drag=" .. tostring(incident_count("drag")))
advance(13)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
advance(1)
reset_logs()
ke_onPosUpdate(0, "100.0")
snapshot()
report("drag_off_route_jump_accepted",
  part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 0
    and part_num(0, "drag_violations") == 0 and incident_count("drag") == 0
    and incident_count("cut") == 1 and incident_has("route jump -380m")
    and event_count("ke_penalty") == 0,
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
stop_race()

setup("sprint", false, nil, "drag_mode=disq\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local dragDisqOk = to_racing()
advance(2)
reset_logs()
ke_onNodegrab(0, "2.5")
report("drag_disq_mode_immediate",
  dragDisqOk and part_bool(0, "disq") and part_num(0, "penalty_sec") == 0
    and part_num(0, "drag_violations") == 1 and incident_count("drag") == 1
    and incident_count("dq") == 1 and incident_has("nodegrabber drag disqualification")
    and event_data("ke_fairness_violation", 0) == "drag|1|3|0|disq"
    and event_count("ke_disq") == 1
    and state_text():find('"dq_reason":"nodegrabber_drag"', 1, true) ~= nil,
  "disq=" .. tostring(part_bool(0, "disq")) .. " dq=" .. tostring(incident_count("dq")))
stop_race()

setup("sprint", false, nil, "drag_mode=disq\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local dragJumpDisqOk = to_racing()
advance(13)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
advance(1)
reset_logs()
ke_onPosUpdate(0, "100.0")
snapshot()
report("drag_disq_route_jump_not_disq",
  dragJumpDisqOk and not part_bool(0, "disq") and part_num(0, "dist") == 100
    and part_num(0, "penalty_sec") == 0 and part_num(0, "drag_violations") == 0
    and incident_count("cut") == 1 and incident_count("drag") == 0
    and incident_has("route jump -380m") and incident_count("dq") == 0
    and event_count("ke_disq") == 0,
  "disq=" .. tostring(part_bool(0, "disq")) .. " dist=" .. tostring(part_num(0, "dist"))
    .. " cut=" .. tostring(incident_count("cut")))
stop_race()

setup("sprint", false, nil, "drag_mode=penalty\ndrag_penalty_sec=35\ndrag_limit=2\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local dragCustomOk = to_racing()
advance(2)
reset_logs()
ke_onNodegrab(0, "1.0")
local firstDragPen = part_num(0, "penalty_sec")
local firstDragViolation = event_data("ke_fairness_violation", 0)
advance(1)
ke_onNodegrab(0, "1.0")
report("drag_custom_penalty_limit_dq",
  dragCustomOk and firstDragPen == 35 and firstDragViolation == "drag|1|2|35|penalty"
    and part_num(0, "penalty_sec") == 70 and part_num(0, "drag_violations") == 2
    and event_data("ke_fairness_violation", 0) == "drag|2|2|35|disq"
    and part_bool(0, "disq") and incident_count("dq") == 1
    and incident_has("nodegrabber drag limit exceeded") and event_count("ke_disq") == 1
    and state_text():find('"dq_reason":"nodegrabber_drag"', 1, true) ~= nil,
  "first=" .. tostring(firstDragPen) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " violation=" .. tostring(event_data("ke_fairness_violation", 0)))
stop_race()

setup("sprint", false, nil, "drag_mode=penalty\ndrag_penalty_sec=15\ndrag_limit=0\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local dragNoLimitOk = to_racing()
advance(2)
reset_logs()
for i = 1, 4 do
  ke_onNodegrab(0, "1.0")
  advance(1)
end
report("drag_limit_zero_no_dq",
  dragNoLimitOk and part_num(0, "penalty_sec") == 60 and part_num(0, "drag_violations") == 4
    and not part_bool(0, "disq") and incident_count("dq") == 0
    and incident_count("drag") == 4 and event_data("ke_fairness_violation", 0) == "drag|4|0|15|penalty",
  "pen=" .. tostring(part_num(0, "penalty_sec")) .. " dq=" .. tostring(incident_count("dq")))
stop_race()

-- ---------------------------------------------------------------------------
-- 14. Checkpoint repair and recovery teleports are protected from route jump
-- and fast-sector penalties, then normal protection expiry applies.
-- ---------------------------------------------------------------------------
setup("sprint", true, nil, "repair_mode=checkpoint\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local repairRaceOk = to_racing()
report("repair_checkpoint_race_ready", repairRaceOk, state_phase())
advance(13)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
reset_logs()
ke_onVehicleEdited(0, "0-0", "")
local repairSent = event_count("ke_repair_checkpoint")
local repairPenBefore = part_num(0, "penalty_sec")
local repairCutsBefore = incident_count("cut")
advance(1)
ke_onPosUpdate(0, "300.0")
snapshot()
report("repair_checkpoint_route_jump_ignored",
  repairSent == 1 and repairPenBefore == 0 and repairCutsBefore == 0
    and part_num(0, "dist") == 300 and part_num(0, "penalty_sec") == 0
    and part_num(0, "cut_count") == 0
    and incident_count("cut") == 0 and event_count("ke_penalty") == 0,
  "sent=" .. tostring(repairSent) .. " dist=" .. tostring(part_num(0, "dist"))
    .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
-- After the protection window a real forward teleport is penalized again.
advance(7)
ke_onPosUpdate(0, "290.0")
snapshot()
advance(1)
reset_logs()
ke_onPosUpdate(0, "10.0")
snapshot()
report("repair_checkpoint_protection_expires",
  part_num(0, "dist") == 10 and part_num(0, "penalty_sec") == 10
    and part_num(0, "cut_count") == 1
    and incident_count("cut") == 1 and incident_has("route jump -280m")
    and event_count("ke_penalty") == 1,
  "dist=" .. tostring(part_num(0, "dist")) .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
stop_race()

setup("sprint", true, nil, "repair_mode=checkpoint\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local repairSectorOk = to_racing()
advance(13)
ke_onCpTotal(0, "5")
ke_onPosUpdate(0, "1000.0")
ke_onCheckpoint(0, "1|5")
reset_logs()
ke_onVehicleEdited(0, "0-0", "")
advance(2)
ke_onPosUpdate(0, "40.0")
ke_onCheckpoint(0, "2|5")
report("repair_checkpoint_sector_fast_ignored",
  repairSectorOk and part_num(0, "cp_progress") == 2 and part_num(0, "dist") == 40
    and part_num(0, "penalty_sec") == 0 and part_num(0, "cut_count") == 0
    and incident_count("cut") == 0 and event_count("ke_penalty") == 0,
  "progress=" .. tostring(part_num(0, "cp_progress"))
    .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
stop_race()

start_sprint_race("sprint", true)
advance(13)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
reset_logs()
ke_onRecoverReq(0, "")
local recoverAccepted = event_count("ke_recover_ok") == 1
advance(1)
ke_onPosUpdate(0, "100.0")
snapshot()
report("recover_route_jump_ignored",
  recoverAccepted and part_num(0, "recoveries") == 1
    and part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 0
    and part_num(0, "cut_count") == 0
    and incident_count("cut") == 0 and event_count("ke_penalty") == 0,
  "accepted=" .. tostring(recoverAccepted) .. " dist=" .. tostring(part_num(0, "dist"))
    .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(incident_count("cut")))
stop_race()

-- 15. Checkpoint route realignment on self-overlapping tracks: a large
-- remaining-distance jump right after ke_cp is not a cut, the sector baseline
-- is rebased, and the protection expires.
setup("sprint", true)
ke_onChatMessage(0, players[0] or "Player0", "/race")
local alignRaceOk = to_racing()
advance(13)
ke_onCpTotal(0, "5")
ke_onPosUpdate(0, "1000.0")
snapshot()
ke_onCheckpoint(0, "1|5")
ke_onCpRealign(0, "100.0")
reset_logs()
advance(1)
ke_onPosUpdate(0, "100.0")
snapshot()
local alignJumpOk = alignRaceOk and part_num(0, "cp_progress") == 1
  and part_num(0, "dist") == 100 and part_num(0, "penalty_sec") == 0
  and part_num(0, "cut_count") == 0 and incident_count("cut") == 0
  and event_count("ke_penalty") == 0
reset_logs()
advance(1)
ke_onPosUpdate(0, "40.0")
ke_onCheckpoint(0, "2|5")
snapshot()
report("checkpoint_realign_route_and_sector_baseline",
  alignJumpOk and part_num(0, "cp_progress") == 2 and part_num(0, "dist") == 40
    and part_num(0, "penalty_sec") == 0 and part_num(0, "cut_count") == 0
    and incident_count("cut") == 0 and event_count("ke_penalty") == 0,
  "jumpOk=" .. tostring(alignJumpOk) .. " progress=" .. tostring(part_num(0, "cp_progress"))
    .. " dist=" .. tostring(part_num(0, "dist"))
    .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(part_num(0, "cut_count")))
-- A real forward teleport after a checkpoint still triggers a route jump.
advance(1)
reset_logs()
ke_onPosUpdate(0, "10.0")
ke_onCpRealign(0, "10.0")
snapshot()
report("checkpoint_realign_baseline_holds",
  part_num(0, "dist") == 10 and part_num(0, "penalty_sec") == 0
    and part_num(0, "cut_count") == 0 and incident_count("cut") == 0,
  "dist=" .. tostring(part_num(0, "dist"))
    .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cut=" .. tostring(part_num(0, "cut_count")))
stop_race()

-- 16. BeamNG's own reset in penalty mode can move the car to a nearby road
-- spot; the immediate route realignment must not charge a cut.
setup("sprint", true, nil, "repair_mode=penalty\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local resetRaceOk = to_racing()
advance(13)
ke_onPosUpdate(0, "500.0")
snapshot()
advance(1)
ke_onPosUpdate(0, "480.0")
snapshot()
reset_logs()
ke_onVehicleReset(0, "0-0", "")
advance(1)
ke_onPosUpdate(0, "100.0")
snapshot()
report("penalty_reset_route_jump_ignored",
  resetRaceOk and part_num(0, "dist") == 100
    and part_num(0, "penalty_sec") == 15 and part_num(0, "resets") == 1
    and part_num(0, "cut_count") == 0
    and incident_count("cut") == 0 and event_count("ke_penalty") == 1,
  "dist=" .. tostring(part_num(0, "dist"))
    .. " pen=" .. tostring(part_num(0, "penalty_sec"))
    .. " cuts=" .. tostring(incident_count("cut")))
stop_race()

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
