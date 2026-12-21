-- Server regression harness: free repair/reset after a complete mechanical
-- breakdown (engine, gearbox, shafts, wheels). Run from a temporary directory
-- with Resources/Server/KunetskaEvents/{main.lua,admins.txt,finish_point.txt,
-- active_pool.txt,settings.txt} and a writable runtime/ directory.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local sent = {}
local events = {}
local players = {}
local vehicles = {}
local registered = {}

MP = {
  RegisterEvent = function(event, handler) registered[event] = handler end,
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

local function event_count(name, pid)
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid) then n = n + 1 end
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

local function prepare_parts(pid)
  local data = last_event_data("ke_prepare", pid)
  if not data then return {} end
  local parts = {}
  for token in (data .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = token end
  return parts
end

local function state_has(needle)
  return state_text():find(needle, 1, true) ~= nil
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
  local repair = opts.repair_mode or "disq"
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "language=" .. (opts.language or "ru") .. "\n"
    .. "allow_repair=" .. (repair == "allow" and "1" or "0") .. "\n"
    .. "repair_mode=" .. repair .. "\n"
    .. "race_format=" .. (opts.format or "sprint") .. "\n"
    .. "random_start=0\n"
    .. "bomzh_filter=0\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=30\n"
    .. "checkpoints_enabled=" .. (opts.checkpoints and "1" or "0") .. "\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=" .. (opts.powerup_mode or "off") .. "\n"
    .. "balance_enabled=0\n"
    .. "reset_limit=" .. tostring(opts.reset_limit or 2) .. "\n"
    .. "finish_radius=15\n"
    .. "sabotage_target=top_self\n"
  )
  if opts.free_mech_repair ~= nil then
    f:write("free_mech_repair=" .. (opts.free_mech_repair and "1" or "0") .. "\n")
  end
  if opts.auto_dnf_delay ~= nil then
    f:write("auto_dnf_delay=" .. tostring(opts.auto_dnf_delay) .. "\n")
  end
  if opts.raw_settings then f:write(opts.raw_settings) end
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

local function snapshot()
  ke_onTick()
  ke_onTick()
end

local function stop_race()
  if state_phase() ~= "idle" then
    ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
    ke_onTick()
  end
end

local function to_racing(maxTicks)
  for _ = 1, maxTicks or 40 do
    if state_phase() == "racing" then return true end
    advance(1)
    ke_onTick()
  end
  return state_phase() == "racing"
end

local function start_race(ids, opts, command)
  opts = opts or {}
  stop_race()
  set_world(ids)
  write_settings(opts)
  write_pool("covet|Ibishu Covet|base_a\n")
  os.remove(runtime .. "events.ndjson")
  send_cmd("SET_RACE_FORMAT|" .. (opts.format or "sprint"))
  reset_logs()
  ke_onChatMessage(0, players[0] or "Player0", command or "/race")
  return to_racing(40)
end

-- ---------------------------------------------------------------------------
-- 1. Event registration.
-- ---------------------------------------------------------------------------
report("mech_broken_event_registered", registered["ke_mech_broken"] == "ke_onMechBroken",
  tostring(registered["ke_mech_broken"]))

-- ---------------------------------------------------------------------------
-- 2. Penalty mode: free reset + free paired edit, one message, no incidents.
-- ---------------------------------------------------------------------------
local penaltyStarted = start_race({ 0 }, { repair_mode = "penalty", reset_limit = 2 })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|engine")
ke_onVehicleReset(0, "0-0", "")
snapshot()
local freePenOk = penaltyStarted and part_num(0, "penalty_sec") == 0
  and part_num(0, "resets") == 0
  and not part_bool(0, "disq")
  and event_count("ke_penalty", 0) == 0
  and event_count("ke_fairness_reset") == 0
  and event_count("ke_repair_checkpoint") == 0
  and event_count("ke_freeze_temp") == 0
  and event_count("ke_disq") == 0
  and incident_count("reset") == 0
  and chat_count("бесплатный") == 1
report("mech_free_reset_penalty_no_penalty",
  freePenOk,
  string.format("pen=%s resets=%s inc=%d penEv=%d fairEv=%d chat=%d",
    tostring(part_num(0, "penalty_sec")), tostring(part_num(0, "resets")),
    incident_count("reset"), event_count("ke_penalty"), event_count("ke_fairness_reset"),
    chat_count("бесплатный")))

-- Paired callback in the 2 s window is absorbed without extra spam.
reset_logs()
ke_onVehicleEdited(0, "0-0", "")
snapshot()
report("mech_free_paired_edit_no_charge",
  part_num(0, "penalty_sec") == 0 and part_num(0, "resets") == 0
    and event_count("ke_penalty") == 0 and event_count("ke_fairness_reset") == 0
    and chat_count("бесплатный") == 0,
  string.format("pen=%s resets=%s chat=%d",
    tostring(part_num(0, "penalty_sec")), tostring(part_num(0, "resets")),
    chat_count("бесплатный")))

-- After the 2 s window the next ordinary reset is charged again.
advance(3)
reset_logs()
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_after_window_next_reset_penalized",
  part_num(0, "penalty_sec") == 15 and part_num(0, "resets") == 1
    and event_count("ke_penalty", 0) == 1
    and event_count("ke_fairness_reset", 0) == 1
    and incident_count("reset") == 1 and chat_count("бесплатный") == 0,
  string.format("pen=%s resets=%s penEv=%d fairEv=%d inc=%d chat=%d",
    tostring(part_num(0, "penalty_sec")), tostring(part_num(0, "resets")),
    event_count("ke_penalty"), event_count("ke_fairness_reset"),
    incident_count("reset"), chat_count("бесплатный")))
stop_race()

-- ---------------------------------------------------------------------------
-- 3. Freeze5 mode: no freeze.
-- ---------------------------------------------------------------------------
local freezeStarted = start_race({ 0 }, { repair_mode = "freeze5" })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|gearbox")
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_free_reset_freeze5_no_freeze",
  freezeStarted and event_count("ke_freeze_temp") == 0
    and event_count("ke_penalty") == 0 and part_num(0, "resets") == 0
    and part_num(0, "penalty_sec") == 0 and chat_contains("бесплатный"),
  string.format("freeze=%d resets=%s pen=%s", event_count("ke_freeze_temp"),
    tostring(part_num(0, "resets")), tostring(part_num(0, "penalty_sec"))))
stop_race()

-- ---------------------------------------------------------------------------
-- 4. Checkpoint mode: no checkpoint return.
-- ---------------------------------------------------------------------------
local cpStarted = start_race({ 0 }, { repair_mode = "checkpoint", checkpoints = true })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|shafts")
ke_onVehicleReset(0, "0-0", "")
snapshot()
local cpOk = cpStarted and event_count("ke_repair_checkpoint") == 0
  and part_num(0, "resets") == 0 and part_num(0, "penalty_sec") == 0
  and not part_bool(0, "disq") and chat_contains("бесплатный")
reset_logs()
ke_onVehicleEdited(0, "0-0", "")
snapshot()
report("mech_free_reset_checkpoint_no_return",
  cpOk and event_count("ke_repair_checkpoint") == 0 and part_num(0, "resets") == 0,
  string.format("cp=%d resets=%s", event_count("ke_repair_checkpoint"),
    tostring(part_num(0, "resets"))))
stop_race()

-- ---------------------------------------------------------------------------
-- 5. Disqualification mode: no DQ for a breakdown repair.
-- ---------------------------------------------------------------------------
local disqStarted = start_race({ 0 }, { repair_mode = "disq" })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|wheels")
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_free_reset_disq_not_disqualified",
  disqStarted and part_num(0, "resets") == 0 and not part_bool(0, "disq")
    and event_count("ke_disq") == 0 and incident_count("dq") == 0
    and event_count("ke_fairness_reset") == 0 and chat_contains("бесплатный"),
  string.format("resets=%s disq=%s dq=%d", tostring(part_num(0, "resets")),
    tostring(part_bool(0, "disq")), incident_count("dq")))
stop_race()

-- ---------------------------------------------------------------------------
-- 6. Derby: no repair points, no reset counter, no incident, free repairs kept.
-- ---------------------------------------------------------------------------
local derbyStarted = start_race({ 0, 1 }, { format = "derby" }, "/derby")
advance(13)
reset_logs()
ke_onMechBroken(0, "1|engine")
ke_onVehicleReset(0, "0-0", "")
snapshot()
local derbyOk = derbyStarted and part_num(0, "repair_points") == 0
  and part_num(0, "resets") == 0 and part_num(0, "score") == 0
  and part_num(0, "penalty_sec") == 0 and not part_bool(0, "disq")
  and event_count("ke_penalty") == 0 and event_count("ke_disq") == 0
  and event_count("ke_freeze_temp") == 0 and event_count("ke_repair_checkpoint") == 0
  and incident_count("reset") == 0 and chat_contains("бесплатный")
report("mech_free_reset_derby_no_points",
  derbyOk,
  string.format("repairPts=%s resets=%s score=%s inc=%d chat=%s",
    tostring(part_num(0, "repair_points")), tostring(part_num(0, "resets")),
    tostring(part_num(0, "score")), incident_count("reset"), tostring(chat_contains("бесплатный"))))
stop_race()

-- ---------------------------------------------------------------------------
-- 7. Stale timestamp and "0" flag are not free; English message works.
-- ---------------------------------------------------------------------------
local staleStarted = start_race({ 0 }, { repair_mode = "penalty", reset_limit = 2 })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|engine")
advance(5)
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_stale_timestamp_not_free",
  staleStarted and part_num(0, "penalty_sec") == 15 and part_num(0, "resets") == 1
    and event_count("ke_penalty", 0) == 1 and incident_count("reset") == 1
    and chat_count("бесплатный") == 0,
  string.format("pen=%s resets=%s penEv=%d inc=%d chat=%d",
    tostring(part_num(0, "penalty_sec")), tostring(part_num(0, "resets")),
    event_count("ke_penalty"), incident_count("reset"), chat_count("бесплатный")))
stop_race()

local zeroStarted = start_race({ 0 }, { repair_mode = "penalty", reset_limit = 2 })
advance(13)
reset_logs()
ke_onMechBroken(0, "0")
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_zero_flag_not_free",
  zeroStarted and part_num(0, "penalty_sec") == 15 and part_num(0, "resets") == 1
    and event_count("ke_penalty", 0) == 1,
  string.format("pen=%s resets=%s", tostring(part_num(0, "penalty_sec")),
    tostring(part_num(0, "resets"))))
stop_race()

-- A late heartbeat during the free window must not re-arm the stale flag.
local hbStarted = start_race({ 0 }, { repair_mode = "penalty", reset_limit = 2 })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|engine")
ke_onVehicleReset(0, "0-0", "")
local hbFirstFree = part_num(0, "penalty_sec") == 0 and part_num(0, "resets") == 0
ke_onMechBroken(0, "1|engine") -- in-flight heartbeat from the old break
advance(3)
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_heartbeat_does_not_rearm_during_window",
  hbStarted and hbFirstFree and part_num(0, "penalty_sec") == 15
    and part_num(0, "resets") == 1,
  string.format("firstFree=%s pen=%s resets=%s", tostring(hbFirstFree),
    tostring(part_num(0, "penalty_sec")), tostring(part_num(0, "resets"))))
stop_race()

local enStarted = start_race({ 0 }, { repair_mode = "penalty", language = "en" })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|engine")
ke_onVehicleReset(0, "0-0", "")
report("mech_free_message_english",
  enStarted and part_num(0, "penalty_sec") == 0 and chat_contains("repair is free"),
  table.concat(sent, " | "))
stop_race()

-- ---------------------------------------------------------------------------
-- 8. Unknown kind is accepted as a bounded tag and new race inherits nothing.
-- ---------------------------------------------------------------------------
local weirdStarted = start_race({ 0 }, { repair_mode = "penalty" })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|<script>alert(1)</script>engine_very_long_tag")
ke_onVehicleReset(0, "0-0", "")
report("mech_weird_kind_still_free",
  weirdStarted and part_num(0, "penalty_sec") == 0 and part_num(0, "resets") == 0
    and chat_contains("бесплатный"),
  string.format("pen=%s resets=%s", tostring(part_num(0, "penalty_sec")),
    tostring(part_num(0, "resets"))))
stop_race()

local nextStarted = start_race({ 0 }, { repair_mode = "penalty", reset_limit = 2 })
advance(13)
reset_logs()
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_new_race_no_inherited_free",
  nextStarted and part_num(0, "penalty_sec") == 15 and part_num(0, "resets") == 1
    and event_count("ke_penalty", 0) == 1 and chat_count("бесплатный") == 0,
  string.format("pen=%s resets=%s chat=%d", tostring(part_num(0, "penalty_sec")),
    tostring(part_num(0, "resets")), chat_count("бесплатный")))
stop_race()

-- Direct helper contract: fresh breakdown opens a 2 s window, then expires.
local fakeP = { mech_broken_at = os.time(), mech_broken_kind = "engine" }
local firstFree = mechanicalBreakRepairFree(0, fakeP)
local secondFree = mechanicalBreakRepairFree(0, fakeP)
advance(3)
local afterFree = mechanicalBreakRepairFree(0, fakeP)
report("mech_helper_window_and_expiry",
  firstFree == true and secondFree == true and afterFree == false
    and fakeP.mech_broken_at == nil and fakeP.mech_broken_kind == nil,
  string.format("first=%s second=%s after=%s at=%s kind=%s", tostring(firstFree),
    tostring(secondFree), tostring(afterFree), tostring(fakeP.mech_broken_at),
    tostring(fakeP.mech_broken_kind)))

-- ---------------------------------------------------------------------------
-- 9. Repair settings: prepare fields, loadSettings validation and commands.
-- ---------------------------------------------------------------------------
local cfgStarted = start_race({ 0 }, { repair_mode = "penalty",
  free_mech_repair = false, auto_dnf_delay = "5" })
snapshot()
local cfgParts = prepare_parts(0)
report("mech_prepare_settings_fields",
  cfgStarted and #cfgParts >= 25 and cfgParts[23] == "penalty"
    and cfgParts[24] == "5" and cfgParts[25] == "0"
    and state_has('"free_mech_repair":false')
    and state_has('"auto_dnf_delay":"5"'),
  string.format("started=%s n=%d p23=%s p24=%s p25=%s state=%s",
    tostring(cfgStarted), #cfgParts, tostring(cfgParts[23]),
    tostring(cfgParts[24]), tostring(cfgParts[25]), state_text()))
stop_race()

local bogusStarted = start_race({ 0 }, { repair_mode = "penalty",
  raw_settings = "auto_dnf_delay=99\nfree_mech_repair=oops\n" })
snapshot()
local bogusParts = prepare_parts(0)
report("mech_settings_validation_defaults",
  bogusStarted and #bogusParts >= 25 and bogusParts[24] == "10"
    and bogusParts[25] == "1"
    and state_has('"free_mech_repair":true')
    and state_has('"auto_dnf_delay":"10"'),
  string.format("n=%d p24=%s p25=%s state=%s", #bogusParts,
    tostring(bogusParts[24]), tostring(bogusParts[25]), state_text()))
stop_race()

local offPenStarted = start_race({ 0 }, { repair_mode = "penalty",
  reset_limit = 2, language = "en", free_mech_repair = false })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|engine")
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_free_repair_off_penalty_charged",
  offPenStarted and part_num(0, "penalty_sec") == 15
    and part_num(0, "resets") == 1
    and event_count("ke_penalty", 0) == 1
    and event_count("ke_fairness_reset", 0) == 1
    and incident_count("reset") == 1
    and chat_count("repair is free") == 0,
  string.format("pen=%s resets=%s penEv=%d fairEv=%d inc=%d freeChat=%d",
    tostring(part_num(0, "penalty_sec")), tostring(part_num(0, "resets")),
    event_count("ke_penalty"), event_count("ke_fairness_reset"),
    incident_count("reset"), chat_count("repair is free")))
stop_race()

local offDisqStarted = start_race({ 0 }, { repair_mode = "disq",
  language = "en", free_mech_repair = false })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|engine")
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_free_repair_off_disq_charged",
  offDisqStarted and part_bool(0, "disq")
    and event_count("ke_disq", 0) == 1
    and incident_count("dq") == 1
    and chat_count("repair is free") == 0,
  string.format("disq=%s dqEv=%d inc=%d freeChat=%d",
    tostring(part_bool(0, "disq")), event_count("ke_disq"),
    incident_count("dq"), chat_count("repair is free")))
stop_race()

local offDerbyStarted = start_race({ 0, 1 }, { format = "derby",
  language = "en", free_mech_repair = false }, "/derby")
advance(13)
reset_logs()
ke_onMechBroken(0, "1|engine")
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_free_repair_off_derby_points_charged",
  offDerbyStarted and part_num(0, "repair_points") == 25
    and part_num(0, "resets") == 1
    and incident_count("reset") == 1
    and chat_count("repair is free") == 0,
  string.format("repairPts=%s resets=%s inc=%d freeChat=%d",
    tostring(part_num(0, "repair_points")), tostring(part_num(0, "resets")),
    incident_count("reset"), chat_count("repair is free")))
stop_race()

local cmdStarted = start_race({ 0 }, { repair_mode = "penalty",
  reset_limit = 2, language = "en" })
advance(13)
reset_logs()
ke_onMechBroken(0, "1|engine")
send_cmd("SET_FREE_MECH_REPAIR|0")
ke_onVehicleReset(0, "0-0", "")
snapshot()
local cmdOffOk = part_num(0, "penalty_sec") == 15
  and part_num(0, "resets") == 1
  and event_count("ke_penalty", 0) == 1
  and state_has('"free_mech_repair":false')
reset_logs()
send_cmd("SET_FREE_MECH_REPAIR|1")
ke_onMechBroken(0, "1|engine")
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("mech_free_repair_command_off_clears_window",
  cmdStarted and cmdOffOk,
  string.format("offOk=%s pen=%s resets=%s penEv=%d state=%s",
    tostring(cmdOffOk), tostring(part_num(0, "penalty_sec")),
    tostring(part_num(0, "resets")), event_count("ke_penalty"), state_text()))
report("mech_free_repair_command_on_restores_free",
  cmdStarted and part_num(0, "penalty_sec") == 15
    and part_num(0, "resets") == 1
    and event_count("ke_penalty", 0) == 0
    and state_has('"free_mech_repair":true'),
  string.format("pen=%s resets=%s penEv=%d state=%s",
    tostring(part_num(0, "penalty_sec")), tostring(part_num(0, "resets")),
    event_count("ke_penalty"), state_text()))
stop_race()

local delayCmdStarted = start_race({ 0 }, { repair_mode = "penalty" })
send_cmd("SET_AUTO_DNF_DELAY|5")
snapshot()
local delay5 = state_has('"auto_dnf_delay":"5"')
send_cmd("SET_AUTO_DNF_DELAY|off")
snapshot()
local delayOff = state_has('"auto_dnf_delay":"off"')
send_cmd("SET_AUTO_DNF_DELAY|999")
snapshot()
local delayInvalidKept = state_has('"auto_dnf_delay":"off"')
send_cmd("SET_AUTO_DNF_DELAY|0")
snapshot()
local delay0 = state_has('"auto_dnf_delay":"0"')
report("mech_auto_dnf_delay_commands_validate",
  delayCmdStarted and delay5 and delayOff and delayInvalidKept and delay0,
  string.format("5=%s off=%s invalidKept=%s 0=%s",
    tostring(delay5), tostring(delayOff), tostring(delayInvalidKept),
    tostring(delay0)))
stop_race()

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
