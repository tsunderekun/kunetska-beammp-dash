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
local quatLogs = {}
_G.quatFromDir = function(dir, up)
  quatLogs[#quatLogs + 1] = { dir = dir, up = up }
  return { x = dir and dir.x or 0, y = dir and dir.y or 0, z = dir and dir.z or 0, w = 1 }
end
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
    elseif missionPlannerMode == "winding" then
      local mx = (a.x + b.x) / 2 - dy / len * straight * 1.2
      local my = (a.y + b.y) / 2 + dx / len * straight * 1.2
      self.path = {
        { pos = vec(a.x, a.y, a.z) },
        { pos = vec(mx, my, a.z) },
        { pos = vec(b.x, b.y, b.z) },
      }
    elseif missionPlannerMode == "long_detour" then
      local mx = (a.x + b.x) / 2 - dy / len * straight * 2.7
      local my = (a.y + b.y) / 2 + dx / len * straight * 2.7
      self.path = {
        { pos = vec(a.x, a.y, a.z) },
        { pos = vec(mx, my, a.z) },
        { pos = vec(b.x, b.y, b.z) },
      }
    elseif missionPlannerMode == "line" then
      self.path = {
        { pos = vec(a.x, a.y, a.z) },
        { pos = vec(b.x, b.y, b.z) },
      }
    elseif missionPlannerMode == "one_way_far" then
      if (a.x <= 600 and b.x <= 600) or (a.x <= 1 and b.x > 600) then
        self.path = {
          { pos = vec(a.x, a.y, a.z) },
          { pos = vec(b.x, b.y, b.z) },
        }
      else
        self.path = { { pos = vec(0, 0, 0) }, { pos = vec(1, 0, 0) } }
      end
    elseif missionPlannerMode == "ratio_edge" then
      local half = (4 * straight - 0.1) / 2
      local lateral = math.sqrt(math.max(0, half * half - (straight / 2) ^ 2))
      local mx = (a.x + b.x) / 2 - dy / len * lateral
      local my = (a.y + b.y) / 2 + dx / len * lateral
      self.path = {
        { pos = vec(a.x, a.y, a.z) },
        { pos = vec(mx, my, a.z) },
        { pos = vec(b.x, b.y, b.z) },
      }
    elseif missionPlannerMode == "inset" then
      local inset = math.min(2.5, straight / 4)
      local ux, uy = dx / len, dy / len
      self.path = {
        { pos = vec(a.x + ux * inset, a.y + uy * inset, a.z) },
        { pos = vec(b.x - ux * inset, b.y - uy * inset, b.z) },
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
    noTeleportMove = opts.noTeleportMove == true,
  }
  function v:getId() return self.id end
  function v:getJBeamFilename() return self.model end
  function v:getPosition() return vec(self.x, self.y, self.z) end
  function v:getVelocity() return vec(self.vx, self.vy, self.vz) end
  function v:getDirectionVector() return vec(0, 1, 0) end
  function v:getSectionDamageSum() return self.sectionDamage end
  function v:getDeformation() return self.deformation or 0 end
  function v:queueLuaCommand(cmd) vehicleCommands[#vehicleCommands + 1] = tostring(cmd) end
  function v:setPositionRotation(x, y, z, rx, ry, rz, rw)
    self.teleportCalls = (self.teleportCalls or 0) + 1
    if self.noTeleportMove then
      self.lastTeleportAttempt = { x = x, y = y, z = z }
      return
    end
    self.x, self.y, self.z = x, y, z
    self.vx, self.vy, self.vz = 0, 0, 0
    self.teleportCount = (self.teleportCount or 0) + 1
    self.lastTeleport = { x = x, y = y, z = z, qx = rx, qy = ry, qz = rz, qw = rw }
  end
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
  if M._resetBus then M._resetBus(false) end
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
  _G.spawn = nil
  for i = #quatLogs, 1, -1 do quatLogs[i] = nil end
  M._missionRouteMemory = nil
  M._missionRoutePlannerInstance = nil
  missionPlannerMode = "detour"
  missionPlannerStats.setup = 0
  missionPlannerStats.params = 0
  missionPlannerStats.created = 0
  _G.gameplay_rawPois = nil
  _G.gameplay_missions_missions = nil
  _G.core_vehicles = nil
  _G._tr = nil
  coreVehiclesMock = nil
  lastVehDetailsId = nil
  mapData.nodes = {}
  M.modulesMissions = true
  M.modulesHud = true
  M.modulesTime = true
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
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("loaded|300|400|6|Магазин")
  local cancelMarker = M._markerState.mission
  local hadDummy = M._mission.passengerDummy ~= nil
  local gpsCleared = false
  local realCancelSetPath = core_groundMarkers.setPath
  core_groundMarkers.setPath = function(path)
    if path == nil then gpsCleared = true end
    return realCancelSetPath(path)
  end
  guiEvents = {}
  M.onMission("abandoned|client_cancel")
  core_groundMarkers.setPath = realCancelSetPath
  local cancelHud = lastGui("KunetskaMission")
  local cancelMarkerCleared = false
  for _, item in ipairs(markerLogs.cleared) do
    if item == cancelMarker then cancelMarkerCleared = true end
  end
  report("abandoned_client_cancel_clears_mission_gps_marker",
    cancelMarker ~= nil and cancelMarkerCleared and hadDummy
      and M._mission.active == false and M._mission.stage == nil
      and M._mission.passengerDummy == nil and #seatLogs.clearCalls == 1
      and M._markerState.mission == nil and M._markerState.missionKey == nil
      and gpsCleared
      and cancelHud ~= nil and cancelHud.active == false
      and cancelHud.abandoned == true and cancelHud.browsing == false
      and cancelHud.reason == "client_cancel",
    cancelHud and (tostring(cancelHud.abandoned) .. "/" .. tostring(cancelHud.reason)
      .. "/browse=" .. tostring(cancelHud.browsing) .. "/gps=" .. tostring(gpsCleared)
      .. "/marker=" .. tostring(cancelMarkerCleared)))

  resetState()
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("abandoned|client_cancel")
  local firstCancelHud = lastGui("KunetskaMission")
  local firstCancelOk = firstCancelHud ~= nil
    and firstCancelHud.reason == "client_cancel"
    and M._mission.active == false
  guiEvents = {}
  setPathCalls = {}
  M.onMission("abandoned|client_cancel")
  local repeatedOk = countGui("KunetskaMission") == 0
    and #setPathCalls == 0 and M._mission.active == false

  -- Late cancel after fresh offers keeps the offers card list intact.
  M.onMission("offers|taxi|econom|Anna|120|10|20|5|Boris|300|30|40|6|Cid|600|50|60|7")
  local offersHudCount = #((lastGui("KunetskaMissionOffers") or {}).offers or {})
  guiEvents = {}
  setPathCalls = {}
  M.onMission("abandoned|client_cancel")
  local lateOffersOk = offersHudCount == 3
    and M._mission.offers ~= nil and #M._mission.offers == 3
    and countGui("KunetskaMission") == 0
    and countGui("KunetskaMissionOffers") == 0
    and #setPathCalls == 0

  -- Late cancel during a fresh browsing/route search is ignored too.
  resetState()
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("request_route|200|3000|100|200|5|r12")
  local browseHudCount = countGui("KunetskaMission")
  guiEvents = {}
  setPathCalls = {}
  M.onMission("abandoned|client_cancel")
  local lateBrowseOk = browseHudCount >= 1
    and countGui("KunetskaMission") == 0
    and #setPathCalls == 0
    and M._mission.active == false
    and M._mission.routeSearchId == "r12"
  report("client_cancel_ignored_when_inactive_or_late",
    firstCancelOk and repeatedOk and lateOffersOk and lateBrowseOk,
    "first=" .. tostring(firstCancelOk) .. " repeated=" .. tostring(repeatedOk)
      .. " offers=" .. tostring(lateOffersOk) .. " browse=" .. tostring(lateBrowseOk))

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
  M.onMission("profile|12|300|4.2|4|2|comfort|25|completed,5,100,1;abandoned,0,0,2;completed,4,80,3;legacy,0,0,4")
  local profNoZero = lastGui("KunetskaMissionProfile")
  report("profile_history_filters_zero_stars",
    profNoZero and approx(profNoZero.avg_stars, 4.2)
      and profNoZero.failures == 2 and type(profNoZero.history) == "table"
      and #profNoZero.history == 2
      and profNoZero.history[1].reason == "completed"
      and profNoZero.history[1].stars == 5 and profNoZero.history[1].score == 100
      and profNoZero.history[2].reason == "completed"
      and profNoZero.history[2].stars == 4 and profNoZero.history[2].score == 80,
    profNoZero and (tostring(#profNoZero.history) .. "/"
      .. tostring(profNoZero.history[1] and profNoZero.history[1].stars) .. "/"
      .. tostring(profNoZero.history[2] and profNoZero.history[2].stars)))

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
  sent = {}
  M.onMission("request_route|200|3000|100|200|5|r7")
  local sr7 = sentData("ke_mission_route")
  local sr7Ok = #sr7 == 3
  for _, raw in ipairs(sr7) do
    local parts = split(raw)
    if #parts ~= 11 or parts[11] ~= "r7" then sr7Ok = false end
  end
  sent = {}
  M._missionRouteMemory = { pairs = {}, points = {} }
  M.onMission("request_route|200|3000|100|200|5")
  local srLegacy = sentData("ke_mission_route")
  local legacyOk = #srLegacy == 3
  for _, raw in ipairs(srLegacy) do
    if #split(raw) ~= 10 then legacyOk = false end
  end
  sent = {}
  M._missionRouteMemory = { pairs = {}, points = {} }
  M.onMission("request_route|200|3000|100|200|5|r8")
  local sr8 = sentData("ke_mission_route")
  local sr8Ok = #sr8 == 3
  for _, raw in ipairs(sr8) do
    local parts = split(raw)
    if #parts ~= 11 or parts[11] ~= "r8" then sr8Ok = false end
  end
  sent = {}
  M._missionRouteMemory = { pairs = {}, points = {} }
  M.onMission("request_route|200|3000|100|200|5|")
  local srEmpty = sentData("ke_mission_route")
  local emptyOk = #srEmpty == 3 and M._mission.routeSearchId == ""
  for _, raw in ipairs(srEmpty) do
    if #split(raw) ~= 10 then emptyOk = false end
  end
  report("mission_route_search_id_echoed",
    sr7Ok and legacyOk and sr8Ok and emptyOk,
    "r7=" .. tostring(#sr7) .. ":" .. tostring(sr7[1])
      .. " legacy=" .. tostring(#srLegacy) .. ":" .. tostring(srLegacy[1])
      .. " r8=" .. tostring(#sr8) .. ":" .. tostring(sr8[1])
      .. " empty=" .. tostring(#srEmpty) .. ":" .. tostring(M._mission.routeSearchId))

  resetState()
  vehicle = makeVehicle({ x = 1000, y = 2000, z = 5 })
  setMissionPlanner("detour")
  M.onMission("abandoned|idle")
  local idleRouteEvent = lastGui("KunetskaMission")
  guiEvents = {}
  sent = {}
  M._missionRouteMemory = { pairs = {}, points = {} }
  M.onMission("request_route|200|3000|100|200|5|r9")
  local browseEv = lastGui("KunetskaMission")
  local r9Routes = sentData("ke_mission_route")
  local browseRestoreOk = idleRouteEvent ~= nil and idleRouteEvent.cleared == true
    and browseEv ~= nil and browseEv.active == false
    and browseEv.browsing == true and browseEv.cleared ~= true
    and browseEv.abandoned == nil and browseEv.ended == nil
    and M._mission.active == false
    and #r9Routes == 3 and split(r9Routes[1])[11] == "r9"
  guiEvents = {}
  M._missionRouteMemory = { pairs = {}, points = {} }
  M.onMission("request_route|200|3000|100|200|5")
  local legacyEv = lastGui("KunetskaMission")
  local legacyBrowseOk = legacyEv ~= nil and legacyEv.active == false
    and legacyEv.browsing == true
  guiEvents = {}
  M.onMission("offers|delivery|cargo|77|Cargo A|Start|End|1000|0|0|500|100|50|1000|120|420|0|850")
  local offerEv = lastGui("KunetskaMissionOffers")
  local offersAfterBrowseOk = offerEv ~= nil and offerEv.format == "delivery"
    and #(offerEv.offers or {}) == 1
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|100|200|5|750|200|5|End|1100|95|456|1|47|67")
  guiEvents = {}
  sent = {}
  M.onMission("request_route|200|3000|100|200|5|r10")
  local activeEv = lastGui("KunetskaMission")
  local activeUntouched = M._mission.active == true
    and M._mission.passenger == "Anna"
    and (activeEv == nil or activeEv.browsing ~= true)
  report("mission_request_route_restores_hud_browsing",
    browseRestoreOk and legacyBrowseOk and offersAfterBrowseOk and activeUntouched,
    "idle=" .. tostring(idleRouteEvent and idleRouteEvent.cleared)
      .. " browse=" .. tostring(browseEv and browseEv.browsing)
      .. " legacy=" .. tostring(legacyEv and legacyEv.browsing)
      .. " offers=" .. tostring(offerEv and offerEv.format)
      .. " active=" .. tostring(activeUntouched))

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

  resetState()
  fakeClock = 400
  M.onMission("start|delivery|cargo|Cargo|100|200|5|300|400|6|Склад|1000|90|500|0|0|55|0")
  local noWaitStartHud = lastGui("KunetskaMission")
  M.onMission("loaded|300|400|6|Склад")
  local loadedTripHud = lastGui("KunetskaMission")
  local loadedTrip = loadedTripHud and loadedTripHud.timer_kind == "trip"
    and loadedTripHud.timer_left > 54 and loadedTripHud.timer_left <= 55
  fakeClock = 410
  M.onMission("prompt|wait_loading")
  local unloadNoLoadHud = lastGui("KunetskaMission")
  local unloadNoLoadOk = M._mission.stage == "unloading"
    and M._mission.loadDeadline == nil and unloadNoLoadHud
    and unloadNoLoadHud.timer_kind == ""
  M._emitMissionHud()
  local unloadNoLoadTickHud = lastGui("KunetskaMission")
  local unloadNoLoadTick = unloadNoLoadTickHud
    and unloadNoLoadTickHud.timer_kind == ""
  report("unloading_without_load_timer_hides_trip",
    noWaitStartHud and noWaitStartHud.timer_kind == "" and loadedTrip
      and unloadNoLoadOk and unloadNoLoadTick,
    tostring(noWaitStartHud and noWaitStartHud.timer_kind) .. "/"
      .. tostring(loadedTrip) .. "/" .. tostring(unloadNoLoadOk) .. "/"
      .. tostring(unloadNoLoadTick))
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
    and M._mission.doorOpenSent == true
  local afterPromptData = sentData("ke_mission_door")
  fakeClock = 53.8
  M._missionTick(0.1)
  local afterRetryData = sentData("ke_mission_door")
  report("door_close_retried_on_wait_loading",
    closeBeforeRetry == 2 and retryFlag
      and afterPromptData[3] == "open"
      and countSent("ke_mission_door") == 4
      and afterRetryData[4] == "close",
    "before=" .. tostring(closeBeforeRetry) .. " after=" .. tostring(countSent("ke_mission_door"))
      .. " third=" .. tostring(afterPromptData[3]) .. " fourth=" .. tostring(afterRetryData[4]))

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

  local defaultTrigger = _G.TriggerServerEvent
  local function attachDoorServer(sim)
    _G.TriggerServerEvent = function(name, data, ...)
      defaultTrigger(name, data, ...)
      if name ~= "ke_mission_door" then return end
      local m = M._mission
      if not m or (m.stage ~= "loading" and m.stage ~= "unloading") then return end
      local action = tostring(data or "")
      sim.log[#sim.log + 1] = action
      if action == "open" then
        if sim.dropOpen then
          sim.dropOpen = false
          return
        end
        if sim.acceptOpen and not sim.openedAt then sim.openedAt = fakeClock end
        if sim.promptOnOpen ~= false then M.onMission("prompt|wait_loading") end
      elseif action == "close" then
        local target = m.stage == "loading" and m.pickup or m.dropoff
        local pos = vehicle and vehicle:getPosition()
        local near = true
        if target and pos then
          local dx, dy = pos.x - target.x, pos.y - target.y
          near = (dx * dx + dy * dy) <= 25 * 25
        end
        if sim.rejectClose or not sim.openedAt or not near
          or (fakeClock - sim.openedAt) < 1 then
          M.onMission("prompt|wait_loading")
        else
          sim.openedAt = nil
          sim.loaded = sim.loaded + 1
          M.onMission("loaded|300|400|6|Dest")
        end
      end
    end
  end

  -- (a) first open lost: a rejected close prompt re-opens and later closes.
  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  local lostSim = { log = {}, dropOpen = true, acceptOpen = true, loaded = 0 }
  attachDoorServer(lostSim)
  fakeClock = 40
  M._missionTick(0.1)
  fakeClock = 41.9
  M._missionTick(0.1)
  local lostRetryState = M._mission.doorRetries == 1
    and M._mission.doorOpenSent == true and M._mission.doorCloseSent == false
    and M._mission.stage == "loading"
  local lostAfterRetry = table.concat(lostSim.log, ",")
  fakeClock = 43.8
  M._missionTick(0.1)
  local lostOk = lostRetryState
    and lostAfterRetry == "open,close,open"
    and table.concat(lostSim.log, ",") == "open,close,open,close"
    and M._mission.active == true and M._mission.stage == "to_dropoff"
    and M._mission.doorStartedAt == nil and lostSim.loaded == 1
  _G.TriggerServerEvent = defaultTrigger
  report("door_lost_open_recovers_via_prompt_then_loaded",
    lostOk,
    "retry=" .. tostring(lostRetryState) .. " log=" .. table.concat(lostSim.log, ",")
      .. " stage=" .. tostring(M._mission.stage) .. " loaded=" .. tostring(lostSim.loaded))

  -- (b) normal cycle sends exactly one open and one close, no extra open.
  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  startTaxi(100, 200, 5)
  M.onMission("prompt|wait_loading")
  local normalSim = { log = {}, acceptOpen = true, loaded = 0 }
  attachDoorServer(normalSim)
  fakeClock = 50
  M._missionTick(0.1)
  fakeClock = 51.9
  M._missionTick(0.1)
  local normalOk = table.concat(normalSim.log, ",") == "open,close"
    and table.concat(sentData("ke_mission_door"), ",") == "open,close"
    and M._mission.doorRetries == 0
    and M._mission.active == true and M._mission.stage == "to_dropoff"
    and normalSim.loaded == 1
  _G.TriggerServerEvent = defaultTrigger
  report("door_normal_cycle_no_extra_open",
    normalOk,
    "log=" .. table.concat(normalSim.log, ",") .. " retries="
      .. tostring(M._mission.doorRetries) .. " stage=" .. tostring(M._mission.stage))

  -- (c) repeated prompt/retries are capped and keep the load timer intact.
  resetState()
  vehicle = makeVehicle({ x = 100, y = 200, z = 5 })
  M.onMission("start|taxi|econom|Anna|100|200|5|300|400|6|Dest|1000|90|500|0|0|0|30")
  fakeClock = 100
  M.onMission("prompt|wait_loading")
  local loadDeadlineBefore = M._mission.loadDeadline
  local retrySim = { log = {}, acceptOpen = false, rejectClose = true, loaded = 0 }
  attachDoorServer(retrySim)
  fakeClock = 110
  M._missionTick(0.1)
  for i = 1, 6 do
    fakeClock = 110 + i * 1.9
    M._missionTick(0.1)
  end
  local sendsAtCap = countSent("ke_mission_door")
  local capState = M._mission.doorRetries == 5 and M._mission.doorOpenSent == true
    and M._mission.doorCloseSent == true
  fakeClock = 122.0
  M._missionTick(0.1)
  fakeClock = 124.5
  M._missionTick(0.1)
  for i = 1, 10 do M.onMission("prompt|wait_loading") end
  local sendsAfterPrompts = countSent("ke_mission_door")
  local retryOk = capState and sendsAtCap == 12 and sendsAfterPrompts == 12
    and M._mission.doorRetries == 5
    and M._mission.active == true and M._mission.stage == "loading"
    and approx(M._mission.loadDeadline, loadDeadlineBefore)
    and approx(loadDeadlineBefore, 130)
  _G.TriggerServerEvent = defaultTrigger
  report("door_retries_capped_and_load_timer_kept",
    retryOk,
    "cap=" .. tostring(capState) .. " sends=" .. tostring(sendsAtCap)
      .. "/" .. tostring(sendsAfterPrompts) .. " retries=" .. tostring(M._mission.doorRetries)
      .. " deadline=" .. tostring(M._mission.loadDeadline) .. " stage="
      .. tostring(M._mission.stage))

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
    and idleHud3.abandoned == nil and idleHud3.format == "taxi"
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

-- ===========================================================================
-- 8b. Long legal detours and route_query (server -> client distance query)
-- ===========================================================================
do
  resetState()
  setMissionPlanner("long_detour")
  local a = { x = 0, y = 0, z = 0 }
  local b = { x = 1000, y = 0, z = 0 }
  local detourRatio = math.sqrt(30.16)
  local d, planned = M._missionRouteBetween(a, b)
  local expectedLong = 1000 * detourRatio
  local longOk = planned == true and math.abs(d - expectedLong) < 1
  setMissionPlanner("bogus")
  local dBogus, plannedBogus = M._missionRouteBetween(a, b)
  local bogusOk = plannedBogus == false and math.abs(dBogus - 1300) < 0.01
  setMissionPlanner("long_detour")
  local dCap, plannedCap = M._missionRouteBetween(a, { x = 3000, y = 0, z = 0 })
  local capOk = plannedCap == false and math.abs(dCap - 3900) < 0.01
  setMissionPlanner("line")
  local dShort, plannedShort = M._missionRouteBetween(a, { x = 100, y = 0, z = 0 })
  local shortOk = plannedShort == true and math.abs(dShort - 100) < 0.01
  report("mission_route_long_detour_ratio",
    longOk and bogusOk and capOk and shortOk,
    string.format("long=%.1f p=%s bogus=%.0f/%s cap=%.0f/%s short=%.0f/%s",
      d, tostring(planned), dBogus, tostring(plannedBogus), dCap,
      tostring(plannedCap), dShort, tostring(plannedShort)))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("long_detour")
  local approach = M._missionApproachDistance({ x = 1000, y = 0, z = 0 })
  M.onMission("start|taxi|econom|Anna|1000|0|0|2000|0|0|Dest|1200|100|500|0|0|60|30")
  M._missionTick(0.1)
  local dist = M._mission.distance_to_target or 0
  local hud = lastGui("KunetskaMission")
  local hudDist = hud and hud.distance_to_target or 0
  local expect = 1000 * detourRatio
  report("mission_hud_and_approach_use_long_detour",
    approach and math.abs(approach - expect) < 2
      and dist > 5000 and dist < 6000 and math.abs(dist - expect) < 1
      and math.abs(hudDist - dist) < 0.01,
    string.format("approach=%s dist=%.1f hud=%.1f expect=%.1f",
      tostring(approach), dist, hudDist, expect))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("long_detour")
  M.onMission("start|taxi|econom|Anna|100|200|5")
  local keepStage = M._mission.stage
  local keepTarget = M._mission.target
  local keepDist = M._mission.distance_to_target
  local guiBefore = #guiEvents
  local pathsBefore = #setPathCalls
  sent = {}
  M.onMission("route_query|Q1|retarget|0|0|0|1000|0|0|0|0|0")
  M.onMission("route_query|Q2|multi|0|0|0|500|0|0|500|800|0")
  setMissionPlanner("bogus")
  M.onMission("route_query|Q3|multi|0|0|0|100|0|0|100|100|0")
  M.onMission("route_query|Q4|retarget|0|0|0|100|0|0|0|0|0")
  M.onMission("route_query|Q5|multi|0|0|0|bad|0|0|100|0|0")
  M.onMission("route_query|Q6|retarget|1|2")
  local replies = {}
  local replyList = sentData("ke_mission_route_query")
  for _, raw in ipairs(replyList) do
    local parts = split(raw)
    replies[parts[1]] = parts
  end
  local function rounded(straight) return math.floor(straight * detourRatio + 0.5) end
  local q1 = replies["Q1"]
  local q2 = replies["Q2"]
  local q3 = replies["Q3"]
  local q4 = replies["Q4"]
  local q5 = replies["Q5"]
  local q6 = replies["Q6"]
  local retargetLongOk = q1 and #q1 == 4 and q1[4] == "1" and q1[3] == "0"
    and math.abs((tonumber(q1[2]) or 0) - rounded(1000)) <= 1
  local multiLongOk = q2 and #q2 == 4 and q2[4] == "1"
    and math.abs((tonumber(q2[2]) or 0) - rounded(500)) <= 1
    and math.abs((tonumber(q2[3]) or 0) - rounded(800)) <= 1
  local bogusMultiOk = q3 and q3[2] == "130" and q3[3] == "130" and q3[4] == "0"
  local bogusRetargetOk = q4 and q4[2] == "130" and q4[3] == "0" and q4[4] == "0"
  local invalidOk = q5 and q5[2] == "0" and q5[3] == "0" and q5[4] == "0"
    and q6 and q6[2] == "0" and q6[3] == "0" and q6[4] == "0"
  local countOk = #replyList == 6
  local stateUnchanged = M._mission.active == true and M._mission.stage == keepStage
    and M._mission.target == keepTarget
    and M._mission.distance_to_target == keepDist
    and #guiEvents == guiBefore and #setPathCalls == pathsBefore
  report("route_query_retarget_multi_fallback_invalid",
    retargetLongOk and multiLongOk and bogusMultiOk and bogusRetargetOk
      and invalidOk and countOk and stateUnchanged,
    string.format("q1=%s q2=%s q3=%s q4=%s q5=%s q6=%s state=%s",
      table.concat(q1 or {}, ","), table.concat(q2 or {}, ","),
      table.concat(q3 or {}, ","), table.concat(q4 or {}, ","),
      table.concat(q5 or {}, ","), table.concat(q6 or {}, ","),
      tostring(stateUnchanged)))
end

-- ===========================================================================
-- 9. Bus shift client: bridges, routes, events, snapshot, tick, modules
-- ===========================================================================
do
  local function busStopRecords(raw)
    local out = {}
    for rec in tostring(raw or ""):gmatch("[^;]+") do
      local f = {}
      local rest = rec
      for _ = 1, 5 do
        local v, t = rest:match("^([^,]*),(.*)$")
        if not v then break end
        f[#f + 1] = v
        rest = t
      end
      f[#f + 1] = rest
      out[#out + 1] = f
    end
    return out
  end
  local function sumLegs(records, col)
    local total = 0
    for _, rec in ipairs(records) do
      total = total + (tonumber(rec[col or 5]) or 0)
    end
    return total
  end
  local function busDirectionLabelsOk(dirA, dirB)
    return type(dirA) == "string" and type(dirB) == "string"
      and not dirA:find("|", 1, true) and not dirB:find("|", 1, true)
      and dirA ~= "" and dirB ~= ""
  end

  -- 9.1 ke_bus_start bridge: hp/model/capacity + fallbacks
  resetState()
  local origGetSeats = seatOccupantsMock.getSeats
  vehicle = makeVehicle({ id = "veh-bus", model = "my | bus\tmodel", x = 0, y = 0, z = 0 })
  seatState.seats = {
    { seatId = "driver", isDriver = true, occupied = true },
    { seatId = "p1", isDriver = false, occupied = false },
    { seatId = "p2", isDriver = false, occupied = false },
    { seatId = "p3", isDriver = false, occupied = false },
  }
  _G.core_vehicles = {
    getVehicleDetails = function(id)
      lastVehDetailsId = id
      return { configs = { Power = 247.6 } }
    end,
  }
  sent = {}
  local okBusStart = ke_bus_start()
  local startCall = sent[1]
  local busStartOk = okBusStart == true and startCall and startCall.name == "ke_bus_start"
    and startCall.data == "248|mybusmodel|3" and M._bus.capacity == 3
    and lastVehDetailsId == "veh-bus"

  resetState()
  vehicle = makeVehicle({ id = "veh-bus2", model = "bus", x = 0, y = 0, z = 0 })
  seatOccupantsMock.getSeats = function() error("no api") end
  sent = {}
  local okFallback = ke_bus_start()
  local fallbackData = sent[1] and sent[1].data
  seatOccupantsMock.getSeats = origGetSeats
  local busFallbackOk = okFallback == true and fallbackData == "150|bus|20"
    and M._bus.capacity == 20

  resetState()
  vehicle = makeVehicle({ id = "veh-bus3", model = "bus", x = 0, y = 0, z = 0 })
  seatOccupantsMock.getSeats = function()
    return { { seatId = "driver", isDriver = true, occupied = true } }
  end
  sent = {}
  local okSeatOne = ke_bus_start()
  local seatOneData = sent[1] and sent[1].data
  seatOccupantsMock.getSeats = origGetSeats
  local busSeatOneOk = okSeatOne == true and seatOneData == "150|bus|1"
    and M._bus.capacity == 1

  resetState()
  vehicle = nil
  sent = {}
  local okNoVeh = ke_bus_start()
  report("bus_start_bridge_hp_model_capacity",
    busStartOk and busFallbackOk and busSeatOneOk and okNoVeh == false
      and M._bus.error and M._bus.error.code == "no_vehicle",
    "start=" .. tostring(busStartOk) .. " fallback=" .. tostring(busFallbackOk)
      .. " one=" .. tostring(busSeatOneOk) .. " data=" .. tostring(fallbackData))

  -- 9.2 POI mode (no graph): linear + ring sent with approx=1, reverse, labels
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G._tr = function(key)
    if key == "poi.station" then return "Вокзал" end
    return key
  end
  _G.gameplay_missions_missions = {
    getMissionById = function(id)
      if id == 7 then return { name = "Больница" } end
      return nil
    end,
  }
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        { markerInfo = { bigmapMarker = { pos = { x = 0, y = 0, z = 0 }, name = "poi.station" } } },
        { markerInfo = { gasStationMarker = { pos = { x = 600, y = 0, z = 0 }, name = "Порт" } } },
        { markerInfo = { missionMarker = { pos = { x = 600, y = 500, z = 0 } } },
          data = { type = "mission", missionId = 7 } },
        { markerInfo = { bigmapMarker = { pos = { x = 0, y = 500, z = 0 }, name = "Склад,|bad\nX" } } },
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4")
  local poiRoutes = sentData("ke_bus_route")
  local linearParts = poiRoutes[1] and split(poiRoutes[1]) or {}
  local ringParts = poiRoutes[2] and split(poiRoutes[2]) or {}
  local linearA = busStopRecords(linearParts[6])
  local linearB = busStopRecords(linearParts[10])
  local ringA = busStopRecords(ringParts[6])
  local ringB = busStopRecords(ringParts[10])
  local poiLinearOk = #poiRoutes == 2 and #linearParts == 10
    and linearParts[1] == "linear" and linearParts[2] == "1"
    and busDirectionLabelsOk(linearParts[3], linearParts[7])
    and #linearA == 4 and #linearB == 4
    and linearA[1][4] == "s" and linearA[4][4] == "f"
    and linearB[1][4] == "s" and linearB[4][4] == "f"
    and approx(tonumber(linearA[1][1]) or -1, 0) and approx(tonumber(linearA[1][2]) or -1, 0)
    and linearA[1][6] == "Вокзал"
    and approx(tonumber(linearB[1][1]) or -1, tonumber(linearA[4][1]) or -2)
    and approx(tonumber(linearB[1][2]) or -1, tonumber(linearA[4][2]) or -2)
    and approx(tonumber(linearB[4][1]) or -1, tonumber(linearA[1][1]) or -2)
    and approx(tonumber(linearB[4][2]) or -1, tonumber(linearA[1][2]) or -2)
    and sumLegs(linearA) == (tonumber(linearParts[4]) or -1)
    and sumLegs(linearB) == (tonumber(linearParts[8]) or -1)
    and (tonumber(linearParts[5]) or 0) == math.max(30, math.min(14400,
      math.floor((tonumber(linearParts[4]) or 0) / 10 + 0.5)))
    and (tonumber(linearParts[9]) or 0) == math.max(30, math.min(14400,
      math.floor((tonumber(linearParts[8]) or 0) / 10 + 0.5)))
    and (linearParts[6] or ""):find("Больница", 1, true) ~= nil
    and (linearParts[6] or ""):find("Склад bad X", 1, true) ~= nil
    and not (linearParts[6] or ""):find("|", 1, true)
    and not (linearParts[6] or ""):find("\n", 1, true)
    and not (linearParts[10] or ""):find("|", 1, true)
  local poiRingOk = #ringParts == 10 and ringParts[1] == "ring" and ringParts[2] == "1"
    and busDirectionLabelsOk(ringParts[3], ringParts[7])
    and ringParts[3]:sub(1, #"Кольцевой через ") == "Кольцевой через "
    and ringParts[7]:sub(1, #"Обратное кольцо через ") == "Обратное кольцо через "
    and #ringA == 5 and #ringB == 5
    and ringA[1][4] == "s" and ringA[5][4] == "f"
    and ringB[1][4] == "s" and ringB[5][4] == "f"
    and approx(tonumber(ringA[1][1]) or -1, tonumber(ringA[5][1]) or -2)
    and approx(tonumber(ringA[1][2]) or -1, tonumber(ringA[5][2]) or -2)
    and approx(tonumber(ringB[1][1]) or -1, tonumber(ringA[1][1]) or -2)
    and approx(tonumber(ringB[2][1]) or -1, tonumber(ringA[4][1]) or -2)
    and sumLegs(ringA) == (tonumber(ringParts[4]) or -1)
    and sumLegs(ringB) == (tonumber(ringParts[8]) or -1)
  report("bus_route_poi_mode_linear_and_ring_approx",
    poiLinearOk and poiRingOk,
    "routes=" .. tostring(#poiRoutes) .. " lin=" .. tostring(#linearParts)
      .. "/" .. tostring(#linearA) .. " ring=" .. tostring(#ringParts)
      .. "/" .. tostring(#ringA) .. " la=" .. table.concat(linearParts, "||"))

  -- 9.3 Graph mode: bound to road nodes, approx=0, line planner distances
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  local graphCoords = {
    { 0, 0 }, { 600, 0 }, { 600, 500 }, { 0, 500 },
  }
  local graphNodes = {}
  for i, c in ipairs(graphCoords) do
    graphNodes["n" .. i] = { pos = { x = c[1], y = c[2], z = 0 }, links = {} }
  end
  for i = 1, 4 do
    for j = 1, 4 do
      if i ~= j then
        graphNodes["n" .. i].links["n" .. j] = { drivability = 1 }
      end
    end
  end
  mapData.nodes = graphNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      local names = { "A", "B", "C", "D" }
      local out = {}
      for i, c in ipairs(graphCoords) do
        out[#out + 1] = {
          markerInfo = { bigmapMarker = { pos = { x = c[1], y = c[2], z = 0 }, name = names[i] } },
        }
      end
      return out
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4")
  local graphRoutes = sentData("ke_bus_route")
  local gLin = graphRoutes[1] and split(graphRoutes[1]) or {}
  local gRing = graphRoutes[2] and split(graphRoutes[2]) or {}
  local gLinA = busStopRecords(gLin[6])
  local gLinB = busStopRecords(gLin[10])
  local gRingA = busStopRecords(gRing[6])
  local gRingB = busStopRecords(gRing[10])
  local gLinOK = #graphRoutes == 2 and #gLin == 10 and gLin[1] == "linear"
    and gLin[2] == "0" and #gLinA == 4 and #gLinB == 4
    and approx(tonumber(gLinA[1][1]) or -1, 0) and approx(tonumber(gLinA[1][2]) or -1, 0)
    and sumLegs(gLinA) == (tonumber(gLin[4]) or -1)
    and sumLegs(gLinB) == (tonumber(gLin[8]) or -1)
    and (tonumber(gLin[5]) or 0) == math.max(30, math.min(14400,
      math.floor((tonumber(gLin[4]) or 0) / 12 + 0.5)))
    and approx(tonumber(gLinB[1][1]) or -1, tonumber(gLinA[4][1]) or -2)
    and approx(tonumber(gLinB[4][1]) or -1, tonumber(gLinA[1][1]) or -2)
  local gRingOK = #gRing == 10 and gRing[1] == "ring" and gRing[2] == "0"
    and #gRingA == 5 and #gRingB == 5
    and approx(tonumber(gRingA[1][1]) or -1, tonumber(gRingA[5][1]) or -2)
    and sumLegs(gRingA) == (tonumber(gRing[4]) or -1)
    and sumLegs(gRingB) == (tonumber(gRing[8]) or -1)
  report("bus_route_graph_mode_linear_and_ring",
    gLinOK and gRingOK,
    "routes=" .. tostring(#graphRoutes) .. " lin=" .. table.concat(gLin, "||"))

  -- 9.4 offers/start/state snapshot, seq/trip idempotency
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bus", x = 0, y = 0, z = 0 })
  local offer1 = "O1,L1,7,linear,0,Вокзал → Парк,Парк,4,1200,120,150,1,100,200,5,Вокзал"
  local offer2 = "O2,L2,12,ring,1,Обратное кольцо через Склад,Вокзал,5,2400,240,300,0,300,400,6,Вокзал,Склад"
  M.onMission("bus_offers|" .. offer1 .. ";" .. offer2)
  local offSnap = lastGui("KunetskaMissionBus")
  local offOk = offSnap and #offSnap.offers == 2
    and offSnap.offers[1].offer_id == "O1" and offSnap.offers[1].route_no == "7"
    and offSnap.offers[1].reverse == false and offSnap.offers[1].approx == true
    and offSnap.offers[1].first_label == "Вокзал"
    and offSnap.offers[1].via_label == ""
    and offSnap.offers[2].route_no == "12К" and offSnap.offers[2].reverse == true
    and offSnap.offers[2].approx == false and offSnap.offers[2].via_label == "Склад"
    and M._bus.offers[1].x == 100 and M._bus.offers[1].y == 200 and M._bus.offers[1].z == 5

  local stops4 = "0,0,0,s,0,Старт;500,0,0,m,400,Парк;1000,500,0,m,500,Склад;500,500,0,f,400,Финиш"
  M.onMission("bus_start|T1|L1|7|linear|0|Вокзал → Парк|Парк|4|1200|100|150|1|" .. stops4)
  local startSnap = lastGui("KunetskaMissionBus")
  local startOk = startSnap and startSnap.active == true and startSnap.trip_id == "T1"
    and startSnap.route and startSnap.route.id == "L1" and startSnap.route.line_no == "7"
    and startSnap.route.route_no == "7" and startSnap.route.kind == "linear"
    and startSnap.route.reverse == false and startSnap.route.approx == true
    and startSnap.route.terminal == "Парк"
    and startSnap.route.via_label == "Парк"
    and #startSnap.route.stops == 4 and startSnap.stops_total == 4
    and startSnap.route.stops[1].id == "1" and startSnap.route.stops[1].index == 1
    and startSnap.route.stops[1].label == "Старт" and startSnap.route.stops[1].flags == "s"
    and startSnap.route.stops[1].state == "active"
    and startSnap.route.stops[2].state == "future"
    and startSnap.stop_index == 1 and startSnap.phase == "to_stop"
    and startSnap.distance_next_m == 0 and startSnap.distance_end_m == 0
    and #startSnap.offers == 0 and startSnap.result == nil
    and type(startSnap.penalties) == "table" and #startSnap.penalties == 0
    and startSnap.shift.trips == 0 and startSnap.shift.total == 0

  M.onMission("bus_state|T1|1|to_stop|1|4|afff|0|20|800|wait|12|15|5|0||0|closed|0|10")
  local stSnap = lastGui("KunetskaMissionBus")
  local stateOk = stSnap and stSnap.active == true
    and stSnap.route.stops[1].state == "active"
    and stSnap.route.stops[2].state == "future"
    and approx(stSnap.timer.left, 12) and stSnap.timer.kind == "wait"
    and approx(stSnap.timer.limit, 15)
    and stSnap.onboard == 0 and stSnap.capacity == 20
    and stSnap.distance_end_m == 800
    and stSnap.shift.trips == 0 and stSnap.shift.total == 10
    and M._bus.seq == 1

  M.onMission("bus_state|T1|1|to_stop|1|4|ffff|9|20|9999|wait|1|1|1|99||0|open|7|77")
  local dupIgnored = M._bus.seq == 1 and M._bus.onboard == 0 and M._bus.score == 0
    and M._bus.stars == 5 and M._bus.shiftTrips == 0
  M.onMission("bus_state|T1|0|to_stop|1|4|ffff|9|20|9999|wait|1|1|1|99||0|open|7|77")
  local oldIgnored = M._bus.onboard == 0 and M._bus.score == 0
  M.onMission("bus_state|T_STALE|2|service|2|4|paff|9|20|1|dwell|1|1|1|99||0|open|7|77")
  local tripIgnored = M._bus.phase == "to_stop" and M._bus.stopIndex == 1

  M.onMission("bus_state|T1|2|service|2|4|paff|3|20|600|dwell|10|20|4|55|damage:2;harsh:0.5|1|open|1|10")
  local svcSnap = lastGui("KunetskaMissionBus")
  local serviceOk = svcSnap and svcSnap.phase == "service" and svcSnap.stop_index == 2
    and svcSnap.route.stops[1].state == "passed"
    and svcSnap.route.stops[2].state == "active"
    and svcSnap.route.stops[3].state == "future"
    and svcSnap.route.stops[4].state == "future"
    and svcSnap.onboard == 3 and svcSnap.capacity == 20
    and svcSnap.doors == "open"
    and svcSnap.timer.kind == "dwell" and approx(svcSnap.timer.left, 10)
    and approx(svcSnap.timer.limit, 20)
    and svcSnap.stars == 4 and svcSnap.score == 55
    and #svcSnap.penalties == 2 and svcSnap.penalties[1] == "damage:2"
    and svcSnap.penalties[2] == "harsh:0.5"
    and svcSnap.missed_stops == 1 and svcSnap.shift.trips == 1
    and M._bus.serviceStarted == true
  report("bus_offers_start_state_snapshot_and_idempotency",
    offOk and startOk and stateOk and dupIgnored and oldIgnored and tripIgnored and serviceOk,
    "off=" .. tostring(offOk) .. " start=" .. tostring(startOk) .. " state=" .. tostring(stateOk)
      .. " dup=" .. tostring(dupIgnored) .. " old=" .. tostring(oldIgnored)
      .. " trip=" .. tostring(tripIgnored) .. " svc=" .. tostring(serviceOk))

  -- 9.5 result / continuation / idle / cancel / error
  M.onMission("bus_result|T1|L1|7|linear|0|Вокзал → Парк|Парк|completed|140|5|4|4|21|1|damage:2;missed_stop:1|1|10")
  local resSnap = lastGui("KunetskaMissionBus")
  local resultOk = resSnap and resSnap.active == false and resSnap.trip_id == nil
    and resSnap.route == nil and resSnap.stop_index == 0 and resSnap.stops_total == 0
    and resSnap.phase == "" and resSnap.doors == "closed"
    and resSnap.timer.kind == "" and approx(resSnap.timer.left, 0)
    and #resSnap.offers == 0
    and resSnap.result and resSnap.result.trip_id == "T1"
    and resSnap.result.route_no == "7" and resSnap.result.reason == "completed"
    and resSnap.result.score == 140 and resSnap.result.stars == 5
    and resSnap.result.stops_done == 4 and resSnap.result.stops_total == 4
    and resSnap.result.passengers == 21 and resSnap.result.missed_stops == 1
    and type(resSnap.result.penalties) == "table"
    and resSnap.result.penalties[1] == "damage:2"
    and resSnap.result.penalties[2] == "missed_stop:1"
    and resSnap.result.shift_trips == 1 and resSnap.result.shift_total == 10
    and resSnap.shift.trips == 1 and resSnap.shift.total == 10

  fakeClock = 200
  M.onMission("bus_continuation|O2|L2|12|ring|1|Обратное кольцо через Склад|Вокзал|5|2400|240|300|0|45|1|10")
  local contSnap = lastGui("KunetskaMissionBus")
  local contOk = contSnap and contSnap.continuation
    and contSnap.continuation.offer_id == "O2"
    and contSnap.continuation.route_no == "12К"
    and contSnap.continuation.reverse == true
    and contSnap.continuation.approx == false
    and contSnap.continuation.seconds_left == 45
    and contSnap.continuation.shift_trips == 1 and contSnap.continuation.shift_total == 10
  guiEvents = {}
  fakeClock = 210
  M._busTick(0.1)
  local contTickSnap = lastGui("KunetskaMissionBus")
  local contTickOk = contTickSnap and contTickSnap.continuation
    and contTickSnap.continuation.seconds_left == 35
  M.onMission("bus_continuation|none")
  local contNoneOk = M._bus.continuation == nil
    and lastGui("KunetskaMissionBus").continuation == nil
  M.onMission("bus_idle|3|8")
  local idleSnap = lastGui("KunetskaMissionBus")
  local idleOk = idleSnap and idleSnap.active == false and idleSnap.result == nil
    and idleSnap.continuation == nil and #idleSnap.offers == 0
    and idleSnap.error == nil and idleSnap.shift.trips == 3 and idleSnap.shift.total == 8
  M.onMission("bus_offers|" .. offer1)
  M.onMission("bus_cancel|race|")
  local cancelSnap = lastGui("KunetskaMissionBus")
  local cancelOk = cancelSnap and cancelSnap.active == false and cancelSnap.result == nil
    and cancelSnap.continuation == nil and #cancelSnap.offers == 0
    and cancelSnap.shift.trips == 3

  M.onMission("bus_offers|" .. offer1)
  M.onMission("bus_error|route_failed|no_route")
  local errSnap = lastGui("KunetskaMissionBus")
  local errOk = errSnap and errSnap.error and errSnap.error.code == "route_failed"
    and errSnap.error.detail == "no_route" and #errSnap.offers == 1
  M.onMission("bus_start|T2|L2|12|ring|1|B → A|A|2|1000|100|100|0|0,0,0,s,0,A;500,0,0,f,500,B")
  local errClearedStart = lastGui("KunetskaMissionBus").error == nil
  M.onMission("bus_error|busy|locked")
  local errActiveSnap = lastGui("KunetskaMissionBus")
  local errActiveOk = errActiveSnap.error and errActiveSnap.error.code == "busy"
    and errActiveSnap.active == true and errActiveSnap.trip_id == "T2"
  report("bus_result_continuation_idle_cancel_error",
    resultOk and contOk and contTickOk and contNoneOk and idleOk and cancelOk
      and errOk and errClearedStart and errActiveOk,
    "res=" .. tostring(resultOk) .. " cont=" .. tostring(contOk)
      .. " tick=" .. tostring(contTickOk) .. " none=" .. tostring(contNoneOk)
      .. " idle=" .. tostring(idleOk) .. " cancel=" .. tostring(cancelOk)
      .. " err=" .. tostring(errOk) .. " cleared=" .. tostring(errClearedStart)
      .. " active=" .. tostring(errActiveOk))

  -- 9.6 tick: arrival + retry + skip
  resetState()
  vehicle = makeVehicle({ x = 2, y = 0, z = 0, vx = 0, vy = 0, vz = 0 })
  fakeClock = 100
  M.onMission("bus_start|T|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  sent = {}
  fakeClock = 100.6
  M._busTick(0.1)
  local arrive1 = sentData("ke_bus_arrive")
  local firstNear = #arrive1 == 1 and arrive1[1] == "T|1|2.00|0.00|0.00"
    and M._bus.distanceNext and M._bus.distanceNext > 0
  local distSnap = lastGui("KunetskaMissionBus")
  local distOk = distSnap and distSnap.distance_next_m == M._bus.distanceNext
  fakeClock = 100.7
  M._busTick(0.1)
  local stillOne = #sentData("ke_bus_arrive") == 1
  fakeClock = 103.2
  M._busTick(0.1)
  local afterRetry = sentData("ke_bus_arrive")
  local retryOk = #afterRetry == 2
  report("bus_tick_arrival_retry_and_distance",
    firstNear and distOk and stillOne and retryOk,
    "near=" .. tostring(firstNear) .. " dist=" .. tostring(distOk)
      .. " still=" .. tostring(stillOne) .. " retry=" .. tostring(#afterRetry))

  local skipStops = "0,0,0,s,0,A;500,0,0,m,500,B;700,0,0,m,200,C;2000,0,0,f,1300,D"
  local skipStopsFar = "0,0,0,s,0,A;500,0,0,m,500,B;1500,0,0,m,1000,C;2000,0,0,f,500,D"
  local function runBusSkip(px, py, approxFlag, stopIndex, ticks, vx, stopList)
    resetState()
    vehicle = makeVehicle({ x = px, y = py, z = 0, vx = vx or 10, vy = 0, vz = 0 })
    fakeClock = 110
    local approxField = approxFlag and "1" or "0"
    M.onMission("bus_start|T|L|1|linear|0|A → D|D|4|1500|100|100|" .. approxField
      .. "|" .. (stopList or skipStops))
    local states = stopIndex == 1 and "afff" or "paff"
    M.onMission("bus_state|T|1|to_stop|" .. tostring(stopIndex)
      .. "|4|" .. states .. "|0|20|500|wait|20|30|5|0||0|closed|0|0")
    sent = {}
    for i = 1, (ticks or 1) do
      fakeClock = 110 + (i - 1) * 0.6
      M._busTick(0.1)
    end
    return {
      skip = sentData("ke_bus_skip"),
      arrive = sentData("ke_bus_arrive"),
      skipSent = M._bus.skipSent,
      stopIndex = M._bus.stopIndex,
      phase = M._bus.phase,
    }
  end
  local skipApproach = runBusSkip(300, 0, false, 2)
  local skipDetour = runBusSkip(400, 100, false, 2)
  local skipStopOne = runBusSkip(620, 0, false, 1)
  local skipProgress = runBusSkip(620, 0, false, 2, 2)
  local skipApprox = runBusSkip(620, 0, true, 2)
  local skipTowardNext = runBusSkip(620, 0, false, 2, 1, 10, skipStopsFar)
  local skipAwayNext = runBusSkip(620, 0, false, 2, 1, -10, skipStopsFar)
  local skipArrival = runBusSkip(500, 0, false, 2, 1, 0, skipStops)
  local function noAutoSkip(r, stopIdx)
    return #r.skip == 0 and r.skipSent == nil and r.stopIndex == stopIdx
      and r.phase == "to_stop"
  end
  local skipOk = noAutoSkip(skipProgress, 2) and noAutoSkip(skipTowardNext, 2)
    and noAutoSkip(skipAwayNext, 2) and noAutoSkip(skipApproach, 2)
    and noAutoSkip(skipDetour, 2) and noAutoSkip(skipStopOne, 1)
    and noAutoSkip(skipApprox, 2)
    and #skipArrival.skip == 0
    and #skipArrival.arrive == 1
    and skipArrival.arrive[1] == "T|2|500.00|0.00|0.00"
  report("bus_tick_no_auto_skip_arrival_only",
    skipOk,
    "progress=" .. #skipProgress.skip .. " toward=" .. #skipTowardNext.skip
      .. " away=" .. #skipAwayNext.skip .. " approach=" .. #skipApproach.skip
      .. " detour=" .. #skipDetour.skip .. " first=" .. #skipStopOne.skip
      .. " approx=" .. #skipApprox.skip .. " arrive=" .. #skipArrival.arrive[1])

  -- 9.7 service doors (bus right passenger doors only) and dummy seats
  resetState()
  vehicle = makeVehicle({ id = "veh-bus", x = 0, y = 0, z = 0 })
  seatState.seats = {
    { seatId = "driver", isDriver = true, occupied = true },
    { seatId = "p1", isDriver = false, occupied = false },
    { seatId = "p2", isDriver = false, occupied = false },
    { seatId = "p3", isDriver = false, occupied = false },
    { seatId = "p4", isDriver = false, occupied = false },
    { seatId = "p5", isDriver = false, occupied = false },
    { seatId = "p6", isDriver = false, occupied = false },
  }
  fakeClock = 120
  M.onMission("bus_start|T|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  M.onMission("bus_state|T|1|service|1|4|afff|6|6|0|dwell|5|10|5|0||0|open|0|0")
  M._busTick(0.1)
  local busControllers = {
    "door_FL_coupler", "door_FR_coupler", "door_RL_coupler", "door_RR_coupler",
    "trunkCoupler", "hoodLatchCoupler",
  }
  local openCmd = vehicleCommands[#vehicleCommands] or ""
  local openCalls = runDoorCommand(openCmd, busControllers)
  local openOk = openCalls and #openCalls == 2
  if openOk then
    table.sort(openCalls)
    openOk = openCalls[1] == "door_FR_coupler:detach"
      and openCalls[2] == "door_RR_coupler:detach"
  end
  local firstDoorCount = #vehicleCommands
  local dummiesOk = #seatLogs.setCalls == 4 and #M._bus.dummySeats == 4
    and seatLogs.setCalls[1].vehId == "veh-bus" and seatLogs.setCalls[1].weight == 80
  fakeClock = 120.7
  M._busTick(0.1)
  local noRepeatDoor = #vehicleCommands == firstDoorCount
  local noExtraDummy = #seatLogs.setCalls == 4
  -- onboard shrinks -> extra dummies removed, existing kept
  M.onMission("bus_state|T|2|service|2|4|paff|1|6|0|dwell|5|10|5|0||0|open|0|0")
  fakeClock = 121
  M._busTick(0.1)
  local shrunkOk = #seatLogs.setCalls == 4 and #seatLogs.clearCalls == 3
    and #M._bus.dummySeats == 1
  local cmdsAfterStop = #vehicleCommands
  local closedOnStopChange = M._bus.doorCmdState == "closed"
    and #vehicleCommands == cmdsAfterStop
  M.onMission("bus_state|T|3|to_stop|2|4|paff|1|6|0|wait|5|10|5|0||0|closed|0|0")
  fakeClock = 121.1
  M._busTick(0.1)
  local closedOk = closedOnStopChange and M._bus.doorCmdState == "closed"
    and #vehicleCommands == cmdsAfterStop
  M.onMission("bus_result|T|L|1|linear|0|A → D|D|completed|100|5|4|4|6|0||0|0")
  local clearedOnResult = #seatLogs.clearCalls == 4 and #M._bus.dummySeats == 0
  report("bus_tick_doors_and_dummy_seats",
    openOk and dummiesOk and noRepeatDoor and noExtraDummy and shrunkOk and closedOk and clearedOnResult,
    "open=" .. tostring(openOk) .. " dummies=" .. tostring(dummiesOk)
      .. " noRep=" .. tostring(noRepeatDoor) .. " noDup=" .. tostring(noExtraDummy)
      .. " shrunk=" .. tostring(shrunkOk) .. " closed=" .. tostring(closedOk)
      .. " cleared=" .. tostring(clearedOnResult))

  -- 9.8 damage only after service; harsh driving ignored for buses
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 0, deformation = 0, vx = 10 })
  fakeClock = 100
  M.onMission("bus_start|T|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  sent = {}
  M._busTick(0.05)
  vehicle.sectionDamage = 5
  vehicle.vx = 30
  fakeClock = 100.05
  M._busTick(0.05)
  local preServiceSilent = countSent("ke_bus_damage") == 0
  M.onMission("bus_state|T|1|service|1|4|afff|0|20|0|dwell|5|10|5|0||0|open|0|0")
  fakeClock = 100.1
  M._busTick(0.05)
  local baselineSilent = countSent("ke_bus_damage") == 0 and approx(M._bus.dmgPrev, 5)
  vehicle.sectionDamage = 6.5
  vehicle.vx = 35
  fakeClock = 100.15
  M._busTick(0.05)
  vehicle.vx = 40
  fakeClock = 101.2
  M._busTick(0.05)
  local noHarsh = countSent("ke_bus_damage") == 0
  local harshRejected = M._busReportDamage(M._bus, 0.5, true) == false
    and countSent("ke_bus_damage") == 0 and (M._bus.damageSeq or 0) == 0
  fakeClock = 102.3
  M._busTick(0.05)
  local afterDamage = sentData("ke_bus_damage")
  local damageOk = #afterDamage == 1 and afterDamage[1] == "T|1|1.5"
    and M._bus.damageSeq == 1
  vehicle.sectionDamage = 7.1
  fakeClock = 104.4
  M._busTick(0.05)
  local subOneOk = #sentData("ke_bus_damage") == 1 and approx(M._bus.dmgPrev, 7.1)
  vehicle.sectionDamage = 8.5
  fakeClock = 106.5
  M._busTick(0.05)
  local afterMore = sentData("ke_bus_damage")
  local secondOk = #afterMore == 2 and afterMore[2] == "T|2|1.4"
    and M._bus.damageSeq == 2
  M.onMission("bus_result|T|L|1|linear|0|A → D|D|completed|100|5|4|4|0|0||0|0")
  local resetAfterResult = M._bus.serviceStarted == false and M._bus.damageSeq == 0
    and M._bus.dmgPrev == nil
  report("bus_damage_only_no_harsh_after_service",
    preServiceSilent and baselineSilent and noHarsh and harshRejected and damageOk
      and subOneOk and secondOk and resetAfterResult,
    "pre=" .. tostring(preServiceSilent) .. " baseline=" .. tostring(baselineSilent)
      .. " harsh=" .. tostring(noHarsh) .. " rejected=" .. tostring(harshRejected)
      .. " dmg=" .. tostring(damageOk) .. " sub=" .. tostring(subOneOk)
      .. " second=" .. tostring(secondOk) .. " reset=" .. tostring(resetAfterResult)
      .. " all=" .. table.concat(sentData("ke_bus_damage"), ","))

  -- 9.9 accept approach distance, continue/decline/cancel/end_shift bridges
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  local offerAccept = "O1,L1,7,linear,0,A → B,B,4,1200,120,150,0,300,400,0,A"
  local offerNoCoords = "O3,L3,12,ring,1,Обратное кольцо через Склад,Вокзал,5,2400,240,300,0,,,,Вокзал"
  M.onMission("bus_offers|" .. offerAccept .. ";" .. offerNoCoords)
  sent = {}
  local okAccept = ke_bus_accept("O1")
  local acceptLine = sentData("ke_bus_accept")[1]
  setMissionPlanner("bogus")
  sent = {}
  ke_bus_accept("O1")
  local acceptBogus = sentData("ke_bus_accept")[1]
  sent = {}
  ke_bus_accept("O3")
  local acceptNoCoords = sentData("ke_bus_accept")[1]
  local okContinue = ke_bus_continue("O2")
  local okDecline = ke_bus_decline("O1")
  local okCancel = ke_bus_cancel()
  local okEnd = ke_bus_end_shift()
  local allEvents = {}
  for _, item in ipairs(sent) do allEvents[#allEvents + 1] = item.name .. "=" .. item.data end
  report("bus_bridges_accept_continue_decline_cancel_end_shift",
    okAccept and acceptLine == "O1|500" and acceptBogus == "O1|650"
      and acceptNoCoords == "O3" and okContinue and okDecline and okCancel and okEnd
      and sentData("ke_bus_continue")[1] == "O2"
      and sentData("ke_bus_decline")[1] == "O1"
      and sentData("ke_bus_cancel")[1] == ""
      and sentData("ke_bus_end_shift")[1] == "",
    table.concat(allEvents, ","))

  -- 9.10 HUD ready replays bus snapshot and sends hello
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("bus_offers|" .. offer1)
  guiEvents = {}
  sent = {}
  M.ke_mission_hud_ready()
  local readySnap = lastGui("KunetskaMissionBus")
  local hello = sentData("ke_bus_hello")
  report("bus_hud_ready_replays_snapshot_and_hello",
    readySnap ~= nil and #readySnap.offers == 1 and #hello == 1 and hello[1] == "1",
    "snap=" .. tostring(readySnap ~= nil) .. " hello=" .. tostring(hello[1]))

  -- 9.11 modules off resets bus, blocks tick and bridges
  resetState()
  vehicle = makeVehicle({ id = "veh-bus", x = 0, y = 0, z = 0 })
  seatState.seats = {
    { seatId = "driver", isDriver = true, occupied = true },
    { seatId = "p1", isDriver = false, occupied = false },
    { seatId = "p2", isDriver = false, occupied = false },
  }
  M.onMission("bus_offers|" .. offer1)
  M.onMission("bus_start|T|L|1|linear|0|A → B|B|2|1000|100|100|0|0,0,0,s,0,A;500,0,0,f,500,B")
  M.onMission("bus_state|T|1|service|1|2|af|2|2|0|dwell|5|10|5|0||0|open|1|3")
  fakeClock = 150
  M._busTick(0.1)
  local hadDummies = #M._bus.dummySeats == 2
  local hadBusMarker = M._markerState.bus ~= nil and M._bus.target ~= nil
  local navCleared = false
  local realSetPathOff = core_groundMarkers.setPath
  core_groundMarkers.setPath = function(path)
    if path == nil then navCleared = true end
    return realSetPathOff(path)
  end
  guiEvents = {}
  sent = {}
  M.ke_modules("hud=1;time=1;missions=0")
  core_groundMarkers.setPath = realSetPathOff
  local offSnap = lastGui("KunetskaMissionBus")
  local offResetOk = M.modulesMissions == false and hadDummies and hadBusMarker
    and M._bus.active == false and #M._bus.offers == 0 and M._bus.result == nil
    and M._bus.continuation == nil and #M._bus.stops == 0 and #M._bus.dummySeats == 0
    and #seatLogs.clearCalls >= 2 and offSnap ~= nil and offSnap.active == false
    and M._bus.target == nil and M._markerState.bus == nil
    and M._bus.doorCmdState == "closed" and navCleared and #sent == 0
  M._bus.active = true
  M._bus.stopIndex = 1
  M._bus.phase = "to_stop"
  M._bus.tripId = "T"
  M._bus.stops = { { x = 0, y = 0, z = 0, flags = "s", label = "A" } }
  sent = {}
  guiEvents = {}
  fakeClock = 300
  M._busTick(0.1)
  local offTickOk = #sent == 0 and countGui("KunetskaMissionBus") == 0
    and M._bus.active == false
  local b1 = ke_bus_start()
  local b2 = ke_bus_accept("O1")
  local b3 = ke_bus_continue("O1")
  local b4 = ke_bus_decline("O1")
  local b5 = ke_bus_cancel()
  local b6 = ke_bus_end_shift()
  local offBridgesOk = not b1 and not b2 and not b3 and not b4 and not b5 and not b6
    and #sent == 0
  report("bus_modules_off_resets_and_blocks_tick_bridges",
    offResetOk and offTickOk and offBridgesOk,
    "reset=" .. tostring(offResetOk) .. " tick=" .. tostring(offTickOk)
      .. " bridges=" .. tostring(offBridgesOk))
  M.ke_modules("hud=1;time=1;missions=1")

  local function runBusNewTests()
  local function busPoi(x, y, label, z)
    return { markerInfo = { bigmapMarker = { pos = { x = x, y = y, z = z or 0 }, name = label } } }
  end
  local function namelessPoi(x, y, z)
    return { markerInfo = { bigmapMarker = { pos = { x = x, y = y, z = z or 0 } } } }
  end

  local function validBusRoute(payload, maxDist)
    local parts = split(payload or "")
    if #parts < 10 then return false, "fields=" .. #parts end
    local kind, approxFlag = parts[1], parts[2]
    if kind ~= "linear" and kind ~= "ring" then return false, "kind=" .. tostring(kind) end
    if approxFlag ~= "0" and approxFlag ~= "1" then
      return false, "approx=" .. tostring(approxFlag)
    end
    if not busDirectionLabelsOk(parts[3], parts[7]) then return false, "dir" end
    if parts[6] == "" or parts[10] == "" then return false, "stops_empty" end
    local limit = tonumber(maxDist) or 100000
    local function round1(v)
      local n = tonumber(v)
      if not n then return nil end
      return tonumber(string.format("%.1f", n))
    end
    local function parseDir(raw, distRaw, etaRaw)
      local dist = round1(distRaw)
      local eta = tonumber(etaRaw)
      if not dist or not eta then return nil, "num" end
      if dist < 100 or dist > limit then return nil, "distance_limit" end
      local recs = busStopRecords(raw)
      if #recs < 2 then return nil, "stops_count" end
      if kind == "ring" and (#recs - 1) < 3 then return nil, "stops_count" end
      local parsed = {}
      local sum = 0
      for i, rec in ipairs(recs) do
        local x, y, z = round1(rec[1]), round1(rec[2]), round1(rec[3])
        local leg = round1(rec[5])
        if not (x and y and z and leg) then return nil, "stop_values" end
        if i == 1 then
          if math.abs(leg) > 0.01 then return nil, "legs" end
          leg = 0
        else
          if leg <= 0 or leg > limit then return nil, "legs" end
        end
        local flags = tostring(rec[4] or ""):lower()
        local expected = "m"
        if i == 1 then expected = "s" elseif i == #recs then expected = "f" end
        if flags ~= expected then return nil, "stop_flags" end
        parsed[i] = { x = x, y = y, z = z, flags = flags, leg = leg }
        sum = sum + leg
      end
      if sum <= 0 or math.abs(dist - sum) > 1 then return nil, "distance_sum" end
      local lo = math.max(30, math.ceil(dist / 40))
      local hi = math.min(14400, math.ceil(dist / 3) + 30)
      if eta < lo or eta > hi then return nil, "eta_range" end
      local div = (approxFlag == "1") and 10 or 12
      local expectedEta = math.floor(sum / div + 0.5)
      if expectedEta < 30 then expectedEta = 30 end
      if expectedEta > 14400 then expectedEta = 14400 end
      if eta ~= expectedEta then
        return nil, "eta_calc=" .. tostring(eta) .. "/" .. tostring(expectedEta)
      end
      local unique = #parsed
      if kind == "ring" then
        unique = #parsed - 1
        local first, last = parsed[1], parsed[#parsed]
        if math.abs(first.x - last.x) > 2 or math.abs(first.y - last.y) > 2
            or math.abs(first.z - last.z) > 2 then
          return nil, "ring_closed"
        end
      end
      for i = 2, #parsed do
        local p, r = parsed[i - 1], parsed[i]
        local dx, dy, dz = r.x - p.x, r.y - p.y, r.z - p.z
        local straight = math.sqrt(dx * dx + dy * dy + dz * dz)
        if straight <= 0 then return nil, "leg_geometry" end
        if r.leg < straight * 0.9 - 5
            or r.leg > math.max(straight * 4.0, straight + 500) then
          return nil, "leg_geometry"
        end
        if approxFlag == "1" then
          if math.abs(r.leg - straight * 1.3) > math.max(20, straight * 0.35) then
            return nil, "approx_mismatch"
          end
        end
      end
      for i = 1, unique do
        for j = i + 1, unique do
          local dx, dy = parsed[i].x - parsed[j].x, parsed[i].y - parsed[j].y
          if math.sqrt(dx * dx + dy * dy) < 60 then return nil, "dup_stops" end
        end
      end
      return parsed
    end
    local recA, whyA = parseDir(parts[6], parts[4], parts[5])
    if not recA then return false, "dirA_" .. tostring(whyA) end
    local recB, whyB = parseDir(parts[10], parts[8], parts[9])
    if not recB then return false, "dirB_" .. tostring(whyB) end
    if #recA ~= #recB then return false, "rec_len" end
    for i = 1, #recA do
      local a, b = recA[i], recB[#recB - i + 1]
      if math.abs(a.x - b.x) > 2 or math.abs(a.y - b.y) > 2
          or math.abs(a.z - b.z) > 2 then
        return false, "directions"
      end
    end
    return true, kind .. ":" .. tostring(parts[4])
  end

  local function allBusRoutesValid(routes, maxDist)
    if #routes == 0 then return false, "no_routes" end
    for i, payload in ipairs(routes) do
      local ok, why = validBusRoute(payload, maxDist)
      if not ok then return false, "route" .. tostring(i) .. ":" .. tostring(why) end
    end
    return true, ""
  end

  -- 9.12 bus_request 4 fields: max_dist, max_stops <= 6, min clamp
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return { busPoi(100, 0, "A"), busPoi(600, 0, "B"), busPoi(2000, 0, "C") }
    end,
  }
  sent = {}
  M.onMission("bus_request|2|3|900")
  local distRoutes = sentData("ke_bus_route")
  local distLin = distRoutes[1] and split(distRoutes[1]) or {}
  local distStops = busStopRecords(distLin[6])
  local maxDistOk = #distRoutes == 1 and distLin[1] == "linear"
    and distLin[2] == "1" and #distStops == 2
    and sumLegs(distStops) <= 900 and (tonumber(distLin[4]) or 9999) <= 900
    and M._bus.error == nil and M._bus.browsing == true

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  local ringPois = {}
  for i = 1, 8 do
    local a = (i - 1) * math.pi / 4
    ringPois[#ringPois + 1] = busPoi(math.cos(a) * 1000, math.sin(a) * 1000, "P" .. i)
  end
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function() return ringPois end,
  }
  sent = {}
  M.onMission("bus_request|3|9|15000")
  local clampRoutes = sentData("ke_bus_route")
  local clampLin = clampRoutes[1] and split(clampRoutes[1]) or {}
  local clampRecs = busStopRecords(clampLin[6])
  local clampUpperOk = #clampRecs >= 3 and #clampRecs <= 6
  sent = {}
  M.onMission("bus_request|6|1|15000")
  local minClampRoutes = sentData("ke_bus_route")
  local minClampLin = minClampRoutes[1] and split(minClampRoutes[1]) or {}
  local minClampRecs = busStopRecords(minClampLin[6])
  local clampLowerOk = #minClampRecs == 6
  report("bus_request_max_dist_and_stop_clamp",
    maxDistOk and clampUpperOk and clampLowerOk,
    "dist=" .. tostring(maxDistOk) .. " upper=" .. tostring(clampUpperOk)
      .. "/" .. tostring(#clampRecs) .. " lower=" .. tostring(clampLowerOk)
      .. "/" .. tostring(#minClampRecs))

  -- 9.13 route_failed reports server, clears offers/browsing, preserves error
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return { busPoi(1000, 0, "A"), busPoi(2000, 0, "B") }
    end,
  }
  sent = {}
  M.onMission("bus_request|2|3|100")
  local failEvents = sentData("ke_bus_route_failed")
  local failSnap = lastGui("KunetskaMissionBus")
  local failRouteOk = #failEvents == 1 and failEvents[1] == "route_failed|max_dist"
    and M._bus.error and M._bus.error.code == "route_failed"
    and M._bus.error.detail == "max_dist" and #M._bus.offers == 0
    and M._bus.browsing == false and #sentData("ke_bus_route") == 0
    and failSnap and failSnap.error and failSnap.error.code == "route_failed"
    and failSnap.browsing == false
  M.onMission("bus_offers|")
  local keepErrorOk = M._bus.error and M._bus.error.code == "route_failed"
    and M._bus.browsing == false
  M.onMission("bus_offers|" .. offer1)
  local offerClearsError = M._bus.error == nil and #M._bus.offers == 1
  M._bus.browsing = true
  M.onMission("bus_error|busy|locked")
  local busyClearsBrowsing = M._bus.error and M._bus.error.code == "busy"
    and M._bus.browsing == false and lastGui("KunetskaMissionBus").browsing == false
  report("bus_route_failed_reports_and_clears_browsing",
    failRouteOk and keepErrorOk and offerClearsError and busyClearsBrowsing,
    "fail=" .. tostring(failRouteOk) .. " keep=" .. tostring(keepErrorOk)
      .. " offer=" .. tostring(offerClearsError) .. " busy=" .. tostring(busyClearsBrowsing)
      .. " ev=" .. tostring(failEvents[1]))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function() return {} end,
  }
  sent = {}
  M.onMission("bus_request|2|3|900")
  local noPoiOk = sentData("ke_bus_route_failed")[1] == "no_graph_no_pois|0"
    and M._bus.error and M._bus.error.code == "no_graph_no_pois"
    and M._bus.browsing == false and #M._bus.offers == 0
  resetState()
  vehicle = nil
  sent = {}
  M.onMission("bus_request|2|3|900")
  local noPosOk = sentData("ke_bus_route_failed")[1] == "no_position|no_vehicle"
    and M._bus.error and M._bus.error.code == "no_position"
    and M._bus.browsing == false and #M._bus.offers == 0
  report("bus_route_failed_no_pois_and_no_position",
    noPoiOk and noPosOk,
    "poi=" .. tostring(noPoiOk) .. " pos=" .. tostring(noPosOk))

  -- 9.14 GPS and markers for bus stops; mission/race priority preserved
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  local stops3 = "100,0,0,s,0,A;500,0,0,m,400,B;900,0,0,f,400,C"
  local navPaths = {}
  local realSetPathBus = core_groundMarkers.setPath
  core_groundMarkers.setPath = function(path)
    navPaths[#navPaths + 1] = path or false
    return realSetPathBus(path)
  end
  M.onMission("bus_start|T|L|1|linear|0|A → C|C|3|900|100|100|0|" .. stops3)
  local pStart = navPaths[#navPaths]
  local busMarker = M._markerState.bus
  local appliedStart = markerLogs.applied[#markerLogs.applied]
  local startInfo = appliedStart and appliedStart.info
  local startDir = startInfo and startInfo.normal
  local navStartOk = M._bus.target and approx(M._bus.target.x, 100)
    and type(pStart) == "table" and pStart[1] and approx(pStart[1].x, 100)
    and busMarker ~= nil and busMarker.kind == "sideColumnMarker"
    and startInfo and startInfo.pos and approx(startInfo.pos.x, 100)
    and startInfo.mode == "default" and approx(startInfo.radius, 15)
    and startDir and approx(startDir.x, 1) and approx(startDir.y, 0)
    and approx(startDir.z, 0)
  M.onMission("bus_state|T|1|to_stop|2|3|paf|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local pMove = navPaths[#navPaths]
  local appliedMove = markerLogs.applied[#markerLogs.applied]
  local moveInfo = appliedMove and appliedMove.info
  local navMoveOk = M._bus.target and approx(M._bus.target.x, 500)
    and type(pMove) == "table" and pMove[1] and approx(pMove[1].x, 500)
    and M._markerState.bus == busMarker
    and moveInfo and moveInfo.pos and approx(moveInfo.pos.x, 500)
    and moveInfo.mode == "default" and approx(moveInfo.radius, 15)
    and moveInfo.normal and approx(moveInfo.normal.x, 1) and approx(moveInfo.normal.z, 0)
  M.onMission("bus_state|T|2|service|2|3|paf|3|20|0|dwell|10|20|5|0||0|open|0|0")
  local pService = navPaths[#navPaths]
  local navServiceOk = M._bus.target and approx(M._bus.target.x, 500)
    and type(pService) == "table" and pService[1] and approx(pService[1].x, 500)
  M.onMission("bus_result|T|L|1|linear|0|A → C|C|completed|100|5|3|3|0|0||0|0")
  local pResult = navPaths[#navPaths]
  local navResultOk = M._bus.target == nil and M._markerState.bus == nil
    and M._markerState.busKey == nil and pResult == false
  M.onMission("bus_start|T|L|1|linear|0|A → C|C|3|900|100|100|0|" .. stops3)
  M.onMission("bus_idle|2|5")
  local pIdle = navPaths[#navPaths]
  local navIdleOk = M._bus.target == nil and M._markerState.bus == nil
    and pIdle == false
  core_groundMarkers.setPath = realSetPathBus
  report("bus_gps_marker_follows_stop_and_clears",
    navStartOk and navMoveOk and navServiceOk and navResultOk and navIdleOk,
    "start=" .. tostring(navStartOk) .. " move=" .. tostring(navMoveOk)
      .. " svc=" .. tostring(navServiceOk) .. " result=" .. tostring(navResultOk)
      .. " idle=" .. tostring(navIdleOk))

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  local prioPaths = {}
  local realSetPathPrio = core_groundMarkers.setPath
  core_groundMarkers.setPath = function(path)
    prioPaths[#prioPaths + 1] = path or false
    return realSetPathPrio(path)
  end
  M.onMission("bus_start|T|L|1|linear|0|A → C|C|3|900|100|100|0|" .. stops3)
  M.onMission("start|taxi|econom|Anna|200|300|5")
  local pTaxi = prioPaths[#prioPaths]
  local taxiPriorityOk = type(pTaxi) == "table" and pTaxi[1]
    and approx(pTaxi[1].x, 200) and M._markerState.mission ~= nil
    and M._markerState.bus == nil
  M.onMission("end|100|5|100|10|completed")
  local pBack = prioPaths[#prioPaths]
  local busRestoreOk = type(pBack) == "table" and pBack[1] and approx(pBack[1].x, 100)
    and M._markerState.mission == nil and M._markerState.bus ~= nil
    and M._markerState.bus.kind == "sideColumnMarker"
  M._race.raceActive = true
  M._race.checkpointsEnabled = true
  M._race.checkpoints = { vec3(777, 0, 0) }
  M._race.currentCpIdx = 1
  M._updateActiveGpsTarget()
  local pRace = prioPaths[#prioPaths]
  local racePriorityOk = type(pRace) == "table" and pRace[1] and approx(pRace[1].x, 777)
  M._race.raceActive = false
  M._race.checkpointsEnabled = false
  M._race.checkpoints = {}
  M._updateActiveGpsTarget()
  local pAfterRace = prioPaths[#prioPaths]
  local raceRestoreOk = type(pAfterRace) == "table" and pAfterRace[1]
    and approx(pAfterRace[1].x, 100)
  core_groundMarkers.setPath = realSetPathPrio
  report("bus_gps_priority_taxi_and_race",
    taxiPriorityOk and busRestoreOk and racePriorityOk and raceRestoreOk,
    "taxi=" .. tostring(taxiPriorityOk) .. " restore=" .. tostring(busRestoreOk)
      .. " race=" .. tostring(racePriorityOk) .. " raceBack=" .. tostring(raceRestoreOk))

  -- 9.15 repeat bus_start same trip keeps seq/timers/visuals
  resetState()
  vehicle = makeVehicle({ id = "veh-bus", x = 0, y = 0, z = 0 })
  seatState.seats = {
    { seatId = "driver", isDriver = true, occupied = true },
    { seatId = "p1", isDriver = false, occupied = false },
    { seatId = "p2", isDriver = false, occupied = false },
    { seatId = "p3", isDriver = false, occupied = false },
    { seatId = "p4", isDriver = false, occupied = false },
    { seatId = "p5", isDriver = false, occupied = false },
    { seatId = "p6", isDriver = false, occupied = false },
  }
  fakeClock = 200
  M.onMission("bus_start|T|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  M.onMission("bus_state|T|1|service|2|4|paff|4|6|500|dwell|10|20|5|0||0|open|1|10")
  M._busTick(0.1)
  local seqBefore = M._bus.seq
  local deadlineBefore = M._bus.timerDeadline
  local dummiesBefore = #M._bus.dummySeats
  local doorBefore = M._bus.doorCmdState
  local targetBefore = M._bus.target and M._bus.target.x
  M.onMission("bus_start|T|L|1|linear|0|A → D|D|4|1499|99|99|0|" .. stops4)
  local repeatOk = M._bus.active == true and M._bus.seq == seqBefore
    and M._bus.stopIndex == 2 and M._bus.timerDeadline == deadlineBefore
    and M._bus.phase == "service" and M._bus.doorCmdState == doorBefore
    and #M._bus.dummySeats == dummiesBefore and M._bus.serviceStarted == true
    and M._bus.target and approx(M._bus.target.x, targetBefore)
    and approx(M._bus.distance, 1499)
  M.onMission("bus_start|T2|L|1|linear|0|A → D|D|4|1000|90|90|0|" .. stops4)
  local newTripOk = M._bus.tripId == "T2" and M._bus.seq == -1
    and M._bus.stopIndex == 1 and M._bus.phase == "to_stop"
    and M._bus.doorCmdState == "closed" and #M._bus.dummySeats == 0
    and M._bus.serviceStarted == false and M._bus.damageSeq == 0
    and M._bus.timerKind == "" and M._bus.target
    and approx(M._bus.target.x, 0)
  report("bus_repeat_start_same_trip_keeps_state",
    repeatOk and newTripOk,
    "repeat=" .. tostring(repeatOk) .. " new=" .. tostring(newTripOk))

  -- 9.16 cancel carries trip_id while active, empty otherwise
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("bus_start|T|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  sent = {}
  local cancelActiveCall = ke_bus_cancel()
  local cancelActiveOk = cancelActiveCall and sentData("ke_bus_cancel")[1] == "T"
  M.onMission("bus_result|T|L|1|linear|0|A → D|D|completed|100|5|4|4|0|0||0|0")
  sent = {}
  ke_bus_cancel()
  local cancelResultOk = sentData("ke_bus_cancel")[1] == ""
  M.onMission("bus_offers|" .. offer1)
  sent = {}
  ke_bus_cancel()
  local cancelBrowseOk = sentData("ke_bus_cancel")[1] == ""
  report("bus_cancel_payload_trip_vs_idle",
    cancelActiveOk and cancelResultOk and cancelBrowseOk,
    "active=" .. tostring(sentData("ke_bus_cancel")[1]) .. " result="
      .. tostring(cancelResultOk) .. " browse=" .. tostring(cancelBrowseOk))

  -- 9.17 dummy seats follow vehicle change; doors reopen on new service
  resetState()
  vehicle = makeVehicle({ id = "veh-bus-a", x = 0, y = 0, z = 0 })
  seatState.seats = {
    { seatId = "driver", isDriver = true, occupied = true },
    { seatId = "p1", isDriver = false, occupied = false },
    { seatId = "p2", isDriver = false, occupied = false },
    { seatId = "p3", isDriver = false, occupied = false },
    { seatId = "p4", isDriver = false, occupied = false },
    { seatId = "p5", isDriver = false, occupied = false },
    { seatId = "p6", isDriver = false, occupied = false },
  }
  fakeClock = 300
  M.onMission("bus_start|T|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  M.onMission("bus_state|T|1|service|1|4|afff|6|6|0|dwell|5|10|5|0||0|open|0|0")
  M._busTick(0.1)
  local firstVehicleDummies = #M._bus.dummySeats == 4
  local clearBefore = #seatLogs.clearCalls
  local setBefore = #seatLogs.setCalls
  vehicle = makeVehicle({ id = "veh-bus-b", x = 0, y = 0, z = 0 })
  M._busTick(0.2)
  local newSets = {}
  for i = setBefore + 1, #seatLogs.setCalls do
    newSets[#newSets + 1] = seatLogs.setCalls[i]
  end
  local oldClears = {}
  for i = clearBefore + 1, #seatLogs.clearCalls do
    oldClears[#oldClears + 1] = seatLogs.clearCalls[i]
  end
  local changeOk = firstVehicleDummies and #newSets == 4 and #oldClears == 4
  if changeOk then
    for _, c in ipairs(oldClears) do
      if c.vehId ~= "veh-bus-a" then changeOk = false end
    end
    for _, c in ipairs(newSets) do
      if c.vehId ~= "veh-bus-b" then changeOk = false end
    end
  end
  M.onMission("bus_state|T|2|to_stop|1|4|afff|6|6|0|wait|5|10|5|0||0|closed|0|0")
  M._busTick(0.1)
  local closedAfterToStop = M._bus.doorCmdState == "closed"
  local cmdsClosed = #vehicleCommands
  M.onMission("bus_state|T|3|service|1|4|afff|6|6|0|dwell|5|10|5|0||0|open|0|0")
  M._busTick(0.1)
  local reopenedOk = closedAfterToStop and M._bus.doorCmdState == "open"
    and M._bus.doorOpenedStop == 1 and #vehicleCommands == cmdsClosed + 1
  report("bus_dummy_seats_vehicle_change_and_door_reopen",
    changeOk and reopenedOk,
    "change=" .. tostring(changeOk) .. " reopen=" .. tostring(reopenedOk))

  -- 9.18 timer deadline decay, continuation expiry, 0.5s HUD cadence, approx dist
  resetState()
  vehicle = makeVehicle({ x = 0, y = 10, z = 0, vx = 0, vy = 0, vz = 0 })
  fakeClock = 400
  M.onMission("bus_start|T|L|1|linear|0|A → C|C|3|900|100|100|1|" .. stops3)
  M._busTick(0.1)
  local expectedApprox = math.sqrt(100 * 100 + 10 * 10) * 1.3
  local approxDistOk = approx(M._bus.distanceNext, expectedApprox)
  M.onMission("bus_state|T|1|service|1|3|afff|0|20|0|dwell|10|20|5|0||0|open|0|0")
  guiEvents = {}
  fakeClock = 403
  M._busTick(0.1)
  local timerSnap = lastGui("KunetskaMissionBus")
  local timerDecayOk = timerSnap and approx(timerSnap.timer.left, 7)
    and approx(timerSnap.timer.limit, 20) and timerSnap.timer.kind == "dwell"
  local firstEmitCount = countGui("KunetskaMissionBus")
  fakeClock = 403.2
  M._busTick(0.1)
  local noEarlyEmit = countGui("KunetskaMissionBus") == firstEmitCount
  fakeClock = 403.6
  M._busTick(0.1)
  local secondEmit = countGui("KunetskaMissionBus") == firstEmitCount + 1
  fakeClock = 415
  M._emitBusHud()
  local expiredSnap = lastGui("KunetskaMissionBus")
  local timerFloorOk = expiredSnap and expiredSnap.timer.left == 0
  M.onMission("bus_result|T|L|1|linear|0|A → C|C|completed|100|5|3|3|0|0||0|0")
  fakeClock = 500
  M.onMission("bus_continuation|O2|L2|12|ring|1|Обратное кольцо через Склад|Вокзал|5|2400|240|300|0|10|1|10")
  fakeClock = 520
  M._busTick(0.1)
  local contExpired = lastGui("KunetskaMissionBus")
  local contExpiryOk = M._bus.continuation ~= nil and contExpired
    and contExpired.continuation and contExpired.continuation.seconds_left == 0
  report("bus_timer_continuation_hud_cadence",
    approxDistOk and timerDecayOk and noEarlyEmit and secondEmit
      and timerFloorOk and contExpiryOk,
    "dist=" .. tostring(approxDistOk) .. " decay=" .. tostring(timerDecayOk)
      .. " cadence=" .. tostring(noEarlyEmit and secondEmit)
      .. " floor=" .. tostring(timerFloorOk) .. " cont=" .. tostring(contExpiryOk))

  -- 9.19 via_label ring snapshot (17-field offers already covered in 9.4)
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  local ringStops = "0,0,0,s,0,A;300,0,0,m,300,B;600,0,0,m,300,C;0,0,0,f,600,A"
  M.onMission("bus_start|T|L|12|ring|0|Кольцевой через B|A|4|1200|100|100|0|" .. ringStops)
  local ringSnap = lastGui("KunetskaMissionBus")
  local viaRingOk = ringSnap and ringSnap.route
    and ringSnap.route.via_label == "B" and #ringSnap.route.stops == 4
    and ringSnap.route.stops[2].label == "B"
  report("bus_route_via_label_ring", viaRingOk,
    "via=" .. tostring(ringSnap and ringSnap.route and ringSnap.route.via_label))

  -- 9.20 bus_state seeds damage_seq/service_started after reload; 22-field state
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0, sectionDamage = 0, deformation = 0, vx = 10 })
  fakeClock = 600
  M.onMission("bus_start|T|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  M.onMission("bus_state|T|1|to_stop|1|4|afff|0|20|0|wait|5|10|5|0||0|closed|0|0|5|1")
  local seedOk = M._bus.damageSeq == 5 and M._bus.serviceStarted == true
  M._busTick(0.05)
  local baselineResetOk = approx(M._bus.dmgPrev, 0)
  vehicle.sectionDamage = 2.5
  fakeClock = 602.15
  M._busTick(0.05)
  local seededDmg = sentData("ke_bus_damage")
  local nextSeqOk = #seededDmg == 1 and seededDmg[1] == "T|6|2.5"
    and M._bus.damageSeq == 6
  M.onMission("bus_start|T2|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  local newTripResetOk = M._bus.damageSeq == 0 and M._bus.serviceStarted == false
  M.onMission("bus_state|T2|1|to_stop|2|4|paff|0|20|0|wait|5|10|5|0||0|closed|0|0")
  local stopIndexSeedsOk = M._bus.serviceStarted == true and M._bus.damageSeq == 0
  M.onMission("bus_start|T3|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  M.onMission("bus_state|T3|1|to_stop|1|4|afff|0|20|0|wait|5|10|5|0||0|closed|0|0|5|1")
  M.onMission("bus_state|T3|2|to_stop|1|4|afff|0|20|0|wait|5|10|5|0||0|closed|0|0")
  local maxKeepsSeqOk = M._bus.damageSeq == 5 and M._bus.serviceStarted == true
  report("bus_state_seeds_damage_seq_and_service_after_reload",
    seedOk and baselineResetOk and nextSeqOk and newTripResetOk
      and stopIndexSeedsOk and maxKeepsSeqOk,
    "seed=" .. tostring(seedOk) .. " base=" .. tostring(baselineResetOk)
      .. " next=" .. tostring(nextSeqOk) .. " reset=" .. tostring(newTripResetOk)
      .. " stopidx=" .. tostring(stopIndexSeedsOk) .. " max=" .. tostring(maxKeepsSeqOk))

  -- 9.21 continuation via_label: old 16-field -> "", new 17-field -> label
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  fakeClock = 700
  M.onMission("bus_continuation|O2|L2|12|ring|1|Обратное кольцо через Склад|Вокзал|5|2400|240|300|0|45|1|10|Склад")
  local contNewSnap = lastGui("KunetskaMissionBus")
  local contNewOk = M._bus.continuation and M._bus.continuation.via_label == "Склад"
    and contNewSnap and contNewSnap.continuation
    and contNewSnap.continuation.via_label == "Склад"
  M.onMission("bus_continuation|O2|L2|12|ring|1|Обратное кольцо через Склад|Вокзал|5|2400|240|300|0|45|1|10")
  local contOldSnap = lastGui("KunetskaMissionBus")
  local contOldOk = M._bus.continuation and M._bus.continuation.via_label == ""
    and contOldSnap and contOldSnap.continuation
    and contOldSnap.continuation.via_label == ""
  report("bus_continuation_via_label_old_and_new", contNewOk and contOldOk,
    "new=" .. tostring(contNewOk) .. " old=" .. tostring(contOldOk))

  -- 9.22 bus_cancel reason -> error, clears active/GPS/marker/dummies
  resetState()
  vehicle = makeVehicle({ id = "veh-bus-c", x = 0, y = 0, z = 0 })
  seatState.seats = {
    { seatId = "driver", isDriver = true, occupied = true },
    { seatId = "p1", isDriver = false, occupied = false },
    { seatId = "p2", isDriver = false, occupied = false },
    { seatId = "p3", isDriver = false, occupied = false },
    { seatId = "p4", isDriver = false, occupied = false },
  }
  fakeClock = 800
  local cancelStops = "100,0,0,s,0,A;500,0,0,m,400,B;900,0,0,f,400,C"
  M.onMission("bus_start|T|L|1|linear|0|A → C|C|3|900|100|100|0|" .. cancelStops)
  M.onMission("bus_state|T|1|service|1|3|afff|4|4|0|dwell|5|10|5|0||0|open|0|0|4|1")
  M._busTick(0.1)
  local cancelHadMarker = M._markerState.bus ~= nil and #M._bus.dummySeats == 4
  local realSetPathCancel = core_groundMarkers.setPath
  local cancelNav = nil
  core_groundMarkers.setPath = function(path)
    if path == nil then cancelNav = true end
    return realSetPathCancel(path)
  end
  M.onMission("bus_cancel|race_active|T")
  core_groundMarkers.setPath = realSetPathCancel
  local cancelReasonSnap = lastGui("KunetskaMissionBus")
  local cancelReasonOk = cancelHadMarker
    and M._bus.active == false and M._bus.tripId == nil
    and M._bus.error and M._bus.error.code == "race_active"
    and M._bus.error.detail == ""
    and #M._bus.offers == 0 and M._bus.continuation == nil
    and #M._bus.stops == 0 and M._bus.target == nil
    and M._markerState.bus == nil and cancelNav == true
    and #M._bus.dummySeats == 0 and M._bus.doorCmdState == "closed"
    and M._bus.serviceStarted == false and M._bus.damageSeq == 0
    and cancelReasonSnap and cancelReasonSnap.active == false
    and cancelReasonSnap.error and cancelReasonSnap.error.code == "race_active"
    and cancelReasonSnap.route == nil
    and cancelReasonSnap.offers and #cancelReasonSnap.offers == 0
  M.onMission("bus_start|T|L|1|linear|0|A → C|C|3|900|100|100|0|" .. cancelStops)
  local startClearsErrorOk = M._bus.error == nil
  M.onMission("start|taxi|econom|Anna|200|300|5")
  local restorePaths = {}
  core_groundMarkers.setPath = function(path)
    restorePaths[#restorePaths + 1] = path or false
    return realSetPathCancel(path)
  end
  M.onMission("bus_cancel|duel_active|T")
  core_groundMarkers.setPath = realSetPathCancel
  local pRestored = restorePaths[#restorePaths]
  local restoreOk = type(pRestored) == "table" and pRestored[1]
    and approx(pRestored[1].x, 200)
    and M._markerState.mission ~= nil and M._markerState.bus == nil
    and M._bus.error and M._bus.error.code == "duel_active"
    and M._bus.active == false
  report("bus_cancel_reason_error_and_cleanup",
    cancelReasonOk and startClearsErrorOk and restoreOk,
    "reason=" .. tostring(cancelReasonOk) .. " start=" .. tostring(startClearsErrorOk)
      .. " restore=" .. tostring(restoreOk))

  -- 9.23 empty bus_offers keeps error; bus_request resets error/offers
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return { busPoi(100, 0, "A"), busPoi(600, 0, "B"), busPoi(2000, 0, "C") }
    end,
  }
  M.onMission("bus_offers|" .. offer1)
  M.onMission("bus_error|offer_expired|")
  M.onMission("bus_offers|")
  local keepErrSnap = lastGui("KunetskaMissionBus")
  local offerKeepErrOk = #M._bus.offers == 0
    and M._bus.error and M._bus.error.code == "offer_expired"
    and keepErrSnap and keepErrSnap.error
    and keepErrSnap.error.code == "offer_expired"
    and keepErrSnap.offers and #keepErrSnap.offers == 0
  sent = {}
  M.onMission("bus_request|2|3|900")
  local reqResetOk = M._bus.error == nil and #M._bus.offers == 0
    and M._bus.browsing == true and #sentData("ke_bus_route") >= 1
  M.onMission("bus_offers|" .. offer1)
  M.onMission("bus_offers|")
  local emptyClearsOk = #M._bus.offers == 0 and M._bus.error == nil
  report("bus_offers_empty_keeps_error_and_request_resets",
    offerKeepErrOk and reqResetOk and emptyClearsOk,
    "keep=" .. tostring(offerKeepErrOk) .. " req=" .. tostring(reqResetOk)
      .. " empty=" .. tostring(emptyClearsOk))

  -- 9.24 fresh trip start teleports car 35 m behind first stop along route axis,
  -- faces forward, zeroes velocity; first stop stays active until arrival
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bus", x = 50, y = 60, z = 1, vx = 7, vy = 2, vz = 0 })
  local tpStops = "100,200,5,s,0,A;300,200,5,m,200,B;500,250,0,f,200,C"
  M.ke_bus_accept("TP")
  M.onMission("bus_start|TTP|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  local noTeleportOnStartOnly = (vehicle.teleportCount or 0) == 0
    and M._bus.teleportTrip == nil
  M.onMission("bus_state|TTP|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local tp = vehicle.lastTeleport
  local qd = quatLogs[#quatLogs] and quatLogs[#quatLogs].dir
  local velocityCmd = false
  for _, cmd in ipairs(vehicleCommands) do
    if tostring(cmd):find("setVelocity(vec3(0,0,0))", 1, true) then velocityCmd = true end
  end
  local tpOk = noTeleportOnStartOnly and vehicle.teleportCount == 1
    and tp and approx(tp.x, 65) and approx(tp.y, 200) and approx(tp.z, 5.8)
    and qd and approx(qd.x, 1) and approx(qd.y, 0) and approx(qd.z, 0)
    and velocityCmd and M._bus.teleportTrip == "TTP"
    and approx(M._bus.teleportGraceUntil, 102)
  sent = {}
  fakeClock = 100.1
  M._busTick(0.1)
  local spawnNoArrive = #sentData("ke_bus_arrive") == 0 and M._bus.arriveSent == false
    and M._bus.stopStates:sub(1, 1) == "a"
  vehicle.x, vehicle.y, vehicle.z = 100, 200, 5
  vehicle.vx, vehicle.vy, vehicle.vz = 0, 0, 0
  fakeClock = 100.7
  M._busTick(0.1)
  local tpArrive = sentData("ke_bus_arrive")
  local arriveOk = #tpArrive == 1 and tpArrive[1]:sub(1, 4) == "TTP|"
    and M._bus.arriveSent == true
  report("bus_start_teleports_to_first_stop_and_arrives",
    tpOk and spawnNoArrive and arriveOk,
    "tp=" .. tostring(tpOk) .. " noarr=" .. tostring(spawnNoArrive)
      .. " arrive=" .. tostring(#tpArrive)
      .. " pos=" .. tostring(tp and (tostring(tp.x) .. "," .. tostring(tp.y) .. "," .. tostring(tp.z)))
      .. " qdir=" .. tostring(qd and (tostring(qd.x) .. "," .. tostring(qd.y))))

  -- 9.25 same trip replay and mid-trip states never teleport
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bus", x = 50, y = 60, z = 1 })
  M.ke_bus_accept("T1")
  M.onMission("bus_start|T1|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|T1|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local once = vehicle.teleportCount == 1
  M.onMission("bus_start|T1|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|T1|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local sameTripNoRepeat = vehicle.teleportCount == 1
  M.onMission("bus_state|T1|2|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local sameTripNewSeqNoRepeat = vehicle.teleportCount == 1
  M.ke_bus_accept("T2")
  M.onMission("bus_start|T2|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|T2|1|to_stop|2|3|paf|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local midStopNoTeleport = vehicle.teleportCount == 1
  M.ke_bus_accept("T3")
  M.onMission("bus_start|T3|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|T3|1|service|1|3|aff|0|20|500|dwell|10|20|5|0||0|open|0|0")
  local serviceNoTeleport = vehicle.teleportCount == 1
  M.ke_bus_accept("T4")
  M.onMission("bus_start|T4|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|T4|1|to_stop|1|3|aff|0|20|500|wait|10|20|5|0||0|closed|0|0|3|1")
  local serviceStartedNoTeleport = vehicle.teleportCount == 1
  report("bus_teleport_once_per_trip_and_not_mid_trip",
    once and sameTripNoRepeat and sameTripNewSeqNoRepeat and midStopNoTeleport
      and serviceNoTeleport and serviceStartedNoTeleport,
    "count=" .. tostring(vehicle.teleportCount) .. " once=" .. tostring(once)
      .. " repeat=" .. tostring(sameTripNoRepeat)
      .. " seq=" .. tostring(sameTripNewSeqNoRepeat)
      .. " mid=" .. tostring(midStopNoTeleport)
      .. " svc=" .. tostring(serviceNoTeleport)
      .. " started=" .. tostring(serviceStartedNoTeleport))

  -- 9.26 continuation with new trip id teleports behind new route's first stop;
  -- reverse route spawns on the opposite side and turns the car around
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bus", x = 50, y = 60, z = 1 })
  local fwdStops = "100,200,5,s,0,A;300,200,5,f,200,B"
  local revStops = "300,200,5,s,0,B;100,200,5,f,200,A"
  M.ke_bus_accept("TF")
  M.onMission("bus_start|TF|L|1|linear|0|A → B|B|2|200|100|100|0|" .. fwdStops)
  M.onMission("bus_state|TF|1|to_stop|1|2|af|0|20|0|wait|5|10|5|0||0|closed|0|0")
  local fwdQ = quatLogs[#quatLogs] and quatLogs[#quatLogs].dir
  local fwdOk = vehicle.teleportCount == 1
    and approx(vehicle.x, 65) and approx(vehicle.y, 200)
    and fwdQ and approx(fwdQ.x, 1) and approx(fwdQ.y, 0)
  M.onMission("bus_result|TF|L|1|linear|0|A → B|B|completed|100|5|2|2|0|0||0|0")
  M.ke_bus_continue("TR")
  M.onMission("bus_start|TR|L|1|linear|1|B → A|A|2|200|100|100|0|" .. revStops)
  M.onMission("bus_state|TR|1|to_stop|1|2|af|0|20|0|wait|5|10|5|0||0|closed|0|0")
  local rev = vehicle.lastTeleport
  local revQ = quatLogs[#quatLogs] and quatLogs[#quatLogs].dir
  sent = {}
  fakeClock = 100.1
  M._busTick(0.1)
  local revNoArrive = #sentData("ke_bus_arrive") == 0 and M._bus.arriveSent == false
    and M._bus.stopStates:sub(1, 1) == "a"
  vehicle.x, vehicle.y, vehicle.z = 300, 200, 5
  vehicle.vx, vehicle.vy, vehicle.vz = 0, 0, 0
  fakeClock = 100.7
  M._busTick(0.1)
  local revArrive = sentData("ke_bus_arrive")
  local revOk = vehicle.teleportCount == 2
    and rev and approx(rev.x, 335) and approx(rev.y, 200)
    and revQ and approx(revQ.x, -1) and approx(revQ.y, 0)
    and M._bus.teleportTrip == "TR"
    and revNoArrive and #revArrive == 1 and revArrive[1]:sub(1, 3) == "TR|"
  report("bus_teleport_new_trip_continue_reverse",
    fwdOk and revOk,
    "fwd=" .. tostring(fwdOk) .. " rev=" .. tostring(revOk)
      .. " count=" .. tostring(vehicle.teleportCount))

  -- 9.27 taxi mission never teleports the car
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-taxi", x = 50, y = 60, z = 1 })
  M.onMission("start|taxi|econom|Anna|100|200|5")
  M.onMission("prompt|wait_loading")
  M.onMission("loaded|300|400|6|Drop")
  local taxiNoTp = (vehicle.teleportCount or 0) == 0
    and vehicle.x == 50 and vehicle.y == 60 and vehicle.z == 1
  report("bus_teleport_does_not_touch_taxi",
    taxiNoTp,
    "count=" .. tostring(vehicle.teleportCount) .. " pos="
      .. tostring(vehicle.x) .. "," .. tostring(vehicle.y))

  -- 9.28 teleport grace suppresses damage/harsh for 2s, then rebaselines and resumes
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bus", x = 50, y = 60, z = 1,
    sectionDamage = 0, deformation = 0, vx = 8 })
  M.ke_bus_accept("TG")
  M.onMission("bus_start|TG|L|1|linear|0|A → D|D|4|1500|100|100|0|" .. stops4)
  M.onMission("bus_state|TG|1|to_stop|1|4|afff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local graceSet = approx(M._bus.teleportGraceUntil, 102)
  fakeClock = 101
  M.onMission("bus_state|TG|2|service|1|4|afff|0|20|0|dwell|5|10|5|0||0|open|0|0")
  vehicle.sectionDamage = 5
  vehicle.vx = 50
  sent = {}
  fakeClock = 101.5
  M._busTick(0.05)
  local silentInGrace = countSent("ke_bus_damage") == 0
    and M._bus.serviceBaseline == false and M._bus.dmgPrev == nil
  fakeClock = 102.1
  M._busTick(0.05)
  local rebaselined = countSent("ke_bus_damage") == 0
    and M._bus.serviceBaseline == true and approx(M._bus.dmgPrev, 5)
  vehicle.sectionDamage = 6.5
  fakeClock = 104.2
  M._busTick(0.05)
  local afterGuardDmg = sentData("ke_bus_damage")
  local resumed = #afterGuardDmg == 1 and afterGuardDmg[1] == "TG|1|1.5"
  report("bus_teleport_grace_blocks_damage_then_resumes",
    graceSet and silentInGrace and rebaselined and resumed,
    "grace=" .. tostring(graceSet) .. " silent=" .. tostring(silentInGrace)
      .. " base=" .. tostring(rebaselined) .. " dmg="
      .. table.concat(afterGuardDmg, ","))

  -- 9.29 bus stop checkpoint marker normal follows route direction on turns
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  local turnStops = "100,0,0,s,0,A;100,200,0,m,200,B;500,200,0,f,400,C"
  M.onMission("bus_start|TM|L|1|linear|0|A → C|C|3|900|100|100|0|" .. turnStops)
  local turnMarker = M._markerState.bus
  local turnApplied1 = markerLogs.applied[#markerLogs.applied]
  local turnDir1 = turnApplied1 and turnApplied1.info and turnApplied1.info.normal
  local turnOk1 = turnMarker and turnMarker.kind == "sideColumnMarker"
    and turnApplied1.info.mode == "default" and approx(turnApplied1.info.radius, 15)
    and turnDir1 and approx(turnDir1.x, 0) and approx(turnDir1.y, 1) and approx(turnDir1.z, 0)
  M.onMission("bus_state|TM|1|to_stop|2|3|paf|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local turnApplied2 = markerLogs.applied[#markerLogs.applied]
  local turnDir2 = turnApplied2 and turnApplied2.info and turnApplied2.info.normal
  local turnOk2 = M._markerState.bus == turnMarker
    and turnApplied2.info and approx(turnApplied2.info.pos.x, 100)
    and approx(turnApplied2.info.pos.y, 200)
    and turnDir2 and approx(turnDir2.x, 1) and approx(turnDir2.y, 0) and approx(turnDir2.z, 0)
  report("bus_marker_checkpoint_direction_follows_route",
    turnOk1 and turnOk2,
    "first=" .. tostring(turnOk1) .. " second=" .. tostring(turnOk2)
      .. " dir2=" .. tostring(turnDir2 and (tostring(turnDir2.x) .. "," .. tostring(turnDir2.y))))

  -- 9.30 POI collect: vec3-like userdata pos, bigmap/trigger/mission names, road label
  resetState()
  local function udPos(x, y, z)
    local u = nil
    pcall(function()
      if io and io.tmpfile and debug and debug.setmetatable then
        local f = io.tmpfile()
        if f then
          debug.setmetatable(f, { __index = function(_, k)
            if k == "x" then return x elseif k == "y" then return y elseif k == "z" then return z end
          end })
          if type(f) ~= "table" then
            local okx, vx = pcall(function() return f.x end)
            if okx and vx == x then u = f end
          end
        end
      end
    end)
    if u then return u end
    return { x = x, y = y, z = z }
  end
  local p1, p2, p3, p4 = udPos(100, 100, 5), udPos(600, 100, 5),
    udPos(600, 600, 5), udPos(100, 600, 5)
  local nonTablePos = type(p1) ~= "table"
  _G._tr = function(key)
    if key == "poi.airstrip" then return "Airstrip" end
    return key
  end
  _G.gameplay_missions_missions = {
    getMissionById = function(id)
      if id == 42 then return { name = "Airfield" } end
      return nil
    end,
  }
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        { markerInfo = {
            gasStationMarker = { pos = p1 },
            bigmapMarker = { pos = p1, name = "poi.airstrip" },
          } },
        { markerInfo = { vehicleTrigger = { pos = p2, name = "Fuel Depot" } } },
        { markerInfo = { missionMarker = { pos = p3 } }, data = { type = "mission", missionId = 42 } },
        { markerInfo = { bigmapMarker = { pos = p4, name = "poi.missing.key" } } },
      }
    end,
  }
  local collected = M._busCollectPois()
  local byLabel = {}
  local emptyCount = 0
  for _, c in ipairs(collected) do
    byLabel[c.label] = c
    if c.label == nil or c.label == "" then emptyCount = emptyCount + 1 end
  end
  local collectOk = #collected == 4 and emptyCount == 0
    and byLabel["Airstrip"] ~= nil and approx(byLabel["Airstrip"].x, 100)
    and byLabel["Fuel Depot"] ~= nil and approx(byLabel["Fuel Depot"].x, 600)
    and byLabel["Airfield"] ~= nil and approx(byLabel["Airfield"].y, 600)
    and byLabel["poi.missing.key"] ~= nil
  local poiNameOk = M._missionPoiName(105, 105, 5) == "Airstrip"
    and M._missionPoiName(101, 600, 5) == "poi.missing.key"
  mapData.nodes = {
    r1 = { pos = { x = 110, y = 105, z = 0 }, links = { r2 = { drivability = 1 } } },
    r2 = { pos = { x = 230, y = 105, z = 0 }, links = { r1 = { drivability = 1 } } },
  }
  local roads = M._busRoadFallback({ x = 0, y = 0, z = 0 }, collected)
  local roadNamed = false
  for _, r in ipairs(roads) do
    if r.label == "Airstrip" then roadNamed = true end
  end
  report("bus_poi_collect_userdata_pos_and_names",
    collectOk and poiNameOk and roadNamed,
    "nonTable=" .. tostring(nonTablePos) .. " n=" .. tostring(#collected)
      .. " empty=" .. tostring(emptyCount) .. " roads=" .. tostring(roadNamed))

  do
  -- 9.31 long POI route: spans far stops instead of staying in a near cluster
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        busPoi(0, 0, "Depot"),
        busPoi(7000, 0, "Village"),
        busPoi(14000, 0, "Market"),
        busPoi(21000, 0, "Harbor"),
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|30000")
  local compactRoutes = sentData("ke_bus_route")
  local cFails = sentData("ke_bus_route_failed")
  local cLinParts = compactRoutes[1] and split(compactRoutes[1]) or {}
  local cRecs = busStopRecords(cLinParts[6])
  local cLabels = {}
  local cRealNames = true
  local minX, maxX = 1e9, 0
  for _, rec in ipairs(cRecs) do
    local label = rec[6] or ""
    cLabels[label] = true
    if label:find("Остановка", 1, true) then cRealNames = false end
    local x = tonumber(rec[1]) or 0
    if x < minX then minX = x end
    if x > maxX then maxX = x end
  end
  local cTotal = sumLegs(cRecs)
  local compactOk = #cFails == 0 and #compactRoutes >= 1 and cLinParts[1] == "linear"
    and cLinParts[2] == "1" and #cRecs >= 3 and cRealNames
    and cLabels["Depot"] and cLabels["Village"] and cLabels["Market"] and cLabels["Harbor"]
    and maxX >= 21000 and cTotal > 15000 and cTotal <= 30000
    and approx(tonumber(cLinParts[4]) or 0, cTotal)

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        busPoi(200, 200, "Loop A"),
        busPoi(600, 200, "Loop B"),
        busPoi(600, 600, "Loop C"),
        busPoi(200, 600, "Loop D"),
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|15000")
  local loopRoutes = sentData("ke_bus_route")
  local loopRingSent = #loopRoutes == 2 and split(loopRoutes[2])[1] == "ring"
  report("bus_long_poi_route_spans_far_stops",
    compactOk and loopRingSent,
    "compact=" .. tostring(compactOk) .. " stops=" .. tostring(#cRecs)
      .. " len=" .. tostring(cTotal) .. " ring=" .. tostring(loopRingSent))
  end

  do
  -- 9.32 long graph route: far road nodes are hooked, not just the near cluster
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  local graphXs = { 0, 350, 700, 1050, 3000, 5000 }
  local clusterNodes = {}
  for i, x in ipairs(graphXs) do
    clusterNodes["g" .. i] = { pos = { x = x, y = 0, z = 0 }, links = {} }
  end
  for i = 1, #graphXs do
    for j = 1, #graphXs do
      if i ~= j then clusterNodes["g" .. i].links["g" .. j] = { drivability = 1 } end
    end
  end
  mapData.nodes = clusterNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        busPoi(0, 0, "Depot"),
        busPoi(350, 0, "Market"),
        busPoi(700, 0, "School"),
        busPoi(1050, 0, "Terminal"),
        busPoi(3000, 0, "Quarry"),
        busPoi(5000, 0, "Mine"),
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|3|5|15000")
  local gRoutes = sentData("ke_bus_route")
  local gFails = sentData("ke_bus_route_failed")
  local gLin = gRoutes[1] and split(gRoutes[1]) or {}
  local gRecs = busStopRecords(gLin[6])
  local gLabels = {}
  local gOk = #gFails == 0 and #gRecs >= 3 and gLin[1] == "linear" and gLin[2] == "0"
  for _, rec in ipairs(gRecs) do
    local label = rec[6] or ""
    gLabels[label] = true
    if label:find("Остановка", 1, true) then gOk = false end
  end
  local gLen = sumLegs(gRecs)
  gOk = gOk and gLabels["Depot"] and gLabels["Terminal"]
    and gLabels["Quarry"] and gLabels["Mine"]
    and gLen >= 4500 and gLen <= 15000
    and approx(tonumber(gLin[4]) or 0, gLen)
  report("bus_long_graph_route_uses_far_nodes",
    gOk,
    "stops=" .. tostring(#gRecs) .. " len=" .. tostring(gLen)
      .. " routes=" .. tostring(#gRoutes) .. " fails=" .. table.concat(gFails, ","))
  end

  do
  -- 9.33 single POI scan per bus route request with road fallback
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  local scanNodes = {}
  for i, x in ipairs({ 0, 400, 800, 1200 }) do
    scanNodes["s" .. i] = { pos = { x = x, y = 0, z = 0 }, links = {} }
  end
  for i = 1, 4 do
    for j = 1, 4 do
      if i ~= j then scanNodes["s" .. i].links["s" .. j] = { drivability = 1 } end
    end
  end
  mapData.nodes = scanNodes
  local poiScans = 0
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      poiScans = poiScans + 1
      return { busPoi(0, 0, "Depot") }
    end,
  }
  local origMissionPoiName = M._missionPoiName
  local missionPoiCalls = 0
  M._missionPoiName = function(...)
    missionPoiCalls = missionPoiCalls + 1
    return origMissionPoiName(...)
  end
  sent = {}
  M.onMission("bus_request|4|4|15000")
  M._missionPoiName = origMissionPoiName
  local scanRoutes = sentData("ke_bus_route")
  report("bus_route_single_poi_scan_on_road_fallback",
    #scanRoutes >= 1 and poiScans == 1 and missionPoiCalls == 0,
    "routes=" .. tostring(#scanRoutes) .. " scans=" .. tostring(poiScans)
      .. " mission=" .. tostring(missionPoiCalls))

  -- 9.34 teleport failure (safeTeleport false / silent no-move / fallback no-move) retries
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bus", x = 50, y = 60, z = 1 })
  local safeCalls = 0
  local safeTarget, safeRot
  _G.spawn = {
    safeTeleport = function(_, pos, rot)
      safeCalls = safeCalls + 1
      safeTarget = pos
      safeRot = rot
      return false
    end,
  }
  M.ke_bus_accept("TF")
  M.onMission("bus_start|TF|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TF|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local safeFailOk = safeCalls == 1 and (vehicle.teleportCalls or 0) == 0
    and (vehicle.teleportCount or 0) == 0 and M._bus.teleportTrip == nil
    and approx(vehicle.x, 50) and approx(M._bus.teleportRetryAt, 101)
    and safeTarget and approx(safeTarget.x, 65) and approx(safeTarget.y, 200)
    and approx(safeTarget.z, 5)
    and safeRot and approx(safeRot.x, 1) and approx(safeRot.y, 0)
  _G.spawn = {
    safeTeleport = function()
      safeCalls = safeCalls + 1
      return true
    end,
  }
  fakeClock = 101.1
  M._busTick(0.1)
  local silentRetryOk = safeCalls == 2 and (vehicle.teleportCalls or 0) == 0
    and (vehicle.teleportCount or 0) == 0 and M._bus.teleportTrip == nil
    and M._bus.teleportRejected == false
    and approx(vehicle.x, 50) and approx(M._bus.teleportRetryAt, 102.1)
  _G.spawn = nil
  vehicle.noTeleportMove = true
  fakeClock = 102.2
  M._busTick(0.1)
  local attempt = vehicle.lastTeleportAttempt
  local noMoveRetryOk = vehicle.teleportCalls == 1 and (vehicle.teleportCount or 0) == 0
    and M._bus.teleportTrip == nil and M._bus.teleportRejected == false
    and approx(vehicle.x, 50)
    and attempt and approx(attempt.x, 65) and approx(attempt.y, 200)
    and approx(attempt.z, 5.8)
    and approx(M._bus.teleportRetryAt, 103.2)
  vehicle.noTeleportMove = false
  fakeClock = 103.3
  M._busTick(0.1)
  local retryOk = vehicle.teleportCalls == 2 and vehicle.teleportCount == 1
    and M._bus.teleportTrip == "TF" and approx(vehicle.x, 65)
    and approx(vehicle.y, 200) and approx(vehicle.z, 5.8)
    and approx(M._bus.teleportGraceUntil, 105.3)
  report("bus_teleport_failure_retries",
    safeFailOk and silentRetryOk and noMoveRetryOk and retryOk,
    "safe=" .. tostring(safeFailOk) .. " silent=" .. tostring(silentRetryOk)
      .. " nomove=" .. tostring(noMoveRetryOk)
      .. " retry=" .. tostring(retryOk) .. " calls=" .. tostring(safeCalls))

  -- 9.34b bad landing on stop1 is rejected: arrive stays blocked and retry spawns behind stop1
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bus", x = 50, y = 60, z = 1 })
  _G.spawn = {
    safeTeleport = function(v)
      v:setPositionRotation(100, 200, 5, 0, 0, 0, 1)
      return true
    end,
  }
  M.ke_bus_accept("TW")
  M.onMission("bus_start|TW|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TW|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local wrongLandingRejected = vehicle.teleportCount == 1 and M._bus.teleportTrip == nil
    and M._bus.teleportRejected == true and approx(M._bus.teleportRetryAt, 101)
  sent = {}
  fakeClock = 100.1
  M._busTick(0.1)
  local noArriveOnBadLanding = #sentData("ke_bus_arrive") == 0
    and M._bus.arriveSent == false and M._bus.teleportTrip == nil
    and M._bus.stopStates:sub(1, 1) == "a"
  _G.spawn = nil
  fakeClock = 101.1
  M._busTick(0.1)
  local retriedOk = vehicle.teleportCount == 2 and M._bus.teleportTrip == "TW"
    and approx(vehicle.x, 65) and approx(vehicle.y, 200)
    and M._bus.teleportRejected == false
  vehicle.x, vehicle.y, vehicle.z = 100, 200, 5
  vehicle.vx, vehicle.vy, vehicle.vz = 0, 0, 0
  fakeClock = 101.7
  M._busTick(0.1)
  local arriveAfterMove = sentData("ke_bus_arrive")
  local arriveOnArrivalOk = #arriveAfterMove == 1
    and arriveAfterMove[1]:sub(1, 3) == "TW|" and M._bus.arriveSent == true
  report("bus_teleport_rejects_wrong_landing",
    wrongLandingRejected and noArriveOnBadLanding and retriedOk and arriveOnArrivalOk,
    "wrong=" .. tostring(wrongLandingRejected) .. " noarr=" .. tostring(noArriveOnBadLanding)
      .. " retried=" .. tostring(retriedOk) .. " arrive=" .. tostring(#arriveAfterMove)
      .. " count=" .. tostring(vehicle.teleportCount))

  -- 9.34c bad landing followed by vehicle change completes attempt and clears rejection
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bad", x = 50, y = 60, z = 1 })
  _G.spawn = {
    safeTeleport = function(v)
      v:setPositionRotation(100, 200, 5, 0, 0, 0, 1)
      return true
    end,
  }
  M.ke_bus_accept("TVR")
  M.onMission("bus_start|TVR|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TVR|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local rejectedBeforeSwap = M._bus.teleportRejected == true
    and M._bus.teleportTrip == nil and M._bus.teleportVehId == "veh-bad"
  _G.spawn = nil
  local goodVeh = makeVehicle({ id = "veh-good", x = 500, y = 600, z = 1 })
  vehicle = goodVeh
  fakeClock = 101.1
  M.onMission("bus_state|TVR|2|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local swapAccepted = (goodVeh.teleportCalls or 0) == 0
    and (goodVeh.teleportCount or 0) == 0
    and approx(goodVeh.x, 500) and approx(goodVeh.y, 600)
    and M._bus.teleportTrip == "TVR" and M._bus.teleportRejected == false
  goodVeh.x, goodVeh.y, goodVeh.z = 100, 200, 5
  goodVeh.vx, goodVeh.vy, goodVeh.vz = 0, 0, 0
  sent = {}
  fakeClock = 101.2
  M._busTick(0.1)
  local swappedArrive = sentData("ke_bus_arrive")
  local swapArriveOk = #swappedArrive == 1
    and swappedArrive[1]:sub(1, 4) == "TVR|" and M._bus.arriveSent == true
  report("bus_teleport_vehicle_change_clears_rejected",
    rejectedBeforeSwap and swapAccepted and swapArriveOk,
    "rejected=" .. tostring(rejectedBeforeSwap)
      .. " swap=" .. tostring(swapAccepted)
      .. " arrive=" .. tostring(#swappedArrive))

  -- 9.35 vehicle already at first stop: handled without movement
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bus", x = 100, y = 200, z = 5 })
  M.ke_bus_accept("TS")
  M.onMission("bus_start|TS|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TS|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local nearStartOk = (vehicle.teleportCalls or 0) == 0
    and (vehicle.teleportCount or 0) == 0 and M._bus.teleportTrip == "TS"
    and M._bus.teleportVehId == "veh-bus"
  sent = {}
  fakeClock = 100.1
  M._busTick(0.1)
  local nearArriveOk = #sentData("ke_bus_arrive") == 1
  report("bus_teleport_skips_when_already_at_start",
    nearStartOk and nearArriveOk,
    "start=" .. tostring(nearStartOk) .. " arrive=" .. tostring(nearArriveOk))

  -- 9.36 teleport blocked during race/duel, retries after race state clears
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-bus", x = 50, y = 60, z = 1 })
  M.ke_bus_accept("TB")
  M.onMission("bus_start|TB|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M._race.raceActive = true
  M.onMission("bus_state|TB|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local raceBlocked = (vehicle.teleportCalls or 0) == 0
    and (vehicle.teleportCount or 0) == 0 and M._bus.teleportTrip == nil
    and approx(vehicle.x, 50)
  M._race.raceActive = false
  M._race.finishPos = vec3(250, 250, 0)
  fakeClock = 101.1
  M.onMission("bus_state|TB|2|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local duelBlocked = (vehicle.teleportCalls or 0) == 0
    and M._bus.teleportTrip == nil and approx(vehicle.x, 50)
  M._race.finishPos = nil
  fakeClock = 102.2
  M._busTick(0.1)
  local afterRaceOk = vehicle.teleportCount == 1
    and M._bus.teleportTrip == "TB" and approx(vehicle.x, 65) and approx(vehicle.y, 200)
  report("bus_teleport_blocked_during_race_or_duel",
    raceBlocked and duelBlocked and afterRaceOk,
    "race=" .. tostring(raceBlocked) .. " duel=" .. tostring(duelBlocked)
      .. " after=" .. tostring(afterRaceOk))

  -- 9.37 vehicle change on same trip is not teleported; new trip resets binding
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-old", x = 50, y = 60, z = 1, noTeleportMove = true })
  M.ke_bus_accept("TV")
  M.onMission("bus_start|TV|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TV|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local boundOld = M._bus.teleportVehId == "veh-old" and M._bus.teleportTrip == nil
  local newVeh = makeVehicle({ id = "veh-new", x = 500, y = 600, z = 1 })
  vehicle = newVeh
  fakeClock = 101.1
  M.onMission("bus_state|TV|2|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local newVehSkipped = (newVeh.teleportCalls or 0) == 0
    and (newVeh.teleportCount or 0) == 0 and approx(newVeh.x, 500)
    and M._bus.teleportTrip == "TV"
  M.onMission("bus_result|TV|L|1|linear|0|A → C|C|completed|100|5|3|3|0|0||0|0")
  local nextVeh = makeVehicle({ id = "veh-next", x = 700, y = 800, z = 1 })
  vehicle = nextVeh
  M.ke_bus_continue("TV2")
  M.onMission("bus_start|TV2|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TV2|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local nextTripMoved = nextVeh.teleportCount == 1
    and M._bus.teleportTrip == "TV2" and M._bus.teleportVehId == "veh-next"
    and approx(nextVeh.x, 65) and approx(nextVeh.y, 200)
  report("bus_teleport_vehicle_change_same_trip_skipped",
    boundOld and newVehSkipped and nextTripMoved,
    "bound=" .. tostring(boundOld) .. " skipped=" .. tostring(newVehSkipped)
      .. " next=" .. tostring(nextTripMoved))
  end

  do
  -- 9.38 teleport requires explicit accept/continue (hello replay no longer teleports)
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-hello", x = 50, y = 60, z = 1 })
  M.onMission("bus_start|THELLO|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|THELLO|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local helloNoTp = (vehicle.teleportCalls or 0) == 0
    and (vehicle.teleportCount or 0) == 0 and M._bus.teleportTrip == nil
    and approx(vehicle.x, 50)

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-acc", x = 50, y = 60, z = 1 })
  M.ke_bus_accept("O1")
  M.onMission("bus_start|TACC|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TACC|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local acceptTp = vehicle.teleportCount == 1
    and M._bus.teleportTrip == "TACC" and approx(vehicle.x, 65) and approx(vehicle.y, 200)

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-con", x = 50, y = 60, z = 1 })
  M.ke_bus_continue("O2")
  M.onMission("bus_start|TCON|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TCON|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local continueTp = vehicle.teleportCount == 1
    and M._bus.teleportTrip == "TCON" and approx(vehicle.x, 65) and approx(vehicle.y, 200)
  report("bus_teleport_requires_accept_or_continue",
    helloNoTp and acceptTp and continueTp,
    "hello=" .. tostring(helloNoTp) .. " accept=" .. tostring(acceptTp)
      .. " continue=" .. tostring(continueTp))
  end

  do
  -- 9.39 pending teleport cleared by error/offers/old result
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 50, y = 60, z = 1 })
  M.ke_bus_accept("O1")
  M.onMission("bus_error|route_failed|no_route")
  M.onMission("bus_start|TERR|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TERR|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local errorCleared = (vehicle.teleportCount or 0) == 0
    and M._bus.teleportTrip == nil and approx(vehicle.x, 50)

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 50, y = 60, z = 1 })
  M.ke_bus_accept("O1")
  M.onMission("bus_offers|")
  M.onMission("bus_start|TOFF|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TOFF|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local offersCleared = (vehicle.teleportCount or 0) == 0
    and M._bus.teleportTrip == nil and approx(vehicle.x, 50)

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 50, y = 60, z = 1 })
  M.onMission("bus_start|TOLD|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TOLD|1|service|1|3|aff|0|20|500|dwell|10|20|5|0||0|open|0|0")
  M.ke_bus_accept("O2")
  M.onMission("bus_result|TOLD|L|1|linear|0|A → C|C|completed|100|5|3|3|0|0||0|0")
  M.onMission("bus_start|TNEW|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TNEW|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local resultCleared = (vehicle.teleportCount or 0) == 0
    and M._bus.teleportTrip == nil and approx(vehicle.x, 50)
  report("bus_teleport_pending_cleared_on_error_offers_result",
    errorCleared and offersCleared and resultCleared,
    "error=" .. tostring(errorCleared) .. " offers=" .. tostring(offersCleared)
      .. " result=" .. tostring(resultCleared))
  end

  do
  -- 9.39b non-empty offers update keeps pending; empty offers clears it
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-off", x = 50, y = 60, z = 1 })
  M.ke_bus_accept("O1")
  local refreshedOffer = "O9,L9,9,linear,0,A → C,C,3,900,100,100,0,100,200,5,A"
  M.onMission("bus_offers|" .. refreshedOffer)
  M.onMission("bus_start|TSURV|L|9|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TSURV|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local offersKeptPending = vehicle.teleportCount == 1
    and M._bus.teleportTrip == "TSURV" and approx(vehicle.x, 65) and approx(vehicle.y, 200)
  report("bus_teleport_survives_nonempty_offers_update",
    offersKeptPending,
    "moved=" .. tostring(vehicle.teleportCount) .. " trip="
      .. tostring(M._bus.teleportTrip))

  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-eoff", x = 50, y = 60, z = 1 })
  M.ke_bus_accept("O1")
  M.onMission("bus_offers|")
  local emptyClearedState = M._bus.teleportPending == false
    and M._bus.teleportPendingTrip == nil
  M.onMission("bus_start|TECL|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TECL|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local emptyOffersCleared = emptyClearedState
    and (vehicle.teleportCount or 0) == 0 and M._bus.teleportTrip == nil
    and approx(vehicle.x, 50)
  report("bus_teleport_empty_offers_clears_pending",
    emptyOffersCleared,
    "cleared=" .. tostring(emptyClearedState) .. " count="
      .. tostring(vehicle.teleportCount))
  end

  do
  -- 9.40 pending teleport binds to a new trip id, not old trip replay
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ id = "veh-old", x = 50, y = 60, z = 1 })
  M.onMission("bus_start|TOLD|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.ke_bus_accept("O2")
  M.onMission("bus_start|TOLD|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TOLD|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local oldTripSkipped = (vehicle.teleportCount or 0) == 0
    and M._bus.teleportTrip == nil and M._bus.teleportPending == true
    and approx(vehicle.x, 50)
  M.onMission("bus_start|TNEW|L|1|linear|0|A → C|C|3|900|100|100|0|" .. tpStops)
  M.onMission("bus_state|TNEW|1|to_stop|1|3|aff|0|20|500|wait|20|30|5|0||0|closed|0|0")
  local newTripTp = vehicle.teleportCount == 1
    and M._bus.teleportTrip == "TNEW" and approx(vehicle.x, 65) and approx(vehicle.y, 200)
  report("bus_teleport_pending_ignores_previous_trip",
    oldTripSkipped and newTripTp,
    "old=" .. tostring(oldTripSkipped) .. " new=" .. tostring(newTripTp))
  end

  do
  -- 9.41 detour ratio no longer rejects winding routes; 4 stops stay valid
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("winding")
  local detCoords = { { 0, 0 }, { 400, 0 }, { 400, 400 }, { 0, 400 } }
  local detNodes = {}
  for i, c in ipairs(detCoords) do
    detNodes["d" .. i] = { pos = { x = c[1], y = c[2], z = 0 }, links = {} }
  end
  for i = 1, 4 do
    for j = 1, 4 do
      if i ~= j then detNodes["d" .. i].links["d" .. j] = { drivability = 1 } end
    end
  end
  mapData.nodes = detNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        busPoi(0, 0, "A"),
        busPoi(400, 0, "B"),
        busPoi(400, 400, "C"),
        busPoi(0, 400, "D"),
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|15000")
  local windRoutes = sentData("ke_bus_route")
  local windFails = sentData("ke_bus_route_failed")
  local windParts = windRoutes[1] and split(windRoutes[1]) or {}
  local windRecs = busStopRecords(windParts[6])
  local windTotal = sumLegs(windRecs)
  local windOk = #windFails == 0 and #windRoutes >= 1
    and windParts[1] == "linear" and windParts[2] == "0"
    and #windRecs > 2 and #windRecs <= 4
    and windTotal > 2 * 400 and approx(tonumber(windParts[4]) or 0, windTotal)
  report("bus_detour_ratio_allows_winding_route",
    windOk,
    "stops=" .. tostring(#windRecs) .. " len=" .. tostring(windTotal)
      .. " rounds=" .. tostring(#windRoutes) .. " fails=" .. table.concat(windFails, ","))
  end

  do
  -- 9.41b no valid 2-stop fallback: route_failed instead of over-limit route
  resetState()
  fakeClock = 100
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("winding")
  local badNodes = {}
  for i, x in ipairs({ 0, 400, 800, 1200 }) do
    badNodes["b" .. i] = { pos = { x = x, y = 0, z = 0 }, links = {} }
  end
  for i = 1, 4 do
    for j = 1, 4 do
      if i ~= j then badNodes["b" .. i].links["b" .. j] = { drivability = 1 } end
    end
  end
  mapData.nodes = badNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        busPoi(0, 0, "A"),
        busPoi(400, 0, "B"),
        busPoi(800, 0, "C"),
        busPoi(1200, 0, "D"),
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|300")
  local badRoutes = sentData("ke_bus_route")
  local badFails = sentData("ke_bus_route_failed")
  local noFallbackOk = #badRoutes == 0 and #badFails >= 1
    and badFails[1] == "route_failed|max_dist"
    and M._bus.error and M._bus.error.code == "route_failed"
  report("bus_route_max_dist_no_fallback_fails",
    noFallbackOk,
    "routes=" .. tostring(#badRoutes) .. " fails=" .. table.concat(badFails, ","))
  end

  do
  -- 9.41c long graph route >15 km with long legs goes through planner
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  local longXs = { 0, 10000, 20000, 30000 }
  local longNames = { "Depot", "Alpha", "Beta", "Far" }
  local longNodes = {}
  for i, x in ipairs(longXs) do
    longNodes["l" .. i] = { pos = { x = x, y = 0, z = 0 }, links = {} }
  end
  for i = 1, #longXs do
    for j = 1, #longXs do
      if i ~= j then longNodes["l" .. i].links["l" .. j] = { drivability = 1 } end
    end
  end
  mapData.nodes = longNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      local out = {}
      for i, x in ipairs(longXs) do
        out[#out + 1] = busPoi(x, 0, longNames[i])
      end
      return out
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|50000")
  local longRoutes = sentData("ke_bus_route")
  local longFails = sentData("ke_bus_route_failed")
  local longParts = longRoutes[1] and split(longRoutes[1]) or {}
  local longRecs = busStopRecords(longParts[6])
  local longLabels = {}
  for _, rec in ipairs(longRecs) do longLabels[rec[6] or ""] = true end
  local longTotal = sumLegs(longRecs)
  local longValid, longWhy = allBusRoutesValid(longRoutes)
  local longRecsB = busStopRecords(longParts[10])
  local longRecB = longRecsB[1]
  local longOk = #longFails == 0 and #longRoutes == 1 and longValid
    and longParts[1] == "linear" and longParts[2] == "0"
    and #longRecs >= 3 and longLabels["Depot"] and longLabels["Far"]
    and longRecB and longRecB[6] == "Far"
    and longTotal >= 29900 and longTotal <= 30100
    and approx(tonumber(longParts[4]) or 0, longTotal)
    and tonumber(longParts[5]) == 2500
    and approx(tonumber(longParts[8]) or 0, longTotal)
    and tonumber(longParts[9]) == 2500
  report("bus_long_graph_route_over_15km",
    longOk,
    "stops=" .. tostring(#longRecs) .. " len=" .. tostring(longTotal)
      .. " approx=" .. tostring(longParts[2]) .. " valid=" .. tostring(longValid)
      .. ":" .. tostring(longWhy) .. " routes=" .. tostring(#longRoutes)
      .. " fails=" .. table.concat(longFails, ","))
  end

  do
  -- 9.41d long POI route >15 km (approx=1) spans far POIs
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  local farPoiXs = { 0, 12000, 24000, 36000 }
  local farPoiNames = { "P0", "P12", "P24", "P36" }
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      local out = {}
      for i, x in ipairs(farPoiXs) do
        out[#out + 1] = busPoi(x, 0, farPoiNames[i])
      end
      return out
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|50000")
  local farRoutes = sentData("ke_bus_route")
  local farFails = sentData("ke_bus_route_failed")
  local farParts = farRoutes[1] and split(farRoutes[1]) or {}
  local farRecs = busStopRecords(farParts[6])
  local farLabels = {}
  for _, rec in ipairs(farRecs) do farLabels[rec[6] or ""] = true end
  local farTotal = sumLegs(farRecs)
  local farValid, farWhy = allBusRoutesValid(farRoutes)
  local farRecsB = busStopRecords(farParts[10])
  local farLabelsB = {}
  for _, rec in ipairs(farRecsB) do farLabelsB[rec[6] or ""] = true end
  local farOk = #farFails == 0 and #farRoutes == 1 and farValid
    and farParts[1] == "linear" and farParts[2] == "1"
    and #farRecs >= 3 and farLabels["P0"] and farLabels["P36"]
    and farLabelsB["P0"] and farLabelsB["P36"]
    and farTotal >= 46799 and farTotal <= 46801
    and farParts[4] == "46800" and farParts[8] == "46800"
    and farParts[5] == "4680" and farParts[9] == "4680"
  report("bus_long_poi_route_over_15km_approx",
    farOk,
    "stops=" .. tostring(#farRecs) .. " len=" .. tostring(farTotal)
      .. " approx=" .. tostring(farParts[2]) .. " eta=" .. tostring(farParts[5])
      .. " valid=" .. tostring(farValid) .. ":" .. tostring(farWhy)
      .. " routes=" .. tostring(#farRoutes) .. " fails=" .. table.concat(farFails, ","))
  end

  do
  -- 9.41e ring accepted even when ring/linear exceeds old 1.6 ratio cap
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  local capXs = { 0, 1000, 2000, 3000 }
  local capNodes = {}
  for i, x in ipairs(capXs) do
    capNodes["c" .. i] = { pos = { x = x, y = 0, z = 0 }, links = {} }
  end
  for i = 1, #capXs do
    for j = 1, #capXs do
      if i ~= j then capNodes["c" .. i].links["c" .. j] = { drivability = 1 } end
    end
  end
  mapData.nodes = capNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        busPoi(0, 0, "A"),
        busPoi(1000, 0, "B"),
        busPoi(2000, 0, "C"),
        busPoi(3000, 0, "D"),
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|10000")
  local capRoutes = sentData("ke_bus_route")
  local capFails = sentData("ke_bus_route_failed")
  local capLin = capRoutes[1] and split(capRoutes[1]) or {}
  local capRing = capRoutes[2] and split(capRoutes[2]) or {}
  local capLinTotal = tonumber(capLin[4]) or 0
  local capRingTotal = tonumber(capRing[4]) or 0
  local capValid, capWhy = allBusRoutesValid(capRoutes)
  local capOk = #capFails == 0 and #capRoutes == 2 and capValid
    and capLin[1] == "linear" and capRing[1] == "ring"
    and capLinTotal > 0 and capRingTotal > 0
    and capRingTotal > capLinTotal * 1.6 and capRingTotal <= 10000
  report("bus_ring_allowed_when_over_old_ratio_cap",
    capOk,
    "routes=" .. tostring(#capRoutes) .. " lin=" .. tostring(capLinTotal)
      .. " ring=" .. tostring(capRingTotal) .. " valid=" .. tostring(capValid)
      .. ":" .. tostring(capWhy) .. " fails=" .. table.concat(capFails, ","))
  end

  do
  -- 9.41f route limit override: default 15000 still applies without 4th arg
  resetState()
  setMissionPlanner("line")
  local dDefault, pDefault = M._missionRouteBetween(
    { x = 0, y = 0, z = 0 }, { x = 20000, y = 0, z = 0 }, 4.0)
  local dOverride, pOverride = M._missionRouteBetween(
    { x = 0, y = 0, z = 0 }, { x = 20000, y = 0, z = 0 }, 4.0, 100000)
  local pairD, pairOk = M._busPairDist("graph",
    { x = 0, y = 0, z = 0 }, { x = 20000, y = 0, z = 0 })
  local overrideOk = not pDefault and approx(dDefault, 26000)
    and pOverride and approx(dOverride, 20000)
    and pairOk and approx(pairD, 20000)
  report("mission_route_dist_override_and_bus_pair_dist",
    overrideOk,
    "default=" .. tostring(pDefault) .. "/" .. tostring(dDefault)
      .. " override=" .. tostring(pOverride) .. "/" .. tostring(dOverride)
      .. " pair=" .. tostring(pairOk) .. "/" .. tostring(pairD))
  end

  do
  -- 9.41g default max_dist 50000 when argument omitted
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  local defXs = { 0, 20000, 40000 }
  local defNodes = {}
  for i, x in ipairs(defXs) do
    defNodes["f" .. i] = { pos = { x = x, y = 0, z = 0 }, links = {} }
  end
  for i = 1, #defXs do
    for j = 1, #defXs do
      if i ~= j then defNodes["f" .. i].links["f" .. j] = { drivability = 1 } end
    end
  end
  mapData.nodes = defNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        busPoi(0, 0, "Depot"),
        busPoi(20000, 0, "Mid"),
        busPoi(40000, 0, "Far"),
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|2|3")
  local defRoutes = sentData("ke_bus_route")
  local defFails = sentData("ke_bus_route_failed")
  local defParts = defRoutes[1] and split(defRoutes[1]) or {}
  local defRecs = busStopRecords(defParts[6])
  local defLabels = {}
  for _, rec in ipairs(defRecs) do defLabels[rec[6] or ""] = true end
  local defTotal = sumLegs(defRecs)
  local defValid, defWhy = allBusRoutesValid(defRoutes)
  local defOk = #defFails == 0 and #defRoutes == 1 and defValid
    and defParts[1] == "linear" and defParts[2] == "0" and #defRecs >= 3
    and defLabels["Depot"] and defLabels["Far"]
    and defTotal >= 39900 and defTotal <= 40100
    and approx(tonumber(defParts[4]) or 0, defTotal)
    and tonumber(defParts[5]) == 3333
  report("bus_default_max_dist_50km",
    defOk,
    "stops=" .. tostring(#defRecs) .. " len=" .. tostring(defTotal)
      .. " valid=" .. tostring(defValid) .. ":" .. tostring(defWhy)
      .. " routes=" .. tostring(#defRoutes) .. " fails=" .. table.concat(defFails, ","))
  end

  do
  -- 9.42 inherited POI names do not chain, regardless of POI order
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        namelessPoi(400, 0, 0),
        namelessPoi(200, 0, 0),
        busPoi(0, 0, "A", 0),
      }
    end,
  }
  local chainPois = M._busCollectPois()
  local chainByX = {}
  for _, c in ipairs(chainPois) do chainByX[c.x] = c end
  local chainOk = chainByX[0] and chainByX[0].label == "A"
    and chainByX[200] and chainByX[200].label == "A"
    and chainByX[200].inherited == true
    and chainByX[400] and (chainByX[400].label == "" or chainByX[400].label == nil)
    and chainByX[400].inherited ~= true
  mapData.nodes = {
    r1 = { pos = { x = 330, y = 0, z = 0 }, links = { r2 = { drivability = 1 } } },
    r2 = { pos = { x = 500, y = 0, z = 0 }, links = { r1 = { drivability = 1 } } },
  }
  local chainRoads = M._busRoadFallback({ x = 0, y = 0, z = 0 }, chainPois)
  local roadInherited = false
  local road330 = nil
  for _, r in ipairs(chainRoads) do
    if r.x == 330 then road330 = r end
    if r.x == 330 and r.label == "A" then roadInherited = true end
  end
  local roadOk = not roadInherited and road330 and road330.label == ""
  report("bus_poi_name_inheritance_no_chain",
    chainOk and roadOk,
    "chain=" .. tostring(chainOk) .. " road=" .. tostring(roadOk)
      .. " c400=" .. tostring(chainByX[400] and chainByX[400].label))
  end

  do
  -- 9.43 inherited POI name requires height within 30 m
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        namelessPoi(100, 0, 100),
        busPoi(0, 0, "A", 0),
      }
    end,
  }
  local heightPois = M._busCollectPois()
  local heightByX = {}
  for _, c in ipairs(heightPois) do heightByX[c.x] = c end
  local heightOk = heightByX[0] and heightByX[0].label == "A"
    and heightByX[100] and (heightByX[100].label == "" or heightByX[100].label == nil)
    and heightByX[100].inherited ~= true
  report("bus_poi_name_inheritance_height_limit",
    heightOk,
    "h100=" .. tostring(heightByX[100] and heightByX[100].label))
  end

  do
  -- 9.43a failed direction build returns five values with ok=false
  local orderTwo = {
    { x = 0, y = 0, z = 0, label = "A" },
    { x = 10000, y = 0, z = 0, label = "B" },
  }
  local rL, dL, eL, okL, wL = M._busBuildDirection("linear", orderTwo, false, "poi", 1000)
  local linearFailOk = rL == nil and dL == nil and eL == nil and okL == false
    and wL == "total_long"
  local orderThree = {
    { x = 0, y = 0, z = 0, label = "A" },
    { x = 10000, y = 0, z = 0, label = "B" },
    { x = 20000, y = 0, z = 0, label = "C" },
  }
  local rR1, dR1, eR1, okR1, wR1 = M._busBuildDirection("ring", orderThree, false, "poi", 20000)
  local ringLegFailOk = rR1 == nil and dR1 == nil and eR1 == nil and okR1 == false
    and wR1 == "total_long"
  local triOrder = {
    { x = 0, y = 0, z = 0, label = "A" },
    { x = 10000, y = 0, z = 0, label = "B" },
    { x = 0, y = 10000, z = 0, label = "C" },
  }
  local rR2, dR2, eR2, okR2, wR2 = M._busBuildDirection("ring", triOrder, false, "poi", 35000)
  local ringCloseFailOk = rR2 == nil and dR2 == nil and eR2 == nil and okR2 == false
    and wR2 == "total_long"
  local tr, tw = M._busTryBuildRoute("ring", triOrder, "poi", 35000)
  local tryFailOk = tr == nil and tw == "total_long"

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        busPoi(0, 0, "A"),
        busPoi(12000, 0, "B"),
        busPoi(0, 12000, "C"),
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|3|3|50000")
  local triRoutes = sentData("ke_bus_route")
  local triFails = sentData("ke_bus_route_failed")
  local triValid, triWhy = allBusRoutesValid(triRoutes)
  local triParts = triRoutes[1] and split(triRoutes[1]) or {}
  local triOk = triValid and #triRoutes == 1 and #triFails == 0
    and triParts[1] == "linear"

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return {
        busPoi(0, 0, "P0"),
        busPoi(12000, 0, "P12"),
        busPoi(24000, 0, "P24"),
      }
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|50000")
  local poilRoutes = sentData("ke_bus_route")
  local poilFails = sentData("ke_bus_route_failed")
  local poilValid, poilWhy = allBusRoutesValid(poilRoutes)
  local poilParts = poilRoutes[1] and split(poilRoutes[1]) or {}
  local poilOk = poilValid and #poilRoutes == 1 and #poilFails == 0
    and poilParts[1] == "linear"

  report("bus_build_direction_failure_returns",
    linearFailOk and ringLegFailOk and ringCloseFailOk and tryFailOk
      and triOk and poilOk,
    "linear=" .. tostring(linearFailOk) .. " ringLeg=" .. tostring(ringLegFailOk)
      .. " ringClose=" .. tostring(ringCloseFailOk) .. " try=" .. tostring(tryFailOk)
      .. " tri=" .. tostring(triOk) .. ":" .. tostring(triValid) .. ":" .. tostring(triWhy)
      .. " poil=" .. tostring(poilOk) .. ":" .. tostring(poilValid) .. ":" .. tostring(poilWhy))
  end

  do
  -- 9.43b last attempt uses tight sep to recover nearby stops beside a far stop
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  local fbPts = { { 0, 0 }, { 300, 300 }, { 600, 0 }, { 30000, 0 } }
  local fbNames = { "A", "B", "C", "Far" }
  local fbNodes = {}
  for i, p in ipairs(fbPts) do
    fbNodes["fb" .. i] = { pos = { x = p[1], y = p[2], z = 0 }, links = {} }
  end
  for i = 1, #fbPts do
    for j = 1, #fbPts do
      if i ~= j then fbNodes["fb" .. i].links["fb" .. j] = { drivability = 1 } end
    end
  end
  mapData.nodes = fbNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      local out = {}
      for i, p in ipairs(fbPts) do out[#out + 1] = busPoi(p[1], p[2], fbNames[i]) end
      return out
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|30000")
  local fbRoutes = sentData("ke_bus_route")
  local fbFails = sentData("ke_bus_route_failed")
  local fbValid, fbWhy = allBusRoutesValid(fbRoutes)
  local fbLin = fbRoutes[1] and split(fbRoutes[1]) or {}
  local fbLinRecs = busStopRecords(fbLin[6])
  local fbLabels = {}
  for _, rec in ipairs(fbLinRecs) do fbLabels[rec[6] or ""] = true end
  local fbOk = fbValid and #fbFails == 0 and fbLin[1] == "linear"
    and #fbLinRecs == 3 and fbLabels["A"] and fbLabels["B"] and fbLabels["C"]
    and not fbLabels["Far"]
    and tonumber(fbLin[4]) and tonumber(fbLin[4]) >= 800 and tonumber(fbLin[4]) <= 900
  report("bus_compact_fallback_last_attempt",
    fbOk,
    "routes=" .. tostring(#fbRoutes) .. " valid=" .. tostring(fbValid)
      .. ":" .. tostring(fbWhy) .. " stops=" .. tostring(#fbLinRecs)
      .. " fails=" .. table.concat(fbFails, ","))
  end

  do
  -- 9.43c search_id echoed on route/route_failed, legacy payloads stay 10/2 fields
  local function setIdPois()
    _G.gameplay_rawPois = {
      getRawPoiListByLevel = function()
        return {
          busPoi(100, 0, "A"),
          busPoi(600, 0, "B"),
          busPoi(2000, 0, "C"),
        }
      end,
    }
  end
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setIdPois()
  sent = {}
  M.onMission("bus_request|2|3|15000|s7")
  local idRoutes = sentData("ke_bus_route")
  local idRoute = idRoutes[#idRoutes]
  local idParts = idRoute and split(idRoute) or {}
  local idValid, idWhy = allBusRoutesValid(idRoutes)
  local idOk = #idRoutes >= 1 and idValid and #idParts == 11
    and idParts[11] == "s7" and M._bus.searchId == "s7"

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = { getRawPoiListByLevel = function() return {} end }
  sent = {}
  M.onMission("bus_request|3|4|15000|s8")
  local idFails = sentData("ke_bus_route_failed")
  local idFailParts = idFails[1] and split(idFails[1]) or {}
  local failIdOk = #sentData("ke_bus_route") == 0 and #idFails == 1
    and idFails[1] == "no_graph_no_pois|0|s8" and #idFailParts == 3
    and idFailParts[3] == "s8"

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setIdPois()
  sent = {}
  M.onMission("bus_request|2|3|15000")
  local legacyRoutes = sentData("ke_bus_route")
  local legacyRoute = legacyRoutes[#legacyRoutes]
  local legacyParts = legacyRoute and split(legacyRoute) or {}
  local legacyValid, legacyWhy = allBusRoutesValid(legacyRoutes)
  local legacyRouteOk = #legacyRoutes >= 1 and legacyValid
    and #legacyParts == 10 and M._bus.searchId == ""

  M.onMission("bus_request|2|3|15000|s9")
  local afterIdSearch = M._bus.searchId == "s9"
  M.onMission("bus_idle|1|2")
  local idleResetOk = afterIdSearch and M._bus.searchId == ""
  sent = {}
  setIdPois()
  M.onMission("bus_request|2|3|15000")
  local idleRoutes = sentData("ke_bus_route")
  local idleRoute = idleRoutes[#idleRoutes]
  local idleParts = idleRoute and split(idleRoute) or {}
  local idleValid, idleWhy = allBusRoutesValid(idleRoutes)
  local idleLegacyOk = #idleRoutes >= 1 and idleValid and #idleParts == 10
    and M._bus.searchId == ""

  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  _G.gameplay_rawPois = { getRawPoiListByLevel = function() return {} end }
  sent = {}
  M.onMission("bus_request|3|4|15000")
  local legacyFails = sentData("ke_bus_route_failed")
  local legacyFailParts = legacyFails[1] and split(legacyFails[1]) or {}
  local failLegacyOk = #legacyFails == 1 and legacyFails[1] == "no_graph_no_pois|0"
    and #legacyFailParts == 2

  report("bus_search_id_echoed_on_route_and_failure",
    idOk and failIdOk and legacyRouteOk and idleResetOk and idleLegacyOk and failLegacyOk,
    "id=" .. tostring(idOk) .. ":" .. tostring(idValid) .. ":" .. tostring(idWhy)
      .. " fields=" .. tostring(#idParts) .. " last=" .. tostring(idParts[11])
      .. " failId=" .. tostring(failIdOk) .. ":" .. tostring(idFails[1])
      .. " legacy=" .. tostring(legacyRouteOk) .. ":" .. tostring(#legacyParts)
      .. ":" .. tostring(legacyWhy)
      .. " idle=" .. tostring(idleResetOk) .. "/" .. tostring(idleLegacyOk)
      .. ":" .. tostring(#idleParts) .. ":" .. tostring(idleWhy)
      .. " failLegacy=" .. tostring(failLegacyOk) .. ":" .. tostring(legacyFails[1]))
  end

  do
  -- 9.43d stratified pool keeps nearest stops when 241 candidates exist
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("one_way_far")
  local poolPts = { { 0, 0 }, { 300, 0 }, { 600, 0 } }
  local poolNames = { "Depot", "Near1", "Near2" }
  for i = 1, 238 do
    poolPts[#poolPts + 1] = { 2000 + (i - 1) * 120, 0 }
    poolNames[#poolNames + 1] = "Far" .. tostring(i)
  end
  local poolNodes = {}
  for i, p in ipairs(poolPts) do
    local links = {}
    if i > 1 then links["p" .. tostring(i - 1)] = { drivability = 1 } end
    if i < #poolPts then links["p" .. tostring(i + 1)] = { drivability = 1 } end
    poolNodes["p" .. tostring(i)] = { pos = { x = p[1], y = p[2], z = 0 }, links = links }
  end
  mapData.nodes = poolNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      local out = {}
      for i, p in ipairs(poolPts) do
        out[#out + 1] = busPoi(p[1], p[2], poolNames[i])
      end
      return out
    end,
  }
  sent = {}
  M.onMission("bus_request|3|4|50000")
  local poolRoutes = sentData("ke_bus_route")
  local poolFails = sentData("ke_bus_route_failed")
  local poolValid, poolWhy = allBusRoutesValid(poolRoutes)
  local poolLin = poolRoutes[1] and split(poolRoutes[1]) or {}
  local poolRecs = busStopRecords(poolLin[6])
  local poolLabels = {}
  for _, rec in ipairs(poolRecs) do poolLabels[rec[6] or ""] = true end
  local poolOk = poolValid and #poolFails == 0 and poolLin[1] == "linear"
    and #poolRecs == 3 and poolLabels["Depot"] and poolLabels["Near1"]
    and poolLabels["Near2"]
  report("bus_pool_keeps_nearest_among_241_candidates",
    poolOk,
    "routes=" .. tostring(#poolRoutes) .. " valid=" .. tostring(poolValid)
      .. ":" .. tostring(poolWhy) .. " stops=" .. tostring(#poolRecs)
      .. " fail=" .. table.concat(poolFails, ","))
  end

  do
  -- 9.43e rounded graph route rejected before sending
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("ratio_edge")
  mapData.nodes = {
    e1 = { pos = { x = 0, y = 0, z = 0 }, links = { e2 = { drivability = 1 } } },
    e2 = { pos = { x = 200.2, y = 0, z = 0 }, links = { e1 = { drivability = 1 } } },
  }
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      return { busPoi(0, 0, "A"), busPoi(200.2, 0, "B") }
    end,
  }
  local directLine, directWhy = M._busTryBuildRoute("linear", {
    { x = 0, y = 0, z = 0, label = "A" },
    { x = 200.2, y = 0, z = 0, label = "B" },
  }, "graph", 5000)
  sent = {}
  M.onMission("bus_request|2|2|5000")
  local edgeRoutes = sentData("ke_bus_route")
  local edgeFails = sentData("ke_bus_route_failed")
  local edgeOk = directLine == nil and directWhy == "leg_geometry"
    and #edgeRoutes == 0 and #edgeFails == 1
    and edgeFails[1] == "route_failed|leg_geometry"
    and M._bus.error and M._bus.error.code == "route_failed"
  report("bus_route_rounded_geometry_not_sent", edgeOk,
    "direct=" .. tostring(directWhy) .. " routes=" .. tostring(#edgeRoutes)
      .. " fails=" .. table.concat(edgeFails, ","))
  end

  do
  -- 9.43f short rounded graph leg below 100 rejected or replaced by valid route
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("inset")
  local shortPts = { { 0, 0, "A" }, { 100, 0, "B" }, { 100, 400, "C" } }
  local shortNodes = {}
  for i, p in ipairs(shortPts) do
    shortNodes["s" .. i] = { pos = { x = p[1], y = p[2], z = 0 }, links = {} }
  end
  for i = 1, #shortPts do
    for j = 1, #shortPts do
      if i ~= j then shortNodes["s" .. i].links["s" .. j] = { drivability = 1 } end
    end
  end
  mapData.nodes = shortNodes
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      local out = {}
      for i = 1, 2 do
        local p = shortPts[i]
        out[#out + 1] = busPoi(p[1], p[2], p[3])
      end
      return out
    end,
  }
  sent = {}
  M.onMission("bus_request|2|2|5000")
  local shortRoutes = sentData("ke_bus_route")
  local shortFails = sentData("ke_bus_route_failed")
  local shortRejectOk = #shortRoutes == 0 and #shortFails == 1
    and shortFails[1] == "route_failed|distance_limit"
  _G.gameplay_rawPois = {
    getRawPoiListByLevel = function()
      local out = {}
      for _, p in ipairs(shortPts) do out[#out + 1] = busPoi(p[1], p[2], p[3]) end
      return out
    end,
  }
  sent = {}
  M.onMission("bus_request|3|3|5000")
  local altRoutes = sentData("ke_bus_route")
  local altFails = sentData("ke_bus_route_failed")
  local altValid, altWhy = allBusRoutesValid(altRoutes, 5000)
  local altParts = altRoutes[1] and split(altRoutes[1]) or {}
  local altRecs = busStopRecords(altParts[6])
  local altOk = #altFails == 0 and #altRoutes >= 1 and altValid
    and #altRecs == 3 and (tonumber(altParts[4]) or 0) >= 100
  report("bus_route_short_distance_rejected_or_replaced",
    shortRejectOk and altOk,
    "short=" .. tostring(shortRejectOk) .. ":" .. table.concat(shortFails, ",")
      .. " alt=" .. tostring(altOk) .. ":" .. tostring(altValid)
      .. ":" .. tostring(altWhy) .. " routes=" .. tostring(#altRoutes)
      .. " fails=" .. table.concat(altFails, ","))
  end

  do
  -- 9.43g bus HUD distance_next uses long route limit over 15 km
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  M.onMission("bus_start|T|L|1|linear|0|A → B|B|2|30000|100|100|0|0,0,0,s,0,A;30000,0,0,f,30000,B")
  M.onMission("bus_state|T|1|to_stop|2|2|pa|0|20|0|wait|20|30|5|0||0|closed|0|0")
  fakeClock = 101
  M._busTick(0.1)
  local farSnap = lastGui("KunetskaMissionBus")
  local farOk = farSnap and farSnap.distance_next_m == 30000
    and approx(M._bus.distanceNext, 30000)
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  setMissionPlanner("line")
  M.onMission("bus_start|T|L|1|linear|0|A → B|B|2|500|100|100|0|0,0,0,s,0,A;500,0,0,f,500,B")
  M.onMission("bus_state|T|1|to_stop|2|2|pa|0|20|0|wait|20|30|5|0||0|closed|0|0")
  fakeClock = 201
  M._busTick(0.1)
  local shortSnap = lastGui("KunetskaMissionBus")
  local shortOk = shortSnap and shortSnap.distance_next_m == 500
    and approx(M._bus.distanceNext, 500)
  report("bus_tick_hud_distance_beyond_15km", farOk and shortOk,
    "far=" .. tostring(farSnap and farSnap.distance_next_m)
      .. "/" .. tostring(M._bus.distanceNext) .. " short=" .. tostring(shortOk))
  end

  do
  -- 9.44 starting a mission clears a stale inactive bus error
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("bus_error|route_invalid|dirA_leg_geometry")
  local staleSnap = lastGui("KunetskaMissionBus")
  local staleOk = staleSnap and staleSnap.active == false
    and staleSnap.error and staleSnap.error.code == "route_invalid"
  sent = {}
  local startOk = M.ke_mission_start("delivery")
  local startCall = sentData("ke_mission_start")[1]
  local startParts = startCall and split(startCall) or {}
  local clearedSnap = lastGui("KunetskaMissionBus")
  local clearedOk = startOk == true and #sentData("ke_mission_start") == 1
    and startParts[1] == "delivery" and #startParts == 3
    and M._bus.error == nil
    and clearedSnap and clearedSnap.error == nil

  -- active bus keeps its error
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M.onMission("bus_start|T2|L2|12|ring|1|B → A|A|2|1000|100|100|0|0,0,0,s,0,A;500,0,0,f,500,B")
  M.onMission("bus_error|busy|locked")
  sent = {}
  local activeStart = M.ke_mission_start("taxi")
  local activeSnap = lastGui("KunetskaMissionBus")
  local activeOk = M._bus.active == true and activeStart == true
    and M._bus.error and M._bus.error.code == "busy"
    and activeSnap and activeSnap.error and activeSnap.error.code == "busy"

  -- no error and no bus state behave as before
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  sent = {}
  local plainStart = M.ke_mission_start("taxi")
  local plainOk = plainStart == true and #sentData("ke_mission_start") == 1
    and M._bus.error == nil and countGui("KunetskaMissionBus") == 0
  resetState()
  vehicle = makeVehicle({ x = 0, y = 0, z = 0 })
  M._bus = nil
  sent = {}
  local nilStart = M.ke_mission_start("taxi")
  local nilOk = nilStart == true and #sentData("ke_mission_start") == 1
    and M._bus == nil
  report("bus_error_cleared_on_mission_start",
    staleOk and clearedOk and activeOk and plainOk and nilOk,
    "stale=" .. tostring(staleOk) .. " cleared=" .. tostring(clearedOk)
      .. " active=" .. tostring(activeOk) .. " plain=" .. tostring(plainOk)
      .. " nil=" .. tostring(nilOk))
  end

  do
  -- 9.45 confirmed solo start clears stale bus error; client_cancel is not masked
  resetState()
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("bus_error|wrong_class|no_bus")
  local errSnap = lastGui("KunetskaMissionBus")
  local errSetOk = errSnap and errSnap.active == false
    and errSnap.error and errSnap.error.code == "wrong_class"
    and M._bus and M._bus.active ~= true and M._bus.error ~= nil
  M.onMission("offers|taxi|econom|101|Anna|Start|End|100|200|5|300|400|6|1200|90|500|0|0")
  local soloOfferHud = lastGui("KunetskaMissionOffers")
  guiEvents = {}
  M.onMission("start|taxi|econom|Anna|100|200|5")
  local startHud = lastGui("KunetskaMission")
  local clearedSnap = lastGui("KunetskaMissionBus")
  local startOk = soloOfferHud and #(soloOfferHud.offers or {}) == 1
    and startHud and startHud.active == true
    and M._mission.active == true
    and M._bus and M._bus.error == nil
    and clearedSnap and clearedSnap.active == false and clearedSnap.error == nil
  guiEvents = {}
  M.onMission("abandoned|client_cancel")
  local cancelHud = lastGui("KunetskaMission")
  local cancelSnap = lastGui("KunetskaMissionBus")
  local cancelOk = cancelHud and cancelHud.abandoned == true
    and cancelHud.reason == "client_cancel"
    and cancelHud.active == false and cancelHud.browsing == false
    and M._mission.active == false
    and M._bus and M._bus.error == nil
    and (cancelSnap == nil or cancelSnap.error == nil)

  -- Active bus trip/error stay intact when a solo start event arrives.
  resetState()
  vehicle = makeVehicle({ id = "veh-taxi", x = 0, y = 0, z = 0 })
  M.onMission("bus_start|T2|L2|12|ring|1|B → A|A|2|1000|100|100|0|0,0,0,s,0,A;500,0,0,f,500,B")
  M.onMission("bus_error|busy|locked")
  guiEvents = {}
  M.onMission("start|taxi|econom|Anna|100|200|5")
  local activeBusOk = M._bus.active == true and M._bus.tripId == "T2"
    and M._bus.lineId == "L2" and #(M._bus.stops or {}) == 2
    and M._bus.error and M._bus.error.code == "busy"
    and M._mission.active == true
  report("bus_error_cleared_on_solo_start_and_client_cancel_label",
    errSetOk and startOk and cancelOk and activeBusOk,
    "err=" .. tostring(errSetOk) .. " start=" .. tostring(startOk)
      .. " cancel=" .. tostring(cancelOk) .. " active=" .. tostring(activeBusOk))
  end
  end
  runBusNewTests()
end

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
