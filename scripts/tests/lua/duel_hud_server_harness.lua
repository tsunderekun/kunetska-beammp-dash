-- Server harness for HUD-driven 1x1 duels: player list, challenges, invites,
-- TTL/disconnect cleanup, old /duel commands, straight route validation,
-- shared grid prepare, 3-2-1-GO countdown, finish guards and duel rules.
-- Run from a temporary directory with Resources/Server/KunetskaEvents/
-- {main.lua,admins.txt,finish_point.txt,active_pool.txt,settings.txt} and a
-- writable runtime/ directory.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local sent = {}
local events = {}
local players = {}
local registered = {}
local vehicles = {}
local identities = {
  [0] = { beammp = "111111", ip = "10.0.0.1" },
  [1] = { beammp = "222222", ip = "10.0.0.2" },
  [2] = { beammp = "333333", ip = "10.0.0.3" },
}

MP = {
  RegisterEvent = function(name, handler) registered[name] = handler end,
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
    events[#events + 1] = { pid = pid, event = tostring(event), data = data }
  end,
  GetPlayerIdentifiers = function(pid) return identities[pid] end,
  GetPlayerVehicles = function(pid)
    if vehicles[pid] then return { [1] = "vehicle" } end
    return {}
  end,
  GetPositionRaw = function(pid) return vehicles[pid] end,
  IsPlayerGuest = function() return false end,
  IsPlayerConnected = function(pid) return players[pid] ~= nil end,
  DropPlayer = function() end,
}
Util = {
  JsonDecode = function(raw)
    if type(raw) ~= "string" or not raw:find('"configs"', 1, true) then return nil end
    return { configs = {
      { id = "builtin:sprint", name = "Спринт", name_en = "Sprint", format = "sprint",
        builtin = true, summary = "Гонка до финиша", summary_en = "Point-to-point" },
    } }
  end,
}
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
do
  local f = assert(real_open(runtime .. "race_configs.json", "w"))
  f:write('{"configs":[{"id":"builtin:sprint","name":"Спринт","name_en":"Sprint","format":"sprint","builtin":true,"summary":"Гонка до финиша","summary_en":"Point-to-point"}]}')
  f:close()
end

local lines, failures = {}, 0
local function report(name, ok, detail)
  if ok then lines[#lines + 1] = "PASS " .. name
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
local function duel_active_json()
  return state_text():match('"duel_active":(%a+)') == "true"
end
local function finish_label()
  return state_text():match('"finish":%b{}'):match('"label":"([^"]*)"') or ""
end
local function reset_logs() sent, events = {}, {} end

local function chat_contains(needle)
  for _, msg in ipairs(sent) do
    if msg:find(needle, 1, true) then return true end
  end
  return false
end

local function event_count(name, pid, wantData)
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid)
      and (wantData == nil or tostring(ev.data) == tostring(wantData)) then
      n = n + 1
    end
  end
  return n
end

local function last_event_data(name, pid)
  local last = nil
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid) then
      last = tostring(ev.data or "")
    end
  end
  return last
end

local function stop_text(pid)
  return last_event_data("ke_stop", pid) or ""
end

local function all_event_data(name, pid)
  local out = {}
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid) then
      out[#out + 1] = tostring(ev.data or "")
    end
  end
  return out
end

local function prepare_parts(pid)
  local data = last_event_data("ke_prepare", pid)
  local parts = {}
  if not data then return parts end
  for token in (data .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = token end
  return parts
end

local function write_file(path, content)
  local f = assert(io.open(path, "w"))
  f:write(content)
  f:close()
end

local function write_pool(content)
  write_file("Resources/Server/KunetskaEvents/active_pool.txt", content)
end

local function set_world(ids)
  players, vehicles = {}, {}
  for index, pid in ipairs(ids) do
    players[pid] = "Player" .. tostring(pid)
    vehicles[pid] = {
      pos = { x = index * 20, y = 0, z = 0 },
      vel = { x = 0, y = 1, z = 0 },
    }
  end
end

local function write_settings(opts)
  opts = opts or {}
  write_file("Resources/Server/KunetskaEvents/settings.txt",
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. (opts.format or "sprint") .. "\n"
    .. "random_start=0\n"
    .. "bomzh_filter=0\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=" .. tostring(opts.countdown_sec or 3) .. "\n"
    .. "finish_timeout=30\n"
    .. "checkpoints_enabled=0\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=off\n"
    .. "balance_enabled=0\n"
    .. "reset_limit=2\n"
    .. "cut_mode=off\n"
    .. "cut_penalty_sec=10\n"
    .. "cut_limit=3\n"
    .. "drag_mode=off\n"
    .. "drag_penalty_sec=20\n"
    .. "drag_limit=3\n")
end

local function setup(ids, opts)
  set_world(ids or { 0, 1 })
  write_settings(opts)
  write_pool("covet|Ibishu Covet|base_a\n")
  ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
  reset_logs()
end

local function run_ticks(count)
  for _ = 1, count do
    advance(1)
    ke_onTick()
  end
end

local function accept_duel(challenger, target)
  ke_onDuelChallenge(challenger, tostring(target))
  ke_onDuelRespond(target, tostring(challenger) .. "|1")
end

local function valid_route()
  return "10.00|20.00|0.00|10.00|422.34|0.00|0.000|1.000|402.3"
end

local function start_duel_prepared(challenger, target)
  accept_duel(challenger or 0, target or 1)
  reset_logs()
  ke_onDuelFinish(challenger or 0, valid_route())
end

local function to_duel_racing(challenger, target)
  start_duel_prepared(challenger or 0, target or 1)
  run_ticks(18)
end

-- ---------------------------------------------------------------------------
-- 1. Event registration, online player list and name sanitisation.
-- ---------------------------------------------------------------------------
local regOk = registered["ke_duel_request"] == "ke_onDuelRequest"
  and registered["ke_duel_challenge"] == "ke_onDuelChallenge"
  and registered["ke_duel_respond"] == "ke_onDuelRespond"
  and registered["ke_duel_cancel"] == "ke_onDuelCancel"
  and registered["ke_duel_finish"] == "ke_onDuelFinish"
report("duel_hud_events_registered", regOk, tostring(registered["ke_duel_request"]))

setup({ 0, 1, 2 })
players[1] = "Bad|Name~X;Y\nZ"
ke_onDuelRequest(0, "")
local list0 = last_event_data("ke_duel_players", 0) or ""
ke_onDuelRequest(1, "")
local list1 = last_event_data("ke_duel_players", 1) or ""
report("duel_players_list_excludes_self_and_sanitizes",
  list0 == "1|Bad Name X Y Z~2|Player2"
    and list1:find("0|Player0", 1, true) ~= nil
    and list1:find("2|Player2", 1, true) ~= nil
    and list1:find("1|", 1, true) == nil
    and not list0:find("~X", 1, true) and not list0:find("\n", 1, true),
  "list0=" .. list0 .. " list1=" .. list1)

-- ---------------------------------------------------------------------------
-- 2. Challenge validation, invite protocol, replacement notifications.
-- ---------------------------------------------------------------------------
setup({ 0, 1 })
ke_onDuelChallenge(0, "0")
local selfErr = event_count("ke_duel_status", 0, "error|Нельзя вызвать самого себя.") == 1
ke_onDuelChallenge(0, "99")
local missingErr = last_event_data("ke_duel_status", 0) == "error|Игрок не найден или вышел с сервера."
ke_onDuelChallenge(0, "1")
local inviteShow = last_event_data("ke_duel_invite", 1) == "show|0|Player0|30"
local sentStatus = last_event_data("ke_duel_status", 0) == "sent|1|Player1|30"
report("duel_challenge_protocol_and_validation",
  selfErr and missingErr and inviteShow and sentStatus
    and chat_contains("Вызов отправлен игроку Player1")
    and chat_contains("вызывает тебя на дуэль 1x1"),
  table.concat(all_event_data("ke_duel_invite", 1), " | ") .. " / "
    .. table.concat(all_event_data("ke_duel_status", 0), " | "))

setup({ 0, 1, 2 })
ke_onDuelChallenge(0, "1")
reset_logs()
ke_onDuelChallenge(2, "1")
local replacedOld = last_event_data("ke_duel_status", 0) == "cancelled|Player1"
  and chat_contains("заменён другим игроком")
local newInvite = last_event_data("ke_duel_invite", 1) == "show|2|Player2|30"
local newSent = last_event_data("ke_duel_status", 2) == "sent|1|Player1|30"
report("duel_challenge_replacement_notifies_old",
  replacedOld and newInvite and newSent,
  tostring(replacedOld) .. " " .. tostring(newInvite) .. " " .. tostring(newSent))

-- ---------------------------------------------------------------------------
-- 3. Decline, cancel and 30 s expiry notify both sides and clean state.
-- ---------------------------------------------------------------------------
setup({ 0, 1 })
ke_onDuelChallenge(0, "1")
reset_logs()
ke_onDuelRespond(1, "0|0")
report("duel_decline_protocol",
  event_count("ke_duel_invite", 1, "hide") == 1
    and last_event_data("ke_duel_status", 0) == "declined|Player1"
    and chat_contains("отклонил вызов") and chat_contains("Вызов отклонён")
    and chat_contains("Вызов отклонён"),
  table.concat(all_event_data("ke_duel_status", 0), " | "))

setup({ 0, 1 })
ke_onDuelChallenge(0, "1")
reset_logs()
ke_onDuelCancel(0, "1")
report("duel_cancel_protocol",
  event_count("ke_duel_invite", 1, "hide") == 1
    and last_event_data("ke_duel_status", 0) == "cancelled|Player1"
    and last_event_data("ke_duel_status", 1) == "cancelled|Player0"
    and chat_contains("отменил вызов"),
  table.concat(all_event_data("ke_duel_status", 0), " | "))

setup({ 0, 1 })
ke_onDuelChallenge(0, "1")
reset_logs()
advance(31)
ke_onTick()
local expiryOk = event_count("ke_duel_invite", 1, "hide") == 1
  and last_event_data("ke_duel_status", 0) == "expired"
  and last_event_data("ke_duel_status", 1) == "expired"
  and chat_contains("Вызов истёк (30 сек)")
  and chat_contains("истёк")
report("duel_invite_expires_after_30s", expiryOk,
  table.concat(all_event_data("ke_duel_status", 0), " | ")
    .. " / " .. table.concat(all_event_data("ke_duel_invite", 1), " | "))

-- ---------------------------------------------------------------------------
-- 4. Disconnect cleans incoming/outgoing invites with notifications.
-- ---------------------------------------------------------------------------
setup({ 0, 1, 2 })
ke_onDuelChallenge(0, "1")
reset_logs()
players[1] = nil
ke_onPlayerDisconnect(1)
local targetLeft = last_event_data("ke_duel_status", 0) == "cancelled|Player1"
  and chat_contains("вышел с сервера")
report("duel_disconnect_target_cancels_invite", targetLeft,
  table.concat(all_event_data("ke_duel_status", 0), " | "))

setup({ 0, 1, 2 })
ke_onDuelChallenge(0, "2")
reset_logs()
players[0] = nil
ke_onPlayerDisconnect(0)
local challengerLeft = event_count("ke_duel_invite", 2, "hide") == 1
  and last_event_data("ke_duel_status", 2) == "cancelled|Player0"
  and chat_contains("вышел с сервера")
report("duel_disconnect_challenger_cancels_invite", challengerLeft,
  table.concat(all_event_data("ke_duel_status", 2), " | "))

-- ---------------------------------------------------------------------------
-- 5. Old chat commands share the same invite flow; busy lobby validations.
-- ---------------------------------------------------------------------------
setup({ 0, 1 })
ke_onChatMessage(0, "Player0", "/duel Player1")
local oldChallenge = last_event_data("ke_duel_invite", 1) == "show|0|Player0|30"
  and last_event_data("ke_duel_status", 0) == "sent|1|Player1|30"
ke_onChatMessage(1, "Player1", "/decline")
local oldDecline = last_event_data("ke_duel_status", 0) == "declined|Player1"
  and event_count("ke_duel_invite", 1, "hide") == 1
ke_onChatMessage(0, "Player0", "/duel Player1")
reset_logs()
ke_onChatMessage(1, "Player1", "/accept")
local oldAccept = event_count("ke_duel_pick_route", 0) == 1
  and event_count("ke_duel_pick_route", 1) == 0
  and duel_active_json()
  and last_event_data("ke_duel_status", 0):find("accepted|1|Player1", 1, true) ~= nil
report("duel_old_chat_commands_share_flow",
  oldChallenge and oldDecline and oldAccept,
  tostring(oldChallenge) .. "/" .. tostring(oldDecline) .. "/" .. tostring(oldAccept))
reset_logs()
ke_onChatMessage(0, "Player0", "/duel Player1")
local busyChat = chat_contains("уже идёт дуэль")
report("duel_busy_rejects_second_challenge", busyChat and event_count("ke_duel_invite", 1) == 0,
  table.concat(sent, " | "))

setup({ 0, 1 })
ke_propose_race(0, "builtin:sprint")
ke_onDuelChallenge(0, "1")
local proposalBusy = chat_contains("голосование за заезд")
  and last_event_data("ke_duel_status", 0):find("error|", 1, true) ~= nil
  and event_count("ke_duel_invite", 1) == 0
report("duel_challenge_rejected_during_proposal", proposalBusy,
  table.concat(sent, " | "))

setup({ 0, 1 })
ke_onDuelChallenge(0, "1")
reset_logs()
ke_onChatMessage(0, "Player0", "/race")
local newRaceClears = event_count("ke_duel_invite", 1, "hide") == 1
  and last_event_data("ke_duel_status", 0) == "cancelled|Player1"
report("duel_new_race_clears_invites", newRaceClears,
  table.concat(all_event_data("ke_duel_status", 0), " | "))

-- ---------------------------------------------------------------------------
-- 6. Picking timeout and route validation.
-- ---------------------------------------------------------------------------
setup({ 0, 1 })
accept_duel(0, 1)
reset_logs()
advance(9)
ke_onTick()
local pickTimeout = event_count("ke_stop", 0) == 1 and event_count("ke_stop", 1) == 1
  and stop_text(0):find("не ответил на выбор маршрута", 1, true) ~= nil
  and stop_text(1):find("не ответил на выбор маршрута", 1, true) ~= nil
  and not duel_active_json()
report("duel_pick_route_timeout_stops", pickTimeout,
  stop_text(0) .. " | " .. stop_text(1) .. " active=" .. tostring(duel_active_json()))

local invalidRoutes = {
  { "NONE", "Не удалось найти ровную прямую дорогу" },
  { "0|0|0|0|100|0|1|0|100", "неверные координаты или длина" },
  { "0|0|0|0|1200|0|1|0|1200", "неверные координаты или длина" },
  { "nan|0|0|0|402|0|1|0|402", "неверные координаты или длина" },
  { "0|0|0|0|402|40|1|0|402", "проверку" },
  { "0|0|0|0|700|0|1|0|402", "не прошёл проверку" },
  { "0|0|0|0|402|0|1|0|402", "направление не совпадает" },
}
local invalidOk, invalidDetail = true, ""
for _, item in ipairs(invalidRoutes) do
  setup({ 0, 1 })
  accept_duel(0, 1)
  reset_logs()
  ke_onDuelFinish(0, item[1])
  local stopped = event_count("ke_stop", 0) == 1 and event_count("ke_stop", 1) == 1
    and not duel_active_json() and event_count("ke_prepare") == 0
    and stop_text(0):find(item[2], 1, true) ~= nil
  if not stopped then
    invalidOk = false
    invalidDetail = item[1] .. " -> " .. stop_text(0)
    break
  end
end
report("duel_invalid_routes_stop_cleanly", invalidOk, invalidDetail)

setup({ 0, 1 })
accept_duel(0, 1)
reset_logs()
ke_onDuelFinish(1, valid_route())
local wrongPeerIgnored = duel_active_json() and event_count("ke_prepare") == 0
  and event_count("ke_stop") == 0
report("duel_route_only_from_challenger", wrongPeerIgnored,
  "active=" .. tostring(duel_active_json()) .. " prep=" .. tostring(event_count("ke_prepare")))

-- ---------------------------------------------------------------------------
-- 7. Valid route: shared prepare, slots 0/1, no roulette/track, finish untouched.
-- ---------------------------------------------------------------------------
setup({ 0, 1 })
local finishFileBefore = read_file("Resources/Server/KunetskaEvents/finish_point.txt")
local finishLabelBefore = finish_label()
accept_duel(0, 1)
reset_logs()
ke_onDuelFinish(0, valid_route())
local p0, p1 = prepare_parts(0), prepare_parts(1)
local sameCar = p0[1] == p1[1] and p0[1] ~= nil and p0[2] == p1[2] and p0[3] == p1[3]
local commonStart = p0[11] == "1" and p1[11] == "1"
  and p0[12] == "10.00" and p0[13] == "20.00" and p0[14] == "0.00"
  and p0[15] == "0.000" and p0[16] == "1.000"
  and p1[12] == p0[12] and p1[13] == p0[13] and p1[14] == p0[14]
  and p1[15] == p0[15] and p1[16] == p0[16]
local commonFinish = p0[5] == "10.00" and p0[6] == "422.34" and p0[7] == "0.00"
  and p1[5] == p0[5] and p0[8] == "15.0" and p1[8] == "15.0"
local slots = p0[17] == "0" and p1[17] == "1"
local duelFlags = p0[10] == "race" and p0[20] == "off" and p0[22] == "0"
  and p0[23] == "freeze5" and p0[9] == "0" and p0[19] == "off"
local noRoulette = event_count("ke_roulette") == 0
local formats = event_count("ke_race_format", 0, "duel") == 1
  and event_count("ke_race_format", 1, "duel") == 1
local finishUntouched = read_file("Resources/Server/KunetskaEvents/finish_point.txt") == finishFileBefore
  and finish_label() == finishLabelBefore
report("duel_valid_route_builds_shared_grid_prepare",
  sameCar and commonStart and commonFinish and slots and duelFlags
    and noRoulette and formats and duel_active_json() and finishUntouched,
  "p0=" .. table.concat(p0, "|") .. " p1=" .. table.concat(p1, "|")
    .. " roulette=" .. tostring(event_count("ke_roulette"))
    .. " finish=" .. tostring(finishLabelBefore) .. "->" .. tostring(finish_label()))
report("duel_race_track_cleared",
  event_count("ke_race_track", 0, "") == 1 and event_count("ke_race_track", 1, "") == 1,
  tostring(event_count("ke_race_track", 0, "")) .. "/" .. tostring(event_count("ke_race_track", 1, "")))

-- ---------------------------------------------------------------------------
-- 8. Countdown 3-2-1-GO on both clients; arrivals ignored before GO.
-- ---------------------------------------------------------------------------
setup({ 0, 1 })
accept_duel(0, 1)
ke_onDuelFinish(0, valid_route())
reset_logs()
run_ticks(11)
local noEarlyCountdown = event_count("ke_countdown") == 0
ke_onArrived(0, "")
local earlyArrivalIgnored = event_count("ke_stop") == 0 and duel_active_json()
run_ticks(1) -- tick 12: "3"
local got3 = event_count("ke_countdown", 0, "3") == 1 and event_count("ke_countdown", 1, "3") == 1
run_ticks(2) -- tick 14: "2"
local got2 = event_count("ke_countdown", 0, "2") == 1 and event_count("ke_countdown", 1, "2") == 1
run_ticks(2) -- tick 16: "1"
local got1 = event_count("ke_countdown", 0, "1") == 1 and event_count("ke_countdown", 1, "1") == 1
run_ticks(2) -- tick 18: GO
local gotGo = event_count("ke_countdown", 0, "GO") == 1 and event_count("ke_countdown", 1, "GO") == 1
report("duel_countdown_3_2_1_go_on_both_clients",
  noEarlyCountdown and earlyArrivalIgnored and got3 and got2 and got1 and gotGo
    and chat_contains("[Дуэль 1x1] ПОГНАЛИ"),
  string.format("early=%s got3=%s got2=%s got1=%s go=%s", tostring(noEarlyCountdown),
    tostring(got3), tostring(got2), tostring(got1), tostring(gotGo))
    .. " events=" .. table.concat(all_event_data("ke_countdown", 0), ","))

-- ---------------------------------------------------------------------------
-- 9. Racing: anti-cheat, winner, second arrival ignored, no /top pollution.
-- ---------------------------------------------------------------------------
-- A too-fast arrival means the finish plane is wrong; cancel the duel so it
-- cannot block every event for 20 minutes while clients already marked finish.
setup({ 0, 1 })
to_duel_racing(0, 1)
local topFile = read_file("Resources/Server/KunetskaEvents/leaderboard.txt")
reset_logs()
advance(1)
ke_onArrived(0, "")
local tooFast = chat_contains("Слишком быстро") and event_count("ke_stop", 0) == 1
  and event_count("ke_stop", 1) == 1 and not duel_active_json()
-- A normal duel still declares the first finisher after the 3 sec guard.
setup({ 0, 1 })
to_duel_racing(0, 1)
advance(5)
reset_logs()
ke_onArrived(1, "")
local winOk = chat_contains("[Дуэль 1x1] ПОБЕДА") and chat_contains("Player1")
  and event_count("ke_stop", 0) == 1 and event_count("ke_stop", 1) == 1
  and not duel_active_json()
reset_logs()
ke_onArrived(0, "")
local secondIgnored = event_count("ke_stop") == 0 and not chat_contains("ПОБЕДА")
report("duel_racing_anticheat_win_and_no_top",
  tooFast and winOk and secondIgnored and topFile == read_file("Resources/Server/KunetskaEvents/leaderboard.txt"),
  "tooFast=" .. tostring(tooFast) .. " win=" .. tostring(winOk)
    .. " " .. table.concat(sent, " | ") .. " active=" .. tostring(duel_active_json()))

-- ---------------------------------------------------------------------------
-- 10. Repair/reset freeze, DNF/chat surrender, disconnect, 20 min timeout.
-- ---------------------------------------------------------------------------
setup({ 0, 1 })
reset_logs()
to_duel_racing(0, 1)
ke_onVehicleReset(0, "0-0", "")
local resetFreeze = event_count("ke_freeze_temp", 0, "5") == 1
  and chat_contains("стопор на 5 секунд") and duel_active_json()
ke_onVehicleEdited(0, "0-0", "")
local editFreeze = event_count("ke_freeze_temp", 0, "5") == 2
report("duel_repair_and_reset_freeze_5s", resetFreeze and editFreeze,
  "freeze=" .. tostring(event_count("ke_freeze_temp", 0, "5")))

reset_logs()
ke_onDnf(0, "engine|detail")
local dnfOk = event_count("ke_stop", 0) == 1 and event_count("ke_stop", 1) == 1
  and stop_text(0):find("выбыл из дуэли", 1, true) ~= nil and not duel_active_json()
report("duel_dnf_stops_duel", dnfOk, stop_text(0))

setup({ 0, 1 })
reset_logs()
to_duel_racing(0, 1)
ke_onChatMessage(0, "Player0", "/dnf")
local surrenderOk = event_count("ke_stop", 0) == 1 and event_count("ke_stop", 1) == 1
  and stop_text(0):find("сдался в дуэли", 1, true) ~= nil and not duel_active_json()
report("duel_chat_dnf_surrenders", surrenderOk, stop_text(0))

setup({ 0, 1 })
reset_logs()
to_duel_racing(0, 1)
ke_onPlayerDisconnect(1)
local dcOk = event_count("ke_stop", 0) == 1
  and stop_text(0):find("вышел с сервера", 1, true) ~= nil
  and not duel_active_json()
report("duel_disconnect_stops_duel", dcOk, stop_text(0))

setup({ 0, 1 })
reset_logs()
to_duel_racing(0, 1)
reset_logs()
advance(1201)
ke_onTick()
local timeoutOk = event_count("ke_stop", 0) == 1 and event_count("ke_stop", 1) == 1
  and stop_text(0):find("20 минут", 1, true) ~= nil
  and not chat_contains("ПОБЕДА")
  and not duel_active_json()
report("duel_timeout_20min_without_winner", timeoutOk, stop_text(0))

EXTRA_DUEL = function()
  local function find_event(name)
    local found = nil
    for _, ev in ipairs(events) do
      if ev.event == name then found = ev end
    end
    return found
  end
  setup({ 0, 1 })
  ke_onDuelChallenge(0, "1")
  reset_logs()
  write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
  advance(1)
  ke_onTick()
  reset_logs()
  ke_onChatMessage(0, "Player0", "/race")
  local firstPending = find_event("ke_pick_random_finish")
  local pendingShown = firstPending ~= nil
  reset_logs()
  ke_onDuelRespond(1, "0|1")
  local busyRejected = not duel_active_json()
    and event_count("ke_duel_invite", 1, "hide") == 0
    and (last_event_data("ke_duel_status", 1) or ""):find("error|", 1, true) ~= nil
    and chat_contains("выбирается")
  -- Clear the pending finish picker through NONE replies; the retained invite
  -- must still be acceptable afterwards.
  if firstPending then ke_onSendPos(firstPending.pid, "NONE") end
  local secondPending = find_event("ke_pick_random_finish")
  if secondPending and secondPending.pid ~= (firstPending and firstPending.pid) then
    ke_onSendPos(secondPending.pid, "NONE")
  end
  reset_logs()
  ke_onDuelRespond(1, "0|1")
  local acceptedLater = duel_active_json() and event_count("ke_duel_pick_route", 0) == 1
  report("duel_accept_pending_keeps_invite",
    pendingShown and busyRejected and acceptedLater,
    "pending=" .. tostring(pendingShown) .. " busy=" .. tostring(busyRejected)
      .. " later=" .. tostring(acceptedLater))

  -- A duel started after a finished race clears the previous standings rows.
  setup({ 0, 1 })
  ke_onChatMessage(0, "Player0", "/race")
  local seedPick = find_event("ke_pick_random_finish")
  if seedPick then
    ke_onSendPos(seedPick.pid, "10.00|20.00|0.00|Seed finish")
  end
  local seedStart = find_event("ke_pick_random_start")
  if seedStart then
    ke_onSendStart(seedStart.pid, "10.00|20.00|0.00|0.000|1.000|1500")
  end
  run_ticks(8)
  advance(6)
  ke_onArrived(0, "")
  advance(1)
  ke_onArrived(1, "")
  local raceFinished = state_phase() == "finished"
  reset_logs()
  accept_duel(0, 1)
  local clearData = last_event_data("ke_standings", -1)
  local clearParts = {}
  if clearData then
    for token in (clearData .. "|"):gmatch("([^|]*)|") do
      clearParts[#clearParts + 1] = token
    end
  end
  report("duel_standings_clear_on_duel_start",
    raceFinished and clearData ~= nil and #clearParts == 4
      and clearData:find(";", 1, true) == nil
      and event_count("ke_standings", -1, clearData or "") >= 1,
    "finished=" .. tostring(raceFinished) .. " phase=" .. state_phase()
      .. " data=" .. tostring(clearData))

  -- Stale picker seq is ignored silently; a legacy reply without seq works.
  setup({ 0, 1 })
  accept_duel(0, 1)
  local pickData = last_event_data("ke_duel_pick_route", 0) or ""
  local pickSeq = tonumber(pickData:match("^seq=(%d+)$"))
  reset_logs()
  ke_onDuelFinish(0, valid_route() .. "|seq=" .. tostring((pickSeq or 10) - 1))
  local staleIgnored = pickSeq ~= nil and duel_active_json()
    and event_count("ke_prepare") == 0 and event_count("ke_stop") == 0
    and #sent == 0
  ke_onDuelFinish(0, valid_route())
  local legacyAccepted = duel_active_json() and event_count("ke_prepare", 0) == 1
    and event_count("ke_prepare", 1) == 1
  report("duel_pick_route_seq_stale_ignored",
    staleIgnored and legacyAccepted,
    "pick=" .. pickData .. " stale=" .. tostring(staleIgnored)
      .. " legacy=" .. tostring(legacyAccepted) .. " sent=" .. table.concat(sent, " | "))

  -- NONE with the matching seq is accepted and stops the duel.
  setup({ 0, 1 })
  accept_duel(0, 1)
  pickData = last_event_data("ke_duel_pick_route", 0) or ""
  pickSeq = tonumber(pickData:match("^seq=(%d+)$"))
  reset_logs()
  ke_onDuelFinish(0, "NONE|seq=" .. tostring(pickSeq))
  report("duel_pick_route_none_seq_accepted",
    pickSeq ~= nil and not duel_active_json()
      and stop_text(0):find("Не удалось найти ровную прямую дорогу", 1, true) ~= nil
      and event_count("ke_prepare") == 0,
    "pick=" .. pickData .. " active=" .. tostring(duel_active_json())
      .. " stop=" .. stop_text(0))
end
EXTRA_DUEL()
EXTRA_DUEL = nil

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
