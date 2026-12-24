-- Server track cache: library selection (favorite/LRU/fallback), unknown modes
-- falling back to library, generate mode, ke_track before every ke_prepare (start/late join/recovery/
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

-- Full-bucket test helper: appends disabled rows so the format/surface bucket
-- reaches its limit while only the real test rows stay enabled.
local fillerSeq = 0
local function pad_bucket(rows, fmt, surface, target)
  target = target or 25
  local count = 0
  for _, r in ipairs(rows) do
    if (r.format or "sprint") == (fmt or "sprint")
        and (r.surface or "asphalt") == (surface or "asphalt") then
      count = count + 1
    end
  end
  while count < target do
    fillerSeq = fillerSeq + 1
    rows[#rows + 1] = {
      id = 80000 + fillerSeq, format = fmt or "sprint",
      surface = surface or "asphalt", enabled = false,
      name = "Hidden filler " .. tostring(fillerSeq),
    }
    count = count + 1
  end
  return rows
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

local function track_label_before_prepare(pid)
  local idx = last_prepare_index(pid)
  if not idx then return nil end
  for i = idx - 1, 1, -1 do
    local ev = events[i]
    if ev.pid == pid and ev.event == "ke_race_track" then return tostring(ev.data or "") end
    if ev.pid == pid and ev.event == "ke_prepare" then break end
  end
  return nil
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
-- 1. library (default when settings omit tracks_mode): favorite wins,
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
write_index(pad_bucket({
  { id = 10, format = "sprint", surface = "asphalt", favorite = true, last = 500, times = 2, name = "Favorite sprint" },
  { id = 11, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Unused sprint" },
  { id = 12, format = "sprint", surface = "gravel", favorite = false, last = 100, times = 1, name = "Gravel sprint" },
  { id = 13, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, enabled = false, name = "Disabled sprint" },
  { id = 14, format = "ring", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Ring track" },
}, "sprint", "asphalt"))

set_world({ 0, 1 })
set_format("sprint", { random_start = true }) -- no tracks_mode => default library, tracks_max=25
events = {}
sent = {}
os.remove(runtime .. "track_used.txt")
start_race()
local libPrep0 = last_prepare_index(0)
local libPrep1 = last_prepare_index(1)
local t0, h0 = track_before_prepare(0, libPrep0, state_race_id(), 10, "sprint", "asphalt")
local t1, h1 = track_before_prepare(1, libPrep1, state_race_id(), 10, "sprint", "asphalt")
local libParts0 = prepare_parts(0)
report("library_no_pickers",
  count_events("ke_pick_random_finish") == 0 and count_events("ke_pick_random_start") == 0,
  "finish=" .. count_events("ke_pick_random_finish") .. " start=" .. count_events("ke_pick_random_start"))
report("library_track_before_prepare_all",
  libPrep0 ~= nil and libPrep1 ~= nil and t0 == sprintText and t1 == sprintText
    and h0 and h1 and h0[2] == h1[2] and h0[2] == state_race_id(),
  "prep=" .. tostring(libPrep0) .. "/" .. tostring(libPrep1) .. " h0=" .. tostring(h0 and h0[3]) .. " h1=" .. tostring(h1 and h1[3]))
report("library_race_track_before_prepare",
  track_label_before_prepare(0) == "Favorite sprint"
    and track_label_before_prepare(1) == "Favorite sprint",
  tostring(track_label_before_prepare(0)) .. "/" .. tostring(track_label_before_prepare(1)))
report("library_prepare_finish_start",
  libParts0 ~= nil and tonumber(libParts0[5]) == 0 and tonumber(libParts0[6]) == 400
    and tonumber(libParts0[8]) == 15
    and libParts0[11] == "1" and tonumber(libParts0[12]) == 0
    and tonumber(libParts0[13]) == 0 and tonumber(libParts0[14]) == 0,
  libParts0 and table.concat({ libParts0[5], libParts0[6], libParts0[8], libParts0[11], libParts0[12], libParts0[13], libParts0[14] }, "|") or "nil")
report("library_track_used",
  read_used() == "10|" .. state_race_id() .. "|" .. tostring(fake_now) .. "\n",
  read_used() .. " expected=" .. "10|" .. state_race_id() .. "|" .. tostring(fake_now))
report("library_finish_point_saved",
  read_file("Resources/Server/KunetskaEvents/finish_point.txt"):find("0.00|400.00|0.00|15.0|Favorite sprint", 1, true) ~= nil,
  read_file("Resources/Server/KunetskaEvents/finish_point.txt"))
report("default_tracks_max_25", KE_TRACK.maxTracks() == 25, tostring(KE_TRACK.maxTracks()))

-- LRU rotation: with no favourites, an unused track (last_used=0) beats a
-- recently used one.
stop_race()
set_format("sprint", { random_start = true, mode = "library" })
write_index(pad_bucket({
  { id = 10, format = "sprint", surface = "asphalt", favorite = false, last = 500, times = 2, name = "Favorite sprint" },
  { id = 11, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Unused sprint" },
}, "sprint", "asphalt"))
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local lruPrep = last_prepare_index(0)
local lruText, lruHeader = track_before_prepare(0, lruPrep, state_race_id(), 11, "sprint", "asphalt")
report("library_lru_picks_unused",
  lruPrep ~= nil and lruHeader and tonumber(lruHeader[3]) == 11
    and lruText == read_file(runtime .. "tracks/11.trk")
    and read_used() == "11|" .. state_race_id() .. "|" .. tostring(fake_now) .. "\n",
  tostring(lruHeader and lruHeader[3]) .. " used=" .. read_used())
stop_race()

-- ---------------------------------------------------------------------------
-- 2. Unknown mode fallback and rally surface adoption.
-- ---------------------------------------------------------------------------
write_index(pad_bucket({
  { id = 20, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Random sprint" },
  { id = 22, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, enabled = false, name = "Off sprint" },
}, "sprint", "asphalt"))
write_track_file(20, make_track_text({ id = 20, name = "Random sprint" }))
set_format("sprint", { random_start = true, mode = "random" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local randPrep = last_prepare_index(0)
local randText, randHeader = track_before_prepare(0, randPrep, state_race_id(), 20, "sprint", "asphalt")
report("old_mode_random_selects_enabled_library",
  randPrep ~= nil and randHeader and tonumber(randHeader[3]) == 20 and randText == read_file(runtime .. "tracks/20.trk")
    and count_events("ke_pick_random_start") == 0 and read_used():find("^20|", 1) ~= nil,
  tostring(randHeader and randHeader[3]) .. " used=" .. read_used())
stop_race()

-- tracks_max clamps to 10..100 (old >100 settings clamp to 100).
local limText = make_track_text({ id = 21, name = "Limit probe" })
write_track_file(21, limText)
write_index({ { id = 21, format = "sprint", surface = "asphalt", favorite = true } })
set_format("sprint", { random_start = false, mode = "library", max = 500 })
start_race()
report("tracks_max_clamps_to_100", KE_TRACK.maxTracks() == 100, tostring(KE_TRACK.maxTracks()))
stop_race()
set_format("sprint", { random_start = false, mode = "library", max = 3 })
start_race()
report("tracks_max_clamps_to_10", KE_TRACK.maxTracks() == 10, tostring(KE_TRACK.maxTracks()))
stop_race()

local rallyText = make_track_text({
  id = 30, format = "rally", surface = "gravel", name = "Rally gravel",
  route = { { 0, 0, 0 }, { 0, 400, 0 }, { 0, 800, 0 }, { 0, 1200, 0 }, { 0, 1500, 0 } },
  finish = { 0, 1500, 0 }, start = { 0, 0, 0 },
  checkpoints = { { 2, 0, 800, 0 } },
})
write_track_file(30, rallyText)
write_index(pad_bucket(pad_bucket({
  { id = 30, format = "rally", surface = "gravel", favorite = true, last = 0, times = 0, name = "Rally gravel" },
  { id = 31, format = "rally", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Rally asphalt" },
}, "rally", "gravel"), "rally", "asphalt"))
set_format("rally", { random_start = true, mode = "library" })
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
write_index(pad_bucket({
  { id = 14, format = "ring", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Ring track" },
}, "ring", "asphalt"))
set_format("ring", { random_start = true, mode = "library" })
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
write_index(pad_bucket({
  { id = 50, format = "drag", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Drag straight" },
}, "drag", "asphalt"))
set_format("drag", { random_start = true, mode = "library" })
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
set_format("sprint", { random_start = true, mode = "library" })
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
set_format("sprint", { random_start = true, mode = "library" })
events = {}
start_race()
local indexMismatchPick = last_event("ke_pick_random_start")
report("index_header_mismatch_falls_back",
  indexMismatchPick ~= nil and count_events("ke_prepare") == 0,
  "pick=" .. tostring(indexMismatchPick ~= nil))
stop_race()

-- ---------------------------------------------------------------------------
-- 5. Old mode names (collect, off) are not mapped: they fall back to the
--    default library mode. An enabled fresh track is used; when the bucket has
--    room and nothing usable exists, the server sends the context header
--    (parts=0) before prepare and accepts a submit.
-- ---------------------------------------------------------------------------
write_index(pad_bucket({
  { id = 70, format = "sprint", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Legacy library track" },
}, "sprint", "asphalt"))
local legacyText = make_track_text({ id = 70, name = "Legacy library track" })
write_track_file(70, legacyText)
set_format("sprint", { random_start = true, mode = "collect" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local legacyPrep = last_prepare_index(0)
local legacyChosen, legacyHeader = track_before_prepare(0, legacyPrep, state_race_id(), 70, "sprint", "asphalt")
report("old_mode_collect_selects_library",
  legacyPrep ~= nil and legacyHeader and tonumber(legacyHeader[3]) == 70
    and legacyChosen == legacyText and count_events("ke_pick_random_start") == 0,
  "track=" .. tostring(legacyHeader and legacyHeader[3]) .. " prep=" .. tostring(legacyPrep ~= nil))
stop_race()

local offText = make_track_text({ id = 71, name = "Off mode library track" })
write_track_file(71, offText)
write_index(pad_bucket({
  { id = 71, format = "sprint", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Off mode library track" },
}, "sprint", "asphalt"))
set_format("sprint", { random_start = true, mode = "off" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local offLegacyPrep = last_prepare_index(0)
local offLegacyChosen, offLegacyHeader = track_before_prepare(0, offLegacyPrep, state_race_id(), 71, "sprint", "asphalt")
report("old_mode_off_selects_library",
  offLegacyPrep ~= nil and offLegacyHeader and tonumber(offLegacyHeader[3]) == 71
    and offLegacyChosen == offText and count_events("ke_pick_random_start") == 0
    and read_used():find("^71|", 1) ~= nil,
  "track=" .. tostring(offLegacyHeader and offLegacyHeader[3]) .. " used=" .. read_used())
stop_race()

write_index({})
set_format("sprint", { random_start = true, mode = "library" })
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
report("library_generation_context_header_only",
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

-- Full bucket with no enabled tracks: local fallback, no context header and
-- any submit is rejected by the limit (no pending file).
local fullRows = {}
for i = 1, 10 do
  fullRows[#fullRows + 1] = {
    id = 710 + i, format = "sprint", surface = "asphalt",
    enabled = false, name = "Hidden sprint " .. i,
  }
end
write_index(fullRows)
set_format("sprint", { random_start = true, mode = "library", max = 10 })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local fullPick = last_event("ke_pick_random_start")
if fullPick then
  ke_onSendStart(fullPick.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
end
local fullRaceId = state_race_id()
os.remove(pending_path(fullRaceId))
submit_text(0, fullRaceId, submitTrack)
report("library_full_limit_no_enabled_no_context_no_pending",
  fullPick ~= nil and count_events("ke_prepare") >= 1 and count_events("ke_track") == 0
    and read_file(pending_path(fullRaceId)) == "",
  "prepare=" .. count_events("ke_prepare") .. " track=" .. count_events("ke_track")
    .. " pending=" .. read_file(pending_path(fullRaceId)))
stop_race()

-- ---------------------------------------------------------------------------
-- 6. generate mode: no ke_track at all, submit ignored (no pending).
-- ---------------------------------------------------------------------------
set_format("sprint", { random_start = true, mode = "generate" })
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local genPick = last_event("ke_pick_random_start")
if genPick then
  ke_onSendStart(genPick.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
end
local genRaceId = state_race_id()
local genSubmitText = make_track_text({
  id = 0, format = "sprint", finish = { 10, 20, 30 }, start = { 10, 20, 30 },
  route = { { 10, 20, 30 }, { 10, 420, 30 } },
})
os.remove(pending_path(genRaceId))
submit_text(0, genRaceId, genSubmitText)
report("generate_no_ke_track",
  genPick ~= nil and count_events("ke_track") == 0 and count_events("ke_prepare") >= 1
    and read_file(pending_path(genRaceId)) == "",
  "track=" .. count_events("ke_track") .. " pending=" .. read_file(pending_path(genRaceId)))
report("generate_ignores_library",
  not read_used():find("^10|", 1) and not read_used():find("^70|", 1),
  read_used())
stop_race()

-- ---------------------------------------------------------------------------
-- 7. Late join during countdown and late-start recovery both get ke_track
--    before their repeated ke_prepare.
-- ---------------------------------------------------------------------------
write_index(pad_bucket({
  { id = 80, format = "sprint", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Late join sprint" },
}, "sprint", "asphalt"))
local lateText = make_track_text({ id = 80, name = "Late join sprint" })
write_track_file(80, lateText)
set_format("sprint", { random_start = true, mode = "library" })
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
report("late_join_race_track_before_prepare",
  track_label_before_prepare(2) == "Late join sprint",
  tostring(track_label_before_prepare(2)))
do
  local lateJoinMark = #events + 1
  ke_onSprintUnavailable(2, "300|400")
  local lateStop, lateRetry = false, 0
  for i = lateJoinMark, #events do
    local ev = events[i]
    if ev.event == "ke_stop" and ev.pid == 2 then lateStop = true end
    if ev.event == "ke_pick_random_finish" then lateRetry = lateRetry + 1 end
  end
  report("late_join_sprint_unavailable_removes_only_late",
    state_phase() == "countdown" and lateStop and lateRetry == 0
      and state_text():find('"pid":2,', 1, true) == nil,
    "phase=" .. state_phase() .. " stop=" .. tostring(lateStop)
      .. " retry=" .. tostring(lateRetry))
end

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
write_index(pad_bucket({
  { id = 90, format = "heat_final", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Heat track" },
  { id = 91, format = "heat_final", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Second heat track" },
}, "heat_final", "asphalt"))
local heatText = make_track_text({ id = 90, format = "heat_final", name = "Heat track" })
write_track_file(90, heatText)
write_track_file(91, make_track_text({
  id = 91, format = "heat_final", name = "Second heat track",
  finish = { 900, 1300, 0 }, start = { 900, 900, 0 },
  route = { { 900, 900, 0 }, { 900, 1100, 0 }, { 900, 1300, 0 } },
}))
set_world({ 0, 1, 2, 3 })
set_format("heat_final", { random_start = true, mode = "library" })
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
report("heat_final_race_track_stage_label",
  track_label_before_prepare(0) == "Heat track · финал"
    and track_label_before_prepare(1) == "Heat track · финал",
  tostring(track_label_before_prepare(0)) .. "/" .. tostring(track_label_before_prepare(1)))
report("heat_final_not_prepared_for_eliminated",
  count_events("ke_prepare") == 2,
  "prepares=" .. tostring(count_events("ke_prepare")))
report("heat_final_track_used_reported",
  read_used() == "90|" .. finalRaceId .. "|" .. tostring(fake_now) .. "\n",
  read_used())
stop_race()

-- 8b. heat_final final with per-finalist starts (startByPid) must not reuse
--     the heat track cache: its .trk carries the heat START point.
HEAT_START_T = {}
function HEAT_START_T.run()
  write_current_map()
  write_index({})
  set_world({ 0, 1, 2, 3 })
  set_format("heat_final", { random_start = false, mode = "library" })
  events = {}
  sent = {}
  start_race()
  local heatId = state_race_id()
  local heatTrack = make_track_text({
    id = 0, format = "heat_final", surface = "asphalt", name = "Heat client track",
    finish = { 0, 400, 0 }, start = { 0, 0, 0 },
    route = { { 0, 0, 0 }, { 0, 200, 0 }, { 0, 400, 0 } },
  })
  submit_text(0, heatId, heatTrack)
  local heatSubmitted = read_file(pending_path(heatId)) ~= ""
  run_ticks(8)
  arrive(0, 6)
  arrive(1, 1)
  arrive(2, 1)
  arrive(3, 1)
  local intermission = state_phase()
  events = {}
  sent = {}
  advance(10)
  ke_onTick()
  local finalId = state_race_id()
  local chunkedTrack, headerWithParts, trackEvents = false, false, 0
  for _, ev in ipairs(events) do
    if ev.event == "ke_track" then
      trackEvents = trackEvents + 1
      local raw = tostring(ev.data or "")
      if raw:sub(1, 2) == "C|" then chunkedTrack = true end
      if raw:sub(1, 2) == "H|" then
        local parts = split(raw)
        if (tonumber(parts[7]) or 0) > 0 then headerWithParts = true end
      end
    end
  end
  local fp0, fp1 = prepare_parts(0), prepare_parts(1)
  report("heat_final_start_by_pid_drops_heat_track",
    heatSubmitted and intermission == "intermission" and state_phase() == "countdown"
      and finalId ~= heatId
      and not chunkedTrack and not headerWithParts
      and fp0 and fp1 and fp0[11] == "1" and fp1[11] == "1"
      and fp0[12] ~= fp1[12],
    "heat=" .. tostring(heatId) .. "->" .. tostring(finalId)
      .. " inter=" .. tostring(intermission) .. " phase=" .. state_phase()
      .. " chunk=" .. tostring(chunkedTrack) .. " header=" .. tostring(headerWithParts)
      .. " trackEvents=" .. tostring(trackEvents)
      .. " starts=" .. tostring(fp0 and fp0[12]) .. "/" .. tostring(fp1 and fp1[12]))
  stop_race()
end
HEAT_START_T.run()
HEAT_START_T = nil

-- ---------------------------------------------------------------------------
-- 9. Rotation and the per-bucket limit.  Fresh tracks are picked first; when
--    all candidates are recent and the bucket still has room, no library
--    track is chosen and the context header parts=0 requests a new one.  With
--    a full bucket the oldest recent enabled track is rotated.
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
set_format("sprint", { random_start = false, mode = "library" })
set_world({ 0, 1 })
KE_TRACK.recentIds = nil
events = {}
os.remove(runtime .. "track_used.txt")
start_race()
local underPrep = last_prepare_index(0)
local _, underHeader = track_before_prepare(0, underPrep, state_race_id(), 0, "sprint", "asphalt")
local underHasChunk = false
for i = underPrep and (underPrep - 1) or 1, 1, -1 do
  if events[i].event == "ke_track" and events[i].pid == 0 and tostring(events[i].data or ""):sub(1, 2) == "C|" then underHasChunk = true end
  if events[i].event == "ke_prepare" and events[i].pid == 0 then break end
end
report("library_under_limit_generates_not_replay",
  underPrep ~= nil and underHeader ~= nil and tonumber(underHeader[7]) == 0
    and not underHasChunk and read_used() == "",
  "prep=" .. tostring(underPrep ~= nil) .. " parts=" .. tostring(underHeader and underHeader[7])
    .. " used=" .. read_used())
stop_race()

-- Regression for the live stall at 5 tracks: recentIds remembers only the last
-- 4 ids, so the 5th used track fell out of the ring and looked "fresh" forever.
-- Under the limit selection must still return nil and keep generating.
local fiveUsed = {}
for i = 0, 4 do
  fiveUsed[#fiveUsed + 1] = {
    id = 120 + i, format = "sprint", surface = "asphalt",
    favorite = false, last = 1000 - i, times = 1, name = "Used " .. tostring(i),
  }
end
write_index(fiveUsed)
for i = 0, 4 do KE_TRACK.noteUsedId(120 + i) end
local underLimitFive = KE_TRACK.selectForRace("sprint")
report("library_under_limit_ignores_used_falling_out_of_recent",
  underLimitFive == nil and KE_TRACK.bucketCount(KE_TRACK.parseIndex(KE_TRACK.currentMap()), "sprint", nil) == 5,
  "selected=" .. tostring(underLimitFive))

-- Full bucket: rotate candidates, avoiding the last 4 used ids, favourites
-- breaking ties among equally fresh tracks.
KE_TRACK.recentIds = nil
local fullRotRows = {
  { id = 110, format = "sprint", surface = "asphalt", favorite = true, last = 0, times = 0, name = "Rotate A" },
  { id = 111, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Rotate B" },
}
for i = 1, 8 do
  fullRotRows[#fullRotRows + 1] = {
    id = 1120 + i, format = "sprint", surface = "asphalt", enabled = false,
    name = "Hidden rotate " .. i,
  }
end
write_index(fullRotRows)
set_format("sprint", { random_start = false, mode = "library", max = 10 })
local fullPicks = {}
for i = 1, 4 do
  events = {}
  start_race()
  local txt, hdr = track_before_prepare(0, last_prepare_index(0), state_race_id(),
    nil, "sprint", "asphalt")
  fullPicks[#fullPicks + 1] = hdr and tonumber(hdr[3]) or 0
  stop_race()
end
report("library_full_limit_rotates_recent_tracks",
  fullPicks[1] == 110 and fullPicks[2] == 111
    and fullPicks[3] == 110 and fullPicks[4] == 111,
  table.concat(fullPicks, ","))

-- Rally limits are per surface bucket (gravel and asphalt independently).
local rallyRows = {}
for i = 0, 3 do
  local id = 200 + i
  write_track_file(id, make_track_text({
    id = id, format = "rally", surface = "gravel", name = "Gravel bucket " .. id,
    route = { { 0, 0, 0 }, { 0, 500, 0 }, { 0, 1000, 0 }, { 0, 1500, 0 } },
    finish = { 0, 1500, 0 }, start = { 0, 0, 0 },
  }))
  rallyRows[#rallyRows + 1] = {
    id = id, format = "rally", surface = "gravel", favorite = (i == 0),
    last = 0, times = 0, name = "Gravel bucket " .. id,
  }
end
for i = 4, 9 do
  rallyRows[#rallyRows + 1] = {
    id = 200 + i, format = "rally", surface = "gravel", enabled = false,
    name = "Hidden gravel " .. i,
  }
end
write_track_file(210, make_track_text({
  id = 210, format = "rally", surface = "asphalt", name = "Asphalt bucket",
  route = { { 0, 0, 0 }, { 0, 500, 0 }, { 0, 1000, 0 }, { 0, 1500, 0 } },
  finish = { 0, 1500, 0 }, start = { 0, 0, 0 },
}))
rallyRows[#rallyRows + 1] = {
  id = 210, format = "rally", surface = "asphalt", favorite = false,
  last = 0, times = 0, name = "Asphalt bucket",
}
write_index(rallyRows)
set_format("rally", { random_start = false, mode = "library", max = 10 })
-- Load settings through a start/stop, then probe the bucket helpers directly.
events = {}
start_race()
stop_race()
for i = 0, 3 do KE_TRACK.noteUsedId(200 + i) end
local rallyCtx = KE_TRACK.currentMap()
local gravelFull = KE_TRACK.bucketFull(rallyCtx, "rally", "gravel")
local asphaltFull = KE_TRACK.bucketFull(rallyCtx, "rally", "asphalt")
local gravelPick = KE_TRACK.selectForRace("rally", "gravel")
local asphaltPick = KE_TRACK.selectForRace("rally", "asphalt")
local gravelId = gravelPick and gravelPick.record and gravelPick.record.id or 0
local asphaltId = asphaltPick and asphaltPick.record and asphaltPick.record.id or 0
report("rally_limit_buckets_separate",
  gravelFull == true and asphaltFull == false
    and gravelId == 200 and asphaltPick == nil,
  "gravelFull=" .. tostring(gravelFull) .. " asphaltFull=" .. tostring(asphaltFull)
    .. " gravel=" .. tostring(gravelId) .. " asphalt=" .. tostring(asphaltId))

-- ---------------------------------------------------------------------------
-- 10. library generation avoid: finish/start picker payloads carry existing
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
set_format("sprint", { random_start = true, mode = "library" })
set_world({ 0, 1 })
-- Mark both enabled tracks recent: with the bucket below its limit the server
-- asks for a new track (context parts=0) and still uses the library points in
-- the picker avoid list.
KE_TRACK.noteUsedId(140)
KE_TRACK.noteUsedId(141)
write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
events = {}
start_race()
local avoidFinishEv = last_event("ke_pick_random_finish")
local avoidFinishData = avoidFinishEv and tostring(avoidFinishEv.data or "") or ""
local avoidFinishParts = split(avoidFinishData)
report("library_finish_payload_has_avoid",
  avoidFinishEv ~= nil and #avoidFinishParts == 4
    and avoidFinishData:find("|avoid=", 1, true) ~= nil
    and avoidFinishData:find("1200.0:3400.0", 1, true) ~= nil
    and avoidFinishData:find("2200.0:4400.0", 1, true) ~= nil
    and avoidFinishData:match(";seq=%d+$") ~= nil,
  avoidFinishData)
advance(5)
ke_onTick()
local avoidFinishRetryEv = last_event("ke_pick_random_finish")
report("library_finish_retry_keeps_avoid",
  avoidFinishRetryEv ~= nil
    and (tostring(avoidFinishRetryEv.data or ""):gsub(";seq=%d+$", "")) == (avoidFinishData:gsub(";seq=%d+$", ""))
    and tostring(avoidFinishRetryEv.data or ""):match(";seq=%d+$") ~= nil,
  tostring(avoidFinishRetryEv and avoidFinishRetryEv.data))

ke_onSendPos(avoidFinishRetryEv.pid, "1200.00|3400.00|0.00|test|asphalt")
local avoidStartEv = last_event("ke_pick_random_start")
local avoidStartData = avoidStartEv and tostring(avoidStartEv.data or "") or ""
local avoidStartParts = split(avoidStartData)
report("library_start_payload_has_avoid",
  avoidStartEv ~= nil and #avoidStartParts == 6
    and avoidStartData:find("|avoid=", 1, true) ~= nil
    and avoidStartData:find("1100.0:3300.0", 1, true) ~= nil
    and avoidStartData:find("2100.0:4300.0", 1, true) ~= nil
    and avoidStartData:match(";seq=%d+$") ~= nil,
  avoidStartData)
ke_onSendStart(avoidStartEv.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
local avoidRaceId = state_race_id()
local avoidSubmitText = make_track_text({
  id = 0, format = "sprint", surface = "asphalt", name = "Avoid submitted",
  finish = { 3100, 3500, 0 }, start = { 3200, 3600, 0 },
  route = { { 3200, 3600, 0 }, { 3150, 3550, 0 }, { 3100, 3500, 0 } },
})
submit_text(0, avoidRaceId, avoidSubmitText)
report("library_submit_accepted_for_recent",
  read_file(pending_path(avoidRaceId)) ~= "", "pending empty")
stop_race()

write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
events = {}
start_race()
local recentFinishEv = last_event("ke_pick_random_finish")
local recentFinishData = recentFinishEv and tostring(recentFinishEv.data or "") or ""
report("library_submit_finish_enters_avoid",
  recentFinishEv ~= nil and recentFinishData:find("3100.0:3500.0", 1, true) ~= nil,
  recentFinishData)
ke_onSendPos(recentFinishEv.pid, "3100.00|3500.00|0.00|test|asphalt")
local recentStartEv = last_event("ke_pick_random_start")
local recentStartData = recentStartEv and tostring(recentStartEv.data or "") or ""
report("library_submit_start_enters_avoid",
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
report("library_context_change_clears_recent_avoid",
  ctxFinishEv ~= nil and ctxFinishData:match("^auto|700|3200|seq=%d+$") ~= nil,
  ctxFinishData)
ke_onSendPos(ctxFinishEv.pid, "3100.00|3500.00|0.00|test|asphalt")
local ctxStartEv = last_event("ke_pick_random_start")
local ctxStartData = ctxStartEv and tostring(ctxStartEv.data or "") or ""
report("library_context_change_start_old_payload",
  ctxStartEv ~= nil and ctxStartData:find("avoid=", 1, true) == nil
    and ctxStartData:match("^[%-%d%.]+|[%-%d%.]+|[%-%d%.]+|1000|4000|seq=%d+$") ~= nil,
  ctxStartData)
ke_onSendStart(ctxStartEv.pid, "10.00|20.00|30.00|0.000|1.000|400.00")
stop_race()

-- ---------------------------------------------------------------------------
-- 11. generate: library is ignored, no ke_track and no pending, while the
--     picker avoid list uses recent generated finish/start points in memory
--     (never library rows) and resets on a map context change.
-- ---------------------------------------------------------------------------
write_current_map()
write_track_file(140, avoidTextA)
write_index({
  { id = 140, format = "sprint", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Avoid A" },
})
set_format("sprint", { random_start = true, mode = "generate" })
write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
os.remove(runtime .. "track_used.txt")
events = {}
start_race()
local genFinishEv = last_event("ke_pick_random_finish")
local genFinishData = genFinishEv and tostring(genFinishEv.data or "") or ""
report("generate_finish_payload_no_avoid_initially",
  genFinishEv ~= nil and genFinishData:match("^auto|700|3200|seq=%d+$") ~= nil,
  genFinishData)
ke_onSendPos(genFinishEv.pid, "5100.00|6100.00|0.00|test|asphalt")
local genStartEv = last_event("ke_pick_random_start")
local genStartData = genStartEv and tostring(genStartEv.data or "") or ""
report("generate_start_payload_old_format",
  genStartEv ~= nil and #split(genStartData) == 6
    and genStartData:find("avoid=", 1, true) == nil
    and genStartData:match("|seq=%d+$") ~= nil,
  genStartData)
ke_onSendStart(genStartEv.pid, "5200.00|6200.00|0.00|0.000|1.000|400.00")
local genRaceId = state_race_id()
local genPending = pending_path(genRaceId)
os.remove(genPending)
submit_text(0, genRaceId, submitTrack)
report("generate_no_ke_track_submit_ignored",
  genRaceId ~= "" and count_events("ke_track") == 0 and count_events("ke_prepare") >= 1
    and read_file(genPending) == "" and read_file(runtime .. "track_used.txt") == "",
  "track=" .. count_events("ke_track") .. " pending=" .. read_file(genPending)
    .. " used=" .. read_file(runtime .. "track_used.txt"))
stop_race()

write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
events = {}
start_race()
local genFinishEv2 = last_event("ke_pick_random_finish")
local genFinishData2 = genFinishEv2 and tostring(genFinishEv2.data or "") or ""
report("generate_avoid_uses_recent_generated_not_library",
  genFinishEv2 ~= nil and genFinishData2:find("5100.0:6100.0", 1, true) ~= nil
    and genFinishData2:find("1200.0:3400.0", 1, true) == nil,
  genFinishData2)
ke_onSendPos(genFinishEv2.pid, "5300.00|6300.00|0.00|test|asphalt")
local genStartEv2 = last_event("ke_pick_random_start")
local genStartData2 = genStartEv2 and tostring(genStartEv2.data or "") or ""
report("generate_start_avoid_uses_recent_generated_not_library",
  genStartEv2 ~= nil and genStartData2:find("5200.0:6200.0", 1, true) ~= nil
    and genStartData2:find("1100.0:3300.0", 1, true) == nil,
  genStartData2)
ke_onSendStart(genStartEv2.pid, "5400.00|6400.00|0.00|0.000|1.000|400.00")
stop_race()

write_current_map(MAP_PATH, "aaaaaaaaaaaaaaaa", MAP_SIG, "ke-route-v1")
write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
events = {}
start_race()
local genCtxFinishEv = last_event("ke_pick_random_finish")
local genCtxFinishData = genCtxFinishEv and tostring(genCtxFinishEv.data or "") or ""
report("generate_context_change_clears_recent_generated",
  genCtxFinishEv ~= nil and genCtxFinishData:match("^auto|700|3200|seq=%d+$") ~= nil,
  genCtxFinishData)
ke_onSendPos(genCtxFinishEv.pid, "5500.00|6500.00|0.00|test|asphalt")
local genCtxStartEv = last_event("ke_pick_random_start")
local genCtxStartData = genCtxStartEv and tostring(genCtxStartEv.data or "") or ""
report("generate_context_change_start_old_payload",
  genCtxStartEv ~= nil and genCtxStartData:find("avoid=", 1, true) == nil
    and #split(genCtxStartData) == 6
    and genCtxStartData:match("|seq=%d+$") ~= nil,
  genCtxStartData)
ke_onSendStart(genCtxStartEv.pid, "5600.00|6600.00|0.00|0.000|1.000|400.00")
stop_race()

-- heat_final in generate: the heat and the final both run without any cache.
write_current_map()
write_track_file(160, make_track_text({
  id = 160, format = "heat_final", surface = "asphalt", name = "Cached heat ignored",
}))
write_index({
  { id = 160, format = "heat_final", surface = "asphalt", favorite = true, name = "Cached heat ignored" },
})
set_world({ 0, 1, 2, 3 })
set_format("heat_final", { random_start = true, mode = "generate" })
write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
events = {}
start_race()
local heatGenFinish = last_event("ke_pick_random_finish")
if heatGenFinish then
  ke_onSendPos(heatGenFinish.pid, "7000.00|8000.00|0.00|test|asphalt")
end
local heatGenStart = last_event("ke_pick_random_start")
if heatGenStart then
  ke_onSendStart(heatGenStart.pid, "7100.00|8100.00|0.00|0.000|1.000|400.00")
end
local heatGenRaceId = state_race_id()
local heatGenTrackEvents = count_events("ke_track")
run_ticks(8)
arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
advance(10)
events = {}
ke_onTick()
local finalGenRaceId = state_race_id()
report("generate_heat_final_no_cache",
  heatGenFinish ~= nil and state_phase() == "countdown"
    and finalGenRaceId ~= heatGenRaceId
    and heatGenTrackEvents == 0 and count_events("ke_track") == 0
    and count_events("ke_prepare") == 2,
  "phase=" .. state_phase() .. " heatTrack=" .. tostring(heatGenTrackEvents)
    .. " finalTrack=" .. count_events("ke_track") .. " prep=" .. count_events("ke_prepare")
    .. " ids=" .. tostring(heatGenRaceId) .. "->" .. tostring(finalGenRaceId))
stop_race()

-- Roll clears the track name on every client; the HUD hides the previous name.
events = {}
ke_onChatMessage(0, "Player0", "/roll")
report("roll_race_track_empty",
  last_event("ke_race_track") ~= nil and event_data("ke_race_track") == ""
    and count_events("ke_race_track") >= 1,
  tostring(event_data("ke_race_track")))

-- ---------------------------------------------------------------------------
-- 10. Forced launch from the dashboard (`START_TRACK|<id>|...`):
--     exact enabled track id, its format/name, generate mode still ships it,
--     unknown ids do not start, and the forced id is one-shot.  State lives in
--     a global table to stay under the chunk's Lua local-variable limit.
-- ---------------------------------------------------------------------------
forcedTest = {}
stop_race()
write_current_map()
write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
forcedTest.ringText = make_track_text({
  id = 401, format = "ring", surface = "asphalt", name = "Forced ring",
  route = { { 0, 0, 0 }, { 250, 0, 0 }, { 250, 250, 0 }, { 0, 250, 0 } },
  finish = { 0, 0, 0 }, start = { 0, 0, 0 },
})
forcedTest.normalText = make_track_text({
  id = 402, format = "sprint", surface = "asphalt", name = "Normal favorite",
  finish = { 0, 800, 0 }, start = { 0, 0, 0 },
  route = { { 0, 0, 0 }, { 0, 400, 0 }, { 0, 800, 0 } },
})
forcedTest.genText = make_track_text({
  id = 403, format = "sprint", surface = "asphalt", name = "Generate forced",
  finish = { 0, 1200, 0 }, start = { 0, 0, 0 },
  route = { { 0, 0, 0 }, { 0, 600, 0 }, { 0, 1200, 0 } },
})
write_track_file(401, forcedTest.ringText)
write_track_file(402, forcedTest.normalText)
write_track_file(403, forcedTest.genText)
write_track_file(404, make_track_text({ id = 404, name = "Disabled forced" }))
write_track_file(405, make_track_text({
  id = 405, map_path = "/levels/italy/info.json", name = "Foreign forced",
}))
write_index(pad_bucket({
  { id = 401, format = "ring", surface = "asphalt", favorite = false, name = "Forced ring" },
  { id = 402, format = "sprint", surface = "asphalt", favorite = true, name = "Normal favorite" },
  { id = 403, format = "sprint", surface = "asphalt", favorite = false, name = "Generate forced" },
  { id = 404, format = "sprint", surface = "asphalt", enabled = false, name = "Disabled forced" },
  { id = 405, format = "sprint", surface = "asphalt", favorite = false, name = "Foreign forced" },
}, "sprint", "asphalt"))
set_world({ 0, 1 })
set_format("sprint", { random_start = true, mode = "library" })
events = {}
os.remove(runtime .. "track_used.txt")
write_file(runtime .. "cmd.txt", "START_TRACK|401|0|15|1\n")
advance(1)
ke_onTick()
forcedTest.prep = last_prepare_index(0)
forcedTest.text, forcedTest.header = track_before_prepare(0, forcedTest.prep, state_race_id(), 401, "ring", "asphalt")
report("start_track_forces_library_id",
  forcedTest.prep ~= nil and forcedTest.header and tonumber(forcedTest.header[3]) == 401
    and forcedTest.header[4] == "ring" and forcedTest.text == forcedTest.ringText
    and read_used() == "401|" .. state_race_id() .. "|" .. tostring(fake_now) .. "\n",
  tostring(forcedTest.header and forcedTest.header[3]) .. " used=" .. read_used())
report("start_track_uses_track_name_and_format",
  track_label_before_prepare(0) == "Forced ring"
    and state_text():find('"label":"Forced ring"', 1, true) ~= nil
    and count_events("ke_pick_random_finish") == 0,
  tostring(track_label_before_prepare(0)) .. " state=" .. state_text())
stop_race()

events = {}
write_file(runtime .. "cmd.txt", "START_TRACK|9999|0|15|1\n")
advance(1)
ke_onTick()
forcedTest.unknownMsg = false
for _, msg in ipairs(sent) do
  if tostring(msg):find("не найдена", 1, true) then forcedTest.unknownMsg = true end
end
report("start_track_unknown_id_no_launch",
  state_phase() ~= "countdown" and state_phase() ~= "racing"
    and (last_prepare_index(0) or 0) == 0 and count_events("ke_track") == 0
    and forcedTest.unknownMsg,
  "phase=" .. state_phase() .. " track=" .. tostring(count_events("ke_track")))

events = {}
os.remove(runtime .. "track_used.txt")
start_race()
forcedTest.prep = last_prepare_index(0)
forcedTest.text, forcedTest.header = track_before_prepare(0, forcedTest.prep, state_race_id(), 402, "sprint", "asphalt")
report("start_track_does_not_stick_next_race",
  forcedTest.prep ~= nil and forcedTest.header and tonumber(forcedTest.header[3]) == 402
    and forcedTest.text == forcedTest.normalText
    and read_used() == "402|" .. state_race_id() .. "|" .. tostring(fake_now) .. "\n",
  tostring(forcedTest.header and forcedTest.header[3]) .. " used=" .. read_used())
stop_race()

forcedTest.ctx = KE_TRACK.currentMap()
forcedTest.rows = {
  disabled = KE_TRACK.selectById(forcedTest.ctx, 404),
  foreign = KE_TRACK.selectById(forcedTest.ctx, 405),
  missing = KE_TRACK.selectById(forcedTest.ctx, 9999),
  disabledRow = KE_TRACK.rowById(forcedTest.ctx, 404),
}
report("start_track_select_by_id_filters",
  forcedTest.rows.disabled == nil and forcedTest.rows.foreign == nil
    and forcedTest.rows.missing == nil and forcedTest.rows.disabledRow ~= nil
    and forcedTest.rows.disabledRow.enabled == false,
  tostring(forcedTest.rows.disabled) .. "/" .. tostring(forcedTest.rows.foreign)
    .. "/" .. tostring(forcedTest.rows.missing))

set_format("sprint", { random_start = true, mode = "generate" })
events = {}
os.remove(runtime .. "track_used.txt")
write_file(runtime .. "cmd.txt", "START_TRACK|403|0|15|1\n")
advance(1)
ke_onTick()
forcedTest.prep = last_prepare_index(0)
forcedTest.text, forcedTest.header = track_before_prepare(0, forcedTest.prep, state_race_id(), 403, "sprint", "asphalt")
report("start_track_works_in_generate_mode",
  forcedTest.prep ~= nil and forcedTest.header and tonumber(forcedTest.header[3]) == 403
    and forcedTest.header[4] == "sprint" and forcedTest.text == forcedTest.genText
    and track_label_before_prepare(0) == "Generate forced",
  tostring(forcedTest.header and forcedTest.header[3]) .. " label=" .. tostring(track_label_before_prepare(0)))
stop_race()

-- Fresh ring generation: the first submitted ring route is broadcast to all
-- clients (pid -1) during the countdown as the shared geometry.
write_index({})
set_format("ring", { random_start = true, mode = "library" })
events = {}
start_race()
local ringGenPick = last_event("ke_pick_random_finish")
if ringGenPick then ke_onSendPos(ringGenPick.pid, "0.00|0.00|0.00|ring test|asphalt") end
local ringGenRaceId = state_race_id()
local ringGenTrack = make_track_text({
  id = 0, format = "ring", surface = "asphalt", name = "Ring shared",
  route = { { 0, 0, 0 }, { 250, 0, 0 }, { 250, 250, 0 }, { 0, 250, 0 } },
  finish = { 0, 0, 0 }, start = { 0, 0, 0 },
  checkpoints = { { 1, 250, 0, 0 } },
})
local ringGenBefore = #events
submit_text(0, ringGenRaceId, ringGenTrack)
local bcast = {}
for i = ringGenBefore + 1, #events do
  if events[i].event == "ke_track" and events[i].pid == -1 then bcast[#bcast + 1] = events[i] end
end
local bcastText, bcastHeader = assemble_track_from_events(bcast)
report("ring_submit_broadcasts_shared_track",
  ringGenPick ~= nil and state_phase() == "countdown" and bcastHeader ~= nil
    and bcastHeader[2] == ringGenRaceId and bcastHeader[4] == "ring"
    and bcastText ~= nil and bcastText:find("NAME|Ring shared", 1, true) ~= nil,
  "phase=" .. state_phase() .. " header=" .. tostring(bcastHeader and bcastHeader[2])
    .. " len=" .. tostring(bcastText and #bcastText))
local ringGenAfter = #events
submit_text(1, ringGenRaceId, make_track_text({
  id = 0, format = "ring", surface = "asphalt", name = "Second ring",
  route = { { 0, 0, 0 }, { 300, 0, 0 }, { 300, 200, 0 }, { 0, 200, 0 } },
  finish = { 0, 0, 0 }, start = { 0, 0, 0 },
  checkpoints = { { 1, 300, 0, 0 } },
}))
local secondBroadcast = false
for i = ringGenAfter + 1, #events do
  if events[i].event == "ke_track" and events[i].pid == -1 then secondBroadcast = true end
end
report("ring_second_submit_no_rebroadcast", not secondBroadcast,
  "second_broadcast=" .. tostring(secondBroadcast))
stop_race()

-- ---------------------------------------------------------------------------
-- 12. Rally force selection, library fallback on invalid start/countdown and
--     deferred race_start history. Uses a global table so the harness main
--     chunk stays under the Lua local-variable limit.
-- ---------------------------------------------------------------------------
RALLY_T = {}
stop_race()
write_current_map()
RALLY_T.gravelText = make_track_text({
  id = 610, format = "rally", surface = "gravel", name = "Library gravel rally",
  route = { { 0, 0, 0 }, { 0, 500, 0 }, { 0, 1000, 0 }, { 0, 1500, 0 } },
  finish = { 0, 1500, 0 }, start = { 0, 0, 0 },
  checkpoints = { { 1, 0, 500, 0 } },
})
RALLY_T.asphaltText = make_track_text({
  id = 611, format = "rally", surface = "asphalt", name = "Library asphalt rally",
  route = { { 200, 0, 0 }, { 200, 500, 0 }, { 200, 1000, 0 }, { 200, 1500, 0 } },
  finish = { 200, 1500, 0 }, start = { 200, 0, 0 },
  checkpoints = { { 1, 200, 500, 0 } },
})
write_track_file(610, RALLY_T.gravelText)
write_track_file(611, RALLY_T.asphaltText)
write_index({
  { id = 610, format = "rally", surface = "gravel", favorite = true, last = 10, times = 0, name = "Library gravel rally" },
  { id = 611, format = "rally", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Library asphalt rally" },
})
set_format("rally", { random_start = true, mode = "library", max = 10 })
RALLY_T.forcedGravel = KE_TRACK.selectForRace("rally", "gravel", true)
RALLY_T.forcedAsphalt = KE_TRACK.selectForRace("rally", "asphalt", true)
RALLY_T.plainGravel = KE_TRACK.selectForRace("rally", "gravel")
report("rally_force_select_below_limit",
  RALLY_T.forcedGravel and RALLY_T.forcedGravel.record and RALLY_T.forcedGravel.record.id == 610
    and RALLY_T.forcedAsphalt and RALLY_T.forcedAsphalt.record and RALLY_T.forcedAsphalt.record.id == 611
    and RALLY_T.plainGravel == nil,
  "g=" .. tostring(RALLY_T.forcedGravel and RALLY_T.forcedGravel.record and RALLY_T.forcedGravel.record.id)
    .. " a=" .. tostring(RALLY_T.forcedAsphalt and RALLY_T.forcedAsphalt.record and RALLY_T.forcedAsphalt.record.id)
    .. " plain=" .. tostring(RALLY_T.plainGravel))
set_format("rally", { random_start = true, mode = "generate", max = 10 })
start_race()
stop_race()
report("rally_force_select_ignores_generate_mode",
  KE_TRACK.selectForRace("rally", "gravel", true) == nil,
  tostring(KE_TRACK.selectForRace("rally", "gravel", true)))
set_format("rally", { random_start = true, mode = "library", max = 10 })

-- ke_send_start NONE for rally: fallback to the enabled library track of the
-- chosen surface before any retry; no history before GO.
set_world({ 0, 1 })
events = {}
sent = {}
os.remove(runtime .. "events.ndjson")
RALLY_T.histBeforeFallback = read_file(runtime .. "events.ndjson")
start_race()
RALLY_T.noneFinishPick = last_event("ke_pick_random_finish")
RALLY_T.noneMode = RALLY_T.noneFinishPick and tostring(RALLY_T.noneFinishPick.data or ""):match("^([^|]+)") or ""
RALLY_T.noneSurface = (RALLY_T.noneMode == "rally_asphalt") and "asphalt" or "gravel"
RALLY_T.noneTrackId = (RALLY_T.noneSurface == "asphalt") and 611 or 610
if RALLY_T.noneFinishPick then
  ke_onSendPos(RALLY_T.noneFinishPick.pid, "900.00|1900.00|0.00|Random rally finish|" .. RALLY_T.noneSurface)
end
RALLY_T.noneStartPick = last_event("ke_pick_random_start")
if RALLY_T.noneStartPick then
  ke_onSendStart(RALLY_T.noneStartPick.pid, "NONE")
end
RALLY_T.nonePrep = last_prepare_index(0)
RALLY_T.noneChosen, RALLY_T.noneHeader = track_before_prepare(0, RALLY_T.nonePrep, state_race_id(),
  RALLY_T.noneTrackId, "rally", RALLY_T.noneSurface)
RALLY_T.noneHist = read_file(runtime .. "events.ndjson"):sub(#RALLY_T.histBeforeFallback + 1)
report("rally_send_start_none_falls_back_to_library",
  RALLY_T.noneFinishPick ~= nil and RALLY_T.noneStartPick ~= nil and state_phase() == "countdown"
    and RALLY_T.noneHeader ~= nil and tonumber(RALLY_T.noneHeader[3]) == RALLY_T.noneTrackId
    and RALLY_T.noneChosen == read_file(runtime .. "tracks/" .. tostring(RALLY_T.noneTrackId) .. ".trk")
    and event_data("ke_rally_surface") == RALLY_T.noneSurface
    and count_events("ke_pick_random_finish") == 1
    and count_events("ke_pick_random_start") == 1,
  "finish=" .. tostring(RALLY_T.noneFinishPick ~= nil) .. " start=" .. tostring(RALLY_T.noneStartPick ~= nil)
    .. " phase=" .. state_phase() .. " track=" .. tostring(RALLY_T.noneHeader and RALLY_T.noneHeader[3])
    .. " surf=" .. tostring(event_data("ke_rally_surface")))
RALLY_T.libFinishFile = read_file("Resources/Server/KunetskaEvents/finish_point.txt")
RALLY_T.libFinishX = (RALLY_T.noneSurface == "asphalt") and "200.00" or "0.00"
report("rally_library_fallback_saves_library_finish",
  RALLY_T.libFinishFile:find(RALLY_T.libFinishX .. "|1500.00|0.00", 1, true) ~= nil
    and RALLY_T.libFinishFile:find("Library " .. RALLY_T.noneSurface .. " rally", 1, true) ~= nil
    and state_text():find('"label":"Library ' .. RALLY_T.noneSurface .. ' rally"', 1, true) ~= nil,
  RALLY_T.libFinishFile)
report("rally_fallback_history_deferred_before_go",
  state_phase() == "countdown"
    and RALLY_T.noneHist:find('"type":"race_start"', 1, true) == nil
    and RALLY_T.noneHist:find('"type":"race_end"', 1, true) == nil,
  RALLY_T.noneHist:sub(1, 160))
RALLY_T.noneRaceId = state_race_id()
events = {}
advance(10)
ke_onTick()
report("rally_send_start_none_no_pending",
  state_phase() == "countdown" and state_race_id() == RALLY_T.noneRaceId
    and count_events("ke_pick_random_finish") == 0
    and count_events("ke_pick_random_start") == 0
    and count_events("ke_prepare") == 0,
  "phase=" .. state_phase() .. " finish=" .. count_events("ke_pick_random_finish")
    .. " start=" .. count_events("ke_pick_random_start")
    .. " prep=" .. count_events("ke_prepare"))
run_ticks(5)
RALLY_T.noneHistGo = read_file(runtime .. "events.ndjson"):sub(#RALLY_T.histBeforeFallback + 1)
report("rally_history_start_logged_at_go",
  state_phase() == "racing"
    and RALLY_T.noneHistGo:find('"type":"race_start"', 1, true) ~= nil
    and RALLY_T.noneHistGo:find('"format":"rally"', 1, true) ~= nil
    and RALLY_T.noneHistGo:find('"track":"Library ' .. RALLY_T.noneSurface .. ' rally"', 1, true) ~= nil,
  "phase=" .. state_phase() .. " hist=" .. RALLY_T.noneHistGo:sub(-240))
stop_race()

-- No library: ke_send_start NONE requests another finish of the same surface,
-- avoiding the old one, and a valid follow-up completes the launch.
write_current_map()
write_index({})
set_format("rally", { random_start = true, mode = "library", max = 10 })
set_world({ 0, 1 })
events = {}
sent = {}
start_race()
RALLY_T.noLibPick = last_event("ke_pick_random_finish")
RALLY_T.noLibMode = RALLY_T.noLibPick and tostring(RALLY_T.noLibPick.data or ""):match("^([^|]+)") or ""
RALLY_T.noLibSurface = (RALLY_T.noLibMode == "rally_asphalt") and "asphalt" or "gravel"
if RALLY_T.noLibPick then
  ke_onSendPos(RALLY_T.noLibPick.pid, "100.00|1100.00|0.00|Old rally finish|" .. RALLY_T.noLibSurface)
end
RALLY_T.noLibStart = last_event("ke_pick_random_start")
if RALLY_T.noLibStart then
  ke_onSendStart(RALLY_T.noLibStart.pid, "NONE")
end
RALLY_T.retryFinish = last_event("ke_pick_random_finish")
RALLY_T.retryFinishData = RALLY_T.retryFinish and tostring(RALLY_T.retryFinish.data or "") or ""
report("rally_send_start_none_without_library_retries_finish",
  RALLY_T.noLibPick ~= nil and RALLY_T.noLibStart ~= nil and state_phase() == "idle"
    and RALLY_T.retryFinish ~= nil and RALLY_T.retryFinish ~= RALLY_T.noLibPick
    and count_events("ke_pick_random_finish") == 2
    and RALLY_T.retryFinishData:find(RALLY_T.noLibMode, 1, true) ~= nil
    and RALLY_T.retryFinishData:find("avoid=", 1, true) ~= nil
    and RALLY_T.retryFinishData:find("100.0:1100.0", 1, true) ~= nil
    and state_text():find('"rally_surface":"' .. RALLY_T.noLibSurface .. '"', 1, true) ~= nil,
  "phase=" .. state_phase() .. " picks=" .. count_events("ke_pick_random_finish")
    .. " data=" .. RALLY_T.retryFinishData)
if RALLY_T.retryFinish then
  ke_onSendPos(RALLY_T.retryFinish.pid, "120.00|1200.00|0.00|New rally finish|" .. RALLY_T.noLibSurface)
end
RALLY_T.retryStart = last_event("ke_pick_random_start")
RALLY_T.prepBeforeRetryLaunch = count_events("ke_prepare")
if RALLY_T.retryStart then
  ke_onSendStart(RALLY_T.retryStart.pid, "10.00|20.00|30.00|0.000|1.000|1000")
end
report("rally_send_start_none_retry_completes_launch",
  RALLY_T.retryFinish ~= nil and RALLY_T.retryStart ~= nil and state_phase() == "countdown"
    and count_events("ke_prepare") > RALLY_T.prepBeforeRetryLaunch,
  "finish=" .. tostring(RALLY_T.retryFinish ~= nil) .. " start=" .. tostring(RALLY_T.retryStart ~= nil)
    .. " phase=" .. state_phase() .. " prep=" .. count_events("ke_prepare"))
stop_race()

-- Countdown validation failure falls back to the library track once; duplicate
-- reports from several clients do not start a second retry.
write_current_map()
write_index({
  { id = 610, format = "rally", surface = "gravel", favorite = true, last = 10, times = 0, name = "Library gravel rally" },
  { id = 611, format = "rally", surface = "asphalt", favorite = false, last = 0, times = 0, name = "Library asphalt rally" },
})
set_format("rally", { random_start = true, mode = "library", max = 10 })
write_track_file(610, RALLY_T.gravelText)
write_track_file(611, RALLY_T.asphaltText)
set_world({ 0, 1 })
events = {}
sent = {}
os.remove(runtime .. "events.ndjson")
RALLY_T.histBeforeDupe = read_file(runtime .. "events.ndjson")
start_race()
RALLY_T.cdFinish = last_event("ke_pick_random_finish")
RALLY_T.cdMode = RALLY_T.cdFinish and tostring(RALLY_T.cdFinish.data or ""):match("^([^|]+)") or ""
RALLY_T.cdSurface = (RALLY_T.cdMode == "rally_asphalt") and "asphalt" or "gravel"
RALLY_T.cdTrackId = (RALLY_T.cdSurface == "asphalt") and 611 or 610
if RALLY_T.cdFinish then
  ke_onSendPos(RALLY_T.cdFinish.pid, "800.00|1800.00|0.00|Bad rally finish|" .. RALLY_T.cdSurface)
end
RALLY_T.cdStart = last_event("ke_pick_random_start")
if RALLY_T.cdStart then
  ke_onSendStart(RALLY_T.cdStart.pid, "10.00|20.00|30.00|0.000|1.000|1000")
end
RALLY_T.cdRaceId = state_race_id()
RALLY_T.cdPrepared = count_events("ke_prepare")
events = {}
sent = {}
ke_onRallyUnavailable(RALLY_T.cdStart and RALLY_T.cdStart.pid or 0, "runoff 69")
RALLY_T.fbRaceId = state_race_id()
RALLY_T.fbPrep = last_prepare_index(0)
RALLY_T.fbText, RALLY_T.fbHeader = track_before_prepare(0, RALLY_T.fbPrep, RALLY_T.fbRaceId,
  RALLY_T.cdTrackId, "rally", RALLY_T.cdSurface)
report("rally_countdown_unavailable_falls_back_to_library",
  RALLY_T.cdFinish ~= nil and RALLY_T.cdStart ~= nil and RALLY_T.cdPrepared >= 2
    and state_phase() == "countdown" and RALLY_T.fbRaceId ~= RALLY_T.cdRaceId
    and RALLY_T.fbHeader ~= nil and tonumber(RALLY_T.fbHeader[3]) == RALLY_T.cdTrackId
    and RALLY_T.fbText == read_file(runtime .. "tracks/" .. tostring(RALLY_T.cdTrackId) .. ".trk")
    and event_data("ke_rally_surface") == RALLY_T.cdSurface
    and count_events("ke_pick_random_finish") == 0,
  "phase=" .. state_phase() .. " ids=" .. tostring(RALLY_T.cdRaceId) .. "->" .. tostring(RALLY_T.fbRaceId)
    .. " track=" .. tostring(RALLY_T.fbHeader and RALLY_T.fbHeader[3])
    .. " prep=" .. count_events("ke_prepare"))
RALLY_T.dupeRaceId = state_race_id()
events = {}
sent = {}
ke_onRallyUnavailable(RALLY_T.cdStart and RALLY_T.cdStart.pid or 0, "runoff 69")
ke_onRallyUnavailable(1, "runoff 69")
report("rally_duplicate_unavailable_single_fallback",
  state_phase() == "countdown" and state_race_id() == RALLY_T.dupeRaceId
    and count_events("ke_pick_random_finish") == 0
    and count_events("ke_prepare") == 0
    and count_events("ke_track") == 0,
  "phase=" .. state_phase() .. " id=" .. state_race_id() .. "/" .. RALLY_T.dupeRaceId
    .. " picks=" .. count_events("ke_pick_random_finish")
    .. " prep=" .. count_events("ke_prepare"))
advance(1)
ke_onTick()
RALLY_T.histDupe = read_file(runtime .. "events.ndjson"):sub(#RALLY_T.histBeforeDupe + 1)
report("rally_countdown_fallback_no_history_before_go",
  state_phase() == "countdown"
    and RALLY_T.histDupe:find('"type":"race_start"', 1, true) == nil
    and RALLY_T.histDupe:find('"type":"race_end"', 1, true) == nil,
  RALLY_T.histDupe:sub(1, 160))
stop_race()

EXTRA_T = {}
function EXTRA_T.run()
  -- 13. A bad first submit must not consume the one-shot slot: a valid second
  --     participant can still submit and create the pending track.
  stop_race()
  write_current_map()
  set_world({ 0, 1 })
  write_index({})
  set_format("sprint", { random_start = true, mode = "library" })
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_random_start")
  if pick then ke_onSendStart(pick.pid, "10.00|20.00|30.00|0.000|1.000|400") end
  local raceId = state_race_id()
  local validText = make_track_text({
    id = 0, format = "sprint", surface = "asphalt", name = "Second valid",
    finish = { 10, 400, 30 }, start = { 10, 20, 30 },
    route = { { 10, 20, 30 }, { 10, 220, 30 }, { 10, 420, 30 } },
    checkpoints = { { 1, 10, 220, 30 } },
  })
  submit_text(0, raceId, validText, { crc = "deadbeef" })
  local afterBad = read_file(pending_path(raceId))
  submit_text(1, raceId, validText)
  local afterGood = read_file(pending_path(raceId))
  report("submit_bad_crc_then_valid_second",
    afterBad == "" and afterGood ~= "" and afterGood:find("FORMAT|sprint", 1, true) ~= nil,
    "bad=" .. #afterBad .. " good=" .. #afterGood)
  stop_race()

  -- 14. Ring submissions without CPs or with a foreign finish are rejected.
  write_index({})
  set_format("ring", { random_start = true, mode = "library", max = 10 })
  events = {}
  sent = {}
  start_race()
  local ringPick = last_event("ke_pick_random_finish")
  if ringPick then ke_onSendPos(ringPick.pid, "0.00|0.00|0.00|Ring finish|asphalt") end
  local ringRid = state_race_id()
  local ringNoCp = make_track_text({
    id = 0, format = "ring", surface = "asphalt", name = "Zero CP ring",
    route = { { 0, 0, 0 }, { 250, 0, 0 }, { 250, 250, 0 }, { 0, 250, 0 } },
    finish = { 0, 0, 0 }, start = { 0, 0, 0 }, checkpoints = {},
  })
  submit_text(0, ringRid, ringNoCp)
  local noCpPending = read_file(pending_path(ringRid))
  local ringWrongFinish = make_track_text({
    id = 0, format = "ring", surface = "asphalt", name = "Wrong finish ring",
    route = { { 100, 100, 0 }, { 350, 100, 0 }, { 350, 350, 0 }, { 100, 350, 0 } },
    finish = { 100, 100, 0 }, start = { 100, 100, 0 },
    checkpoints = { { 1, 100, 350, 0 } },
  })
  submit_text(1, ringRid, ringWrongFinish)
  local wrongFinishPending = read_file(pending_path(ringRid))
  report("ring_submit_rejects_zero_cp_and_wrong_finish",
    noCpPending == "" and wrongFinishPending == "",
    "nocp=" .. #noCpPending .. " wrong=" .. #wrongFinishPending)
  stop_race()

  -- 15. Library fallback below tracks_max when a local sprint route fails.
  write_current_map()
  local fallbackText = make_track_text({
    id = 20, format = "sprint", surface = "asphalt", name = "Fallback sprint",
    finish = { 0, 800, 0 }, start = { 0, 0, 0 },
    route = { { 0, 0, 0 }, { 0, 400, 0 }, { 0, 800, 0 } },
    checkpoints = { { 1, 0, 400, 0 } },
  })
  write_track_file(20, fallbackText)
  write_index({ { id = 20, format = "sprint", surface = "asphalt", favorite = true, name = "Fallback sprint" } })
  set_world({ 0, 1 })
  set_format("sprint", { random_start = true, mode = "library", max = 10 })
  write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
  advance(1)
  ke_onTick()
  events = {}
  sent = {}
  start_race()
  local fp = last_event("ke_pick_random_finish")
  if fp then ke_onSendPos(fp.pid, "0.00|800.00|0.00|Local finish|asphalt") end
  local sp = last_event("ke_pick_random_start")
  if sp then ke_onSendStart(sp.pid, "0.00|0.00|0.00|0.000|1.000|800") end
  local oldRace = state_race_id()
  ke_onSprintUnavailable(sp and sp.pid or 0, "150|400")
  local fbPrep = last_prepare_index(0)
  local fbText, fbHeader = track_before_prepare(0, fbPrep, state_race_id(), 20, "sprint", "asphalt")
  report("sprint_countdown_unavailable_library_fallback_below_max",
    state_phase() == "countdown" and state_race_id() ~= oldRace
      and fbHeader ~= nil and tonumber(fbHeader[3]) == 20 and fbText == fallbackText,
    "phase=" .. state_phase() .. " id=" .. tostring(fbHeader and fbHeader[3]))
  stop_race()

  -- 16. START_RANDOM_RACE in library mode with a full bucket launches the
  --     library track directly without asking the finish picker.
  write_current_map()
  local fullText = make_track_text({
    id = 30, format = "sprint", surface = "asphalt", name = "Full bucket sprint",
    finish = { 0, 800, 0 }, start = { 0, 0, 0 },
    route = { { 0, 0, 0 }, { 0, 400, 0 }, { 0, 800, 0 } },
    checkpoints = { { 1, 0, 400, 0 } },
  })
  write_track_file(30, fullText)
  write_index(pad_bucket({
    { id = 30, format = "sprint", surface = "asphalt", favorite = true, name = "Full bucket sprint" },
  }, "sprint", "asphalt", 10))
  set_world({ 0, 1 })
  set_format("sprint", { random_start = true, mode = "library", max = 10 })
  events = {}
  sent = {}
  write_file(runtime .. "cmd.txt", "START_RANDOM_RACE|0|15|auto|700|3200|sprint|1\n")
  advance(1)
  ke_onTick()
  local directPrep = last_prepare_index(0)
  local directText, directHeader = track_before_prepare(0, directPrep, state_race_id(), 30, "sprint", "asphalt")
  report("start_random_race_full_bucket_skips_picker",
    count_events("ke_pick_random_finish") == 0 and count_events("ke_pick_random_start") == 0
      and directHeader ~= nil and tonumber(directHeader[3]) == 30 and directText == fullText,
    "picks=" .. count_events("ke_pick_random_finish") .. "/" .. count_events("ke_pick_random_start")
      .. " track=" .. tostring(directHeader and directHeader[3]))
  stop_race()

  -- 17. Forced library sprint track under a ring config: track format/name win,
  --     the applied config finish_radius is sent in ke_prepare.
  write_current_map()
  local cfgText = make_track_text({
    id = 40, format = "sprint", surface = "asphalt", name = "Config radius sprint",
    finish = { 0, 800, 0 }, start = { 0, 0, 0 },
    route = { { 0, 0, 0 }, { 0, 400, 0 }, { 0, 800, 0 } },
    checkpoints = { { 1, 0, 400, 0 } }, radius = 15,
  })
  write_track_file(40, cfgText)
  write_index(pad_bucket({
    { id = 40, format = "sprint", surface = "asphalt", favorite = true, name = "Config radius sprint" },
  }, "sprint", "asphalt", 10))
  local cfgf = assert(io.open("Resources/Server/KunetskaEvents/settings.txt", "w"))
  cfgf:write("language=en\nallow_repair=0\nrepair_mode=disq\nrace_format=ring\n"
    .. "ring_laps=3\nrandom_start=1\nready_check_enabled=0\ncountdown_sec=3\n"
    .. "finish_timeout=30\ncheckpoints_enabled=0\ndnf_broken=0\npowerup_mode=off\n"
    .. "balance_enabled=0\nfinish_radius=25\ntracks_mode=library\ntracks_max=10\n")
  cfgf:close()
  set_world({ 0, 1 })
  events = {}
  sent = {}
  write_file(runtime .. "cmd.txt", "START_TRACK|40|0|25|1\n")
  advance(1)
  ke_onTick()
  local cfgPrep = last_prepare_index(0)
  local _, cfgHeader = track_before_prepare(0, cfgPrep, state_race_id(), 40, "sprint", "asphalt")
  local cfgParts = prepare_parts(0)
  local formatEvent = last_event("ke_race_format")
  report("track_launch_uses_track_format_and_config_radius",
    cfgHeader ~= nil and tonumber(cfgHeader[3]) == 40 and cfgHeader[4] == "sprint"
      and cfgParts and tonumber(cfgParts[8]) == 25
      and formatEvent and tostring(formatEvent.data) == "sprint",
    "track=" .. tostring(cfgHeader and cfgHeader[3]) .. " fmt=" .. tostring(cfgHeader and cfgHeader[4])
      .. " radius=" .. tostring(cfgParts and cfgParts[8])
      .. " event=" .. tostring(formatEvent and formatEvent.data))
  stop_race()
end
EXTRA_T.run()
EXTRA_T = nil

-- ---------------------------------------------------------------------------
-- 18. Wave 3: abandoned ke_track_submit assembly slot TTL and selection
--     rollback (failed launch / failed library retry must keep finish_point).
-- ---------------------------------------------------------------------------
WAVE3_T = {}
function WAVE3_T.run()
  stop_race()
  write_current_map()
  write_index({})
  set_world({ 0, 1 })
  set_format("sprint", { random_start = true, mode = "library" })
  events = {}
  sent = {}
  start_race()
  local pick = last_event("ke_pick_random_start")
  if pick then ke_onSendStart(pick.pid, "10.00|20.00|30.00|0.000|1.000|400") end
  local raceId = state_race_id()
  local validText = make_track_text({
    id = 0, format = "sprint", surface = "asphalt", name = "TTL submit",
    finish = { 10, 400, 30 }, start = { 10, 20, 30 },
    route = { { 10, 20, 30 }, { 10, 220, 30 }, { 10, 420, 30 } },
    checkpoints = { { 1, 10, 220, 30 } },
  })
  local pendingFile = pending_path(raceId)
  os.remove(pendingFile)
  local crc = string.format("%08x", KE_TRACK.crc32(validText))
  -- Participant 0 starts an upload but never sends the chunks.
  ke_onTrackSubmit(0, string.format("H|%s|1|%s|%d", raceId, crc, #validText))
  submit_text(1, raceId, validText)
  local blockedInitially = read_file(pendingFile) == ""
  advance(3)
  ke_onTick()
  submit_text(1, raceId, validText)
  local blockedBeforeTtl = read_file(pendingFile) == ""
  advance(2)
  ke_onTick()
  submit_text(1, raceId, validText)
  local slotReused = read_file(pendingFile) ~= ""
  report("submit_abandoned_slot_expires_for_next_client",
    blockedInitially and blockedBeforeTtl and slotReused,
    "blocked=" .. tostring(blockedInitially) .. "/" .. tostring(blockedBeforeTtl)
      .. " reused=" .. tostring(slotReused))
  stop_race()

  -- Failed library launch (empty car pool) must restore state.finish and keep
  -- finish_point.txt; a successful launch saves the selected library finish.
  write_current_map()
  local rbText = make_track_text({
    id = 450, format = "sprint", surface = "asphalt", name = "Rollback library",
    finish = { 321, 654, 0 }, start = { 100, 100, 0 },
    route = { { 100, 100, 0 }, { 100, 400, 0 }, { 100, 700, 0 } },
    checkpoints = { { 1, 100, 400, 0 } },
  })
  write_track_file(450, rbText)
  write_index(pad_bucket({
    { id = 450, format = "sprint", surface = "asphalt", favorite = true, name = "Rollback library" },
  }, "sprint", "asphalt", 10))
  set_world({ 0, 1 })
  set_format("sprint", { random_start = false, mode = "library", max = 10 })
  local finishFile = "Resources/Server/KunetskaEvents/finish_point.txt"
  local poolFile = "Resources/Server/KunetskaEvents/active_pool.txt"
  local finishFileBefore = read_file(finishFile)
  local stateFinishBefore = state_text():match('"finish":(%b{})') or ""
  write_file(poolFile, "# empty\n")
  events = {}
  sent = {}
  start_race()
  local failedLaunchOk = state_phase() == "idle"
    and read_file(finishFile) == finishFileBefore
    and (state_text():match('"finish":(%b{})') or "") == stateFinishBefore
    and state_text():find("Rollback library", 1, true) == nil
  report("library_failed_launch_rolls_back_finish",
    failedLaunchOk and finishFileBefore ~= "",
    "phase=" .. state_phase() .. " file=" .. read_file(finishFile)
      .. " state=" .. (state_text():match('"finish":(%b{})') or ""))

  write_file(poolFile, "covet|Ibishu Covet|base_a\n")
  events = {}
  sent = {}
  start_race()
  local finishAfterSuccess = read_file(finishFile)
  report("library_successful_launch_saves_finish",
    state_phase() == "countdown"
      and finishAfterSuccess:find("321.00|654.00|0.00", 1, true) ~= nil
      and finishAfterSuccess:find("Rollback library", 1, true) ~= nil
      and state_text():find('"label":"Rollback library"', 1, true) ~= nil,
    "phase=" .. state_phase() .. " file=" .. finishAfterSuccess)

  -- A failed library retry from countdown (empty pool) must roll back the
  -- candidate track finish and leave the current race finish saved.
  local retryText = make_track_text({
    id = 451, format = "sprint", surface = "asphalt", name = "Retry library 451",
    finish = { 555, 666, 0 }, start = { 300, 300, 0 },
    route = { { 300, 300, 0 }, { 300, 600, 0 }, { 300, 900, 0 } },
    checkpoints = { { 1, 300, 600, 0 } },
  })
  write_track_file(451, retryText)
  write_index(pad_bucket({
    { id = 451, format = "sprint", surface = "asphalt", favorite = true, name = "Retry library 451" },
  }, "sprint", "asphalt", 10))
  write_file(poolFile, "# empty\n")
  local finishBeforeRetry = read_file(finishFile)
  ke_onSprintUnavailable(0, "100|400")
  report("sprint_unavailable_failed_library_retry_keeps_finish",
    read_file(finishFile) == finishBeforeRetry
      and finishBeforeRetry:find("321.00|654.00|0.00", 1, true) ~= nil
      and (state_text():match('"finish":(%b{})') or ""):find('"label":"Rollback library"', 1, true) ~= nil
      and state_text():find("Retry library 451", 1, true) == nil,
    "phase=" .. state_phase() .. " file=" .. read_file(finishFile)
      .. " state=" .. (state_text():match('"finish":(%b{})') or ""))
  stop_race()

  -- Failed START_TRACK rolls back the selection; a successful one saves it.
  local forcedText = make_track_text({
    id = 452, format = "sprint", surface = "asphalt", name = "Forced rollback",
    finish = { 700, 800, 0 }, start = { 200, 200, 0 },
    route = { { 200, 200, 0 }, { 200, 500, 0 }, { 200, 800, 0 } },
    checkpoints = { { 1, 200, 500, 0 } },
  })
  write_track_file(452, forcedText)
  write_index(pad_bucket({
    { id = 452, format = "sprint", surface = "asphalt", favorite = true, name = "Forced rollback" },
  }, "sprint", "asphalt", 10))
  local finishBeforeForced = read_file(finishFile)
  write_file(poolFile, "# empty\n")
  events = {}
  sent = {}
  write_file(runtime .. "cmd.txt", "START_TRACK|452|0|15|1\n")
  advance(1)
  ke_onTick()
  report("start_track_failed_launch_rolls_back_finish",
    state_phase() == "idle" and read_file(finishFile) == finishBeforeForced
      and state_text():find("Forced rollback", 1, true) == nil,
    "phase=" .. state_phase() .. " file=" .. read_file(finishFile)
      .. " state=" .. (state_text():match('"finish":(%b{})') or ""))
  write_file(poolFile, "covet|Ibishu Covet|base_a\n")
  events = {}
  sent = {}
  write_file(runtime .. "cmd.txt", "START_TRACK|452|0|15|1\n")
  advance(1)
  ke_onTick()
  local finishAfterForced = read_file(finishFile)
  report("start_track_success_saves_finish",
    state_phase() == "countdown"
      and finishAfterForced:find("700.00|800.00|0.00", 1, true) ~= nil
      and finishAfterForced:find("Forced rollback", 1, true) ~= nil
      and state_text():find('"label":"Forced rollback"', 1, true) ~= nil,
    "phase=" .. state_phase() .. " file=" .. finishAfterForced)
  stop_race()
  os.remove(poolFile)
end
WAVE3_T.run()
WAVE3_T = nil

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
