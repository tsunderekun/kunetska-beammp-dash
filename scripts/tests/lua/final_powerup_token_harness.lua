-- Final-Lua server harness: single-use powerup claim tokens protect
-- ke_powerup, all server sphere effects work with a valid token, and
-- ke_prepare carries the exact repair mode in the required 23rd field.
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

local function has_event_prefix(name, prefix)
  for _, ev in ipairs(events) do
    if ev.event == name and tostring(ev.data or ""):sub(1, #prefix) == prefix then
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
  send_cmd("SET_RACE_FORMAT|" .. (opts.format or "sprint"))
  reset_logs()
  ke_onChatMessage(0, players[0] or "Player0", command or "/race")
  return to_racing(40)
end

-- Claim a nearby orb for the player's current server-side vehicle position.
local function claim_orb(pid, id, kind)
  local veh = vehicles[pid]
  local pos = (veh and veh.pos) or {}
  local px = tonumber(pos.x or pos[1]) or 0
  local py = tonumber(pos.y or pos[2]) or 0
  local pz = tonumber(pos.z or pos[3]) or 0
  ke_onPowerupClaim(pid, string.format("%s|%s|%.3f|%.3f|%.3f",
    tostring(id), tostring(kind), px, py, pz))
end

local function use_orb(pid, id, kind)
  advance(2)
  claim_orb(pid, id, kind)
  ke_onPowerup(pid, tostring(kind) .. "|" .. tostring(id))
end

-- ---------------------------------------------------------------------------
-- 1. Claim tokens: missing/wrong/foreign/expired/replayed rejected; valid
-- token applies once; ??? token allows one arbitrary effect; token cap.
-- ---------------------------------------------------------------------------
local gatesStarted = start_race({ 0, 1 }, { powerup_mode = "arcade", repair_mode = "penalty" })
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 10, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
advance(13)
reset_logs()
claim_orb(0, "tok1", "time_bonus")
local tok1Granted = event_count("ke_powerup_granted", 0, "tok1|time_bonus") == 1
reset_logs()
ke_onPowerup(0, "time_bonus")
local noTokenPenalty = part_num(0, "penalty_sec")
local noTokenChat = chat_contains("бонус времени")
ke_onPowerup(0, "time_bonus|tok1")
report("no_token_rejected_valid_token_applies",
  gatesStarted and tok1Granted and noTokenPenalty == 0 and not noTokenChat
    and part_num(0, "penalty_sec") == -5 and chat_contains("бонус времени"),
  string.format("started=%s granted=%s noTokPen=%s noTokChat=%s pen=%s sent=%s",
    tostring(gatesStarted), tostring(tok1Granted), tostring(noTokenPenalty),
    tostring(noTokenChat), tostring(part_num(0, "penalty_sec")), table.concat(sent, " | ")))

advance(2)
reset_logs()
claim_orb(0, "tok2", "shield")
reset_logs()
ke_onPowerup(0, "time_bonus|tok2")
report("wrong_kind_rejected",
  part_num(0, "penalty_sec") == -5 and not chat_contains("бонус времени"),
  string.format("pen=%s sent=%s", tostring(part_num(0, "penalty_sec")), table.concat(sent, " | ")))

advance(2)
reset_logs()
ke_onPowerup(0, "time_bonus|tok1")
report("replay_token_rejected",
  part_num(0, "penalty_sec") == -5 and not chat_contains("бонус времени"),
  string.format("pen=%s sent=%s", tostring(part_num(0, "penalty_sec")), table.concat(sent, " | ")))

advance(2)
reset_logs()
claim_orb(1, "foreign1", "time_bonus")
reset_logs()
ke_onPowerup(0, "time_bonus|foreign1")
local foreignP0Penalty = part_num(0, "penalty_sec")
ke_onPowerup(1, "time_bonus|foreign1")
report("foreign_token_rejected_owner_applies",
  foreignP0Penalty == -5 and part_num(1, "penalty_sec") == -5,
  string.format("p0=%s p1=%s sent=%s", tostring(foreignP0Penalty),
    tostring(part_num(1, "penalty_sec")), table.concat(sent, " | ")))

advance(2)
reset_logs()
claim_orb(0, "exp1", "time_bonus")
reset_logs()
advance(31)
ke_onPowerup(0, "time_bonus|exp1")
report("expired_token_rejected",
  part_num(0, "penalty_sec") == -5 and not chat_contains("бонус времени"),
  string.format("pen=%s sent=%s", tostring(part_num(0, "penalty_sec")), table.concat(sent, " | ")))

advance(2)
reset_logs()
claim_orb(0, "mys1", "mystery")
reset_logs()
ke_onPowerup(0, "time_bonus|mys1")
local mysteryApplied = part_num(0, "penalty_sec") == -10 and chat_contains("бонус времени")
advance(2)
reset_logs()
ke_onPowerup(0, "clear_penalties|mys1")
report("mystery_token_allows_one_draw",
  mysteryApplied and part_num(0, "penalty_sec") == -10,
  string.format("applied=%s pen=%s sent=%s", tostring(mysteryApplied),
    tostring(part_num(0, "penalty_sec")), table.concat(sent, " | ")))
stop_race()

-- Mode change clears outstanding tokens.
local modeStarted = start_race({ 0 }, { powerup_mode = "arcade" })
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
claim_orb(0, "modeTok", "time_bonus")
applyPowerupMode("mixed")
reset_logs()
ke_onPowerup(0, "time_bonus|modeTok")
report("mode_change_clears_tokens",
  modeStarted and part_num(0, "penalty_sec") == 0,
  string.format("started=%s pen=%s sent=%s", tostring(modeStarted),
    tostring(part_num(0, "penalty_sec")), table.concat(sent, " | ")))
stop_race()

-- A new race creates fresh participants and drops old tokens.
local newRaceStarted = start_race({ 0 }, { powerup_mode = "arcade" })
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
claim_orb(0, "raceTok", "time_bonus")
local newRace2 = start_race({ 0 }, { powerup_mode = "arcade" })
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
reset_logs()
ke_onPowerup(0, "time_bonus|raceTok")
report("new_race_clears_tokens",
  newRaceStarted and newRace2 and part_num(0, "penalty_sec") == 0,
  string.format("started=%s/%s pen=%s", tostring(newRaceStarted), tostring(newRace2),
    tostring(part_num(0, "penalty_sec"))))
stop_race()

-- ---------------------------------------------------------------------------
-- 2. freeze_leader + shield: dummy "0|shield" balance token is ignored, a
-- real shield claim token sets the server shield and blocks a freeze.
-- ---------------------------------------------------------------------------
local freezeStarted = start_race({ 0, 1 }, { powerup_mode = "arcade" })
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 10, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
ke_onPosUpdate(0, "100")
ke_onPosUpdate(1, "500")
ke_onPowerup(0, "shield|0")
ke_onPowerup(0, "shield")
advance(2)
reset_logs()
claim_orb(1, "freeze1", "freeze_leader")
reset_logs()
ke_onPowerup(1, "freeze_leader|freeze1")
report("dummy_shield_token_ignored_freeze_works",
  freezeStarted and event_count("ke_freeze_temp", 0, "2") == 1
    and event_count("ke_shield_blocked") == 0,
  string.format("freeze=%d blocked=%d sent=%s",
    event_count("ke_freeze_temp", 0, "2"), event_count("ke_shield_blocked"),
    table.concat(sent, " | ")))

advance(2)
reset_logs()
claim_orb(0, "shield1", "shield")
reset_logs()
ke_onPowerup(0, "shield|shield1")
advance(2)
reset_logs()
claim_orb(1, "freeze2", "freeze_leader")
reset_logs()
ke_onPowerup(1, "freeze_leader|freeze2")
report("shield_token_applied",
  event_count("ke_shield_blocked", 1) == 1 and event_count("ke_freeze_temp") == 0,
  string.format("blocked=%d freeze=%d sent=%s", event_count("ke_shield_blocked", 1),
    event_count("ke_freeze_temp"), table.concat(sent, " | ")))
stop_race()

-- ---------------------------------------------------------------------------
-- 3. Race-mode server effects all work with a valid claim token:
-- clear_penalties, field_repair, swap_car, target_*/troll_boost, dynasty, night.
-- ---------------------------------------------------------------------------
local raceStarted = start_race({ 0, 1 }, { powerup_mode = "arcade", repair_mode = "penalty" })
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 10, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
advance(13)
reset_logs()
ke_onVehicleReset(0, "0-0", "")
local penaltyBeforeClear = part_num(0, "penalty_sec")
reset_logs()
use_orb(0, "clear1", "clear_penalties")
report("clear_penalties_token_applied",
  raceStarted and penaltyBeforeClear == 15 and part_num(0, "penalty_sec") == 0
    and chat_contains("снятие штрафов"),
  string.format("before=%s after=%s sent=%s", tostring(penaltyBeforeClear),
    tostring(part_num(0, "penalty_sec")), table.concat(sent, " | ")))

local resetsBeforeField = part_num(0, "resets")
reset_logs()
use_orb(0, "field1", "field_repair")
reset_logs()
ke_onVehicleReset(0, "0-0", "")
report("field_repair_token_blocks_reset",
  part_num(0, "resets") == resetsBeforeField and part_num(0, "penalty_sec") == 0,
  string.format("resets=%s/%s pen=%s", tostring(resetsBeforeField),
    tostring(part_num(0, "resets")), tostring(part_num(0, "penalty_sec"))))

reset_logs()
use_orb(0, "swap1", "swap_car")
report("swap_car_token_applied",
  event_count("ke_swap_car", 0) == 1,
  string.format("swap=%d sent=%s", event_count("ke_swap_car", 0), table.concat(sent, " | ")))

local targetCases = {
  { "target_overheat", "overheat|12" },
  { "target_fuel_leak", "fuel_leak|15" },
  { "target_misfire", "misfire|10" },
  { "target_freeze", "freeze|2.5" },
  { "target_jump", "jump|1" },
  { "target_trampoline", "trampoline|1" },
  { "target_break_panels", "break_panels|1" },
  { "target_fire", "fire|1" },
  { "target_flat_tire", "flat_tire|1" },
  { "troll_boost", "boost|1" },
}
local targetOk, targetFail = true, ""
for i, case in ipairs(targetCases) do
  advance(2)
  claim_orb(0, "tgt" .. tostring(i), case[1])
  reset_logs()
  ke_onPowerup(0, case[1] .. "|tgt" .. tostring(i))
  if not has_event_prefix("ke_target_debuff", case[2]) then
    targetOk = false
    targetFail = case[1] .. " sent=" .. table.concat(sent, " | ")
    break
  end
end
report("target_effects_with_tokens", targetOk, targetFail)

reset_logs()
use_orb(0, "dyn1", "dynasty")
local dynastyApplied = event_count("ke_dynasty_track", -1) >= 1 and chat_contains("ДИНАСТИЯ!")
advance(35)
ke_onTick()
reset_logs()
use_orb(0, "night1", "night")
report("dynasty_and_night_tokens_applied",
  dynastyApplied and event_count("ke_night_track", -1) >= 1 and chat_contains("НОЧЬ НА ТРАССЕ"),
  string.format("dynasty=%s night=%d sent=%s", tostring(dynastyApplied),
    event_count("ke_night_track", -1), table.concat(sent, " | ")))
stop_race()

-- ---------------------------------------------------------------------------
-- 4. Derby-mode effects work with a valid token: derby_time, derby_rage
-- (x1.5 ram score), derby_repair (free repair), derby_armor, shield block.
-- ---------------------------------------------------------------------------
local derbyStarted = start_race({ 0, 1 }, { format = "derby", powerup_mode = "arcade" }, "/race")
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
advance(13)
reset_logs()
use_orb(0, "dtok", "derby_time")
report("derby_time_token_applied",
  derbyStarted and part_num(0, "time_points") == 30 and chat_contains("ХРОНО-БОНУС"),
  string.format("tp=%s sent=%s", tostring(part_num(0, "time_points")), table.concat(sent, " | ")))

advance(2)
reset_logs()
claim_orb(0, "drtok", "derby_rage")
ke_onPowerup(0, "derby_rage|drtok")
local rageChat = chat_contains("ЯРОСТИ")
reset_logs()
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 15, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
ke_onPlayerHit(0, "0|1")
report("derby_rage_token_applied",
  rageChat and part_num(0, "damage_points") == 31 and chat_contains("[ЯРОСТЬ]"),
  string.format("rageChat=%s dmg=%s sent=%s", tostring(rageChat),
    tostring(part_num(0, "damage_points")), table.concat(sent, " | ")))

advance(2)
reset_logs()
claim_orb(0, "drptok", "derby_repair")
ke_onPowerup(0, "derby_repair|drptok")
local repairShieldChat = chat_contains("РЕМОНТНЫЙ ЩИТ")
reset_logs()
ke_onVehicleReset(0, "0-0", "")
report("derby_repair_token_applied",
  repairShieldChat and chat_contains("бесплатный ремонт")
    and part_num(0, "repair_points") == 0 and part_num(0, "resets") == 1,
  string.format("shieldChat=%s repair=%s resets=%s sent=%s", tostring(repairShieldChat),
    tostring(part_num(0, "repair_points")), tostring(part_num(0, "resets")),
    table.concat(sent, " | ")))

reset_logs()
use_orb(0, "datok", "derby_armor")
report("derby_armor_token_applied",
  chat_contains("БРОНЁЙ"),
  table.concat(sent, " | "))

advance(2)
reset_logs()
claim_orb(0, "shdtok", "shield")
ke_onPowerup(0, "shield|shdtok")
reset_logs()
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 15, y = 0, z = 0 } }
ke_onPlayerHit(1, "0|0")
report("shield_token_blocks_derby_hit",
  chat_contains("выдержал удар") and part_num(1, "damage_points") == 0,
  string.format("dmg=%s sent=%s", tostring(part_num(1, "damage_points")), table.concat(sent, " | ")))
stop_race()

-- ---------------------------------------------------------------------------
-- 5. ke_prepare carries repair_mode in field 23 and the full 26-field payload.
-- ---------------------------------------------------------------------------
local repairModes = { "allow", "penalty", "freeze5", "checkpoint", "disq" }
local repairPayloadOk, repairFail = true, ""
for _, mode in ipairs(repairModes) do
  local started = start_race({ 0 }, { powerup_mode = "off", repair_mode = mode })
  local raw = last_event_data("ke_prepare", 0)
  local parts = {}
  for token in (tostring(raw or "") .. "|"):gmatch("([^|]*)|") do
    parts[#parts + 1] = token
  end
  local wantFlag = (mode == "allow") and "1" or "0"
  if not started or #parts < 26 or parts[23] ~= mode or parts[9] ~= wantFlag then
    repairPayloadOk = false
    repairFail = string.format("mode=%s started=%s parts=%d f9=%s f23=%s raw=%s",
      tostring(mode), tostring(started), #parts, tostring(parts[9]),
      tostring(parts[23]), tostring(raw))
    break
  end
end
report("repair_mode_prepare_payload", repairPayloadOk, repairFail)
stop_race()

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
