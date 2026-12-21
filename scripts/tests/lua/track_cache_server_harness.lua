-- Server track cache: library selection (prefer_library/random/fallback),
-- collect/off modes, ke_track before every ke_prepare (start/late join/recovery/
-- heat_final final), track_used.txt, ke_track_submit validation and pending file.
-- Run from a temporary directory containing Resources/Server/KunetskaEvents.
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
local MAP_PATH = "/levels/utah/info.json"
local MAP_FP = "7f3a1b2c4d5e6f70"
local MAP_SIG = "9a8b7c6d5e4f3a21"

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
  local f = io.open(path, "rb")
  if not f then return "" end
  local content = f:read("*all") or ""
  f:close()
  return content
end

local function write_file(path, content)
  local f = assert(io.open(path, "wb"))
  f:write(content)
  f:close()
end

local function state_text() return read_file(runtime .. "state.json") end
local function state_phase()
  return state_text():match('"phase":"([^"]+)"') or ""
end
local function state_race_id()
  return state_text():match('"race_id":"([^"]*)"') or ""
end
local function pending_path(race_id)
  return runtime .. "track_pending/" .. tostring(race_id) .. ".trk"
end

local function split(data)
  local parts = {}
  for token in (tostring(data or "") .. "|"):gmatch("([^|]*)|") do
    parts[#parts + 1] = token
  end
  return parts
end

local function make_track_text(opts)
  opts = opts or {}
  local id = opts.id or 0
  local fmt = opts.format or "sprint"
  local surface = opts.surface or "asphalt"
  local route = opts.route or { { 0, 0, 0 }, { 0, 200, 0 }, { 0, 400, 0 } }
  local finish = opts.finish or { 0, 400, 0 }
  local start = opts.start or { 0, 0, 0 }
  local closed = fmt == "ring"
  local total = 0
  for i = 2, #route do
    local a, b = route[i - 1], route[i]
    total = total + math.sqrt((b[1] - a[1]) ^ 2 + (b[2] - a[2]) ^ 2 + (b[3] - a[3]) ^ 2)
  end
  if closed and #route > 1 then
    local a, b = route[#route], route[1]
    total = total + math.sqrt((b[1] - a[1]) ^ 2 + (b[2] - a[2]) ^ 2 + (b[3] - a[3]) ^ 2)
  end
  local length = opts.length or total
  local out = {
    "KETRK|1",
    "ID|" .. tostring(id),
    "RACE_ID|" .. tostring(opts.race_id or ""),
    "MAP_PATH|" .. tostring(opts.map_path or MAP_PATH),
    "MAP_FP|" .. tostring(opts.map_fp or MAP_FP),
    "MAP_SIG|" .. tostring(opts.map_sig or MAP_SIG),
    "ALGO|ke-route-v1",
    "FORMAT|" .. fmt,
    "SURFACE|" .. surface,
    "NAME|" .. tostring(opts.name or "Test track"),
    string.format("FINISH|%.2f|%.2f|%.2f", finish[1], finish[2], finish[3]),
    string.format("START|%.2f|%.2f|%.2f", start[1], start[2], start[3]),
    string.format("RADIUS|%.2f", opts.radius or 15),
    string.format("LENGTH|%.2f", length),
    "CLIENT_BUILD|test",
  }
  for _, p in ipairs(route) do
    out[#out + 1] = string.format("P|%.2f|%.2f|%.2f", p[1], p[2], p[3])
  end
  for _, cp in ipairs(opts.checkpoints or {}) do
    out[#out + 1] = string.format("CP|%d|%.2f|%.2f|%.2f", cp[1], cp[2], cp[3], cp[4])
  end
  out[#out + 1] = "END"
  return table.concat(out, "\n") .. "\n"
end

local function write_current_map(map_path, fp, sig, algo)
  write_file(runtime .. "current_map.txt",
    string.format("%s|%s|%s|%s|Utah\n",
      map_path or MAP_PATH, fp or MAP_FP, sig or MAP_SIG, algo or "ke-route-v1"))
end

local function write_index(rows, header_fp, header_sig, header_algo)
  local out = { string.format("INDEX|1|%s|%s|%s",
    header_algo or "ke-route-v1", header_fp or MAP_FP, header_sig or MAP_SIG) }
  for _, r in ipairs(rows) do
    out[#out + 1] = string.format("T|%d|%s|%s|%.2f|%d|%d|%d|%d|%s",
      r.id, r.format or "sprint", r.surface or "asphalt", r.length or 400,
      r.favorite and 1 or 0, r.enabled == false and 0 or 1,
      r.times or 0, r.last or 0, r.name or ("Track " .. tostring(r.id)))
  end
  write_file(runtime .. "tracks_index.txt", table.concat(out, "\n") .. "\n")
end

local function write_track_file(id, text)
  write_file(runtime .. "tracks/" .. tostring(id) .. ".trk", text)
end

local function set_world(ids)
  players = {}
  vehicles = {}
  for index, pid in ipairs(ids) do
    players[pid] = "Player" .. tostring(pid)
    vehicles[pid] = { pos = { x = index * 20, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
  end
end

local function write_settings(format, opts)
  opts = opts or {}
  local parts = {
    "language=ru",
    "allow_repair=0",
    "repair_mode=disq",
    "race_format=" .. tostring(format),
    "ring_laps=3",
    "random_start=" .. tostring(opts.random_start == false and 0 or 1),
    "ready_check_enabled=0",
    "countdown_sec=3",
    "finish_timeout=30",
    "checkpoints_enabled=0",
    "dnf_broken=0",
    "powerup_mode=off",
    "balance_enabled=0",
    "finish_radius=15",
  }
  if opts.mode ~= nil then parts[#parts + 1] = "tracks_mode=" .. opts.mode end
  if opts.max ~= nil then parts[#parts + 1] = "tracks_max=" .. tostring(opts.max) end
  if opts.dedupe ~= nil then parts[#parts + 1] = "tracks_dedupe=" .. (opts.dedupe and "1" or "0") end
  write_file("Resources/Server/KunetskaEvents/settings.txt", table.concat(parts, "\n") .. "\n")
end

local function set_format(format, opts)
  write_settings(format, opts)
  write_file(runtime .. "cmd.txt", "SET_RACE_FORMAT|" .. format .. "\n")
  advance(1)
  ke_onTick()
end

local function start_race()
  ke_onChatMessage(0, players[0] or "Player0", "/race")
end

local function stop_race()
  ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
end

local function run_ticks(count)
  for _ = 1, count do
    advance(1)
    ke_onTick()
  end
end

local function arrive(pid, seconds)
  advance(seconds or 1)
  ke_onArrived(pid, "")
end

local function count_events(name, from)
  local n = 0
  for i = (from or 0) + 1, #events do
    if events[i].event == name then n = n + 1 end
  end
  return n
end

local function last_event(name, pid)
  local found = nil
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid) then found = ev end
  end
  return found
end

local function event_data(name, pid)
  local ev = last_event(name, pid)
  return ev and tostring(ev.data or "") or nil
end

local function prepare_parts(pid)
  local raw = event_data("ke_prepare", pid)
  if not raw then return nil end
  return split(raw)
end

local function assemble_track_from_events(evs)
  -- evs is a list of ke_track events for one recipient in arrival order.
  local header, chunks = nil, {}
  for _, ev in ipairs(evs) do
    local raw = tostring(ev.data or "")
    if raw:sub(1, 2) == "H|" then
      header = split(raw)
      chunks = {}
    elseif raw:sub(1, 2) == "C|" then
      local rid, idx, body = raw:match("^C|([^|]*)|([^|]*)|(.*)$")
      if rid and idx then chunks[tonumber(idx) + 1] = body end
    end
  end
  if not header then return nil end
  local joined = ""
  for i = 1, tonumber(header[7]) or 0 do
    if chunks[i] == nil then return nil, header end
    joined = (i == 1) and chunks[i] or (joined .. "~" .. chunks[i])
  end
  local tokens = {}
  for token in (joined .. "~"):gmatch("([^~]*)~") do tokens[#tokens + 1] = token end
  local text = table.concat(tokens, "\n") .. "\n"
  return text, header, chunks
end

-- Verify for a recipient that the ke_prepare at `prepareIndex` was immediately
-- preceded by a complete ke_track H+C sequence for the expected race/track.
local function track_before_prepare(pid, prepareIndex, expectRaceId, expectTrackId, expectFormat, expectSurface)
  local block = {}
  for i = prepareIndex - 1, 1, -1 do
    local ev = events[i]
    if ev.pid == pid and ev.event == "ke_track" then
      table.insert(block, 1, ev)
    elseif ev.pid == pid and ev.event == "ke_prepare" then
      break
    end
  end
  if #block == 0 then return false, "no ke_track before prepare" end
  local text, header = assemble_track_from_events(block)
  if not header then return false, "no H header" end
  if header[2] ~= expectRaceId then return false, "race_id=" .. tostring(header[2]) end
  if expectTrackId ~= nil and tonumber(header[3]) ~= expectTrackId then
    return false, "track_id=" .. tostring(header[3])
  end
  if expectFormat and header[4] ~= expectFormat then return false, "format=" .. tostring(header[4]) end
  if expectSurface and header[5] ~= expectSurface then return false, "surface=" .. tostring(header[5]) end
  if header[6] ~= "ke-route-v1" then return false, "algo=" .. tostring(header[6]) end
  if tonumber(header[7]) == 0 then return text or "", header end
  if not text then return false, "incomplete chunks" end
  if #text ~= tonumber(header[9]) then return false, "bytes mismatch" end
  if string.format("%08x", KE_TRACK.crc32(text)) ~= header[8] then return false, "crc mismatch" end
  return text, header
end

local function last_prepare_index(pid)
  local idx = nil
  for i, ev in ipairs(events) do
    if ev.event == "ke_prepare" and ev.pid == pid then idx = i end
  end
  return idx
end

local function submit_text(pid, race_id, text, opts)
  opts = opts or {}
  local body = text:gsub("\r", "")
  if body:sub(-1) == "\n" then body = body:sub(1, -2) end
  local linesList = {}
  for line in (body .. "\n"):gmatch("(.-)\n") do linesList[#linesList + 1] = line end
  local linesStr = table.concat(linesList, "~")
  local crc = opts.crc or string.format("%08x", KE_TRACK.crc32(text))
  local bytes = opts.bytes or #text
  local parts = opts.parts or 1
  ke_onTrackSubmit(pid, string.format("H|%s|%d|%s|%d", race_id, parts, crc, bytes))
  ke_onTrackSubmit(pid, string.format("C|%s|0|%s", race_id, linesStr))
end

local function read_used()
  return read_file(runtime .. "track_used.txt")
end

-- CRC sanity value checked by the Python test against zlib.crc32.
crc_standard_value = string.format("%08x", KE_TRACK.crc32("123456789"))

-- ---------------------------------------------------------------------------
-- 1. prefer_library (default when settings omit tracks_mode): favorite wins,
--    no pickers, ke_track before every prepare, finish/start substituted,
--    track_used.txt + finish_point.txt written.
-- ---------------------------------------------------------------------------
write_current_map()
local sprintText = make_track_text({ id = 10, name = "Favorite sprint", checkpoints = { { 0, 0, 200, 0 } } })
write_track_file(10, sprintText)
write_track_file(11, make_track_text({ id = 11, name = "Unused sprint" }))
write_track_file(12, make_track_text({ id = 12, surface = "gravel", name = "Gravel sprint" }))
write_track_file(13, make_track_text({ id = 13, name = "Disabled sprint" }))
write_track_file(14, make_track_text({
  id = 14, format = "ring", name = "Ring track",
  route = { { 0, 0, 0 }, { 250, 0, 0 }, { 250, 250, 0 }, { 0, 250, 0 } },
  finish = { 0, 0, 0 }, start = { 0, 0, 0 },
}))
write_index({
  { id = 10, format = "sprint", surface = "asphalt", favorite = true, last = 500, times = 2, name = "Favorite sprint" },
  { id = 11, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Unused sprint" },
  { id = 12, format = "sprint", surface = "gravel", favorite = false, last = 100, times = 1, name = "Gravel sprint" },
  { id = 13, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, enabled = false, name = "Disabled sprint" },
  { id = 14, format = "ring", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Ring track" },
})

set_world({ 0, 1 })
set_format("sprint", { random_start = true }) -- no tracks_mode => default prefer_library
events = {}
sent = {}
os.remove(runtime .. "track_used.txt")
start_race()
local libPrep0 = last_prepare_index(0)
local libPrep1 = last_prepare_index(1)
local t0, h0 = track_before_prepare(0, libPrep0, state_race_id(), 10, "sprint", "asphalt")
local t1, h1 = track_before_prepare(1, libPrep1, state_race_id(), 10, "sprint", "asphalt")
local libParts0 = prepare_parts(0)
report("prefer_library_no_pickers",
  count_events("ke_pick_random_finish") == 0 and count_events("ke_pick_random_start") == 0,
  "finish=" .. count_events("ke_pick_random_finish") .. " start=" .. count_events("ke_pick_random_start"))
report("prefer_library_track_before_prepare_all",
  libPrep0 ~= nil and libPrep1 ~= nil and t0 == sprintText and t1 == sprintText
    and h0 and h1 and h0[2] == h1[2] and h0[2] == state_race_id(),
  "prep=" .. tostring(libPrep0) .. "/" .. tostring(libPrep1) .. " h0=" .. tostring(h0 and h0[3]) .. " h1=" .. tostring(h1 and h1[3]))
report("prefer_library_prepare_finish_start",
  libParts0 ~= nil and tonumber(libParts0[5]) == 0 and tonumber(libParts0[6]) == 400
    and tonumber(libParts0[8]) == 15
    and libParts0[11] == "1" and tonumber(libParts0[12]) == 0
    and tonumber(libParts0[13]) == 0 and tonumber(libParts0[14]) == 0,
  libParts0 and table.concat({ libParts0[5], libParts0[6], libParts0[8], libParts0[11], libParts0[12], libParts0[13], libParts0[14] }, "|") or "nil")
report("prefer_library_track_used",
  read_used() == "10|" .. state_race_id() .. "|" .. tostring(fake_now) .. "\n",
  read_used() .. " expected=" .. "10|" .. state_race_id() .. "|" .. tostring(fake_now))
report("prefer_library_finish_point_saved",
  read_file("Resources/Server/KunetskaEvents/finish_point.txt"):find("0.00|400.00|0.00|15.0|Favorite sprint", 1, true) ~= nil,
  read_file("Resources/Server/KunetskaEvents/finish_point.txt"))

-- LRU rotation: with no favourites, an unused track (last_used=0) beats a
-- recently used one.
stop_race()
set_format("sprint", { random_start = true, mode = "prefer_library" })
write_index({
  { id = 10, format = "sprint", surface = "asphalt", favorite = false, last = 500, times = 2, name = "Favorite sprint" },
  { id = 11, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Unused sprint" },
})
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local lruPrep = last_prepare_index(0)
local lruText, lruHeader = track_before_prepare(0, lruPrep, state_race_id(), 11, "sprint", "asphalt")
report("prefer_library_lru_picks_unused",
  lruPrep ~= nil and lruHeader and tonumber(lruHeader[3]) == 11
    and lruText == read_file(runtime .. "tracks/11.trk")
    and read_used() == "11|" .. state_race_id() .. "|" .. tostring(fake_now) .. "\n",
  tostring(lruHeader and lruHeader[3]) .. " used=" .. read_used())
stop_race()

-- ---------------------------------------------------------------------------
-- 2. random mode and rally surface adoption.
-- ---------------------------------------------------------------------------
write_index({
  { id = 20, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Random sprint" },
  { id = 22, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, enabled = false, name = "Off sprint" },
})
write_track_file(20, make_track_text({ id = 20, name = "Random sprint" }))
set_format("sprint", { random_start = true, mode = "random" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local randPrep = last_prepare_index(0)
local randText, randHeader = track_before_prepare(0, randPrep, state_race_id(), 20, "sprint", "asphalt")
report("random_mode_selects_enabled",
  randPrep ~= nil and randHeader and tonumber(randHeader[3]) == 20 and randText == read_file(runtime .. "tracks/20.trk")
    and count_events("ke_pick_random_start") == 0 and read_used():find("^20|", 1) ~= nil,
  tostring(randHeader and randHeader[3]) .. " used=" .. read_used())
stop_race()

local rallyText = make_track_text({
  id = 30, format = "rally", surface = "gravel", name = "Rally gravel",
  route = { { 0, 0, 0 }, { 0, 400, 0 }, { 0, 800, 0 }, { 0, 1200, 0 }, { 0, 1500, 0 } },
  finish = { 0, 1500, 0 }, start = { 0, 0, 0 },
  checkpoints = { { 2, 0, 800, 0 } },
})
write_track_file(30, rallyText)
write_index({
  { id = 30, format = "rally", surface = "gravel", favorite = true, last = 0, times = 0, name = "Rally gravel" },
  { id = 31, format = "rally", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Rally asphalt" },
})
set_format("rally", { random_start = true, mode = "prefer_library" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local rallyPrep = last_prepare_index(0)
local rallyChosen, rallyHeader = track_before_prepare(0, rallyPrep, state_race_id(), 30, "rally", "gravel")
local rallyParts = prepare_parts(0)
local rallySurfaceEvent = event_data("ke_rally_surface")
report("rally_library_adopts_surface",
  rallyPrep ~= nil and rallyHeader and tonumber(rallyHeader[3]) == 30
    and rallyChosen == rallyText and rallySurfaceEvent == "gravel"
    and count_events("ke_pick_random_finish") == 0
    and rallyParts and tonumber(rallyParts[6]) == 1500,
  "rid=" .. tostring(rallyHeader and rallyHeader[3]) .. " surf=" .. tostring(rallySurfaceEvent)
    .. " pick=" .. tostring(count_events("ke_pick_random_finish")))
report("rally_library_surface_state",
  state_text():find('"rally_surface":"gravel"', 1, true) ~= nil
    and state_text():find('"race_format":"rally"', 1, true) ~= nil,
  state_text())
stop_race()

-- ---------------------------------------------------------------------------
-- 3. Ring and drag library tracks.
-- ---------------------------------------------------------------------------
write_index({
  { id = 14, format = "ring", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Ring track" },
})
set_format("ring", { random_start = true, mode = "prefer_library" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local ringPrep = last_prepare_index(0)
local ringText, ringHeader = track_before_prepare(0, ringPrep, state_race_id(), 14, "ring", "asphalt")
local ringParts = prepare_parts(0)
report("ring_library_start_finish_equals_finish",
  ringPrep ~= nil and ringHeader and tonumber(ringHeader[3]) == 14 and ringText == read_file(runtime .. "tracks/14.trk")
    and count_events("ke_pick_random_start") == 0
    and ringParts and ringParts[11] == "1" and ringParts[22] == "1"
    and tonumber(ringParts[5]) == 0 and tonumber(ringParts[6]) == 0
    and tonumber(ringParts[12]) == 0 and tonumber(ringParts[13]) == 0,
  "prep=" .. tostring(ringPrep) .. " parts=" .. tostring(ringParts and ringParts[22]))
stop_race()

local dragText = make_track_text({
  id = 50, format = "drag", surface = "asphalt", name = "Drag straight",
  route = { { 0, 0, 0 }, { 0, 201.17, 0 }, { 0, 402.34, 0 } },
  finish = { 0, 402.34, 0 }, start = { 0, 0, 0 },
})
write_track_file(50, dragText)
write_index({
  { id = 50, format = "drag", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Drag straight" },
})
set_format("drag", { random_start = true, mode = "prefer_library" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local dragPrep = last_prepare_index(0)
local dragChosen, dragHeader = track_before_prepare(0, dragPrep, state_race_id(), 50, "drag", "asphalt")
local dragParts = prepare_parts(0)
report("drag_library_skips_picker",
  dragPrep ~= nil and dragHeader and tonumber(dragHeader[3]) == 50 and dragChosen == dragText
    and count_events("ke_pick_drag") == 0
    and dragParts and tonumber(dragParts[6]) == 402.34 and dragParts[22] == "0",
  "pick=" .. tostring(count_events("ke_pick_drag")) .. " f=" .. tostring(dragParts and dragParts[6]))
stop_race()

-- ---------------------------------------------------------------------------
-- 4. Broken/missing library files and bad INDEX fall back to the old flow.
-- ---------------------------------------------------------------------------
write_track_file(61, "KETRK|1\nID|61\nMAP_PATH|/levels/utah/info.json\n") -- truncated
write_track_file(62, make_track_text({ id = 62, map_fp = "aaaaaaaaaaaaaaaa" }))
write_index({
  { id = 60, format = "sprint", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Missing" },
  { id = 61, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Broken" },
  { id = 62, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Wrong map fp" },
})
set_format("sprint", { random_start = true, mode = "prefer_library" })
events = {}
start_race()
local fallbackPick = last_event("ke_pick_random_start")
if fallbackPick then
  ke_onSendStart(fallbackPick.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
end
local fbPrep = last_prepare_index(0)
local fbParts = prepare_parts(0)
local fbBlock, fbHeader = track_before_prepare(0, fbPrep, state_race_id(), 0, "sprint", "asphalt")
local fbHasChunks = false
for i = fbPrep and (fbPrep - 1) or 1, 1, -1 do
  if events[i].event == "ke_track" and tostring(events[i].data or ""):sub(1, 2) == "C|" then fbHasChunks = true end
  if events[i].event == "ke_prepare" and events[i].pid == 0 then break end
end
report("broken_library_falls_back_to_picker",
  fallbackPick ~= nil and fbPrep ~= nil and fbHeader ~= nil and tonumber(fbHeader[7]) == 0
    and not fbHasChunks and fbParts and tonumber(fbParts[12]) == 10 and tonumber(fbParts[13]) == 20,
  "pick=" .. tostring(fallbackPick ~= nil) .. " header=" .. tostring(fbHeader and fbHeader[7])
    .. " start=" .. tostring(fbParts and fbParts[12]))
stop_race()

write_index({ { id = 10, format = "sprint", surface = "asphalt", favorite = true } },
  "bbbbbbbbbbbbbbbb")
set_format("sprint", { random_start = true, mode = "prefer_library" })
events = {}
start_race()
local indexMismatchPick = last_event("ke_pick_random_start")
report("index_header_mismatch_falls_back",
  indexMismatchPick ~= nil and count_events("ke_prepare") == 0,
  "pick=" .. tostring(indexMismatchPick ~= nil))
stop_race()

-- ---------------------------------------------------------------------------
-- 5. collect: library ignored, H parts=0 signal before prepare, submit writes
--    track_pending/<race_id>.trk with context headers; bad/foreign/duplicate
--    submits are ignored.
-- ---------------------------------------------------------------------------
write_index({
  { id = 70, format = "sprint", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Collect ignored" },
})
write_track_file(70, make_track_text({ id = 70 }))
set_format("sprint", { random_start = true, mode = "collect" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local collectPick = last_event("ke_pick_random_start")
if collectPick then
  ke_onSendStart(collectPick.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
end
local collectPrep = last_prepare_index(0)
local collectText, collectHeader = track_before_prepare(0, collectPrep, state_race_id(), 0, "sprint", "asphalt")
local collectHasChunk = false
for i = collectPrep and (collectPrep - 1) or 1, 1, -1 do
  if events[i].event == "ke_track" and events[i].pid == 0 and tostring(events[i].data or ""):sub(1, 2) == "C|" then collectHasChunk = true end
  if events[i].event == "ke_prepare" and events[i].pid == 0 then break end
end
local collectParts = prepare_parts(0)
report("collect_sends_context_header_only",
  collectPick ~= nil and collectPrep ~= nil and collectHeader ~= nil
    and tonumber(collectHeader[7]) == 0 and collectHeader[2] == state_race_id()
    and not collectHasChunk and collectParts and tonumber(collectParts[12]) == 10
    and not read_used():find("^70|", 1),
  "header=" .. tostring(collectHeader and collectHeader[7]) .. " chunk=" .. tostring(collectHasChunk))

local raceId = state_race_id()
local submitTrack = make_track_text({
  id = 0, format = "sprint", surface = "asphalt", name = "Client built",
  finish = { 10, 20, 30 }, start = { 10, 20, 30 },
  route = { { 10, 20, 30 }, { 10, 220, 30 }, { 10, 420, 30 } },
  checkpoints = { { 1, 10, 220, 30 } },
})
-- Non-participant must not consume the one-shot race slot.
submit_text(99, raceId, submitTrack)
report("submit_foreign_player_ignored",
  read_file(pending_path(raceId)) == "", "pending=" .. read_file(pending_path(raceId)))
-- Wrong race id is ignored.
submit_text(0, "wrong-race", submitTrack)
report("submit_wrong_race_ignored",
  read_file(pending_path(raceId)) == "", "pending=" .. read_file(pending_path(raceId)))
submit_text(0, raceId, submitTrack)
local pending = read_file(pending_path(raceId))
local parsedPending = pending ~= "" and KE_TRACK.parse(pending, {}) or nil
server_pending_text = pending
report("submit_writes_pending_with_context",
  pending ~= "" and parsedPending ~= nil
    and pending:find("KETRK|1\nID|0\nRACE_ID|" .. raceId .. "\n", 1, true) ~= nil
    and pending:find("MAP_PATH|" .. MAP_PATH, 1, true) ~= nil
    and pending:find("MAP_FP|" .. MAP_FP, 1, true) ~= nil
    and pending:find("MAP_SIG|" .. MAP_SIG, 1, true) ~= nil
    and pending:find("ALGO|ke-route-v1", 1, true) ~= nil
    and pending:find("FORMAT|sprint", 1, true) ~= nil
    and pending:find("NAME|Client built", 1, true) ~= nil
    and parsedPending and #parsedPending.route == 3 and #parsedPending.checkpoints == 1,
  pending:sub(1, 260))
-- Duplicate submit in the same race is ignored.
submit_text(0, raceId, make_track_text({ id = 0, format = "sprint", name = "Duplicate", finish = { 1, 2, 3 }, start = { 1, 2, 3 } }))
report("submit_duplicate_ignored",
  read_file(pending_path(raceId)) == pending,
  "changed=" .. tostring(read_file(pending_path(raceId)) ~= pending))
report("submit_race_still_running",
  state_phase() ~= "idle" and state_phase() ~= "finished", state_phase())
stop_race()

-- Bad CRC on a fresh race does not create pending and does not break the race.
events = {}
start_race()
collectPick = last_event("ke_pick_random_start")
if collectPick then
  ke_onSendStart(collectPick.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
end
local badRaceId = state_race_id()
os.remove(pending_path(badRaceId))
submit_text(0, badRaceId, submitTrack, { crc = "deadbeef" })
report("submit_bad_crc_ignored",
  read_file(pending_path(badRaceId)) == "" and state_phase() ~= "idle" and state_phase() ~= "finished",
  "pending=" .. read_file(pending_path(badRaceId)) .. " phase=" .. state_phase())
stop_race()

-- ---------------------------------------------------------------------------
-- 6. off: no ke_track at all, submit ignored (no pending file).
-- ---------------------------------------------------------------------------
set_format("sprint", { random_start = true, mode = "off" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local offPick = last_event("ke_pick_random_start")
if offPick then
  ke_onSendStart(offPick.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
end
local offRaceId = state_race_id()
local offSubmitText = make_track_text({
  id = 0, format = "sprint", finish = { 10, 20, 30 }, start = { 10, 20, 30 },
  route = { { 10, 20, 30 }, { 10, 420, 30 } },
})
os.remove(pending_path(offRaceId))
submit_text(0, offRaceId, offSubmitText)
report("off_mode_no_ke_track",
  offPick ~= nil and count_events("ke_track") == 0 and count_events("ke_prepare") >= 1
    and read_file(pending_path(offRaceId)) == "",
  "track=" .. count_events("ke_track") .. " pending=" .. read_file(pending_path(offRaceId)))
report("off_mode_ignores_library",
  not read_used():find("^10|", 1) and not read_used():find("^70|", 1),
  read_used())
stop_race()

-- ---------------------------------------------------------------------------
-- 7. Late join during countdown and late-start recovery both get ke_track
--    before their repeated ke_prepare.
-- ---------------------------------------------------------------------------
write_index({
  { id = 80, format = "sprint", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Late join sprint" },
})
local lateText = make_track_text({ id = 80, name = "Late join sprint" })
write_track_file(80, lateText)
set_format("sprint", { random_start = true, mode = "prefer_library" })
set_world({ 0, 1 })
events = {}
start_race()
local lateRaceId = state_race_id()
players[2] = "Player2"
vehicles[2] = { pos = { x = 60, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
ke_onPlayerJoin(2)
local latePrep = last_prepare_index(2)
local lateChosen, lateHeader = track_before_prepare(2, latePrep, lateRaceId, 80, "sprint", "asphalt")
report("late_join_track_before_prepare",
  latePrep ~= nil and lateHeader and tonumber(lateHeader[3]) == 80 and lateChosen == lateText,
  "prep=" .. tostring(latePrep) .. " track=" .. tostring(lateHeader and lateHeader[3]))

local recoveryMark = #events + 1
run_ticks(14)
local recCount = 0
local recOk = true
local recDetail = {}
for pid = 0, 1 do
  local prepareIndexes = {}
  for i = recoveryMark, #events do
    if events[i].event == "ke_prepare" and events[i].pid == pid then
      prepareIndexes[#prepareIndexes + 1] = i
    end
  end
  for _, idx in ipairs(prepareIndexes) do
    recCount = recCount + 1
    local txt, hdr = track_before_prepare(pid, idx, lateRaceId, 80, "sprint", "asphalt")
    if not hdr or txt ~= lateText then
      recOk = false
      recDetail[#recDetail + 1] = tostring(pid) .. ":" .. tostring(hdr and hdr[3]) .. ":" .. tostring(txt == lateText)
    end
  end
end
report("recovery_track_before_prepare",
  state_phase() == "racing" and recCount >= 2 and recOk,
  "phase=" .. state_phase() .. " count=" .. tostring(recCount) .. " " .. table.concat(recDetail, ","))
stop_race()

-- ---------------------------------------------------------------------------
-- 8. heat_final: the final reuses the heat library track and gets ke_track
--    before its ke_prepare.
-- ---------------------------------------------------------------------------
write_index({
  { id = 90, format = "heat_final", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Heat track" },
  { id = 91, format = "heat_final", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Second heat track" },
})
local heatText = make_track_text({ id = 90, format = "heat_final", name = "Heat track" })
write_track_file(90, heatText)
write_track_file(91, make_track_text({
  id = 91, format = "heat_final", name = "Second heat track",
  finish = { 900, 1300, 0 }, start = { 900, 900, 0 },
  route = { { 900, 900, 0 }, { 900, 1100, 0 }, { 900, 1300, 0 } },
}))
set_world({ 0, 1, 2, 3 })
set_format("heat_final", { random_start = true, mode = "prefer_library" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local heatRaceId = state_race_id()
local heatPrepOk = true
for pid = 0, 3 do
  local idx = last_prepare_index(pid)
  local txt, hdr = track_before_prepare(pid, idx, heatRaceId, 90, "heat_final", "asphalt")
  if not hdr or txt ~= heatText then heatPrepOk = false end
end
local heatParts0 = prepare_parts(0)
run_ticks(8)
report("heat_uses_library_track",
  state_phase() == "racing" and heatPrepOk
    and heatParts0 and tonumber(heatParts0[6]) == 400,
  "phase=" .. state_phase() .. " ok=" .. tostring(heatPrepOk))

arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
local intermission = state_phase()
advance(10)
events = {}
ke_onTick()
local finalRaceId = state_race_id()
local finalPrep0 = last_prepare_index(0)
local finalPrep1 = last_prepare_index(1)
local fText0, fHeader0 = track_before_prepare(0, finalPrep0, finalRaceId, 90, "heat_final", "asphalt")
local fText1, fHeader1 = track_before_prepare(1, finalPrep1, finalRaceId, 90, "heat_final", "asphalt")
local finalParts0 = prepare_parts(0)
local heatPartsBefore = heatParts0
report("heat_final_reuses_heat_track",
  intermission == "intermission" and state_phase() == "countdown"
    and finalRaceId ~= heatRaceId and finalRaceId == state_race_id()
    and finalPrep0 ~= nil and finalPrep1 ~= nil
    and fHeader0 and fHeader1 and tonumber(fHeader0[3]) == 90 and tonumber(fHeader1[3]) == 90
    and fText0 == heatText and fText1 == heatText
    and finalParts0 and tonumber(finalParts0[5]) == 0 and tonumber(finalParts0[6]) == 400
    and tonumber(finalParts0[12]) == tonumber(heatPartsBefore[12])
    and tonumber(finalParts0[13]) == tonumber(heatPartsBefore[13]),
  "inter=" .. tostring(intermission) .. " phase=" .. state_phase()
    .. " ids=" .. tostring(heatRaceId) .. "->" .. tostring(finalRaceId)
    .. " prep=" .. tostring(finalPrep0 ~= nil) .. "/" .. tostring(finalPrep1 ~= nil)
    .. " track=" .. tostring(fHeader0 and fHeader0[3]))
report("heat_final_not_prepared_for_eliminated",
  count_events("ke_prepare") == 2,
  "prepares=" .. tostring(count_events("ke_prepare")))
report("heat_final_track_used_reported",
  read_used() == "90|" .. finalRaceId .. "|" .. tostring(fake_now) .. "\n",
  read_used())
stop_race()

-- ---------------------------------------------------------------------------
-- 9. Rotation: recent ids are excluded when alternatives exist (favorite only
--    breaks ties among non-recent tracks), and two tracks alternate even when
--    the panel has not refreshed last_used in tracks_index.txt.
-- ---------------------------------------------------------------------------
write_current_map()
local rotTextA = make_track_text({
  id = 110, name = "Rotate A", finish = { 0, 400, 0 }, start = { 0, 0, 0 },
  route = { { 0, 0, 0 }, { 0, 200, 0 }, { 0, 400, 0 } },
})
local rotTextB = make_track_text({
  id = 111, name = "Rotate B", finish = { 800, 1200, 0 }, start = { 800, 800, 0 },
  route = { { 800, 800, 0 }, { 800, 1000, 0 }, { 800, 1200, 0 } },
})
write_track_file(110, rotTextA)
write_track_file(111, rotTextB)
write_index({
  { id = 110, format = "sprint", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Rotate A" },
  { id = 111, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Rotate B" },
})
set_format("sprint", { random_start = false, mode = "prefer_library" })
set_world({ 0, 1 })
local preferPicks = {}
for i = 1, 4 do
  events = {}
  start_race()
  local usedId = tonumber((read_used():match("^(%d+)|") or "0"))
  preferPicks[#preferPicks + 1] = usedId
  stop_race()
end
report("prefer_library_rotates_recent_tracks",
  preferPicks[1] == 110 and preferPicks[2] == 111
    and preferPicks[3] == 110 and preferPicks[4] == 111,
  table.concat(preferPicks, ","))

local randTextC = make_track_text({
  id = 120, name = "Random rotate A", finish = { 0, 500, 0 }, start = { 0, 0, 0 },
  route = { { 0, 0, 0 }, { 0, 250, 0 }, { 0, 500, 0 } },
})
local randTextD = make_track_text({
  id = 121, name = "Random rotate B", finish = { 700, 900, 0 }, start = { 700, 400, 0 },
  route = { { 700, 400, 0 }, { 700, 650, 0 }, { 700, 900, 0 } },
})
write_track_file(120, randTextC)
write_track_file(121, randTextD)
write_index({
  { id = 120, format = "sprint", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Random rotate A" },
  { id = 121, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Random rotate B" },
})
set_format("sprint", { random_start = false, mode = "random" })
local randomPicks = {}
for i = 1, 4 do
  events = {}
  start_race()
  local usedId = tonumber((read_used():match("^(%d+)|") or "0"))
  randomPicks[#randomPicks + 1] = usedId
  stop_race()
end
report("random_rotates_recent_tracks",
  randomPicks[1] ~= randomPicks[2] and randomPicks[1] ~= 0
    and randomPicks[3] == randomPicks[1] and randomPicks[4] == randomPicks[2],
  table.concat(randomPicks, ","))

-- ---------------------------------------------------------------------------
-- 10. collect generation avoid: finish/start picker payloads carry existing
--     library points, retries reuse the same avoid list, accepted submits add
--     their finish/start points before panel ingest, context change clears them.
-- ---------------------------------------------------------------------------
write_current_map()
local avoidTextA = make_track_text({
  id = 140, name = "Avoid A", finish = { 1200, 3400, 0 }, start = { 1100, 3300, 0 },
  route = { { 1100, 3300, 0 }, { 1150, 3350, 0 }, { 1200, 3400, 0 } },
})
local avoidTextB = make_track_text({
  id = 141, name = "Avoid B", finish = { 2200, 4400, 0 }, start = { 2100, 4300, 0 },
  route = { { 2100, 4300, 0 }, { 2150, 4350, 0 }, { 2200, 4400, 0 } },
})
write_track_file(140, avoidTextA)
write_track_file(141, avoidTextB)
write_index({
  { id = 140, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Avoid A" },
  { id = 141, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Avoid B" },
})
set_format("sprint", { random_start = true, mode = "collect" })
set_world({ 0, 1 })
write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
events = {}
start_race()
local avoidFinishEv = last_event("ke_pick_random_finish")
local avoidFinishData = avoidFinishEv and tostring(avoidFinishEv.data or "") or ""
local avoidFinishParts = split(avoidFinishData)
report("collect_finish_payload_has_avoid",
  avoidFinishEv ~= nil and #avoidFinishParts == 4
    and avoidFinishData:find("|avoid=", 1, true) ~= nil
    and avoidFinishData:find("1200.0:3400.0", 1, true) ~= nil
    and avoidFinishData:find("2200.0:4400.0", 1, true) ~= nil,
  avoidFinishData)
advance(5)
ke_onTick()
local avoidFinishRetryEv = last_event("ke_pick_random_finish")
report("collect_finish_retry_keeps_avoid",
  avoidFinishRetryEv ~= nil and tostring(avoidFinishRetryEv.data or "") == avoidFinishData,
  tostring(avoidFinishRetryEv and avoidFinishRetryEv.data))

ke_onSendPos(avoidFinishRetryEv.pid, "1200.00|3400.00|0.00|test|asphalt")
local avoidStartEv = last_event("ke_pick_random_start")
local avoidStartData = avoidStartEv and tostring(avoidStartEv.data or "") or ""
local avoidStartParts = split(avoidStartData)
report("collect_start_payload_has_avoid",
  avoidStartEv ~= nil and #avoidStartParts >= 6
    and avoidStartData:find("|avoid=", 1, true) ~= nil
    and avoidStartData:find("1100.0:3300.0", 1, true) ~= nil
    and avoidStartData:find("2100.0:4300.0", 1, true) ~= nil,
  avoidStartData)
ke_onSendStart(avoidStartEv.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
local avoidRaceId = state_race_id()
local avoidSubmitText = make_track_text({
  id = 0, format = "sprint", surface = "asphalt", name = "Avoid submitted",
  finish = { 3100, 3500, 0 }, start = { 3200, 3600, 0 },
  route = { { 3200, 3600, 0 }, { 3150, 3550, 0 }, { 3100, 3500, 0 } },
})
submit_text(0, avoidRaceId, avoidSubmitText)
report("collect_submit_accepted_for_recent",
  read_file(pending_path(avoidRaceId)) ~= "", "pending empty")
stop_race()

write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
events = {}
start_race()
local recentFinishEv = last_event("ke_pick_random_finish")
local recentFinishData = recentFinishEv and tostring(recentFinishEv.data or "") or ""
report("collect_submit_finish_enters_avoid",
  recentFinishEv ~= nil and recentFinishData:find("3100.0:3500.0", 1, true) ~= nil,
  recentFinishData)
ke_onSendPos(recentFinishEv.pid, "3100.00|3500.00|0.00|test|asphalt")
local recentStartEv = last_event("ke_pick_random_start")
local recentStartData = recentStartEv and tostring(recentStartEv.data or "") or ""
report("collect_submit_start_enters_avoid",
  recentStartEv ~= nil and recentStartData:find("3200.0:3600.0", 1, true) ~= nil,
  recentStartData)
ke_onSendStart(recentStartEv.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
stop_race()

-- Context change drops in-memory recent submits too.
write_current_map(MAP_PATH, "aaaaaaaaaaaaaaaa", MAP_SIG, "ke-route-v1")
write_index({})
write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
events = {}
start_race()
local ctxFinishEv = last_event("ke_pick_random_finish")
local ctxFinishData = ctxFinishEv and tostring(ctxFinishEv.data or "") or ""
report("collect_context_change_clears_recent_avoid",
  ctxFinishEv ~= nil and ctxFinishData == "auto|700|3200",
  ctxFinishData)
ke_onSendPos(ctxFinishEv.pid, "3100.00|3500.00|0.00|test|asphalt")
local ctxStartEv = last_event("ke_pick_random_start")
local ctxStartData = ctxStartEv and tostring(ctxStartEv.data or "") or ""
report("collect_context_change_start_old_payload",
  ctxStartEv ~= nil and ctxStartData:find("avoid=", 1, true) == nil
    and #split(ctxStartData) == 5,
  ctxStartData)
ke_onSendStart(ctxStartEv.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
stop_race()

-- ---------------------------------------------------------------------------
-- 11. off mode: picker payloads stay in the old format (no avoid) and work.
-- ---------------------------------------------------------------------------
write_current_map()
write_track_file(140, avoidTextA)
write_index({
  { id = 140, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Avoid A" },
})
set_format("sprint", { random_start = true, mode = "off" })
write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
events = {}
start_race()
local offFinishEv = last_event("ke_pick_random_finish")
local offFinishData = offFinishEv and tostring(offFinishEv.data or "") or ""
report("off_finish_payload_old_format",
  offFinishEv ~= nil and offFinishData == "auto|700|3200",
  offFinishData)
ke_onSendPos(offFinishEv.pid, "1200.00|3400.00|0.00|test|asphalt")
local offStartEv = last_event("ke_pick_random_start")
local offStartData = offStartEv and tostring(offStartEv.data or "") or ""
report("off_start_payload_old_format",
  offStartEv ~= nil and #split(offStartData) == 5
    and offStartData:find("avoid=", 1, true) == nil,
  offStartData)
ke_onSendStart(offStartEv.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
stop_race()

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
