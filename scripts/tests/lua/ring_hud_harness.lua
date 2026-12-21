-- Ring format HUD harness: loads the real client extension with a mock BeamNG
-- environment and a deterministic clock, then checks the KunetskaRing event
-- contract across prepare, GO, intermediate laps, the final lap, stop, DQ and
-- endMission. Run from the repository root:
--   dofile("scripts/tests/lua/ring_hud_harness.lua")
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

-- ---------- deterministic clock ----------
local fakeClock = 100
os.clock = function() return fakeClock end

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

_G.TriggerServerEvent = function() end
_G.AddEventHandler = function() end
_G.RemoveEventHandler = function() end
_G.log = nil
_G.ui_toast = function() end
_G.ui_message = function() end

local ringEvents = {}
local lapEvents = {}
local guiEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    guiEvents[#guiEvents + 1] = { name = tostring(name), payload = payload }
    if name == "KunetskaRing" then
      ringEvents[#ringEvents + 1] = payload
    elseif name == "KunetskaRingLap" then
      lapEvents[#lapEvents + 1] = payload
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

local function makeVehicle(x, y, z)
  return {
    getPosition = function() return vec(x, y, z) end,
    getDirectionVector = function() return vec(0, 1, 0) end,
    getVelocity = function() return vec(0, 0, 0) end,
    getID = function() return 4242 end,
    queueLuaCommand = function() end,
    setPositionRotation = function() end,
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

_G.spawn = {
  safeTeleport = function() return true end,
}
_G.core_groundMarkers = {
  setPath = function() end,
  routePlanner = {
    setRouteParams = function() end,
    setupPathMulti = function(self, points) self.path = {} end,
  },
}

local function buildSquareMap()
  mapData.nodes = {}
  -- 200 x 200 m loop with 100 m road edges (edges over 150 m are rejected).
  local pts = {
    { 0, 0 }, { 100, 0 }, { 200, 0 }, { 200, 100 },
    { 200, 200 }, { 100, 200 }, { 0, 200 }, { 0, 100 },
  }
  for i, p in ipairs(pts) do addNode(i, p[1], p[2], 0) end
  for i = 1, #pts do
    local j = (i % #pts) + 1
    link(i, j, 1.0)
    link(j, i, 1.0)
  end
end

local function prepareRing(laps)
  local fields = {
    "covet", "base", "1", "Covet",
    "0", "0", "0", "15",
    "0", "race", "1",
    "0", "0", "0", "0", "1",
    "0", "1", "off", "off", "0", "1", "disq", "10", "1",
  }
  if laps ~= nil then fields[#fields + 1] = tostring(laps) end
  M.ke_race_format("ring")
  vehicle = makeVehicle(0, 0, 0)
  M.ke_prepare(table.concat(fields, "|"))
end

local function prepareSprint()
  local fields = {
    "covet", "base", "1", "Covet",
    "0", "0", "0", "15",
    "0", "race", "1",
    "0", "0", "0", "0", "1",
    "0", "1", "off", "off", "0", "1", "disq", "10", "1",
  }
  M.ke_race_format("sprint")
  vehicle = makeVehicle(0, 0, 0)
  M.ke_prepare(table.concat(fields, "|"))
end

local function driveSegment(x0, y0, x1, y1, step)
  local dx, dy = x1 - x0, y1 - y0
  local dist = math.sqrt(dx * dx + dy * dy)
  local n = math.max(1, math.ceil(dist / step))
  for i = 1, n do
    local t = i / n
    fakeClock = fakeClock + 0.05
    vehicle = makeVehicle(x0 + dx * t, y0 + dy * t, 0)
    M.onUpdate(0.05)
  end
end

local function driveLoop(route, step)
  for i = 2, #route do
    local a, b = route[i - 1].pos, route[i].pos
    driveSegment(a.x, a.y, b.x, b.y, step)
  end
end

local function lastRing()
  return ringEvents[#ringEvents]
end

local function near(a, b, eps)
  return type(a) == "number" and type(b) == "number" and math.abs(a - b) <= (eps or 1e-6)
end

-- 1. Prepare emits the countdown state (visible, clock not running).
buildSquareMap()
ringEvents = {}
guiEvents = {}
prepareRing(3)
local prep = lastRing()
local prepNameOk = false
for _, ev in ipairs(guiEvents) do
  if ev.name == "KunetskaRing" and ev.payload == prep then prepNameOk = true end
end
report("ring_hud_prepare_event",
  prepNameOk and prep ~= nil and prep.show == true and prep.lap == 1
    and prep.total == 3 and prep.lap_time == 0 and prep.last_lap == nil
    and prep.best_lap == nil and prep.finished == false and prep.running == false,
  string.format("name=%s show=%s lap=%s total=%s finished=%s running=%s",
    tostring(prepNameOk), tostring(prep and prep.show), tostring(prep and prep.lap),
    tostring(prep and prep.total), tostring(prep and prep.finished),
    tostring(prep and prep.running)))

-- 2. GO starts the local lap clock and emits running=true.
ringEvents = {}
M.ke_countdown("GO")
local go = lastRing()
report("ring_hud_go_event",
  go ~= nil and go.show == true and go.lap == 1 and go.total == 3
    and go.lap_time == 0 and go.finished == false and go.running == true
    and M._ringLapStart ~= nil and M._ringLapStart == fakeClock,
  string.format("lap=%s total=%s running=%s start=%s clock=%s",
    tostring(go and go.lap), tostring(go and go.total),
    tostring(go and go.running), tostring(M._ringLapStart), tostring(fakeClock)))

-- 3. Intermediate lap: next lap number, positive lap time and best lap.
local route = M._buildRingRoute(vec(0, 0, 0))
ringEvents = {}
driveLoop(route, 4)
local lap1 = lastRing()
local lap1Last = lap1 and lap1.last_lap
report("ring_hud_lap_one_event",
  lap1 ~= nil and lap1.show == true and lap1.lap == 2 and lap1.total == 3
    and lap1.lap_time == 0 and near(lap1.last_lap, lap1.best_lap, 1e-6)
    and (lap1.last_lap or 0) > 0 and lap1.finished == false and lap1.running == true
    and M._ringLap == 2,
  string.format("lap=%s last=%s best=%s finished=%s ringLap=%s",
    tostring(lap1 and lap1.lap), tostring(lap1 and lap1.last_lap),
    tostring(lap1 and lap1.best_lap), tostring(lap1 and lap1.finished),
    tostring(M._ringLap)))

-- 4. Second lap: best lap is the minimum of both laps.
ringEvents = {}
driveLoop(route, 4)
local lap2 = lastRing()
local expectedBest = math.min(lap1Last or 0, (lap2 and lap2.last_lap) or 0)
report("ring_hud_lap_two_best",
  lap2 ~= nil and lap2.show == true and lap2.lap == 3 and lap2.total == 3
    and (lap2.last_lap or 0) > 0 and near(lap2.best_lap, expectedBest, 1e-6)
    and lap2.finished == false and lap2.running == true and M._ringLap == 3,
  string.format("lap=%s last=%s best=%s expected=%s",
    tostring(lap2 and lap2.lap), tostring(lap2 and lap2.last_lap),
    tostring(lap2 and lap2.best_lap), tostring(expectedBest)))

-- 5. Final lap: hide from clearMarkers followed by a finished=true snapshot.
ringEvents = {}
driveLoop(route, 4)
local final = lastRing()
local sawHideBeforeFinish = false
for _, ev in ipairs(ringEvents) do
  if ev == final then break end
  if ev.show == false then sawHideBeforeFinish = true end
end
report("ring_hud_final_lap_event",
  final ~= nil and final.show == true and final.lap == 3 and final.total == 3
    and final.finished == true and final.running == false and (final.lap_time or 0) > 0
    and near(final.lap_time, final.last_lap, 1e-6)
    and (final.best_lap or 0) > 0 and final.best_lap <= final.lap_time
    and sawHideBeforeFinish and M._ringActive == false,
  string.format("lap=%s finished=%s running=%s lap_time=%s best=%s hide_before=%s active=%s",
    tostring(final and final.lap), tostring(final and final.finished),
    tostring(final and final.running), tostring(final and final.lap_time),
    tostring(final and final.best_lap), tostring(sawHideBeforeFinish),
    tostring(M._ringActive)))

-- 6. Stop hides the panel after a finished race.
ringEvents = {}
M.ke_stop("")
local stopEv = lastRing()
report("ring_hud_stop_hides", stopEv ~= nil and stopEv.show == false,
  tostring(stopEv and stopEv.show))

-- 7. Stop hides the panel mid-race.
ringEvents = {}
prepareRing(3)
M.ke_countdown("GO")
ringEvents = {}
M.ke_stop("")
stopEv = lastRing()
report("ring_hud_midrace_stop_hides",
  stopEv ~= nil and stopEv.show == false and M._ringActive == false,
  string.format("show=%s active=%s", tostring(stopEv and stopEv.show), tostring(M._ringActive)))

-- 8. Disqualification hides the panel.
ringEvents = {}
prepareRing(3)
M.ke_countdown("GO")
ringEvents = {}
M.ke_disq("test")
local disqEv = lastRing()
report("ring_hud_disq_hides", disqEv ~= nil and disqEv.show == false,
  tostring(disqEv and disqEv.show))
M.ke_stop("")

-- 9. Leaving the level / endMission hides the panel.
ringEvents = {}
prepareRing(3)
M.ke_countdown("GO")
ringEvents = {}
M.onClientEndMission()
local endEv = lastRing()
report("ring_hud_end_mission_hides", endEv ~= nil and endEv.show == false,
  tostring(endEv and endEv.show))

-- 10. A new non-ring prepare hides the panel.
ringEvents = {}
prepareRing(3)
M.ke_countdown("GO")
ringEvents = {}
prepareSprint()
local sprintEv = lastRing()
report("ring_hud_nonring_prepare_hides",
  sprintEv ~= nil and sprintEv.show == false and M._ringActive == false,
  string.format("show=%s active=%s", tostring(sprintEv and sprintEv.show), tostring(M._ringActive)))
M.ke_stop("")

-- 11. The server lap broadcast still reaches KunetskaRingLap untouched.
lapEvents = {}
local handlerOk = pcall(M.ke_lap, "3|2|5|61.25|59.90")
local lapEv = lapEvents[1]
report("ring_hud_server_lap_untouched",
  handlerOk and lapEv ~= nil and lapEv.pid == 3 and lapEv.laps_done == 2
    and math.abs(lapEv.best_lap - 59.9) < 0.01,
  tostring(lapEv and lapEv.best_lap))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(logs, "\n")
