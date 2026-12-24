-- Server route guards without a game client: ring/sprint/rally unavailable
-- events cancel the countdown with a chat message, drag NONE and timeout
-- cancel the drag instead of launching a sprint, and a 1/8 mile drag payload
-- is accepted with the extended distance field.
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
local function chat_has(needle, from)
  for i = (from or 0) + 1, #sent do
    if sent[i]:find(needle, 1, true) then return true end
  end
  return false
end
local function count_events(name, from)
  local n = 0
  for i = (from or 0) + 1, #events do
    if events[i].event == name then n = n + 1 end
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
  ke_onChatMessage(0, players[0] or "Player0", "/race")
end

local function run_ticks(count)
  for _ = 1, count do
    advance(1)
    ke_onTick()
  end
end

local function write_settings(format, randomStart)
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. format .. "\n"
    .. "ring_laps=3\n"
    .. "random_start=" .. (randomStart and "1" or "0") .. "\n"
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

local function set_format(format, randomStart)
  write_settings(format, randomStart)
  local f = assert(io.open(runtime .. "cmd.txt", "w"))
  f:write("SET_RACE_FORMAT|" .. format .. "\n")
  f:close()
  advance(1)
  ke_onTick()
end

-- ---------------------------------------------------------------------------
-- 1. Ring unavailable during countdown cancels the start cleanly.
-- ---------------------------------------------------------------------------
set_world({ 0, 1 })
set_format("ring")
events = {}
sent = {}
start_race()
local ringPick = last_event("ke_pick_random_finish")
if ringPick then
  ke_onSendPos(ringPick.pid, "0.00|0.00|0.00|test ring")
end
run_ticks(2)
local ringPrepare = count_events("ke_prepare")
local chatBefore = #sent
events = {}
ke_onRingUnavailable(0, "")
report("ring_unavailable_cancels_countdown",
  ringPrepare >= 1 and state_phase() == "idle"
    and chat_has("Кольцо недоступно") and count_events("ke_stop") >= 1
    and count_events("ke_prepare") == 0,
  "prep=" .. tostring(ringPrepare) .. " phase=" .. state_phase()
    .. " msg=" .. tostring(chat_has("Кольцо недоступно")) .. " stop=" .. tostring(count_events("ke_stop")))
-- A stale event after idle is ignored.
events = {}
local chatCount = #sent
ke_onRingUnavailable(0, "")
report("ring_unavailable_ignored_when_idle",
  state_phase() == "idle" and #sent == chatCount and #events == 0,
  "phase=" .. state_phase() .. " sent=" .. (#sent - chatCount))

-- ---------------------------------------------------------------------------
-- 1b. Late join route failures remove only the late participant and do not
--     start the shared retry/fallback.
-- ---------------------------------------------------------------------------
do
  set_world({ 0, 1 })
  set_format("ring")
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_random_finish")
  if pick then
    ke_onSendPos(pick.pid, "0.00|0.00|0.00|Late ring|asphalt")
  end
  players[2] = "Player2"
  vehicles[2] = { pos = { x = 40, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
  ke_onPlayerJoin(2)
  local joined = state_phase() == "countdown"
  local latePrepared = false
  for _, ev in ipairs(events) do
    if ev.event == "ke_prepare" and ev.pid == 2 then latePrepared = true end
  end
  events = {}
  sent = {}
  ke_onRingUnavailable(2, "no_loop")
  local lateStop, globalStop = false, false
  for _, ev in ipairs(events) do
    if ev.event == "ke_stop" and ev.pid == 2 then lateStop = true end
    if ev.event == "ke_stop" and ev.pid == -1 then globalStop = true end
  end
  report("ring_late_join_unavailable_removes_only_late",
    joined and latePrepared and state_phase() == "countdown" and lateStop and not globalStop
      and count_events("ke_pick_random_finish") == 0
      and state_text():find('"pid":2,', 1, true) == nil,
    "joined=" .. tostring(joined) .. " prep=" .. tostring(latePrepared) .. " phase=" .. state_phase()
      .. " lateStop=" .. tostring(lateStop) .. " globalStop=" .. tostring(globalStop)
      .. " retry=" .. tostring(count_events("ke_pick_random_finish")))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

do
  set_world({ 0, 1 })
  set_format("rally")
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_random_finish")
  local mode = pick and tostring(pick.data or ""):match("^([^|]+)") or "rally_gravel"
  local surface = (mode == "rally_asphalt") and "asphalt" or "gravel"
  if pick then
    ke_onSendPos(pick.pid, "0.00|1600.00|0.00|Late rally|" .. surface)
  end
  players[2] = "Player2"
  vehicles[2] = { pos = { x = 40, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
  ke_onPlayerJoin(2)
  local joined = state_phase() == "countdown"
  local latePrepared = false
  for _, ev in ipairs(events) do
    if ev.event == "ke_prepare" and ev.pid == 2 then latePrepared = true end
  end
  events = {}
  sent = {}
  ke_onRallyUnavailable(2, "length 800")
  local lateStop, globalStop = false, false
  for _, ev in ipairs(events) do
    if ev.event == "ke_stop" and ev.pid == 2 then lateStop = true end
    if ev.event == "ke_stop" and ev.pid == -1 then globalStop = true end
  end
  report("rally_late_join_unavailable_removes_only_late",
    joined and latePrepared and state_phase() == "countdown" and lateStop and not globalStop
      and count_events("ke_pick_random_finish") == 0
      and state_text():find('"pid":2,', 1, true) == nil,
    "joined=" .. tostring(joined) .. " prep=" .. tostring(latePrepared) .. " phase=" .. state_phase()
      .. " lateStop=" .. tostring(lateStop) .. " globalStop=" .. tostring(globalStop)
      .. " retry=" .. tostring(count_events("ke_pick_random_finish")))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

-- ---------------------------------------------------------------------------
-- 2. Sprint too-short event cancels countdown with length in the message.
-- ---------------------------------------------------------------------------
set_world({ 0, 1 })
set_format("sprint")
events = {}
sent = {}
start_race()
run_ticks(2)
ke_onSprintUnavailable(0, "350|400")
report("sprint_unavailable_cancels_countdown",
  state_phase() == "idle" and chat_has("Спринт отменён")
    and chat_has("350") and count_events("ke_stop") >= 1,
  "phase=" .. state_phase() .. " msg=" .. tostring(chat_has("Спринт отменён")))

-- ---------------------------------------------------------------------------
-- 3. Rally unavailable retries a new finish, keeps the bad finish in avoid,
--    ignores duplicate reports and cancels only after attempts are exhausted,
--    without writing race_start/race_end for aborted countdowns.
-- ---------------------------------------------------------------------------
do
  set_world({ 0, 1 })
  set_format("rally")
  local histPath = runtime .. "events.ndjson"
  local histBefore = read_file(histPath)
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_random_finish")
  local mode = pick and tostring(pick.data or ""):match("^([^|]+)") or "rally_gravel"
  local surface = (mode == "rally_asphalt") and "asphalt" or "gravel"
  if pick then
    ke_onSendPos(pick.pid, "0.00|1600.00|0.00|test finish|" .. surface)
  end
  run_ticks(2)
  local prepared = count_events("ke_prepare")
  events = {}
  sent = {}
  if pick then ke_onRallyUnavailable(pick.pid, "length 800") end
  local retryPick = last_event("ke_pick_random_finish")
  local retryData = retryPick and tostring(retryPick.data or "") or ""
  report("rally_unavailable_retries_new_finish",
    pick ~= nil and prepared >= 1 and state_phase() == "idle"
      and retryPick ~= nil and retryData:find(mode, 1, true) ~= nil
      and retryData:find("avoid=", 1, true) ~= nil
      and retryData:find("0.0:1600.0", 1, true) ~= nil
      and count_events("ke_stop") >= 1,
    "pick=" .. tostring(pick ~= nil) .. " prep=" .. tostring(prepared)
      .. " phase=" .. state_phase() .. " data=" .. retryData)
  events = {}
  sent = {}
  if retryPick then
    ke_onSendPos(retryPick.pid, "0.00|1800.00|0.00|test finish 2|" .. surface)
  end
  run_ticks(2)
  local prepared2 = count_events("ke_prepare")
  events = {}
  sent = {}
  ke_onRallyUnavailable(0, "runoff 40")
  ke_onRallyUnavailable(1, "runoff 40")
  local dupPicks = count_events("ke_pick_random_finish")
  local pick2 = last_event("ke_pick_random_finish")
  local data2 = pick2 and tostring(pick2.data or "") or ""
  report("rally_unavailable_duplicate_ignored",
    retryPick ~= nil and prepared2 >= 1 and state_phase() == "idle"
      and dupPicks == 1
      and data2:find("0.0:1800.0", 1, true) ~= nil
      and data2:find("0.0:1600.0", 1, true) ~= nil,
    "prep2=" .. tostring(prepared2) .. " phase=" .. state_phase()
      .. " picks=" .. tostring(dupPicks) .. " data=" .. data2)
  events = {}
  sent = {}
  if pick2 then
    ke_onSendPos(pick2.pid, "0.00|1900.00|0.00|test finish 3|" .. surface)
  end
  run_ticks(2)
  events = {}
  sent = {}
  ke_onRallyUnavailable(0, "crest")
  local cancelPick = last_event("ke_pick_random_finish")
  local msgOk = false
  for _, msg in ipairs(sent) do
    if tostring(msg):find("Ралли отменено", 1, true)
      and tostring(msg):find("crest", 1, true) then
      msgOk = true
    end
  end
  advance(10)
  ke_onTick()
  local histNew = read_file(histPath):sub(#histBefore + 1)
  report("rally_unavailable_exhausted_cancels_without_history",
    state_phase() == "idle" and cancelPick == nil and msgOk
      and histNew:find('"type":"race_start"', 1, true) == nil
      and histNew:find('"type":"race_end"', 1, true) == nil,
    "phase=" .. state_phase() .. " pick=" .. tostring(cancelPick ~= nil)
      .. " msg=" .. tostring(msgOk) .. " hist=" .. histNew:sub(1, 120))
end

-- ---------------------------------------------------------------------------
-- 4. Drag NONE cancels the drag; no sprint starts, finish is unchanged.
-- ---------------------------------------------------------------------------
set_world({ 0, 1 })
set_format("drag")
events = {}
sent = {}
start_race()
local dragPick = last_event("ke_pick_drag")
local finishBefore = state_text():match('"finish":(%b{})') or ""
local eventsBefore = #events
sent = {}
if dragPick then ke_onSendDrag(dragPick.pid, "NONE") end
report("drag_none_cancels_without_race",
  dragPick ~= nil and state_phase() == "idle"
    and chat_has("Драг отменён")
    and count_events("ke_prepare", eventsBefore) == 0
    and (state_text():match('"finish":(%b{})') or "") == finishBefore,
  "pick=" .. tostring(dragPick ~= nil) .. " phase=" .. state_phase()
    .. " msg=" .. tostring(chat_has("Драг отменён"))
    .. " prep=" .. tostring(count_events("ke_prepare", eventsBefore)))

-- Short/invalid drag string also cancels instead of launching.
events = {}
sent = {}
start_race()
dragPick = last_event("ke_pick_drag")
local eventsBefore2 = #events
sent = {}
if dragPick then ke_onSendDrag(dragPick.pid, "not-a-coordinate") end
report("drag_invalid_cancels_without_race",
  dragPick ~= nil and state_phase() == "idle"
    and chat_has("Драг отменён") and count_events("ke_prepare", eventsBefore2) == 0,
  "phase=" .. state_phase() .. " msg=" .. tostring(chat_has("Драг отменён")))

-- Drag picker timeout cancels the drag instead of launching a sprint.
set_world({ 0 })
events = {}
sent = {}
start_race()
local timeoutPick = last_event("ke_pick_drag")
events = {}
sent = {}
advance(10)
ke_onTick()
report("drag_timeout_cancels_without_race",
  timeoutPick ~= nil and state_phase() == "idle" and chat_has("Драг отменён")
    and count_events("ke_prepare") == 0,
  "phase=" .. state_phase() .. " msg=" .. tostring(chat_has("Драг отменён")))

-- ---------------------------------------------------------------------------
-- 5. Extended drag payload (1/8 mile) is accepted and updates the finish.
-- ---------------------------------------------------------------------------
set_world({ 0, 1 })
set_format("drag")
events = {}
sent = {}
start_race()
dragPick = last_event("ke_pick_drag")
events = {}
if dragPick then
  ke_onSendDrag(dragPick.pid, "10.00|20.00|5.00|10.00|221.17|5.00|0.000|1.000|201.2|A")
end
local prep = last_event("ke_prepare")
local pp = split(prep and prep.data)
report("drag_eighth_payload_accepted",
  dragPick ~= nil and prep ~= nil and state_phase() ~= "idle"
    and chat_has("1/8 мили")
    and tonumber(pp[12]) == 10 and tonumber(pp[13]) == 20
    and state_text():find('"label":"драг: прямая 1/8 мили"', 1, true) ~= nil,
  "phase=" .. state_phase() .. " prep=" .. tostring(prep ~= nil)
    .. " p12=" .. tostring(pp[12]) .. " label=" .. tostring(state_text():find("1/8 мили", 1, true) ~= nil))
-- Short 8-field payload is rejected and cancels the drag.
ke_onChatMessage(0, "Player0", "/stoprace")
set_format("drag")
events = {}
sent = {}
start_race()
dragPick = last_event("ke_pick_drag")
events = {}
if dragPick then
  ke_onSendDrag(dragPick.pid, "0.00|0.00|0.00|0.00|402.34|0.00|0.00|1.00")
end
report("drag_short_payload_rejected",
  dragPick ~= nil and last_event("ke_prepare") == nil and state_phase() == "idle"
    and chat_has("неполный ответ"),
  "prep=" .. tostring(last_event("ke_prepare") ~= nil)
    .. " phase=" .. state_phase() .. " msg=" .. tostring(chat_has("неполный ответ")))
ke_onChatMessage(0, "Player0", "/stoprace")

-- ---------------------------------------------------------------------------
-- 6. Ring picker NONE must not launch with the old finish; live settings are
--    frozen during a ring race; drag reversed direction is rejected.
-- ---------------------------------------------------------------------------
do
  set_world({ 0 })
  set_format("ring")
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_random_finish")
  if pick then ke_onSendPos(pick.pid, "NONE") end
  local cancelled = pick ~= nil and state_phase() == "idle"
    and count_events("ke_prepare") == 0 and chat_has("Кольцо недоступно")
  report("ring_picker_none_cancels_without_old_finish", cancelled,
    "pick=" .. tostring(pick ~= nil) .. " phase=" .. state_phase()
      .. " prep=" .. count_events("ke_prepare")
      .. " msg=" .. tostring(chat_has("Кольцо недоступно")))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

do
  set_world({ 0, 1 })
  set_format("ring")
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_random_finish")
  if pick then ke_onSendPos(pick.pid, "0.00|0.00|0.00|Ring finish|asphalt") end
  local f = assert(io.open(runtime .. "cmd.txt", "w"))
  f:write("SET_RING_LAPS|5\nSET_RACE_FORMAT|sprint\n")
  f:close()
  advance(1)
  ke_onTick()
  local st = state_text()
  report("ring_live_settings_frozen",
    state_phase() == "countdown" and st:find('"race_format":"ring"', 1, true) ~= nil
      and st:find('"ring_laps":3', 1, true) ~= nil,
    "phase=" .. state_phase() .. " state=" .. st:sub(1, 200))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

do
  set_world({ 0 })
  set_format("drag")
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_drag")
  if pick then
    ke_onSendDrag(pick.pid, "0.00|0.00|0.00|0.00|402.34|0.00|0.000|-1.000|402.3|A")
  end
  report("drag_reversed_direction_rejected",
    pick ~= nil and state_phase() == "idle" and count_events("ke_prepare") == 0
      and chat_has("Драг отменён"),
    "phase=" .. state_phase() .. " prep=" .. count_events("ke_prepare"))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

-- ---------------------------------------------------------------------------
-- 7. Derby: checkpoints are forced off even with repair_mode=checkpoint; an
--    instant finish is rejected; one collision pair cannot score twice.
-- ---------------------------------------------------------------------------
do
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "language=ru\nallow_repair=0\nrepair_mode=checkpoint\nrace_format=derby\n"
    .. "ring_laps=3\nrandom_start=0\nready_check_enabled=0\ncountdown_sec=3\n"
    .. "finish_timeout=30\ncheckpoints_enabled=1\ndnf_broken=0\npowerup_mode=off\n"
    .. "balance_enabled=0\nfinish_radius=15\n")
  f:close()
  set_world({ 0, 1 })
  events = {}
  sent = {}
  start_race()
  run_ticks(8)
  local prep = last_event("ke_prepare")
  local pp = split(prep and prep.data or "")
  local racing = state_phase() == "racing"
  advance(1)
  ke_onArrived(0, "")
  local earlyChat = chat_has("слишком близко") or chat_has("too close")
  local earlyFinished = state_text():find('"finished":true', 1, true) ~= nil
  local earlyRejected = earlyChat and not earlyFinished
  local earlySent = table.concat(sent or {}, " | ") .. " mode=" .. tostring(state_text():match('"mode":"([^"]*)"'))
  vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 15, y = 0, z = 0 } }
  vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
  advance(6)
  sent = {}
  ke_onPlayerHit(0, "54|1")
  ke_onPlayerHit(1, "54|0")
  sent = {}
  ke_onPlayerHit(1, "54|0")
  local hits = 0
  for _, msg in ipairs(sent or {}) do
    if tostring(msg):find("таранит", 1, true) then hits = hits + 1 end
  end
  -- The first two calls accepted only one report; a later pair-window call
  -- stays rejected too.
  report("derby_no_checkpoints_and_guards",
    racing and pp[22] == "0" and pp[23] == "checkpoint" and earlyRejected and hits == 0,
    "racing=" .. tostring(racing) .. " cp=" .. tostring(pp[22])
      .. " mode=" .. tostring(pp[23]) .. " earlyChat=" .. tostring(earlyChat)
      .. " earlyFin=" .. tostring(earlyFinished) .. " lateHits=" .. tostring(hits)
      .. " earlySent=" .. earlySent)
  ke_onChatMessage(0, "Player0", "/stoprace")
end

-- ---------------------------------------------------------------------------
-- 8. Shared start-picker fallback: NONE / invalid / disconnect / timeout
--    advance to the next candidate, then start from positions with a message.
-- ---------------------------------------------------------------------------
do
  set_world({ 0, 1 })
  set_format("sprint", true)
  events = {}
  sent = {}
  start_race()
  local firstPick = last_event("ke_pick_random_start")
  local firstPid = firstPick and firstPick.pid
  events = {}
  sent = {}
  ke_onSendStart(firstPid, "NONE")
  local nextPick = last_event("ke_pick_random_start")
  local nextPid = nextPick and nextPick.pid
  local retried = state_phase() == "idle" and nextPick ~= nil
    and nextPid ~= firstPid and count_events("ke_prepare") == 0
  events = {}
  sent = {}
  ke_onSendStart(nextPid, "NONE")
  report("sprint_start_none_retries_then_positions",
    firstPick ~= nil and retried and state_phase() == "countdown"
      and count_events("ke_prepare") >= 1 and chat_has("Общий старт не выбран"),
    "retried=" .. tostring(retried) .. " phase=" .. state_phase()
      .. " prep=" .. count_events("ke_prepare")
      .. " msg=" .. tostring(chat_has("Общий старт не выбран")))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

do
  set_world({ 0, 1 })
  set_format("sprint", true)
  events = {}
  sent = {}
  start_race()
  local firstPick = last_event("ke_pick_random_start")
  local firstPid = firstPick and firstPick.pid
  events = {}
  sent = {}
  ke_onSendStart(firstPid, "nan|0|0|0|1|0|1000")
  local nextPick = last_event("ke_pick_random_start")
  local nextPid = nextPick and nextPick.pid
  local retried = state_phase() == "idle" and nextPick ~= nil
    and nextPid ~= firstPid and count_events("ke_prepare") == 0
  events = {}
  sent = {}
  ke_onSendStart(nextPid, "nan|0|0|0|1|0|1000")
  report("sprint_start_invalid_retries_then_positions",
    firstPick ~= nil and retried and state_phase() == "countdown"
      and count_events("ke_prepare") >= 1 and chat_has("неверный выбор старта"),
    "retried=" .. tostring(retried) .. " phase=" .. state_phase()
      .. " prep=" .. count_events("ke_prepare")
      .. " msg=" .. tostring(chat_has("неверный выбор старта")))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

do
  set_world({ 0, 1 })
  set_format("sprint", true)
  events = {}
  sent = {}
  start_race()
  local firstPick = last_event("ke_pick_random_start")
  local firstPid = firstPick and firstPick.pid
  events = {}
  sent = {}
  ke_onPlayerDisconnect(firstPid)
  local nextPick = last_event("ke_pick_random_start")
  local nextPid = nextPick and nextPick.pid
  local retried = state_phase() == "idle" and nextPick ~= nil
    and nextPid ~= firstPid and count_events("ke_prepare") == 0
  events = {}
  sent = {}
  ke_onPlayerDisconnect(nextPid)
  report("sprint_start_disconnect_retries_then_positions",
    firstPick ~= nil and retried and state_phase() == "countdown"
      and count_events("ke_prepare") >= 1 and chat_has("вышел"),
    "retried=" .. tostring(retried) .. " phase=" .. state_phase()
      .. " prep=" .. count_events("ke_prepare")
      .. " msg=" .. tostring(chat_has("вышел")))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

do
  set_world({ 0, 1 })
  set_format("sprint", true)
  events = {}
  sent = {}
  start_race()
  local firstPick = last_event("ke_pick_random_start")
  local firstPid = firstPick and firstPick.pid
  events = {}
  sent = {}
  advance(10)
  ke_onTick()
  local nextPick = last_event("ke_pick_random_start")
  local nextPid = nextPick and nextPick.pid
  local retried = state_phase() == "idle" and nextPick ~= nil
    and nextPid ~= firstPid and count_events("ke_prepare") == 0
  events = {}
  sent = {}
  advance(10)
  ke_onTick()
  report("sprint_start_timeout_retries_then_positions",
    firstPick ~= nil and retried and state_phase() == "countdown"
      and count_events("ke_prepare") >= 1 and chat_has("не ответил"),
    "retried=" .. tostring(retried) .. " phase=" .. state_phase()
      .. " prep=" .. count_events("ke_prepare")
      .. " msg=" .. tostring(chat_has("не ответил")))
  ke_onChatMessage(0, "Player0", "/stoprace")
end

-- ---------------------------------------------------------------------------
-- 9. Drag cancellation after a route retry sends a single message (no two
--    contradictory cancel broadcasts back to back) for invalid reply, timeout
--    and picker disconnect.
-- ---------------------------------------------------------------------------
DRAG_CANCEL_T = {}
function DRAG_CANCEL_T.enterRetry()
  set_world({ 0 })
  set_format("drag")
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_drag")
  if pick then
    ke_onSendDrag(pick.pid, "10.00|20.00|5.00|10.00|422.34|5.00|0.000|1.000|402.3|A")
  end
  ke_onDragUnavailable(0, "rejected")
  events = {}
  sent = {}
end
function DRAG_CANCEL_T.cancelCount()
  local n = 0
  for _, msg in ipairs(sent) do
    if tostring(msg):find("Драг отменён", 1, true) then n = n + 1 end
  end
  return n
end
function DRAG_CANCEL_T.run()
  DRAG_CANCEL_T.enterRetry()
  ke_onSendDrag(0, "NONE")
  local invalidCount = DRAG_CANCEL_T.cancelCount()
  local invalidOk = state_phase() == "idle" and invalidCount == 1
  DRAG_CANCEL_T.enterRetry()
  advance(10)
  ke_onTick()
  local timeoutCount = DRAG_CANCEL_T.cancelCount()
  local timeoutOk = state_phase() == "idle" and timeoutCount == 1
  DRAG_CANCEL_T.enterRetry()
  players[0] = nil
  vehicles[0] = nil
  ke_onPlayerDisconnect(0)
  local disconnectCount = DRAG_CANCEL_T.cancelCount()
  local disconnectOk = state_phase() == "idle" and disconnectCount == 1
  report("drag_cancel_single_message",
    invalidOk and timeoutOk and disconnectOk,
    "invalid=" .. tostring(invalidCount) .. " timeout=" .. tostring(timeoutCount)
      .. " disconnect=" .. tostring(disconnectCount))
  players = {}
  vehicles = {}
end
DRAG_CANCEL_T.run()
DRAG_CANCEL_T = nil

-- ---------------------------------------------------------------------------
-- 10. Picker seq token: requests carry seq, stale replies are ignored without
--     clearing/advancing the pending picker, matching seq and NONE|seq=N are
--     accepted, and legacy replies without seq still work.
-- ---------------------------------------------------------------------------
SEQ_T = {}
function SEQ_T.run()
  -- Ring finish picker (two candidates).
  set_world({ 0, 1 })
  set_format("ring")
  events = {}
  sent = {}
  start_race()
  local finishEv = last_event("ke_pick_random_finish")
  local finishData = finishEv and tostring(finishEv.data or "") or ""
  local finishSeq = tonumber(finishData:match("|seq=(%d+)$"))
  events = {}
  sent = {}
  ke_onSendPos(finishEv.pid, "NONE|seq=" .. tostring((finishSeq or 10) - 1))
  local finishStale = finishSeq ~= nil and count_events("ke_pick_random_finish") == 0
    and #sent == 0 and state_phase() == "idle"
  ke_onSendPos(finishEv.pid, "NONE|seq=" .. tostring(finishSeq))
  local nextFinish = last_event("ke_pick_random_finish")
  local nextFinishData = nextFinish and tostring(nextFinish.data or "") or ""
  local nextFinishSeq = tonumber(nextFinishData:match("|seq=(%d+)$"))
  report("ring_finish_picker_seq_stale_ignored",
    finishData:match("|seq=%d+$") ~= nil and finishStale,
    "data=" .. finishData .. " stale=" .. tostring(finishStale))
  report("ring_finish_picker_none_seq_accepted",
    nextFinish ~= nil and nextFinish.pid ~= finishEv.pid
      and nextFinishSeq ~= nil and nextFinishSeq ~= finishSeq,
    "first=" .. finishData .. " next=" .. nextFinishData)
  sent = {}
  ke_onSendPos(nextFinish.pid, "NONE")
  report("ring_finish_picker_legacy_accepted",
    chat_has("Кольцо недоступно"), table.concat(sent, " | "))
  ke_onChatMessage(0, "Player0", "/stoprace")

  -- Sprint random start picker (two candidates).
  set_world({ 0, 1 })
  set_format("sprint", true)
  events = {}
  sent = {}
  start_race()
  local startEv = last_event("ke_pick_random_start")
  local startData = startEv and tostring(startEv.data or "") or ""
  local startSeq = tonumber(startData:match("|seq=(%d+)$"))
  events = {}
  sent = {}
  ke_onSendStart(startEv.pid, "NONE|seq=" .. tostring((startSeq or 10) - 1))
  local startStale = startSeq ~= nil and count_events("ke_pick_random_start") == 0
    and #sent == 0 and state_phase() == "idle"
  ke_onSendStart(startEv.pid, "NONE|seq=" .. tostring(startSeq))
  local nextStart = last_event("ke_pick_random_start")
  local nextStartData = nextStart and tostring(nextStart.data or "") or ""
  local nextStartSeq = tonumber(nextStartData:match("|seq=(%d+)$"))
  report("sprint_start_picker_seq_stale_ignored",
    startData:match("|seq=%d+$") ~= nil and startStale,
    "data=" .. startData .. " stale=" .. tostring(startStale))
  report("sprint_start_picker_none_seq_accepted",
    nextStart ~= nil and nextStart.pid ~= startEv.pid
      and nextStartSeq ~= nil and nextStartSeq ~= startSeq,
    "first=" .. startData .. " next=" .. nextStartData)
  sent = {}
  ke_onSendStart(nextStart.pid, "NONE")
  report("sprint_start_picker_legacy_accepted",
    state_phase() == "countdown" and chat_has("Общий старт не выбран"),
    "phase=" .. state_phase() .. " sent=" .. table.concat(sent, " | "))
  ke_onChatMessage(0, "Player0", "/stoprace")

  -- Drag picker (two candidates).
  set_world({ 0, 1 })
  set_format("drag")
  events = {}
  sent = {}
  start_race()
  local dragEv = last_event("ke_pick_drag")
  local dragData = dragEv and tostring(dragEv.data or "") or ""
  local dragSeq = tonumber(dragData:match("^seq=(%d+)$"))
  events = {}
  sent = {}
  ke_onSendDrag(dragEv.pid, "NONE|seq=" .. tostring((dragSeq or 10) - 1))
  local dragStale = dragSeq ~= nil and count_events("ke_pick_drag") == 0
    and #sent == 0 and state_phase() == "idle"
  ke_onSendDrag(dragEv.pid, "NONE|seq=" .. tostring(dragSeq))
  local nextDrag = last_event("ke_pick_drag")
  local nextDragData = nextDrag and tostring(nextDrag.data or "") or ""
  local nextDragSeq = tonumber(nextDragData:match("^seq=(%d+)$"))
  report("drag_picker_seq_stale_ignored",
    dragData:match("^seq=%d+$") ~= nil and dragStale,
    "data=" .. dragData .. " stale=" .. tostring(dragStale))
  report("drag_picker_none_seq_accepted",
    nextDrag ~= nil and nextDrag.pid ~= dragEv.pid
      and nextDragSeq ~= nil and nextDragSeq ~= dragSeq,
    "first=" .. dragData .. " next=" .. nextDragData)
  sent = {}
  ke_onSendDrag(nextDrag.pid, "NONE")
  report("drag_picker_legacy_accepted",
    state_phase() == "idle" and chat_has("Драг отменён"),
    "phase=" .. state_phase() .. " sent=" .. table.concat(sent, " | "))
  ke_onChatMessage(0, "Player0", "/stoprace")
end
SEQ_T.run()
SEQ_T = nil

-- ---------------------------------------------------------------------------
-- 11. Rally cancellation rollback: failed picker/retry/timeout/cancel must not
--     overwrite the saved finish_point.txt / state.finish; a successful rally
--     launch saves the new finish.
-- ---------------------------------------------------------------------------
RALLY_RB_T = {}
function RALLY_RB_T.finishText()
  return read_file("Resources/Server/KunetskaEvents/finish_point.txt")
end
function RALLY_RB_T.stateFinish()
  return state_text():match('"finish":(%b{})') or ""
end
function RALLY_RB_T.surfaceOf(pick)
  local mode = pick and tostring(pick.data or ""):match("^([^|]+)") or ""
  return (mode == "rally_asphalt") and "asphalt" or "gravel"
end
function RALLY_RB_T.run()
  -- (a+b) start_not_found retries with new finishes, then cancel: restore.
  set_world({ 0, 1 })
  set_format("rally", true)
  local fileBefore = RALLY_RB_T.finishText()
  local stateBefore = RALLY_RB_T.stateFinish()
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_random_finish")
  local surface = RALLY_RB_T.surfaceOf(pick)
  if pick then
    ke_onSendPos(pick.pid, "10.00|1600.00|0.00|Bad rally 0|" .. surface)
  end
  local startPick = last_event("ke_pick_random_start")
  if startPick then ke_onSendStart(startPick.pid, "NONE") end
  local retryOne = last_event("ke_pick_random_finish")
  if retryOne then
    ke_onSendPos(retryOne.pid, "11.00|1700.00|0.00|Bad rally 1|" .. surface)
  end
  local startPickOne = last_event("ke_pick_random_start")
  if startPickOne then ke_onSendStart(startPickOne.pid, "NONE") end
  local retryTwo = last_event("ke_pick_random_finish")
  if retryTwo then
    ke_onSendPos(retryTwo.pid, "12.00|1800.00|0.00|Bad rally 2|" .. surface)
  end
  local startPickTwo = last_event("ke_pick_random_start")
  if startPickTwo then ke_onSendStart(startPickTwo.pid, "NONE") end
  report("rally_retry_cancel_restores_finish",
    pick ~= nil and retryOne ~= nil and retryTwo ~= nil and startPickTwo ~= nil
      and state_phase() == "idle"
      and RALLY_RB_T.finishText() == fileBefore
      and RALLY_RB_T.stateFinish() == stateBefore
      and fileBefore ~= ""
      and chat_has("Ралли отменено"),
    "phase=" .. state_phase() .. " file=" .. RALLY_RB_T.finishText()
      .. " state=" .. RALLY_RB_T.stateFinish())

  -- One NONE on the first rally finish picker retries a new finish instead
  -- of cancelling; the retry request keeps the old finish in avoid.
  set_world({ 0 })
  set_format("rally", true)
  fileBefore = RALLY_RB_T.finishText()
  stateBefore = RALLY_RB_T.stateFinish()
  events = {}
  sent = {}
  start_race()
  local nonePick = last_event("ke_pick_random_finish")
  if nonePick then ke_onSendPos(nonePick.pid, "NONE") end
  local noneRetry = last_event("ke_pick_random_finish")
  local noneRetryData = noneRetry and tostring(noneRetry.data or "") or ""
  report("rally_finish_none_retries_new_finish",
    nonePick ~= nil and noneRetry ~= nil and noneRetry ~= nonePick
      and state_phase() == "idle"
      and RALLY_RB_T.finishText() == fileBefore
      and RALLY_RB_T.stateFinish() == stateBefore
      and noneRetryData:find("avoid=", 1, true) ~= nil
      and noneRetryData:find("|0|100000", 1, true) ~= nil
      and chat_has("ищу другой")
      and not chat_has("Ралли отменено"),
    "phase=" .. state_phase() .. " data=" .. noneRetryData
      .. " file=" .. RALLY_RB_T.finishText())
  ke_onChatMessage(0, "Player0", "/stoprace")

  -- Three NONE replies (initial + 2 retries = MAX_ATTEMPTS) cancel and
  -- restore the pre-rally saved finish.
  set_world({ 0 })
  set_format("rally", true)
  fileBefore = RALLY_RB_T.finishText()
  stateBefore = RALLY_RB_T.stateFinish()
  events = {}
  sent = {}
  start_race()
  local nonePick1 = last_event("ke_pick_random_finish")
  if nonePick1 then ke_onSendPos(nonePick1.pid, "NONE") end
  local nonePick2 = last_event("ke_pick_random_finish")
  if nonePick2 then ke_onSendPos(nonePick2.pid, "NONE") end
  local nonePick3 = last_event("ke_pick_random_finish")
  if nonePick3 then ke_onSendPos(nonePick3.pid, "NONE") end
  report("rally_finish_none_cancel_keeps_finish",
    nonePick1 ~= nil and nonePick2 ~= nil and nonePick3 ~= nil
      and state_phase() == "idle"
      and RALLY_RB_T.finishText() == fileBefore
      and RALLY_RB_T.stateFinish() == stateBefore
      and chat_has("Ралли отменено"),
    "phase=" .. state_phase() .. " file=" .. RALLY_RB_T.finishText())

  -- NONE -> NONE -> valid finish on the second retry launches and saves it.
  set_world({ 0 })
  set_format("rally", false)
  events = {}
  sent = {}
  start_race()
  local chainPick1 = last_event("ke_pick_random_finish")
  local chainSurface = RALLY_RB_T.surfaceOf(chainPick1)
  if chainPick1 then ke_onSendPos(chainPick1.pid, "NONE") end
  local chainPick2 = last_event("ke_pick_random_finish")
  if chainPick2 then
    ke_onSendPos(chainPick2.pid, "NONE|" .. chainSurface)
  end
  local chainPick3 = last_event("ke_pick_random_finish")
  if chainPick3 then
    ke_onSendPos(chainPick3.pid,
      "32.00|1920.00|0.00|Retry rally finish|" .. chainSurface)
  end
  local chainFinish = RALLY_RB_T.finishText()
  report("rally_finish_none_retry_then_success_saves_finish",
    chainPick3 ~= nil and state_phase() == "countdown"
      and count_events("ke_pick_random_finish") == 3
      and not chat_has("Ралли отменено")
      and chainFinish:find("32.00|1920.00|0.00", 1, true) ~= nil
      and chainFinish:find("Retry rally finish", 1, true) ~= nil
      and RALLY_RB_T.stateFinish():find('"label":"Retry rally finish"', 1, true) ~= nil,
    "phase=" .. state_phase() .. " picks=" .. count_events("ke_pick_random_finish")
      .. " file=" .. chainFinish)
  ke_onChatMessage(0, "Player0", "/stoprace")

  -- Invalid finish coordinates on rally also retry a new finish.
  set_world({ 0 })
  set_format("rally", true)
  fileBefore = RALLY_RB_T.finishText()
  stateBefore = RALLY_RB_T.stateFinish()
  events = {}
  sent = {}
  start_race()
  local badPick = last_event("ke_pick_random_finish")
  if badPick then ke_onSendPos(badPick.pid, "nan|0|0|Bad coords") end
  local badRetry = last_event("ke_pick_random_finish")
  report("rally_bad_finish_retries_new_finish",
    badPick ~= nil and badRetry ~= nil and badRetry ~= badPick
      and state_phase() == "idle"
      and RALLY_RB_T.finishText() == fileBefore
      and RALLY_RB_T.stateFinish() == stateBefore
      and not chat_has("Ралли отменено"),
    "phase=" .. state_phase() .. " picks=" .. count_events("ke_pick_random_finish")
      .. " file=" .. RALLY_RB_T.finishText())
  ke_onChatMessage(0, "Player0", "/stoprace")

  -- Finish retry timeout: first timeout retries again, second exhausts
  -- attempts, cancels and restores the pre-rally saved finish.
  set_world({ 0 })
  set_format("rally", true)
  fileBefore = RALLY_RB_T.finishText()
  stateBefore = RALLY_RB_T.stateFinish()
  events = {}
  sent = {}
  start_race()
  local timeoutPick = last_event("ke_pick_random_finish")
  local timeoutSurface = RALLY_RB_T.surfaceOf(timeoutPick)
  if timeoutPick then
    ke_onSendPos(timeoutPick.pid, "20.00|1650.00|0.00|Timeout rally|" .. timeoutSurface)
  end
  local timeoutStart = last_event("ke_pick_random_start")
  if timeoutStart then ke_onSendStart(timeoutStart.pid, "NONE") end
  local timeoutRetry1 = last_event("ke_pick_random_finish")
  events = {}
  sent = {}
  advance(10)
  ke_onTick()
  local timeoutRetry2 = last_event("ke_pick_random_finish")
  local firstTimeoutRetried = timeoutRetry2 ~= nil and timeoutRetry2 ~= timeoutRetry1
    and not chat_has("Ралли отменено")
  events = {}
  sent = {}
  advance(10)
  ke_onTick()
  report("rally_finish_timeout_cancel_restores_finish",
    timeoutPick ~= nil and timeoutRetry1 ~= nil and firstTimeoutRetried
      and state_phase() == "idle"
      and RALLY_RB_T.finishText() == fileBefore
      and RALLY_RB_T.stateFinish() == stateBefore
      and chat_has("Ралли отменено"),
    "phase=" .. state_phase() .. " retry2=" .. tostring(timeoutRetry2 ~= nil)
      .. " file=" .. RALLY_RB_T.finishText())

  -- Countdown rally unavailable retries exhausted -> restore original finish.
  set_world({ 0, 1 })
  set_format("rally", false)
  fileBefore = RALLY_RB_T.finishText()
  stateBefore = RALLY_RB_T.stateFinish()
  events = {}
  sent = {}
  start_race()
  local cdPick = last_event("ke_pick_random_finish")
  local cdSurface = RALLY_RB_T.surfaceOf(cdPick)
  for attempt = 0, 2 do
    if cdPick then
      ke_onSendPos(cdPick.pid, string.format("%.2f|%.2f|0.00|Bad unavailable %d|%s",
        30 + attempt, 1600 + attempt * 10, attempt, cdSurface))
    end
    run_ticks(2)
    events = {}
    sent = {}
    ke_onRallyUnavailable(0, "runoff 10")
    cdPick = last_event("ke_pick_random_finish")
  end
  report("rally_unavailable_cancel_restores_finish",
    state_phase() == "idle" and RALLY_RB_T.finishText() == fileBefore
      and RALLY_RB_T.stateFinish() == stateBefore
      and chat_has("Ралли отменено"),
    "phase=" .. state_phase() .. " file=" .. RALLY_RB_T.finishText()
      .. " state=" .. RALLY_RB_T.stateFinish())

  -- Successful rally launch saves the new finish.
  set_world({ 0, 1 })
  set_format("rally", false)
  events = {}
  sent = {}
  start_race()
  local goodPick = last_event("ke_pick_random_finish")
  local goodSurface = RALLY_RB_T.surfaceOf(goodPick)
  if goodPick then
    ke_onSendPos(goodPick.pid, "31.00|1910.00|0.00|Good rally finish|" .. goodSurface)
  end
  local goodFinish = RALLY_RB_T.finishText()
  report("rally_launch_saves_new_finish",
    goodPick ~= nil and state_phase() == "countdown"
      and goodFinish:find("31.00|1910.00|0.00", 1, true) ~= nil
      and goodFinish:find("Good rally finish", 1, true) ~= nil
      and RALLY_RB_T.stateFinish():find('"label":"Good rally finish"', 1, true) ~= nil,
    "phase=" .. state_phase() .. " file=" .. goodFinish)
  ke_onChatMessage(0, "Player0", "/stoprace")
end
RALLY_RB_T.run()
RALLY_RB_T = nil

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
