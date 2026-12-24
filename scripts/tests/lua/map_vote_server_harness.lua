-- Loads the real server plugin with a mock BeamMP API and exercises the
-- player-proposed map change vote (HUD protocol + runtime/map_request.json)
-- without a game client. Run from a temporary directory that contains
-- Resources/Server/KunetskaEvents/{main.lua,admins.txt,
-- finish_point.txt,settings.txt} and an empty runtime/ directory.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local online = { [1] = "Player1" }
local names = { [1] = "Player1", [2] = "Player2" }
local sent = {}
local events = {}
local registered = {}

MP = {
  RegisterEvent = function(ev, fn) registered[ev] = fn end,
  CreateEventTimer = function() end,
  GetPlayers = function() return online end,
  GetPlayerCount = function()
    local n = 0
    for _ in pairs(online) do n = n + 1 end
    return n
  end,
  GetPlayerName = function(pid) return names[pid] or ("Player" .. tostring(pid)) end,
  SendChatMessage = function(pid, msg) sent[#sent + 1] = { pid = pid, msg = tostring(msg) } end,
  TriggerClientEvent = function(pid, event, data) events[#events + 1] = { pid = pid, event = event, data = data } end,
  GetPlayerIdentifiers = function(pid) return { beammp = "111111", ip = "" } end,
  GetPlayerVehicles = function() return {} end,
  GetPositionRaw = function() return nil end,
  IsPlayerGuest = function() return false end,
  IsPlayerConnected = function(pid) return online[pid] ~= nil end,
}
Util = {
  JsonDecode = function(raw)
    if type(raw) ~= "string" or not raw:find('"configs"', 1, true) then
      return false, "no json"
    end
    return { configs = {
      { id = "builtin:sprint", name = "Спринт", name_en = "Sprint", format = "sprint",
        builtin = true, summary = "Гонка до финиша", summary_en = "Point-to-point" },
    } }
  end,
}
print = function() end

-- Never read, move or delete a real server's legacy files during this test.
local real_open, real_rename = io.open, os.rename
io.open = function(path, ...)
  if path:match("^/tmp/kunetska_") then return nil end
  return real_open(path, ...)
end
os.rename = function(source, target)
  if source:match("^/tmp/kunetska_") then return nil end
  -- POSIX rename() replaces the target; Windows rename() does not. The live
  -- server is Linux, so emulate overwrite semantics for atomic JSON writes.
  os.remove(target)
  return real_rename(source, target)
end
dofile("Resources/Server/KunetskaEvents/main.lua")
local runtime = "Resources/Server/KunetskaEvents/runtime/"
do
  local f = assert(real_open(runtime .. "race_configs.json", "w"))
  f:write('{"configs":[{"id":"builtin:sprint","name":"Спринт","name_en":"Sprint","format":"sprint","builtin":true,"summary":"Гонка до финиша","summary_en":"Point-to-point"}]}')
  f:close()
end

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

local function clearEvents() events = {} end
local function clearSent() sent = {} end

local function eventCount(name, pid)
  local n = 0
  for _, e in ipairs(events) do
    if e.event == name and (pid == nil or e.pid == pid) then n = n + 1 end
  end
  return n
end

local function lastEvent(name, pid)
  for i = #events, 1, -1 do
    local e = events[i]
    if e.event == name and (pid == nil or e.pid == pid) then return e end
  end
  return nil
end

local function chatAny(needle, pid)
  for _, e in ipairs(sent) do
    if (pid == nil or e.pid == pid) and e.msg:find(needle, 1, true) then return true end
  end
  return false
end

local function readRuntime(name)
  local f = io.open(runtime .. name, "r")
  if not f then return nil end
  local data = f:read("*all")
  f:close()
  return data
end

local function writeRuntime(name, content, mode)
  local f = assert(io.open(runtime .. name, mode or "w"))
  f:write(content)
  f:close()
end

local function removeRequest()
  os.remove(runtime .. "map_request.json")
end

local function removeResult()
  os.remove(runtime .. "map_request_result.json")
end

local function writeResult(id, created, status, reason, mapPath)
  writeRuntime("map_request_result.json", string.format(
    '{"id":"%s","status":"%s","reason":"%s","map":"%s","created":%d}',
    tostring(id or ""), tostring(status or ""), tostring(reason or ""),
    tostring(mapPath or ""), tonumber(created) or 0))
end

local function requestFields(req)
  local id = req and req:match('"id":"([^"]+)"') or ""
  local created = req and tonumber(req:match('"created":(%d+)')) or 0
  return id, created
end

local function optionsFile()
  writeRuntime("map_options.txt",
    "CURRENT|/levels/currentmap/info.json|Current Map\n"
    .. "MAP|/levels/west_coast/info.json|West Coast USA|race\n"
    .. "MAP|/levels/gridmap_v2/info.json|Gridmap v2|drift\n"
    .. "MAP|../levels/escape/info.json|Bad|race\n"
    .. "MAP|/levels/bad..path/info.json|BadDotDot|race\n"
    .. "MAP|/levels/extra/info.json|Name|type|extra\n")
end

local function appendItaly()
  writeRuntime("map_options.txt", "MAP|/levels/italy/info.json|Italy|race\n", "a")
end

local optionsBase = "current|/levels/currentmap/info.json|Current Map"
  .. "~/levels/west_coast/info.json|West Coast USA|race"
  .. "~/levels/gridmap_v2/info.json|Gridmap v2|drift"

-- A. Options file protocol -------------------------------------------------
clearEvents()
local okOpt, errOpt = pcall(ke_onMapOptionsReq, 1, "")
local missingEv = lastEvent("ke_map_options", 1)
report("options_missing_no_crash",
  okOpt and missingEv ~= nil and missingEv.data == "current||",
  string.format("err=%s data=%s", tostring(errOpt), tostring(missingEv and missingEv.data)))

optionsFile()
clearEvents()
ke_onMapOptionsReq(1, "")
local optEv = lastEvent("ke_map_options", 1)
report("options_payload_filtered",
  optEv ~= nil and optEv.data == optionsBase,
  tostring(optEv and optEv.data))

appendItaly()
local optionsWithItaly = optionsBase .. "~/levels/italy/info.json|Italy|race"
clearEvents()
ke_onMapOptionsReq(2, "")
optEv = lastEvent("ke_map_options", 2)
report("options_refresh_fresh",
  optEv ~= nil and optEv.data == optionsWithItaly,
  tostring(optEv and optEv.data))

-- B. Rejections: path, rate limit, current map, unknown, race proposal ----
online = { [1] = "Player1", [2] = "Player2" }
removeRequest()

clearEvents(); clearSent()
ke_propose_map(1, "bogus/path")
report("propose_invalid_path_rejected",
  not mapVoteState().active and chatAny("недоступна") and eventCount("ke_map_proposal") == 0,
  "active=" .. tostring(mapVoteState().active))

clearEvents(); clearSent()
ke_propose_map(1, "/levels/west_coast/info.json")
report("propose_rate_limited",
  not mapVoteState().active and chatAny("Не так часто") and eventCount("ke_map_proposal") == 0)

advance(11)
clearEvents(); clearSent()
ke_propose_map(1, "/levels/currentmap/info.json")
report("propose_current_rejected",
  not mapVoteState().active and chatAny("уже загружена") and eventCount("ke_map_proposal") == 0)

advance(11)
clearEvents(); clearSent()
ke_propose_map(1, "/levels/unknown/info.json")
report("propose_unknown_rejected",
  not mapVoteState().active and chatAny("недоступна") and eventCount("ke_map_proposal") == 0)

advance(11)
clearEvents(); clearSent()
ke_propose_map(1, "/levels/bad..path/info.json")
report("propose_bad_path_rejected",
  not mapVoteState().active and chatAny("недоступна") and eventCount("ke_map_proposal") == 0)

advance(11)
clearEvents(); clearSent()
ke_propose_race(1, "")
local raceShow = lastEvent("ke_race_proposal")
report("race_proposal_started_for_conflict",
  raceShow ~= nil and raceShow.pid == -1 and tostring(raceShow.data):match("^show|") ~= nil,
  tostring(raceShow and raceShow.data))

clearEvents(); clearSent()
ke_propose_map(1, "/levels/west_coast/info.json")
report("propose_blocked_by_race_proposal",
  not mapVoteState().active and chatAny("голосование за заезд") and eventCount("ke_map_proposal") == 0)

advance(21)
clearEvents()
ke_onTick()
local raceHidden = false
for _, e in ipairs(events) do
  if e.event == "ke_race_proposal" and e.data == "hide" then raceHidden = true end
end
report("race_proposal_timeout_closed", raceHidden)

-- C. Event start cancels a running map vote; race phase rejects proposals --
advance(11)
clearEvents(); clearSent()
ke_propose_map(1, "/levels/west_coast/info.json")
report("cancel_setup_vote_active",
  mapVoteState().active and eventCount("ke_map_proposal", -1) == 1,
  tostring(mapVoteState().active))

clearEvents(); clearSent()
ke_onChatMessage(1, "Player1", "/race")
local raceEventsBefore = {}
for _, e in ipairs(events) do raceEventsBefore[#raceEventsBefore + 1] = tostring(e.event) .. ":" .. tostring(e.pid) end
local startOk, startErr = pcall(ke_onSendStart, 1, "NONE")
for _ = 1, 2 do
  local pick = lastEvent("ke_pick_random_start")
  local phaseNow = (readRuntime("state.json") or ""):match('"phase":"([^"]*)"')
  if not pick or phaseNow == "countdown" or phaseNow == "racing" then break end
  pcall(ke_onSendStart, pick.pid, "NONE")
end
local beforeTickState = readRuntime("state.json") or ""
ke_onTick()
local afterTickState = readRuntime("state.json") or ""
local raceChat = {}
for _, e in ipairs(sent) do raceChat[#raceChat + 1] = tostring(e.msg) end
local cancelHide = lastEvent("ke_map_proposal", -1)
local stateJson = readRuntime("state.json") or ""
local racePhase = stateJson:find('"phase":"countdown"', 1, true) ~= nil
  or stateJson:find('"phase":"racing"', 1, true) ~= nil
report("race_start_cancels_map_vote",
  not mapVoteState().active and cancelHide ~= nil and cancelHide.data == "hide"
    and chatAny("отменено") and readRuntime("map_request.json") == nil,
  string.format("active=%s hide=%s stateHasRace=%s",
    tostring(mapVoteState().active), tostring(cancelHide and cancelHide.data),
    tostring(racePhase)))
report("race_phase_reached", racePhase,
  "before=" .. tostring(beforeTickState:match('"phase":"([^"]*)"'))
    .. " after=" .. tostring(afterTickState:match('"phase":"([^"]*)"'))
    .. " startOk=" .. tostring(startOk) .. " startErr=" .. tostring(startErr)
    .. " events=" .. table.concat(raceEventsBefore, ",")
    .. " chatCount=" .. tostring(#raceChat))
removeRequest()

clearEvents(); clearSent()
ke_propose_map(2, "/levels/gridmap_v2/info.json")
report("propose_during_race_rejected",
  not mapVoteState().active and chatAny("только между заездами")
    and eventCount("ke_map_proposal") == 0)

clearSent()
ke_onChatMessage(1, "Player1", "/stoprace")
ke_onTick()

-- D. Two-player 100% agreement and runtime/map_request.json -----------------
advance(61)
online = { [1] = "Player1", [2] = "Player2" }
removeRequest()
clearEvents(); clearSent()
ke_propose_map(2, "/levels/west_coast/info.json")
local mv = mapVoteState()
local startShow = lastEvent("ke_map_proposal", -1)
report("vote_started_2p",
  mv.active and startShow ~= nil
    and startShow.data == "show|Player2|30|0|0|2|/levels/west_coast/info.json|West Coast USA"
    and chatAny("Player2") and chatAny("West Coast USA"),
  tostring(startShow and startShow.data))

clearEvents()
ke_onMapVoteStateReq(1, "")
local stateShow = lastEvent("ke_map_proposal", 1)
report("state_req_active_show",
  stateShow ~= nil and stateShow.data == "show|Player2|30|0|0|2|/levels/west_coast/info.json|West Coast USA",
  tostring(stateShow and stateShow.data))

clearEvents(); clearSent()
ke_vote_map(1, "1")
local oneShow = lastEvent("ke_map_proposal", -1)
report("vote_1of2_stays_active",
  mv.active and readRuntime("map_request.json") == nil and oneShow ~= nil
    and oneShow.data == "show|Player2|30|1|0|2|/levels/west_coast/info.json|West Coast USA",
  tostring(oneShow and oneShow.data))

clearEvents(); clearSent()
ke_vote_map(2, "yes")
local successHide = lastEvent("ke_map_proposal", -1)
local req = readRuntime("map_request.json")
local fieldsOk = req ~= nil
  and req:find('"map":"/levels/west_coast/info.json"', 1, true) ~= nil
  and req:find('"name":"West Coast USA"', 1, true) ~= nil
  and req:find('"proposer":"Player2"', 1, true) ~= nil
  and req:find('"yes":2', 1, true) ~= nil
  and req:find('"total":2', 1, true) ~= nil
  and req:find('"created":' .. tostring(fake_now), 1, true) ~= nil
  and req:match('"id":"%d+%-%d+"') ~= nil
report("vote_2of2_succeeds_with_request",
  not mv.active and successHide ~= nil and successHide.data == "hide" and fieldsOk,
  tostring(req))
report("vote_2of2_chat_waits_for_dashboard",
  chatAny("Голосование принято") and chatAny("West Coast USA")
    and not chatAny("Все согласились") and not chatAny("Карта меняется"),
  tostring(req))

local reqId, reqCreated = requestFields(req)
clearEvents(); clearSent()
ke_propose_map(1, "/levels/gridmap_v2/info.json")
report("pending_blocks_new_vote",
  not mapVoteCanStart() and chatAny("подтверждается панелью")
    and eventCount("ke_map_proposal") == 0)

clearEvents(); clearSent()
writeResult("999999-1", reqCreated, "changed", "", "/levels/west_coast/info.json")
ke_onTick()
report("pending_ignores_mismatched_id",
  not chatAny("Все согласились") and not mapVoteCanStart())

clearEvents(); clearSent()
writeResult(reqId, reqCreated - 1, "changed", "", "/levels/west_coast/info.json")
ke_onTick()
report("pending_ignores_mismatched_created",
  not chatAny("Все согласились") and not mapVoteCanStart())

writeResult(reqId, reqCreated, "changed", "", "/levels/west_coast/info.json")
clearEvents(); clearSent()
ke_onTick()
report("success_chat_all_agreed",
  chatAny("Все согласились") and chatAny("West Coast USA")
    and not chatAny("не применена") and not chatAny("не подтвердила"))
report("pending_cleared_after_result", mapVoteCanStart())

clearEvents()
ke_onMapVoteStateReq(2, "")
local idleHide = lastEvent("ke_map_proposal", 2)
report("state_req_idle_hide", idleHide ~= nil and idleHide.data == "hide",
  tostring(idleHide and idleHide.data))

advance(11)
clearEvents(); clearSent()
ke_propose_map(1, "/levels/gridmap_v2/info.json")
report("propose_cooldown_after_success",
  not mv.active and chatAny("будет доступно через") and eventCount("ke_map_proposal") == 0)

-- E. Single player 1/1 passes after their own Yes ---------------------------
advance(61)
online = { [1] = "Player1" }
removeRequest()
clearEvents(); clearSent()
ke_propose_map(1, "/levels/gridmap_v2/info.json")
local onePShow = lastEvent("ke_map_proposal", -1)
report("vote_started_1p",
  mv.active and onePShow ~= nil
    and onePShow.data == "show|Player1|30|0|0|1|/levels/gridmap_v2/info.json|Gridmap v2",
  tostring(onePShow and onePShow.data))

clearEvents(); clearSent()
ke_vote_map(1, "1")
req = readRuntime("map_request.json")
report("vote_1p_succeeds",
  not mv.active and req ~= nil
    and req:find('"name":"Gridmap v2"', 1, true) ~= nil
    and req:find('"yes":1', 1, true) ~= nil
    and req:find('"total":1', 1, true) ~= nil,
  tostring(req))
report("vote_1p_chat_waits_for_dashboard",
  chatAny("Голосование принято") and not chatAny("Все согласились"))
local eId, eCreated = requestFields(req)
writeResult(eId, eCreated, "changed", "", "/levels/gridmap_v2/info.json")
clearEvents(); clearSent()
ke_onTick()
report("vote_1p_success_after_ack",
  chatAny("Все согласились") and chatAny("Gridmap v2") and mapVoteCanStart())

-- F. No blocks; changing No -> Yes can finish the vote ----------------------
advance(61)
online = { [1] = "Player1", [2] = "Player2" }
removeRequest()
clearEvents(); clearSent()
ke_propose_map(2, "/levels/italy/info.json")
report("vote_italy_started", mv.active)

clearEvents(); clearSent()
ke_vote_map(1, "no")
local noShow = lastEvent("ke_map_proposal", -1)
report("vote_no_blocks",
  mv.active and readRuntime("map_request.json") == nil and noShow ~= nil
    and noShow.data == "show|Player2|30|0|1|2|/levels/italy/info.json|Italy",
  tostring(noShow and noShow.data))

clearEvents(); clearSent()
ke_vote_map(2, "yes")
local mixedShow = lastEvent("ke_map_proposal", -1)
report("vote_mixed_stays_active",
  mv.active and readRuntime("map_request.json") == nil and mixedShow ~= nil
    and mixedShow.data == "show|Player2|30|1|1|2|/levels/italy/info.json|Italy",
  tostring(mixedShow and mixedShow.data))

clearEvents(); clearSent()
ke_vote_map(1, "true")
req = readRuntime("map_request.json")
report("vote_change_no_to_yes_succeeds",
  not mv.active and req ~= nil
    and req:find('"name":"Italy"', 1, true) ~= nil
    and req:find('"yes":2', 1, true) ~= nil
    and req:find('"total":2', 1, true) ~= nil,
  tostring(req))
local fId, fCreated = requestFields(req)
writeResult(fId, fCreated, "changed", "", "/levels/italy/info.json")
clearEvents(); clearSent()
ke_onTick()
report("vote_change_ack_changes",
  chatAny("Все согласились") and chatAny("Italy") and mapVoteCanStart())

-- G. Timeout closes with hide, Yes/No totals and a 60s cooldown -------------
advance(61)
online = { [1] = "Player1", [2] = "Player2" }
removeRequest()
clearEvents(); clearSent()
ke_propose_map(1, "/levels/west_coast/info.json")
report("timeout_vote_started", mv.active)

clearEvents(); clearSent()
ke_vote_map(2, "1")
report("timeout_partial_yes_stays_active", mv.active)

advance(31)
clearEvents(); clearSent()
ke_onTick()
local timeoutHide = lastEvent("ke_map_proposal", -1)
report("timeout_closes_with_hide",
  not mv.active and timeoutHide ~= nil and timeoutHide.data == "hide"
    and readRuntime("map_request.json") == nil,
  tostring(timeoutHide and timeoutHide.data))
report("timeout_chat_has_totals",
  chatAny("не прошло") and chatAny("Да: 1, Нет: 0"))

clearEvents(); clearSent()
ke_propose_map(2, "/levels/italy/info.json")
report("propose_cooldown_after_timeout",
  not mv.active and chatAny("будет доступно через") and eventCount("ke_map_proposal") == 0)

-- H. Join during vote increases online; late join gets state; race blocked --
advance(61)
online = { [1] = "Player1" }
removeRequest()
clearEvents(); clearSent()
ke_propose_map(1, "/levels/west_coast/info.json")
report("join_vote_started_1p", mv.active)

clearEvents()
ke_onMapVoteStateReq(2, "")
local lateShow = lastEvent("ke_map_proposal", 2)
report("late_join_state_req_show",
  lateShow ~= nil
    and lateShow.data == "show|Player1|30|0|0|1|/levels/west_coast/info.json|West Coast USA",
  tostring(lateShow and lateShow.data))

online[2] = "Player2"
clearEvents(); clearSent()
local okJoin, errJoin = pcall(ke_onPlayerJoin, 2)
local joinOpt, joinShow = nil, nil
for _, e in ipairs(events) do
  if e.event == "ke_map_options" and e.pid == 2 then joinOpt = e end
  if e.event == "ke_map_proposal" and e.pid == -1 then joinShow = e end
end
report("join_sends_options_and_show",
  okJoin and joinOpt ~= nil and joinOpt.data == optionsWithItaly
    and joinShow ~= nil
    and joinShow.data == "show|Player1|30|0|0|2|/levels/west_coast/info.json|West Coast USA",
  string.format("err=%s opt=%s show=%s", tostring(errJoin),
    tostring(joinOpt and joinOpt.data), tostring(joinShow and joinShow.data)))

clearEvents(); clearSent()
ke_propose_race(2, "")
report("race_proposal_blocked_by_map_vote",
  chatAny("голосование за смену карты") and eventCount("ke_race_proposal") == 0)

clearEvents(); clearSent()
ke_propose_map(2, "/levels/italy/info.json")
report("second_map_proposal_rejected_while_active",
  chatAny("Уже идёт голосование за смену карты") and eventCount("ke_map_proposal") == 0)

clearEvents(); clearSent()
ke_vote_map(1, "1")
local joinVoteShow = lastEvent("ke_map_proposal", -1)
report("join_requires_new_player_vote",
  mv.active and joinVoteShow ~= nil
    and joinVoteShow.data == "show|Player1|30|1|0|2|/levels/west_coast/info.json|West Coast USA",
  tostring(joinVoteShow and joinVoteShow.data))

clearEvents(); clearSent()
ke_vote_map(2, "1")
req = readRuntime("map_request.json")
report("join_second_yes_succeeds",
  not mv.active and req ~= nil and req:find('"yes":2', 1, true) ~= nil
    and req:find('"total":2', 1, true) ~= nil,
  tostring(req))
local hId, hCreated = requestFields(req)
writeResult(hId, hCreated, "changed", "", "/levels/west_coast/info.json")
clearEvents(); clearSent()
ke_onTick()
report("join_second_yes_ack",
  chatAny("Все согласились") and mapVoteCanStart())

-- I. Disconnect of a non-voting player can complete 100% Yes ----------------
advance(61)
online = { [1] = "Player1", [2] = "Player2" }
removeRequest()
clearEvents(); clearSent()
ke_propose_map(1, "/levels/italy/info.json")
report("disconnect_success_vote_started", mv.active)

clearEvents(); clearSent()
ke_vote_map(1, "1")
report("disconnect_success_one_yes_pending", mv.active)

online[2] = nil
clearEvents(); clearSent()
local okDisc, errDisc = pcall(ke_onPlayerDisconnect, 2)
req = readRuntime("map_request.json")
local discHide = lastEvent("ke_map_proposal", -1)
report("disconnect_remaining_all_yes_succeeds",
  okDisc and not mv.active and discHide ~= nil and discHide.data == "hide"
    and req ~= nil and req:find('"name":"Italy"', 1, true) ~= nil
    and req:find('"yes":1', 1, true) ~= nil and req:find('"total":1', 1, true) ~= nil,
  string.format("err=%s req=%s", tostring(errDisc), tostring(req)))
local iId, iCreated = requestFields(req)
writeResult(iId, iCreated, "changed", "", "/levels/italy/info.json")
clearEvents(); clearSent()
ke_onTick()
report("disconnect_success_ack",
  chatAny("Все согласились") and mapVoteCanStart())

-- J. Last player leaving cancels the vote and hides the HUD ----------------
advance(61)
online = { [1] = "Player1" }
removeRequest()
clearEvents(); clearSent()
ke_propose_map(1, "/levels/west_coast/info.json")
report("last_player_vote_started", mv.active)

online = {}
clearEvents(); clearSent()
local okLast, errLast = pcall(ke_onPlayerDisconnect, 1)
local zeroHide = lastEvent("ke_map_proposal", -1)
report("disconnect_last_player_closes",
  okLast and not mv.active and zeroHide ~= nil and zeroHide.data == "hide"
    and readRuntime("map_request.json") == nil and chatAny("нет игроков"),
  string.format("err=%s", tostring(errLast)))

-- K. Disconnect removes a No vote and refreshes the show payload ------------
advance(61)
online = { [1] = "Player1", [2] = "Player2" }
removeRequest()
clearEvents(); clearSent()
ke_propose_map(2, "/levels/gridmap_v2/info.json")
report("disconnect_no_vote_started", mv.active)

clearEvents(); clearSent()
ke_vote_map(1, "0")
report("disconnect_no_vote_recorded", mv.active)

online[1] = nil
clearEvents(); clearSent()
local okNoDisc, errNoDisc = pcall(ke_onPlayerDisconnect, 1)
local afterRemoveShow = lastEvent("ke_map_proposal", -1)
report("disconnect_removes_vote_updates_show",
  okNoDisc and mv.active and afterRemoveShow ~= nil
    and afterRemoveShow.data == "show|Player2|30|0|0|1|/levels/gridmap_v2/info.json|Gridmap v2",
  string.format("err=%s show=%s", tostring(errNoDisc),
    tostring(afterRemoveShow and afterRemoveShow.data)))

clearEvents(); clearSent()
ke_vote_map(2, "1")
req = readRuntime("map_request.json")
report("disconnect_no_voter_then_yes_succeeds",
  not mv.active and req ~= nil
    and req:find('"name":"Gridmap v2"', 1, true) ~= nil
    and req:find('"yes":1', 1, true) ~= nil
    and req:find('"total":1', 1, true) ~= nil,
  tostring(req))
local kId, kCreated = requestFields(req)
writeResult(kId, kCreated, "changed", "", "/levels/gridmap_v2/info.json")
clearEvents(); clearSent()
ke_onTick()
report("disconnect_no_voter_ack",
  chatAny("Все согласились") and mapVoteCanStart())

-- L. Rejected result: no success message, pending is released ---------------
advance(61)
online = { [1] = "Player1", [2] = "Player2" }
removeRequest(); removeResult()
clearEvents(); clearSent()
ke_propose_map(1, "/levels/west_coast/info.json")
report("reject_vote_started", mv.active)

ke_vote_map(1, "1")
clearEvents(); clearSent()
ke_vote_map(2, "1")
req = readRuntime("map_request.json")
report("reject_request_pending",
  req ~= nil and not mv.active and not mapVoteCanStart()
    and chatAny("Голосование принято") and not chatAny("Все согласились"),
  tostring(req))
local lId, lCreated = requestFields(req)
writeResult(lId, lCreated, "rejected", "unknown_map", "/levels/west_coast/info.json")
clearEvents(); clearSent()
ke_onTick()
report("rejected_result_no_success",
  chatAny("не применена") and chatAny("карта недоступна")
    and not chatAny("Все согласились") and not chatAny("Карта меняется")
    and mapVoteCanStart())

-- M. Pending timeout: no success message, pending is released --------------
advance(61)
online = { [1] = "Player1", [2] = "Player2" }
removeRequest(); removeResult()
clearEvents(); clearSent()
ke_propose_map(1, "/levels/italy/info.json")
ke_vote_map(1, "1")
clearEvents(); clearSent()
ke_vote_map(2, "1")
req = readRuntime("map_request.json")
report("pending_timeout_requested",
  req ~= nil and not mv.active and not mapVoteCanStart(), tostring(req))
advance(16)
clearEvents(); clearSent()
ke_onTick()
report("pending_timeout_no_success",
  chatAny("не подтвердила") and chatAny("отменён")
    and not chatAny("Все согласились") and not chatAny("Карта меняется")
    and mapVoteCanStart())

-- N. Skipped (same_map) result: says already active, not a false success ---
advance(61)
online = { [1] = "Player1", [2] = "Player2" }
removeRequest(); removeResult()
clearEvents(); clearSent()
ke_propose_map(1, "/levels/west_coast/info.json")
ke_vote_map(1, "1")
clearEvents(); clearSent()
ke_vote_map(2, "1")
req = readRuntime("map_request.json")
local nId, nCreated = requestFields(req)
writeResult(nId, nCreated, "skipped", "same_map", "/levels/west_coast/info.json")
clearEvents(); clearSent()
ke_onTick()
report("skipped_result_no_success",
  chatAny("уже активна") and not chatAny("Все согласились")
    and not chatAny("Карта меняется") and mapVoteCanStart())

-- O. CLEAR_FINISH (map change) releases a pending request -------------------
advance(61)
online = { [1] = "Player1", [2] = "Player2" }
removeRequest(); removeResult()
clearEvents(); clearSent()
ke_propose_map(1, "/levels/west_coast/info.json")
ke_vote_map(1, "1")
clearEvents(); clearSent()
ke_vote_map(2, "1")
req = readRuntime("map_request.json")
report("clear_finish_pending_started",
  req ~= nil and not mv.active and not mapVoteCanStart(), tostring(req))
writeRuntime("cmd.txt", "CLEAR_FINISH\n")
clearEvents(); clearSent()
ke_onTick()
report("clear_finish_clears_pending",
  mapVoteCanStart() and not chatAny("Все согласились"),
  "canStart=" .. tostring(mapVoteCanStart()))

results_text = table.concat(lines, "\n")
results_fail = failures
