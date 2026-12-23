-- Low-priority Lua message/log checks: mode-neutral trap prefix, ready-check
-- all-ready/cancellation chat, panel vote cancellation messages and removal of
-- the one-shot vehicle edit diagnostic print.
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
    return { beammp = tostring(222222 + tonumber(pid or 0)), ip = "10.0.0." .. tostring(pid) }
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

local function reset_logs()
  sent = {}
  events = {}
end

local function chat_contains(needle)
  for _, msg in ipairs(sent) do
    if msg:find(needle, 1, true) then return true end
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

local function event_count(name)
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == name then n = n + 1 end
  end
  return n
end

local function has_event(name, wantData)
  for _, ev in ipairs(events) do
    if ev.event == name and (wantData == nil or tostring(ev.data) == tostring(wantData)) then
      return true
    end
  end
  return false
end

local function has_event_prefix(name, prefix)
  for _, ev in ipairs(events) do
    if ev.event == name and tostring(ev.data):sub(1, #prefix) == prefix then
      return true
    end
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
      vel = { x = 0, y = 0, z = 0 },
    }
  end
end

local function write_settings(opts)
  opts = opts or {}
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=sprint\n"
    .. "random_start=0\n"
    .. "bomzh_filter=0\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=" .. (opts.ready_check_enabled and "1" or "0") .. "\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=30\n"
    .. "checkpoints_enabled=0\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=" .. (opts.powerup_mode or "off") .. "\n"
    .. "balance_enabled=0\n"
    .. "reset_limit=2\n"
    .. "finish_radius=15\n"
    .. "sabotage_target=top_self\n"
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

local function to_racing(maxTicks)
  for _ = 1, maxTicks or 40 do
    if state_phase() == "racing" then return true end
    advance(1)
    ke_onTick()
  end
  return state_phase() == "racing"
end

local function stop_race()
  if state_phase() ~= "idle" and state_phase() ~= "finished" then
    ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
    ke_onTick()
  end
end

local function start_race_mode(ids, powerup_mode)
  stop_race()
  set_world(ids)
  write_settings({ powerup_mode = powerup_mode, ready_check_enabled = false })
  write_pool("covet|Ibishu Covet|base_a\n")
  send_cmd("SET_RACE_FORMAT|sprint")
  send_cmd("SET_READY_CHECK|0")
  reset_logs()
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  return to_racing(40)
end

local function start_ready_check(ids)
  stop_race()
  set_world(ids)
  write_settings({ powerup_mode = "off", ready_check_enabled = true })
  write_pool("covet|Ibishu Covet|base_a\n")
  send_cmd("SET_RACE_FORMAT|sprint")
  send_cmd("SET_READY_CHECK|1")
  reset_logs()
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  return state_phase() == "ready"
end

local function race_id()
  return state_text():match('"race_id":"([^"]+)"') or ""
end

-- ---------------------------------------------------------------------------
-- 1. Trap hit prefix depends on the mode; mixed is not labeled hardcore.
-- ---------------------------------------------------------------------------
local mixedStarted = start_race_mode({ 0, 1 }, "mixed")
advance(2)
reset_logs()
ke_onDebuffHit(0, "ПОДЖОГ")
report("mixed_trap_prefix_neutral",
  mixedStarted and chat_count("[ХАРДКОР]") == 0
    and chat_contains("[ЛОВУШКА]") and chat_contains("Player0")
    and chat_contains("ПОДЖОГ"),
  table.concat(sent, " | "))

local hardcoreStarted = start_race_mode({ 0, 1 }, "hardcore")
advance(2)
reset_logs()
ke_onDebuffHit(0, "ПОДЖОГ")
report("hardcore_trap_prefix_kept",
  hardcoreStarted and chat_count("[ХАРДКОР]") == 1
    and chat_contains("словил ловушку"),
  table.concat(sent, " | "))
stop_race()

-- ---------------------------------------------------------------------------
-- 2. Ready-check: all-ready announcement, panel cancellation messages.
-- ---------------------------------------------------------------------------
local allReadySetup = start_ready_check({ 0, 1 })
local allReadyId = race_id()
reset_logs()
ke_onReady(0, allReadyId .. "|1")
ke_onReady(1, allReadyId .. "|1")
report("ready_all_ready_announced",
  allReadySetup and chat_count("Все готовы (2/2)") == 1
    and state_phase() == "countdown",
  table.concat(sent, " | ") .. " phase=" .. state_phase())
stop_race()

local discSetup = start_ready_check({ 0, 1, 2 })
local discId = race_id()
reset_logs()
ke_onReady(0, discId .. "|1")
ke_onReady(1, discId .. "|1")
players[2] = nil
ke_onPlayerDisconnect(2)
report("ready_disconnect_all_ready_announced",
  discSetup and chat_count("Все готовы (2/2)") == 1
    and state_phase() == "countdown",
  table.concat(sent, " | ") .. " phase=" .. state_phase())
stop_race()

local stopReadySetup = start_ready_check({ 0, 1 })
reset_logs()
send_cmd("STOP_RACE")
report("panel_stop_cancels_ready_check_clearly",
  stopReadySetup and state_phase() == "idle"
    and chat_contains("Проверка готовности отменена из дашборда.")
    and not chat_contains("Заезд остановлен из дашборда."),
  table.concat(sent, " | ") .. " phase=" .. state_phase())

local toggleReadySetup = start_ready_check({ 0, 1 })
reset_logs()
send_cmd("SET_READY_CHECK|0")
report("panel_ready_toggle_cancel_clear",
  toggleReadySetup and state_phase() == "idle"
    and chat_contains("Проверка готовности отменена из дашборда")
    and chat_contains("выключена")
    and not chat_contains("настройка изменена"),
  table.concat(sent, " | ") .. " phase=" .. state_phase())

-- ---------------------------------------------------------------------------
-- 3. Panel start cancels a running race proposal with a clear message.
-- ---------------------------------------------------------------------------
stop_race()
set_world({ 0, 1 })
write_settings({ powerup_mode = "off", ready_check_enabled = false })
write_pool("covet|Ibishu Covet|base_a\n")
send_cmd("SET_RACE_FORMAT|sprint")
send_cmd("SET_READY_CHECK|0")
advance(61)
reset_logs()
ke_propose_race(0, "")
local proposalBeforeStart = has_event_prefix("ke_race_proposal", "show|")
reset_logs()
send_cmd("START_RACE|0|15|0")
report("panel_start_cancels_race_vote_clearly",
  proposalBeforeStart and has_event("ke_race_proposal", "hide")
    and (state_phase() == "countdown" or state_phase() == "racing")
    and chat_count("Голосование за заезд отменено: запускается заезд.") == 1,
  table.concat(sent, " | ") .. " phase=" .. state_phase())
stop_race()

-- ---------------------------------------------------------------------------
-- 4. Vehicle edit diagnostic line is gone.
-- ---------------------------------------------------------------------------
printed = {}
pcall(ke_onVehicleEdited, 0, "0-0", "")
local diagPrinted = false
for _, msg in ipairs(printed) do
  if tostring(msg):find("vehicle edit id", 1, true) then diagPrinted = true end
end
report("vehicle_edit_diag_print_removed", not diagPrinted, table.concat(printed, " | "))

-- ---------------------------------------------------------------------------
-- 5. Dashboard map change (CLEAR_FINISH) closes active votes clearly.
-- ---------------------------------------------------------------------------
stop_race()
set_world({ 0, 1 })
write_settings({ powerup_mode = "off", ready_check_enabled = false })
send_cmd("SET_READY_CHECK|0")
advance(61)
reset_logs()
ke_propose_race(0, "")
local clearProposalBefore = has_event_prefix("ke_race_proposal", "show|")
reset_logs()
send_cmd("CLEAR_FINISH")
report("map_change_cancels_race_vote_clearly",
  clearProposalBefore and has_event("ke_race_proposal", "hide")
    and chat_contains("Голосование за заезд отменено: карта меняется из дашборда."),
  table.concat(sent, " | "))

local mapOptions = assert(io.open(runtime .. "map_options.txt", "w"))
mapOptions:write(
  "CURRENT|/levels/currentmap/info.json|Current Map\n"
  .. "MAP|/levels/west_coast/info.json|West Coast USA|race\n"
)
mapOptions:close()
advance(61)
reset_logs()
ke_propose_map(0, "/levels/west_coast/info.json")
local mapVoteBefore = mapVoteState().active == true
reset_logs()
send_cmd("CLEAR_FINISH")
report("map_change_cancels_map_vote_clearly",
  mapVoteBefore and not mapVoteState().active
    and has_event("ke_map_proposal", "hide") and event_count("ke_map_proposal") >= 1
    and chat_contains("Голосование за смену карты отменено: карта меняется из дашборда."),
  table.concat(sent, " | "))

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
