-- Reliability checks for the server plugin: orphan race_start recovery on
-- init, archival of stale dashboard commands, append-only command reader and
-- non-destructive events.ndjson rotation. Run from a temporary directory with
-- Resources/Server/KunetskaEvents/{main.lua,admins.txt,finish_point.txt,
-- active_pool.txt,settings.txt} and prepopulated runtime/ files.
local fake_now = 1000000
os.time = function() return fake_now end

local sent = {}
local events = {}
local players = {}
local vehicles = {}

MP = {
  RegisterEvent = function() end,
  CreateEventTimer = function() end,
  GetPlayers = function() return players end,
  GetPlayerCount = function() return 0 end,
  GetPlayerName = function(pid) return players[pid] or ("Player" .. tostring(pid)) end,
  SendChatMessage = function(pid, msg) sent[#sent + 1] = tostring(msg) end,
  TriggerClientEvent = function(pid, event, data)
    events[#events + 1] = { pid = pid, event = event, data = data }
  end,
  GetPlayerIdentifiers = function(pid)
    return { beammp = tostring(111111), ip = "10.0.0.1" }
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

-- Recover the private KE table through ke_onSendCar's upvalues.
local KE = nil
do
  local fn = rawget(_G, "ke_onSendCar")
  if type(fn) == "function" and debug and debug.getupvalue then
    local i = 1
    while true do
      local name, value = debug.getupvalue(fn, i)
      if not name then break end
      if type(value) == "table" and type(value.io) == "table"
          and type(value.files) == "table" then
        KE = value
        break
      end
      i = i + 1
    end
  end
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

local function read_file(path, mode)
  local f = real_open(path, mode or "rb")
  if not f then return nil end
  local content = f:read("*a") or ""
  f:close()
  return content
end

local function write_file(path, content)
  local f = real_open(path, "wb")
  if not f then return false end
  f:write(content)
  f:close()
  return true
end

local function append_file(path, content)
  local f = real_open(path, "ab")
  if not f then return false end
  f:write(content)
  f:close()
  return true
end

local function state_text() return read_file(runtime .. "state.json") or "" end
local function events_text() return read_file(runtime .. "events.ndjson") or "" end

local function count_event(text, typ, rid)
  local n = 0
  for line in text:gmatch("[^\n]+") do
    if line:find('"type"%s*:%s*"' .. typ .. '"')
        and line:find('"' .. rid .. '"', 1, true) then
      n = n + 1
    end
  end
  return n
end

local function find_line(text, needle)
  for line in text:gmatch("[^\n]+") do
    if line:find(needle, 1, true) then return line end
  end
  return nil
end

-- ---- init: orphan race, dirty state, stale commands -----------------------
do
  local text = events_text()
  local closedEnds = count_event(text, "race_end", "closed-race")
  local openEnds = count_event(text, "race_end", "open-final")
  local endLine = find_line(text, '"race_id":"open-final"')
  local orphanOk = closedEnds == 1 and openEnds == 1 and endLine ~= nil
    and endLine:find('"reason":"server_restart"', 1, true) ~= nil
    and endLine:find('"results":[]', 1, true) ~= nil
  report("init_closes_orphan_race", orphanOk,
    "closedEnds=" .. tostring(closedEnds) .. " openEnds=" .. tostring(openEnds)
    .. " line=" .. tostring(endLine))

  local droppedA = read_file(runtime .. "cmd.txt.dropped-1000000") or ""
  local droppedB = read_file(runtime .. "cmd.txt.dropped-1000000-1") or ""
  local cmdGone = read_file(runtime .. "cmd.txt") == nil
  local processingGone = read_file(runtime .. "cmd.txt.processing") == nil
  local droppedEvents = 0
  local droppedCount = 0
  for line in text:gmatch("[^\n]+") do
    if line:find('"type":"cmd_dropped"', 1, true) then
      droppedEvents = droppedEvents + 1
      droppedCount = droppedCount + (tonumber(line:match('"count":(%d+)')) or 0)
    end
  end
  local archiveOk = cmdGone and processingGone
    and droppedA:find("STOP_RACE", 1, true) ~= nil
    and droppedB:find("SET_RACE_FORMAT|rally", 1, true) ~= nil
    and droppedEvents == 2 and droppedCount == 2
  report("init_archives_leftover_commands", archiveOk,
    "cmdGone=" .. tostring(cmdGone) .. " procGone=" .. tostring(processingGone)
    .. " A=" .. droppedA .. " B=" .. droppedB
    .. " events=" .. tostring(droppedEvents) .. " count=" .. tostring(droppedCount))

  report("init_state_is_idle", state_text():find('"phase":"idle"', 1, true) ~= nil,
    state_text())
end

-- ---- append-only cmd.txt protocol -----------------------------------------
do
  write_file(runtime .. "cmd.txt.append", "v2\n")
  local line = "SET_RACE_FORMAT|drag\n"
  append_file(runtime .. "cmd.txt", line)
  ke_onTick()
  local offset = tonumber(read_file(runtime .. "cmd.txt.offset") or "") or -1
  local st = state_text()
  local ok = st:find('"race_format":"drag"', 1, true) ~= nil
    and read_file(runtime .. "cmd.txt") ~= nil
    and offset == #line
  report("append_mode_processes_commands", ok,
    "offset=" .. tostring(offset) .. " want=" .. tostring(#line) .. " state=" .. st)

  local before = offset
  append_file(runtime .. "cmd.txt", "SET_RACE_FORMAT|ri")
  ke_onTick()
  local midOffset = tonumber(read_file(runtime .. "cmd.txt.offset") or "") or -1
  local midState = state_text()
  local midOk = midOffset == before and midState:find('"race_format":"drag"', 1, true) ~= nil
  append_file(runtime .. "cmd.txt", "ng\n")
  ke_onTick()
  local afterOffset = tonumber(read_file(runtime .. "cmd.txt.offset") or "") or -1
  local afterState = state_text()
  local afterOk = afterState:find('"race_format":"ring"', 1, true) ~= nil
    and afterOffset == before + #"SET_RACE_FORMAT|ring\n"
  report("append_mode_partial_line_waits", midOk and afterOk,
    "midOffset=" .. tostring(midOffset) .. " before=" .. tostring(before)
    .. " afterOffset=" .. tostring(afterOffset) .. " state=" .. afterState)

  local multi = "SET_RING_LAPS|4\nSET_RING_LAPS|2\n"
  append_file(runtime .. "cmd.txt", multi)
  ke_onTick()
  local multiOffset = tonumber(read_file(runtime .. "cmd.txt.offset") or "") or -1
  local multiState = state_text()
  local multiOk = multiState:find('"ring_laps":2', 1, true) ~= nil
    and multiOffset == afterOffset + #multi
  report("append_mode_multiple_commands", multiOk,
    "offset=" .. tostring(multiOffset) .. " state=" .. multiState)

  -- No reprocessing: one command, tick twice, second tick emits nothing.
  local noop = "SET_RACE_FORMAT|sprint\n"
  append_file(runtime .. "cmd.txt", noop)
  events = {}
  ke_onTick()
  local firstEvents = #events
  local finalOffset = tonumber(read_file(runtime .. "cmd.txt.offset") or "") or -1
  events = {}
  ke_onTick()
  local secondEvents = #events
  local finalOffset2 = tonumber(read_file(runtime .. "cmd.txt.offset") or "") or -1
  report("append_mode_does_not_reprocess",
    firstEvents > 0 and secondEvents == 0 and finalOffset == finalOffset2,
    "firstEvents=" .. tostring(firstEvents) .. " secondEvents=" .. tostring(secondEvents)
    .. " offsets=" .. tostring(finalOffset) .. "/" .. tostring(finalOffset2))
end

-- ---- rotation keeps old generations and unique names ---------------------
do
  if KE and KE.io and KE.io.logEvent then
    local big = string.rep('{"ts":1,"type":"noise","data":{}}\n', 300000)
    write_file(runtime .. "events.ndjson", big)
    write_file(runtime .. "events.ndjson.1", "legacy-dot-one\n")
    KE.io.logEvent("probe", '{"ok":true}')
    local gen1 = runtime .. "events.ndjson.1000000-1"
    local gen1Text = read_file(gen1)
    local dotOne = read_file(runtime .. "events.ndjson.1")
    local current = events_text()
    local kept = gen1Text ~= nil and #gen1Text > 8 * 1024 * 1024
      and gen1Text:find('"type":"noise"', 1, true) ~= nil
      and dotOne == "legacy-dot-one\n"
      and current:find('"type":"probe"', 1, true) ~= nil
      and not current:find('"type":"noise"', 1, true)
    report("rotation_keeps_generations", kept,
      "gen1=" .. tostring(gen1Text and #gen1Text)
      .. " dot1=" .. tostring(dotOne) .. " current=" .. tostring(current))

    write_file(runtime .. "events.ndjson", big)
    KE.io.logEvent("probe", '{"ok":true}')
    local gen2 = runtime .. "events.ndjson.1000000-2"
    local uniqueOk = read_file(gen1) ~= nil and read_file(gen2) ~= nil
      and read_file(runtime .. "events.ndjson.1") == "legacy-dot-one\n"
    report("rotation_unique_names", uniqueOk,
      "gen1=" .. tostring(read_file(gen1) ~= nil)
      .. " gen2=" .. tostring(read_file(gen2) ~= nil))
  else
    report("rotation_keeps_generations", false, "KE not recovered")
    report("rotation_unique_names", false, "KE not recovered")
  end
end

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
