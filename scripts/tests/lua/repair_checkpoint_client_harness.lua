-- Loads the real client extension with a mock BeamNG environment and checks
-- that ke_repair_checkpoint resets route matcher/telemetry state and sets the
-- teleport protection window. Run from the repository root:
--   dofile("scripts/tests/lua/repair_checkpoint_client_harness.lua")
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

-- ---------- vec3 ----------
local vecmt = {}
vecmt.__index = vecmt
local function vec(x, y, z)
  return setmetatable({ x = x or 0, y = y or 0, z = z or 0 }, vecmt)
end
function vecmt:length()
  return math.sqrt(self.x * self.x + self.y * self.y + self.z * self.z)
end
function vecmt:distance(other)
  local dx, dy, dz = self.x - other.x, self.y - other.y, self.z - other.z
  return math.sqrt(dx * dx + dy * dy + dz * dz)
end
function vecmt:dot(other)
  return self.x * other.x + self.y * other.y + self.z * other.z
end
function vecmt:normalize()
  local len = self:length()
  if len > 0 then
    self.x, self.y, self.z = self.x / len, self.y / len, self.z / len
  end
  return self
end
function vecmt:normalized()
  return vec(self.x, self.y, self.z):normalize()
end
vecmt.__sub = function(a, b) return vec(a.x - b.x, a.y - b.y, a.z - b.z) end
vecmt.__add = function(a, b) return vec(a.x + b.x, a.y + b.y, a.z + b.z) end
vecmt.__unm = function(a) return vec(-a.x, -a.y, -a.z) end
vecmt.__mul = function(a, b)
  if type(b) == "number" then return vec(a.x * b, a.y * b, a.z * b) end
  return vec(a.x * b.x, a.y * b.y, a.z * b.z)
end

-- ---------- BeamNG mocks ----------
_G.vec3 = vec
_G.quatFromDir = function() return { x = 0, y = 0, z = 0, w = 1 } end
_G.ColorF = function(r, g, b, a) return { r = r, g = g, b = b, a = a } end

local logs = {}
_G.print = function(msg) logs[#logs + 1] = tostring(msg) end

local sent = {}
_G.TriggerServerEvent = function(name, data)
  sent[#sent + 1] = { name = tostring(name), data = tostring(data) }
end
_G.AddEventHandler = function() end
_G.RemoveEventHandler = function() end
_G.log = nil

local toasts = {}
_G.ui_toast = function(msg, title, kind, opts)
  toasts[#toasts + 1] = { msg = tostring(msg), title = tostring(title), kind = tostring(kind) }
end
local uiCommands = {}
_G.guihooks = {
  trigger = function(name, payload)
    if name == "KunetskaUiCommand" then
      uiCommands[#uiCommands + 1] = tostring(payload and payload.action or "")
    end
  end,
}

local vehicle = nil
_G.be = { getPlayerVehicle = function() return vehicle end }
_G.getCameraTransform = function() return nil end
_G.extensions = {}

local mapData = { nodes = {} }
_G.map = { getMap = function() return mapData end }
_G.scenetree = {
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
}

local spawns = {}
_G.scenetree.findClassObjects = function(class)
  local names = {}
  if class == "SpawnSphere" then
    for name in pairs(spawns) do names[#names + 1] = name end
  end
  return names
end

local function makeVehicle(x, y, z, vx, vy, vz)
  return {
    getPosition = function() return vec(x, y, z) end,
    getDirectionVector = function() return vec(0, 1, 0) end,
    getVelocity = function() return vec(vx or 0, vy or 0, vz or 0) end,
    getID = function() return 4242 end,
  }
end

local function addNode(id, x, y, z)
  mapData.nodes[id] = { pos = { x = x, y = y, z = z }, links = {} }
end
local function link(id, target, drivability)
  local node = mapData.nodes[id]
  if node then node.links[target] = { drivability = drivability or 1.0 } end
end

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

local lastSafeTeleport = nil
_G.spawn = {
  safeTeleport = function(v, targetPos, rot, a, b, c, d, resetFlag)
    lastSafeTeleport = { veh = v, pos = targetPos, rot = rot, reset = resetFlag }
    return true
  end,
}

local function countSent(name)
  local n = 0
  for _, item in ipairs(sent) do
    if item.name == name then n = n + 1 end
  end
  return n
end

local function lastSentData(name)
  local last = nil
  for _, item in ipairs(sent) do
    if item.name == name then last = item.data end
  end
  return last
end

local function prepareRace()
  mapData.nodes = {}
  for i = 0, 20 do
    addNode(i + 1, 0, i * 50, 0)
  end
  for i = 1, 20 do
    link(i, i + 1, 1.0)
    link(i + 1, i, 1.0)
  end
  _G.core_groundMarkers = {
    setPath = function() end,
    routePlanner = {
      setRouteParams = function() end,
      setupPathMulti = function(self, points)
        local finish = points[2]
        local path = {}
        for i = 0, 20 do
          path[#path + 1] = { pos = vec(0, (finish and finish.y or 1000) * i / 20, 0) }
        end
        self.path = path
      end,
    },
  }
  sent = {}
  toasts = {}
  lastSafeTeleport = nil
  vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
  local ok, err = pcall(M.ke_prepare,
    "covet|base|1|Covet|0|1000|0|15|0|race|1|0|0|0|0|1|0|1|off|off|0|1|disq|10|1|3")
  return ok, err
end

local function driveToFirstCheckpoint(maxY)
  for y = 0, maxY or 950, 20 do
    vehicle = makeVehicle(0, y, 0, 0, 0, 0)
    M.onUpdate(0.05)
    if countSent("ke_cp") > 0 then return y end
  end
  return nil
end

-- 1. Checkpoint repair resets route matcher, telemetry/crash sampler and sets
-- the protection window; the teleport itself goes to the last checkpoint.
local prepOk, prepErr = prepareRace()
M.ke_countdown("GO")
M.onUpdate(0.05)
sent = {}
local cpY = driveToFirstCheckpoint(950)
report("repair_checkpoint_setup_reaches_cp1", prepOk and cpY ~= nil,
  tostring(prepErr) .. " cpY=" .. tostring(cpY))

if prepOk and cpY then
  local aheadY = math.min(880, cpY + 150)
  vehicle = makeVehicle(0, aheadY, 0, 0, 25, 0)
  M.onUpdate(0.2)
  M.onUpdate(0.2)
  sent = {}
  M.onUpdate(0.5)
  local oldIdx = M._routeIdx or 0
  local oldRemain = tonumber(lastSentData("ke_pos_update")) or -1

  sent = {}
  lastSafeTeleport = nil
  M.ke_repair_checkpoint()
  local tp = lastSafeTeleport
  report("repair_checkpoint_teleports_to_last_cp",
    tp ~= nil and math.abs(tp.pos.x) < 0.01
      and tp.pos.y < aheadY and tp.pos.y >= cpY - 60 and tp.pos.y <= cpY + 30,
    tp and string.format("target=%.1f,%.1f,%.1f cpY=%d ahead=%d", tp.pos.x, tp.pos.y, tp.pos.z, cpY, aheadY)
      or "no teleport")
  local nextMeta = M._cpMeta and M._cpMeta[2]
  report("repair_checkpoint_resets_route_and_protects",
    oldIdx > 2 and nextMeta ~= nil and M._routeIdx > 2
      and M._racePath.lastAt ~= nil
      and math.abs(M._racePath.lastAt - nextMeta.routeDist) < 5
      and (M._recoverUntil or 0) > os.clock(),
    "oldIdx=" .. tostring(oldIdx) .. " newIdx=" .. tostring(M._routeIdx)
      .. " lastAt=" .. tostring(M._racePath.lastAt)
      .. " cp2=" .. tostring(nextMeta and nextMeta.routeDist)
      .. " until=" .. tostring(M._recoverUntil))

  if tp then
    vehicle = makeVehicle(tp.pos.x, tp.pos.y, tp.pos.z, 0, 0, 0)
    sent = {}
    M.onUpdate(0.5)
    local newRemain = tonumber(lastSentData("ke_pos_update"))
    local expected = 1000 - tp.pos.y
    report("repair_checkpoint_route_progress_resets_to_checkpoint",
      newRemain ~= nil and oldRemain >= 0 and newRemain > oldRemain + 100
        and math.abs(newRemain - expected) < 40 and M._routeIdx > 2,
      string.format("old=%.1f new=%s expected=%.1f idx=%s",
        oldRemain, tostring(newRemain), expected, tostring(M._routeIdx)))
    report("repair_checkpoint_no_false_crash",
      countSent("ke_crash") == 0,
      "crash=" .. tostring(countSent("ke_crash")))
  end
  M.ke_stop("")
end

-- 2. Repair before the first checkpoint (start-line return) also resets the
-- route matcher and telemetry protection.
local prepStartOk = prepareRace()
M.ke_countdown("GO")
M.onUpdate(0.05)
vehicle = makeVehicle(0, 400, 0, 0, 25, 0)
M.onUpdate(0.2)
M.onUpdate(0.2)
sent = {}
M.onUpdate(0.5)
local startOldIdx = M._routeIdx or 0
sent = {}
lastSafeTeleport = nil
M.ke_repair_checkpoint()
local startTp = lastSafeTeleport
local startMeta = M._cpMeta and M._cpMeta[1]
report("repair_start_teleports_to_start_and_resets",
  prepStartOk and startTp ~= nil and math.abs(startTp.pos.x) < 0.01
    and math.abs(startTp.pos.y) < 0.01
    and startOldIdx > 2 and startMeta ~= nil and M._routeIdx > 2
    and M._racePath.lastAt ~= nil
    and math.abs(M._racePath.lastAt - startMeta.routeDist) < 5
    and (M._recoverUntil or 0) > os.clock(),
  "tp=" .. (startTp and string.format("%.1f,%.1f", startTp.pos.x, startTp.pos.y) or "nil")
    .. " oldIdx=" .. tostring(startOldIdx) .. " newIdx=" .. tostring(M._routeIdx)
    .. " lastAt=" .. tostring(M._racePath.lastAt))
if startTp then
  vehicle = makeVehicle(startTp.pos.x, startTp.pos.y, startTp.pos.z, 0, 0, 0)
  sent = {}
  M.onUpdate(0.5)
  report("repair_start_no_false_crash", countSent("ke_crash") == 0,
    "crash=" .. tostring(countSent("ke_crash")))
end
M.ke_stop("")

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(logs, "\n")
