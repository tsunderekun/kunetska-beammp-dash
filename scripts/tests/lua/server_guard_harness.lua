-- Loads the real server plugin with a mock BeamMP API and exercises the
-- player-facing guards without a game client. Run from a temporary directory
-- that contains Resources/Server/KunetskaEvents/{main.lua,admins.txt,radars.txt}.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local sent = {}
local events = {}
local vehicles = {}
local identities = {
  [0] = { beammp = "111111" },
  [99] = { beammp = "222222" },
}

MP = {
  RegisterEvent = function() end,
  CreateEventTimer = function() end,
  GetPlayers = function() return { [0] = "Player0" } end,
  GetPlayerCount = function() return 1 end,
  GetPlayerName = function(pid) return "Player" .. tostring(pid) end,
  SendChatMessage = function(pid, msg) sent[#sent + 1] = tostring(msg) end,
  TriggerClientEvent = function(pid, event, data) events[#events + 1] = { pid = pid, event = event, data = data } end,
  GetPlayerIdentifiers = function(pid) return identities[pid] end,
  GetPlayerVehicles = function(pid) return vehicles[pid] and { [0] = "vehicle" } or {} end,
  GetPositionRaw = function(pid) return vehicles[pid] end,
  IsPlayerGuest = function() return false end,
  IsPlayerConnected = function() return true end,
}
Util = { JsonDecode = function() return false, "no json" end }
print = function() end

-- Never read, move or delete a real server's legacy files during this test.
local real_open, real_rename = io.open, os.rename
local legacy_writes = 0
io.open = function(path, ...)
  if path:match("^/tmp/kunetska_") then
    local mode = ...
    if mode and mode:match("[wa+]") then legacy_writes = legacy_writes + 1 end
    return nil
  end
  return real_open(path, ...)
end
os.rename = function(source, target)
  if source:match("^/tmp/kunetska_") then return nil end
  return real_rename(source, target)
end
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

local function has_denial()
  for _, msg in ipairs(sent) do
    if msg:find("только администраторам", 1, true) then return true end
  end
  return false
end

local function count_contains(needle)
  local count = 0
  for _, msg in ipairs(sent) do
    if msg:find(needle, 1, true) then count = count + 1 end
  end
  return count
end

local function chat(pid, command, expect_denied, label)
  sent = {}
  local ok, err = pcall(ke_onChatMessage, pid, "Player" .. tostring(pid), command)
  local denied = has_denial()
  report(label, ok and denied == expect_denied,
    string.format("denied=%s expected=%s err=%s", tostring(denied), tostring(expect_denied), tostring(err)))
end

-- 1. Admin allowlist and role resolution. /stoprace is gated and does not
-- mutate the radar list used by the throttle tests below.
chat(0, "/stoprace", false, "admin_listed_owner")
chat(99, "/stoprace", true, "admin_unlisted_player")
identities[77] = nil
chat(77, "/stoprace", true, "admin_unknown_pid")

os.remove("Resources/Server/KunetskaEvents/admins.txt")
chat(99, "/stoprace", false, "admin_empty_allowlist_fallback")

local file = assert(io.open("Resources/Server/KunetskaEvents/admins.txt", "w"))
file:write("111111\n")
file:close()

MP.GetPlayerRole = function(pid) if pid == 99 then return "ADM" end end
chat(99, "/stoprace", false, "admin_role_adm")
MP.GetPlayerRole = nil

MP.IsPlayerAdmin = function(pid) return pid == 99 end
chat(99, "/stoprace", false, "admin_isplayeradmin_true")
chat(0, "/stoprace", true, "admin_isplayeradmin_false_overrides_list")
MP.IsPlayerAdmin = nil

-- 2. Client flood gates: crashes only count for an active racer; bad speeds
-- are rejected before the throttle slot is consumed.
sent = {}
ke_onCrash(0, "100|0")
report("crash_ignored_outside_race", count_contains("[Авария]") == 0)
ke_onCrash(0, "nan|0")
ke_onCrash(0, "500|0")
ke_onCrash(0, "-1|0")
ke_onCrash(0, "abc|0")
report("crash_invalid_ignored", count_contains("[Авария]") == 0)

sent = {}
ke_onRadarHit(0, "1|150")
report("radar_first_allowed", count_contains("[Камера]") == 1)
ke_onRadarHit(0, "1|151")
report("radar_second_throttled", count_contains("[Камера]") == 1)
advance(1)
ke_onRadarHit(0, "1|152")
report("radar_after_second_allowed", count_contains("[Камера]") == 2)

-- 3. The client radar-placement event is admin gated.
os.remove(runtime .. "radar_stats.json")
ke_onAddRadarPos(99, "intruder|10|10|10")
ke_onAddRadarPos(0, "allowed|20|20|20")
local stats = io.open(runtime .. "radar_stats.json", "r")
if stats then
  local content = stats:read("*all")
  stats:close()
  report("radar_client_event_denied", not content:find("intruder", 1, true))
  report("radar_client_event_allowed", content:find("allowed", 1, true) ~= nil)
else
  report("radar_stats_written", false, "missing runtime/radar_stats.json")
end

-- 4. A client cannot drive the timer; the nil/0 call can.
os.remove(runtime .. "state.json")
ke_onTick(1)
report("tick_client_call_ignored", io.open(runtime .. "state.json") == nil)
ke_onTick(0)
ke_onTick()
local state = io.open(runtime .. "state.json", "r")
report("tick_timer_call_runs", state ~= nil)
report("tick_runtime_state_written", state ~= nil and legacy_writes == 0)
if state then state:close() end

-- 5. A finish in the first five seconds is rejected; the same finish after
-- six seconds is recorded. This uses the real /race and tick path.
os.remove(runtime .. "state.json")
ke_onChatMessage(0, "Player0", "/race")
local early = nil
for _ = 1, 200 do
  advance(1)
  local ok = pcall(ke_onTick)
  if not ok then break end
  sent = {}
  pcall(ke_onArrived, 0, "")
  for _, msg in ipairs(sent) do
    if msg:find("слишком близко", 1, true) then early = msg break end
  end
  if early then break end
end
report("early_finish_rejected", early ~= nil, early or "no message")

if early then
  advance(6)
  sent = {}
  pcall(ke_onArrived, 0, "")
  local finished, resultsTable, placeAnnouncement = false, false, false
  for _, msg in ipairs(sent) do
    if msg:find("финишировал", 1, true) then finished = true end
    if msg:find("Итоги заезда", 1, true) then resultsTable = true end
    if msg:find("1 МЕСТО", 1, true) then placeAnnouncement = true end
  end
  report("normal_finish_recorded", finished and resultsTable and not placeAnnouncement)
end

-- Exercise real derby startup and its two participants.
ke_onChatMessage(0, "Player0", "/stoprace")
MP.GetPlayers = function() return { [0] = "Player0", [99] = "Player99" } end
MP.GetPlayerCount = function() return 2 end
ke_onChatMessage(0, "Player0", "/derby")
for _ = 1, 40 do advance(1); ke_onTick() end
advance(6)
vehicles[0] = { pos = { 0, 0, 0 }, vel = { 10, 0, 0 } }
vehicles[99] = { pos = { 5, 0, 0 }, vel = { 0, 0, 0 } }
local function event_count(name)
  local n = 0
  for _, e in ipairs(events) do if e.event == name then n = n + 1 end end
  return n
end
-- Crash feed is accepted for active racers, throttled to one per second.
sent = {}
ke_onCrash(0, "nan|0")
ke_onCrash(0, "500|0")
ke_onCrash(0, "-1|0")
ke_onCrash(0, "abc|0")
report("crash_invalid_in_race_ignored", count_contains("[Авария]") == 0)
ke_onCrash(0, "120|0")
report("crash_first_allowed", count_contains("[Авария]") == 1)
ke_onCrash(0, "120|0")
report("crash_second_throttled", count_contains("[Авария]") == 1)
advance(1)
ke_onCrash(0, "120|0")
report("crash_after_second_allowed", count_contains("[Авария]") == 2)
ke_onCrash(5, "120|0") -- not a participant in the race
report("crash_nonparticipant_ignored", count_contains("[Авария]") == 2)
events = {}
ke_onPowerupClaim(0, "near|shield|1|0|0")
report("claim_near_granted", event_count("ke_powerup_granted") == 1)
advance(2)
ke_onPowerupClaim(0, "far|shield|100|0|0")
report("claim_far_denied", event_count("ke_powerup_denied") == 1 and event_count("ke_powerup_granted") == 1)
advance(2)
ke_onPowerupClaim(0, "unknown|bogus|0|0|0")
report("claim_unknown_denied", event_count("ke_powerup_denied") == 2)
advance(2)
ke_onPowerupClaim(0, "old|shield")
report("claim_legacy_denied", event_count("ke_powerup_denied") == 3 and event_count("ke_powerup_granted") == 1)
advance(2)
ke_onPowerupClaim(0, "far|shield|0|0|0")
report("claim_far_not_taken", event_count("ke_powerup_granted") == 2)
advance(2)
ke_onPowerupClaim(0, "bad|shield|nan|0|0")
report("claim_malformed_denied", event_count("ke_powerup_denied") == 4)
advance(2)
vehicles[0] = { pos = { 24, 0, 0 }, vel = { 27.78, 0, 0 } }
ke_onPowerupClaim(0, "lagged|shield|0|0|0")
report("claim_fast_lag_granted", event_count("ke_powerup_granted") == 3)
advance(2)
vehicles[0] = nil
ke_onPowerupClaim(0, "offline|shield|100|0|0")
report("claim_unavailable_granted", event_count("ke_powerup_granted") == 4)
vehicles[0] = { pos = { 0, 0, 0 }, vel = { 10, 0, 0 } }
advance(2)
ke_onPowerupClaim(0, "chrono1|derby_time|0|0|0")
ke_onPowerup(0, "unknown_effect")
ke_onPowerup(0, "derby_time|chrono1")
report("unknown_effect_no_cooldown", count_contains("ХРОНО-БОНУС") > 0)
sent = {}
ke_onPlayerHit(0, "300|99")
report("derby_server_speed", count_contains("+14 очков") == 1)
advance(2)
vehicles[99].pos = { 100, 0, 0 }
sent = {}
ke_onPlayerHit(0, "300|99")
report("derby_far_no_score", count_contains("очков") == 0)
vehicles[99] = nil
ke_onPlayerHit(0, "300|99")
report("derby_fallback_clamped", count_contains("+72 очков") == 1)

results_text = table.concat(lines, "\n")
results_fail = failures
