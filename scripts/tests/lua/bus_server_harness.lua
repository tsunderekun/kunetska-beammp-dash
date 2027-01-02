-- Loads the real server plugin with a mock BeamMP API and exercises the bus
-- mission pipeline: start/class checks, route library/signatures/offers,
-- accept, service, completion, ring/reverse continuation, skip penalties,
-- deadlines, damage/harsh, conflicts, persistence and hello resync.
-- Run from a temporary directory that contains
-- Resources/Server/KunetskaEvents/{main.lua,settings.txt,admins.txt,active_pool.txt}
-- and a writable runtime/ directory.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end
local function snap_now() fake_now = math.ceil(fake_now) end

local players = {}
local vehicles = {}
local events = {}
local sent = {}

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
    return { beammp = "1000" .. tostring(pid), ip = "10.0.0." .. tostring(pid) }
  end,
  GetPlayerVehicles = function(pid)
    if vehicles[pid] then return { [1] = "vehicle" } end
    return {}
  end,
  GetPositionRaw = function(pid, vid)
    local pos = vehicles[pid]
    if not pos then return nil end
    return { pos = { x = pos.x, y = pos.y, z = pos.z }, vel = { x = 0, y = 0, z = 0 } }
  end,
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
local pluginDir = "Resources/Server/KunetskaEvents/"
local configPath = pluginDir .. "mission_config.txt"
local routesPath = runtime .. "bus_routes.txt"
local ackPath = runtime .. "bus_routes_ack.txt"
local mapPath = runtime .. "current_map.txt"
local MAP_A_LINE = "/levels/test/info.json|0123456789abcdef|0123456789abcdef|algo|Test Map\n"
local MAP_B_LINE = "/levels/testb/info.json|fedcba9876543210|fedcba9876543210|algo|Test Map B\n"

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

local function write_file(path, content)
  local f = io.open(path, "w")
  if f then f:write(content); f:close() end
end

local function split_payload(ev)
  local parts = {}
  if not ev then return parts end
  for token in (tostring(ev.data or "") .. "|"):gmatch("([^|]*)|") do
    parts[#parts + 1] = token
  end
  return parts
end

local function split_comma(raw)
  local out = {}
  for token in (tostring(raw or "") .. ","):gmatch("([^,]*),") do out[#out + 1] = token end
  return out
end

local function split_semi(raw)
  local out = {}
  for token in (tostring(raw or "") .. ";"):gmatch("([^;]*);") do
    if token ~= "" then out[#out + 1] = token end
  end
  return out
end

local function last_event_for(pid, prefix)
  for i = #events, 1, -1 do
    local ev = events[i]
    if ev.pid == pid and ev.event == "ke_mission" then
      local data = tostring(ev.data or "")
      if not prefix or data:sub(1, #prefix) == prefix then return ev end
    end
  end
  return nil
end

local function last_mission_event()
  for i = #events, 1, -1 do
    if events[i].event == "ke_mission" then return events[i] end
  end
  return nil
end

local function state_ref()
  if type(debug) ~= "table" or type(debug.getupvalue) ~= "function" then return nil end
  for i = 1, 1, 1 do end
  return nil
end
-- Locate the shared state/KE tables through the upvalues of a bus handler.
do
  local function scan(upvalueName)
    if type(debug) ~= "table" or type(debug.getupvalue) ~= "function" then return nil end
    for i = 1, 64 do
      local key, value = debug.getupvalue(ke_onBusStart, i)
      if not key then break end
      if key == upvalueName then return value end
    end
    return nil
  end
  state_ref = function()
    local cached = rawget(_G, "__bus_harness_state")
    if cached ~= nil then return cached end
    local value = scan("state")
    rawset(_G, "__bus_harness_state", value)
    return value
  end
  local function ke_ref()
    local cached = rawget(_G, "__bus_harness_ke")
    if cached ~= nil then return cached end
    local value = scan("KE")
    rawset(_G, "__bus_harness_ke", value)
    return value
  end
  rawset(_G, "__bus_harness_ke_ref", ke_ref)
end
local function ke_module() return rawget(_G, "__bus_harness_ke_ref")() end

local function parse_bus_offers(ev)
  local p = split_payload(ev)
  local out = {}
  local list = p[2] or ""
  if list ~= "" then
    for _, rec in ipairs(split_semi(list)) do
      local f = split_comma(rec)
      out[#out + 1] = {
        offer_id = f[1], line_id = tonumber(f[2]) or 0, line_no = tonumber(f[3]) or 0,
        kind = f[4] or "", dir = tonumber(f[5]) or 0, direction = f[6] or "",
        terminal = f[7] or "", stops_total = tonumber(f[8]) or 0,
        distance = tonumber(f[9]) or 0, eta = tonumber(f[10]) or 0,
        fare = tonumber(f[11]) or 0, approx = tonumber(f[12]) or 0,
        sx = tonumber(f[13]) or 0, sy = tonumber(f[14]) or 0, sz = tonumber(f[15]) or 0,
        first_label = f[16] or "", via_label = f[17] or "", field_count = #f, raw = f,
      }
    end
  end
  return out, p
end

local function parse_stops(raw)
  local out = {}
  for _, rec in ipairs(split_semi(raw)) do
    local f = split_comma(rec)
    out[#out + 1] = {
      x = tonumber(f[1]) or 0, y = tonumber(f[2]) or 0, z = tonumber(f[3]) or 0,
      flags = f[4] or "", leg_m = tonumber(f[5]) or 0, label = f[6] or "",
    }
  end
  return out
end

local function parse_bus_start(ev)
  local p = split_payload(ev)
  if p[1] ~= "bus_start" then return nil end
  return {
    raw = p, trip_id = p[2], line_id = tonumber(p[3]) or 0, line_no = tonumber(p[4]) or 0,
    kind = p[5], dir = tonumber(p[6]) or 0, direction = p[7], terminal = p[8],
    stops_total = tonumber(p[9]) or 0, distance = tonumber(p[10]) or 0,
    eta = tonumber(p[11]) or 0, fare = tonumber(p[12]) or 0,
    approx = tonumber(p[13]) or 0, stops = parse_stops(p[14]),
  }
end

local function parse_bus_state(ev)
  local p = split_payload(ev)
  if p[1] ~= "bus_state" then return nil end
  return {
    raw = p, trip_id = p[2], seq = tonumber(p[3]) or 0, phase = p[4],
    stop_index = tonumber(p[5]) or 0, stops_total = tonumber(p[6]) or 0,
    stop_states = p[7], onboard = tonumber(p[8]) or 0, capacity = tonumber(p[9]) or 0,
    dist_end_m = tonumber(p[10]) or 0, timer_kind = p[11],
    timer_sec = tonumber(p[12]) or 0, timer_limit = tonumber(p[13]) or 0,
    stars = tonumber(p[14]) or 0, score = tonumber(p[15]) or 0,
    penalties = p[16] or "", missed_stops = tonumber(p[17]) or 0,
    doors = p[18], shift_trips = tonumber(p[19]) or 0, shift_total = tonumber(p[20]) or 0,
    damage_seq = tonumber(p[21]) or 0, service_started = tonumber(p[22]) or 0,
    field_count = #p,
  }
end

local function parse_bus_result(ev)
  local p = split_payload(ev)
  if p[1] ~= "bus_result" then return nil end
  return {
    raw = p, trip_id = p[2], line_id = tonumber(p[3]) or 0, line_no = tonumber(p[4]) or 0,
    kind = p[5], dir = tonumber(p[6]) or 0, direction = p[7], terminal = p[8],
    reason = p[9], score = tonumber(p[10]) or 0, stars = tonumber(p[11]) or 0,
    stops_done = tonumber(p[12]) or 0, stops_total = tonumber(p[13]) or 0,
    passengers = tonumber(p[14]) or 0, missed_stops = tonumber(p[15]) or 0,
    penalties = p[16] or "", shift_trips = tonumber(p[17]) or 0,
    shift_total = tonumber(p[18]) or 0,
  }
end

local function parse_bus_continuation(ev)
  local p = split_payload(ev)
  if p[1] ~= "bus_continuation" then return nil, p end
  if p[2] == "none" then return nil, p end
  return {
    raw = p, offer_id = p[2], line_id = tonumber(p[3]) or 0, line_no = tonumber(p[4]) or 0,
    kind = p[5], dir = tonumber(p[6]) or 0, direction = p[7], terminal = p[8],
    stops_total = tonumber(p[9]) or 0, distance = tonumber(p[10]) or 0,
    eta = tonumber(p[11]) or 0, fare = tonumber(p[12]) or 0,
    approx = tonumber(p[13]) or 0, seconds_left = tonumber(p[14]) or 0,
    shift_trips = tonumber(p[15]) or 0, shift_total = tonumber(p[16]) or 0,
    via_label = p[17] or "", field_count = #p,
  }, p
end

local function bus_error_parts(pid)
  local ev = last_event_for(pid, "bus_error|")
  return split_payload(ev)
end

local function chat_has(needle)
  for _, msg in ipairs(sent) do
    if tostring(msg):find(needle, 1, true) then return true end
  end
  return false
end

local function stopRec(x, y, z, flags, leg, label)
  return string.format("%.1f,%.1f,%.1f,%s,%.1f,%s", x, y, z, flags, leg, label or "")
end

local LINEAR = {
  kind = "linear", approx = 0,
  dirA = "Center-Depot", distA = 1700, etaA = 300,
  stopsA = table.concat({
    stopRec(100, 200, 5, "s", 0, "Start"),
    stopRec(600, 200, 5, "m", 500, "Market"),
    stopRec(1200, 200, 5, "m", 600, "Park"),
    stopRec(1800, 200, 5, "f", 600, "Depot"),
  }, ";"),
  dirB = "Depot-Center", distB = 1700, etaB = 300,
  stopsB = table.concat({
    stopRec(1800, 200, 5, "s", 0, "Depot"),
    stopRec(1200, 200, 5, "m", 600, "Park"),
    stopRec(600, 200, 5, "m", 600, "Market"),
    stopRec(100, 200, 5, "f", 500, "Start"),
  }, ";"),
}

local RING = {
  kind = "ring", approx = 0,
  dirA = "Ring-Fwd", distA = 1800, etaA = 300,
  stopsA = table.concat({
    stopRec(2000, 2000, 5, "s", 0, "Station"),
    stopRec(2600, 2000, 5, "m", 600, "Market"),
    stopRec(2300, 2500, 5, "m", 600, "Park"),
    stopRec(2000, 2000, 5, "f", 600, "Station"),
  }, ";"),
  dirB = "Ring-Rev", distB = 1800, etaB = 300,
  stopsB = table.concat({
    stopRec(2000, 2000, 5, "s", 0, "Station"),
    stopRec(2300, 2500, 5, "m", 600, "Park"),
    stopRec(2600, 2000, 5, "m", 600, "Market"),
    stopRec(2000, 2000, 5, "f", 600, "Station"),
  }, ";"),
}

local APPROX = {
  kind = "linear", approx = 1,
  dirA = "Approx-Out", distA = 1000, etaA = 200,
  stopsA = table.concat({
    stopRec(3000, 100, 5, "s", 0, "A1"),
    stopRec(3500, 100, 5, "m", 500, "A2"),
    stopRec(4000, 100, 5, "f", 500, "A3"),
  }, ";"),
  dirB = "Approx-Back", distB = 1000, etaB = 200,
  stopsB = table.concat({
    stopRec(4000, 100, 5, "s", 0, "A3"),
    stopRec(3500, 100, 5, "m", 500, "A2"),
    stopRec(3000, 100, 5, "f", 500, "A1"),
  }, ";"),
}

local SHORT6 = {
  kind = "linear", approx = 0,
  dirA = "Short-Out", distA = 500, etaA = 60,
  stopsA = table.concat({
    stopRec(100, 200, 5, "s", 0, "S1"),
    stopRec(200, 200, 5, "m", 100, "S2"),
    stopRec(300, 200, 5, "m", 100, "S3"),
    stopRec(400, 200, 5, "m", 100, "S4"),
    stopRec(500, 200, 5, "m", 100, "S5"),
    stopRec(600, 200, 5, "f", 100, "S6"),
  }, ";"),
  dirB = "Short-Back", distB = 500, etaB = 60,
  stopsB = table.concat({
    stopRec(600, 200, 5, "s", 0, "S6"),
    stopRec(500, 200, 5, "m", 100, "S5"),
    stopRec(400, 200, 5, "m", 100, "S4"),
    stopRec(300, 200, 5, "m", 100, "S3"),
    stopRec(200, 200, 5, "m", 100, "S2"),
    stopRec(100, 200, 5, "f", 100, "S1"),
  }, ";"),
}

local SHORT2 = {
  kind = "linear", approx = 0,
  dirA = "Two-Out", distA = 600, etaA = 60,
  stopsA = table.concat({
    stopRec(100, 200, 5, "s", 0, "T1"),
    stopRec(100, 800, 5, "f", 600, "T2"),
  }, ";"),
  dirB = "Two-Back", distB = 600, etaB = 60,
  stopsB = table.concat({
    stopRec(100, 800, 5, "s", 0, "T2"),
    stopRec(100, 200, 5, "f", 600, "T1"),
  }, ";"),
}

local HILL3 = {
  kind = "linear", approx = 0,
  dirA = "Hill-Out", distA = 1000, etaA = 120,
  stopsA = table.concat({
    stopRec(100, 200, 5, "s", 0, "H1"),
    stopRec(600, 200, 25, "m", 500, "H2"),
    stopRec(1100, 200, 5, "f", 500, "H3"),
  }, ";"),
  dirB = "Hill-Back", distB = 1000, etaB = 120,
  stopsB = table.concat({
    stopRec(1100, 200, 5, "s", 0, "H3"),
    stopRec(600, 200, 25, "m", 500, "H2"),
    stopRec(100, 200, 5, "f", 500, "H1"),
  }, ";"),
}

local function route_payload(r, approx)
  local a = approx
  if a == nil then a = r.approx or 0 end
  return table.concat({r.kind, tostring(a), r.dirA, tostring(r.distA), tostring(r.etaA),
    r.stopsA, r.dirB, tostring(r.distB), tostring(r.etaB), r.stopsB}, "|")
end

local function linear_payload(stopsA, stopsB, dist, eta, approx)
  approx = approx or 0
  return table.concat({"linear", tostring(approx), "A", tostring(dist), tostring(eta or 100),
    stopsA, "B", tostring(dist), tostring(eta or 100), tostring(stopsB or stopsA)}, "|")
end

local function shifted_linear(dx)
  return {
    kind = "linear", approx = 0,
    dirA = "Shifted-Out", distA = 1700, etaA = 300,
    stopsA = table.concat({
      stopRec(100 + dx, 200, 5, "s", 0, "Start"),
      stopRec(600 + dx, 200, 5, "m", 500, "Market"),
      stopRec(1200 + dx, 200, 5, "m", 600, "Park"),
      stopRec(1800 + dx, 200, 5, "f", 600, "Depot"),
    }, ";"),
    dirB = "Shifted-Back", distB = 1700, etaB = 300,
    stopsB = table.concat({
      stopRec(1800 + dx, 200, 5, "s", 0, "Depot"),
      stopRec(1200 + dx, 200, 5, "m", 600, "Park"),
      stopRec(600 + dx, 200, 5, "m", 600, "Market"),
      stopRec(100 + dx, 200, 5, "f", 500, "Start"),
    }, ";"),
  }
end

local function setup_world()
  players = { [0] = "Driver0", [1] = "Driver1" }
  vehicles = {
    [0] = { x = 100, y = 200, z = 5 },
    [1] = { x = 300, y = 400, z = 5 },
  }
  events = {}
  sent = {}
end

local function set_vehicle(pid, x, y, z)
  vehicles[pid] = { x = x, y = y, z = z }
end

local function reset_state(clearRoutes)
  setup_world()
  local st = state_ref()
  st.missions = {}
  st.mission_route_tokens = {}
  st.mission_routes = {}
  st.mission_route_keys = {}
  st.mission_route_seq = 0
  st.mission_orders = {}
  st.mission_order_seq = 0
  st.mission_stats = {}
  st.mission_stats_legacy = {}
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  st.bus_missions = {}
  st.bus_search_seq = 0
  st.bus_pending_acks = {}
  st.phase = "idle"
  st.participants = {}
  st.duel_active = false
  st.prepare_payloads = {}
  st.pending_ready_start = nil
  st.heat_final = nil
  st.rally_retry = nil
  st.route_retry = nil
  st.car_by_pid = {}
  st.countdown_selection = nil
  local KE = ke_module()
  KE.throttleAt = {}
  KE.duelState.active = false
  KE.duelState.phase = "idle"
  KE.duelState.p1 = nil
  KE.duelState.p2 = nil
  write_file(configPath, "")
  KE.mission.loadConfig()
  write_file(mapPath, MAP_A_LINE)
  if clearRoutes then
    st.bus_routes = {}
    st.bus_route_sigs = {}
    st.bus_line_next = {}
    st.bus_route_seq = 0
    st.bus_route_version_seq = 0
    st.bus_offer_seq = 0
    st.bus_trip_seq = 0
    os.remove(routesPath)
  end
end

local function start_bus(pid, model, capacity, hp)
  ke_onBusStart(pid, tostring(hp or 150) .. "|" .. tostring(model or "bus") .. "|" .. tostring(capacity or 20))
end

local function submit_route(pid, r, approx)
  advance(1)
  ke_onBusRoute(pid, route_payload(r, approx))
  return parse_bus_offers(last_event_for(pid, "bus_offers|"))
end

local function accept_offer(pid, offers, idx, approach)
  local o = offers and offers[idx or #offers]
  if not o then return nil, nil, nil end
  ke_onBusAccept(pid, o.offer_id .. "|" .. tostring(approach or 0))
  return parse_bus_start(last_event_for(pid, "bus_start|")),
    parse_bus_state(last_event_for(pid, "bus_state|")), o
end

local function arrive_payload(startEv, i, x, y, z)
  return string.format("%s|%d|%.1f|%.1f|%.1f", tostring(startEv.trip_id or ""), i, x, y, z)
end

local function drive_stop(pid, startEv, i, step)
  local stop = startEv.stops[i]
  set_vehicle(pid, stop.x, stop.y, stop.z)
  ke_onBusArrive(pid, arrive_payload(startEv, i, stop.x, stop.y, stop.z))
  advance(step or 21)
  ke_onTick()
end

local function finish_remaining(pid, startEv, fromIndex, step)
  local result = nil
  for i = fromIndex, #startEv.stops do
    drive_stop(pid, startEv, i, step)
    local resEv = last_event_for(pid, "bus_result|")
    if resEv then result = parse_bus_result(resEv); break end
  end
  return result
end

local function complete_trip(pid, startEv, step, onService)
  local result = nil
  for i = 1, #startEv.stops do
    local stop = startEv.stops[i]
    set_vehicle(pid, stop.x, stop.y, stop.z)
    ke_onBusArrive(pid, arrive_payload(startEv, i, stop.x, stop.y, stop.z))
    if onService then onService(i) end
    advance(step or 21)
    ke_onTick()
    local resEv = last_event_for(pid, "bus_result|")
    if resEv then result = parse_bus_result(resEv); break end
  end
  return result
end

local function expectedServiceTotal(m)
  local total = math.floor(tonumber(m.stops_total) or #(m.stops or {}))
  local plan = m.plan or {}
  local pa = plan.alight or {}
  local pb = plan.board or {}
  local capacity = math.max(1, math.floor(tonumber(m.capacity) or 20))
  local onboard = 0
  local sum = 0
  for i = 1, total do
    local alight, board
    if i >= total then
      alight, board = onboard, 0
    else
      alight = math.max(0, math.min(onboard, math.floor(tonumber(pa[i]) or 0)))
      board = math.max(0, math.floor(tonumber(pb[i]) or 0))
    end
    local span = 2 + 0.4 * (alight + board)
    if span < 4 then span = 4 elseif span > 20 then span = 20 end
    sum = sum + math.ceil(span)
    onboard = math.max(0, math.min(capacity, onboard - alight + board))
  end
  return sum
end

-- =====================================================================
-- 1. CONFIG, START VALIDATION, CAPACITY AND CLASSES
-- =====================================================================
do
  reset_state(true)
  local KE = ke_module()
  local d = KE.mission.defaultConfig()
  local classOk = type(d.bus_classes) == "table" and #d.bus_classes == 2
    and d.bus_classes[1] == "bus" and d.bus_classes[2] == "pickup_van"
  report("bus_config_defaults",
    classOk and d.bus_stops_min == 3 and d.bus_stops_max == 6
      and d.bus_capacity_max == 60 and d.bus_stop_radius == 15
      and d.bus_damage_limit == 75 and d.bus_shift_max_trips == 10
      and d.bus_route_max_km == 50 and d.bus_base == 250 and d.bus_per_km == 11
      and d.bus_per_stop == 3 and d.bus_per_pax == 4 and d.bus_occupancy_bonus == 10,
    "classes=" .. tostring(classOk) .. " stops=" .. tostring(d.bus_stops_min) .. "/" .. tostring(d.bus_stops_max))

  write_file(configPath,
    "bus_classes=bus,pickup_van,bogus\nbus_stops_min=1\nbus_stops_max=99\n"
    .. "bus_capacity_max=999\nbus_stop_radius=1\nbus_damage_limit=999\n"
    .. "bus_shift_max_trips=999\nbus_route_max_km=0\nbus_base=abc\n"
    .. "bus_per_km=2000\nbus_per_pax=-5\n")
  local c = KE.mission.loadConfig()
  write_file(configPath, "bus_route_max_km=999\n")
  local cHi = KE.mission.loadConfig()
  write_file(configPath, "bus_route_max_km=1\n")
  local cOne = KE.mission.loadConfig()
  report("bus_config_parses_and_clamps",
    #c.bus_classes == 2 and c.bus_classes[1] == "bus" and c.bus_classes[2] == "pickup_van"
      and c.bus_stops_min == 2 and c.bus_stops_max == 6
      and c.bus_capacity_max == 80 and c.bus_stop_radius == 8
      and c.bus_damage_limit == 95 and c.bus_shift_max_trips == 50
      and c.bus_route_max_km == 1 and c.bus_base == 250 and c.bus_per_km == 1000
      and c.bus_per_pax == 0 and cHi.bus_route_max_km == 100
      and cOne.bus_route_max_km == 1,
    "classes=" .. tostring(c.bus_classes and #c.bus_classes) .. " stops="
      .. tostring(c.bus_stops_min) .. "/" .. tostring(c.bus_stops_max)
      .. " cap=" .. tostring(c.bus_capacity_max) .. " route=" .. tostring(c.bus_route_max_km)
      .. " hi=" .. tostring(cHi.bus_route_max_km) .. " one=" .. tostring(cOne.bus_route_max_km))
  write_file(configPath, "")
  KE.mission.loadConfig()
end

do
  reset_state(true)
  start_bus(0, "covet", 20)
  local err = bus_error_parts(0)
  local wrongRejected = err[1] == "bus_error" and err[2] == "wrong_class"
    and chat_has("not allowed for bus") and state_ref().bus_missions[0] == nil
  events = {}; sent = {}
  start_bus(0, "mystery", 20)
  err = bus_error_parts(0)
  local unknownRejected = err[1] == "bus_error" and err[2] == "class_unknown"
  events = {}; sent = {}
  start_bus(0, "", 20)
  err = bus_error_parts(0)
  local emptyRejected = err[1] == "bus_error" and err[2] == "no_model"
  report("bus_start_rejects_wrong_models",
    wrongRejected and unknownRejected and emptyRejected,
    "wrong=" .. tostring(wrongRejected) .. " unknown=" .. tostring(unknownRejected)
      .. " empty=" .. tostring(emptyRejected))

  events = {}; sent = {}
  start_bus(0, "bus", 20)
  local req = split_payload(last_event_for(0, "bus_request|"))
  local m = state_ref().bus_missions[0]
  report("bus_start_accepts_bus_model_and_requests",
    req[1] == "bus_request" and req[2] == "3" and req[3] == "6" and req[4] == "50000"
      and m ~= nil and m.stage == "browsing" and m.capacity == 20
      and m.model == "bus" and m.shift_trips == 0 and m.shift_total == 0
      and m.search_id ~= nil and m.search_id ~= "" and req[5] == m.search_id,
    "req=" .. table.concat(req, ",") .. " stage=" .. tostring(m and m.stage)
      .. " sid=" .. tostring(m and m.search_id))

  ke_onBusCancel(0, "")
  events = {}; sent = {}
  start_bus(0, "pickup", 0)
  local mVan = state_ref().bus_missions[0]
  local vanOk = mVan ~= nil and mVan.capacity == 9 and mVan.model == "pickup"
  ke_onBusCancel(0, "")
  events = {}; sent = {}
  start_bus(0, "pickup", 100)
  local mClamp = state_ref().bus_missions[0]
  local clampOk = mClamp ~= nil and mClamp.capacity == 9
  ke_onBusCancel(0, "")
  events = {}; sent = {}
  start_bus(0, "bus", -5, 5)
  local errHp = bus_error_parts(0)
  local hpOk = errHp[1] == "bus_error" and errHp[2] == "invalid_power"
    and state_ref().bus_missions[0] == nil
  report("bus_start_van_capacity_clamp_and_invalid_power",
    vanOk and clampOk and hpOk,
    "van=" .. tostring(vanOk) .. " clamp=" .. tostring(clampOk) .. " hp=" .. tostring(hpOk))

  reset_state(true)
  start_bus(0, "bus", 100)
  local mBus = state_ref().bus_missions[0]
  local busCapOk = mBus ~= nil and mBus.capacity == 60
  ke_onBusCancel(0, "")
  events = {}
  start_bus(0, "bus", 0)
  local mBusDef = state_ref().bus_missions[0]
  local busDefOk = mBusDef ~= nil and mBusDef.capacity == 20
  ke_onBusCancel(0, "")
  events = {}
  start_bus(0, "citybus", 100)
  local mCity = state_ref().bus_missions[0]
  local cityOk = mCity ~= nil and mCity.capacity == 6
  ke_onBusCancel(0, "")
  events = {}
  start_bus(0, "citybus", 0)
  local mCityDef = state_ref().bus_missions[0]
  local cityDefOk = mCityDef ~= nil and mCityDef.capacity == 6
  ke_onBusCancel(0, "")
  report("bus_capacity_clamped_by_class_and_model",
    busCapOk and busDefOk and cityOk and cityDefOk,
    "bus=" .. tostring(mBus and mBus.capacity) .. " busDef=" .. tostring(mBusDef and mBusDef.capacity)
      .. " city=" .. tostring(mCity and mCity.capacity) .. " cityDef=" .. tostring(mCityDef and mCityDef.capacity))
end

-- =====================================================================
-- 2. ROUTE VALIDATION, OFFERS, SIGNATURES AND LIBRARY
-- =====================================================================
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local o = offers[1]
  local expectedFare = ke_module().bus.estimateFare(1700, 4, 20, 0)
  report("bus_route_linear_creates_offer",
    #offers == 1 and o ~= nil and o.field_count == 17 and o.kind == "linear"
      and o.dir == 0 and o.direction == "Center-Depot" and o.terminal == "Depot"
      and o.stops_total == 4 and o.distance == 1700 and o.eta == 300
      and o.fare == expectedFare and o.fare > 0 and o.approx == 0
      and o.sx == 100 and o.sy == 200 and o.sz == 5 and o.first_label == "Start"
      and o.via_label == "Market"
      and o.line_no == 1 and o.offer_id ~= nil,
    "offers=" .. tostring(#offers) .. " fare=" .. tostring(o and o.fare)
      .. " expected=" .. tostring(expectedFare) .. " fields=" .. tostring(o and o.field_count))

  local offers2 = submit_route(0, RING)
  local r = offers2[2]
  report("bus_route_ring_offer_and_line_numbers",
    #offers2 == 2 and r ~= nil and r.line_id ~= offers2[1].line_id
      and r.offer_id ~= offers2[1].offer_id and r.line_no == 2
      and r.kind == "ring" and r.dir == 0 and r.direction == "Ring-Fwd"
      and r.terminal == "Station" and r.stops_total == 4 and r.distance == 1800
      and r.first_label == "Station" and r.sx == 2000 and r.sy == 2000
      and r.via_label == "Market" and r.field_count == 17,
    "offers=" .. tostring(#offers2) .. " line_no=" .. tostring(r and r.line_no))

  local usesBefore = 0
  for _, rt in pairs(state_ref().bus_routes) do
    if rt.kind == "linear" then usesBefore = rt.uses end
  end
  local offers3 = submit_route(0, LINEAR)
  local swapped = {
    kind = LINEAR.kind, approx = LINEAR.approx,
    dirA = LINEAR.dirB, distA = LINEAR.distB, etaA = LINEAR.etaB, stopsA = LINEAR.stopsB,
    dirB = LINEAR.dirA, distB = LINEAR.distA, etaB = LINEAR.etaA, stopsB = LINEAR.stopsA,
  }
  local offers4 = submit_route(0, swapped)
  local usesAfter = 0
  for _, rt in pairs(state_ref().bus_routes) do
    if rt.kind == "linear" then usesAfter = rt.uses end
  end
  local routeCount = 0
  for _ in pairs(state_ref().bus_routes) do routeCount = routeCount + 1 end
  local libFile = read_file(routesPath)
  local swappedOffer = offers4[#offers4]
  report("bus_route_dedupes_and_persists",
    #offers3 == 2 and #offers4 == 3 and routeCount == 2
      and swappedOffer ~= nil and swappedOffer.line_id == offers2[1].line_id
      and swappedOffer.dir == 1 and swappedOffer.direction == "Depot-Center"
      and usesAfter == usesBefore + 2
      and libFile:find("^m|", 1) ~= nil and libFile:find("\nr|", 1, true) ~= nil,
    "offers=" .. tostring(#offers3) .. "/" .. tostring(#offers4)
      .. " routes=" .. tostring(routeCount) .. " uses=" .. tostring(usesBefore) .. "->" .. tostring(usesAfter)
      .. " swappedDir=" .. tostring(swappedOffer and swappedOffer.dir))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local badCount = 0
  local function expectBad(payload, label)
    advance(1)
    events = {}
    ke_onBusRoute(0, payload)
    local p = split_payload(last_event_for(0, "bus_error|"))
    if p[1] == "bus_error" and p[2] == "route_invalid" and state_ref().bus_missions[0] ~= nil then
      badCount = badCount + 1
    end
  end
  expectBad("loop|0|A|1700|300|" .. LINEAR.stopsA .. "|B|1700|300|" .. LINEAR.stopsB, "kind")
  expectBad("linear|2|A|1700|300|" .. LINEAR.stopsA .. "|B|1700|300|" .. LINEAR.stopsB, "approx")
  expectBad("linear|0|A|1700|300|nan,200,5,s,0,X;600,200,5,f,500,Y|B|1700|300|" .. LINEAR.stopsB, "nan")
  expectBad("linear|0|A|1700|300|100,200,5,s,0,Only|B|1700|300|100,200,5,f,0,Only", "count")
  local badRingStops = table.concat({
    stopRec(2000, 2000, 5, "s", 0, "Station"),
    stopRec(2600, 2000, 5, "m", 600, "Market"),
    stopRec(2300, 2500, 5, "m", 600, "Park"),
    stopRec(9999, 2000, 5, "f", 600, "Station"),
  }, ";")
  expectBad("ring|0|A|1800|300|" .. badRingStops .. "|B|1800|300|" .. badRingStops, "ring_closed")
  expectBad("linear|0|A|5000|300|" .. LINEAR.stopsA .. "|B|1700|300|" .. LINEAR.stopsB, "dist_sum")
  expectBad("linear|0|A|1700|300|" .. LINEAR.stopsA:gsub(",s,", ",x,") .. "|B|1700|300|" .. LINEAR.stopsB, "flags")
  local routesCount = 0
  for _ in pairs(state_ref().bus_routes) do routesCount = routesCount + 1 end
  report("bus_route_validation_rejects_bad_payloads",
    badCount == 7 and routesCount == 0,
    "bad=" .. tostring(badCount) .. " routes=" .. tostring(routesCount))

  events = {}
  advance(1)
  ke_onBusRoute(0, route_payload(LINEAR))
  local okOffers = #parse_bus_offers(last_event_for(0, "bus_offers|"))
  events = {}
  ke_onBusRoute(1, route_payload(LINEAR))
  local ignoredRoute = last_event_for(1, "bus_error|") == nil
    and last_event_for(1, "bus_offers|") == nil
  report("bus_route_requires_browsing_session",
    okOffers == 1 and ignoredRoute,
    "offers=" .. tostring(okOffers) .. " ignored=" .. tostring(ignoredRoute))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local function expectDirections(payload)
    advance(1)
    events = {}
    ke_onBusRoute(0, payload)
    local p = bus_error_parts(0)
    return p[1] == "bus_error" and p[2] == "route_invalid" and p[3] == "directions"
      and state_ref().bus_missions[0] ~= nil
  end
  local unrelatedLinear = linear_payload(LINEAR.stopsA, LINEAR.stopsA, 1700, 300)
  local shortB = table.concat({
    stopRec(1800, 200, 5, "s", 0, "Depot"),
    stopRec(600, 200, 5, "m", 1200, "Market"),
    stopRec(100, 200, 5, "f", 500, "Start"),
  }, ";")
  local differentLength = linear_payload(LINEAR.stopsA, shortB, 1700, 300)
  local ringB = table.concat({
    stopRec(2600, 2000, 5, "s", 0, "Market"),
    stopRec(2000, 2000, 5, "m", 600, "Station"),
    stopRec(2300, 2500, 5, "m", 600, "Park"),
    stopRec(2600, 2000, 5, "f", 600, "Market"),
  }, ";")
  local ringDifferentStart = table.concat({"ring", "0", "Ring-Fwd", "1800", "300", RING.stopsA,
    "Ring-Rev", "1800", "300", ringB}, "|")
  local rejLinear = expectDirections(unrelatedLinear)
  local rejLength = expectDirections(differentLength)
  local rejRing = expectDirections(ringDifferentStart)
  local routesAfter = 0
  for _ in pairs(state_ref().bus_routes) do routesAfter = routesAfter + 1 end

  reset_state(true)
  start_bus(0, "bus", 20)
  local toleranceB = table.concat({
    stopRec(1801.5, 199.5, 5.5, "s", 0, "Depot"),
    stopRec(1200, 200, 5, "m", 600, "Park"),
    stopRec(600, 200, 5, "m", 600, "Market"),
    stopRec(100, 200, 5, "f", 500, "Start"),
  }, ";")
  advance(1)
  events = {}
  ke_onBusRoute(0, linear_payload(LINEAR.stopsA, toleranceB, 1700, 300))
  local tolOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local tolOk = #tolOffers == 1 and last_event_for(0, "bus_error|") == nil
  report("bus_route_direction_pair_validation",
    rejLinear and rejLength and rejRing and routesAfter == 0 and tolOk,
    "linear=" .. tostring(rejLinear) .. " length=" .. tostring(rejLength)
      .. " ring=" .. tostring(rejRing) .. " routes=" .. tostring(routesAfter)
      .. " tol=" .. tostring(tolOk))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local labelLong = string.rep("A", 80)
  local sanitized = {
    kind = "linear", approx = 0,
    dirA = "  Line;One,Two  ", distA = 500, etaA = 60,
    stopsA = stopRec(5000, 100, 5, "s", 0, "  Stop,One  ") .. ";" .. stopRec(5500, 100, 5, "f", 500, labelLong),
    dirB = "Back;Two", distB = 500, etaB = 100,
    stopsB = stopRec(5500, 100, 5, "s", 0, "End") .. ";" .. stopRec(5000, 100, 5, "f", 500, "Start"),
  }
  local offers = submit_route(0, sanitized)
  local o = offers[1]
  report("bus_route_sanitizes_labels_and_directions",
    #offers == 1 and o ~= nil and o.direction == "Line One Two"
      and o.first_label == "Stop One" and #o.terminal <= 60 and o.terminal == labelLong:sub(1, 60)
      and o.terminal:find("[|,;\r\n]") == nil,
    "dir=" .. tostring(o and o.direction) .. " first=" .. tostring(o and o.first_label)
      .. " termlen=" .. tostring(o and #o.terminal))
end

-- =====================================================================
-- 3. ACCEPT, STATE, SERVICE AND PAYMENT
-- =====================================================================
local mission_complete_capture = {}
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}; sent = {}
  local sp, st, offer = accept_offer(0, offers, 1, 1200)
  local m = state_ref().bus_missions[0]
  report("bus_accept_creates_trip_and_state",
    sp ~= nil and sp.trip_id ~= nil and sp.trip_id:sub(1, 1) == "t"
      and sp.line_id == offer.line_id and sp.line_no == 1 and sp.kind == "linear"
      and sp.dir == 0 and sp.direction == "Center-Depot" and sp.terminal == "Depot"
      and sp.stops_total == 4 and sp.distance == 1700 and sp.eta == 300
      and sp.fare > 0 and sp.approx == 0
      and #sp.stops == 4 and sp.stops[1].label == "Start" and sp.stops[1].flags == "s"
      and sp.stops[1].x == 100 and sp.stops[1].y == 200 and sp.stops[1].z == 5
      and sp.stops[4].label == "Depot" and sp.stops[4].flags == "f"
      and st ~= nil and st.trip_id == sp.trip_id and st.seq == 0
      and st.phase == "to_stop" and st.stop_index == 1 and st.stops_total == 4
      and st.stop_states == "afff" and st.onboard == 0 and st.capacity == 20
      and st.dist_end_m == 1700 and st.timer_kind == "wait"
      and st.timer_sec == 100 and st.timer_limit == 100
      and st.stars == 5 and st.doors == "closed" and st.missed_stops == 0
      and st.penalties == "" and st.shift_trips == 0 and st.shift_total == 0
      and st.field_count == 22 and st.damage_seq == 0 and st.service_started == 0
      and m ~= nil and m.stage == "active" and m.phase == "to_stop"
      and m.stop_index == 1 and m.stops_total == 4 and m.stars == 5
      and m.penalties ~= nil and #m.penalties == 0 and m.damage_pct == 0
      and m.service_started == false and m.late_fee == 0 and m.load_distance == 0
      and m.onboard == 0 and #(m.offers or {}) == 0,
    "start=" .. tostring(sp and sp.trip_id) .. " state=" .. tostring(st and st.seq)
      .. " timer=" .. tostring(st and st.timer_kind) .. "/" .. tostring(st and st.timer_sec)
      .. "/" .. tostring(st and st.timer_limit))
  local KE = ke_module()
  local expectedLegTotal = 0
  if m then
    for i = 2, m.stops_total do
      expectedLegTotal = expectedLegTotal + KE.bus.legLimitFor(m, i)
    end
  end
  local expectedArrival = m and math.max(60, m.eta + math.ceil(m.stops_total * 5)) or 0
  report("bus_accept_approach_extends_wait_and_caps_deadlines",
    m ~= nil and m.approach_dist == 1200 and m.wait_limit == 100
      and m.wait_soft_deadline == m.accepted_at + 100
      and m.trip_deadline == nil and m.trip_limit == nil
      and m.stop_deadline == nil and m.stop_limit == nil
      and m.stop_early_sec == 0 and m.stop_late_sec == 0 and m.stop_late_count == 0
      and m.wait_deadline <= m.accepted_at + expectedArrival
      and m.leg_limit_total == expectedLegTotal and m.leg_limit_total > 0,
    "approach=" .. tostring(m and m.approach_dist) .. " wait=" .. tostring(m and m.wait_limit)
      .. " legTotal=" .. tostring(m and m.leg_limit_total) .. " exp=" .. tostring(expectedLegTotal)
      .. " waitDeadline=" .. tostring(m and m.wait_deadline)
      .. " tripDeadline=" .. tostring(m and m.trip_deadline))

  -- First stop arrival opens service.
  events = {}
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local svc = parse_bus_state(last_event_for(0, "bus_state|"))
  report("bus_arrive_opens_service",
    svc ~= nil and svc.phase == "service" and svc.stop_index == 1
      and svc.doors == "open" and svc.timer_kind == "dwell"
      and svc.timer_limit >= 4 and svc.timer_limit <= 20
      and svc.stop_states == "afff" and svc.onboard == 0
      and m.service_started == true,
    "phase=" .. tostring(svc and svc.phase) .. " doors=" .. tostring(svc and svc.doors)
      .. " timer=" .. tostring(svc and svc.timer_kind) .. "/" .. tostring(svc and svc.timer_sec)
      .. "/" .. tostring(svc and svc.timer_limit))

  -- Service completion boards passengers and advances.
  events = {}
  advance(21)
  ke_onTick()
  local afterSvc = parse_bus_state(last_event_for(0, "bus_state|"))
  local legLimit2 = KE.bus.legLimitFor(m, 2)
  report("bus_service_completion_advances",
    afterSvc ~= nil and afterSvc.phase == "to_stop" and afterSvc.stop_index == 2
      and afterSvc.stop_states == "paff" and afterSvc.doors == "closed"
      and afterSvc.onboard >= 1 and afterSvc.onboard <= 20
      and afterSvc.timer_kind == "trip" and afterSvc.timer_limit == legLimit2
      and m.stop_limit == legLimit2 and m.stop_deadline ~= nil
      and afterSvc.seq > svc.seq
      and m.stops_done == 1 and m.passengers_delivered == 0,
    "phase=" .. tostring(afterSvc and afterSvc.phase) .. " idx=" .. tostring(afterSvc and afterSvc.stop_index)
      .. " states=" .. tostring(afterSvc and afterSvc.stop_states)
      .. " onboard=" .. tostring(afterSvc and afterSvc.onboard)
      .. " timer=" .. tostring(afterSvc and afterSvc.timer_limit) .. "/" .. tostring(legLimit2))
  local realLog = KE.io.logEvent
  mission_complete_capture = {}
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then
      mission_complete_capture[#mission_complete_capture + 1] = tostring(dataJson or "")
    end
    return realLog(eventType, dataJson)
  end
  events = {}
  local result = finish_remaining(0, sp, 2, 21)
  KE.io.logEvent = realLog
  local cont, contRaw = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  report("bus_trip_completes_paid_with_result_fields",
    result ~= nil and result.reason == "completed" and result.score > 0
      and result.stars >= 1 and result.stars <= 5
      and result.stops_done == 4 and result.stops_total == 4
      and result.passengers >= 3 and result.missed_stops == 0
      and result.penalties == "" and result.trip_id == sp.trip_id
      and result.line_id == sp.line_id and result.kind == "linear" and result.dir == 0
      and result.shift_trips == 1 and result.shift_total == result.score
      and cont ~= nil and cont.offer_id ~= nil and cont.line_id == result.line_id
      and cont.line_no == 1 and cont.kind == "linear" and cont.dir == 1
      and cont.direction == "Depot-Center" and cont.stops_total == 4
      and cont.fare > 0 and cont.approx == 0 and cont.seconds_left > 0
      and cont.shift_trips == 1 and cont.shift_total == result.shift_total
      and cont.via_label == "Park" and cont.field_count == 17,
    "result=" .. tostring(result and result.reason) .. " score=" .. tostring(result and result.score)
      .. " stars=" .. tostring(result and result.stars) .. " pax=" .. tostring(result and result.passengers)
      .. " cont=" .. tostring(cont and cont.offer_id))

  local js = mission_complete_capture[1] or ""
  local key = KE.mission.playerKey(0)
  local stats = state_ref().mission_stats[key]
  local profile = {}
  ke_onMissionProfileRequest(0, "")
  profile = split_payload(last_event_for(0, "profile|"))
  local statsFile = read_file(runtime .. "mission_stats.json")
  report("bus_mission_complete_event_stats_season",
    #mission_complete_capture == 1 and js:find('"format":"bus"', 1, true) ~= nil
      and js:find('"tariff":"bus"', 1, true) ~= nil
      and js:find('"reason":"completed"', 1, true) ~= nil
      and js:find('"stops_served":4', 1, true) ~= nil
      and js:find('"stops_total":4', 1, true) ~= nil
      and js:find('"passengers":', 1, true) ~= nil
      and stats ~= nil and stats.total == 1 and stats.score == result.score
      and stats.stars_sum == result.stars and stats.failures == 0
      and stats.streak == 1 and stats.tariff == "bus"
      and profile[2] == "1" and profile[3] == tostring(result.score)
      and profile[7] == "bus"
      and statsFile:find('"tariff":"bus"', 1, true) ~= nil,
    "events=" .. tostring(#mission_complete_capture) .. " stats=" .. tostring(stats and stats.total)
      .. " tariff=" .. tostring(stats and stats.tariff) .. " prof=" .. table.concat(profile, ","))
end

-- =====================================================================
-- 4. RING ROUTE, CONTINUATION AND SHIFT LIMIT
-- =====================================================================
do
  reset_state(true)
  write_file(configPath, "bus_shift_max_trips=2\n")
  start_bus(0, "bus", 20)
  local offers = submit_route(0, RING)
  events = {}
  local sp1, st1, offer1 = accept_offer(0, offers, 1, 0)
  local first, last = sp1.stops[1], sp1.stops[#sp1.stops]
  report("ring_trip_starts_closed_at_station",
    sp1 ~= nil and sp1.kind == "ring" and sp1.dir == 0 and sp1.stops_total == 4
      and first.x == 2000 and first.y == 2000 and first.flags == "s" and first.label == "Station"
      and last.x == 2000 and last.y == 2000 and last.flags == "f" and last.label == "Station"
      and st1 ~= nil and st1.stop_states == "afff" and st1.stop_index == 1,
    "kind=" .. tostring(sp1 and sp1.kind) .. " stops=" .. tostring(sp1 and #sp1.stops))

  events = {}
  local res1 = complete_trip(0, sp1, 21)
  local cont1 = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  report("ring_finish_offers_reverse_continuation",
    res1 ~= nil and res1.reason == "completed" and res1.score > 0
      and res1.shift_trips == 1 and res1.shift_total == res1.score
      and cont1 ~= nil and cont1.line_id == res1.line_id and cont1.dir == 1
      and cont1.kind == "ring" and cont1.stops_total == 4
      and cont1.direction == "Ring-Rev" and cont1.shift_trips == 1
      and cont1.shift_total == res1.score and cont1.seconds_left > 0
      and cont1.via_label == "Park" and cont1.field_count == 17,
    "res=" .. tostring(res1 and res1.reason) .. " score=" .. tostring(res1 and res1.score)
      .. " cont=" .. tostring(cont1 and cont1.dir))

  events = {}
  ke_onBusContinue(0, cont1.offer_id)
  local sp2 = parse_bus_start(last_event_for(0, "bus_start|"))
  local st2 = parse_bus_state(last_event_for(0, "bus_state|"))
  report("ring_continue_flips_direction_and_resets_trip",
    sp2 ~= nil and sp2.trip_id ~= sp1.trip_id and sp2.line_id == sp1.line_id
      and sp2.dir == 1 and sp2.direction == "Ring-Rev" and sp2.kind == "ring"
      and sp2.stops[2].label == "Park" and sp2.stops[3].label == "Market"
      and st2 ~= nil and st2.seq == 0 and st2.phase == "to_stop"
      and st2.stop_index == 1 and st2.stop_states == "afff"
      and st2.onboard == 0 and st2.shift_trips == 1
      and st2.shift_total == res1.score and st2.stars == 5,
    "trip=" .. tostring(sp2 and sp2.trip_id) .. " dir=" .. tostring(sp2 and sp2.dir)
      .. " seq=" .. tostring(st2 and st2.seq) .. " trips=" .. tostring(st2 and st2.shift_trips))

  events = {}
  local res2 = complete_trip(0, sp2, 21)
  local cont2Ev = last_event_for(0, "bus_continuation|")
  local cont2, cont2Raw = parse_bus_continuation(cont2Ev)
  report("ring_reverse_paid_and_shift_limit_stops_continuation",
    res2 ~= nil and res2.reason == "completed" and res2.score > 0
      and res2.trip_id == sp2.trip_id and res2.dir == 1
      and res2.shift_trips == 2 and res2.shift_total == res1.score + res2.score
      and cont2 == nil and cont2Raw[2] == "none",
    "res2=" .. tostring(res2 and res2.score) .. " trips=" .. tostring(res2 and res2.shift_trips)
      .. " total=" .. tostring(res2 and res2.shift_total) .. " cont=" .. tostring(cont2Raw[2]))

  events = {}
  ke_onBusContinue(0, cont1.offer_id)
  local err = bus_error_parts(0)
  local key = ke_module().mission.playerKey(0)
  local stats = state_ref().mission_stats[key]
  report("bus_shift_two_trips_totalled_in_stats",
    err[1] == "bus_error" and stats ~= nil and stats.total == 2
      and stats.score == res1.score + res2.score,
    "err=" .. tostring(err[2]) .. " total=" .. tostring(stats and stats.total)
      .. " score=" .. tostring(stats and stats.score))
  write_file(configPath, "")
end

-- =====================================================================
-- 5. SKIP STOP DISABLED (INERT NO-OP) AND FULL ROUTE COMPLETION
-- =====================================================================
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  events = {}
  ke_onBusSkip(0, sp.trip_id .. "|1")
  local earlyOk = #events == 0 and m.stage == "active" and m.stop_index == 1
    and m.phase == "to_stop" and table.concat(m.stop_states) == "afff"
    and m.missed_stops == 0 and m.stars == 5 and m.load_distance == 0
  drive_stop(0, sp, 1, 21)
  local beforeStates = table.concat(m.stop_states)
  local beforeLoad = m.load_distance
  local beforeDone = m.stops_done
  events = {}
  ke_onBusSkip(0, sp.trip_id .. "|2")
  ke_onBusSkip(0, "2")
  local midOk = #events == 0 and m.stage == "active" and m.stop_index == 2
    and m.phase == "to_stop" and m.stops_done == beforeDone
    and table.concat(m.stop_states) == beforeStates and beforeStates == "paff"
    and m.missed_stops == 0 and m.stars == 5 and m.load_distance == beforeLoad
    and last_event_for(0, "bus_result|") == nil
  report("bus_skip_is_inert_noop", earlyOk and midOk,
    "early=" .. tostring(earlyOk) .. " mid=" .. tostring(midOk)
      .. " states=" .. table.concat(m.stop_states) .. " idx=" .. tostring(m.stop_index)
      .. " missed=" .. tostring(m.missed_stops) .. " stars=" .. tostring(m.stars)
      .. " events=" .. tostring(#events))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  drive_stop(0, sp, 1, 21)
  ke_onBusSkip(0, sp.trip_id .. "|2")
  drive_stop(0, sp, 2, 21)
  drive_stop(0, sp, 3, 21)
  local m = state_ref().bus_missions[0]
  local KE = ke_module()
  events = {}
  local res = finish_remaining(0, sp, 4, 21)
  local function scoreWithMissed(missed)
    local t = {}
    for k, v in pairs(m) do
      if type(v) ~= "table" then t[k] = v end
    end
    t.penalties = {}
    t.missed_stops = missed
    return KE.bus.computeScore(t, fake_now, false, nil)
  end
  local bonusScore = scoreWithMissed(0)
  local plainScore = scoreWithMissed(1)
  local cont, contRaw = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  report("bus_skip_full_trip_no_missed_penalty_full_bonus",
    res ~= nil and res.reason == "completed" and res.missed_stops == 0
      and res.stops_done == 4 and res.stops_total == 4
      and res.penalties:find("missed_stop", 1, true) == nil
      and res.passengers >= 1 and res.score > 0 and res.stars == 5
      and res.score == bonusScore and bonusScore > plainScore
      and res.shift_trips == 1 and cont ~= nil and #events > 0,
    "reason=" .. tostring(res and res.reason) .. " stops=" .. tostring(res and res.stops_done)
      .. " pen=" .. tostring(res and res.penalties) .. " missed=" .. tostring(res and res.missed_stops)
      .. " score=" .. tostring(res and res.score) .. " bonus=" .. tostring(bonusScore)
      .. " plain=" .. tostring(plainScore))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, APPROX)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  drive_stop(0, sp, 1, 21)
  local m = state_ref().bus_missions[0]
  local beforeStates = table.concat(m.stop_states)
  local beforeStars = m.stars
  local beforeMissed = m.missed_stops
  local beforeLoad = m.load_distance
  events = {}
  ke_onBusSkip(0, sp.trip_id .. "|2")
  local skipOk = m.approx == 1 and m.stage == "active" and m.phase == "to_stop"
    and m.stop_index == 2 and beforeStates == "paf"
    and table.concat(m.stop_states) == beforeStates
    and m.stars == beforeStars and m.stars == 5
    and m.missed_stops == beforeMissed and m.missed_stops == 0
    and m.load_distance == beforeLoad and #events == 0
  local KE = ke_module()
  events = {}
  local res = finish_remaining(0, sp, 2, 21)
  local function scoreWithMissed(missed)
    local t = {}
    for k, v in pairs(m) do
      if type(v) ~= "table" then t[k] = v end
    end
    t.penalties = {}
    t.missed_stops = missed
    return KE.bus.computeScore(t, fake_now, false, nil)
  end
  local bonusScore = scoreWithMissed(0)
  local plainScore = scoreWithMissed(1)
  report("bus_approx_requires_all_stops_full_bonus",
    skipOk and res ~= nil and res.reason == "completed"
      and res.stops_done == 3 and res.stops_total == 3
      and res.missed_stops == 0
      and res.penalties:find("missed_stop", 1, true) == nil
      and res.score == bonusScore and bonusScore > plainScore
      and res.stars == 5 and res.shift_trips == 1,
    "skip=" .. tostring(skipOk) .. " reason=" .. tostring(res and res.reason)
      .. " stops=" .. tostring(res and res.stops_done)
      .. " pen=" .. tostring(res and res.penalties)
      .. " missed=" .. tostring(res and res.missed_stops)
      .. " score=" .. tostring(res and res.score)
      .. " bonus=" .. tostring(bonusScore) .. " plain=" .. tostring(plainScore))
end

-- =====================================================================
-- 5B. PER-LEG LIMITS EXCLUDE PLANNED SERVICE TIME
-- =====================================================================
do
  reset_state(true)
  start_bus(0, "bus", 60)
  local offers = submit_route(0, SHORT6)
  local realRandom = math.random
  math.random = function(a, b)
    if b ~= nil then return b end
    return a
  end
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  math.random = realRandom
  local KE = ke_module()
  local m = state_ref().bus_missions[0]
  local expectedService = expectedServiceTotal(m)
  local oldLimit = math.max(60, m.eta + math.ceil(m.stops_total * 5))
  local totalLeg = 0
  for i = 1, m.stops_total do totalLeg = totalLeg + (tonumber(sp.stops[i].leg_m) or 0) end
  local function expectedLegLimit(i)
    local leg = tonumber(sp.stops[i].leg_m) or 0
    return math.max(1, math.ceil(m.eta * leg / totalLeg))
  end
  local expectedLegTotal = 0
  for i = 2, m.stops_total do expectedLegTotal = expectedLegTotal + expectedLegLimit(i) end
  local limitOk = sp ~= nil and m ~= nil and m.eta == 60 and m.stops_total == 6
    and m.capacity == 60 and expectedService > 30
    and KE.bus.serviceTimeTotal(m) == expectedService
    and m.trip_limit == nil and m.trip_deadline == nil
    and m.stop_deadline == nil and m.stop_limit == nil
    and m.leg_limit_total == expectedLegTotal
  local nextDeadlineOk = true
  local nextTimerOk = true
  local dwellSum = 0
  local res = nil
  for i = 1, #sp.stops do
    local stop = sp.stops[i]
    set_vehicle(0, stop.x, stop.y, stop.z)
    ke_onBusArrive(0, arrive_payload(sp, i, stop.x, stop.y, stop.z))
    local serviceUntil = tonumber(m.service_until) or 0
    local dwell = math.ceil(tonumber(m.service_span) or 0)
    dwellSum = dwellSum + dwell
    local completedAt = math.min(fake_now + dwell, serviceUntil)
    advance(dwell)
    events = {}
    ke_onTick()
    if i < #sp.stops then
      nextDeadlineOk = nextDeadlineOk and m.phase == "to_stop"
        and m.stop_index == i + 1
        and m.stop_limit == expectedLegLimit(i + 1)
        and m.stop_deadline == completedAt + m.stop_limit
      local st = parse_bus_state(last_event_for(0, "bus_state|"))
      nextTimerOk = nextTimerOk and st ~= nil and st.timer_kind == "trip"
        and st.timer_limit == expectedLegLimit(i + 1)
        and st.timer_sec <= expectedLegLimit(i + 1)
    end
    local resEv = last_event_for(0, "bus_result|")
    if resEv then res = parse_bus_result(resEv); break end
  end
  report("bus_leg_limits_exclude_service_time",
    limitOk and nextDeadlineOk and nextTimerOk and dwellSum == expectedService
      and expectedLegTotal == 60 and m.leg_limit_total ~= math.max(60, m.eta + expectedService)
      and m.leg_limit_total == expectedLegTotal
      and res ~= nil and res.reason == "completed" and res.stops_done == 6
      and res.missed_stops == 0,
    "legTotal=" .. tostring(m and m.leg_limit_total) .. " exp=" .. tostring(expectedLegTotal)
      .. " old=" .. tostring(oldLimit) .. " service=" .. tostring(expectedService)
      .. " dwell=" .. tostring(dwellSum) .. " deadlines=" .. tostring(nextDeadlineOk)
      .. " timer=" .. tostring(nextTimerOk) .. " reason=" .. tostring(res and res.reason))
end

do
  reset_state(true)
  write_file(configPath, "bus_stops_min=2\nbus_stops_max=2\n")
  local KE = ke_module()
  KE.mission.loadConfig()
  start_bus(0, "bus", 5)
  local offers = submit_route(0, SHORT2)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local expectedService = expectedServiceTotal(m)
  local limitOk = sp ~= nil and m.capacity == 5 and m.stops_total == 2
    and expectedService == 8
    and KE.bus.serviceTimeTotal(m) == expectedService
    and m.trip_limit == nil and m.trip_deadline == nil
    and m.leg_limit_total == 60
  local tmp = { stops = m.stops, stops_total = m.stops_total, capacity = m.capacity }
  local tmpTotal = KE.bus.serviceTimeTotal(tmp)
  local planBuilt = type(tmp.plan) == "table" and tmpTotal == expectedService
  local dwellSum = 0
  local res = nil
  for i = 1, #sp.stops do
    local stop = sp.stops[i]
    set_vehicle(0, stop.x, stop.y, stop.z)
    ke_onBusArrive(0, arrive_payload(sp, i, stop.x, stop.y, stop.z))
    local dwell = math.ceil(tonumber(m.service_span) or 0)
    dwellSum = dwellSum + dwell
    advance(dwell)
    ke_onTick()
    local resEv = last_event_for(0, "bus_result|")
    if resEv then res = parse_bus_result(resEv); break end
  end
  write_file(configPath, "")
  KE.mission.loadConfig()
  report("bus_service_time_total_matches_actual_short_small",
    limitOk and planBuilt and dwellSum == expectedService
      and res ~= nil and res.reason == "completed" and res.stops_done == 2,
    "limit=" .. tostring(m and m.leg_limit_total) .. " service=" .. tostring(expectedService)
      .. " dwell=" .. tostring(dwellSum) .. " plan=" .. tostring(planBuilt)
      .. " reason=" .. tostring(res and res.reason))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local KE = ke_module()
  m.plan.alight[1] = 0
  m.plan.board[1] = 6
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local svc = parse_bus_state(last_event_for(0, "bus_state|"))
  local kind, left, limit = KE.bus.timerInfo(m, fake_now)
  local ok = sp ~= nil and m.service_span == 4.4 and svc ~= nil
    and svc.phase == "service" and svc.timer_limit == 5
    and kind == "dwell" and left == 5 and limit == 5
  report("bus_dwell_timer_limit_uses_ceil", ok,
    "span=" .. tostring(m.service_span) .. " state=" .. tostring(svc and svc.timer_limit)
      .. " left=" .. tostring(left) .. " limit=" .. tostring(limit))
end

-- =====================================================================
-- 6. WAIT TIMEOUT AND TRIP TIMEOUT
-- =====================================================================
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  accept_offer(0, offers, 1, 0)
  advance(61)
  events = {}
  ke_onTick()
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local cont, contRaw = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  local key = ke_module().mission.playerKey(0)
  local stats = state_ref().mission_stats[key]
  report("bus_wait_timeout_zero_result",
    res ~= nil and res.reason == "wait_timeout" and res.score == 0 and res.stars == 0
      and res.stops_done == 0 and res.shift_trips == 1 and res.shift_total == 0
      and cont == nil and contRaw[2] == "none" and stats ~= nil
      and stats.total == 1 and stats.failures == 1,
    "reason=" .. tostring(res and res.reason) .. " score=" .. tostring(res and res.score)
      .. " failures=" .. tostring(stats and stats.failures))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local okRes = complete_trip(0, sp, 21)
  local KE = ke_module()
  local key = KE.mission.playerKey(0)
  local stAfter = state_ref().mission_stats[key]
  local afterOk = okRes ~= nil and okRes.reason == "completed"
    and stAfter ~= nil and stAfter.total == 1 and stAfter.failures == 0
    and #((stAfter and stAfter.recent) or {}) == 1
  set_vehicle(0, 100, 200, 5)
  start_bus(0, "bus", 20)
  local offers2 = submit_route(0, LINEAR)
  events = {}
  accept_offer(0, offers2, 1, 0)
  advance(61)
  events = {}
  ke_onTick()
  local resFail = parse_bus_result(last_event_for(0, "bus_result|"))
  local st = state_ref().mission_stats[key]
  local recent = (st and st.recent) or {}
  local avg = KE.mission.avgStarsFor(0)
  ke_onMissionProfileRequest(0, "")
  local prof = split_payload(last_event_for(0, "profile|"))
  local expectedAvg = okRes and string.format("%.1f", okRes.stars) or ""
  report("bus_failed_trip_keeps_rating_average",
    afterOk and resFail ~= nil and resFail.reason == "wait_timeout"
      and resFail.stars == 0
      and st ~= nil and st.total == 2 and st.failures == 1
      and st.stars_sum == (okRes and okRes.stars or -1)
      and #recent == 1 and recent[1].stars == okRes.stars
      and avg == (okRes and okRes.stars or -1)
      and prof[2] == "2" and prof[4] == expectedAvg and prof[6] == "1"
      and prof[9] ~= "" and prof[9]:find(",0,", 1, true) == nil,
    "ok=" .. tostring(afterOk) .. " fail=" .. tostring(resFail and resFail.reason)
      .. " total=" .. tostring(st and st.total) .. " failures=" .. tostring(st and st.failures)
      .. " recent=" .. tostring(#recent) .. " avg=" .. tostring(avg)
      .. " prof=" .. table.concat(prof, ","))
end

do
  reset_state(true)
  local KE = ke_module()
  local key = KE.mission.playerKey(0)
  state_ref().mission_stats[key] = {
    name = "Driver0", total = 3, score = 0, stars_sum = 7, best_streak = 0,
    streak = 0, failures = 1, tariff = "bus", recent = {},
    offers_shown = 0, offers_accepted = 0, cancel_driver = 0, cancel_client = 0,
  }
  local avgBefore = KE.mission.avgStarsFor(0)
  ke_onMissionProfileRequest(0, "")
  local profBefore = split_payload(last_event_for(0, "profile|"))
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  accept_offer(0, offers, 1, 0)
  advance(61)
  events = {}
  ke_onTick()
  local resFail = parse_bus_result(last_event_for(0, "bus_result|"))
  local stFail = state_ref().mission_stats[key]
  local avgAfterFail = KE.mission.avgStarsFor(0)
  ke_onMissionProfileRequest(0, "")
  local profAfterFail = split_payload(last_event_for(0, "profile|"))
  local failOk = avgBefore == 3.5 and profBefore[4] == "3.5"
    and resFail ~= nil and resFail.reason == "wait_timeout" and resFail.stars == 0
    and stFail ~= nil and stFail.total == 4 and stFail.failures == 2
    and stFail.stars_sum == 7 and #(stFail.recent or {}) == 0
    and avgAfterFail == 3.5 and profAfterFail[4] == "3.5"
  set_vehicle(0, 100, 200, 5)
  start_bus(0, "bus", 20)
  local offers2 = submit_route(0, LINEAR)
  events = {}
  local sp2 = accept_offer(0, offers2, 1, 0)
  local okRes = complete_trip(0, sp2, 21)
  local stOk = state_ref().mission_stats[key]
  local recent = (stOk and stOk.recent) or {}
  local legacySeeds = 0
  for _, e in ipairs(recent) do
    if e.reason == "legacy" and e.stars == 4 and e.ts == 0 then
      legacySeeds = legacySeeds + 1
    end
  end
  local newStars = okRes and okRes.stars or 0
  local expectedAvg = (8 + newStars) / 3
  local expectedProf = string.format("%.1f", math.floor(expectedAvg * 10 + 0.5) / 10)
  local avgAfterOk = KE.mission.avgStarsFor(0)
  ke_onMissionProfileRequest(0, "")
  local profAfterOk = split_payload(last_event_for(0, "profile|"))
  report("bus_failed_trip_does_not_seed_recent",
    failOk and okRes ~= nil and okRes.reason == "completed"
      and legacySeeds == 2 and #recent == 3
      and recent[3].reason == "completed" and recent[3].stars == newStars
      and stOk.total == 5 and stOk.failures == 2
      and stOk.stars_sum == 7 + newStars
      and math.abs(avgAfterOk - expectedAvg) < 1e-9
      and profAfterOk[4] == expectedProf,
    "fail=" .. tostring(failOk) .. " avgFail=" .. tostring(avgAfterFail)
      .. " seeds=" .. tostring(legacySeeds) .. " recent=" .. tostring(#recent)
      .. " avgOk=" .. tostring(avgAfterOk) .. " exp=" .. tostring(expectedAvg)
      .. " profOk=" .. tostring(profAfterOk[4]))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local KE = ke_module()
  drive_stop(0, sp, 1, 21)
  local deadline = m.stop_deadline
  local lateBy = 100
  advance((deadline - fake_now) + lateBy)
  events = {}
  local stop2 = sp.stops[2]
  set_vehicle(0, stop2.x, stop2.y, stop2.z)
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local arrivedAt = fake_now
  local deferredOk = deadline ~= nil and m.stage == "active" and m.phase == "service"
    and m.stop_arrived_at == arrivedAt
    and m.stop_deadline == deadline and m.stop_limit ~= nil
    and (tonumber(m.stop_late_sec) or 0) == 0
    and (tonumber(m.stop_late_count) or 0) == 0
    and #(m.penalties or {}) == 0
    and last_event_for(0, "bus_result|") == nil
  local serviceUntil = m.service_until
  advance(serviceUntil - fake_now)
  events = {}
  ke_onTick()
  local lateOk = m.stop_late_count == 1 and m.stop_late_sec == lateBy
    and table.concat(m.penalties, ";") == "late"
    and m.stop_arrived_at == nil
  local after2Ok = m.stage == "active" and m.phase == "to_stop" and m.stop_index == 3
  local res = finish_remaining(0, sp, 3, 21)
  local clone = {}
  for k, v in pairs(m) do
    if type(v) ~= "table" then clone[k] = v end
  end
  clone.penalties = {}
  clone.stop_late_sec = 0
  clone.stop_late_count = 0
  clone.stars = 5
  clone.missed_stops = 0
  local baseline = KE.bus.computeScore(clone, m.result and m.result.completed_at or fake_now, false, nil)
  report("bus_late_stop_adds_penalty_and_completes",
    deferredOk and lateOk and after2Ok and res ~= nil and res.reason == "completed"
      and res.stops_done == 4 and res.stops_total == 4
      and res.penalties:find("late", 1, true) ~= nil
      and res.stars == 3 and res.score > 0 and res.score < baseline
      and m.stop_late_count == 1 and m.stop_late_sec == lateBy
      and m.stop_deadline == nil,
    "deferred=" .. tostring(deferredOk) .. " late=" .. tostring(lateOk) .. " after=" .. tostring(after2Ok)
      .. " reason=" .. tostring(res and res.reason) .. " stars=" .. tostring(res and res.stars)
      .. " score=" .. tostring(res and res.score) .. " base=" .. tostring(baseline)
      .. " pen=" .. tostring(res and res.penalties)
      .. " late_sec=" .. tostring(m.stop_late_sec) .. "/" .. tostring(m.stop_late_count))
  snap_now()
end

do
  reset_state(true)
  write_file(configPath, "bus_stops_min=2\nbus_stops_max=2\n")
  local KE = ke_module()
  KE.mission.loadConfig()
  start_bus(0, "bus", 5)
  local offers = submit_route(0, SHORT2)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local until1 = m.service_until
  advance(until1 - fake_now)
  ke_onTick()
  local deadline = m.stop_deadline
  local lateBy = 100
  advance((deadline - fake_now) + lateBy)
  events = {}
  local stop2 = sp.stops[2]
  set_vehicle(0, stop2.x, stop2.y, stop2.z)
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local serviceUntil = m.service_until
  advance(serviceUntil - fake_now)
  events = {}
  ke_onTick()
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local clone = {}
  for k, v in pairs(m) do
    if type(v) ~= "table" then clone[k] = v end
  end
  clone.penalties = {}
  clone.stop_early_sec = 0
  clone.missed_stops = 0
  clone.stars = 5
  local expectedScore, expectedStars = KE.bus.computeScore(clone, fake_now, false, nil)
  local baseClone = {}
  for k, v in pairs(clone) do baseClone[k] = v end
  baseClone.stop_late_sec = 0
  baseClone.stop_late_count = 0
  local baseline = KE.bus.computeScore(baseClone, fake_now, false, nil)
  report("bus_late_stop_time_factor_and_star_rule",
    res ~= nil and res.reason == "completed" and res.penalties == "late"
      and m.stop_late_sec == lateBy and m.stop_late_count == 1
      and m.leg_limit_total == 60
      and res.score == expectedScore and res.stars == expectedStars
      and expectedStars == 3 and res.score < baseline,
    "reason=" .. tostring(res and res.reason) .. " pen=" .. tostring(res and res.penalties)
      .. " late=" .. tostring(m.stop_late_sec) .. " stepsScore=" .. tostring(expectedScore)
      .. " score=" .. tostring(res and res.score) .. " stars=" .. tostring(res and res.stars)
      .. "/" .. tostring(expectedStars) .. " base=" .. tostring(baseline))
  write_file(configPath, "")
  KE.mission.loadConfig()
  snap_now()
end

-- Arrive after first wait_deadline finishes as wait_timeout.
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  advance(61)
  events = {}
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  report("bus_arrive_after_wait_deadline_times_out",
    res ~= nil and res.reason == "wait_timeout" and res.score == 0,
    "reason=" .. tostring(res and res.reason))
end

do
  local function setup_short2(approach)
    reset_state(true)
    write_file(configPath, "bus_stops_min=2\nbus_stops_max=2\n")
    local KE = ke_module()
    KE.mission.loadConfig()
    start_bus(0, "bus", 5)
    local offers = submit_route(0, SHORT2)
    events = {}
    local sp = accept_offer(0, offers, 1, approach)
    return sp, state_ref().bus_missions[0]
  end
  local sp1, m1 = setup_short2(840)
  local arrivalLimit = math.max(60, m1.eta + math.ceil(m1.stops_total * 5))
  local limitsOk = m1.trip_limit == nil and m1.trip_deadline == nil
    and m1.stop_deadline == nil and m1.stop_limit == nil
    and m1.leg_limit_total == 60 and arrivalLimit == 70
    and m1.wait_limit == 70 and m1.grace_limit == 0
    and m1.wait_soft_deadline == m1.accepted_at + 70
    and m1.wait_deadline == m1.accepted_at + 70
  advance(69)
  events = {}
  local stop1 = sp1.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp1, 1, stop1.x, stop1.y, stop1.z))
  local accepted69 = m1.stage == "active" and m1.phase == "service"
    and last_event_for(0, "bus_result|") == nil
  local sp2, m2 = setup_short2(840)
  advance(71)
  events = {}
  local s1 = sp2.stops[1]
  set_vehicle(0, s1.x, s1.y, s1.z)
  ke_onBusArrive(0, arrive_payload(sp2, 1, s1.x, s1.y, s1.z))
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local timeoutOk = res ~= nil and res.reason == "wait_timeout" and res.score == 0
    and m2.stage == "result"
  write_file(configPath, "")
  ke_module().mission.loadConfig()
  report("bus_arrival_limit_keeps_wait_before_service",
    limitsOk and accepted69 and timeoutOk,
    "limits=" .. tostring(limitsOk) .. " wait=" .. tostring(m1.wait_limit)
      .. "/" .. tostring(m1.grace_limit) .. " legTotal=" .. tostring(m1.leg_limit_total)
      .. " arrive69=" .. tostring(accepted69) .. " phase=" .. tostring(m1.phase)
      .. " timeout=" .. tostring(res and res.reason))
end

do
  local function count_results()
    local n = 0
    for _, ev in ipairs(events) do
      if ev.event == "ke_mission" and tostring(ev.data or ""):sub(1, 11) == "bus_result|" then
        n = n + 1
      end
    end
    return n
  end
  local function setup()
    reset_state(true)
    write_file(configPath, "bus_stops_min=2\nbus_stops_max=2\n")
    local KE = ke_module()
    KE.mission.loadConfig()
    start_bus(0, "bus", 5)
    local offers = submit_route(0, SHORT2)
    events = {}
    local sp = accept_offer(0, offers, 1, 0)
    local m = state_ref().bus_missions[0]
    local stop1 = sp.stops[1]
    set_vehicle(0, stop1.x, stop1.y, stop1.z)
    ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
    local until1 = m.service_until
    advance(until1 - fake_now)
    ke_onTick()
    return sp, m, KE
  end
  local function run(trigger)
    local sp, m, KE = setup()
    local deadline = m.stop_deadline
    local stop2 = sp.stops[2]
    advance(deadline - fake_now)
    set_vehicle(0, stop2.x, stop2.y, stop2.z)
    events = {}
    ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
    local arrivedOk = m.phase == "service" and m.stop_index == 2
      and m.stop_late_sec == 0 and m.stop_early_sec == 0
      and m.stop_index == 2 and m.stops_done == 1
    local serviceUntil = m.service_until
    advance(2)
    events = {}
    ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
    local prematureIgnored = m.stage == "active" and m.phase == "service"
      and last_event_for(0, "bus_result|") == nil and count_results() == 0
    advance((serviceUntil - fake_now) + 1)
    events = {}
    if trigger == "tick" then
      ke_onTick()
    elseif trigger == "damage" then
      ke_onBusDamage(0, sp.trip_id .. "|1|0.5")
      ke_onTick()
    else
      ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
    end
    local res = parse_bus_result(last_event_for(0, "bus_result|"))
    local countFirst = count_results()
    ke_onTick()
    ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
    local countSecond = count_results()
    local clone = {}
    for k, v in pairs(m) do
      if type(v) ~= "table" then clone[k] = v end
    end
    clone.penalties = {}
    clone.stop_late_sec = 0
    clone.stop_early_sec = 0
    clone.stop_late_count = 0
    clone.stars = 5
    clone.missed_stops = 0
    local expectedScore = KE.bus.computeScore(clone, serviceUntil, false, nil)
    local key = KE.mission.playerKey(0)
    local stats = state_ref().mission_stats[key]
    local entry = stats and stats.recent and stats.recent[#stats.recent]
    local ok = arrivedOk and prematureIgnored
      and m.service_until == nil
      and res ~= nil and res.reason == "completed" and res.stops_done == 2
      and res.stars == 5 and res.score == expectedScore and m.stage == "result"
      and m.result ~= nil and m.result.completed_at == serviceUntil
      and m.result.time == serviceUntil - m.accepted_at
      and entry ~= nil and entry.ts == serviceUntil and entry.stars == 5
      and countFirst == 1 and countSecond == 1
    return ok, res, expectedScore,
      "arrived=" .. tostring(arrivedOk) .. " premature=" .. tostring(prematureIgnored)
      .. " count=" .. tostring(countFirst) .. "/" .. tostring(countSecond)
      .. " serviceUntil=" .. tostring(serviceUntil)
      .. " completedAt=" .. tostring(m.result and m.result.completed_at)
      .. " stars=" .. tostring(res and res.stars) .. " score=" .. tostring(res and res.score)
      .. " exp=" .. tostring(expectedScore)
  end
  local tickOk, tickRes, tickExp, tickDetail = run("tick")
  local dmgOk, dmgRes, dmgExp, dmgDetail = run("damage")
  local arrOk, arrRes, arrExp, arrDetail = run("arrive")
  write_file(configPath, "")
  ke_module().mission.loadConfig()
  report("bus_deadline_boundary_completes_final_service",
    tickOk and dmgOk and arrOk,
    "tick=" .. tostring(tickOk) .. "/" .. tostring(tickRes and tickRes.reason) .. " (" .. tickDetail .. ")"
      .. " dmg=" .. tostring(dmgOk) .. "/" .. tostring(dmgRes and dmgRes.reason) .. " (" .. dmgDetail .. ")"
      .. " arrive=" .. tostring(arrOk) .. "/" .. tostring(arrRes and arrRes.reason) .. " (" .. arrDetail .. ")")
  snap_now()
end

do
  reset_state(true)
  write_file(configPath, "bus_stops_min=2\nbus_stops_max=2\n")
  local KE = ke_module()
  KE.mission.loadConfig()
  start_bus(0, "bus", 5)
  local offers = submit_route(0, SHORT2)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local until1 = m.service_until
  advance(until1 - fake_now)
  ke_onTick()
  local savedDeadline = m.stop_deadline
  advance(61)
  local stop2 = sp.stops[2]
  set_vehicle(0, stop2.x, stop2.y, stop2.z)
  events = {}
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local overrun = m.service_until ~= nil and savedDeadline ~= nil
    and m.service_until > savedDeadline
  local deferredOk = m.stop_arrived_at ~= nil
    and (tonumber(m.stop_late_sec) or 0) == 0
    and m.stop_deadline == savedDeadline
  local serviceUntil = m.service_until
  advance(serviceUntil - fake_now)
  events = {}
  ke_onTick()
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local lateOk = m.stop_late_count == 1 and m.stop_late_sec == 1
    and table.concat(m.penalties, ";") == "late"
  write_file(configPath, "")
  KE.mission.loadConfig()
  report("bus_stop_late_overrun_completes_with_penalty",
    overrun and deferredOk and lateOk and res ~= nil and res.reason == "completed"
      and res.penalties == "late" and res.stars == 4 and res.score > 0
      and res.stops_done == 2 and m.stage == "result",
    "overrun=" .. tostring(overrun) .. " late=" .. tostring(lateOk)
      .. " savedDeadline=" .. tostring(savedDeadline)
      .. " service=" .. tostring(m.service_until)
      .. " reason=" .. tostring(res and res.reason) .. " score=" .. tostring(res and res.score)
      .. " stars=" .. tostring(res and res.stars) .. " pen=" .. tostring(res and res.penalties))
  snap_now()
end

-- Leg timer (a): counts down and excludes drain/service time.
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local KE = ke_module()
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local serviceUntil = m.service_until
  local span = tonumber(m.service_span) or 0
  advance(serviceUntil - fake_now)
  events = {}
  ke_onTick()
  local expectedService = expectedServiceTotal(m)
  local totalLeg = 0
  for i = 1, m.stops_total do totalLeg = totalLeg + (tonumber(sp.stops[i].leg_m) or 0) end
  local leg2 = tonumber(sp.stops[2].leg_m) or 0
  local expectedLimit = math.max(1, math.ceil(m.eta * leg2 / totalLeg))
  local st1 = parse_bus_state(last_event_for(0, "bus_state|"))
  local firstOk = st1 ~= nil and st1.phase == "to_stop" and st1.stop_index == 2
    and st1.timer_kind == "trip" and st1.timer_limit == expectedLimit
    and st1.timer_sec == expectedLimit
    and m.stop_limit == expectedLimit and m.stop_deadline == serviceUntil + expectedLimit
    and expectedLimit ~= math.max(60, m.eta + expectedService)
  advance(10)
  events = {}
  ke_onTick()
  local st2 = parse_bus_state(last_event_for(0, "bus_state|"))
  local tickOk = st2 ~= nil and st2.timer_kind == "trip" and st2.timer_limit == expectedLimit
    and st2.timer_sec == st1.timer_sec - 10
    and m.stop_deadline == serviceUntil + expectedLimit
    and span > 0 and expectedService > 0
  report("bus_leg_timer_counts_down_and_excludes_service", firstOk and tickOk,
    "first=" .. tostring(firstOk) .. " tick=" .. tostring(tickOk)
      .. " timer=" .. tostring(st1 and st1.timer_kind) .. "/" .. tostring(st1 and st1.timer_sec)
      .. "/" .. tostring(st1 and st1.timer_limit) .. " exp=" .. tostring(expectedLimit)
      .. " next=" .. tostring(st2 and st2.timer_sec))
  snap_now()
end

-- Early arrival (c): bonus over exact/late arrival, no late token.
do
  local KE = ke_module()
  local function run(delta)
    reset_state(true)
    write_file(configPath, "bus_stops_min=2\nbus_stops_max=2\n")
    KE.mission.loadConfig()
    start_bus(0, "bus", 5)
    local offers = submit_route(0, SHORT2)
    events = {}
    local realR = math.random
    math.random = function(a, b) if b ~= nil then return b end return a end
    local sp = accept_offer(0, offers, 1, 0)
    math.random = realR
    local m = state_ref().bus_missions[0]
    local stop1 = sp.stops[1]
    set_vehicle(0, stop1.x, stop1.y, stop1.z)
    ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
    local until1 = m.service_until
    advance(until1 - fake_now)
    ke_onTick()
    local deadline = m.stop_deadline
    advance((deadline - fake_now) - delta)
    events = {}
    local stop2 = sp.stops[2]
    set_vehicle(0, stop2.x, stop2.y, stop2.z)
    ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
    local svcUntil = m.service_until
    advance(svcUntil - fake_now)
    events = {}
    ke_onTick()
    local early = m.stop_early_sec
    local late = m.stop_late_sec
    local res = parse_bus_result(last_event_for(0, "bus_result|"))
    return res, early, late
  end
  local earlyRes, earlyEarly, earlyLate = run(30)
  local exactRes, exactEarly, exactLate = run(0)
  local lateRes, lateEarly, lateLate = run(-1)
  local ok = earlyRes ~= nil and exactRes ~= nil and lateRes ~= nil
    and earlyEarly == 30 and earlyLate == 0
    and exactEarly == 0 and exactLate == 0
    and lateEarly == 0 and lateLate == 1
    and earlyRes.reason == "completed" and exactRes.reason == "completed"
    and lateRes.reason == "completed"
    and earlyRes.penalties == "" and exactRes.penalties == ""
    and lateRes.penalties == "late"
    and earlyRes.stars == 5 and exactRes.stars == 5 and lateRes.stars == 4
    and earlyRes.score > exactRes.score and exactRes.score > lateRes.score
  snap_now()
  report("bus_early_stop_bonus_rewards_arrival", ok,
    "early=" .. tostring(earlyRes and earlyRes.score) .. "/" .. tostring(earlyRes and earlyRes.stars)
      .. " exact=" .. tostring(exactRes and exactRes.score) .. "/" .. tostring(exactRes and exactRes.stars)
      .. " late=" .. tostring(lateRes and lateRes.score) .. "/" .. tostring(lateRes and lateRes.stars)
      .. " pen=" .. tostring(earlyRes and earlyRes.penalties) .. "/" .. tostring(lateRes and lateRes.penalties)
      .. " earlySec=" .. tostring(earlyEarly) .. " lateSec=" .. tostring(lateLate))
  write_file(configPath, "")
  KE.mission.loadConfig()
end

-- Total trip time (d): long wait + services exceed the old overall budget
-- without any timeout.
do
  reset_state(true)
  write_file(configPath, "pickup_grace=120\npickup_late_fee=0\n")
  local KE = ke_module()
  KE.mission.loadConfig()
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local oldBudget = math.max(60, m.eta + expectedServiceTotal(m))
  advance((m.wait_deadline - fake_now) - 1)
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local allOk = m.phase == "service" and m.stage == "active"
  for i = 1, #sp.stops do
    local serviceUntil = m.service_until
    if not serviceUntil then allOk = false; break end
    advance(serviceUntil - fake_now)
    events = {}
    ke_onTick()
    if i < #sp.stops then
      if m.phase ~= "to_stop" or m.stop_index ~= i + 1 then allOk = false; break end
      local stop = sp.stops[i + 1]
      advance((m.stop_deadline - 1) - fake_now)
      set_vehicle(0, stop.x, stop.y, stop.z)
      ke_onBusArrive(0, arrive_payload(sp, i + 1, stop.x, stop.y, stop.z))
      if m.phase ~= "service" or (tonumber(m.stop_late_sec) or 0) ~= 0 then
        allOk = false
        break
      end
    end
  end
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local totalTime = fake_now - (tonumber(m.accepted_at) or fake_now)
  local ok = allOk and res ~= nil and res.reason == "completed"
    and res.stops_done == 4 and res.stops_total == 4
    and res.penalties == "" and res.stars == 5
    and totalTime > oldBudget
    and (tonumber(m.stop_late_sec) or 0) == 0
    and (tonumber(m.stop_early_sec) or 0) >= 3
  report("bus_total_time_with_waits_never_times_out", ok,
    "all=" .. tostring(allOk) .. " reason=" .. tostring(res and res.reason)
      .. " time=" .. tostring(totalTime) .. " oldBudget=" .. tostring(oldBudget)
      .. " pen=" .. tostring(res and res.penalties) .. " stars=" .. tostring(res and res.stars)
      .. " early=" .. tostring(m.stop_early_sec))
  write_file(configPath, "")
  KE.mission.loadConfig()
  snap_now()
end

-- First stop wait timeout (e) still uses wait/grace.
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local KE = ke_module()
  local kind = KE.bus.timerInfo(m, fake_now)
  local deadline = m.wait_deadline
  local noTrip = m.trip_deadline == nil and m.trip_limit == nil and m.stop_deadline == nil
  advance((deadline - fake_now) + 1)
  events = {}
  ke_onTick()
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local ok = kind == "wait" and noTrip and res ~= nil and res.reason == "wait_timeout"
    and res.score == 0 and res.stars == 0 and m.stage == "result"
    and last_event_for(0, "bus_continuation|none") ~= nil
  report("bus_first_stop_wait_timeout_preserved", ok,
    "kind=" .. tostring(kind) .. " noTrip=" .. tostring(noTrip)
      .. " reason=" .. tostring(res and res.reason) .. " score=" .. tostring(res and res.score))
  snap_now()
end

-- Finish (f): no trip_deadline / completeDueService; completed_at, stats
-- and mission_complete stay correct.
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local KE = ke_module()
  local noHelpers = KE.bus.completeDueService == nil
    and m.trip_deadline == nil and m.trip_limit == nil
    and m.stop_deadline == nil and m.stop_limit == nil
    and m.stop_early_sec == 0 and m.stop_late_sec == 0 and m.stop_late_count == 0
    and (tonumber(m.leg_limit_total) or 0) > 0
  local realLog = KE.io.logEvent
  local captured = {}
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then captured[#captured + 1] = tostring(dataJson or "") end
    return realLog(eventType, dataJson)
  end
  local res = complete_trip(0, sp, 21)
  KE.io.logEvent = realLog
  local stats = state_ref().mission_stats[KE.mission.playerKey(0)]
  local entry = stats and stats.recent and stats.recent[#stats.recent]
  local ok = noHelpers and res ~= nil and res.reason == "completed"
    and res.stops_done == 4 and res.stops_total == 4
    and m.stage == "result" and m.result ~= nil
    and m.result.completed_at ~= nil and m.result.completed_at <= fake_now
    and (tonumber(m.result.time) or -1) >= 0
    and stats ~= nil and stats.total == 1 and stats.failures == 0
    and entry ~= nil and entry.reason == "completed"
    and entry.ts == m.result.completed_at and entry.score == res.score
    and #captured == 1
    and captured[1]:find('"reason":"completed"', 1, true) ~= nil
    and m.stop_deadline == nil and m.stop_limit == nil
  report("bus_finish_without_trip_deadline_stats", ok,
    "helpers=" .. tostring(noHelpers) .. " reason=" .. tostring(res and res.reason)
      .. " completedAt=" .. tostring(m.result and m.result.completed_at)
      .. " time=" .. tostring(m.result and m.result.time)
      .. " stats=" .. tostring(stats and stats.total) .. "/" .. tostring(entry and entry.ts)
      .. " events=" .. tostring(#captured))
  snap_now()
end

-- Interrupted stop (1): an early visit that leaves before service completes
-- must keep the original deadline, and a later arrival after the deadline is
-- scored as late on service completion (no banked early bonus).
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local KE = ke_module()
  drive_stop(0, sp, 1, 21)
  local deadline = m.stop_deadline
  local limit = m.stop_limit
  local earlyBy = 40
  advance((deadline - fake_now) - earlyBy)
  local stop2 = sp.stops[2]
  set_vehicle(0, stop2.x, stop2.y, stop2.z)
  events = {}
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local arrived1 = fake_now
  local svcUntil1 = m.service_until
  local firstOk = deadline ~= nil and m.phase == "service" and m.stage == "active"
    and m.stop_arrived_at == arrived1
    and m.stop_deadline == deadline and m.stop_limit == limit
    and (tonumber(m.stop_early_sec) or 0) == 0
    and (tonumber(m.stop_late_sec) or 0) == 0
    and #(m.penalties or {}) == 0
  advance(2)
  events = {}
  local svcBefore = m.service_until
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local dupOk = m.stop_arrived_at == arrived1 and m.service_until == svcBefore
    and m.phase == "service"
  set_vehicle(0, stop2.x + 100, stop2.y, stop2.z)
  advance(1)
  events = {}
  ke_onTick()
  local abortOk = m.phase == "to_stop" and m.stop_index == 2
    and m.stop_arrived_at == nil
    and m.current_alight == nil and m.current_board == nil
    and m.service_until == nil and m.doors == "closed"
    and m.stop_deadline == deadline and m.stop_limit == limit
    and (tonumber(m.stop_early_sec) or 0) == 0
    and (tonumber(m.stop_late_sec) or 0) == 0
    and #(m.penalties or {}) == 0
  local abortedState = parse_bus_state(last_event_for(0, "bus_state|"))
  local timerOk = abortedState ~= nil and abortedState.phase == "to_stop"
    and abortedState.stop_index == 2 and abortedState.timer_kind == "trip"
    and abortedState.timer_limit == limit
    and abortedState.timer_sec == math.max(0, math.ceil(deadline - fake_now))
    and abortedState.timer_sec > 1
  local lateBy = 15
  advance((deadline - fake_now) + lateBy)
  events = {}
  set_vehicle(0, stop2.x, stop2.y, stop2.z)
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local arrived2 = fake_now
  local returnOk = m.phase == "service" and m.stop_arrived_at == arrived2
    and m.stop_deadline == deadline and m.stop_limit == limit
    and (tonumber(m.stop_late_sec) or 0) == 0
    and #(m.penalties or {}) == 0
  local svcUntil2 = m.service_until
  advance(svcUntil2 - fake_now)
  events = {}
  ke_onTick()
  local completionOk = m.stage == "active" and m.phase == "to_stop" and m.stop_index == 3
    and m.stop_late_count == 1 and m.stop_late_sec == lateBy
    and (tonumber(m.stop_early_sec) or 0) == 0
    and table.concat(m.penalties, ";") == "late"
    and m.stop_arrived_at == nil
  local res = finish_remaining(0, sp, 3, 21)
  local finishOk = res ~= nil and res.reason == "completed" and res.stops_done == 4
    and res.penalties:find("late", 1, true) ~= nil and res.stars == 4
  report("bus_interrupted_stop_rechecks_on_completion",
    firstOk and dupOk and abortOk and timerOk and returnOk and completionOk and finishOk,
    "first=" .. tostring(firstOk) .. " dup=" .. tostring(dupOk)
      .. " abort=" .. tostring(abortOk) .. " timer=" .. tostring(timerOk)
      .. " timerSec=" .. tostring(abortedState and abortedState.timer_sec)
      .. "/" .. tostring(deadline and deadline - fake_now)
      .. " return=" .. tostring(returnOk) .. " completion=" .. tostring(completionOk)
      .. " finish=" .. tostring(finishOk) .. " late=" .. tostring(m.stop_late_sec))
  snap_now()
end

-- Repeat arrive during service (1): keeps the first arrival timestamp and
-- counts early bonus from it on successful completion.
do
  reset_state(true)
  write_file(configPath, "bus_stops_min=2\nbus_stops_max=2\n")
  local KE = ke_module()
  KE.mission.loadConfig()
  start_bus(0, "bus", 5)
  local offers = submit_route(0, SHORT2)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local until1 = m.service_until
  advance(until1 - fake_now)
  ke_onTick()
  local deadline = m.stop_deadline
  local earlyBy = 30
  advance((deadline - fake_now) - earlyBy)
  events = {}
  local stop2 = sp.stops[2]
  set_vehicle(0, stop2.x, stop2.y, stop2.z)
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local arrived1 = fake_now
  local svcUntil = m.service_until
  local firstOk = m.phase == "service" and m.stop_arrived_at == arrived1
    and (tonumber(m.stop_early_sec) or 0) == 0
  advance(2)
  events = {}
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local dupOk = m.stop_arrived_at == arrived1 and m.service_until == svcUntil
    and m.phase == "service"
  advance(svcUntil - fake_now)
  events = {}
  ke_onTick()
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local clone = {}
  for k, v in pairs(m) do
    if type(v) ~= "table" then clone[k] = v end
  end
  clone.penalties = {}
  clone.stars = 5
  clone.missed_stops = 0
  local expected = KE.bus.computeScore(clone, fake_now, false, nil)
  local baseClone = {}
  for k, v in pairs(clone) do baseClone[k] = v end
  baseClone.stop_early_sec = 0
  local baseline = KE.bus.computeScore(baseClone, fake_now, false, nil)
  report("bus_repeat_arrive_in_service_keeps_arrival_time",
    firstOk and dupOk and res ~= nil and res.reason == "completed"
      and m.stop_early_sec == earlyBy and m.stop_late_sec == 0
      and (tonumber(m.stop_late_count) or 0) == 0
      and res.penalties == "" and res.stars == 5
      and res.score == expected and res.score > baseline,
    "first=" .. tostring(firstOk) .. " dup=" .. tostring(dupOk)
      .. " early=" .. tostring(m.stop_early_sec) .. "/" .. tostring(earlyBy)
      .. " late=" .. tostring(m.stop_late_sec) .. " score=" .. tostring(res and res.score)
      .. " exp=" .. tostring(expected) .. " base=" .. tostring(baseline))
  write_file(configPath, "")
  KE.mission.loadConfig()
  snap_now()
end

-- Frozen leg limits (2): changing trip_extra_time after accept must not alter
-- deadlines or score.
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local KE = ke_module()
  local saved = {}
  for i = 2, 4 do saved[i] = m.leg_limits[i] end
  local savedTotal = m.leg_limit_total
  local fixedOk = type(m.leg_limits) == "table"
    and saved[2] == 89 and saved[3] == 106 and saved[4] == 106
    and savedTotal == 301 and m.leg_limit_total == 301
  write_file(configPath, "trip_extra_time=60\n")
  KE.mission.loadConfig()
  local newCfg = KE.mission.config
  local afterChangeOk = m.leg_limit_total == savedTotal
    and KE.bus.legLimitFor(m, 2, newCfg) == saved[2]
    and KE.bus.legLimitFor(m, 3, newCfg) == saved[3]
    and KE.bus.legLimitFor(m, 4, newCfg) == saved[4]
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local until1 = m.service_until
  advance(until1 - fake_now)
  events = {}
  ke_onTick()
  local deadline2Ok = m.stop_limit == saved[2]
    and m.stop_deadline == until1 + saved[2]
  local lateBy = 80
  advance((m.stop_deadline - fake_now) + lateBy)
  events = {}
  local stop2 = sp.stops[2]
  set_vehicle(0, stop2.x, stop2.y, stop2.z)
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local svc2 = m.service_until
  advance(svc2 - fake_now)
  events = {}
  ke_onTick()
  local lateOk = m.stop_late_count == 1 and m.stop_late_sec == lateBy
    and m.stop_limit == saved[3] and m.stop_deadline == svc2 + saved[3]
    and m.leg_limit_total == savedTotal
  advance(m.stop_deadline - fake_now)
  events = {}
  local stop3 = sp.stops[3]
  set_vehicle(0, stop3.x, stop3.y, stop3.z)
  ke_onBusArrive(0, arrive_payload(sp, 3, stop3.x, stop3.y, stop3.z))
  local svc3 = m.service_until
  advance(svc3 - fake_now)
  events = {}
  ke_onTick()
  local stop3Ok = m.stop_index == 4 and m.stop_limit == saved[4]
    and m.stop_deadline == svc3 + saved[4]
  advance(m.stop_deadline - fake_now)
  events = {}
  local stop4 = sp.stops[4]
  set_vehicle(0, stop4.x, stop4.y, stop4.z)
  ke_onBusArrive(0, arrive_payload(sp, 4, stop4.x, stop4.y, stop4.z))
  local svc4 = m.service_until
  advance(svc4 - fake_now)
  events = {}
  ke_onTick()
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local totalLegDist = 1700
  local altTotal = 0
  for i = 2, 4 do
    local leg = tonumber(sp.stops[i].leg_m) or 0
    altTotal = altTotal + math.max(1, math.ceil((m.eta + 60) * leg / totalLegDist))
  end
  local clone = {}
  for k, v in pairs(m) do
    if type(v) ~= "table" then clone[k] = v end
  end
  clone.penalties = {}
  clone.stop_early_sec = 0
  clone.stop_late_sec = lateBy
  clone.stop_late_count = 1
  clone.stars = 5
  clone.missed_stops = 0
  clone.leg_limit_total = savedTotal
  local expected = KE.bus.computeScore(clone, fake_now, false, nil)
  local altClone = {}
  for k, v in pairs(clone) do altClone[k] = v end
  altClone.leg_limit_total = altTotal
  local altScore = KE.bus.computeScore(altClone, fake_now, false, nil)
  local ok = fixedOk and afterChangeOk and deadline2Ok and lateOk and stop3Ok
    and res ~= nil and res.reason == "completed" and res.stops_done == 4
    and res.penalties == "late" and res.stars == 3 and res.score == expected
    and altTotal ~= savedTotal and expected ~= altScore
  report("bus_leg_limits_frozen_after_config_change", ok,
    "fixed=" .. tostring(fixedOk) .. " changed=" .. tostring(afterChangeOk)
      .. " deadline2=" .. tostring(deadline2Ok) .. " late=" .. tostring(lateOk)
      .. " stop3=" .. tostring(stop3Ok) .. " altTotal=" .. tostring(altTotal)
      .. " score=" .. tostring(res and res.score) .. " exp=" .. tostring(expected)
      .. " altScore=" .. tostring(altScore) .. " stars=" .. tostring(res and res.stars)
      .. " reason=" .. tostring(res and res.reason))
  write_file(configPath, "")
  KE.mission.loadConfig()
  snap_now()
end

-- =====================================================================
-- 7. DAMAGE IGNORES HARSH AND BUS DISABLED
-- =====================================================================
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|1|10")
  local m = state_ref().bus_missions[0]
  local preIgnored = last_event_for(0, "bus_state|") == nil and m.damage_pct == 0
    and #(m.penalties or {}) == 0 and m.last_damage_seq == nil
  drive_stop(0, sp, 1, 1)
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|2|0.5|harsh")
  local h1Ok = last_event_for(0, "bus_state|") == nil and m.damage_pct == 0
    and #(m.penalties or {}) == 0 and m.stars == 5
    and m.last_damage_seq == nil and m.last_harsh_at == nil
  ke_onBusDamage(0, "0.5|harsh")
  local hOldOk = last_event_for(0, "bus_state|") == nil and m.damage_pct == 0
    and #(m.penalties or {}) == 0 and m.stars == 5 and m.last_damage_seq == nil
  ke_onBusDamage(0, sp.trip_id .. "|5|10|harsh")
  local hBigOk = last_event_for(0, "bus_state|") == nil and m.damage_pct == 0
    and #(m.penalties or {}) == 0 and m.stars == 5 and m.last_damage_seq == nil
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|2|2")
  local s1 = parse_bus_state(last_event_for(0, "bus_state|"))
  local d1Ok = m.damage_pct == 2 and table.concat(m.penalties, ";") == "damage:2"
    and m.stars == 5 and m.last_damage_seq == 2 and s1 ~= nil
    and s1.penalties == "damage:2" and s1.stars == 5
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|3|5")
  local s2 = parse_bus_state(last_event_for(0, "bus_state|"))
  local d2Ok = m.damage_pct == 7 and table.concat(m.penalties, ";") == "damage:7"
    and m.stars == 4 and m.last_damage_seq == 3 and s2 ~= nil
    and s2.penalties == "damage:7" and s2.stars == 4
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|4|0.5|harsh")
  local h2Ok = last_event_for(0, "bus_state|") == nil and m.damage_pct == 7
    and table.concat(m.penalties, ";") == "damage:7" and m.stars == 4
    and m.last_damage_seq == 3
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|5|1")
  local d3Ok = m.damage_pct == 8 and table.concat(m.penalties, ";") == "damage:8"
    and m.stars == 4 and m.last_damage_seq == 5
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|6|70")
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local harshSeen = false
  for _, ev in ipairs(events) do
    if ev.event == "ke_mission" and tostring(ev.data or ""):find("harsh", 1, true) then
      harshSeen = true
    end
  end
  local disabledOk = res ~= nil and res.reason == "bus_disabled" and res.score == 0
    and res.stars == 0 and res.missed_stops == 0
    and res.penalties == "damage:78" and not harshSeen
    and res.shift_trips == 1 and res.shift_total == 0
    and last_event_for(0, "bus_continuation|none") ~= nil
    and state_ref().bus_missions[0].stage == "result"
  report("bus_damage_ignores_harsh_and_disables",
    preIgnored and h1Ok and hOldOk and hBigOk and d1Ok and d2Ok and h2Ok and d3Ok and disabledOk,
    "pre=" .. tostring(preIgnored) .. " h1=" .. tostring(h1Ok) .. " hOld=" .. tostring(hOldOk)
      .. " hBig=" .. tostring(hBigOk) .. " d1=" .. tostring(d1Ok) .. " d2=" .. tostring(d2Ok)
      .. " h2=" .. tostring(h2Ok) .. " d3=" .. tostring(d3Ok)
      .. " disabled=" .. tostring(disabledOk) .. " pen=" .. tostring(res and res.penalties))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  drive_stop(0, sp, 1, 1)
  local m = state_ref().bus_missions[0]
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|1|10.126")
  local t1 = table.concat(m.penalties, ";")
  ke_onBusDamage(0, sp.trip_id .. "|2|10.126")
  local t2 = table.concat(m.penalties, ";")
  ke_onBusDamage(0, sp.trip_id .. "|3|10.126")
  local t3 = table.concat(m.penalties, ";")
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|4|70")
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local ok = t1 == "damage:10.13" and t2 == "damage:20.25" and t3 == "damage:30.38"
    and m.damage_pct == 100 and table.concat(m.penalties, ";") == "damage:100"
    and res ~= nil and res.reason == "bus_disabled" and res.score == 0
    and res.penalties == "damage:100"
  report("bus_damage_penalty_total_caps_at_100", ok,
    "t1=" .. t1 .. " t2=" .. t2 .. " t3=" .. t3
      .. " pct=" .. tostring(m.damage_pct) .. " pen=" .. table.concat(m.penalties, ";")
      .. " result=" .. tostring(res and res.penalties))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, HILL3)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local allOk = sp ~= nil and sp.stops[2].z == 25
  local res = nil
  for i = 1, #sp.stops do
    local stop = sp.stops[i]
    set_vehicle(0, stop.x, stop.y, 5)
    ke_onBusArrive(0, arrive_payload(sp, i, stop.x, stop.y, 5))
    local opened = m.phase == "service" and m.stop_index == i
    if not opened then allOk = false end
    local dwell = math.ceil(tonumber(m.service_span) or 0)
    advance(dwell)
    ke_onTick()
    local resEv = last_event_for(0, "bus_result|")
    if resEv then res = parse_bus_result(resEv); break end
  end
  local completedOk = allOk and res ~= nil and res.reason == "completed"
    and res.stops_done == 3 and res.missed_stops == 0

  reset_state(true)
  start_bus(0, "bus", 20)
  offers = submit_route(0, HILL3)
  events = {}
  sp = accept_offer(0, offers, 1, 0)
  m = state_ref().bus_missions[0]
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, 5)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, 5))
  advance(math.ceil(tonumber(m.service_span) or 0))
  ke_onTick()
  local stop2 = sp.stops[2]
  events = {}
  set_vehicle(0, stop2.x, stop2.y, -10)
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, -10))
  local rejectedBoth = m.phase == "to_stop" and m.stop_index == 2 and #events == 0
  set_vehicle(0, stop2.x, stop2.y, 25)
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, -10))
  local rejectedClient = m.phase == "to_stop" and m.stop_index == 2 and #events == 0
  set_vehicle(0, stop2.x, stop2.y, -10)
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, 25))
  local rejectedServer = m.phase == "to_stop" and m.stop_index == 2 and #events == 0
  report("bus_arrive_height_tolerance_30m",
    completedOk and rejectedBoth and rejectedClient and rejectedServer,
    "completed=" .. tostring(completedOk) .. " reason=" .. tostring(res and res.reason)
      .. " both=" .. tostring(rejectedBoth) .. " client=" .. tostring(rejectedClient)
      .. " server=" .. tostring(rejectedServer))
end

-- =====================================================================
-- 8. LATE PICKUP FEE AND APPROACH CAP
-- =====================================================================
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  accept_offer(0, offers, 1, 999999)
  local m = state_ref().bus_missions[0]
  local arrivalLimit = math.max(60, m.eta + math.ceil(m.stops_total * 5))
  local capped = m.approach_dist == 15000 and m.wait_limit == arrivalLimit
    and m.trip_deadline == nil
    and m.wait_deadline == m.accepted_at + arrivalLimit
    and m.grace_limit == 0
  report("bus_approach_cap_and_deadline_cap", capped,
    "approach=" .. tostring(m.approach_dist) .. " wait=" .. tostring(m.wait_limit)
      .. " arrival=" .. tostring(arrivalLimit)
      .. " legTotal=" .. tostring(m.leg_limit_total) .. " grace=" .. tostring(m.grace_limit))

  reset_state(true)
  start_bus(0, "bus", 20)
  local offers2 = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers2, 1, 0)
  m = state_ref().bus_missions[0]
  advance(31)
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  local svc = parse_bus_state(last_event_for(0, "bus_state|"))
  local lateOk = m.late_fee == 15 and m.penalties[1] == "late_pickup:15%"
    and svc ~= nil and svc.phase == "service" and svc.doors == "open"
    and svc.penalties:find("late_pickup:15%", 1, true) ~= nil
  advance(21)
  ke_onTick()
  events = {}
  local res = finish_remaining(0, sp, 2, 21)
  report("bus_late_pickup_fee",
    lateOk and res ~= nil and res.reason == "completed"
      and res.penalties:find("late_pickup:15%", 1, true) ~= nil
      and res.score > 0,
    "late=" .. tostring(lateOk)
      .. " pen=" .. tostring(res and res.penalties) .. " score=" .. tostring(res and res.score))
end

-- =====================================================================
-- 9. TAXI/RACE/DUEL CONFLICTS, DISCONNECT
-- =====================================================================
do
  reset_state(true)
  set_vehicle(0, 100, 200, 5)

  -- An active taxi mission still blocks a bus start.
  state_ref().missions[0] = { format = "taxi", stage = "active" }
  events = {}; sent = {}
  start_bus(0, "bus", 20)
  local err = bus_error_parts(0)
  local blockedByTaxi = err[1] == "bus_error" and err[2] == "already_active"
    and chat_has("already active") and state_ref().bus_missions[0] == nil
  state_ref().missions[0] = nil

  -- A browsing taxi session is cancelled silently when switching to bus.
  events = {}; sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local taxiBrowsing = state_ref().missions[0] ~= nil
    and state_ref().missions[0].stage == "browsing"
  events = {}; sent = {}
  start_bus(0, "bus", 20)
  local busStartedFromTaxi = taxiBrowsing
    and state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].stage == "browsing"
    and state_ref().missions[0] == nil
    and last_event_for(0, "abandoned|idle") ~= nil
    and last_event_for(0, "bus_error|") == nil
    and not chat_has("already active")
  events = {}; sent = {}
  ke_onBusCancel(0, "")
  local idleAfterCancel = last_event_for(0, "bus_idle|0|0") ~= nil
    and state_ref().bus_missions[0] == nil

  -- A browsing bus session is cancelled silently when switching to taxi.
  start_bus(0, "bus", 20)
  local busBrowsing = state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].stage == "browsing"
  events = {}; sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local taxiStartedFromBus = busBrowsing
    and state_ref().missions[0] ~= nil
    and state_ref().missions[0].stage == "browsing"
    and state_ref().bus_missions[0] == nil
    and last_event_for(0, "bus_idle|0|0") ~= nil
    and last_event_for(0, "error|") == nil
    and not chat_has("already active")
  events = {}; sent = {}
  ke_onMissionAbandon(0, "")

  -- An active bus trip still blocks delivery and taxi starts.
  start_bus(0, "bus", 20)
  submit_route(0, LINEAR)
  local offers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  events = {}
  accept_offer(0, offers, 1, 0)
  events = {}; sent = {}
  ke_onMissionStart(0, "delivery|150|pickup")
  local delErr = split_payload(last_event_for(0, "error|"))
  local deliveryBlocked = delErr[1] == "error" and delErr[2] == "already_active"
    and state_ref().missions[0] == nil and chat_has("already active")
  events = {}; sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local taxiErr = split_payload(last_event_for(0, "error|"))
  local taxiBlockedByBus = taxiErr[1] == "error" and taxiErr[2] == "already_active"
    and state_ref().missions[0] == nil and chat_has("already active")
  report("bus_taxi_conflicts_both_ways",
    blockedByTaxi and taxiBrowsing and busStartedFromTaxi and idleAfterCancel
      and busBrowsing and taxiStartedFromBus and deliveryBlocked and taxiBlockedByBus,
    "blockedByTaxi=" .. tostring(blockedByTaxi)
      .. " busFromTaxi=" .. tostring(busStartedFromTaxi)
      .. " idle=" .. tostring(idleAfterCancel)
      .. " taxiFromBus=" .. tostring(taxiStartedFromBus)
      .. " deliveryBlocked=" .. tostring(deliveryBlocked)
      .. " taxiBlockedByBus=" .. tostring(taxiBlockedByBus))
end

-- Failed bus route keeps the browsing session, then switching to delivery
-- must cancel it silently instead of answering already_active.
do
  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  start_bus(0, "bus", 20)
  events = {}; sent = {}
  ke_onBusRoute(0, "loop|0|A|1700|300|" .. LINEAR.stopsA
    .. "|B|1700|300|" .. LINEAR.stopsB)
  local badErr = bus_error_parts(0)
  local failed = badErr[1] == "bus_error" and badErr[2] == "route_invalid"
    and state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].stage == "browsing"
  events = {}; sent = {}
  ke_onMissionStart(0, "delivery|150|pickup")
  local delM = state_ref().missions[0]
  local switched = failed
    and last_event_for(0, "error|") == nil
    and not chat_has("already active")
    and state_ref().bus_missions[0] == nil
    and last_event_for(0, "bus_idle|0|0") ~= nil
    and delM ~= nil and delM.format == "delivery" and delM.stage == "browsing"
  report("bus_switch_from_failed_browsing_to_delivery", switched,
    "failed=" .. tostring(failed) .. " err=" .. tostring(badErr[1]) .. "/" .. tostring(badErr[2])
      .. " bus=" .. tostring(state_ref().bus_missions[0] ~= nil)
      .. " m=" .. tostring(delM and (tostring(delM.format) .. ":" .. tostring(delM.stage))))
  ke_onMissionAbandon(0, "")
end

-- Switching browsing sessions between taxi, delivery and bus must clear the
-- old session and release any chained reservation.
do
  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  ke_onMissionStart(0, "taxi|150|covet")
  local taxiBrowse = state_ref().missions[0] ~= nil
    and state_ref().missions[0].stage == "browsing"
  events = {}; sent = {}
  start_bus(0, "bus", 20)
  local busM = state_ref().bus_missions[0]
  local switchedToBus = taxiBrowse and busM ~= nil and busM.stage == "browsing"
    and state_ref().missions[0] == nil
    and last_event_for(0, "abandoned|idle") ~= nil
    and last_event_for(0, "bus_error|") == nil
    and not chat_has("already active")

  events = {}; sent = {}
  ke_onBusCancel(0, "")
  events = {}; sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local st = state_ref()
  local oldTaxi = st.missions[0]
  st.mission_orders = st.mission_orders or {}
  st.mission_orders["ord_chain"] = { id = "ord_chain", reserved_by = 0, format = "taxi" }
  oldTaxi.chained_order_id = "ord_chain"
  events = {}; sent = {}
  ke_onMissionStart(0, "delivery|150|pickup")
  local delM = st.missions[0]
  local switchedToDelivery = oldTaxi ~= nil and delM ~= nil and delM ~= oldTaxi
    and delM.format == "delivery" and delM.stage == "browsing"
    and st.mission_orders["ord_chain"].reserved_by == nil
    and delM.chained_order_id == nil
    and last_event_for(0, "abandoned|idle") ~= nil
    and last_event_for(0, "error|") == nil
    and not chat_has("already active")
  report("bus_switch_browsing_cancels_old_session",
    switchedToBus and switchedToDelivery,
    "toBus=" .. tostring(switchedToBus) .. " toDelivery=" .. tostring(switchedToDelivery))
  ke_onMissionAbandon(0, "")
  st.mission_orders["ord_chain"] = nil
end

do
  reset_state(true)
  write_file(pluginDir .. "settings.txt",
    "language=en\nrace_format=derby\nrandom_start=0\npowerup_mode=off\nready_check_enabled=0\n"
    .. "countdown_sec=3\nfinish_radius=15\n")
  start_bus(0, "bus", 20)
  submit_route(0, LINEAR)
  local st = state_ref()
  local oldFinish = st.finish
  st.finish = { x = 0, y = 0, z = 0, radius = 15, label = "Test" }
  ke_onChatMessage(0, players[0] or "Driver0", "/race")
  local launched = st.phase == "countdown" or st.phase == "racing" or st.phase == "ready"
  local excluded = launched and st.participants and st.participants[0] == nil
    and st.participants[1] ~= nil
  events = {}
  ke_onTick()
  local survived = state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].stage == "browsing"
    and last_event_for(0, "bus_cancel|") == nil
  events = {}; sent = {}
  set_vehicle(1, 300, 400, 5)
  start_bus(1, "bus", 20)
  local err = bus_error_parts(1)
  local participantBlocked = err[1] == "bus_error" and err[2] == "race_active"
    and state_ref().bus_missions[1] == nil
  report("race_without_ready_check_excludes_bus_player",
    launched and excluded and survived and participantBlocked,
    "launched=" .. tostring(launched) .. " excluded=" .. tostring(excluded)
      .. " survived=" .. tostring(survived) .. " blocked=" .. tostring(participantBlocked))

  ke_onChatMessage(0, players[0] or "Driver0", "/stoprace")
  st.finish = oldFinish
  st.phase = "idle"
  st.participants = {}
  st.prepare_payloads = {}
  st.pending_ready_start = nil
  st.heat_final = nil
  st.rally_retry = nil
  st.route_retry = nil
  st.car_by_pid = {}
  st.countdown_selection = nil
end

do
  reset_state(true)
  write_file(pluginDir .. "settings.txt",
    "language=en\nrace_format=derby\nrandom_start=0\npowerup_mode=off\nready_check_enabled=1\n"
    .. "countdown_sec=3\nfinish_radius=15\n")
  start_bus(0, "bus", 20)
  submit_route(0, LINEAR)
  local offers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local key = ke_module().mission.playerKey(0)
  local totalBefore = state_ref().mission_stats[key] and state_ref().mission_stats[key].total or 0
  local st = state_ref()
  local oldFinish = st.finish
  st.finish = { x = 0, y = 0, z = 0, radius = 15, label = "Test" }
  ke_onChatMessage(0, players[0] or "Driver0", "/race")
  local launched = st.phase == "ready" or st.phase == "countdown" or st.phase == "racing"
  local both = st.participants and st.participants[0] ~= nil and st.participants[1] ~= nil
  events = {}
  ke_onTick()
  local cancelEv = last_event_for(0, "bus_cancel|race_active|")
  local cancelParts = split_payload(cancelEv)
  local canceled = cancelEv ~= nil and cancelParts[3] == sp.trip_id
    and state_ref().bus_missions[0] == nil
    and last_event_for(0, "bus_result|") == nil
  local totalAfter = state_ref().mission_stats[key] and state_ref().mission_stats[key].total or 0
  events = {}; sent = {}
  set_vehicle(1, 300, 400, 5)
  start_bus(1, "bus", 20)
  local err = bus_error_parts(1)
  local participantBlocked = err[1] == "bus_error" and err[2] == "race_active"
  report("race_with_ready_check_cancels_bus_participant",
    launched and both and canceled and totalAfter == totalBefore and participantBlocked,
    "launched=" .. tostring(launched) .. " both=" .. tostring(both)
      .. " canceled=" .. tostring(canceled) .. " total=" .. tostring(totalBefore) .. "->" .. tostring(totalAfter)
      .. " blocked=" .. tostring(participantBlocked))
  ke_onChatMessage(0, players[0] or "Driver0", "/stoprace")
  st.finish = oldFinish
  st.phase = "idle"
  st.participants = {}
  st.prepare_payloads = {}
  st.pending_ready_start = nil
  st.heat_final = nil
  st.rally_retry = nil
  st.route_retry = nil
  st.car_by_pid = {}
  st.countdown_selection = nil
end

do
  reset_state(true)
  local KE = ke_module()
  KE.duelState.active = true
  KE.duelState.phase = "countdown"
  KE.duelState.p1 = 0
  KE.duelState.p2 = 1
  events = {}; sent = {}
  start_bus(0, "bus", 20)
  local err = bus_error_parts(0)
  local blocked = err[1] == "bus_error" and err[2] == "duel_active"
    and chat_has("duel") and state_ref().bus_missions[0] == nil
  KE.duelState.active = false
  KE.duelState.phase = "idle"
  KE.duelState.p1 = nil
  KE.duelState.p2 = nil
  events = {}
  start_bus(0, "bus", 20)
  submit_route(0, LINEAR)
  local offers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  events = {}
  local sp0 = accept_offer(0, offers, 1, 0)
  start_bus(1, "bus", 20)
  local key = KE.mission.playerKey(0)
  local totalBefore = state_ref().mission_stats[key] and state_ref().mission_stats[key].total or 0
  KE.duelState.active = true
  KE.duelState.phase = "countdown"
  KE.duelState.p1 = 0
  KE.duelState.p2 = 1
  events = {}
  ke_onTick()
  local c0 = split_payload(last_event_for(0, "bus_cancel|duel_active|"))
  local c1 = split_payload(last_event_for(1, "bus_cancel|duel_active|"))
  local canceledActive = c0[1] == "bus_cancel" and c0[2] == "duel_active" and c0[3] == sp0.trip_id
  local canceledBrowsing = c1[1] == "bus_cancel" and c1[2] == "duel_active"
  local cleared = state_ref().bus_missions[0] == nil and state_ref().bus_missions[1] == nil
  local noResult = last_event_for(0, "bus_result|") == nil
  local totalAfter = state_ref().mission_stats[key] and state_ref().mission_stats[key].total or 0
  report("duel_blocks_and_cancels_bus_state",
    blocked and canceledActive and canceledBrowsing and cleared and noResult and totalAfter == totalBefore,
    "blocked=" .. tostring(blocked) .. " c0=" .. table.concat(c0, ",")
      .. " c1=" .. table.concat(c1, ",") .. " cleared=" .. tostring(cleared))
  KE.duelState.active = false
  KE.duelState.phase = "idle"
  KE.duelState.p1 = nil
  KE.duelState.p2 = nil
  reset_state(true)
  start_bus(0, "bus", 20)
  submit_route(0, LINEAR)
  local offers2 = parse_bus_offers(last_event_for(0, "bus_offers|"))
  events = {}
  accept_offer(0, offers2, 1, 0)
  ke_onPlayerDisconnect(0)
  report("disconnect_clears_bus_state",
    state_ref().bus_missions[0] == nil,
    "still=" .. tostring(state_ref().bus_missions[0] ~= nil))
end

-- =====================================================================
-- 10. HELLO RESYNC, CANCEL, DECLINE, CONTINUATION EXPIRY, END SHIFT
-- =====================================================================
do
  reset_state(true)
  events = {}
  ke_onBusHello(0, "1")
  local idleHello = last_event_for(0, "bus_idle|0|0") ~= nil
  start_bus(0, "bus", 20)
  submit_route(0, LINEAR)
  events = {}
  ke_onBusHello(0, "1")
  local helloOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local helloReq = last_event_for(0, "bus_request|")
  local browseMission = state_ref().bus_missions[0]
  local browseHello = helloReq == nil and #helloOffers == 1
    and browseMission ~= nil

  local offers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  events = {}
  local sp, st0 = accept_offer(0, offers, 1, 0)
  advance(2)
  events = {}
  ke_onBusHello(0, "1")
  local start2 = parse_bus_start(last_event_for(0, "bus_start|"))
  local state2 = parse_bus_state(last_event_for(0, "bus_state|"))
  local activeHello = start2 ~= nil and start2.trip_id == sp.trip_id
    and state2 ~= nil and state2.seq > st0.seq

  events = {}
  ke_onBusCancel(0, "")
  local cancelRes = parse_bus_result(last_event_for(0, "bus_result|"))
  local cancelNone = last_event_for(0, "bus_continuation|none") ~= nil
  local stageResult = state_ref().bus_missions[0] and state_ref().bus_missions[0].stage == "result"
  events = {}
  ke_onBusHello(0, "1")
  local helloRes = parse_bus_result(last_event_for(0, "bus_result|"))
  local helloResNone = last_event_for(0, "bus_continuation|none") ~= nil
  events = {}
  ke_onBusEndShift(0, "")
  local endIdle = last_event_for(0, "bus_idle|0|0") ~= nil
    and state_ref().bus_missions[0] == nil
  events = {}
  ke_onBusHello(0, "1")
  local afterEndHello = last_event_for(0, "bus_idle|0|0") ~= nil
  report("bus_hello_cancel_result_and_end_shift",
    idleHello and browseHello and activeHello
      and cancelRes ~= nil and cancelRes.reason == "abandoned" and cancelRes.score == 0
      and cancelRes.shift_trips == 1 and cancelNone and stageResult
      and helloRes ~= nil and helloRes.trip_id == cancelRes.trip_id
      and helloResNone and endIdle and afterEndHello,
    "idleHello=" .. tostring(idleHello) .. " browse=" .. tostring(browseHello)
      .. " active=" .. tostring(activeHello) .. " cancel=" .. tostring(cancelRes and cancelRes.reason)
      .. " helloRes=" .. tostring(helloRes ~= nil) .. " end=" .. tostring(endIdle))

  -- Browsing cancel goes straight to idle.
  start_bus(0, "bus", 20)
  submit_route(0, LINEAR)
  events = {}
  ke_onBusCancel(0, "")
  report("bus_cancel_browsing_goes_idle",
    last_event_for(0, "bus_idle|0|0") ~= nil
      and state_ref().bus_missions[0] == nil,
    "still=" .. tostring(state_ref().bus_missions[0] ~= nil))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  ke_onBusDamage(0, sp.trip_id .. "|7|2")
  events = {}
  ke_onBusHello(0, "1")
  local hs = parse_bus_state(last_event_for(0, "bus_state|"))
  local ok = hs ~= nil and hs.field_count == 22 and hs.trip_id == sp.trip_id
    and hs.phase == "service" and hs.damage_seq == 7 and hs.service_started == 1
  report("bus_hello_state_reports_damage_seq_and_service_started", ok,
    "state=" .. tostring(hs ~= nil) .. " fields=" .. tostring(hs and hs.field_count)
      .. " seq=" .. tostring(hs and hs.damage_seq) .. " started=" .. tostring(hs and hs.service_started))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  local res = complete_trip(0, sp, 21)
  local cont = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  events = {}
  ke_onBusDecline(0, "wrong_id")
  local wrongIgnored = state_ref().bus_missions[0].continuation ~= nil
  events = {}
  ke_onBusDecline(0, cont.offer_id)
  local declined = last_event_for(0, "bus_continuation|none") ~= nil
    and state_ref().bus_missions[0].continuation == nil
  local stageResult = state_ref().bus_missions[0].stage == "result"
  events = {}
  ke_onBusHello(0, "1")
  local resultHello = parse_bus_result(last_event_for(0, "bus_result|")) ~= nil
    and last_event_for(0, "bus_continuation|none") ~= nil
  report("bus_decline_and_result_hello",
    res ~= nil and res.reason == "completed" and cont ~= nil and wrongIgnored
      and declined and stageResult and resultHello,
    "wrongIgnored=" .. tostring(wrongIgnored) .. " declined=" .. tostring(declined)
      .. " resultHello=" .. tostring(resultHello))

  -- Continuation expiry clears the offer and sends none.
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers2 = submit_route(0, LINEAR)
  events = {}
  local sp2 = accept_offer(0, offers2, 1, 0)
  events = {}
  complete_trip(0, sp2, 21)
  local cont2 = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  events = {}
  advance(91)
  ke_onTick()
  local expired = last_event_for(0, "bus_continuation|none") ~= nil
    and state_ref().bus_missions[0].continuation == nil
    and state_ref().bus_missions[0].stage == "result"
  events = {}
  ke_onBusContinue(0, cont2.offer_id)
  local err = bus_error_parts(0)
  report("bus_continuation_expires",
    cont2 ~= nil and expired and err[1] == "bus_error" and err[2] == "no_continuation",
    "expired=" .. tostring(expired) .. " err=" .. tostring(err[2]))
end

-- =====================================================================
-- 11. APPROX ROUTE PAYMENT, PERSISTENCE, RELOAD AND MAP LINE NUMBERS
-- =====================================================================
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, APPROX)
  local o = offers[1]
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  local res = complete_trip(0, sp, 21)
  report("bus_approx_route_paid",
    o ~= nil and o.approx == 1 and sp ~= nil and sp.approx == 1
      and res ~= nil and res.reason == "completed" and res.score > 0
      and res.stops_done == 3 and res.stops_total == 3,
    "approx=" .. tostring(o and o.approx) .. " score=" .. tostring(res and res.score))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local line1 = offers[1]
  local offersRing = submit_route(0, RING)
  local line2 = offersRing[2]
  submit_route(0, LINEAR)
  local mapKey = ke_module().bus.mapKey()
  print = function() end
  ke_onInit()
  print = function(msg) printed[#printed + 1] = tostring(msg) end
  local st = state_ref()
  local count = 0
  local usedUses = 0
  for _, r in pairs(st.bus_routes) do
    count = count + 1
    if r.id == line1.line_id then usedUses = r.uses end
  end
  local nextNo = st.bus_line_next[mapKey]
  local reloadOk = count == 2 and usedUses == 1 and nextNo == 3
    and st.bus_routes[line1.line_id] ~= nil and st.bus_routes[line1.line_id].line_no == 1
    and st.bus_routes[line2.line_id] ~= nil and st.bus_routes[line2.line_id].line_no == 2

  reset_state(false)
  write_file(routesPath, read_file(routesPath))
  st = state_ref()
  st.bus_missions = {}
  -- Reload the persisted library after reset_state wiped in-memory tables.
  print = function() end
  ke_onInit()
  print = function(msg) printed[#printed + 1] = tostring(msg) end
  st = state_ref()
  start_bus(0, "bus", 21)
  local offersAgain = submit_route(0, LINEAR)
  local dedupeOk = #offersAgain == 1 and offersAgain[1].line_id == line1.line_id
  local offersNew = submit_route(0, APPROX)
  local offersNew2 = offersNew[#offersNew]
  local newLineOk = offersNew2 ~= nil and offersNew2.line_no == 3
    and offersNew2.line_id ~= line1.line_id and offersNew2.line_id ~= line2.line_id
  report("bus_library_reloads_and_line_numbers_increment",
    reloadOk and dedupeOk and newLineOk,
    "reload=" .. tostring(reloadOk) .. " count=" .. tostring(count)
      .. " uses=" .. tostring(usedUses) .. " next=" .. tostring(nextNo)
      .. " dedupe=" .. tostring(dedupeOk) .. " newLine=" .. tostring(offersNew2 and offersNew2.line_no))

  -- Map B gets its own line numbering starting at 1.
  write_file(mapPath, MAP_B_LINE)
  ke_onBusEndShift(0, "")
  events = {}
  start_bus(1, "bus", 20)
  local offersB = submit_route(1, LINEAR)
  local lineB = offersB[1]
  local mapBOk = lineB ~= nil and lineB.line_no == 1 and lineB.line_id ~= line1.line_id
  write_file(mapPath, MAP_A_LINE)
  print = function() end
  ke_onInit()
  print = function(msg) printed[#printed + 1] = tostring(msg) end
  local totalRoutes = 0
  for _ in pairs(state_ref().bus_routes) do totalRoutes = totalRoutes + 1 end
  local mapAKept = state_ref().bus_routes[line1.line_id] ~= nil
    and state_ref().bus_routes[line2.line_id] ~= nil
    and state_ref().bus_routes[line1.line_id].line_no == 1
  report("bus_line_numbers_unique_per_map",
    mapBOk and totalRoutes == 4 and mapAKept
      and state_ref().bus_line_next[mapKey] == 4,
    "mapB=" .. tostring(mapBOk) .. " total=" .. tostring(totalRoutes)
      .. " nextA=" .. tostring(state_ref().bus_line_next[mapKey]))
end

do
  reset_state(true)
  local KE = ke_module()
  local mapKey = KE.bus.mapKey()
  local cmdPath = runtime .. "cmd.txt"
  start_bus(0, "bus", 20)
  local offers1 = submit_route(0, LINEAR)
  local linearOffer = offers1[1]
  local offers2 = submit_route(0, RING)
  local ringOffer = offers2[2]
  local st = state_ref()
  local linearId, ringId = linearOffer.line_id, ringOffer.line_id
  local linearSig = st.bus_routes[linearId].signature
  local ringSig = st.bus_routes[ringId].signature

  local kept = {}
  local removed = false
  for line in read_file(routesPath):gmatch("[^\n]+") do
    local idToken = line:match("^r|([^|]+)")
    if idToken and tonumber(idToken) == linearId then
      removed = true
    else
      kept[#kept + 1] = line
    end
  end
  write_file(routesPath, table.concat(kept, "\n") .. "\n")
  write_file(cmdPath, "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  st = state_ref()
  local remainCount = 0
  for _ in pairs(st.bus_routes) do remainCount = remainCount + 1 end
  local afterDeleteOk = removed and remainCount == 1
    and st.bus_routes[linearId] == nil and st.bus_routes[ringId] ~= nil
    and st.bus_routes[ringId].line_no == 2
    and st.bus_route_sigs[linearSig] == nil and st.bus_route_sigs[ringSig] ~= nil
    and st.bus_line_next[mapKey] == 3

  local offers3 = submit_route(0, LINEAR)
  local newLinear = offers3[#offers3]
  st = state_ref()
  local newCount = 0
  for _ in pairs(st.bus_routes) do newCount = newCount + 1 end
  local nextOk = newLinear ~= nil and newLinear.line_no == 3
    and newLinear.line_id ~= linearId
    and st.bus_routes[newLinear.line_id] ~= nil
    and st.bus_routes[newLinear.line_id].line_no == 3
    and newCount == 2 and st.bus_line_next[mapKey] == 4

  local metaOnly = {}
  for line in read_file(routesPath):gmatch("[^\n]+") do
    if line:sub(1, 2) ~= "r|" then metaOnly[#metaOnly + 1] = line end
  end
  write_file(routesPath, table.concat(metaOnly, "\n") .. "\n")
  write_file(cmdPath, "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  st = state_ref()
  local emptyCount, emptySigs = 0, 0
  for _ in pairs(st.bus_routes) do emptyCount = emptyCount + 1 end
  for _ in pairs(st.bus_route_sigs) do emptySigs = emptySigs + 1 end
  local metaFile = read_file(routesPath)
  local metaKept = metaFile:find("^m|", 1) ~= nil
    and metaFile:find("\ns|", 1, true) ~= nil
  local clearOk = emptyCount == 0 and emptySigs == 0 and metaKept
    and st.bus_line_next[mapKey] == 4
  local clearedBrowsing = state_ref().bus_missions[0] == nil
  start_bus(0, "bus", 20)
  local offers4 = submit_route(0, RING)
  local newRing = offers4[#offers4]
  st = state_ref()
  local finalCount = 0
  for _ in pairs(st.bus_routes) do finalCount = finalCount + 1 end
  local reuseOk = newRing ~= nil and newRing.line_no == 4
    and newRing.line_id > newLinear.line_id and newRing.line_id ~= ringId
    and finalCount == 1
    and st.bus_routes[newRing.line_id] ~= nil
    and st.bus_routes[newRing.line_id].line_no == 4
    and st.bus_line_next[mapKey] == 5
    and st.bus_route_seq == newRing.line_id
  report("bus_routes_reload_command_syncs_library",
    afterDeleteOk and nextOk and clearOk and clearedBrowsing and reuseOk,
    "del=" .. tostring(afterDeleteOk) .. " next=" .. tostring(nextOk)
      .. " clear=" .. tostring(clearOk) .. " reuse=" .. tostring(reuseOk)
      .. " remain=" .. tostring(remainCount) .. " new=" .. tostring(newCount)
      .. " empty=" .. tostring(emptyCount) .. " final=" .. tostring(finalCount))
end

do
  reset_state(true)
  local KE = ke_module()
  local mapKey = KE.bus.mapKey()
  local cmdPath = runtime .. "cmd.txt"
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local route = state_ref().bus_routes[offers[1].line_id]
  local validLine = nil
  for line in read_file(routesPath):gmatch("[^\n]+") do
    if line:sub(1, 2) == "r|" then validLine = line end
  end
  write_file(routesPath, "m|" .. mapKey .. "|9\ns|7\nr|bad|line\n"
    .. tostring(validLine) .. "\nr|999|" .. mapKey .. "|2|linear|sig|0|0|1|A|1700|300|bad|B|1700|300|bad\n"
    .. "garbage\n")
  write_file(cmdPath, "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  local st = state_ref()
  local validCount = 0
  for _ in pairs(st.bus_routes) do validCount = validCount + 1 end
  local corruptOk = validLine ~= nil and validCount == 1
    and st.bus_routes[route.id] ~= nil
    and st.bus_route_sigs[route.signature] ~= nil
    and st.bus_line_next[mapKey] == 9 and st.bus_route_seq == 7

  os.remove(routesPath)
  write_file(cmdPath, "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  st = state_ref()
  local missingCount = 0
  for _ in pairs(st.bus_routes) do missingCount = missingCount + 1 end
  local missingOk = missingCount == 1 and st.bus_routes[route.id] ~= nil
    and st.bus_route_sigs[route.signature] ~= nil
    and st.bus_line_next[mapKey] == 9 and st.bus_route_seq == 7

  local realOpen = io.open
  io.open = function(path, ...)
    if path == routesPath then return nil end
    return realOpen(path, ...)
  end
  local unreadableOk = KE.bus.loadRoutes() == false
  io.open = realOpen
  unreadableOk = unreadableOk and st.bus_routes[route.id] ~= nil
    and st.bus_route_sigs[route.signature] ~= nil
    and st.bus_line_next[mapKey] == 9 and st.bus_route_seq == 7

  write_file(routesPath, "")
  write_file(cmdPath, "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  st = state_ref()
  local emptyOk = next(st.bus_routes) == nil and next(st.bus_route_sigs) == nil
    and st.bus_line_next[mapKey] == 9 and st.bus_route_seq == 7
  report("bus_routes_reload_empty_missing_corrupt",
    corruptOk and missingOk and unreadableOk and emptyOk,
    "corrupt=" .. tostring(corruptOk) .. " missing=" .. tostring(missingOk)
      .. " unreadable=" .. tostring(unreadableOk) .. " empty=" .. tostring(emptyOk))
end

do
  reset_state(true)
  local KE = ke_module()
  local mapKey = KE.bus.mapKey()
  local cmdPath = runtime .. "cmd.txt"
  start_bus(0, "bus", 20)
  local offers1 = submit_route(0, LINEAR)
  local offers2 = submit_route(0, RING)
  local linearId, ringId = offers1[1].line_id, offers2[2].line_id
  local st = state_ref()
  local linearSig = st.bus_routes[linearId].signature
  local ringSig = st.bus_routes[ringId].signature
  local seqBefore = st.bus_route_seq
  local lineNextBefore = st.bus_line_next[mapKey]
  local invalidOk = KE.bus.deleteRoute("abc") == false and KE.bus.deleteRoute(9999) == false

  write_file(cmdPath, "BUS_ROUTE_DELETE|" .. tostring(linearId) .. "\n")
  ke_onTick()
  st = state_ref()
  local countAfterDelete = 0
  for _ in pairs(st.bus_routes) do countAfterDelete = countAfterDelete + 1 end
  local hasDeletedLine, hasRingLine, hasSLine, hasMLine = false, false, false, false
  for line in read_file(routesPath):gmatch("[^\n]+") do
    if line:sub(1, 2) == "r|" then
      local idTok = tonumber(line:match("^r|([^|]+)"))
      if idTok == linearId then hasDeletedLine = true end
      if idTok == ringId then hasRingLine = true end
    elseif line:sub(1, 2) == "s|" then
      if tonumber(line:match("^s|(.+)$")) == seqBefore then hasSLine = true end
    elseif line:sub(1, 2) == "m|" then
      hasMLine = true
    end
  end
  local deleteOk = invalidOk and countAfterDelete == 1
    and st.bus_routes[linearId] == nil and st.bus_routes[ringId] ~= nil
    and st.bus_route_sigs[linearSig] == nil and st.bus_route_sigs[ringSig] ~= nil
    and st.bus_line_next[mapKey] == lineNextBefore
    and st.bus_route_seq == seqBefore
    and hasMLine and hasRingLine and hasSLine and not hasDeletedLine

  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  local loaded = KE.bus.loadRoutes()
  st = state_ref()
  local restartDeleteOk = loaded and next(st.bus_routes) ~= nil
    and st.bus_routes[linearId] == nil and st.bus_routes[ringId] ~= nil
    and st.bus_route_sigs[linearSig] == nil and st.bus_route_sigs[ringSig] ~= nil
    and st.bus_line_next[mapKey] == lineNextBefore
    and st.bus_route_seq == seqBefore

  local offers3 = submit_route(0, LINEAR)
  local newLinear = offers3[#offers3]
  st = state_ref()
  local nextAfterDeleteOk = newLinear ~= nil
    and newLinear.line_no == lineNextBefore
    and newLinear.line_id == seqBefore + 1
    and st.bus_routes[newLinear.line_id] ~= nil
    and st.bus_route_sigs[linearSig] == newLinear.line_id
    and st.bus_line_next[mapKey] == lineNextBefore + 1
    and st.bus_route_seq == newLinear.line_id

  local seqBeforeClear = st.bus_route_seq
  local lineNextBeforeClear = st.bus_line_next[mapKey]
  write_file(cmdPath, "BUS_ROUTES_CLEAR\n")
  ke_onTick()
  st = state_ref()
  local clearHasR, clearHasM, clearHasS = false, false, false
  for line in read_file(routesPath):gmatch("[^\n]+") do
    if line:sub(1, 2) == "r|" then clearHasR = true end
    if line:sub(1, 2) == "m|" then clearHasM = true end
    if line:sub(1, 2) == "s|"
      and tonumber(line:match("^s|(.+)$")) == seqBeforeClear then clearHasS = true end
  end
  local clearOk = next(st.bus_routes) == nil and next(st.bus_route_sigs) == nil
    and st.bus_line_next[mapKey] == lineNextBeforeClear
    and st.bus_route_seq == seqBeforeClear
    and not clearHasR and clearHasM and clearHasS

  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  local loaded2 = KE.bus.loadRoutes()
  st = state_ref()
  local restartClearOk = loaded2 and next(st.bus_routes) == nil
    and next(st.bus_route_sigs) == nil
    and st.bus_line_next[mapKey] == lineNextBeforeClear
    and st.bus_route_seq == seqBeforeClear
    and st.bus_missions[0] == nil
  start_bus(0, "bus", 20)
  local offers4 = submit_route(0, RING)
  local newRing = offers4[#offers4]
  st = state_ref()
  local nextAfterClearOk = newRing ~= nil
    and newRing.line_no == lineNextBeforeClear
    and newRing.line_id == seqBeforeClear + 1
    and st.bus_routes[newRing.line_id] ~= nil
    and st.bus_line_next[mapKey] == lineNextBeforeClear + 1
    and st.bus_route_seq == newRing.line_id
  report("bus_routes_delete_clear_commands_high_water",
    deleteOk and restartDeleteOk and nextAfterDeleteOk
      and clearOk and restartClearOk and nextAfterClearOk,
    "delete=" .. tostring(deleteOk) .. " restartDel=" .. tostring(restartDeleteOk)
      .. " nextDel=" .. tostring(nextAfterDeleteOk) .. " clear=" .. tostring(clearOk)
      .. " restartClear=" .. tostring(restartClearOk)
      .. " nextClear=" .. tostring(nextAfterClearOk))
end

do
  reset_state(true)
  local KE = ke_module()
  local mapKey = KE.bus.mapKey()
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local st = state_ref()
  local route = st.bus_routes[offers[1].line_id]
  local id, sig = route.id, route.signature
  local seqBefore = st.bus_route_seq
  local nextBefore = st.bus_line_next[mapKey]
  local realPersist = KE.bus.persistRoutes
  KE.bus.persistRoutes = function() return false end
  local delFail = KE.bus.deleteRoute(id)
  st = state_ref()
  local delRollbackOk = delFail == false and st.bus_routes[id] == route
    and st.bus_route_sigs[sig] ~= nil and KE.bus.sigIds(sig)[1] == id
    and st.bus_route_seq == seqBefore and st.bus_line_next[mapKey] == nextBefore
  local clearFail = KE.bus.clearRoutes()
  st = state_ref()
  local clearRollbackOk = clearFail == false and st.bus_routes[id] == route
    and st.bus_route_sigs[sig] ~= nil and KE.bus.sigIds(sig)[1] == id
    and st.bus_route_seq == seqBefore and st.bus_line_next[mapKey] == nextBefore
  KE.bus.persistRoutes = realPersist
  report("bus_routes_delete_clear_rollback",
    delRollbackOk and clearRollbackOk,
    "delete=" .. tostring(delRollbackOk) .. " clear=" .. tostring(clearRollbackOk))
end

do
  reset_state(true)
  local cmdPath = runtime .. "cmd.txt"
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  offers = submit_route(0, RING)
  local linearOffer, ringOffer = offers[1], offers[2]
  local m = state_ref().bus_missions[0]
  local attemptsBefore, acceptedBefore = m.route_attempts, m.routes_accepted
  events = {}
  write_file(cmdPath, "BUS_ROUTE_DELETE|" .. tostring(linearOffer.line_id) .. "\n")
  ke_onTick()
  local kept = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local afterDeleteOk = state_ref().bus_missions[0] == m
    and #(m.offers or {}) == 1
    and m.offers[1].offer_id == ringOffer.offer_id
    and #kept == 1 and kept[1].offer_id == ringOffer.offer_id
    and last_event_for(0, "bus_idle|") == nil
    and m.route_attempts == attemptsBefore and m.routes_accepted == acceptedBefore
  m.shift_trips, m.shift_total = 2, 345
  events = {}
  write_file(cmdPath, "BUS_ROUTES_CLEAR\n")
  ke_onTick()
  local empty = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local afterClearOk = state_ref().bus_missions[0] == nil
    and #(m.offers or {}) == 0
    and last_event_for(0, "bus_offers|") ~= nil and #empty == 0
    and last_event_for(0, "bus_idle|2|345") ~= nil

  reset_state(true)
  start_bus(0, "bus", 20)
  local only = submit_route(0, LINEAR)
  local onlyMission = state_ref().bus_missions[0]
  onlyMission.shift_trips, onlyMission.shift_total = 1, 222
  events = {}
  write_file(cmdPath, "BUS_ROUTE_DELETE|" .. tostring(only[1].line_id) .. "\n")
  ke_onTick()
  local singleOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local singleOk = state_ref().bus_missions[0] == nil
    and #(onlyMission.offers or {}) == 0
    and last_event_for(0, "bus_offers|") ~= nil and #singleOffers == 0
    and last_event_for(0, "bus_idle|1|222") ~= nil
  report("bus_prune_browsing_offers",
    afterDeleteOk and afterClearOk and singleOk,
    "delete=" .. tostring(afterDeleteOk) .. " clear=" .. tostring(afterClearOk)
      .. " single=" .. tostring(singleOk) .. " kept=" .. tostring(#kept)
      .. " empty=" .. tostring(#empty))
end

do
  local cmdPath = runtime .. "cmd.txt"
  local function make_result()
    reset_state(true)
    start_bus(0, "bus", 20)
    local offers = submit_route(0, LINEAR)
    events = {}
    local sp = accept_offer(0, offers, 1, 0)
    events = {}
    local res = complete_trip(0, sp, 21)
    local cont = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
    return sp, res, cont
  end
  local sp, res, cont = make_result()
  local m = state_ref().bus_missions[0]
  local resultTrip = m.result and m.result.trip_id
  events = {}
  write_file(cmdPath, "BUS_ROUTE_DELETE|" .. tostring(sp.line_id) .. "\n")
  ke_onTick()
  local deleteOk = cont ~= nil and m.continuation == nil
    and last_event_for(0, "bus_continuation|none") ~= nil
    and m.stage == "result" and m.result ~= nil
    and m.result.trip_id == resultTrip and m.result.reason == "completed"

  sp, res, cont = make_result()
  m = state_ref().bus_missions[0]
  events = {}
  write_file(cmdPath, "BUS_ROUTES_CLEAR\n")
  ke_onTick()
  local clearOk = cont ~= nil and m.continuation == nil
    and last_event_for(0, "bus_continuation|none") ~= nil
    and m.stage == "result" and m.result ~= nil
    and m.result.trip_id == res.trip_id and m.result.reason == "completed"

  sp, res, cont = make_result()
  m = state_ref().bus_missions[0]
  local meta = {}
  for line in read_file(routesPath):gmatch("[^\n]+") do
    if line:sub(1, 2) ~= "r|" then meta[#meta + 1] = line end
  end
  write_file(routesPath, table.concat(meta, "\n") .. "\n")
  events = {}
  write_file(cmdPath, "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  local reloadOk = cont ~= nil and m.continuation == nil
    and last_event_for(0, "bus_continuation|none") ~= nil
    and m.stage == "result" and m.result ~= nil
    and m.result.trip_id == res.trip_id and m.result.reason == "completed"
  report("bus_prune_continuations",
    deleteOk and clearOk and reloadOk,
    "delete=" .. tostring(deleteOk) .. " clear=" .. tostring(clearOk)
      .. " reload=" .. tostring(reloadOk))
end

do
  reset_state(true)
  local cmdPath = runtime .. "cmd.txt"
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local tripId = m.trip_id
  events = {}
  write_file(cmdPath, "BUS_ROUTE_DELETE|" .. tostring(sp.line_id) .. "\n")
  ke_onTick()
  local activeOk = m.stage == "active" and m.trip_id == tripId
    and m.phase == "to_stop" and last_event_for(0, "bus_result|") == nil
    and last_event_for(0, "bus_offers|") == nil
    and last_event_for(0, "bus_continuation|none") == nil
  local res = complete_trip(0, sp, 21)
  local finishOk = activeOk and res ~= nil and res.reason == "completed"
    and res.trip_id == tripId
  report("bus_prune_keeps_active_trip",
    activeOk and finishOk,
    "active=" .. tostring(activeOk) .. " finish=" .. tostring(finishOk)
      .. " reason=" .. tostring(res and res.reason))
end

do
  local KE = ke_module()
  local realPersist = KE.bus.persistRoutes
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  offers = submit_route(0, RING)
  local browseMission = state_ref().bus_missions[0]
  events = {}
  KE.bus.persistRoutes = function() return false end
  local delFail = KE.bus.deleteRoute(offers[1].line_id)
  local clearFail = KE.bus.clearRoutes()
  KE.bus.persistRoutes = realPersist
  local browseOk = delFail == false and clearFail == false
    and #(browseMission.offers or {}) == 2 and #events == 0
    and state_ref().bus_routes[offers[1].line_id] ~= nil

  reset_state(true)
  start_bus(0, "bus", 20)
  local resultOffers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, resultOffers, 1, 0)
  events = {}
  complete_trip(0, sp, 21)
  local resultMission = state_ref().bus_missions[0]
  local hadContinuation = resultMission.continuation ~= nil
  events = {}
  KE.bus.persistRoutes = function() return false end
  local delFail2 = KE.bus.deleteRoute(sp.line_id)
  local clearFail2 = KE.bus.clearRoutes()
  KE.bus.persistRoutes = realPersist
  local resultOk = hadContinuation and delFail2 == false and clearFail2 == false
    and resultMission.continuation ~= nil
    and resultMission.stage == "result" and #events == 0
  report("bus_prune_rollback_no_notifications",
    browseOk and resultOk,
    "browse=" .. tostring(browseOk) .. " result=" .. tostring(resultOk)
      .. " events=" .. tostring(#events))
end

do
  reset_state(true)
  local KE = ke_module()
  local mapKey = KE.bus.mapKey()
  local cmdPath = runtime .. "cmd.txt"
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local st = state_ref()
  local routeId = offers[1].line_id
  local sig = st.bus_routes[routeId].signature
  st.bus_line_next[mapKey] = 5
  st.bus_line_next["silent_map"] = 9
  st.bus_route_seq = 20
  write_file(cmdPath, "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  st = state_ref()
  local count = 0
  for _ in pairs(st.bus_routes) do count = count + 1 end
  local reloadOk = count == 1 and st.bus_routes[routeId] ~= nil
    and st.bus_route_sigs[sig] ~= nil
    and st.bus_line_next[mapKey] == 5
    and st.bus_line_next["silent_map"] == 9
    and st.bus_route_seq == 20
  local offers2 = submit_route(0, RING)
  local newOffer = offers2[#offers2]
  st = state_ref()
  local nextOk = newOffer ~= nil and newOffer.line_no == 5
    and newOffer.line_id == 21
    and st.bus_routes[21] ~= nil and st.bus_routes[21].line_no == 5
    and st.bus_line_next[mapKey] == 6
    and st.bus_line_next["silent_map"] == 9
    and st.bus_route_seq == 21
  report("bus_routes_reload_preserves_counters",
    reloadOk and nextOk,
    "reload=" .. tostring(reloadOk) .. " next=" .. tostring(nextOk)
      .. " seq=" .. tostring(st.bus_route_seq)
      .. " nextNo=" .. tostring(st.bus_line_next[mapKey]))
end

do
  reset_state(true)
  local KE = ke_module()
  local mapKey = KE.bus.mapKey()
  local cmdPath = runtime .. "cmd.txt"
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local routeId = offers[1].line_id
  local st = state_ref()
  st.bus_line_next[mapKey] = 7
  st.bus_line_next["other_map"] = 11
  st.bus_route_seq = 30
  write_file(cmdPath, "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  local hasM7, hasOther11, hasS30 = false, false, false
  for line in read_file(routesPath):gmatch("[^\n]+") do
    if line:sub(1, 2) == "m|" then
      local p = KE.mission.split(line)
      if p[2] == mapKey and tonumber(p[3]) == 7 then hasM7 = true end
      if p[2] == "other_map" and tonumber(p[3]) == 11 then hasOther11 = true end
    elseif line:sub(1, 2) == "s|" then
      if tonumber(line:match("^s|(.+)$")) == 30 then hasS30 = true end
    end
  end
  local fileOk = hasM7 and hasOther11 and hasS30

  st = state_ref()
  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  local realPersist = KE.bus.persistRoutes
  local persistCalled = false
  KE.bus.persistRoutes = function()
    persistCalled = true
    return false
  end
  local loaded = KE.bus.loadRoutes()
  KE.bus.persistRoutes = realPersist
  st = state_ref()
  local restartOk = loaded and not persistCalled
    and st.bus_line_next[mapKey] == 7
    and st.bus_line_next["other_map"] == 11
    and st.bus_route_seq == 30
    and st.bus_routes[routeId] ~= nil

  st.bus_line_next[mapKey] = 99
  st.bus_route_seq = 500
  KE.bus.persistRoutes = function() return false end
  local failLoad = KE.bus.loadRoutes()
  KE.bus.persistRoutes = realPersist
  st = state_ref()
  local failOk = failLoad == false
    and st.bus_line_next[mapKey] == 99
    and st.bus_line_next["other_map"] == 11
    and st.bus_route_seq == 500
    and st.bus_routes[routeId] ~= nil
  report("bus_routes_reload_persists_raised_counters",
    fileOk and restartOk and failOk,
    "file=" .. tostring(fileOk) .. " restart=" .. tostring(restartOk)
      .. " fail=" .. tostring(failOk))
end

do
  reset_state(true)
  local KE = ke_module()
  local cmdPath = runtime .. "cmd.txt"
  os.remove(ackPath)
  local function ack_lines()
    local out = {}
    for line in read_file(ackPath):gmatch("[^\n]+") do out[#out + 1] = line end
    return out
  end
  local function last_ack()
    local lines = ack_lines()
    return lines[#lines]
  end
  local function send_cmd(cmd)
    events = {}
    write_file(cmdPath, cmd .. "\n")
    ke_onTick()
  end
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  offers = submit_route(0, RING)
  local id1, id2 = offers[1].line_id, offers[2].line_id
  local offers3 = submit_route(0, shifted_linear(1000))
  local offer3 = offers3[#offers3]
  local id3 = offer3.line_id
  local st = state_ref()
  local sig1 = st.bus_routes[id1].signature
  local sig2 = st.bus_routes[id2].signature
  local sig3 = st.bus_routes[id3].signature
  events = {}
  write_file(cmdPath, "BUS_ROUTES_CLEAR|snap1|2\n")
  ke_onTick()
  st = state_ref()
  local remaining = 0
  for _ in pairs(st.bus_routes) do remaining = remaining + 1 end
  local m = st.bus_missions[0]
  local offersAfter = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local fileR = {}
  for line in read_file(routesPath):gmatch("[^\n]+") do
    local rid = tonumber(line:match("^r|([^|]+)"))
    if rid then fileR[#fileR + 1] = rid end
  end
  local snapshotOk = id1 <= 2 and id2 <= 2 and id3 > 2
    and remaining == 1 and st.bus_routes[id3] ~= nil
    and st.bus_routes[id1] == nil and st.bus_routes[id2] == nil
    and st.bus_route_sigs[sig3] ~= nil and st.bus_route_sigs[sig1] == nil
    and st.bus_route_sigs[sig2] == nil
    and m ~= nil and #(m.offers or {}) == 1
    and m.offers[1].offer_id == offer3.offer_id
    and #offersAfter == 1 and offersAfter[1].offer_id == offer3.offer_id
    and #fileR == 1 and fileR[1] == id3
    and last_ack() == "snap1|ok|2"

  send_cmd("BUS_ROUTE_DELETE|9999|miss1")
  local missAck = last_ack() == "miss1|missing|0"
  send_cmd("BUS_ROUTE_DELETE|abc|bad1")
  local badAck = last_ack() == "bad1|missing|0"
  send_cmd("BUS_ROUTE_DELETE|1|mal1|extra")
  local malAck = last_ack() == "mal1|error|0"
  send_cmd("BUS_ROUTES_CLEAR|mal2|oops")
  local clearMalAck = last_ack() == "mal2|error|0"
  send_cmd("BUS_ROUTES_CLEAR|mal3")
  local clearMissingAck = last_ack() == "mal3|error|0"
  local routesStill = state_ref().bus_routes[id3] ~= nil
  send_cmd("BUS_ROUTE_DELETE|" .. tostring(id3) .. "|del1")
  local delAck = last_ack() == "del1|ok|1"
  local delClears = next(state_ref().bus_routes) == nil
    and state_ref().bus_missions[0] == nil
    and last_event_for(0, "bus_idle|") ~= nil

  reset_state(true)
  os.remove(ackPath)
  start_bus(0, "bus", 20)
  local lo = submit_route(0, LINEAR)
  send_cmd("BUS_ROUTE_DELETE|" .. tostring(lo[1].line_id))
  local legacyDel = next(state_ref().bus_routes) == nil
    and read_file(ackPath) == ""
  start_bus(0, "bus", 20)
  submit_route(0, RING)
  send_cmd("BUS_ROUTES_CLEAR")
  local legacyClear = next(state_ref().bus_routes) == nil
    and state_ref().bus_missions[0] == nil
    and read_file(ackPath) == ""
  report("bus_routes_ack_snapshot_clear",
    snapshotOk and missAck and badAck and malAck and clearMalAck
      and clearMissingAck and routesStill and delAck and delClears
      and legacyDel and legacyClear,
    "snap=" .. tostring(snapshotOk) .. " miss=" .. tostring(missAck)
      .. " bad=" .. tostring(badAck) .. " mal=" .. tostring(malAck)
      .. " clearMal=" .. tostring(clearMalAck)
      .. " clearMissing=" .. tostring(clearMissingAck)
      .. " del=" .. tostring(delAck) .. " delClears=" .. tostring(delClears)
      .. " legacyDel=" .. tostring(legacyDel)
      .. " legacyClear=" .. tostring(legacyClear))
end

do
  reset_state(true)
  local KE = ke_module()
  os.remove(ackPath)
  local function ack_lines()
    local out = {}
    for line in read_file(ackPath):gmatch("[^\n]+") do out[#out + 1] = line end
    return out
  end
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local m = state_ref().bus_missions[0]
  local realPersist = KE.bus.persistRoutes
  events = {}
  KE.bus.persistRoutes = function() return false end
  local failDel = KE.bus.deleteRoute(offers[1].line_id, "rbDel")
  local failClear = KE.bus.clearRoutes(1, "rbClr")
  KE.bus.persistRoutes = realPersist
  local lines = ack_lines()
  local rollbackOk = failDel == false and failClear == false
    and state_ref().bus_routes[offers[1].line_id] ~= nil
    and m ~= nil and #(m.offers or {}) == 1
    and #events == 0
    and lines[1] == "rbDel|error|0" and lines[2] == "rbClr|error|0"

  os.remove(ackPath)
  for i = 1, 25 do KE.bus.writeAck("cap" .. tostring(i), "ok", i) end
  lines = ack_lines()
  local capOk = #lines == 20 and lines[1] == "cap6|ok|6"
    and lines[20] == "cap25|ok|25"
  KE.bus.writeAck("bad req!", "ok", 1)
  KE.bus.writeAck("", "ok", 1)
  KE.bus.writeAck(string.rep("a", 33), "ok", 1)
  local lines2 = ack_lines()
  local invalidOk = #lines2 == 20 and lines2[20] == "cap25|ok|25"
  report("bus_routes_ack_errors_and_limits",
    rollbackOk and capOk and invalidOk,
    "rollback=" .. tostring(rollbackOk) .. " cap=" .. tostring(capOk)
      .. " invalid=" .. tostring(invalidOk))
end

do
  reset_state(true)
  local KE = ke_module()
  os.remove(ackPath)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  offers = submit_route(0, RING)
  local id1 = offers[1].line_id
  local realWriteAckFile = KE.bus.writeAckFile
  KE.bus.writeAckFile = function() return false end
  local delOk = KE.bus.deleteRoute(id1, "pDel")
  local clrOk = KE.bus.clearRoutes(nil, "pClr")
  local pending = state_ref().bus_pending_acks or {}
  local routesFileAfter = read_file(routesPath)
  local pendingOk = delOk == true and clrOk == true
    and next(state_ref().bus_routes) == nil
    and routesFileAfter:sub(1, 2) == "m|"
    and routesFileAfter:find("\nr|", 1, true) == nil
    and read_file(ackPath) == ""
    and #pending == 2
    and pending[1] == "pDel|ok|1" and pending[2] == "pClr|ok|1"
  KE.bus.writeAckFile = realWriteAckFile
  KE.bus.tick()
  local pendingAfter = state_ref().bus_pending_acks or {}
  local lines = {}
  for line in read_file(ackPath):gmatch("[^\n]+") do lines[#lines + 1] = line end
  local flushedOk = #pendingAfter == 0 and #lines == 2
    and lines[1] == "pDel|ok|1" and lines[2] == "pClr|ok|1"
  local writeCalls = 0
  local savedWrite = KE.bus.writeAckFile
  KE.bus.writeAckFile = function(content)
    writeCalls = writeCalls + 1
    return savedWrite(content)
  end
  local emptyFlush = KE.bus.flushAcks()
  KE.bus.writeAckFile = savedWrite
  local emptyOk = emptyFlush == true and writeCalls == 0
  report("bus_routes_ack_pending_retry",
    pendingOk and flushedOk and emptyOk,
    "pending=" .. tostring(pendingOk) .. " flushed=" .. tostring(flushedOk)
      .. " empty=" .. tostring(emptyOk))
end

-- =====================================================================
-- 12. SECURITY/ROBUSTNESS FINDINGS: VALIDATION, LIMITS, TIMERS, LOAD, DEDUPE
-- =====================================================================
do
  reset_state(true)
  start_bus(0, "bus", 20)
  local function rejects(payload)
    advance(1)
    events = {}
    ke_onBusRoute(0, payload)
    local p = split_payload(last_event_for(0, "bus_error|"))
    return p[1] == "bus_error" and p[2] == "route_invalid"
      and state_ref().bus_missions[0] ~= nil
  end
  local fake = linear_payload(
    stopRec(100, 200, 5, "s", 0, "A") .. ";" .. stopRec(600, 200, 5, "f", 100, "B"),
    nil, 100, 30)
  local tooLong = linear_payload(
    stopRec(0, 0, 5, "s", 0, "A") .. ";" .. stopRec(60000, 0, 5, "f", 60000, "B"),
    nil, 60000, 2000)
  local approxBad = linear_payload(
    stopRec(100, 200, 5, "s", 0, "A") .. ";" .. stopRec(600, 200, 5, "f", 460, "B"),
    nil, 460, 60, 1)
  local dup = linear_payload(
    stopRec(100, 200, 5, "s", 0, "A") .. ";" .. stopRec(150, 200, 5, "f", 50, "B"),
    nil, 50, 20)
  local tooManyStops = {}
  for i = 0, 6 do
    local flags = "m"
    if i == 0 then flags = "s" elseif i == 6 then flags = "f" end
    tooManyStops[#tooManyStops + 1] = stopRec(100 + i * 200, 200, 5, flags,
      i == 0 and 0 or 200, "S" .. i)
  end
  local tooMany = linear_payload(table.concat(tooManyStops, ";"), nil, 1200, 100)
  local ringFewStops = table.concat({
    stopRec(2000, 2000, 5, "s", 0, "A"),
    stopRec(2600, 2000, 5, "m", 600, "B"),
    stopRec(2000, 2000, 5, "f", 600, "A"),
  }, ";")
  local ringFew = table.concat({"ring", "0", "A", "1200", "100", ringFewStops,
    "B", "1200", "100", ringFewStops}, "|")
  local etaBad = linear_payload(LINEAR.stopsA, LINEAR.stopsB, 1700, 5, 0)
  local legHuge = linear_payload(
    stopRec(100, 200, 5, "s", 0, "A") .. ";" .. stopRec(600, 200, 5, "f", 3000, "B"),
    nil, 3000, 200)
  local fakeOk = rejects(fake)
  local farOk = rejects(tooLong)
  local approxOk = rejects(approxBad)
  local dupOk = rejects(dup)
  local manyOk = rejects(tooMany)
  local ringOk = rejects(ringFew)
  local etaOk = rejects(etaBad)
  local legOk = rejects(legHuge)
  local routeCount = 0
  for _ in pairs(state_ref().bus_routes) do routeCount = routeCount + 1 end
  report("bus_route_geometry_rejects_fake_far_long_approx_dup",
    fakeOk and farOk and approxOk and dupOk and manyOk and ringOk and etaOk and legOk
      and routeCount == 0,
    "fake=" .. tostring(fakeOk) .. " far=" .. tostring(farOk)
      .. " approx=" .. tostring(approxOk) .. " dup=" .. tostring(dupOk)
      .. " many=" .. tostring(manyOk) .. " ring=" .. tostring(ringOk)
      .. " eta=" .. tostring(etaOk) .. " leg=" .. tostring(legOk)
      .. " routes=" .. tostring(routeCount))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local long30 = {
    kind = "linear", approx = 0,
    dirA = "Long-Out", distA = 30000, etaA = 1500,
    stopsA = table.concat({
      stopRec(0, 0, 5, "s", 0, "Start"),
      stopRec(10000, 0, 5, "m", 10000, "Mid1"),
      stopRec(20000, 0, 5, "m", 10000, "Mid2"),
      stopRec(30000, 0, 5, "f", 10000, "End"),
    }, ";"),
    dirB = "Long-Back", distB = 30000, etaB = 1500,
    stopsB = table.concat({
      stopRec(30000, 0, 5, "s", 0, "End"),
      stopRec(20000, 0, 5, "m", 10000, "Mid2"),
      stopRec(10000, 0, 5, "m", 10000, "Mid1"),
      stopRec(0, 0, 5, "f", 10000, "Start"),
    }, ";"),
  }
  local offers = submit_route(0, long30)
  local o = offers[1]
  local etaLo = math.max(30, math.ceil(30000 / 40))
  local etaHi = math.min(14400, math.ceil(30000 / 3) + 30)
  report("bus_route_long_30km_default_accepted",
    #offers == 1 and o ~= nil and o.distance == 30000 and o.eta == 1500
      and o.eta >= etaLo and o.eta <= etaHi
      and o.stops_total == 4 and o.kind == "linear" and o.terminal == "End",
    "offers=" .. tostring(#offers) .. " dist=" .. tostring(o and o.distance)
      .. " eta=" .. tostring(o and o.eta) .. " range=" .. tostring(etaLo) .. ".." .. tostring(etaHi))
end

do
  reset_state(true)
  write_file(configPath, "bus_route_max_km=100\n")
  local KE = ke_module()
  KE.mission.loadConfig()
  start_bus(0, "bus", 20)
  local req = split_payload(last_event_for(0, "bus_request|"))
  local long90 = {
    kind = "linear", approx = 0,
    dirA = "Long-Out", distA = 90000, etaA = 5000,
    stopsA = table.concat({
      stopRec(0, 0, 5, "s", 0, "Start"),
      stopRec(30000, 0, 5, "m", 30000, "Mid1"),
      stopRec(60000, 0, 5, "m", 30000, "Mid2"),
      stopRec(90000, 0, 5, "f", 30000, "End"),
    }, ";"),
    dirB = "Long-Back", distB = 90000, etaB = 5000,
    stopsB = table.concat({
      stopRec(90000, 0, 5, "s", 0, "End"),
      stopRec(60000, 0, 5, "m", 30000, "Mid2"),
      stopRec(30000, 0, 5, "m", 30000, "Mid1"),
      stopRec(0, 0, 5, "f", 30000, "Start"),
    }, ";"),
  }
  local offers = submit_route(0, long90)
  local o = offers[1]
  local etaLo = math.max(30, math.ceil(90000 / 40))
  local etaHi = math.min(14400, math.ceil(90000 / 3) + 30)
  report("bus_route_max_km_100_allows_90km",
    req[4] == "100000" and req[5] ~= nil and req[5] ~= ""
      and #offers == 1 and o ~= nil
      and o.distance == 90000 and o.eta == 5000
      and o.eta >= etaLo and o.eta <= etaHi and o.stops_total == 4,
    "maxDist=" .. tostring(req[4]) .. " offers=" .. tostring(#offers)
      .. " dist=" .. tostring(o and o.distance) .. " eta=" .. tostring(o and o.eta))
end

do
  reset_state(true)
  write_file(configPath, "bus_route_max_km=100\n")
  local KE = ke_module()
  KE.mission.loadConfig()
  local cmdPath = runtime .. "cmd.txt"
  start_bus(0, "bus", 20)
  local longPersist = {
    kind = "linear", approx = 0,
    dirA = "Long-Persist", distA = 90000, etaA = 5000,
    stopsA = table.concat({
      stopRec(0, 0, 5, "s", 0, "Start"),
      stopRec(60000, 0, 5, "m", 60000, "Mid"),
      stopRec(90000, 0, 5, "f", 30000, "End"),
    }, ";"),
    dirB = "Long-Persist-Back", distB = 90000, etaB = 5000,
    stopsB = table.concat({
      stopRec(90000, 0, 5, "s", 0, "End"),
      stopRec(60000, 0, 5, "m", 30000, "Mid"),
      stopRec(0, 0, 5, "f", 60000, "Start"),
    }, ";"),
  }
  local offers = submit_route(0, longPersist)
  local routeId = offers[1] and offers[1].line_id
  local persisted = KE.bus.persistRoutes()
  local fileText = read_file(routesPath)
  local st = state_ref()
  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  local loaded = KE.bus.loadRoutes()
  st = state_ref()
  local loadedRoute = routeId and st.bus_routes[routeId]
  local dA = loadedRoute and loadedRoute.directions and loadedRoute.directions[1]
  local dB = loadedRoute and loadedRoute.directions and loadedRoute.directions[2]
  local directOk = persisted and loaded and loadedRoute ~= nil
    and dA ~= nil and dB ~= nil
    and dA.distance == 90000 and dA.eta == 5000
    and dB.distance == 90000 and dB.eta == 5000
    and #dA.stops == 3 and dA.stops[2].leg_m == 60000 and dA.stops[3].leg_m == 30000
    and #dB.stops == 3 and dB.stops[2].leg_m == 30000 and dB.stops[3].leg_m == 60000
    and fileText:find("r|", 1, true) ~= nil

  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  write_file(cmdPath, "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  st = state_ref()
  local reloaded = routeId and st.bus_routes[routeId]
  local rA = reloaded and reloaded.directions and reloaded.directions[1]
  local cmdOk = reloaded ~= nil and rA ~= nil
    and rA.distance == 90000 and rA.eta == 5000
    and rA.stops[2].leg_m == 60000 and rA.stops[3].leg_m == 30000
  report("bus_route_long_persists_and_reloads",
    directOk and cmdOk,
    "persist=" .. tostring(persisted) .. " load=" .. tostring(loaded)
      .. " dist=" .. tostring(dA and dA.distance) .. " eta=" .. tostring(dA and dA.eta)
      .. " leg=" .. tostring(dA and dA.stops and dA.stops[2] and dA.stops[2].leg_m)
      .. " cmd=" .. tostring(cmdOk))
  write_file(configPath, "")
  KE.mission.loadConfig()
end

do
  reset_state(true)
  write_file(configPath, "bus_route_max_km=100\n")
  local KE = ke_module()
  KE.mission.loadConfig()
  start_bus(0, "bus", 20)
  local function long100(eta)
    return {
      kind = "linear", approx = 0,
      dirA = "Max-Out", distA = 100000, etaA = eta,
      stopsA = table.concat({
        stopRec(0, 0, 5, "s", 0, "Start"),
        stopRec(50000, 0, 5, "m", 50000, "Mid"),
        stopRec(100000, 0, 5, "f", 50000, "End"),
      }, ";"),
      dirB = "Max-Back", distB = 100000, etaB = eta,
      stopsB = table.concat({
        stopRec(100000, 0, 5, "s", 0, "End"),
        stopRec(50000, 0, 5, "m", 50000, "Mid"),
        stopRec(0, 0, 5, "f", 50000, "Start"),
      }, ";"),
    }
  end
  local offersAtCap = submit_route(0, long100(14400))
  local capOk = #offersAtCap == 1 and offersAtCap[1] ~= nil
    and offersAtCap[1].distance == 100000 and offersAtCap[1].eta == 14400
  advance(1)
  events = {}
  ke_onBusRoute(0, route_payload(long100(14401)))
  local p = bus_error_parts(0)
  local overOk = p[1] == "bus_error" and p[2] == "route_invalid"
    and tostring(p[3]):find("eta_range", 1, true) ~= nil
  report("bus_route_eta_14400_boundary_and_above_rejected",
    capOk and overOk,
    "cap=" .. tostring(capOk) .. " err=" .. table.concat(p, ","))
  write_file(configPath, "")
  KE.mission.loadConfig()
end

-- Accepted route bounds must survive persist and reload.
do
  local KE = ke_module()
  local function setupMax100()
    reset_state(true)
    write_file(configPath, "bus_route_max_km=100\n")
    KE.mission.loadConfig()
    set_vehicle(0, 0, 0, 5)
    start_bus(0, "bus", 20)
  end
  local shortStopsA = stopRec(0, 0, 5, "s", 0, "A") .. ";" .. stopRec(100, 0, 5, "f", 100, "B")
  local shortStopsB = stopRec(100, 0, 5, "s", 0, "B") .. ";" .. stopRec(0, 0, 5, "f", 100, "A")
  local function shortRoute(eta, dist)
    return {
      kind = "linear", approx = 0,
      dirA = "Short-Out", distA = dist, etaA = eta, stopsA = shortStopsA,
      dirB = "Short-Back", distB = dist, etaB = eta, stopsB = shortStopsB,
    }
  end
  setupMax100()
  local offersShort = submit_route(0, shortRoute(30, 100))
  local oShort = offersShort[1]
  local routeShortId = oShort and oShort.line_id
  local st = state_ref()
  local persistedShort = KE.bus.persistRoutes()
  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  local loadedShort = KE.bus.loadRoutes()
  local loadedShortRoute = routeShortId and st.bus_routes[routeShortId]
  local dShort = loadedShortRoute and loadedShortRoute.directions and loadedShortRoute.directions[1]
  local shortRoundtrip = #offersShort == 1 and oShort ~= nil and oShort.distance == 100
    and oShort.eta == 30 and persistedShort and loadedShort and loadedShortRoute ~= nil
    and dShort ~= nil and dShort.distance == 100 and dShort.eta == 30
    and dShort.stops[1].leg_m == 0 and dShort.stops[2].leg_m == 100

  setupMax100()
  advance(1)
  events = {}
  ke_onBusRoute(0, route_payload(shortRoute(30, 99)))
  local pShort = bus_error_parts(0)
  local shortRejected = pShort[1] == "bus_error" and pShort[2] == "route_invalid"
    and tostring(pShort[3]):find("distance", 1, true) ~= nil
    and state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].routes_accepted == 0

  setupMax100()
  local overStopsA = stopRec(0, 0, 5, "s", 0, "A") .. ";" .. stopRec(50000, 0, 5, "f", 100000.5, "B")
  local overStopsB = stopRec(50000, 0, 5, "s", 0, "B") .. ";" .. stopRec(0, 0, 5, "f", 100000.5, "A")
  local overRoute = {
    kind = "linear", approx = 0,
    dirA = "Over-Out", distA = 100000, etaA = 3000, stopsA = overStopsA,
    dirB = "Over-Back", distB = 100000, etaB = 3000, stopsB = overStopsB,
  }
  advance(1)
  events = {}
  ke_onBusRoute(0, route_payload(overRoute))
  local pOver = bus_error_parts(0)
  local overRejected = pOver[1] == "bus_error" and pOver[2] == "route_invalid"
    and tostring(pOver[3]):find("legs", 1, true) ~= nil
    and state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].routes_accepted == 0

  setupMax100()
  local maxStopsA = table.concat({
    stopRec(0, 0, 5, "s", 0, "Start"),
    stopRec(50000, 0, 5, "m", 50000, "Mid"),
    stopRec(100000, 0, 5, "f", 50000, "End"),
  }, ";")
  local maxStopsB = table.concat({
    stopRec(100000, 0, 5, "s", 0, "End"),
    stopRec(50000, 0, 5, "m", 50000, "Mid"),
    stopRec(0, 0, 5, "f", 50000, "Start"),
  }, ";")
  local maxRoute = {
    kind = "linear", approx = 0,
    dirA = "Max-Out", distA = 100000, etaA = 3000, stopsA = maxStopsA,
    dirB = "Max-Back", distB = 100000, etaB = 3000, stopsB = maxStopsB,
  }
  local offersMax = submit_route(0, maxRoute)
  local oMax = offersMax[1]
  local routeMaxId = oMax and oMax.line_id
  local persistedMax = KE.bus.persistRoutes()
  st = state_ref()
  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  local loadedMax = KE.bus.loadRoutes()
  local loadedMaxRoute = routeMaxId and st.bus_routes[routeMaxId]
  local dMax = loadedMaxRoute and loadedMaxRoute.directions and loadedMaxRoute.directions[1]
  local maxRoundtrip = #offersMax == 1 and oMax ~= nil and oMax.distance == 100000
    and oMax.eta == 3000 and persistedMax and loadedMax and loadedMaxRoute ~= nil
    and dMax ~= nil and dMax.distance == 100000 and dMax.eta == 3000
    and dMax.stops[1].leg_m == 0 and dMax.stops[2].leg_m == 50000
    and dMax.stops[3].leg_m == 50000
  report("bus_route_boundaries_min_max_roundtrip",
    shortRoundtrip and shortRejected and overRejected and maxRoundtrip,
    "short=" .. tostring(shortRoundtrip) .. " shortRej=" .. tostring(shortRejected)
      .. " overRej=" .. tostring(overRejected)
      .. " max=" .. tostring(maxRoundtrip)
      .. " shortErr=" .. tostring(pShort[3]) .. " overErr=" .. tostring(pOver[3]))
  write_file(configPath, "")
  KE.mission.loadConfig()
end

-- Lowering the route limit refreshes a reused route and rejects stale data.
do
  local KE = ke_module()
  local function old90()
    return {
      kind = "linear", approx = 0,
      dirA = "Old-Out", distA = 90000, etaA = 3000,
      stopsA = table.concat({
        stopRec(0, 0, 5, "s", 0, "A"),
        stopRec(30000, 0, 5, "f", 90000, "B"),
      }, ";"),
      dirB = "Old-Back", distB = 90000, etaB = 3000,
      stopsB = table.concat({
        stopRec(30000, 0, 5, "s", 0, "B"),
        stopRec(0, 0, 5, "f", 90000, "A"),
      }, ";"),
    }
  end
  local function new30()
    return {
      kind = "linear", approx = 0,
      dirA = "New-Out", distA = 30000, etaA = 1000,
      stopsA = table.concat({
        stopRec(0, 0, 5, "s", 0, "A"),
        stopRec(30000, 0, 5, "f", 30000, "B"),
      }, ";"),
      dirB = "New-Back", distB = 30000, etaB = 1000,
      stopsB = table.concat({
        stopRec(30000, 0, 5, "s", 0, "B"),
        stopRec(0, 0, 5, "f", 30000, "A"),
      }, ";"),
    }
  end
  reset_state(true)
  write_file(configPath, "bus_route_max_km=100\n")
  KE.mission.loadConfig()
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offersOld = submit_route(0, old90())
  local oldOffer = offersOld[1]
  local st = state_ref()
  local routeId = oldOffer and oldOffer.line_id
  local lineNo = oldOffer and oldOffer.line_no
  local okOld = oldOffer ~= nil and oldOffer.distance == 90000

  write_file(configPath, "bus_route_max_km=50\n")
  KE.mission.loadConfig()
  events = {}
  ke_onBusAccept(0, oldOffer.offer_id .. "|0")
  local accErr = bus_error_parts(0)
  local oldAcceptRejected = accErr[1] == "bus_error" and accErr[2] == "offer_invalid"
    and accErr[3] == "limit"
    and last_event_for(0, "bus_start|") == nil
    and st.bus_missions[0] == nil
    and last_event_for(0, "bus_idle|0|0") ~= nil
    and #parse_bus_offers(last_event_for(0, "bus_offers|")) == 0

  events = {}
  start_bus(0, "bus", 20)
  local offersNew = submit_route(0, new30())
  local newOffer = offersNew[1]
  local routeAfter = routeId and st.bus_routes[routeId]
  local dNew = routeAfter and routeAfter.directions and routeAfter.directions[1]
  local reusedUpdated = newOffer ~= nil and newOffer.line_id == routeId
    and newOffer.line_no == lineNo and newOffer.distance == 30000
    and newOffer.eta == 1000
    and routeAfter ~= nil and routeAfter.uses == 2
    and dNew ~= nil and dNew.distance == 30000
    and routeAfter.directions[2].distance == 30000
    and dNew.stops[2].leg_m == 30000
  events = {}
  local spNew = accept_offer(0, offersNew, 1, 0)
  local newWorks = reusedUpdated and spNew ~= nil and spNew.distance == 30000
    and st.bus_missions[0] ~= nil and st.bus_missions[0].stage == "active"
  local fileText = read_file(routesPath)
  newWorks = newWorks and fileText:find("30000.0", 1, true) ~= nil
  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  local reloaded = KE.bus.loadRoutes()
  local reloadedRoute = routeId and st.bus_routes[routeId]
  newWorks = newWorks and reloaded and reloadedRoute ~= nil
    and reloadedRoute.directions[1].distance == 30000

  report("bus_route_reuse_refreshes_under_lower_limit",
    okOld and oldAcceptRejected and newWorks,
    "old=" .. tostring(okOld) .. " acceptRej=" .. tostring(oldAcceptRejected)
      .. " new=" .. tostring(newWorks) .. " err=" .. table.concat(accErr, ","))
  write_file(configPath, "")
  KE.mission.loadConfig()
end

-- Old 90 km continuation is rejected after the current limit drops to 50 km.
do
  local KE = ke_module()
  local function old90()
    return {
      kind = "linear", approx = 0,
      dirA = "Old-Out", distA = 90000, etaA = 3000,
      stopsA = table.concat({
        stopRec(0, 0, 5, "s", 0, "A"),
        stopRec(30000, 0, 5, "f", 90000, "B"),
      }, ";"),
      dirB = "Old-Back", distB = 90000, etaB = 3000,
      stopsB = table.concat({
        stopRec(30000, 0, 5, "s", 0, "B"),
        stopRec(0, 0, 5, "f", 90000, "A"),
      }, ";"),
    }
  end
  reset_state(true)
  write_file(configPath, "bus_route_max_km=100\n")
  KE.mission.loadConfig()
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, old90())
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  local res = complete_trip(0, sp, 21)
  local cont = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  local oldContOk = res ~= nil and res.reason == "completed"
    and cont ~= nil and cont.distance == 90000 and cont.dir == 1
  write_file(configPath, "bus_route_max_km=50\n")
  KE.mission.loadConfig()
  local m = state_ref().bus_missions[0]
  events = {}
  ke_onBusContinue(0, cont.offer_id)
  local err = bus_error_parts(0)
  local oldContinueRejected = err[1] == "bus_error" and err[2] == "continuation_invalid"
    and err[3] == "limit"
    and last_event_for(0, "bus_start|") == nil
    and last_event_for(0, "bus_continuation|none") ~= nil
    and m ~= nil and m.stage == "result" and m.continuation == nil

  -- Finishing under the lower limit must not offer the stale reverse direction.
  reset_state(true)
  write_file(configPath, "bus_route_max_km=100\n")
  KE.mission.loadConfig()
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers2 = submit_route(0, old90())
  events = {}
  local sp2 = accept_offer(0, offers2, 1, 0)
  write_file(configPath, "bus_route_max_km=50\n")
  KE.mission.loadConfig()
  events = {}
  local res2 = complete_trip(0, sp2, 21)
  local m2 = state_ref().bus_missions[0]
  local noContinuation = res2 ~= nil and res2.reason == "completed"
    and m2 ~= nil and m2.continuation == nil
    and last_event_for(0, "bus_continuation|none") ~= nil

  report("bus_route_lower_limit_blocks_old_continuation",
    oldContOk and oldContinueRejected and noContinuation,
    "oldCont=" .. tostring(oldContOk) .. " rejected=" .. tostring(oldContinueRejected)
      .. " noCont=" .. tostring(noContinuation) .. " err=" .. table.concat(err, ","))
  write_file(configPath, "")
  KE.mission.loadConfig()
end

-- New routes require ETA >= 30; legacy stored rows with ETA 10 still load.
do
  local KE = ke_module()
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local function r100(eta)
    return {
      kind = "linear", approx = 0,
      dirA = "Min", distA = 100, etaA = eta,
      stopsA = stopRec(0, 0, 5, "s", 0, "A") .. ";" .. stopRec(100, 0, 5, "f", 100, "B"),
      dirB = "MinBack", distB = 100, etaB = eta,
      stopsB = stopRec(100, 0, 5, "s", 0, "B") .. ";" .. stopRec(0, 0, 5, "f", 100, "A"),
    }
  end
  events = {}
  ke_onBusRoute(0, route_payload(r100(10)))
  local p10 = bus_error_parts(0)
  local eta10Rejected = p10[1] == "bus_error" and p10[2] == "route_invalid"
    and tostring(p10[3]):find("eta_range", 1, true) ~= nil
  events = {}
  ke_onBusRoute(0, route_payload(r100(29)))
  local p29 = bus_error_parts(0)
  local eta29Rejected = p29[1] == "bus_error" and p29[2] == "route_invalid"
    and tostring(p29[3]):find("eta_range", 1, true) ~= nil
  events = {}
  local offers = submit_route(0, r100(30))
  local o = offers[1]
  local eta30Ok = #offers == 1 and o ~= nil and o.eta == 30 and o.distance == 100

  reset_state(true)
  local stopsA = "0.0,0.0,5.0,s,0.0,A;100.0,0.0,5.0,f,100.0,B"
  local stopsB = "100.0,0.0,5.0,s,0.0,B;0.0,0.0,5.0,f,100.0,A"
  write_file(routesPath, "s|1\nm|legacy-map|2\n"
    .. "r|1|legacy-map|1|linear|legacy-sig|0|1000|1|Old-Out|100.0|10|"
    .. stopsA .. "|Old-Back|100.0|10|" .. stopsB .. "\n")
  local st = state_ref()
  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  st.bus_route_version_seq = 0
  local loadedNew = KE.bus.loadRoutes()
  local coldRoute = st.bus_routes[1]
  local coldLegacyOk = loadedNew and coldRoute ~= nil
    and coldRoute.directions[1].eta == 10
    and coldRoute.directions[2].eta == 10
    and coldRoute.directions[1].stops[1].leg_m == 0
  local legacyStopsA = {
    { x = 0, y = 0, z = 5, flags = "s", leg_m = 0, label = "A" },
    { x = 100, y = 0, z = 5, flags = "f", leg_m = 100, label = "B" },
  }
  local legacyStopsB = {
    { x = 100, y = 0, z = 5, flags = "s", leg_m = 0, label = "B" },
    { x = 0, y = 0, z = 5, flags = "f", leg_m = 100, label = "A" },
  }
  st.bus_routes[1] = {
    id = 1, map_key = "legacy-map", line_no = 1, kind = "linear",
    signature = "legacy-sig", approx = 0, created_at = 1000, uses = 1, version = 3,
    directions = {
      { dir = "Old-Out", distance = 100, eta = 10, stops = legacyStopsA },
      { dir = "Old-Back", distance = 100, eta = 10, stops = legacyStopsB },
    },
  }
  st.bus_route_sigs["legacy-sig"] = 1
  st.bus_line_next["legacy-map"] = 2
  st.bus_route_seq = 1
  local loaded = KE.bus.loadRoutes()
  local oldRoute = st.bus_routes[1]
  local legacyEtaOk = loaded and oldRoute ~= nil
    and oldRoute.version == 3
    and oldRoute.directions[1].eta == 10
    and oldRoute.directions[2].eta == 10
    and oldRoute.directions[1].stops[1].leg_m == 0
  report("bus_route_eta_min_30_new_load_legacy_10",
    eta10Rejected and eta29Rejected and eta30Ok and coldLegacyOk and legacyEtaOk,
    "eta10=" .. tostring(eta10Rejected) .. " eta29=" .. tostring(eta29Rejected)
      .. " eta30=" .. tostring(eta30Ok) .. " coldLegacy=" .. tostring(coldLegacyOk)
      .. " legacy=" .. tostring(legacyEtaOk)
      .. " e10=" .. tostring(p10[3]) .. " e29=" .. tostring(p29[3]))
  write_file(configPath, "")
  KE.mission.loadConfig()
end

-- Stale bus search ids must not affect a newer browsing session.
do
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local st = state_ref()
  local m1 = st.bus_missions[0]
  local req1 = split_payload(last_event_for(0, "bus_request|"))
  local sid1 = m1 and m1.search_id
  local startSidOk = sid1 ~= nil and sid1 ~= "" and req1[5] == sid1

  events = {}
  start_bus(0, "bus", 20)
  local m1b = st.bus_missions[0]
  local dupReq = split_payload(last_event_for(0, "bus_request|"))
  local dupSid = m1b and m1b.search_id
  local dupSidOk = m1b ~= nil and m1b ~= m1 and dupSid ~= sid1
    and dupReq[5] == dupSid

  events = {}
  ke_onBusHello(0, "1")
  local helloReq = split_payload(last_event_for(0, "bus_request|"))
  local helloSidOk = helloReq[5] == dupSid

  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local taxiBrowsing = st.missions[0] ~= nil and st.missions[0].stage == "browsing"
  events = {}
  start_bus(0, "bus", 20)
  local m2 = st.bus_missions[0]
  local sid2 = m2 and m2.search_id
  local freshSidOk = taxiBrowsing and m2 ~= nil and m2 ~= m1b
    and sid2 ~= nil and sid2 ~= "" and sid2 ~= sid1 and sid2 ~= dupSid
  events = {}
  ke_onBusHello(0, "1")
  local hello2 = split_payload(last_event_for(0, "bus_request|"))
  local hello2Ok = hello2[5] == sid2

  events = {}; sent = {}
  ke_onBusRoute(0, route_payload(LINEAR) .. "|" .. tostring(sid1))
  local staleRouteIgnored = #events == 0 and #sent == 0
    and m2.route_attempts == 0 and #(m2.offers or {}) == 0
  events = {}; sent = {}
  ke_onBusRouteFailed(0, "stale_fail|old|" .. tostring(sid1))
  local staleFailIgnored = #events == 0 and #sent == 0
    and st.bus_missions[0] == m2 and m2.stage == "browsing"

  events = {}
  ke_onBusRoute(0, route_payload(LINEAR) .. "|" .. tostring(sid2))
  local newOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local newRouteOk = #newOffers == 1 and m2.route_attempts == 1
    and last_event_for(0, "bus_error|") == nil
  events = {}; sent = {}
  ke_onBusRouteFailed(0, "current_fail|detail|" .. tostring(sid2))
  local newFailOk = st.bus_missions[0] == m2 and m2.stage == "browsing"
    and #(m2.offers or {}) == 1 and #events == 0 and #sent == 0
  report("bus_search_id_stale_route_and_failed_ignored",
    startSidOk and dupSidOk and helloSidOk and freshSidOk and hello2Ok
      and staleRouteIgnored and staleFailIgnored and newRouteOk and newFailOk,
    "start=" .. tostring(startSidOk) .. " dup=" .. tostring(dupSidOk)
      .. " hello=" .. tostring(helloSidOk) .. " fresh=" .. tostring(freshSidOk)
      .. " hello2=" .. tostring(hello2Ok) .. " staleRoute=" .. tostring(staleRouteIgnored)
      .. " staleFail=" .. tostring(staleFailIgnored) .. " newRoute=" .. tostring(newRouteOk)
      .. " newFail=" .. tostring(newFailOk))
end

-- Updating a shared line refreshes other browsing offers and rejects stale ids.
do
  local function lineRoute(dist, eta)
    return {
      kind = "linear", approx = 0,
      dirA = "Shared-Out", distA = dist, etaA = eta,
      stopsA = stopRec(0, 0, 5, "s", 0, "A") .. ";" .. stopRec(1000, 0, 5, "f", dist, "B"),
      dirB = "Shared-Back", distB = dist, etaB = eta,
      stopsB = stopRec(1000, 0, 5, "s", 0, "B") .. ";" .. stopRec(0, 0, 5, "f", dist, "A"),
    }
  end
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  set_vehicle(1, 0, 0, 5)
  start_bus(0, "bus", 20)
  start_bus(1, "bus", 20)
  local offersA = submit_route(0, lineRoute(1000, 100))
  local offerA1 = offersA[1]
  local st = state_ref()
  local lineId = offerA1 and offerA1.line_id
  local offerBeforeOk = offerA1 ~= nil and offerA1.distance == 1000
    and lineId ~= nil and st.bus_routes[lineId] ~= nil
    and st.bus_routes[lineId].version == 1
    and st.bus_missions[0].offers[1].route_version == 1

  events = {}
  local offersB = submit_route(1, lineRoute(3000, 200))
  local route = lineId and st.bus_routes[lineId]
  local offerA2List = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local offerA2 = offerA2List[1]
  local refreshed = offerBeforeOk and offerA2 ~= nil
    and offerA2.offer_id ~= offerA1.offer_id
    and offerA2.line_id == lineId and offerA2.distance == 3000
    and offerA2.eta == 200
    and st.bus_missions[0].offers[1].offer_id == offerA2.offer_id
    and st.bus_missions[0].offers[1].route_version == 2
    and route ~= nil and route.version == 2
    and #offersB >= 1 and offersB[#offersB].distance == 3000

  events = {}
  ke_onBusAccept(0, offerA1.offer_id .. "|0")
  local oldErr = bus_error_parts(0)
  local oldRejected = last_event_for(0, "bus_start|") == nil
    and oldErr[1] == "bus_error" and oldErr[2] == "offer_invalid"
    and (oldErr[3] == "not_found" or oldErr[3] == "stale")
    and st.bus_missions[0].stage == "browsing"

  st.bus_missions[0].offers[1].route_version = 1
  events = {}
  ke_onBusAccept(0, offerA2.offer_id .. "|0")
  local staleErr = bus_error_parts(0)
  local staleOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local staleOffer = staleOffers[1]
  local staleRejected = last_event_for(0, "bus_start|") == nil
    and staleErr[1] == "bus_error" and staleErr[2] == "offer_invalid"
    and staleErr[3] == "stale"
    and staleOffer ~= nil and staleOffer.offer_id ~= offerA2.offer_id
    and staleOffer.distance == 3000
    and st.bus_missions[0].offers[1].offer_id == staleOffer.offer_id

  events = {}
  local sp = accept_offer(0, staleOffers, 1, 0)
  local accepted = sp ~= nil and sp.distance == 3000 and sp.line_id == lineId
    and st.bus_missions[0] ~= nil and st.bus_missions[0].stage == "active"
    and st.bus_missions[0].distance == 3000
  report("bus_route_update_refreshes_other_offers",
    refreshed and oldRejected and staleRejected and accepted,
    "refreshed=" .. tostring(refreshed) .. " old=" .. tostring(oldRejected)
      .. " stale=" .. tostring(staleRejected) .. " accepted=" .. tostring(accepted)
      .. " err=" .. table.concat(oldErr, ",") .. "/" .. table.concat(staleErr, ","))
end

-- Updating a shared line revokes a result continuation; stale continue rejects.
do
  local function lineRoute(dist, eta)
    return {
      kind = "linear", approx = 0,
      dirA = "Shared-Out", distA = dist, etaA = eta,
      stopsA = stopRec(0, 0, 5, "s", 0, "A") .. ";" .. stopRec(1000, 0, 5, "f", dist, "B"),
      dirB = "Shared-Back", distB = dist, etaB = eta,
      stopsB = stopRec(1000, 0, 5, "s", 0, "B") .. ";" .. stopRec(0, 0, 5, "f", dist, "A"),
    }
  end
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  set_vehicle(1, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, lineRoute(1000, 100))
  local routeId = offers[1] and offers[1].line_id
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  local res = complete_trip(0, sp, 21)
  local st = state_ref()
  local cont = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  local hadCont = res ~= nil and res.reason == "completed" and cont ~= nil
    and cont.line_id == routeId and cont.distance == 1000
    and st.bus_missions[0].continuation ~= nil
    and st.bus_missions[0].continuation.route_version == 1

  start_bus(1, "bus", 20)
  events = {}
  submit_route(1, lineRoute(3000, 200))
  local m0 = st.bus_missions[0]
  local revoked = hadCont and st.bus_routes[routeId].version == 2
    and m0 ~= nil and m0.stage == "result" and m0.continuation == nil
    and last_event_for(0, "bus_continuation|none") ~= nil

  m0.continuation = {
    offer_id = "c_stale", line_id = routeId, line_no = 1, kind = "linear",
    dir = 1, direction = "Shared-Back", terminal = "A", stops_total = 2,
    distance = 3000, eta = 200, fare = 100, approx = 0,
    expires_at = fake_now + 100, route_version = 1,
  }
  events = {}
  ke_onBusContinue(0, "c_stale")
  local err = bus_error_parts(0)
  local staleContinueRejected = err[1] == "bus_error"
    and err[2] == "continuation_invalid" and err[3] == "stale"
    and last_event_for(0, "bus_start|") == nil
    and last_event_for(0, "bus_continuation|none") ~= nil
    and m0.continuation == nil and m0.stage == "result"
  report("bus_route_update_revokes_continuation",
    hadCont and revoked and staleContinueRejected,
    "hadCont=" .. tostring(hadCont) .. " revoked=" .. tostring(revoked)
      .. " stale=" .. tostring(staleContinueRejected)
      .. " err=" .. table.concat(err, ","))
end

-- Fractional distances/legs are normalized to 1 decimal before validation.
do
  local function stop2(x, y, z, flags, leg, label)
    return string.format("%.1f,%.1f,%.1f,%s,%.2f,%s", x, y, z, flags, leg, label)
  end
  local function fracRoute(dist, leg)
    return {
      kind = "linear", approx = 0,
      dirA = "Frac-Out", distA = dist, etaA = 100,
      stopsA = table.concat({
        stop2(0, 0, 5, "s", 0, "S1"),
        stop2(300, 0, 5, "m", leg, "S2"),
        stop2(600, 0, 5, "m", leg, "S3"),
        stop2(900, 0, 5, "f", leg, "S4"),
      }, ";"),
      dirB = "Frac-Back", distB = dist, etaB = 100,
      stopsB = table.concat({
        stop2(900, 0, 5, "s", 0, "S4"),
        stop2(600, 0, 5, "m", leg, "S3"),
        stop2(300, 0, 5, "m", leg, "S2"),
        stop2(0, 0, 5, "f", leg, "S1"),
      }, ";"),
    }
  end
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  events = {}
  local offers = submit_route(0, fracRoute(1000.04, 333.34))
  local o = offers[1]
  local routeId = o and o.line_id
  local st = state_ref()
  local route = routeId and st.bus_routes[routeId]
  local dA = route and route.directions and route.directions[1]
  local normalized = o ~= nil and o.distance == 1000 and route ~= nil
    and dA ~= nil and dA.distance == 1000
    and math.abs(dA.stops[2].leg_m - 333.3) < 1e-9
    and math.abs(dA.stops[3].leg_m - 333.3) < 1e-9
    and math.abs(dA.stops[4].leg_m - 333.3) < 1e-9
    and dA.stops[1].leg_m == 0
  local persisted = ke_module().bus.persistRoutes()
  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  st.bus_route_version_seq = 0
  local loaded = ke_module().bus.loadRoutes()
  local loadedRoute = routeId and st.bus_routes[routeId]
  local lD = loadedRoute and loadedRoute.directions and loadedRoute.directions[1]
  local roundtrip = normalized and persisted and loaded and loadedRoute ~= nil
    and lD ~= nil and lD.distance == 1000
    and math.abs(lD.stops[2].leg_m - 333.3) < 1e-9
    and math.abs(lD.stops[3].leg_m - 333.3) < 1e-9
    and math.abs(lD.stops[4].leg_m - 333.3) < 1e-9
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local accepted = roundtrip and sp ~= nil and sp.distance == 1000
    and st.bus_missions[0] ~= nil and st.bus_missions[0].stage == "active"

  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  events = {}
  ke_onBusRoute(0, route_payload(fracRoute(1001.01, 333.34)))
  local p = bus_error_parts(0)
  local badRejected = p[1] == "bus_error" and p[2] == "route_invalid"
    and tostring(p[3]):find("distance_sum", 1, true) ~= nil
    and state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].routes_accepted == 0
    and #(state_ref().bus_missions[0].offers or {}) == 0
  report("bus_route_fractional_normalization_roundtrip",
    normalized and roundtrip and accepted and badRejected,
    "norm=" .. tostring(normalized) .. " round=" .. tostring(roundtrip)
      .. " accepted=" .. tostring(accepted) .. " bad=" .. tostring(badRejected)
      .. " err=" .. table.concat(p, ","))
end

-- Oversize payload is rejected before split/search-id parsing.
do
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local m = state_ref().bus_missions[0]
  events = {}; sent = {}
  local big = "linear|0|A|1|1|" .. string.rep("x", 5000) .. "|B|1|1|stopsA|s_bad"
  ke_onBusRoute(0, big)
  local p = bus_error_parts(0)
  local ok = p[1] == "bus_error" and p[2] == "route_invalid"
    and p[3] == "payload"
    and state_ref().bus_missions[0] == m and m ~= nil and m.stage == "browsing"
    and m.route_attempts == 0 and #(m.offers or {}) == 0
    and last_event_for(0, "bus_offers|") == nil
  report("bus_route_oversize_payload_rejected", ok,
    "err=" .. table.concat(p, ",") .. " alive=" .. tostring(state_ref().bus_missions[0] ~= nil))
end

-- Reloading an unchanged routes file preserves line versions and offers,
-- including routes whose raw coordinates have sub-decimeter precision.
do
  local function stopFrac(x, y, z, flags, leg, label)
    return string.format("%.2f,%.2f,%.2f,%s,%.1f,%s", x, y, z, flags, leg, label)
  end
  local function lineRoute(dist, eta)
    return {
      kind = "linear", approx = 0,
      dirA = "Shared-Out", distA = dist, etaA = eta,
      stopsA = stopFrac(0.04, -0.04, 5.04, "s", 0, "A") .. ";"
        .. stopFrac(1000.04, -0.04, 5.04, "f", dist, "B"),
      dirB = "Shared-Back", distB = dist, etaB = eta,
      stopsB = stopFrac(1000.04, -0.04, 5.04, "s", 0, "B") .. ";"
        .. stopFrac(0.04, -0.04, 5.04, "f", dist, "A"),
    }
  end
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  set_vehicle(1, 0, 0, 5)
  start_bus(0, "bus", 20)
  start_bus(1, "bus", 20)
  local offersA = submit_route(0, lineRoute(1000, 100))
  local offerA1 = offersA[1]
  local routeId = offerA1 and offerA1.line_id
  local st = state_ref()
  events = {}
  submit_route(1, lineRoute(3000, 200))
  local refreshedOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local offerA2 = refreshedOffers[1]
  local beforeOk = routeId ~= nil and offerA2 ~= nil
    and st.bus_routes[routeId] ~= nil and st.bus_routes[routeId].version == 2
    and st.bus_missions[0].offers[1].offer_id == offerA2.offer_id
    and st.bus_missions[0].offers[1].route_version == 2

  events = {}
  write_file(runtime .. "cmd.txt", "BUS_ROUTES_RELOAD\n")
  ke_onTick()
  local afterOk = st.bus_routes[routeId] ~= nil
    and st.bus_routes[routeId].version == 2
    and st.bus_missions[0].offers[1].offer_id == offerA2.offer_id
    and st.bus_missions[0].offers[1].route_version == 2
    and last_event_for(0, "bus_offers|") == nil
  events = {}
  local sp = accept_offer(0, { offerA2 }, 1, 0)
  local accepted = sp ~= nil and sp.distance == 3000
    and st.bus_missions[0] ~= nil and st.bus_missions[0].stage == "active"
    and last_event_for(0, "offer_invalid|") == nil
  report("bus_reload_preserves_unchanged_line_version",
    beforeOk and afterOk and accepted,
    "before=" .. tostring(beforeOk) .. " after=" .. tostring(afterOk)
      .. " accepted=" .. tostring(accepted))
end

-- Reloading a changed line bumps its version and refreshes offers/continuations.
do
  local function lineRoute(dist, eta)
    return {
      kind = "linear", approx = 0,
      dirA = "Shared-Out", distA = dist, etaA = eta,
      stopsA = stopRec(0, 0, 5, "s", 0, "A") .. ";" .. stopRec(1000, 0, 5, "f", dist, "B"),
      dirB = "Shared-Back", distB = dist, etaB = eta,
      stopsB = stopRec(1000, 0, 5, "s", 0, "B") .. ";" .. stopRec(0, 0, 5, "f", dist, "A"),
    }
  end
  local function scaledStops(stops, leg)
    local out = {}
    for i = 1, #stops do
      local s = stops[i]
      out[i] = { x = s.x, y = s.y, z = s.z, flags = s.flags, label = s.label,
        leg_m = (i == 1) and 0 or leg }
    end
    return out
  end
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  set_vehicle(1, 0, 0, 5)
  start_bus(0, "bus", 20)
  start_bus(1, "bus", 20)
  local offers0 = submit_route(0, lineRoute(1000, 100))
  local offer0 = offers0[1]
  local routeId = offer0 and offer0.line_id
  local offers1 = submit_route(1, lineRoute(1000, 100))
  local sp1 = accept_offer(1, offers1, 1, 0)
  events = {}
  local res1 = complete_trip(1, sp1, 21)
  local st = state_ref()
  local p1m = st.bus_missions[1]
  local cont1 = p1m and p1m.continuation
  local hadCont = res1 ~= nil and res1.reason == "completed" and cont1 ~= nil
    and cont1.line_id == routeId and cont1.route_version == 1
  local route = st.bus_routes[routeId]
  local KE = ke_module()
  local newLine = table.concat({
    "r", tostring(route.id), route.map_key, tostring(route.line_no), route.kind,
    route.signature, tostring(route.approx or 0), tostring(route.created_at or 1000),
    tostring(route.uses or 1),
    route.directions[1].dir, "3000.0", "200",
    KE.bus.encodeStops(scaledStops(route.directions[1].stops, 3000)),
    route.directions[2].dir, "3000.0", "200",
    KE.bus.encodeStops(scaledStops(route.directions[2].stops, 3000)),
  }, "|")
  local kept = {}
  for l in read_file(routesPath):gmatch("[^\n]+") do
    local rid = l:match("^r|([^|]+)")
    if rid and tonumber(rid) == routeId then kept[#kept + 1] = newLine
    else kept[#kept + 1] = l end
  end
  write_file(routesPath, table.concat(kept, "\n") .. "\n")
  events = {}
  local loaded = KE.bus.loadRoutes()
  local newRoute = st.bus_routes[routeId]
  local newOffers0 = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local newOffer = newOffers0[1]
  local p0m = st.bus_missions[0]
  local refreshOk = loaded and newRoute ~= nil and newRoute.version == 2
    and newRoute.directions[1].distance == 3000
    and newOffer ~= nil and newOffer.offer_id ~= offer0.offer_id
    and newOffer.distance == 3000 and newOffer.eta == 200
    and p0m ~= nil and p0m.stage == "browsing"
    and p0m.offers[1].offer_id == newOffer.offer_id
    and p0m.offers[1].route_version == 2
  local p1after = st.bus_missions[1]
  local contRevoked = hadCont and p1after ~= nil and p1after.stage == "result"
    and p1after.continuation == nil
    and last_event_for(1, "bus_continuation|none") ~= nil
  events = {}
  ke_onBusAccept(0, offer0.offer_id .. "|0")
  local oldErr = bus_error_parts(0)
  local oldRejected = last_event_for(0, "bus_start|") == nil
    and oldErr[2] == "offer_invalid"
    and (oldErr[3] == "not_found" or oldErr[3] == "stale")
    and p0m.stage == "browsing"
  events = {}
  local sp0 = accept_offer(0, newOffers0, 1, 0)
  local accepted = sp0 ~= nil and sp0.distance == 3000
    and p0m.stage == "active" and p0m.distance == 3000
  report("bus_reload_changed_line_bumps_version_and_refreshes",
    hadCont and refreshOk and contRevoked and oldRejected and accepted,
    "cont=" .. tostring(hadCont) .. " refresh=" .. tostring(refreshOk)
      .. " revoked=" .. tostring(contRevoked) .. " old=" .. tostring(oldRejected)
      .. " accepted=" .. tostring(accepted)
      .. " err=" .. table.concat(oldErr, ","))
end

-- Failed reloads must keep versions, offers and continuations untouched.
do
  local function lineRoute(dist, eta)
    return {
      kind = "linear", approx = 0,
      dirA = "Shared-Out", distA = dist, etaA = eta,
      stopsA = stopRec(0, 0, 5, "s", 0, "A") .. ";" .. stopRec(1000, 0, 5, "f", dist, "B"),
      dirB = "Shared-Back", distB = dist, etaB = eta,
      stopsB = stopRec(1000, 0, 5, "s", 0, "B") .. ";" .. stopRec(0, 0, 5, "f", dist, "A"),
    }
  end
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  set_vehicle(1, 0, 0, 5)
  start_bus(0, "bus", 20)
  start_bus(1, "bus", 20)
  local offers0 = submit_route(0, lineRoute(1000, 100))
  local offer0 = offers0[1]
  local routeId = offer0 and offer0.line_id
  events = {}
  local offers1 = submit_route(1, lineRoute(3000, 200))
  local st = state_ref()
  local offer0v2 = parse_bus_offers(last_event_for(0, "bus_offers|"))[1]
  events = {}
  local sp1 = accept_offer(1, offers1, 1, 0)
  events = {}
  local res1 = complete_trip(1, sp1, 21)
  local p0m = st.bus_missions[0]
  local p1m = st.bus_missions[1]
  local cont1 = p1m and p1m.continuation
  local setupOk = routeId ~= nil and st.bus_routes[routeId] ~= nil
    and st.bus_routes[routeId].version == 2
    and offer0v2 ~= nil and offer0v2.distance == 3000
    and p0m ~= nil and p0m.offers[1].route_version == 2
    and res1 ~= nil and res1.reason == "completed"
    and cont1 ~= nil and cont1.route_version == 2

  os.remove(routesPath)
  events = {}
  local loadedMissing = ke_module().bus.loadRoutes()
  local missingOk = loadedMissing == false
    and st.bus_routes[routeId] ~= nil and st.bus_routes[routeId].version == 2
    and p0m.offers[1].offer_id == offer0v2.offer_id
    and p0m.offers[1].route_version == 2
    and p1m.continuation == cont1 and cont1.route_version == 2
    and last_event_for(0, "bus_offers|") == nil
    and last_event_for(1, "bus_continuation|none") == nil

  local KE = ke_module()
  KE.bus.persistRoutes()
  local route = st.bus_routes[routeId]
  local function scaledStops(stops, leg)
    local out = {}
    for i = 1, #stops do
      local s = stops[i]
      out[i] = { x = s.x, y = s.y, z = s.z, flags = s.flags, label = s.label,
        leg_m = (i == 1) and 0 or leg }
    end
    return out
  end
  local newLine = table.concat({
    "r", tostring(route.id), route.map_key, tostring(route.line_no), route.kind,
    route.signature, tostring(route.approx or 0), tostring(route.created_at or 1000),
    tostring(route.uses or 1),
    route.directions[1].dir, "2000.0", "150",
    KE.bus.encodeStops(scaledStops(route.directions[1].stops, 2000)),
    route.directions[2].dir, "2000.0", "150",
    KE.bus.encodeStops(scaledStops(route.directions[2].stops, 2000)),
  }, "|")
  local kept = {}
  for l in read_file(routesPath):gmatch("[^\n]+") do
    local rid = l:match("^r|([^|]+)")
    if rid and tonumber(rid) == routeId then kept[#kept + 1] = newLine
    else kept[#kept + 1] = l end
  end
  write_file(routesPath, table.concat(kept, "\n") .. "\n")
  st.bus_line_next[KE.bus.mapKey()] = 99
  events = {}
  local realPersist = KE.bus.persistRoutes
  KE.bus.persistRoutes = function() return false end
  local loadedFail = KE.bus.loadRoutes()
  KE.bus.persistRoutes = realPersist
  local failOk = loadedFail == false
    and st.bus_routes[routeId] ~= nil and st.bus_routes[routeId].version == 2
    and st.bus_routes[routeId].directions[1].distance == 3000
    and p0m.offers[1].offer_id == offer0v2.offer_id
    and p0m.offers[1].route_version == 2
    and p1m.continuation == cont1 and cont1.route_version == 2
    and last_event_for(0, "bus_offers|") == nil
    and last_event_for(1, "bus_continuation|none") == nil
  report("bus_reload_failure_keeps_versions_and_offers",
    setupOk and missingOk and failOk,
    "setup=" .. tostring(setupOk) .. " missing=" .. tostring(missingOk)
      .. " fail=" .. tostring(failOk))
end

do
  reset_state(true)
  write_file(configPath, "bus_route_max_km=1\n")
  local KE = ke_module()
  KE.mission.loadConfig()
  start_bus(0, "bus", 20)
  local req = split_payload(last_event_for(0, "bus_request|"))
  advance(1)
  events = {}
  ke_onBusRoute(0, route_payload(LINEAR))
  local limitErr = split_payload(last_event_for(0, "bus_error|"))
  local tooLongRejected = limitErr[1] == "bus_error" and limitErr[2] == "route_invalid"
    and state_ref().bus_missions[0] ~= nil
  events = {}
  advance(1)
  ke_onBusRoute(0, route_payload(APPROX))
  local approxPaid = #parse_bus_offers(last_event_for(0, "bus_offers|")) == 1

  reset_state(true)
  start_bus(0, "bus", 20)
  advance(1)
  events = {}
  ke_onBusRoute(0, route_payload(LINEAR))
  local firstOk = #parse_bus_offers(last_event_for(0, "bus_offers|")) == 1

  reset_state(true)
  start_bus(0, "bus", 20)
  local variants = {LINEAR, shifted_linear(1000), shifted_linear(2000), shifted_linear(3000)}
  local accepted = 0
  for i = 1, 4 do
    local offers = submit_route(0, variants[i])
    if #offers == i then accepted = accepted + 1 end
  end
  local m = state_ref().bus_missions[0]
  local offersBefore = #(m.offers or {})
  advance(1)
  events = {}
  ke_onBusRoute(0, route_payload(shifted_linear(4000)))
  local fifthErr = split_payload(last_event_for(0, "bus_error|"))
  local capOk = accepted == 4 and offersBefore == 4 and #(m.offers or {}) == 4
    and fifthErr[2] == "route_limit" and (tonumber(m.routes_accepted) or 0) == 4
  report("bus_route_rate_limit_and_limits",
    req[4] == "1000" and req[5] ~= nil and req[5] ~= ""
      and tooLongRejected and approxPaid and firstOk and capOk,
    "maxDist=" .. tostring(req[4]) .. " long=" .. tostring(tooLongRejected)
      .. " approx=" .. tostring(approxPaid) .. " first=" .. tostring(firstOk)
      .. " cap=" .. tostring(capOk)
      .. " accepted=" .. tostring(accepted) .. " offers=" .. tostring(offersBefore))
  write_file(configPath, "")
  KE.mission.loadConfig()
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  events = {}
  ke_onBusRoute(0, route_payload(LINEAR))
  ke_onBusRoute(0, route_payload(RING))
  local pairOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local pairErr = last_event_for(0, "bus_error|")
  local m = state_ref().bus_missions[0]
  local pairOk = pairErr == nil and #pairOffers == 2
    and pairOffers[1].kind == "linear" and pairOffers[2].kind == "ring"
    and pairOffers[1].line_no == 1 and pairOffers[2].line_no == 2
    and m.routes_accepted == 2 and m.route_attempts == 2

  reset_state(true)
  start_bus(0, "bus", 20)
  for _ = 1, 6 do ke_onBusRoute(0, route_payload(LINEAR)) end
  local dupOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  events = {}
  ke_onBusRoute(0, route_payload(LINEAR))
  local attemptErr = bus_error_parts(0)
  local attemptsOk = #dupOffers == 1
    and state_ref().bus_missions[0].route_attempts == 6
    and attemptErr[1] == "bus_error" and attemptErr[2] == "route_limit"
    and attemptErr[3] == "attempts"
  report("bus_route_immediate_pair_linear_ring",
    pairOk and attemptsOk,
    "pair=" .. tostring(pairOk) .. " offers=" .. tostring(#pairOffers)
      .. " attempts=" .. tostring(attemptsOk) .. " err=" .. table.concat(attemptErr, ","))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local st = state_ref()
  local mapKey = ke_module().bus.mapKey()
  local oldNext = st.bus_line_next[mapKey]
  for i = 1, 300 do
    st.bus_routes[i] = { id = i, map_key = mapKey, line_no = i, kind = "linear",
      signature = "dummy" .. tostring(i), approx = 0, created_at = 0, uses = 1, directions = {} }
  end
  st.bus_route_seq = 300
  advance(1)
  events = {}
  ke_onBusRoute(0, route_payload(LINEAR))
  local err = split_payload(last_event_for(0, "bus_error|"))
  local count = 0
  for _ in pairs(st.bus_routes) do count = count + 1 end
  report("bus_library_line_cap",
    err[1] == "bus_error" and err[2] == "route_limit" and err[3] == "library"
      and count == 300 and st.bus_line_next[mapKey] == oldNext
      and st.bus_route_seq == 300,
    "err=" .. table.concat(err, ",") .. " count=" .. tostring(count))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local route1 = offers[1]
  local st = state_ref()
  local KE = ke_module()
  local countBefore = 0
  for _ in pairs(st.bus_routes) do countBefore = countBefore + 1 end
  local seqBefore = st.bus_route_seq
  local mapKey = KE.bus.mapKey()
  local nextBefore = st.bus_line_next[mapKey]
  local realPersist = KE.bus.persistRoutes
  KE.bus.persistRoutes = function() return false end
  events = {}
  advance(1)
  ke_onBusRoute(0, route_payload(APPROX))
  local err = split_payload(last_event_for(0, "bus_error|"))
  local countAfter = 0
  for _ in pairs(st.bus_routes) do countAfter = countAfter + 1 end
  local rollbackOk = err[1] == "bus_error" and err[2] == "route_invalid" and err[3] == "persist"
    and countAfter == countBefore and st.bus_route_seq == seqBefore
    and st.bus_line_next[mapKey] == nextBefore
    and #(st.bus_missions[0].offers or {}) == 1
    and st.bus_routes[route1.line_id] ~= nil
  KE.bus.persistRoutes = realPersist
  write_file(routesPath, "SENTINEL\n")
  advance(1)
  events = {}
  ke_onBusRoute(0, route_payload(LINEAR))
  local duplicateOk = read_file(routesPath) == "SENTINEL\n"
    and st.bus_missions[0].routes_accepted == 2
  advance(1)
  events = {}
  ke_onBusRoute(0, route_payload(APPROX))
  local afterFile = read_file(routesPath)
  local newOk = afterFile ~= "SENTINEL\n" and afterFile:find("^m|", 1) ~= nil
    and afterFile:find("\nr|", 1, true) ~= nil
  report("bus_route_persist_failure_rolls_back",
    rollbackOk and duplicateOk and newOk,
    "rollback=" .. tostring(rollbackOk) .. " duplicate=" .. tostring(duplicateOk)
      .. " new=" .. tostring(newOk) .. " err=" .. table.concat(err, ","))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  events = {}
  ke_onBusRouteFailed(0, "client_fail|detail text")
  local p = split_payload(last_event_for(0, "bus_error|"))
  local cleared = state_ref().bus_missions[0] == nil
  local noIdle = last_event_for(0, "bus_idle|0|0") == nil
  local failedOk = cleared and noIdle and p[1] == "bus_error"
    and p[2] == "client_fail" and p[3] == "detail text"
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}; sent = {}
  ke_onBusRouteFailed(0, "fail|ignored")
  local browse = state_ref().bus_missions[0]
  local browsingIgnored = browse ~= nil and browse.stage == "browsing"
    and #(browse.offers or {}) == 1 and #events == 0 and #sent == 0
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  ke_onBusRouteFailed(0, "fail|ignored")
  local active = state_ref().bus_missions[0]
  local activeIgnored = active ~= nil and active.stage == "active"
    and last_event_for(0, "bus_error|") == nil
  report("bus_route_failed_clears_browsing", failedOk and browsingIgnored and activeIgnored,
    "failed=" .. tostring(failedOk) .. " browsingIgnored=" .. tostring(browsingIgnored)
      .. " activeIgnored=" .. tostring(activeIgnored)
      .. " err=" .. table.concat(p, ","))
end

do
  reset_state(true)
  write_file(configPath, "offer_timeout=10\n")
  ke_module().mission.loadConfig()
  start_bus(0, "bus", 20)
  ke_onBusRoute(0, route_payload(LINEAR))
  local offersBefore = #parse_bus_offers(last_event_for(0, "bus_offers|"))
  advance(20)
  ke_onTick()
  local still = state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].stage == "browsing"
  advance(11)
  events = {}
  ke_onTick()
  local timeoutOrder = {}
  for _, ev in ipairs(events) do
    if ev.pid == 0 and ev.event == "ke_mission" then
      local d = tostring(ev.data or "")
      if d:sub(1, 11) == "bus_offers|" then timeoutOrder[#timeoutOrder + 1] = "offers"
      elseif d:sub(1, 10) == "bus_error|" then timeoutOrder[#timeoutOrder + 1] = "error" end
    end
  end
  local p = split_payload(last_event_for(0, "bus_error|"))
  local offersAfter = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local ok = offersBefore == 1 and still and state_ref().bus_missions[0] == nil
    and #timeoutOrder == 2 and timeoutOrder[1] == "offers" and timeoutOrder[2] == "error"
    and p[1] == "bus_error" and p[2] == "offer_expired" and (p[3] or "") == ""
    and last_event_for(0, "bus_offers|") ~= nil and #offersAfter == 0
    and last_event_for(0, "bus_idle|0|0") == nil
  write_file(configPath, "")
  ke_module().mission.loadConfig()
  report("bus_browsing_timeout_clears", ok,
    "still=" .. tostring(still) .. " before=" .. tostring(offersBefore)
      .. " after=" .. tostring(#offersAfter) .. " err=" .. table.concat(p, ","))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local offer = offers[1]
  local function offer_error_order()
    local order = {}
    for _, ev in ipairs(events) do
      if ev.pid == 0 and ev.event == "ke_mission" then
        local d = tostring(ev.data or "")
        if d:sub(1, 11) == "bus_offers|" then order[#order + 1] = "offers"
        elseif d:sub(1, 10) == "bus_error|" then order[#order + 1] = "error" end
      end
    end
    return order
  end
  events = {}
  ke_onBusAccept(0, "o999|0")
  local order1 = offer_error_order()
  local err1 = bus_error_parts(0)
  local resent1 = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local m = state_ref().bus_missions[0]
  local invalidKeepOk = #order1 == 2 and order1[1] == "offers" and order1[2] == "error"
    and err1[1] == "bus_error" and err1[2] == "offer_invalid"
    and err1[3] == "not_found" and m ~= nil and m.stage == "browsing"
    and #(m.offers or {}) == 1 and m.offers[1].offer_id == offer.offer_id
    and #resent1 == 1 and resent1[1].offer_id == offer.offer_id
  set_vehicle(0, offer.sx + 10000, offer.sy, offer.sz)
  events = {}
  ke_onBusAccept(0, offer.offer_id .. "|0")
  local order2 = offer_error_order()
  local err2 = bus_error_parts(0)
  local resent2 = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local m2 = state_ref().bus_missions[0]
  local farKeepOk = #order2 == 2 and order2[1] == "offers" and order2[2] == "error"
    and err2[1] == "bus_error" and err2[2] == "offer_invalid"
    and err2[3] == "start_far" and m2 ~= nil and m2.stage == "browsing"
    and #(m2.offers or {}) == 1 and m2.offers[1].offer_id == offer.offer_id
    and #resent2 == 1 and resent2[1].offer_id == offer.offer_id
    and last_event_for(0, "bus_start|") == nil

  reset_state(true)
  start_bus(0, "bus", 20)
  local pair = submit_route(0, LINEAR)
  pair = submit_route(0, RING)
  local linearOffer, ringOffer = pair[1], pair[2]
  state_ref().bus_routes[linearOffer.line_id] = nil
  events = {}
  ke_onBusAccept(0, linearOffer.offer_id .. "|0")
  local order3 = offer_error_order()
  local err3 = bus_error_parts(0)
  local resent3 = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local m3 = state_ref().bus_missions[0]
  local missingKeepOk = #order3 == 2 and order3[1] == "offers" and order3[2] == "error"
    and err3[1] == "bus_error" and err3[2] == "offer_invalid"
    and err3[3] == "route_missing" and m3 ~= nil and m3.stage == "browsing"
    and #(m3.offers or {}) == 1 and m3.offers[1].offer_id == ringOffer.offer_id
    and #resent3 == 1 and resent3[1].offer_id == ringOffer.offer_id
  report("bus_accept_failure_keeps_offers",
    invalidKeepOk and farKeepOk and missingKeepOk,
    "invalid=" .. tostring(invalidKeepOk) .. " far=" .. tostring(farKeepOk)
      .. " missing=" .. tostring(missingKeepOk)
      .. " order1=" .. table.concat(order1, ",") .. " order2=" .. table.concat(order2, ",")
      .. " order3=" .. table.concat(order3, ","))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local line1 = offers[1]
  local swapped = {
    kind = LINEAR.kind, approx = LINEAR.approx,
    dirA = LINEAR.dirB, distA = LINEAR.distB, etaA = LINEAR.etaB, stopsA = LINEAR.stopsB,
    dirB = LINEAR.dirA, distB = LINEAR.distA, etaB = LINEAR.etaA, stopsB = LINEAR.stopsA,
  }
  local offers2 = submit_route(0, swapped)
  local o2 = offers2[#offers2]
  local count, used = 0, 0
  for _, r in pairs(state_ref().bus_routes) do
    count = count + 1
    if r.id == line1.line_id then used = r.uses end
  end
  report("bus_linear_reverse_dedup_chooses_start_direction",
    #offers2 == 2 and o2 ~= nil and o2.line_id == line1.line_id and o2.dir == 1
      and o2.direction == "Depot-Center" and o2.sx == 1800 and o2.sy == 200
      and o2.first_label == "Depot" and o2.terminal == "Start" and o2.via_label == "Park"
      and count == 1 and used == 2,
    "offers=" .. tostring(#offers2) .. " dir=" .. tostring(o2 and o2.dir)
      .. " line=" .. tostring(o2 and o2.line_id) .. " routes=" .. tostring(count)
      .. " uses=" .. tostring(used))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, RING)
  local line1 = offers[1]
  local offersSame = submit_route(0, RING)
  local count1, used = 0, 0
  for _, r in pairs(state_ref().bus_routes) do
    count1 = count1 + 1
    if r.id == line1.line_id then used = r.uses end
  end
  local ringSwap = {
    kind = "ring", approx = 0,
    dirA = RING.dirB, distA = RING.distB, etaA = RING.etaB, stopsA = RING.stopsB,
    dirB = RING.dirA, distB = RING.distA, etaB = RING.etaA, stopsB = RING.stopsA,
  }
  local offersRev = submit_route(0, ringSwap)
  local revOffer = offersRev[#offersRev]
  local ROT = {
    kind = "ring", approx = 0,
    dirA = "Rot-Fwd", distA = 1800, etaA = 300,
    stopsA = table.concat({
      stopRec(2600, 2000, 5, "s", 0, "Market"),
      stopRec(2300, 2500, 5, "m", 600, "Park"),
      stopRec(2000, 2000, 5, "m", 600, "Station"),
      stopRec(2600, 2000, 5, "f", 600, "Market"),
    }, ";"),
    dirB = "Rot-Rev", distB = 1800, etaB = 300,
    stopsB = table.concat({
      stopRec(2600, 2000, 5, "s", 0, "Market"),
      stopRec(2000, 2000, 5, "m", 600, "Station"),
      stopRec(2300, 2500, 5, "m", 600, "Park"),
      stopRec(2600, 2000, 5, "f", 600, "Market"),
    }, ";"),
  }
  local offersRot = submit_route(0, ROT)
  local rotOffer = offersRot[#offersRot]
  local count2 = 0
  for _ in pairs(state_ref().bus_routes) do count2 = count2 + 1 end
  report("bus_ring_same_start_reuse_and_rotated_new_line",
    #offersSame == 1 and count1 == 1 and used == 2
      and #offersRev == 2 and revOffer ~= nil and revOffer.line_id == line1.line_id
      and revOffer.dir == 1 and revOffer.direction == "Ring-Rev"
      and revOffer.sx == 2000 and revOffer.sy == 2000
      and #offersRot == 3 and rotOffer ~= nil and rotOffer.line_id ~= line1.line_id
      and rotOffer.line_no == 2 and rotOffer.dir == 0
      and rotOffer.sx == 2600 and rotOffer.sy == 2000 and rotOffer.first_label == "Market"
      and count2 == 2,
    "same=" .. tostring(#offersSame) .. " routes1=" .. tostring(count1)
      .. " uses=" .. tostring(used) .. " rev=" .. tostring(revOffer and revOffer.dir)
      .. " rotOffers=" .. tostring(#offersRot)
      .. " rotLine=" .. tostring(rotOffer and rotOffer.line_id)
      .. " routes2=" .. tostring(count2))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local stop = sp.stops[1]
  set_vehicle(0, stop.x, stop.y, stop.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop.x, stop.y, stop.z))
  local svc1 = parse_bus_state(last_event_for(0, "bus_state|"))
  local deadline1 = m.stop_deadline
  set_vehicle(0, stop.x + 100, stop.y, stop.z)
  advance(25)
  events = {}
  ke_onTick()
  local aborted = parse_bus_state(last_event_for(0, "bus_state|"))
  local abortOk = svc1 ~= nil and svc1.phase == "service" and aborted ~= nil
    and aborted.phase == "to_stop" and aborted.doors == "closed"
    and aborted.stop_index == 1 and m.phase == "to_stop" and m.service_until == nil
    and m.stops_done == 0 and m.late_fee == 0
    and last_event_for(0, "bus_result|") == nil
  set_vehicle(0, stop.x, stop.y, stop.z)
  advance(1)
  events = {}
  ke_onBusArrive(0, arrive_payload(sp, 1, stop.x, stop.y, stop.z))
  local svc2 = parse_bus_state(last_event_for(0, "bus_state|"))
  local reOk = svc2 ~= nil and svc2.phase == "service" and svc2.doors == "open"
    and m.stop_deadline == deadline1 and m.stop_deadline == nil
    and m.stop_limit == nil and m.late_fee == 0
    and #(m.penalties or {}) == 0
  report("bus_service_interrupted_when_vehicle_leaves", abortOk and reOk,
    "abort=" .. tostring(abortOk) .. " re=" .. tostring(reOk)
      .. " phase=" .. tostring(aborted and aborted.phase))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local stop = sp.stops[1]
  set_vehicle(0, stop.x, stop.y, stop.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop.x, stop.y, stop.z))
  local firstStopNoDeadline = m.stop_deadline == nil and m.stop_limit == nil
  set_vehicle(0, stop.x + 100, stop.y, stop.z)
  advance(25)
  events = {}
  ke_onTick()
  local aborted = parse_bus_state(last_event_for(0, "bus_state|"))
  local ok = firstStopNoDeadline and aborted ~= nil and aborted.phase == "to_stop"
    and aborted.stop_index == 1 and m.stop_deadline == nil
    and m.trip_deadline == nil
    and (aborted.timer_kind == "wait" or aborted.timer_kind == "grace")
    and aborted.timer_sec > 0
  report("bus_aborted_first_service_returns_wait_timer", ok,
    "firstDeadline=" .. tostring(firstStopNoDeadline)
      .. " phase=" .. tostring(aborted and aborted.phase)
      .. " timer=" .. tostring(aborted and aborted.timer_kind)
      .. "/" .. tostring(aborted and aborted.timer_sec))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local KE = ke_module()
  local acceptedAt = m.accepted_at
  local initialDeadline = m.stop_deadline
  advance(25)
  local stop = sp.stops[1]
  set_vehicle(0, stop.x, stop.y, stop.z)
  events = {}
  ke_onBusArrive(0, arrive_payload(sp, 1, stop.x, stop.y, stop.z))
  local arriveNow = acceptedAt + 25
  local serviceUntil = m.service_until
  local dwell = math.ceil(tonumber(m.service_span) or 0)
  local completedAt = math.min(arriveNow + dwell, serviceUntil)
  local serviceOk = m.phase == "service" and m.stop_deadline == nil
    and initialDeadline == nil
  advance(dwell)
  events = {}
  ke_onTick()
  local expectedLimit = KE.bus.legLimitFor(m, 2)
  local after = parse_bus_state(last_event_for(0, "bus_state|"))
  local deadlineOk = m.stop_deadline ~= nil
    and m.stop_deadline == completedAt + expectedLimit
    and m.stop_limit == expectedLimit
  local timerOk = after ~= nil and after.phase == "to_stop" and after.stop_index == 2
    and after.timer_kind == "trip" and after.timer_limit == expectedLimit
    and after.timer_sec == math.max(0, math.ceil(m.stop_deadline - fake_now))
  report("bus_first_stop_wait_does_not_consume_trip",
    serviceOk and deadlineOk and timerOk,
    "service=" .. tostring(serviceOk)
      .. " deadline=" .. tostring(m.stop_deadline) .. " expected=" .. tostring(completedAt + expectedLimit)
      .. " timer=" .. tostring(after and after.timer_kind) .. "/" .. tostring(after and after.timer_sec)
      .. "/" .. tostring(after and after.timer_limit))
  snap_now()
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  advance(21)
  ke_onTick()
  local loadAfter1 = m.load_distance
  local onboard1 = m.onboard
  local stop2 = sp.stops[2]
  set_vehicle(0, stop2.x, stop2.y, stop2.z)
  ke_onBusArrive(0, arrive_payload(sp, 2, stop2.x, stop2.y, stop2.z))
  local onboardAt2 = m.onboard
  advance(21)
  ke_onTick()
  local expected2 = loadAfter1 + sp.stops[2].leg_m * onboardAt2
  local load2Ok = loadAfter1 == 0 and onboard1 >= 1 and onboardAt2 == onboard1
    and m.load_distance == expected2
  local onboard3 = m.onboard
  local leg3 = sp.stops[3].leg_m
  local stop3 = sp.stops[3]
  set_vehicle(0, stop3.x, stop3.y, stop3.z)
  ke_onBusArrive(0, arrive_payload(sp, 3, stop3.x, stop3.y, stop3.z))
  local onboardAt3 = m.onboard
  advance(21)
  ke_onTick()
  local expected3 = expected2 + leg3 * onboardAt3
  local load3Ok = m.stop_index == 4 and onboardAt3 == onboard3
    and m.load_distance == expected3
  report("bus_load_bonus_uses_incoming_onboard", load2Ok and load3Ok,
    "load1=" .. tostring(loadAfter1) .. " onboard1=" .. tostring(onboard1)
      .. " load2=" .. tostring(m.load_distance) .. " expected3=" .. tostring(expected3))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  drive_stop(0, sp, 1, 1)
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|100|0.5")
  local lowRawIgnored = m.damage_pct == 0 and m.last_damage_seq == nil
    and #(m.penalties or {}) == 0 and #events == 0
  ke_onBusDamage(0, sp.trip_id .. "|2|5")
  local lowRawDidNotBlock = m.damage_pct == 5 and m.last_damage_seq == 2
    and table.concat(m.penalties, ";") == "damage:5"
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|3|1")
  local after1 = m.damage_pct == 6 and table.concat(m.penalties, ";") == "damage:6"
    and m.last_damage_seq == 3
  local evCount = #events
  ke_onBusDamage(0, sp.trip_id .. "|3|1")
  local replayIgnored = m.damage_pct == 6 and #events == evCount
  ke_onBusDamage(0, sp.trip_id .. "|0|5")
  local seqZeroIgnored = m.damage_pct == 6 and #events == evCount
  ke_onBusDamage(0, "t999|4|5")
  local staleIgnored = m.damage_pct == 6 and #events == evCount
  ke_onBusDamage(0, sp.trip_id .. "|4|2")
  local seq2 = m.damage_pct == 8 and m.last_damage_seq == 4
  report("bus_damage_seq_dedupe_and_stale_trip_id",
    lowRawIgnored and lowRawDidNotBlock and after1 and replayIgnored
      and seqZeroIgnored and staleIgnored and seq2,
    "low=" .. tostring(lowRawIgnored) .. "/" .. tostring(lowRawDidNotBlock)
      .. " after1=" .. tostring(after1) .. " replay=" .. tostring(replayIgnored)
      .. " zero=" .. tostring(seqZeroIgnored) .. " stale=" .. tostring(staleIgnored)
      .. " seq2=" .. tostring(seq2))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  advance(21)
  ke_onTick()
  local deadline = m.stop_deadline
  local starsBefore = m.stars
  advance((deadline - fake_now) + 1)
  events = {}
  ke_onBusDamage(0, sp.trip_id .. "|1|5")
  local ok = deadline ~= nil and m.stage == "active" and m.phase == "to_stop"
    and (tonumber(m.stops_done) or 0) == 1
    and last_event_for(0, "bus_result|") == nil
    and m.damage_pct == 5 and m.last_damage_seq == 1
    and table.concat(m.penalties, ";") == "damage:5"
    and m.stars == starsBefore - 1 and starsBefore == 5
    and (tonumber(m.stop_late_sec) or 0) == 0
    and last_event_for(0, "bus_result|") == nil
  report("bus_damage_after_stop_deadline_still_applies", ok,
    "deadline=" .. tostring(deadline) .. " stage=" .. tostring(m.stage)
      .. " phase=" .. tostring(m.phase) .. " dmg=" .. tostring(m.damage_pct)
      .. " pen=" .. tostring(table.concat(m.penalties, ";"))
      .. " stars=" .. tostring(m.stars))
  snap_now()
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  local stop1 = sp.stops[1]
  set_vehicle(0, stop1.x, stop1.y, stop1.z)
  events = {}
  ke_onBusArrive(0, string.format("t999|1|%.1f|%.1f|%.1f", stop1.x, stop1.y, stop1.z))
  local staleArrive = m.phase == "to_stop" and last_event_for(0, "bus_state|") == nil
  ke_onBusSkip(0, "t999|2")
  local staleSkip = m.stop_index == 1 and last_event_for(0, "bus_error|") == nil
  ke_onBusArrive(0, arrive_payload(sp, 1, stop1.x, stop1.y, stop1.z))
  advance(21)
  ke_onTick()
  events = {}
  ke_onBusSkip(0, "t999|2")
  local staleSkip2 = m.stop_index == 2 and last_event_for(0, "bus_error|") == nil
  ke_onBusDamage(0, "t999|1|5")
  local staleDmg = m.damage_pct == 0
  report("bus_trip_id_stale_events_ignored",
    staleArrive and staleSkip and staleSkip2 and staleDmg,
    "arrive=" .. tostring(staleArrive) .. " skip=" .. tostring(staleSkip)
      .. " skip2=" .. tostring(staleSkip2) .. " dmg=" .. tostring(staleDmg))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  events = {}
  ke_onBusEndShift(0, "")
  local p1 = bus_error_parts(0)
  local browseRej = p1[1] == "bus_error" and p1[2] == "stage" and p1[3] == "end_shift"
    and state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].stage == "browsing"
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  ke_onBusEndShift(0, "")
  local p2 = bus_error_parts(0)
  local activeRej = p2[1] == "bus_error" and p2[2] == "stage" and p2[3] == "end_shift"
    and state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].stage == "active"
  events = {}
  ke_onBusCancel(0, sp.trip_id)
  local stageResult = state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].stage == "result"
  events = {}
  ke_onBusEndShift(0, "")
  local resultOk = stageResult and last_event_for(0, "bus_idle|0|0") ~= nil
    and state_ref().bus_missions[0] == nil
  report("bus_end_shift_only_from_result", browseRej and activeRej and resultOk,
    "browse=" .. tostring(browseRej) .. " active=" .. tostring(activeRej)
      .. " result=" .. tostring(resultOk))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = state_ref().bus_missions[0]
  events = {}
  ke_onBusCancel(0, "t999")
  local wrongActiveIgnored = m.stage == "active" and #events == 0
  events = {}
  ke_onBusCancel(0, sp.trip_id)
  local res = parse_bus_result(last_event_for(0, "bus_result|"))
  local activeCancelled = res ~= nil and res.reason == "abandoned" and m.stage == "result"
  events = {}
  ke_onBusCancel(0, "t999")
  local wrongResultIgnored = m.stage == "result" and #events == 0
    and state_ref().bus_missions[0] ~= nil
  events = {}
  ke_onBusCancel(0, sp.trip_id)
  local resultCleared = state_ref().bus_missions[0] == nil
    and last_event_for(0, "bus_idle|0|0") ~= nil
  start_bus(0, "bus", 20)
  events = {}
  ke_onBusCancel(0, "t999")
  local wrongBrowseIgnored = state_ref().bus_missions[0] ~= nil
  events = {}
  ke_onBusCancel(0, "")
  local browseCleared = state_ref().bus_missions[0] == nil
    and last_event_for(0, "bus_idle|0|0") ~= nil
  report("bus_cancel_respects_trip_id",
    wrongActiveIgnored and activeCancelled and wrongResultIgnored and resultCleared
      and wrongBrowseIgnored and browseCleared,
    "wrongActive=" .. tostring(wrongActiveIgnored) .. " active=" .. tostring(activeCancelled)
      .. " wrongResult=" .. tostring(wrongResultIgnored) .. " result=" .. tostring(resultCleared)
      .. " wrongBrowse=" .. tostring(wrongBrowseIgnored) .. " browse=" .. tostring(browseCleared))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  local res = complete_trip(0, sp, 21)
  local cont = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  events = {}
  sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local taxiStarted = state_ref().missions[0] ~= nil
  local busCleared = state_ref().bus_missions[0] == nil
  local idleSent = last_event_for(0, "bus_idle|0|0") ~= nil
  events = {}
  ke_onBusContinue(0, cont.offer_id)
  local afterTaxiErr = bus_error_parts(0)
  local afterTaxiBlocked = afterTaxiErr[1] == "bus_error" and afterTaxiErr[2] == "no_continuation"
    and state_ref().bus_missions[0] == nil
  ke_onMissionAbandon(0, "")

  local function make_cont()
    reset_state(true)
    start_bus(0, "bus", 20)
    local o = submit_route(0, LINEAR)
    events = {}
    local s = accept_offer(0, o, 1, 0)
    events = {}
    complete_trip(0, s, 21)
    local c = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
    events = {}
    return s, c
  end

  local spRace, contRace = make_cont()
  local st = state_ref()
  st.phase = "racing"
  st.participants = { [0] = true }
  ke_onBusContinue(0, contRace.offer_id)
  local raceErr = bus_error_parts(0)
  local raceBlocked = raceErr[1] == "bus_error" and raceErr[2] == "race_active"
    and state_ref().bus_missions[0].stage == "result"
    and state_ref().bus_missions[0].continuation == nil
    and last_event_for(0, "bus_continuation|none") ~= nil
  st.phase = "idle"
  st.participants = {}

  local spDuel, contDuel = make_cont()
  local KE = ke_module()
  KE.duelState.active = true
  KE.duelState.phase = "countdown"
  KE.duelState.p1 = 0
  KE.duelState.p2 = 1
  events = {}
  ke_onBusContinue(0, contDuel.offer_id)
  local duelErr = bus_error_parts(0)
  local duelBlocked = duelErr[1] == "bus_error" and duelErr[2] == "duel_active"
    and state_ref().bus_missions[0].continuation == nil
    and last_event_for(0, "bus_continuation|none") ~= nil
  KE.duelState.active = false
  KE.duelState.phase = "idle"
  KE.duelState.p1 = nil
  KE.duelState.p2 = nil

  local spSolo, contSolo = make_cont()
  state_ref().missions[0] = { format = "taxi", stage = "browsing" }
  events = {}
  ke_onBusContinue(0, contSolo.offer_id)
  local soloErr = bus_error_parts(0)
  local soloBlocked = soloErr[1] == "bus_error" and soloErr[2] == "already_active"
    and state_ref().bus_missions[0].stage == "result"
  state_ref().missions = {}
  report("bus_continue_busy_with_taxi_race_duel",
    res ~= nil and cont ~= nil and taxiStarted and busCleared and idleSent
      and afterTaxiBlocked and raceBlocked and duelBlocked and soloBlocked,
    "taxi=" .. tostring(taxiStarted) .. " cleared=" .. tostring(busCleared)
      .. " idle=" .. tostring(idleSent) .. " afterTaxi=" .. tostring(afterTaxiBlocked)
      .. " race=" .. tostring(raceBlocked) .. " duel=" .. tostring(duelBlocked)
      .. " solo=" .. tostring(soloBlocked))
end

do
  reset_state(true)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  complete_trip(0, sp, 21)
  local KE = ke_module()
  KE.duelState.active = true
  KE.duelState.phase = "countdown"
  KE.duelState.p1 = 0
  KE.duelState.p2 = 1
  events = {}
  KE.bus.tick()
  local cancelDuel = split_payload(last_event_for(0, "bus_cancel|duel_active|"))
  local duelOk = cancelDuel[1] == "bus_cancel" and cancelDuel[2] == "duel_active"
    and cancelDuel[3] == sp.trip_id and state_ref().bus_missions[0] == nil
  KE.duelState.active = false
  KE.duelState.phase = "idle"
  KE.duelState.p1 = nil
  KE.duelState.p2 = nil

  reset_state(true)
  start_bus(0, "bus", 20)
  local offers2 = submit_route(0, LINEAR)
  events = {}
  local sp2 = accept_offer(0, offers2, 1, 0)
  events = {}
  complete_trip(0, sp2, 21)
  local st = state_ref()
  st.phase = "countdown"
  st.participants = { [0] = true }
  events = {}
  KE.bus.tick()
  local cancelRace = split_payload(last_event_for(0, "bus_cancel|race_active|"))
  local raceOk = cancelRace[1] == "bus_cancel" and cancelRace[2] == "race_active"
    and cancelRace[3] == sp2.trip_id and state_ref().bus_missions[0] == nil
  st.phase = "idle"
  st.participants = {}
  report("bus_duel_race_clear_result_continuation", duelOk and raceOk,
    "duel=" .. tostring(duelOk) .. " race=" .. tostring(raceOk))
end

-- =====================================================================
-- 12b. REVIEW FINDINGS: REPEATED SEARCH, STICKY IDS, FORMAT SWITCHES,
--      APPROX PROTECTION, RELOAD VALIDATION, CONTINUATION IDENTITY
-- =====================================================================
do
  -- Repeated hello/start with offers must not start a new search, and a
  -- failed route must keep existing offers.
  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  events = {}
  start_bus(0, "bus", 20)
  local m = state_ref().bus_missions[0]
  local sid1 = m and m.search_id
  local req0 = split_payload(last_event_for(0, "bus_request|"))
  events = {}
  ke_onBusHello(0, "1")
  local helloNoOffer = last_event_for(0, "bus_offers|") == nil
    and req0[5] == sid1
    and split_payload(last_event_for(0, "bus_request|"))[5] == sid1
  local offers = submit_route(0, LINEAR)
  local offerId = offers[1] and offers[1].offer_id
  events = {}; sent = {}
  ke_onBusHello(0, "1")
  local helloOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local helloOnlyOffers = #helloOffers == 1 and helloOffers[1].offer_id == offerId
    and last_event_for(0, "bus_request|") == nil and #sent == 0
  events = {}; sent = {}
  start_bus(0, "bus", 20)
  local repeatOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local repeatOnlyOffers = #repeatOffers == 1 and repeatOffers[1].offer_id == offerId
    and last_event_for(0, "bus_request|") == nil
    and last_event_for(0, "bus_error|") == nil and #sent == 0
    and state_ref().bus_missions[0] == m and m.search_id == sid1
  events = {}; sent = {}
  ke_onBusRouteFailed(0, "client_fail|detail|" .. tostring(sid1))
  local failIgnored = state_ref().bus_missions[0] == m and m.stage == "browsing"
    and #(m.offers or {}) == 1 and #events == 0 and #sent == 0
  report("bus_repeated_start_hello_and_failed_keeps_offers",
    helloNoOffer and helloOnlyOffers and repeatOnlyOffers and failIgnored,
    "helloNoOffer=" .. tostring(helloNoOffer)
      .. " helloOffers=" .. tostring(helloOnlyOffers)
      .. " repeatOffers=" .. tostring(repeatOnlyOffers)
      .. " failIgnored=" .. tostring(failIgnored))
end

do
  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  start_bus(0, "bus", 20)
  local st = state_ref()
  local m = st.bus_missions[0]
  local sid1 = m.search_id
  m.routes_accepted = 2
  m.route_attempts = 4
  m.search_protocol_seen = true
  advance(5)
  events = {}
  start_bus(0, "bus", 20)
  local req = split_payload(last_event_for(0, "bus_request|"))
  local m2 = st.bus_missions[0]
  local newSearchOk = m2 ~= nil and m2 ~= m and m2.search_id ~= sid1
    and req[5] == m2.search_id and #(m2.offers or {}) == 0
    and m2.routes_accepted == 0 and m2.route_attempts == 0
    and m2.started_at == fake_now and m2.search_protocol_seen == false
  m = m2
  events = {}
  ke_onBusRoute(0, route_payload(LINEAR))
  local legacyOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local legacyOk = #legacyOffers == 1 and m.routes_accepted == 1
    and m.search_protocol_seen == false
  events = {}
  advance(1)
  ke_onBusRoute(0, route_payload(RING) .. "|" .. tostring(m.search_id))
  local idOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local idOk = #idOffers == 2 and m.routes_accepted == 2
    and m.search_protocol_seen == true
  events = {}
  advance(1)
  ke_onBusRoute(0, route_payload(shifted_linear(1000)))
  local afterSeenIgnored = #events == 0 and m.route_attempts == 2
    and m.routes_accepted == 2 and #(m.offers or {}) == 2
  events = {}
  advance(1)
  ke_onBusRoute(0, route_payload(shifted_linear(1000)) .. "|" .. tostring(m.search_id))
  local matchingIdOk = m.route_attempts == 3 and m.routes_accepted == 3
    and #(m.offers or {}) == 3
  m.offers = {}
  events = {}; sent = {}
  ke_onBusRouteFailed(0, "fail|no_id")
  local failSeenIgnored = st.bus_missions[0] == m and #events == 0 and #sent == 0
  advance(1)
  events = {}; sent = {}
  ke_onBusRouteFailed(0, "fail|with_id|" .. tostring(m.search_id))
  local p = bus_error_parts(0)
  local failAccepted = st.bus_missions[0] == nil and p[1] == "bus_error"
    and p[2] == "fail" and p[3] == "with_id"
  report("bus_search_protocol_sticky_and_reset",
    newSearchOk and legacyOk and idOk and afterSeenIgnored
      and matchingIdOk and failSeenIgnored and failAccepted,
    "newSearch=" .. tostring(newSearchOk) .. " legacy=" .. tostring(legacyOk)
      .. " id=" .. tostring(idOk) .. " ignored=" .. tostring(afterSeenIgnored)
      .. " match=" .. tostring(matchingIdOk)
      .. " failSeen=" .. tostring(failSeenIgnored)
      .. " fail=" .. tostring(failAccepted))
end

do
  local KE = ke_module()
  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local routeId = offers[1].line_id
  local m = state_ref().bus_missions[0]
  write_file(configPath, "bus_route_max_km=1\n")
  KE.mission.loadConfig()
  events = {}
  KE.bus.refreshRouteMissions(state_ref().bus_routes[routeId])
  local empty = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local refreshOk = state_ref().bus_missions[0] == nil and #empty == 0
    and last_event_for(0, "bus_offers|") ~= nil
    and last_event_for(0, "bus_idle|0|0") ~= nil
    and #(m.offers or {}) == 0
  write_file(configPath, "")
  KE.mission.loadConfig()

  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  start_bus(0, "bus", 20)
  local offers2 = submit_route(0, LINEAR)
  write_file(configPath, "bus_route_max_km=1\n")
  KE.mission.loadConfig()
  events = {}
  ke_onBusAccept(0, offers2[1].offer_id .. "|0")
  local p = bus_error_parts(0)
  local empty2 = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local acceptOk = state_ref().bus_missions[0] == nil and #empty2 == 0
    and last_event_for(0, "bus_idle|0|0") ~= nil
    and p[1] == "bus_error" and p[2] == "offer_invalid" and p[3] == "limit"
    and last_event_for(0, "bus_start|") == nil
  write_file(configPath, "")
  KE.mission.loadConfig()
  report("bus_offer_removal_ends_browsing", refreshOk and acceptOk,
    "refresh=" .. tostring(refreshOk) .. " accept=" .. tostring(acceptOk)
      .. " err=" .. table.concat(p, ","))
end

do
  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  ke_onMissionStart(0, "taxi|150|covet")
  ke_onMissionRoute(0, "100|200|5|P|700|200|5|D|1200|90")
  local st = state_ref()
  local oldM = st.missions[0]
  st.mission_orders = st.mission_orders or {}
  st.mission_orders["ord_res"] = { id = "ord_res", reserved_by = 0, format = "taxi" }
  oldM.chained_order_id = "ord_res"
  local oldOffers = #(oldM.offers or {})
  events = {}; sent = {}
  start_bus(0, "covet", 20)
  local busErr = bus_error_parts(0)
  local taxiBusReject = oldOffers > 0 and st.missions[0] == oldM
    and oldM.stage == "browsing" and #(oldM.offers or {}) == oldOffers
    and st.mission_orders["ord_res"].reserved_by == 0
    and st.bus_missions[0] == nil
    and busErr[1] == "bus_error" and busErr[2] == "wrong_class"
    and last_event_for(0, "abandoned|idle") == nil
  events = {}; sent = {}
  ke_onMissionStart(0, "delivery|150|covet")
  local e2 = split_payload(last_event_for(0, "error|"))
  local taxiDelClass = st.missions[0] == oldM
    and st.mission_orders["ord_res"].reserved_by == 0
    and e2[1] == "error" and e2[2] == "wrong_class"
    and last_event_for(0, "abandoned|idle") == nil
  local savedVehicle = vehicles[0]
  vehicles[0] = nil
  events = {}; sent = {}
  ke_onMissionStart(0, "delivery|150|pickup")
  local e3 = split_payload(last_event_for(0, "error|"))
  local taxiDelPos = st.missions[0] == oldM
    and st.mission_orders["ord_res"].reserved_by == 0
    and e3[1] == "error" and e3[2] == "no_position"
    and last_event_for(0, "abandoned|idle") == nil
  vehicles[0] = savedVehicle
  report("bus_start_and_mission_reject_preserves_taxi_browsing",
    taxiBusReject and taxiDelClass and taxiDelPos,
    "bus=" .. tostring(taxiBusReject) .. " class=" .. tostring(taxiDelClass)
      .. " pos=" .. tostring(taxiDelPos)
      .. " busErr=" .. table.concat(busErr, ",")
      .. " e2=" .. table.concat(e2, ",") .. " e3=" .. table.concat(e3, ","))
  st.mission_orders["ord_res"] = nil
  ke_onMissionAbandon(0, "")
end

do
  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local st = state_ref()
  local oldBus = st.bus_missions[0]
  local oldOffer = offers[1].offer_id
  events = {}; sent = {}
  ke_onMissionStart(0, "delivery|150|covet")
  local e1 = split_payload(last_event_for(0, "error|"))
  local busClass = st.bus_missions[0] == oldBus and oldBus.stage == "browsing"
    and #(oldBus.offers or {}) == 1 and oldBus.offers[1].offer_id == oldOffer
    and st.missions[0] == nil and e1[1] == "error" and e1[2] == "wrong_class"
    and last_event_for(0, "bus_idle|") == nil
  local savedVehicle = vehicles[0]
  vehicles[0] = nil
  events = {}; sent = {}
  ke_onMissionStart(0, "delivery|150|pickup")
  local e2 = split_payload(last_event_for(0, "error|"))
  local busPos = st.bus_missions[0] == oldBus and oldBus.stage == "browsing"
    and #(oldBus.offers or {}) == 1 and oldBus.offers[1].offer_id == oldOffer
    and st.missions[0] == nil and e2[1] == "error" and e2[2] == "no_position"
    and last_event_for(0, "bus_idle|") == nil
  vehicles[0] = savedVehicle
  events = {}; sent = {}
  ke_onMissionStart(0, "delivery|150|pickup")
  local switched = st.bus_missions[0] == nil and st.missions[0] ~= nil
    and st.missions[0].stage == "browsing"
    and last_event_for(0, "bus_idle|0|0") ~= nil
  report("mission_start_validation_preserves_bus_browsing",
    busClass and busPos and switched,
    "class=" .. tostring(busClass) .. " pos=" .. tostring(busPos)
      .. " switched=" .. tostring(switched)
      .. " e1=" .. table.concat(e1, ",") .. " e2=" .. table.concat(e2, ","))
  ke_onMissionAbandon(0, "")
end

do
  local function lineRoute(approx, dist, leg, eta)
    return {
      kind = "linear", approx = approx,
      dirA = "Exact-Out", distA = dist, etaA = eta,
      stopsA = stopRec(0, 0, 5, "s", 0, "A") .. ";"
        .. stopRec(1000, 0, 5, "f", leg, "B"),
      dirB = "Exact-Back", distB = dist, etaB = eta,
      stopsB = stopRec(1000, 0, 5, "s", 0, "B") .. ";"
        .. stopRec(0, 0, 5, "f", leg, "A"),
    }
  end
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  set_vehicle(1, 0, 0, 5)
  start_bus(0, "bus", 20)
  start_bus(1, "bus", 20)
  local offers0 = submit_route(0, lineRoute(0, 1000, 1000, 100))
  local routeId = offers0[1].line_id
  local fileBefore = read_file(routesPath)
  events = {}
  local offers1 = submit_route(1, lineRoute(1, 1500, 1500, 150))
  local route = state_ref().bus_routes[routeId]
  local approxNoChange = route ~= nil and route.approx == 0
    and route.version == 1 and route.directions[1].distance == 1000
    and route.directions[1].stops[2].leg_m == 1000
    and read_file(routesPath) == fileBefore
    and last_event_for(0, "bus_offers|") == nil
    and #offers1 == 1 and offers1[1].approx == 0
    and offers1[1].distance == 1000 and offers1[1].line_id == routeId
  report("bus_approx_duplicate_does_not_overwrite_exact", approxNoChange,
    "route=" .. tostring(route and route.approx)
      .. " v=" .. tostring(route and route.version)
      .. " dist=" .. tostring(route and route.directions and route.directions[1].distance)
      .. " offers=" .. tostring(#offers1)
      .. " offerApprox=" .. tostring(offers1[1] and offers1[1].approx)
      .. " fileSame=" .. tostring(read_file(routesPath) == fileBefore))

  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offA = submit_route(0, APPROX)
  local idA = offA[1].line_id
  local exactApprox = {
    kind = "linear", approx = 0,
    dirA = APPROX.dirA, distA = 1000, etaA = 200, stopsA = APPROX.stopsA,
    dirB = APPROX.dirB, distB = 1000, etaB = 200, stopsB = APPROX.stopsB,
  }
  events = {}
  local offE = submit_route(0, exactApprox)
  local rA = state_ref().bus_routes[idA]
  local latestE = offE[#offE]
  local toExactOk = rA ~= nil and rA.approx == 0 and rA.version == 2
    and latestE ~= nil and latestE.line_id == idA and latestE.approx == 0

  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offL = submit_route(0, lineRoute(0, 3000, 3000, 300))
  local idL = offL[1].line_id
  write_file(configPath, "bus_route_max_km=2\n")
  ke_module().mission.loadConfig()
  events = {}
  local offU = submit_route(0, lineRoute(1, 1500, 1500, 200))
  local rU = state_ref().bus_routes[idL]
  local invalidExactUpdated = rU ~= nil and rU.approx == 1 and rU.version == 2
    and rU.directions[1].distance == 1500
    and offU[1] ~= nil and offU[1].approx == 1
  write_file(configPath, "")
  ke_module().mission.loadConfig()
  report("bus_approx_to_exact_and_invalid_limit_updates",
    toExactOk and invalidExactUpdated,
    "toExact=" .. tostring(toExactOk) .. " invalidUpdated=" .. tostring(invalidExactUpdated))
end

do
  local KE = ke_module()
  local mapKey = KE.bus.mapKey()
  reset_state(true)
  local st = state_ref()
  local stopsA100 = "0.0,0.0,5.0,s,0.0,A;100.0,0.0,5.0,f,100.0,B"
  local stopsB100 = "100.0,0.0,5.0,s,0.0,B;0.0,0.0,5.0,f,100.0,A"
  local function row(fields) return table.concat(fields, "|") end
  local validRow = row({ "r", "1", mapKey, "1", "linear", "sig-valid", "0", "1000", "1",
    "Valid-Out", "100.0", "30", stopsA100, "Valid-Back", "100.0", "30", stopsB100 })
  local ringOpenA = table.concat({
    stopRec(0, 0, 5, "s", 0, "A"), stopRec(200, 0, 5, "m", 200, "B"),
    stopRec(400, 0, 5, "m", 200, "C"), stopRec(600, 0, 5, "f", 200, "D"),
  }, ";")
  local ringOpenB = table.concat({
    stopRec(600, 0, 5, "s", 0, "D"), stopRec(400, 0, 5, "m", 200, "C"),
    stopRec(200, 0, 5, "m", 200, "B"), stopRec(0, 0, 5, "f", 200, "A"),
  }, ";")
  local openRingRow = row({ "r", "2", mapKey, "2", "ring", "sig-open", "0", "1000", "1",
    "Open-Fwd", "600.0", "100", ringOpenA, "Open-Rev", "600.0", "100", ringOpenB })
  local badFlagsA = "0.0,0.0,5.0,s,0.0,A;100.0,0.0,5.0,m,100.0,B"
  local badFlagsB = "100.0,0.0,5.0,s,0.0,B;0.0,0.0,5.0,m,100.0,A"
  local badFlagsRow = row({ "r", "3", mapKey, "3", "linear", "sig-flags", "0", "1000", "1",
    "Bad-Out", "100.0", "30", badFlagsA, "Bad-Back", "100.0", "30", badFlagsB })
  local etaNewRow = row({ "r", "4", mapKey, "4", "linear", "sig-eta-new", "0", "1000", "1",
    "Eta-Out", "100.0", "10", stopsA100, "Eta-Back", "100.0", "10", stopsB100 })
  local stopsA200 = "0.0,0.0,5.0,s,0.0,A;200.0,0.0,5.0,f,200.0,B"
  local stopsB200 = "200.0,0.0,5.0,s,0.0,B;0.0,0.0,5.0,f,200.0,A"
  local etaChangedRow = row({ "r", "5", mapKey, "5", "linear", "sig-changed", "0", "1000", "1",
    "Chg-Out", "200.0", "10", stopsA200, "Chg-Back", "200.0", "10", stopsB200 })
  local badGeomA = "0.0,0.0,5.0,s,0.0,A;100.0,0.0,5.0,f,700.0,B"
  local badGeomB = "100.0,0.0,5.0,s,0.0,B;0.0,0.0,5.0,f,700.0,A"
  local badGeomRow = row({ "r", "6", mapKey, "6", "linear", "sig-geom", "0", "1000", "1",
    "Geom-Out", "700.0", "100", badGeomA, "Geom-Back", "700.0", "100", badGeomB })
  local mismatchA = "0.0,0.0,5.0,s,0.0,A;100.0,0.0,5.0,f,100.0,B"
  local mismatchB = "900.0,0.0,5.0,s,0.0,C;800.0,0.0,5.0,f,100.0,D"
  local mismatchRow = row({ "r", "8", mapKey, "8", "linear", "sig-mismatch", "0", "1000", "1",
    "Mis-Out", "100.0", "30", mismatchA, "Mis-Back", "100.0", "30", mismatchB })
  st.bus_routes[4] = {
    id = 4, map_key = mapKey, line_no = 4, kind = "linear", signature = "sig-eta-new",
    approx = 0, created_at = 1000, uses = 1, version = 3,
    directions = {
      { dir = "Eta-Out", distance = 100, eta = 30, stops = {
        { x = 0, y = 0, z = 5, flags = "s", leg_m = 0, label = "A" },
        { x = 100, y = 0, z = 5, flags = "f", leg_m = 100, label = "B" } } },
      { dir = "Eta-Back", distance = 100, eta = 30, stops = {
        { x = 100, y = 0, z = 5, flags = "s", leg_m = 0, label = "B" },
        { x = 0, y = 0, z = 5, flags = "f", leg_m = 100, label = "A" } } },
    },
  }
  st.bus_routes[5] = {
    id = 5, map_key = mapKey, line_no = 5, kind = "linear", signature = "sig-changed",
    approx = 0, created_at = 1000, uses = 1, version = 4,
    directions = {
      { dir = "Chg-Out", distance = 100, eta = 30, stops = {
        { x = 0, y = 0, z = 5, flags = "s", leg_m = 0, label = "A" },
        { x = 100, y = 0, z = 5, flags = "f", leg_m = 100, label = "B" } } },
      { dir = "Chg-Back", distance = 100, eta = 30, stops = {
        { x = 100, y = 0, z = 5, flags = "s", leg_m = 0, label = "B" },
        { x = 0, y = 0, z = 5, flags = "f", leg_m = 100, label = "A" } } },
    },
  }
  st.bus_route_sigs["sig-changed"] = 5
  st.bus_route_seq = 5
  write_file(routesPath, "s|20\nm|" .. mapKey .. "|2\n"
    .. validRow .. "\n" .. openRingRow .. "\n" .. badFlagsRow .. "\n"
    .. etaNewRow .. "\n" .. etaChangedRow .. "\n" .. badGeomRow .. "\n"
    .. mismatchRow .. "\n")
  local loaded = KE.bus.loadRoutes()
  st = state_ref()
  local validCount = 0
  for _ in pairs(st.bus_routes) do validCount = validCount + 1 end
  local validationOk = loaded and validCount == 1 and st.bus_routes[1] ~= nil
    and st.bus_routes[2] == nil and st.bus_routes[3] == nil and st.bus_routes[4] == nil
    and st.bus_routes[5] == nil and st.bus_routes[6] == nil and st.bus_routes[8] == nil
    and st.bus_routes[1].directions[1].eta == 30

  reset_state(true)
  st = state_ref()
  local legacyRow = row({ "r", "7", mapKey, "7", "linear", "sig-legacy", "0", "1000", "1",
    "Legacy-Out", "100.0", "10", stopsA100, "Legacy-Back", "100.0", "10", stopsB100 })
  st.bus_routes[7] = {
    id = 7, map_key = mapKey, line_no = 7, kind = "linear", signature = "sig-legacy",
    approx = 0, created_at = 1000, uses = 1, version = 5,
    directions = {
      { dir = "Legacy-Out", distance = 100, eta = 10, stops = {
        { x = 0, y = 0, z = 5, flags = "s", leg_m = 0, label = "A" },
        { x = 100, y = 0, z = 5, flags = "f", leg_m = 100, label = "B" } } },
      { dir = "Legacy-Back", distance = 100, eta = 10, stops = {
        { x = 100, y = 0, z = 5, flags = "s", leg_m = 0, label = "B" },
        { x = 0, y = 0, z = 5, flags = "f", leg_m = 100, label = "A" } } },
    },
  }
  st.bus_route_sigs["sig-legacy"] = 7
  st.bus_route_seq = 7
  write_file(routesPath, "s|7\nm|" .. mapKey .. "|8\n" .. legacyRow .. "\n")
  local loadedLegacy = KE.bus.loadRoutes()
  st = state_ref()
  local legacyOk = loadedLegacy and st.bus_routes[7] ~= nil
    and st.bus_routes[7].version == 5
    and st.bus_routes[7].directions[1].eta == 10
    and st.bus_routes[7].directions[2].eta == 10
  report("bus_reload_validates_stored_routes", validationOk and legacyOk,
    "valid=" .. tostring(validationOk) .. " count=" .. tostring(validCount)
      .. " legacy=" .. tostring(legacyOk))
end

do
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local routeId = offers[1].line_id
  events = {}
  local sp1 = accept_offer(0, offers, 1, 0)
  events = {}
  local res1 = complete_trip(0, sp1, 21)
  local cont1 = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  events = {}
  ke_onBusContinue(0, cont1.offer_id)
  local sp2 = parse_bus_start(last_event_for(0, "bus_start|"))
  local m = state_ref().bus_missions[0]
  local activeOk = sp2 ~= nil and m ~= nil and m.stage == "active"
    and m.route_version == 1
  local route = state_ref().bus_routes[routeId]
  local newRow = table.concat({
    "r", tostring(routeId), route.map_key, "5", "ring", route.signature, "0",
    tostring(route.created_at or 1000), tostring(route.uses or 1),
    RING.dirA, tostring(RING.distA), tostring(RING.etaA), RING.stopsA,
    RING.dirB, tostring(RING.distB), tostring(RING.etaB), RING.stopsB,
  }, "|")
  local kept = {}
  for line in read_file(routesPath):gmatch("[^\n]+") do
    local rid = line:match("^r|([^|]+)")
    if rid and tonumber(rid) == routeId then kept[#kept + 1] = newRow
    else kept[#kept + 1] = line end
  end
  write_file(routesPath, table.concat(kept, "\n") .. "\n")
  events = {}
  local loaded = ke_module().bus.loadRoutes()
  local newRoute = state_ref().bus_routes[routeId]
  local changed = loaded and newRoute ~= nil and newRoute.version == 2
    and newRoute.line_no == 5 and newRoute.kind == "ring"
  events = {}
  local res2 = complete_trip(0, sp2, 21)
  local noCont = res2 ~= nil and res2.reason == "completed"
    and last_event_for(0, "bus_continuation|none") ~= nil
    and state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].continuation == nil
  events = {}
  ke_onBusContinue(0, cont1.offer_id)
  local err = bus_error_parts(0)
  local rejected = err[1] == "bus_error"
    and (err[2] == "no_continuation" or err[2] == "continuation_invalid")
    and last_event_for(0, "bus_start|") == nil
    and state_ref().bus_missions[0] ~= nil
    and state_ref().bus_missions[0].stage == "result"
  report("bus_continuation_revoked_by_line_identity_change",
    res1 ~= nil and res1.reason == "completed" and cont1 ~= nil
      and sp2 ~= nil and activeOk and changed and noCont and rejected,
    "res1=" .. tostring(res1 and res1.reason) .. " active=" .. tostring(activeOk)
      .. " changed=" .. tostring(changed) .. " noCont=" .. tostring(noCont)
      .. " rejected=" .. tostring(rejected) .. " err=" .. table.concat(err, ","))
end

do
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local tolStopsA = table.concat({
    stopRec(0, 0, 5, "s", 0, "S1"),
    stopRec(333.2, 0, 5, "m", 333.2, "S2"),
    stopRec(666.4, 0, 5, "m", 333.2, "S3"),
    stopRec(999.6, 0, 5, "f", 333.2, "S4"),
  }, ";")
  local tolStopsB = table.concat({
    stopRec(999.6, 0, 5, "s", 0, "S4"),
    stopRec(666.4, 0, 5, "m", 333.2, "S3"),
    stopRec(333.2, 0, 5, "m", 333.2, "S2"),
    stopRec(0, 0, 5, "f", 333.2, "S1"),
  }, ";")
  local tolRoute = {
    kind = "linear", approx = 0,
    dirA = "Tol-Out", distA = 1000.6, etaA = 100, stopsA = tolStopsA,
    dirB = "Tol-Back", distB = 1000.6, etaB = 100, stopsB = tolStopsB,
  }
  events = {}
  local offers = submit_route(0, tolRoute)
  local offer = offers[1]
  local st = state_ref()
  local routeId = offer and offer.line_id
  local route = routeId and st.bus_routes[routeId]
  local acceptedRoute = offer ~= nil and route ~= nil
    and route.directions[1].distance == 1000.6
    and math.abs(route.directions[1].stops[2].leg_m - 333.2) < 1e-9
    and math.abs(route.directions[1].stops[3].leg_m - 333.2) < 1e-9
    and math.abs(route.directions[1].stops[4].leg_m - 333.2) < 1e-9
  local KE = ke_module()
  local persisted = KE.bus.persistRoutes()
  st.bus_routes, st.bus_route_sigs, st.bus_line_next = {}, {}, {}
  st.bus_route_seq = 0
  st.bus_route_version_seq = 0
  local loaded = KE.bus.loadRoutes()
  local reloaded = routeId and st.bus_routes[routeId]
  local reloadOk = persisted and loaded and reloaded ~= nil
    and reloaded.directions[1].distance == 1000.6
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local acceptOk = reloadOk and sp ~= nil
    and st.bus_missions[0] ~= nil and st.bus_missions[0].stage == "active"
    and st.bus_missions[0].distance == 1000.6
  report("bus_route_distance_sum_tenths_tolerance",
    acceptedRoute and reloadOk and acceptOk,
    "route=" .. tostring(acceptedRoute) .. " reload=" .. tostring(reloadOk)
      .. " accept=" .. tostring(acceptOk)
      .. " dist=" .. tostring(st.bus_missions[0] and st.bus_missions[0].distance))
end

do
  local KE = ke_module()
  local function long90()
    return {
      kind = "linear", approx = 0,
      dirA = "Old-Out", distA = 90000, etaA = 3000,
      stopsA = stopRec(0, 0, 5, "s", 0, "A") .. ";" .. stopRec(30000, 0, 5, "f", 90000, "B"),
      dirB = "Old-Back", distB = 90000, etaB = 3000,
      stopsB = stopRec(30000, 0, 5, "s", 0, "B") .. ";" .. stopRec(0, 0, 5, "f", 90000, "A"),
    }
  end
  reset_state(true)
  write_file(configPath, "bus_route_max_km=100\n")
  KE.mission.loadConfig()
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, long90())
  local offer = offers[1]
  local routeId = offer and offer.line_id
  local st = state_ref()
  local route = routeId and st.bus_routes[routeId]
  local persisted = KE.bus.persistRoutes()
  local fileBefore = read_file(routesPath)
  write_file(configPath, "bus_route_max_km=50\n")
  KE.mission.loadConfig()
  local loaded = KE.bus.loadRoutes()
  local routeAfter = routeId and st.bus_routes[routeId]
  local survives = persisted and loaded and routeAfter ~= nil
    and routeAfter.directions[1].distance == 90000
    and routeAfter.version == route.version
    and fileBefore:find("90000.0", 1, true) ~= nil
  local persistedAgain = KE.bus.persistRoutes()
  local fileAfter = read_file(routesPath)
  local keptOnDisk = persistedAgain and fileAfter:find("90000.0", 1, true) ~= nil
  local cfg = KE.mission.config or KE.mission.defaultConfig()
  local notAllowed = not KE.bus.directionAllowed(routeAfter.directions[1], routeAfter.kind, cfg)
  local browsing = st.bus_missions[0]
  local noOffer = browsing ~= nil
    and KE.bus.makeOffer(0, browsing, routeAfter, 0) == nil
  events = {}
  ke_onBusAccept(0, offer.offer_id .. "|0")
  local err = bus_error_parts(0)
  local acceptRejected = err[1] == "bus_error" and err[2] == "offer_invalid"
    and err[3] == "limit" and last_event_for(0, "bus_start|") == nil
    and st.bus_missions[0] == nil
  write_file(configPath, "bus_route_max_km=100\n")
  KE.mission.loadConfig()
  local loadedUp = KE.bus.loadRoutes()
  st = state_ref()
  start_bus(0, "bus", 20)
  local offersUp = submit_route(0, long90())
  local upOffer = offersUp[1]
  events = {}
  local spUp = accept_offer(0, offersUp, 1, 0)
  local availableAgain = loadedUp and upOffer ~= nil and upOffer.line_id == routeId
    and upOffer.distance == 90000 and spUp ~= nil
    and st.bus_missions[0] ~= nil and st.bus_missions[0].stage == "active"
  write_file(configPath, "")
  KE.mission.loadConfig()
  report("bus_load_keeps_line_under_current_limit",
    survives and keptOnDisk and notAllowed and noOffer
      and acceptRejected and availableAgain,
    "survives=" .. tostring(survives) .. " disk=" .. tostring(keptOnDisk)
      .. " allowed=" .. tostring(not notAllowed) .. " noOffer=" .. tostring(noOffer)
      .. " rej=" .. tostring(acceptRejected) .. " again=" .. tostring(availableAgain)
      .. " err=" .. table.concat(err, ","))
end

do
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local routeId = offers[1].line_id
  local st = state_ref()
  local route = st.bus_routes[routeId]
  local v1 = route.version
  local lineNo = route.line_no
  local signature = route.signature
  local mapKey = route.map_key
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  local m = st.bus_missions[0]
  local activeBefore = sp ~= nil and m ~= nil and m.stage == "active"
    and m.route_version == v1
  local meta = {}
  for line in read_file(routesPath):gmatch("[^\n]+") do
    local rid = line:match("^r|([^|]+)")
    if not (rid and tonumber(rid) == routeId) then meta[#meta + 1] = line end
  end
  local metaText = table.concat(meta, "\n") .. (#meta > 0 and "\n" or "")
  write_file(routesPath, metaText)
  local loadedGap = ke_module().bus.loadRoutes()
  local missingGap = loadedGap and st.bus_routes[routeId] == nil
    and st.bus_missions[0] == m and m.stage == "active"
  local changedA = stopRec(0, 0, 5, "s", 0, "A") .. ";"
    .. stopRec(2000, 0, 5, "f", 2000, "B")
  local changedB = stopRec(2000, 0, 5, "s", 0, "B") .. ";"
    .. stopRec(0, 0, 5, "f", 2000, "A")
  local changedRow = table.concat({
    "r", tostring(routeId), mapKey, tostring(lineNo), "linear", signature, "0",
    tostring(route.created_at or 1000), tostring(route.uses or 1),
    "Changed-Out", "2000.0", "200", changedA,
    "Changed-Back", "2000.0", "200", changedB,
  }, "|")
  write_file(routesPath, metaText .. changedRow .. "\n")
  local loadedAgain = ke_module().bus.loadRoutes()
  local restored = st.bus_routes[routeId]
  local versionAdvanced = loadedAgain and restored ~= nil
    and restored.version > v1 and restored.line_no == lineNo
    and restored.kind == "linear"
  events = {}
  local res = complete_trip(0, sp, 21)
  local noCont = res ~= nil and res.reason == "completed"
    and last_event_for(0, "bus_continuation|none") ~= nil
    and st.bus_missions[0] ~= nil and st.bus_missions[0].continuation == nil
  events = {}
  ke_onBusContinue(0, "c1")
  local err = bus_error_parts(0)
  local rejected = err[1] == "bus_error" and err[2] == "no_continuation"
    and last_event_for(0, "bus_start|") == nil
  report("bus_route_version_seq_survives_delete_and_reload",
    activeBefore and missingGap and versionAdvanced and noCont and rejected,
    "active=" .. tostring(activeBefore) .. " gap=" .. tostring(missingGap)
      .. " ver=" .. tostring(restored and restored.version) .. "/" .. tostring(v1)
      .. " noCont=" .. tostring(noCont) .. " rej=" .. tostring(rejected)
      .. " err=" .. table.concat(err, ","))
end

do
  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  start_bus(0, "bus", 20)
  local st = state_ref()
  local m = st.bus_missions[0]
  local sid1 = m.search_id
  events = {}; sent = {}
  start_bus(0, "covet", 20)
  local err = bus_error_parts(0)
  local wrongKept = err[1] == "bus_error" and err[2] == "wrong_class"
    and last_event_for(0, "bus_request|") == nil
    and st.bus_missions[0] == m and m.stage == "browsing"
    and m.search_id == sid1 and m.model == "bus" and m.capacity == 20
    and m.origin ~= nil and m.origin.x == 100 and m.origin.y == 200
  advance(5)
  set_vehicle(0, 500, 600, 7)
  events = {}; sent = {}
  local KE = ke_module()
  start_bus(0, "citybus", 4, 250)
  local m2 = st.bus_missions[0]
  local req = split_payload(last_event_for(0, "bus_request|"))
  local replacedOk = m2 ~= nil and m2 ~= m and m2.stage == "browsing"
    and m2.search_id ~= sid1 and req[5] == m2.search_id
    and m2.model == "citybus" and m2.carModel == "citybus"
    and m2.capacity == 4 and m2.hp == 250
    and m2.origin ~= nil and m2.origin.x == 500
    and m2.origin.y == 600 and m2.origin.z == 7
    and m2.map_key == KE.bus.mapKey() and m2.started_at == fake_now
    and #(m2.offers or {}) == 0 and m2.routes_accepted == 0
    and m2.route_attempts == 0 and last_event_for(0, "bus_error|") == nil
  report("bus_repeat_start_validates_new_bus_without_offers",
    wrongKept and replacedOk,
    "wrong=" .. tostring(wrongKept) .. " replaced=" .. tostring(replacedOk)
      .. " err=" .. table.concat(err, ",")
      .. " model=" .. tostring(m2 and m2.model)
      .. " cap=" .. tostring(m2 and m2.capacity)
      .. " sid=" .. tostring(m2 and m2.search_id) .. "/" .. tostring(sid1))
end

do
  local KE = ke_module()
  reset_state(true)
  set_vehicle(0, 100, 200, 5)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  write_file(configPath, "bus_route_max_km=1\n")
  KE.mission.loadConfig()
  events = {}
  ke_onBusAccept(0, offers[1].offer_id .. "|0")
  local order = {}
  for _, ev in ipairs(events) do
    if ev.pid == 0 and ev.event == "ke_mission" then
      local d = tostring(ev.data or "")
      if d:sub(1, 11) == "bus_offers|" then order[#order + 1] = "offers"
      elseif d:sub(1, 9) == "bus_idle|" then order[#order + 1] = "idle"
      elseif d:sub(1, 10) == "bus_error|" then order[#order + 1] = "error" end
    end
  end
  local p = bus_error_parts(0)
  local ok = #order == 3 and order[1] == "offers" and order[2] == "idle"
    and order[3] == "error" and p[1] == "bus_error" and p[2] == "offer_invalid"
    and p[3] == "limit" and state_ref().bus_missions[0] == nil
  write_file(configPath, "")
  KE.mission.loadConfig()
  report("bus_accept_last_offer_error_after_idle", ok,
    "order=" .. table.concat(order, ",") .. " err=" .. table.concat(p, ","))
end

do
  local KE = ke_module()
  local function rewriteRouteMap(routeId, newMapKey)
    local st = state_ref()
    local route = st.bus_routes[routeId]
    local mapKey = KE.bus.cleanMapKey(newMapKey)
    local newRow = table.concat({
      "r", tostring(route.id), mapKey, tostring(route.line_no), route.kind,
      route.signature, tostring(route.approx or 0),
      tostring(route.created_at or 1000), tostring(route.uses or 1),
      route.directions[1].dir,
      string.format("%.1f", tonumber(route.directions[1].distance) or 0),
      tostring(math.floor(tonumber(route.directions[1].eta) or 10)),
      KE.bus.encodeStops(route.directions[1].stops),
      route.directions[2].dir,
      string.format("%.1f", tonumber(route.directions[2].distance) or 0),
      tostring(math.floor(tonumber(route.directions[2].eta) or 10)),
      KE.bus.encodeStops(route.directions[2].stops),
    }, "|")
    local kept = {}
    for line in read_file(routesPath):gmatch("[^\n]+") do
      local rid = line:match("^r|([^|]+)")
      if rid and tonumber(rid) == routeId then kept[#kept + 1] = newRow
      else kept[#kept + 1] = line end
    end
    write_file(routesPath, table.concat(kept, "\n") .. "\n")
  end

  -- (a) completed trip: map_key-only reload bumps version, revokes continuation.
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers = submit_route(0, LINEAR)
  local routeId = offers[1].line_id
  local route = state_ref().bus_routes[routeId]
  local v1 = route.version
  local map1 = route.map_key
  events = {}
  local sp = accept_offer(0, offers, 1, 0)
  events = {}
  local res = complete_trip(0, sp, 21)
  local cont = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  local hadCont = res ~= nil and res.reason == "completed" and cont ~= nil
  local newMap = "reload_map_completed"
  rewriteRouteMap(routeId, newMap)
  events = {}
  local loaded = KE.bus.loadRoutes()
  local r2 = state_ref().bus_routes[routeId]
  local m = state_ref().bus_missions[0]
  local bumped = loaded and r2 ~= nil and r2.map_key == newMap
    and r2.version > v1 and map1 ~= newMap
  local revoked = m ~= nil and m.stage == "result" and m.continuation == nil
    and last_event_for(0, "bus_continuation|none") ~= nil
  events = {}
  ke_onBusContinue(0, cont and cont.offer_id or "c")
  local err = bus_error_parts(0)
  local rejected = err[1] == "bus_error"
    and last_event_for(0, "bus_start|") == nil

  -- active trip: map_key-only reload bumps version and finish gives no continuation.
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers2 = submit_route(0, LINEAR)
  local routeId2 = offers2[1].line_id
  local rA = state_ref().bus_routes[routeId2]
  local v1b = rA.version
  events = {}
  local sp2 = accept_offer(0, offers2, 1, 0)
  local m2 = state_ref().bus_missions[0]
  local activeOk = sp2 ~= nil and m2 ~= nil and m2.stage == "active"
  local newMap2 = "reload_map_active"
  rewriteRouteMap(routeId2, newMap2)
  events = {}
  local loaded2 = KE.bus.loadRoutes()
  local rB = state_ref().bus_routes[routeId2]
  local activeStill = state_ref().bus_missions[0] == m2 and m2.stage == "active"
  local bumped2 = loaded2 and rB ~= nil and rB.map_key == newMap2
    and rB.version > v1b
  events = {}
  local res2 = complete_trip(0, sp2, 21)
  local activeM = state_ref().bus_missions[0]
  local noCont = res2 ~= nil and res2.reason == "completed"
    and last_event_for(0, "bus_continuation|none") ~= nil
    and activeM ~= nil and activeM.continuation == nil
  report("bus_map_key_change_bumps_version_and_revokes_continuation",
    hadCont and bumped and revoked and rejected
      and activeOk and activeStill and bumped2 and noCont,
    "cont=" .. tostring(hadCont) .. " bumped=" .. tostring(bumped)
      .. " revoked=" .. tostring(revoked) .. " rej=" .. tostring(rejected)
      .. " active=" .. tostring(activeOk and activeStill)
      .. " bumped2=" .. tostring(bumped2) .. " noCont=" .. tostring(noCont)
      .. " err=" .. table.concat(err, ","))

  -- (b1) browsing offer on the changed line is removed and the empty session closes.
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers3 = submit_route(0, LINEAR)
  local routeId3 = offers3[1].line_id
  local v3 = state_ref().bus_routes[routeId3].version
  local browseMap = "reload_map_browse"
  rewriteRouteMap(routeId3, browseMap)
  events = {}
  local loaded3 = KE.bus.loadRoutes()
  local r3 = state_ref().bus_routes[routeId3]
  local prunedOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local pruneOk = loaded3 and r3 ~= nil and r3.map_key == browseMap
    and r3.version > v3 and state_ref().bus_missions[0] == nil
    and last_event_for(0, "bus_offers|") ~= nil and #prunedOffers == 0
    and last_event_for(0, "bus_idle|0|0") ~= nil
  report("bus_map_key_change_prunes_browsing_offer", pruneOk,
    "loaded=" .. tostring(loaded3) .. " version=" .. tostring(r3 and r3.version)
      .. " alive=" .. tostring(state_ref().bus_missions[0] ~= nil)
      .. " offers=" .. tostring(#prunedOffers))

  -- (b2) accept rejects a route whose map_key no longer matches the current map.
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers4 = submit_route(0, LINEAR)
  local routeId4 = offers4[1].line_id
  state_ref().bus_routes[routeId4].map_key = "M2_DIRECT"
  events = {}
  ke_onBusAccept(0, offers4[1].offer_id .. "|0")
  local acceptErr = bus_error_parts(0)
  local acceptOffers = parse_bus_offers(last_event_for(0, "bus_offers|"))
  local acceptMapOk = acceptErr[1] == "bus_error" and acceptErr[2] == "offer_invalid"
    and acceptErr[3] == "map_changed" and state_ref().bus_missions[0] == nil
    and #acceptOffers == 0 and last_event_for(0, "bus_idle|0|0") ~= nil
    and last_event_for(0, "bus_start|") == nil

  -- (b3) continue rejects a continuation whose route map_key no longer matches.
  reset_state(true)
  set_vehicle(0, 0, 0, 5)
  start_bus(0, "bus", 20)
  local offers5 = submit_route(0, LINEAR)
  local routeId5 = offers5[1].line_id
  events = {}
  local sp5 = accept_offer(0, offers5, 1, 0)
  events = {}
  complete_trip(0, sp5, 21)
  local cont5 = parse_bus_continuation(last_event_for(0, "bus_continuation|"))
  state_ref().bus_routes[routeId5].map_key = "M2_DIRECT"
  events = {}
  ke_onBusContinue(0, cont5 and cont5.offer_id or "c")
  local contErr = bus_error_parts(0)
  local resultM = state_ref().bus_missions[0]
  local contMapOk = cont5 ~= nil and contErr[1] == "bus_error"
    and contErr[2] == "continuation_invalid" and contErr[3] == "map_changed"
    and last_event_for(0, "bus_continuation|none") ~= nil
    and resultM ~= nil and resultM.stage == "result"
    and resultM.continuation == nil and last_event_for(0, "bus_start|") == nil
  report("bus_map_key_mismatch_rejects_accept_and_continue",
    acceptMapOk and contMapOk,
    "accept=" .. tostring(acceptMapOk) .. " continue=" .. tostring(contMapOk)
      .. " acceptErr=" .. table.concat(acceptErr, ",")
      .. " contErr=" .. table.concat(contErr, ","))
end

-- =====================================================================
-- 13. MODULE FLAG BLOCKS ALL BUS HANDLERS
-- =====================================================================
local modulesPath = pluginDir .. "modules.runtime"
local mf = io.open(modulesPath, "w")
if mf then mf:write("missions=0\nhud=1\ntime=1\n"); mf:close() end
dofile(pluginDir .. "main.lua")
events = {}
sent = {}
local function mission_event_count()
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == "ke_mission" then n = n + 1 end
  end
  return n
end
local handlers = {
  function() ke_onBusHello(0, "1") end,
  function() ke_onBusStart(0, "150|bus|20") end,
  function() ke_onBusRoute(0, route_payload(LINEAR)) end,
  function() ke_onBusRouteFailed(0, "x|y") end,
  function() ke_onBusAccept(0, "o1|0") end,
  function() ke_onBusArrive(0, "1|100|200|5") end,
  function() ke_onBusSkip(0, "2") end,
  function() ke_onBusDamage(0, "5") end,
  function() ke_onBusContinue(0, "c1") end,
  function() ke_onBusDecline(0, "c1") end,
  function() ke_onBusCancel(0, "") end,
  function() ke_onBusEndShift(0, "") end,
}
local blockedOk, blockedDetail = true, ""
for i, fn in ipairs(handlers) do
  events = {}; sent = {}
  fn()
  if mission_event_count() ~= 0 or #sent ~= 0 then
    blockedOk = false
    blockedDetail = "handler " .. tostring(i) .. " events=" .. tostring(mission_event_count())
    break
  end
end
events = {}; sent = {}
ke_onTick()
if mission_event_count() ~= 0 or #sent ~= 0 then
  blockedOk = false
  blockedDetail = "tick events=" .. tostring(mission_event_count())
end
report("bus_module_flag_blocks_handlers", blockedOk, blockedDetail)

results_text = table.concat(lines, "\n")
results_fail = failures
