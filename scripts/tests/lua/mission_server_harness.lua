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
-- 10. DAMAGE: a large damage tick makes the passenger leave with zero pay.
-- =====================================================================
ke_onMissionDamage(0, "55")
local found_abandoned = false
for _, ev in ipairs(events) do
  if ev.event == "ke_mission" and tostring(ev.data):find("^abandoned|passenger_left") then
    found_abandoned = true
    break
  end
end
local endEv = last_mission_event()
report("large_damage_abandons_taxi",
  found_abandoned and endEv ~= nil and tostring(endEv.data):find("^end|0|") ~= nil,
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
  if tostring(sent[i]):find("passenger car is required for taxi", 1, true) then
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
  if tostring(sent[i]):find("pickup or van is required for delivery", 1, true) then
    deliveryRejectChat = true
  end
end
report("delivery_wrong_class_rejected",
  #mission_events() == eventsBeforeBadDelivery and deliveryRejectChat,
  "events=" .. #mission_events() .. "/" .. eventsBeforeBadDelivery
    .. " chat=" .. tostring(deliveryRejectChat))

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

results_text = table.concat(lines, "\n")
results_fail = failures
