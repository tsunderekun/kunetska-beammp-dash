-- Loads the real server plugin with a mock BeamMP API and exercises the solo
-- mission lifecycle: start, three client point picks/offers, offer selection,
-- arrive, door open/close, damage and scoring.
-- Run from a temporary directory with
-- Resources/Server/KunetskaEvents/{main.lua,admins.txt,active_pool.txt,
-- settings.txt} and a writable runtime/ directory.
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
    if vehicles[pid] then return { [1] = "vehicle" } end
    return {}
  end,
  GetPositionRaw = function(pid)
    if not vehicles[pid] then return nil end
    local v = vehicles[pid]
    return { pos = { x = v.x, y = v.y, z = v.z }, vel = { x = 0, y = 0, z = 0 } }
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

local function mission_events()
  local out = {}
  for _, ev in ipairs(events) do
    if ev.event == "ke_mission" then out[#out + 1] = tostring(ev.data or "") end
  end
  return out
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
  return split_payload(last_mission_event())
end

-- Play a whole mission from start to end. The optional callback runs right
-- after the offer is accepted (stage to_pickup) to inject damage.
local function drive_to_end(pid, format, hp, model, pickup, dropoff, afterAccept)
  set_vehicle(pid, pickup[1], pickup[2], pickup[3])
  local startPayload = format .. "|" .. tostring(hp)
  if model then startPayload = startPayload .. "|" .. model end
  ke_onMissionStart(pid, startPayload)
  ke_onMissionPoint(pid, string.format("%.1f|%.1f|%.1f", pickup[1], pickup[2], pickup[3]))
  ke_onMissionPoint(pid, string.format("%.1f|%.1f|%.1f", pickup[1] + 10, pickup[2], pickup[3]))
  ke_onMissionPoint(pid, string.format("%.1f|%.1f|%.1f", pickup[1] + 20, pickup[2], pickup[3]))
  ke_onMissionAccept(pid, "1")
  if afterAccept then afterAccept() end
  set_vehicle(pid, pickup[1], pickup[2], pickup[3])
  ke_onMissionArrive(pid, string.format("%.1f|%.1f|%.1f", pickup[1], pickup[2], pickup[3]))
  ke_onMissionDoor(pid, "open")
  advance(1)
  ke_onMissionDoor(pid, "close")
  set_vehicle(pid, dropoff[1], dropoff[2], dropoff[3])
  ke_onMissionPoint(pid, string.format("%.1f|%.1f|%.1f", dropoff[1], dropoff[2], dropoff[3]))
  ke_onMissionArrive(pid, string.format("%.1f|%.1f|%.1f", dropoff[1], dropoff[2], dropoff[3]))
  ke_onMissionDoor(pid, "open")
  advance(1)
  ke_onMissionDoor(pid, "close")
  return split_payload(last_mission_event())
end

-- =====================================================================
-- 1. START: a taxi mission asks the client for pickup candidates.
-- =====================================================================
setup_world()
ke_onMissionStart(0, "taxi|150")
local reqEv = last_mission_event()
local reqParts = split_payload(reqEv)
report("taxi_start_requests_pickup_point",
  reqEv ~= nil and reqParts[1] == "request_point" and reqParts[2] == "pickup"
    and reqParts[3] == "200" and reqParts[4] == "3000"
    and tonumber(reqParts[5]) == 100 and tonumber(reqParts[6]) == 200
    and tonumber(reqParts[7]) == 5,
  tostring(reqEv and reqEv.data):sub(1, 140))

local beforeBadPoint = #mission_events()
ke_onMissionPoint(0, "nan|1e400|0")
report("mission_point_rejects_bad_coords",
  #mission_events() == beforeBadPoint,
  "events=" .. #mission_events() .. " before=" .. beforeBadPoint)

-- =====================================================================
-- 2. OFFERS: three ke_mission_point calls produce three offers.
-- =====================================================================
local beforeOffer = #mission_events()
ke_onMissionPoint(0, "250.00|200.00|5.00")
local afterFirst = #mission_events()
-- Accepting before all three points/offers are ready is ignored.
ke_onMissionAccept(0, "1")
local afterEarlyAccept = #mission_events()
ke_onMissionPoint(0, "600.00|200.00|5.00")
local afterSecond = #mission_events()
ke_onMissionPoint(0, "1400.00|200.00|5.00")
local offersEv = last_mission_event()
local op = split_payload(offersEv)
local namesDistinct = op[4] ~= nil and op[4] ~= "" and op[4] ~= op[9] and op[9] ~= op[14] and op[4] ~= op[14]
local distOk = math.abs((tonumber(op[5]) or 0) - 150) <= 1
  and math.abs((tonumber(op[10]) or 0) - 500) <= 1
  and math.abs((tonumber(op[15]) or 0) - 1300) <= 1
local coordsOk = tonumber(op[6]) == 250 and tonumber(op[11]) == 600 and tonumber(op[16]) == 1400
report("taxi_collects_three_points_and_sends_offers",
  afterFirst == beforeOffer and afterEarlyAccept == beforeOffer and afterSecond == beforeOffer
    and offersEv ~= nil and op[1] == "offers" and op[2] == "taxi" and op[3] == "comfort"
    and op[8] ~= nil and op[13] ~= nil and op[18] ~= nil
    and namesDistinct and distOk and coordsOk,
  tostring(offersEv and offersEv.data):sub(1, 220))

-- =====================================================================
-- 3. ACCEPT: valid offer index starts the mission at that pickup point.
-- =====================================================================
local beforeBadAccept = #mission_events()
ke_onMissionAccept(0, "9")
ke_onMissionAccept(0, "0")
ke_onMissionAccept(0, "abc")
local badAcceptIgnored = #mission_events() == beforeBadAccept
ke_onMissionAccept(0, "2")
local startEv = last_mission_event()
local startParts = split_payload(startEv)
report("taxi_accepts_offer_and_starts",
  badAcceptIgnored and startEv ~= nil and startParts[2] == "taxi"
    and startParts[4] == op[9] and startParts[4] ~= ""
    and tonumber(startParts[5]) == 600 and tonumber(startParts[6]) == 200
    and tonumber(startParts[7]) == 5,
  tostring(startEv and startEv.data):sub(1, 160))
report("taxi_start_sends_mission_event",
  startEv ~= nil and startParts[1] == "start" and startParts[2] == "taxi"
    and startParts[4] ~= nil and startParts[4] ~= ""
    and tonumber(startParts[5]) == 600 and tonumber(startParts[6]) == 200,
  tostring(startEv and startEv.data):sub(1, 140))
report("taxi_start_comfort_tariff_for_150hp",
  startEv ~= nil and startParts[3] == "comfort",
  "tariff=" .. tostring(startParts[3]))

-- =====================================================================
-- 4. DUPLICATE START: a second mission for the same pid is rejected.
-- =====================================================================
local beforeCount = #mission_events()
ke_onMissionStart(0, "taxi|150")
report("taxi_duplicate_start_rejected",
  #mission_events() == beforeCount,
  "events=" .. #mission_events() .. " before=" .. beforeCount)

-- =====================================================================
-- 5. DELIVERY START: three offers, then cargo tariff via offer accept.
-- =====================================================================
ke_onMissionStart(1, "delivery|400")
local deliveryReq = last_mission_event()
local deliveryReqParts = split_payload(deliveryReq)
report("delivery_start_requests_pickup_point",
  deliveryReq ~= nil and deliveryReq.pid == 1
    and deliveryReqParts[1] == "request_point" and deliveryReqParts[2] == "pickup"
    and deliveryReqParts[3] == "200" and deliveryReqParts[4] == "3000"
    and tonumber(deliveryReqParts[5]) == 300 and tonumber(deliveryReqParts[6]) == 400,
  tostring(deliveryReq and deliveryReq.data):sub(1, 140))
local beforeDeliveryOffers = #mission_events()
ke_onMissionPoint(1, "nan|1e400|0")
local deliveryBadOk = #mission_events() == beforeDeliveryOffers
ke_onMissionPoint(1, "450.00|400.00|5.00")
ke_onMissionPoint(1, "800.00|400.00|5.00")
ke_onMissionPoint(1, "1700.00|400.00|5.00")
local deliveryOffers = last_mission_event()
local dop = split_payload(deliveryOffers)
report("delivery_offers_three_points",
  deliveryBadOk and deliveryOffers ~= nil and deliveryOffers.pid == 1
    and dop[1] == "offers" and dop[2] == "delivery" and dop[3] == "cargo"
    and dop[4] ~= dop[9] and dop[9] ~= dop[14] and dop[4] ~= dop[14],
  tostring(deliveryOffers and deliveryOffers.data):sub(1, 200))
ke_onMissionAccept(1, "1")
local deliveryEv = last_mission_event()
local dp = split_payload(deliveryEv)
report("delivery_start_cargo_tariff",
  deliveryEv ~= nil and deliveryEv.pid == 1 and dp[1] == "start" and dp[3] == "cargo"
    and dp[4] == dop[4] and tonumber(dp[5]) == 450 and tonumber(dp[6]) == 400,
  "tariff=" .. tostring(dp[3]))

-- =====================================================================
-- 6. ARRIVE: stopping at the pickup point starts the automatic door cycle.
-- =====================================================================
local pickupParts = split_payload(startEv)
local px, py, pz = tonumber(pickupParts[5] or ""), tonumber(pickupParts[6] or ""), tonumber(pickupParts[7] or "")
set_vehicle(0, px or 0, py or 0, pz or 0)
ke_onMissionArrive(0, string.format("%.2f|%.2f|%.2f", px or 0, py or 0, pz or 0))
local promptEv = last_mission_event()
report("arrive_at_pickup_starts_loading",
  promptEv ~= nil and tostring(promptEv.data):find("^prompt|wait_loading") ~= nil,
  tostring(promptEv and promptEv.data))

-- =====================================================================
-- 7. DOOR: the mod's timer sends open then close; close requests dropoff.
-- =====================================================================
ke_onMissionDoor(0, "open")
advance(2)
ke_onMissionDoor(0, "close")
local dropReqEv = last_mission_event()
local dropReqParts = split_payload(dropReqEv)
report("door_close_requests_dropoff_point",
  dropReqEv ~= nil and dropReqParts[1] == "request_point"
    and dropReqParts[2] == "dropoff" and dropReqParts[3] == "500"
    and dropReqParts[4] == "3000"
    and tonumber(dropReqParts[5]) == px and tonumber(dropReqParts[6]) == py
    and tonumber(dropReqParts[7]) == pz,
  tostring(dropReqEv and dropReqEv.data):sub(1, 140))
ke_onMissionPoint(0, "1100.00|400.00|5.00")
local loadedEv = last_mission_event()
local loadedOk = loadedEv ~= nil and tostring(loadedEv.data):find("^loaded|") ~= nil
report("door_close_after_delay_generates_dropoff",
  loadedOk,
  tostring(loadedEv and loadedEv.data):sub(1, 140))

-- =====================================================================
-- 8. ARRIVE AT DROPOFF: unloading stage then finish.
-- =====================================================================
if loadedOk then
  local lp = {}
  for token in (tostring(loadedEv.data) .. "|"):gmatch("([^|]*)|") do
    lp[#lp + 1] = token
  end
  local dx, dy, dz = tonumber(lp[2] or ""), tonumber(lp[3] or ""), tonumber(lp[4] or "")
  set_vehicle(0, dx or 0, dy or 0, dz or 0)
  ke_onMissionArrive(0, string.format("%.2f|%.2f|%.2f", dx or 0, dy or 0, dz or 0))
  local unloadPrompt = last_mission_event()
  report("arrive_at_dropoff_starts_unloading",
    unloadPrompt ~= nil and tostring(unloadPrompt.data):find("^prompt|wait_loading") ~= nil,
    tostring(unloadPrompt and unloadPrompt.data))
  -- Door cycle for unloading.
  ke_onMissionDoor(0, "open")
  advance(2)
  ke_onMissionDoor(0, "close")
  local endEv = last_mission_event()
  local endOk = endEv ~= nil and tostring(endEv.data):find("^end|") ~= nil
  report("door_close_at_dropoff_completes_mission",
    endOk,
    tostring(endEv and endEv.data):sub(1, 160))
  if endOk then
    local ep = {}
    for token in (tostring(endEv.data) .. "|"):gmatch("([^|]*)|") do
      ep[#ep + 1] = token
    end
    local score = tonumber(ep[2] or "0") or 0
    report("completed_taxi_pays_full_comfort_score",
      score > 0,
      "score=" .. tostring(score))
  end
end

-- =====================================================================
-- 9. NEW MISSION AFTER COMPLETION: the previous mission is gone.
-- =====================================================================
local beforeNew = #mission_events()
ke_onMissionStart(0, "taxi|100")
local newReq = last_mission_event()
local newReqOk = #mission_events() > beforeNew and newReq ~= nil
  and tostring(newReq.data):find("^request_point|pickup|") ~= nil
ke_onMissionPoint(0, "220.00|320.00|5.00")
ke_onMissionPoint(0, "500.00|320.00|5.00")
ke_onMissionPoint(0, "1200.00|320.00|5.00")
ke_onMissionAccept(0, "1")
local newStart = last_mission_event()
report("new_mission_after_completion",
  newReqOk and newStart ~= nil and tostring(newStart.data):find("^start|taxi|econom") ~= nil
    and tostring(newStart.data):find("|220%.0|320%.0|") ~= nil,
  tostring(newStart and newStart.data):sub(1, 120))

-- =====================================================================
-- 10. DAMAGE: accumulated damage makes the passenger leave with zero pay.
-- =====================================================================
ke_onMissionDamage(0, "30")
advance(1)
ke_onMissionDamage(0, "25")
local found_abandoned = false
for _, ev in ipairs(events) do
  if ev.event == "ke_mission" and tostring(ev.data):find("^abandoned|passenger_left") then
    found_abandoned = true
    break
  end
end
local endEv = last_mission_event()
report("large_damage_abandons_taxi",
  found_abandoned and endEv ~= nil and tostring(endEv.data):find("^end|0|") ~= nil
    and tostring(endEv.data):find("|passenger_left$") ~= nil,
  tostring(endEv and endEv.data))

-- =====================================================================
-- 11. CLASS FILTER: taxi needs passenger, delivery needs pickup_van.
-- =====================================================================
ke_onMissionStart(0, "taxi|150|covet")
local taxiCovetEv = last_mission_event()
report("taxi_passenger_class_starts",
  taxiCovetEv ~= nil and tostring(taxiCovetEv.data):find("^request_point|pickup|") ~= nil,
  tostring(taxiCovetEv and taxiCovetEv.data))

-- Cancelling before accepting an offer must not touch mission_stats.
ke_onMissionProfileRequest(0, "")
local profBeforeCancel = split_payload(last_mission_event())
local beforeCancelEvents = #mission_events()
ke_onMissionAbandon(0, "")
local cancelMsgs = mission_events()
local sawCancelAbandoned, sawCancelEnd = false, false
for i = beforeCancelEvents + 1, #cancelMsgs do
  if cancelMsgs[i] == "abandoned|abandoned" then sawCancelAbandoned = true end
  if cancelMsgs[i]:find("^end|") then sawCancelEnd = true end
end
ke_onMissionProfileRequest(0, "")
local profAfterCancel = split_payload(last_mission_event())
report("cancel_before_accept_no_failure_stats",
  sawCancelAbandoned and not sawCancelEnd
    and profBeforeCancel[2] ~= nil and profBeforeCancel[2] == profAfterCancel[2]
    and profBeforeCancel[6] ~= nil and profBeforeCancel[6] == profAfterCancel[6],
  "total " .. tostring(profBeforeCancel[2]) .. "->" .. tostring(profAfterCancel[2])
    .. " failures " .. tostring(profBeforeCancel[6]) .. "->" .. tostring(profAfterCancel[6]))

local sentBeforeTaxi = #sent
local eventsBeforeTaxi = #mission_events()
ke_onMissionStart(0, "taxi|150|pickup")
local taxiRejectChat = false
for i = sentBeforeTaxi + 1, #sent do
  if tostring(sent[i]):find("vehicle class is not allowed for taxi", 1, true) then
    taxiRejectChat = true
  end
end
report("taxi_wrong_class_rejected",
  #mission_events() == eventsBeforeTaxi and taxiRejectChat,
  "events=" .. #mission_events() .. "/" .. eventsBeforeTaxi .. " chat=" .. tostring(taxiRejectChat))

-- Free pid 1's earlier delivery mission, then check delivery class rules.
ke_onMissionAbandon(1, "")
local eventsBeforeDelivery = #mission_events()
ke_onMissionStart(1, "delivery|400|pickup")
local deliveryPickupEv = last_mission_event()
report("delivery_pickup_class_starts",
  #mission_events() > eventsBeforeDelivery
    and deliveryPickupEv ~= nil
    and tostring(deliveryPickupEv.data):find("^request_point|pickup|") ~= nil,
  tostring(deliveryPickupEv and deliveryPickupEv.data))
ke_onMissionAbandon(1, "")
local sentBeforeDelivery = #sent
local eventsBeforeBadDelivery = #mission_events()
ke_onMissionStart(1, "delivery|400|covet")
local deliveryRejectChat = false
for i = sentBeforeDelivery + 1, #sent do
  if tostring(sent[i]):find("vehicle class is not allowed for delivery", 1, true) then
    deliveryRejectChat = true
  end
end
report("delivery_wrong_class_rejected",
  #mission_events() == eventsBeforeBadDelivery and deliveryRejectChat,
  "events=" .. #mission_events() .. "/" .. eventsBeforeBadDelivery
    .. " chat=" .. tostring(deliveryRejectChat))

-- =====================================================================
-- 11b. WORK SETTINGS: mission_config.txt classes, overrides and timeouts.
-- =====================================================================
local missionConfigPath = "Resources/Server/KunetskaEvents/mission_config.txt"
local classesPath = runtime .. "vehicle_classes.txt"
local classFile = io.open(classesPath, "w")
if classFile then
  classFile:write("covet|passenger\npickup|pickup_van\nmodvan|other\n")
  classFile:close()
end
local function write_mission_config(text)
  local f = io.open(missionConfigPath, "w")
  if f then f:write(text); f:close() end
end
write_mission_config("taxi_classes=passenger\ndelivery_classes=pickup_van\n"
  .. "offer_timeout=10\nactive_timeout=60\nclass_override=modvan|pickup_van\n")
events = {}
set_vehicle(1, 300, 400, 5)
ke_onMissionStart(1, "delivery|400|modvan")
local overrideDeliveryEv = last_mission_event()
local overrideDeliveryOk = overrideDeliveryEv ~= nil
  and tostring(overrideDeliveryEv.data):find("^request_point|pickup|") ~= nil
ke_onMissionAbandon(1, "")
local beforeOverrideTaxi = #mission_events()
local sentBeforeOverrideTaxi = #sent
ke_onMissionStart(1, "taxi|150|modvan")
local overrideTaxiRejected = #mission_events() == beforeOverrideTaxi and #sent > sentBeforeOverrideTaxi

write_mission_config("taxi_classes=passenger,pickup_van\ndelivery_classes=pickup_van\n"
  .. "offer_timeout=10\nactive_timeout=60\nclass_override=modvan|pickup_van\n")
events = {}
ke_onMissionStart(1, "taxi|150|modvan")
local customTaxiEv = last_mission_event()
local customTaxiOk = customTaxiEv ~= nil
  and tostring(customTaxiEv.data):find("^request_point|pickup|") ~= nil
ke_onMissionAbandon(1, "")

events = {}
set_vehicle(0, 100, 200, 5)
ke_onMissionStart(0, "taxi|150")
advance(11)
ke_onTick()
local shortOfferTimeout = false
for _, ev in ipairs(mission_events()) do
  if ev == "abandoned|timeout" then shortOfferTimeout = true end
end
events = {}
ke_onMissionStart(0, "taxi|150")
ke_onMissionPoint(0, "250|200|5")
ke_onMissionPoint(0, "600|200|5")
ke_onMissionPoint(0, "1400|200|5")
ke_onMissionAccept(0, "1")
advance(61)
ke_onTick()
local shortActiveTimeoutEv = last_mission_event()
local shortActiveTimeout = shortActiveTimeoutEv ~= nil
  and tostring(shortActiveTimeoutEv.data):find("^end|") ~= nil
  and tostring(shortActiveTimeoutEv.data):find("|timeout$") ~= nil
report("mission_config_classes_overrides_and_timeouts",
  overrideDeliveryOk and overrideTaxiRejected and customTaxiOk
    and shortOfferTimeout and shortActiveTimeout,
  "delivery=" .. tostring(overrideDeliveryOk) .. " taxiReject=" .. tostring(overrideTaxiRejected)
    .. " customTaxi=" .. tostring(customTaxiOk) .. " offerTO=" .. tostring(shortOfferTimeout)
    .. " activeTO=" .. tostring(shortActiveTimeout))
os.remove(missionConfigPath)
classFile = io.open(classesPath, "w")
if classFile then
  classFile:write("covet|passenger\npickup|pickup_van\n")
  classFile:close()
end
events = {}

-- =====================================================================
-- 12. TIMEOUTS: unaccepted offers expire after 90 s without stats, while
-- an active mission ends after 20 minutes with a zero-score timeout.
-- =====================================================================
ke_onMissionProfileRequest(0, "")
local profBeforeOfferTimeout = split_payload(last_mission_event())
local eventsBeforeOfferTimeoutSetup = #mission_events()
ke_onMissionStart(0, "taxi|150|covet")
local offerTimeoutStartOk = #mission_events() > eventsBeforeOfferTimeoutSetup
  and tostring(last_mission_event() and last_mission_event().data or ""):find("^request_point|pickup|") ~= nil
local beforeOfferTimeout = #mission_events()
advance(91)
ke_onTick()
local offerTimeoutMsgs = mission_events()
local sawOfferTimeout, sawOfferEnd = false, false
for i = beforeOfferTimeout + 1, #offerTimeoutMsgs do
  if offerTimeoutMsgs[i] == "abandoned|timeout" then sawOfferTimeout = true end
  if offerTimeoutMsgs[i]:find("^end|") then sawOfferEnd = true end
end
ke_onMissionProfileRequest(0, "")
local profAfterOfferTimeout = split_payload(last_mission_event())
report("offer_timeout_abandons_without_stats",
  offerTimeoutStartOk and sawOfferTimeout and not sawOfferEnd
    and profBeforeOfferTimeout[2] ~= nil
    and profBeforeOfferTimeout[2] == profAfterOfferTimeout[2]
    and profBeforeOfferTimeout[6] ~= nil
    and profBeforeOfferTimeout[6] == profAfterOfferTimeout[6],
  "timeout=" .. tostring(sawOfferTimeout) .. " end=" .. tostring(sawOfferEnd)
    .. " total " .. tostring(profBeforeOfferTimeout[2]) .. "->" .. tostring(profAfterOfferTimeout[2]))

local activeStartCheck = #mission_events()
ke_onMissionStart(0, "taxi|150|covet")
ke_onMissionPoint(0, "250.00|200.00|5.00")
ke_onMissionPoint(0, "600.00|200.00|5.00")
ke_onMissionPoint(0, "1400.00|200.00|5.00")
ke_onMissionAccept(0, "1")
local activeStarted = #mission_events() > activeStartCheck
  and tostring(last_mission_event() and last_mission_event().data or ""):find("^start|") ~= nil
ke_onMissionProfileRequest(0, "")
local profBeforeActiveTimeout = split_payload(last_mission_event())
advance(1201)
ke_onTick()
local activeEndEv = last_mission_event()
local activeEndParts = split_payload(activeEndEv)
ke_onMissionProfileRequest(0, "")
local profAfterActiveTimeout = split_payload(last_mission_event())
report("active_mission_timeout_finishes_zero_score",
  activeStarted and activeEndEv ~= nil and activeEndEv.pid == 0
    and activeEndParts[1] == "end" and activeEndParts[2] == "0"
    and activeEndParts[3] == "0" and activeEndParts[6] == "timeout"
    and tonumber(profAfterActiveTimeout[2]) == tonumber(profBeforeActiveTimeout[2]) + 1
    and tonumber(profAfterActiveTimeout[6]) == tonumber(profBeforeActiveTimeout[6]) + 1,
  tostring(activeEndEv and activeEndEv.data) .. " total "
    .. tostring(profBeforeActiveTimeout[2]) .. "->" .. tostring(profAfterActiveTimeout[2]))

-- =====================================================================
-- 15. POINT/DISTANCE VALIDATION, ARRIVE 2D, DOORS AND DROPOFF CHECKS
-- =====================================================================
setup_world()
ke_onMissionStart(0, "taxi|150")
local beforeFarPickup = #mission_events()
ke_onMissionPoint(0, "4000.00|200.00|5.00") -- 3900 m from server pos (100,200)
report("mission_point_rejects_pickup_out_of_range",
  #mission_events() == beforeFarPickup,
  "events=" .. #mission_events() .. " before=" .. beforeFarPickup)
ke_onMissionPoint(0, "250.00|200.00|5.00")
ke_onMissionPoint(0, "600.00|200.00|5.00")
ke_onMissionPoint(0, "1400.00|200.00|5.00")
local vOffers = last_mission_event()
local vop = split_payload(vOffers)
report("mission_point_accepts_valid_pickup_within_radius",
  vOffers ~= nil and vop[1] == "offers" and tonumber(vop[6]) == 250
    and tonumber(vop[11]) == 600 and tonumber(vop[16]) == 1400,
  tostring(vOffers and vOffers.data):sub(1, 200))
ke_onMissionAccept(0, "1")
set_vehicle(0, 250, 200, 5)
local beforeBadArrive = #mission_events()
ke_onMissionArrive(0, "nan|1|2")
ke_onMissionArrive(0, "5000|200|5")
ke_onMissionArrive(0, "400|200|5")
report("mission_arrive_rejects_far_or_bad_coords",
  #mission_events() == beforeBadArrive,
  "events=" .. #mission_events() .. " before=" .. beforeBadArrive)
ke_onMissionArrive(0, "250|200|99") -- same x/y, different z
local arrive2dEv = last_mission_event()
report("mission_arrive_uses_2d_and_accepts",
  arrive2dEv ~= nil and tostring(arrive2dEv.data):find("^prompt|wait_loading") ~= nil,
  tostring(arrive2dEv and arrive2dEv.data))

local beforeCloseNoOpen = #mission_events()
ke_onMissionDoor(0, "close")
report("door_close_without_open_ignored",
  #mission_events() == beforeCloseNoOpen,
  "events=" .. #mission_events() .. " before=" .. beforeCloseNoOpen)

ke_onMissionDoor(0, "open")
local afterOpen = #mission_events()
advance(1)
ke_onMissionDoor(0, "open") -- repeat must not push the open time forward
report("door_repeat_open_does_not_extend",
  #mission_events() == afterOpen,
  "events=" .. #mission_events() .. " afterOpen=" .. afterOpen)
local beforeCloseAfterOpen = #mission_events()
ke_onMissionDoor(0, "close")
local dropReq2 = last_mission_event()
local drp2 = split_payload(dropReq2)
report("door_close_after_open_requests_dropoff",
  #mission_events() == beforeCloseAfterOpen + 1
    and dropReq2 ~= nil and drp2[1] == "request_point" and drp2[2] == "dropoff"
    and tonumber(drp2[5]) == 250 and tonumber(drp2[6]) == 200,
  tostring(dropReq2 and dropReq2.data))

local beforeFarDrop = #mission_events()
ke_onMissionPoint(0, "5000.00|200.00|5.00") -- 4750 m from pickup (250,200)
report("mission_point_rejects_dropoff_far_from_pickup",
  #mission_events() == beforeFarDrop,
  "events=" .. #mission_events() .. " before=" .. beforeFarDrop)
set_vehicle(0, 15000, 200, 5) -- 13500 m from the dropoff, but only 1250 from pickup
local beforeFarPlayerDrop = #mission_events()
ke_onMissionPoint(0, "1500.00|200.00|5.00")
report("mission_point_rejects_dropoff_far_from_player",
  #mission_events() == beforeFarPlayerDrop,
  "events=" .. #mission_events() .. " before=" .. beforeFarPlayerDrop)
set_vehicle(0, 250, 200, 5)
local longLabel = string.rep("Ж", 31) -- 62 UTF-8 bytes
local beforeValidDrop = #mission_events()
ke_onMissionPoint(0, "1500.00|200.00|5.00|" .. longLabel)
local loadedUtf = last_mission_event()
local lup = split_payload(loadedUtf)
report("mission_point_dropoff_validates_radius_and_utf8_label",
  #mission_events() == beforeValidDrop + 1 and loadedUtf ~= nil
    and lup[1] == "loaded" and lup[5] == string.rep("Ж", 30) and #lup[5] == 60,
  tostring(loadedUtf and loadedUtf.data):sub(1, 120))

set_vehicle(0, 1500, 200, 5)
ke_onMissionArrive(0, "1500|200|42") -- 2D match with different z
local unloadPrompt2 = last_mission_event()
report("mission_arrive_at_dropoff_starts_unloading_2d",
  unloadPrompt2 ~= nil and tostring(unloadPrompt2.data):find("^prompt|wait_loading") ~= nil,
  tostring(unloadPrompt2 and unloadPrompt2.data))

advance(1)
ke_onMissionDoor(0, "open")
local beforeEarlyClose = #mission_events()
ke_onMissionDoor(0, "close")
report("door_close_early_prompts_wait_loading",
  #mission_events() == beforeEarlyClose + 1
    and tostring(last_mission_event().data):find("^prompt|wait_loading") ~= nil,
  tostring(last_mission_event().data))
advance(1)
set_vehicle(0, 1700, 200, 5) -- 200 m away from dropoff
local beforeFarClose = #mission_events()
ke_onMissionDoor(0, "close")
report("door_close_far_from_target_ignored",
  #mission_events() == beforeFarClose,
  "events=" .. #mission_events() .. " before=" .. beforeFarClose)
advance(1)
set_vehicle(0, 1500, 200, 5)
ke_onMissionDoor(0, "close")
local finishDoorEv = last_mission_event()
report("door_close_at_dropoff_after_checks_completes",
  finishDoorEv ~= nil and tostring(finishDoorEv.data):find("^end|") ~= nil,
  tostring(finishDoorEv and finishDoorEv.data))

-- =====================================================================
-- 16. STARTED_AT RESETS ON ACCEPT
-- =====================================================================
setup_world()
advance(2)
ke_onMissionStart(0, "taxi|150")
ke_onMissionPoint(0, "250|200|5")
ke_onMissionPoint(0, "600|200|5")
ke_onMissionPoint(0, "1400|200|5")
advance(60)
ke_onMissionAccept(0, "1")
advance(1150)
local eventsBeforeTick = #mission_events()
ke_onTick()
local afterTickMsgs = mission_events()
local tickEnded = false
for i = eventsBeforeTick + 1, #afterTickMsgs do
  if afterTickMsgs[i]:find("^end|") then tickEnded = true end
end
set_vehicle(0, 250, 200, 5)
local beforeAliveArrive = #mission_events()
ke_onMissionArrive(0, "250|200|5")
local aliveAfterTick = #mission_events() == beforeAliveArrive + 1
  and tostring(last_mission_event().data):find("^prompt|wait_loading") ~= nil
report("mission_started_at_resets_on_accept",
  not tickEnded and aliveAfterTick,
  "tickEnded=" .. tostring(tickEnded) .. " alive=" .. tostring(aliveAfterTick))
ke_onMissionAbandon(0, "")

-- =====================================================================
-- 17. HP RANGE AND TARIFF BOUNDARIES
-- =====================================================================
setup_world()
local hpCases = {
  { 20, "econom" }, { 100, "econom" }, { 101, "comfort" }, { 200, "comfort" },
  { 201, "comfortPlus" }, { 300, "comfortPlus" }, { 301, "business" }, { 2000, "business" },
}
local hpOk, hpDetail = true, ""
for _, case in ipairs(hpCases) do
  events = {}
  set_vehicle(0, 100, 200, 5)
  local hp, expected = case[1], case[2]
  ke_onMissionStart(0, "taxi|" .. tostring(hp))
  ke_onMissionPoint(0, "250|200|5")
  ke_onMissionPoint(0, "600|200|5")
  ke_onMissionPoint(0, "1400|200|5")
  local offers = last_mission_event()
  local op = split_payload(offers)
  if not (offers ~= nil and op[1] == "offers" and op[3] == expected) then
    hpOk = false
    hpDetail = "hp=" .. tostring(hp) .. " got=" .. tostring(op[3]) .. " expected=" .. expected
    break
  end
  ke_onMissionAbandon(0, "")
end
events = {}
set_vehicle(1, 300, 400, 5)
ke_onMissionStart(1, "delivery|100|pickup")
ke_onMissionPoint(1, "300|400|5")
ke_onMissionPoint(1, "310|400|5")
ke_onMissionPoint(1, "320|400|5")
local delOffers = split_payload(last_mission_event())
local delCargoOk = delOffers[1] == "offers" and delOffers[3] == "cargo"
ke_onMissionAbandon(1, "")
report("mission_tariff_hp_boundaries", hpOk and delCargoOk,
  hpDetail .. " delivery_cargo=" .. tostring(delCargoOk))

local badHps = { "taxi", "taxi|", "taxi|19", "taxi|2001", "taxi|nan", "taxi|abc" }
local badHpOk, badHpDetail = true, ""
for _, payload in ipairs(badHps) do
  events = {}
  local sentBefore = #sent
  set_vehicle(0, 100, 200, 5)
  ke_onMissionStart(0, payload)
  local gotRejectChat = false
  for i = sentBefore + 1, #sent do
    if tostring(sent[i]) ~= "" then gotRejectChat = true end
  end
  if #mission_events() ~= 0 or not gotRejectChat then
    badHpOk = false
    badHpDetail = payload .. " events=" .. #mission_events() .. " chat=" .. tostring(gotRejectChat)
    break
  end
end
report("mission_start_rejects_hp_out_of_range", badHpOk, badHpDetail)

events = {}
sent = {}
set_vehicle(0, 100, 200, 5)
vehicles[0] = nil
local sentBeforePos = #sent
ke_onMissionStart(0, "taxi|150")
local posChat = #sent > sentBeforePos
report("mission_start_requires_server_position",
  #mission_events() == 0 and posChat,
  "events=" .. #mission_events() .. " chat=" .. tostring(posChat))
set_vehicle(0, 100, 200, 5)

-- =====================================================================
-- 18. DAMAGE STAGE, CLAMP, THRESHOLDS AND STARS
-- =====================================================================
setup_world()
advance(2)
set_vehicle(0, 100, 200, 5)
ke_onMissionStart(0, "taxi|150|covet")
local beforeStageDmg = #mission_events()
ke_onMissionDamage(0, "55")
report("mission_damage_ignored_outside_active_stage",
  #mission_events() == beforeStageDmg,
  "events=" .. #mission_events() .. " before=" .. beforeStageDmg)
ke_onMissionAbandon(0, "")

events = {}
advance(2)
set_vehicle(0, 250, 200, 5)
ke_onMissionStart(0, "taxi|150")
ke_onMissionPoint(0, "250|200|5")
ke_onMissionPoint(0, "260|200|5")
ke_onMissionPoint(0, "270|200|5")
ke_onMissionAccept(0, "1")
ke_onMissionDamage(0, "100") -- clamped to 30
local afterClampAbandoned = false
for _, m in ipairs(mission_events()) do
  if m:find("^abandoned|") or m:find("^end|") then afterClampAbandoned = true end
end
advance(1)
ke_onMissionDamage(0, "20") -- 30 + 20 = 50 exactly
local at50Abandoned = false
for _, m in ipairs(mission_events()) do
  if m:find("^abandoned|passenger_left") or m:find("^end|") then at50Abandoned = true end
end
advance(1)
ke_onMissionDamage(0, "1") -- 51 > 50
local after51Ev = last_mission_event()
local sawPassengerLeft = false
for _, m in ipairs(mission_events()) do
  if m:find("^abandoned|passenger_left") then sawPassengerLeft = true end
end
local after51Parts = split_payload(after51Ev)
report("mission_damage_taxi_clamp_and_50_51_threshold",
  not afterClampAbandoned and not at50Abandoned and sawPassengerLeft
    and after51Ev ~= nil and after51Parts[1] == "end" and after51Parts[2] == "0"
    and after51Parts[6] == "passenger_left",
  "clamp=" .. tostring(afterClampAbandoned) .. " at50=" .. tostring(at50Abandoned)
    .. " at51=" .. tostring(sawPassengerLeft) .. " end=" .. tostring(after51Ev and after51Ev.data))

events = {}
advance(2)
local deliveryPremature = false
local deliveryParts = drive_to_end(1, "delivery", 400, nil, { 300, 400, 5 }, { 700, 400, 5 }, function()
  ke_onMissionDamage(1, "30")
  advance(1)
  ke_onMissionDamage(1, "30")
  advance(1)
  ke_onMissionDamage(1, "30")
  advance(1)
  ke_onMissionDamage(1, "15") -- 100% damage, clamped
  advance(1)
  for _, m in ipairs(mission_events()) do
    if m:find("^abandoned|") or m:find("^end|") then deliveryPremature = true end
  end
end)
report("mission_damage_delivery_never_abandons",
  not deliveryPremature and deliveryParts[1] == "end"
    and deliveryParts[2] == "0" and deliveryParts[6] == "completed",
  "premature=" .. tostring(deliveryPremature)
    .. " end=" .. tostring(table.concat(deliveryParts, "|")))

events = {}
advance(2)
local partialDelivery = drive_to_end(1, "delivery", 400, nil, { 300, 400, 5 }, { 700, 400, 5 }, function()
  ke_onMissionDamage(1, "30")
  advance(1)
  ke_onMissionDamage(1, "20") -- 50% damage: half pay, still completed
end)
local partialScore = tonumber(partialDelivery[2]) or -1
report("mission_damage_delivery_reduces_pay_only",
  partialDelivery[1] == "end" and partialScore > 0 and partialScore < 96
    and partialDelivery[6] == "completed",
  "score=" .. tostring(partialDelivery[2]) .. " reason=" .. tostring(partialDelivery[6]))

events = {}
advance(2)
local endParts4 = drive_to_end(0, "taxi", 150, nil, { 250, 200, 5 }, { 750, 200, 5 }, function()
  ke_onMissionDamage(0, "4")
end)
report("mission_damage_4_reduces_star",
  endParts4[1] == "end" and endParts4[3] == "4" and endParts4[6] == "completed",
  tostring(endParts4[1]) .. " stars=" .. tostring(endParts4[3]) .. " reason=" .. tostring(endParts4[6]))

events = {}
advance(2)
local harshEnd = drive_to_end(0, "taxi", 150, nil, { 250, 200, 5 }, { 750, 200, 5 }, function()
  ke_onMissionDamage(0, "0.5|harsh") -- stars 5 -> 4
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh") -- within 2 s harsh cooldown
  advance(1)
  ke_onMissionDamage(0, "0.5|harsh") -- 2 s elapsed: stars 4 -> 3
end)
report("mission_damage_harsh_star_and_cooldown",
  harshEnd[1] == "end" and harshEnd[3] == "3",
  "stars=" .. tostring(harshEnd[3]))

events = {}
advance(2)
local harshLargeEnd = drive_to_end(0, "taxi", 150, nil, { 250, 200, 5 }, { 750, 200, 5 }, function()
  ke_onMissionDamage(0, "4|harsh")
end)
report("mission_damage_harsh_large_not_double_penalized",
  harshLargeEnd[1] == "end" and harshLargeEnd[3] == "4",
  "stars=" .. tostring(harshLargeEnd[3]))

-- =====================================================================
-- 19. DOUBLE ABANDON AND FINISH SEND ERROR DO NOT DOUBLE STATS
-- =====================================================================
events = {}
advance(2)
local profBeforeAbandon = profile_parts(0)
events = {}
set_vehicle(0, 250, 200, 5)
ke_onMissionStart(0, "taxi|150")
ke_onMissionPoint(0, "250|200|5")
ke_onMissionPoint(0, "260|200|5")
ke_onMissionPoint(0, "270|200|5")
ke_onMissionAccept(0, "1")
ke_onMissionAbandon(0, "")
ke_onMissionAbandon(0, "")
local profAfterAbandon = profile_parts(0)
report("mission_double_abandon_counts_once",
  tonumber(profAfterAbandon[2]) == tonumber(profBeforeAbandon[2]) + 1
    and tonumber(profAfterAbandon[6]) == tonumber(profBeforeAbandon[6]) + 1,
  "total " .. tostring(profBeforeAbandon[2]) .. "->" .. tostring(profAfterAbandon[2])
    .. " failures " .. tostring(profBeforeAbandon[6]) .. "->" .. tostring(profAfterAbandon[6]))

setup_world()
advance(2)
local profBeforeErr = profile_parts(0)
events = {}
local realTrigger = MP.TriggerClientEvent
local endErrors = 0
MP.TriggerClientEvent = function(pid, event, data)
  if event == "ke_mission" and tostring(data or ""):find("^end|") then
    endErrors = endErrors + 1
    error("trigger failure")
  end
  return realTrigger(pid, event, data)
end
drive_to_end(0, "taxi", 150, nil, { 250, 200, 5 }, { 750, 200, 5 })
MP.TriggerClientEvent = realTrigger
local profAfterErr = profile_parts(0)
advance(1)
ke_onTick()
ke_onMissionDoor(0, "close")
local profAfterRetry = profile_parts(0)
report("mission_finish_send_error_no_double_stats",
  endErrors == 1
    and tonumber(profAfterErr[2]) == tonumber(profBeforeErr[2]) + 1
    and tonumber(profAfterRetry[2]) == tonumber(profAfterErr[2])
    and tonumber(profAfterRetry[3]) == tonumber(profAfterErr[3]),
  "errors=" .. tostring(endErrors) .. " total " .. tostring(profBeforeErr[2]) .. "->"
    .. tostring(profAfterErr[2]) .. "->" .. tostring(profAfterRetry[2]))

-- =====================================================================
-- 20. MISSION_STATS PERSISTENCE, PROFILE AND DISCONNECT
-- =====================================================================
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
  hasDriver0Record
    and profLoaded[2] == "7" and profLoaded[3] == "777" and profLoaded[4] == "4.0"
    and profLoaded[5] == "3" and profLoaded[6] == "2" and profLoaded[7] == "business",
  "file=" .. tostring(hasDriver0Record) .. " profile=" .. tostring(last_mission_event().data))

events = {}
set_vehicle(0, 100, 200, 5)
ke_onMissionStart(0, "taxi|150") -- comfort
local profActive = profile_parts(0)
report("profile_prefers_active_mission_tariff",
  profActive[7] == "comfort" and profActive[2] == "7",
  "tariff=" .. tostring(profActive[7]) .. " total=" .. tostring(profActive[2]))
ke_onMissionAbandon(0, "")

events = {}
advance(2)
set_vehicle(0, 100, 200, 5)
ke_onMissionStart(0, "taxi|150")
ke_onPlayerDisconnect(0)
local profAfterDisc = profile_parts(0)
local eventsBeforeRestart = #mission_events()
ke_onMissionStart(0, "taxi|150")
local restartOk = #mission_events() == eventsBeforeRestart + 1
  and tostring(last_mission_event().data):find("^request_point|pickup|") ~= nil
ke_onMissionAbandon(0, "")
players[5] = "Driver0"
local profSameName = profile_parts(5)
players[5] = nil
report("disconnect_clears_active_mission_keeps_stats",
  profAfterDisc[2] == "7" and profAfterDisc[7] == "business" and restartOk
    and profSameName[7] == "business",
  "total=" .. tostring(profAfterDisc[2]) .. " tariff=" .. tostring(profAfterDisc[7])
    .. " restart=" .. tostring(restartOk) .. " sameNameTariff=" .. tostring(profSameName[7]))

-- =====================================================================
-- 21. MISSION FLAGS: modules.runtime IS THE ONLY SWITCH
-- =====================================================================
local settingsPath = "Resources/Server/KunetskaEvents/settings.txt"
wf = io.open(settingsPath, "w")
if wf then
  wf:write("language=en\nrace_format=sprint\npowerup_mode=off\nmissions_enabled=0\n")
  wf:close()
end
ke_onInit()
events = {}
sent = {}
set_vehicle(0, 100, 200, 5)
ke_onMissionStart(0, "taxi|150")
report("missions_enabled_setting_does_not_block_start",
  #mission_events() == 1
    and tostring(last_mission_event() and last_mission_event().data or ""):find("^request_point|pickup|") ~= nil,
  "events=" .. #mission_events())
ke_onMissionAbandon(0, "")

local modulesPath = "Resources/Server/KunetskaEvents/modules.runtime"
wf = io.open(modulesPath, "w")
if wf then wf:write("missions=0\nhud=1\ntime=1\n"); wf:close() end
dofile("Resources/Server/KunetskaEvents/main.lua")
events = {}
sent = {}
set_vehicle(0, 100, 200, 5)
ke_onMissionStart(0, "taxi|150")
report("missions_module_flag_blocks_start",
  #mission_events() == 0,
  "events=" .. #mission_events())

-- With missions=0 every mission handler is inert and tick neither closes an
-- active mission nor writes completion stats.
local function upvalue_of(fn, name)
  if type(debug) ~= "table" or type(debug.getupvalue) ~= "function" then return nil end
  for i = 1, 64 do
    local key, value = debug.getupvalue(fn, i)
    if not key then break end
    if key == name then return value end
  end
  return nil
end
local missionFlagsRef = upvalue_of(ke_onMissionStart, "moduleFlags")
local missionStateRef = upvalue_of(ke_onMissionStart, "state")
local function active_mission(stage, extra)
  local m = {
    format = "taxi", tariff = "econom", stage = stage,
    pickup = { x = 100, y = 200, z = 5 },
    dropoff = { x = 300, y = 200, z = 5 },
    started_at = os.time(), stars = 5, damage_pct = 0, distance = 0,
    pending_points = { { x = 1, y = 1, z = 1 }, { x = 2, y = 2, z = 2 } },
    offers = { { passenger = "A", point = { x = 100, y = 200, z = 5 } } },
  }
  for k, v in pairs(extra or {}) do m[k] = v end
  missionStateRef.missions[0] = m
  return m
end
local function mission_event_count()
  local n = 0
  for _, ev in ipairs(events) do
    if ev.event == "ke_mission" then n = n + 1 end
  end
  return n
end
local flagReady = missionFlagsRef ~= nil and missionStateRef ~= nil and missionFlagsRef.missions == false
local handlerChecks = {
  { name = "point", run = function() active_mission("awaiting_offers"); ke_onMissionPoint(0, "300.00|200.00|5.00") end },
  { name = "accept", run = function() active_mission("awaiting_offers"); ke_onMissionAccept(0, "1") end },
  { name = "arrive", run = function()
      set_vehicle(0, 100, 200, 5); active_mission("to_pickup"); ke_onMissionArrive(0, "100|200|5")
    end },
  { name = "door", run = function()
      set_vehicle(0, 100, 200, 5); active_mission("loading", { door_open_at = os.time() })
      advance(2); ke_onMissionDoor(0, "close")
    end },
  { name = "damage", run = function() active_mission("to_pickup"); ke_onMissionDamage(0, "60") end },
  { name = "abandon", run = function() active_mission("to_pickup"); ke_onMissionAbandon(0, "") end },
  { name = "profile_request", run = function() active_mission("to_pickup"); ke_onMissionProfileRequest(0, "") end },
}
local handlersOk, handlersDetail = flagReady, flagReady and "" or "missing moduleFlags/state upvalue"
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
events = {}
sent = {}
ke_onMissionStart(0, "taxi|150")
if mission_event_count() ~= 0 or #sent ~= 0 then
  handlersOk = false
  handlersDetail = "start events=" .. mission_event_count() .. " chat=" .. #sent
end
report("missions_module_flag_blocks_all_handlers", handlersOk, handlersDetail)

local statsBeforeTick = read_file(runtime .. "mission_stats.json")
local tickOk, tickDetail = flagReady, flagReady and "" or "missing moduleFlags/state upvalue"
if flagReady then
  events = {}
  sent = {}
  active_mission("to_pickup", { started_at = os.time() })
  advance(1300)
  ke_onTick()
  local stillActive = missionStateRef.missions[0] ~= nil
    and missionStateRef.missions[0].stage == "to_pickup"
  local statsAfterTick = read_file(runtime .. "mission_stats.json")
  tickOk = mission_event_count() == 0 and #sent == 0 and stillActive
    and statsAfterTick == statsBeforeTick
  tickDetail = "events=" .. mission_event_count() .. " chat=" .. #sent
    .. " active=" .. tostring(stillActive) .. " stats_same=" .. tostring(statsAfterTick == statsBeforeTick)
end
report("missions_module_flag_blocks_tick", tickOk, tickDetail)

results_text = table.concat(lines, "\n")
results_fail = failures
