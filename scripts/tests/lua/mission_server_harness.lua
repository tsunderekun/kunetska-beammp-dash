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
    return { beammp = "111111", ip = "10.0.0." .. tostring(pid) }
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
  while base + 13 <= #p do
    out.offers[#out.offers + 1] = {
      id = p[base], passenger = p[base + 1], pickup_label = p[base + 2],
      destination = p[base + 3], px = tonumber(p[base + 4]) or 0,
      py = tonumber(p[base + 5]) or 0, pz = tonumber(p[base + 6]) or 0,
      dx = tonumber(p[base + 7]) or 0, dy = tonumber(p[base + 8]) or 0,
      dz = tonumber(p[base + 9]) or 0, distance = tonumber(p[base + 10]) or 0,
      eta = tonumber(p[base + 11]) or 0, fare = tonumber(p[base + 12]) or 0,
      urgent = p[base + 13] == "1",
    }
    base = base + 14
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

-- Duplicate start is rejected.
local beforeDup = #events
ke_onMissionStart(0, "taxi|150|covet")
report("duplicate_start_rejected", #events == beforeDup,
  "events=" .. #events .. " before=" .. beforeDup)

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
advance(6)
ke_onTick()
local threeOffers = #parse_offer_list(last_event_for(0, "offers|")).offers
advance(6)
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
    and m0 ~= nil and m0.stage == "to_pickup" and m0.wait_deadline ~= nil
    and m0.fare_base == sp.fare,
  sp and ("start=" .. tostring(sp.raw and sp.raw[1]) .. " fare=" .. tostring(sp.fare)))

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
report("urgent_order_badge_coefficient_and_shorter_timers",
  urgentOffer ~= nil and urgentOffer.urgent and urgentStart ~= nil and urgentStart.urgent
    and urgentStart.fare == urgentExpectedFare
    and urgentStart.wait_limit <= math.ceil(math.max(30, 50) * 0.65)
    and urgentStart.trip_limit <= math.ceil(100 * 0.7),
  urgentStart and ("fare=" .. tostring(urgentStart.fare) .. " exp=" .. tostring(urgentExpectedFare)
    .. " wait=" .. tostring(urgentStart.wait_limit) .. " trip=" .. tostring(urgentStart.trip_limit)))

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
    and tripM ~= nil and tripM.stage == "to_dropoff" and tripM.trip_deadline ~= nil,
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
    and tonumber(fastParts[3]) == 5 and fastParts[6] == "completed",
  tostring(fastEnd and fastEnd.data))

-- Slow trip: lateness reduces score and satisfaction rating.
events = {}
local slowStart = start_and_accept(1, "taxi", 150, "covet", { eta = 60, px = 300, py = 400, dx = 900, dy = 400 })
local slowEnd = drive_accepted_to_end(1, slowStart, function() end, function()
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

-- Damage/harsh stars and taxi passenger-leaves threshold.
setup_world()
reset_market()
events = {}
local taxiDmgStart = start_and_accept(0, "taxi", 150, "covet", { eta = 300 })
ke_onMissionDamage(0, "4") -- stars 5 -> 4
local dmgEnd = drive_accepted_to_end(0, taxiDmgStart)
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

setup_world()
reset_market()
events = {}
ke_onMissionStart(0, "taxi|150|pickup")
local taxiRejectChat = false
for _, msg in ipairs(sent) do
  if tostring(msg):find("vehicle class is not allowed for taxi", 1, true) then taxiRejectChat = true end
end
report("taxi_wrong_class_rejected", #mission_events() == 0 and taxiRejectChat,
  "events=" .. #mission_events() .. " chat=" .. tostring(taxiRejectChat))

events = {}
sent = {}
ke_onMissionStart(1, "delivery|400|covet")
local deliveryRejectChat = false
for _, msg in ipairs(sent) do
  if tostring(msg):find("vehicle class is not allowed for delivery", 1, true) then deliveryRejectChat = true end
end
report("delivery_wrong_class_rejected", #mission_events() == 0 and deliveryRejectChat,
  "events=" .. #mission_events() .. " chat=" .. tostring(deliveryRejectChat))

events = {}
sent = {}
ke_onMissionStart(0, "taxi|150|unknownmodel")
local unknownRejected = #mission_events() == 0
events = {}
sent = {}
ke_onMissionStart(0, "taxi|150|")
local emptyModelRejected = #mission_events() == 0
report("strict_class_list_rejects_unknown_and_empty_model",
  unknownRejected and emptyModelRejected,
  "unknown=" .. tostring(unknownRejected) .. " empty=" .. tostring(emptyModelRejected))

write_mission_config("taxi_classes=passenger\ndelivery_classes=pickup_van\n"
  .. "offer_timeout=10\nactive_timeout=60\nclass_override=modvan|pickup_van\n")
events = {}
set_vehicle(1, 300, 400, 5)
ke_onMissionStart(1, "delivery|400|modvan")
local overrideDeliveryOk = last_event_for(1, "request_route|") ~= nil
ke_onMissionAbandon(1, "")
local beforeOverrideTaxi = #mission_events()
ke_onMissionStart(1, "taxi|150|modvan")
local overrideTaxiRejected = #mission_events() == beforeOverrideTaxi

write_mission_config("taxi_classes=passenger,pickup_van\ndelivery_classes=pickup_van\n"
  .. "offer_timeout=10\nactive_timeout=60\nclass_override=modvan|pickup_van\n")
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
  and tostring(shortActiveEnd.data):find("|timeout$") ~= nil
report("mission_config_classes_overrides_and_timeouts",
  overrideDeliveryOk and overrideTaxiRejected and customTaxiOk and shortOfferTimeout and shortActiveOk,
  "delivery=" .. tostring(overrideDeliveryOk) .. " taxiReject=" .. tostring(overrideTaxiRejected)
    .. " customTaxi=" .. tostring(customTaxiOk) .. " offerTO=" .. tostring(shortOfferTimeout)
    .. " activeTO=" .. tostring(shortActiveOk))
os.remove(configPath)
events = {}
reset_market()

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
  cancelEnd ~= nil and tostring(cancelEnd.data):find("|abandoned$") ~= nil
    and profAfterAbandon.total == profBeforeAbandon.total + 1
    and profAfterAbandon.failures == profBeforeAbandon.failures + 1,
  "end=" .. tostring(cancelEnd and cancelEnd.data)
    .. " total=" .. tostring(profBeforeAbandon.total) .. "->" .. tostring(profAfterAbandon.total))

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
  .. '{"name":"Driver0","total":7,"score":777,"stars_sum":28,"best_streak":3,"streak":1,"failures":2,"tariff":"business"}\n'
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
-- 4. AUDIT: map-bound routes and clamping, stale accept, state event,
--    race cancel, late arrival, strict classes, per-route market cap
-- =====================================================================
do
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
  local clampOk = routeA ~= nil
    and routeA.distance >= straightA and routeA.distance <= straightA * 2.5 + 1
    and routeA.eta <= 1800 and routeA.eta >= math.ceil(routeA.distance / 40)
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
  advance(2)
  ke_onMissionDamage(0, "5")
  local stateEv = last_event_for(0, "state|")
  local stParts = split_payload(stateEv)
  local stM = state_ref().missions[0]
  report("damage_sends_state_event",
    stateStart ~= nil and stateEv ~= nil and stParts[1] == "state"
      and stParts[2] == "4" and tonumber(stParts[3]) > 0
      and stM ~= nil and stM.score == tonumber(stParts[3])
      and stParts[4] == "5",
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
