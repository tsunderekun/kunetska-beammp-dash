-- Automatic finish/start and derby-as-format checks without a saved
-- finish_point.txt. Run from a temporary directory with
-- Resources/Server/KunetskaEvents/{main.lua,admins.txt,active_pool.txt,
-- settings.txt} and a writable runtime/ directory.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local players = {}
local vehicles = {}
local events = {}
local sent = {}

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
    return { beammp = "111111", ip = "10.0.0." .. tostring(pid) }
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
local real_open, real_rename = io.open, os.rename
io.open = function(path, ...)
  if path:match("^/tmp/kunetska_") then return nil end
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
local plugin = "Resources/Server/KunetskaEvents/"
local finish_file = plugin .. "finish_point.txt"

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

local function file_exists(path)
  local f = io.open(path, "r")
  if f then f:close() return true end
  return false
end

local function state_text() return read_file(runtime .. "state.json") end
local function state_phase() return state_text():match('"phase":"([^"]+)"') or "" end

local function reset_logs()
  events = {}
  sent = {}
end

local function event_count(name)
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == name then n = n + 1 end
  end
  return n
end

local function last_event(name)
  local found = nil
  for _, ev in ipairs(events) do
    if ev.event == name then found = ev end
  end
  return found
end

local function prepare_field(pid, index)
  local data = nil
  for _, ev in ipairs(events) do
    if ev.event == "ke_prepare" and ev.pid == pid then data = tostring(ev.data or "") end
  end
  if not data then return "" end
  local parts = {}
  for token in (data .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = token end
  return parts[index] or ""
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

local function write_settings(format, random_start)
  local f = assert(io.open(plugin .. "settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. format .. "\n"
    .. "ring_laps=3\n"
    .. "random_start=" .. (random_start or "1") .. "\n"
    .. "bomzh_filter=0\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=30\n"
    .. "checkpoints_enabled=0\n"
    .. "cut_mode=off\n"
    .. "drag_mode=off\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=off\n"
    .. "balance_enabled=0\n"
    .. "finish_radius=15\n"
  )
  f:close()
end

local function advance_ticks(count)
  for _ = 1, count do
    advance(1)
    ke_onTick()
  end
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
    send_cmd("STOP_RACE")
  end
end

local function clear_finish()
  send_cmd("CLEAR_FINISH")
end

local function setup(format, random_start)
  stop_race()
  set_world({ 0, 1 })
  write_settings(format, random_start)
  send_cmd("SET_RACE_FORMAT|" .. format)
  send_cmd("SET_RANDOM_START|" .. (random_start or "1"))
  clear_finish()
  reset_logs()
end

local function pick_finish_flow(label, x, y, z, surface, expectStart)
  local pick = last_event("ke_pick_random_finish")
  if not pick then return nil, nil end
  local payload = string.format("%.2f|%.2f|%.2f|%s", x, y, z, label)
  if surface then payload = payload .. "|" .. surface end
  ke_onSendPos(pick.pid, payload)
  local startPick = last_event("ke_pick_random_start")
  if expectStart then
    if not startPick then return pick, nil end
    ke_onSendStart(startPick.pid, "100.00|200.00|5.00|1.000|0.000|1000")
  end
  advance_ticks(3)
  return pick, startPick
end

-- 1. /race without a saved finish requests a random finish, then a random
-- start, even when legacy random_start=0 was configured.
setup("sprint", "0")
local noFinishFile = not file_exists(finish_file)
ke_onChatMessage(0, "Player0", "/race")
local racePick = last_event("ke_pick_random_finish")
local raceStartPick = nil
if racePick then
  raceStartPick = nil
  pick_finish_flow("Auto Race Road", 120, 240, 1, nil, false)
  raceStartPick = last_event("ke_pick_random_start")
  if raceStartPick then
    ke_onSendStart(raceStartPick.pid, "100.00|200.00|5.00|1.000|0.000|1000")
    advance_ticks(3)
  end
end
local raceState = state_text()
report("no_finish_race_picks_finish_and_start",
  noFinishFile and racePick ~= nil and raceStartPick ~= nil
    and prepare_field(0, 11) == "1"
    and raceState:find('"label":"Auto Race Road"', 1, true) ~= nil
    and raceState:find('"race_format":"sprint"', 1, true) ~= nil,
  string.format("file=%s pick=%s start=%s has=%s state=%s",
    tostring(noFinishFile), tostring(racePick ~= nil), tostring(raceStartPick ~= nil),
    prepare_field(0, 11), raceState:sub(1, 200)))

-- 2. Derby is chosen as a race format: no separate start_derby command, no
-- saved finish needed.
setup("derby", "1")
local derbyFinish = not file_exists(finish_file)
send_cmd("START_RACE|0|15|1")
local derbyPick = last_event("ke_pick_random_finish")
local derbyStart = nil
if derbyPick then
  pick_finish_flow("Derby Road", 130, 250, 1, nil, false)
  derbyStart = last_event("ke_pick_random_start")
  if derbyStart then
    ke_onSendStart(derbyStart.pid, "100.00|200.00|5.00|1.000|0.000|1000")
    advance_ticks(3)
  end
end
local derbyState = state_text()
report("derby_format_without_finish_starts_derby",
  derbyFinish and derbyPick ~= nil and derbyStart ~= nil
    and derbyState:find('"mode":"derby"', 1, true) ~= nil
    and derbyState:find('"race_format":"derby"', 1, true) ~= nil
    and derbyState:find('"label":"Derby Road"', 1, true) ~= nil
    and prepare_field(0, 11) == "1",
  string.format("file=%s pick=%s start=%s state=%s",
    tostring(derbyFinish), tostring(derbyPick ~= nil), tostring(derbyStart ~= nil),
    derbyState:sub(1, 260)))

-- 3. RING starts from the automatically picked finish (no random start).
setup("ring", "1")
local ringPick = nil
send_cmd("START_RACE|0|15|1")
ringPick = last_event("ke_pick_random_finish")
local ringStartCount = -1
if ringPick then
  pick_finish_flow("Ring Road", 140, 260, 2, nil, false)
  ringStartCount = event_count("ke_pick_random_start")
end
local ringState = state_text()
report("ring_without_finish_starts_from_finish",
  ringPick ~= nil and ringStartCount == 0
    and prepare_field(0, 11) == "1"
    and prepare_field(0, 12) == "140.00"
    and prepare_field(0, 13) == "260.00"
    and prepare_field(0, 14) == "2.00"
    and ringState:find('"race_format":"ring"', 1, true) ~= nil,
  string.format("pick=%s starts=%d x=%s y=%s z=%s state=%s",
    tostring(ringPick ~= nil), ringStartCount, prepare_field(0, 12),
    prepare_field(0, 13), prepare_field(0, 14), ringState:sub(1, 220)))

-- 4. DRAG keeps its own straight-road picker and never asks for a finish.
setup("drag", "1")
send_cmd("START_RACE|0|15|1")
local dragPick = last_event("ke_pick_drag")
local dragFinishPicks = event_count("ke_pick_random_finish")
if dragPick then
  ke_onSendDrag(dragPick.pid, "0.00|0.00|0.00|400.00|0.00|0.00|1.000|0.000|402.3|A")
  advance_ticks(3)
end
local dragState = state_text()
report("drag_without_finish_uses_straight_picker",
  dragPick ~= nil and dragFinishPicks == 0 and event_count("ke_pick_random_start") == 0
    and dragState:find('"race_format":"drag"', 1, true) ~= nil
    and dragState:find('"label":"драг', 1, true) ~= nil,
  string.format("drag=%s finishPicks=%d state=%s",
    tostring(dragPick ~= nil), dragFinishPicks, dragState:sub(1, 220)))

-- 4b. The drag label must not leak into the next non-drag race or the saved
-- finish point: derby after drag clears the label, and finish_point.txt is
-- written without it so a restart cannot restore a stale drag label either.
local dragSavedFinish = read_file(finish_file)
report("drag_finish_saved_without_drag_label",
  dragSavedFinish:find("драг", 1, true) == nil,
  (dragSavedFinish:gsub("[|\r\n]", " ")):sub(1, 120))
stop_race()
write_settings("derby", "1")
send_cmd("SET_RACE_FORMAT|derby")
reset_logs()
send_cmd("START_RACE|0|15|1")
local afterDragStart = last_event("ke_pick_random_start")
report("drag_to_derby_start_pick_sent",
  afterDragStart ~= nil,
  "phase=" .. state_phase())
if afterDragStart then
  ke_onSendStart(afterDragStart.pid, "100.00|200.00|5.00|1.000|0.000|1000")
  advance_ticks(3)
end
local derbyAfterDrag = state_text()
report("drag_label_cleared_for_derby",
  derbyAfterDrag:find('"mode":"derby"', 1, true) ~= nil
    and derbyAfterDrag:find('"label":"драг', 1, true) == nil,
  (derbyAfterDrag:match('"label":"([^"]*)"') or "<none>"))
stop_race()

-- 5. RALLY picks the surface, asks for a rally finish and a random start.
setup("rally", "1")
send_cmd("START_RACE|0|15|1")
local rallyPick = last_event("ke_pick_random_finish")
local rallyMode = rallyPick and tostring(rallyPick.data):match("^(rally_[a-z]+)|") or ""
local rallySurface = (rallyMode == "rally_asphalt") and "asphalt" or "gravel"
local rallyStart = nil
if rallyPick then
  pick_finish_flow("Rally Road", 120, 240, 1, rallySurface, false)
  rallyStart = last_event("ke_pick_random_start")
  if rallyStart then
    ke_onSendStart(rallyStart.pid, "100.00|200.00|5.00|1.000|0.000|1000")
    advance_ticks(3)
  end
end
local rallyState = state_text()
report("rally_without_finish_picks_finish_and_start",
  rallyPick ~= nil and rallyStart ~= nil
    and (rallyMode == "rally_asphalt" or rallyMode == "rally_gravel")
    and rallyState:find('"race_format":"rally"', 1, true) ~= nil
    and rallyState:find('"rally_surface":"' .. rallySurface .. '"', 1, true) ~= nil,
  string.format("pick=%s mode=%s start=%s state=%s",
    tostring(rallyPick ~= nil), rallyMode, tostring(rallyStart ~= nil),
    rallyState:sub(1, 240)))

-- 6. START_RANDOM_RACE carries the format (derby) across the random finish
-- and start even when the configured format is sprint.
setup("sprint", "0")
send_cmd("START_RANDOM_RACE|0|15|auto|700|3200|derby|1")
local fmtPick = last_event("ke_pick_random_finish")
local fmtStart = nil
if fmtPick then
  pick_finish_flow("Format Derby Road", 150, 270, 1, nil, false)
  fmtStart = last_event("ke_pick_random_start")
  if fmtStart then
    ke_onSendStart(fmtStart.pid, "100.00|200.00|5.00|1.000|0.000|1000")
    advance_ticks(3)
  end
end
local fmtState = state_text()
report("random_race_command_carries_derby_format",
  fmtPick ~= nil and fmtStart ~= nil
    and fmtState:find('"mode":"derby"', 1, true) ~= nil
    and fmtState:find('"race_format":"derby"', 1, true) ~= nil,
  string.format("pick=%s start=%s state=%s",
    tostring(fmtPick ~= nil), tostring(fmtStart ~= nil), fmtState:sub(1, 240)))

stop_race()

-- 7. Picker seq round trip: requests carry seq, stale replies are ignored
-- without clearing the pending picker, matching replies launch the race.
SEQ_AUTO = {}
function SEQ_AUTO.run()
  setup("sprint", "0")
  send_cmd("START_RACE|0|15|1")
  local finishPick = last_event("ke_pick_random_finish")
  local finishData = finishPick and tostring(finishPick.data or "") or ""
  local finishSeq = tonumber(finishData:match("|seq=(%d+)$"))
  reset_logs()
  if finishPick then
    ke_onSendPos(finishPick.pid,
      "120.00|240.00|1.00|Stale|seq=" .. tostring((finishSeq or 10) - 1))
  end
  local finishStale = finishSeq ~= nil and state_phase() == "idle"
    and state_text():find('"label":"Stale"', 1, true) == nil
    and event_count("ke_pick_random_finish") == 0 and #sent == 0
  if finishPick then
    ke_onSendPos(finishPick.pid, "130.00|250.00|1.00|Seq Road|seq=" .. tostring(finishSeq))
  end
  local startPick = last_event("ke_pick_random_start")
  local startData = startPick and tostring(startPick.data or "") or ""
  local startSeq = tonumber(startData:match("|seq=(%d+)$"))
  reset_logs()
  if startPick then
    ke_onSendStart(startPick.pid, "NONE|seq=" .. tostring((startSeq or 10) - 1))
  end
  local startStale = startSeq ~= nil and state_phase() == "idle"
    and event_count("ke_pick_random_start") == 0 and #sent == 0
  if startPick then
    ke_onSendStart(startPick.pid,
      "100.00|200.00|5.00|1.000|0.000|1000|seq=" .. tostring(startSeq))
  end
  report("picker_seq_roundtrip_and_stale_ignored",
    finishStale and startStale and startPick ~= nil
      and state_phase() == "countdown"
      and state_text():find('"label":"Seq Road"', 1, true) ~= nil,
    "finish=" .. finishData .. " start=" .. startData
      .. " staleFinish=" .. tostring(finishStale) .. " staleStart=" .. tostring(startStale)
      .. " phase=" .. state_phase())
  stop_race()
end
SEQ_AUTO.run()
SEQ_AUTO = nil

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
