-- P2-Server regression harness: DNF vs DQ results, random finish picker
-- retry, picker payload validation, removed potato commands during
-- heat_final intermission, auth roles/identifiers, countdown selection lock.
-- Run from a temporary directory with Resources/Server/KunetskaEvents/
-- {main.lua,admins.txt,finish_point.txt,active_pool.txt,settings.txt} and a
-- writable runtime/ directory.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local sent = {}
local events = {}
local players = {}
local vehicles = {}
local identities = {
  [0] = { beammp = "111111", ip = "10.0.0.1" },
  [1] = { beammp = "222222", ip = "10.0.0.2" },
  [2] = { beammp = "333333", ip = "10.0.0.3" },
  [3] = { beammp = "444444", ip = "10.0.0.4" },
}
local moderationDecoded = nil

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
  JsonDecode = function(text)
    if moderationDecoded then return moderationDecoded end
    return nil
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
local function events_text() return read_file(runtime .. "events.ndjson") end
local function state_phase() return state_text():match('"phase":"([^"]+)"') or "" end

local function participant_blob()
  return state_text():match('"participants":%[(.-)%],"finish_order"') or ""
end
local function participant_count()
  local n = 0
  for _ in participant_blob():gmatch('"pid":%d+') do n = n + 1 end
  return n
end
local function has_participant(pid)
  return participant_blob():find('"pid":' .. tostring(pid) .. ',', 1, true) ~= nil
end

local function part_text(pid)
  return state_text():match('"pid":' .. tostring(pid) .. ',"name":"[^"]*"[^}]*') or ""
end
local function part_bool(pid, key)
  local segment = part_text(pid)
  return segment:match('"' .. key .. '":(%a+)') == "true"
end

local function finish_block()
  return state_text():match('"finish":(%b{})') or ""
end
local function finish_label()
  return finish_block():match('"label":"([^"]*)"') or ""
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

local function chat_count(needle)
  local n = 0
  for _, msg in ipairs(sent) do
    if msg:find(needle, 1, true) then n = n + 1 end
  end
  return n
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

local function last_event(name, pid)
  local found = nil
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid) then found = ev end
  end
  return found
end

local function last_line(kind)
  local found = ""
  for line in events_text():gmatch("[^\n]+") do
    if line:find('"type":"' .. kind .. '"', 1, true) then found = line end
  end
  return found
end

local function result_fragment(line, pid)
  local needle = '"pid":' .. tostring(pid) .. ',"name":"'
  local pos = line:find(needle, 1, true)
  if not pos then return "" end
  local start = pos
  while start > 1 and line:sub(start - 1, start - 1) ~= "{" do start = start - 1 end
  local finish = line:find("}", pos, true) or #line
  return line:sub(start, finish)
end

local function prepare_field(pid, index)
  local data = last_event_data("ke_prepare", pid)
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

local function write_settings(opts)
  opts = opts or {}
  local repair = opts.repair_mode or "disq"
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=" .. (repair == "allow" and "1" or "0") .. "\n"
    .. "repair_mode=" .. repair .. "\n"
    .. "race_format=" .. (opts.format or "sprint") .. "\n"
    .. "random_start=" .. (opts.random_start and "1" or "0") .. "\n"
    .. "bomzh_filter=0\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=" .. tostring(opts.countdown_sec or 3) .. "\n"
    .. "finish_timeout=30\n"
    .. "checkpoints_enabled=" .. (opts.checkpoints and "1" or "0") .. "\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=off\n"
    .. "balance_enabled=0\n"
    .. "reset_limit=" .. tostring(opts.reset_limit or 2) .. "\n"
    .. "finish_radius=15\n"
    .. "sabotage_target=top_self\n"
    .. "cut_mode=" .. (opts.cut_mode or "off") .. "\n"
    .. "cut_penalty_sec=10\n"
    .. "cut_limit=3\n"
    .. "drag_mode=off\n"
    .. "drag_penalty_sec=20\n"
    .. "drag_limit=3\n"
  )
  f:close()
end

local function write_pool(content)
  local f = assert(io.open("Resources/Server/KunetskaEvents/active_pool.txt", "w"))
  f:write(content)
  f:close()
end

local function run_ticks(count)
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

local function to_racing(maxTicks)
  for _ = 1, maxTicks or 40 do
    if state_phase() == "racing" then return true end
    advance(1)
    ke_onTick()
  end
  return state_phase() == "racing"
end

local function stop_race()
  send_cmd("STOP_RACE")
end

local function prepare_race(ids, opts)
  stop_race()
  set_world(ids)
  write_settings(opts)
  write_pool("covet|Ibishu Covet|base_a\n")
  send_cmd("SET_RACE_FORMAT|" .. ((opts and opts.format) or "sprint"))
  send_cmd("SET_RANDOM_START|" .. ((opts and opts.random_start) and "1" or "0"))
  reset_logs()
end

local function begin_race(ids, opts, command)
  prepare_race(ids, opts)
  ke_onChatMessage(0, players[0] or "Player0", command or "/race")
end

local function arrive(pid, seconds)
  advance(seconds or 1)
  ke_onArrived(pid, "")
end

-- ---------------------------------------------------------------------------
-- 1. DNF vs DQ in state and history events.
-- ---------------------------------------------------------------------------
begin_race({ 0, 1, 2 }, { format = "sprint", repair_mode = "disq" })
local dnfStarted = to_racing(40)
ke_onDnf(0, "engine|engine_boost")
send_cmd("DNF_PLAYER|1")
arrive(2, 6)
local dnfStateOk = dnfStarted and state_phase() == "finished"
  and part_bool(0, "disq") and part_bool(0, "dnf")
  and part_text(0):find('"dq_reason":"dnf"', 1, true) ~= nil
  and part_bool(1, "disq") and not part_bool(1, "dnf")
report("dnf_sets_flag_and_keeps_live_disq", dnfStateOk,
  string.format("phase=%s p0=%s p1=%s", state_phase(), part_text(0), part_text(1)))

local endLine = last_line("race_end")
local r0 = result_fragment(endLine, 0)
local r1 = result_fragment(endLine, 1)
local r2 = result_fragment(endLine, 2)
report("race_end_marks_dnf_and_dq_separately",
  r0:find('"dnf":true', 1, true) ~= nil and r0:find('"disq":false', 1, true) ~= nil
    and r1:find('"dnf":false', 1, true) ~= nil and r1:find('"disq":true', 1, true) ~= nil
    and r2:find('"dnf":false', 1, true) ~= nil and r2:find('"disq":false', 1, true) ~= nil,
  "end=" .. endLine)

local finishLine = last_line("race_finish")
report("race_finish_emits_dnf_false",
  finishLine:find('"pid":2,', 1, true) ~= nil
    and finishLine:find('"dnf":false', 1, true) ~= nil
    and finishLine:find('"disq":false', 1, true) ~= nil,
  "finish=" .. finishLine)

begin_race({ 0, 1 }, { format = "sprint" })
local chatDnfStarted = to_racing(40)
ke_onChatMessage(0, players[0] or "Player0", "/dnf")
report("chat_dnf_command_marks_dnf",
  chatDnfStarted and part_bool(0, "disq") and part_bool(0, "dnf")
    and part_text(0):find('"dq_reason":"dnf"', 1, true) ~= nil,
  part_text(0))
stop_race()

-- ---------------------------------------------------------------------------
-- 2. A race launch without a saved finish retries the random finish pick among
--    candidates, rejects a reply from a player who was not asked, and removed
--    finish/derby chat and console commands are ignored.
-- ---------------------------------------------------------------------------
stop_race()
set_world({ 0, 1 })
write_settings({ format = "sprint" })
write_pool("covet|Ibishu Covet|base_a\n")
send_cmd("CLEAR_FINISH")
reset_logs()
ke_onChatMessage(0, "Player0", "/race")
local baselineLabel = finish_label()
local firstPick = last_event("ke_pick_random_finish")
local firstPid = firstPick and firstPick.pid or -1
local firstAsked = firstPick ~= nil and event_count("ke_pick_random_finish") == 1
  and finish_label() == baselineLabel
run_ticks(5)
local secondPick = last_event("ke_pick_random_finish")
local secondPid = secondPick and secondPick.pid or -1
local secondAsked = secondPick ~= nil and secondPick.pid ~= firstPid
  and event_count("ke_pick_random_finish") == 2 and finish_label() == baselineLabel
report("random_finish_retries_next_candidate", firstAsked and secondAsked,
  string.format("first=%s second=%s pids=%s/%s label=%s", tostring(firstAsked),
    tostring(secondAsked), tostring(firstPid), tostring(secondPid), finish_label()))

reset_logs()
ke_onSendPos(firstPid, "777.00|888.00|999.00|Hacked")
local staleRejected = finish_label() == baselineLabel and not chat_contains("Hacked")
  and chat_contains("другой игрок")
reset_logs()
ke_onSendPos(secondPid, "10.00|20.00|30.00|Random Road")
local applied = finish_label() == "Random Road" and state_phase() == "idle"
  and event_count("ke_pick_random_start") == 1 and event_count("ke_prepare") == 0
report("random_finish_ignores_stale_reply", staleRejected, finish_label())
report("random_finish_sets_finish_and_launches", applied,
  string.format("label=%s phase=%s start=%d prepare=%d", finish_label(), state_phase(),
    event_count("ke_pick_random_start"), event_count("ke_prepare")))
stop_race()

set_world({ 0, 1 })
write_settings({ format = "sprint" })
send_cmd("CLEAR_FINISH")
reset_logs()
ke_onChatMessage(0, "Player0", "/race")
run_ticks(12)
local exhaustedOk = finish_label() == "" and state_phase() == "idle"
  and chat_contains("запуск отменён")
report("random_finish_exhausts_without_change", exhaustedOk,
  string.format("label=%s phase=%s chat=%s", finish_label(), state_phase(), table.concat(sent, " | ")))

stop_race()
set_world({ 0, 1 })
write_settings({ format = "sprint" })
send_cmd("CLEAR_FINISH")
reset_logs()
send_cmd("RANDOM_FINISH|auto|700|3200")
send_cmd("SET_FINISH|1|2|3|15")
ke_onChatMessage(0, "Player0", "/randomfinish")
ke_onChatMessage(0, "Player0", "/setfinish")
ke_onChatMessage(0, "Player0", "/rf")
ke_onChatMessage(0, "Player0", "/derby")
ke_onChatMessage(0, "Player0", "/roulette")
ke_onChatMessage(0, "Player0", "/randomderby")
local legacyIgnored = event_count("ke_pick_random_finish") == 0
  and event_count("ke_req_pos") == 0 and event_count("ke_prepare") == 0
  and state_phase() == "idle" and finish_label() == ""
report("removed_finish_commands_ignored", legacyIgnored,
  string.format("finishPicks=%d req=%d prepare=%d phase=%s", event_count("ke_pick_random_finish"),
    event_count("ke_req_pos"), event_count("ke_prepare"), state_phase()))

-- Seed a saved finish so /race goes straight to the start picker in section 3.
stop_race()
set_world({ 0, 1 })
write_settings({ format = "sprint", random_start = true })
write_pool("covet|Ibishu Covet|base_a\n")
send_cmd("CLEAR_FINISH")
reset_logs()
ke_onChatMessage(0, "Player0", "/race")
local seedPick = last_event("ke_pick_random_finish")
if seedPick then
  ke_onSendPos(seedPick.pid, "120.00|240.00|1.00|Seed Finish")
end
stop_race()

-- ---------------------------------------------------------------------------
-- 3. Picker payload validation (ke_onSendStart / ke_onSendPos).
-- ---------------------------------------------------------------------------
begin_race({ 0, 1 }, { format = "sprint", random_start = true }, "/race")
local pendingStartOk = event_count("ke_pick_random_start", 0) == 1
  and state_phase() == "idle"
ke_onSendStart(0, "100.00|200.00|30.00|0.000|1.000|0.000|1500")
local validStartOk = pendingStartOk
  and prepare_field(0, 11) == "1"
  and prepare_field(0, 12) == "100.00"
  and prepare_field(0, 13) == "200.00"
  and prepare_field(0, 14) == "30.00"
  and prepare_field(0, 15) == "0.000"
  and prepare_field(0, 16) == "1.000"
report("send_start_valid_payload_used", validStartOk,
  string.format("pending=%s has=%s x=%s y=%s z=%s dx=%s dy=%s", tostring(pendingStartOk),
    prepare_field(0, 11), prepare_field(0, 12), prepare_field(0, 13), prepare_field(0, 14),
    prepare_field(0, 15), prepare_field(0, 16)))
stop_race()

local badPayloads = {
  "nan|0|0|0|1|0|1000",
  "1e400|2|3|0|1|0|1000",
  "1|2|3|inf|1|0|1000",
  "1|2|3|0|1|0|0",
  "1|2|3|0|1|0|-5",
  "1|2|3|0|1|0|1e9",
  "1e7|2|3|0|1|0|100",
  "1|2|3|0|0|0|100",
  "1|2|3|0|1|nan|100",
}
local allBadFallback = true
local badDetail = ""
for _, payload in ipairs(badPayloads) do
  begin_race({ 0, 1 }, { format = "sprint", random_start = true }, "/race")
  local asked = event_count("ke_pick_random_start", 0) == 1
  ke_onSendStart(0, payload)
  if prepare_field(0, 11) == "" and event_count("ke_pick_random_start", 1) == 1 then
    ke_onSendStart(1, payload)
  end
  local hasStart = prepare_field(0, 11)
  if not asked or hasStart ~= "0" then
    allBadFallback = false
    badDetail = payload .. " asked=" .. tostring(asked) .. " hasStart=" .. tostring(hasStart)
    break
  end
  stop_race()
end
report("send_start_invalid_payloads_fall_back", allBadFallback, badDetail)

local function request_finish_pick()
  stop_race()
  set_world({ 0, 1 })
  write_settings({ format = "sprint" })
  write_pool("covet|Ibishu Covet|base_a\n")
  send_cmd("CLEAR_FINISH")
  reset_logs()
  ke_onChatMessage(0, "Player0", "/race")
  local pick = last_event("ke_pick_random_finish")
  return pick and pick.pid or -1
end

local pickPid = request_finish_pick()
local longLabel = string.rep("A", 100) .. "\r\nB|C"
ke_onSendPos(pickPid, "11.00|22.00|33.00|" .. longLabel)
local longOk = finish_label() == string.rep("A", 80)
  and not finish_label():find("[\r\n|]")
local anyNewline = false
for _, msg in ipairs(sent) do
  if msg:find("[\r\n]") then anyNewline = true end
end
pickPid = request_finish_pick()
ke_onSendPos(pickPid, "5.00|6.00|7.00|Новая дорога")
local cyrOk = finish_label() == "Новая дорога"
report("send_pos_label_sanitized_and_truncated",
  longOk and not anyNewline and cyrOk,
  string.format("long=%s newline=%s cyr=%s", finish_label(), tostring(anyNewline), finish_label()))

local function invalid_finish_reply(payload)
  local pid = request_finish_pick()
  local before = finish_label()
  reset_logs()
  ke_onSendPos(pid, payload)
  return before == finish_label()
end
local nanRejected = invalid_finish_reply("nan|2.00|3.00|Bad")
local infRejected = invalid_finish_reply("1e400|2.00|3.00|Bad2")
local beforeCyr = request_finish_pick()
reset_logs()
ke_onSendPos(beforeCyr, "1.00|2.00|3.00|" .. string.rep("Ж", 100))
local cyrLenOk = finish_label() ~= ""
if utf8 and utf8.len then
  local l = utf8.len(finish_label())
  cyrLenOk = l ~= nil and l <= 80
end
report("send_pos_invalid_coords_rejected",
  nanRejected and infRejected and finish_label() ~= "" and cyrLenOk,
  string.format("nan=%s inf=%s label=%s", tostring(nanRejected), tostring(infRejected), finish_label()))
stop_race()

-- Invalid finish coordinates with no next candidate go through the shared
-- finishExhausted path: the player still gets the clear message and the race
-- launches from the current saved finish.
stop_race()
set_world({ 0 })
write_settings({ format = "sprint" })
write_pool("covet|Ibishu Covet|base_a\n")
reset_logs()
send_cmd("START_RANDOM_RACE|0|15|auto|700|3200|sprint|0")
local invalidPick = last_event("ke_pick_random_finish")
if invalidPick then
  ke_onSendPos(invalidPick.pid, "nan|2.00|3.00|Bad")
end
report("send_pos_invalid_coords_exhausted_falls_back",
  invalidPick ~= nil and state_phase() == "idle"
    and chat_contains("Не удалось определить координаты")
    and chat_contains("стартуем с текущей точки")
    and event_count("ke_pick_random_finish") == 1
    and event_count("ke_pick_random_start") == 1,
  string.format("pick=%s phase=%s picks=%d start=%d chat=%s", tostring(invalidPick ~= nil),
    state_phase(), event_count("ke_pick_random_finish"),
    event_count("ke_pick_random_start"), table.concat(sent, " | ")))
stop_race()

-- ---------------------------------------------------------------------------
-- 4. Removed hot-potato commands are no-ops during heat_final intermission.
-- ---------------------------------------------------------------------------
prepare_race({ 0, 1, 2, 3 }, { format = "heat_final" })
ke_onChatMessage(0, "Player0", "/race")
local heatStarted = to_racing(40)
advance(6)
ke_onArrived(0, "")
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
local intermissionOk = state_phase() == "intermission"
reset_logs()
ke_onChatMessage(0, "Player0", "/potato")
ke_onChatMessage(0, "Player0", "/hunt")
ke_onChatMessage(0, "Player0", "/stoppotato")
local commandsIgnored = not chat_contains("Картошка")
  and not chat_contains("Картош")
  and event_count("ke_potato_sync") == 0
  and event_count("ke_potato_req_arena") == 0
send_cmd("START_POTATO")
send_cmd("STOP_POTATO")
local dashboardIgnored = event_count("ke_potato_sync") == 0
  and event_count("ke_potato_req_arena") == 0
report("potato_commands_removed_noop_in_heat_intermission",
  heatStarted and intermissionOk and commandsIgnored and dashboardIgnored
    and state_phase() == "intermission",
  string.format("heat=%s inter=%s chat=%s dash=%s phase=%s",
    tostring(heatStarted), tostring(intermissionOk), tostring(commandsIgnored),
    tostring(dashboardIgnored), state_phase()))

reset_logs()
run_ticks(10)
local finalOkay = (state_phase() == "countdown" or state_phase() == "racing")
  and participant_count() == 2
  and not has_participant(2) and not has_participant(3)
  and event_count("ke_potato_sync") == 0
report("heat_final_still_starts_after_removed_potato_commands", finalOkay,
  string.format("phase=%s participants=%d potato=%d", state_phase(), participant_count(),
    event_count("ke_potato_sync")))
stop_race()

-- ---------------------------------------------------------------------------
-- 6. Auth role normalization and identifier fallback.
-- ---------------------------------------------------------------------------
local modFile = assert(io.open("Resources/Server/KunetskaEvents/moderation.json", "w"))
modFile:write("{}")
modFile:close()
moderationDecoded = {
  whitelist_enabled = true,
  whitelist = { { beammp = "111111" } },
  bans = {},
}
local roleAliases = { "adm", "ADM", "admin", "Admin", " ADMIN ", "mod", "MOD", "moderator", "Moderator", "owner", "OWNER" }
local allRolesOk = true
local roleDetail = ""
for _, role in ipairs(roleAliases) do
  local res = ke_onPlayerAuth("Player1", role, false, nil)
  if res ~= 0 then
    allRolesOk = false
    roleDetail = role .. "->" .. tostring(res)
    break
  end
end
local deniedRole = ke_onPlayerAuth("Player1", "user", false, nil)
report("auth_role_aliases_bypass_whitelist",
  allRolesOk and deniedRole == "Whitelist only",
  roleDetail .. " denied=" .. tostring(deniedRole))

set_world({ 0, 1 })
local fallbackAllowed = ke_onPlayerAuth("Player0", "user", false, nil) == 0
local fallbackDenied = ke_onPlayerAuth("Player1", "user", false, nil) == "Whitelist only"
local explicitDenied = ke_onPlayerAuth("Player0", "user", false, { beammp = "999999" }) == "Whitelist only"
local emptyFallback = ke_onPlayerAuth("Player0", "user", false, {}) == 0
report("auth_identifiers_fallback_by_name",
  fallbackAllowed and fallbackDenied and explicitDenied and emptyFallback,
  string.format("allow=%s deny=%s explicit=%s empty=%s", tostring(fallbackAllowed),
    tostring(fallbackDenied), tostring(explicitDenied), tostring(emptyFallback)))

local savedIdentifiersFn = MP.GetPlayerIdentifiers
MP.GetPlayerIdentifiers = nil
local noApiResult = ke_onPlayerAuth("Player0", "user", false, nil)
MP.GetPlayerIdentifiers = savedIdentifiersFn
report("auth_fallback_without_api_is_safe", noApiResult == "Whitelist only",
  tostring(noApiResult))

reset_logs()
MP.GetPlayerRole = function(pid)
  if pid == 1 then return "adm" end
  return nil
end
ke_onChatMessage(1, "Player1", "/stoprace")
local admAllowed = event_count("ke_stop") == 1
  and not chat_contains("только администраторам")
MP.GetPlayerRole = function(pid)
  if pid == 1 then return "OWNER" end
  return nil
end
reset_logs()
ke_onChatMessage(1, "Player1", "/stoprace")
local ownerAllowed = event_count("ke_stop") == 1
  and not chat_contains("только администраторам")
MP.GetPlayerRole = nil
reset_logs()
ke_onChatMessage(1, "Player1", "/stoprace")
local plainDenied = event_count("ke_stop") == 0
  and chat_contains("только администраторам")
report("admin_role_normalized",
  admAllowed and ownerAllowed and plainDenied,
  string.format("adm=%s owner=%s denied=%s", tostring(admAllowed), tostring(ownerAllowed), tostring(plainDenied)))

-- ---------------------------------------------------------------------------
-- 7. Countdown selection lock for late joins.
-- ---------------------------------------------------------------------------
prepare_race({ 0, 1 }, { format = "sprint", countdown_sec = 6 })
send_cmd("SET_RACE_SELECTION|0")
reset_logs()
ke_onChatMessage(0, "Player0", "/race")
local lockedCountdown = state_phase() == "countdown"
  and participant_count() == 1 and has_participant(0) and not has_participant(1)
players[2] = "Player2"
vehicles[2] = { pos = { x = 60, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
reset_logs()
ke_onPlayerJoin(2)
local lateBlocked = state_phase() == "countdown"
  and participant_count() == 1 and not has_participant(2)
  and event_count("ke_prepare", 2) == 0
  and chat_contains("выбранному составу")
report("countdown_selection_blocks_late_join",
  lockedCountdown and lateBlocked,
  string.format("locked=%s blocked=%s phase=%s count=%d chat=%s",
    tostring(lockedCountdown), tostring(lateBlocked), state_phase(), participant_count(),
    table.concat(sent, " | ")))

prepare_race({ 0, 1 }, { format = "sprint", countdown_sec = 6 })
ke_onChatMessage(0, "Player0", "/race")
local openCountdown = state_phase() == "countdown" and participant_count() == 2
players[2] = "Player2"
vehicles[2] = { pos = { x = 60, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
reset_logs()
ke_onPlayerJoin(2)
local lateAllowed = state_phase() == "countdown"
  and participant_count() == 3 and has_participant(2)
  and event_count("ke_prepare", 2) == 1
report("countdown_without_selection_allows_late_join",
  openCountdown and lateAllowed,
  string.format("open=%s allowed=%s phase=%s count=%d prepare=%d",
    tostring(openCountdown), tostring(lateAllowed), state_phase(), participant_count(),
    event_count("ke_prepare", 2)))
stop_race()

-- ---------------------------------------------------------------------------
-- 8. ke_finish_rejected: early/checkpoint/cut finish refusals notify only the
--    player, successful finishes (race and derby) do not emit the event.
-- ---------------------------------------------------------------------------
prepare_race({ 0, 1 }, { format = "sprint" })
reset_logs()
ke_onChatMessage(0, "Player0", "/race")
local earlyStarted = to_racing(40)
local finishLineBefore = last_line("race_finish")
advance(1)
ke_onArrived(0, "")
local earlyRejected = event_count("ke_finish_rejected", 0, "too_fast")
report("finish_rejected_too_fast_event",
  earlyStarted and earlyRejected == 1
    and event_count("ke_finish_rejected", 1) == 0
    and not part_bool(0, "finished")
    and last_line("race_finish") == finishLineBefore,
  string.format("started=%s rejected=%d other=%d finished=%s line=%s",
    tostring(earlyStarted), earlyRejected, event_count("ke_finish_rejected", 1),
    tostring(part_bool(0, "finished")), last_line("race_finish")))

advance(5)
reset_logs()
ke_onArrived(0, "")
report("finish_accepted_after_min_time_no_reject",
  part_bool(0, "finished")
    and event_count("ke_finish_rejected") == 0,
  string.format("finished=%s rejected=%d",
    tostring(part_bool(0, "finished")), event_count("ke_finish_rejected")))
stop_race()

prepare_race({ 0, 1 }, { format = "sprint", checkpoints = true, cut_mode = "penalty" })
ke_onChatMessage(0, "Player0", "/race")
local cpStarted = to_racing(40)
ke_onCpTotal(0, "2")
advance(6)
reset_logs()
ke_onArrived(0, "")
report("finish_rejected_checkpoints_event",
  cpStarted and event_count("ke_finish_rejected", 0, "checkpoints") == 1
    and event_count("ke_finish_rejected", 1) == 0
    and not part_bool(0, "finished"),
  string.format("started=%s event=%s other=%d finished=%s",
    tostring(cpStarted), tostring(last_event_data("ke_finish_rejected", 0)),
    event_count("ke_finish_rejected", 1), tostring(part_bool(0, "finished"))))
stop_race()

prepare_race({ 0, 1 }, { format = "sprint", checkpoints = true, cut_mode = "disq" })
ke_onChatMessage(0, "Player0", "/race")
local cutStarted = to_racing(40)
ke_onCpTotal(0, "2")
advance(6)
reset_logs()
ke_onArrived(0, "")
report("finish_rejected_cut_event",
  cutStarted and event_count("ke_finish_rejected", 0, "cut") == 1
    and event_count("ke_finish_rejected", 1) == 0 and part_bool(0, "disq"),
  string.format("started=%s event=%s other=%d disq=%s",
    tostring(cutStarted), tostring(last_event_data("ke_finish_rejected", 0)),
    event_count("ke_finish_rejected", 1), tostring(part_bool(0, "disq"))))
stop_race()

prepare_race({ 0, 1 }, { format = "derby" })
ke_onChatMessage(0, "Player0", "/race")
local derbyStarted = to_racing(40)
advance(6)
reset_logs()
ke_onArrived(0, "")
report("derby_finish_no_reject_event",
  derbyStarted and part_bool(0, "finished")
    and event_count("ke_finish_rejected") == 0
    and last_line("race_finish"):find('"pid":0,', 1, true) ~= nil,
  string.format("started=%s finished=%s rejected=%d line=%s",
    tostring(derbyStarted), tostring(part_bool(0, "finished")),
    event_count("ke_finish_rejected"), last_line("race_finish")))
stop_race()

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
