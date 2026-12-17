-- Loads the real server plugin with a mock BeamMP API and exercises winter
-- config selection (ke_winter_ prefix) for normal and rally races.
-- Run from a temporary directory that contains
-- Resources/Server/KunetskaEvents/{main.lua,settings.txt,finish_point.txt,admins.txt}
-- and a writable runtime/ directory. No game client is involved.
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
local function state_config() return state_text():match('"car_config":"([^"]*)"') or "" end

local function chat_has(needle, from)
  for i = (from or 0) + 1, #sent do
    if sent[i]:find(needle, 1, true) then return true end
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

local function write_settings(format, winter)
  local f = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. format .. "\n"
    .. "random_start=0\n"
    .. "bomzh_filter=1\n"
    .. "winter_tires=" .. (winter and "1" or "0") .. "\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=30\n"
    .. "checkpoints_enabled=0\n"
    .. "dnf_broken=0\n"
    .. "powerup_mode=off\n"
    .. "balance_enabled=0\n"
    .. "finish_radius=15\n"
  )
  f:close()
end

local function send_cmd(line)
  local f = assert(io.open(runtime .. "cmd.txt", "w"))
  f:write(line .. "\n")
  f:close()
  advance(1)
  ke_onTick()
end

local function configure(format, winter)
  write_settings(format, winter)
  send_cmd("SET_RACE_FORMAT|" .. format)
end

local function write_pool(content)
  local f = assert(io.open("Resources/Server/KunetskaEvents/active_pool.txt", "w"))
  f:write(content)
  f:close()
end

local function start_race()
  ke_onChatMessage(0, players[0] or "Player0", "/race")
end

local function stop_race()
  ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
  run_ticks(1)
end

local function sprint_race(winter, attempts)
  local seen = {}
  local ok = true
  local detail = ""
  for attempt = 1, attempts or 4 do
    configure("sprint", winter)
    sent = {}
    start_race()
    run_ticks(8)
    local cfg = state_config()
    if state_phase() ~= "racing" then
      ok = false
      detail = detail .. "phase=" .. state_phase() .. ";"
    end
    local isWinter = cfg:lower():sub(1, 10) == "ke_winter_"
    if isWinter ~= winter then
      ok = false
      detail = detail .. "cfg=" .. cfg .. ";"
    end
    seen[cfg] = true
    stop_race()
  end
  return ok, detail
end

-- ---------------------------------------------------------------------------
-- 1. Mixed pool: winter_tires=1 picks ke_winter_, =0 picks the normal config.
-- ---------------------------------------------------------------------------
set_world({ 0 })
write_pool("covet|Ibishu Covet|base_a,ke_winter_base_a\n")

local winter_ok, winter_detail = sprint_race(true, 4)
report("winter_on_picks_winter_config",
  winter_ok and state_text():find('"winter_tires":true', 1, true) ~= nil,
  winter_detail .. " | " .. state_text())

local summer_ok, summer_detail = sprint_race(false, 4)
report("winter_off_picks_normal_config", summer_ok, summer_detail .. " | " .. state_text())

-- ---------------------------------------------------------------------------
-- 2. Fallbacks: no winter configs in winter mode, only winter configs in
--    normal mode. The race must still start.
-- ---------------------------------------------------------------------------
write_pool("covet|Ibishu Covet|base_a\n")
configure("sprint", true)
sent = {}
start_race()
run_ticks(8)
report("winter_on_falls_back_to_normal",
  state_phase() == "racing" and state_config() == "base_a",
  state_phase() .. " | " .. state_config())
stop_race()

write_pool("covet|Ibishu Covet|ke_winter_base_a\n")
configure("sprint", false)
sent = {}
start_race()
run_ticks(8)
report("winter_off_falls_back_to_original",
  state_phase() == "racing" and state_config() == "ke_winter_base_a",
  state_phase() .. " | " .. state_config())
stop_race()

-- Prefix matching is case-insensitive.
write_pool("covet|Ibishu Covet|base_a,KE_WINTER_Base_B\n")
configure("sprint", true)
sent = {}
start_race()
run_ticks(8)
report("winter_prefix_case_insensitive",
  state_phase() == "racing" and state_config() == "KE_WINTER_Base_B",
  state_phase() .. " | " .. state_config())
stop_race()

-- ---------------------------------------------------------------------------
-- 3. SET_WINTER_TIRES runtime command updates the state flag.
-- ---------------------------------------------------------------------------
configure("sprint", false)
send_cmd("SET_WINTER_TIRES|1")
local cmd_on = state_text():find('"winter_tires":true', 1, true) ~= nil
send_cmd("SET_WINTER_TIRES|0")
local cmd_off = state_text():find('"winter_tires":false', 1, true) ~= nil
report("set_winter_tires_command", cmd_on and cmd_off, state_text())

-- ---------------------------------------------------------------------------
-- 4. Rally branch keeps surface matching with and without winter configs.
-- ---------------------------------------------------------------------------
write_pool("bolide|Bolide|rally_gravel,rally_asphalt,ke_winter_rally_gravel,ke_winter_rally_asphalt\n")

local function rally_check(winter, label)
  local seen = {}
  local ok = true
  local detail = ""
  for _ = 1, 12 do
    configure("rally", winter)
    events = {}
    sent = {}
    start_race()
    local pick = nil
    for _, ev in ipairs(events) do
      if ev.event == "ke_pick_random_finish" then pick = ev end
    end
    if not pick then
      ok = false
      detail = detail .. "no_pick;"
    else
      local requested = tostring(pick.data or ""):match("^([^|]+)") or ""
      local surface = (requested == "rally_asphalt") and "asphalt" or "gravel"
      if requested ~= "rally_asphalt" and requested ~= "rally_gravel" then
        ok = false
        detail = detail .. "bad_mode=" .. requested .. ";"
      end
      ke_onSendPos(pick.pid, "10.00|20.00|30.00|rally finish|" .. surface)
      run_ticks(8)
      local cfg = state_config()
      local expected = winter and ("ke_winter_rally_" .. surface) or ("rally_" .. surface)
      if state_phase() ~= "racing" or cfg ~= expected then
        ok = false
        detail = detail .. surface .. ":" .. state_phase() .. "/" .. cfg .. ";"
      end
      seen[surface] = true
      stop_race()
      if seen.gravel and seen.asphalt then break end
    end
  end
  if not (seen.gravel and seen.asphalt) then
    ok = false
    detail = detail .. "surfaces=" .. tostring(seen.gravel) .. "|" .. tostring(seen.asphalt)
  end
  report(label, ok, detail)
end

rally_check(true, "rally_winter_on_matches_surface")
rally_check(false, "rally_winter_off_matches_surface")

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
