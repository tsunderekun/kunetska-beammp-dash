-- Loads the real server plugin with a mock BeamMP API and exercises temporary
-- ghosting: 12 s at GO, 12 s after recovery/checkpoint return, ke_ghost
-- broadcast and contact ignoring for ghosted attackers and targets. Run from a temporary
-- directory with Resources/Server/KunetskaEvents/{main.lua,admins.txt,...} and
-- a writable runtime/ directory. No game client is involved.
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
  TriggerClientEvent = function(pid, event, data)
    events[#events + 1] = { pid = pid, event = event, data = data }
  end,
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

local function part_text(pid)
  return state_text():match('"pid":' .. tostring(pid) .. ',"name":"[^"]*"[^}]*') or ""
end
local function part_num(pid, key)
  local segment = part_text(pid)
  return tonumber(segment:match('"' .. key .. '":([%-%d%.]+)'))
end

local function reset_logs()
  sent = {}
  events = {}
end

local function event_count(name, pid, data)
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == name
      and (pid == nil or ev.pid == pid)
      and (data == nil or tostring(ev.data) == tostring(data)) then
      n = n + 1
    end
  end
  return n
end

local function event_data(name, pid)
  local last = nil
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid) then
      last = tostring(ev.data or "")
    end
  end
  return last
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

local function chat_has(needle, from)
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

local function write_settings(format, checkpoints, extra)
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. format .. "\n"
    .. "random_start=0\n"
    .. "bomzh_filter=1\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=120\n"
    .. "checkpoints_enabled=" .. (checkpoints and "1" or "0") .. "\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=off\n"
    .. "balance_enabled=0\n"
    .. "finish_radius=15\n"
    .. (extra or "")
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

local function stop_race()
  if state_phase() ~= "idle" then
    ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
    ke_onTick()
  end
end

local function setup(format, checkpoints, ids, extra)
  stop_race()
  set_world(ids or { 0 })
  write_settings(format, checkpoints, extra)
  send_cmd("SET_RACE_FORMAT|" .. format)
  os.remove(runtime .. "events.ndjson")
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

local function close_fast_vehicles()
  vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 10, y = 0, z = 0 } }
  vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
end

write_pool("covet|Ibishu Covet|base_a\n")

-- 1. Start ghosting: a race collision report is ignored through the 11th
-- second after GO; after the 12 s window it is penalized again.
setup("sprint", false, { 0, 1 },
  "collision_mode=penalty\ncollision_both=1\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local startRaceOk = to_racing()
advance(1)
close_fast_vehicles()
reset_logs()
ke_onPlayerHit(0, "50|1")
local startIgnored1 = event_count("ke_penalty", 0) == 0
  and (part_num(0, "penalty_sec") or 0) == 0
  and incident_count("contact") == 0
advance(10)
reset_logs()
ke_onPlayerHit(0, "50|1")
local startIgnored11 = event_count("ke_penalty", 0) == 0
  and (part_num(0, "penalty_sec") or 0) == 0
  and incident_count("contact") == 0
local startIgnored = startIgnored1 and startIgnored11
advance(2)
reset_logs()
ke_onPlayerHit(0, "50|1")
local startAfter = event_count("ke_penalty", 0) == 1
  and part_num(0, "penalty_sec") == 10
report("go_ghost_ignores_contact_for_12s",
  startRaceOk and startIgnored and startAfter,
  "race=" .. tostring(startRaceOk) .. " ignored=" .. tostring(startIgnored)
    .. " at11=" .. tostring(startIgnored11)
    .. " after=" .. tostring(startAfter) .. " pen=" .. tostring(part_num(0, "penalty_sec")))
stop_race()

-- 2. Recovery sets ghost_until = now + 12, broadcasts ke_ghost pid|12 to
-- everyone, and ignores both the ghost's reports and reports against the
-- ghost through the 11th second; after 12 s contact is accepted again.
setup("sprint", false, { 0, 1 },
  "collision_mode=penalty\ncollision_both=1\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local recRaceOk = to_racing()
advance(10)
close_fast_vehicles()
reset_logs()
ke_onRecoverReq(0, "")
local recBroadcast = event_count("ke_ghost", -1, "0|12") == 1
  and event_count("ke_recover_ok", 0) == 1
  and part_num(0, "recoveries") == 1
local recGhostData = event_data("ke_ghost", -1)
advance(1)
reset_logs()
ke_onPlayerHit(0, "50|1")
ke_onPlayerHit(1, "50|0")
local recIgnored1 = event_count("ke_penalty", 0) == 0
  and event_count("ke_penalty", 1) == 0
  and (part_num(0, "penalty_sec") or 0) == 0
  and (part_num(1, "penalty_sec") or 0) == 0
  and incident_count("contact") == 0
advance(10)
reset_logs()
ke_onPlayerHit(0, "50|1")
ke_onPlayerHit(1, "50|0")
local recIgnored11 = event_count("ke_penalty", 0) == 0
  and event_count("ke_penalty", 1) == 0
  and (part_num(0, "penalty_sec") or 0) == 0
  and (part_num(1, "penalty_sec") or 0) == 0
  and incident_count("contact") == 0
local recIgnored = recIgnored1 and recIgnored11
advance(2)
reset_logs()
ke_onPlayerHit(1, "50|0")
local recAfter = event_count("ke_penalty", 1) == 1
  and part_num(1, "penalty_sec") == 10
  and (part_num(0, "penalty_sec") or 0) == 0
report("recover_broadcasts_ke_ghost_pid_12",
  recRaceOk and recBroadcast and recGhostData == "0|12",
  "race=" .. tostring(recRaceOk) .. " broadcast=" .. tostring(recBroadcast)
    .. " data=" .. tostring(recGhostData))
report("recover_ghost_ignores_attack_and_target_12s",
  recBroadcast and recIgnored and recAfter,
  "ignored=" .. tostring(recIgnored) .. " at11=" .. tostring(recIgnored11)
    .. " after=" .. tostring(recAfter)
    .. " pen0=" .. tostring(part_num(0, "penalty_sec"))
    .. " pen1=" .. tostring(part_num(1, "penalty_sec")))
stop_race()

-- 3. Checkpoint repair (edited and reset callbacks) broadcasts ke_ghost 0|12
-- and protects the returning player through the 11th second; after 12 s the
-- contact is penalized again.
setup("sprint", true, { 0, 1 },
  "repair_mode=checkpoint\ncollision_mode=penalty\ncollision_both=1\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local editRaceOk = to_racing()
advance(13)
close_fast_vehicles()
reset_logs()
ke_onVehicleEdited(0, "0-0", "")
local editSent = event_count("ke_repair_checkpoint", 0) == 1
  and event_count("ke_ghost", -1, "0|12") == 1
advance(1)
reset_logs()
ke_onPlayerHit(0, "50|1")
local editIgnored1 = event_count("ke_penalty", 0) == 0
  and (part_num(0, "penalty_sec") or 0) == 0
advance(10)
reset_logs()
ke_onPlayerHit(0, "50|1")
local editIgnored11 = event_count("ke_penalty", 0) == 0
  and (part_num(0, "penalty_sec") or 0) == 0
local editIgnored = editIgnored1 and editIgnored11
advance(2)
reset_logs()
ke_onPlayerHit(0, "50|1")
local editAfter = event_count("ke_penalty", 0) == 1
  and part_num(0, "penalty_sec") == 10
report("checkpoint_edit_broadcasts_ke_ghost_and_ignores_hit",
  editRaceOk and editSent and editIgnored and editAfter,
  "race=" .. tostring(editRaceOk) .. " sent=" .. tostring(editSent)
    .. " ignored=" .. tostring(editIgnored) .. " at11=" .. tostring(editIgnored11)
    .. " after=" .. tostring(editAfter))
stop_race()

setup("sprint", true, { 0, 1 }, "repair_mode=checkpoint\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local resetRaceOk = to_racing()
advance(13)
reset_logs()
ke_onVehicleReset(0, "0-0", "")
report("checkpoint_reset_broadcasts_ke_ghost",
  resetRaceOk and event_count("ke_repair_checkpoint", 0) == 1
    and event_count("ke_ghost", -1, "0|12") == 1,
  "race=" .. tostring(resetRaceOk)
    .. " repair=" .. tostring(event_count("ke_repair_checkpoint", 0))
    .. " ghost=" .. tostring(event_count("ke_ghost", -1, "0|12")))
stop_race()

-- 4. Derby: a ghosted player neither scores ram points nor can be rammed for
-- points during the 12 s recovery window; after expiry the hit scores.
setup("derby", false, { 0, 1 }, "repair_mode=disq\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local derbyOk = to_racing(40)
advance(10)
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 15, y = 0, z = 0 } }
reset_logs()
ke_onRecoverReq(0, "")
local derbyGhostSent = event_count("ke_ghost", -1, "0|12") == 1
advance(1)
reset_logs()
ke_onPlayerHit(0, "0|1")
local derbyAttackerIgnored = not chat_has("очков") and incident_count("contact") == 0
  and (part_num(0, "damage_points") or 0) == 0
ke_onPlayerHit(1, "0|0")
local derbyTargetIgnored = not chat_has("очков") and incident_count("contact") == 0
  and (part_num(1, "damage_points") or 0) == 0
advance(10)
reset_logs()
ke_onPlayerHit(0, "0|1")
ke_onPlayerHit(1, "0|0")
local derbyStillIgnored = not chat_has("очков") and incident_count("contact") == 0
  and (part_num(0, "damage_points") or 0) == 0
  and (part_num(1, "damage_points") or 0) == 0
advance(2)
reset_logs()
ke_onPlayerHit(1, "0|0")
local derbyAfter = chat_has("очков") and part_num(1, "damage_points") == 21
  and incident_count("contact") == 1
report("derby_ghost_ignores_attacker_and_target",
  derbyOk and derbyGhostSent and derbyAttackerIgnored and derbyTargetIgnored
    and derbyStillIgnored and derbyAfter,
  "race=" .. tostring(derbyOk) .. " sent=" .. tostring(derbyGhostSent)
    .. " attacker=" .. tostring(derbyAttackerIgnored)
    .. " target=" .. tostring(derbyTargetIgnored)
    .. " still=" .. tostring(derbyStillIgnored)
    .. " after=" .. tostring(derbyAfter)
    .. " dmg=" .. tostring(part_num(1, "damage_points")))
stop_race()

-- 5. Derby: both ends of the same contact report ke_player_hit within 2 s.
-- The pair is deduplicated, so only the first accepted report scores once
-- and logs one contact incident.
setup("derby", false, { 0, 1 }, "repair_mode=disq\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local pairDerbyOk = to_racing(40)
advance(13)
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 15, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = -15, y = 0, z = 0 } }
reset_logs()
ke_onPlayerHit(0, "0|1")
ke_onPlayerHit(1, "0|0")
local pairAcceptedOnce = chat_count("таранит") == 1
  and chat_count("очков") == 1
  and incident_count("contact") == 1
  and part_num(0, "damage_points") == 43
  and (part_num(1, "damage_points") or 0) == 0
report("derby_duplicate_pair_report_once",
  pairDerbyOk and pairAcceptedOnce,
  "race=" .. tostring(pairDerbyOk)
    .. " chatRam=" .. tostring(chat_count("таранит"))
    .. " chatPts=" .. tostring(chat_count("очков"))
    .. " incidents=" .. tostring(incident_count("contact"))
    .. " dmg0=" .. tostring(part_num(0, "damage_points"))
    .. " dmg1=" .. tostring(part_num(1, "damage_points")))
stop_race()

-- 6. Derby shield: the victim's own (reverse) report is rejected by the
-- direction check without touching the shield or the pair window; the
-- attacker's accepted report consumes the shield, and a later ram scores.
setup("derby", false, { 0, 1 },
  "repair_mode=disq\ncollision_mode=off\npowerup_mode=arcade\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local shieldDerbyOk = to_racing(40)
advance(13)
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
ke_onPowerupClaim(1, "sh1|shield|5.000|0.000|0.000")
ke_onPowerup(1, "shield|sh1")
reset_logs()
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 15, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
ke_onPlayerHit(1, "0|0")
local victimIgnored = chat_count("выдержал") == 0
  and chat_count("таранит") == 0
  and incident_count("contact") == 0
  and (part_num(0, "damage_points") or 0) == 0
  and (part_num(1, "damage_points") or 0) == 0
reset_logs()
ke_onPlayerHit(0, "0|1")
local attackerBlocked = chat_has("выдержал удар")
  and chat_count("таранит") == 0
  and incident_count("contact") == 1
  and (part_num(0, "damage_points") or 0) == 0
  and event_count("ke_shield_blocked", 0) == 1
  and event_count("ke_shield_break", 1) == 1
advance(2)
reset_logs()
ke_onPlayerHit(0, "0|1")
local afterShield = chat_has("таранит") and chat_has("очков")
  and part_num(0, "damage_points") == 21 and incident_count("contact") == 2
report("derby_shield_spent_only_by_accepted_report",
  shieldDerbyOk and victimIgnored and attackerBlocked and afterShield,
  "race=" .. tostring(shieldDerbyOk) .. " victimIgnored=" .. tostring(victimIgnored)
    .. " attackerBlocked=" .. tostring(attackerBlocked) .. " afterShield=" .. tostring(afterShield)
    .. " dmg0=" .. tostring(part_num(0, "damage_points")))
stop_race()

-- 7. Two participants recover at different times during the same race: both
-- ghost windows exist independently, ignore mutual contact, the earlier one
-- expires while the later still protects its owner from incoming hits, and
-- the later one expires on its own schedule.
setup("sprint", false, { 0, 1, 2 },
  "collision_mode=penalty\ncollision_both=1\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local twoRaceOk = to_racing()
advance(13)
reset_logs()
ke_onRecoverReq(0, "")
local twoBroadcast0 = event_count("ke_ghost", -1, "0|12") == 1
advance(4)
reset_logs()
ke_onRecoverReq(1, "")
local twoBroadcast1 = event_count("ke_ghost", -1, "1|12") == 1
advance(1)
reset_logs()
ke_onPlayerHit(0, "50|1")
ke_onPlayerHit(1, "50|0")
local twoBothIgnored = event_count("ke_penalty", 0) == 0
  and event_count("ke_penalty", 1) == 0
  and (part_num(0, "penalty_sec") or 0) == 0
  and (part_num(1, "penalty_sec") or 0) == 0
  and incident_count("contact") == 0
-- pid0 recovered 13 s ago (expired at 12 s), pid1 recovered 9 s ago (active).
advance(8)
reset_logs()
ke_onPlayerHit(0, "50|2")
local twoFirstExpired = event_count("ke_penalty", 0) == 1
  and part_num(0, "penalty_sec") == 10
ke_onPlayerHit(2, "50|1")
local twoSecondStillProtected = event_count("ke_penalty", 2) == 0
  and (part_num(2, "penalty_sec") or 0) == 0
  and incident_count("contact") == 1
advance(4)
reset_logs()
ke_onPlayerHit(2, "50|1")
local twoSecondExpired = event_count("ke_penalty", 2) == 1
  and part_num(2, "penalty_sec") == 10
  and incident_count("contact") == 2
report("two_recoveries_ghost_independently",
  twoRaceOk and twoBroadcast0 and twoBroadcast1 and twoBothIgnored
    and twoFirstExpired and twoSecondStillProtected and twoSecondExpired,
  "race=" .. tostring(twoRaceOk) .. " b0=" .. tostring(twoBroadcast0)
    .. " b1=" .. tostring(twoBroadcast1) .. " both=" .. tostring(twoBothIgnored)
    .. " first=" .. tostring(twoFirstExpired)
    .. " secondProtected=" .. tostring(twoSecondStillProtected)
    .. " second=" .. tostring(twoSecondExpired)
    .. " inc=" .. tostring(incident_count("contact")))
stop_race()

-- 8. Disconnect/reconnect drops the racer from the ghosted participant list
-- (rejoin mid-race is a spectator) and a fresh race after stop starts clean,
-- with no stale ghost window from the previous attempt.
setup("sprint", false, { 0, 1 },
  "collision_mode=penalty\ncollision_both=1\n")
ke_onChatMessage(0, players[0] or "Player0", "/race")
local rejoinRaceOk = to_racing()
advance(13)
reset_logs()
ke_onRecoverReq(0, "")
local rejoinGhosted = event_count("ke_ghost", -1, "0|12") == 1
advance(1)
reset_logs()
ke_onPlayerHit(0, "50|1")
local rejoinProtected = event_count("ke_penalty", 0) == 0
  and incident_count("contact") == 0
players[0] = nil
ke_onPlayerDisconnect(0)
players[0] = "Player0"
ke_onPlayerJoin(0)
reset_logs()
ke_onPlayerHit(0, "50|1")
local rejoinSpectator = event_count("ke_penalty", 0) == 0
  and incident_count("contact") == 0
  and state_text():find('"pid":0,', 1, true) == nil
stop_race()
reset_logs()
ke_onChatMessage(0, players[0] or "Player0", "/race")
local freshRaceOk = to_racing()
advance(13)
reset_logs()
ke_onPlayerHit(0, "50|1")
local freshNotGhosted = event_count("ke_penalty", 0) == 1
  and part_num(0, "penalty_sec") == 10
report("ghost_reset_on_reconnect_and_stop",
  rejoinRaceOk and rejoinGhosted and rejoinProtected and rejoinSpectator
    and freshRaceOk and freshNotGhosted,
  "race=" .. tostring(rejoinRaceOk) .. " ghosted=" .. tostring(rejoinGhosted)
    .. " protected=" .. tostring(rejoinProtected)
    .. " spectator=" .. tostring(rejoinSpectator)
    .. " fresh=" .. tostring(freshRaceOk)
    .. " notGhosted=" .. tostring(freshNotGhosted)
    .. " pen0=" .. tostring(part_num(0, "penalty_sec")))
stop_race()

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
