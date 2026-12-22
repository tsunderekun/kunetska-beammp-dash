-- Loads the real client extension with a mock BeamNG environment and checks
-- the mechanical breakdown report: 1|kind sends, 1 s heartbeat, state reset on
-- stop/prepare, vehicle-side detection command, and the ~10 s auto-DNF delay.
-- Run from the repository root:
--   dofile("scripts/tests/lua/mech_repair_client_harness.lua")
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
local clock = 100.0
os.clock = function() return clock end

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
_G.guihooks = { trigger = function() end }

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

local function makeVehicle(x, y, z, vx, vy, vz)
  local commands = {}
  return {
    _commands = commands,
    getPosition = function() return vec(x, y, z) end,
    getDirectionVector = function() return vec(0, 1, 0) end,
    getVelocity = function() return vec(vx or 0, vy or 0, vz or 0) end,
    getID = function() return 4242 end,
    getRefNodeId = function() return 0 end,
    queueLuaCommand = function(self, cmd) commands[#commands + 1] = tostring(cmd) end,
  }
end

local function addNode(id, x, y, z)
  mapData.nodes[id] = { pos = { x = x, y = y, z = z }, links = {} }
end
local function link(id, target)
  local node = mapData.nodes[id]
  if node then node.links[target] = { drivability = 1.0 } end
end

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

local lastSafeTeleport = nil
_G.spawn = {
  safeTeleport = function(v, targetPos, rot, a, b, c, d, resetFlag)
    lastSafeTeleport = { veh = v, pos = targetPos, rot = rot, reset = resetFlag }
    return true
  end,
}

local function countSent(name, wantData)
  local n = 0
  for _, item in ipairs(sent) do
    if item.name == name and (wantData == nil or item.data == wantData) then n = n + 1 end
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

local function tick(dt)
  clock = clock + (dt or 0.1)
  M.onUpdate(dt or 0.1)
end

local function prepareRace(suffix)
  pcall(M.ke_stop, "")
  mapData.nodes = {}
  for i = 0, 20 do
    addNode(i + 1, 0, i * 50, 0)
  end
  for i = 1, 20 do
    link(i, i + 1)
    link(i + 1, i)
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
  -- model|cfg|seed|name|fx|fy|fz|radius|allowRepair|mode|hasStart|sx|sy|sz|dx|dy|slot|bomzh|collision|powerups|dnf|checkpoints|repairMode|autoDnf|freeMech|ringLaps
  local ok, err = pcall(M.ke_prepare,
    "covet|base|1|Covet|0|1000|0|15|0|race|1|0|0|0|0|1|0|1|off|off|1|0"
      .. (suffix and (suffix .. "|3") or "|disq|10|1|3"))
  return ok, err
end

local function raceActiveNow()
  return prepareRace()
end

-- 1. Direct report: immediate 1|kind, 1 s heartbeat, kind change, false once.
local prepOk, prepErr = raceActiveNow()
M.ke_countdown("GO")
M.reportMechBroken(true, "engine")
local firstData = lastSentData("ke_mech_broken")
local firstCount = countSent("ke_mech_broken")
clock = clock + 0.2
M.reportMechBroken(true, "engine")
local throttledCount = countSent("ke_mech_broken")
clock = clock + 1.0
M.reportMechBroken(true, "engine")
local hbCount = countSent("ke_mech_broken")
M.reportMechBroken(true, "gearbox")
local kindData = lastSentData("ke_mech_broken")
report("mech_report_immediate_and_heartbeat",
  prepOk and firstData == "1|engine" and firstCount == 1
    and throttledCount == 1 and hbCount == 2 and kindData == "1|gearbox",
  "err=" .. tostring(prepErr) .. " first=" .. tostring(firstData)
    .. " n1=" .. tostring(firstCount) .. " n2=" .. tostring(throttledCount)
    .. " n3=" .. tostring(hbCount) .. " kind=" .. tostring(kindData))

M.reportMechBroken(false, "")
local falseData = lastSentData("ke_mech_broken")
local falseCount = countSent("ke_mech_broken")
M.reportMechBroken(false, "")
report("mech_report_false_once",
  falseData == "0" and falseCount == 4 and countSent("ke_mech_broken") == 4
    and M._mechBroken == false and M._mechKind == nil,
  "data=" .. tostring(falseData) .. " n=" .. tostring(falseCount)
    .. " broken=" .. tostring(M._mechBroken))

-- 2. Stop clears state and silences late reports; new prepare sends again.
M.reportMechBroken(true, "shafts")
local beforeStop = countSent("ke_mech_broken")
M.ke_stop("")
local afterStopSent = countSent("ke_mech_broken")
M.reportMechBroken(true, "engine")
local clearedOnStop = M._mechBroken == false and M._mechKind == nil
  and M._mechCheckTimer == 0
report("mech_stop_resets_and_silences",
  beforeStop == 5 and afterStopSent == 5 and countSent("ke_mech_broken") == 5
    and clearedOnStop,
  "before=" .. tostring(beforeStop) .. " after=" .. tostring(afterStopSent)
    .. " cleared=" .. tostring(clearedOnStop))

local prepOk2 = prepareRace()
M.ke_countdown("GO")
sent = {}
M.reportMechBroken(true, "engine")
report("mech_new_prepare_reports_again",
  prepOk2 and countSent("ke_mech_broken", "1|engine") == 1,
  "n=" .. tostring(countSent("ke_mech_broken")) .. " data=" .. tostring(lastSentData("ke_mech_broken")))

-- 3. Vehicle-side poll queues a Lua command with all mechanical checks and no
-- tire flags.
local prepOk3 = prepareRace()
M.ke_countdown("GO")
vehicle = makeVehicle(10, 10, 0, 0, 0, 0)
tick(0.6)
local mechCmd = nil
for i = #(vehicle._commands or {}), 1, -1 do
  local cmd = tostring(vehicle._commands[i])
  if cmd:find("reportMechBroken", 1, true) then mechCmd = cmd; break end
end
local hasAll = mechCmd ~= nil
  and mechCmd:find("getDevicesByCategory('engine')", 1, true) ~= nil
  and mechCmd:find("getDevicesByCategory('gearbox')", 1, true) ~= nil
  and mechCmd:find("getDevicesByCategory('shaft')", 1, true) ~= nil
  and mechCmd:find("wheels.wheels", 1, true) ~= nil
  and mechCmd:find("wd.isBroken", 1, true) ~= nil
  and mechCmd:find("dummy", 1, true) ~= nil
  and mechCmd:find("differential", 1, true) ~= nil
  and mechCmd:find("isTireDeflated", 1, true) == nil
  and mechCmd:find("isPunctured", 1, true) == nil
report("mech_detection_command_contract", prepOk3 and hasAll,
  "prep=" .. tostring(prepOk3) .. " cmd=" .. tostring(mechCmd and #mechCmd or "nil"))
M.ke_stop("")

-- 4. Auto-DNF waits 13 ticks (~10.4 s): 12 ticks do nothing, 13th retires;
-- a healthy tick resets the strike counter.
local prepOk4 = prepareRace()
M.ke_countdown("GO")
sent = {}
for _ = 1, 12 do
  M.reportBrokenTick(true, "двигатель", "engine")
end
local dnfAfter12 = countSent("ke_dnf")
M.reportBrokenTick(true, "двигатель", "engine")
local dnfAfter13 = countSent("ke_dnf")
local dnfData = lastSentData("ke_dnf")
report("mech_auto_dnf_13_ticks",
  prepOk4 and dnfAfter12 == 0 and dnfAfter13 == 1
    and tostring(dnfData):sub(1, 6) == "engine",
  "after12=" .. tostring(dnfAfter12) .. " after13=" .. tostring(dnfAfter13)
    .. " data=" .. tostring(dnfData))

local prepOk5 = prepareRace()
M.ke_countdown("GO")
sent = {}
for _ = 1, 12 do
  M.reportBrokenTick(true, "двигатель", "engine")
end
M.reportBrokenTick(false, "", "")
for _ = 1, 5 do
  M.reportBrokenTick(true, "двигатель", "engine")
end
report("mech_auto_dnf_healthy_resets_strikes",
  prepOk5 and countSent("ke_dnf") == 0,
  "dnf=" .. tostring(countSent("ke_dnf")))
M.ke_stop("")

local function checkDelayTicks(name, delay, freeFlag, before, total)
  local ok = prepareRace("|disq|" .. delay .. "|" .. freeFlag)
  if not ok then
    report(name, false, "prepare failed")
    return
  end
  M.ke_countdown("GO")
  sent = {}
  for _ = 1, before do
    M.reportBrokenTick(true, "двигатель", "engine")
  end
  local beforeDnf = countSent("ke_dnf")
  for _ = before + 1, total do
    M.reportBrokenTick(true, "двигатель", "engine")
  end
  local afterDnf = countSent("ke_dnf")
  local data = lastSentData("ke_dnf") or ""
  report(name,
    beforeDnf == 0 and afterDnf == 1 and tostring(data):sub(1, 6) == "engine",
    string.format("before=%s after=%s data=%s flags=%s/%s",
      tostring(beforeDnf), tostring(afterDnf), tostring(data),
      tostring(M._autoDnfDelay), tostring(M._freeMechRepair)))
  M.ke_stop("")
end

-- 5. Delayed auto-DNF choices from ke_prepare parts[24]/[25].
checkDelayTicks("mech_auto_dnf_delay_0_immediate", "0", "1", 0, 1)
checkDelayTicks("mech_auto_dnf_delay_5_ticks", "5", "1", 6, 7)
checkDelayTicks("mech_auto_dnf_delay_15_ticks", "15", "1", 18, 19)

local prepOff = prepareRace("|disq|off|1")
M.ke_countdown("GO")
sent = {}
for _ = 1, 50 do
  M.reportBrokenTick(true, "двигатель", "engine")
end
report("mech_auto_dnf_delay_off_never",
  prepOff and countSent("ke_dnf") == 0 and M._autoDnfDelay == "off",
  "dnf=" .. tostring(countSent("ke_dnf")) .. " delay=" .. tostring(M._autoDnfDelay))
M.ke_stop("")

-- 6. Full payload uses the supplied 10 s / free-repair fields; a shorter
-- payload is rejected without touching the prepared state.
local prepFull = prepareRace()
M.ke_countdown("GO")
sent = {}
M.reportMechBroken(true, "shafts")
report("mech_full_payload_defaults_10_true",
  prepFull and M._autoDnfDelay == "10" and M._freeMechRepair == true
    and lastSentData("ke_mech_broken") == "1|shafts",
  string.format("prep=%s delay=%s free=%s mech=%s", tostring(prepFull),
    tostring(M._autoDnfDelay), tostring(M._freeMechRepair),
    tostring(lastSentData("ke_mech_broken"))))
M.ke_stop("")
M._autoDnfDelay = "sentinel"
local okShort = pcall(M.ke_prepare,
  "covet|base|1|Covet|0|1000|0|15|0|race|1|0|0|0|0|1|0|1|off|off|1|0|disq|5|0")
report("mech_short_payload_rejected",
  okShort and M._autoDnfDelay == "sentinel",
  string.format("ok=%s delay=%s", tostring(okShort), tostring(M._autoDnfDelay)))

-- 7. free_mech_repair=0 still parses, reports ke_mech_broken and auto-DNFs;
-- an empty delay field falls back to 10 s.
local prepNoFree = prepareRace("|disq||0")
M.ke_countdown("GO")
sent = {}
M.reportMechBroken(true, "engine")
local mechReported = countSent("ke_mech_broken") == 1
  and lastSentData("ke_mech_broken") == "1|engine"
for _ = 1, 13 do
  M.reportBrokenTick(true, "двигатель", "engine")
end
report("mech_free_repair_off_keeps_reporting",
  prepNoFree and M._autoDnfDelay == "10" and M._freeMechRepair == false
    and mechReported and countSent("ke_dnf") == 1,
  string.format("prep=%s delay=%s free=%s mech=%s dnf=%d", tostring(prepNoFree),
    tostring(M._autoDnfDelay), tostring(M._freeMechRepair),
    tostring(mechReported), countSent("ke_dnf")))
M.ke_stop("")

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(logs, "\n")
