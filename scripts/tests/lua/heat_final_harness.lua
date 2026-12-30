-- Loads the real server plugin with a mock BeamMP API and exercises heat_final.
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
local identifierOverrides = {}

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
    local ov = identifierOverrides[pid]
    if ov then return ov end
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
-- The plugin writes state atomically through os.rename(tmp, target). On
-- Windows the C runtime refuses to rename over an existing file, which would
-- leave the test reading the first snapshot forever. Removing the target first
-- is safe here because the file is fully written and closed before the rename.
local real_rename = os.rename
os.rename = function(source, target)
  if source:match("%.tmp%-%d+%-%d+$") then os.remove(target) end
  return real_rename(source, target)
end
-- The plugin tries to create/chmod runtime through the shell; the test already
-- created it, and running a real mkdir/chmod in a temp dir is unnecessary.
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

local function state_phase()
  return state_text():match('"phase":"([^"]+)"') or ""
end

local function participant_blob()
  return state_text():match('"participants":%[(.-)%],"finish_order"') or ""
end

local function participant_count()
  local n = 0
  for _ in participant_blob():gmatch('"pid"%s*:') do n = n + 1 end
  return n
end

local function events_text() return read_file(runtime .. "events.ndjson") end

local function last_event(kind)
  local found
  for line in events_text():gmatch("[^\n]+") do
    if line:find('"type":"' .. kind .. '"', 1, true) then found = line end
  end
  return found
end

local function count_sub(text, needle)
  local count = 0
  local start = 1
  while true do
    local at = text:find(needle, start, true)
    if not at then return count end
    count = count + 1
    start = at + #needle
  end
end

local function chat_has(needle, from)
  for i = (from or 0) + 1, #sent do
    if sent[i]:find(needle, 1, true) then return true end
  end
  return false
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
  ke_onChatMessage(0, players[0] or "Player0", "/race")
end

local function run_ticks(count)
  for _ = 1, count do
    advance(1)
    ke_onTick()
  end
end

local function arrive(pid, seconds)
  advance(seconds or 1)
  ke_onArrived(pid, "")
end

local function write_settings(format)
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. format .. "\n"
    .. "random_start=0\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=30\n"
    .. "checkpoints_enabled=0\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=off\n"
    .. "balance_enabled=0\n"
    .. "finish_radius=15\n"
  )
  f:close()
end

local function set_format(format)
  write_settings(format)
  local f = io.open(runtime .. "cmd.txt", "w")
  assert(f, "cannot write cmd.txt")
  f:write("SET_RACE_FORMAT|" .. format .. "\n")
  f:close()
  advance(1)
  ke_onTick()
end

-- ---------------------------------------------------------------------------
-- 1. Four-player heat -> final.
-- ---------------------------------------------------------------------------
set_world({ 0, 1, 2, 3 })
sent = {}
events = {}
start_race()
run_ticks(8)
report("heat_started_four", state_phase() == "racing" and participant_count() == 4,
  state_phase() .. " participants=" .. tostring(participant_count()))

arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
local finish_mark = #sent
arrive(3, 1)

report("heat_intermission", state_phase() == "intermission", state_phase())
report("heat_qualifiers_named",
  chat_has("Отбор завершён", finish_mark) and chat_has("Player0", finish_mark)
  and chat_has("Player1", finish_mark),
  table.concat(sent, " | "))
report("heat_eliminated_named",
  chat_has("Вне финала", finish_mark) and chat_has("Player2", finish_mark)
  and chat_has("Player3", finish_mark),
  table.concat(sent, " | "))

-- A second start must not take over during the break.
local busy_mark = #sent
start_race()
report("heat_blocks_second_start", chat_has("Заезд уже идёт", busy_mark), table.concat(sent, " | "))

advance(10)
events = {}
ke_onTick()
report("final_started_two",
  state_phase() == "countdown" and participant_count() == 2,
  state_phase() .. " participants=" .. tostring(participant_count()))
local final_blob = participant_blob()
report("final_only_qualifiers",
  final_blob:find('"name":"Player0"', 1, true) ~= nil
  and final_blob:find('"name":"Player1"', 1, true) ~= nil
  and final_blob:find('"name":"Player2"', 1, true) == nil
  and final_blob:find('"name":"Player3"', 1, true) == nil,
  final_blob)

run_ticks(8)
local prepared = {}
for _, ev in ipairs(events) do
  if ev.event == "ke_prepare" then prepared[ev.pid] = true end
end
report("final_only_qualifiers_prepared",
  prepared[0] == true and prepared[1] == true and prepared[2] == nil and prepared[3] == nil,
  "prepared 0=" .. tostring(prepared[0]) .. " 1=" .. tostring(prepared[1])
  .. " 2=" .. tostring(prepared[2]) .. " 3=" .. tostring(prepared[3]))

local winner_mark = #sent
arrive(1, 10)
arrive(0, 2)
report("final_winner_by_final",
  state_phase() == "finished" and chat_has("Победитель: Player1", winner_mark),
  state_phase() .. " | " .. table.concat(sent, " | "))

local log = events_text()
local heat_starts, final_starts, race_ends = 0, 0, 0
for line in log:gmatch("[^\n]+") do
  if line:find('"type":"race_start"', 1, true) then
    if line:find('"format":"heat_final"', 1, true) then
      if line:find('"stage":"heat"', 1, true) then heat_starts = heat_starts + 1 end
      if line:find('"stage":"final"', 1, true) then final_starts = final_starts + 1 end
    end
  elseif line:find('"type":"race_end"', 1, true) then
    race_ends = race_ends + 1
  end
end
report("history_two_stages",
  heat_starts == 1 and final_starts == 1 and race_ends >= 2,
  string.format("heat=%d final=%d ends=%d", heat_starts, final_starts, race_ends))

-- ---------------------------------------------------------------------------
-- 2. Two players: one race, no final.
-- ---------------------------------------------------------------------------
set_world({ 0, 1 })
sent = {}
local small_mark = #sent
start_race()
run_ticks(8)
local small_started = state_phase() == "racing" and chat_has("без финала", small_mark)
arrive(0, 6)
arrive(1, 2)
report("small_field_no_final",
  small_started and state_phase() == "finished"
  and not chat_has("Отбор завершён", small_mark)
  and not state_text():find('"phase":"intermission"', 1, true),
  state_phase() .. " | " .. table.concat(sent, " | "))

-- ---------------------------------------------------------------------------
-- 3. Finalists disappear during the break: final is cancelled, heat stands.
-- ---------------------------------------------------------------------------
set_world({ 0, 1, 2, 3 })
sent = {}
local cancel_hist_start = #events_text()
start_race()
run_ticks(8)
arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
players[1] = nil
players[2] = nil
players[3] = nil
local cancel_mark = #sent
advance(10)
ke_onTick()
local cancel_log = events_text():sub(cancel_hist_start + 1)
report("final_cancelled_without_two",
  state_phase() == "finished" and chat_has("Финал отменён", cancel_mark),
  state_phase() .. " | " .. table.concat(sent, " | "))
report("final_cancelled_scores_heat",
  state_text():find('"place":1,"name":"Player0".-,"score":11', 1, true) ~= nil
    or state_text():find('"score":11', 1, true) ~= nil,
  state_text():sub(1, 500))
local amend_line = last_event("race_amend")
report("final_cancelled_writes_race_amend",
  amend_line ~= nil and amend_line:find('"format":"heat_final"', 1, true) ~= nil
    and amend_line:find('"stage":"heat"', 1, true) ~= nil
    and amend_line:find('"name":"Player0"', 1, true) ~= nil
    and amend_line:find('"score":11', 1, true) ~= nil
    and count_sub(cancel_log, '"type":"race_start"') == 1
    and count_sub(cancel_log, '"type":"race_end"') == 1
    and count_sub(cancel_log, '"type":"race_amend"') == 1,
  tostring(amend_line) .. " | starts=" .. tostring(count_sub(cancel_log, '"type":"race_start"'))
    .. " ends=" .. tostring(count_sub(cancel_log, '"type":"race_end"')))

-- ---------------------------------------------------------------------------
-- 4. Existing formats keep their behaviour.
-- ---------------------------------------------------------------------------
set_world({ 0, 1, 2, 3 })
set_format("sprint")
sent = {}
local sprint_mark = #sent
start_race()
run_ticks(8)
arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
local sprint_log = last_event("race_start") or ""
report("sprint_unchanged",
  state_phase() == "finished"
  and sprint_log:find('"format":"sprint"', 1, true) ~= nil
  and sprint_log:find('"stage"', 1, true) == nil
  and not chat_has("Отбор завершён", sprint_mark),
  state_phase() .. " | " .. sprint_log)

set_format("rally")
events = {}
start_race()
-- Rally asks the client to pick a dirt-road finish first.
local rally_finish_pick = nil
for _, ev in ipairs(events) do
  if ev.event == "ke_pick_random_finish" then rally_finish_pick = ev end
end
if rally_finish_pick then
  ke_onSendPos(rally_finish_pick.pid, "10.00|20.00|30.00|проселочная дорога (~800м)")
end
run_ticks(8)
report("rally_checkpoints",
  state_phase() == "racing" and state_text():find('"checkpoints_enabled":true', 1, true) ~= nil,
  state_text())
ke_onChatMessage(0, "Player0", "/stoprace")

set_format("drag")
events = {}
start_race()
-- Drag asks the client for a straight 1/4 mile stretch.
local drag_pick = nil
for _, ev in ipairs(events) do
  if ev.event == "ke_pick_drag" then drag_pick = ev end
end
if drag_pick then
  ke_onSendDrag(drag_pick.pid, "0.00|0.00|0.00|0.00|402.34|0.00|0.00|1.00|402.3|A")
end
run_ticks(8)
local drag_prepare = nil
for _, ev in ipairs(events) do
  if ev.event == "ke_prepare" then drag_prepare = ev end
end
local drag_pu, drag_cp = nil, nil
if drag_prepare and type(drag_prepare.data) == "string" then
  local dp = {}
  for token in (drag_prepare.data .. "|"):gmatch("([^|]*)|") do dp[#dp + 1] = token end
  drag_pu = dp[20]
  drag_cp = dp[22]
end
report("drag_no_checkpoints",
  state_phase() == "racing" and state_text():find('"checkpoints_enabled":false', 1, true) ~= nil,
  state_text())
report("drag_powerups_off", drag_pu == "off" and drag_cp == "0", tostring(drag_pu) .. "|" .. tostring(drag_cp))
ke_onChatMessage(0, "Player0", "/stoprace")

-- Rally car configs must match the chosen road surface.
local pool_file = assert(io.open("Resources/Server/KunetskaEvents/active_pool.txt", "w"))
pool_file:write("bolide|Bolide|rally_gravel,rally_asphalt\ncovet|Covet|rally_gravel,rally_asphalt\n")
pool_file:close()
local rally_seen, rally_match, rally_surface_event = {}, true, true
for attempt = 1, 8 do
  set_format("rally")
  events = {}
  start_race()
  local pick, surf_ev = nil, nil
  for _, ev in ipairs(events) do
    if ev.event == "ke_pick_random_finish" then pick = ev end
    if ev.event == "ke_rally_surface" then surf_ev = ev end
  end
  if pick then
    local requested = tostring(pick.data):match("^([^|]+)") or ""
    local surface = (requested == "rally_asphalt") and "asphalt" or "gravel"
    if requested ~= "rally_asphalt" and requested ~= "rally_gravel" then
      rally_match = false
    end
    if not surf_ev or surf_ev.data ~= surface then rally_surface_event = false end
    ke_onSendPos(pick.pid, "10.00|20.00|30.00|rally finish|" .. surface)
    run_ticks(8)
    local cfg_ok = state_phase() == "racing"
      and state_text():find('"car_config":"rally_' .. surface .. '"', 1, true) ~= nil
      and state_text():find('"rally_surface":"' .. surface .. '"', 1, true) ~= nil
    rally_seen[surface] = cfg_ok
    ke_onChatMessage(0, "Player0", "/stoprace")
    if rally_seen.gravel and rally_seen.asphalt then break end
  else
    rally_match = false
  end
end
report("rally_surface_both_pick",
  rally_seen.gravel == true and rally_seen.asphalt == true and rally_match,
  tostring(rally_seen.gravel) .. "|" .. tostring(rally_seen.asphalt) .. "|match=" .. tostring(rally_match))
report("rally_car_matches_surface", rally_seen.gravel == true and rally_seen.asphalt == true,
  state_text())
report("rally_surface_broadcast", rally_surface_event, state_text())

-- Picker retry: the first client stays silent, the next player gets asked.
set_format("sprint")
local sf = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
sf:write(
  "allow_repair=0\nrepair_mode=disq\nrace_format=sprint\nrandom_start=1\n"
  .. "ready_check_enabled=0\ncountdown_sec=3\nfinish_timeout=30\n"
  .. "checkpoints_enabled=0\ndnf_broken=0\npowerup_mode=off\nbalance_enabled=0\nfinish_radius=15\n"
)
sf:close()
local cf = assert(io.open(runtime .. "cmd.txt", "w"))
cf:write("SET_RANDOM_START|1\n")
cf:close()
advance(1)
ke_onTick()
set_world({ 0, 1 })
events = {}
start_race()
local first_pick_pid = -1
for _, ev in ipairs(events) do
  if ev.event == "ke_pick_random_start" then first_pick_pid = ev.pid end
end
events = {}
run_ticks(5)
local second_pick_pid = -1
for _, ev in ipairs(events) do
  if ev.event == "ke_pick_random_start" and second_pick_pid == -1 then
    second_pick_pid = ev.pid
  end
end
if second_pick_pid ~= -1 then
  ke_onSendStart(second_pick_pid, "100.00|200.00|30.00|0|1|0|1500")
end
run_ticks(8)
report("picker_retry_uses_next_pid",
  first_pick_pid ~= second_pick_pid and second_pick_pid == 1,
  tostring(first_pick_pid) .. "|" .. tostring(second_pick_pid))
report("picker_retry_launches", state_phase() == "racing", state_phase())
ke_onChatMessage(0, "Player0", "/stoprace")

-- ---------------------------------------------------------------------------
-- 5. heat_final checkpoint flow: cpFlag=1, progress/total, duplicate and
--    mismatch diagnostics, incomplete finish rejected, completion accepted.
-- ---------------------------------------------------------------------------
do
  local sf = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  sf:write(
    "language=ru\nallow_repair=0\nrepair_mode=disq\nrace_format=heat_final\n"
    .. "random_start=0\nready_check_enabled=0\ncountdown_sec=3\nfinish_timeout=30\n"
    .. "checkpoints_enabled=1\ndnf_broken=0\npowerup_mode=off\nbalance_enabled=0\n"
    .. "finish_radius=15\ncut_mode=penalty\ncut_penalty_sec=10\ncut_limit=3\n"
  )
  sf:close()
  set_world({ 0, 1 })
  sent = {}
  events = {}
  start_race()
  run_ticks(8)
  local function split_pipe(data)
    local parts = {}
    for token in (tostring(data or "") .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = token end
    return parts
  end
  local prep = nil
  for _, ev in ipairs(events) do
    if ev.event == "ke_prepare" then prep = ev end
  end
  local cpFlag = prep and split_pipe(prep.data)[22]
  ke_onCpTotal(0, "4")
  ke_onCheckpoint(0, "1|4")
  ke_onCheckpoint(0, "1|4")
  local hist = events_text()
  local dupLogged = hist:find('"kind":"cp_ignored"', 1, true) ~= nil
    and hist:find("duplicate", 1, true) ~= nil
  ke_onCpTotal(0, "8")
  local changedLogged = events_text():find("cp_total_changed", 1, true) ~= nil
  ke_onCpTotal(0, "4")
  ke_onCheckpoint(0, "2|8")
  hist = events_text()
  local mismatchLogged = hist:find("cp_total_mismatch", 1, true) ~= nil
  local keptTotal = state_text():find('"cp_total":4', 1, true) ~= nil
  advance(6)
  sent = {}
  ke_onArrived(0, "")
  local rejected = chat_has("не пройдены чекпоинты", 0)
  ke_onCheckpoint(0, "3|4")
  ke_onCheckpoint(0, "4|4")
  advance(1)
  sent = {}
  ke_onArrived(0, "")
  local st = state_text()
  local finishedOk = st:find('"cp_progress":4', 1, true) ~= nil
    and st:find('"cp_total":4', 1, true) ~= nil
    and st:find('"pid":0,"name":"Player0","finished":true', 1, true) ~= nil
  report("heat_final_cp_flow_and_diagnostics",
    state_phase() == "racing" and cpFlag == "1" and dupLogged and changedLogged
      and mismatchLogged and keptTotal and rejected and finishedOk,
    string.format("phase=%s cpFlag=%s dup=%s changed=%s mismatch=%s kept=%s rejected=%s finished=%s",
      state_phase(), tostring(cpFlag), tostring(dupLogged), tostring(changedLogged),
      tostring(mismatchLogged), tostring(keptTotal), tostring(rejected), tostring(finishedOk)))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

-- ---------------------------------------------------------------------------
-- 6. heat_final per-pid starts (startByPid): final ke_prepare carries each
--    finalist's own captured heat start, late join during the heat countdown
--    stores its start, and a finalist without a position falls back to the
--    first available start without crashing.
-- ---------------------------------------------------------------------------
do
  local function split_pipe(data)
    local parts = {}
    for token in (tostring(data or "") .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = token end
    return parts
  end
  local function prepare_parts(pid)
    local found = nil
    for _, ev in ipairs(events) do
      if ev.event == "ke_prepare" and ev.pid == pid then
        found = split_pipe(ev.data)
      end
    end
    return found
  end
  local function starts_text(parts)
    if not parts then return "nil" end
    return table.concat({ parts[11], parts[12], parts[13], parts[14], parts[15], parts[16] }, "|")
  end

  -- (a) Each finalist gets their own captured start in ke_prepare fields 11-16.
  set_format("heat_final")
  set_world({ 0, 1, 2, 3 })
  vehicles[0] = { pos = { x = 11.5, y = -2.25, z = 3 }, vel = { x = 3, y = 4, z = 0 } }
  vehicles[1] = { pos = { x = 41.25, y = 12, z = -1.5 }, vel = { x = -3, y = 0, z = 0 } }
  vehicles[2] = { pos = { x = 61, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
  vehicles[3] = { pos = { x = 81, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
  sent = {}
  events = {}
  start_race()
  run_ticks(8)
  arrive(0, 6)
  arrive(1, 1)
  arrive(2, 1)
  arrive(3, 1)
  advance(10)
  events = {}
  ke_onTick()
  local p0 = prepare_parts(0)
  local p1 = prepare_parts(1)
  local own0 = p0 and p0[11] == "1" and p0[12] == "11.50" and p0[13] == "-2.25"
    and p0[14] == "3.00" and p0[15] == "0.600" and p0[16] == "0.800"
  local own1 = p1 and p1[11] == "1" and p1[12] == "41.25" and p1[13] == "12.00"
    and p1[14] == "-1.50" and p1[15] == "-1.000" and p1[16] == "0.000"
  report("final_prepare_uses_per_pid_starts",
    state_phase() == "countdown" and own0 and own1,
    "phase=" .. state_phase() .. " p0=" .. starts_text(p0) .. " p1=" .. starts_text(p1))
  ke_onChatMessage(0, "Player0", "/stoprace")

  -- (b) Late join during the heat countdown stores a start and receives
  --     ke_prepare; qualifying for the final uses that stored per-pid start.
  set_format("heat_final")
  set_world({ 0, 1, 2, 3 })
  sent = {}
  events = {}
  start_race()
  local late_phase = state_phase()
  players[4] = "Player4"
  vehicles[4] = { pos = { x = 77, y = 88, z = 9 }, vel = { x = 0, y = 5, z = 0 } }
  events = {}
  ke_onPlayerJoin(4)
  local late_prepare = prepare_parts(4)
  local late_count = participant_count()
  local lateJoined = late_phase == "countdown" and late_prepare ~= nil and late_count == 5
  run_ticks(8)
  arrive(0, 6)
  arrive(4, 1)
  arrive(1, 1)
  arrive(2, 1)
  arrive(3, 1)
  advance(10)
  events = {}
  ke_onTick()
  local p4 = prepare_parts(4)
  local lateFinal = p4 and p4[11] == "1" and p4[12] == "77.00" and p4[13] == "88.00"
    and p4[14] == "9.00" and p4[15] == "0.000" and p4[16] == "1.000"
  report("heat_late_join_captures_start_and_gets_prepare",
    lateJoined and lateFinal,
    "phase=" .. tostring(late_phase) .. " lateJoin=" .. tostring(late_prepare ~= nil)
      .. " count=" .. tostring(late_count) .. " p4=" .. starts_text(p4))
  ke_onChatMessage(0, "Player0", "/stoprace")

  -- (c) A finalist with no captured position (first qualifier here) falls back
  --     to the first available start from another finalist.
  set_format("heat_final")
  set_world({ 0, 1, 2, 3 })
  vehicles[1] = nil
  vehicles[0] = { pos = { x = 21.5, y = 4, z = 2 }, vel = { x = 0, y = 2, z = 0 } }
  vehicles[2] = { pos = { x = 61, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
  vehicles[3] = { pos = { x = 81, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
  sent = {}
  events = {}
  start_race()
  run_ticks(8)
  arrive(1, 6)
  arrive(0, 1)
  arrive(2, 1)
  arrive(3, 1)
  advance(10)
  events = {}
  ke_onTick()
  local f0 = prepare_parts(0)
  local f1 = prepare_parts(1)
  local fallback0 = f0 and f0[11] == "1" and f0[12] == "21.50" and f0[13] == "4.00"
    and f0[14] == "2.00" and f0[15] == "0.000" and f0[16] == "1.000"
  local fallback1 = f1 and f1[11] == "1" and f1[12] == "21.50" and f1[13] == "4.00"
    and f1[14] == "2.00" and f1[15] == "0.000" and f1[16] == "1.000"
  report("final_missing_start_falls_back_to_available",
    state_phase() == "countdown" and fallback0 and fallback1,
    "phase=" .. state_phase() .. " p0=" .. starts_text(f0) .. " p1=" .. starts_text(f1))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

-- ---------------------------------------------------------------------------
-- 7. Three-player heat_final: top two qualify, one finalist disconnects
--    mid-final, the remaining finalist finishes and the event closes.
-- ---------------------------------------------------------------------------
do
  set_format("heat_final")
  set_world({ 0, 1, 2 })
  sent = {}
  events = {}
  start_race()
  run_ticks(8)
  local heat_open = state_phase() == "racing"
  arrive(0, 6)
  arrive(1, 1)
  arrive(2, 1)
  local heat_done = state_phase() == "intermission"
  advance(10)
  events = {}
  ke_onTick()
  local final_blob = participant_blob()
  local final_two = state_phase() == "countdown" and participant_count() == 2
    and final_blob:find('"name":"Player0"', 1, true) ~= nil
    and final_blob:find('"name":"Player1"', 1, true) ~= nil
    and final_blob:find('"name":"Player2"', 1, true) == nil
  run_ticks(8)
  local final_racing = state_phase() == "racing"
  players[1] = nil
  ke_onPlayerDisconnect(1)
  local one_left = participant_count() == 1
  local winner_mark = #sent
  arrive(0, 2)
  local closed = state_phase() == "finished"
    and chat_has("Победитель: Player0", winner_mark)
  local final_end = last_event("race_end") or ""
  local final_logged = final_end:find('"reason":"all_finished"', 1, true) ~= nil
    and final_end:find('"name":"Player0","place":1', 1, true) ~= nil
    and final_end:find('"name":"Player1","place"', 1, true) == nil
  run_ticks(3)
  local stays_closed = state_phase() == "finished"
  report("three_player_final_survives_finalist_disconnect",
    heat_open and heat_done and final_two and final_racing and one_left
      and closed and final_logged and stays_closed,
    string.format("heat=%s/%s final=%s racing=%s left=%s closed=%s logged=%s stable=%s",
      tostring(heat_open), tostring(heat_done), tostring(final_two),
      tostring(final_racing), tostring(one_left), tostring(closed),
      tostring(final_logged), tostring(stays_closed)))
end

-- ---------------------------------------------------------------------------
-- 8. Three-player heat_final: the only other finalist disconnects during the
--    intermission while the non-qualifier stays online. The final must still
--    be cancelled, the heat scored, and no stage may hang.
-- ---------------------------------------------------------------------------
do
  set_format("heat_final")
  set_world({ 0, 1, 2 })
  sent = {}
  local start_mark = #events_text()
  start_race()
  run_ticks(8)
  arrive(0, 6)
  arrive(1, 1)
  arrive(2, 1)
  local in_intermission = state_phase() == "intermission"
  players[1] = nil
  ke_onPlayerDisconnect(1)
  local cancel_mark = #sent
  advance(10)
  ke_onTick()
  local log = events_text():sub(start_mark + 1)
  local amend_line = last_event("race_amend")
  local closed = state_phase() == "finished"
    and chat_has("Финал отменён", cancel_mark)
  local scored = amend_line ~= nil
    and amend_line:find('"stage":"heat"', 1, true) ~= nil
    and amend_line:find('"name":"Player0"', 1, true) ~= nil
    and amend_line:find('"score":11', 1, true) ~= nil
  local single_stage = count_sub(log, '"type":"race_start"') == 1
    and count_sub(log, '"type":"race_end"') == 1
    and count_sub(log, '"type":"race_amend"') == 1
  run_ticks(3)
  local stays_closed = state_phase() == "finished"
  report("three_player_nonqualifier_online_final_still_cancelled",
    in_intermission and closed and scored and single_stage and stays_closed,
    string.format("inter=%s closed=%s scored=%s stages=%s stable=%s amend=%s",
      tostring(in_intermission), tostring(closed), tostring(scored),
      tostring(single_stage), tostring(stays_closed), tostring(amend_line)))
end

-- ---------------------------------------------------------------------------
-- 9. Three-player heat_final: in the final one finalist finishes and the other
--    never crosses the line. The finish deadline closes the final instead of
--    hanging the event.
-- ---------------------------------------------------------------------------
do
  set_format("heat_final")
  set_world({ 0, 1, 2 })
  sent = {}
  local start_mark = #events_text()
  start_race()
  run_ticks(8)
  arrive(0, 6)
  arrive(1, 1)
  arrive(2, 1)
  advance(10)
  ke_onTick()
  run_ticks(8)
  local final_racing = state_phase() == "racing"
  local winner_mark = #sent
  arrive(0, 5)
  local still_racing = state_phase() == "racing"
  local timeout_mark = #sent
  run_ticks(31)
  local log = events_text():sub(start_mark + 1)
  local end_line = last_event("race_end") or ""
  local timed_out = state_phase() == "finished"
    and chat_has("Время финала истекло", timeout_mark)
    and end_line:find('"reason":"timeout"', 1, true) ~= nil
    and end_line:find('"name":"Player0","place":1', 1, true) ~= nil
  local winner = chat_has("Победитель: Player0", winner_mark)
  local two_stages = count_sub(log, '"type":"race_start"') == 2
    and count_sub(log, '"type":"race_end"') == 2
  run_ticks(3)
  local stays_finished = state_phase() == "finished"
  report("three_player_final_timeout_closes_without_hang",
    final_racing and still_racing and timed_out and winner and two_stages and stays_finished,
    string.format("racing=%s beforeTimeout=%s timedOut=%s winner=%s stages=%s stable=%s",
      tostring(final_racing), tostring(still_racing), tostring(timed_out),
      tostring(winner), tostring(two_stages), tostring(stays_finished)))
end

-- ---------------------------------------------------------------------------
-- 10. A finalist disconnects after qualification and a new player reuses the
--     same pid (different beamMP id/nick). The new player must not take the
--     finalist slot, and a cancelled final's race_amend must keep the original
--     heat snapshot with its durable UID.
-- ---------------------------------------------------------------------------
do
  set_format("heat_final")
  set_world({ 0, 1, 2 })
  identifierOverrides[1] = nil
  sent = {}
  events = {}
  local mark = #events_text()
  start_race()
  run_ticks(8)
  arrive(0, 6)
  arrive(1, 1)
  arrive(2, 1)
  local inter = state_phase() == "intermission"
  local heat_log = events_text():sub(mark + 1)
  local uid0 = heat_log:match('"pid":0,"name":"Player0","car":"[^"]*","uid":"([bn]:[0-9a-f]+)"')
  local uid1 = heat_log:match('"pid":1,"name":"Player1","car":"[^"]*","uid":"([bn]:[0-9a-f]+)"')
  -- BeamMP still lists the leaving player during onPlayerDisconnect.
  ke_onPlayerDisconnect(1)
  identifierOverrides[1] = { beammp = "999999", ip = "10.0.0.99" }
  players[1] = "NewPlayer1"
  ke_onPlayerJoin(1)
  local amend_mark = #events_text()
  advance(10)
  ke_onTick()
  local amend_line = last_event("race_amend") or ""
  local after = events_text():sub(amend_mark + 1)
  local no_final = state_phase() == "finished"
    and count_sub(after, '"type":"race_start"') == 0
  local amend_ok = amend_line:find('"stage":"heat"', 1, true) ~= nil
    and amend_line:find('"name":"Player1"', 1, true) ~= nil
    and amend_line:find('"uid":"' .. tostring(uid1) .. '"', 1, true) ~= nil
    and amend_line:find('"uid":"' .. tostring(uid0) .. '"', 1, true) ~= nil
    and amend_line:find("NewPlayer1", 1, true) == nil
  report("final_pid_reuse_amend_uses_heat_snapshot",
    inter and uid0 ~= nil and uid1 ~= nil and uid0 ~= uid1 and no_final and amend_ok,
    "inter=" .. tostring(inter) .. " uid0=" .. tostring(uid0) .. " uid1=" .. tostring(uid1)
      .. " noFinal=" .. tostring(no_final) .. " amend=" .. tostring(amend_line))
  identifierOverrides[1] = nil
end

do
  -- Reset the previous section's simulated identity cache before this world.
  players[1] = nil
  ke_onPlayerDisconnect(1)
  set_format("heat_final")
  set_world({ 0, 1, 2, 3, 4 })
  identifierOverrides[1] = nil
  sent = {}
  events = {}
  start_race()
  run_ticks(8)
  arrive(0, 6)
  arrive(1, 1)
  arrive(2, 1)
  arrive(3, 1)
  arrive(4, 1)
  local inter = state_phase() == "intermission"
  ke_onPlayerDisconnect(1)
  identifierOverrides[1] = { beammp = "999999", ip = "10.0.0.99" }
  players[1] = "NewPlayer1"
  ke_onPlayerJoin(1)
  advance(10)
  events = {}
  ke_onTick()
  local final_blob = participant_blob()
  local final_started = state_phase() == "countdown" and participant_count() == 2
  local new_excluded = final_blob:find('"name":"NewPlayer1"', 1, true) == nil
    and final_blob:find('"name":"Player1"', 1, true) == nil
    and final_blob:find('"name":"Player0"', 1, true) ~= nil
    and final_blob:find('"name":"Player2"', 1, true) ~= nil
  report("final_pid_reuse_new_player_not_in_final",
    inter and final_started and new_excluded,
    "inter=" .. tostring(inter) .. " phase=" .. state_phase()
      .. " count=" .. tostring(participant_count()) .. " blob=" .. tostring(final_blob))
  identifierOverrides[1] = nil
  ke_onChatMessage(0, "Player0", "/stoprace")
end

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
