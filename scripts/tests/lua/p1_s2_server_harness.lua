-- P1-S2 server regression harness: powerup mode gates, crash validation,
-- derby scoring/fairness, repair-mode reset accounting, arrived throttle.
-- Run from a temporary directory with Resources/Server/KunetskaEvents/
-- {main.lua,admins.txt,finish_point.txt,active_pool.txt,settings.txt} and
-- a writable runtime/ directory.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local sent = {}
local events = {}
local eventsSince = 0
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

local function incident_text()
  return read_file(runtime .. "events.ndjson")
end

local function incident_count(kind)
  local n = 0
  for line in incident_text():gmatch("[^\n]+") do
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
    "language=ru\n"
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
    .. "balance_enabled=" .. (opts.balance_enabled and "1" or "0") .. "\n"
    .. "reset_limit=" .. tostring(opts.reset_limit or 2) .. "\n"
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

local function snapshot()
  ke_onTick()
  ke_onTick()
end

local function stop_race()
  if state_phase() ~= "idle" and state_phase() ~= "finished" then
    ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
    ke_onTick()
  elseif state_phase() == "finished" then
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
-- 1. powerup_mode validation and off/abilities leaks.
-- ---------------------------------------------------------------------------
local garbageStarted = start_race({ 0 }, { powerup_mode = "garbage" })
report("settings_invalid_powerup_mode_off",
  garbageStarted and state_text():find('"powerup_mode":"off"', 1, true) ~= nil,
  state_text())
reset_logs()
ke_onPowerup(0, "time_bonus")
ke_onPowerupClaim(0, "orb|shield|0|0|0")
ke_onDebuffHit(0, "trap")
ke_onMysteryUsed(0, "shield")
report("off_mode_powerup_events_ignored",
  part_num(0, "penalty_sec") == 0
    and event_count("ke_powerup_granted") == 0
    and event_count("ke_powerup_denied") == 0
    and event_count("ke_mystery_penalty") == 0
    and #sent == 0,
  string.format("pen=%s granted=%d denied=%d sent=%s", tostring(part_num(0, "penalty_sec")),
    event_count("ke_powerup_granted"), event_count("ke_powerup_denied"), table.concat(sent, " | ")))

local offBalanceStarted = start_race({ 0, 1, 2 }, { powerup_mode = "off", balance_enabled = true })
ke_onPosUpdate(0, "500")
ke_onPosUpdate(1, "1000")
ke_onPosUpdate(2, "1500")
reset_logs()
run_ticks(4)
report("off_mode_balance_not_sent",
  offBalanceStarted and event_count("ke_balance") == 0 and event_count("ke_powerup_granted") == 0,
  string.format("balance=%d granted=%d", event_count("ke_balance"), event_count("ke_powerup_granted")))

local abilitiesStarted = start_race({ 0, 1, 2 }, { powerup_mode = "abilities", balance_enabled = true })
ke_onPosUpdate(0, "500")
ke_onPosUpdate(1, "1000")
ke_onPosUpdate(2, "1500")
reset_logs()
run_ticks(4)
ke_onPowerup(0, "time_bonus")
ke_onPowerupClaim(0, "orb|shield|0|0|0")
ke_onDebuffHit(0, "trap")
ke_onMysteryUsed(0, "shield")
ke_onAbilityStateReq(0, "")
report("abilities_mode_no_sphere_or_balance_leaks",
  abilitiesStarted
    and event_count("ke_balance") == 0
    and event_count("ke_powerup_granted") == 0
    and event_count("ke_powerup_denied") == 0
    and event_count("ke_mystery_penalty") == 0
    and part_num(0, "penalty_sec") == 0
    and chat_count("ХАРДКОР") == 0
    and tostring(last_event_data("ke_ability_roster", 0)):find("|nitro:25:", 1, true) ~= nil,
  string.format("balance=%d granted=%d roster=%s", event_count("ke_balance"),
    event_count("ke_powerup_granted"), tostring(last_event_data("ke_ability_roster", 0))))

-- ---------------------------------------------------------------------------
-- 2. Arcade spheres still work; throttle is reported; claims need coordinates.
-- ---------------------------------------------------------------------------
local arcadeStarted = start_race({ 0, 1 }, { powerup_mode = "arcade" })
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
ke_onPowerupClaim(0, "thr1|time_bonus|0|0|0")
advance(2)
ke_onPowerupClaim(0, "thr2|time_bonus|0|0|0")
reset_logs()
ke_onPowerup(0, "time_bonus|thr1")
local afterFirstBonus = part_num(0, "penalty_sec")
ke_onPowerup(0, "time_bonus|thr2")
report("powerup_throttle_not_silent",
  arcadeStarted and afterFirstBonus == -5 and part_num(0, "penalty_sec") == -5
    and chat_contains("Слишком часто"),
  string.format("first=%s second=%s sent=%s", tostring(afterFirstBonus),
    tostring(part_num(0, "penalty_sec")), table.concat(sent, " | ")))
advance(1)
ke_onPowerup(0, "time_bonus|thr2")
report("powerup_after_throttle_applies", part_num(0, "penalty_sec") == -10,
  tostring(part_num(0, "penalty_sec")))

advance(2)
reset_logs()
ke_onPowerupClaim(0, "orb1|shield|0|0|0")
ke_onPowerupClaim(1, "orb1|shield|0|0|0")
report("claim_arcade_near_granted_once",
  event_count("ke_powerup_granted", 0, "orb1|shield") == 1
    and event_count("ke_powerup_granted", 1) == 0,
  string.format("p0=%d p1=%d", event_count("ke_powerup_granted", 0), event_count("ke_powerup_granted", 1)))
advance(2)
reset_logs()
ke_onPowerupClaim(0, "legacy|shield")
report("claim_legacy_without_coords_denied",
  event_count("ke_powerup_denied", 0, "legacy") == 1
    and event_count("ke_powerup_granted") == 0,
  tostring(last_event_data("ke_powerup_denied", 0)))
advance(2)
reset_logs()
ke_onPowerupClaim(0, "farorb|shield|100|0|0")
report("claim_far_denied",
  event_count("ke_powerup_denied", 0, "farorb") == 1
    and event_count("ke_powerup_granted") == 0,
  tostring(last_event_data("ke_powerup_denied", 0)))

-- ---------------------------------------------------------------------------
-- 3. SET_POWERUPS keeps an active mode; mid-race switch is deferred.
-- ---------------------------------------------------------------------------
stop_race()
send_cmd("SET_POWERUP_MODE|abilities")
run_ticks(2)
local abilitiesLobby = state_text():find('"powerup_mode":"abilities"', 1, true) ~= nil
send_cmd("SET_POWERUPS|1")
run_ticks(2)
local keptAbilities = state_text():find('"powerup_mode":"abilities"', 1, true) ~= nil
send_cmd("SET_POWERUPS|0")
run_ticks(2)
local switchedOff = state_text():find('"powerup_mode":"off"', 1, true) ~= nil
send_cmd("SET_POWERUPS|1")
run_ticks(2)
local arcadeFallback = state_text():find('"powerup_mode":"arcade"', 1, true) ~= nil
report("set_powerups_keeps_mode",
  abilitiesLobby and keptAbilities and switchedOff and arcadeFallback,
  string.format("abilities=%s kept=%s off=%s arcade=%s",
    tostring(abilitiesLobby), tostring(keptAbilities), tostring(switchedOff), tostring(arcadeFallback)))

local lockStarted = start_race({ 0, 1 }, { powerup_mode = "arcade" })
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
send_cmd("SET_POWERUP_MODE|abilities")
run_ticks(1)
local stillArcade = state_text():find('"powerup_mode":"arcade"', 1, true) ~= nil
reset_logs()
ke_onPowerupClaim(0, "lockbonus|time_bonus|0|0|0")
ke_onPowerup(0, "time_bonus|lockbonus")
local sphereWorkedDuringLock = part_num(0, "penalty_sec") == -5
ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
run_ticks(2)
local appliedAfterRace = state_text():find('"powerup_mode":"abilities"', 1, true) ~= nil
report("mid_race_powerup_mode_deferred",
  lockStarted and stillArcade and sphereWorkedDuringLock and appliedAfterRace,
  string.format("stillArcade=%s worked=%s after=%s state=%s",
    tostring(stillArcade), tostring(sphereWorkedDuringLock), tostring(appliedAfterRace), state_text()))

-- ---------------------------------------------------------------------------
-- 4. Crash feed: phase/participant/speed validation and throttle.
-- ---------------------------------------------------------------------------
stop_race()
set_world({ 0, 1 })
write_settings({ powerup_mode = "off" })
write_pool("covet|Ibishu Covet|base_a\n")
reset_logs()
ke_onChatMessage(0, players[0], "/race")
ke_onCrash(0, "120|0")
local crashCountdownIgnored = chat_count("[Авария]") == 0
local crashStarted = to_racing(40)
reset_logs()
ke_onCrash(0, "nan|0")
ke_onCrash(0, "500|0")
ke_onCrash(0, "-5|0")
ke_onCrash(0, "abc|0")
local invalidCrashIgnored = chat_count("[Авария]") == 0
ke_onCrash(0, "120|0")
local firstCrash = chat_count("[Авария]") == 1
ke_onCrash(0, "120|0")
local throttledCrash = chat_count("[Авария]") == 1
advance(1)
ke_onCrash(0, "120|55")
local otherCrash = chat_count("[Авария]") == 2 and chat_contains("впечатался")
local beforeForeign = chat_count("[Авария]")
ke_onCrash(5, "120|0")
local foreignIgnored = chat_count("[Авария]") == beforeForeign
advance(6)
ke_onArrived(0, "")
reset_logs()
ke_onCrash(0, "120|0")
local finishedIgnored = chat_count("[Авария]") == 0
report("crash_validation_and_throttle",
  crashCountdownIgnored and crashStarted and invalidCrashIgnored and firstCrash
    and throttledCrash and otherCrash and foreignIgnored and finishedIgnored,
  string.format("countdown=%s started=%s invalid=%s first=%s throttled=%s other=%s foreign=%s finished=%s",
    tostring(crashCountdownIgnored), tostring(crashStarted), tostring(invalidCrashIgnored),
    tostring(firstCrash), tostring(throttledCrash), tostring(otherCrash),
    tostring(foreignIgnored), tostring(finishedIgnored)))

-- ---------------------------------------------------------------------------
-- 5. Derby: relative closing speed, 20 km/h floor, clamped score.
-- ---------------------------------------------------------------------------
local derbyStarted = start_race({ 0, 1 }, { format = "derby" }, "/derby")
advance(13)
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 10, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 10, y = 0, z = 0 } }
reset_logs()
ke_onPlayerHit(0, "300|1")
report("derby_relative_zero_no_points",
  derbyStarted and chat_count("очков") == 0 and incident_count("contact") == 0
    and part_num(0, "damage_points") == 0,
  string.format("chat=%s inc=%d", table.concat(sent, " | "), incident_count("contact")))
vehicles[1].vel = { x = 0, y = 0, z = 0 }
reset_logs()
ke_onPlayerHit(0, "0|1")
report("derby_relative_speed_used",
  chat_contains("+14 очков") and part_num(0, "damage_points") == 14,
  string.format("chat=%s damage=%s", table.concat(sent, " | "), tostring(part_num(0, "damage_points"))))
advance(2)
vehicles[0] = nil
vehicles[1] = nil
reset_logs()
ke_onPlayerHit(0, "10|1")
ke_onPlayerHit(0, "0|1")
snapshot()
report("derby_low_speed_floor",
  chat_count("очков") == 0 and part_num(0, "damage_points") == 14,
  table.concat(sent, " | "))
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
reset_logs()
ke_onVehicleEdited(0, "0-0", "")
snapshot()
report("derby_score_clamped_nonnegative",
  part_num(0, "repair_points") == 20 and part_num(0, "score") == 0,
  string.format("repair=%s score=%s", tostring(part_num(0, "repair_points")), tostring(part_num(0, "score"))))

-- Derby edit also consumes reset-limit fairness.
local derbyFairStarted = start_race({ 0, 1 }, { format = "derby", reset_limit = 2 }, "/derby")
advance(13)
reset_logs()
ke_onVehicleEdited(0, "0-0", "")
local fair1 = last_event_data("ke_fairness_reset", 0)
ke_onVehicleEdited(0, "0-0", "")
local fair2 = last_event_data("ke_fairness_reset", 0)
ke_onVehicleEdited(0, "0-0", "")
snapshot()
report("derby_edit_fairness_reset_limit",
  derbyFairStarted and fair1 == "1|2|warn" and fair2 == "2|2|warn"
    and event_count("ke_fairness_reset", 0, "3|2|dq") == 0
    and event_count("ke_fairness_reset", -1, "3|2|dq") == 1
    and event_count("ke_disq", 0) == 1
    and part_bool(0, "disq") and part_num(0, "resets") == 3
    and state_text():find('"dq_reason":"reset_limit"', 1, true) ~= nil,
  string.format("fair1=%s fair2=%s disq=%s resets=%s state=%s",
    tostring(fair1), tostring(fair2), tostring(part_bool(0, "disq")),
    tostring(part_num(0, "resets")), state_text()))

-- ---------------------------------------------------------------------------
-- 6. Repair modes: allowed repairs/checkpoint returns vs real resets.
-- ---------------------------------------------------------------------------
local allowStarted = start_race({ 0 }, { repair_mode = "allow", reset_limit = 2 })
advance(13)
reset_logs()
ke_onVehicleEdited(0, "0-0", "")
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("repair_allow_not_counted_as_reset",
  allowStarted and event_count("ke_fairness_reset") == 0
    and part_num(0, "resets") == 0 and part_num(0, "penalty_sec") == 0
    and not part_bool(0, "disq"),
  string.format("fair=%d resets=%s pen=%s", event_count("ke_fairness_reset"),
    tostring(part_num(0, "resets")), tostring(part_num(0, "penalty_sec"))))

local cpStarted = start_race({ 0 }, { repair_mode = "checkpoint", checkpoints = true, reset_limit = 2 })
advance(13)
reset_logs()
ke_onVehicleEdited(0, "0-0", "")
local cpAfterEdit = event_count("ke_repair_checkpoint")
ke_onVehicleReset(0, "0-0", "")
local cpAfterPair = event_count("ke_repair_checkpoint")
local fairAfterPair = event_count("ke_fairness_reset")
ke_onVehicleEdited(0, "0-0", "")
ke_onVehicleEdited(0, "0-0", "") -- duplicate callback consumed by pending window
local cpAfterDuplicateEdit = event_count("ke_repair_checkpoint")
ke_onVehicleReset(0, "0-0", "") -- real reset (pending was consumed above)
local realFair = last_event_data("ke_fairness_reset", 0)
local cpAfterReal = event_count("ke_repair_checkpoint")
snapshot()
local resetsAfterReal = part_num(0, "resets")
ke_onVehicleReset(0, "0-0", "") -- automatic return after real reset is absorbed
snapshot()
report("repair_checkpoint_pairing_and_real_reset",
  cpStarted and cpAfterEdit == 1 and cpAfterPair == 1 and fairAfterPair == 0
    and cpAfterDuplicateEdit == 2 and realFair == "1|2|warn" and cpAfterReal == 3
    and resetsAfterReal == 1 and part_num(0, "resets") == 1
    and event_count("ke_fairness_reset") == 1,
  string.format("cpEdit=%d cpPair=%d fairPair=%d cpDup=%d realFair=%s cpReal=%d resets=%s/%s fair=%d",
    cpAfterEdit, cpAfterPair, fairAfterPair, cpAfterDuplicateEdit, tostring(realFair),
    cpAfterReal, tostring(resetsAfterReal), tostring(part_num(0, "resets")),
    event_count("ke_fairness_reset")))

local penaltyStarted = start_race({ 0 }, { repair_mode = "penalty", reset_limit = 2 })
advance(13)
reset_logs()
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("repair_penalty_real_reset_counted",
  penaltyStarted and event_count("ke_fairness_reset", 0, "1|2|warn") == 1
    and part_num(0, "resets") == 1 and part_num(0, "penalty_sec") == 15,
  string.format("fair=%s resets=%s pen=%s", tostring(last_event_data("ke_fairness_reset", 0)),
    tostring(part_num(0, "resets")), tostring(part_num(0, "penalty_sec"))))

-- Recovery route protection must not hide a real reset callback.
local recoverStarted = start_race({ 0 }, { repair_mode = "penalty", reset_limit = 2 })
advance(13)
reset_logs()
ke_onRecoverReq(0, "")
local recoverAccepted = event_count("ke_recover_ok", 0) == 1
ke_onVehicleReset(0, "0-0", "")
snapshot()
report("recover_does_not_hide_real_reset",
  recoverStarted and recoverAccepted and event_count("ke_fairness_reset", 0, "1|2|warn") == 1
    and part_num(0, "resets") == 1 and part_num(0, "penalty_sec") == 15,
  string.format("rec=%s fair=%s resets=%s pen=%s", tostring(recoverAccepted),
    tostring(last_event_data("ke_fairness_reset", 0)),
    tostring(part_num(0, "resets")), tostring(part_num(0, "penalty_sec"))))

-- ---------------------------------------------------------------------------
-- 7. ke_arrived rejection messages are throttled; valid finish still works.
-- ---------------------------------------------------------------------------
local arrivedStarted = start_race({ 0 }, { checkpoints = true, powerup_mode = "off" })
advance(6)
ke_onCpTotal(0, "4")
ke_onCheckpoint(0, "1|4")
reset_logs()
ke_onArrived(0, "")
ke_onArrived(0, "")
local rejectOnce = chat_count("Финиш отклонён") == 1 and not part_bool(0, "finished")
advance(2)
ke_onArrived(0, "")
local rejectAgain = chat_count("Финиш отклонён") == 2 and not part_bool(0, "finished")
report("arrived_rejection_throttled",
  arrivedStarted and rejectOnce and rejectAgain,
  string.format("once=%s again=%s sent=%s", tostring(rejectOnce), tostring(rejectAgain),
    table.concat(sent, " | ")))

local validStarted = start_race({ 0 }, { checkpoints = false, powerup_mode = "off" })
advance(6)
reset_logs()
ke_onArrived(0, "")
report("valid_finish_not_broken_by_throttle",
  validStarted and part_bool(0, "finished") and chat_contains("финишировал"),
  table.concat(sent, " | "))

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
