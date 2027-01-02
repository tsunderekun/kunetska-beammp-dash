-- Loads the real server plugin with a mock BeamMP API and exercises the solo
-- mission market: shared routes, gradual offers, urgent orders, timers,
-- damage, scoring, config and module gating.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local players = {}
local vehicles = {}
local events = {}
local sent = {}
local identifierOverrides = {}
local identifiersShouldError = false
local function set_player_identifiers(pid, value)
  identifierOverrides[pid] = { value = value }
end
local function clear_player_identifiers(pid)
  identifierOverrides[pid] = nil
end
local function set_identifiers_error(flag)
  identifiersShouldError = flag == true
end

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
    if identifiersShouldError then error("mock identifiers failure") end
    local ov = identifierOverrides[pid]
    if ov then return ov.value end
    return { beammp = "1000" .. tostring(pid), ip = "10.0.0." .. tostring(pid) }
  end,
  GetPlayerVehicles = function(pid)
    local v = vehicles[pid]
    if not v then return {} end
    if v.multi then
      local out = {}
      for id in pairs(v.multi) do out[id] = "vehicle" end
      return out
    end
    return { [1] = "vehicle" }
  end,
  GetPositionRaw = function(pid, vid)
    local v = vehicles[pid]
    if not v then return nil end
    local pos = v
    if v.multi then
      pos = v.multi[tonumber(vid) or vid]
      if not pos then return nil end
    end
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
local renameFailNext = false
io.open = function(path, ...)
  if path:match("^/tmp/kunetska_") then return nil end
  return real_open(path, ...)
end
os.rename = function(source, target)
  if source:match("^/tmp/kunetska_") then return nil end
  if renameFailNext then renameFailNext = false; return nil, "mock rename failure" end
  if source:match("%.tmp%-%d+%-%d+$") then os.remove(target) end
  return real_rename(source, target)
end
os.execute = function() return true end

-- Fixed salt for deterministic UID vectors in the harness temp cwd.
do
  local saltPath = "Resources/Server/KunetskaEvents/mission_uid.salt"
  local sf = real_open(saltPath, "r")
  if sf then
    sf:close()
  else
    local w = real_open(saltPath, "w")
    if w then
      w:write("00112233445566778899aabbccddeeff")
      w:close()
    end
  end
end

dofile("Resources/Server/KunetskaEvents/main.lua")
local runtime = "Resources/Server/KunetskaEvents/runtime/"
local pluginDir = "Resources/Server/KunetskaEvents/"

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

local function last_mission_event()
  for i = #events, 1, -1 do
    if events[i].event == "ke_mission" then return events[i] end
  end
  return nil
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

local function mission_events()
  local out = {}
  for _, ev in ipairs(events) do
    if ev.event == "ke_mission" then out[#out + 1] = tostring(ev.data or "") end
  end
  return out
end

local function state_ref()
  if type(debug) ~= "table" or type(debug.getupvalue) ~= "function" then return nil end
  for i = 1, 64 do
    local key, value = debug.getupvalue(ke_onMissionStart, i)
    if not key then break end
    if key == "state" then return value end
  end
  return nil
end

local function ke_module()
  if type(debug) ~= "table" or type(debug.getupvalue) ~= "function" then return nil end
  for i = 1, 64 do
    local key, value = debug.getupvalue(ke_onMissionStart, i)
    if not key then break end
    if key == "KE" then return value end
  end
  return nil
end

local function uid_of(pid)
  local K = ke_module()
  return K and K.mission.playerKey(pid) or ("uid?" .. tostring(pid))
end

local function reset_market()
  local st = state_ref()
  if not st then return end
  st.missions = {}
  st.mission_route_tokens = {}
  st.mission_routes = {}
  st.mission_route_keys = {}
  st.mission_route_seq = 0
  st.mission_orders = {}
  st.mission_order_seq = 0
  os.remove(runtime .. "mission_routes.txt")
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

local function profile_parts(pid)
  ke_onMissionProfileRequest(pid, "")
  return split_payload(last_event_for(pid, "profile|"))
end

local function contribute_route(pid, px, py, pz, dx, dy, dz, dist, eta, plabel, dlabel)
  ke_onMissionRoute(pid, string.format("%.1f|%.1f|%.1f|%s|%.1f|%.1f|%.1f|%s|%.0f|%d",
    px, py, pz, plabel or "Pickup", dx, dy, dz, dlabel or "Dropoff", dist or 1500, eta or 120))
end

local function parse_offer_list(ev)
  local p = split_payload(ev)
  local out = { format = p[2] or "", tariff = p[3] or "", offers = {} }
  local base = 4
  while base + 14 <= #p do
    out.offers[#out.offers + 1] = {
      id = p[base], passenger = p[base + 1], pickup_label = p[base + 2],
      destination = p[base + 3], px = tonumber(p[base + 4]) or 0,
      py = tonumber(p[base + 5]) or 0, pz = tonumber(p[base + 6]) or 0,
      dx = tonumber(p[base + 7]) or 0, dy = tonumber(p[base + 8]) or 0,
      dz = tonumber(p[base + 9]) or 0, distance = tonumber(p[base + 10]) or 0,
      eta = tonumber(p[base + 11]) or 0, fare = tonumber(p[base + 12]) or 0,
      urgent = p[base + 13] == "1", weight_kg = tonumber(p[base + 14]) or 0,
    }
    base = base + 15
  end
  return out
end

local function parse_start(ev)
  local p = split_payload(ev)
  return {
    raw = p, format = p[2], tariff = p[3], passenger = p[4],
    px = tonumber(p[5]) or 0, py = tonumber(p[6]) or 0, pz = tonumber(p[7]) or 0,
    dx = tonumber(p[8]) or 0, dy = tonumber(p[9]) or 0, dz = tonumber(p[10]) or 0,
    destination = p[11], distance = tonumber(p[12]) or 0, eta = tonumber(p[13]) or 0,
    fare = tonumber(p[14]) or 0, urgent = p[15] == "1",
    wait_limit = tonumber(p[16]) or 0, trip_limit = tonumber(p[17]) or 0,
    loading_timeout = tonumber(p[18]) or 0,
    wait_soft_sec = tonumber(p[19]) or 0, weight_kg = tonumber(p[20]) or 0,
  }
end

local function accept_first(pid)
  local offersEv = last_event_for(pid, "offers|")
  local offers = parse_offer_list(offersEv)
  if #offers.offers == 0 then return nil end
  ke_onMissionAccept(pid, tostring(offers.offers[1].id))
  local startEv = last_event_for(pid, "start|")
  if not startEv then return nil end
  return parse_start(startEv)
end

local function start_and_accept(pid, format, hp, model, route)
  route = route or {}
  ke_onMissionStart(pid, format .. "|" .. tostring(hp) .. (model and ("|" .. model) or ""))
  contribute_route(pid, route.px or 100, route.py or 200, route.pz or 5,
    route.dx or 700, route.dy or 200, route.dz or 5,
    route.dist or 1200, route.eta or 90)
  return accept_first(pid)
end

local function drive_accepted_to_end(pid, sp, afterPickup, beforeFinish)
  set_vehicle(pid, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(pid, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(pid, "open")
  advance(1)
  ke_onMissionDoor(pid, "close")
  if afterPickup then afterPickup() end
  set_vehicle(pid, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(pid, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  if beforeFinish then beforeFinish() end
  ke_onMissionDoor(pid, "open")
  advance(1)
  ke_onMissionDoor(pid, "close")
  return last_event_for(pid, "end|")
end

local function make_profile_snapshot(pid)
  local p = profile_parts(pid)
  return { total = tonumber(p[2]) or 0, failures = tonumber(p[6]) or 0 }
end

-- =====================================================================
-- 1. START, ROUTE LIBRARY, GRADUAL OFFERS AND SHARED MARKET
-- =====================================================================
setup_world()
reset_market()
ke_onMissionStart(0, "taxi|150|covet")
local startReq = last_event_for(0, "request_route|")
local srp = split_payload(startReq)
report("start_requests_route", startReq ~= nil and srp[1] == "request_route"
  and srp[2] == "200" and srp[3] == "3000"
  and tonumber(srp[4]) == 100 and tonumber(srp[5]) == 200 and tonumber(srp[6]) == 5,
  tostring(startReq and startReq.data))

-- Duplicate start while browsing resends offers instead of an error.
do
  events = {}
  sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local dupEv = last_event_for(0, "offers|")
  local dupParts = split_payload(dupEv)
  local dupChat = false
  for _, msg in ipairs(sent) do
    if tostring(msg):find("already active", 1, true) then dupChat = true end
  end
  report("duplicate_start_rejected",
    last_event_for(0, "request_route|") == nil
      and last_event_for(0, "error|") == nil
      and #mission_events() == 1 and dupEv ~= nil
      and dupParts[1] == "offers" and dupParts[2] == "taxi" and dupChat,
    "events=" .. #mission_events() .. " first=" .. tostring(dupParts[1])
      .. " chat=" .. tostring(dupChat))
end

-- Invalid route points are ignored.
local beforeBadRoute = #events
ke_onMissionRoute(0, "nan|1e400|0|X|700|200|5|Y|1200|90")
ke_onMissionRoute(0, "9000|200|5|TooFar|9300|200|5|Y|1200|90")
ke_onMissionRoute(0, "100|200|5|P|9500|200|5|TooFarDrop|1200|90")
ke_onMissionRoute(0, "100|200|5|P|105|200|5|TooClose|1|90")
report("route_validation_rejects_bad_points", #events == beforeBadRoute,
  "events=" .. #events .. " before=" .. beforeBadRoute)

-- First route creates one shared order and one immediate offer.
contribute_route(0, 150, 200, 5, 750, 200, 5, 1100, 95, "Start POI", "End POI")
local offers1 = parse_offer_list(last_event_for(0, "offers|"))
local st = state_ref()
local routeCount = 0
for _ in pairs(st.mission_routes or {}) do routeCount = routeCount + 1 end
report("first_route_creates_library_and_offer",
  routeCount == 1 and #offers1.offers == 1 and offers1.format == "taxi"
    and offers1.tariff == "comfort" and offers1.offers[1].pickup_label == "Start POI"
    and offers1.offers[1].destination == "End POI"
    and math.abs(offers1.offers[1].distance - 1100) < 1
    and offers1.offers[1].fare > 0 and offers1.offers[1].id ~= nil,
  "routes=" .. routeCount .. " offers=" .. tostring(#offers1.offers))

-- Offers arrive one by one; max 3.
contribute_route(0, 600, 200, 5, 1500, 200, 5, 1400, 110, "Mid POI", "End 2")
contribute_route(0, 1300, 200, 5, 2400, 200, 5, 1500, 120, "Far POI", "End 3")
local afterSecondContribution = #parse_offer_list(last_event_for(0, "offers|")).offers
advance(5)
ke_onTick()
local stillOne = #parse_offer_list(last_event_for(0, "offers|")).offers
advance(2)
ke_onTick()
local twoOffers = #parse_offer_list(last_event_for(0, "offers|")).offers
advance(7)
ke_onTick()
local threeOffers = #parse_offer_list(last_event_for(0, "offers|")).offers
advance(7)
ke_onTick()
local stillThree = #parse_offer_list(last_event_for(0, "offers|")).offers
report("offers_appear_gradually_max_three",
  afterSecondContribution == 1 and stillOne == 1 and twoOffers == 2
    and threeOffers == 3 and stillThree == 3,
  "after2=" .. afterSecondContribution .. " 5s=" .. stillOne .. " 7s=" .. twoOffers
    .. " +6=" .. threeOffers .. " cap=" .. stillThree)

-- Route contributions are deduped in the shared library and persisted.
local routesBefore = 0
for _ in pairs(st.mission_routes or {}) do routesBefore = routesBefore + 1 end
local usesBefore = 0
for _, r in pairs(st.mission_routes or {}) do
  if math.abs((r.pickup.x or 0) - 150) < 1 and math.abs((r.dropoff.x or 0) - 750) < 1 then
    usesBefore = r.uses or 0
  end
end
set_vehicle(1, 150, 200, 5)
ke_onMissionStart(1, "taxi|150|covet")
contribute_route(1, 150, 200, 5, 750, 200, 5, 1100, 95, "Start POI", "End POI")
ke_onMissionAbandon(1, "")
local routesAfter = 0
local usesAfter = 0
for _ in pairs(st.mission_routes or {}) do routesAfter = routesAfter + 1 end
for _, r in pairs(st.mission_routes or {}) do
  if math.abs((r.pickup.x or 0) - 150) < 1 and math.abs((r.dropoff.x or 0) - 750) < 1 then
    usesAfter = r.uses or 0
  end
end
local routesFile = read_file(runtime .. "mission_routes.txt")
report("route_library_dedupes_and_persists",
  routesAfter == routesBefore and usesAfter == usesBefore + 1 and routesFile ~= ""
    and routesFile:find("Start POI", 1, true) ~= nil,
  "before=" .. routesBefore .. " after=" .. routesAfter
    .. " uses=" .. tostring(usesBefore) .. "->" .. tostring(usesAfter))

-- Reloading from disk restores routes.
print = function() end
ke_onInit()
print = function(msg) printed[#printed + 1] = tostring(msg) end
local reloadedRoutes = 0
for _ in pairs(state_ref().mission_routes or {}) do reloadedRoutes = reloadedRoutes + 1 end
report("route_library_reloads_on_init", reloadedRoutes == routesAfter,
  "reloaded=" .. reloadedRoutes .. " expected=" .. routesAfter)

-- Accepting an offer starts with full pickup+dropoff, fixes fare, sets timers,
-- and removes the order from the shared market.
local sp = accept_first(0)
local offersBeforeTake = nil
local st2 = state_ref()
local m0 = st2.missions[0]
report("accept_starts_full_order_and_removes_from_market",
  sp ~= nil and sp.format == "taxi" and sp.tariff == "comfort"
    and sp.px == 150 and sp.py == 200 and sp.pz == 5
    and sp.dx == 750 and sp.destination ~= nil and sp.distance == 1100
    and sp.fare > 0 and sp.wait_limit > 0 and sp.trip_limit > 0
    and sp.loading_timeout == 45 and sp.raw[18] == "45"
    and sp.wait_soft_sec > 0 and sp.wait_soft_sec == sp.wait_limit - 30
    and sp.raw[19] == tostring(sp.wait_soft_sec)
    and sp.weight_kg == 0 and sp.raw[20] == "0"
    and m0 ~= nil and m0.stage == "to_pickup" and m0.wait_deadline ~= nil
    and m0.fare_base == sp.fare,
  sp and ("start=" .. tostring(sp.raw and sp.raw[1]) .. " fare=" .. tostring(sp.fare)
    .. " loading=" .. tostring(sp.raw and sp.raw[18])
    .. " soft=" .. tostring(sp.raw and sp.raw[19]) .. " w=" .. tostring(sp.raw and sp.raw[20])))

-- Shared market: second player's offer for the taken order is pruned.
setup_world()
reset_market()
ke_onMissionStart(0, "taxi|150|covet")
contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P1", "D1")
local offer0 = parse_offer_list(last_event_for(0, "offers|")).offers[1]
set_vehicle(1, 150, 200, 5)
ke_onMissionStart(1, "taxi|150|covet")
contribute_route(1, 150, 200, 5, 750, 200, 5, 1200, 100, "P1", "D1")
local offer1 = parse_offer_list(last_event_for(1, "offers|")).offers[1]
local sameOrder = offer0 ~= nil and offer1 ~= nil and offer0.id == offer1.id
ke_onMissionAccept(0, tostring(offer0 and offer0.id or ""))
local takenGone = state_ref().mission_orders[offer0 and offer0.id or -1] == nil
events = {}
advance(1)
ke_onTick()
local secondOffers = parse_offer_list(last_event_for(1, "offers|"))
local pruned = true
for _, o in ipairs(secondOffers.offers) do
  if offer0 and o.id == offer0.id then pruned = false end
end
report("shared_market_taken_order_pruned_for_other_player",
  sameOrder and takenGone and pruned,
  "same=" .. tostring(sameOrder) .. " gone=" .. tostring(takenGone) .. " pruned=" .. tostring(pruned))

-- =====================================================================
-- 2. TARIFFS, URGENT ORDERS, TIMERS AND SCORING
-- =====================================================================
setup_world()
reset_market()
local hpCases = {
  { 20, "econom" }, { 100, "econom" }, { 101, "comfort" }, { 200, "comfort" },
  { 201, "comfortPlus" }, { 300, "comfortPlus" }, { 301, "business" }, { 2000, "business" },
}
local hpOk, hpDetail = true, ""
for _, case in ipairs(hpCases) do
  events = {}
  reset_market()
  ke_onMissionStart(0, "taxi|" .. tostring(case[1]) .. "|covet")
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  local op = parse_offer_list(last_event_for(0, "offers|"))
  if op.tariff ~= case[2] then
    hpOk = false
    hpDetail = "hp=" .. tostring(case[1]) .. " got=" .. tostring(op.tariff)
    break
  end
  ke_onMissionAbandon(0, "")
end
events = {}
reset_market()
ke_onMissionStart(1, "delivery|100|pickup")
contribute_route(1, 320, 400, 5, 920, 400, 5, 1200, 100, "P", "D")
local delOp = parse_offer_list(last_event_for(1, "offers|"))
ke_onMissionAbandon(1, "")
report("mission_tariff_hp_boundaries", hpOk and delOp.tariff == "cargo",
  hpDetail .. " delivery=" .. tostring(delOp.tariff))

-- Urgent order: forced via math.random=0 -> urgent, multiplier 1.1, shorter timers.
setup_world()
reset_market()
local realRandom = math.random
math.random = function(a, b) if a then return a end return 0 end
ke_onMissionStart(0, "taxi|150|covet")
contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
local urgentOffers = parse_offer_list(last_event_for(0, "offers|"))
local urgentOffer = urgentOffers.offers[1]
math.random = realRandom
local urgentStart = accept_first(0)
local normalBase = 80 + 1.2 * 40 -- comfort 1.2 km
local urgentExpectedFare = math.floor(normalBase * 1.1 + 0.5)
local urgentBaseWait = math.ceil(math.max(30, math.ceil(50 / 12)) * 0.65)
report("urgent_order_badge_coefficient_and_shorter_timers",
  urgentOffer ~= nil and urgentOffer.urgent and urgentStart ~= nil and urgentStart.urgent
    and urgentStart.fare == urgentExpectedFare
    and urgentStart.wait_limit == urgentBaseWait + 30
    and urgentStart.trip_limit == math.max(20, math.ceil(urgentStart.eta * 0.8 * 2.0))
    and urgentStart.trip_limit < math.max(20, math.ceil(urgentStart.eta * 2.0)),
  urgentStart and ("fare=" .. tostring(urgentStart.fare) .. " exp=" .. tostring(urgentExpectedFare)
    .. " wait=" .. tostring(urgentStart.wait_limit) .. " exp_wait=" .. tostring(urgentBaseWait + 30)
    .. " trip=" .. tostring(urgentStart.trip_limit)))

-- Long 8.1 km route (eta 675): trip budget scales with the configured factor
-- for regular and urgent orders and reaches the client via start/loaded.
do
  local function longTrip(urgent)
    setup_world()
    reset_market()
    events = {}
    local realR = math.random
    math.random = function(a) if a then return a end return urgent and 0 or 0.5 end
    local sp = start_and_accept(0, "taxi", 150, "covet",
      { px = 100, py = 200, pz = 5, dx = 1000, dy = 200, dz = 5, dist = 8100, eta = 675 })
    math.random = realR
    if not sp then return nil end
    set_vehicle(0, sp.px, sp.py, sp.pz)
    ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
    ke_onMissionDoor(0, "open")
    advance(1)
    ke_onMissionDoor(0, "close")
    local lp = split_payload(last_event_for(0, "loaded|"))
    local m = state_ref().missions[0]
    return sp, tonumber(lp[6]), m
  end
  local normalSp, normalLoaded, normalM = longTrip(false)
  local urgentSp, urgentLoaded, urgentM = longTrip(true)
  local eta = 675
  local oldUrgent = math.max(20, math.ceil(eta * 0.7))
  report("trip_limit_long_route_scales_and_survives_loaded",
    normalSp ~= nil and normalSp.eta == eta and normalSp.urgent == false
      and normalSp.trip_limit == math.max(20, math.ceil(eta * 2.0))
      and normalSp.trip_limit >= 2.0 * eta
      and normalLoaded == normalSp.trip_limit
      and normalM ~= nil and normalM.eta == eta and normalM.trip_limit == normalSp.trip_limit,
    normalSp and ("eta=" .. tostring(normalSp.eta) .. " trip=" .. tostring(normalSp.trip_limit)
      .. " loaded=" .. tostring(normalLoaded)) or "no start")
  report("urgent_trip_limit_long_route_scales_and_survives_loaded",
    urgentSp ~= nil and urgentSp.eta == eta and urgentSp.urgent == true
      and urgentSp.trip_limit == math.max(20, math.ceil(eta * 0.8 * 2.0))
      and urgentSp.trip_limit >= 1.6 * eta
      and urgentSp.trip_limit > oldUrgent
      and normalSp ~= nil and urgentSp.trip_limit < normalSp.trip_limit
      and urgentLoaded == urgentSp.trip_limit
      and urgentM ~= nil and urgentM.eta == eta and urgentM.trip_limit == urgentSp.trip_limit,
    urgentSp and ("eta=" .. tostring(urgentSp.eta) .. " trip=" .. tostring(urgentSp.trip_limit)
      .. " old=" .. tostring(oldUrgent) .. " loaded=" .. tostring(urgentLoaded)) or "no start")
end

-- Pickup loading sends loaded directly (dropoff was already in the offer) and
-- starts the trip timer; the wait timer stops on arrival.
setup_world()
reset_market()
events = {}
local loadStart = start_and_accept(0, "taxi", 150, "covet", { eta = 90 })
set_vehicle(0, loadStart.px, loadStart.py, loadStart.pz)
ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", loadStart.px, loadStart.py, loadStart.pz))
local promptLoad = last_event_for(0, "prompt|")
local loadM = state_ref().missions[0]
local waitCleared = loadM ~= nil and loadM.wait_deadline == nil
ke_onMissionDoor(0, "open")
advance(1)
ke_onMissionDoor(0, "close")
local loadedEv = last_event_for(0, "loaded|")
local loadedParts = split_payload(loadedEv)
local tripM = state_ref().missions[0]
report("pickup_loading_sends_loaded_and_starts_trip_timer",
  promptLoad ~= nil and waitCleared and loadedEv ~= nil
    and loadedParts[2] == string.format("%.1f", loadStart.dx)
    and tripM ~= nil and tripM.stage == "to_dropoff" and tripM.trip_deadline ~= nil
    and tripM.load_deadline == nil,
  tostring(loadedEv and loadedEv.data))
set_vehicle(0, loadStart.dx, loadStart.dy, loadStart.dz)
ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", loadStart.dx, loadStart.dy, loadStart.dz))
ke_onMissionDoor(0, "open")
advance(1)
ke_onMissionDoor(0, "close")

-- Fast comfortable taxi completion: positive score, 5 stars, trip timer works.
setup_world()
reset_market()
events = {}
local fastStart = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
local fastEnd = drive_accepted_to_end(0, fastStart)
local fastParts = split_payload(fastEnd)
report("fast_taxi_completes_with_positive_score",
  fastEnd ~= nil and fastParts[1] == "end" and tonumber(fastParts[2]) > 0
    and tonumber(fastParts[3]) == 5 and fastParts[6] == "completed"
    and fastParts[7] == "",
  tostring(fastEnd and fastEnd.data))

-- Slow trip: lateness reduces score and satisfaction rating.
events = {}
local slowStart = start_and_accept(1, "taxi", 150, "covet", { eta = 60, px = 300, py = 400, dx = 900, dy = 400 })
local slowEnd = drive_accepted_to_end(1, slowStart, function()
  advance((slowStart and slowStart.trip_limit or 60) + 30)
end)
local slowParts = split_payload(slowEnd)
report("late_trip_penalises_score_and_rating",
  slowEnd ~= nil and slowParts[1] == "end" and tonumber(slowParts[2]) > 0
    and tonumber(slowParts[3]) < 5 and tonumber(slowParts[3]) >= 1
    and slowParts[6] == "completed",
  tostring(slowEnd and slowEnd.data))

-- Wait timer: passenger/cargo gives up when the driver never reaches pickup.
events = {}
local waitStart = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
local profBeforeWait = make_profile_snapshot(0)
advance((waitStart and waitStart.wait_limit or 30) + 2)
ke_onTick()
local sawWaitAbandoned, waitEnd = false, nil
for _, m in ipairs(mission_events()) do
  if m == "abandoned|wait_timeout" then sawWaitAbandoned = true end
end
waitEnd = last_event_for(0, "end|")
local waitParts = split_payload(waitEnd)
local profAfterWait = make_profile_snapshot(0)
report("wait_timeout_abandons_and_fails_order",
  sawWaitAbandoned and waitEnd ~= nil and waitParts[1] == "end"
    and waitParts[2] == "0" and waitParts[3] == "0" and waitParts[6] == "wait_timeout"
    and profAfterWait.total == profBeforeWait.total + 1
    and profAfterWait.failures == profBeforeWait.failures + 1,
  "abandoned=" .. tostring(sawWaitAbandoned) .. " end=" .. tostring(waitEnd and waitEnd.data))

-- Delivery damage never aborts; 100% damage pays 0 but still completes.
setup_world()
reset_market()
events = {}
local delStart = start_and_accept(1, "delivery", 400, "pickup",
  { px = 300, py = 400, dx = 700, dy = 400, dist = 600, eta = 120 })
local profBeforeDel = make_profile_snapshot(1)
local delEnd = drive_accepted_to_end(1, delStart, function()
  ke_onMissionDamage(1, "30"); advance(1)
  ke_onMissionDamage(1, "30"); advance(1)
  ke_onMissionDamage(1, "30"); advance(1)
  ke_onMissionDamage(1, "15"); advance(1)
end)
local delParts = split_payload(delEnd)
local premature = false
for _, m in ipairs(mission_events()) do
  if m:find("^abandoned|") and not m:find("^abandoned|wait_timeout") then premature = true end
end
local profAfterDel = make_profile_snapshot(1)
report("delivery_damage_never_abandons",
  not premature and delEnd ~= nil and delParts[1] == "end"
    and delParts[2] == "0" and delParts[6] == "completed"
    and delParts[7] == "damage:100"
    and profAfterDel.total == profBeforeDel.total + 1
    and profAfterDel.failures == profBeforeDel.failures,
  tostring(delEnd and delEnd.data) .. " failures=" .. tostring(profBeforeDel.failures)
    .. "->" .. tostring(profAfterDel.failures))

-- Delivery partial damage pays less but still completes.
events = {}
local delPartialStart = start_and_accept(1, "delivery", 400, "pickup",
  { px = 300, py = 400, dx = 700, dy = 400, dist = 600, eta = 300 })
local delPartialEnd = drive_accepted_to_end(1, delPartialStart, function()
  ke_onMissionDamage(1, "30"); advance(1)
  ke_onMissionDamage(1, "20")
end)
local partialParts = split_payload(delPartialEnd)
local partialScore = tonumber(partialParts[2]) or -1
report("delivery_damage_reduces_pay_only",
  partialParts[1] == "end" and partialScore > 0
    and partialScore < (delPartialStart and delPartialStart.fare or 0)
    and partialParts[6] == "completed",
  "score=" .. tostring(partialParts[2]) .. " base=" .. tostring(delPartialStart and delPartialStart.fare))

-- Delivery ignores harsh driving completely after pickup; regular damage still counts.
do
  setup_world()
  reset_market()
  events = {}
  local delHarshStart = start_and_accept(0, "delivery", 400, "pickup",
    { px = 100, py = 200, pz = 5, dx = 700, dy = 200, dz = 5, dist = 600, eta = 300 })
  set_vehicle(0, delHarshStart.px, delHarshStart.py, delHarshStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f",
    delHarshStart.px, delHarshStart.py, delHarshStart.pz))
  local delHarshM0 = state_ref().missions[0]
  local delHarshStage = delHarshStart ~= nil and delHarshM0 ~= nil
    and delHarshM0.stage == "loading"
  events = {}
  ke_onMissionDamage(0, "0.5|harsh"); advance(1)
  ke_onMissionDamage(0, "0.5|harsh"); advance(1)
  ke_onMissionDamage(0, "0.5|harsh")
  local delHarshM1 = state_ref().missions[0]
  local ignoredOk = delHarshM1 ~= nil and delHarshM1.stage == "loading"
    and (tonumber(delHarshM1.damage_pct) or 0) == 0
    and tonumber(delHarshM1.stars) == 5
    and delHarshM1.last_harsh_at == nil
    and type(delHarshM1.penalties) == "table" and #delHarshM1.penalties == 0
    and last_event_for(0, "state|") == nil
    and last_event_for(0, "end|") == nil
    and last_event_for(0, "abandoned|") == nil
  advance(1)
  ke_onMissionDamage(0, "5")
  local delHarshM2 = state_ref().missions[0]
  local st = split_payload(last_event_for(0, "state|"))
  local dmgOk = delHarshM2 ~= nil and (tonumber(delHarshM2.damage_pct) or 0) == 5
    and tonumber(delHarshM2.stars) == 4
    and type(delHarshM2.penalties) == "table" and #delHarshM2.penalties == 1
    and delHarshM2.penalties[1] == "damage:5"
    and st[1] == "state" and st[4] == "5" and st[5] == "damage:5"
  report("delivery_ignores_harsh_penalty",
    delHarshStage and ignoredOk and dmgOk,
    "stage=" .. tostring(delHarshStage) .. " ignored=" .. tostring(ignoredOk)
      .. " dmg=" .. tostring(dmgOk) .. " state=" .. tostring(st[4]) .. "/" .. tostring(st[5])
      .. " stars=" .. tostring(delHarshM2 and delHarshM2.stars))
end

-- Taxi harsh driving still counts after arrival at the pickup.
do
  setup_world()
  reset_market()
  events = {}
  local taxiHarshStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, taxiHarshStart.px, taxiHarshStart.py, taxiHarshStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f",
    taxiHarshStart.px, taxiHarshStart.py, taxiHarshStart.pz))
  local taxiHarshM0 = state_ref().missions[0]
  local taxiStage = taxiHarshStart ~= nil and taxiHarshM0 ~= nil
    and taxiHarshM0.stage == "loading"
  events = {}
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh")
  local taxiHarshM = state_ref().missions[0]
  local st = split_payload(last_event_for(0, "state|"))
  local taxiOk = taxiStage and taxiHarshM ~= nil
    and math.abs((tonumber(taxiHarshM.damage_pct) or 0)) < 1e-9
    and tonumber(taxiHarshM.stars) == 4
    and taxiHarshM.last_harsh_at ~= nil
    and type(taxiHarshM.penalties) == "table" and #taxiHarshM.penalties == 1
    and taxiHarshM.penalties[1] == "harsh"
    and st[1] == "state" and st[4] == "0" and st[5] == "harsh"
    and last_event_for(0, "abandoned|") == nil
  report("taxi_harsh_still_counted_after_arrival",
    taxiOk,
    "stage=" .. tostring(taxiStage) .. " pct=" .. tostring(taxiHarshM and taxiHarshM.damage_pct)
      .. " stars=" .. tostring(taxiHarshM and taxiHarshM.stars)
      .. " penalties=" .. tostring(taxiHarshM and table.concat(taxiHarshM.penalties or {}, ";"))
      .. " state=" .. tostring(st[5]))
end

-- Harsh and regular damage use separate rate-limit keys so both count in one second.
do
  setup_world()
  reset_market()
  events = {}
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  advance(5)
  events = {}
  local m0 = state_ref().missions[0]
  local stageOk = sp ~= nil and m0 ~= nil and m0.stage == "loading"
  ke_onMissionDamage(0, "0.5|harsh")
  ke_onMissionDamage(0, "10")
  local m1 = state_ref().missions[0]
  local st = split_payload(last_event_for(0, "state|"))
  local ok = stageOk and m1 ~= nil
    and math.abs((tonumber(m1.damage_pct) or 0) - 10) < 1e-9
    and tonumber(m1.stars) == 3
    and m1.last_harsh_at ~= nil
    and type(m1.penalties) == "table" and #m1.penalties == 2
    and m1.penalties[1] == "harsh"
    and m1.penalties[2] == "damage:10"
    and st[1] == "state" and st[2] == "3" and st[4] == "10"
    and st[5] == "harsh;damage:10"
  report("separate_damage_rate_limits_harsh_and_normal",
    ok and last_event_for(0, "end|") == nil,
    "stage=" .. tostring(stageOk) .. " pct=" .. tostring(m1 and m1.damage_pct)
      .. " stars=" .. tostring(m1 and m1.stars)
      .. " penalties=" .. tostring(m1 and table.concat(m1.penalties or {}, ";"))
      .. " state=" .. tostring(st[5]))
end

-- Final damage flush bypasses the rate limit in loading and unloading.
do
  setup_world()
  reset_market()
  events = {}
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  advance(5)
  events = {}
  local m0 = state_ref().missions[0]
  local stageLoad = sp ~= nil and m0 ~= nil and m0.stage == "loading"
  ke_onMissionDamage(0, "10")
  ke_onMissionDamage(0, "1") -- same-second normal damage is still rate-limited
  ke_onMissionDamage(0, "0.5|final") -- sub-1% final is ignored entirely
  ke_onMissionDamage(0, "0.009|final")
  ke_onMissionDamage(0, "2|final") -- final >=1 bypasses the rate limit
  local m1 = state_ref().missions[0]
  local st = split_payload(last_event_for(0, "state|"))
  local loadOk = stageLoad and m1 ~= nil
    and math.abs((tonumber(m1.damage_pct) or 0) - 12) < 1e-9
    and tonumber(m1.stars) == 4
    and type(m1.penalties) == "table" and #m1.penalties == 1
    and m1.penalties[1] == "damage:12"
    and st[5] == "damage:12"

  setup_world()
  reset_market()
  events = {}
  local sp2 = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  local unloadStageOk = false
  local endEv = drive_accepted_to_end(0, sp2, function()
    advance(5)
  end, function()
    local mU = state_ref().missions[0]
    unloadStageOk = mU ~= nil and mU.stage == "unloading"
    ke_onMissionDamage(0, "4")
    ke_onMissionDamage(0, "0.009|final")
    ke_onMissionDamage(0, "1|final")
  end)
  local ep = split_payload(endEv)
  local endOk = endEv ~= nil and ep[1] == "end" and ep[6] == "completed"
    and ep[7] == "damage:5"
  report("final_damage_bypasses_rate_limit",
    loadOk and unloadStageOk and endOk,
    "load=" .. tostring(loadOk) .. " pct=" .. tostring(m1 and m1.damage_pct)
      .. " penalties=" .. tostring(m1 and table.concat(m1.penalties or {}, ";"))
      .. " unload=" .. tostring(unloadStageOk)
      .. " end=" .. tostring(endEv and endEv.data))
end

-- Damage/harsh stars and taxi passenger-leaves threshold.
setup_world()
reset_market()
events = {}
local taxiDmgStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
local dmgEnd = drive_accepted_to_end(0, taxiDmgStart, function()
  ke_onMissionDamage(0, "4") -- stars 5 -> 4
end)
local dmgParts = split_payload(dmgEnd)
report("damage_event_reduces_star",
  dmgParts[1] == "end" and tonumber(dmgParts[3]) == 4 and dmgParts[6] == "completed",
  tostring(dmgEnd and dmgEnd.data))

events = {}
reset_market()
local harshStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
local harshEnd = drive_accepted_to_end(0, harshStart, function()
  ke_onMissionDamage(0, "0.5|harsh") -- 5 -> 4
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh") -- cooldown
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh") -- 4 -> 3
end)
local harshParts = split_payload(harshEnd)
report("harsh_star_and_cooldown",
  harshParts[1] == "end" and tonumber(harshParts[3]) == 3,
  tostring(harshEnd and harshEnd.data))

events = {}
reset_market()
local harshLargeStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
local harshLargeEnd = drive_accepted_to_end(0, harshLargeStart, function()
  ke_onMissionDamage(0, "4|harsh")
end)
local hlParts = split_payload(harshLargeEnd)
report("harsh_large_not_double_penalized",
  hlParts[1] == "end" and tonumber(hlParts[3]) == 4,
  tostring(harshLargeEnd and harshLargeEnd.data))

events = {}
reset_market()
local taxiLeftStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
set_vehicle(0, taxiLeftStart.px, taxiLeftStart.py, taxiLeftStart.pz)
ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", taxiLeftStart.px, taxiLeftStart.py, taxiLeftStart.pz))
ke_onMissionDamage(0, "30"); advance(1)
ke_onMissionDamage(0, "25")
local leftAbandoned = false
for _, m in ipairs(mission_events()) do
  if m == "abandoned|passenger_left" then leftAbandoned = true end
end
local leftEnd = last_event_for(0, "end|")
local leftParts = split_payload(leftEnd)
report("taxi_damage_over_50_passenger_left",
  leftAbandoned and leftParts[1] == "end" and leftParts[2] == "0"
    and leftParts[6] == "passenger_left",
  tostring(leftEnd and leftEnd.data))

-- Damage and harsh driving are ignored while driving to the pickup.
do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  events = {}
  sent = {}
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  local beforeM = state_ref().missions[0]
  local beforeOk = sp ~= nil and beforeM ~= nil and beforeM.stage == "to_pickup"
    and (tonumber(beforeM.damage_pct) or 0) == 0
    and tonumber(beforeM.stars) == 5
    and type(beforeM.penalties) == "table" and #beforeM.penalties == 0
  events = {}
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "0.5|harsh")
  local duringM = state_ref().missions[0]
  local ignoredOk = duringM ~= nil and duringM.stage == "to_pickup"
    and (tonumber(duringM.damage_pct) or 0) == 0
    and tonumber(duringM.stars) == 5
    and type(duringM.penalties) == "table" and #duringM.penalties == 0
    and last_event_for(0, "state|") == nil
    and last_event_for(0, "abandoned|passenger_left") == nil
    and last_event_for(0, "end|") == nil
  set_vehicle(0, sp.px, sp.py, sp.pz)
  events = {}
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  local loadingOk = state_ref().missions[0] ~= nil and state_ref().missions[0].stage == "loading"
  ke_onMissionDamage(0, "30")
  local st1 = split_payload(last_event_for(0, "state|"))
  local afterM = state_ref().missions[0]
  local damageOk = afterM ~= nil and (tonumber(afterM.damage_pct) or 0) == 30
    and tonumber(afterM.stars) == 4 and st1[2] == "4" and st1[4] == "30"
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh")
  local st2 = split_payload(last_event_for(0, "state|"))
  local after2 = state_ref().missions[0]
  local harshOk = after2 ~= nil and (tonumber(after2.damage_pct) or 0) == 30
    and tonumber(after2.stars) == 3 and st2[2] == "3" and st2[5] == "damage:30;harsh"
  ke_onMissionDoor(0, "open"); advance(1); ke_onMissionDoor(0, "close")
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  ke_onMissionDoor(0, "open"); advance(1); ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local endOk = endEv ~= nil and ep[1] == "end" and ep[3] == "3"
    and ep[6] == "completed" and ep[7] == "damage:30;harsh"
  report("penalties_ignored_before_pickup",
    beforeOk and ignoredOk and loadingOk and damageOk and harshOk and endOk,
    "before=" .. tostring(beforeOk) .. " ignored=" .. tostring(ignoredOk)
      .. " loading=" .. tostring(loadingOk) .. " damage=" .. tostring(damageOk)
      .. " harsh=" .. tostring(harshOk) .. " end=" .. tostring(endEv and endEv.data))
end

-- =====================================================================
-- 3. CLASS FILTER, CONFIG FILE, TIMEOUTS
-- =====================================================================
local configPath = pluginDir .. "mission_config.txt"
local classesPath = runtime .. "vehicle_classes.txt"
local classFile = io.open(classesPath, "w")
if classFile then
  classFile:write("covet|passenger\npickup|pickup_van\nmodvan|other\n")
  classFile:close()
end
local function write_mission_config(text)
  local f = io.open(configPath, "w")
  if f then f:write(text); f:close() end
end

do
  setup_world()
  reset_market()
  events = {}
  ke_onMissionStart(0, "taxi|150|pickup")
  local taxiRejectChat = false
  for _, msg in ipairs(sent) do
    if tostring(msg):find("vehicle class is not allowed for taxi", 1, true) then taxiRejectChat = true end
  end
  local taxiRejectErr = split_payload(last_event_for(0, "error|"))
  report("taxi_wrong_class_rejected",
    #mission_events() == 1 and last_event_for(0, "request_route|") == nil
      and state_ref().missions[0] == nil
      and taxiRejectErr[2] == "wrong_class" and taxiRejectErr[3] == "taxi"
      and taxiRejectChat,
    "events=" .. #mission_events() .. " code=" .. tostring(taxiRejectErr[2])
      .. " chat=" .. tostring(taxiRejectChat))

  events = {}
  sent = {}
  ke_onMissionStart(1, "delivery|400|covet")
  local deliveryRejectChat = false
  for _, msg in ipairs(sent) do
    if tostring(msg):find("vehicle class is not allowed for delivery", 1, true) then deliveryRejectChat = true end
  end
  local deliveryRejectErr = split_payload(last_event_for(1, "error|"))
  report("delivery_wrong_class_rejected",
    #mission_events() == 1 and last_event_for(1, "request_route|") == nil
      and state_ref().missions[1] == nil
      and deliveryRejectErr[2] == "wrong_class" and deliveryRejectErr[3] == "delivery"
      and deliveryRejectChat,
    "events=" .. #mission_events() .. " code=" .. tostring(deliveryRejectErr[2])
      .. " chat=" .. tostring(deliveryRejectChat))

  events = {}
  sent = {}
  ke_onMissionStart(0, "taxi|150|unknownmodel")
  local unknownErr = split_payload(last_event_for(0, "error|"))
  local unknownChat = false
  for _, msg in ipairs(sent) do
    if tostring(msg):find("not listed in the mission class list", 1, true) then unknownChat = true end
  end
  local unknownRejected = #mission_events() == 1
    and last_event_for(0, "request_route|") == nil
    and unknownErr[2] == "class_unknown" and unknownErr[3] == "taxi"
    and unknownChat
  events = {}
  sent = {}
  ke_onMissionStart(0, "taxi|150|")
  local emptyErr = split_payload(last_event_for(0, "error|"))
  local emptyChat = false
  for _, msg in ipairs(sent) do
    if tostring(msg):find("Could not determine the vehicle model", 1, true) then emptyChat = true end
  end
  local emptyModelRejected = #mission_events() == 1
    and last_event_for(0, "request_route|") == nil
    and emptyErr[2] == "no_model" and emptyErr[3] == "taxi"
    and emptyChat
  report("strict_class_list_rejects_unknown_and_empty_model",
    unknownRejected and emptyModelRejected,
    "unknown=" .. tostring(unknownRejected) .. "/" .. tostring(unknownErr[2])
      .. " empty=" .. tostring(emptyModelRejected) .. "/" .. tostring(emptyErr[2]))
end

-- Every start rejection sends a typed error event to the client.
do
  setup_world()
  reset_market()
  local KE = ke_module()
  local st = state_ref()
  local function tryError(pid, data, code, format, wantChat, allowExisting)
    events = {}
    sent = {}
    ke_onMissionStart(pid, data)
    local ev = last_event_for(pid, "error|")
    local p = split_payload(ev)
    local ok = ev ~= nil and p[1] == "error" and p[2] == code
      and (format == nil or p[3] == format)
      and last_event_for(pid, "request_route|") == nil
      and (allowExisting or st.missions[pid] == nil)
      and (not wantChat or #sent > 0)
    return ok, tostring(p[2]) .. "/" .. tostring(p[3]) .. " chat=" .. #sent
  end
  local okAll, detail = true, ""
  local function check(name, ...)
    local ok, det = tryError(...)
    if not ok and okAll then
      okAll = false
      detail = name .. ":" .. det
    end
  end
  check("invalid_format", 0, "bus|150|covet", "invalid_format", "bus", false)
  check("invalid_power", 0, "taxi|5|covet", "invalid_power", "taxi", true)
  check("no_model", 0, "taxi|150|", "no_model", "taxi", true)
  check("class_unknown", 0, "taxi|150|unknownmodel", "class_unknown", "taxi", true)
  check("wrong_class_taxi", 0, "taxi|150|pickup", "wrong_class", "taxi", true)
  check("wrong_class_delivery", 0, "delivery|400|covet", "wrong_class", "delivery", true)
  vehicles[0] = nil
  check("no_position", 0, "taxi|150|covet", "no_position", "taxi", true)
  set_vehicle(0, 100, 200, 5)
  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 700, 200, 5, 1200, 90, "P", "D")
  accept_first(0)
  check("already_active", 0, "taxi|150|covet", "already_active", "taxi", true, true)
  ke_onMissionAbandon(0, "")
  local oldPhase, oldParticipants, oldDuelFlag = st.phase, st.participants, st.duel_active
  local oldDuelActive, oldDuelPhase = KE.duelState.active, KE.duelState.phase
  local oldDuelP1, oldDuelP2 = KE.duelState.p1, KE.duelState.p2
  st.phase = "idle"; st.participants = {}
  KE.duelState.active = true; KE.duelState.phase = "countdown"
  KE.duelState.p1 = 0; KE.duelState.p2 = 1
  st.duel_active = true
  check("duel_active", 0, "taxi|150|covet", "duel_active", "taxi", true)
  KE.duelState.active = oldDuelActive; KE.duelState.phase = oldDuelPhase
  KE.duelState.p1 = oldDuelP1; KE.duelState.p2 = oldDuelP2
  st.duel_active = oldDuelFlag
  st.phase = "racing"
  st.participants = { [0] = { name = "Driver0" } }
  check("race_active", 0, "taxi|150|covet", "race_active", "taxi", true)
  st.phase = oldPhase or "idle"
  st.participants = oldParticipants or {}
  report("start_rejections_emit_error_codes", okAll, detail)
end

-- Duplicate start during an active mission still emits already_active.
do
  setup_world()
  reset_market()
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 700, 200, 5, 1200, 90, "P", "D")
  local dupStart = accept_first(0)
  events = {}
  sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local dupErr = split_payload(last_event_for(0, "error|"))
  local dupChat = false
  for _, msg in ipairs(sent) do
    if tostring(msg):find("already active", 1, true) then dupChat = true end
  end
  local activeM = state_ref().missions[0]
  report("duplicate_start_active_emits_error",
    dupStart ~= nil and #mission_events() == 1
      and last_event_for(0, "offers|") == nil
      and last_event_for(0, "request_route|") == nil
      and dupErr[1] == "error" and dupErr[2] == "already_active"
      and dupErr[3] == "taxi" and dupChat
      and activeM ~= nil and activeM.stage == "to_pickup",
    "events=" .. #mission_events() .. " code=" .. tostring(dupErr[2])
      .. " chat=" .. tostring(dupChat))
  ke_onMissionAbandon(0, "")
  reset_market()
end

write_mission_config("taxi_classes=passenger\ndelivery_classes=pickup_van\n"
  .. "offer_timeout=10\nactive_timeout=60\nclass_override=modvan|pickup_van\n")
events = {}
set_vehicle(1, 300, 400, 5)
ke_onMissionStart(1, "delivery|400|modvan")
local overrideDeliveryOk = last_event_for(1, "request_route|") ~= nil
ke_onMissionAbandon(1, "")
events = {}
ke_onMissionStart(1, "taxi|150|modvan")
local overrideTaxiRejected = last_event_for(1, "request_route|") == nil
  and last_event_for(1, "error|wrong_class|taxi") ~= nil

write_mission_config("taxi_classes=passenger,pickup_van\ndelivery_classes=pickup_van\n"
  .. "offer_timeout=10\nactive_timeout=60\nloading_timeout=120\nclass_override=modvan|pickup_van\n")
events = {}
ke_onMissionStart(1, "taxi|150|modvan")
local customTaxiOk = last_event_for(1, "request_route|") ~= nil
ke_onMissionAbandon(1, "")

-- Offer timeout uses configured offer_timeout=10.
events = {}
set_vehicle(0, 100, 200, 5)
ke_onMissionStart(0, "taxi|150|covet")
advance(11)
ke_onTick()
local shortOfferTimeout = false
for _, ev in ipairs(mission_events()) do
  if ev == "abandoned|browse_timeout" then shortOfferTimeout = true end
end
-- Active timeout uses configured active_timeout=60 (after reaching pickup so
-- the shorter wait timer is no longer running).
events = {}
reset_market()
ke_onMissionStart(0, "taxi|150|covet")
contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 300, "P", "D")
local cfgStart = accept_first(0)
set_vehicle(0, cfgStart.px, cfgStart.py, cfgStart.pz)
ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", cfgStart.px, cfgStart.py, cfgStart.pz))
advance(61)
ke_onTick()
local shortActiveEnd = last_event_for(0, "end|")
local shortActiveOk = shortActiveEnd ~= nil
  and tostring(shortActiveEnd.data):find("^end|0|0|") ~= nil
  and split_payload(shortActiveEnd)[6] == "timeout"
report("mission_config_classes_overrides_and_timeouts",
  overrideDeliveryOk and overrideTaxiRejected and customTaxiOk and shortOfferTimeout and shortActiveOk,
  "delivery=" .. tostring(overrideDeliveryOk) .. " taxiReject=" .. tostring(overrideTaxiRejected)
    .. " customTaxi=" .. tostring(customTaxiOk) .. " offerTO=" .. tostring(shortOfferTimeout)
    .. " activeTO=" .. tostring(shortActiveOk))
os.remove(configPath)
events = {}
reset_market()

-- =====================================================================
-- 3b. EXTENDED MISSION CONFIG: DEFAULTS, PARSING AND EFFECTS
-- =====================================================================
do
  local KE = ke_module()
  os.remove(configPath)
  local d = KE.mission.defaultConfig()
  report("mission_config_new_defaults",
    d.tariff_scale == 1.0 and d.taxi_damage_limit == 50 and d.harsh_cooldown == 2
      and d.loading_timeout == 45 and d.trip_extra_time == 0 and d.rating_window == 100
      and d.pickup_grace == 30 and d.pickup_late_fee == 15
      and d.waiting_free_seconds == 10 and d.waiting_pay_per_sec == 2
      and d.events_enabled == 0 and d.no_show_chance == 10 and d.address_change_chance == 15
      and d.multi_stop_enabled == 0 and d.multi_stop_chance == 25
      and d.chaining_enabled == 0 and d.rating_bonus_max == 10
      and d.cargo_weight_bonus_max == 10,
    tostring(d.tariff_scale) .. "/" .. tostring(d.taxi_damage_limit) .. "/"
      .. tostring(d.harsh_cooldown) .. "/" .. tostring(d.loading_timeout) .. "/"
      .. tostring(d.trip_extra_time) .. "/" .. tostring(d.rating_window) .. "/"
      .. tostring(d.pickup_grace) .. "/" .. tostring(d.pickup_late_fee) .. "/"
      .. tostring(d.waiting_free_seconds) .. "/" .. tostring(d.waiting_pay_per_sec) .. "/"
      .. tostring(d.events_enabled) .. "/" .. tostring(d.no_show_chance) .. "/"
      .. tostring(d.address_change_chance) .. "/" .. tostring(d.multi_stop_enabled) .. "/"
      .. tostring(d.multi_stop_chance) .. "/" .. tostring(d.chaining_enabled) .. "/"
      .. tostring(d.rating_bonus_max) .. "/" .. tostring(d.cargo_weight_bonus_max))

  write_mission_config("tariff_scale=1.337\ntaxi_damage_limit=1000\nharsh_cooldown=0\n"
    .. "loading_timeout=abc\ntrip_extra_time=-5\nrating_window=true\n"
    .. "pickup_grace=999\npickup_late_fee=-3\nwaiting_free_seconds=abc\n"
    .. "waiting_pay_per_sec=77\nevents_enabled=5\nno_show_chance=-1\n"
    .. "address_change_chance=80\nmulti_stop_enabled=2\nmulti_stop_chance=999\n"
    .. "chaining_enabled=-4\nrating_bonus_max=100\ncargo_weight_bonus_max=99\n")
  local c1 = KE.mission.loadConfig()
  write_mission_config("tariff_scale=0.1\ntaxi_damage_limit=5\nharsh_cooldown=99\n"
    .. "loading_timeout=1000\ntrip_extra_time=999\nrating_window=1\n"
    .. "pickup_grace=-10\npickup_late_fee=80\nwaiting_free_seconds=-5\n"
    .. "waiting_pay_per_sec=-1\nevents_enabled=-2\nno_show_chance=55\n"
    .. "address_change_chance=-1\nmulti_stop_enabled=-3\nmulti_stop_chance=60\n"
    .. "chaining_enabled=9\nrating_bonus_max=-2\ncargo_weight_bonus_max=30\n")
  local c2 = KE.mission.loadConfig()
  report("mission_config_parses_and_clamps_new_keys",
    c1.tariff_scale == 1.34 and c1.taxi_damage_limit == 90 and c1.harsh_cooldown == 1
      and c1.loading_timeout == 45 and c1.trip_extra_time == 0 and c1.rating_window == 100
      and c1.pickup_grace == 120 and c1.pickup_late_fee == 0
      and c1.waiting_free_seconds == 10 and c1.waiting_pay_per_sec == 10
      and c1.events_enabled == 1 and c1.no_show_chance == 0
      and c1.address_change_chance == 50 and c1.multi_stop_enabled == 1
      and c1.multi_stop_chance == 50 and c1.chaining_enabled == 0
      and c1.rating_bonus_max == 25 and c1.cargo_weight_bonus_max == 25
      and c2.tariff_scale == 0.5 and c2.taxi_damage_limit == 20 and c2.harsh_cooldown == 10
      and c2.loading_timeout == 120 and c2.trip_extra_time == 300 and c2.rating_window == 20
      and c2.pickup_grace == 0 and c2.pickup_late_fee == 50
      and c2.waiting_free_seconds == 0 and c2.waiting_pay_per_sec == 0
      and c2.events_enabled == 0 and c2.no_show_chance == 50
      and c2.address_change_chance == 0 and c2.multi_stop_enabled == 0
      and c2.multi_stop_chance == 50 and c2.chaining_enabled == 1
      and c2.rating_bonus_max == 0 and c2.cargo_weight_bonus_max == 25,
    "c1=" .. tostring(c1.tariff_scale) .. "/" .. tostring(c1.taxi_damage_limit) .. "/"
      .. tostring(c1.harsh_cooldown) .. "/" .. tostring(c1.loading_timeout) .. "/"
      .. tostring(c1.trip_extra_time) .. "/" .. tostring(c1.rating_window) .. "/"
      .. tostring(c1.pickup_grace) .. "/" .. tostring(c1.pickup_late_fee) .. "/"
      .. tostring(c1.waiting_free_seconds) .. "/" .. tostring(c1.waiting_pay_per_sec) .. "/"
      .. tostring(c1.events_enabled) .. "/" .. tostring(c1.no_show_chance) .. "/"
      .. tostring(c1.address_change_chance) .. "/" .. tostring(c1.multi_stop_enabled) .. "/"
      .. tostring(c1.multi_stop_chance) .. "/" .. tostring(c1.chaining_enabled) .. "/"
      .. tostring(c1.rating_bonus_max) .. "/" .. tostring(c1.cargo_weight_bonus_max)
      .. " c2=" .. tostring(c2.tariff_scale) .. "/" .. tostring(c2.taxi_damage_limit) .. "/"
      .. tostring(c2.harsh_cooldown) .. "/" .. tostring(c2.loading_timeout) .. "/"
      .. tostring(c2.trip_extra_time) .. "/" .. tostring(c2.rating_window) .. "/"
      .. tostring(c2.pickup_grace) .. "/" .. tostring(c2.pickup_late_fee) .. "/"
      .. tostring(c2.waiting_free_seconds) .. "/" .. tostring(c2.waiting_pay_per_sec) .. "/"
      .. tostring(c2.events_enabled) .. "/" .. tostring(c2.no_show_chance) .. "/"
      .. tostring(c2.address_change_chance) .. "/" .. tostring(c2.multi_stop_enabled) .. "/"
      .. tostring(c2.multi_stop_chance) .. "/" .. tostring(c2.chaining_enabled) .. "/"
      .. tostring(c2.rating_bonus_max) .. "/" .. tostring(c2.cargo_weight_bonus_max))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("tariff_scale=1.5\n")
  events = {}
  local realRandomScale = math.random
  math.random = function(a) if a then return a end return 0.5 end
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  local scaledOffers = parse_offer_list(last_event_for(0, "offers|"))
  local scaledStart = accept_first(0)
  math.random = realRandomScale
  local expectedScaledFare = math.floor((80 + 1.2 * 40) * 1.5 + 0.5)
  report("tariff_scale_multiplies_fare",
    scaledOffers.offers[1] ~= nil and scaledOffers.offers[1].fare == expectedScaledFare
      and scaledStart ~= nil and scaledStart.fare == expectedScaledFare,
    "offer=" .. tostring(scaledOffers.offers[1] and scaledOffers.offers[1].fare)
      .. " start=" .. tostring(scaledStart and scaledStart.fare)
      .. " exp=" .. tostring(expectedScaledFare))
  ke_onMissionAbandon(0, "")
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  write_mission_config("taxi_damage_limit=30\nharsh_cooldown=5\n")
  events = {}
  local realRandomDmg = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local dmgCfgStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  math.random = realRandomDmg
  local profBeforeDmg = make_profile_snapshot(0)
  set_vehicle(0, dmgCfgStart.px, dmgCfgStart.py, dmgCfgStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", dmgCfgStart.px, dmgCfgStart.py, dmgCfgStart.pz))
  ke_onMissionDamage(0, "20"); advance(1)
  ke_onMissionDamage(0, "15")
  local sawPassengerLeft = false
  for _, ev in ipairs(mission_events()) do
    if ev == "abandoned|passenger_left" then sawPassengerLeft = true end
  end
  local dmgLimitEnd = last_event_for(0, "end|")
  local profAfterDmg = make_profile_snapshot(0)
  report("taxi_damage_limit_custom_threshold",
    dmgCfgStart ~= nil and sawPassengerLeft and dmgLimitEnd ~= nil
      and split_payload(dmgLimitEnd)[6] == "passenger_left"
      and profAfterDmg.failures == profBeforeDmg.failures + 1,
    "left=" .. tostring(sawPassengerLeft) .. " end=" .. tostring(dmgLimitEnd and dmgLimitEnd.data))

  setup_world()
  reset_market()
  events = {}
  local harshCfgStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, harshCfgStart.px, harshCfgStart.py, harshCfgStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", harshCfgStart.px, harshCfgStart.py, harshCfgStart.pz))
  ke_onMissionDamage(0, "0.5|harsh") -- 5 -> 4 at t
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh") -- skipped (1s < 5)
  advance(2)
  ke_onMissionDamage(0, "0.5|harsh") -- skipped (3s < 5)
  advance(3)
  ke_onMissionDamage(0, "0.5|harsh") -- 4 -> 3 (6s >= 5)
  local harshCfgEnd = drive_accepted_to_end(0, harshCfgStart)
  local hcParts = split_payload(harshCfgEnd)
  report("harsh_cooldown_custom_seconds",
    hcParts[1] == "end" and tonumber(hcParts[3]) == 3,
    tostring(harshCfgEnd and harshCfgEnd.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  write_mission_config("trip_extra_time=60\nloading_timeout=25\n")
  events = {}
  local realRandomExtra = math.random
  math.random = function(a) if a then return a end return 0.5 end
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  local extraStart = accept_first(0)
  math.random = realRandomExtra
  report("trip_extra_time_and_start_loading_field",
    extraStart ~= nil and extraStart.trip_limit == 200 + 60
      and extraStart.loading_timeout == 25 and extraStart.raw[18] == "25",
    extraStart and ("trip=" .. tostring(extraStart.trip_limit)
      .. " loading=" .. tostring(extraStart.loading_timeout)
      .. " field18=" .. tostring(extraStart.raw[18])) or "no start")

  local profBeforeLoad = make_profile_snapshot(0)
  set_vehicle(0, extraStart.px, extraStart.py, extraStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", extraStart.px, extraStart.py, extraStart.pz))
  local loadingM = state_ref().missions[0]
  local deadlineOk = loadingM ~= nil and loadingM.stage == "loading"
    and loadingM.load_deadline == os.time() + 25
  advance(11)
  ke_onTick()
  local stillLoading = state_ref().missions[0] ~= nil
  advance(15)
  ke_onTick()
  local sawLoadAbandoned = false
  for _, ev in ipairs(mission_events()) do
    if ev == "abandoned|load_timeout" then sawLoadAbandoned = true end
  end
  local loadEnd = last_event_for(0, "end|")
  local profAfterLoad = make_profile_snapshot(0)
  report("loading_timeout_abandons_after_deadline",
    deadlineOk and stillLoading and sawLoadAbandoned and loadEnd ~= nil
      and split_payload(loadEnd)[6] == "load_timeout"
      and profAfterLoad.total == profBeforeLoad.total + 1
      and profAfterLoad.failures == profBeforeLoad.failures + 1
      and state_ref().missions[0] == nil,
    "deadline=" .. tostring(deadlineOk) .. " still=" .. tostring(stillLoading)
      .. " abandoned=" .. tostring(sawLoadAbandoned)
      .. " end=" .. tostring(loadEnd and loadEnd.data))

  setup_world()
  reset_market()
  events = {}
  local unloadStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, unloadStart.px, unloadStart.py, unloadStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", unloadStart.px, unloadStart.py, unloadStart.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local afterLoadM = state_ref().missions[0]
  local clearedOnLoaded = afterLoadM ~= nil and afterLoadM.stage == "to_dropoff"
    and afterLoadM.load_deadline == nil
  set_vehicle(0, unloadStart.dx, unloadStart.dy, unloadStart.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", unloadStart.dx, unloadStart.dy, unloadStart.dz))
  local unloadM = state_ref().missions[0]
  local unloadDeadlineOk = unloadM ~= nil and unloadM.stage == "unloading"
    and unloadM.load_deadline == os.time() + 25
  advance(26)
  ke_onTick()
  local unloadEnd = last_event_for(0, "end|")
  report("loading_deadline_reset_and_unloading_timeout",
    clearedOnLoaded and unloadDeadlineOk and unloadEnd ~= nil
      and split_payload(unloadEnd)[6] == "load_timeout",
    "cleared=" .. tostring(clearedOnLoaded) .. " deadline=" .. tostring(unloadDeadlineOk)
      .. " end=" .. tostring(unloadEnd and unloadEnd.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- A late damage packet must not rewrite an expired timeout as passenger_left.
do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("taxi_damage_limit=90\nloading_timeout=20\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "10") -- 70% accumulated, below the 90% limit
  local beforeM = state_ref().missions[0]
  local accumulatedOk = beforeM ~= nil and tonumber(beforeM.damage_pct) == 70
  advance(21) -- load_deadline expired
  events = {}
  ke_onMissionDamage(0, "30") -- 100% would cross the taxi limit
  local timeoutEv = last_event_for(0, "abandoned|load_timeout")
  local passengerEv = last_event_for(0, "abandoned|passenger_left")
  local stateEv = last_event_for(0, "state|")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  report("damage_after_load_timeout_keeps_timeout",
    sp ~= nil and accumulatedOk and timeoutEv ~= nil and passengerEv == nil
      and stateEv == nil and endEv ~= nil and ep[1] == "end"
      and ep[2] == "0" and ep[3] == "0" and ep[6] == "load_timeout"
      and state_ref().missions[0] == nil,
    "acc=" .. tostring(accumulatedOk) .. " timeout=" .. tostring(timeoutEv ~= nil)
      .. " passenger=" .. tostring(passengerEv ~= nil)
      .. " state=" .. tostring(stateEv ~= nil)
      .. " end=" .. tostring(endEv and endEv.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- Active timeout also outranks a late damage packet during the trip.
do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("taxi_damage_limit=90\nactive_timeout=60\nloading_timeout=120\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open"); advance(1); ke_onMissionDoor(0, "close")
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "10")
  local beforeM = state_ref().missions[0]
  local tripOk = beforeM ~= nil and beforeM.stage == "to_dropoff"
    and tonumber(beforeM.damage_pct) == 70
  advance(((beforeM and beforeM.active_deadline) or 0) - os.time() + 1) -- extended active deadline expired
  events = {}
  ke_onMissionDamage(0, "30")
  local passengerEv = last_event_for(0, "abandoned|passenger_left")
  local stateEv = last_event_for(0, "state|")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  report("damage_after_active_timeout_keeps_timeout",
    sp ~= nil and tripOk and passengerEv == nil and stateEv == nil
      and endEv ~= nil and ep[1] == "end" and ep[2] == "0"
      and ep[3] == "0" and ep[6] == "timeout"
      and ep[7] == "damage:70" and state_ref().missions[0] == nil,
    "trip=" .. tostring(tripOk) .. " passenger=" .. tostring(passengerEv ~= nil)
      .. " state=" .. tostring(stateEv ~= nil)
      .. " end=" .. tostring(endEv and endEv.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- Control: before the deadline the same damage still gives passenger_left.
do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("taxi_damage_limit=90\nloading_timeout=20\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "10"); advance(1)
  ke_onMissionDamage(0, "30") -- 100% crosses the taxi limit before deadline
  local passengerEv = last_event_for(0, "abandoned|passenger_left")
  local timeoutEv = last_event_for(0, "abandoned|load_timeout")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  report("damage_before_deadline_still_passenger_left",
    sp ~= nil and passengerEv ~= nil and timeoutEv == nil
      and endEv ~= nil and ep[1] == "end" and ep[2] == "0"
      and ep[6] == "passenger_left" and state_ref().missions[0] == nil,
    "passenger=" .. tostring(passengerEv ~= nil)
      .. " timeout=" .. tostring(timeoutEv ~= nil)
      .. " end=" .. tostring(endEv and endEv.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- Extended active deadline: long trips stay alive past the old active_timeout
-- window until trip_deadline + loading_timeout.
do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("active_timeout=1200\nloading_timeout=45\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet",
    { px = 100, py = 200, pz = 5, dx = 1000, dy = 200, dz = 5, dist = 8100, eta = 675 })
  math.random = realR
  local acceptedAt = state_ref().missions[0] and state_ref().missions[0].accepted_at or os.time()
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local loadedM = state_ref().missions[0]
  local loadedAt = os.time()
  local loadedEv = last_event_for(0, "loaded|")
  local lp = split_payload(loadedEv)
  local beforeOldTimeout = loadedM ~= nil and loadedM.stage == "to_dropoff"
    and loadedM.trip_limit == 1350
    and loadedM.trip_deadline == loadedAt + 1350
    and tonumber(lp[6]) == 1350
  local target = acceptedAt + 1201
  advance(math.max(0, target - os.time()))
  events = {}
  ke_onTick()
  local activeAfterOld = state_ref().missions[0] ~= nil
    and last_event_for(0, "end|") == nil
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  local arrivedM = state_ref().missions[0]
  local arrivalOk = arrivedM ~= nil and arrivedM.stage == "unloading"
    and arrivedM.transport_finished_at == target
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  report("active_deadline_extends_past_old_timeout_for_long_trip",
    sp ~= nil and sp.trip_limit == 1350 and beforeOldTimeout and activeAfterOld and arrivalOk
      and endEv ~= nil and ep[1] == "end" and ep[6] == "completed" and tonumber(ep[2]) > 0,
    "loaded=" .. tostring(beforeOldTimeout) .. " active=" .. tostring(activeAfterOld)
      .. " arrival=" .. tostring(arrivalOk) .. " end=" .. tostring(endEv and endEv.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("active_timeout=60\nloading_timeout=45\nwaiting_pay_per_sec=0\npickup_late_fee=0\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet",
    { px = 100, py = 200, pz = 5, dx = 1000, dy = 200, dz = 5, dist = 8100, eta = 675 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local loadedM = state_ref().missions[0]
  local acceptedAt = loadedM and loadedM.accepted_at or os.time()
  local tripDeadline = loadedM and loadedM.trip_deadline or 0
  advance(math.max(0, tripDeadline - os.time() + 5))
  local lateAt = os.time()
  local beyondOldActive = lateAt > acceptedAt + 60
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  local lateM = state_ref().missions[0]
  local arrivedOk = lateM ~= nil and lateM.stage == "unloading"
    and lateM.transport_finished_at == lateAt
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  report("active_deadline_allows_late_arrival_within_loading_window",
    sp ~= nil and loadedM ~= nil and loadedM.trip_limit == 1350 and beyondOldActive
      and arrivedOk and endEv ~= nil and ep[1] == "end" and ep[6] == "completed",
    "trip=" .. tostring(loadedM and loadedM.trip_limit) .. " old=" .. tostring(beyondOldActive)
      .. " arrival=" .. tostring(arrivedOk) .. " end=" .. tostring(endEv and endEv.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("active_timeout=60\nloading_timeout=20\nwaiting_pay_per_sec=0\npickup_late_fee=0\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local loadedM = state_ref().missions[0]
  local activeDeadline = loadedM and tonumber(loadedM.active_deadline) or 0
  local extendedOk = loadedM ~= nil and loadedM.trip_limit == 200
    and activeDeadline == loadedM.trip_deadline + 20
  advance(math.max(0, activeDeadline - os.time() + 1))
  events = {}
  ke_onTick()
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  report("active_deadline_timeout_after_trip_and_loading_window",
    sp ~= nil and extendedOk and endEv ~= nil and ep[1] == "end"
      and ep[2] == "0" and ep[3] == "0" and ep[6] == "timeout"
      and state_ref().missions[0] == nil,
    "ext=" .. tostring(extendedOk) .. " end=" .. tostring(endEv and endEv.data)
      .. " cleared=" .. tostring(state_ref().missions[0] == nil))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("active_timeout=60\nloading_timeout=120\nwaiting_pay_per_sec=0\npickup_late_fee=0\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  local loadingM = state_ref().missions[0]
  local beforeLoadedOk = loadingM ~= nil and loadingM.stage == "loading"
    and loadingM.trip_deadline == nil
    and loadingM.active_deadline == loadingM.accepted_at + 60
  local beforeLoadDeadline = loadingM ~= nil and os.time() <= (tonumber(loadingM.load_deadline) or 0)
  if loadingM then
    advance(math.max(0, loadingM.active_deadline - os.time() + 1))
  end
  events = {}
  ke_onTick()
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  report("active_timeout_still_applies_before_loading_completes",
    sp ~= nil and beforeLoadedOk and beforeLoadDeadline and endEv ~= nil
      and ep[1] == "end" and ep[2] == "0" and ep[3] == "0"
      and ep[6] == "timeout" and state_ref().missions[0] == nil,
    "pre=" .. tostring(beforeLoadedOk) .. " load=" .. tostring(beforeLoadDeadline)
      .. " end=" .. tostring(endEv and endEv.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- Retarget and multi-stop update trip_limit before completeLoading; the
-- extended active deadline must use that updated limit.
do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("events_enabled=1\nno_show_chance=0\naddress_change_chance=15\n"
    .. "multi_stop_enabled=0\nactive_timeout=60\nloading_timeout=30\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  KE.mission.addRoute({
    pickup = { x = 100, y = 250, z = 5 }, pickup_label = "P2",
    dropoff = { x = 900, y = 300, z = 5 }, destination = "D2",
    distance = 1500, eta = 120, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  local acceptedAt = state_ref().missions[0] and state_ref().missions[0].accepted_at or os.time()
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local qp = split_payload(last_event_for(0, "route_query|"))
  math.random = realR
  if qp[2] ~= nil then
    ke_onMissionRouteQuery(0, tostring(qp[2]) .. "|3000|0|1")
  end
  local m = state_ref().missions[0]
  local lp = split_payload(last_event_for(0, "loaded|"))
  local tripFactor = m and (m.urgent and 0.8 * 2.0 or 2.0) or 2.0
  local loadedOk = m ~= nil and m.stage == "to_dropoff"
    and m.trip_limit == math.max(20, math.ceil(m.eta * tripFactor))
    and m.trip_limit > (sp and sp.trip_limit or 0)
    and tonumber(lp[6]) == m.trip_limit
    and m.active_deadline == m.trip_deadline + (m.loading_timeout or 30)
    and m.active_deadline > acceptedAt + 60
  advance(math.max(0, acceptedAt + 61 - os.time()))
  events = {}
  ke_onTick()
  local liveAfterOld = os.time() > acceptedAt + 60
    and state_ref().missions[0] ~= nil and last_event_for(0, "end|") == nil
  report("retarget_extends_active_deadline_after_loading",
    sp ~= nil and loadedOk and liveAfterOld,
    "loaded=" .. tostring(loadedOk) .. " live=" .. tostring(liveAfterOld)
      .. " trip=" .. tostring(m and m.trip_limit) .. " active=" .. tostring(m and m.active_deadline))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("multi_stop_enabled=1\nmulti_stop_chance=50\nevents_enabled=0\n"
    .. "active_timeout=60\nloading_timeout=30\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  KE.mission.addRoute({
    pickup = { x = 500, y = 200, z = 5 }, pickup_label = "ViaP",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
    distance = 200, eta = 60, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  local acceptedAt = state_ref().missions[0] and state_ref().missions[0].accepted_at or os.time()
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local qp = split_payload(last_event_for(0, "route_query|"))
  math.random = realR
  if qp[2] ~= nil then
    ke_onMissionRouteQuery(0, tostring(qp[2]) .. "|3000|1800|1")
  end
  local m = state_ref().missions[0]
  local lp = split_payload(last_event_for(0, "loaded|"))
  local tripFactor = m and (m.urgent and 0.8 * 2.0 or 2.0) or 2.0
  local loadedOk = m ~= nil and m.stage == "to_dropoff"
    and m.trip_limit == math.max(20, math.ceil(m.eta * tripFactor))
    and m.trip_limit > (sp and sp.trip_limit or 0)
    and tonumber(lp[6]) == m.trip_limit
    and m.active_deadline == m.trip_deadline + (m.loading_timeout or 30)
    and m.active_deadline > acceptedAt + 60
  advance(math.max(0, acceptedAt + 61 - os.time()))
  events = {}
  ke_onTick()
  local liveAfterOld = os.time() > acceptedAt + 60
    and state_ref().missions[0] ~= nil and last_event_for(0, "end|") == nil
  report("multi_stop_extends_active_deadline_after_loading",
    sp ~= nil and loadedOk and liveAfterOld,
    "loaded=" .. tostring(loadedOk) .. " live=" .. tostring(liveAfterOld)
      .. " trip=" .. tostring(m and m.trip_limit) .. " active=" .. tostring(m and m.active_deadline))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- Cancel before accept is quiet (no stats), cancel active counts once.
setup_world()
reset_market()
ke_onMissionStart(0, "taxi|150|covet")
contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
local profBeforeCancel = make_profile_snapshot(0)
events = {}
ke_onMissionAbandon(0, "")
local sawCancelAbandoned, sawCancelEnd = false, false
for _, m in ipairs(mission_events()) do
  if m == "abandoned|abandoned" then sawCancelAbandoned = true end
  if m:find("^end|") then sawCancelEnd = true end
end
local profAfterCancel = make_profile_snapshot(0)
report("cancel_before_accept_no_failure_stats",
  sawCancelAbandoned and not sawCancelEnd
    and profBeforeCancel.total == profAfterCancel.total
    and profBeforeCancel.failures == profAfterCancel.failures,
  "total=" .. tostring(profBeforeCancel.total) .. "->" .. tostring(profAfterCancel.total))

events = {}
reset_market()
local cancelStart = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
local profBeforeAbandon = make_profile_snapshot(0)
ke_onMissionAbandon(0, "")
ke_onMissionAbandon(0, "")
local profAfterAbandon = make_profile_snapshot(0)
local cancelEnd = last_event_for(0, "end|")
report("active_cancel_counts_once_and_double_abandon_ignored",
  cancelEnd ~= nil and split_payload(cancelEnd)[6] == "abandoned"
    and profAfterAbandon.total == profBeforeAbandon.total + 1
    and profAfterAbandon.failures == profBeforeAbandon.failures + 1,
  "end=" .. tostring(cancelEnd and cancelEnd.data)
    .. " total=" .. tostring(profBeforeAbandon.total) .. "->" .. tostring(profAfterAbandon.total))

-- Abandon without an active mission still acknowledges the HUD reset.
do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  local completed = 0
  local realLog = KE.io.logEvent
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then completed = completed + 1 end
    return realLog(eventType, dataJson)
  end
  events = {}
  sent = {}
  local profBefore = make_profile_snapshot(0)
  ke_onMissionAbandon(0, "")
  local abandonEv = last_event_for(0, "abandoned|")
  local profAfter = make_profile_snapshot(0)
  KE.io.logEvent = realLog
  report("abandon_without_mission_ack",
    abandonEv ~= nil and tostring(abandonEv.data) == "abandoned|idle"
      and last_event_for(0, "end|") == nil
      and state_ref().missions[0] == nil
      and profAfter.total == profBefore.total
      and profAfter.failures == profBefore.failures
      and state_ref().mission_stats[uid_of(0)] == nil and completed == 0,
    "ev=" .. tostring(abandonEv and abandonEv.data)
      .. " total=" .. tostring(profBefore.total) .. "->" .. tostring(profAfter.total)
      .. " completed=" .. tostring(completed))
end

-- Finish send error must not double stats.
events = {}
reset_market()
local errStart = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
local profBeforeErr = make_profile_snapshot(0)
local realTrigger = MP.TriggerClientEvent
local endErrors = 0
MP.TriggerClientEvent = function(pid, event, data)
  if event == "ke_mission" and tostring(data or ""):find("^end|") then
    endErrors = endErrors + 1
    error("trigger failure")
  end
  return realTrigger(pid, event, data)
end
drive_accepted_to_end(0, errStart)
MP.TriggerClientEvent = realTrigger
local profAfterErr = make_profile_snapshot(0)
advance(1)
ke_onTick()
ke_onMissionDoor(0, "close")
local profAfterRetry = make_profile_snapshot(0)
report("mission_finish_send_error_no_double_stats",
  endErrors == 1 and profAfterErr.total == profBeforeErr.total + 1
    and profAfterRetry.total == profAfterErr.total,
  "errors=" .. tostring(endErrors) .. " total=" .. tostring(profBeforeErr.total)
    .. "->" .. tostring(profAfterErr.total) .. "->" .. tostring(profAfterRetry.total))

-- Profile persistence across init and disconnect cleanup.
local statsFile = runtime .. "mission_stats.json"
local statsContent = read_file(statsFile)
local hasDriver0Record = statsContent:find('"name":"Driver0"', 1, true) ~= nil
  and statsContent:find('"records"', 1, true) ~= nil
local crafted = '{"records":[\n'
  .. '{"name":"Driver0","total":7,"score":777,"stars_sum":20,"best_streak":3,"streak":1,"failures":2,"tariff":"business"}\n'
  .. ']}\n'
local wf = io.open(statsFile, "w")
if wf then wf:write(crafted); wf:close() end
ke_onInit()
local profLoaded = profile_parts(0)
report("mission_stats_persist_and_load_on_init",
  hasDriver0Record and profLoaded[2] == "7" and profLoaded[3] == "777"
    and profLoaded[4] == "4.0" and profLoaded[5] == "3" and profLoaded[6] == "2"
    and profLoaded[7] == "business",
  "file=" .. tostring(hasDriver0Record) .. " profile=" .. tostring(profLoaded[2]))

events = {}
reset_market()
set_vehicle(0, 100, 200, 5)
ke_onMissionStart(0, "taxi|150|covet")
local profActive = profile_parts(0)
ke_onPlayerDisconnect(0)
local profAfterDisc = profile_parts(0)
local eventsBeforeRestart = #events
ke_onMissionStart(0, "taxi|150|covet")
local restartOk = #events == eventsBeforeRestart + 1
  and last_event_for(0, "request_route|") ~= nil
ke_onMissionAbandon(0, "")
report("disconnect_clears_active_mission_keeps_stats",
  profAfterDisc[2] == "7" and restartOk,
  "total=" .. tostring(profAfterDisc[2]) .. " restart=" .. tostring(restartOk))

-- =====================================================================
-- 3c. SLIDING RATING WINDOW, PROFILE HISTORY AND PENALTY DETAILS
-- =====================================================================
local function history_entries(text)
  local out = {}
  for tok in tostring(text or ""):gmatch("[^;]+") do
    local reason, stars, score, ts = tok:match("^(%a+),(%d+),(%d+),(%d+)$")
    out[#out + 1] = {
      reason = reason, stars = tonumber(stars),
      score = tonumber(score), ts = tonumber(ts),
    }
  end
  return out
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  KE.mission.loadConfig()
  -- rating_window is clamped to 20..500 in the config file, so the harness
  -- sets the live config directly to exercise a short sliding window.
  KE.mission.config.rating_window = 3
  local function finish_with_stars(want)
    local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
    -- mission start reloads the config from disk; force the short window
    -- right before completion because the config file clamps it to >= 20.
    KE.mission.config.rating_window = 3
    return split_payload(drive_accepted_to_end(0, sp, function()
      for _ = 1, 5 - want do
        advance(1)
        ke_onMissionDamage(0, "4")
      end
    end))
  end
  finish_with_stars(5)
  finish_with_stars(4)
  finish_with_stars(3)
  local prof3 = profile_parts(0)
  local h3 = history_entries(prof3[9])
  local statsAfter3 = read_file(statsFile)
  finish_with_stars(2)
  local prof4 = profile_parts(0)
  local h4 = history_entries(prof4[9])
  local stWin = state_ref().mission_stats[KE.mission.playerKey(0)]
  local recent = (stWin and stWin.recent) or {}
  local recentFile = read_file(statsFile)
  report("rating_window_sliding_average",
    #prof3 == 12 and prof3[4] == "4.0" and prof3[8] == "3"
      and tonumber(prof3[10]) ~= nil and tonumber(prof3[11]) ~= nil
      and tonumber(prof3[12]) ~= nil
      and #h3 == 3 and h3[1].stars == 3 and h3[2].stars == 4 and h3[3].stars == 5
      and h3[1].reason == "completed" and (h3[1].ts or 0) > 0
      and prof4[4] == "3.0" and prof4[8] == "3"
      and #recent == 3 and recent[1].stars == 4 and recent[2].stars == 3
      and recent[3].stars == 2 and recent[3].ts == os.time()
      and #h4 == 3 and h4[1].stars == 2 and h4[2].stars == 3 and h4[3].stars == 4
      and statsAfter3:find('"recent":"', 1, true) ~= nil
      and recentFile:find('"recent":"completed,4,', 1, true) ~= nil
      and recentFile:find(';completed,3,', 1, true) ~= nil
      and recentFile:find(';completed,2,', 1, true) ~= nil
      and recentFile:find("|", 1, true) == nil,
    "avg3=" .. tostring(prof3[4]) .. " avg4=" .. tostring(prof4[4])
      .. " win=" .. tostring(prof4[8]) .. " rec=" .. tostring(#recent)
      .. " hist=" .. tostring(prof4[9]))
end

do
  local KE = ke_module()
  -- Reload the saved recent list through ke_onInit and check profile fields.
  ke_onInit()
  KE.mission.config.rating_window = 3
  local profLoad = profile_parts(0)
  local hLoad = history_entries(profLoad[9])
  local stLoad = state_ref().mission_stats and state_ref().mission_stats[uid_of(0)]
  local loadRecent = (stLoad and stLoad.recent) or {}
  report("rating_recent_persist_and_profile_fields",
    #profLoad == 12 and profLoad[2] == "4" and profLoad[8] == "3"
      and tonumber(profLoad[10]) ~= nil and tonumber(profLoad[11]) ~= nil
      and tonumber(profLoad[12]) ~= nil
      and profLoad[4] == "3.0"
      and #hLoad == 3 and hLoad[1].stars == 2 and hLoad[2].stars == 3
      and hLoad[3].stars == 4
      and #loadRecent == 3 and loadRecent[1].stars == 4
      and loadRecent[3].stars == 2 and loadRecent[3].reason == "completed"
      and (loadRecent[3].score or -1) >= 0
      and loadRecent[3].ts == hLoad[1].ts,
    "fields=" .. tostring(#profLoad) .. " avg=" .. tostring(profLoad[4])
      .. " win=" .. tostring(profLoad[8]) .. " hist=" .. tostring(profLoad[9])
      .. " recent=" .. tostring(#loadRecent))
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  events = {}
  KE.mission.loadConfig()
  local craftedOld = '{"records":[\n'
    .. '{"name":"Driver0","total":7,"score":777,"stars_sum":20,"best_streak":3,"streak":1,"failures":2,"tariff":"business"}\n'
    .. ']}\n'
  local f = io.open(statsFile, "w")
  if f then f:write(craftedOld); f:close() end
  ke_onInit()
  KE.mission.loadConfig()
  local profOld = profile_parts(0)
  local stOld = state_ref().mission_stats[uid_of(0)]
  local fallbackOk = profOld[2] == "7" and profOld[3] == "777"
    and profOld[4] == "4.0" and profOld[8] == "100" and profOld[9] == ""
    and stOld == nil and state_ref().mission_stats_legacy["Driver0"] ~= nil
  local seedStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  drive_accepted_to_end(0, seedStart)
  local profSeed = profile_parts(0)
  local hSeed = history_entries(profSeed[9])
  local legacyCount = 0
  for _, e in ipairs(hSeed) do
    if e.reason == "legacy" and e.stars == 4 and e.score == 0 and e.ts == 0 then
      legacyCount = legacyCount + 1
    end
  end
  local stSeed = state_ref().mission_stats[uid_of(0)]
  report("rating_old_stats_fallback_and_seed",
    fallbackOk and profSeed[2] == "8" and profSeed[4] == "4.2"
      and #hSeed == 6 and legacyCount == 5
      and hSeed[1] ~= nil and hSeed[1].reason == "completed"
      and hSeed[1].stars == 5
      and stSeed ~= nil and #stSeed.recent == 6
      and state_ref().mission_stats_legacy["Driver0"] == nil,
    "fallback=" .. tostring(fallbackOk) .. " avg=" .. tostring(profSeed[4])
      .. " hist=" .. tostring(#hSeed) .. " legacy=" .. tostring(legacyCount)
      .. " recent=" .. tostring(stSeed and #stSeed.recent))
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  events = {}
  KE.mission.loadConfig()
  local injRecent = {}
  for i = 1, 12 do
    injRecent[i] = {
      reason = "completed", stars = ((i - 1) % 5) + 1,
      score = i * 100, ts = 1000 + i,
    }
  end
  state_ref().mission_stats[uid_of(1)] = {
    total = 12, score = 7800, stars_sum = 0, best_streak = 2,
    streak = 0, failures = 0, tariff = "econom", recent = injRecent,
  }
  local profCap = profile_parts(1)
  local hCap = history_entries(profCap[9])
  report("profile_history_cap_and_newest_first",
    #profCap == 12 and profCap[4] == "2.8" and profCap[8] == "100"
      and profCap[10] == "50" and profCap[11] == "50" and profCap[12] == "50"
      and #hCap == 10 and hCap[1].stars == 2 and hCap[1].ts == 1012
      and hCap[10].stars == 3 and hCap[10].ts == 1003,
    "fields=" .. tostring(#profCap) .. " avg=" .. tostring(profCap[4])
      .. " hist=" .. tostring(#hCap) .. " first=" .. tostring(hCap[1] and hCap[1].ts))
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  KE.mission.loadConfig()
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  local endEv = drive_accepted_to_end(0, sp)
  local ep = split_payload(endEv)
  local key = KE.mission.playerKey(0)
  local avgAfterFive = KE.mission.avgStarsFor(0)
  local sp2 = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  advance((sp2 and sp2.wait_limit or 90) + 1)
  ke_onTick()
  local failEnd = split_payload(last_event_for(0, "end|"))
  local avgAfterFail = KE.mission.avgStarsFor(0)
  local st = state_ref().mission_stats[key]
  local recent = (st and st.recent) or {}
  local prof = profile_parts(0)
  local hist = history_entries(prof[9])
  report("rating_zero_star_failure_excluded",
    sp ~= nil and ep[1] == "end" and ep[3] == "5" and avgAfterFive == 5
      and failEnd[1] == "end" and failEnd[3] == "0" and failEnd[6] == "wait_timeout"
      and avgAfterFail == 5
      and st ~= nil and st.total == 2 and st.failures == 1
      and st.stars_sum == 5 and #recent == 1 and recent[1].stars == 5
      and prof[2] == "2" and prof[4] == "5.0" and prof[6] == "1"
      and #hist == 1 and hist[1].reason == "completed" and hist[1].stars == 5,
    "avg5=" .. tostring(avgAfterFive) .. " avgFail=" .. tostring(avgAfterFail)
      .. " total=" .. tostring(st and st.total) .. " failures=" .. tostring(st and st.failures)
      .. " recent=" .. tostring(#recent) .. " prof=" .. table.concat(prof, ","))
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  KE.mission.loadConfig()
  local key = KE.mission.playerKey(0)
  state_ref().mission_stats[key] = {
    name = "Driver0", total = 3, score = 0, stars_sum = 7, best_streak = 0,
    streak = 0, failures = 1, tariff = "econom", recent = {},
    offers_shown = 0, offers_accepted = 0, cancel_driver = 0, cancel_client = 0,
  }
  local avgBefore = KE.mission.avgStarsFor(0)
  local profBefore = profile_parts(0)
  local spFail = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  advance((spFail and spFail.wait_limit or 90) + 1)
  ke_onTick()
  local failEnd = split_payload(last_event_for(0, "end|"))
  local stFail = state_ref().mission_stats[key]
  local avgAfterFail = KE.mission.avgStarsFor(0)
  local profAfterFail = profile_parts(0)
  local failOk = avgBefore == 3.5 and profBefore[4] == "3.5"
    and failEnd[1] == "end" and failEnd[6] == "wait_timeout"
    and stFail ~= nil and stFail.total == 4 and stFail.failures == 2
    and stFail.stars_sum == 7 and #(stFail.recent or {}) == 0
    and avgAfterFail == 3.5 and profAfterFail[4] == "3.5"
  local spOk = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  local endEv = drive_accepted_to_end(0, spOk)
  local ep = split_payload(endEv)
  local stOk = state_ref().mission_stats[key]
  local recent = (stOk and stOk.recent) or {}
  local legacySeeds = 0
  for _, e in ipairs(recent) do
    if e.reason == "legacy" and e.stars == 4 and e.ts == 0 then
      legacySeeds = legacySeeds + 1
    end
  end
  local newStars = tonumber(ep[3]) or 0
  local expectedAvg = (4 * 2 + newStars) / 3
  local expectedProf = string.format("%.1f", math.floor(expectedAvg * 10 + 0.5) / 10)
  local avgAfterOk = KE.mission.avgStarsFor(0)
  local profAfterOk = profile_parts(0)
  report("rating_seed_deferred_until_success",
    failOk and spOk ~= nil and ep[1] == "end" and ep[6] == "completed"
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
  local KE = ke_module()
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  KE.mission.loadConfig()
  KE.mission.config.rating_window = 2
  local key = KE.mission.playerKey(0)
  state_ref().mission_stats[key] = {
    name = "Driver0", total = 4, score = 500, stars_sum = 11, best_streak = 2,
    streak = 0, failures = 1, tariff = "econom",
    recent = {
      { reason = "completed", stars = 2, score = 50, ts = 10 },
      { reason = "completed", stars = 5, score = 100, ts = 20 },
      { reason = "abandoned", stars = 0, score = 0, ts = 30 },
      { reason = "completed", stars = 4, score = 80, ts = 40 },
    },
    offers_shown = 0, offers_accepted = 0, cancel_driver = 0, cancel_client = 0,
  }
  local avg = KE.mission.avgStarsFor(0)
  local prof = profile_parts(0)
  local hist = history_entries(prof[9])
  report("rating_old_recent_zero_entries_filtered",
    avg == 4.5 and prof[4] == "4.5"
      and prof[2] == "4" and prof[6] == "1"
      and #hist == 2 and hist[1].stars == 4 and hist[2].stars == 5
      and hist[1].reason == "completed" and hist[2].reason == "completed",
    "avg=" .. tostring(avg) .. " profAvg=" .. tostring(prof[4])
      .. " hist=" .. tostring(prof[9]))
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  KE.mission.loadConfig()
  local key = KE.mission.playerKey(0)
  local st = {
    name = "Driver0", total = 5, score = 100, stars_sum = 4, best_streak = 0,
    streak = 0, failures = 4, tariff = "econom", recent = {},
    offers_shown = 0, offers_accepted = 0, cancel_driver = 0, cancel_client = 0,
  }
  state_ref().mission_stats[key] = st
  local avg = KE.mission.avgStarsFor(0)
  local prof = profile_parts(0)
  KE.mission.seedRecentFromTotals(st, 100)
  local seededOk = #st.recent == 1 and st.recent[1].reason == "legacy"
    and st.recent[1].stars == 4
  report("rating_legacy_fallback_rated_only",
    avg == 4 and prof[4] == "4.0" and prof[2] == "5" and prof[6] == "4"
      and prof[9] == "" and seededOk,
    "avg=" .. tostring(avg) .. " profAvg=" .. tostring(prof[4])
      .. " hist=" .. tostring(prof[9]) .. " seeded=" .. tostring(seededOk))
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  KE.mission.loadConfig()
  local key = KE.mission.playerKey(0)
  local st = {
    name = "Driver0", total = 3, score = 0, stars_sum = 0, best_streak = 0,
    streak = 0, failures = 3, tariff = "econom", recent = {},
    offers_shown = 0, offers_accepted = 0, cancel_driver = 0, cancel_client = 0,
  }
  state_ref().mission_stats[key] = st
  local avgEmpty = KE.mission.avgStarsFor(0)
  KE.mission.seedRecentFromTotals(st, 100)
  local noSeed = #st.recent == 0
  st.recent = {
    { reason = "abandoned", stars = 0, score = 0, ts = 10 },
    { reason = "wait_timeout", stars = 0, score = 0, ts = 20 },
  }
  local avgZeroOnly = KE.mission.avgStarsFor(0)
  local prof = profile_parts(0)
  report("rating_all_failures_zero_average",
    avgEmpty == 0 and noSeed and avgZeroOnly == 0
      and prof[2] == "3" and prof[4] == "0.0" and prof[6] == "3" and prof[9] == "",
    "avgEmpty=" .. tostring(avgEmpty) .. " avgZero=" .. tostring(avgZeroOnly)
      .. " noSeed=" .. tostring(noSeed) .. " prof=" .. table.concat(prof, ","))
end

do
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  KE.mission.loadConfig()
  local realLog = KE.io.logEvent
  local completedJson = {}
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then
      completedJson[#completedJson + 1] = tostring(dataJson or "")
    end
    return realLog(eventType, dataJson)
  end
  local penStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, penStart.px, penStart.py, penStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", penStart.px, penStart.py, penStart.pz))
  ke_onMissionDamage(0, "5")
  local stEv1 = split_payload(last_event_for(0, "state|"))
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh")
  local stEv2 = split_payload(last_event_for(0, "state|"))
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh") -- cooldown: no harsh, no damage addition
  local stEv3 = split_payload(last_event_for(0, "state|"))
  local activePenalties = {}
  local penM = state_ref().missions[0]
  if penM and type(penM.penalties) == "table" then
    for i = 1, #penM.penalties do activePenalties[i] = penM.penalties[i] end
  end
  local penEnd = drive_accepted_to_end(0, penStart)
  local penParts = split_payload(penEnd)
  KE.io.logEvent = realLog
  local expectedPen = "damage:5;harsh"
  local jsonOk = false
  for _, js in ipairs(completedJson) do
    if js:find('"penalties":"' .. expectedPen .. '"', 1, true) ~= nil then jsonOk = true end
  end
  report("penalties_state_end_and_mission_complete",
    penStart ~= nil and stEv1[5] == "damage:5" and stEv1[7] == "0"
      and stEv2[5] == "damage:5;harsh"
      and stEv3[5] == expectedPen and #activePenalties == 2
      and penParts[1] == "end" and penParts[6] == "completed"
      and penParts[7] == expectedPen and jsonOk,
    "s1=" .. tostring(stEv1[5]) .. " s2=" .. tostring(stEv2[5])
      .. " s3=" .. tostring(stEv3[5]) .. " end=" .. tostring(penParts[7])
      .. " json=" .. tostring(jsonOk))
end

do
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  KE.mission.loadConfig()
  local capStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, capStart.px, capStart.py, capStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", capStart.px, capStart.py, capStart.pz))
  for _ = 1, 8 do
    advance(1)
    ke_onMissionDamage(0, "5")
  end
  local capM = state_ref().missions[0]
  local capCount = (capM and type(capM.penalties) == "table") and #capM.penalties or 0
  local capState = split_payload(last_event_for(0, "state|"))
  local capEnd = drive_accepted_to_end(0, capStart)
  local capParts = split_payload(capEnd)
  local expectedCap = "damage:40"
  local limitM = { penalties = {} }
  for i = 1, 8 do KE.mission.addPenalty(limitM, "tok" .. tostring(i)) end
  local limitOk = #limitM.penalties == 6 and limitM.penalties[1] == "tok3"
    and limitM.penalties[6] == "tok8"
  report("penalties_aggregate_damage_single_token",
    capStart ~= nil and capCount == 1 and capState[5] == expectedCap
      and capParts[7] == expectedCap and limitOk,
    "count=" .. tostring(capCount) .. " state=" .. tostring(capState[5])
      .. " end=" .. tostring(capParts[7]) .. " limit=" .. tostring(limitOk))
end

do
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  KE.mission.loadConfig()
  local capStart = start_and_accept(0, "delivery", 400, "pickup",
    { px = 300, py = 400, dx = 700, dy = 400, dist = 600, eta = 120 })
  set_vehicle(0, capStart.px, capStart.py, capStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", capStart.px, capStart.py, capStart.pz))
  for _ = 1, 3 do
    advance(1)
    ke_onMissionDamage(0, "30")
  end
  local capM = state_ref().missions[0]
  local ninetyOk = capM ~= nil and tonumber(capM.damage_pct) == 90
    and table.concat(capM.penalties, ";") == "damage:90"
  advance(1)
  ke_onMissionDamage(0, "9.5")
  local ninetyNineOk = capM ~= nil
    and math.abs((tonumber(capM.damage_pct) or 0) - 99.5) < 1e-9
    and table.concat(capM.penalties, ";") == "damage:99.5"
  advance(1)
  ke_onMissionDamage(0, "30")
  local hundredOk = capM ~= nil and tonumber(capM.damage_pct) == 100
    and table.concat(capM.penalties, ";") == "damage:100"
  advance(1)
  ke_onMissionDamage(0, "15")
  local cappedOk = capM ~= nil and tonumber(capM.damage_pct) == 100
    and table.concat(capM.penalties, ";") == "damage:100"
  report("damage_token_capped_at_100",
    ninetyOk and ninetyNineOk and hundredOk and cappedOk,
    "pct=" .. tostring(capM and capM.damage_pct)
      .. " pen=" .. tostring(capM and table.concat(capM.penalties, ";")))
end

do
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  KE.mission.loadConfig()
  local rStart = start_and_accept(0, "delivery", 400, "pickup",
    { px = 300, py = 400, dx = 700, dy = 400, dist = 600, eta = 120 })
  set_vehicle(0, rStart.px, rStart.py, rStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", rStart.px, rStart.py, rStart.pz))
  for _ = 1, 9 do
    advance(1)
    ke_onMissionDamage(0, "10.126")
  end
  advance(1)
  ke_onMissionDamage(0, "15")
  local rM = state_ref().missions[0]
  local rPct = rM and tonumber(rM.damage_pct) or -1
  local rPen = rM and type(rM.penalties) == "table"
    and table.concat(rM.penalties, ";") or ""
  local expectedR = "damage:" .. KE.mission.penaltyNum(rPct)
  report("damage_rounding_matches_total",
    rStart ~= nil and rPct == 100 and rPen == "damage:100"
      and rPen == expectedR,
    "pct=" .. tostring(rPct) .. " pen=" .. rPen
      .. " expected=" .. tostring(expectedR))
end

do
  local KE = ke_module()
  local m = { penalties = {} }
  KE.mission.addPenalty(m, "damage:5")
  KE.mission.addPenalty(m, "harsh:2")
  KE.mission.addPenalty(m, "late")
  KE.mission.addPenalty(m, "late")
  local dupText = table.concat(m.penalties, ";")
  local dupOk = dupText == "damage:5;harsh:2;late"
  for i = 1, 7 do KE.mission.addPenalty(m, "late_pickup:" .. tostring(i)) end
  local limitText = table.concat(m.penalties, ";")
  local expected = "damage:5;harsh:2;late_pickup:4;late_pickup:5;late_pickup:6;late_pickup:7"
  local limitOk = limitText == expected and #m.penalties == 6
  KE.mission.addPenalty(m, "damage:5")
  local mergedText = table.concat(m.penalties, ";")
  local mergedOk = mergedText
    == "damage:10;harsh:2;late_pickup:4;late_pickup:5;late_pickup:6;late_pickup:7"
  local full = { penalties = {} }
  for i = 1, 6 do KE.mission.addPenalty(full, "u" .. tostring(i)) end
  KE.mission.addPenalty(full, "harsh")
  KE.mission.addPenalty(full, "damage:7")
  local firstAggText = table.concat(full.penalties, ";")
  local firstAggOk = firstAggText == "u3;u4;u5;u6;harsh;damage:7"
  report("penalty_limit_unique_preserves_aggregates",
    dupOk and limitOk and mergedOk and firstAggOk,
    "dup=" .. tostring(dupOk) .. " dupText=" .. dupText
      .. " limit=" .. tostring(limitOk) .. " limitText=" .. limitText
      .. " merged=" .. tostring(mergedOk) .. " mergedText=" .. mergedText
      .. " firstAgg=" .. tostring(firstAggOk) .. " firstAggText=" .. firstAggText)
end

do
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  KE.mission.loadConfig()
  local realLog = KE.io.logEvent
  local completedJson = {}
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then
      completedJson[#completedJson + 1] = tostring(dataJson or "")
    end
    return realLog(eventType, dataJson)
  end
  local aggStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, aggStart.px, aggStart.py, aggStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", aggStart.px, aggStart.py, aggStart.pz))
  advance(1)
  ke_onMissionDamage(0, "2")
  local stAgg1 = split_payload(last_event_for(0, "state|"))
  advance(2)
  ke_onMissionDamage(0, "0.5|harsh")
  local stAgg2 = split_payload(last_event_for(0, "state|"))
  local aggM1 = state_ref().missions[0]
  local harshOneOk = aggM1 ~= nil and type(aggM1.penalties) == "table" and #aggM1.penalties == 2
    and aggM1.penalties[1] == "damage:2" and aggM1.penalties[2] == "harsh"
  advance(2)
  ke_onMissionDamage(0, "0.5|harsh")
  local stAgg3 = split_payload(last_event_for(0, "state|"))
  advance(1)
  ke_onMissionDamage(0, "3")
  local stAgg4 = split_payload(last_event_for(0, "state|"))
  local aggM = state_ref().missions[0]
  local aggPen = aggM and type(aggM.penalties) == "table"
    and table.concat(aggM.penalties, ";") or ""
  local aggEnd = drive_accepted_to_end(0, aggStart)
  local aggParts = split_payload(aggEnd)
  KE.io.logEvent = realLog
  local expectedAgg = "damage:5;harsh:2"
  local jsonOk = false
  for _, js in ipairs(completedJson) do
    if js:find('"penalties":"' .. expectedAgg .. '"', 1, true) ~= nil then jsonOk = true end
  end
  local direct = { penalties = {} }
  KE.mission.addPenalty(direct, "late")
  KE.mission.addPenalty(direct, "damage:1")
  KE.mission.addPenalty(direct, "wait")
  KE.mission.addPenalty(direct, "damage:2")
  KE.mission.addPenalty(direct, "harsh")
  KE.mission.addPenalty(direct, "harsh:2")
  local directText = table.concat(direct.penalties, ";")
  local importM = { penalties = {} }
  KE.mission.addPenalty(importM, "harsh:4")
  local importText = table.concat(importM.penalties, ";")
  KE.mission.addPenalty(direct, "harsh:0.5")
  local legacyText = table.concat(direct.penalties, ";")
  local orderOk = directText == "late;damage:3;wait;harsh:3"
    and importText == "harsh:4"
    and legacyText == "late;damage:3;wait;harsh:3;harsh:0.5"
  report("penalties_aggregate_damage_and_harsh",
    aggStart ~= nil and stAgg1[5] == "damage:2"
      and stAgg2[5] == "damage:2;harsh" and harshOneOk
      and stAgg3[5] == "damage:2;harsh:2"
      and stAgg4[5] == expectedAgg
      and aggPen == expectedAgg and #((aggM and aggM.penalties) or {}) == 2
      and math.abs((tonumber(aggM and aggM.damage_pct) or 0) - 5) < 1e-9
      and aggParts[1] == "end" and aggParts[6] == "completed"
      and aggParts[7] == expectedAgg and jsonOk and orderOk,
    "s1=" .. tostring(stAgg1[5]) .. " s2=" .. tostring(stAgg2[5])
      .. " s3=" .. tostring(stAgg3[5]) .. " s4=" .. tostring(stAgg4[5])
      .. " pct=" .. tostring(aggM and aggM.damage_pct)
      .. " end=" .. tostring(aggParts[7]) .. " json=" .. tostring(jsonOk)
      .. " direct=" .. tostring(directText) .. " legacy=" .. tostring(legacyText))
end

do
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  KE.mission.loadConfig()
  local realLog = KE.io.logEvent
  local completedJson = {}
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then
      completedJson[#completedJson + 1] = tostring(dataJson or "")
    end
    return realLog(eventType, dataJson)
  end
  local function penaltyText(m)
    if not m or type(m.penalties) ~= "table" then return "" end
    return table.concat(m.penalties, ";")
  end
  local tinyStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, tinyStart.px, tinyStart.py, tinyStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", tinyStart.px, tinyStart.py, tinyStart.pz))
  events = {}
  ke_onMissionDamage(0, "0.004")
  local tinyM1 = state_ref().missions[0]
  local p1 = penaltyText(tinyM1)
  local pct1 = tonumber(tinyM1 and tinyM1.damage_pct) or -1
  local noStateTiny = last_event_for(0, "state|") == nil
  ke_onMissionDamage(0, "0.5")
  local tinyM2 = state_ref().missions[0]
  local p2 = penaltyText(tinyM2)
  local pct2 = tonumber(tinyM2 and tinyM2.damage_pct) or -1
  local noStateHalf = last_event_for(0, "state|") == nil
  ke_onMissionDamage(0, "1.5")
  local tinyM3 = state_ref().missions[0]
  local p3 = penaltyText(tinyM3)
  local pct3 = tonumber(tinyM3 and tinyM3.damage_pct) or -1
  local stTiny3 = split_payload(last_event_for(0, "state|"))
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh")
  local tinyM4 = state_ref().missions[0]
  local p4 = penaltyText(tinyM4)
  local pct4 = tonumber(tinyM4 and tinyM4.damage_pct) or -1
  local stars4 = tonumber(tinyM4 and tinyM4.stars) or 0
  local stTiny4 = split_payload(last_event_for(0, "state|"))
  local tinyEnd = drive_accepted_to_end(0, tinyStart)
  local tinyParts = split_payload(tinyEnd)
  KE.io.logEvent = realLog
  local ignoredOk = p1 == "" and p2 == "" and math.abs(pct1) < 1e-9
    and math.abs(pct2) < 1e-9 and noStateTiny and noStateHalf
  local halfOk = p3 == "damage:1.5" and math.abs(pct3 - 1.5) < 1e-9
    and stTiny3[5] == "damage:1.5"
  local harshOk = p4 == "damage:1.5;harsh" and math.abs(pct4 - 1.5) < 1e-9
    and stars4 == 4 and stTiny4[2] == "4"
  local endOk = tinyParts[1] == "end" and tinyParts[6] == "completed"
    and tinyParts[7] == "damage:1.5;harsh"
  local jsonOk = false
  for _, js in ipairs(completedJson) do
    if js:find('"penalties":"damage:1.5;harsh"', 1, true) ~= nil then jsonOk = true end
    if js:find('"penalties":"damage:0"', 1, true) ~= nil
        or js:find('damage:0;', 1, true) ~= nil then jsonOk = false end
  end
  report("sub_one_percent_damage_ignored",
    tinyStart ~= nil and ignoredOk and halfOk and harshOk and endOk and jsonOk,
    "p1=" .. p1 .. " p2=" .. p2 .. " pct1=" .. tostring(pct1) .. " pct2=" .. tostring(pct2)
      .. " p3=" .. p3 .. " p4=" .. p4 .. " stars=" .. tostring(stars4)
      .. " end=" .. tostring(tinyParts[7]))
end

-- =====================================================================
-- 4. AUDIT: map-bound routes and clamping, stale accept, state event,
--    race cancel, late arrival, strict classes, per-route market cap
-- =====================================================================
do
  local KE = ke_module()
  setup_world()
  reset_market()
  local mapA = { map_path = "maps/a", map_fp = "fpA", map_sig = "sigA", algo = "v1" }
  local mapB = { map_path = "maps/b", map_fp = "fpB", map_sig = "sigB", algo = "v1" }
  KE_TRACK.currentMap = function() return mapA end
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 650, 200, 5, 99999, 5, "P", "D")
  local routeA = nil
  for _, r in pairs(state_ref().mission_routes or {}) do routeA = r end
  local straightA = 500
  local maxA = math.min(15000, math.max(straightA * 12, straightA + 1500))
  local clampOk = routeA ~= nil
    and routeA.distance >= straightA and routeA.distance <= maxA + 1
    and routeA.eta == KE.mission.routeEtaFor(routeA.distance)
    and routeA.eta <= 1800 and routeA.eta >= 10
    and tostring(routeA.map_key or ""):find("maps/a", 1, true) ~= nil
  local offersA = parse_offer_list(last_event_for(0, "offers|"))
  local routesBeforeB = 0
  for _ in pairs(state_ref().mission_routes or {}) do routesBeforeB = routesBeforeB + 1 end
  KE_TRACK.currentMap = function() return mapB end
  ke_onMissionAbandon(0, "")
  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 650, 200, 5, 700, 100, "P", "D")
  local routesAfterB = 0
  for _ in pairs(state_ref().mission_routes or {}) do routesAfterB = routesAfterB + 1 end
  local offersB = parse_offer_list(last_event_for(0, "offers|"))
  KE_TRACK.currentMap = function() return mapA end
  ke_onMissionAbandon(0, "")
  report("routes_bind_to_map_and_clamp_distance_eta",
    clampOk and routesAfterB == routesBeforeB + 1
      and #offersA.offers >= 1 and #offersB.offers >= 1
      and offersB.offers[1].id ~= offersA.offers[1].id,
    "clamp=" .. tostring(clampOk) .. " routes=" .. tostring(routesBeforeB) .. "->" .. tostring(routesAfterB)
      .. " a=" .. tostring(#offersA.offers) .. " b=" .. tostring(#offersB.offers))

  setup_world()
  reset_market()
  ke_onMissionStart(0, "taxi|150|covet")
  events = {}
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D1")
  contribute_route(0, 160, 210, 5, 760, 210, 5, 1200, 100, "P", "D2")
  contribute_route(0, 170, 220, 5, 770, 220, 5, 1200, 100, "P", "D3")
  contribute_route(0, 180, 230, 5, 780, 230, 5, 1200, 100, "P", "D4")
  local limitedRoutes = 0
  for _ in pairs(state_ref().mission_routes or {}) do limitedRoutes = limitedRoutes + 1 end
  report("route_upload_limited_to_three_per_session", limitedRoutes == 3,
    "routes=" .. tostring(limitedRoutes))
  ke_onMissionAbandon(0, "")
end

do
  setup_world()
  reset_market()
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  local firstOffers = parse_offer_list(last_event_for(0, "offers|")).offers
  events = {}
  ke_onMissionAccept(0, "99999")
  local refreshed = last_event_for(0, "offers|")
  local refreshedOffers = parse_offer_list(refreshed).offers
  report("stale_accept_resends_offers_and_does_not_start",
    last_event_for(0, "start|") == nil and refreshed ~= nil
      and #refreshedOffers >= 1 and firstOffers[1] ~= nil
      and refreshedOffers[1].id == firstOffers[1].id,
    "refreshed=" .. tostring(refreshed ~= nil) .. " count=" .. tostring(#refreshedOffers))
  ke_onMissionAbandon(0, "")
end

do
  setup_world()
  reset_market()
  events = {}
  local stateStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  set_vehicle(0, stateStart.px, stateStart.py, stateStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", stateStart.px, stateStart.py, stateStart.pz))
  advance(2)
  ke_onMissionDamage(0, "5")
  local stateEv = last_event_for(0, "state|")
  local stParts = split_payload(stateEv)
  local stM = state_ref().missions[0]
  report("damage_sends_state_event",
    stateStart ~= nil and stateEv ~= nil and stParts[1] == "state"
      and #stParts == 7 and stParts[2] == "4" and tonumber(stParts[3]) > 0
      and stM ~= nil and stM.score == tonumber(stParts[3])
      and #stParts == 7 and stParts[4] == "5" and stParts[6] == tostring(stateStart.fare)
    and stParts[7] == "0",
    tostring(stateEv and stateEv.data) .. " live=" .. tostring(stM and stM.score))
  ke_onMissionAbandon(0, "")
end

do
  setup_world()
  reset_market()
  events = {}
  local arriveStart = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  advance((arriveStart and arriveStart.wait_limit or 30) + 2)
  set_vehicle(0, arriveStart.px, arriveStart.py, arriveStart.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", arriveStart.px, arriveStart.py, arriveStart.pz))
  local lateAbandoned = last_event_for(0, "abandoned|wait_timeout") ~= nil
  local lateEnd = last_event_for(0, "end|")
  local lateParts = split_payload(lateEnd)
  report("arrive_after_wait_deadline_fails_order",
    lateAbandoned and lateEnd ~= nil and lateParts[1] == "end"
      and lateParts[2] == "0" and lateParts[6] == "wait_timeout"
      and state_ref().missions[0] == nil,
    tostring(lateEnd and lateEnd.data))
end

do
  setup_world()
  reset_market()
  events = {}
  local raceStart = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  local profBeforeRace = make_profile_snapshot(0)
  local stRace = state_ref()
  local oldPhase = stRace.phase
  local oldRaceStartTime = stRace.race_start_time
  local oldParticipants = stRace.participants
  stRace.phase = "racing"
  stRace.race_start_time = os.time()
  stRace.participants = { [0] = { name = "Driver0" }, [1] = { name = "Driver1" } }
  events = {}
  ke_onTick()
  local raceAbandoned = last_event_for(0, "abandoned|abandoned") ~= nil
  local raceNoEnd = last_event_for(0, "end|") == nil
  local raceCleared = state_ref().missions[0] == nil
  stRace.phase = "racing"
  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  ke_onMissionStart(1, "taxi|150|covet")
  local blockedStart = last_event_for(0, "request_route|") == nil
    and last_event_for(1, "request_route|") == nil
  stRace.phase = oldPhase
  stRace.race_start_time = oldRaceStartTime
  stRace.participants = oldParticipants or {}
  local profAfterRace = make_profile_snapshot(0)
  report("race_phase_cancels_missions_without_failure",
    raceStart ~= nil and raceAbandoned and raceNoEnd and raceCleared and blockedStart
      and profAfterRace.total == profBeforeRace.total
      and profAfterRace.failures == profBeforeRace.failures,
    "abandoned=" .. tostring(raceAbandoned) .. " noEnd=" .. tostring(raceNoEnd)
      .. " cleared=" .. tostring(raceCleared) .. " blocked=" .. tostring(blockedStart)
      .. " total=" .. tostring(profBeforeRace.total) .. "->" .. tostring(profAfterRace.total))
end

do
  setup_world()
  reset_market()
  events = {}
  -- Vehicle 1 has no position (stale/removed car); vehicle 2 is the active one.
  vehicles[0] = { multi = { [1] = false, [2] = { x = 100, y = 200, z = 5 } } }
  ke_onMissionStart(0, "taxi|150|covet")
  local staleStarted = last_event_for(0, "request_route|") ~= nil
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  local staleOffers = parse_offer_list(last_event_for(0, "offers|")).offers
  local staleAccept = staleOffers[1] and tonumber(staleOffers[1].id) or 0
  if staleAccept > 0 then ke_onMissionAccept(0, tostring(staleAccept)) end
  -- Z differs by 50 m (bridge/height mismatch); 2D arrival must still pass.
  vehicles[0] = { multi = { [1] = false, [2] = { x = 150, y = 200, z = 55 } } }
  events = {}
  ke_onMissionArrive(0, "150|200|5")
  local arrivePrompt = last_event_for(0, "prompt|wait_loading") ~= nil
  report("stale_vehicle_start_and_2d_arrival",
    staleStarted and #staleOffers >= 1 and arrivePrompt,
    "started=" .. tostring(staleStarted) .. " offers=" .. tostring(#staleOffers)
      .. " prompt=" .. tostring(arrivePrompt))
  ke_onMissionAbandon(0, "")
  vehicles[0] = { x = 100, y = 200, z = 5 }
end

do
  setup_world()
  reset_market()
  local mapA = { map_path = "maps/a", map_fp = "fpA", map_sig = "sigA", algo = "v1" }
  local mapB = { map_path = "maps/b", map_fp = "fpB", map_sig = "sigB", algo = "v1" }
  KE_TRACK.currentMap = function() return mapA end
  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  local mapOffer = parse_offer_list(last_event_for(0, "offers|")).offers[1]
  KE_TRACK.currentMap = function() return mapB end
  events = {}
  ke_onMissionAccept(0, tostring(mapOffer and mapOffer.id or ""))
  local mapRejected = last_event_for(0, "start|") == nil
    and last_event_for(0, "offers|") ~= nil
  KE_TRACK.currentMap = function() return mapA end
  ke_onMissionAbandon(0, "")
  report("accept_rejects_offer_from_other_map", mapOffer ~= nil and mapRejected,
    "rejected=" .. tostring(mapRejected))
end

do
  setup_world()
  reset_market()
  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  for _ = 1, 6 do
    advance(2)
    ke_onTick()
  end
  local perRoute = {}
  local taxiOrders, deliveryOrders = 0, 0
  local stCap = state_ref()
  for _, o in pairs(stCap.mission_orders or {}) do
    perRoute[o.route_id] = (perRoute[o.route_id] or 0) + 1
    if o.format == "taxi" then taxiOrders = taxiOrders + 1 end
    if o.format == "delivery" then deliveryOrders = deliveryOrders + 1 end
  end
  local capped = true
  for _, n in pairs(perRoute) do if n > 2 then capped = false end end
  report("market_caps_two_orders_per_route",
    capped and taxiOrders >= 1 and deliveryOrders >= 1 and taxiOrders <= 2 and deliveryOrders <= 2,
    "taxi=" .. tostring(taxiOrders) .. " delivery=" .. tostring(deliveryOrders))
  ke_onMissionAbandon(0, "")
end

-- Race without ready-check must not pull a player who is on an active mission
-- into the race; the mission keeps running while the race starts for others.
do
  setup_world()
  reset_market()
  local settingsPath2 = pluginDir .. "settings.txt"
  local sf2 = io.open(settingsPath2, "w")
  if sf2 then
    sf2:write("language=en\nrace_format=derby\nrandom_start=0\npowerup_mode=off\nready_check_enabled=0\ncountdown_sec=3\nfinish_radius=15\n")
    sf2:close()
  end
  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  local busyStart = accept_first(0)
  local st = state_ref()
  local oldFinish = st.finish
  local oldPhase = st.phase
  st.finish = { x = 0, y = 0, z = 0, radius = 15, label = "Test" }
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  local launched = st.phase == "countdown" or st.phase == "racing" or st.phase == "ready"
  local busyExcluded = launched and st.participants
    and st.participants[0] == nil and st.participants[1] ~= nil
  events = {}
  ke_onTick()
  local missionSurvived = state_ref().missions[0] ~= nil
    and state_ref().missions[0].stage == "to_pickup"
    and last_event_for(0, "abandoned|abandoned") == nil
  ke_onMissionStart(1, "taxi|150|covet")
  local participantBlocked = last_event_for(1, "request_route|") == nil
  report("race_without_ready_check_skips_busy_mission_player",
    busyStart ~= nil and launched and busyExcluded and missionSurvived and participantBlocked,
    "started=" .. tostring(busyStart ~= nil) .. " launched=" .. tostring(launched)
      .. " excluded=" .. tostring(busyExcluded) .. " survived=" .. tostring(missionSurvived)
      .. " blocked=" .. tostring(participantBlocked) .. " phase=" .. tostring(st.phase))
  ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
  st.finish = oldFinish
  st.phase = oldPhase or "idle"
  st.participants = {}
  st.prepare_payloads = {}
  st.pending_ready_start = nil
  st.heat_final = nil
  st.rally_retry = nil
  st.route_retry = nil
  st.car_by_pid = {}
  st.countdown_selection = nil
  ke_onMissionAbandon(0, "")
end

-- Race with ready-check pulls every online player into participants; a player
-- on an active mission loses it on the next tick without a failure, and race
-- participants cannot start a mission.
do
  setup_world()
  reset_market()
  local settingsPath3 = pluginDir .. "settings.txt"
  local sf3 = io.open(settingsPath3, "w")
  if sf3 then
    sf3:write("language=en\nrace_format=derby\nrandom_start=0\npowerup_mode=off\nready_check_enabled=1\ncountdown_sec=3\nfinish_radius=15\n")
    sf3:close()
  end
  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  local readyMissionStart = accept_first(0)
  local profBeforeReadyRace = make_profile_snapshot(0)
  local stReady = state_ref()
  local oldFinishReady = stReady.finish
  local oldPhaseReady = stReady.phase
  stReady.finish = { x = 0, y = 0, z = 0, radius = 15, label = "Test" }
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  local readyLaunched = stReady.phase == "ready" or stReady.phase == "countdown"
    or stReady.phase == "racing"
  local readyBothParticipants = stReady.participants ~= nil
    and stReady.participants[0] ~= nil and stReady.participants[1] ~= nil
  events = {}
  ke_onTick()
  local readyMissionAbandoned = last_event_for(0, "abandoned|abandoned") ~= nil
  local readyNoEnd = last_event_for(0, "end|") == nil
  local readyMissionCleared = state_ref().missions[0] == nil
  ke_onMissionStart(1, "taxi|150|covet")
  local readyParticipantBlocked = last_event_for(1, "request_route|") == nil
  local profAfterReadyRace = make_profile_snapshot(0)
  report("race_with_ready_check_cancels_participant_missions",
    readyMissionStart ~= nil and readyLaunched and readyBothParticipants
      and readyMissionAbandoned and readyNoEnd and readyMissionCleared
      and readyParticipantBlocked
      and profAfterReadyRace.total == profBeforeReadyRace.total
      and profAfterReadyRace.failures == profBeforeReadyRace.failures,
    "started=" .. tostring(readyMissionStart ~= nil) .. " launched=" .. tostring(readyLaunched)
      .. " both=" .. tostring(readyBothParticipants) .. " abandoned=" .. tostring(readyMissionAbandoned)
      .. " noEnd=" .. tostring(readyNoEnd) .. " cleared=" .. tostring(readyMissionCleared)
      .. " blocked=" .. tostring(readyParticipantBlocked)
      .. " total=" .. tostring(profBeforeReadyRace.total) .. "->" .. tostring(profAfterReadyRace.total)
      .. " phase=" .. tostring(stReady.phase))
  ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
  stReady.finish = oldFinishReady
  stReady.phase = oldPhaseReady or "idle"
  stReady.participants = {}
  stReady.prepare_payloads = {}
  stReady.pending_ready_start = nil
  stReady.heat_final = nil
  stReady.rally_retry = nil
  stReady.route_retry = nil
  stReady.car_by_pid = {}
  stReady.countdown_selection = nil
  ke_onMissionAbandon(0, "")
end

-- =====================================================================
-- 5. FINAL ROADMAP STEP: GRACE, PAID WAITING, BONUSES, RATES, EVENTS,
--    MULTI-STOP AND CHAINING
-- =====================================================================
do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("pickup_grace=30\npickup_late_fee=15\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  math.random = realR
  local m = state_ref().missions[0]
  local baseWait = m and m.wait_limit or 0
  local softOk = m ~= nil and baseWait >= 30
    and m.wait_soft_deadline == os.time() + baseWait
    and m.wait_deadline == m.wait_soft_deadline + 30
    and sp ~= nil and sp.wait_limit == baseWait + 30
  local originalFare = sp and sp.fare or 0
  advance(31)
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  m = state_ref().missions[0]
  local expectedFare = math.max(1, math.floor(originalFare * (100 - 15) / 100 + 0.5))
  local stateEv = last_event_for(0, "state|")
  local stateParts = split_payload(stateEv)
  local penaltyOk = m ~= nil and type(m.penalties) == "table" and m.penalties[1] == "late_pickup:15%"
  report("pickup_grace_soft_deadline_and_late_fee",
    softOk and m ~= nil and m.stage == "loading" and m.fare_base == expectedFare
      and penaltyOk and stateEv ~= nil and stateParts[5] == "late_pickup:15%"
      and stateParts[6] == tostring(expectedFare) and stateParts[7] == "0"
      and last_event_for(0, "abandoned|wait_timeout") == nil,
    "soft=" .. tostring(softOk) .. " stage=" .. tostring(m and m.stage)
      .. " fare=" .. tostring(m and m.fare_base) .. " exp=" .. tostring(expectedFare)
      .. " state=" .. tostring(stateEv and stateEv.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("pickup_grace=30\npickup_late_fee=15\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  math.random = realR
  local m = state_ref().missions[0]
  local waitSoft = m and m.wait_soft_deadline or 0
  local waitDead = m and m.wait_deadline or 0
  advance(31)
  ke_onTick()
  local beforeDeadline = state_ref().missions[0] ~= nil
    and last_event_for(0, "abandoned|wait_timeout") == nil
  advance(waitDead - os.time() + 1)
  ke_onTick()
  local sawAbandon = last_event_for(0, "abandoned|wait_timeout") ~= nil
  local endEv = last_event_for(0, "end|")
  local parts = split_payload(endEv)
  report("pickup_grace_wait_timeout_after_deadline",
    sp ~= nil and waitDead == waitSoft + 30 and beforeDeadline and sawAbandon
      and endEv ~= nil and parts[6] == "wait_timeout" and state_ref().missions[0] == nil,
    "deadline=" .. tostring(waitDead - waitSoft) .. " before=" .. tostring(beforeDeadline)
      .. " abandoned=" .. tostring(sawAbandon) .. " end=" .. tostring(endEv and endEv.data))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("waiting_free_seconds=10\nwaiting_pay_per_sec=2\nloading_timeout=45\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  local m = state_ref().missions[0]
  local arrivedOk = m ~= nil and m.arrived_at == os.time()
  advance(20)
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  m = state_ref().missions[0]
  local waitBonus = m and (tonumber(m.wait_bonus) or 0) or 0
  local waitStateEv = last_event_for(0, "state|")
  local waitStateParts = split_payload(waitStateEv)
  local loadOk = m ~= nil and m.stage == "to_dropoff" and waitBonus == 22
    and waitStateEv ~= nil and #waitStateParts == 7 and waitStateParts[7] == "22"
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  ke_onMissionDoor(0, "open")
  advance(1)
  local now = os.time()
  local mNo = {}
  for k, v in pairs(m) do mNo[k] = v end
  mNo.wait_bonus = nil
  local baseScore, baseStars = KE.mission.calcScore(mNo, now)
  local expectedScore, withStars = KE.mission.calcScore(m, now)
  expectedScore = math.min(5000, expectedScore)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local finalScore = tonumber(ep[2]) or -1
  report("paid_waiting_bonus_adds_to_score",
    arrivedOk and loadOk and endEv ~= nil and ep[1] == "end"
      and finalScore == expectedScore and finalScore > baseScore
      and tonumber(ep[3]) == baseStars and withStars == baseStars,
    "arrived=" .. tostring(arrivedOk) .. " bonus=" .. tostring(waitBonus)
      .. " score=" .. tostring(finalScore) .. " base=" .. tostring(baseScore)
      .. " exp=" .. tostring(expectedScore) .. " stars=" .. tostring(ep[3]))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local order = { format = "taxi", distance = 1200, urgent = false }
  local noHist = KE.mission.fareBaseFor("comfort", order, 0)
  local noPid = KE.mission.fareBaseFor("comfort", order)
  local baseFare = 80 + 1.2 * 40
  state_ref().mission_stats[uid_of(0)] = {
    total = 3, score = 0, stars_sum = 15, best_streak = 0, streak = 0, failures = 0,
    tariff = "comfort",
    recent = {
      { reason = "completed", stars = 5, score = 0, ts = 1 },
      { reason = "completed", stars = 5, score = 0, ts = 2 },
      { reason = "completed", stars = 5, score = 0, ts = 3 },
    },
    offers_shown = 0, offers_accepted = 0, cancel_driver = 0, cancel_client = 0,
  }
  local withHist = KE.mission.fareBaseFor("comfort", order, 0)
  local expectedWith = math.floor(baseFare * (1 + (5 / 5) * 10 / 100) + 0.5)
  state_ref().mission_stats[uid_of(1)] = {
    total = 2, score = 0, stars_sum = 6, best_streak = 0, streak = 0, failures = 0,
    tariff = "taxi", recent = {},
    offers_shown = 0, offers_accepted = 0, cancel_driver = 0, cancel_client = 0,
  }
  local fallbackFare = KE.mission.fareBaseFor("comfort", order, 1)
  local expectedFallback = math.floor(baseFare * (1 + (3 / 5) * 10 / 100) + 0.5)
  setup_world()
  reset_market()
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 700, 200, 5, 1200, 100, "P", "D")
  local offer = parse_offer_list(last_event_for(0, "offers|")).offers[1]
  local start = accept_first(0)
  math.random = realR
  report("rating_bonus_fare_for_driver_history",
    noHist == math.floor(baseFare + 0.5) and noPid == noHist
      and withHist == expectedWith and fallbackFare == expectedFallback
      and offer ~= nil and offer.fare == expectedWith
      and start ~= nil and start.fare == expectedWith,
    "noHist=" .. tostring(noHist) .. " noPid=" .. tostring(noPid)
      .. " withHist=" .. tostring(withHist) .. " exp=" .. tostring(expectedWith)
      .. " fallback=" .. tostring(fallbackFare) .. " expFb=" .. tostring(expectedFallback)
      .. " offer=" .. tostring(offer and offer.fare) .. " start=" .. tostring(start and start.fare))
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local order250 = { format = "delivery", distance = 1000, urgent = false, weight_kg = 250 }
  local order20 = { format = "delivery", distance = 1000, urgent = false, weight_kg = 20 }
  local baseCargo = 80 + 1.0 * 40
  local noPid = KE.mission.fareBaseFor("cargo", order250)
  local fare250 = KE.mission.fareBaseFor("cargo", order250, 0)
  local fare20 = KE.mission.fareBaseFor("cargo", order20, 0)
  local exp250 = math.floor(baseCargo * (1 + (250 / 250) * 10 / 100) + 0.5)
  local exp20 = math.floor(baseCargo * (1 + (20 / 250) * 10 / 100) + 0.5)
  local mapKey = KE.mission.currentMapKey()
  local route = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0.5 end
  local genMin = KE.mission.makeOrder(route, "delivery", mapKey)
  local minOk = genMin ~= nil and genMin.weight_kg == 20
  math.random = function(a, b) if a then return b end return 0.5 end
  local genMax = KE.mission.makeOrder(route, "delivery", mapKey)
  local maxOk = genMax ~= nil and genMax.weight_kg == 250
  math.random = function() return 0 end
  local genZero = KE.mission.makeOrder(route, "delivery", mapKey)
  math.random = realR
  local zeroOk = genZero ~= nil and genZero.weight_kg == 20
  report("cargo_weight_bonus_fare",
    noPid == baseCargo and fare250 == exp250 and fare20 == exp20
      and minOk and maxOk and zeroOk,
    "noPid=" .. tostring(noPid) .. " f250=" .. tostring(fare250) .. " exp=" .. tostring(exp250)
      .. " f20=" .. tostring(fare20) .. " exp20=" .. tostring(exp20)
      .. " min=" .. tostring(genMin and genMin.weight_kg)
      .. " max=" .. tostring(genMax and genMax.weight_kg)
      .. " zero=" .. tostring(genZero and genZero.weight_kg))
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local fresh = profile_parts(0)
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 700, 200, 5, 1200, 100, "P", "D")
  math.random = realR
  local st = state_ref().mission_stats[uid_of(0)]
  local shown1 = st ~= nil and st.offers_shown == 1 and st.offers_accepted == 0
  advance(2)
  ke_onTick()
  st = state_ref().mission_stats[uid_of(0)]
  local noDouble = st ~= nil and st.offers_shown == 1
  local offer = parse_offer_list(last_event_for(0, "offers|")).offers[1]
  ke_onMissionAccept(0, tostring(offer and offer.id or ""))
  st = state_ref().mission_stats[uid_of(0)]
  local accepted1 = st ~= nil and st.offers_accepted == 1
  ke_onMissionAbandon(0, "")
  st = state_ref().mission_stats[uid_of(0)]
  local cancel1 = st ~= nil and st.cancel_driver == 1
  local prof = profile_parts(0)
  local fieldsOk = #prof == 12 and prof[10] == "100" and prof[11] == "100" and prof[12] == "50"
  local fileText = read_file(statsFile)
  local persisted = fileText:find('"offers_shown":1', 1, true) ~= nil
    and fileText:find('"offers_accepted":1', 1, true) ~= nil
    and fileText:find('"cancel_driver":1', 1, true) ~= nil
    and fileText:find('"cancel_client":0', 1, true) ~= nil
  ke_onInit()
  local profReload = profile_parts(0)
  local reloadOk = #profReload == 12 and profReload[10] == "100"
    and profReload[11] == "100" and profReload[12] == "50"
  report("mission_rates_profile_fields_and_persistence",
    #fresh == 12 and fresh[10] == "50" and fresh[11] == "50" and fresh[12] == "50"
      and shown1 and noDouble and accepted1 and cancel1 and fieldsOk and persisted and reloadOk,
    "fresh=" .. tostring(#fresh) .. "/" .. tostring(fresh[10]) .. "/"
      .. tostring(fresh[11]) .. "/" .. tostring(fresh[12])
      .. " shown=" .. tostring(st and st.offers_shown)
      .. " accepted=" .. tostring(st and st.offers_accepted)
      .. " cancel=" .. tostring(st and st.cancel_driver)
      .. " prof=" .. tostring(prof[10]) .. "/" .. tostring(prof[11]) .. "/" .. tostring(prof[12]))
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  local function measure(shown, accepted, cancelDriver)
    setup_world()
    reset_market()
    state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
    state_ref().mission_stats[uid_of(0)] = {
      total = 0, score = 0, stars_sum = 0, best_streak = 0, streak = 0, failures = 0,
      tariff = "taxi", recent = {}, offers_shown = shown, offers_accepted = accepted,
      cancel_driver = cancelDriver, cancel_client = 0,
    }
    local realR = math.random
    math.random = function(a) if a then return a end return 0.5 end
    local before = os.time()
    ke_onMissionStart(0, "taxi|150|covet")
    contribute_route(0, 100, 200, 5, 700, 200, 5, 1200, 100, "P", "D")
    math.random = realR
    local m = state_ref().missions[0]
    local _, _, prio = KE.mission.playerRates(KE.mission.playerKey(0))
    return m and m.next_offer_at and (m.next_offer_at - before) or -1, prio
  end
  local spacing100, p100 = measure(1000, 1000, 0)
  local spacing50, p50 = measure(1000, 1, 0)
  local spacing0, p0 = measure(1000, 1, 1)
  report("priority_affects_offer_spacing",
    p100 == 100 and math.abs(spacing100 - 4.5) < 0.001
      and p50 == 50 and math.abs(spacing50 - 6) < 0.001
      and p0 == 0 and math.abs(spacing0 - 7.5) < 0.001,
    "p100=" .. tostring(p100) .. " s=" .. tostring(spacing100)
      .. " p50=" .. tostring(p50) .. " s=" .. tostring(spacing50)
      .. " p0=" .. tostring(p0) .. " s=" .. tostring(spacing0))
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("events_enabled=1\nno_show_chance=50\naddress_change_chance=0\nmulti_stop_enabled=0\n")
  events = {}
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  local m = state_ref().missions[0]
  state_ref().mission_orders[9999] = {
    id = 9999, reserved_by = 0, format = "taxi",
    map_key = KE.mission.currentMapKey(), expires_at = os.time() + 300,
  }
  if m then m.chained_order_id = 9999 end
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  math.random = realR
  local abandonedNoShow = last_event_for(0, "abandoned|no_show") ~= nil
  local noEnd = last_event_for(0, "end|") == nil
  local cleared = state_ref().missions[0] == nil
  local releaseOk = state_ref().mission_orders[9999] ~= nil
    and state_ref().mission_orders[9999].reserved_by == nil
  local st = state_ref().mission_stats[uid_of(0)]
  local statsOk = st ~= nil and st.cancel_client == 1
    and (st.total or 0) == 0 and (st.failures or 0) == 0
  local prof = profile_parts(0)
  local profOk = prof[2] == "0" and prof[6] == "0"
  report("no_show_abandons_without_failure",
    sp ~= nil and abandonedNoShow and noEnd and cleared and releaseOk and statsOk and profOk,
    "abandoned=" .. tostring(abandonedNoShow) .. " end=" .. tostring(not noEnd)
      .. " cleared=" .. tostring(cleared) .. " released=" .. tostring(releaseOk)
      .. " cancel_client=" .. tostring(st and st.cancel_client)
      .. " total=" .. tostring(st and st.total) .. " failures=" .. tostring(st and st.failures))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- Client/passenger cancels a solo order while the driver is still on the way
-- to pickup (halfway through the pickup wait limit), without a failure.
do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("events_enabled=1\nno_show_chance=50\naddress_change_chance=0\nmulti_stop_enabled=0\n")
  events = {}
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local completedLogged = 0
  local realLog = KE.io.logEvent
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then completedLogged = completedLogged + 1 end
    return realLog(eventType, dataJson)
  end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  local m = state_ref().missions[0]
  local scheduledOk = m ~= nil and m.client_cancel_checked == false
    and m.client_cancel_at == os.time() + math.max(5, math.floor((m.wait_limit or 30) * 0.5))
  state_ref().mission_orders[9999] = {
    id = 9999, reserved_by = 0, format = "taxi",
    map_key = KE.mission.currentMapKey(), expires_at = os.time() + 300,
  }
  if m then m.chained_order_id = 9999 end
  set_vehicle(0, 900, 900, 5)
  local cancelAt = m and m.client_cancel_at or 0
  advance(math.max(0, cancelAt - os.time() - 1))
  events = {}
  ke_onTick()
  local beforeTimeOk = state_ref().missions[0] ~= nil
    and last_event_for(0, "abandoned|") == nil
  advance(1)
  ke_onTick()
  math.random = realR
  local abandoned = last_event_for(0, "abandoned|client_cancel")
  local cancelled = abandoned ~= nil and tostring(abandoned.data) == "abandoned|client_cancel"
  local cleared = state_ref().missions[0] == nil
  local noEnd = last_event_for(0, "end|") == nil
  local noComplete = completedLogged == 0
  local released = state_ref().mission_orders[9999] ~= nil
    and state_ref().mission_orders[9999].reserved_by == nil
    and m ~= nil and m.chained_order_id == nil
  local st = state_ref().mission_stats[uid_of(0)]
  local statsOk = st ~= nil and st.cancel_client == 1 and (st.total or 0) == 0
    and (st.failures or 0) == 0 and #(st.recent or {}) == 0
    and (st.stars_sum or 0) == 0
  local prof = profile_parts(0)
  local profOk = prof[2] == "0" and prof[6] == "0" and prof[4] == "0.0"
  advance(5)
  ke_onTick()
  local abandonCount = 0
  for _, ev in ipairs(mission_events()) do
    if ev == "abandoned|client_cancel" then abandonCount = abandonCount + 1 end
  end
  local singleOk = abandonCount == 1 and st ~= nil and st.cancel_client == 1
  report("client_cancel_during_to_pickup",
    sp ~= nil and scheduledOk and beforeTimeOk and cancelled and cleared and noEnd
      and noComplete and released and statsOk and profOk and singleOk,
    "scheduled=" .. tostring(scheduledOk) .. " before=" .. tostring(beforeTimeOk)
      .. " abandoned=" .. tostring(abandoned and abandoned.data)
      .. " cleared=" .. tostring(cleared) .. " end=" .. tostring(not noEnd)
      .. " complete=" .. tostring(completedLogged) .. " released=" .. tostring(released)
      .. " cancel_client=" .. tostring(st and st.cancel_client)
      .. " total=" .. tostring(st and st.total) .. " failures=" .. tostring(st and st.failures)
      .. " count=" .. tostring(abandonCount) .. " prof=" .. table.concat(prof, ","))
  KE.io.logEvent = realLog
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  local function check_no_cancel(cfgText)
    setup_world()
    reset_market()
    events = {}
    state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
    write_mission_config(cfgText)
    local realR = math.random
    math.random = function(a, b) if a then return a end return 0 end
    local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
    local m = state_ref().missions[0]
    set_vehicle(0, 900, 900, 5)
    local cancelAt = m and m.client_cancel_at or 0
    advance(math.max(1, cancelAt - os.time()))
    ke_onTick()
    math.random = realR
    local cur = state_ref().missions[0]
    local st = state_ref().mission_stats[uid_of(0)]
    local ok = sp ~= nil and cur ~= nil and cur.stage == "to_pickup"
      and cur.client_cancel_checked == true
      and last_event_for(0, "abandoned|") == nil
      and last_event_for(0, "end|") == nil
      and (st == nil or (st.cancel_client or 0) == 0)
    return ok
  end
  local offOk = check_no_cancel("events_enabled=0\nno_show_chance=50\naddress_change_chance=0\nmulti_stop_enabled=0\n")
  local zeroOk = check_no_cancel("events_enabled=1\nno_show_chance=0\naddress_change_chance=0\nmulti_stop_enabled=0\n")
  os.remove(configPath)
  KE.mission.loadConfig()
  report("client_cancel_disabled_or_zero_chance", offOk and zeroOk,
    "off=" .. tostring(offOk) .. " zero=" .. tostring(zeroOk))
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("events_enabled=1\nno_show_chance=50\naddress_change_chance=0\nmulti_stop_enabled=0\n")
  events = {}
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  set_vehicle(0, sp.px, sp.py, sp.pz)
  advance(20)
  ke_onTick()
  local nearOk = state_ref().missions[0] ~= nil
    and state_ref().missions[0].client_cancel_checked == true
    and last_event_for(0, "abandoned|") == nil
    and last_event_for(0, "end|") == nil

  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  KE.mission.loadConfig()
  local sp2 = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  set_vehicle(0, sp2.px, sp2.py, sp2.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp2.px, sp2.py, sp2.pz))
  local m2 = state_ref().missions[0]
  local stageLoading = m2 ~= nil and m2.stage == "loading"
  set_vehicle(0, 900, 900, 5)
  advance(20)
  ke_onTick()
  math.random = realR
  local loadingOk = stageLoading and state_ref().missions[0] ~= nil
    and state_ref().missions[0].stage == "loading"
    and last_event_for(0, "abandoned|") == nil
    and last_event_for(0, "end|") == nil
  os.remove(configPath)
  KE.mission.loadConfig()
  report("client_cancel_skipped_near_pickup_or_loading",
    nearOk and loadingOk,
    "near=" .. tostring(nearOk) .. " loading=" .. tostring(loadingOk)
      .. " stage=" .. tostring(state_ref().missions[0] and state_ref().missions[0].stage))
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("events_enabled=1\nno_show_chance=50\naddress_change_chance=0\nmulti_stop_enabled=0\n")
  events = {}
  local realR = math.random
  local roll = 0.99
  math.random = function(a, b) if a then return a end return roll end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  local m = state_ref().missions[0]
  set_vehicle(0, 900, 900, 5)
  advance(20)
  ke_onTick()
  local afterFirstChecked = m ~= nil and m.client_cancel_checked == true
    and state_ref().missions[0] ~= nil
    and last_event_for(0, "abandoned|") == nil
  roll = 0
  advance(10)
  ke_onTick()
  advance(10)
  ke_onTick()
  math.random = realR
  local st = state_ref().mission_stats[uid_of(0)]
  local ok = sp ~= nil and afterFirstChecked and state_ref().missions[0] ~= nil
    and last_event_for(0, "abandoned|") == nil
    and last_event_for(0, "end|") == nil
    and (st == nil or (st.cancel_client or 0) == 0)
  os.remove(configPath)
  KE.mission.loadConfig()
  report("client_cancel_single_attempt", ok,
    "checked=" .. tostring(m and m.client_cancel_checked)
      .. " alive=" .. tostring(state_ref().missions[0] ~= nil)
      .. " cancel_client=" .. tostring(st and st.cancel_client))
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("events_enabled=1\nno_show_chance=50\naddress_change_chance=0\nmulti_stop_enabled=0\n")
  events = {}
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  set_vehicle(0, 900, 900, 5)
  advance(20)
  ke_onTick()
  math.random = realR
  local cancelled = last_event_for(0, "abandoned|client_cancel") ~= nil
    and state_ref().missions[0] == nil
  events = {}
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  ke_onMissionDamage(0, "30")
  ke_onMissionDamage(0, "30|harsh")
  ke_onTick()
  local staysCleared = state_ref().missions[0] == nil
    and last_event_for(0, "start|") == nil
    and last_event_for(0, "end|") == nil
    and last_event_for(0, "prompt|") == nil
    and last_event_for(0, "loaded|") == nil
  local st = state_ref().mission_stats[uid_of(0)]
  local statsOk = st ~= nil and (st.cancel_client or 0) == 1
    and (st.total or 0) == 0 and (st.failures or 0) == 0
  os.remove(configPath)
  KE.mission.loadConfig()
  report("client_cancel_ignores_late_events",
    cancelled and staysCleared and statsOk,
    "cancelled=" .. tostring(cancelled) .. " cleared=" .. tostring(staysCleared)
      .. " cancel_client=" .. tostring(st and st.cancel_client)
      .. " total=" .. tostring(st and st.total) .. " failures=" .. tostring(st and st.failures))
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("events_enabled=1\nno_show_chance=50\naddress_change_chance=0\nmulti_stop_enabled=0\n")
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  local m = state_ref().missions[0]
  local cancelAt = m and m.client_cancel_at or 0
  advance(math.max(1, cancelAt - os.time()))
  events = {}
  vehicles[0] = nil
  ke_onTick()
  local missingOk = state_ref().missions[0] ~= nil and m.client_cancel_checked == false
    and last_event_for(0, "abandoned|") == nil
  vehicles[0] = { multi = { [1] = false } }
  ke_onTick()
  local invalidOk = state_ref().missions[0] ~= nil and m.client_cancel_checked == false
    and last_event_for(0, "abandoned|") == nil
  local realGetVehicles = MP.GetPlayerVehicles
  MP.GetPlayerVehicles = nil
  ke_onTick()
  MP.GetPlayerVehicles = realGetVehicles
  local noApiOk = state_ref().missions[0] ~= nil and m.client_cancel_checked == false
    and last_event_for(0, "abandoned|") == nil
  set_vehicle(0, 900, 900, 5)
  events = {}
  ke_onTick()
  local farCancelOk = last_event_for(0, "abandoned|client_cancel") ~= nil
    and state_ref().missions[0] == nil and m.client_cancel_checked == true
  local stFar = state_ref().mission_stats[uid_of(0)]
  farCancelOk = farCancelOk and stFar ~= nil and stFar.cancel_client == 1

  setup_world()
  reset_market()
  events = {}
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  KE.mission.loadConfig()
  local sp2 = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  local m2 = state_ref().missions[0]
  local cancelAt2 = m2 and m2.client_cancel_at or 0
  advance(math.max(1, cancelAt2 - os.time()))
  vehicles[0] = nil
  events = {}
  ke_onTick()
  local unknownNearOk = state_ref().missions[0] ~= nil and m2.client_cancel_checked == false
    and last_event_for(0, "abandoned|") == nil
  set_vehicle(0, sp2.px, sp2.py, sp2.pz)
  ke_onTick()
  local nearOk = unknownNearOk and state_ref().missions[0] ~= nil
    and m2.client_cancel_checked == true
    and last_event_for(0, "abandoned|") == nil
  set_vehicle(0, 900, 900, 5)
  ke_onTick()
  local checkedBlocksOk = state_ref().missions[0] ~= nil
    and last_event_for(0, "abandoned|") == nil
  math.random = realR
  os.remove(configPath)
  KE.mission.loadConfig()
  report("client_cancel_unknown_position_skips_and_retries",
    sp ~= nil and missingOk and invalidOk and noApiOk and farCancelOk
      and nearOk and checkedBlocksOk,
    "missing=" .. tostring(missingOk) .. " invalid=" .. tostring(invalidOk)
      .. " noApi=" .. tostring(noApiOk) .. " far=" .. tostring(farCancelOk)
      .. " near=" .. tostring(nearOk) .. " blocked=" .. tostring(checkedBlocksOk))
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("events_enabled=1\nno_show_chance=0\naddress_change_chance=15\nmulti_stop_enabled=0\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  KE.mission.addRoute({
    pickup = { x = 100, y = 250, z = 5 }, pickup_label = "P2",
    dropoff = { x = 900, y = 300, z = 5 }, destination = "D2",
    distance = 1500, eta = 120, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local queryEv = last_event_for(0, "route_query|")
  local qp = split_payload(queryEv)
  local beforeReply = last_event_for(0, "retarget|") == nil
    and last_event_for(0, "loaded|") == nil
    and state_ref().missions[0] ~= nil
    and state_ref().missions[0].pending_route_event ~= nil
  math.random = realR
  if qp[2] ~= nil then
    ke_onMissionRouteQuery(0, tostring(qp[2]) .. "|3000|0|1")
  end
  local retarget = last_event_for(0, "retarget|")
  local rp = split_payload(retarget)
  local loaded = last_event_for(0, "loaded|")
  local lp = split_payload(loaded)
  local m = state_ref().missions[0]
  local oldFare = sp and sp.fare or 0
  local newFare = math.floor(oldFare * 1.1 + 0.5)
  local straight = math.sqrt((900 - 100) * (900 - 100) + (300 - 200) * (300 - 200))
  local expDist = KE.mission.clampRouteDistance(3000, straight)
  local expEta = KE.mission.clampRouteEta(math.floor(expDist / 12 + 0.5), expDist)
  local expTrip = math.max(20, math.ceil(expEta * ((m and m.urgent) and 0.8 * 2.0 or 2.0)))
  report("address_change_retargets_destination_and_fare",
    sp ~= nil and beforeReply and queryEv ~= nil
      and qp[1] == "route_query" and qp[2] ~= nil and qp[3] == "retarget"
      and qp[4] == "100.0" and qp[5] == "200.0" and qp[6] == "5.0"
      and qp[7] == "900.0" and qp[8] == "300.0" and qp[9] == "5.0"
      and qp[10] == "0.0" and qp[11] == "0.0" and qp[12] == "0.0"
      and retarget ~= nil and rp[1] == "retarget"
      and rp[2] == "900.0" and rp[3] == "300.0" and rp[4] == "5.0"
      and rp[5] == "D2" and tonumber(rp[6]) == newFare
      and tonumber(rp[7]) == expTrip
      and loaded ~= nil and lp[2] == "900.0" and lp[3] == "300.0"
      and lp[4] == "5.0" and lp[5] == "D2"
      and m ~= nil and m.stage == "to_dropoff" and m.dropoff.x == 900
      and m.dropoff.y == 300 and m.destination == "D2" and m.fare_base == newFare
      and m.eta == expEta and m.trip_limit == expTrip
      and m.pending_route_event == nil
      and math.abs((tonumber(m.distance) or 0) - expDist) < 0.01,
    "query=" .. tostring(queryEv and queryEv.data)
      .. " retarget=" .. tostring(retarget and retarget.data)
      .. " loaded=" .. tostring(loaded and loaded.data)
      .. " fare=" .. tostring(m and m.fare_base) .. " exp=" .. tostring(newFare)
      .. " trip=" .. tostring(m and m.trip_limit) .. " expTrip=" .. tostring(expTrip))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("multi_stop_enabled=1\nmulti_stop_chance=50\nevents_enabled=0\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  KE.mission.addRoute({
    pickup = { x = 500, y = 200, z = 5 }, pickup_label = "ViaP",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
    distance = 200, eta = 60, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local queryEv = last_event_for(0, "route_query|")
  local qp = split_payload(queryEv)
  local beforeReply = last_event_for(0, "loaded|") == nil
    and state_ref().missions[0] ~= nil
    and state_ref().missions[0].pending_route_event ~= nil
  math.random = realR
  if qp[2] ~= nil then
    ke_onMissionRouteQuery(0, tostring(qp[2]) .. "|3000|1800|1")
  end
  local loaded = last_event_for(0, "loaded|")
  local lp = split_payload(loaded)
  local m = state_ref().missions[0]
  local msTotalDist = KE.mission.clampRouteDistance(3000 + 1800, 600)
  local msEta = KE.mission.clampRouteEta(math.floor(msTotalDist / 12 + 0.5), msTotalDist)
  local msTrip = math.max(20, math.ceil(msEta * (m and m.urgent and 0.8 * 2.0 or 2.0)))
  local viaOk = beforeReply and queryEv ~= nil
    and qp[1] == "route_query" and qp[3] == "multi"
    and qp[4] == "100.0" and qp[5] == "200.0" and qp[6] == "5.0"
    and qp[7] == "500.0" and qp[8] == "200.0" and qp[9] == "5.0"
    and qp[10] == "700.0" and qp[11] == "200.0" and qp[12] == "5.0"
    and loaded ~= nil and lp[2] == "500.0" and lp[3] == "200.0"
    and lp[4] == "5.0" and lp[5] == "Intermediate stop: ViaP" and tonumber(lp[6]) == msTrip
    and m ~= nil and m.stage == "to_dropoff" and type(m.legs) == "table"
    and #m.legs == 2 and m.leg_index == 1
    and m.legs[1].label == "ViaP" and m.legs[2].label == "D1"
    and m.eta == msEta and m.trip_limit == msTrip
    and math.abs((tonumber(m.distance) or 0) - msTotalDist) < 0.01
    and msTotalDist == 4800 and m.pending_route_event == nil
    and m.trip_deadline == os.time() + msTrip
  local tripDeadlineBefore = m and m.trip_deadline
  local tripLimitBefore = m and m.trip_limit
  set_vehicle(0, 500, 200, 5)
  ke_onMissionArrive(0, "500.0|200.0|5.0")
  m = state_ref().missions[0]
  local viaArriveOk = m ~= nil and m.stage == "unloading"
    and m.arrived_at == os.time() and m.load_deadline ~= nil
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  m = state_ref().missions[0]
  local legEv = last_event_for(0, "leg|")
  local legP = split_payload(legEv)
  -- Intermediate multi-stop legs keep the original trip timer and limit:
  -- the timer is intentionally not restarted or recalculated per leg.
  local midOk = m ~= nil and m.stage == "to_dropoff" and m.leg_index == 2
    and last_event_for(0, "end|") == nil
    and legEv ~= nil and legP[2] == "700.0" and legP[3] == "200.0"
    and legP[4] == "5.0" and legP[5] == "D1"
    and m.trip_deadline == tripDeadlineBefore
    and m.trip_limit == tripLimitBefore
  set_vehicle(0, 700, 200, 5)
  ke_onMissionArrive(0, "700.0|200.0|5.0")
  m = state_ref().missions[0]
  local finalArriveOk = m ~= nil and m.stage == "unloading"
    and m.arrived_at == os.time()
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local finishOk = endEv ~= nil and ep[1] == "end" and ep[6] == "completed"
    and state_ref().missions[0] == nil
  report("multi_stop_route_intermediate_leg_and_final_finish",
    sp ~= nil and viaOk and viaArriveOk and midOk and finalArriveOk and finishOk,
    "loaded=" .. tostring(loaded and loaded.data) .. " leg=" .. tostring(legEv and legEv.data)
      .. " end=" .. tostring(endEv and endEv.data)
      .. " exp=" .. tostring(msTotalDist) .. "/" .. tostring(msEta) .. "/" .. tostring(msTrip))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("chaining_enabled=1\noffer_timeout=25\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 3900, y = 200, z = 5 }, destination = "D1",
    distance = 3800, eta = 100, map_key = mapKey,
  })
  local r2 = KE.mission.addRoute({
    pickup = { x = 3950, y = 200, z = 5 }, pickup_label = "P2",
    dropoff = { x = 4300, y = 200, z = 5 }, destination = "D2",
    distance = 450, eta = 80, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0.5 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  local o2 = KE.mission.makeOrder(r2, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  math.random = realR
  local m = state_ref().missions[0]
  local oldSearchId = m and m.route_search_id
  local reserved = m ~= nil and m.stage == "unloading"
    and m.chained_order_id == o2.id
    and m.seen_orders ~= nil and m.seen_orders[o2.id] == true
    and state_ref().mission_orders[o2.id] ~= nil
    and state_ref().mission_orders[o2.id].reserved_by == 0
  set_vehicle(1, 3950, 200, 5)
  local otherPick = KE.mission.findOrder(1, { format = "taxi", seen_orders = {} })
  local hiddenFromOther = otherPick == nil
  events = {}
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local evList = mission_events()
  local lastEv = evList[#evList] or ""
  local prevEv = evList[#evList - 1] or ""
  local endEv = last_event_for(0, "end|")
  local newStartAtFinish = last_event_for(0, "start|")
  local offersEv = last_event_for(0, "offers|")
  local offersParsed = parse_offer_list(offersEv)
  local newM = state_ref().missions[0]
  local st = state_ref().mission_stats[uid_of(0)]
  local acceptedBefore = st and tonumber(st.offers_accepted) or -1
  local expiry = state_ref().mission_orders[o2.id]
  local browsingOk = newM ~= nil and newM.stage == "browsing"
    and type(newM.offers) == "table" and #newM.offers == 1 and newM.offers[1] == o2.id
    and newM.seen_orders ~= nil and newM.seen_orders[o2.id] == true
    and newM.chained_order_id == o2.id
    and newM.offer_timeout == 25
    and newM.started_at == os.time()
    and newM.origin ~= nil and math.abs(newM.origin.x - sp.dx) < 0.5
    and newM.origin.y == sp.dy
    and newM.route_search_id ~= nil and newM.route_search_id ~= ""
    and newM.route_search_id ~= oldSearchId
    and newM.route_protocol_seen == false
    and expiry ~= nil and expiry.reserved_by == 0
    and offersEv ~= nil and #offersParsed.offers == 1
    and offersParsed.offers[1].id == tostring(o2.id)
    and newStartAtFinish == nil
  -- Another driver still cannot accept the reserved order.
  events = {}
  set_vehicle(1, 3950, 200, 5)
  ke_onMissionStart(1, "taxi|150|covet")
  state_ref().missions[1].offers = { o2.id }
  ke_onMissionAccept(1, tostring(o2.id))
  local otherBlocked = last_event_for(1, "start|") == nil
    and state_ref().missions[1].stage == "browsing"
    and state_ref().mission_orders[o2.id] ~= nil
    and state_ref().mission_orders[o2.id].reserved_by == 0
  ke_onMissionAbandon(1, "")
  -- Owner accepts the offered chained order from browsing.
  events = {}
  ke_onMissionAccept(0, tostring(o2.id))
  local newStartEv = last_event_for(0, "start|")
  local nsp = parse_start(newStartEv)
  local activeM = state_ref().missions[0]
  local marketGone = state_ref().mission_orders[o2.id] == nil
  local acceptedAfter = st and tonumber(st.offers_accepted) or -1
  local chainOk = activeM ~= nil and activeM.stage == "to_pickup"
    and activeM.pickup.x == 3950 and activeM.dropoff.x == 4300
    and activeM.destination == "D2" and activeM.fare_base == nsp.fare
    and activeM.wait_limit >= 30 and nsp.wait_limit == activeM.wait_limit + 30
    and activeM.wait_soft_deadline == os.time() + activeM.wait_limit
    and activeM.wait_deadline == activeM.wait_soft_deadline + 30
    and type(activeM.penalties) == "table" and #activeM.penalties == 0
    and activeM.active_timeout ~= nil and activeM.loading_timeout ~= nil
    and nsp.wait_soft_sec == activeM.wait_limit and nsp.weight_kg == 0
  report("chaining_confirmation_offers_next_order",
    sp ~= nil and reserved and hiddenFromOther and prevEv:find("^end|") ~= nil
      and lastEv:find("^offers|") ~= nil and endEv ~= nil
      and browsingOk and otherBlocked and marketGone
      and acceptedBefore == 1 and acceptedAfter == 2
      and newStartEv ~= nil and chainOk,
    "reserved=" .. tostring(reserved) .. " hidden=" .. tostring(hiddenFromOther)
      .. " prev=" .. prevEv .. " last=" .. lastEv:sub(1, 60)
      .. " browsing=" .. tostring(browsingOk) .. " otherBlocked=" .. tostring(otherBlocked)
      .. " gone=" .. tostring(marketGone)
      .. " accepted=" .. tostring(acceptedBefore) .. "->" .. tostring(acceptedAfter)
      .. " newM=" .. tostring(activeM ~= nil))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("chaining_enabled=1\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 3900, y = 200, z = 5 }, destination = "D1",
    distance = 3800, eta = 100, map_key = mapKey,
  })
  local r2 = KE.mission.addRoute({
    pickup = { x = 3950, y = 200, z = 5 }, pickup_label = "P2",
    dropoff = { x = 4300, y = 200, z = 5 }, destination = "D2",
    distance = 450, eta = 80, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0.5 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  local o2 = KE.mission.makeOrder(r2, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  math.random = realR
  local reservedBefore = state_ref().missions[0] ~= nil
    and state_ref().missions[0].chained_order_id == o2.id
    and state_ref().mission_orders[o2.id].reserved_by == 0
  local function count_starts()
    local n = 0
    for _, ev in ipairs(mission_events()) do
      if ev:find("^start|") then n = n + 1 end
    end
    return n
  end
  local startsBefore = count_starts()
  ke_onMissionAbandon(0, "")
  local abandonEnd = last_event_for(0, "end|")
  local ap = split_payload(abandonEnd)
  local released = state_ref().mission_orders[o2.id] ~= nil
    and state_ref().mission_orders[o2.id].reserved_by == nil
  local noStartForFail = count_starts() == startsBefore
  local cleared = state_ref().missions[0] == nil
  set_vehicle(1, 3950, 200, 5)
  local otherCanTakeReleased = KE.mission.findOrder(1, { format = "taxi", seen_orders = {} })
  local releasedToMarket = otherCanTakeReleased ~= nil
    and otherCanTakeReleased.id == o2.id
  local discReserved = false
  local discChecked = false
  state_ref().mission_orders[o2.id].reserved_by = 0
  state_ref().missions[0] = {
    format = "taxi", tariff = "comfort", stage = "unloading",
    chained_order_id = o2.id, started_at = os.time(), accepted_at = os.time(),
    stars = 5, damage_pct = 0, penalties = {},
  }
  ke_onPlayerDisconnect(0)
  discChecked = true
  discReserved = state_ref().missions[0] == nil
    and state_ref().mission_orders[o2.id] ~= nil
    and state_ref().mission_orders[o2.id].reserved_by == nil
  report("chaining_releases_reservation_on_failure",
    reservedBefore and abandonEnd ~= nil and ap[6] == "abandoned"
      and released and releasedToMarket and noStartForFail and cleared
      and discChecked and discReserved,
    "reserved=" .. tostring(reservedBefore) .. " end=" .. tostring(abandonEnd and abandonEnd.data)
      .. " released=" .. tostring(released) .. " market=" .. tostring(releasedToMarket)
      .. " noStart=" .. tostring(noStartForFail)
      .. " cleared=" .. tostring(cleared) .. " disconnect=" .. tostring(discReserved))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- =====================================================================
-- 6. AUDIT FIXES: RESERVATION ACCESS, RELEASE ON RACE/TIMEOUTS, ZERO FEE,
--    FAR RETARGET, WAIT BONUS WITH TOTAL DAMAGE, BATCHED STATS WRITES
-- =====================================================================
do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("pickup_grace=30\npickup_late_fee=0\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  math.random = realR
  advance(31)
  set_vehicle(0, sp.px, sp.py, sp.pz)
  events = {}
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  local m = state_ref().missions[0]
  local stateEv = last_event_for(0, "state|")
  local penaltiesEmpty = m ~= nil and type(m.penalties) == "table" and #m.penalties == 0
  report("late_pickup_zero_fee_no_penalty_or_state",
    sp ~= nil and m ~= nil and m.stage == "loading"
      and m.fare_base == sp.fare and penaltiesEmpty and stateEv == nil,
    "fare=" .. tostring(m and m.fare_base) .. " orig=" .. tostring(sp and sp.fare)
      .. " state=" .. tostring(stateEv and stateEv.data)
      .. " penalties=" .. tostring(m and type(m.penalties) == "table" and #m.penalties))
  os.remove(configPath)
  ke_module().mission.loadConfig()
end

do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("waiting_free_seconds=10\nwaiting_pay_per_sec=2\nloading_timeout=45\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "delivery", 400, "pickup",
    { px = 300, py = 400, dx = 700, dy = 400, dist = 600, eta = 120 })
  math.random = realR
  local KE = ke_module()
  local realLog = KE.io.logEvent
  local completedJson = {}
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then
      completedJson[#completedJson + 1] = tostring(dataJson or "")
    end
    return realLog(eventType, dataJson)
  end
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  advance(20)
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local m = state_ref().missions[0]
  local waitBonus = m and (tonumber(m.wait_bonus) or 0) or 0
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "30"); advance(1)
  ke_onMissionDamage(0, "15"); advance(1)
  m = state_ref().missions[0]
  local dmg100 = m ~= nil and tonumber(m.damage_pct) == 100
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  KE.io.logEvent = realLog
  local jsonOk = false
  for _, js in ipairs(completedJson) do
    if js:find('"penalties":"damage:100"', 1, true) ~= nil then jsonOk = true end
  end
  report("delivery_full_damage_negates_wait_bonus",
    sp ~= nil and waitBonus > 0 and dmg100 and endEv ~= nil
      and ep[1] == "end" and ep[6] == "completed"
      and tonumber(ep[2]) == 0 and ep[7] == "damage:100" and jsonOk,
    "bonus=" .. tostring(waitBonus) .. " dmg100=" .. tostring(dmg100)
      .. " end=" .. tostring(endEv and endEv.data) .. " json=" .. tostring(jsonOk))
  os.remove(configPath)
  ke_module().mission.loadConfig()
end

do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("events_enabled=1\nno_show_chance=0\naddress_change_chance=15\n"
    .. "multi_stop_enabled=1\nmulti_stop_chance=50\n")
  events = {}
  local KE = ke_module()
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
    distance = 1200, eta = 80, map_key = mapKey,
  })
  KE.mission.addRoute({
    pickup = { x = 100, y = 250, z = 5 }, pickup_label = "P2",
    dropoff = { x = 2500, y = 200, z = 5 }, destination = "FarD",
    distance = 3000, eta = 400, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  math.random = function(a, b) if a then return a end return 0 end
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local queryEv = last_event_for(0, "route_query|")
  local qp = split_payload(queryEv)
  local beforeReply = last_event_for(0, "retarget|") == nil
    and last_event_for(0, "loaded|") == nil
    and state_ref().missions[0] ~= nil
    and state_ref().missions[0].pending_route_event ~= nil
  math.random = realR
  if qp[2] ~= nil then
    ke_onMissionRouteQuery(0, tostring(qp[2]) .. "|6000|0|1")
  end
  local retarget = last_event_for(0, "retarget|")
  local rp = split_payload(retarget)
  local loaded = last_event_for(0, "loaded|")
  local lp = split_payload(loaded)
  local m = state_ref().missions[0]
  local straight = math.sqrt((2500 - 100) * (2500 - 100))
  local expDist = KE.mission.clampRouteDistance(6000, straight)
  local expEta = KE.mission.clampRouteEta(math.floor(expDist / 12 + 0.5), expDist)
  local expTrip = math.max(20, math.ceil(expEta * ((m and m.urgent) and 0.8 * 2.0 or 2.0)))
  local noLegEv = last_event_for(0, "leg|") == nil
  report("address_change_long_retarget_updates_eta_trip_and_cancels_multistop",
    sp ~= nil and beforeReply and queryEv ~= nil
      and qp[1] == "route_query" and qp[3] == "retarget"
      and qp[7] == "2500.0" and qp[8] == "200.0"
      and retarget ~= nil and rp[1] == "retarget"
      and rp[5] == "FarD" and tonumber(rp[7]) == expTrip
      and loaded ~= nil and lp[2] == "2500.0" and lp[5] == "FarD"
      and m ~= nil and m.stage == "to_dropoff" and m.legs == nil
      and noLegEv and m.trip_limit == expTrip
      and m.trip_limit > (sp.trip_limit or 0)
      and m.eta == expEta and math.abs((tonumber(m.distance) or 0) - expDist) < 0.01
      and expDist == 6000 and m.pending_route_event == nil
      and m.trip_deadline == os.time() + expTrip,
    "query=" .. tostring(queryEv and queryEv.data)
      .. " retarget=" .. tostring(retarget and retarget.data)
      .. " loaded=" .. tostring(loaded and loaded.data)
      .. " trip=" .. tostring(m and m.trip_limit) .. " exp=" .. tostring(expTrip)
      .. " old=" .. tostring(sp and sp.trip_limit) .. " eta=" .. tostring(m and m.eta))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("chaining_enabled=1\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 3900, y = 200, z = 5 }, destination = "D1",
    distance = 3800, eta = 100, map_key = mapKey,
  })
  local r2 = KE.mission.addRoute({
    pickup = { x = 3950, y = 200, z = 5 }, pickup_label = "P2",
    dropoff = { x = 4300, y = 200, z = 5 }, destination = "D2",
    distance = 450, eta = 80, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0.5 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  local o2 = KE.mission.makeOrder(r2, "taxi", mapKey)
  set_vehicle(0, 100, 200, 5)
  set_vehicle(1, 3950, 200, 5)
  ke_onMissionStart(0, "taxi|150|covet")
  ke_onMissionStart(1, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  KE.mission.refreshOffers(1, state_ref().missions[1])
  local m1 = state_ref().missions[1]
  local bHasO2 = false
  for _, oid in ipairs(m1.offers or {}) do if oid == o2.id then bHasO2 = true end end
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  local m0 = state_ref().missions[0]
  local reserved = m0 ~= nil and m0.chained_order_id == o2.id
    and state_ref().mission_orders[o2.id] ~= nil
    and state_ref().mission_orders[o2.id].reserved_by == 0
  events = {}
  local prunedChanged = KE.mission.refreshOffers(1, m1)
  local bOffersAfter = parse_offer_list(last_event_for(1, "offers|"))
  local prunedForB = prunedChanged and #m1.offers == 0 and #bOffersAfter.offers == 0
  -- Put the reserved order back into B's cached offer list to exercise the
  -- explicit accept guard, not just the refresh filter.
  m1.offers = { o2.id }
  events = {}
  ke_onMissionAccept(1, tostring(o2.id))
  local bStart = last_event_for(1, "start|")
  local bStillBrowsing = m1.stage == "browsing" and bStart == nil
    and #m1.offers == 0
    and state_ref().mission_orders[o2.id].reserved_by == 0
  events = {}
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local newM = state_ref().missions[0]
  local offerConfirmed = newM ~= nil and newM.stage == "browsing"
    and type(newM.offers) == "table" and newM.offers[1] == o2.id
    and state_ref().mission_orders[o2.id] ~= nil
    and state_ref().mission_orders[o2.id].reserved_by == 0
    and last_event_for(0, "end|") ~= nil
    and last_event_for(0, "offers|") ~= nil
    and last_event_for(0, "start|") == nil
  ke_onMissionAccept(0, tostring(o2.id))
  newM = state_ref().missions[0]
  local confirmedStarted = newM ~= nil and newM.stage == "to_pickup"
    and newM.pickup.x == 3950 and newM.dropoff.x == 4300
    and newM.destination == "D2"
    and state_ref().mission_orders[o2.id] == nil
    and last_event_for(0, "start|") ~= nil
  report("chaining_reservation_blocks_other_player",
    bHasO2 and reserved and prunedForB and bStillBrowsing and offerConfirmed and confirmedStarted,
    "bHasO2=" .. tostring(bHasO2) .. " reserved=" .. tostring(reserved)
      .. " pruned=" .. tostring(prunedForB) .. " bBlocked=" .. tostring(bStillBrowsing)
      .. " offer=" .. tostring(offerConfirmed) .. " started=" .. tostring(confirmedStarted))
  os.remove(configPath)
  KE.mission.loadConfig()
end

local function chain_scene_to_unloading(cfgText)
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config(cfgText or "chaining_enabled=1\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 3900, y = 200, z = 5 }, destination = "D1",
    distance = 3800, eta = 100, map_key = mapKey,
  })
  local r2 = KE.mission.addRoute({
    pickup = { x = 3950, y = 200, z = 5 }, pickup_label = "P2",
    dropoff = { x = 4300, y = 200, z = 5 }, destination = "D2",
    distance = 450, eta = 80, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0.5 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  local o2 = KE.mission.makeOrder(r2, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  math.random = realR
  local m0 = state_ref().missions[0]
  local reserved = m0 ~= nil and m0.chained_order_id == o2.id
    and state_ref().mission_orders[o2.id] ~= nil
    and state_ref().mission_orders[o2.id].reserved_by == 0
  return m0, o2, reserved, KE
end

do
  local m0, o2, reserved, KE = chain_scene_to_unloading("chaining_enabled=1\n")
  local stRace = state_ref()
  local oldPhase, oldRaceStartTime, oldParticipants = stRace.phase, stRace.race_start_time, stRace.participants
  stRace.phase = "racing"
  stRace.race_start_time = os.time()
  stRace.participants = { [0] = { name = "Driver0" } }
  events = {}
  ke_onTick()
  local released = state_ref().mission_orders[o2.id] ~= nil
    and state_ref().mission_orders[o2.id].reserved_by == nil
  local cleared = state_ref().missions[0] == nil
  local abandoned = last_event_for(0, "abandoned|abandoned") ~= nil
  stRace.phase = oldPhase
  stRace.race_start_time = oldRaceStartTime
  stRace.participants = oldParticipants or {}
  report("chaining_reservation_released_on_race_cancel",
    m0 ~= nil and reserved and released and cleared and abandoned,
    "reserved=" .. tostring(reserved) .. " released=" .. tostring(released)
      .. " cleared=" .. tostring(cleared) .. " abandoned=" .. tostring(abandoned))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local m0, o2, reserved, KE = chain_scene_to_unloading("chaining_enabled=1\n")
  advance(46)
  events = {}
  ke_onTick()
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local loadEnded = endEv ~= nil and ep[6] == "load_timeout"
  local loadReleased = state_ref().mission_orders[o2.id] ~= nil
    and state_ref().mission_orders[o2.id].reserved_by == nil
  local loadCleared = state_ref().missions[0] == nil
  os.remove(configPath)
  KE.mission.loadConfig()

  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("chaining_enabled=1\nactive_timeout=60\nloading_timeout=30\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  -- Keep the route on the canonical 12 m/s ETA so the trip budget stays
  -- inside the market TTL while this scenario exercises active_timeout.
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 1300, y = 200, z = 5 }, destination = "D1",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  local r2 = KE.mission.addRoute({
    pickup = { x = 1350, y = 200, z = 5 }, pickup_label = "P2",
    dropoff = { x = 1700, y = 200, z = 5 }, destination = "D2",
    distance = 450, eta = 80, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0.5 end
  local o1b = KE.mission.makeOrder(r1, "taxi", mapKey)
  local o2b = KE.mission.makeOrder(r2, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1b.id))
  local sp2 = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp2.px, sp2.py, sp2.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp2.px, sp2.py, sp2.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local loadedB = state_ref().missions[0]
  local activeDeadlineB = loadedB and tonumber(loadedB.active_deadline) or 0
  advance(math.max(0, activeDeadlineB - os.time() - 5))
  set_vehicle(0, sp2.dx, sp2.dy, sp2.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp2.dx, sp2.dy, sp2.dz))
  math.random = realR
  local m0b = state_ref().missions[0]
  local reservedB = m0b ~= nil and m0b.chained_order_id == o2b.id
    and state_ref().mission_orders[o2b.id].reserved_by == 0
  advance(6)
  events = {}
  ke_onTick()
  local endEv2 = last_event_for(0, "end|")
  local ep2 = split_payload(endEv2)
  local activeEnded = endEv2 ~= nil and ep2[6] == "timeout"
  local activeReleased = state_ref().mission_orders[o2b.id] ~= nil
    and state_ref().mission_orders[o2b.id].reserved_by == nil
  local activeCleared = state_ref().missions[0] == nil
  report("chaining_reservation_released_on_load_and_active_timeout",
    m0 ~= nil and reserved and loadEnded and loadReleased and loadCleared
      and reservedB and activeEnded and activeReleased and activeCleared,
    "resInstall=" .. tostring(reserved) .. " loadEnd=" .. tostring(endEv and endEv.data)
      .. " loadRel=" .. tostring(loadReleased) .. " reservedB=" .. tostring(reservedB)
      .. " activeEnd=" .. tostring(endEv2 and endEv2.data)
      .. " activeRel=" .. tostring(activeReleased))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  local st = state_ref()
  st.phase = "idle"
  st.participants = {}
  st.mission_stats = {}
  st.mission_stats_legacy = {}
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  events = {}
  os.remove(statsFile)
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 700, 200, 5, 1200, 100, "P", "D")
  math.random = realR
  local stOffer = state_ref().mission_stats[uid_of(0)]
  local dirtyAfterOffer = state_ref().mission_stats_dirty == true
    and stOffer ~= nil and stOffer.offers_shown == 1
  local fileAfterOffer = read_file(statsFile)
  local noImmediateWrite = fileAfterOffer == ""
  ke_onMissionAbandon(0, "")
  advance(5)
  ke_onTick()
  local noEarlyFlush = read_file(statsFile) == ""
  advance(5)
  ke_onTick()
  local afterFlush = read_file(statsFile)
  local flushed = afterFlush:find('"name":"Driver0"', 1, true) ~= nil
    and afterFlush:find('"offers_shown":1', 1, true) ~= nil
    and state_ref().mission_stats_dirty == false
  report("offers_shown_stats_flush_batched",
    dirtyAfterOffer and noImmediateWrite and noEarlyFlush and flushed,
    "dirty=" .. tostring(dirtyAfterOffer) .. " fileAfterOffer=" .. tostring(fileAfterOffer)
      .. " early=" .. tostring(noEarlyFlush) .. " flushed=" .. tostring(flushed)
      .. " file=" .. tostring(afterFlush))
end

-- =====================================================================
-- 7. UX FOLLOW-UP: CHAIN CONFIRM/CANCEL/TIMEOUT, MULTI-STOP DETOUR,
--    WAIT BONUS STATE, OFFER WEIGHT, START FIELDS 19/20
-- =====================================================================
do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("multi_stop_enabled=1\nmulti_stop_chance=50\nevents_enabled=0\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 1300, y = 200, z = 5 }, destination = "D1",
    distance = 1300, eta = 60, map_key = mapKey,
  })
  KE.mission.addRoute({
    pickup = { x = 400, y = 1200, z = 5 }, pickup_label = "NevVia",
    dropoff = { x = 1500, y = 200, z = 5 }, destination = "NevDrop",
    distance = 1500, eta = 100, map_key = mapKey,
  })
  KE.mission.addRoute({
    pickup = { x = 700, y = 300, z = 5 }, pickup_label = "BestVia",
    dropoff = { x = 1600, y = 300, z = 5 }, destination = "OtherDrop",
    distance = 1400, eta = 100, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local queryEv = last_event_for(0, "route_query|")
  local qp = split_payload(queryEv)
  local beforeReply = last_event_for(0, "loaded|") == nil
    and state_ref().missions[0] ~= nil
    and state_ref().missions[0].pending_route_event ~= nil
  math.random = realR
  if qp[2] ~= nil then
    ke_onMissionRouteQuery(0, tostring(qp[2]) .. "|2500|1800|1")
  end
  local loaded = last_event_for(0, "loaded|")
  local lp = split_payload(loaded)
  local m = state_ref().missions[0]
  local viaPt = { x = 700, y = 300, z = 5 }
  local viaSum = m and (KE.mission.distance(m.pickup, viaPt) + KE.mission.distance(viaPt, m.dropoff)) or 0
  local expectedDist = KE.mission.clampRouteDistance(2500 + 1800, viaSum)
  local expectedEta = KE.mission.clampRouteEta(math.floor(expectedDist / 12 + 0.5), expectedDist)
  local expectedTrip = math.max(20, math.ceil(expectedEta * ((m and m.urgent) and 0.8 * 2.0 or 2.0)))
  report("multi_stop_minimal_detour_and_trip_limit",
    sp ~= nil and beforeReply and queryEv ~= nil
      and qp[1] == "route_query" and qp[3] == "multi"
      and qp[7] == "700.0" and qp[8] == "300.0" and qp[10] == "1300.0"
      and loaded ~= nil and lp[2] == "700.0" and lp[3] == "300.0"
      and lp[5] == "Intermediate stop: BestVia" and tonumber(lp[6]) == expectedTrip
      and m ~= nil and type(m.legs) == "table" and #m.legs == 2
      and m.legs[1].label == "BestVia" and m.legs[2].label == "D1"
      and m.eta == expectedEta and m.trip_limit == expectedTrip
      and expectedTrip > sp.trip_limit
      and expectedDist == 4300 and m.pending_route_event == nil
      and math.abs((tonumber(m.distance) or 0) - expectedDist) < 0.01
      and m.trip_deadline == os.time() + expectedTrip,
    "query=" .. tostring(queryEv and queryEv.data)
      .. " loaded=" .. tostring(loaded and loaded.data) .. " exp=" .. tostring(expectedDist)
      .. "/" .. tostring(expectedEta) .. "/" .. tostring(expectedTrip)
      .. " got=" .. tostring(m and m.eta) .. "/" .. tostring(m and m.trip_limit)
      .. " oldTrip=" .. tostring(sp and sp.trip_limit))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("multi_stop_enabled=1\nmulti_stop_chance=50\nevents_enabled=0\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 400, y = 200, z = 5 }, destination = "D1",
    distance = 300, eta = 40, map_key = mapKey,
  })
  KE.mission.addRoute({
    pickup = { x = 100, y = 2000, z = 5 }, pickup_label = "FarP",
    dropoff = { x = 900, y = 2000, z = 5 }, destination = "FarD",
    distance = 800, eta = 120, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  math.random = realR
  local loaded = last_event_for(0, "loaded|")
  local lp = split_payload(loaded)
  local m = state_ref().missions[0]
  report("multi_stop_skips_without_valid_via",
    sp ~= nil and loaded ~= nil and lp[2] == "400.0" and lp[5] == "D1"
      and tonumber(lp[6]) == sp.trip_limit
      and m ~= nil and m.legs == nil and m.trip_limit == sp.trip_limit
      and m.eta == sp.eta,
    "loaded=" .. tostring(loaded and loaded.data) .. " oldTrip=" .. tostring(sp and sp.trip_limit)
      .. " eta=" .. tostring(m and m.eta) .. "/" .. tostring(sp and sp.eta))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local KE = ke_module()
  local straight = 2000
  local six = KE.mission.clampRouteDistance(12000, straight)
  local capped = KE.mission.clampRouteDistance(20000, straight)
  local small = KE.mission.clampRouteDistance(10, 50)
  local etaSix = KE.mission.clampRouteEta(math.floor(six / 12 + 0.5), six)
  local etaCap = KE.mission.clampRouteEta(math.floor(capped / 12 + 0.5), capped)
  report("clamp_route_distance_allows_long_detours",
    six == 12000 and capped == 15000 and small == 50
      and etaSix >= math.ceil(six / 40) and etaSix <= 1800
      and etaCap >= math.ceil(capped / 40) and etaCap <= 1800,
    "six=" .. tostring(six) .. " cap=" .. tostring(capped)
      .. " small=" .. tostring(small) .. " etaSix=" .. tostring(etaSix)
      .. " etaCap=" .. tostring(etaCap))
end

do
  local function pending_scene(kind)
    setup_world()
    reset_market()
    local KE = ke_module()
    state_ref().mission_stats = {}
    state_ref().mission_stats_legacy = {}
    events = {}
    if kind == "multi" then
      write_mission_config("multi_stop_enabled=1\nmulti_stop_chance=50\nevents_enabled=0\n")
    else
      write_mission_config("events_enabled=1\nno_show_chance=0\naddress_change_chance=15\n"
        .. "multi_stop_enabled=0\n")
    end
    KE.mission.loadConfig()
    local mapKey = KE.mission.currentMapKey()
    local r1 = KE.mission.addRoute({
      pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
      dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
      distance = 1200, eta = 100, map_key = mapKey,
    })
    KE.mission.addRoute({
      pickup = { x = 100, y = 250, z = 5 }, pickup_label = "P2",
      dropoff = { x = 900, y = 300, z = 5 }, destination = "D2",
      distance = 1500, eta = 120, map_key = mapKey,
    })
    local realR = math.random
    math.random = function(a, b) if a then return a end return 0 end
    local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
    ke_onMissionStart(0, "taxi|150|covet")
    KE.mission.refreshOffers(0, state_ref().missions[0])
    ke_onMissionAccept(0, tostring(o1.id))
    local sp = parse_start(last_event_for(0, "start|"))
    set_vehicle(0, sp.px, sp.py, sp.pz)
    ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
    ke_onMissionDoor(0, "open")
    advance(1)
    ke_onMissionDoor(0, "close")
    math.random = realR
    local queryEv = last_event_for(0, "route_query|")
    return KE, sp, queryEv, split_payload(queryEv)
  end

  local KE, sp, queryEv, qp = pending_scene("retarget")
  local m = state_ref().missions[0]
  local pendingBefore = m ~= nil and m.pending_route_event ~= nil
    and m.pending_route_event.kind == "retarget"
    and m.pending_route_event.qid == qp[2]
    and m.pending_route_event.expires_at == os.time() + 2
  local noLoadedYet = last_event_for(0, "loaded|") == nil
    and last_event_for(0, "retarget|") == nil
  advance(3)
  ke_onTick()
  local loaded = last_event_for(0, "loaded|")
  local lp = split_payload(loaded)
  m = state_ref().missions[0]
  local timeoutOk = queryEv ~= nil and qp[1] == "route_query"
    and qp[3] == "retarget" and pendingBefore and noLoadedYet
    and loaded ~= nil and lp[1] == "loaded"
    and tonumber(lp[2]) == sp.dx and lp[5] == "D1"
    and tonumber(lp[6]) == sp.trip_limit
    and m ~= nil and m.stage == "to_dropoff"
    and m.pending_route_event == nil and m.legs == nil
    and m.destination == "D1" and m.trip_limit == sp.trip_limit
    and last_event_for(0, "retarget|") == nil
    and m.trip_deadline == os.time() + m.trip_limit
  events = {}
  ke_onMissionRouteQuery(0, tostring(qp[2]) .. "|3000|0|1")
  local lateIgnored = #events == 0 and state_ref().missions[0].destination == "D1"
  report("route_query_pending_timeout_completes_loading",
    timeoutOk and lateIgnored,
    "timeout=" .. tostring(timeoutOk) .. " late=" .. tostring(lateIgnored)
      .. " loaded=" .. tostring(loaded and loaded.data))

  KE, sp, queryEv, qp = pending_scene("retarget")
  events = {}
  ke_onMissionRouteQuery(0, "9999|3000|0|1")
  m = state_ref().missions[0]
  local wrongIgnored = #events == 0 and m ~= nil and m.stage == "loading"
    and m.pending_route_event ~= nil
  local qid = tostring(qp[2] or "")
  ke_onMissionRouteQuery(0, qid .. "|3000|0|1")
  local applied = last_event_for(0, "retarget|") ~= nil
    and last_event_for(0, "loaded|") ~= nil
    and state_ref().missions[0] ~= nil
    and state_ref().missions[0].stage == "to_dropoff"
    and state_ref().missions[0].pending_route_event == nil
  events = {}
  ke_onMissionRouteQuery(0, qid .. "|3000|0|1")
  local duplicateIgnored = #events == 0
    and state_ref().missions[0] ~= nil
    and state_ref().missions[0].stage == "to_dropoff"
  report("route_query_wrong_qid_and_duplicate_ignored",
    queryEv ~= nil and qp[1] == "route_query"
      and wrongIgnored and applied and duplicateIgnored,
    "wrong=" .. tostring(wrongIgnored) .. " applied=" .. tostring(applied)
      .. " dup=" .. tostring(duplicateIgnored))

  local function check_invalid(kind, d1s, d2s, planned)
    local K, startSp, qEv, qParts = pending_scene(kind)
    local before = state_ref().missions[0]
    events = {}
    ke_onMissionRouteQuery(0,
      tostring(qParts[2] or "") .. "|" .. d1s .. "|" .. d2s .. "|" .. tostring(planned))
    local loadEv = last_event_for(0, "loaded|")
    local loadParts = split_payload(loadEv)
    local after = state_ref().missions[0]
    return qEv ~= nil and qParts[2] ~= nil and loadEv ~= nil
      and last_event_for(0, "retarget|") == nil
      and before ~= nil and after ~= nil and after.stage == "to_dropoff"
      and after.pending_route_event == nil and after.legs == nil
      and after.destination == "D1" and after.distance == startSp.distance
      and after.trip_limit == startSp.trip_limit
      and loadParts[5] == "D1"
      and tonumber(loadParts[6]) == startSp.trip_limit
  end
  local badSmall = check_invalid("retarget", "100", "0", "1")
  local badZero = check_invalid("retarget", "0", "0", "1")
  local badLarge = check_invalid("retarget", "20000", "0", "1")
  local badNan = check_invalid("retarget", "nan", "0", "1")
  local badMultiSmall = check_invalid("multi", "100", "500", "1")
  local badMultiLarge = check_invalid("multi", "10000", "10000", "1")
  report("route_query_invalid_distance_falls_back",
    badSmall and badZero and badLarge and badNan and badMultiSmall and badMultiLarge,
    "small=" .. tostring(badSmall) .. " zero=" .. tostring(badZero)
      .. " large=" .. tostring(badLarge) .. " nan=" .. tostring(badNan)
      .. " msmall=" .. tostring(badMultiSmall) .. " mlarge=" .. tostring(badMultiLarge))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  os.remove(configPath)
  KE.mission.loadConfig()
  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 700, 200, 5, 1200, 100, "P", "D")
  local taxiEv = last_event_for(0, "offers|")
  local taxiOffers = parse_offer_list(taxiEv)
  local taxiFields = #split_payload(taxiEv)
  local taxiWeight = taxiOffers.offers[1] and taxiOffers.offers[1].weight_kg
  ke_onMissionAbandon(0, "")
  events = {}
  set_vehicle(1, 300, 400, 5)
  ke_onMissionStart(1, "delivery|400|pickup")
  contribute_route(1, 300, 400, 5, 900, 400, 5, 1200, 100, "P", "D")
  local delEv = last_event_for(1, "offers|")
  local delOffers = parse_offer_list(delEv)
  local delOffer = delOffers.offers[1]
  local delOrder = delOffer and state_ref().mission_orders[tonumber(delOffer.id)]
  report("offers_include_weight_kg",
    taxiOffers.offers[1] ~= nil and taxiWeight == 0 and taxiFields == 18
      and delOffer ~= nil and delOffer.weight_kg >= 20 and delOffer.weight_kg <= 250
      and delOrder ~= nil and delOffer.weight_kg == delOrder.weight_kg
      and #split_payload(delEv) == 18,
    "taxiW=" .. tostring(taxiWeight) .. " taxiFields=" .. tostring(taxiFields)
      .. " delW=" .. tostring(delOffer and delOffer.weight_kg)
      .. " orderW=" .. tostring(delOrder and delOrder.weight_kg)
      .. " delFields=" .. tostring(#split_payload(delEv)))
  ke_onMissionAbandon(1, "")
end

do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  os.remove(configPath)
  KE.mission.loadConfig()
  events = {}
  ke_onMissionStart(0, "delivery|400|pickup")
  contribute_route(0, 300, 400, 5, 700, 400, 5, 600, 120, "P", "D")
  local offer = parse_offer_list(last_event_for(0, "offers|")).offers[1]
  local order = offer and state_ref().mission_orders[tonumber(offer.id)]
  local expectedW = order and order.weight_kg
  ke_onMissionAccept(0, tostring(offer and offer.id or ""))
  local sp = parse_start(last_event_for(0, "start|"))
  report("start_fields_wait_soft_and_weight",
    sp ~= nil and #sp.raw == 20 and sp.wait_soft_sec > 0
      and sp.wait_soft_sec == sp.wait_limit - 30
      and sp.raw[19] == tostring(sp.wait_soft_sec)
      and sp.weight_kg == expectedW and sp.weight_kg >= 20 and sp.weight_kg <= 250
      and sp.raw[20] == tostring(expectedW),
    sp and ("soft=" .. tostring(sp.wait_soft_sec) .. " raw19=" .. tostring(sp.raw[19])
      .. " w=" .. tostring(sp.weight_kg) .. " raw20=" .. tostring(sp.raw[20])
      .. " exp=" .. tostring(expectedW) .. " fields=" .. tostring(#sp.raw)) or "no start")
  ke_onMissionAbandon(0, "")
end

do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("waiting_free_seconds=10\nwaiting_pay_per_sec=2\nloading_timeout=45\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  advance(20)
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local stateEv = last_event_for(0, "state|")
  local parts = split_payload(stateEv)
  local m = state_ref().missions[0]
  report("state_event_shows_wait_bonus",
    sp ~= nil and stateEv ~= nil and #parts == 7
      and parts[1] == "state" and parts[2] == "5"
      and tonumber(parts[3]) ~= nil and parts[4] == "0" and parts[5] == ""
      and parts[6] == tostring(sp.fare) and parts[7] == "22"
      and m ~= nil and (tonumber(m.wait_bonus) or 0) == 22,
    "state=" .. tostring(stateEv and stateEv.data))
  os.remove(configPath)
  ke_module().mission.loadConfig()
end

do
  local m0, o2, reserved, KE = chain_scene_to_unloading("chaining_enabled=1\n")
  events = {}
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local bM = state_ref().missions[0]
  local inBrowsing = bM ~= nil and bM.stage == "browsing"
    and bM.chained_order_id == o2.id
  events = {}
  ke_onMissionAbandon(0, "")
  local abandonEv = last_event_for(0, "abandoned|")
  local cleared = state_ref().missions[0] == nil
  local order = state_ref().mission_orders[o2.id]
  local released = order ~= nil and order.reserved_by == nil
  set_vehicle(1, 3950, 200, 5)
  local otherPick = KE.mission.findOrder(1, { format = "taxi", seen_orders = {} })
  local toMarket = otherPick ~= nil and otherPick.id == o2.id
  report("chaining_cancel_browsing_releases_reservation",
    m0 ~= nil and reserved and inBrowsing and abandonEv ~= nil
      and tostring(abandonEv.data) == "abandoned|abandoned"
      and cleared and released and toMarket,
    "reserved=" .. tostring(reserved) .. " browsing=" .. tostring(inBrowsing)
      .. " cleared=" .. tostring(cleared) .. " released=" .. tostring(released)
      .. " market=" .. tostring(toMarket))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local m0, o2, reserved, KE = chain_scene_to_unloading("chaining_enabled=1\noffer_timeout=10\n")
  events = {}
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local bM = state_ref().missions[0]
  local inBrowsing = bM ~= nil and bM.stage == "browsing" and bM.offer_timeout == 10
  advance(11)
  events = {}
  ke_onTick()
  local timeoutAbandoned = false
  for _, ev in ipairs(mission_events()) do
    if ev == "abandoned|browse_timeout" then timeoutAbandoned = true end
  end
  local cleared = state_ref().missions[0] == nil
  local order = state_ref().mission_orders[o2.id]
  local released = order ~= nil and order.reserved_by == nil
  report("chaining_browse_timeout_releases_reservation",
    m0 ~= nil and reserved and inBrowsing and timeoutAbandoned and cleared and released,
    "reserved=" .. tostring(reserved) .. " browsing=" .. tostring(inBrowsing)
      .. " timeout=" .. tostring(timeoutAbandoned) .. " cleared=" .. tostring(cleared)
      .. " released=" .. tostring(released))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local m0, o2, reserved, KE = chain_scene_to_unloading("chaining_enabled=1\n")
  events = {}
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local bM = state_ref().missions[0]
  local inBrowsing = bM ~= nil and bM.stage == "browsing"
  ke_onPlayerDisconnect(0)
  local cleared = state_ref().missions[0] == nil
  local order = state_ref().mission_orders[o2.id]
  local released = order ~= nil and order.reserved_by == nil
  report("chaining_disconnect_releases_browsing_reservation",
    m0 ~= nil and reserved and inBrowsing and cleared and released,
    "reserved=" .. tostring(reserved) .. " browsing=" .. tostring(inBrowsing)
      .. " cleared=" .. tostring(cleared) .. " released=" .. tostring(released))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- =====================================================================
-- 8. REVIEW FIXES: EVENT-ORDER DEADLINES, DUEL BLOCK, CHAINED SHOWN,
--    ATOMIC FILES, MULTI-STOP PREFIX
-- =====================================================================
do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("offer_timeout=10\n")
  events = {}
  local KE = ke_module()
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 150, 200, 5, 750, 200, 5, 1200, 100, "P", "D")
  local offer = parse_offer_list(last_event_for(0, "offers|")).offers[1]
  local profBefore = make_profile_snapshot(0)
  advance(11)
  events = {}
  ke_onMissionAccept(0, tostring(offer and offer.id or ""))
  local abandoned = last_event_for(0, "abandoned|browse_timeout") ~= nil
  local noStart = last_event_for(0, "start|") == nil
  local cleared = state_ref().missions[0] == nil
  local profAfter = make_profile_snapshot(0)
  report("accept_after_browse_timeout_aborts",
    offer ~= nil and abandoned and noStart and cleared
      and profAfter.total == profBefore.total and profAfter.failures == profBefore.failures,
    "offer=" .. tostring(offer ~= nil) .. " abandoned=" .. tostring(abandoned)
      .. " noStart=" .. tostring(noStart) .. " cleared=" .. tostring(cleared)
      .. " total=" .. tostring(profBefore.total) .. "->" .. tostring(profAfter.total))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  local m0, o2, reserved, KE = chain_scene_to_unloading("chaining_enabled=1\noffer_timeout=10\n")
  events = {}
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local bM = state_ref().missions[0]
  local inBrowsing = bM ~= nil and bM.stage == "browsing" and bM.chained_order_id == o2.id
  advance(11)
  events = {}
  ke_onMissionAccept(0, tostring(o2.id))
  local abandoned = last_event_for(0, "abandoned|browse_timeout") ~= nil
  local noStart = last_event_for(0, "start|") == nil
  local cleared = state_ref().missions[0] == nil
  local order = state_ref().mission_orders[o2.id]
  local released = order ~= nil and order.reserved_by == nil
  report("accept_after_browse_timeout_releases_chained_reservation",
    m0 ~= nil and reserved and inBrowsing and abandoned and noStart and cleared and released,
    "reserved=" .. tostring(reserved) .. " browsing=" .. tostring(inBrowsing)
      .. " abandoned=" .. tostring(abandoned) .. " noStart=" .. tostring(noStart)
      .. " cleared=" .. tostring(cleared) .. " released=" .. tostring(released))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("loading_timeout=20\nwaiting_free_seconds=10\nwaiting_pay_per_sec=2\nactive_timeout=1200\n")
  events = {}
  local KE = ke_module()
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 200 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  advance(21)
  events = {}
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local abandonEv = last_event_for(0, "abandoned|load_timeout")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local noStateBonus = last_event_for(0, "state|") == nil
  local noLoaded = last_event_for(0, "loaded|") == nil
  local cleared = state_ref().missions[0] == nil
  report("door_after_load_deadline_times_out_without_bonus",
    sp ~= nil and abandonEv ~= nil and endEv ~= nil and ep[6] == "load_timeout"
      and ep[2] == "0" and ep[3] == "0" and noStateBonus and noLoaded and cleared,
    "abandoned=" .. tostring(abandonEv ~= nil) .. " end=" .. tostring(endEv and endEv.data)
      .. " state=" .. tostring(not noStateBonus) .. " loaded=" .. tostring(not noLoaded)
      .. " cleared=" .. tostring(cleared))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("active_timeout=60\nloading_timeout=120\nwaiting_free_seconds=10\nwaiting_pay_per_sec=2\n")
  events = {}
  local KE = ke_module()
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local loadedM = state_ref().missions[0]
  local activeDeadlineM = loadedM and tonumber(loadedM.active_deadline) or 0
  advance(math.max(0, activeDeadlineM - os.time() - 5))
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  ke_onMissionDoor(0, "open")
  advance(6)
  events = {}
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local cleared = state_ref().missions[0] == nil
  report("door_after_active_timeout_times_out",
    sp ~= nil and endEv ~= nil and ep[6] == "timeout"
      and ep[2] == "0" and ep[3] == "0" and cleared,
    "end=" .. tostring(endEv and endEv.data) .. " cleared=" .. tostring(cleared))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  local KE = ke_module()
  local st = state_ref()
  local oldPhase, oldParticipants, oldDuelFlag = st.phase, st.participants, st.duel_active
  st.phase = "idle"
  st.participants = {}
  KE.duelState.active = true
  KE.duelState.phase = "countdown"
  KE.duelState.p1 = 0
  KE.duelState.p2 = 1
  st.duel_active = true
  events = {}
  sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local blocked = last_event_for(0, "request_route|") == nil and st.missions[0] == nil
  local chatHasDuel = false
  for _, msg in ipairs(sent) do
    if tostring(msg):find("duel", 1, true) then chatHasDuel = true end
  end
  KE.duelState.active = false
  st.duel_active = false
  set_vehicle(0, 100, 200, 5)
  set_vehicle(1, 300, 400, 5)
  events = {}
  ke_onMissionStart(0, "taxi|150|covet")
  ke_onMissionStart(1, "taxi|150|covet")
  local startedBoth = st.missions[0] ~= nil and st.missions[1] ~= nil
  local profBefore0 = make_profile_snapshot(0)
  local profBefore1 = make_profile_snapshot(1)
  st.duel_active = true
  KE.duelState.active = true
  KE.duelState.phase = "countdown"
  KE.duelState.p1 = 0
  KE.duelState.p2 = 1
  events = {}
  ke_onTick()
  local cancel0 = last_event_for(0, "abandoned|abandoned") ~= nil
  local cancel1 = last_event_for(1, "abandoned|abandoned") ~= nil
  local noEnd0 = last_event_for(0, "end|") == nil
  local noEnd1 = last_event_for(1, "end|") == nil
  local cleared = st.missions[0] == nil and st.missions[1] == nil
  local profAfter0 = make_profile_snapshot(0)
  local profAfter1 = make_profile_snapshot(1)
  local noFailure = profAfter0.total == profBefore0.total
    and profAfter0.failures == profBefore0.failures
    and profAfter1.total == profBefore1.total
    and profAfter1.failures == profBefore1.failures
  KE.duelState.active = false
  KE.duelState.phase = "idle"
  KE.duelState.p1 = nil
  KE.duelState.p2 = nil
  st.duel_active = oldDuelFlag
  st.phase = oldPhase
  st.participants = oldParticipants or {}
  report("duel_blocks_solo_missions_and_cancels",
    blocked and chatHasDuel and startedBoth and cancel0 and cancel1
      and noEnd0 and noEnd1 and cleared and noFailure,
    "blocked=" .. tostring(blocked) .. " chat=" .. tostring(chatHasDuel)
      .. " started=" .. tostring(startedBoth) .. " cancel=" .. tostring(cancel0) .. "/" .. tostring(cancel1)
      .. " noEnd=" .. tostring(noEnd0) .. "/" .. tostring(noEnd1)
      .. " cleared=" .. tostring(cleared) .. " noFailure=" .. tostring(noFailure))
end

do
  local m0, o2, reserved, KE = chain_scene_to_unloading("chaining_enabled=1\n")
  local st = state_ref().mission_stats[uid_of(0)]
  local shownBefore = st and tonumber(st.offers_shown) or -1
  local acceptedBefore = st and tonumber(st.offers_accepted) or -1
  events = {}
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  st = state_ref().mission_stats[uid_of(0)]
  local shownAfterFinish = st and tonumber(st.offers_shown) or -1
  local acceptedAfterFinish = st and tonumber(st.offers_accepted) or -1
  local dirtyDeferred = state_ref().mission_stats_dirty == true
    and (tonumber(state_ref().mission_stats_flush_at) or 0) > os.time()
  ke_onMissionAccept(0, tostring(o2.id))
  st = state_ref().mission_stats[uid_of(0)]
  local shownFinal = st and tonumber(st.offers_shown) or -1
  local acceptedFinal = st and tonumber(st.offers_accepted) or -1
  report("chaining_offer_counts_as_shown",
    m0 ~= nil and reserved and shownBefore == 1 and acceptedBefore == 1
      and shownAfterFinish == 2 and acceptedAfterFinish == 1 and dirtyDeferred
      and shownFinal == 2 and acceptedFinal == 2,
    "reserved=" .. tostring(reserved) .. " before=" .. tostring(shownBefore) .. "/" .. tostring(acceptedBefore)
      .. " finish=" .. tostring(shownAfterFinish) .. "/" .. tostring(acceptedAfterFinish)
      .. " deferred=" .. tostring(dirtyDeferred)
      .. " final=" .. tostring(shownFinal) .. "/" .. tostring(acceptedFinal))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  local st = state_ref()
  os.remove(configPath)
  KE.mission.loadConfig()
  local oldStats = '{"records":[\n'
    .. '{"name":"Old","total":1,"score":0,"stars_sum":5,"best_streak":1,"streak":0,"failures":0,"tariff":"econom","recent":"","offers_shown":0,"offers_accepted":0,"cancel_driver":0,"cancel_client":0}\n'
    .. ']}\n'
  local wf = io.open(statsFile, "w")
  if wf then wf:write(oldStats); wf:close() end
  st.mission_stats = { [uid_of(0)] = {
    name = "Driver0",
    total = 2, score = 100, stars_sum = 9, best_streak = 1, streak = 1, failures = 0,
    tariff = "econom", recent = {}, offers_shown = 1, offers_accepted = 1,
    cancel_driver = 0, cancel_client = 0,
  } }
  st.mission_stats_legacy = {}
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  renameFailNext = true
  local renameResult = KE.mission.persistStats()
  local renameKeptOld = renameResult == false and read_file(statsFile) == oldStats
  local dirtyAfterRename = st.mission_stats_dirty == true
  local retryOk = KE.mission.persistStats()
  local newStats = read_file(statsFile)
  local retryGood = retryOk == true and newStats:find('"name":"Driver0"', 1, true) ~= nil
    and st.mission_stats_dirty == false
  wf = io.open(statsFile, "w")
  if wf then wf:write(oldStats); wf:close() end
  st.mission_stats_dirty = false
  local savedOpen = io.open
  local fakeClosed = false
  io.open = function(path, mode, ...)
    if tostring(path):match("mission_stats%.json%.tmp%-") and mode == "w" then
      return {
        write = function() return nil, "disk full" end,
        close = function() fakeClosed = true; return true end,
      }
    end
    return savedOpen(path, mode, ...)
  end
  local writeResult = KE.mission.persistStats()
  io.open = savedOpen
  local writeKeptOld = writeResult == false and fakeClosed
    and read_file(statsFile) == oldStats and st.mission_stats_dirty == true
  local afterWriteFix = KE.mission.persistStats()
  wf = io.open(statsFile, "w")
  if wf then wf:write(oldStats); wf:close() end
  st.mission_stats_dirty = false
  local closeCalled = false
  io.open = function(path, mode, ...)
    if tostring(path):match("mission_stats%.json%.tmp%-") and mode == "w" then
      return {
        write = function() return true end,
        close = function() closeCalled = true; return nil, "close failed" end,
      }
    end
    return savedOpen(path, mode, ...)
  end
  local closeResult = KE.mission.persistStats()
  io.open = savedOpen
  local closeKeptOld = closeResult == false and closeCalled
    and read_file(statsFile) == oldStats and st.mission_stats_dirty == true
  KE.mission.persistStats()
  reset_market()
  local mapKey = KE.mission.currentMapKey()
  KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "OldP",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "OldD",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  local routesTarget = runtime .. "mission_routes.txt"
  local oldRoutes = read_file(routesTarget)
  renameFailNext = true
  KE.mission.addRoute({
    pickup = { x = 300, y = 400, z = 5 }, pickup_label = "NewP",
    dropoff = { x = 900, y = 400, z = 5 }, destination = "NewD",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  local routesKeptOld = read_file(routesTarget) == oldRoutes
  local routesRetry = KE.mission.persistRoutes()
  local newRoutes = read_file(routesTarget)
  local routesRetryGood = routesRetry == true and newRoutes:find("NewP", 1, true) ~= nil
  local savedOpen2 = io.open
  io.open = function(path, mode, ...)
    if tostring(path):match("mission_routes%.txt%.tmp%-") and mode == "w" then
      return {
        write = function() return nil, "disk full" end,
        close = function() return true end,
      }
    end
    return savedOpen2(path, mode, ...)
  end
  local oldRoutes2 = read_file(routesTarget)
  KE.mission.addRoute({
    pickup = { x = 500, y = 600, z = 5 }, pickup_label = "FailP",
    dropoff = { x = 1100, y = 600, z = 5 }, destination = "FailD",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  io.open = savedOpen2
  local routesWriteKeptOld = read_file(routesTarget) == oldRoutes2
  KE.mission.persistRoutes()
  report("mission_files_atomic_write_keeps_old_on_failure",
    renameKeptOld and dirtyAfterRename and retryGood and writeKeptOld and afterWriteFix
      and closeKeptOld and routesKeptOld and routesRetryGood and routesWriteKeptOld,
    "statsRename=" .. tostring(renameKeptOld) .. " dirty=" .. tostring(dirtyAfterRename)
      .. " retry=" .. tostring(retryGood) .. " write=" .. tostring(writeKeptOld)
      .. " fix=" .. tostring(afterWriteFix) .. " close=" .. tostring(closeKeptOld)
      .. " routesRename=" .. tostring(routesKeptOld) .. " routesRetry=" .. tostring(routesRetryGood)
      .. " routesWrite=" .. tostring(routesWriteKeptOld))
end

-- =====================================================================
-- 8. STABLE PLAYER UID, SALT, LEGACY STATS MIGRATION AND RACE UID
-- =====================================================================
local function uid_scene()
  setup_world()
  reset_market()
  clear_player_identifiers(0)
  clear_player_identifiers(1)
  set_identifiers_error(false)
  local KE = ke_module()
  KE.rt.playerUids = {}
  local st = state_ref()
  st.phase = "idle"
  st.participants = {}
  st.race_logged_active = false
  st.mission_stats = {}
  st.mission_stats_legacy = {}
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  events = {}
  sent = {}
  os.remove(configPath)
  KE.mission.loadConfig()
  return KE
end

local function write_stats_file(content)
  local f = io.open(statsFile, "w")
  if f then f:write(content); f:close() end
end

do
  local KE = uid_scene()
  local salt = "00112233445566778899aabbccddeeff"
  local hB1 = KE.uid.hashHex(salt, "b", "111111")
  local hB2 = KE.uid.hashHex(salt, "b", "222222")
  local hN0 = KE.uid.hashHex(salt, "n", "driver0")
  local hN1 = KE.uid.hashHex(salt, "n", "driver1")
  set_player_identifiers(0, { beammp = "111111", ip = "10.0.0.0" })
  KE.rt.playerUids = {}
  local pb1 = KE.mission.playerKey(0)
  set_player_identifiers(0, { beammp = "222222", ip = "10.0.0.0" })
  KE.rt.playerUids = {}
  local pb2 = KE.mission.playerKey(0)
  set_player_identifiers(0, { ip = "10.0.0.0" })
  KE.rt.playerUids = {}
  local pn0 = KE.mission.playerKey(0)
  set_player_identifiers(1, { ip = "10.0.0.1" })
  KE.rt.playerUids = {}
  local pn1 = KE.mission.playerKey(1)
  local saltFile = read_file(pluginDir .. "mission_uid.salt"):gsub("%s+$", "")
  report("uid_hash_vectors_and_prefixes",
    hB1 == "8e9ce7389d4c8d4c" and hB2 == "706d29627ea19af6"
      and hN0 == "8a863d3c39db28d8" and hN1 == "8b863ecf3adb2a6b"
      and saltFile == salt
      and pb1 == "b:8e9ce7389d4c8d4c" and pb2 == "b:706d29627ea19af6"
      and pn0 == "n:8a863d3c39db28d8" and pn1 == "n:8b863ecf3adb2a6b",
    "h=" .. tostring(hB1) .. "/" .. tostring(hB2) .. "/" .. tostring(hN0)
      .. "/" .. tostring(hN1) .. " p=" .. tostring(pb1) .. "/" .. tostring(pn0)
      .. " salt=" .. tostring(saltFile))
  local hx = KE.uid.hashHex(salt, "b", "x")
  local hy = KE.uid.hashHex(salt, "b", "y")
  local hxx = KE.uid.hashHex(salt, "b", "xx")
  report("uid_hash_high_half_content_dependent",
    hx:sub(1, 8) ~= hy:sub(1, 8) and hx:sub(1, 8) ~= hxx:sub(1, 8)
      and hy:sub(1, 8) ~= hxx:sub(1, 8),
    "hx=" .. tostring(hx) .. " hy=" .. tostring(hy) .. " hxx=" .. tostring(hxx))
  clear_player_identifiers(0); clear_player_identifiers(1); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  local saltPath = pluginDir .. "mission_uid.salt"
  local fixedSalt = "00112233445566778899aabbccddeeff"
  local function write_salt_raw(text)
    local w = io.open(saltPath, "w")
    if w then w:write(text); w:close() end
  end
  local function restore_fixed_salt()
    write_salt_raw(fixedSalt)
    KE.uid.loadSalt()
    KE.rt.playerUids = {}
    KE.rt.playerIds = {}
  end
  players[0] = "Driver0"
  set_player_identifiers(0, { beammp = "111111", ip = "10.0.0.0" })
  write_salt_raw("deadbeef")
  local badLoad = KE.uid.loadSalt()
  local badContent = read_file(saltPath)
  local badSaltNil = KE.uid.salt == nil
  local badFallback = KE.mission.playerKey(0)
  report("uid_salt_corrupt_preserved_and_disabled",
    badLoad == nil and badSaltNil and badContent == "deadbeef"
      and badFallback == "p:0",
    "load=" .. tostring(badLoad) .. " salt=" .. tostring(KE.uid.salt)
      .. " content=" .. tostring(badContent) .. " uid=" .. tostring(badFallback))
  restore_fixed_salt()
  os.remove(saltPath)
  local created = KE.uid.loadSalt()
  local fileSalt = read_file(saltPath):gsub("%s+$", "")
  local createdOk = type(created) == "string" and #created == 32
    and created:match("^[0-9a-f]+$") ~= nil and fileSalt == created
    and KE.uid.salt == created
  report("uid_salt_created_valid_32hex", createdOk,
    "created=" .. tostring(created) .. " file=" .. tostring(fileSalt))
  restore_fixed_salt()
  os.remove(saltPath)
  renameFailNext = true
  local failedCreate = KE.uid.loadSalt()
  renameFailNext = false
  local noSaltFile = io.open(saltPath, "r") == nil
  local failedFallback = KE.mission.playerKey(0)
  report("uid_salt_write_failure_not_accepted",
    failedCreate == nil and KE.uid.salt == nil and noSaltFile and failedFallback == "p:0",
    "load=" .. tostring(failedCreate) .. " salt=" .. tostring(KE.uid.salt)
      .. " absent=" .. tostring(noSaltFile) .. " uid=" .. tostring(failedFallback))
  restore_fixed_salt()
  clear_player_identifiers(0); clear_player_identifiers(1)
end

do
  local KE = uid_scene()
  local salt = KE.uid.salt
  set_player_identifiers(0, { beammp = "777", ip = "10.0.0.0" })
  local uidB = KE.mission.playerKey(0)
  local expectedB = "b:" .. KE.uid.hashHex(salt, "b", "777")
  KE.rt.playerUids = {}
  set_player_identifiers(0, { ip = "10.0.0.0" })
  local uidN = KE.mission.playerKey(0)
  local expectedN = "n:" .. KE.uid.hashHex(salt, "n", "driver0")
  players[0] = ""
  KE.rt.playerUids = {}
  local uidP = KE.mission.playerKey(0)
  players[0] = "Driver0"
  set_identifiers_error(true)
  KE.rt.playerUids = {}
  local uidErr = KE.mission.playerKey(0)
  set_identifiers_error(false)
  set_player_identifiers(0, { beammp = 123, ip = "10.0.0.0" })
  KE.rt.playerUids = {}
  local uidNum = KE.mission.playerKey(0)
  local expectedNum = "b:" .. KE.uid.hashHex(salt, "b", "123")
  set_player_identifiers(0, { beammp = "123", ip = "10.0.0.0" })
  KE.rt.playerUids = {}
  local uidNumStr = KE.mission.playerKey(0)
  local invalidOk = true
  local invalidValues = {
    { v = nil }, { v = "" }, { v = "   " }, { v = "bad\1id" },
    { v = string.rep("x", 129) }, { v = 1.5 }, { v = -1 }, { v = 0 / 0 },
  }
  for _, item in ipairs(invalidValues) do
    set_player_identifiers(0, { beammp = item.v, ip = "10.0.0.0" })
    KE.rt.playerUids = {}
    if KE.mission.playerKey(0) ~= expectedN then invalidOk = false end
  end
  report("uid_priority_beammp_nick_pid",
    uidB == expectedB and uidB:match("^b:") ~= nil
      and uidN == expectedN and uidN:match("^n:") ~= nil
      and uidP == "p:0" and uidErr == expectedN
      and uidNum == expectedNum and uidNumStr == expectedNum
      and invalidOk,
    "b=" .. tostring(uidB) .. " n=" .. tostring(uidN) .. " p=" .. tostring(uidP)
      .. " err=" .. tostring(uidErr) .. " num=" .. tostring(uidNum) .. " invalid=" .. tostring(invalidOk))
  clear_player_identifiers(0); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  local raw = "555666777"
  set_player_identifiers(0, { beammp = raw, ip = "10.0.0.0" })
  local uid0 = KE.mission.playerKey(0)
  os.remove(runtime .. "events.ndjson")
  events = {}
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  drive_accepted_to_end(0, sp)
  local eventsText = read_file(runtime .. "events.ndjson")
  local statsText = read_file(statsFile)
  report("uid_beammp_not_leaked_in_logs_or_stats",
    sp ~= nil and uid0:match("^b:") ~= nil
      and eventsText:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil
      and statsText:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil
      and statsText:find('"name":"Driver0"', 1, true) ~= nil
      and eventsText:find(raw, 1, true) == nil
      and statsText:find(raw, 1, true) == nil,
    "uid=" .. tostring(uid0) .. " eventsHasRaw=" .. tostring(eventsText:find(raw, 1, true) ~= nil)
      .. " statsHasRaw=" .. tostring(statsText:find(raw, 1, true) ~= nil)
      .. " statsUid=" .. tostring(statsText:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil))
  clear_player_identifiers(0); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  local salt = KE.uid.salt
  set_player_identifiers(0, { ip = "10.0.0.0" })
  players[0] = "  Driver0  "
  KE.rt.playerUids = {}
  local uSpaces = KE.mission.playerKey(0)
  players[0] = "driver0"
  KE.rt.playerUids = {}
  local uLower = KE.mission.playerKey(0)
  players[0] = "  Ali   Ce  "
  KE.rt.playerUids = {}
  local uCollapse = KE.mission.playerKey(0)
  players[0] = "ali ce"
  KE.rt.playerUids = {}
  local uCollapse2 = KE.mission.playerKey(0)
  players[0] = "alice"
  KE.rt.playerUids = {}
  local uDiff = KE.mission.playerKey(0)
  players[0] = "  Иван   Иванов  "
  KE.rt.playerUids = {}
  local uCyr1 = KE.mission.playerKey(0)
  players[0] = "Иван Иванов"
  KE.rt.playerUids = {}
  local uCyr2 = KE.mission.playerKey(0)
  players[0] = "иван иванов"
  KE.rt.playerUids = {}
  local uCyrLower = KE.mission.playerKey(0)
  players[0] = "Dr\1iver\t0"
  KE.rt.playerUids = {}
  local uCtrl = KE.mission.playerKey(0)
  local nCollapse = KE.uid.normalizeNick("  Ali   Ce  ")
  local nCyr = KE.uid.normalizeNick("  Иван   Иванов  ")
  report("uid_nick_normalization",
    nCollapse == "ali ce" and nCyr == "Иван Иванов"
      and uSpaces == uLower and uSpaces == "n:8a863d3c39db28d8"
      and uCollapse == uCollapse2 and uCollapse ~= uDiff
      and uCyr1 == uCyr2 and uCyr1 ~= uCyrLower
      and uCtrl == uLower
      and uCollapse == "n:" .. KE.uid.hashHex(salt, "n", "ali ce"),
    "spaces=" .. tostring(uSpaces) .. " lower=" .. tostring(uLower)
      .. " collapse=" .. tostring(nCollapse) .. " cyr=" .. tostring(nCyr)
      .. " ctrl=" .. tostring(uCtrl))
  clear_player_identifiers(0); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  set_player_identifiers(0, { beammp = "111111", ip = "10.0.0.0" })
  set_player_identifiers(1, { beammp = "222222", ip = "10.0.0.1" })
  players[0] = "TwinName"
  players[1] = "TwinName"
  local u0 = KE.mission.playerKey(0)
  local u1 = KE.mission.playerKey(1)
  report("uid_same_nick_different_beammp",
    u0 ~= u1 and u0:match("^b:") ~= nil and u1:match("^b:") ~= nil,
    "u0=" .. tostring(u0) .. " u1=" .. tostring(u1))
  clear_player_identifiers(0); clear_player_identifiers(1); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  set_player_identifiers(0, { ip = "10.0.0.0" })
  players[0] = "GuestOne"
  local uidGuest = KE.mission.playerKey(0)
  local expectedGuest = "n:" .. KE.uid.hashHex(KE.uid.salt, "n", "guestone")
  players[0] = "GuestRenamed"
  local uidCached = KE.mission.playerKey(0)
  local nGuestCached = KE.rt.playerUids[0] ~= nil
  ke_onPlayerDisconnect(0)
  set_player_identifiers(0, { ip = "10.0.0.0" })
  local uidRenamed = KE.mission.playerKey(0)
  local expectedRenamed = "n:" .. KE.uid.hashHex(KE.uid.salt, "n", "guestrenamed")
  set_player_identifiers(1, { ip = "10.0.0.1" })
  players[1] = "   "
  KE.rt.playerUids = {}
  local uidEmpty = KE.mission.playerKey(1)
  local pCached = KE.rt.playerUids[1] ~= nil
  players[1] = "\1\t"
  KE.rt.playerUids = {}
  local uidControl = KE.mission.playerKey(1)
  players[1] = "LaterName"
  local uidEmptyCached = KE.mission.playerKey(1)
  local expectedLater = "n:" .. KE.uid.hashHex(KE.uid.salt, "n", "latername")
  ke_onPlayerDisconnect(1)
  set_player_identifiers(1, { ip = "10.0.0.1" })
  local uidNamedAfter = KE.mission.playerKey(1)
  report("uid_guest_and_empty_nick_fallback",
    uidGuest == expectedGuest and uidGuest:match("^n:") ~= nil
      and uidCached == expectedRenamed and uidRenamed == expectedRenamed and uidRenamed ~= uidGuest
      and not nGuestCached and uidEmpty == "p:1" and uidControl == "p:1"
      and uidEmptyCached == expectedLater and not pCached
      and uidNamedAfter == expectedLater,
    "guest=" .. tostring(uidGuest) .. " cached=" .. tostring(uidCached)
      .. " renamed=" .. tostring(uidRenamed) .. " empty=" .. tostring(uidEmpty)
      .. " ctrl=" .. tostring(uidControl) .. " after=" .. tostring(uidNamedAfter)
      .. " cachedN=" .. tostring(nGuestCached) .. " cachedP=" .. tostring(pCached))
  clear_player_identifiers(0); clear_player_identifiers(1); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  local salt = KE.uid.salt
  players[0] = "Driver0"
  set_player_identifiers(0, { ip = "10.0.0.0" })
  local uidN = KE.mission.playerKey(0)
  local expectedN = "n:" .. KE.uid.hashHex(salt, "n", "driver0")
  local nUncached = KE.rt.playerUids[0] == nil
  set_player_identifiers(0, { beammp = "777", ip = "10.0.0.0" })
  local uidB = KE.mission.playerKey(0)
  local expectedB = "b:" .. KE.uid.hashHex(salt, "b", "777")
  local bCached = type(KE.rt.playerUids[0]) == "table" and KE.rt.playerUids[0].uid == expectedB
  players[1] = ""
  set_player_identifiers(1, { ip = "10.0.0.1" })
  local uidP = KE.mission.playerKey(1)
  local pUncached = KE.rt.playerUids[1] == nil
  players[1] = "LaterName"
  local uidN2 = KE.mission.playerKey(1)
  local expectedN2 = "n:" .. KE.uid.hashHex(salt, "n", "latername")
  report("uid_transient_missing_beammp_then_appears",
    uidN == expectedN and nUncached and uidB == expectedB and bCached
      and uidP == "p:1" and pUncached and uidN2 == expectedN2,
    "n=" .. tostring(uidN) .. " b=" .. tostring(uidB) .. " p=" .. tostring(uidP)
      .. " n2=" .. tostring(uidN2) .. " uncachedN=" .. tostring(nUncached)
      .. " cachedB=" .. tostring(bCached) .. " uncachedP=" .. tostring(pUncached))
  clear_player_identifiers(0); clear_player_identifiers(1); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  set_player_identifiers(0, { beammp = "424242", ip = "10.0.0.0" })
  players[0] = "OldNick"
  local uidBefore = KE.mission.playerKey(0)
  local sp1 = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  drive_accepted_to_end(0, sp1)
  local prof1 = make_profile_snapshot(0)
  local fileAfter1 = read_file(statsFile)
  local firstOk = fileAfter1:find('"uid":"' .. uidBefore .. '"', 1, true) ~= nil
    and fileAfter1:find('"name":"OldNick"', 1, true) ~= nil
  players[0] = "NewNick"
  local uidCached = KE.mission.playerKey(0)
  local sp2 = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  drive_accepted_to_end(0, sp2)
  local prof2 = make_profile_snapshot(0)
  local fileAfter2 = read_file(statsFile)
  local secondOk = fileAfter2:find('"uid":"' .. uidBefore .. '"', 1, true) ~= nil
    and fileAfter2:find('"name":"NewNick"', 1, true) ~= nil
    and fileAfter2:find('"name":"OldNick"', 1, true) == nil
  ke_onPlayerDisconnect(0)
  set_player_identifiers(0, { beammp = "424242", ip = "10.0.0.0" })
  players[0] = "NewNick"
  local uidReconnect = KE.mission.playerKey(0)
  ke_onInit()
  local uidReload = KE.mission.playerKey(0)
  local profReload = make_profile_snapshot(0)
  local recordsForUid = select(2, fileAfter2:gsub('"uid":"' .. uidBefore .. '"', ""))
  report("uid_nick_change_and_reconnect_same_beammp",
    uidBefore:match("^b:") ~= nil and uidCached == uidBefore
      and firstOk and prof1.total == 1
      and secondOk and prof2.total == 2
      and uidReconnect == uidBefore and uidReload == uidBefore
      and profReload.total == 2 and recordsForUid == 1,
    "uid=" .. tostring(uidBefore) .. " cached=" .. tostring(uidCached)
      .. " reconnect=" .. tostring(uidReconnect) .. " reload=" .. tostring(uidReload)
      .. " totals=" .. tostring(prof1.total) .. "/" .. tostring(prof2.total)
      .. "/" .. tostring(profReload.total) .. " first=" .. tostring(firstOk)
      .. " second=" .. tostring(secondOk) .. " recs=" .. tostring(recordsForUid))
  clear_player_identifiers(0); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  set_player_identifiers(0, { beammp = "111111", ip = "10.0.0.0" })
  players[0] = "Driver0"
  local uidA = KE.mission.playerKey(0)
  local keyA = KE.mission.ensureStatsFor(0)
  local stA = state_ref().mission_stats[keyA]
  stA.total = 3; stA.score = 300; stA.name = "Driver0"
  ke_onPlayerDisconnect(0)
  set_player_identifiers(0, { beammp = "222222", ip = "10.0.0.0" })
  local uidB = KE.mission.playerKey(0)
  local profB = profile_parts(0)
  local oldStill = state_ref().mission_stats[uidA]
  ke_onPlayerDisconnect(0)
  set_player_identifiers(0, { beammp = "111111", ip = "10.0.0.0" })
  local uidBack = KE.mission.playerKey(0)
  local profBack = profile_parts(0)
  report("uid_pid_reuse_isolated",
    uidA ~= uidB and uidA == "b:8e9ce7389d4c8d4c" and uidB == "b:706d29627ea19af6"
      and profB[2] == "0" and oldStill ~= nil and oldStill.total == 3
      and uidBack == uidA and profBack[2] == "3",
    "A=" .. tostring(uidA) .. " B=" .. tostring(uidB)
      .. " oldTotal=" .. tostring(profB[2]) .. " back=" .. tostring(profBack[2]))
  clear_player_identifiers(0); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  players[0] = "OldNick"
  set_player_identifiers(0, { beammp = "111111", ip = "10.0.0.0" })
  local uidA = KE.mission.playerKey(0)
  local oldTotalBefore = 5
  local stA = KE.mission.ensureStats(uidA)
  stA.total = oldTotalBefore
  stA.score = 500
  stA.name = "OldNick"
  -- BeamMP still lists the leaving player during onPlayerDisconnect.
  ke_onPlayerDisconnect(0)
  local clearedIds = KE.rt.playerIds[0] == nil
  local clearedUids = KE.rt.playerUids[0] == nil
  local playersAfterLeave = read_file(runtime .. "players.json")
  local leaveExcluded = playersAfterLeave:find('"id":0,', 1, true) == nil
    and playersAfterLeave:find("111111", 1, true) == nil
  players[0] = "NewNick"
  set_player_identifiers(0, { beammp = "222222", ip = "10.0.0.0" })
  ke_onPlayerJoin(0)
  local uidB = KE.mission.playerKey(0)
  local expectedB = "b:" .. KE.uid.hashHex(KE.uid.salt, "b", "222222")
  local cachedB = type(KE.rt.playerUids[0]) == "table" and KE.rt.playerUids[0].uid == uidB
  local profB = profile_parts(0)
  local oldAfter = state_ref().mission_stats[uidA]
  local playersAfterJoin = read_file(runtime .. "players.json")
  local joinFresh = playersAfterJoin:find('"id":0,"name":"NewNick","beammp":"222222"', 1, true) ~= nil
    and playersAfterJoin:find("OldNick", 1, true) == nil
    and playersAfterJoin:find("111111", 1, true) == nil
  report("uid_join_disconnect_join_reuse_new_uid",
    uidA:match("^b:") ~= nil and uidB ~= uidA and uidB == expectedB and cachedB
      and clearedIds and clearedUids and leaveExcluded and joinFresh
      and profB[2] == "0" and oldAfter ~= nil and oldAfter.total == oldTotalBefore,
    "A=" .. tostring(uidA) .. " B=" .. tostring(uidB) .. " exp=" .. tostring(expectedB)
      .. " cleared=" .. tostring(clearedIds) .. "/" .. tostring(clearedUids)
      .. " leave=" .. tostring(leaveExcluded) .. " join=" .. tostring(joinFresh)
      .. " profB=" .. tostring(profB and profB[2]) .. " old=" .. tostring(oldAfter and oldAfter.total)
      .. " players=" .. tostring(playersAfterJoin))
  clear_player_identifiers(0); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  local uid0 = KE.mission.playerKey(0)
  local legacyRecord = '{"name":"Driver0","total":5,"score":500,"stars_sum":16,"best_streak":4,"streak":2,"failures":1,"tariff":"business","recent":"","offers_shown":10,"offers_accepted":4,"cancel_driver":1,"cancel_client":2}'
  write_stats_file('{"records":[\n' .. legacyRecord .. '\n]}\n')
  ke_onInit()
  local loadedLegacy = state_ref().mission_stats_legacy["Driver0"] ~= nil
    and state_ref().mission_stats[uid0] == nil
  -- Profile read is a fallback view only: it must not delete/claim legacy.
  local prof = profile_parts(0)
  local profileKeptLegacy = state_ref().mission_stats_legacy["Driver0"] ~= nil
    and state_ref().mission_stats[uid0] == nil
    and prof[2] == "5" and prof[3] == "500" and prof[4] == "4.0"
    and prof[5] == "4" and prof[6] == "1" and prof[7] == "business"
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  drive_accepted_to_end(0, sp)
  local st = state_ref().mission_stats[uid0]
  local migratedOk = sp ~= nil and st ~= nil and st.total == 6 and st.best_streak == 4
    and state_ref().mission_stats_legacy["Driver0"] == nil
    and st.offers_accepted == 5 and st.cancel_driver == 1 and st.cancel_client == 2
  local file1 = read_file(statsFile)
  local migratedFile = file1:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil
    and file1:find('{"name":"Driver0",', 1, true) == nil
  ke_onInit()
  local prof2 = profile_parts(0)
  local st2 = state_ref().mission_stats[uid0]
  local file2 = read_file(statsFile)
  local occ = select(2, file2:gsub('"uid":"' .. uid0 .. '"', ""))
  report("uid_legacy_stats_migrate_on_first_access",
    loadedLegacy and profileKeptLegacy and migratedOk and migratedFile
      and prof2[2] == "6" and st2 ~= nil and st2.total == 6 and occ == 1,
    "loaded=" .. tostring(loadedLegacy) .. " profileKept=" .. tostring(profileKeptLegacy)
      .. " migrated=" .. tostring(migratedOk) .. " file=" .. tostring(migratedFile)
      .. " total2=" .. tostring(prof2[2]) .. " occ=" .. tostring(occ))
end

do
  local KE = uid_scene()
  local uid0 = KE.mission.playerKey(0)
  local uidRec = '{"uid":"' .. uid0 .. '","name":"Driver0","total":2,"score":100,"stars_sum":7,"best_streak":3,"streak":1,"failures":1,"tariff":"comfort","recent":"completed,3,50,300;completed,4,50,400","offers_shown":4,"offers_accepted":2,"cancel_driver":0,"cancel_client":1}'
  local legacyRec = '{"name":"Driver0","total":5,"score":250,"stars_sum":20,"best_streak":7,"streak":4,"failures":2,"tariff":"business","recent":"completed,5,100,100;completed,4,50,200;abandoned,0,0,500","offers_shown":10,"offers_accepted":4,"cancel_driver":2,"cancel_client":0}'
  write_stats_file('{"records":[\n' .. uidRec .. ',\n' .. legacyRec .. '\n]}\n')
  ke_onInit()
  KE.mission.config.rating_window = 4
  local profBefore = profile_parts(0)
  local beforeKept = state_ref().mission_stats_legacy["Driver0"] ~= nil
    and state_ref().mission_stats[uid0].total == 2
    and profBefore[2] == "2"
  local claimed = KE.mission.statsKey(0, true)
  local prof = profile_parts(0)
  local st = state_ref().mission_stats[uid0]
  local recent = (st and st.recent) or {}
  local ts = {}
  for i = 1, #recent do ts[#ts + 1] = tostring(recent[i].ts) end
  local mergedFile = read_file(statsFile)
  report("uid_legacy_merge_with_existing_record",
    beforeKept and claimed == uid0
      and st ~= nil and st.total == 7 and st.score == 350 and st.stars_sum == 27
      and st.failures == 3 and st.offers_shown == 14 and st.offers_accepted == 6
      and st.cancel_driver == 2 and st.cancel_client == 1
      and st.best_streak == 7 and st.streak == 1 and st.tariff == "comfort"
      and #recent == 4 and table.concat(ts, ",") == "100,200,300,400"
      and state_ref().mission_stats_legacy["Driver0"] == nil
      and prof[2] == "7" and prof[3] == "350" and prof[6] == "3" and prof[7] == "comfort"
      and mergedFile:find('"total":7', 1, true) ~= nil
      and mergedFile:find('{"name":"Driver0",', 1, true) == nil,
    "kept=" .. tostring(beforeKept) .. " total=" .. tostring(st and st.total)
      .. " score=" .. tostring(st and st.score)
      .. " best=" .. tostring(st and st.best_streak) .. " streak=" .. tostring(st and st.streak)
      .. " tariff=" .. tostring(st and st.tariff) .. " recent=" .. table.concat(ts, ",")
      .. " prof=" .. tostring(prof[2]) .. "/" .. tostring(prof[6]) .. "/" .. tostring(prof[7]))
  KE.mission.loadConfig()
end

do
  local KE = uid_scene()
  local legacyRecord = '{"name":"Driver0","total":5,"score":500,"stars_sum":20,"best_streak":4,"streak":2,"failures":1,"tariff":"business","recent":"","offers_shown":10,"offers_accepted":4,"cancel_driver":1,"cancel_client":2}'
  write_stats_file('{"records":[\n' .. legacyRecord .. '\n]}\n')
  set_player_identifiers(0, { ip = "10.0.0.0" })
  ke_onInit()
  local uidN = KE.mission.playerKey(0)
  local claimedN = KE.mission.statsKey(0, true)
  local nDidNotClaim = uidN:sub(1, 2) == "n:" and claimedN == uidN
    and state_ref().mission_stats_legacy["Driver0"] ~= nil
    and state_ref().mission_stats[uidN] == nil
  players[0] = ""
  KE.rt.playerUids[0] = nil
  local uidP = KE.mission.playerKey(0)
  local claimedP = KE.mission.statsKey(0, true)
  local pDidNotClaim = uidP == "p:0" and claimedP == uidP
    and state_ref().mission_stats_legacy["Driver0"] ~= nil
    and state_ref().mission_stats[uidP] == nil
  report("uid_legacy_no_migration_for_n_and_p",
    nDidNotClaim and pDidNotClaim,
    "n=" .. tostring(uidN) .. "/" .. tostring(claimedN)
      .. " p=" .. tostring(uidP) .. "/" .. tostring(claimedP)
      .. " legacy=" .. tostring(state_ref().mission_stats_legacy["Driver0"] ~= nil))
  players[0] = "Driver0"
  clear_player_identifiers(0); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  local uid0 = KE.mission.playerKey(0)
  local uidRec = '{"uid":"' .. uid0 .. '","name":"Driver0","total":2,"score":100,"stars_sum":7,"best_streak":3,"streak":0,"failures":1,"tariff":"comfort","recent":"","offers_shown":4,"offers_accepted":2,"cancel_driver":0,"cancel_client":1}'
  local legacyRec = '{"name":"Driver0","total":5,"score":250,"stars_sum":20,"best_streak":7,"streak":5,"failures":2,"tariff":"business","recent":"","offers_shown":10,"offers_accepted":4,"cancel_driver":2,"cancel_client":0}'
  write_stats_file('{"records":[\n' .. uidRec .. ',\n' .. legacyRec .. '\n]}\n')
  ke_onInit()
  KE.mission.statsKey(0, true)
  local st = state_ref().mission_stats[uid0]
  report("uid_legacy_streak_zero_preserved",
    st ~= nil and st.streak == 0 and st.best_streak == 7 and st.total == 7
      and state_ref().mission_stats_legacy["Driver0"] == nil,
    "streak=" .. tostring(st and st.streak) .. " best=" .. tostring(st and st.best_streak)
      .. " total=" .. tostring(st and st.total))
end

do
  local KE = uid_scene()
  local uid0 = KE.mission.playerKey(0)
  local uidRec = '{"uid":"' .. uid0 .. '","name":"Driver0","total":1,"score":50,"stars_sum":3,"best_streak":1,"streak":1,"failures":0,"tariff":"econom","recent":"completed,3,50,500","offers_shown":1,"offers_accepted":1,"cancel_driver":0,"cancel_client":0}'
  local legacyRec = '{"name":"Driver0","total":4,"score":400,"stars_sum":20,"best_streak":4,"streak":4,"failures":0,"tariff":"comfort","recent":"","offers_shown":10,"offers_accepted":4,"cancel_driver":0,"cancel_client":0}'
  write_stats_file('{"records":[\n' .. uidRec .. ',\n' .. legacyRec .. '\n]}\n')
  ke_onInit()
  KE.mission.config.rating_window = 10
  KE.mission.statsKey(0, true)
  local st = state_ref().mission_stats[uid0]
  local recent = (st and st.recent) or {}
  local seedCount = 0
  for _, e in ipairs(recent) do
    if e.reason == "legacy" and e.stars == 5 and e.ts == 0 then seedCount = seedCount + 1 end
  end
  local prof = profile_parts(0)
  report("uid_legacy_seed_recent_on_merge",
    st ~= nil and st.total == 5 and #recent == 5 and seedCount == 4
      and recent[5] ~= nil and recent[5].stars == 3 and recent[5].ts == 500
      and prof[2] == "5" and prof[4] == "4.6",
    "total=" .. tostring(st and st.total) .. " recent=" .. tostring(#recent)
      .. " seeds=" .. tostring(seedCount) .. " avg=" .. tostring(prof and prof[4]))
  KE.mission.loadConfig()
end

do
  local KE = uid_scene()
  local uid0 = KE.mission.playerKey(0)
  local otherRec = '{"name":"Other","total":9,"score":900,"stars_sum":45,"best_streak":9,"streak":0,"failures":0,"tariff":"econom","recent":"","offers_shown":0,"offers_accepted":0,"cancel_driver":0,"cancel_client":0}'
  local pidRec = '{"name":"pid:5","total":3,"score":30,"stars_sum":15,"best_streak":3,"streak":0,"failures":0,"tariff":"econom","recent":"","offers_shown":0,"offers_accepted":0,"cancel_driver":0,"cancel_client":0}'
  write_stats_file('{"records":[\n' .. otherRec .. ',\n' .. pidRec .. '\n]}\n')
  ke_onInit()
  local loaded = state_ref().mission_stats_legacy["Other"] ~= nil
    and state_ref().mission_stats_legacy["pid:5"] ~= nil
  local key0 = KE.mission.ensureStatsFor(0)
  KE.mission.addStatCounter(key0, "offers_shown", 1)
  local text = read_file(statsFile)
  local keepOther = text:find('{"name":"Other","total":9', 1, true) ~= nil
  local keepPid = text:find('{"name":"pid:5","total":3', 1, true) ~= nil
  local newUid = text:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil
  ke_onInit()
  local rOther = state_ref().mission_stats_legacy["Other"]
  local rPid = state_ref().mission_stats_legacy["pid:5"]
  local uidStats = state_ref().mission_stats[uid0]
  report("uid_legacy_untouched_and_pid5_preserved",
    loaded and keepOther and keepPid and newUid
      and rOther ~= nil and rOther.total == 9
      and rPid ~= nil and rPid.total == 3
      and uidStats ~= nil and uidStats.offers_shown == 1,
    "loaded=" .. tostring(loaded) .. " other=" .. tostring(keepOther)
      .. " pid=" .. tostring(keepPid) .. " newUid=" .. tostring(newUid)
      .. " reloadOther=" .. tostring(rOther and rOther.total)
      .. " reloadPid=" .. tostring(rPid and rPid.total)
      .. " uidShown=" .. tostring(uidStats and uidStats.offers_shown))
end

do
  local KE = uid_scene()
  local uid0 = KE.mission.playerKey(0)
  local captured = {}
  local realLog = KE.io.logEvent
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then captured[#captured + 1] = tostring(dataJson or "") end
    return realLog(eventType, dataJson)
  end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  drive_accepted_to_end(0, sp)
  KE.io.logEvent = realLog
  local js = captured[#captured] or ""
  report("mission_complete_contains_uid",
    #captured >= 1 and js:find('"pid":0,', 1, true) ~= nil
      and js:find('"name":"Driver0"', 1, true) ~= nil
      and js:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil
      and js:find('"reason":"completed"', 1, true) ~= nil
      and js:find('"penalties":"', 1, true) ~= nil,
    "captured=" .. tostring(#captured) .. " js=" .. tostring(js))
end

do
  local KE = uid_scene()
  players[0] = ""
  set_player_identifiers(0, { ip = "10.0.0.0" })
  local uidP = KE.mission.playerKey(0)
  local captured = {}
  local realLog = KE.io.logEvent
  KE.io.logEvent = function(eventType, dataJson)
    if eventType == "mission_complete" then captured[#captured + 1] = tostring(dataJson or "") end
    return realLog(eventType, dataJson)
  end
  local spP = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  drive_accepted_to_end(0, spP)
  local profP = profile_parts(0)
  local pState = state_ref().mission_stats[uidP]
  players[0] = "SoloNick"
  KE.rt.playerUids[0] = nil
  local uidN = KE.mission.playerKey(0)
  local spN = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  drive_accepted_to_end(0, spN)
  KE.io.logEvent = realLog
  local jsP = captured[1] or ""
  local jsN = captured[2] or ""
  local statsText = read_file(statsFile)
  local pOk = uidP == "p:0" and spP ~= nil and spN ~= nil
    and jsP:find('"uid":""', 1, true) ~= nil
    and jsP:find('p:0', 1, true) == nil
    and pState ~= nil and pState.total == 1
    and profP[2] == "1"
    and statsText:find('"uid":"p:', 1, true) == nil
    and statsText:find('"uid":"",', 1, true) == nil
  local nOk = uidN:match("^n:") ~= nil
    and jsN:find('"uid":"' .. uidN .. '"', 1, true) ~= nil
    and statsText:find('"uid":"' .. uidN .. '"', 1, true) ~= nil
  local raceUidEmpty = KE.uid.participantUid(0, { uid = uidP }) == ""
  report("mission_complete_durable_uid_only",
    pOk and nOk and raceUidEmpty,
    "p=" .. tostring(uidP) .. " n=" .. tostring(uidN)
      .. " jsP=" .. tostring(jsP) .. " jsN=" .. tostring(jsN)
      .. " profP=" .. tostring(profP and profP[2])
      .. " pState=" .. tostring(pState and pState.total)
      .. " raceUidEmpty=" .. tostring(raceUidEmpty))
  players[0] = "Driver0"
  clear_player_identifiers(0); KE.rt.playerUids = {}
end

do
  local KE = uid_scene()
  local st = state_ref()
  local uid0 = KE.mission.playerKey(0)
  local uid1 = KE.mission.playerKey(1)
  os.remove(runtime .. "events.ndjson")
  st.race_id = "uid-race-1"
  st.mode = "race"
  st.race_format = "sprint"
  st.car_name = "Covet"
  st.finish = { label = "Track" }
  st.heat_final = nil
  st.race_logged_active = false
  local p0 = {
    name = "Driver0", uid = uid0, finished = true, finish_time = 40.5, place = 1,
    penalty_sec = 0, score = 10, cp_progress = 1, cp_total = 1, dnf = false, disq = false,
  }
  local p1 = {
    name = "Driver1", uid = uid1, finished = true, finish_time = 42.25, place = 2,
    penalty_sec = 0, score = 8, cp_progress = 1, cp_total = 1, dnf = false, disq = false,
  }
  st.participants = { [0] = p0, [1] = p1 }
  KE.io.logRaceStart()
  -- Simulate the departed player's cached UID being dropped and the PID reused
  -- with a different BeamMP ID; stored participant uid must not change.
  KE.uid.forget(0)
  set_player_identifiers(0, { beammp = "999999", ip = "10.0.0.0" })
  players[0] = "Driver0"
  local recomputed = KE.mission.playerKey(0)
  local resultsJson = KE.io.raceResultsJson()
  KE.io.logRaceFinish(0, p0)
  KE.io.logRaceFinish(1, p1)
  KE.io.logRaceEnd("finished")
  local logText = read_file(runtime .. "events.ndjson")
  local startLine, endLine = "", ""
  local finish0, finish1 = "", ""
  for line in logText:gmatch("[^\n]+") do
    if line:find('"type":"race_start"', 1, true) then startLine = line end
    if line:find('"type":"race_end"', 1, true) then endLine = line end
    if line:find('"type":"race_finish"', 1, true) then
      if line:find('"pid":0,', 1, true) then finish0 = line end
      if line:find('"pid":1,', 1, true) then finish1 = line end
    end
  end
  report("race_events_and_results_include_uid",
    uid0:match("^b:") ~= nil and uid1:match("^b:") ~= nil and recomputed ~= uid0
      and startLine:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil
      and startLine:find('"uid":"' .. uid1 .. '"', 1, true) ~= nil
      and finish0:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil
      and finish1:find('"uid":"' .. uid1 .. '"', 1, true) ~= nil
      and finish0:find('"uid":"' .. recomputed .. '"', 1, true) == nil
      and endLine:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil
      and endLine:find('"uid":"' .. uid1 .. '"', 1, true) ~= nil
      and endLine:find('"uid":"' .. recomputed .. '"', 1, true) == nil
      and resultsJson:find('"uid":"' .. uid0 .. '"', 1, true) ~= nil
      and resultsJson:find('"uid":"' .. uid1 .. '"', 1, true) ~= nil,
    "uid0=" .. tostring(uid0) .. " uid1=" .. tostring(uid1) .. " new=" .. tostring(recomputed)
      .. " start=" .. tostring(startLine) .. " finish0=" .. tostring(finish0)
      .. " end=" .. tostring(endLine))
  clear_player_identifiers(0); clear_player_identifiers(1)
  KE.rt.playerUids = {}
  st.participants = {}
  st.race_logged_active = false
end

-- =====================================================================
-- 6. ROAD APPROACH DISTANCE EXTENDS PICKUP WAIT TIMER
-- =====================================================================
do
  local KE = ke_module()
  os.remove(configPath)
  KE.mission.loadConfig()
  local function makeOffer(urgent)
    setup_world()
    reset_market()
    events = {}
    sent = {}
    set_vehicle(0, 100, 200, 5)
    local realR = math.random
    if urgent then
      math.random = function(a) if a then return a end return 0 end
    else
      math.random = function(a) if a then return a end return 0.5 end
    end
    ke_onMissionStart(0, "taxi|150|covet")
    contribute_route(0, 300, 400, 5, 750, 400, 5, 1200, 100, "P", "D")
    math.random = realR
    local offer = parse_offer_list(last_event_for(0, "offers|")).offers[1]
    return offer and offer.id
  end
  local function acceptWith(payload)
    local id = makeOffer(false)
    ke_onMissionAccept(0, payload and payload(id) or tostring(id))
    return parse_start(last_event_for(0, "start|")), state_ref().missions[0]
  end

  local id1200 = makeOffer(false)
  ke_onMissionAccept(0, tostring(id1200) .. "|1200")
  local sp1200 = parse_start(last_event_for(0, "start|"))
  local m1200 = state_ref().missions[0]
  local expectedBase = math.ceil(1200 / 12)
  local okNormal = sp1200 ~= nil and m1200 ~= nil
    and m1200.wait_limit == expectedBase
    and m1200.wait_soft_deadline == os.time() + expectedBase
    and m1200.wait_deadline == os.time() + expectedBase + 30
    and sp1200.wait_soft_sec == expectedBase and sp1200.wait_limit == expectedBase + 30
    and sp1200.raw[19] == tostring(expectedBase)
    and sp1200.raw[16] == tostring(expectedBase + 30)
    and m1200.approach_dist == 1200

  local idUrgent = makeOffer(true)
  ke_onMissionAccept(0, tostring(idUrgent) .. "|1200")
  local spUrgent = parse_start(last_event_for(0, "start|"))
  local mUrgent = state_ref().missions[0]
  local expectedUrgent = math.max(15, math.ceil(expectedBase * 0.65))
  local okUrgent = spUrgent ~= nil and mUrgent ~= nil
    and mUrgent.wait_limit == expectedUrgent and expectedUrgent == 65
    and spUrgent.wait_soft_sec == expectedUrgent
    and spUrgent.wait_limit == expectedUrgent + 30

  local directBase = math.ceil(math.sqrt(200 * 200 + 200 * 200) / 12)
  local expectedDirect = math.max(30, directBase)
  local fallbackCases = {
    { name = "abc", fn = function(id) return tostring(id) .. "|abc" end },
    { name = "nan", fn = function(id) return tostring(id) .. "|nan" end },
    { name = "inf", fn = function(id) return tostring(id) .. "|1e400" end },
    { name = "empty", fn = function(id) return tostring(id) .. "|" end },
    { name = "negative", fn = function(id) return tostring(id) .. "|-50" end },
    { name = "legacy", fn = function(id) return tostring(id) end },
  }
  local okFallback, fallbackDetail = true, ""
  for _, case in ipairs(fallbackCases) do
    local sp, m = acceptWith(case.fn)
    local good = sp ~= nil and m ~= nil and m.wait_limit == expectedDirect
      and sp.wait_soft_sec == expectedDirect and sp.wait_limit == expectedDirect + 30
    if not good then
      okFallback = false
      fallbackDetail = case.name .. " m=" .. tostring(m and m.wait_limit)
        .. " sp=" .. tostring(sp and sp.wait_soft_sec)
      break
    end
  end

  report("accept_approach_distance_extends_wait_timer",
    okNormal and okUrgent and okFallback and expectedBase == 100,
    "normal=" .. tostring(okNormal) .. " urgent=" .. tostring(okUrgent)
      .. " fallback=" .. tostring(okFallback) .. " " .. fallbackDetail)

  -- P4: approach distance above 15 km is clamped to the cap, not rejected.
  local spCap, mCap = acceptWith(function(id) return tostring(id) .. "|15600" end)
  local spHuge, mHuge = acceptWith(function(id) return tostring(id) .. "|999999" end)
  local spSmall, mSmall = acceptWith(function(id) return tostring(id) .. "|500" end)
  local okClamp = spCap ~= nil and mCap ~= nil
    and mCap.approach_dist == 15000 and mCap.approach_dist <= 15000
    and mHuge ~= nil and mHuge.approach_dist == 15000
    and mSmall ~= nil and mSmall.approach_dist == 500
    and mSmall.wait_limit == math.max(30, math.ceil(500 / 12))
    and spSmall.wait_soft_sec == mSmall.wait_limit
    and spCap.wait_soft_sec == 1170 and spCap.wait_limit == 1200
  report("accept_approach_distance_clamps_to_cap",
    okClamp,
    "cap=" .. tostring(mCap and mCap.approach_dist)
      .. " huge=" .. tostring(mHuge and mHuge.approach_dist)
      .. " small=" .. tostring(mSmall and mSmall.approach_dist))

  -- P2: pickup wait deadline must fit inside active_timeout.
  local function checkCappedTimeout(activeTimeout, approach, grace)
    write_mission_config("active_timeout=" .. tostring(activeTimeout) .. "\n"
      .. "pickup_grace=" .. tostring(grace) .. "\n")
    KE.mission.loadConfig()
    events = {}
    local id = makeOffer(false)
    ke_onMissionAccept(0, tostring(id) .. "|" .. tostring(approach))
    local sp = parse_start(last_event_for(0, "start|"))
    local m = state_ref().missions[0]
    if not (sp and m) then return false, "missing start/mission" end
    local waitLimit = tonumber(m.wait_limit) or -1
    local graceLeft = (tonumber(m.wait_deadline) or 0) - (tonumber(m.wait_soft_deadline) or 0)
    local now = os.time()
    local fieldsOk = waitLimit + graceLeft <= activeTimeout
      and sp.wait_soft_sec == waitLimit
      and sp.wait_limit == waitLimit + graceLeft
      and sp.raw[19] == tostring(waitLimit)
      and sp.raw[16] == tostring(waitLimit + graceLeft)
      and m.wait_soft_deadline == now + waitLimit
      and m.wait_deadline == now + waitLimit + graceLeft
      and m.active_timeout == activeTimeout
    if not fieldsOk then
      return false, string.format("limit=%s grace=%s soft=%s sec=%s",
        tostring(waitLimit), tostring(graceLeft), tostring(sp.wait_soft_sec), tostring(sp.wait_limit))
    end
    -- Past active_timeout the wait deadline has already passed, so the wait
    -- branch must report wait_timeout instead of the older "timeout".
    advance(activeTimeout + 1)
    events = {}
    ke_onTick()
    local abandoned = last_event_for(0, "abandoned|wait_timeout") ~= nil
    local endEv = last_event_for(0, "end|")
    local ep = split_payload(endEv)
    local ok = abandoned and endEv ~= nil and ep[6] == "wait_timeout"
      and state_ref().missions[0] == nil
    return ok, string.format("limit=%s grace=%s abandoned=%s end=%s",
      tostring(waitLimit), tostring(graceLeft), tostring(abandoned), tostring(endEv and endEv.data))
  end

  local capOk600, capDetail600 = checkCappedTimeout(600, 15000, 30)
  local capOk300, capDetail300 = checkCappedTimeout(300, 8000, 30)
  -- Small active_timeout with grace 30/120: grace shrinks to fit the window.
  local function checkSmallWindow(grace)
    write_mission_config("active_timeout=60\npickup_grace=" .. tostring(grace) .. "\n")
    KE.mission.loadConfig()
    events = {}
    local id = makeOffer(false)
    ke_onMissionAccept(0, tostring(id) .. "|15000")
    local sp = parse_start(last_event_for(0, "start|"))
    local m = state_ref().missions[0]
    if not (sp and m) then return false, "missing start/mission" end
    local now = os.time()
    local ok = m.wait_limit + ((m.wait_deadline or 0) - (m.wait_soft_deadline or 0)) <= 60
      and m.wait_limit == 30
      and m.wait_soft_deadline == now + 30
      and m.wait_deadline == now + 60
      and sp.wait_soft_sec == 30 and sp.wait_limit == 60
      and sp.raw[19] == "30" and sp.raw[16] == "60"
    return ok, string.format("limit=%s soft=%s sec=%s grace=%s",
      tostring(m.wait_limit), tostring(sp.wait_soft_sec), tostring(sp.wait_limit),
      tostring((m.wait_deadline or 0) - (m.wait_soft_deadline or 0)))
  end
  local small30Ok, small30Detail = checkSmallWindow(30)
  local small120Ok, small120Detail = checkSmallWindow(120)
  report("wait_deadline_capped_by_active_timeout",
    capOk600 and capOk300 and small30Ok and small120Ok,
    "600=" .. tostring(capOk600) .. " " .. capDetail600
      .. " 300=" .. tostring(capOk300) .. " " .. capDetail300
      .. " g30=" .. tostring(small30Ok) .. " " .. small30Detail
      .. " g120=" .. tostring(small120Ok) .. " " .. small120Detail)

  reset_market()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  renameFailNext = false
  local uid0 = uid_of(0)
  state_ref().mission_stats = {}
  state_ref().mission_stats_legacy = {}
  write_file(statsFile, '{"records":[\n'
    .. '{"uid":"' .. uid0 .. '","name":"Driver0","total":9,"score":900,"stars_sum":36,'
    .. '"best_streak":3,"streak":2,"failures":1,"tariff":"comfort","recent":"",'
    .. '"offers_shown":5,"offers_accepted":2,"cancel_driver":0,"cancel_client":0}\n'
    .. ']}\n')
  local cmdPath = runtime .. "cmd.txt"
  write_file(cmdPath, "MISSION_STATS_RELOAD\n")
  ke_onTick()
  local loaded = state_ref().mission_stats[uid0]
  local reloadOk = loaded ~= nil and loaded.total == 9 and loaded.score == 900
    and loaded.tariff == "comfort"
  os.remove(statsFile)
  write_file(cmdPath, "MISSION_STATS_RELOAD\n")
  ke_onTick()
  local missingOk = next(state_ref().mission_stats or {}) == nil
    and next(state_ref().mission_stats_legacy or {}) == nil
  report("mission_stats_reload_command",
    reloadOk and missingOk,
    "reload=" .. tostring(reloadOk) .. " missing=" .. tostring(missingOk)
      .. " total=" .. tostring(loaded and loaded.total))
end

(function()
  local initState = state_ref()
  initState.player_reset_done = {}
  initState.player_reset_done_order = {}
  initState.player_reset_pending_acks = {}
  local function hex_name(s)
    return (tostring(s or ""):gsub(".", function(c)
      return string.format("%02x", string.byte(c))
    end))
  end
  local function rec(name, total)
    return {
      name = name, total = total or 1, score = 100, stars_sum = 5,
      best_streak = 1, streak = 0, failures = 0, tariff = "econom",
      recent = {}, offers_shown = 0, offers_accepted = 0,
      cancel_driver = 0, cancel_client = 0,
    }
  end
  local cmdPath = runtime .. "cmd.txt"
  local function send_reset(req, uid, nameHex)
    write_file(cmdPath, "RESET_PLAYER_STATS|" .. tostring(req) .. "|"
      .. tostring(uid) .. "|" .. tostring(nameHex) .. "\n")
    ke_onTick()
  end
  local function ack_lines(ackPath)
    local out = {}
    for line in read_file(ackPath):gmatch("[^\n]+") do out[#out + 1] = line end
    return out
  end

  setup_world()
  reset_market()
  renameFailNext = false
  local KE = ke_module()
  local ackPath = KE.files.PLAYER_RESET_ACK_FILE
  local lbFile = KE.files.LB_FILE
  local uidA, uidB = uid_of(0), uid_of(1)
  os.remove(ackPath)
  local st = state_ref()
  st.mission_stats = { [uidA] = rec("Driver0", 3), [uidB] = rec("Driver1", 5) }
  st.mission_stats_legacy = { Driver0 = rec("Driver0", 1), Driver1 = rec("Driver1", 2) }
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  KE.mission.persistStats()
  write_file(lbFile, "Driver0|3|4|5|61.50\nDriver1|1|2|3|75.00\n")
  send_reset("reqSame", uidA, hex_name("Driver0"))
  st = state_ref()
  local memOk = st.mission_stats[uidA] == nil and st.mission_stats[uidB] ~= nil
    and st.mission_stats_legacy["Driver0"] == nil
    and st.mission_stats_legacy["Driver1"] ~= nil
  local statsText = read_file(statsFile)
  local fileOk = statsText:find('"uid":"' .. uidA .. '"', 1, true) == nil
    and statsText:find('"uid":"' .. uidB .. '"', 1, true) ~= nil
    and statsText:find('{"name":"Driver0",', 1, true) == nil
    and statsText:find('{"name":"Driver1",', 1, true) ~= nil
  local lbText = read_file(lbFile)
  local lbOk = lbText:find("Driver0|", 1, true) == nil
    and lbText:find("Driver1|", 1, true) ~= nil
  local ack = ack_lines(ackPath)
  local ackOk = #ack == 1 and ack[1] == "reqSame|ok|3"
  KE.mission.loadStats()
  st = state_ref()
  local reloadOk = st.mission_stats[uidA] == nil and st.mission_stats[uidB] ~= nil
    and st.mission_stats_legacy["Driver0"] == nil
    and st.mission_stats_legacy["Driver1"] ~= nil
  send_reset("reqSame", uidA, hex_name("Driver0"))
  ack = ack_lines(ackPath)
  local repeatOk = #ack == 2 and ack[#ack] == "reqSame|ok|3"
    and state_ref().mission_stats[uidA] == nil
    and state_ref().mission_stats[uidB] ~= nil
    and read_file(lbFile):find("Driver1|", 1, true) ~= nil
  report("reset_player_stats_command",
    memOk and fileOk and lbOk and ackOk and reloadOk and repeatOk,
    "mem=" .. tostring(memOk) .. " file=" .. tostring(fileOk)
      .. " lb=" .. tostring(lbOk) .. " ack=" .. tostring(ackOk)
      .. " reload=" .. tostring(reloadOk) .. " repeat=" .. tostring(repeatOk)
      .. " last=" .. tostring(ack[#ack]))

  setup_world()
  reset_market()
  renameFailNext = false
  KE = ke_module()
  ackPath = KE.files.PLAYER_RESET_ACK_FILE
  lbFile = KE.files.LB_FILE
  uidA, uidB = uid_of(0), uid_of(1)
  os.remove(ackPath)
  st = state_ref()
  st.mission_stats = { [uidA] = rec("Same", 2), [uidB] = rec("Same", 4) }
  st.mission_stats_legacy = { Same = rec("Same", 1), Other = rec("Other", 1) }
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  KE.mission.persistStats()
  write_file(lbFile, "Same|5|5|5|50.00\nOther|1|1|1|80.00\n")
  send_reset("reqAmb", uidA, hex_name("Same"))
  st = state_ref()
  ack = ack_lines(ackPath)
  local ambOk = st.mission_stats[uidA] == nil and st.mission_stats[uidB] ~= nil
    and st.mission_stats_legacy["Same"] ~= nil
    and st.mission_stats_legacy["Other"] ~= nil
    and read_file(lbFile):find("Same|", 1, true) ~= nil
    and read_file(lbFile):find("Other|", 1, true) ~= nil
    and ack[#ack] == "reqAmb|ok|1"

  setup_world()
  reset_market()
  KE = ke_module()
  ackPath = KE.files.PLAYER_RESET_ACK_FILE
  lbFile = KE.files.LB_FILE
  uidA, uidB = uid_of(0), uid_of(1)
  os.remove(ackPath)
  st = state_ref()
  st.mission_stats = { [uidA] = rec("Shared", 2), [uidB] = rec("Keep", 1) }
  st.mission_stats_legacy = { Shared = rec("Shared", 1), Keep = rec("Keep", 1) }
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  KE.mission.persistStats()
  write_file(lbFile, "Shared|9|9|9|10.00\nKeep|1|1|1|90.00\n")
  send_reset("reqEmpty", "", hex_name("Shared"))
  st = state_ref()
  ack = ack_lines(ackPath)
  local emptyUidOk = st.mission_stats[uidA] ~= nil and st.mission_stats[uidB] ~= nil
    and st.mission_stats_legacy["Shared"] ~= nil
    and st.mission_stats_legacy["Keep"] ~= nil
    and read_file(lbFile):find("Shared|", 1, true) ~= nil
    and read_file(lbFile):find("Keep|", 1, true) ~= nil
    and ack[#ack] == "reqEmpty|error|0"
  report("reset_player_stats_ambiguous_and_empty_uid", ambOk and emptyUidOk,
    "amb=" .. tostring(ambOk) .. " empty=" .. tostring(emptyUidOk))

  setup_world()
  reset_market()
  KE = ke_module()
  ackPath = KE.files.PLAYER_RESET_ACK_FILE
  lbFile = KE.files.LB_FILE
  uidA, uidB = uid_of(0), uid_of(1)
  os.remove(ackPath)
  st = state_ref()
  st.mission_stats = { [uidA] = rec("Pipe|User", 2), [uidB] = rec("Other", 1) }
  st.mission_stats_legacy = { ["Pipe User"] = rec("Pipe User", 1), Other = rec("Other", 1) }
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  KE.mission.persistStats()
  write_file(lbFile, "Pipe User|4|4|4|40.00\nOther|1|1|1|90.00\n")
  send_reset("reqPipe", uidA, hex_name("Pipe|User"))
  st = state_ref()
  ack = ack_lines(ackPath)
  local pipeOk = st.mission_stats[uidA] == nil and st.mission_stats[uidB] ~= nil
    and st.mission_stats_legacy["Pipe User"] == nil
    and st.mission_stats_legacy["Other"] ~= nil
    and read_file(lbFile):find("Pipe User|", 1, true) == nil
    and read_file(lbFile):find("Other|", 1, true) ~= nil
    and ack[#ack] == "reqPipe|ok|3"
  report("reset_player_stats_normalized_name", pipeOk,
    "ok=" .. tostring(pipeOk) .. " last=" .. tostring(ack[#ack]))

  setup_world()
  reset_market()
  KE = ke_module()
  ackPath = KE.files.PLAYER_RESET_ACK_FILE
  lbFile = KE.files.LB_FILE
  uidA, uidB = uid_of(0), uid_of(1)
  os.remove(ackPath)
  st = state_ref()
  st.mission_stats = { [uidB] = rec("Driver1", 2) }
  st.mission_stats_legacy = { Driver1 = rec("Driver1", 1) }
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  KE.mission.persistStats()
  write_file(lbFile, "Driver1|2|2|2|70.00\nOther|1|1|1|90.00\n")
  local beforeStats = read_file(statsFile)
  local beforeLb = read_file(lbFile)
  send_reset("bad req!", uidB, hex_name("Driver1"))
  local afterBadReqAck = ack_lines(ackPath)
  send_reset("rqOddHex", uidB, "abc")
  local badHex1 = ack_lines(ackPath)[#ack_lines(ackPath)]
  send_reset("rqBadHex", uidB, "zz")
  local badHex2 = ack_lines(ackPath)[#ack_lines(ackPath)]
  send_reset("rqBadUidP", "p:0", hex_name("Driver1"))
  local badUid1 = ack_lines(ackPath)[#ack_lines(ackPath)]
  send_reset("rqBadUidB", "b:123", hex_name("Driver1"))
  local badUid2 = ack_lines(ackPath)[#ack_lines(ackPath)]
  send_reset("rqLongName", uidB, hex_name(string.rep("a", 121)))
  local longAck = ack_lines(ackPath)[#ack_lines(ackPath)]
  write_file(cmdPath, "RESET_PLAYER_STATS|rqMissing|" .. uidB .. "\n")
  ke_onTick()
  local missingAck = ack_lines(ackPath)[#ack_lines(ackPath)]
  local invalidOk = #afterBadReqAck == 0
    and badHex1 == "rqOddHex|error|0" and badHex2 == "rqBadHex|error|0"
    and badUid1 == "rqBadUidP|error|0" and badUid2 == "rqBadUidB|error|0"
    and longAck == "rqLongName|error|0" and missingAck == "rqMissing|error|0"
    and read_file(statsFile) == beforeStats and read_file(lbFile) == beforeLb
    and state_ref().mission_stats[uidB] ~= nil
    and state_ref().mission_stats_legacy["Driver1"] ~= nil
  for i = 1, 25 do
    send_reset("cap" .. tostring(i), uidB, "zz")
  end
  local capped = ack_lines(ackPath)
  local capOk = #capped == 20 and capped[1] == "cap6|error|0"
    and capped[20] == "cap25|error|0"
  report("reset_player_stats_invalid_and_ack_limit",
    invalidOk and capOk,
    "invalid=" .. tostring(invalidOk) .. " cap=" .. tostring(capOk)
      .. " lines=" .. tostring(#capped))

  setup_world()
  reset_market()
  KE = ke_module()
  lbFile = KE.files.LB_FILE
  renameFailNext = false
  local originalLb = "Alpha|1|1|1|10.00\nBeta|2|2|2|20.00\n"
  write_file(lbFile, originalLb)
  local loadedLb = KE.loadLeaderboard()
  local loadOk = loadedLb ~= nil and loadedLb.Alpha ~= nil and loadedLb.Beta ~= nil
    and loadedLb.Alpha.wins == 1 and loadedLb.Beta.podiums == 2
  local savedOk = KE.saveLeaderboard(loadedLb) == true
    and read_file(lbFile):find("Alpha|1|1|1|10.00", 1, true) ~= nil
    and read_file(lbFile):find("Beta|2|2|2|20.00", 1, true) ~= nil
  local afterSuccessLb = read_file(lbFile)
  local savedOpen = io.open
  io.open = function(path, mode, ...)
    if tostring(path):match("leaderboard%.txt%.tmp%-") and mode == "w" then
      return {
        write = function() return nil, "disk full" end,
        close = function() return true end,
      }
    end
    return savedOpen(path, mode, ...)
  end
  local writeFailed = KE.saveLeaderboard({ { name = "Gamma", wins = 1 } }) == false
    and read_file(lbFile) == afterSuccessLb
  io.open = savedOpen
  io.open = function(path, mode, ...)
    if tostring(path):match("leaderboard%.txt%.tmp%-") and mode == "w" then
      return {
        write = function() return true end,
        close = function() return nil, "close failed" end,
      }
    end
    return savedOpen(path, mode, ...)
  end
  local closeFailed = KE.saveLeaderboard({ { name = "Gamma", wins = 1 } }) == false
    and read_file(lbFile) == afterSuccessLb
  io.open = savedOpen
  renameFailNext = true
  local renameFailed = KE.saveLeaderboard({ { name = "Gamma", wins = 1 } }) == false
    and read_file(lbFile) == afterSuccessLb
  local afterFailureSave = KE.saveLeaderboard(loadedLb) == true
  report("leaderboard_atomic_save",
    loadOk and savedOk and writeFailed and closeFailed and renameFailed and afterFailureSave,
    "load=" .. tostring(loadOk) .. " save=" .. tostring(savedOk)
      .. " write=" .. tostring(writeFailed) .. " close=" .. tostring(closeFailed)
      .. " rename=" .. tostring(renameFailed) .. " after=" .. tostring(afterFailureSave))

  -- persistStats failure restores memory and leaves files intact.
  setup_world()
  reset_market()
  KE = ke_module()
  ackPath = KE.files.PLAYER_RESET_ACK_FILE
  lbFile = KE.files.LB_FILE
  uidA, uidB = uid_of(0), uid_of(1)
  os.remove(ackPath)
  st = state_ref()
  st.mission_stats = { [uidA] = rec("RollA", 2), [uidB] = rec("KeepA", 1) }
  st.mission_stats_legacy = { RollA = rec("RollA", 1), KeepA = rec("KeepA", 1) }
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  KE.mission.persistStats()
  write_file(lbFile, "RollA|2|2|2|20.00\nKeepA|1|1|1|90.00\n")
  local rollStatsBefore = read_file(statsFile)
  local rollLbBefore = read_file(lbFile)
  local realPersist = KE.mission.persistStats
  local realSaveLb = KE.saveLeaderboard
  KE.mission.persistStats = function() return false end
  send_reset("reqPfail", uidA, hex_name("RollA"))
  KE.mission.persistStats = realPersist
  local persistFailOk = state_ref().mission_stats[uidA] ~= nil
    and state_ref().mission_stats_legacy["RollA"] ~= nil
    and read_file(statsFile) == rollStatsBefore
    and read_file(lbFile) == rollLbBefore
    and ack_lines(ackPath)[#ack_lines(ackPath)] == "reqPfail|error|0"

  -- saveLeaderboard failure rolls back stats via second persistStats.
  setup_world()
  reset_market()
  KE = ke_module()
  ackPath = KE.files.PLAYER_RESET_ACK_FILE
  lbFile = KE.files.LB_FILE
  uidA = uid_of(0)
  os.remove(ackPath)
  st = state_ref()
  st.mission_stats = { [uidA] = rec("RollB", 2) }
  st.mission_stats_legacy = { RollB = rec("RollB", 1) }
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  KE.mission.persistStats()
  write_file(lbFile, "RollB|2|2|2|20.00\nOtherB|1|1|1|90.00\n")
  local rollBLbBefore = read_file(lbFile)
  local persistCalls = 0
  KE.mission.persistStats = function()
    persistCalls = persistCalls + 1
    return realPersist()
  end
  KE.saveLeaderboard = function() return false end
  send_reset("reqLbfail", uidA, hex_name("RollB"))
  KE.mission.persistStats = realPersist
  KE.saveLeaderboard = realSaveLb
  local lbFailOk = persistCalls == 2
    and state_ref().mission_stats[uidA] ~= nil
    and state_ref().mission_stats_legacy["RollB"] ~= nil
    and read_file(statsFile):find('"uid":"' .. uidA .. '"', 1, true) ~= nil
    and read_file(lbFile) == rollBLbBefore
    and ack_lines(ackPath)[#ack_lines(ackPath)] == "reqLbfail|error|0"

  -- saveLeaderboard failure with failed rollback persist -> partial ack.
  setup_world()
  reset_market()
  KE = ke_module()
  ackPath = KE.files.PLAYER_RESET_ACK_FILE
  lbFile = KE.files.LB_FILE
  uidA = uid_of(0)
  os.remove(ackPath)
  st = state_ref()
  st.mission_stats = { [uidA] = rec("RollC", 2) }
  st.mission_stats_legacy = { RollC = rec("RollC", 1) }
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  KE.mission.persistStats()
  write_file(lbFile, "RollC|2|2|2|20.00\nOtherC|1|1|1|90.00\n")
  local partialCalls = 0
  KE.mission.persistStats = function()
    partialCalls = partialCalls + 1
    if partialCalls >= 2 then return false end
    return realPersist()
  end
  KE.saveLeaderboard = function() return false end
  send_reset("reqPartial", uidA, hex_name("RollC"))
  KE.mission.persistStats = realPersist
  KE.saveLeaderboard = realSaveLb
  local partialOk = partialCalls == 2
    and state_ref().mission_stats[uidA] ~= nil
    and state_ref().mission_stats_legacy["RollC"] ~= nil
    and ack_lines(ackPath)[#ack_lines(ackPath)] == "reqPartial|partial|0"
  report("reset_player_stats_rollback_on_failures",
    persistFailOk and lbFailOk and partialOk,
    "persist=" .. tostring(persistFailOk) .. " lb=" .. tostring(lbFailOk)
      .. " partial=" .. tostring(partialOk))

  -- Ack write failures queue in state and flush on tick.
  setup_world()
  reset_market()
  KE = ke_module()
  ackPath = KE.files.PLAYER_RESET_ACK_FILE
  lbFile = KE.files.LB_FILE
  uidA = uid_of(0)
  os.remove(ackPath)
  st = state_ref()
  st.mission_stats = { [uidA] = rec("PendA", 2) }
  st.mission_stats_legacy = { PendA = rec("PendA", 1) }
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  KE.mission.persistStats()
  write_file(lbFile, "PendA|2|2|2|20.00\nKeepP|1|1|1|90.00\n")
  local realAckFile = KE.mission.writePlayerResetAckFile
  KE.mission.writePlayerResetAckFile = function() return false end
  send_reset("reqPend", uidA, hex_name("PendA"))
  local pendingAfterFail = state_ref().player_reset_pending_acks or {}
  local pendingQueued = #pendingAfterFail == 1
    and pendingAfterFail[1] == "reqPend|ok|3"
    and read_file(ackPath) == ""
    and state_ref().mission_stats[uidA] == nil
    and read_file(lbFile):find("PendA|", 1, true) == nil
  KE.mission.writePlayerResetAckFile = realAckFile
  KE.mission.tick()
  local pendingAfterTick = state_ref().player_reset_pending_acks or {}
  local ackAfterTick = ack_lines(ackPath)
  local pendingOk = pendingQueued and #pendingAfterTick == 0
    and ackAfterTick[#ackAfterTick] == "reqPend|ok|3"
  report("reset_player_stats_pending_ack_retry",
    pendingOk,
    "queued=" .. tostring(pendingQueued) .. " pending=" .. tostring(#pendingAfterTick)
      .. " last=" .. tostring(ackAfterTick[#ackAfterTick]))

  st = state_ref()
  st.mission_stats = {}
  st.mission_stats_legacy = {}
  st.mission_stats_dirty = false
  st.mission_stats_flush_at = 0
  st.player_reset_done = {}
  st.player_reset_done_order = {}
  st.player_reset_pending_acks = {}
  os.remove(statsFile)
  os.remove(lbFile)
  os.remove(ackPath)
end)()

-- =====================================================================
-- 8. SEPARATE PICKUP AND TRANSPORT TIMERS
-- =====================================================================
do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("waiting_pay_per_sec=0\npickup_late_fee=0\nloading_timeout=200\n")
  events = {}
  local acceptTime = os.time()
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { dist = 720, eta = 60 })
  math.random = realR
  advance(25)
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  local arriveM = state_ref().missions[0]
  local transportNotStarted = arriveM ~= nil and arriveM.stage == "loading"
    and arriveM.trip_deadline == nil and arriveM.transport_finished_at == nil
  ke_onMissionDoor(0, "open")
  advance((sp.trip_limit or 120) - 25 + 5)
  ke_onMissionDoor(0, "close")
  local loadedEv = last_event_for(0, "loaded|")
  local loadedParts = split_payload(loadedEv)
  local loadedM = state_ref().missions[0]
  local loadedTime = os.time()
  local fullLimitOk = loadedM ~= nil and loadedM.stage == "to_dropoff"
    and loadedTime > acceptTime + (sp and sp.trip_limit or 0)
    and loadedM.trip_limit == sp.trip_limit
    and loadedM.trip_deadline == loadedTime + sp.trip_limit
    and tonumber(loadedParts[6]) == sp.trip_limit
    and loadedM.transport_finished_at == nil
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  local arrivalTime = os.time()
  local dropM = state_ref().missions[0]
  local arrivalOk = dropM ~= nil and dropM.stage == "unloading"
    and dropM.transport_finished_at == arrivalTime
    and dropM.trip_deadline == loadedTime + sp.trip_limit
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local expectedScore = math.floor((tonumber(dropM and dropM.fare_base) or 0)
    * 1.15 * (KE.const.MISSION_STAR_MULT[5] or 0))
  report("arrival_and_loading_not_in_transport_budget",
    transportNotStarted and fullLimitOk and arrivalOk
      and endEv ~= nil and ep[1] == "end" and ep[6] == "completed"
      and tonumber(ep[2]) == expectedScore and tonumber(ep[3]) == 5
      and ep[7] == "",
    "notStarted=" .. tostring(transportNotStarted) .. " full=" .. tostring(fullLimitOk)
      .. " arrival=" .. tostring(arrivalOk) .. " end=" .. tostring(endEv and endEv.data)
      .. " exp=" .. tostring(expectedScore))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("waiting_pay_per_sec=0\nloading_timeout=45\npickup_late_fee=0\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 100 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local loadedM = state_ref().missions[0]
  local tripDeadline = loadedM and loadedM.trip_deadline
  advance((sp.trip_limit or 200) - 12)
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  local arrivalTime = os.time()
  local dropM = state_ref().missions[0]
  local arrivalOk = dropM ~= nil and dropM.stage == "unloading"
    and dropM.transport_finished_at == arrivalTime
    and tripDeadline - arrivalTime == 12
  ke_onMissionDoor(0, "open")
  advance(30)
  local closeTime = os.time()
  local delayPastDeadline = closeTime > tripDeadline
    and closeTime <= (tonumber(dropM and dropM.load_deadline) or 0)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local factor = 1 + math.min(0.15, (12 / sp.trip_limit) * 0.3)
  local expectedScore = math.floor((tonumber(dropM and dropM.fare_base) or 0)
    * factor * (KE.const.MISSION_STAR_MULT[5] or 0))
  report("unloading_time_not_in_transport_time",
    arrivalOk and delayPastDeadline and endEv ~= nil and ep[1] == "end"
      and ep[6] == "completed" and tonumber(ep[3]) == 5
      and tonumber(ep[2]) == expectedScore and ep[7] == "",
    "arrival=" .. tostring(arrivalOk) .. " past=" .. tostring(delayPastDeadline)
      .. " end=" .. tostring(endEv and endEv.data) .. " exp=" .. tostring(expectedScore))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("waiting_pay_per_sec=0\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 60 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  advance((sp.trip_limit or 120) + 10)
  events = {}
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  local arrivalTime = os.time()
  local dropM = state_ref().missions[0]
  local arrivalOk = dropM ~= nil and dropM.stage == "unloading"
    and dropM.transport_finished_at == arrivalTime
    and arrivalTime - (tonumber(dropM.trip_deadline) or 0) == 10
  local arrivalStateEv = last_event_for(0, "state|")
  local asp = split_payload(arrivalStateEv)
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local expectedScore = math.floor((tonumber(dropM and dropM.fare_base) or 0)
    * 0.9 * (KE.const.MISSION_STAR_MULT[4] or 0))
  local statePreviewOk = arrivalStateEv ~= nil and asp[1] == "state"
    and tonumber(asp[2]) == 4 and tonumber(asp[3]) == expectedScore
    and endEv ~= nil and tonumber(ep[3]) == tonumber(asp[2])
    and tonumber(ep[2]) == tonumber(asp[3])
  report("late_transport_penalises_on_arrival",
    arrivalOk and statePreviewOk and endEv ~= nil and ep[1] == "end"
      and ep[6] == "completed" and tonumber(ep[3]) == 4
      and tonumber(ep[2]) == expectedScore and ep[7] == "",
    "arrival=" .. tostring(arrivalOk) .. " state=" .. tostring(arrivalStateEv and arrivalStateEv.data)
      .. " end=" .. tostring(endEv and endEv.data) .. " exp=" .. tostring(expectedScore))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("multi_stop_enabled=1\nmulti_stop_chance=50\nevents_enabled=0\nwaiting_pay_per_sec=0\nloading_timeout=45\n")
  events = {}
  local mapKey = KE.mission.currentMapKey()
  local r1 = KE.mission.addRoute({
    pickup = { x = 100, y = 200, z = 5 }, pickup_label = "P1",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
    distance = 1200, eta = 100, map_key = mapKey,
  })
  KE.mission.addRoute({
    pickup = { x = 500, y = 200, z = 5 }, pickup_label = "ViaP",
    dropoff = { x = 700, y = 200, z = 5 }, destination = "D1",
    distance = 200, eta = 60, map_key = mapKey,
  })
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  local o1 = KE.mission.makeOrder(r1, "taxi", mapKey)
  ke_onMissionStart(0, "taxi|150|covet")
  KE.mission.refreshOffers(0, state_ref().missions[0])
  ke_onMissionAccept(0, tostring(o1.id))
  local sp = parse_start(last_event_for(0, "start|"))
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local qp = split_payload(last_event_for(0, "route_query|"))
  math.random = realR
  if qp[2] ~= nil then
    ke_onMissionRouteQuery(0, tostring(qp[2]) .. "|3000|1800|1")
  end
  local loadedM = state_ref().missions[0]
  local tripDeadlineBefore = loadedM and loadedM.trip_deadline
  local tripLimitBefore = loadedM and loadedM.trip_limit
  local loadedOk = loadedM ~= nil and loadedM.stage == "to_dropoff"
    and type(loadedM.legs) == "table" and #loadedM.legs == 2
    and loadedM.leg_index == 1 and loadedM.transport_finished_at == nil
  advance(5)
  set_vehicle(0, 500, 200, 5)
  ke_onMissionArrive(0, "500.0|200.0|5.0")
  local viaM = state_ref().missions[0]
  local viaOk = viaM ~= nil and viaM.stage == "unloading" and viaM.leg_index == 1
    and viaM.transport_finished_at == nil
    and viaM.trip_deadline == tripDeadlineBefore and viaM.trip_limit == tripLimitBefore
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local afterLeg = state_ref().missions[0]
  local legOk = afterLeg ~= nil and afterLeg.stage == "to_dropoff"
    and afterLeg.leg_index == 2 and afterLeg.transport_finished_at == nil
    and afterLeg.trip_deadline == tripDeadlineBefore and afterLeg.trip_limit == tripLimitBefore
  local finalArriveTime = (tonumber(tripDeadlineBefore) or 0) - 10
  advance(finalArriveTime - os.time())
  set_vehicle(0, 700, 200, 5)
  ke_onMissionArrive(0, "700.0|200.0|5.0")
  local finalM = state_ref().missions[0]
  local finalOk = finalM ~= nil and finalM.stage == "unloading" and finalM.leg_index == 2
    and finalM.transport_finished_at == finalArriveTime
    and finalM.trip_deadline == tripDeadlineBefore
  ke_onMissionDoor(0, "open")
  advance(25)
  local closeTime = os.time()
  local closePastOk = closeTime > tripDeadlineBefore
    and closeTime <= (tonumber(finalM and finalM.load_deadline) or 0)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local factor = 1 + math.min(0.15, (10 / (tripLimitBefore or 1)) * 0.3)
  local expectedScore = math.floor((tonumber(finalM and finalM.fare_base) or 0)
    * factor * (KE.const.MISSION_STAR_MULT[5] or 0))
  report("multi_stop_transport_timer_fixed_on_final_arrival",
    loadedOk and viaOk and legOk and finalOk and closePastOk
      and endEv ~= nil and ep[1] == "end" and ep[6] == "completed"
      and tonumber(ep[3]) == 5 and tonumber(ep[2]) == expectedScore and ep[7] == "",
    "loaded=" .. tostring(loadedOk) .. " via=" .. tostring(viaOk)
      .. " leg=" .. tostring(legOk) .. " final=" .. tostring(finalOk)
      .. " past=" .. tostring(closePastOk) .. " end=" .. tostring(endEv and endEv.data)
      .. " exp=" .. tostring(expectedScore))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("pickup_grace=30\npickup_late_fee=15\nwaiting_pay_per_sec=0\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 60 })
  math.random = realR
  advance(31)
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  local pickupM = state_ref().missions[0]
  local lateFeeOk = pickupM ~= nil and pickupM.stage == "loading"
    and pickupM.fare_base == math.max(1, math.floor(sp.fare * (100 - 15) / 100 + 0.5))
    and type(pickupM.penalties) == "table" and pickupM.penalties[1] == "late_pickup:15%"
    and pickupM.trip_deadline == nil
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  local dropM = state_ref().missions[0]
  local arrivalOk = dropM ~= nil and dropM.stage == "unloading"
    and dropM.transport_finished_at == os.time()
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local expectedScore = math.floor((tonumber(dropM and dropM.fare_base) or 0)
    * 1.15 * (KE.const.MISSION_STAR_MULT[5] or 0))
  report("late_pickup_does_not_change_transport_time_factor",
    lateFeeOk and arrivalOk and endEv ~= nil and ep[1] == "end"
      and ep[6] == "completed" and tonumber(ep[3]) == 5
      and tonumber(ep[2]) == expectedScore and ep[7] == "late_pickup:15%",
    "lateFee=" .. tostring(lateFeeOk) .. " arrival=" .. tostring(arrivalOk)
      .. " end=" .. tostring(endEv and endEv.data) .. " exp=" .. tostring(expectedScore))
  os.remove(configPath)
  KE.mission.loadConfig()
end

do
  setup_world()
  reset_market()
  local KE = ke_module()
  state_ref().mission_stats = {}; state_ref().mission_stats_legacy = {}
  write_mission_config("pickup_grace=30\npickup_late_fee=15\nwaiting_pay_per_sec=0\n")
  events = {}
  local realR = math.random
  math.random = function(a) if a then return a end return 0.5 end
  local sp = start_and_accept(0, "taxi", 150, "covet", { eta = 60 })
  math.random = realR
  set_vehicle(0, sp.px, sp.py, sp.pz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.px, sp.py, sp.pz))
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  advance((sp.trip_limit or 120) + 10)
  set_vehicle(0, sp.dx, sp.dy, sp.dz)
  ke_onMissionArrive(0, string.format("%.1f|%.1f|%.1f", sp.dx, sp.dy, sp.dz))
  local dropM = state_ref().missions[0]
  local arrivalOk = dropM ~= nil and dropM.stage == "unloading"
    and dropM.transport_finished_at == os.time()
  ke_onMissionDoor(0, "open")
  advance(1)
  ke_onMissionDoor(0, "close")
  local endEv = last_event_for(0, "end|")
  local ep = split_payload(endEv)
  local expectedScore = math.floor(sp.fare * 0.9 * (KE.const.MISSION_STAR_MULT[4] or 0))
  report("late_transport_does_not_add_late_pickup",
    arrivalOk and dropM ~= nil and dropM.fare_base == sp.fare
      and type(dropM.penalties) == "table" and #dropM.penalties == 0
      and endEv ~= nil and ep[1] == "end" and ep[6] == "completed"
      and tonumber(ep[3]) == 4 and tonumber(ep[2]) == expectedScore and ep[7] == "",
    "arrival=" .. tostring(arrivalOk) .. " fare=" .. tostring(dropM and dropM.fare_base)
      .. " end=" .. tostring(endEv and endEv.data) .. " exp=" .. tostring(expectedScore))
  os.remove(configPath)
  KE.mission.loadConfig()
end

-- Route search id: stale ids and post-id legacy responses are ignored.
do
  setup_world()
  reset_market()
  events = {}
  sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local st = state_ref()
  local m = st.missions[0]
  local rid1 = m and m.route_search_id
  local req1 = split_payload(last_event_for(0, "request_route|"))
  local startIdOk = rid1 ~= nil and rid1 ~= "" and req1[7] == rid1
    and m.route_protocol_seen == false
  contribute_route(0, 100, 200, 5, 700, 200, 5, 1200, 90, "P1", "D1")
  local legacyAccepted = m.routes_accepted == 1 and m.route_protocol_seen == false
  ke_onMissionRoute(0, "150|200|5|P2|800|200|5|D2|1300|95|" .. tostring(rid1))
  local idAccepted = m.routes_accepted == 2 and m.route_protocol_seen == true
  local routesAfterId = 0
  for _ in pairs(st.mission_routes or {}) do routesAfterId = routesAfterId + 1 end
  advance(1)
  ke_onMissionRoute(0, "200|200|5|P3|900|200|5|D3|1400|100")
  local routesAfterLegacy = 0
  for _ in pairs(st.mission_routes or {}) do routesAfterLegacy = routesAfterLegacy + 1 end
  local legacyAfterSeenIgnored = m.routes_accepted == 2
    and routesAfterLegacy == routesAfterId
  events = {}
  ke_onMissionStart(0, "delivery|150|pickup")
  local dm = st.missions[0]
  local rid2 = dm and dm.route_search_id
  local req2 = split_payload(last_event_for(0, "request_route|"))
  local switchIdOk = dm ~= nil and dm.format == "delivery"
    and rid2 ~= nil and rid2 ~= "" and rid2 ~= rid1
    and req2[7] == rid2 and dm.route_protocol_seen == false
  ke_onMissionRoute(0, "250|200|5|P4|1000|200|5|D4|1500|110|" .. tostring(rid1))
  local routesAfterStale = 0
  for _ in pairs(st.mission_routes or {}) do routesAfterStale = routesAfterStale + 1 end
  local staleIgnored = dm.routes_accepted == 0
    and routesAfterStale == routesAfterLegacy
  contribute_route(0, 300, 200, 5, 1100, 200, 5, 1600, 120, "P5", "D5")
  local newLegacyAccepted = dm.routes_accepted == 1 and dm.route_protocol_seen == false
  ke_onMissionRoute(0, "350|200|5|P6|1200|200|5|D6|1700|130|" .. tostring(rid2))
  local newIdAccepted = dm.routes_accepted == 2 and dm.route_protocol_seen == true
  advance(1)
  ke_onMissionRoute(0, "400|200|5|P7|1300|200|5|D7|1800|140")
  local postIgnored = dm.routes_accepted == 2
  report("mission_route_search_id_ignores_stale_and_post_id_legacy",
    startIdOk and legacyAccepted and idAccepted and legacyAfterSeenIgnored
      and switchIdOk and staleIgnored and newLegacyAccepted
      and newIdAccepted and postIgnored,
    "start=" .. tostring(startIdOk) .. " legacy=" .. tostring(legacyAccepted)
      .. " id=" .. tostring(idAccepted) .. " legacyAfter=" .. tostring(legacyAfterSeenIgnored)
      .. " switch=" .. tostring(switchIdOk) .. " stale=" .. tostring(staleIgnored)
      .. " newLegacy=" .. tostring(newLegacyAccepted)
      .. " newId=" .. tostring(newIdAccepted) .. " post=" .. tostring(postIgnored))
  ke_onMissionAbandon(0, "")
end

-- Route quota and payload length are checked before parsing and token spend.
do
  setup_world()
  reset_market()
  events = {}
  sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local st = state_ref()
  local m = st.missions[0]
  events = {}
  local longPayload = string.rep("x", 1100)
  ke_onMissionRoute(0, longPayload)
  local longIgnored = #events == 0 and m.routes_accepted == 0
    and st.mission_route_tokens[0] == nil
  local countAfterLong = 0
  for _ in pairs(st.mission_routes or {}) do countAfterLong = countAfterLong + 1 end
  contribute_route(0, 100, 200, 5, 700, 200, 5, 1200, 90, "P1", "D1")
  contribute_route(0, 150, 200, 5, 800, 200, 5, 1200, 90, "P2", "D2")
  contribute_route(0, 200, 200, 5, 900, 200, 5, 1200, 90, "P3", "D3")
  local tokensBefore = st.mission_route_tokens[0] and tonumber(st.mission_route_tokens[0].tokens) or -1
  local routesBefore = 0
  for _ in pairs(st.mission_routes or {}) do routesBefore = routesBefore + 1 end
  local eventsBefore = #mission_events()
  ke_onMissionRoute(0, "250|200|5|P4|1000|200|5|D4|1300|95")
  local routesAfter = 0
  for _ in pairs(st.mission_routes or {}) do routesAfter = routesAfter + 1 end
  local tokensAfter = st.mission_route_tokens[0] and tonumber(st.mission_route_tokens[0].tokens) or -1
  local quotaOk = countAfterLong == 0 and m.routes_accepted == 3
    and routesBefore == 3 and routesAfter == 3
    and tokensBefore == 6 and tokensAfter == 6
    and #mission_events() == eventsBefore
  report("mission_route_quota_and_length_before_token",
    longIgnored and quotaOk,
    "long=" .. tostring(longIgnored) .. " quota=" .. tostring(quotaOk)
      .. " accepted=" .. tostring(m.routes_accepted)
      .. " routes=" .. tostring(routesBefore) .. "->" .. tostring(routesAfter)
      .. " tokens=" .. tostring(tokensBefore) .. "->" .. tostring(tokensAfter))
  ke_onMissionAbandon(0, "")
end

-- Canonical route ETA depends only on distance (12 m/s, clamped 10..1800).
do
  local KE = ke_module()
  setup_world()
  reset_market()
  os.remove(configPath)
  KE.mission.loadConfig()
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0.5 end
  events = {}; sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 1100, 200, 5, 5000, 900, "P5", "D5")
  local op = parse_offer_list(last_event_for(0, "offers|"))
  local offer = op.offers[1]
  local route = nil
  for _, r in pairs(state_ref().mission_routes or {}) do
    if math.abs((tonumber(r.distance) or 0) - 5000) < 0.01 then route = r end
  end
  local sp = accept_first(0)
  math.random = realR
  local m = state_ref().missions[0]
  local clientOk = route ~= nil and route.eta == 417
    and offer ~= nil and offer.distance == 5000 and offer.eta == 417
    and sp ~= nil and sp.distance == 5000 and sp.eta == 417 and sp.trip_limit == 834
    and m ~= nil and m.distance == 5000 and m.eta == 417 and m.trip_limit == 834

  setup_world()
  reset_market()
  events = {}; sent = {}
  local mapKey = KE.mission.currentMapKey()
  write_file(runtime .. "mission_routes.txt", string.format(
    "77|100|200|5|OldPickup|1500|200|5|OldDrop|5000|900|1|1000|%s\n", mapKey))
  KE.mission.loadRoutes()
  local oldRoute = state_ref().mission_routes[77]
  math.random = function(a, b) if a then return a end return 0.5 end
  local oldOrder = oldRoute and KE.mission.makeOrder(oldRoute, "taxi", mapKey)
  math.random = realR
  local oldM = oldOrder and KE.mission.beginOrder(0,
    { format = "taxi", tariff = "comfort", penalties = {} }, oldOrder, os.time())
  local oldOk = oldRoute ~= nil and oldRoute.distance == 5000 and oldRoute.eta == 417
    and oldOrder ~= nil and oldOrder.distance == 5000 and oldOrder.eta == 417
    and oldM ~= nil and oldM.eta == 417 and oldM.trip_limit == 834
  os.remove(runtime .. "mission_routes.txt")
  KE.mission.loadRoutes()
  report("route_eta_canonical_from_distance", clientOk and oldOk,
    "client=" .. tostring(clientOk) .. " routeEta=" .. tostring(route and route.eta)
      .. " offerEta=" .. tostring(offer and offer.eta)
      .. " startEta=" .. tostring(sp and sp.eta) .. " trip=" .. tostring(sp and sp.trip_limit)
      .. " old=" .. tostring(oldOk) .. " oldEta=" .. tostring(oldRoute and oldRoute.eta)
      .. " oldTrip=" .. tostring(oldM and oldM.trip_limit))
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  os.remove(configPath)
  KE.mission.loadConfig()
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0 end
  events = {}; sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 1100, 200, 5, 5000, 900, "P", "D")
  local urgentSp = accept_first(0)
  math.random = realR
  local urgentOk = urgentSp ~= nil and urgentSp.urgent == true
    and urgentSp.eta == 417 and urgentSp.trip_limit == 668

  write_mission_config("trip_extra_time=60\n")
  KE.mission.loadConfig()
  setup_world()
  reset_market()
  events = {}; sent = {}
  math.random = function(a, b) if a then return a end return 0.5 end
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 1100, 200, 5, 5000, 900, "P", "D")
  local extraSp = accept_first(0)
  math.random = realR
  local extraOk = extraSp ~= nil and extraSp.urgent == false
    and extraSp.eta == 417 and extraSp.trip_limit == 894
  os.remove(configPath)
  KE.mission.loadConfig()
  report("route_eta_canonical_urgent_and_trip_extra", urgentOk and extraOk,
    "urgent=" .. tostring(urgentOk) .. " eta=" .. tostring(urgentSp and urgentSp.eta)
      .. " trip=" .. tostring(urgentSp and urgentSp.trip_limit)
      .. " extra=" .. tostring(extraOk) .. " extraTrip=" .. tostring(extraSp and extraSp.trip_limit))
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  os.remove(configPath)
  KE.mission.loadConfig()
  local directOk = KE.mission.routeEtaFor(50) == 10
    and KE.mission.routeEtaFor(5000) == 417
    and KE.mission.routeEtaFor(15000) == 1250
    and KE.mission.clampRouteEta(900, 50) == 10
    and KE.mission.clampRouteEta(1, 5000) == 417
    and KE.mission.clampRouteEta(900, 15000) == 1250
  local realR = math.random
  math.random = function(a, b) if a then return a end return 0.5 end
  events = {}; sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  contribute_route(0, 100, 200, 5, 150, 200, 5, 50, 900, "MinP", "MinD")
  contribute_route(0, 100, 200, 5, 1600, 200, 5, 15000, 900, "MaxP", "MaxD")
  math.random = realR
  local minRoute, maxRoute = nil, nil
  for _, r in pairs(state_ref().mission_routes or {}) do
    if r.pickup_label == "MinP" then minRoute = r end
    if r.pickup_label == "MaxP" then maxRoute = r end
  end
  local routeOk = minRoute ~= nil and minRoute.distance == 50 and minRoute.eta == 10
    and maxRoute ~= nil and maxRoute.distance == 15000 and maxRoute.eta == 1250
  report("route_eta_min_max_clamp", directOk and routeOk,
    "direct=" .. tostring(directOk)
      .. " min=" .. tostring(minRoute and minRoute.distance) .. "/" .. tostring(minRoute and minRoute.eta)
      .. " max=" .. tostring(maxRoute and maxRoute.distance) .. "/" .. tostring(maxRoute and maxRoute.eta))
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  os.remove(configPath)
  KE.mission.loadConfig()
  events = {}; sent = {}
  ke_onMissionStart(0, "taxi|150|covet")
  local stClient = state_ref()
  local rid = stClient.missions[0] and stClient.missions[0].route_search_id or ""
  ke_onMissionRoute(0, "100|200|5|BadEta|1100|200|5|D1|2400|bad|" .. tostring(rid))
  ke_onMissionRoute(0, "100|200|5|HugeEta|1400|200|5|D2|3000|999999|" .. tostring(rid))
  ke_onMissionRoute(0, "100|200|5|EmptyEta|1700|200|5|D3|3600||" .. tostring(rid))
  local clientRoutes = {}
  for _, r in pairs(stClient.mission_routes or {}) do
    if r.pickup_label == "BadEta" or r.pickup_label == "HugeEta" or r.pickup_label == "EmptyEta" then
      clientRoutes[r.pickup_label] = r
    end
  end
  local accepted = stClient.missions[0] and stClient.missions[0].routes_accepted or 0
  local clientOk = accepted == 3
    and clientRoutes.BadEta ~= nil and clientRoutes.BadEta.distance == 2400
    and clientRoutes.BadEta.eta == 200
    and clientRoutes.HugeEta ~= nil and clientRoutes.HugeEta.distance == 3000
    and clientRoutes.HugeEta.eta == 250
    and clientRoutes.EmptyEta ~= nil and clientRoutes.EmptyEta.distance == 3600
    and clientRoutes.EmptyEta.eta == 300

  setup_world()
  reset_market()
  events = {}; sent = {}
  local mapKey = KE.mission.currentMapKey()
  write_file(runtime .. "mission_routes.txt", table.concat({
    string.format("201|100|200|5|FileBad|1500|200|5|FB|2400|bad|1|1000|%s", mapKey),
    string.format("202|100|250|5|FileHuge|1600|250|5|FH|3000|999999|1|1000|%s", mapKey),
    string.format("203|100|300|5|FileEmpty|1700|300|5|FE|3600||1|1000|%s", mapKey),
  }, "\n") .. "\n")
  KE.mission.loadRoutes()
  local rBad = state_ref().mission_routes[201]
  local rHuge = state_ref().mission_routes[202]
  local rEmpty = state_ref().mission_routes[203]
  local fileOk = rBad ~= nil and rBad.distance == 2400 and rBad.eta == 200
    and rHuge ~= nil and rHuge.distance == 3000 and rHuge.eta == 250
    and rEmpty ~= nil and rEmpty.distance == 3600 and rEmpty.eta == 300
  os.remove(runtime .. "mission_routes.txt")
  KE.mission.loadRoutes()
  report("route_eta_invalid_input_accepted", clientOk and fileOk,
    "client=" .. tostring(clientOk) .. " accepted=" .. tostring(accepted)
      .. " bad=" .. tostring(clientRoutes.BadEta and clientRoutes.BadEta.eta)
      .. " huge=" .. tostring(clientRoutes.HugeEta and clientRoutes.HugeEta.eta)
      .. " empty=" .. tostring(clientRoutes.EmptyEta and clientRoutes.EmptyEta.eta)
      .. " file=" .. tostring(fileOk)
      .. " fileEta=" .. tostring(rBad and rBad.eta) .. "/" .. tostring(rHuge and rHuge.eta)
      .. "/" .. tostring(rEmpty and rEmpty.eta))
end

do
  local KE = ke_module()
  setup_world()
  reset_market()
  os.remove(configPath)
  KE.mission.loadConfig()
  events = {}; sent = {}
  local m = {
    format = "taxi", tariff = "comfort", urgent = false, distance = 5000, eta = 417,
    fare_base = 1000, penalties = {},
  }
  local retargetOk = KE.mission.applyAddressChange(0, m, {
    dropoff = { x = 2000, y = 200, z = 5 }, destination = "NewDrop", straight = 1000,
  }, 3000, os.time())
  local rp = split_payload(last_event_for(0, "retarget|"))
  local afterRetarget = retargetOk and m.distance == 3000 and m.eta == 250
    and m.trip_limit == 500 and rp[1] == "retarget" and tonumber(rp[7]) == 500
  local multiOk = KE.mission.applyMultiStop(m, {
    x = 1000, y = 200, z = 5, label = "Via", path = 4800,
  }, 4800, os.time())
  local multiPass = multiOk and m.distance == 4800 and m.eta == 400
    and m.trip_limit == 800 and type(m.legs) == "table" and #m.legs == 2
    and m.legs[1].label == "Via" and m.leg_index == 1
  report("route_eta_retarget_multistop_canonical", afterRetarget and multiPass,
    "retarget=" .. tostring(afterRetarget) .. " eta=" .. tostring(m.eta)
      .. " dist=" .. tostring(m.distance) .. " trip=" .. tostring(m.trip_limit)
      .. " multi=" .. tostring(multiPass) .. " rp=" .. table.concat(rp, ","))
end

-- Restore clean defaults for the module-flag section below.
setup_world()
clear_player_identifiers(0); clear_player_identifiers(1)
set_identifiers_error(false)
do
  local KE = ke_module()
  KE.rt.playerUids = {}
  local st = state_ref()
  st.participants = {}
  st.race_logged_active = false
end
os.remove(statsFile)

-- Module flag gates every handler and tick.
local settingsPath = pluginDir .. "settings.txt"
wf = io.open(settingsPath, "w")
if wf then
  wf:write("language=en\nrace_format=sprint\npowerup_mode=off\nmissions_enabled=0\n")
  wf:close()
end
ke_onInit()
events = {}
sent = {}
set_vehicle(0, 100, 200, 5)
ke_onMissionStart(0, "taxi|150|covet")
report("missions_enabled_setting_does_not_block_start",
  #mission_events() == 1 and last_event_for(0, "request_route|") ~= nil,
  "events=" .. #mission_events())
ke_onMissionAbandon(0, "")

local modulesPath = pluginDir .. "modules.runtime"
wf = io.open(modulesPath, "w")
if wf then wf:write("missions=0\nhud=1\ntime=1\n"); wf:close() end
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
local handlerChecks = {
  { name = "start", run = function() ke_onMissionStart(0, "taxi|150|covet") end },
  { name = "route", run = function() ke_onMissionRoute(0, "150|200|5|P|750|200|5|D|1200|100") end },
  { name = "point", run = function() ke_onMissionPoint(0, "150|200|5") end },
  { name = "accept", run = function() ke_onMissionAccept(0, "1") end },
  { name = "arrive", run = function() set_vehicle(0, 150, 200, 5); ke_onMissionArrive(0, "150|200|5") end },
  { name = "door", run = function() ke_onMissionDoor(0, "open"); advance(2); ke_onMissionDoor(0, "close") end },
  { name = "damage", run = function() ke_onMissionDamage(0, "60") end },
  { name = "abandon", run = function() ke_onMissionAbandon(0, "") end },
  { name = "profile_request", run = function() ke_onMissionProfileRequest(0, "") end },
}
local handlersOk, handlersDetail = true, ""
for _, check in ipairs(handlerChecks) do
  events = {}
  sent = {}
  check.run()
  if mission_event_count() ~= 0 or #sent ~= 0 then
    handlersOk = false
    handlersDetail = check.name .. " events=" .. mission_event_count() .. " chat=" .. #sent
    break
  end
end
report("missions_module_flag_blocks_all_handlers", handlersOk, handlersDetail)

local flagState = nil
for i = 1, 64 do
  local key, value = debug.getupvalue(ke_onMissionStart, i)
  if not key then break end
  if key == "state" then flagState = value end
end
local statsBeforeTick = read_file(statsFile)
local tickOk, tickDetail = flagState ~= nil, ""
if flagState then
  flagState.missions[0] = {
    format = "taxi", tariff = "econom", stage = "browsing", origin = { x = 100, y = 200, z = 5 },
    started_at = os.time(), stars = 5, damage_pct = 0, distance = 0, offers = {}, seen_orders = {},
  }
  events = {}
  sent = {}
  advance(1300)
  ke_onTick()
  local stillActive = flagState.missions[0] ~= nil
  local statsAfterTick = read_file(statsFile)
  tickOk = mission_event_count() == 0 and #sent == 0 and stillActive
    and statsAfterTick == statsBeforeTick
  tickDetail = "events=" .. mission_event_count() .. " active=" .. tostring(stillActive)
    .. " stats_same=" .. tostring(statsAfterTick == statsBeforeTick)
end
report("missions_module_flag_blocks_tick", tickOk, tickDetail)

results_text = table.concat(lines, "\n")
results_fail = failures
