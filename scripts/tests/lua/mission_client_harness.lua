-- Loads the real client extension with mock BeamNG/BeamMP APIs and exercises
-- the solo mission client logic. Run from the repository root:
--   dofile("scripts/tests/lua/mission_client_harness.lua")
-- No game client, no lupa-free map data and no real server are needed.
local results = {}
local failures = 0
local function report(name, ok, detail)
  if ok then
    results[#results + 1] = "PASS " .. name
  else
    failures = failures + 1
    results[#results + 1] = "FAIL " .. name .. " " .. tostring(detail or "")
  end
end

-- ---------- vec3 / colors ----------
local vecmt = {}
vecmt.__index = vecmt
local function vec(x, y, z)
  if type(x) == "table" then
    return setmetatable({ x = x.x or 0, y = x.y or 0, z = x.z or 0 }, vecmt)
  end
  return setmetatable({ x = x or 0, y = y or 0, z = z or 0 }, vecmt)
end
function vecmt:length()
  return math.sqrt(self.x * self.x + self.y * self.y + self.z * self.z)
end
function vecmt:distance(other)
  local dx, dy, dz = self.x - other.x, self.y - other.y, self.z - other.z
  return math.sqrt(dx * dx + dy * dy + dz * dz)
end
function vecmt:normalize()
  local len = self:length()
  if len > 0 then
    self.x, self.y, self.z = self.x / len, self.y / len, self.z / len
  end
  return self
end
function vecmt:normalized() return vec(self.x, self.y, self.z):normalize() end
vecmt.__sub = function(a, b) return vec(a.x - b.x, a.y - b.y, a.z - b.z) end
vecmt.__add = function(a, b) return vec(a.x + b.x, a.y + b.y, a.z + b.z) end
vecmt.__unm = function(a) return vec(-a.x, -a.y, -a.z) end
vecmt.__mul = function(a, b)
  if type(b) == "number" then return vec(a.x * b, a.y * b, a.z * b) end
  return vec(a.x * b.x, a.y * b.y, a.z * b.z)
end

_G.vec3 = vec
_G.quatFromDir = function() return vec(0, 0, 0) end
_G.ColorF = function(r, g, b, a) return { r = r, g = g, b = b, a = a } end
_G.ColorI = function(r, g, b, a) return { r = r, g = g, b = b, a = a } end

local logs = {}
_G.print = function(msg) logs[#logs + 1] = tostring(msg) end
_G.log = nil

-- ---------- fake clock ----------
local fakeClock = 100
os.clock = function() return fakeClock end

-- ---------- BeamMP events ----------
local sent = {}
_G.TriggerServerEvent = function(name, data)
  sent[#sent + 1] = { name = tostring(name), data = tostring(data) }
end
_G.AddEventHandler = function() end
_G.RemoveEventHandler = function() end

-- ---------- HUD bridge ----------
local guiEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    guiEvents[#guiEvents + 1] = { name = tostring(name), payload = payload }
  end,
}

-- ---------- BeamNG environment mocks ----------
local vehicle = nil
_G.be = {
  getPlayerVehicle = function() return vehicle end,
  getPlayerVehicleID = function() return vehicle and vehicle.getId and vehicle:getId() or nil end,
}
_G.getCameraTransform = function() return nil end
_G.extensions = {}

local setPaths = {}
local setPathCalls = {}
_G.core_groundMarkers = {
  setPath = function(path)
    setPaths[#setPaths + 1] = path
    setPathCalls[#setPathCalls + 1] = path
  end,
}

local vehicleActions = {}
_G.core_vehicleBridge = {
  executeAction = function(veh, action)
    vehicleActions[#vehicleActions + 1] = tostring(action)
  end,
}

-- map/scenetree just enough for load-time and road-picker fallback.
local mapData = { nodes = {} }
_G.map = { getMap = function() return mapData end }
_G.scenetree = {
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
}

-- ---------- seat occupants mock ----------
local seatLogs = { setCalls = {}, clearCalls = {}, getSeatsVeh = nil }
local seatState = {
  seats = {
    { seatId = "driver", isDriver = true, occupied = true },
    { seatId = "fl", isDriver = false, occupied = false },
    { seatId = "fr", isDriver = false, occupied = false },
  },
}
local seatOccupantsMock = {
  getSeats = function(vehId)
    seatLogs.getSeatsVeh = vehId
    return seatState.seats
  end,
  setDummyOccupant = function(vehId, seatId, weight)
    seatLogs.setCalls[#seatLogs.setCalls + 1] = {
      vehId = vehId, seatId = seatId, weight = weight,
    }
    return true
  end,
  clearDummyOccupant = function(vehId, seatId)
    seatLogs.clearCalls[#seatLogs.clearCalls + 1] = {
      kind = "one", vehId = vehId, seatId = seatId,
    }
  end,
  clearDummyOccupants = function(vehId)
    seatLogs.clearCalls[#seatLogs.clearCalls + 1] = {
      kind = "all", vehId = vehId,
    }
  end,
}
_G.gameplay_seatOccupants = seatOccupantsMock

-- ---------- core vehicles mock ----------
local coreVehiclesMock = nil
local lastVehDetailsId = nil

-- ---------- race marker mock ----------
local markerLogs = { created = {}, cleared = {}, applied = {}, updated = 0 }
local raceMarkerModule = {}
function raceMarkerModule.createRaceMarker(_, kind)
  local marker = {
    kind = kind,
    modeInfos = { final = {}, default = {} },
    info = nil,
    mode = nil,
  }
  function marker:createMarkers() self.created = true end
  function marker:setToCheckpoint(info)
    self.info = info
    markerLogs.applied[#markerLogs.applied + 1] = { marker = self, info = info }
  end
  function marker:setMode(mode) self.mode = mode end
  function marker:clearMarkers()
    self.cleared = true
    markerLogs.cleared[#markerLogs.cleared + 1] = self
  end
  function marker:update(dt) markerLogs.updated = markerLogs.updated + 1 end
  markerLogs.created[#markerLogs.created + 1] = marker
  return marker
end

-- ---------- mission route planner mock ----------
local missionPlannerMode = "detour"
local missionPlannerStats = { setup = 0, params = 0, created = 0 }
local function setMissionPlanner(mode)
  missionPlannerMode = mode or "detour"
  return missionPlannerStats
end
local function makeMissionPlanner()
  missionPlannerStats.created = missionPlannerStats.created + 1
  local planner = {}
  function planner:setRouteParams()
    missionPlannerStats.params = missionPlannerStats.params + 1
  end
  function planner:setupPathMulti(pts)
    missionPlannerStats.setup = missionPlannerStats.setup + 1
    local a, b = pts[1], pts[2]
    local dx, dy = b.x - a.x, b.y - a.y
    local straight = math.sqrt(dx * dx + dy * dy)
    local len = straight > 0 and straight or 1
    if missionPlannerMode == "detour" then
      local mx = (a.x + b.x) / 2 - dy / len * straight * 0.8
      local my = (a.y + b.y) / 2 + dx / len * straight * 0.8
      self.path = {
        { pos = vec(a.x, a.y, a.z) },
        { pos = vec(mx, my, a.z) },
        { pos = vec(b.x, b.y, b.z) },
      }
    elseif missionPlannerMode == "reversed" then
      local mx = (a.x + b.x) / 2 - dy / len * straight * 0.8
      local my = (a.y + b.y) / 2 + dx / len * straight * 0.8
      self.path = {
        { pos = vec(b.x, b.y, b.z) },
        { pos = vec(mx, my, a.z) },
        { pos = vec(a.x, a.y, a.z) },
      }
    elseif missionPlannerMode == "line" then
      self.path = {
        { pos = vec(a.x, a.y, a.z) },
        { pos = vec(b.x, b.y, b.z) },
      }
    elseif missionPlannerMode == "short_forward" then
      self.path = { { pos = vec(11, 0, 0) }, { pos = vec(31, 0, 0) } }
    elseif missionPlannerMode == "short_reverse" then
      self.path = { { pos = vec(31, 0, 0) }, { pos = vec(11, 0, 0) } }
    elseif missionPlannerMode == "short_bogus" then
      self.path = { { pos = vec(100, 0, 0) }, { pos = vec(120, 0, 0) } }
    else
      self.path = { { pos = vec(0, 0, 0) }, { pos = vec(10, 0, 0) } }
    end
  end
  return planner
end

_G.require = function(name)
  if name == "scenario/race_marker" then return raceMarkerModule end
  if name == "gameplay/seatOccupants" then return seatOccupantsMock end
  if name == "core/vehicles" then
    if coreVehiclesMock then return coreVehiclesMock end
    error("core/vehicles is not available")
  end
  if name == "gameplay_route_route" or name == "gameplay/route/route" then
    return makeMissionPlanner
  end
  error("module not found: " .. tostring(name))
end

-- ---------- debugDrawer mock ----------
local drawStats = { cylinders = 0 }
local function resetDrawStats()
  drawStats.cylinders = 0
end
_G.debugDrawer = {
  drawCylinder = function() drawStats.cylinders = drawStats.cylinders + 1 end,
  drawTextAdvanced = function() end,
  drawSphere = function() end,
}

-- ---------- gameplay POIs ----------
_G.getCurrentLevelIdentifier = function() return "test_level" end
_G.gameplay_rawPois = nil

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

-- ---------- helpers ----------
local vehicleCommands = {}
local function makeVehicle(opts)
  opts = opts or {}
  local v = {
    id = opts.id or "veh-42",
    model = opts.model or "covet",
    x = opts.x or 0, y = opts.y or 0, z = opts.z or 0,
    vx = opts.vx or 0, vy = opts.vy or 0, vz = opts.vz or 0,
    sectionDamage = opts.sectionDamage,
    deformation = opts.deformation,
  }
  function v:getId() return self.id end
  function v:getJBeamFilename() return self.model end
  function v:getPosition() return vec(self.x, self.y, self.z) end
  function v:getVelocity() return vec(self.vx, self.vy, self.vz) end
  function v:getDirectionVector() return vec(0, 1, 0) end
  function v:getSectionDamageSum() return self.sectionDamage end
  function v:getDeformation() return self.deformation or 0 end
  function v:queueLuaCommand(cmd) vehicleCommands[#vehicleCommands + 1] = tostring(cmd) end
  return v
end

local function runDoorCommand(cmd, names)
  local calls = {}
  local list = {}
  for _, name in ipairs(names or {}) do
    list[#list + 1] = {
      name = name,
      detachGroup = function() calls[#calls + 1] = tostring(name) .. ":detach" end,
      tryAttachGroupImpulse = function() calls[#calls + 1] = tostring(name) .. ":attach" end,
    }
  end
  local env = { controller = { getControllersByType = function() return list end } }
  setmetatable(env, { __index = _G })
  local chunk, err = load(cmd, "missionDoorCmd", "t", env)
  if not chunk then return nil, err end
  local ok, runErr = pcall(chunk)
  if not ok then return nil, runErr end
  return calls
end

local function resetState()
  M._resetMission()
  M._markerClear()
  sent = {}
  guiEvents = {}
  logs = {}
  vehicleActions = {}
  vehicleCommands = {}
  setPaths = {}
  setPathCalls = {}
  seatLogs.setCalls = {}
  seatLogs.clearCalls = {}
  seatLogs.getSeatsVeh = nil
  seatState.seats = {
    { seatId = "driver", isDriver = true, occupied = true },
    { seatId = "fl", isDriver = false, occupied = false },
    { seatId = "fr", isDriver = false, occupied = false },
  }
  markerLogs.created = {}
  markerLogs.cleared = {}
  markerLogs.applied = {}
  markerLogs.updated = 0
  drawStats.cylinders = 0
  fakeClock = 100
  vehicle = nil
  M._missionRouteMemory = nil
  M._missionRoutePlannerInstance = nil
  missionPlannerMode = "detour"
  missionPlannerStats.setup = 0
  missionPlannerStats.params = 0
  missionPlannerStats.created = 0
  _G.gameplay_rawPois = nil
  _G.core_vehicles = nil
  coreVehiclesMock = nil
  lastVehDetailsId = nil
  M.ui.markers = true
  M._markerState.checked = false
  M._markerState.module = nil
  M._markerState.failed = false
  M._markerState.diag = nil
  M._markerState.cp = nil
  M._markerState.cpKey = nil
  M._markerState.finish = nil
  M._markerState.finishKey = nil
  M._markerState.mission = nil
  M._markerState.missionKey = nil
  M._race.finishPos = nil
  M._race.raceActive = false
  M._race.localFinished = false
  M._race.checkpointsEnabled = false
  M._race.checkpoints = {}
  M._race.currentCpIdx = 1
  M._race.finishRadius = nil
  M._markerState.lastCpIdx = nil
  M._markerState.lastActive = nil
  M._markerState.lastFinishPos = nil
  M._markerState.lastRadius = nil
end

local function split(data)
  local parts = {}
  for token in (tostring(data) .. "|"):gmatch("([^|]*)|") do
    parts[#parts + 1] = token
  end
  return parts
end

local function countSent(name)
  local n = 0
  for _, item in ipairs(sent) do
    if item.name == name then n = n + 1 end
  end
  return n
end

local function sentData(name)
  local out = {}
  for _, item in ipairs(sent) do
    if item.name == name then out[#out + 1] = item.data end
  end
  return out
end

local function lastGui(name)
  for i = #guiEvents, 1, -1 do
    if guiEvents[i].name == name then return guiEvents[i].payload end
  end
  return nil
end

local function countGui(name)
  local n = 0
  for _, item in ipairs(guiEvents) do
    if item.name == name then n = n + 1 end
  end
  return n
end

local function approx(a, b)
  return type(a) == "number" and type(b) == "number" and math.abs(a - b) < 0.001
end

local function startTaxi(x, y, z)
  vehicle = vehicle or makeVehicle({ x = x, y = y, z = z })
  M.onMission(string.format("start|taxi|econom|Anna|%.1f|%.1f|%.1f",
    x or 100, y or 200, z or 5))
end

-- ===========================================================================
-- 1. offers / start / loaded / prompt / end / abandoned / profile
-- ===========================================================================
do
  resetState()
  M.onMission("offers|taxi|econom|Anna|120|10|20|5|Boris|300|30|40|6|Cid|600|50|60|7")
  local offers = lastGui("KunetskaMissionOffers")
  report("offers_emitted",
    offers ~= nil and offers.format == "taxi" and offers.tariff == "econom"
      and type(offers.offers) == "table" and #offers.offers == 3
      and offers.offers[1].passenger == "Anna" and approx(offers.offers[1].distance, 120)
      and approx(offers.offers[1].x, 10) and approx(offers.offers[1].y, 20) and approx(offers.offers[1].z, 5)
      and offers.offers[2].passenger == "Boris" and offers.offers[3].passenger == "Cid",
    offers and (tostring(offers.format) .. "/" .. tostring(offers.tariff) .. "/" .. tostring(#(offers.offers or {}))))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  local startHud = lastGui("KunetskaMission")
  local startPath = setPaths[#setPaths]
  report("start_activates_and_sets_gps",
    M._mission.active == true and M._mission.stage == "to_pickup"
      and M._mission.target and approx(M._mission.target.x, 100)
      and approx(M._mission.target.y, 200) and approx(M._mission.target.z, 5)
      and startPath and startPath[1] and approx(startPath[1].x, 100)
      and startHud and startHud.active == true and startHud.stage == "to_pickup",
    startPath and tostring(startPath[1] and startPath[1].x))

  resetState()
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("loaded|300|400|6|Магазин")
  local loadPath = setPaths[#setPaths]
  report("loaded_dropoff_and_taxi_dummy",
    M._mission.stage == "to_dropoff" and M._mission.prompt == nil
      and M._mission.destination == "Магазин"
      and M._mission.target and approx(M._mission.target.x, 300)
      and loadPath and loadPath[1] and approx(loadPath[1].x, 300)
      and #seatLogs.setCalls == 1 and seatLogs.setCalls[1].vehId == "veh-taxi"
      and seatLogs.setCalls[1].seatId == "fl" and seatLogs.setCalls[1].weight == 80
      and M._mission.passengerDummy and M._mission.passengerDummy.seatId == "fl",
    seatLogs.setCalls[1] and tostring(seatLogs.setCalls[1].seatId))

  resetState()
  vehicle = makeVehicle({ id = "veh-del", x = 0, y = 0, z = 0 })
  M.onMission("start|delivery|cargo|Cargo|100|200|5")
  M.onMission("loaded|300|400|6|Склад")
  report("loaded_delivery_no_dummy",
    M._mission.stage == "to_dropoff" and #seatLogs.setCalls == 0
      and M._mission.passengerDummy == nil,
    "sets=" .. tostring(#seatLogs.setCalls))

  resetState()
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("prompt|wait_loading")
  local loadingStage = M._mission.stage
  M.onMission("loaded|300|400|6|Магазин")
  local dummySet = M._mission.passengerDummy ~= nil
  M.onMission("prompt|wait_loading")
  report("prompt_wait_loading_stages_and_dummy_clear",
    loadingStage == "loading" and M._mission.prompt == "wait_loading"
      and dummySet and M._mission.stage == "unloading"
      and M._mission.passengerDummy == nil and #seatLogs.clearCalls == 1
      and seatLogs.clearCalls[1].seatId == "fl",
    tostring(loadingStage) .. "/" .. tostring(M._mission.stage) .. "/clears=" .. tostring(#seatLogs.clearCalls))

  resetState()
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("loaded|300|400|6|Магазин")
  M.onMission("end|150|5|1200|60|completed")
  local endHud = lastGui("KunetskaMission")
  report("end_resets_dummy",
    M._mission.active == false and M._mission.stage == nil
      and M._mission.passengerDummy == nil and #seatLogs.clearCalls == 1
      and endHud and endHud.active == false and endHud.ended == true
      and approx(endHud.score, 150) and approx(endHud.stars, 5)
      and endHud.reason == "completed",
    endHud and tostring(endHud.score) .. "/" .. tostring(endHud.reason))

  resetState()
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("loaded|300|400|6|Магазин")
  M.onMission("abandoned|passenger_left")
  local abHud = lastGui("KunetskaMission")
  report("abandoned_resets_dummy",
    M._mission.active == false and M._mission.passengerDummy == nil
      and #seatLogs.clearCalls == 1 and abHud and abHud.abandoned == true
      and abHud.reason == "passenger_left",
    abHud and tostring(abHud.abandoned) .. "/" .. tostring(abHud.reason))

  resetState()
  M.onMission("profile|10|250|4.5|3|1|econom")
  local prof = lastGui("KunetskaMissionProfile")
  report("profile_parses_avg_stars_and_streak",
    prof and prof.total == 10 and prof.score == 250 and prof.avg_stars == 4.5
      and prof.best_streak == 3 and prof.failures == 1 and prof.tariff == "econom"
      and prof.window == 0 and type(prof.history) == "table" and #prof.history == 0,
    prof and tostring(prof.avg_stars))

  resetState()
  M.onMission("profile|12|300|4.2|4|2|comfort|25|completed,5,120,1700000000;timeout,2,30,1700000100;broken;completed,abc,10,1;completed,4,80,1700000200")
  local profHist = lastGui("KunetskaMissionProfile")
  report("profile_parses_window_and_history",
    profHist and profHist.window == 25 and type(profHist.history) == "table"
      and #profHist.history == 3
      and profHist.history[1].reason == "completed" and profHist.history[1].stars == 5
      and profHist.history[1].score == 120 and profHist.history[1].ts == 1700000000
      and profHist.history[2].reason == "timeout" and profHist.history[2].stars == 2
      and profHist.history[2].score == 30 and profHist.history[2].ts == 1700000100
      and profHist.history[3].reason == "completed" and profHist.history[3].ts == 1700000200,
    profHist and (tostring(profHist.window) .. "/" .. tostring(#profHist.history)))

  resetState()
  M.onMission("profile|1|10|4.0|0|0|econom")
  local profOld = lastGui("KunetskaMissionProfile")
  report("profile_old_format_has_empty_history",
    profOld and profOld.window == 0 and type(profOld.history) == "table" and #profOld.history == 0,
    profOld and (tostring(profOld.window) .. "/" .. tostring(#(profOld.history or {}))))

  resetState()
  M.onMission("profile|12|300|4.2|4|2|comfort|25||80|5|90")
  local profRates = lastGui("KunetskaMissionProfile")
  local ratesOk = profRates ~= nil and approx(profRates.acceptance_rate, 80)
    and approx(profRates.cancellation_rate, 5) and approx(profRates.priority, 90)
  M.onMission("profile|1|10|4|0|0|econom|||bad|-5|250")
  local profBroken = lastGui("KunetskaMissionProfile")
  local brokenOk = profBroken ~= nil and approx(profBroken.acceptance_rate, 0)
    and approx(profBroken.cancellation_rate, 0) and approx(profBroken.priority, 100)
  M.onMission("profile|1|10|4|0|0|econom")
  local profMissing = lastGui("KunetskaMissionProfile")
  local missingOk = profMissing ~= nil and approx(profMissing.acceptance_rate, 0)
    and approx(profMissing.cancellation_rate, 0) and approx(profMissing.priority, 50)
  report("profile_rates_and_priority_defaults",
    ratesOk and brokenOk and missingOk,
    profRates and (tostring(profRates.acceptance_rate) .. "/"
      .. tostring(profRates.cancellation_rate) .. "/" .. tostring(profRates.priority)))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|comfort|Anna|100|200|5|300|400|6|Old Place|1000|90|500|0|0|67")
  M.onMission("loaded|300|400|6|Old Place")
  M._mission.arriveSent = true
  M._mission.arriveSentAt = 120
  guiEvents = {}
  setPaths = {}
  M.onMission("retarget|700|800|7|New Place|650")
  local retHud = lastGui("KunetskaMission")
  local retPath = setPaths[#setPaths] or {}
  local retOk = M._mission.active and M._mission.stage == "to_dropoff"
    and M._mission.dropoff and approx(M._mission.dropoff.x, 700)
    and approx(M._mission.dropoff.y, 800) and approx(M._mission.dropoff.z, 7)
    and M._mission.target and approx(M._mission.target.x, 700)
    and M._mission.destination == "New Place" and approx(M._mission.fare, 650)
    and M._mission.arriveSent == false and M._mission.arriveSentAt == nil
    and retPath[1] and approx(retPath[1].x, 700)
    and retHud and retHud.destination == "New Place" and approx(retHud.fare_estimate, 650)
    and M._markerState.missionKey == "700.0|800.0|7.0"

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|comfort|Anna|100|200|5|300|400|6|Old Place|1000|90|500|0|0|67")
  M.onMission("prompt|wait_loading")
  M.onMission("retarget|710|810|8|Loading Place|700")
  local retLoadingOk = M._mission.stage == "loading" and M._mission.active
    and M._mission.dropoff and approx(M._mission.dropoff.x, 710)
    and approx(M._mission.dropoff.y, 810) and approx(M._mission.dropoff.z, 8)
    and M._mission.target and approx(M._mission.target.x, 100)
    and M._mission.destination == "Loading Place" and approx(M._mission.fare, 700)
    and M._mission.arriveSent == false and M._mission.arriveSentAt == nil
  report("retarget_updates_dropoff_fare_gps_keeps_stage",
    retOk and retLoadingOk,
    "dropOk=" .. tostring(retOk) .. " loadingOk=" .. tostring(retLoadingOk))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|comfort|Anna|100|200|5|300|400|6|Old Place|1000|90|500|0|0|67")
  local noDeadlineBeforeLoaded = M._mission.tripDeadline == nil
  M.onMission("retarget|350|450|7|Before Loaded|600|80")
  local retargetBeforeLoaded = approx(M._mission.tripLimit, 80)
    and M._mission.tripDeadline == nil
  M.onMission("loaded|350|450|7|Before Loaded")
  local loadedDeadline = approx(M._mission.tripDeadline, 180)
  fakeClock = 110
  guiEvents = {}
  M.onMission("retarget|700|800|7|New Place|650|95")
  local retTargetHud = lastGui("KunetskaMission")
  local retargetTripOk = noDeadlineBeforeLoaded and retargetBeforeLoaded and loadedDeadline
    and approx(M._mission.tripLimit, 95)
    and approx(M._mission.tripDeadline, 205)
    and retTargetHud and retTargetHud.timer_kind == "trip"
    and retTargetHud.timer_left > 94 and retTargetHud.timer_left <= 95
  report("retarget_updates_trip_limit_and_deadline",
    retargetTripOk,
    "before=" .. tostring(retargetBeforeLoaded) .. " loaded="
      .. tostring(M._mission.tripDeadline))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-leg", x = 0, y = 0, z = 0 })
  M.onMission("start|delivery|cargo|Cargo|100|200|5|300|400|6|First|1000|90|500|0|0|60|30")
  M.onMission("loaded|300|400|6|First")
  local tripDeadlineBefore = M._mission.tripDeadline
  M.onMission("prompt|wait_loading")
  M._mission.doorStartedAt = 110
  M._mission.doorOpenSent = true
  M._mission.doorCloseSent = true
  M._mission.doorRetries = 2
  M._mission.doorRetryAt = 150
  M._mission.arriveSent = true
  M._mission.arriveSentAt = 120
  fakeClock = 110
  guiEvents = {}
  setPaths = {}
  M.onMission("leg|900|1000|8|Second Stop")
  local legHud = lastGui("KunetskaMission")
  local legPath = setPaths[#setPaths] or {}
  local legOk = M._mission.stage == "to_dropoff"
    and M._mission.dropoff and approx(M._mission.dropoff.x, 900)
    and approx(M._mission.dropoff.y, 1000) and approx(M._mission.dropoff.z, 8)
    and M._mission.target == M._mission.dropoff
    and M._mission.destination == "Second Stop"
    and M._mission.arriveSent == false and M._mission.arriveSentAt == nil
    and M._mission.doorStartedAt == nil and M._mission.doorOpenSent == false
    and M._mission.doorCloseSent == false and M._mission.doorRetries == 0
    and M._mission.doorRetryAt == nil and M._mission.loadDeadline == nil
    and M._mission.prompt == nil
    and approx(M._mission.tripDeadline, tripDeadlineBefore)
    and legPath[1] and approx(legPath[1].x, 900)
    and legHud and legHud.destination == "Second Stop"
    and legHud.timer_kind == "trip"
  report("leg_advances_multistop_keeps_trip_deadline",
    legOk,
    "stage=" .. tostring(M._mission.stage) .. " deadline="
      .. tostring(M._mission.tripDeadline) .. " before=" .. tostring(tripDeadlineBefore))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  startTaxi(100, 200, 5)
  M.onMission("state|4|90|12|damage:5;harsh:0.5")
  local penHud = lastGui("KunetskaMission")
  report("state_event_penalties",
    M._mission.penalties == "damage:5;harsh:0.5"
      and penHud ~= nil and penHud.stars == 4 and penHud.score == 90
      and penHud.penalties == "damage:5;harsh:0.5",
    penHud and tostring(penHud.penalties))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  M.onMission("start|taxi|econom|Anna|100|200|5|300|400|6|Dest|1000|90|500")
  guiEvents = {}
  M.onMission("state|4|90|12|damage:5|370")
  local fareHud = lastGui("KunetskaMission")
  local stateFareOk = approx(M._mission.fare, 370)
    and fareHud ~= nil and approx(fareHud.fare_estimate, 370)
  M.onMission("state|4|90|12|damage:5|0")
  local stateFareKept = approx(M._mission.fare, 370)
  report("state_event_updates_fare_base", stateFareOk and stateFareKept,
    fareHud and tostring(fareHud.fare_estimate))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  startTaxi(100, 200, 5)
  M.onMission("end|150|4|1200|60|completed|damage:5;late:1")
  local penEnd = lastGui("KunetskaMission")
  report("end_event_carries_penalties",
    penEnd and penEnd.penalties == "damage:5;late:1"
      and M._mission.penalties == "",
    penEnd and tostring(penEnd.penalties))

  resetState()
  M.onMission("offers|delivery|cargo|501|Cargo A|Start|End|1|2|3|4|5|6|1000|120|420|1|850|502|Cargo B|P2|D2|10|20|30|40|50|60|1500|180|500|0|0")
  local newOffers = lastGui("KunetskaMissionOffers")
  report("offers_15_fields_weight_kg",
    newOffers ~= nil and type(newOffers.offers) == "table" and #newOffers.offers == 2
      and newOffers.offers[1].order_id == "501"
      and newOffers.offers[1].passenger == "Cargo A"
      and newOffers.offers[1].pickup_label == "Start"
      and newOffers.offers[1].destination == "End"
      and approx(newOffers.offers[1].fare, 420)
      and newOffers.offers[1].urgent == true
      and approx(newOffers.offers[1].weight_kg, 850)
      and newOffers.offers[2].passenger == "Cargo B"
      and approx(newOffers.offers[2].weight_kg, 0),
    newOffers and (tostring(#(newOffers.offers or {})) .. "/"
      .. tostring(newOffers.offers[1] and newOffers.offers[1].weight_kg)))

  resetState()
  M.onMission("offers|taxi|econom|1|Anna|Start|End|10|20|30|40|50|60|1200|90|500|0")
  local oldOffers = lastGui("KunetskaMissionOffers")
  report("offers_14_fields_compat",
    oldOffers ~= nil and type(oldOffers.offers) == "table" and #oldOffers.offers == 1
      and oldOffers.offers[1].order_id == "1"
      and oldOffers.offers[1].passenger == "Anna"
      and approx(oldOffers.offers[1].fare, 500)
      and oldOffers.offers[1].urgent == false
      and approx(oldOffers.offers[1].weight_kg, 0),
    oldOffers and tostring(oldOffers.offers[1] and oldOffers.offers[1].passenger))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|delivery|cargo|Boxes|100|200|5|300|400|6|Dest|1200|90|500|0|60|120|30|25|450")
  local startNewHud = lastGui("KunetskaMission")
  local startNewOk = approx(M._mission.waitSoftLimit, 25)
    and approx(M._mission.weightKg, 450)
    and approx(M._mission.waitDeadline, 160)
    and approx(M._mission.waitSoftDeadline, 125)
    and startNewHud and startNewHud.active == true
    and approx(startNewHud.weight_kg, 450)
    and approx(startNewHud.wait_bonus, 0)
    and startNewHud.timer_kind == "wait" and approx(startNewHud.timer_left, 25)
  guiEvents = {}
  fakeClock = 126
  M._emitMissionHud()
  local graceHud = lastGui("KunetskaMission")
  local graceOk = graceHud and graceHud.timer_kind == "grace"
    and approx(graceHud.timer_left, 34)
  report("start_wait_soft_and_weight", startNewOk and graceOk,
    "start=" .. tostring(startNewOk) .. " grace=" .. tostring(graceHud and graceHud.timer_kind)
      .. "/" .. tostring(graceHud and graceHud.timer_left))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5|300|400|6|Dest|1000|90|400|0|50|80|20")
  local oldStartHud = lastGui("KunetskaMission")
  local oldStartOk = approx(M._mission.waitSoftLimit, 0)
    and approx(M._mission.weightKg, 0)
    and M._mission.waitSoftDeadline == nil
    and oldStartHud and approx(oldStartHud.weight_kg, 0)
    and oldStartHud.timer_kind == "wait" and approx(oldStartHud.timer_left, 50)
  M.onMission("start|taxi|econom|Anna|100|200|5|300|400|6|Dest|1000|90|400|0|50|80|20|15")
  local softOnlyOk = approx(M._mission.waitSoftLimit, 15)
    and approx(M._mission.weightKg, 0)
    and approx(M._mission.waitSoftDeadline, 115)
    and approx(lastGui("KunetskaMission").timer_left, 15)
  report("start_old_and_19_field_compat", oldStartOk and softOnlyOk,
    "old=" .. tostring(oldStartOk) .. " soft=" .. tostring(softOnlyOk))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  startTaxi(100, 200, 5)
  M.onMission("state|5|120|3|damage:2|400|35")
  local bonusHud = lastGui("KunetskaMission")
  local bonusOk = approx(M._mission.waitBonus, 35)
    and bonusHud and approx(bonusHud.wait_bonus, 35)
    and approx(bonusHud.fare_estimate, 400)
  M.onMission("state|5|120|3|damage:2|400|0")
  local bonusCleared = approx(M._mission.waitBonus, 0)
    and approx(lastGui("KunetskaMission").wait_bonus, 0)
  M.onMission("state|5|120|3|damage:2|400")
  local bonusOld = approx(M._mission.waitBonus, 0)
  report("state_wait_bonus", bonusOk and bonusCleared and bonusOld,
    bonusHud and tostring(bonusHud.wait_bonus))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|delivery|cargo|Cargo|100|200|5|300|400|6|Old|1000|90|500|0|50|80|20|15|300")
  M.onMission("loaded|300|400|6|Dest|55")
  local loadedTripOk = approx(M._mission.tripLimit, 55)
    and approx(M._mission.tripDeadline, 155)
    and M._mission.waitDeadline == nil and M._mission.waitSoftDeadline == nil
    and approx(M._mission.weightKg, 300)
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|delivery|cargo|Cargo|100|200|5|300|400|6|Old|1000|90|500|0|50|80|20|15|300")
  M.onMission("loaded|300|400|6|Dest")
  local loadedLegacyOk = approx(M._mission.tripLimit, 80)
    and approx(M._mission.tripDeadline, 180)
  report("loaded_trip_sec_field", loadedTripOk and loadedLegacyOk,
    tostring(M._mission.tripLimit) .. "/" .. tostring(M._mission.tripDeadline))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|delivery|cargo|Boxes|100|200|5|300|400|6|Dest|1200|90|500|0|60|120|30|25|450")
  M.onMission("state|5|10|0||400|25")
  M.onMission("offers|delivery|cargo|501|Cargo A|Start|End|1|2|3|4|5|6|1000|120|420|0|850")
  local offerResetOk = approx(M._mission.weightKg, 0)
    and approx(M._mission.waitSoftLimit, 0)
    and approx(M._mission.waitBonus, 0)
    and M._mission.waitSoftDeadline == nil
  report("offers_reset_clears_mission_extras", offerResetOk,
    tostring(M._mission.weightKg) .. "/" .. tostring(M._mission.waitBonus))
end

-- ===========================================================================
-- 2. Road point requests / POI names
-- ===========================================================================
do
  resetState()
  sent = {}
  M.onMission("request_point|pickup|200|3000|10|20|123")
  local pts = sentData("ke_mission_point")
  local rings = { { 200, 500 }, { 500, 1200 }, { 1200, 3000 } }
  local allZ = true
  for _, raw in ipairs(pts) do
    local parts = split(raw)
    if #parts < 4 or not approx(tonumber(parts[3]), 123) then allZ = false end
  end
  report("request_point_pickup_three_calls",
    #pts == 3 and allZ, "calls=" .. tostring(#pts))

  resetState()
  sent = {}
  M.onMission("request_point|dropoff|500|3000|10|20|55")
  local drops = sentData("ke_mission_point")
  local dparts = drops[1] and split(drops[1])
  report("request_point_dropoff_one_call",
    #drops == 1 and dparts and approx(tonumber(dparts[3]), 55),
    "calls=" .. tostring(#drops))

  resetState()
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        { markerInfo = { bigmapMarker = { pos = { x = 1000, y = 1000, z = 0 }, name = "Far" } } },
        { markerInfo = { bigmapMarker = { pos = { x = 12, y = 20, z = 0 }, name = "Station|Central\nLine" } } },
      }
    end,
  }
  local label = M._missionPoiName(10, 20, 0)
  report("poi_name_substituted_and_pipe_cleaned",
    label == "Station Central Line" and not label:find("|", 1, true)
      and not label:find("\n", 1, true),
    label)

  local originalPoi = M._missionPoiName
  M._missionPoiName = function() return "Main Street" end
  sent = {}
  M.onMission("request_point|dropoff|500|3000|10|20|55")
  local labelled = sentData("ke_mission_point")[1] or ""
  M._missionPoiName = originalPoi
  local verified = labelled:sub(-#"|Main Street") == "|Main Street"
  report("poi_name_used_in_sent_point", verified, labelled)

  resetState()
  sent = {}
  M.onMission("request_route|200|3000|100|200|5")
  local routesSent = sentData("ke_mission_route")
  local routeShape = #routesSent == 3
  for _, raw in ipairs(routesSent) do
    local parts = split(raw)
    if #parts < 10 then routeShape = false end
    local dist = tonumber(parts[9]) or 0
    local eta = tonumber(parts[10]) or 0
    if dist < 50 or eta < 10 then routeShape = false end
  end
  report("route_request_contributes_three_routes",
    routeShape, "sent=" .. tostring(#routesSent))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  local originalRoutePick = M._missionRoutePickCandidate
  local avoidLog = {}
  M._missionRoutePickCandidate = function(cands, mem, opts)
    local avoid = not (opts and opts.avoid == false)
    avoidLog[#avoidLog + 1] = avoid and "avoid" or "open"
    if avoid then return nil end
    if opts and opts.pickup then return { x = 1000, y = 0, z = 0 } end
    return { x = 0, y = 0, z = 0 }
  end
  M.onMission("request_route|200|3000|0|0|0")
  M._missionRoutePickCandidate = originalRoutePick
  local attemptPatternOk = #avoidLog == 12
  for ring = 0, 2 do
    local base = ring * 4
    if avoidLog[base + 1] ~= "avoid" or avoidLog[base + 2] ~= "avoid"
        or avoidLog[base + 3] ~= "open" or avoidLog[base + 4] ~= "open" then
      attemptPatternOk = false
    end
  end
  local attemptRoutes = #sentData("ke_mission_route")
  report("route_attempts_diversify_avoid_then_open",
    attemptPatternOk and attemptRoutes == 3,
    table.concat(avoidLog, ",") .. " routes=" .. tostring(attemptRoutes))

  resetState()
  vehicle = makeVehicle({ x = 1000, y = 2000, z = 5 })
  local function firstRouteCheck()
    sent = {}
    M.onMission("request_route|200|3000|0|0|0")
    local raw = sentData("ke_mission_route")[1] or ""
    local parts = split(raw)
    local px, py = tonumber(parts[1]) or 0, tonumber(parts[2]) or 0
    local dx, dy = tonumber(parts[5]) or 0, tonumber(parts[6]) or 0
    local dist = tonumber(parts[9]) or 0
    local straight = math.sqrt((dx - px) ^ 2 + (dy - py) ^ 2)
    return straight, dist, #sentData("ke_mission_route")
  end
  setMissionPlanner("detour")
  local straightDetour, distDetour, countDetour = firstRouteCheck()
  setMissionPlanner("reversed")
  local straightReversed, distReversed = firstRouteCheck()
  setMissionPlanner("bogus")
  local straightBogus, distBogus = firstRouteCheck()
  report("route_planner_validated_and_reversed",
    countDetour == 3 and straightDetour > 100
      and distDetour > straightDetour * 1.35 and distDetour < straightDetour * 2.2
      and distReversed > straightReversed * 1.35
      and math.abs(distBogus - straightBogus * 1.3) <= 2,
    string.format("count=%d straight=%.0f detour=%.0f rev=%.0f bogus=%.0f fallback=%.0f",
      countDetour, straightDetour, distDetour, distReversed, distBogus, straightBogus * 1.3))

  resetState()
  report("short_route_endpoint_orientation_not_reversed",
    (function()
      local a = { x = 0, y = 0, z = 0 }
      local b = { x = 20, y = 0, z = 0 }
      setMissionPlanner("short_forward")
      local dForward, okForward = M._missionRouteBetween(a, b, 4.0)
      setMissionPlanner("short_reverse")
      local dReverse, okReverse = M._missionRouteBetween(a, b, 4.0)
      setMissionPlanner("short_bogus")
      local dBogus, okBogus = M._missionRouteBetween(a, b, 4.0)
      return okForward and okReverse and okForward == true and okReverse == true
        and math.abs(dForward - 20) < 0.01 and math.abs(dReverse - 20) < 0.01
        and okBogus == false and math.abs(dBogus - 26) < 0.01
    end)(),
    "forward=" .. tostring(M._missionRouteBetween({ x = 0, y = 0, z = 0 }, { x = 20, y = 0, z = 0 }, 4.0)))

  resetState()
  local sym1 = M._missionRouteKey(120, 240, 1450, 2700)
  local sym2 = M._missionRouteKey(1450, 2700, 120, 240)
  local sym3 = M._missionRouteKey(120, 240, 1500, 3000)
  local pt1 = M._missionRoutePointKey(130, 290)
  local pt2 = M._missionRoutePointKey(10, 200)
  local pt3 = M._missionRoutePointKey(400, 290)
  report("route_key_symmetric_and_grid",
    sym1 == sym2 and sym1 ~= sym3 and pt1 == pt2 and pt1 ~= pt3,
    tostring(sym1) .. " / " .. tostring(sym3) .. " / " .. tostring(pt1) .. " / " .. tostring(pt3))

  resetState()
  M._missionRouteEnsureMemory()
  for i = 1, 25 do
    M._missionRouteRemember(
      { x = i * 4000, y = 0, z = 0 },
      { x = i * 4000 + 1000, y = 0, z = 0 })
  end
  local memTrim = M._missionRouteMemory
  local trimOk = memTrim ~= nil and #memTrim.pairs == 20 and #memTrim.points == 48
    and not M._missionRouteContains(memTrim.pairs, M._missionRouteKey(4000, 0, 5000, 0))
    and M._missionRouteContains(memTrim.pairs, M._missionRouteKey(100000, 0, 101000, 0))
    and M._missionRouteContains(memTrim.points, M._missionRoutePointKey(101000, 0))
    and not M._missionRouteContains(memTrim.points, M._missionRoutePointKey(4000, 0))
  report("route_memory_trims_pairs_and_points",
    trimOk,
    memTrim and (tostring(#memTrim.pairs) .. "/" .. tostring(#memTrim.points)))

  resetState()
  M._missionRouteRemember({ x = 100, y = 200, z = 0 }, { x = 900, y = 1000, z = 0 })
  local memBefore = M._missionRouteMemory
  local mapBefore = memBefore and memBefore.map
  local hadBefore = memBefore ~= nil and #memBefore.pairs == 1 and #memBefore.points == 2
  local oldLevelFn = getCurrentLevelIdentifier
  _G.getCurrentLevelIdentifier = function() return "other_level" end
  M._missionRouteEnsureMemory()
  local memAfter = M._missionRouteMemory
  _G.getCurrentLevelIdentifier = oldLevelFn
  report("route_memory_resets_on_map_change",
    hadBefore and memAfter ~= nil and #memAfter.pairs == 0 and #memAfter.points == 0
      and memAfter.map ~= mapBefore,
    tostring(hadBefore) .. "/" .. tostring(memAfter and #memAfter.pairs)
      .. "/" .. tostring(memAfter and #memAfter.points))

  resetState()
  local originalMapData = mapData
  local mdA = { mapName = "CacheA", nodes = { a = {} } }
  mapData = mdA
  local keyA1 = M._missionMapKey()
  mdA.nodes.b = {}
  local keyA2 = M._missionMapKey()
  local mdB = { mapName = "CacheB", nodes = {} }
  mapData = mdB
  local keyB = M._missionMapKey()
  mapData = originalMapData
  local keyRestored = M._missionMapKey()
  report("map_key_cached_by_mapdata_identity",
    keyA1 == keyA2 and keyB ~= keyA1 and keyRestored ~= keyB,
    tostring(keyA1) .. " / " .. tostring(keyB) .. " / " .. tostring(keyRestored))

  resetState()
  local cands = {
    { x = 100, y = 100, z = 0 },
    { x = 5000, y = 100, z = 0 },
    { x = 9000, y = 100, z = 0 },
  }
  local originalPoiPick = M._missionPoiName
  M._missionPoiName = function(x)
    if x == 5000 then return "Main Street" end
    return ""
  end
  local memEmpty = { pairs = {}, points = {} }
  local pickedPoi = M._missionRoutePickCandidate(cands, memEmpty, { avoid = false })
  local memRecent = {
    pairs = {},
    points = {
      M._missionRoutePointKey(100, 100),
      M._missionRoutePointKey(5000, 100),
      M._missionRoutePointKey(9000, 100),
    },
  }
  local avoided = M._missionRoutePickCandidate(cands, memRecent, { avoid = true })
  local fallbackPick = M._missionRoutePickCandidate(cands, memRecent, { avoid = false })
  M._missionPoiName = originalPoiPick
  report("route_candidate_prefers_poi_and_falls_back",
    pickedPoi ~= nil and pickedPoi.x == 5000 and avoided == nil
      and fallbackPick ~= nil and fallbackPick.x ~= nil,
    "poi=" .. tostring(pickedPoi and pickedPoi.x)
      .. " avoided=" .. tostring(avoided ~= nil)
      .. " fallback=" .. tostring(fallbackPick and fallbackPick.x))

  resetState()
  local originalPoiPick2 = M._missionPoiName
  M._missionPoiName = function() return "" end
  local memPair = {
    pairs = { M._missionRouteKey(0, 0, 2000, 0) },
    points = {},
  }
  local pickedDrop = M._missionRoutePickCandidate(
    { { x = 2000, y = 0, z = 0 }, { x = 6000, y = 0, z = 0 } },
    memPair, { avoid = true, pickup = { x = 0, y = 0, z = 0 } })
  M._missionPoiName = originalPoiPick2
  report("route_candidate_avoids_recent_pair",
    pickedDrop ~= nil and pickedDrop.x == 6000,
    tostring(pickedDrop and pickedDrop.x))

  resetState()
  sent = {}
  M.onMission("request_route|200|3000|100|200|5")
  local memReq = M._missionRouteMemory
  report("route_request_remembers_offered_pairs",
    memReq ~= nil and #memReq.pairs >= 1 and #memReq.pairs <= 3
      and #memReq.points >= 2 and #memReq.points <= 48,
    memReq and (tostring(#memReq.pairs) .. "/" .. tostring(#memReq.points)))

  resetState()
  local offer1 = "101|Anna|Start POI|End POI|150|200|5|750|200|5|1100|95|456|1"
  local offer2 = "102|Boris|Start 2|End 2|160|210|5|760|210|5|900|80|300|0"
  M.onMission("offers|taxi|comfort|" .. offer1 .. "|" .. offer2)
  local marketOffers = lastGui("KunetskaMissionOffers")
  local mo = marketOffers and marketOffers.offers or {}
  report("offers_market_fields_parsed",
    #mo == 2 and mo[1].order_id == "101" and mo[1].pickup_label == "Start POI"
      and mo[1].destination == "End POI" and mo[1].dx == 750 and mo[1].dy == 200
      and mo[1].dz == 5 and mo[1].eta == 95 and mo[1].fare == 456 and mo[1].urgent == true
      and mo[2].order_id == "102" and mo[2].urgent == false and mo[2].fare == 300,
    "count=" .. tostring(#mo) .. " fare=" .. tostring(mo[1] and mo[1].fare))

  resetState()
  local hudCountBefore = countGui("KunetskaMissionOffers")
  M.onMission("offers|taxi|comfort|")
  local emptyOffers = lastGui("KunetskaMissionOffers")
  report("offers_empty_clears_cards",
    emptyOffers ~= nil and #(emptyOffers.offers or {}) == 0,
    "events=" .. tostring(countGui("KunetskaMissionOffers") - hudCountBefore))

  resetState()
  M.onMission("offers|taxi|econom|A|1|2|3|4")
  local malformedOne = lastGui("KunetskaMissionOffers")
  local malformedOk = malformedOne ~= nil and #(malformedOne.offers or {}) == 0
  M.onMission("offers|taxi|econom|A|1|2|3|4|B|5|6|7|8")
  local malformedTwo = lastGui("KunetskaMissionOffers")
  malformedOk = malformedOk and malformedTwo ~= nil and #(malformedTwo.offers or {}) == 0
  M.onMission("offers|taxi|econom|id1|A|S|E|10|20|5|30|40|5|100|20|50|0|extra|junk")
  local malformedNew = lastGui("KunetskaMissionOffers")
  malformedOk = malformedOk and malformedNew ~= nil and #(malformedNew.offers or {}) == 0
  report("malformed_offers_are_not_parsed_as_legacy", malformedOk,
    "one=" .. tostring(malformedOne and #(malformedOne.offers or {}))
      .. " two=" .. tostring(malformedTwo and #(malformedTwo.offers or {}))
      .. " new=" .. tostring(malformedNew and #(malformedNew.offers or {})))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  startTaxi(100, 200, 5)
  M.onMission("state|3|140|55")
  local stateHud = lastGui("KunetskaMission")
  report("state_event_updates_stars_and_score",
    stateHud ~= nil and stateHud.active == true and stateHud.stars == 3
      and stateHud.score == 140,
    stateHud and (tostring(stateHud.stars) .. "/" .. tostring(stateHud.score)))

  resetState()
  vehicle = makeVehicle({ x = 1000, y = 2000, z = 5 })
  sent = {}
  M.onMission("request_route|200|3000|0|0|0")
  local picked = sentData("ke_mission_route")
  local firstParts = picked[1] and split(picked[1]) or {}
  local px = tonumber(firstParts[1]) or 0
  local py = tonumber(firstParts[2]) or 0
  local vdx, vdy = px - 1000, py - 2000
  local vdist = math.sqrt(vdx * vdx + vdy * vdy)
  report("pick_routes_uses_driven_car_position",
    #picked == 3 and vdist >= 180 and vdist <= 520,
    "count=" .. tostring(#picked) .. " dist=" .. tostring(vdist))

  resetState()
  fakeClock = 100
  M.onMission("start|taxi|comfort|Anna|150|200|5|750|200|5|End POI|1100|95|456|1|47|67")
  local extHud = lastGui("KunetskaMission")
  local startOk = M._mission.active and M._mission.dropoff
    and approx(M._mission.dropoff.x, 750) and M._mission.destination == "End POI"
    and approx(M._mission.fare, 456) and M._mission.urgent == true
    and approx(M._mission.waitLimit, 47) and approx(M._mission.tripLimit, 67)
    and extHud and approx(extHud.fare_estimate, 456) and extHud.urgent == true
    and extHud.timer_kind == "wait" and extHud.timer_left > 46 and extHud.timer_left <= 47
  fakeClock = 130
  M._emitMissionHud()
  local waitHud = lastGui("KunetskaMission")
  local waitTicks = waitHud and waitHud.timer_kind == "wait" and waitHud.timer_left <= 17.1
  M.onMission("prompt|wait_loading")
  local loadingHud = lastGui("KunetskaMission")
  local waitStopped = loadingHud and loadingHud.timer_kind == "" and M._mission.waitDeadline == nil
  M.onMission("loaded|750|200|5|End POI")
  fakeClock = 140
  M._emitMissionHud()
  local tripHud = lastGui("KunetskaMission")
  report("start_extended_fields_and_timers",
    startOk and waitTicks and waitStopped and tripHud
      and tripHud.timer_kind == "trip" and tripHud.timer_left > 56 and tripHud.timer_left <= 57
      and approx(M._mission.fare, 456),
    tostring(startOk) .. "/" .. tostring(waitTicks) .. "/" .. tostring(waitStopped))

  resetState()
  fakeClock = 100
  M.onMission("start|taxi|comfort|Anna|150|200|5|750|200|5|End POI|1100|95|456|1|47|67|30")
  local startLoadHud = lastGui("KunetskaMission")
  local loadFieldOk = approx(M._mission.loadLimit, 30) and M._mission.loadDeadline == nil
    and startLoadHud and startLoadHud.timer_kind == "wait"
  fakeClock = 120
  M.onMission("prompt|wait_loading")
  local loadStartHud = lastGui("KunetskaMission")
  local loadStartOk = M._mission.stage == "loading"
    and approx(M._mission.loadDeadline, 150)
    and loadStartHud and loadStartHud.timer_kind == "load"
    and loadStartHud.timer_left > 29 and loadStartHud.timer_left <= 30
  fakeClock = 135
  M._emitMissionHud()
  local loadTickHud = lastGui("KunetskaMission")
  local loadTickOk = loadTickHud and loadTickHud.timer_kind == "load"
    and approx(loadTickHud.timer_left, 15)
  M.onMission("loaded|750|200|5|End POI")
  local loadedClearsLoad = M._mission.loadDeadline == nil
    and M._mission.stage == "to_dropoff"
  local loadedHud = lastGui("KunetskaMission")
  local loadedTripOk = loadedHud and loadedHud.timer_kind == "trip"
    and approx(loadedHud.timer_left, 67)
  fakeClock = 136
  M.onMission("prompt|wait_loading")
  local unloadHud = lastGui("KunetskaMission")
  local loadPriority = M._mission.stage == "unloading"
    and M._mission.loadDeadline ~= nil and M._mission.tripDeadline ~= nil
    and unloadHud and unloadHud.timer_kind == "load"
    and unloadHud.timer_left > 29 and unloadHud.timer_left <= 30
  M.onMission("end|150|5|1200|60|completed")
  local endClearsLoad = M._mission.loadDeadline == nil
  report("loading_timeout_load_timer_and_trip_priority",
    loadFieldOk and loadStartOk and loadTickOk and loadedClearsLoad and loadedTripOk
      and loadPriority and endClearsLoad,
    tostring(loadFieldOk) .. "/" .. tostring(loadStartOk) .. "/" .. tostring(loadTickOk)
      .. "/" .. tostring(loadedClearsLoad) .. "/" .. tostring(loadedTripOk)
      .. "/" .. tostring(loadPriority) .. "/" .. tostring(endClearsLoad))

  resetState()
  fakeClock = 200
  M.onMission("start|delivery|cargo|Cargo|100|200|5|300|400|6|Склад|1000|90|500|0|0|0|20")
  M.onMission("prompt|wait_loading")
  local delLoadHud = lastGui("KunetskaMission")
  local delLoadStart = M._mission.stage == "loading"
    and approx(M._mission.loadDeadline, 220)
    and delLoadHud and delLoadHud.timer_kind == "load"
    and delLoadHud.timer_left > 19 and delLoadHud.timer_left <= 20
  fakeClock = 205
  M._emitMissionHud()
  local delLoadTick = lastGui("KunetskaMission")
  M.onMission("loaded|300|400|6|Склад")
  local delCleared = M._mission.loadDeadline == nil and M._mission.tripDeadline == nil
    and M._mission.stage == "to_dropoff"
  M.onMission("prompt|wait_loading")
  local unloadLoadHud = lastGui("KunetskaMission")
  local unloadLoadOk = M._mission.stage == "unloading"
    and approx(M._mission.loadDeadline, 225)
    and unloadLoadHud and unloadLoadHud.timer_kind == "load"
    and unloadLoadHud.timer_left > 19 and unloadLoadHud.timer_left <= 20
  M.onMission("abandoned|timeout")
  local abClearsLoad = M._mission.loadDeadline == nil
  report("loading_timeout_unloading_and_reset",
    delLoadStart and delLoadTick and delLoadTick.timer_kind == "load"
      and delLoadTick.timer_left > 14 and delLoadTick.timer_left <= 15
      and delCleared and unloadLoadOk and abClearsLoad,
    tostring(delLoadStart) .. "/" .. tostring(delCleared) .. "/"
      .. tostring(unloadLoadOk) .. "/" .. tostring(abClearsLoad))

  resetState()
  fakeClock = 300
  M.onMission("start|delivery|cargo|Cargo|100|200|5|300|400|6|Склад|1000|90|500|0|0|0")
  local noLoadField = approx(M._mission.loadLimit, 0)
  M.onMission("prompt|wait_loading")
  local noLoadHud = lastGui("KunetskaMission")
  report("loading_timer_off_without_18th_field",
    noLoadField and M._mission.loadDeadline == nil and noLoadHud
      and noLoadHud.timer_kind == "",
    tostring(noLoadField) .. "/" .. tostring(M._mission.loadLimit)
      .. "/" .. tostring(noLoadHud and noLoadHud.timer_kind))
end

-- ===========================================================================
-- 3. ke_mission_start HP + model sanitizing
-- ===========================================================================
do
  resetState()
  vehicle = makeVehicle({ id = "veh-hp", model = "covet", x = 0, y = 0, z = 0 })
  _G.core_vehicles = {
    getVehicleDetails = function(id)
      lastVehDetailsId = id
      return { configs = { Power = 247.6 } }
    end,
  }
  sent = {}
  local ok = M.ke_mission_start("taxi")
  local call = sent[1]
  report("mission_start_hp_from_core_vehicles",
    ok == true and call and call.name == "ke_mission_start"
      and call.data == "taxi|248|covet" and lastVehDetailsId == "veh-hp",
    call and call.data)

  resetState()
  vehicle = makeVehicle({ id = "veh-hp", model = "covet", x = 0, y = 0, z = 0 })
  sent = {}
  local ok2 = M.ke_mission_start("delivery")
  report("mission_start_hp_fallback_150",
    ok2 == true and sent[1] and sent[1].data == "delivery|150|covet",
    sent[1] and sent[1].data)

  resetState()
  vehicle = makeVehicle({ id = "veh-hp", model = "my | weird\tmodel", x = 0, y = 0, z = 0 })
  sent = {}
  M.ke_mission_start("taxi")
  local parts = split(sent[1] and sent[1].data or "")
  report("mission_start_model_sanitized",
    #parts == 3 and parts[3] == "myweirdmodel" and not (sent[1].data:find("|", #parts[3], true)),
    sent[1] and sent[1].data)
end

-- ===========================================================================
-- 4. _missionTick: arrival, retry, doors, harshness, damage
-- ===========================================================================
do
  resetState()
  vehicle = makeVehicle({ x = 103, y = 200, z = 5, vx = 0, vy = 0, vz = 0 })
  startTaxi(100, 200, 5)
  fakeClock = 20
  M._missionTick(0.1)
  local afterFirst = countSent("ke_mission_arrive")
  fakeClock = 20.1
  M._missionTick(0.1)
  local stillOne = countSent("ke_mission_arrive")
  fakeClock = 22.6
  M._missionTick(0.1)
  local afterRetry = countSent("ke_mission_arrive")
  local retryData = sentData("ke_mission_arrive")[1]
  M.onMission("prompt|wait_loading")
  fakeClock = 30
  M._missionTick(0.1)
  report("arrival_sent_once_then_retried_after_2_5s",
    afterFirst == 1 and stillOne == 1 and afterRetry == 2
      and retryData == "103.00|200.00|5.00"
      and countSent("ke_mission_arrive") == 2,
    string.format("first=%d still=%d retry=%d data=%s", afterFirst, stillOne, afterRetry, tostring(retryData)))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5, vx = 2, vy = 0, vz = 0 })
  startTaxi(100, 200, 5)
  fakeClock = 30
  M._missionTick(0.1)
  local fastCount = countSent("ke_mission_arrive")
  vehicle.vx, vehicle.vy, vehicle.vz = 0, 0, 0
  fakeClock = 30.6
  M._missionTick(0.1)
  report("arrival_requires_stopped_car",
    fastCount == 0 and countSent("ke_mission_arrive") == 1,
    "fast=" .. tostring(fastCount) .. " stopped=" .. tostring(countSent("ke_mission_arrive")))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 40
  M._missionTick(0.1)
  fakeClock = 40.5
  M._missionTick(0.1)
  local earlyClose = countSent("ke_mission_door") - 1
  fakeClock = 41.9
  M._missionTick(0.1)
  fakeClock = 42.1
  M._missionTick(0.1)
  local doorEvents = sentData("ke_mission_door")
  local taxiControllers = { "door_FL_coupler", "door_FR_coupler", "door_RR_coupler", "door_RL_coupler", "hoodLatchCoupler", "trunkCoupler" }
  local openCalls = runDoorCommand(vehicleCommands[1] or "", taxiControllers)
  local closeCalls = runDoorCommand(vehicleCommands[2] or "", taxiControllers)
  report("doors_open_then_close_once",
    #vehicleCommands == 2 and openCalls and closeCalls
      and #openCalls == 1 and openCalls[1] == "door_FR_coupler:detach"
      and #closeCalls == 1 and closeCalls[1] == "door_FR_coupler:attach"
      and #vehicleActions == 0 and earlyClose == 0
      and #doorEvents == 2 and doorEvents[1] == "open" and doorEvents[2] == "close",
    table.concat(doorEvents, ",") .. " open=" .. tostring(openCalls and openCalls[1]))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  M.onMission("start|delivery|cargo|Cargo|100|200|5")
  M.onMission("prompt|wait_loading")
  fakeClock = 50
  M._missionTick(0.1)
  local vanControllers = { "door_FR_coupler", "door_FL_coupler", "hoodLatchCoupler",
    "barndoor_R_coupler", "barndoor_L_coupler", "sidedoor_F_coupler" }
  local cargoCalls = runDoorCommand(vehicleCommands[1] or "", vanControllers)
  local cargoOk = cargoCalls and #cargoCalls == 2
  if cargoOk then
    table.sort(cargoCalls)
    cargoOk = cargoCalls[1] == "barndoor_L_coupler:detach"
      and cargoCalls[2] == "barndoor_R_coupler:detach"
  end
  local twoDoorCalls = runDoorCommand(M._missionDoorLua("taxi", "open"),
    { "door_L_coupler", "door_R_coupler", "hoodLatchCoupler", "tailgateCoupler" })
  local emptyCalls = runDoorCommand(M._missionDoorLua("taxi", "open"), {})
  report("door_targets_expected_parts_only",
    cargoOk and twoDoorCalls and #twoDoorCalls == 1
      and twoDoorCalls[1] == "door_R_coupler:detach"
      and emptyCalls and #emptyCalls == 0,
    "cargo=" .. tostring(cargoCalls and table.concat(cargoCalls, ","))
      .. " twoDoor=" .. tostring(twoDoorCalls and table.concat(twoDoorCalls, ",")))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 50
  M._missionTick(0.1)
  fakeClock = 51.9
  M._missionTick(0.1)
  local closeBeforeRetry = countSent("ke_mission_door")
  M.onMission("prompt|wait_loading")
  local retryFlag = M._mission.doorCloseSent == false and M._mission.doorRetries == 1
  fakeClock = 52.2
  M._missionTick(0.1)
  report("door_close_retried_on_wait_loading",
    closeBeforeRetry == 2 and retryFlag and countSent("ke_mission_door") == 3,
    "before=" .. tostring(closeBeforeRetry) .. " after=" .. tostring(countSent("ke_mission_door")))

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 40
  M._missionTick(0.1)
  fakeClock = 42
  M._missionTick(0.1)
  local doorInit = countSent("ke_mission_door")
  vehicle.x = 220
  fakeClock = 45
  M._missionTick(0.1)
  local doorAway = countSent("ke_mission_door")
  vehicle.x = 100
  fakeClock = 45.2
  M._missionTick(0.1)
  local doorBack = countSent("ke_mission_door")
  report("door_close_retry_periodic_only_when_near",
    doorInit == 2 and doorAway == 2 and doorBack == 3,
    "init=" .. tostring(doorInit) .. " away=" .. tostring(doorAway)
      .. " back=" .. tostring(doorBack))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, vx = 10, vy = 0, vz = 0 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 60
  M._missionTick(0.05)
  vehicle.vx = 12
  fakeClock = 60.05
  M._missionTick(0.05)
  vehicle.vx = 14
  fakeClock = 60.10
  M._missionTick(0.05)
  vehicle.vx = 16
  fakeClock = 62.2
  M._missionTick(0.05)
  local damages = sentData("ke_mission_damage")
  local harsh = 0
  for _, d in ipairs(damages) do
    if d == "0.5|harsh" then harsh = harsh + 1 end
  end
  report("harsh_sends_flag_and_rate_limit",
    harsh == 2, "harsh=" .. tostring(harsh) .. " all=" .. table.concat(damages, ","))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, vx = 10, vy = 0, vz = 0 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  local function harshFlags()
    local n = 0
    for _, d in ipairs(sentData("ke_mission_damage")) do
      if d == "0.5|harsh" then n = n + 1 end
    end
    return n
  end
  fakeClock = 80
  M._missionTick(0.05)
  vehicle.vx = 12
  fakeClock = 80.05
  M._missionTick(0.05)
  local harshAfterFirst = harshFlags()
  vehicle.vx = 14
  fakeClock = 80.55
  M._missionTick(0.05)
  local harshAfterHalf = harshFlags()
  vehicle.vx = 16
  fakeClock = 81.15
  M._missionTick(0.05)
  local harshAfterOne = harshFlags()
  report("harsh_cooldown_allows_one_second_interval",
    harshAfterFirst == 1 and harshAfterHalf == 1 and harshAfterOne == 2
      and (M._mission.sharp or 0) >= 3,
    "first=" .. tostring(harshAfterFirst) .. " half=" .. tostring(harshAfterHalf)
      .. " one=" .. tostring(harshAfterOne) .. " sharp=" .. tostring(M._mission.sharp))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, vx = 10, vy = 0, vz = 0 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 70
  M._missionTick(0.05)
  vehicle.vx = 20
  fakeClock = 70.05
  M._missionTick(0.5)
  vehicle.vx = 20
  fakeClock = 70.55
  M._missionTick(0.05)
  vehicle.x = 100
  vehicle.vx = 25
  fakeClock = 70.6
  M._missionTick(0.05)
  report("harsh_ignores_hitch_and_teleport",
    countSent("ke_mission_damage") == 0,
    "damage=" .. tostring(countSent("ke_mission_damage")))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 0, deformation = 99 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 100
  M._missionTick(0.1)
  vehicle.sectionDamage = 1.5
  fakeClock = 102.1
  M._missionTick(0.1)
  vehicle.sectionDamage = 3.0
  fakeClock = 104.2
  M._missionTick(0.1)
  local dmg = sentData("ke_mission_damage")
  report("damage_section_delta_reported",
    #dmg == 2 and dmg[1] == "1.5" and dmg[2] == "1.5",
    table.concat(dmg, ","))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = nil, deformation = 3.0 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 110
  M._missionTick(0.1)
  vehicle.deformation = 4.5
  fakeClock = 112.1
  M._missionTick(0.1)
  local dmg2 = sentData("ke_mission_damage")
  report("damage_deformation_fallback",
    #dmg2 == 1 and dmg2[1] == "1.5", table.concat(dmg2, ","))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 5 })
  startTaxi(100, 200, 5)
  M._mission.stage = "awaiting_offers"
  M._mission.dmgPrev = 0
  M._mission.lastDmgCheckAt = 0
  fakeClock = 120
  M._missionTick(0.1)
  report("damage_not_sent_outside_stages",
    countSent("ke_mission_damage") == 0,
    "damage=" .. tostring(countSent("ke_mission_damage")))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 102
  vehicle.sectionDamage = 5.6
  M._missionTick(0.1)
  local subNoSend1 = countSent("ke_mission_damage") == 0
    and approx(M._mission.dmgPrev, 5.6) and approx(M._mission.damage, 5.6)
  fakeClock = 104.1
  vehicle.sectionDamage = 6.2
  M._missionTick(0.1)
  local subNoSend2 = countSent("ke_mission_damage") == 0
    and approx(M._mission.dmgPrev, 6.2) and approx(M._mission.damage, 6.2)
  fakeClock = 106.2
  vehicle.sectionDamage = 7.2
  M._missionTick(0.1)
  local subSent1 = sentData("ke_mission_damage")
  local subOneOk = #subSent1 == 1 and approx(tonumber(subSent1[1]), 1.0)
    and approx(M._mission.dmgPrev, 7.2) and approx(M._mission.damage, 7.2)
  fakeClock = 108.3
  vehicle.sectionDamage = 3.0
  M._missionTick(0.1)
  local subRepairOk = countSent("ke_mission_damage") == 1
    and approx(M._mission.dmgPrev, 3.0) and approx(M._mission.damage, 3.0)
  fakeClock = 110.4
  vehicle.sectionDamage = 3.995
  M._missionTick(0.1)
  local sub995Ok = countSent("ke_mission_damage") == 1
    and approx(M._mission.dmgPrev, 3.995)
  fakeClock = 112.5
  vehicle.sectionDamage = 4.994
  M._missionTick(0.1)
  local sub999Ok = countSent("ke_mission_damage") == 1
    and approx(M._mission.dmgPrev, 4.994)
  fakeClock = 114.6
  vehicle.sectionDamage = 5.994
  M._missionTick(0.1)
  local subSent2 = sentData("ke_mission_damage")
  local subSecondOk = #subSent2 == 2 and approx(tonumber(subSent2[2]), 1.0)
    and approx(M._mission.dmgPrev, 5.994) and approx(M._mission.damage, 5.994)
  report("sub_one_percent_deltas_dropped",
    subNoSend1 and subNoSend2 and subOneOk and subRepairOk
      and sub995Ok and sub999Ok and subSecondOk,
    "noSend1=" .. tostring(subNoSend1) .. " noSend2=" .. tostring(subNoSend2)
      .. " one=" .. tostring(subOneOk) .. " repair=" .. tostring(subRepairOk)
      .. " 995=" .. tostring(sub995Ok) .. " 999=" .. tostring(sub999Ok)
      .. " sent=" .. table.concat(subSent2, ",")
      .. " prev=" .. tostring(M._mission.dmgPrev))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 102
  vehicle.sectionDamage = 6.0
  M._missionTick(0.1)
  local exactSent = sentData("ke_mission_damage")
  report("exact_one_percent_damage_sent",
    #exactSent == 1 and approx(tonumber(exactSent[1]), 1.0)
      and approx(M._mission.dmgPrev, 6.0) and approx(M._mission.damage, 6.0),
    "sent=" .. table.concat(exactSent, ","))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 102
  vehicle.sectionDamage = 5.9999999995
  M._missionTick(0.1)
  local boundarySent = sentData("ke_mission_damage")
  local boundarySentOk = #boundarySent == 1 and boundarySent[1] == "1"
    and math.abs((M._mission.dmgPrev or 0) - 5.9999999995) < 1e-12
    and math.abs((M._mission.damage or 0) - 5.9999999995) < 1e-12
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 102
  vehicle.sectionDamage = 5.999999998
  M._missionTick(0.1)
  local boundaryDropOk = countSent("ke_mission_damage") == 0
    and math.abs((M._mission.dmgPrev or 0) - 5.999999998) < 1e-12
  report("damage_boundary_normalized_to_one",
    boundarySentOk and boundaryDropOk,
    "sent=" .. table.concat(boundarySent, ",")
      .. " drop=" .. tostring(boundaryDropOk))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 102
  vehicle.sectionDamage = 5.4
  M._missionTick(0.1)
  local flushNoSend1 = countSent("ke_mission_damage") == 0
    and approx(M._mission.dmgPrev, 5.4) and approx(M._mission.damage, 5.4)
  fakeClock = 104.1
  M._missionTick(0.1)
  M.onMission("loaded|300|400|6|Drop")
  local flushDropStage = M._mission.stage == "to_dropoff"
  fakeClock = 106.2
  M._missionTick(0.1)
  local flushDropNoSend = countSent("ke_mission_damage") == 0
    and approx(M._mission.dmgPrev, 5.4)
  M.onMission("prompt|wait_loading")
  local flushUnloadStage = M._mission.stage == "unloading"
  fakeClock = 108.3
  vehicle.sectionDamage = 5.9
  M._missionTick(0.1)
  local flushSmallCheck = countSent("ke_mission_damage") == 0
    and approx(M._mission.dmgPrev, 5.9) and approx(M._mission.damage, 5.9)
  sent = {}
  fakeClock = 110.3
  M._missionTick(0.1)
  local flushSmallNoSend = countSent("ke_mission_damage") == 0
    and approx(M._mission.dmgPrev, 5.9) and approx(M._mission.damage, 5.9)

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 202
  vehicle.sectionDamage = 5.4
  M._missionTick(0.1)
  M.onMission("loaded|300|400|6|Drop")
  M.onMission("prompt|wait_loading")
  sent = {}
  fakeClock = 204.1
  M._missionTick(0.1)
  vehicle.sectionDamage = 6.6
  fakeClock = 205.9
  M._missionTick(0.1)
  local flushDmgIdx, flushCloseIdx = nil, nil
  for i, item in ipairs(sent) do
    if item.name == "ke_mission_damage" then
      local fp = split(item.data)
      if math.abs(tonumber(fp[1] or 0) - 1.2) < 1e-9 and fp[2] == "final" then
        flushDmgIdx = i
      end
    elseif item.name == "ke_mission_door" and item.data == "close" then
      flushCloseIdx = i
    end
  end
  local flushOrdered = flushUnloadStage and flushDmgIdx ~= nil
    and flushCloseIdx ~= nil and flushDmgIdx < flushCloseIdx
  local flushStateOk = approx(M._mission.dmgPrev, 6.6)
    and approx(M._mission.damage, 6.6)
  local afterFlushCount = countSent("ke_mission_damage")
  fakeClock = 208.2
  M._missionTick(0.1)
  local noDuplicate = afterFlushCount == 1 and countSent("ke_mission_damage") == 1

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  fakeClock = 102
  M._missionTick(0.1)
  M.onMission("loaded|300|400|6|Drop")
  M.onMission("prompt|wait_loading")
  sent = {}
  fakeClock = 103.9
  M._missionTick(0.1)
  fakeClock = 104.1
  M._missionTick(0.1)
  vehicle.sectionDamage = 5.9999999995
  fakeClock = 105.9
  M._missionTick(0.1)
  local flushBoundaryDmg = false
  local flushBoundaryClose = false
  for _, item in ipairs(sent) do
    if item.name == "ke_mission_damage" then
      local fp = split(item.data)
      if fp[1] == "1" and fp[2] == "final" then flushBoundaryDmg = true end
    elseif item.name == "ke_mission_door" and item.data == "close" then
      flushBoundaryClose = true
    end
  end
  local flushBoundaryNoDup = countSent("ke_mission_damage") == 1
  fakeClock = 108.0
  M._missionTick(0.1)
  local flushBoundaryOk = flushBoundaryDmg and flushBoundaryClose
    and flushBoundaryNoDup and countSent("ke_mission_damage") == 1
    and math.abs((M._mission.dmgPrev or 0) - 5.9999999995) < 1e-12
    and math.abs((M._mission.damage or 0) - 5.9999999995) < 1e-12

  report("mission_flushes_pending_damage_before_unloading_close",
    flushNoSend1 and flushDropStage and flushDropNoSend and flushUnloadStage
      and flushSmallCheck and flushSmallNoSend and flushOrdered and flushStateOk
      and noDuplicate and flushBoundaryOk,
    "noSend1=" .. tostring(flushNoSend1) .. " drop=" .. tostring(flushDropStage)
      .. " dropNoSend=" .. tostring(flushDropNoSend)
      .. " small=" .. tostring(flushSmallCheck)
      .. " smallNoSend=" .. tostring(flushSmallNoSend)
      .. " ordered=" .. tostring(flushOrdered)
      .. " dmgIdx=" .. tostring(flushDmgIdx) .. " closeIdx=" .. tostring(flushCloseIdx)
      .. " duplicate=" .. tostring(not noDuplicate)
      .. " boundary=" .. tostring(flushBoundaryOk))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, vx = 10, vy = 0, vz = 0, sectionDamage = 2 })
  M.onMission("start|delivery|cargo|Cargo|100|200|5")
  M.onMission("prompt|wait_loading")
  local delHarshStage = M._mission.stage == "loading" and M._mission.format == "delivery"
  fakeClock = 200
  M._missionTick(0.05)
  vehicle.vx = 12
  fakeClock = 200.05
  M._missionTick(0.05)
  vehicle.vx = 14
  fakeClock = 200.10
  M._missionTick(0.05)
  vehicle.vx = 16
  fakeClock = 201.30
  M._missionTick(0.05)
  local delSharp = (M._mission.sharp or 0) >= 3
  local noHarshInLoading = true
  for _, d in ipairs(sentData("ke_mission_damage")) do
    if d == "0.5|harsh" then noHarshInLoading = false end
  end
  fakeClock = 202.2
  vehicle.sectionDamage = 3.5
  M._missionTick(0.05)
  local delDmg = sentData("ke_mission_damage")
  local normalDamageOk = #delDmg == 1 and approx(tonumber(delDmg[1]), 1.5)
  M.onMission("loaded|300|400|6|Склад")
  local delDropStage = M._mission.stage == "to_dropoff"
  fakeClock = 203.0
  M._missionTick(0.05)
  vehicle.vx = 18
  fakeClock = 203.05
  M._missionTick(0.05)
  vehicle.vx = 20
  fakeClock = 204.2
  M._missionTick(0.05)
  local noHarshInDropoff = true
  for _, d in ipairs(sentData("ke_mission_damage")) do
    if d == "0.5|harsh" then noHarshInDropoff = false end
  end
  report("delivery_harsh_not_sent",
    delHarshStage and delSharp and noHarshInLoading and normalDamageOk
      and delDropStage and noHarshInDropoff,
    "stage=" .. tostring(delHarshStage) .. " sharp=" .. tostring(M._mission.sharp)
      .. " dmg=" .. table.concat(sentData("ke_mission_damage"), ",")
      .. " dropStage=" .. tostring(delDropStage)
      .. " noHarshDrop=" .. tostring(noHarshInDropoff))
end

-- ===========================================================================
-- 5. Marker ring, HUD toggle fallback, target changes, end clear
-- ===========================================================================
do
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  local marker = M._markerState.mission
  local createdTaxi = markerLogs.created[1]
  report("marker_mission_ring_created",
    marker ~= nil and createdTaxi and createdTaxi.kind == "ringMarker"
      and M._markerState.missionKey == "100.0|200.0|5.0"
      and marker.info and approx(marker.info.pos.x, 100) and approx(marker.info.pos.y, 200)
      and approx(marker.info.radius, 8) and marker.info.mode == "final"
      and marker.mode == "final" and marker.modeInfos.final.color
      and approx(marker.modeInfos.final.color[1], 0.96)
      and approx(marker.modeInfos.final.color[2], 0.77)
      and approx(marker.modeInfos.final.color[3], 0.09),
    marker and tostring(marker.kind) .. " key=" .. tostring(M._markerState.missionKey))

  M.onMission("loaded|300|400|6|Магазин")
  report("marker_mission_moves_on_target_change",
    M._markerState.mission == marker and marker.info
      and approx(marker.info.pos.x, 300) and approx(marker.info.pos.y, 400)
      and M._markerState.missionKey == "300.0|400.0|6.0",
    tostring(marker.info and marker.info.pos.x))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|delivery|cargo|Cargo|10|20|3")
  local dMarker = M._markerState.mission
  report("marker_delivery_blue_color",
    dMarker and dMarker.info and dMarker.modeInfos.final.color
      and approx(dMarker.modeInfos.final.color[1], 0.23)
      and approx(dMarker.modeInfos.final.color[2], 0.51)
      and approx(dMarker.modeInfos.final.color[3], 0.97),
    dMarker and dMarker.kind)

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  local markerOff = M._markerState.mission
  resetDrawStats()
  local updatedBefore = markerLogs.updated
  M.onPreRender(0.016)
  local updatedAfter = markerLogs.updated
  local columnsWithNative = drawStats.cylinders
  M.ke_uiSetMarkers(0)
  local clearedOff = #markerLogs.cleared
  resetDrawStats()
  M.onPreRender(0.016)
  local columnsFallback = drawStats.cylinders
  local markerAfterOff = M._markerState.mission
  M.ke_uiSetMarkers(1)
  local markerBack = M._markerState.mission
  resetDrawStats()
  M.onPreRender(0.016)
  report("marker_toggle_off_fallback_and_back",
    columnsWithNative == 0 and updatedAfter > updatedBefore
      and markerAfterOff == nil and columnsFallback >= 2
      and clearedOff >= 1 and markerBack ~= nil and markerBack ~= markerOff
      and drawStats.cylinders == 0,
    string.format("native=%d updated=%s offDraw=%d created=%d back=%s",
      columnsWithNative, tostring(updatedAfter - updatedBefore), columnsFallback,
      #markerLogs.created, tostring(markerBack ~= nil)))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  local endingMarker = M._markerState.mission
  M.onMission("end|150|5|1200|60|completed")
  local wasCleared = false
  for _, item in ipairs(markerLogs.cleared) do
    if item == endingMarker then wasCleared = true end
  end
  report("marker_mission_cleared_on_end",
    endingMarker ~= nil and M._markerState.mission == nil
      and M._markerState.missionKey == nil and wasCleared,
    "cleared=" .. tostring(wasCleared))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  guiEvents = {}
  M.ke_mission_hud_ready()
  local activeReplay = lastGui("KunetskaMission")
  M.onMission("offers|taxi|econom|Anna|120|10|20|5|Boris|300|30|40|6|Cid|600|50|60|7")
  guiEvents = {}
  M.ke_mission_hud_ready()
  local offersReplay = lastGui("KunetskaMissionOffers")
  guiEvents = {}
  M.ke_uiHudReady()
  local offersViaUi = lastGui("KunetskaMissionOffers")
  report("hud_ready_replays_active_and_offers",
    activeReplay and activeReplay.active == true
      and offersReplay and #(offersReplay.offers or {}) == 3
      and offersViaUi and #(offersViaUi.offers or {}) == 3,
    "active=" .. tostring(activeReplay ~= nil) .. " offers=" .. tostring(offersReplay ~= nil)
      .. " uiOffers=" .. tostring(offersViaUi ~= nil))
end

-- ===========================================================================
-- 5b. modules handshake: missions=0 resets and gates the client, 1 restores
-- ===========================================================================
do
  resetState()
  M.ke_modules("hud=1;time=1;missions=1")
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("loaded|300|400|6|Магазин")
  local hadDummy = M._mission.passengerDummy ~= nil
  local gpsCleared = false
  local realSetPath = core_groundMarkers.setPath
  core_groundMarkers.setPath = function(path)
    if path == nil then gpsCleared = true end
    return realSetPath(path)
  end
  guiEvents = {}
  sent = {}
  M.ke_modules("hud=1;time=1;missions=0")
  core_groundMarkers.setPath = realSetPath
  local modOff = lastGui("KunetskaModules")
  local clearedHud = lastGui("KunetskaMission")
  local activeResetOk = M.modulesMissions == false
    and modOff and modOff.missions == false and modOff.hud == true
    and hadDummy and M._mission.active == false and M._mission.stage == nil
    and M._mission.passengerDummy == nil and #seatLogs.clearCalls >= 1
    and M._markerState.mission == nil and gpsCleared
    and clearedHud and clearedHud.active == false and #sent == 0

  resetState()
  M.ke_modules("hud=1;time=1;missions=1")
  M.onMission("offers|taxi|econom|Anna|120|10|20|5|Boris|300|30|40|6|Cid|600|50|60|7")
  local hadOffers = type(M._mission.offers) == "table" and #M._mission.offers == 3
  guiEvents = {}
  M.ke_modules("hud=1;time=1;missions=0")
  local offersResetOk = hadOffers and M._mission.offers == nil and M._mission.active == false
    and #seatLogs.clearCalls == 0 and countGui("KunetskaMission") >= 1
  report("modules_missions_off_resets_mission_and_offers",
    activeResetOk and offersResetOk,
    "active=" .. tostring(activeResetOk) .. " offers=" .. tostring(offersResetOk))

  resetState()
  vehicle = makeVehicle({ id = "veh-hp", model = "covet", x = 100, y = 200, z = 5 })
  M.ke_modules("hud=1;time=1;missions=1")
  M.ke_modules("hud=1;time=1;missions=0")
  sent = {}
  local startOk = M.ke_mission_start("taxi")
  local profileOk = M.ke_mission_profile()
  local acceptOk = M.ke_mission_accept(1)
  local cancelOk = M.ke_mission_cancel()
  report("modules_missions_off_blocks_bridges",
    startOk == false and profileOk == false and acceptOk == false and cancelOk == false
      and #sent == 0,
    "start=" .. tostring(startOk) .. " profile=" .. tostring(profileOk)
      .. " accept=" .. tostring(acceptOk) .. " cancel=" .. tostring(cancelOk)
      .. " sent=" .. #sent)

  guiEvents = {}
  sent = {}
  setPaths = {}
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("offers|taxi|econom|Anna|120|10|20|5|Boris|300|30|40|6|Cid|600|50|60|7")
  M.onMission("loaded|300|400|6|Магазин")
  M.onMission("prompt|wait_loading")
  M.onMission("end|150|5|1200|60|completed")
  M.onMission("abandoned|passenger_left")
  M.onMission("error|wrong_class|taxi")
  M.onMission("profile|10|250|4.5|3|1|econom")
  M.onMission("request_point|pickup|200|3000|10|20|5")
  report("modules_missions_off_ignores_server_events",
    M._mission.active == false and M._mission.offers == nil and #sent == 0
      and countGui("KunetskaMission") == 0 and countGui("KunetskaMissionOffers") == 0
      and countGui("KunetskaMissionProfile") == 0 and #setPaths == 0,
    "sent=" .. #sent .. " missionGui=" .. countGui("KunetskaMission")
      .. " paths=" .. #setPaths)

  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  M.ke_modules("hud=1;time=1;missions=0")
  guiEvents = {}
  sent = {}
  M._mission.active = true
  M._mission.stage = "to_pickup"
  M._mission.target = { x = 100, y = 200, z = 5 }
  M._mission.lastCheckAt = 0
  fakeClock = 500
  M._missionTick(0.1)
  report("modules_missions_off_stops_tick",
    #sent == 0 and countGui("KunetskaMission") == 0,
    "sent=" .. #sent .. " gui=" .. countGui("KunetskaMission"))

  resetState()
  guiEvents = {}
  M.ke_modules("hud=1;time=1;missions=1")
  local modOn = lastGui("KunetskaModules")
  vehicle = makeVehicle({ id = "veh-hp", model = "covet", x = 100, y = 200, z = 5 })
  sent = {}
  local startBack = M.ke_mission_start("taxi")
  report("modules_missions_on_restores_flag_and_bridge",
    M.modulesMissions == true and modOn and modOn.missions == true
      and startBack == true and #sent == 1 and sent[1].name == "ke_mission_start",
    "flag=" .. tostring(M.modulesMissions) .. " payload=" .. tostring(modOn and modOn.missions)
      .. " start=" .. tostring(startBack) .. " sent=" .. #sent)
end

-- ===========================================================================
-- 5c. Mission start/error feedback and pre-pickup penalty suppression
-- ===========================================================================
do
  resetState()
  M.ke_modules("hud=1;time=1;missions=1")
  vehicle = nil
  guiEvents = {}
  sent = {}
  setPathCalls = {}
  local ok = M.ke_mission_start("taxi")
  local errHud = lastGui("KunetskaMission")
  report("mission_start_no_vehicle_emits_error",
    ok == false and #sent == 0 and errHud ~= nil
      and errHud.active == false and errHud.failed == true
      and errHud.error_code == "no_vehicle" and errHud.format == "taxi"
      and M._mission.active == false and M._mission.stage == nil
      and M._mission.offers == nil
      and M._markerState.mission == nil and #setPathCalls == 0,
    "ok=" .. tostring(ok) .. " sent=" .. #sent
      .. " code=" .. tostring(errHud and errHud.error_code)
      .. " paths=" .. #setPathCalls)

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  guiEvents = {}
  setPathCalls = {}
  M.onMission("error|wrong_class|taxi")
  local errEvent = lastGui("KunetskaMission")
  report("mission_error_event_resets_and_emits",
    M._mission.active == false and M._mission.offers == nil
      and M._mission.stage == nil and M._mission.dmgPrev == nil
      and M._markerState.mission == nil and M._markerState.missionKey == nil
      and errEvent ~= nil and errEvent.active == false
      and errEvent.failed == true and errEvent.error_code == "wrong_class"
      and errEvent.format == "taxi"
      and #setPathCalls == 0,
    "active=" .. tostring(M._mission.active)
      .. " code=" .. tostring(errEvent and errEvent.error_code)
      .. " paths=" .. #setPathCalls)

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  startTaxi(100, 200, 5)
  local activeMarker = M._markerState.mission
  local activeTarget = M._mission.target
  local activeKey = M._markerState.missionKey
  markerLogs.cleared = {}
  guiEvents = {}
  setPathCalls = {}
  M.onMission("error|wrong_class|taxi")
  local activeHud = lastGui("KunetskaMission")
  local activeMarkerCleared = false
  for _, item in ipairs(markerLogs.cleared) do
    if item == activeMarker then activeMarkerCleared = true end
  end
  local activePreserved = M._mission.active == true
    and M._mission.stage == "to_pickup"
    and M._mission.target == activeTarget
    and M._markerState.mission == activeMarker
    and M._markerState.missionKey == activeKey
    and not activeMarkerCleared
    and activeHud ~= nil and activeHud.active == true
    and activeHud.stage == "to_pickup" and activeHud.failed == nil
    and #setPathCalls == 0

  vehicle = nil
  guiEvents = {}
  setPathCalls = {}
  local noVehOk = M.ke_mission_start("taxi")
  local noVehHud = lastGui("KunetskaMission")
  local noVehPreserved = noVehOk == false
    and M._mission.active == true and M._mission.stage == "to_pickup"
    and M._markerState.mission == activeMarker
    and noVehHud ~= nil and noVehHud.active == true
    and noVehHud.failed == nil and noVehHud.error_code == nil
    and #setPathCalls == 0

  resetState()
  M.onMission("offers|taxi|econom|Anna|120|10|20|5|Boris|300|30|40|6|Cid|600|50|60|7")
  local offersRef = M._mission.offers
  local offersBefore = offersRef and #offersRef or 0
  guiEvents = {}
  M.onMission("error|wrong_class|taxi")
  local offersHud = lastGui("KunetskaMissionOffers")
  local offersErrHud = lastGui("KunetskaMission")
  local offersPreserved = M._mission.offers == offersRef
    and #M._mission.offers == offersBefore
    and offersHud ~= nil and #offersHud.offers == 3
    and offersErrHud == nil
  report("mission_error_preserves_existing_mission",
    activePreserved and noVehPreserved and offersPreserved,
    "active=" .. tostring(activePreserved)
      .. " noVeh=" .. tostring(noVehPreserved)
      .. " offers=" .. tostring(offersPreserved))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, vx = 10, vy = 0, vz = 0,
    sectionDamage = 0, deformation = 0 })
  startTaxi(100, 200, 5)
  fakeClock = 200
  M._missionTick(0.05)
  vehicle.vx = 5
  fakeClock = 200.05
  M._missionTick(0.05)
  local prePromptNoHarsh = M._mission.stage == "to_pickup"
    and countSent("ke_mission_damage") == 0
    and (M._mission.sharp or 0) >= 1
  vehicle.sectionDamage = 5
  fakeClock = 202.1
  M._missionTick(0.1)
  local toPickupStage = M._mission.stage == "to_pickup"
  local noPrePickupDamage = countSent("ke_mission_damage") == 0
  M.onMission("prompt|wait_loading")
  local baselineSet = M._mission.stage == "loading"
    and M._mission.dmgPrev == 5 and M._mission.damage == 5
    and M._mission.lastVel == nil
    and M._mission.sharp == 0
    and M._mission.sharpCalmAt == nil
    and M._mission.lastSharpReportAt == nil
  fakeClock = 202.15
  M._missionTick(0.05)
  local firstTickNoHarsh = countSent("ke_mission_damage") == 0
    and M._mission.dmgPrev == 5
  vehicle.sectionDamage = 6.5
  fakeClock = 204.2
  M._missionTick(0.1)
  local deltaSent = sentData("ke_mission_damage")
  local deltaOk = #deltaSent == 1 and approx(tonumber(deltaSent[1]), 1.5)
  vehicle.vx = 8
  fakeClock = 204.25
  M._missionTick(0.05)
  local afterHarsh = sentData("ke_mission_damage")
  report("penalties_not_sent_on_the_way_to_pickup",
    prePromptNoHarsh and toPickupStage and noPrePickupDamage
      and baselineSet and firstTickNoHarsh and deltaOk
      and #afterHarsh == 2 and afterHarsh[2] == "0.5|harsh",
    "preHarsh=" .. tostring(prePromptNoHarsh)
      .. " toPickup=" .. tostring(toPickupStage)
      .. " preDmg=" .. tostring(noPrePickupDamage)
      .. " baseline=" .. tostring(baselineSet)
      .. " firstTick=" .. tostring(firstTickNoHarsh)
      .. " sent=" .. table.concat(afterHarsh, ","))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("offers|taxi|econom|Anna|120|10|20|5|Boris|300|30|40|6|Cid|600|50|60|7")
  local hadOffers = type(M._mission.offers) == "table" and #M._mission.offers == 3
  core_groundMarkers.setPath({ vec3(1, 2, 3) })
  setPathCalls = {}
  guiEvents = {}
  M.onMission("abandoned|idle")
  local idleHud = lastGui("KunetskaMission")
  local idleOffersOk = hadOffers and M._mission.active == false
    and M._mission.offers == nil and M._mission.stage == nil
    and #setPathCalls == 0
    and idleHud ~= nil and idleHud.active == false
    and idleHud.cleared == true
    and idleHud.abandoned == nil and idleHud.reason == nil

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  core_groundMarkers.setPath({ vec3(4, 5, 6) })
  setPathCalls = {}
  guiEvents = {}
  M.onMission("abandoned|idle")
  local idleHud2 = lastGui("KunetskaMission")
  local idleNoMissionOk = M._mission.active == false
    and #setPathCalls == 0
    and idleHud2 ~= nil and idleHud2.active == false
    and idleHud2.cleared == true and idleHud2.abandoned == nil

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  startTaxi(100, 200, 5)
  guiEvents = {}
  M.onMission("abandoned|idle")
  local idleHud3 = lastGui("KunetskaMission")
  local idleActiveReset = M._mission.active == false
    and M._markerState.mission == nil
    and idleHud3 ~= nil and idleHud3.cleared == true
    and idleHud3.abandoned == nil
  report("abandoned_idle_clears_without_result",
    idleOffersOk and idleNoMissionOk and idleActiveReset,
    "offers=" .. tostring(idleOffersOk)
      .. " noMission=" .. tostring(idleNoMissionOk)
      .. " active=" .. tostring(idleActiveReset))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("offers|taxi|econom|Anna|120|10|20|5|Boris|300|30|40|6|Cid|600|50|60|7")
  setPathCalls = {}
  guiEvents = {}
  M.onMission("abandoned|abandoned")
  local browseHud = lastGui("KunetskaMission")
  local browseOk = browseHud ~= nil and browseHud.abandoned == true
    and browseHud.browsing == true and browseHud.reason == "abandoned"
    and M._mission.active == false and M._mission.offers == nil
    and #setPathCalls == 0

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  startTaxi(100, 200, 5)
  guiEvents = {}
  M.onMission("abandoned|abandoned")
  local activeAbHud = lastGui("KunetskaMission")
  local activeCancelOk = activeAbHud ~= nil and activeAbHud.abandoned == true
    and activeAbHud.browsing == false
    and M._mission.active == false
  report("abandoned_abandoned_browsing_flag",
    browseOk and activeCancelOk,
    "browse=" .. tostring(browseOk) .. " active=" .. tostring(activeCancelOk))
end

-- ===========================================================================
-- 6. ke_stop / onClientEndMission must not lose a solo mission by accident
-- ===========================================================================
do
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  local missionMarker = M._markerState.mission
  setPathCalls = {}
  M.ke_stop("race stopped")
  local lastPath = setPathCalls[#setPathCalls]
  report("on_stop_keeps_mission_and_restores_gps",
    M._mission.active == true and M._mission.stage == "to_pickup"
      and M._markerState.mission == missionMarker
      and lastPath and lastPath[1] and approx(lastPath[1].x, 100),
    "active=" .. tostring(M._mission.active) .. " path=" .. tostring(lastPath and lastPath[1] and lastPath[1].x))

  resetState()
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("loaded|300|400|6|Магазин")
  M.onClientEndMission()
  report("client_end_mission_resets_and_clears_dummy",
    M._mission.active == false and M._mission.passengerDummy == nil
      and #seatLogs.clearCalls >= 1 and M._markerState.mission == nil,
    "active=" .. tostring(M._mission.active) .. " clears=" .. tostring(#seatLogs.clearCalls))
end

-- ===========================================================================
-- 7. Driver radio bridge returns the same race playlist, locally only
-- ===========================================================================
do
  local originalFS = _G.FS
  _G.FS = {
    findFiles = function(self, dir, ext)
      if ext == "*.ogg" then return { "art/sound/race/radio_a.ogg" } end
      return {}
    end,
  }
  local before = #guiEvents
  local count = ke_radio_request()
  _G.FS = originalFS
  local ev = guiEvents[before + 1]
  report("radio_bridge_returns_same_playlist",
    count == 1 and ev and ev.name == "KunetskaMusic" and ev.payload
      and ev.payload.action == "radio" and type(ev.payload.tracks) == "table"
      and #ev.payload.tracks == 1 and ev.payload.tracks[1] == "/art/sound/race/radio_a.ogg"
      and #sent == 0,
    "count=" .. tostring(count) .. " event=" .. tostring(ev and ev.name)
      .. " action=" .. tostring(ev and ev.payload and ev.payload.action))
end

-- ===========================================================================
-- 8. Road route approach distance and HUD target distance
-- ===========================================================================
do
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("detour")

  M.onMission("offers|taxi|econom|501|Anna|Start|End|1000|0|0|500|100|50|1000|120|420|0|850")
  sent = {}
  local okAccept = M.ke_mission_accept("501")
  local payloadDetour = sentData("ke_mission_accept")[1] or ""
  local detourParts = split(payloadDetour)
  local detourDist = tonumber(detourParts[2]) or 0
  setMissionPlanner("bogus")
  sent = {}
  local okAcceptBogus = M.ke_mission_accept("501")
  local payloadBogus = sentData("ke_mission_accept")[1] or ""
  local bogusParts = split(payloadBogus)
  local bogusDist = tonumber(bogusParts[2]) or 0
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  sent = {}
  local okAcceptNoOffer = M.ke_mission_accept("501")
  local payloadNoOffer = sentData("ke_mission_accept")[1] or ""
  report("accept_sends_road_approach_distance",
    okAccept and okAcceptBogus and okAcceptNoOffer
      and detourParts[1] == "501" and detourDist > 1000 and detourDist ~= 1000
      and detourDist > 1800 and detourDist < 1950
      and bogusParts[1] == "501" and bogusDist == 1300
      and payloadNoOffer == "501",
    "detour=" .. tostring(payloadDetour) .. " bogus=" .. tostring(payloadBogus)
      .. " none=" .. tostring(payloadNoOffer) .. " ret=" .. tostring(okAccept))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  M.onMission("offers|taxi|econom|9|A|SA|EA|1000|0|0|1100|0|0|1000|60|100|0|0|1|B|SB|EB|2000|0|0|2100|0|0|2000|90|200|0|0")
  sent = {}
  local okExact = M.ke_mission_accept("1")
  local exactPayload = sentData("ke_mission_accept")[1] or ""
  local exactParts = split(exactPayload)
  report("accept_finds_exact_order_id_before_index",
    okExact and exactParts[1] == "1" and approx(tonumber(exactParts[2]) or 0, 2000),
    "payload=" .. tostring(exactPayload))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  M.onMission("offers|taxi|econom|501|Anna|Start|End|20000|0|0|20100|0|0|20000|120|420|0|0")
  sent = {}
  M.ke_mission_accept("501")
  local clampPayload = sentData("ke_mission_accept")[1] or ""
  local clampParts = split(clampPayload)
  local direct20000 = M._missionApproachDistance({ x = 20000, y = 0, z = 0 })
  report("accept_approach_distance_clamped_to_cap",
    clampParts[1] == "501" and clampParts[2] == "15000"
      and direct20000 == 15000,
    "payload=" .. tostring(clampPayload) .. " direct=" .. tostring(direct20000))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("detour")
  M.onMission("start|taxi|econom|Anna|1000|0|0|2000|500|0|Dest|1200|100|500|0|0|60|30")
  M._missionTick(0.1)
  local firstDist = M._mission.distance_to_target or 0
  local firstHud = lastGui("KunetskaMission")
  local firstHudDist = firstHud and firstHud.distance_to_target or 0
  local firstCalls = missionPlannerStats.setup
  local firstAt = M._mission.routeDistAt

  setMissionPlanner("bogus")
  fakeClock = 100.5
  M._missionTick(0.1)
  local throttledDist = M._mission.distance_to_target or 0
  local throttledCalls = missionPlannerStats.setup
  local throttledHud = lastGui("KunetskaMission")
  local throttledHudDist = throttledHud and throttledHud.distance_to_target or 0

  setMissionPlanner("detour")
  fakeClock = 101.5
  M.onMission("loaded|2000|500|0|Dest|120")
  M._missionTick(0.1)
  local target2Straight = math.sqrt(2000 * 2000 + 500 * 500)
  local loadedDist = M._mission.distance_to_target or 0
  local loadedHud = lastGui("KunetskaMission")
  local loadedHudDist = loadedHud and loadedHud.distance_to_target or 0
  local loadedCalls = missionPlannerStats.setup

  setMissionPlanner("bogus")
  fakeClock = 102.0
  M.onMission("retarget|300|400|0|New|500")
  M._missionTick(0.1)
  local retargetDist = M._mission.distance_to_target or 0
  local retargetHud = lastGui("KunetskaMission")
  local retargetHudDist = retargetHud and retargetHud.distance_to_target or 0
  report("hud_distance_to_target_uses_road_route",
    firstDist > 1000 * 1.35 and firstDist < 1000 * 2.2
      and math.abs(firstHudDist - firstDist) < 0.01
      and firstCalls > 0 and firstAt == 100
      and throttledCalls == firstCalls and math.abs(throttledDist - firstDist) < 0.01
      and math.abs(throttledHudDist - firstDist) < 0.01
      and loadedCalls > throttledCalls and loadedDist > target2Straight * 1.35
      and math.abs(loadedHudDist - loadedDist) < 0.01
      and retargetDist > 649 and retargetDist < 651
      and math.abs(retargetHudDist - retargetDist) < 0.01,
    string.format("first=%.0f hud=%.0f throttled=%.0f calls=%d loaded=%.0f retarget=%.0f hudRet=%.0f",
      firstDist, firstHudDist, throttledDist, throttledCalls, loadedDist, retargetDist, retargetHudDist))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  local gpsPath = { { pos = vec(111, 222, 3) }, { pos = vec(333, 444, 5) } }
  local gpsParamsCalls, gpsSetupCalls = 0, 0
  local originalMainRP = core_groundMarkers.routePlanner
  local originalSetPath = core_groundMarkers.setPath
  core_groundMarkers.routePlanner = {
    path = gpsPath,
    setRouteParams = function() gpsParamsCalls = gpsParamsCalls + 1 end,
    setupPathMulti = function() gpsSetupCalls = gpsSetupCalls + 1 end,
  }
  core_groundMarkers.setPath = function(path)
    setPaths[#setPaths + 1] = path
  end
  setMissionPlanner("line")
  M.onMission("start|taxi|econom|Anna|1000|0|0|1100|0|0|Dest|1200|100|500|0|0|60|30")
  M._missionTick(0.1)
  local gpsDist = M._mission.distance_to_target or 0
  local gpsPathAfter = core_groundMarkers.routePlanner.path
  local pathIntact = gpsPathAfter == gpsPath and #gpsPath == 2
    and approx(gpsPath[1].pos.x, 111) and approx(gpsPath[2].pos.x, 333)
  local gpsTarget = setPaths[#setPaths]
  local gpsTargetOk = gpsTarget and gpsTarget[1] and approx(gpsTarget[1].x, 1000)
  M.onMission("offers|taxi|econom|501|Anna|Start|End|1000|0|0|500|100|50|1000|120|420|0|0")
  sent = {}
  local gpsAcceptOk = M.ke_mission_accept("501")
  local gpsAcceptParts = split(sentData("ke_mission_accept")[1] or "")
  local preservedOk = gpsPathAfter == gpsPath and #gpsPath == 2
    and approx(gpsPath[1].pos.x, 111) and approx(gpsPath[2].pos.x, 333)
    and gpsParamsCalls == 0 and gpsSetupCalls == 0
  core_groundMarkers.routePlanner = originalMainRP
  core_groundMarkers.setPath = originalSetPath
  report("mission_distance_preserves_active_gps_route",
    approx(gpsDist, 1000) and pathIntact and gpsTargetOk and gpsAcceptOk
      and gpsAcceptParts[1] == "501"
      and approx(tonumber(gpsAcceptParts[2]) or 0, 1000)
      and preservedOk and missionPlannerStats.setup >= 2,
    string.format("dist=%.0f accept=%s/%s params=%d setup=%d intact=%s",
      gpsDist, tostring(gpsAcceptParts[1]), tostring(gpsAcceptParts[2]),
      gpsParamsCalls, gpsSetupCalls, tostring(pathIntact)))
end

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
