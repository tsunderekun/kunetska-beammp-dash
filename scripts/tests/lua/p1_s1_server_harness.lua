-- Loads the real server plugin with a mock BeamMP API and covers P1-S1:
-- final finish ranking/leaderboard once, /derby format reset, ready-check
-- minimum two players, and signed time bonus/penalty messages.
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
  IsPlayerConnected = function() return players[pid] ~= nil end,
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
local plugin = "Resources/Server/KunetskaEvents/"
local lb_path = plugin .. "leaderboard.txt"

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

local function chat_contains(needle, from)
  for i = (from or 0) + 1, #sent do
    if sent[i]:find(needle, 1, true) then return true end
  end
  return false
end

local function chat_count(needle, from)
  local n = 0
  for i = (from or 0) + 1, #sent do
    if sent[i]:find(needle, 1, true) then n = n + 1 end
  end
  return n
end

local function any_chat_contains(needle)
  for _, msg in ipairs(sent) do
    if msg:find(needle, 1, true) then return true end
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

local function last_event_pid(name)
  local pid = nil
  for _, ev in ipairs(events) do
    if ev.event == name then pid = ev.pid end
  end
  return pid
end

local function lb_entry(name)
  for line in read_file(lb_path):gmatch("[^\n]+") do
    local n, w, pod, fin, bt = line:match("^([^|]+)|(%d+)|(%d+)|(%d+)|([%d%.]+)$")
    if n == name then
      return { wins = tonumber(w), podiums = tonumber(pod), finishes = tonumber(fin), best = tonumber(bt) }
    end
  end
  return nil
end

local function log_count(kind, needle)
  local n = 0
  for line in read_file(runtime .. "events.ndjson"):gmatch("[^\n]+") do
    if line:find('"type":"' .. kind .. '"', 1, true)
      and (needle == nil or line:find(needle, 1, true)) then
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
      vel = { x = 0, y = 1, z = 0 },
    }
  end
end

local function onoff(value)
  if value == true or value == 1 or value == "1" then return "1" end
  return "0"
end

local function write_settings(opts)
  opts = opts or {}
  local f = assert(io.open(plugin .. "settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. (opts.race_format or "sprint") .. "\n"
    .. "random_start=" .. onoff(opts.random_start) .. "\n"
    .. "bomzh_filter=1\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=" .. onoff(opts.ready_check_enabled) .. "\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=" .. tostring(opts.finish_timeout or 30) .. "\n"
    .. "checkpoints_enabled=" .. onoff(opts.checkpoints_enabled) .. "\n"
    .. "cut_mode=" .. (opts.cut_mode or "penalty") .. "\n"
    .. "cut_penalty_sec=" .. tostring(opts.cut_penalty_sec or 10) .. "\n"
    .. "cut_limit=" .. tostring(opts.cut_limit or 3) .. "\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=" .. (opts.powerup_mode or "arcade") .. "\n"
    .. "balance_enabled=0\n"
    .. "finish_radius=15\n"
  )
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

local function setup(opts, ids)
  stop_race()
  set_world(ids or { 0, 1 })
  write_settings(opts)
  send_cmd("SET_RACE_FORMAT|" .. ((opts and opts.race_format) or "sprint"))
  send_cmd("SET_RANDOM_START|" .. onoff(opts and opts.random_start))
  send_cmd("SET_READY_CHECK|" .. onoff(opts and opts.ready_check_enabled))
  os.remove(runtime .. "events.ndjson")
  os.remove(lb_path)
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

local function start_race_cmd(cmd)
  ke_onChatMessage(0, players[0] or "Player0", cmd or "/race")
end

-- Time-bonus effects require a single-use claim token now: claim a nearby
-- time_bonus orb, wait out the claim cooldown and apply it.
local function take_time_bonus(pid, id)
  advance(2)
  local veh = vehicles[pid]
  local pos = (veh and veh.pos) or { x = 0, y = 0, z = 0 }
  ke_onPowerupClaim(pid, string.format("%s|time_bonus|%.3f|%.3f|%.3f",
    tostring(id), pos.x or 0, pos.y or 0, pos.z or 0))
  ke_onPowerup(pid, "time_bonus|" .. tostring(id))
end

-- ---------------------------------------------------------------------------
-- 1. Final order and leaderboard are written once by final adjusted time.
-- ---------------------------------------------------------------------------
setup({ random_start = 0 }, { 0, 1 })
start_race_cmd("/race")
local raceStarted = to_racing()
advance(6)
ke_onNodegrab(0, "1.0") -- +20s penalty: Player0 arrives first but is slower
reset_logs()
ke_onArrived(0, "")
local afterFirst = state_text()
report("finish_first_is_neutral_and_unranked",
  raceStarted and part_bool(0, "finished") and part_num(0, "place") == nil
    and afterFirst:find('"finish_order":[]', 1, true) ~= nil
    and chat_contains("Player0 финишировал", 0)
    and not chat_contains("1 МЕСТО", 0)
    and not chat_contains("1ST PLACE", 0),
  afterFirst)
advance(5)
ke_onArrived(1, "")
local finalText = state_text()
local lb0, lb1 = lb_entry("Player0"), lb_entry("Player1")
report("finish_final_order_by_final_time",
  state_phase() == "finished"
    and finalText:find('"finish_order":[{"place":1,"name":"Player1"', 1, true) ~= nil
    and finalText:find('{"place":2,"name":"Player0"', 1, true) ~= nil
    and part_num(1, "place") == 1 and part_num(0, "place") == 2,
  finalText)
report("finish_human_places_are_frozen",
  part_num(0, "place") == 2 and part_num(1, "place") == 1)
local raceFinishLines = log_count("race_finish")
report("finish_events_final_places_once",
  raceFinishLines == 2
    and log_count("race_finish", '"name":"Player1","place":1') == 1
    and log_count("race_finish", '"name":"Player0","place":2') == 1
    and log_count("race_finish", '"name":"Player0","place":1') == 0,
  "lines=" .. tostring(raceFinishLines))
report("finish_leaderboard_single_final_stats",
  lb0 ~= nil and lb1 ~= nil
    and lb1.wins == 1 and lb1.podiums == 1 and lb1.finishes == 1
    and lb0.wins == 0 and lb0.podiums == 1 and lb0.finishes == 1,
  tostring(lb0 and lb0.wins) .. "/" .. tostring(lb1 and lb1.wins))
report("finish_final_table_once",
  chat_count("Итоги заезда", 0) == 1
    and chat_contains("1. Player1", 0) and chat_contains("2. Player0", 0)
    and not chat_contains("1 МЕСТО", 0),
  table.concat(sent, " | "))

-- ---------------------------------------------------------------------------
-- 2. Timeout closes the race and records ranked finishers once.
-- ---------------------------------------------------------------------------
setup({ random_start = 0, finish_timeout = 30 }, { 0, 1 })
start_race_cmd("/race")
local timeoutStarted = to_racing()
advance(6)
ke_onArrived(0, "")
advance(31)
ke_onTick()
local lbTimeout = lb_entry("Player0")
local timeoutEnd = nil
for line in read_file(runtime .. "events.ndjson"):gmatch("[^\n]+") do
  if line:find('"type":"race_end"', 1, true) and line:find('"reason":"timeout"', 1, true) then
    timeoutEnd = line
  end
end
report("timeout_finalizes_finished_places",
  timeoutStarted and state_phase() == "idle"
    and timeoutEnd ~= nil
    and timeoutEnd:find('"name":"Player0","place":1', 1, true) ~= nil
    and timeoutEnd:find('"name":"Player1","place":null', 1, true) ~= nil
    and timeoutEnd:find('"disq":true', 1, true) ~= nil
    and lbTimeout ~= nil and lbTimeout.wins == 1 and lbTimeout.finishes == 1
    and lb_entry("Player1") == nil
    and log_count("race_end", '"reason":"timeout"') == 1
    and log_count("race_finish") == 1,
  state_text() .. " lb=" .. tostring(lbTimeout and lbTimeout.wins) .. " end=" .. tostring(timeoutEnd))
advance(1)
ke_onTick()
local lbTimeoutAgain = lb_entry("Player0")
report("timeout_finalize_idempotent",
  lbTimeoutAgain ~= nil and lbTimeoutAgain.wins == 1 and lbTimeoutAgain.finishes == 1
    and log_count("race_finish") == 1 and log_count("race_end") == 1,
  "wins=" .. tostring(lbTimeoutAgain and lbTimeoutAgain.wins)
    .. " finishes=" .. tostring(lbTimeoutAgain and lbTimeoutAgain.finishes))

-- ---------------------------------------------------------------------------
-- 3. Manual stop finalizes the finishers already on the board.
-- ---------------------------------------------------------------------------
setup({ random_start = 0 }, { 0, 1, 2 })
start_race_cmd("/race")
local stopStarted = to_racing()
advance(6)
ke_onArrived(0, "")
advance(1)
ke_onArrived(1, "")
reset_logs()
ke_onChatMessage(0, "Player0", "/stoprace")
local lbStop0, lbStop1 = lb_entry("Player0"), lb_entry("Player1")
local stopEnd = nil
for line in read_file(runtime .. "events.ndjson"):gmatch("[^\n]+") do
  if line:find('"type":"race_end"', 1, true) and line:find('"reason":"stopped"', 1, true) then
    stopEnd = line
  end
end
report("stop_finalizes_partial_finishers",
  stopStarted and state_phase() == "idle"
    and stopEnd ~= nil
    and stopEnd:find('"name":"Player0","place":1', 1, true) ~= nil
    and stopEnd:find('"name":"Player1","place":2', 1, true) ~= nil
    and stopEnd:find('"name":"Player2","place":null', 1, true) ~= nil
    and lbStop0 and lbStop0.wins == 1 and lbStop0.finishes == 1
    and lbStop1 and lbStop1.wins == 0 and lbStop1.podiums == 1 and lbStop1.finishes == 1
    and chat_count("Итоги заезда", 0) == 1
    and chat_contains("1. Player0", 0) and chat_contains("2. Player1", 0),
  "end=" .. tostring(stopEnd) .. " chat=" .. table.concat(sent, " | "))

-- ---------------------------------------------------------------------------
-- 4. Equal finish times use a deterministic tie-breaker (finish order).
-- ---------------------------------------------------------------------------
setup({ random_start = 0 }, { 0, 1 })
start_race_cmd("/race")
to_racing()
advance(6)
ke_onArrived(0, "")
ke_onArrived(1, "")
local tieText = state_text()
report("finish_equal_time_tie_breaker",
  state_phase() == "finished"
    and tieText:find('"finish_order":[{"place":1,"name":"Player0"', 1, true) ~= nil
    and tieText:find('{"place":2,"name":"Player1"', 1, true) ~= nil
    and part_num(0, "place") == 1 and part_num(1, "place") == 2
    and lb_entry("Player0").wins == 1 and lb_entry("Player1").wins == 0,
  tieText)
setup({ random_start = 0 }, { 0, 1 })
start_race_cmd("/race")
to_racing()
advance(6)
ke_onArrived(1, "")
ke_onArrived(0, "")
report("finish_equal_time_tie_breaker_reversed",
  state_phase() == "finished"
    and part_num(1, "place") == 1 and part_num(0, "place") == 2
    and lb_entry("Player1").wins == 1 and lb_entry("Player0").wins == 0,
  state_text())

-- ---------------------------------------------------------------------------
-- 5. Bots do not distort human places or the race leaderboard.
-- ---------------------------------------------------------------------------
setup({ random_start = 0 }, { 0, 1 })
ke_onChatMessage(0, "Player0", "/kebot")
start_race_cmd("/race")
local botStarted = to_racing()
advance(6)
ke_onBotFinished(0, "1")
advance(1)
ke_onArrived(1, "")
advance(1)
local tableMark = #sent
ke_onArrived(0, "")
local botText = state_text()
report("bots_do_not_shift_human_places",
  botStarted and state_phase() == "finished"
    and botText:find('"finish_order":[{"place":1,"name":"Player1"', 1, true) ~= nil
    and botText:find('{"place":2,"name":"Player0"', 1, true) ~= nil
    and botText:find('"name":"БОТ', 1, true) == nil
    and part_num(1, "place") == 1 and part_num(0, "place") == 2
    and lb_entry("Player1") and lb_entry("Player1").wins == 1
    and lb_entry("Player1").finishes == 1
    and lb_entry("Player0") and lb_entry("Player0").wins == 0
    and not chat_contains("БОТ", tableMark),
  botText .. " | " .. table.concat(sent, " | "))
ke_onChatMessage(0, "Player0", "/kebotstop")

-- ---------------------------------------------------------------------------
-- 6. /derby does not leak into the next /race, including random start.
-- ---------------------------------------------------------------------------
setup({ random_start = 1, race_format = "sprint" }, { 0, 1 })
reset_logs()
start_race_cmd("/derby")
local derbyPick = last_event_pid("ke_pick_random_start")
ke_onSendStart(derbyPick or 0, "NONE")
local derbyLaunch = state_text()
local derbyOk = derbyLaunch:find('"mode":"derby"', 1, true) ~= nil
  and derbyLaunch:find('"race_format":"derby"', 1, true) ~= nil
report("derby_starts_as_derby", derbyOk, derbyLaunch)
if derbyOk then
  to_racing()
  reset_logs()
  ke_onChatMessage(0, "Player0", "/stoprace")
end
setup({ random_start = 1, race_format = "sprint" }, { 0, 1 })
reset_logs()
start_race_cmd("/race")
local racePick = last_event_pid("ke_pick_random_start")
ke_onSendStart(racePick or 0, "NONE")
local raceLaunch = state_text()
report("derby_does_not_leak_into_race",
  racePick ~= nil
    and raceLaunch:find('"mode":"race"', 1, true) ~= nil
    and raceLaunch:find('"race_format":"sprint"', 1, true) ~= nil
    and raceLaunch:find('"mode":"derby"', 1, true) == nil,
  raceLaunch)
stop_race()

-- ---------------------------------------------------------------------------
-- 7. Ready-check needs at least two ready participants.
-- ---------------------------------------------------------------------------
setup({ random_start = 0, ready_check_enabled = 1 }, { 0 })
start_race_cmd("/race")
local singleReadyText = state_text()
local singleRaceId = singleReadyText:match('"race_id":"([^"]+)"') or ""
ke_onReady(0, singleRaceId .. "|1")
report("ready_single_player_does_not_start",
  state_phase() == "ready"
    and singleReadyText:find('"ready_total":1', 1, true) ~= nil
    and state_text():find('"ready_count":1', 1, true) ~= nil,
  state_text())
reset_logs()
advance(31)
ke_onTick()
report("ready_single_player_timeout_cancels",
  state_phase() == "idle" and chat_contains("меньше двух", 0),
  state_text() .. " | " .. table.concat(sent, " | "))

setup({ random_start = 0, ready_check_enabled = 1 }, { 0, 1 })
start_race_cmd("/race")
local duoRaceId = state_text():match('"race_id":"([^"]+)"') or ""
ke_onReady(0, duoRaceId .. "|1")
players[1] = nil
ke_onPlayerDisconnect(1)
report("ready_disconnect_single_remaining_does_not_start",
  state_phase() == "ready"
    and state_text():find('"ready_total":1', 1, true) ~= nil
    and part_text(1) == "",
  state_text())
reset_logs()
advance(31)
ke_onTick()
report("ready_disconnect_timeout_cancels",
  state_phase() == "idle" and chat_contains("меньше двух", 0),
  state_text() .. " | " .. table.concat(sent, " | "))

setup({ random_start = 0, ready_check_enabled = 1 }, { 0, 1 })
start_race_cmd("/race")
local bothRaceId = state_text():match('"race_id":"([^"]+)"') or ""
ke_onReady(0, bothRaceId .. "|1")
local stillReady = state_phase() == "ready"
ke_onReady(1, bothRaceId .. "|1")
report("ready_two_players_start",
  stillReady and state_phase() == "countdown",
  state_phase())
stop_race()

-- ---------------------------------------------------------------------------
-- 8. time_bonus is announced, signs are unified, finish floor holds.
-- ---------------------------------------------------------------------------
setup({ random_start = 0, powerup_mode = "arcade" }, { 0 })
start_race_cmd("/race")
local bonusStarted = to_racing()
reset_logs()
take_time_bonus(0, "tb1")
report("time_bonus_announced_in_race",
  bonusStarted and part_num(0, "penalty_sec") == -5
    and chat_contains("бонус времени", 0) and chat_contains("бонус -5с", 0),
  state_text() .. " | " .. table.concat(sent, " | "))
for i = 2, 6 do
  take_time_bonus(0, "tb" .. tostring(i))
end
report("time_bonus_capped_at_minus_30", part_num(0, "penalty_sec") == -30,
  tostring(part_num(0, "penalty_sec")))
reset_logs()
take_time_bonus(0, "tb7") -- already at cap: applied delta is 0
report("time_bonus_zero_delta_message",
  part_num(0, "penalty_sec") == -30
    and chat_contains("0с", 0) and chat_contains("бонус -30с", 0),
  table.concat(sent, " | "))
reset_logs()
ke_onArrived(0, "")
report("time_bonus_cannot_drop_below_min_finish",
  state_phase() == "finished" and part_num(0, "finish_time") == 5
    and chat_contains("итого бонус -30с", 0)
    and not any_chat_contains("+-"),
  state_text() .. " | " .. table.concat(sent, " | "))

-- ---------------------------------------------------------------------------
-- 9. Penalty messages with a negative total never show "+-".
-- ---------------------------------------------------------------------------
setup({
  random_start = 0, powerup_mode = "arcade", checkpoints_enabled = true,
  cut_mode = "penalty", cut_penalty_sec = 10, cut_limit = 3,
}, { 0 })
start_race_cmd("/race")
local signStarted = to_racing()
for i = 1, 6 do
  take_time_bonus(0, "sign" .. tostring(i))
end
ke_onCpTotal(0, "4")
reset_logs()
ke_onCheckpoint(0, "3|4") -- skips 2 checkpoints: +20s, total -10s
local signText = table.concat(sent, " | ")
local penaltyEvent = nil
for _, ev in ipairs(events) do
  if ev.event == "ke_penalty" then penaltyEvent = tostring(ev.data or "") end
end
report("penalty_totals_use_signed_format",
  signStarted and part_num(0, "penalty_sec") == -10
    and chat_contains("Штраф +20с", 0)
    and chat_contains("всего штраф: бонус -10с", 0)
    and not chat_contains("+-", 0)
    and penaltyEvent ~= nil and penaltyEvent:find("+20с", 1, true) ~= nil,
  signText .. " | event=" .. tostring(penaltyEvent))
stop_race()

-- ---------------------------------------------------------------------------
-- 10. Derby finish ranking is finalized without touching the race /top.
-- ---------------------------------------------------------------------------
setup({ random_start = 0, race_format = "sprint" }, { 0, 1 })
start_race_cmd("/derby")
local derbyRaceStarted = to_racing()
advance(6)
reset_logs()
ke_onArrived(0, "")
local derbyMid = state_text()
advance(2)
ke_onArrived(1, "")
report("derby_finish_finalizes_order_without_top",
  derbyRaceStarted and derbyMid:find('"finish_order":[]', 1, true) ~= nil
    and state_phase() == "finished"
    and state_text():find('"finish_order":[{"place":1,"name":"Player0"', 1, true) ~= nil
    and state_text():find('{"place":2,"name":"Player1"', 1, true) ~= nil
    and lb_entry("Player0") == nil and lb_entry("Player1") == nil
    and chat_count("Итоги дерби", 0) == 1
    and not chat_contains("место", 0),
  state_text() .. " | " .. table.concat(sent, " | "))

-- ---------------------------------------------------------------------------
-- 11. A duel win does not pollute the race /top leaderboard.
-- ---------------------------------------------------------------------------
setup({ random_start = 0 }, { 0, 1 })
ke_onChatMessage(0, "Player0", "/duel Player1")
ke_onChatMessage(1, "Player1", "/accept")
ke_onDuelFinish(0, "0|0|0|0|402.34|0|0|1|402.34")
for _ = 1, 20 do
  advance(1)
  ke_onTick()
end
advance(4)
reset_logs()
ke_onArrived(0, "")
report("duel_win_not_in_race_leaderboard",
  chat_contains("[Дуэль 1x1] ПОБЕДА", 0)
    and lb_entry("Player0") == nil and lb_entry("Player1") == nil,
  table.concat(sent, " | ") .. " lb=" .. read_file(lb_path))

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
