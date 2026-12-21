-- Loads the real server plugin with a mock BeamMP API and covers season points
-- for non-derby races: 10/8/6/4/2/1 by place plus +1 finish bonus, 0 for
-- DNF/DQ and non-finishers, unchanged derby scoring, bots excluded, and
-- heat_final scoring only on the final (or on the heat when it stands alone).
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
    return { beammp = tostring(pid), ip = "10.0.0." .. tostring(pid) }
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
local real_rename = os.rename
os.rename = function(source, target)
  if source:match("%.tmp%-%d+%-%d+$") then os.remove(target) end
  return real_rename(source, target)
end
os.execute = function() return true end

dofile("Resources/Server/KunetskaEvents/main.lua")
local runtime = "Resources/Server/KunetskaEvents/runtime/"
local plugin = "Resources/Server/KunetskaEvents/"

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

local function finish_order_text()
  return state_text():match('"finish_order":(%[.-%]),"powerup_mode"') or ""
end

local function last_line(kind)
  local found = ""
  for line in events_text():gmatch("[^\n]+") do
    if line:find('"type":"' .. kind .. '"', 1, true) then found = line end
  end
  return found
end

local function line_count(kind)
  local n = 0
  for line in events_text():gmatch("[^\n]+") do
    if line:find('"type":"' .. kind .. '"', 1, true) then n = n + 1 end
  end
  return n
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

local function numeric_field(fragment, key)
  return tonumber(fragment:match('"' .. key .. '":([%-%d%.]+)'))
end

local function race_finish_scores()
  local scores = {}
  for line in events_text():gmatch("[^\n]+") do
    if line:find('"type":"race_finish"', 1, true) then
      local pid = tonumber(line:match('"pid":(%d+)'))
      local score = tonumber(line:match('"score":([%-%d%.]+)'))
      if pid then scores[pid] = score end
    end
  end
  return scores
end

local function reset_logs()
  sent = {}
  events = {}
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

local function onoff(value)
  if value == true or value == 1 or value == "1" then return "1" end
  return "0"
end

local function write_settings(opts)
  opts = opts or {}
  local f = assert(io.open(plugin .. "settings.txt", "w"))
  f:write(
    "language=ru\n"
    .. "allow_repair=0\n"
    .. "repair_mode=disq\n"
    .. "race_format=" .. (opts.race_format or "sprint") .. "\n"
    .. "random_start=" .. onoff(opts.random_start) .. "\n"
    .. "bomzh_filter=1\n"
    .. "winter_tires=0\n"
    .. "ready_check_enabled=0\n"
    .. "countdown_sec=3\n"
    .. "finish_timeout=" .. tostring(opts.finish_timeout or 30) .. "\n"
    .. "checkpoints_enabled=0\n"
    .. "cut_mode=off\n"
    .. "cut_penalty_sec=10\n"
    .. "cut_limit=3\n"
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

local function stop_race()
  if state_phase() ~= "idle" then
    ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
    ke_onTick()
  end
end

local function setup(opts, ids)
  stop_race()
  set_world(ids or { 0, 1 })
  write_settings(opts)
  send_cmd("SET_RACE_FORMAT|" .. ((opts and opts.race_format) or "sprint"))
  send_cmd("SET_RANDOM_START|0")
  send_cmd("SET_READY_CHECK|0")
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

local function start_race_cmd(cmd)
  ke_onChatMessage(0, players[0] or "Player0", cmd or "/race")
end

-- ---------------------------------------------------------------------------
-- 1. Eight finishers: 10/8/6/4/2/1 + 1 bonus for each; 7th and 8th get 1.
-- ---------------------------------------------------------------------------
setup({ race_format = "sprint" }, { 0, 1, 2, 3, 4, 5, 6, 7 })
start_race_cmd("/race")
local eightStarted = to_racing()
advance(6)
for pid = 0, 7 do
  ke_onArrived(pid, "")
  advance(1)
end
local raceEndLine = last_line("race_end")
local expected = { 11, 9, 7, 5, 3, 2, 1, 1 }
local stateScores = {}
local endScores = {}
for pid = 0, 7 do
  stateScores[pid] = part_num(pid, "score")
  local frag = result_fragment(raceEndLine, pid)
  endScores[pid] = numeric_field(frag, "score")
end
local stateOk, endOk = true, true
for pid = 0, 7 do
  if stateScores[pid] ~= expected[pid + 1] then stateOk = false end
  if endScores[pid] ~= expected[pid + 1] then endOk = false end
end
report("race_points_state_by_place",
  eightStarted and state_phase() == "finished" and stateOk,
  state_text())
report("race_points_race_end_results",
  endOk,
  "end=" .. raceEndLine)
local finishOrder = finish_order_text()
report("race_points_finish_order",
  finishOrder:find('{"place":1,"name":"Player0"', 1, true) ~= nil
    and finishOrder:find('"score":11}', 1, true) ~= nil
    and finishOrder:find('"score":9}', 1, true) ~= nil
    and finishOrder:find('{"place":7,"name":"Player6"', 1, true) ~= nil
    and finishOrder:find('{"place":8,"name":"Player7"', 1, true) ~= nil,
  finishOrder)
local finishScores = race_finish_scores()
report("race_points_race_finish_events",
  line_count("race_finish") == 8
    and finishScores[0] == 11 and finishScores[1] == 9 and finishScores[2] == 7
    and finishScores[3] == 5 and finishScores[4] == 3 and finishScores[5] == 2
    and finishScores[6] == 1 and finishScores[7] == 1,
  "count=" .. tostring(line_count("race_finish"))
    .. " scores=" .. tostring(finishScores[0]) .. "," .. tostring(finishScores[1]))

-- ---------------------------------------------------------------------------
-- 2. DNF and DQ score 0 and do not consume places.
-- ---------------------------------------------------------------------------
setup({ race_format = "sprint" }, { 0, 1, 2, 3, 4 })
start_race_cmd("/race")
local dnfStarted = to_racing()
advance(6)
ke_onDnf(3, "engine|engine_boost")
send_cmd("DNF_PLAYER|4")
for pid = 0, 2 do
  ke_onArrived(pid, "")
  advance(1)
end
local dnfEnd = last_line("race_end")
local dnfFrag = result_fragment(dnfEnd, 3)
local dqFrag = result_fragment(dnfEnd, 4)
local dnf0 = result_fragment(dnfEnd, 0)
report("dnf_dq_score_zero",
  dnfStarted and state_phase() == "finished"
    and part_bool(3, "dnf") and part_bool(4, "disq") and not part_bool(4, "dnf")
    and part_num(0, "score") == 11 and part_num(1, "score") == 9
    and part_num(2, "score") == 7
    and part_num(3, "score") == 0 and part_num(4, "score") == 0
    and numeric_field(dnfFrag, "score") == 0
    and numeric_field(dqFrag, "score") == 0
    and numeric_field(dnf0, "score") == 11
    and dnfFrag:find('"dnf":true', 1, true) ~= nil
    and dqFrag:find('"disq":true', 1, true) ~= nil
    and line_count("race_finish") == 3,
  "end=" .. dnfEnd .. " state=" .. state_text())

-- ---------------------------------------------------------------------------
-- 3. Bots finish alongside humans but never enter results or points.
-- ---------------------------------------------------------------------------
setup({ race_format = "sprint" }, { 0, 1, 2 })
ke_onChatMessage(0, "Player0", "/kebot")
start_race_cmd("/race")
local botStarted = to_racing()
advance(6)
ke_onBotFinished(0, "1")
advance(1)
for pid = 0, 2 do
  ke_onArrived(pid, "")
  advance(1)
end
local botEnd = last_line("race_end")
local botFrags = 0
for _ in botEnd:gmatch('"pid":') do botFrags = botFrags + 1 end
report("bots_not_scored_or_ranked",
  botStarted and state_phase() == "finished"
    and part_num(0, "score") == 11 and part_num(1, "score") == 9
    and part_num(2, "score") == 7
    and botFrags == 3
    and not botEnd:find("БОТ", 1, true)
    and not botEnd:find("BOT ", 1, true)
    and line_count("race_finish") == 3
    and finish_order_text():find('{"place":1,"name":"Player0"', 1, true) ~= nil,
  "end=" .. botEnd)
ke_onChatMessage(0, "Player0", "/kebotstop")
stop_race()

-- ---------------------------------------------------------------------------
-- 4. Derby keeps its damage + time - repair formula.
-- ---------------------------------------------------------------------------
setup({ race_format = "sprint" }, { 0, 1 })
start_race_cmd("/derby")
local derbyStarted = to_racing()
advance(10)
vehicles[0] = { pos = { x = 0, y = 0, z = 0 }, vel = { x = 10, y = 0, z = 0 } }
vehicles[1] = { pos = { x = 5, y = 0, z = 0 }, vel = { x = 0, y = 0, z = 0 } }
ke_onPlayerHit(0, "0|1")
advance(4)
ke_onArrived(0, "")
advance(2)
ke_onArrived(1, "")
local derbyStateOk = state_phase() == "finished"
local derbyScoresOk = true
local derbyFragments = ""
for pid = 0, 1 do
  local damage = part_num(pid, "damage_points") or 0
  local timePts = part_num(pid, "time_points") or 0
  local repair = part_num(pid, "repair_points") or 0
  local formula = math.max(0, damage + timePts - repair)
  local score = part_num(pid, "score")
  local frag = result_fragment(last_line("race_end"), pid)
  derbyFragments = derbyFragments .. tostring(score) .. "/" .. tostring(formula) .. " "
  if score ~= formula or numeric_field(frag, "score") ~= formula then
    derbyScoresOk = false
  end
  if score == 11 or score == 9 then derbyScoresOk = false end
end
report("derby_keeps_existing_formula",
  derbyStarted and derbyStateOk and derbyScoresOk
    and part_num(0, "damage_points") == 14
    and part_num(0, "score") >= 11,
  derbyFragments .. " state=" .. state_text())
stop_race()

-- ---------------------------------------------------------------------------
-- 5. heat_final: heat is unscored, final awards points.
-- ---------------------------------------------------------------------------
setup({ race_format = "heat_final" }, { 0, 1, 2, 3 })
start_race_cmd("/race")
local hfStarted = to_racing()
advance(6)
for pid = 0, 3 do
  ke_onArrived(pid, "")
  advance(1)
end
local heatEnd = last_line("race_end")
local heatZero = true
for pid = 0, 3 do
  if part_num(pid, "score") ~= 0 then heatZero = false end
  if numeric_field(result_fragment(heatEnd, pid), "score") ~= 0 then heatZero = false end
end
report("heat_stage_scores_zero",
  hfStarted and state_phase() == "intermission" and heatZero
    and line_count("race_finish") == 4,
  "end=" .. heatEnd .. " state=" .. state_text())
advance(10)
ke_onTick()
local finalStarted = state_phase() == "countdown" or state_phase() == "racing"
for _ = 1, 20 do
  if state_phase() == "racing" then break end
  advance(1)
  ke_onTick()
end
advance(6)
ke_onArrived(1, "")
advance(1)
ke_onArrived(0, "")
local finalEnd = last_line("race_end")
report("final_stage_awards_points",
  finalStarted and state_phase() == "finished"
    and part_num(1, "score") == 11 and part_num(0, "score") == 9
    and numeric_field(result_fragment(finalEnd, 1), "score") == 11
    and numeric_field(result_fragment(finalEnd, 0), "score") == 9
    and not finalEnd:find('"name":"Player2"', 1, true),
  "end=" .. finalEnd .. " state=" .. state_text())

-- ---------------------------------------------------------------------------
-- 6. heat_final with fewer than two finishers: the heat stands and is scored.
-- ---------------------------------------------------------------------------
setup({ race_format = "heat_final", finish_timeout = 30 }, { 0, 1, 2 })
start_race_cmd("/race")
local singleHeatStarted = to_racing()
advance(6)
ke_onArrived(0, "")
advance(31)
ke_onTick()
local loneEnd = last_line("race_end")
report("heat_stands_when_one_finisher",
  singleHeatStarted and state_phase() == "finished"
    and part_num(0, "score") == 11
    and part_num(1, "score") == 0 and part_num(2, "score") == 0
    and numeric_field(result_fragment(loneEnd, 0), "score") == 11,
  "end=" .. loneEnd .. " state=" .. state_text())
stop_race()

-- ---------------------------------------------------------------------------
-- 7. heat_final with two players is a single race and awards points.
-- ---------------------------------------------------------------------------
setup({ race_format = "heat_final" }, { 0, 1 })
start_race_cmd("/race")
local singleStarted = to_racing()
advance(6)
ke_onArrived(0, "")
advance(1)
ke_onArrived(1, "")
local singleEnd = last_line("race_end")
report("single_heat_final_awards_points",
  singleStarted and state_phase() == "finished"
    and part_num(0, "score") == 11 and part_num(1, "score") == 9
    and numeric_field(result_fragment(singleEnd, 0), "score") == 11
    and numeric_field(result_fragment(singleEnd, 1), "score") == 9,
  "end=" .. singleEnd .. " state=" .. state_text())
stop_race()

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
