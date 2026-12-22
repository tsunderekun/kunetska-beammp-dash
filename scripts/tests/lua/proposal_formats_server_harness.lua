-- Loads the real server plugin with a mock BeamMP API and exercises player
-- race proposals with an explicit format (random/sprint/derby/rally/ring/
-- heat_final/drag) without a game client. Run from a temporary directory
-- with Resources/Server/KunetskaEvents/{main.lua,admins.txt,finish_point.txt,
-- active_pool.txt,settings.txt} and a writable runtime/ directory.

local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local players = { [1] = "Player1", [2] = "Player2" }
local events = {}
local sent = {}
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
  SendChatMessage = function(pid, msg)
    sent[#sent + 1] = { pid = pid, msg = tostring(msg) }
  end,
  TriggerClientEvent = function(pid, event, data)
    events[#events + 1] = { pid = pid, event = event, data = data }
  end,
  GetPlayerIdentifiers = function(pid)
    -- Deliberately not the admin id from admins.txt (999999): ordinary
    -- players must be able to propose every supported format.
    return { beammp = tostring(300000 + tonumber(pid or 0)), ip = "10.0.0." .. tostring(pid) }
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

local function state_text()
  return read_file(runtime .. "state.json")
end

local function reset_world(ids)
  players = {}
  vehicles = {}
  for _, pid in ipairs(ids) do
    players[pid] = "Player" .. tostring(pid)
    vehicles[pid] = {
      pos = { x = pid * 10, y = 0, z = 0 },
      vel = { x = 0, y = 0, z = 0 },
    }
  end
end

local function reset_logs()
  events = {}
  sent = {}
end

local function last_event(name, pid)
  for i = #events, 1, -1 do
    local e = events[i]
    if e.event == name and (pid == nil or e.pid == pid) then return e end
  end
  return nil
end

local function event_count(name)
  local n = 0
  for _, e in ipairs(events) do
    if e.event == name then n = n + 1 end
  end
  return n
end

local function chat_any(needle, pid)
  for _, item in ipairs(sent) do
    if (pid == nil or item.pid == pid) and item.msg:find(needle, 1, true) then return true end
  end
  return false
end

local function stop_race()
  local f = assert(io.open(runtime .. "cmd.txt", "w"))
  f:write("STOP_RACE\n")
  f:close()
  advance(1)
  ke_onTick()
  reset_logs()
end

local function prepare_lobby()
  stop_race()
  reset_world({ 1, 2 })
  advance(61)
  reset_logs()
end

local function propose(pid, format)
  ke_propose_race(pid, format)
  return last_event("ke_race_proposal")
end

local function pass_vote()
  ke_vote_race(1, "1")
  ke_vote_race(2, "1")
end

local function reply_finish(surface)
  local pick = last_event("ke_pick_random_finish")
  if not pick then return nil end
  local payload = "120.00|240.00|1.00|selected road"
  if surface then payload = payload .. "|" .. surface end
  ke_onSendPos(pick.pid, payload)
  return pick
end

local function reply_start()
  local pick = last_event("ke_pick_random_start")
  if not pick then return nil end
  ke_onSendStart(pick.pid, "60.00|80.00|1.00|1.000|0.000|500")
  return pick
end

-- 1. Invalid formats are rejected before a vote is opened.
prepare_lobby()
reset_logs()
ke_propose_race(1, "bogus")
ke_propose_race(1, "drift")
report("invalid_formats_rejected",
  last_event("ke_race_proposal") == nil
    and chat_any("Неизвестный формат заезда", 1),
  "events=" .. tostring(event_count("ke_race_proposal")))

-- 2. Empty payload stays backward compatible and maps to random; timeout hides.
prepare_lobby()
reset_logs()
local showRandom = propose(1, "")
report("empty_payload_is_random_format",
  showRandom ~= nil and tostring(showRandom.data):match("|random$") ~= nil
    and chat_any("случайный заезд"),
  tostring(showRandom and showRandom.data))
advance(21)
ke_onTick()
local hidden = last_event("ke_race_proposal")
report("random_proposal_timeout_hides",
  hidden ~= nil and tostring(hidden.data) == "hide",
  tostring(hidden and hidden.data))

-- 3. Sprint proposal by a non-admin overrides the panel format (settings rally).
prepare_lobby()
local showSprint = propose(1, "sprint")
pass_vote()
local finishPick = reply_finish()
report("sprint_requests_finish_pick",
  showSprint ~= nil and tostring(showSprint.data):match("|sprint$") ~= nil and finishPick ~= nil,
  tostring(showSprint and showSprint.data))
local startPick = reply_start()
local st = state_text()
local fmtEvent = last_event("ke_race_format")
report("sprint_starts_with_chosen_format",
  startPick ~= nil and st:find('"race_format":"sprint"', 1, true) ~= nil
    and st:find('"mode":"race"', 1, true) ~= nil
    and fmtEvent ~= nil and tostring(fmtEvent.data) == "sprint",
  "state=" .. st:sub(1, 220) .. " fmt=" .. tostring(fmtEvent and fmtEvent.data))

-- 4. Ring starts from the finish line (no random start picker) and keeps ring.
prepare_lobby()
local showRing = propose(1, "ring")
pass_vote()
local ringFmtEarly = last_event("ke_race_format")
local ringPick = last_event("ke_pick_random_finish")
local ringFinish = reply_finish()
report("ring_requests_finish_only",
  showRing ~= nil and tostring(showRing.data):match("|ring$") ~= nil
    and ringFinish ~= nil and last_event("ke_pick_random_start") == nil
    and ringFmtEarly ~= nil and tostring(ringFmtEarly.data) == "ring"
    and tostring(ringPick and ringPick.data):match("^ring|") ~= nil,
  "startPick=" .. tostring(last_event("ke_pick_random_start"))
    .. " fmt=" .. tostring(ringFmtEarly and ringFmtEarly.data)
    .. " pick=" .. tostring(ringPick and ringPick.data))
local ringState = state_text()
local ringFmt = last_event("ke_race_format")
report("ring_starts_with_chosen_format",
  ringState:find('"race_format":"ring"', 1, true) ~= nil
    and ringFmt ~= nil and tostring(ringFmt.data) == "ring",
  "state=" .. ringState:sub(1, 220))

-- 5. Derby proposal sets derby mode even when the panel format is not derby.
prepare_lobby()
local showDerby = propose(1, "derby")
pass_vote()
reply_finish()
reply_start()
local derbyState = state_text()
report("derby_starts_with_chosen_format",
  showDerby ~= nil and tostring(showDerby.data):match("|derby$") ~= nil
    and derbyState:find('"race_format":"derby"', 1, true) ~= nil
    and derbyState:find('"mode":"derby"', 1, true) ~= nil,
  "state=" .. derbyState:sub(1, 220))

-- 6. Heat + final accepts the short alias and launches the heat stage.
prepare_lobby()
local showHeat = propose(1, "heat")
pass_vote()
reply_finish()
reply_start()
local heatState = state_text()
local heatFmt = last_event("ke_race_format")
report("heat_final_starts_with_chosen_format",
  showHeat ~= nil and tostring(showHeat.data):match("|heat_final$") ~= nil
    and heatState:find('"race_format":"heat_final"', 1, true) ~= nil
    and heatFmt ~= nil and tostring(heatFmt.data) == "heat_final",
  "state=" .. heatState:sub(1, 220) .. " fmt=" .. tostring(heatFmt and heatFmt.data))

-- 7. Drag proposal asks for the straight-road picker, not a random finish.
prepare_lobby()
local showDrag = propose(1, "drag")
pass_vote()
local dragPick = last_event("ke_pick_drag")
report("drag_uses_straight_picker",
  showDrag ~= nil and tostring(showDrag.data):match("|drag$") ~= nil
    and dragPick ~= nil and event_count("ke_pick_random_finish") == 0,
  "dragPick=" .. tostring(dragPick and dragPick.pid)
    .. " finishPicks=" .. tostring(event_count("ke_pick_random_finish")))
if dragPick then
  ke_onSendDrag(dragPick.pid, "0.00|0.00|0.00|400.00|0.00|0.00|1.000|0.000|402.3|A")
end
local dragState = state_text()
local dragFmt = last_event("ke_race_format")
report("drag_starts_with_chosen_format",
  dragState:find('"race_format":"drag"', 1, true) ~= nil
    and dragFmt ~= nil and tostring(dragFmt.data) == "drag",
  "state=" .. dragState:sub(1, 220) .. " fmt=" .. tostring(dragFmt and dragFmt.data))

-- 8. Rally proposal picks a surface and carries it through finish and start.
prepare_lobby()
local showRally = propose(1, "rally")
pass_vote()
local rallyFinish = last_event("ke_pick_random_finish")
local rallyMode = rallyFinish and tostring(rallyFinish.data):match("^(rally_[a-z]+)|") or ""
local rallySurface = (rallyMode == "rally_asphalt") and "asphalt" or "gravel"
local rallyFmtEarly = last_event("ke_race_format")
report("rally_picks_surface_before_finish",
  showRally ~= nil and tostring(showRally.data):match("|rally$") ~= nil
    and rallyFinish ~= nil and (rallyMode == "rally_asphalt" or rallyMode == "rally_gravel")
    and rallyFmtEarly ~= nil and tostring(rallyFmtEarly.data) == "rally",
  "pick=" .. tostring(rallyFinish and rallyFinish.data) .. " early=" .. tostring(rallyFmtEarly and rallyFmtEarly.data))
if rallyFinish then
  ke_onSendPos(rallyFinish.pid, "120.00|240.00|1.00|selected road|" .. rallySurface)
end
local rallyStart = reply_start()
local rallyState = state_text()
local rallyFmt = last_event("ke_race_format")
report("rally_starts_with_chosen_format",
  rallyStart ~= nil
    and rallyState:find('"race_format":"rally"', 1, true) ~= nil
    and rallyState:find('"rally_surface":"' .. rallySurface .. '"', 1, true) ~= nil
    and rallyFmt ~= nil and tostring(rallyFmt.data) == "rally",
  "state=" .. rallyState:sub(1, 260) .. " startPick=" .. tostring(rallyStart ~= nil))

stop_race()
_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
