-- Loads the real server plugin with a mock BeamMP API and exercises the
-- class-based vehicle abilities (ke_use_ability / ke_ability_state_req).
-- Run from a temporary directory that contains
-- Resources/Server/KunetskaEvents/{main.lua,admins.txt,
-- finish_point.txt,settings.txt} and a writable runtime/ directory.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local players = {}
local vehicles = {}
local sent = {}
local events = {}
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
print = function() end

local real_open, real_rename = io.open, os.rename
io.open = function(path, ...)
  if path:match("^/tmp/kunetska_") then return nil end
  return real_open(path, ...)
end
os.rename = function(source, target)
  if source:match("^/tmp/kunetska_") then return nil end
  os.remove(target)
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

local function clearEvents() events = {} end
local function clearSent() sent = {} end
local function reset() events = {}; sent = {} end

local function eventCount(name, pid, wantData)
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid)
      and (wantData == nil or tostring(ev.data) == tostring(wantData)) then
      n = n + 1
    end
  end
  return n
end

local function lastEvent(name, pid)
  for i = #events, 1, -1 do
    local ev = events[i]
    if ev.event == name and (pid == nil or ev.pid == pid) then return ev end
  end
  return nil
end

local function lastEventData(name, pid)
  local ev = lastEvent(name, pid)
  return ev and tostring(ev.data or "") or nil
end

local function hasEvent(name, pid, wantData)
  return eventCount(name, pid, wantData) > 0
end

local function chatAny(needle)
  for _, msg in ipairs(sent) do
    if msg:find(needle, 1, true) then return true end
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

local function writeRuntime(name, content)
  local f = assert(io.open(runtime .. name, "w"))
  f:write(content)
  f:close()
end

local function writePluginFile(name, content)
  local f = assert(io.open("Resources/Server/KunetskaEvents/" .. name, "w"))
  f:write(content)
  f:close()
end

local function state_phase()
  return (readRuntime("state.json") or ""):match('"phase":"([^"]+)"') or ""
end

local function state_text()
  return readRuntime("state.json") or ""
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

local function run_ticks(count)
  for _ = 1, count do
    advance(1)
    ke_onTick()
  end
end

local function write_settings(opts)
  opts = opts or {}
  writePluginFile("settings.txt",
    "language=" .. (opts.language or "ru") .. "\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. (opts.format or "sprint") .. "\n"
    .. "random_start=0\n"
    .. "bomzh_filter=0\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=30\n"
    .. "checkpoints_enabled=0\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=" .. (opts.powerup_mode or "abilities") .. "\n"
    .. "balance_enabled=0\n"
    .. "finish_radius=15\n"
    .. "sabotage_target=" .. (opts.sabotage_target or "top_self") .. "\n")
end

local function write_pool(content)
  writePluginFile("active_pool.txt", content)
end

local function write_classes(content)
  writeRuntime("vehicle_classes.txt", content)
end

local function send_cmd(line)
  writeRuntime("cmd.txt", line .. "\n")
  advance(1)
  ke_onTick()
end

local function ensure_idle()
  if state_phase() ~= "idle" then
    ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
    run_ticks(1)
  end
end

-- Starts a race with a controlled pool/class file and ticks through the
-- countdown. Pass classLine = false to remove vehicle_classes.txt.
local function start_race(model, classLine, opts)
  ensure_idle()
  write_settings(opts)
  write_pool(model .. "|Test Car|base\n")
  if classLine == false then
    os.remove(runtime .. "vehicle_classes.txt")
  else
    write_classes(classLine)
  end
  reset()
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  run_ticks(8)
  return state_phase() == "racing"
end

local function start_derby(model, classLine, opts)
  ensure_idle()
  opts = opts or {}
  opts.format = "derby"
  write_settings(opts)
  write_pool(model .. "|Test Car|base\n")
  if classLine == false then
    os.remove(runtime .. "vehicle_classes.txt")
  else
    write_classes(classLine)
  end
  reset()
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  run_ticks(8)
  return state_phase() == "racing"
end

local function slot_count(payload)
  local rest = tostring(payload or ""):match("^[^|]+|(.*)$") or ""
  local n = 0
  for token in rest:gmatch("[^|]+") do
    if token:match("^[%w_]+:%d+:%d+$") then n = n + 1 end
  end
  return n
end

local function roster_contains(payload, entry)
  return tostring(payload or ""):find(entry, 1, true) ~= nil
end

-- 0. Event registration -----------------------------------------------------
report("ability_events_registered",
  registered["ke_ability_state_req"] == "ke_onAbilityStateReq"
    and registered["ke_use_ability"] == "ke_onUseAbility",
  tostring(registered["ke_ability_state_req"]) .. "/" .. tostring(registered["ke_use_ability"]))

-- 1. Idle state: always "off", use is silent for non-participants -----------
set_world({ 0, 1, 2 })
reset()
ke_onAbilityStateReq(0, "")
report("state_req_off_idle", lastEventData("ke_ability_roster", 0) == "off",
  tostring(lastEventData("ke_ability_roster", 0)))

reset()
local okIdle, errIdle = pcall(ke_onUseAbility, 0, "1")
report("use_idle_ignored", okIdle and #events == 0,
  string.format("err=%s events=%d", tostring(errIdle), #events))

-- 2. Countdown: off, unavailable; GO sends rosters to all participants ------
write_settings({})
write_pool("Covet|Test Car|base\n")
write_classes("covet|passenger\n")
reset()
ke_onChatMessage(0, players[0], "/race")
report("race_enters_countdown", state_phase() == "countdown", state_phase())

reset()
ke_onAbilityStateReq(0, "")
report("state_req_off_countdown", lastEventData("ke_ability_roster", 0) == "off",
  tostring(lastEventData("ke_ability_roster", 0)))

reset()
ke_onUseAbility(0, "1")
report("use_unavailable_countdown",
  hasEvent("ke_ability_denied", 0, "unavailable") and eventCount("ke_ability_effect") == 0,
  tostring(lastEventData("ke_ability_denied", 0)))

local PASSENGER_ROSTER = "passenger|nitro:25:0|shield:45:0|freeze_rival:55:0|misfire:40:0|trampoline:90:0"
reset()
run_ticks(8)
report("race_reaches_racing", state_phase() == "racing", state_phase())
local go0 = lastEventData("ke_ability_roster", 0)
local go1 = lastEventData("ke_ability_roster", 1)
local go2 = lastEventData("ke_ability_roster", 2)
report("go_sends_roster_to_participants",
  go0 == PASSENGER_ROSTER and go1 == PASSENGER_ROSTER and go2 == PASSENGER_ROSTER,
  string.format("p0=%s p1=%s p2=%s", tostring(go0), tostring(go1), tostring(go2)))

-- Late non-participant and invalid slots.
players[9] = "Player9"
reset()
ke_onAbilityStateReq(9, "")
report("state_req_off_non_participant", lastEventData("ke_ability_roster", 9) == "off",
  tostring(lastEventData("ke_ability_roster", 9)))
reset()
local okForeign = pcall(ke_onUseAbility, 9, "1")
report("use_foreign_pid_silent", okForeign and #events == 0,
  string.format("err=%s events=%d", tostring(okForeign), #events))

reset()
local invalidOk = true
for _, bad in ipairs({ "0", "6", "abc", "", "1.5", "-1" }) do
  local ok = pcall(ke_onUseAbility, 0, bad)
  if not ok then invalidOk = false end
end
pcall(ke_onUseAbility, 0, nil)
report("invalid_slots_ignored", invalidOk and #events == 0,
  string.format("events=%d first=%s", #events, events[1] and events[1].event or ""))

-- 3. Self abilities: nitro / shield, cooldown, roster remaining, expiry ------
reset()
ke_onUseAbility(0, "1")
local nitroRoster = lastEventData("ke_ability_roster", 0)
report("nitro_success_effect_and_cooldown",
  hasEvent("ke_ability_effect", 0, "nitro")
    and roster_contains(nitroRoster, "passenger|nitro:25:25|")
    and not chatAny("Способности"),
  string.format("effect=%d roster=%s", eventCount("ke_ability_effect", 0, "nitro"), tostring(nitroRoster)))

reset()
ke_onUseAbility(0, "1")
report("nitro_immediate_repeat_denied_cooldown",
  hasEvent("ke_ability_denied", 0, "cooldown")
    and eventCount("ke_ability_effect") == 0,
  tostring(lastEventData("ke_ability_denied", 0)))

advance(1)
reset()
ke_onAbilityStateReq(0, "")
report("roster_shows_nitro_remaining",
  roster_contains(lastEventData("ke_ability_roster", 0), "nitro:25:24|"),
  tostring(lastEventData("ke_ability_roster", 0)))

advance(24)
reset()
ke_onUseAbility(0, "1")
report("nitro_usable_after_cooldown",
  hasEvent("ke_ability_effect", 0, "nitro")
    and roster_contains(lastEventData("ke_ability_roster", 0), "nitro:25:25|"),
  tostring(lastEventData("ke_ability_roster", 0)))

advance(1)
reset()
ke_onUseAbility(0, "2")
local shieldRoster = lastEventData("ke_ability_roster", 0)
report("shield_success_effect_and_cooldown",
  hasEvent("ke_ability_effect", 0, "shield")
    and roster_contains(shieldRoster, "shield:45:45|")
    and not chatAny("Способности"),
  string.format("effect=%d roster=%s", eventCount("ke_ability_effect", 0, "shield"), tostring(shieldRoster)))

-- Shield now protects pid 0 from pid 1's target abilities.
reset()
ke_onUseAbility(1, "3")
report("shield_blocks_freeze_target",
  hasEvent("ke_ability_denied", 1, "target_shielded")
    and eventCount("ke_freeze_temp") == 0,
  tostring(lastEventData("ke_ability_denied", 1)))
reset()
ke_onAbilityStateReq(1, "")
report("shield_block_keeps_cooldown_free",
  roster_contains(lastEventData("ke_ability_roster", 1), "freeze_rival:55:0|"),
  tostring(lastEventData("ke_ability_roster", 1)))

advance(1)
reset()
ke_onUseAbility(1, "4")
report("shield_blocks_misfire_debuff",
  hasEvent("ke_ability_denied", 1, "target_shielded")
    and eventCount("ke_target_debuff") == 0,
  string.format("denied=%s debuffs=%d", tostring(lastEventData("ke_ability_denied", 1)), eventCount("ke_target_debuff")))
reset()
ke_onAbilityStateReq(1, "")
report("shield_blocks_keep_misfire_cooldown_free",
  roster_contains(lastEventData("ke_ability_roster", 1), "misfire:40:0|"),
  tostring(lastEventData("ke_ability_roster", 1)))

-- Shield was applied at T; at T+10 the exact boundary is back to vulnerable.
advance(9)
ke_onPosUpdate(0, "500")
ke_onPosUpdate(1, "1000")
ke_onPosUpdate(2, "1500")

-- 4. Target abilities: standings targeting, payloads, chat, independence ----
reset()
ke_onUseAbility(0, "3")
local freezeTarget = lastEvent("ke_freeze_temp")
report("leader_targets_second_place_freeze",
  freezeTarget ~= nil and freezeTarget.pid == 1 and tostring(freezeTarget.data) == "2"
    and eventCount("ke_freeze_temp", 2) == 0
    and hasEvent("ke_ability_roster", 0, "passenger|nitro:25:14|shield:45:35|freeze_rival:55:55|misfire:40:0|trampoline:90:0")
    and chatAny("[Способности] Player0 применил «Стоп-соперник» против Player1!"),
  string.format("pid=%s data=%s roster=%s", tostring(freezeTarget and freezeTarget.pid),
    tostring(freezeTarget and freezeTarget.data), tostring(lastEventData("ke_ability_roster", 0))))

reset()
ke_onUseAbility(1, "4")
local misfireTarget = lastEvent("ke_target_debuff")
report("nonleader_targets_leader_misfire",
  misfireTarget ~= nil and misfireTarget.pid == 0 and tostring(misfireTarget.data) == "misfire|10"
    and eventCount("ke_target_debuff", 2) == 0
    and roster_contains(lastEventData("ke_ability_roster", 1), "misfire:40:40|")
    and roster_contains(lastEventData("ke_ability_roster", 1), "freeze_rival:55:0|")
    and chatAny("[Способности] Player1 применил «Троит двигатель» против Player0!"),
  string.format("pid=%s data=%s roster=%s", tostring(misfireTarget and misfireTarget.pid),
    tostring(misfireTarget and misfireTarget.data), tostring(lastEventData("ke_ability_roster", 1))))

-- Trampoline is a self ability with a long 90 s cooldown.
reset()
ke_onUseAbility(2, "5")
report("passenger_trampoline_self_effect",
  hasEvent("ke_ability_effect", 2, "trampoline")
    and roster_contains(lastEventData("ke_ability_roster", 2), "trampoline:90:90")
    and not chatAny("Способности"),
  string.format("effect=%d roster=%s", eventCount("ke_ability_effect", 2, "trampoline"),
    tostring(lastEventData("ke_ability_roster", 2))))

-- Paired ability cooldowns are independent on the same caster.
reset()
ke_onAbilityStateReq(0, "")
local p0Roster = lastEventData("ke_ability_roster", 0)
report("ability_cooldowns_independent",
  roster_contains(p0Roster, "nitro:25:14|")
    and roster_contains(p0Roster, "shield:45:35|")
    and roster_contains(p0Roster, "freeze_rival:55:55|")
    and roster_contains(p0Roster, "misfire:40:0|"),
  tostring(p0Roster))

-- Target cooldown denial keeps the remaining timer unchanged.
advance(1)
reset()
ke_onUseAbility(0, "3")
report("target_cooldown_denied",
  hasEvent("ke_ability_denied", 0, "cooldown")
    and eventCount("ke_freeze_temp") == 0,
  tostring(lastEventData("ke_ability_denied", 0)))
reset()
ke_onAbilityStateReq(0, "")
report("target_cooldown_remaining_after_denial",
  roster_contains(lastEventData("ke_ability_roster", 0), "freeze_rival:55:54|"),
  tostring(lastEventData("ke_ability_roster", 0)))

-- 5. Rosters for every vehicle class, case-insensitive lookup, fallbacks -----
local class_cases = {
  { model = "COVET", class = "passenger", count = 5,
    payload = "passenger|nitro:25:0|shield:45:0|freeze_rival:55:0|misfire:40:0|trampoline:90:0" },
  { model = "pickup", class = "pickup_van", count = 5,
    payload = "pickup_van|nitro:25:0|shield:45:0|misfire:40:0|fuel_leak:50:0|trampoline:90:0" },
  { model = "truck", class = "truck", count = 4,
    payload = "truck|nitro:25:0|shield:45:0|freeze_rival:55:0|trampoline:90:0" },
  { model = "bus", class = "bus", count = 4,
    payload = "bus|shield:45:0|freeze_rival:55:0|misfire:40:0|trampoline:90:0" },
  { model = "offroad", class = "offroad", count = 5,
    payload = "offroad|nitro:25:0|shield:45:0|freeze_rival:55:0|flat_tire:55:0|trampoline:90:0" },
  { model = "othercar", class = "other", count = 4,
    payload = "other|nitro:25:0|shield:45:0|freeze_rival:55:0|trampoline:90:0" },
}
set_world({ 0 })
for _, case in ipairs(class_cases) do
  local started = start_race(case.model, case.model:lower() .. "|" .. case.class .. "\n")
  reset()
  ke_onAbilityStateReq(0, "")
  local data = lastEventData("ke_ability_roster", 0)
  local ok = started and data == case.payload and slot_count(data) == case.count
  report("class_roster_" .. case.class, ok,
    string.format("started=%s data=%s slots=%d", tostring(started), tostring(data), slot_count(data)))
  if case.class == "truck" then
    reset()
    ke_onUseAbility(0, "5")
    report("truck_out_of_roster_slot_ignored", #events == 0,
      events[1] and events[1].event or "")
  end
end

-- Pickup/van has fuel_leak on slot 4 and can target the leader.
set_world({ 0, 1 })
local pickupLeakStarted = start_race("pickup", "pickup|pickup_van\n")
ke_onPosUpdate(0, "500")
ke_onPosUpdate(1, "1000")
reset()
ke_onUseAbility(1, "4")
local pickupLeak = lastEvent("ke_target_debuff")
report("pickup_fuel_leak_targets_leader",
  pickupLeakStarted and pickupLeak ~= nil and pickupLeak.pid == 0
    and tostring(pickupLeak.data) == "fuel_leak|15"
    and roster_contains(lastEventData("ke_ability_roster", 1), "fuel_leak:50:50")
    and chatAny("[Способности] Player1 применил «Течь топлива» против Player0!"),
  string.format("pid=%s data=%s roster=%s", tostring(pickupLeak and pickupLeak.pid),
    tostring(pickupLeak and pickupLeak.data), tostring(lastEventData("ke_ability_roster", 1))))

-- Lookup is case-insensitive on both sides (KOVET above used lowercase file).
local startedMissing = start_race("covet", false)
reset()
ke_onAbilityStateReq(0, "")
report("vehicle_classes_missing_fallback_other",
  startedMissing
    and lastEventData("ke_ability_roster", 0) == "other|nitro:25:0|shield:45:0|freeze_rival:55:0|trampoline:90:0",
  tostring(lastEventData("ke_ability_roster", 0)))

local startedUnknown = start_race("covet", "covet|spaceship\n")
reset()
ke_onAbilityStateReq(0, "")
report("vehicle_classes_unknown_fallback_other",
  startedUnknown
    and lastEventData("ke_ability_roster", 0) == "other|nitro:25:0|shield:45:0|freeze_rival:55:0|trampoline:90:0",
  tostring(lastEventData("ke_ability_roster", 0)))

-- 6. flat_tire payload on offroad -------------------------------------------
set_world({ 0, 1 })
local offroadStarted = start_race("offroad", "offroad|offroad\n")
ke_onPosUpdate(0, "500")
ke_onPosUpdate(1, "1000")
reset()
ke_onUseAbility(0, "4")
local flatEv = lastEvent("ke_target_debuff", 1)
report("offroad_flat_tire_payload",
  offroadStarted and flatEv ~= nil and tostring(flatEv.data) == "flat_tire|1"
    and roster_contains(lastEventData("ke_ability_roster", 0), "flat_tire:55:55")
    and chatAny("[Способности] Player0 применил «Прокол колеса» против Player1!"),
  string.format("ev=%s roster=%s", tostring(flatEv and flatEv.data),
    tostring(lastEventData("ke_ability_roster", 0))))

-- 7. No target: single active driver; cooldown stays untouched --------------
set_world({ 0 })
local soloStarted = start_race("covet", "covet|passenger\n")
reset()
ke_onUseAbility(0, "3")
report("no_target_denied_without_cooldown",
  soloStarted and hasEvent("ke_ability_denied", 0, "no_target")
    and eventCount("ke_freeze_temp") == 0,
  tostring(lastEventData("ke_ability_denied", 0)))
reset()
ke_onAbilityStateReq(0, "")
report("no_target_roster_unchanged",
  roster_contains(lastEventData("ke_ability_roster", 0), "freeze_rival:55:0|"),
  tostring(lastEventData("ke_ability_roster", 0)))

-- 8. Finished/disqualified participants cannot cast, be cast on, or get roster
set_world({ 0, 1 })
local finishCastStarted = start_race("covet", "covet|passenger\n")
advance(13)
reset()
ke_onArrived(1, "")
report("finished_player_finishes", eventCount("ke_stop") == 0 and state_phase() == "racing",
  state_phase())
reset()
ke_onAbilityStateReq(1, "")
local finRoster = lastEventData("ke_ability_roster", 1)
reset()
ke_onUseAbility(1, "1")
report("finished_player_cannot_use",
  finishCastStarted and finRoster == "off"
    and hasEvent("ke_ability_denied", 1, "unavailable")
    and eventCount("ke_ability_effect") == 0,
  string.format("roster=%s denied=%s", tostring(finRoster), tostring(lastEventData("ke_ability_denied", 1))))
reset()
ke_onUseAbility(0, "3")
report("finished_player_not_targetable",
  hasEvent("ke_ability_denied", 0, "no_target")
    and eventCount("ke_freeze_temp") == 0,
  tostring(lastEventData("ke_ability_denied", 0)))
reset()
ke_onAbilityStateReq(0, "")
report("finished_target_no_cooldown",
  roster_contains(lastEventData("ke_ability_roster", 0), "freeze_rival:55:0|"),
  tostring(lastEventData("ke_ability_roster", 0)))

set_world({ 0, 1 })
local disqStarted = start_race("covet", "covet|passenger\n")
ke_onDnf(0, "engine")
reset()
ke_onAbilityStateReq(0, "")
local disqRoster = lastEventData("ke_ability_roster", 0)
reset()
ke_onUseAbility(0, "1")
report("disqualified_player_cannot_use",
  disqStarted and state_phase() == "racing" and disqRoster == "off"
    and hasEvent("ke_ability_denied", 0, "unavailable")
    and eventCount("ke_ability_effect") == 0,
  string.format("phase=%s roster=%s denied=%s", state_phase(), tostring(disqRoster),
    tostring(lastEventData("ke_ability_denied", 0))))
reset()
ke_onUseAbility(1, "3")
report("disqualified_player_not_targetable",
  hasEvent("ke_ability_denied", 1, "no_target")
    and eventCount("ke_freeze_temp") == 0,
  tostring(lastEventData("ke_ability_denied", 1)))

-- 9. Random targeting uses random active rival, not fixed standings leader --
set_world({ 0, 1, 2 })
local randomStarted = start_race("covet", "covet|passenger\n")
send_cmd("SET_SABOTAGE_TARGET|random")
ke_onPosUpdate(0, "500")
ke_onPosUpdate(1, "1000")
ke_onPosUpdate(2, "1500")
local real_random = math.random
math.random = function(a, b) return a end
reset()
ke_onUseAbility(0, "3")
math.random = real_random
local randA = lastEvent("ke_freeze_temp")
report("random_target_first_candidate",
  randomStarted and randA ~= nil and randA.pid == 1 and eventCount("ke_freeze_temp", 2) == 0,
  tostring(randA and randA.pid))

advance(56)
ke_onPosUpdate(0, "500")
ke_onPosUpdate(1, "1000")
ke_onPosUpdate(2, "1500")
math.random = function(a, b) return b end
reset()
ke_onUseAbility(0, "3")
math.random = real_random
local randB = lastEvent("ke_freeze_temp")
report("random_target_can_pick_other_active",
  randB ~= nil and randB.pid == 2 and eventCount("ke_freeze_temp", 1) == 0
    and chatAny("Player2"),
  tostring(randB and randB.pid))

-- 10. Derby: abilities allowed, mid-race mode switch is deferred ------------
set_world({ 0, 1 })
local derbyStarted = start_derby("covet", "covet|passenger\n")
ke_onPosUpdate(0, "500")
ke_onPosUpdate(1, "1000")
-- Switching to a sphere mode during an active race must not desync clients:
-- the current abilities mode stays active and sphere effects are rejected.
send_cmd("SET_POWERUP_MODE|arcade")
reset()
ke_onPowerup(1, "derby_armor")
report("derby_mid_race_mode_switch_deferred",
  derbyStarted and #events == 0 and #sent == 0
    and state_text():find('"powerup_mode":"abilities"', 1, true) ~= nil,
  string.format("events=%d sent=%d state=%s", #events, #sent, state_text()))
reset()
ke_onUseAbility(0, "3")
local derbyFreeze = lastEvent("ke_freeze_temp")
report("derby_ability_allowed_after_deferred_switch",
  derbyFreeze ~= nil and derbyFreeze.pid == 1 and tostring(derbyFreeze.data) == "2"
    and roster_contains(lastEventData("ke_ability_roster", 0), "freeze_rival:55:55|"),
  string.format("pid=%s roster=%s", tostring(derbyFreeze and derbyFreeze.pid),
    tostring(lastEventData("ke_ability_roster", 0))))

-- Once the race ends, the deferred mode is applied.
ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
run_ticks(2)
report("deferred_mode_applies_after_race",
  state_phase() == "idle" and state_text():find('"powerup_mode":"arcade"', 1, true) ~= nil,
  string.format("phase=%s state=%s", state_phase(), state_text()))

-- 11. Drag / powerup_mode off / lobby switches / new mode names -------------
set_world({ 0, 1 })
local dragStarted = start_race("covet", "covet|passenger\n")
send_cmd("SET_RACE_FORMAT|drag")
reset()
ke_onAbilityStateReq(0, "")
local dragRoster = lastEventData("ke_ability_roster", 0)
reset()
ke_onUseAbility(0, "1")
report("drag_disables_abilities",
  dragStarted and dragRoster == "off"
    and hasEvent("ke_ability_denied", 0, "unavailable")
    and eventCount("ke_ability_effect") == 0,
  string.format("roster=%s denied=%s", tostring(dragRoster), tostring(lastEventData("ke_ability_denied", 0))))

send_cmd("SET_RACE_FORMAT|sprint")
ensure_idle()
send_cmd("SET_POWERUP_MODE|off")
run_ticks(2)
report("lobby_powerup_mode_off",
  state_text():find('"powerup_mode":"off"', 1, true) ~= nil, state_text())
local offStarted = start_race("covet", "covet|passenger\n", { powerup_mode = "off" })
reset()
ke_onAbilityStateReq(0, "")
local offRoster = lastEventData("ke_ability_roster", 0)
reset()
ke_onUseAbility(0, "1")
report("powerup_mode_off_disables_abilities",
  offStarted and offRoster == "off" and hasEvent("ke_ability_denied", 0, "unavailable")
    and eventCount("ke_ability_effect") == 0,
  string.format("roster=%s denied=%s", tostring(offRoster), tostring(lastEventData("ke_ability_denied", 0))))

-- Sphere modes must keep the old pickups and must not expose class abilities.
ensure_idle()
send_cmd("SET_POWERUP_MODE|arcade")
run_ticks(2)
report("lobby_powerup_mode_arcade",
  state_text():find('"powerup_mode":"arcade"', 1, true) ~= nil, state_text())
local sphereStarted = start_race("covet", "covet|passenger\n", { powerup_mode = "arcade" })
reset()
ke_onAbilityStateReq(0, "")
local sphereRoster = lastEventData("ke_ability_roster", 0)
reset()
ke_onUseAbility(0, "1")
report("powerup_mode_spheres_disables_abilities",
  sphereStarted and sphereRoster == "off" and hasEvent("ke_ability_denied", 0, "unavailable")
    and eventCount("ke_ability_effect") == 0,
  string.format("roster=%s denied=%s", tostring(sphereRoster), tostring(lastEventData("ke_ability_denied", 0))))

ensure_idle()
send_cmd("SET_POWERUP_MODE|abilities")
run_ticks(2)
report("lobby_powerup_mode_abilities",
  state_text():find('"powerup_mode":"abilities"', 1, true) ~= nil, state_text())
local abilitiesStarted = start_race("covet", "covet|passenger\n", { powerup_mode = "abilities" })
reset()
ke_onAbilityStateReq(0, "")
report("powerup_mode_abilities_enables",
  abilitiesStarted and lastEventData("ke_ability_roster", 0) == PASSENGER_ROSTER,
  tostring(lastEventData("ke_ability_roster", 0)))

-- The abilities mode from settings.txt enables class abilities.
set_world({ 0 })
local newModeStarted = start_race("covet", "covet|passenger\n", { powerup_mode = "abilities" })
reset()
ke_onAbilityStateReq(0, "")
report("new_powerup_mode_enabled",
  newModeStarted and lastEventData("ke_ability_roster", 0) == PASSENGER_ROSTER,
  tostring(lastEventData("ke_ability_roster", 0)))

set_world({ 0 })
local settingsOffStarted = start_race("covet", "covet|passenger\n", { powerup_mode = "off" })
reset()
ke_onAbilityStateReq(0, "")
report("settings_powerup_off_disables",
  settingsOffStarted and lastEventData("ke_ability_roster", 0) == "off",
  tostring(lastEventData("ke_ability_roster", 0)))

-- 12. Stop/finish sends "off"; a new race resets cooldowns -------------------
set_world({ 0, 1, 2 })
local stopStarted = start_race("covet", "covet|passenger\n")
reset()
ke_onUseAbility(0, "1")
local usedRoster = lastEventData("ke_ability_roster", 0)
reset()
ke_onChatMessage(0, players[0], "/stoprace")
local stopOff0 = lastEventData("ke_ability_roster", 0)
local stopOff1 = lastEventData("ke_ability_roster", 1)
local stopOff2 = lastEventData("ke_ability_roster", 2)
report("stop_sends_off_to_participants",
  stopStarted and roster_contains(usedRoster, "nitro:25:25|")
    and stopOff0 == "off" and stopOff1 == "off" and stopOff2 == "off"
    and state_phase() == "idle",
  string.format("used=%s offs=%s/%s/%s phase=%s", tostring(usedRoster),
    tostring(stopOff0), tostring(stopOff1), tostring(stopOff2), state_phase()))

local resetStarted = start_race("covet", "covet|passenger\n")
reset()
ke_onAbilityStateReq(0, "")
report("new_race_resets_cooldowns",
  resetStarted and lastEventData("ke_ability_roster", 0) == PASSENGER_ROSTER,
  tostring(lastEventData("ke_ability_roster", 0)))

set_world({ 0 })
local finishStarted = start_race("covet", "covet|passenger\n")
advance(13)
reset()
ke_onArrived(0, "")
local finishOff = lastEventData("ke_ability_roster", 0)
report("finish_sends_off_to_participants",
  finishStarted and state_phase() == "finished" and finishOff == "off"
    and hasEvent("ke_stop"),
  string.format("phase=%s roster=%s", state_phase(), tostring(finishOff)))

-- 13. English localization of ability names ---------------------------------
set_world({ 0, 1 })
local enStarted = start_race("covet", "covet|passenger\n", { language = "en" })
ke_onPosUpdate(0, "500")
ke_onPosUpdate(1, "1000")
reset()
ke_onUseAbility(0, "3")
report("english_ability_broadcast",
  enStarted and chatAny("[Abilities] Player0 used Freeze Rival on Player1!"),
  tostring(sent[1]))

results_text = table.concat(lines, "\n")
results_fail = failures
