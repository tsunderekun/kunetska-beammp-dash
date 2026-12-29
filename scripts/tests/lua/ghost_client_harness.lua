-- Loads the real client extension with a mock BeamNG environment and checks
-- temporary ghosting: 12 s at GO, 12 s after recovery/checkpoint return,
-- server ke_ghost targets, cleanup on stop/endMission/disq, and suppressed
-- ke_player_hit reports while ghosted. Run from the repository root:
--   dofile("scripts/tests/lua/ghost_client_harness.lua")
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

-- ---------- controllable clock ----------
local M
local clock = 1000.0
os.clock = function() return clock end
local function tick(dt)
  clock = clock + (dt or 0.1)
  M.onUpdate(dt or 0.1)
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
_G.guihooks = {
  trigger = function() end,
}

-- ---------- ghost-aware beam mocks ----------
local vehicle = nil
local objects = {}
local vidOwner = {}
local ghostCalls = {}
local ghostState = {}

_G.MPVehicleGE = {
  isOwn = function(id) return tonumber(id) == 100 end,
  getServerVehicleID = function(id) return vidOwner[id] end,
}

_G.be = {
  getPlayerVehicle = function() return vehicle end,
  getObjectCount = function() return #objects end,
  getObject = function(self, i) return objects[i + 1] end,
  getObjectByID = function(self, id)
    for _, obj in ipairs(objects) do
      if obj:getID() == id then return obj end
    end
    return nil
  end,
  queueObjectFastLua = function(self, vid, code)
    local enabled = tostring(code):find("setGhostEnabled(true)", 1, true) ~= nil
    local disabled = tostring(code):find("setGhostEnabled(false)", 1, true) ~= nil
    ghostCalls[#ghostCalls + 1] = {
      vid = vid, code = tostring(code), enabled = enabled, disabled = disabled,
    }
    if enabled then
      ghostState[vid] = true
    elseif disabled then
      ghostState[vid] = false
    end
  end,
}

_G.getCameraTransform = function() return nil end
_G.extensions = {}

local mapData = { nodes = {} }
_G.map = { getMap = function() return mapData end }
_G.scenetree = {
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
}

local function makeVehicle(id, x, y, z, vx, vy, vz)
  local pos = vec(x or 0, y or 0, z or 0)
  local vel = vec(vx or 0, vy or 0, vz or 0)
  local commands = {}
  return {
    _commands = commands,
    getPosition = function() return vec(pos.x, pos.y, pos.z) end,
    setPos = function(self, nx, ny, nz) pos = vec(nx, ny, nz) end,
    setVel = function(self, nx, ny, nz) vel = vec(nx, ny, nz) end,
    setPositionRotation = function(self, nx, ny, nz) pos = vec(nx, ny, nz) end,
    getDirectionVector = function() return vec(0, 1, 0) end,
    getVelocity = function() return vec(vel.x, vel.y, vel.z) end,
    getID = function() return id or 100 end,
    getRefNodeId = function() return 0 end,
    getClassName = function() return "BeamNGVehicle" end,
    applyClusterVelocityScaleAdd = function(self, refNode, scale, ax, ay, az)
      vel = vec(vel.x + (ax or 0), vel.y + (ay or 0), vel.z + (az or 0))
    end,
    queueLuaCommand = function(self, cmd) commands[#commands + 1] = tostring(cmd) end,
  }
end

local function addRemote(id, pid, x, y, z, vx, vy, vz)
  vidOwner[id] = tostring(pid) .. "-0"
  local obj = makeVehicle(id, x or 5000, y or 5000, z or 0, vx, vy, vz)
  objects[#objects + 1] = obj
  return obj
end

local function addNode(id, x, y, z)
  mapData.nodes[id] = { pos = { x = x, y = y, z = z }, links = {} }
end
local function link(id, target, drivability)
  local node = mapData.nodes[id]
  if node then node.links[target] = { drivability = drivability or 1.0 } end
end

M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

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

local function ghostCallsFor(vid, wantEnabled)
  local n = 0
  for _, call in ipairs(ghostCalls) do
    if call.vid == vid and ((wantEnabled and call.enabled) or (not wantEnabled and call.disabled)) then
      n = n + 1
    end
  end
  return n
end

local function resetGhostLog()
  ghostCalls = {}
  ghostState = {}
end

local function prepareRace(mode, repairMode)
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
  vidOwner = { [100] = "0-0" }
  resetGhostLog()
  vehicle = makeVehicle(100, 0, 0, 0, 0, 0, 0)
  objects = { vehicle }
  local payload = table.concat({
    "covet", "base", "1", "Covet", "0", "1000", "0", "15", "1",
    mode or "race", "1", "0", "0", "0", "0", "1", "0", "1",
    "penalty", "off", "0", "1", repairMode or "allow", "10", "1", "3",
  }, "|")
  local ok, err = pcall(M.ke_prepare, payload)
  return ok, err
end

-- 1. GO ghosts own and every local BeamNGVehicle for 12 seconds, including a
-- vehicle that appears mid-window; still active on the 11th second and
-- unghosted after 12 s.
local prepGoOk, prepGoErr = prepareRace("race", "allow")
addRemote(200, 7, 5000, 5000, 0)
addRemote(201, 8, 6000, 5000, 0)
resetGhostLog()
M.ke_countdown("GO")
local goOwn = ghostState[100] == true
local goRemotes = ghostState[200] == true and ghostState[201] == true
local goCode = false
for _, call in ipairs(ghostCalls) do
  if call.vid == 100 and call.code == "obj:setGhostEnabled(true)" then goCode = true end
end
addRemote(202, 9, 7000, 5000, 0)
tick(0.2)
local lateGhost = ghostState[202] == true
tick(10.7)
local stillAt11 = ghostState[100] == true and ghostState[202] == true
tick(0.1)
local stillGhost = ghostState[100] == true and ghostState[202] == true
tick(1.2)
local expired = ghostState[100] == false and ghostState[200] == false
  and ghostState[201] == false and ghostState[202] == false
report("go_ghosts_own_and_local_vehicles",
  prepGoOk and goOwn and goRemotes and goCode and lateGhost and stillAt11 and stillGhost,
  "prep=" .. tostring(prepGoOk) .. "/" .. tostring(prepGoErr)
    .. " own=" .. tostring(ghostState[100]) .. " r200=" .. tostring(ghostState[200])
    .. " r201=" .. tostring(ghostState[201]) .. " late=" .. tostring(ghostState[202])
    .. " at11=" .. tostring(stillAt11) .. " code=" .. tostring(goCode))
report("go_ghost_expires_after_12s", expired,
  "own=" .. tostring(ghostState[100]) .. " r200=" .. tostring(ghostState[200])
    .. " r201=" .. tostring(ghostState[201]) .. " r202=" .. tostring(ghostState[202]))
M.ke_stop("")

-- 2. Recovery ghosts the own car for 12 seconds and blocks ke_player_hit
-- while the ghost window is active; after expiry contact is reported again.
local prepRecOk, prepRecErr = prepareRace("race", "allow")
M.ke_countdown("GO")
tick(12.5)
resetGhostLog()
sent = {}
M.ke_recover_ok("")
local recGhost = ghostState[100] == true
local recOnlyOwn = ghostState[200] == nil and ghostState[201] == nil
tick(3.1)
vehicle:setVel(0, 20, 0)
addRemote(200, 7, 0, 0, 0, 0, -10, 0)
tick(0.2)
tick(0.2)
local hitDuringGhost = countSent("ke_player_hit")
tick(7.5)
local recStillGhost = ghostState[100] == true
tick(1.2)
local recExpired = ghostState[100] == false
tick(0.2)
tick(0.2)
local hitAfterGhost = countSent("ke_player_hit")
report("recover_ghosts_own_for_12s",
  prepRecOk and recGhost and recOnlyOwn and recStillGhost and recExpired,
  "prep=" .. tostring(prepRecOk) .. "/" .. tostring(prepRecErr)
    .. " ghost=" .. tostring(recGhost) .. " still=" .. tostring(recStillGhost)
    .. " expired=" .. tostring(recExpired))
report("recover_ghost_suppresses_hit_until_expiry",
  recGhost and hitDuringGhost == 0 and hitAfterGhost >= 1,
  "during=" .. tostring(hitDuringGhost) .. " after=" .. tostring(hitAfterGhost)
    .. " data=" .. tostring(lastSentData("ke_player_hit")))
M.ke_stop("")

-- 3. Checkpoint repair also ghosts the own car for 12 seconds.
local prepRepOk, prepRepErr = prepareRace("race", "checkpoint")
M.ke_countdown("GO")
tick(12.5)
resetGhostLog()
lastSafeTeleport = nil
M.ke_repair_checkpoint()
local repGhost = ghostState[100] == true and lastSafeTeleport ~= nil
local repOwnOnly = ghostState[200] == nil
tick(11.0)
local repStill = ghostState[100] == true
tick(1.2)
local repExpired = ghostState[100] == false
report("repair_checkpoint_ghosts_own_for_12s",
  prepRepOk and repGhost and repOwnOnly and repStill and repExpired,
  "prep=" .. tostring(prepRepOk) .. "/" .. tostring(prepRepErr)
    .. " tp=" .. tostring(lastSafeTeleport ~= nil)
    .. " ghost=" .. tostring(repGhost) .. " still=" .. tostring(repStill)
    .. " expired=" .. tostring(repExpired))
M.ke_stop("")

-- 4. Server ke_ghost targets vehicles of the given player pid for the payload
-- duration (12 s), including vehicles that appear during the window and only
-- those vehicles.
local prepKgOk = prepareRace("race", "allow")
M.ke_countdown("GO")
tick(12.5)
addRemote(200, 7, 5000, 5000, 0)
addRemote(201, 8, 6000, 5000, 0)
resetGhostLog()
M.ke_ghost("7|12")
local kgTarget = ghostState[200] == true
local kgOther = ghostState[201] ~= true and ghostState[100] ~= true
addRemote(203, 7, 7000, 5000, 0)
tick(0.2)
local kgLate = ghostState[203] == true
tick(10.7)
local kgStill = ghostState[200] == true and ghostState[203] == true
tick(0.1)
local kgStill11 = ghostState[200] == true and ghostState[203] == true
tick(1.2)
local kgExpired = ghostState[200] == false and ghostState[203] == false
  and ghostState[201] ~= true
report("ke_ghost_targets_pid_for_12s",
  prepKgOk and kgTarget and kgOther and kgLate and kgStill and kgStill11 and kgExpired,
  "target=" .. tostring(ghostState[200]) .. " other=" .. tostring(ghostState[201])
    .. " own=" .. tostring(ghostState[100]) .. " late=" .. tostring(ghostState[203])
    .. " at11=" .. tostring(kgStill11)
    .. " expired=" .. tostring(ghostState[203]))
M.ke_stop("")

-- 4b. ke_ghost takes the duration from the payload, not a hardcoded 12.
local prepKgDurOk = prepareRace("race", "allow")
M.ke_countdown("GO")
tick(12.5)
addRemote(200, 7, 5000, 5000, 0)
resetGhostLog()
M.ke_ghost("7|3")
local kgDurStart = ghostState[200] == true
tick(2.8)
local kgDurStill = ghostState[200] == true
tick(0.4)
local kgDurExpired = ghostState[200] == false
report("ke_ghost_uses_payload_duration",
  prepKgDurOk and kgDurStart and kgDurStill and kgDurExpired,
  "start=" .. tostring(kgDurStart) .. " still=" .. tostring(kgDurStill)
    .. " expired=" .. tostring(kgDurExpired))
M.ke_stop("")

-- 4c. ke_ghost without a duration falls back to 12 seconds.
local prepKgFallbackOk = prepareRace("race", "allow")
M.ke_countdown("GO")
tick(12.5)
addRemote(200, 7, 5000, 5000, 0)
resetGhostLog()
M.ke_ghost("7")
local kgFbStart = ghostState[200] == true
tick(10.9)
local kgFbStill = ghostState[200] == true
tick(0.1)
local kgFbStill11 = ghostState[200] == true
tick(1.2)
local kgFbExpired = ghostState[200] == false
report("ke_ghost_fallback_12s",
  prepKgFallbackOk and kgFbStart and kgFbStill and kgFbStill11 and kgFbExpired,
  "start=" .. tostring(kgFbStart) .. " still=" .. tostring(kgFbStill)
    .. " at11=" .. tostring(kgFbStill11) .. " expired=" .. tostring(kgFbExpired))
M.ke_stop("")

-- 5. ke_stop, ke_disq, onClientEndMission and a new prepare clear ghost state
-- and turn ghosting off on every affected car.
local function ghostActiveViaGo()
  local ok = prepareRace("race", "allow")
  addRemote(200, 7, 5000, 5000, 0)
  M.ke_countdown("GO")
  tick(0.2)
  return ok and ghostState[100] == true and ghostState[200] == true
end
local stopPrep = ghostActiveViaGo()
M.ke_stop("")
local stopCleared = ghostState[100] == false and ghostState[200] == false
  and M._ghostAllUntil == 0 and M._ghostOwnUntil == 0
  and next(M._ghostTargets) == nil and next(M._ghostApplied) == nil
local disqPrep = ghostActiveViaGo()
M.ke_disq("test")
local disqCleared = ghostState[100] == false and ghostState[200] == false
  and next(M._ghostApplied) == nil
local endPrep = ghostActiveViaGo()
M.onClientEndMission()
local endCleared = ghostState[100] == false and ghostState[200] == false
  and next(M._ghostApplied) == nil
local newPrep = ghostActiveViaGo()
M.ke_prepare("covet|base|1|Covet|0|1000|0|15|1|race|1|0|0|0|0|1|0|1|penalty|off|0|1|allow|10|1|3")
local newPrepCleared = ghostState[100] == false and ghostState[200] == false
  and next(M._ghostApplied) == nil
report("stop_disq_endmission_prepare_clear_ghost",
  stopPrep and stopCleared and disqPrep and disqCleared and endPrep and endCleared
    and newPrep and newPrepCleared,
  string.format("stop=%s/%s disq=%s/%s end=%s/%s prepare=%s/%s",
    tostring(stopPrep), tostring(stopCleared), tostring(disqPrep), tostring(disqCleared),
    tostring(endPrep), tostring(endCleared), tostring(newPrep), tostring(newPrepCleared)))

-- 6. Derby collision reporting is suppressed while the player is ghosted and
-- resumes after the 12 second window expires.
local prepDerbyOk, prepDerbyErr = prepareRace("derby", "allow")
M.ke_countdown("GO")
tick(12.5)
M.ke_repair_checkpoint()
local derbyGhost = ghostState[100] == true
sent = {}
vehicle:setVel(0, 10, 0)
addRemote(200, 7, 1, 0, 0, 0, 0, 0)
tick(0.2)
tick(0.2)
local derbyDuring = countSent("ke_player_hit")
tick(11.0)
local derbyStill = ghostState[100] == true
tick(0.9)
tick(0.2)
tick(0.2)
local derbyAfter = countSent("ke_player_hit")
report("derby_ghost_suppresses_hit_until_expiry",
  prepDerbyOk and derbyGhost and derbyStill and derbyDuring == 0 and derbyAfter >= 1,
  "prep=" .. tostring(prepDerbyOk) .. "/" .. tostring(prepDerbyErr)
    .. " ghost=" .. tostring(derbyGhost) .. " at11=" .. tostring(derbyStill)
    .. " during=" .. tostring(derbyDuring) .. " after=" .. tostring(derbyAfter))
M.ke_stop("")

-- 7. Two participants ghosted at once via ke_ghost keep independent windows:
-- the short one unghosts while the other stays ghosted, and bystanders/own car
-- are never touched.
local prepTwoOk = prepareRace("race", "allow")
M.ke_countdown("GO")
tick(12.5)
addRemote(200, 7, 5000, 5000, 0)
addRemote(201, 8, 6000, 5000, 0)
addRemote(202, 9, 7000, 5000, 0)
resetGhostLog()
M.ke_ghost("7|3")
M.ke_ghost("8|12")
local twoStart = ghostState[200] == true and ghostState[201] == true
  and ghostState[202] ~= true and ghostState[100] ~= true
tick(2.5)
local twoBeforeSplit = ghostState[200] == true and ghostState[201] == true
tick(1.0)
local twoSplit = ghostState[200] == false and ghostState[201] == true
  and ghostState[202] ~= true and ghostState[100] ~= true
tick(7.5)
local twoStillLong = ghostState[200] == false and ghostState[201] == true
tick(1.2)
local twoExpired = ghostState[200] == false and ghostState[201] == false
report("two_ghost_targets_expire_independently",
  prepTwoOk and twoStart and twoBeforeSplit and twoSplit and twoStillLong and twoExpired,
  "start=" .. tostring(twoStart) .. " before=" .. tostring(twoBeforeSplit)
    .. " split=" .. tostring(twoSplit) .. " long=" .. tostring(twoStillLong)
    .. " expired=" .. tostring(twoExpired))
M.ke_stop("")

-- 8. Stop, reconnect/endMission and a fresh prepare clear both active ghost
-- targets immediately.
local function twoTargetsActive()
  local ok = prepareRace("race", "allow")
  M.ke_countdown("GO")
  tick(12.5)
  addRemote(200, 7, 5000, 5000, 0)
  addRemote(201, 8, 6000, 5000, 0)
  resetGhostLog()
  M.ke_ghost("7|12")
  M.ke_ghost("8|12")
  return ok and ghostState[200] == true and ghostState[201] == true
end
local twoStopPrep = twoTargetsActive()
M.ke_stop("")
local twoStopCleared = ghostState[200] == false and ghostState[201] == false
  and next(M._ghostTargets) == nil and next(M._ghostApplied) == nil
local twoEndPrep = twoTargetsActive()
M.onClientEndMission()
local twoEndCleared = ghostState[200] == false and ghostState[201] == false
  and next(M._ghostTargets) == nil and next(M._ghostApplied) == nil
local twoNewPrep = twoTargetsActive()
M.ke_prepare("covet|base|1|Covet|0|1000|0|15|1|race|1|0|0|0|0|1|0|1|penalty|off|0|1|allow|10|1|3")
local twoNewPrepCleared = ghostState[200] == false and ghostState[201] == false
  and next(M._ghostTargets) == nil and next(M._ghostApplied) == nil
report("two_ghost_targets_cleared_on_stop_reconnect_prepare",
  twoStopPrep and twoStopCleared and twoEndPrep and twoEndCleared
    and twoNewPrep and twoNewPrepCleared,
  string.format("stop=%s/%s end=%s/%s prepare=%s/%s",
    tostring(twoStopPrep), tostring(twoStopCleared), tostring(twoEndPrep),
    tostring(twoEndCleared), tostring(twoNewPrep), tostring(twoNewPrepCleared)))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(logs, "\n")
