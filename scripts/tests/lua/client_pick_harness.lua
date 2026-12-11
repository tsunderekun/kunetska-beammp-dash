-- Loads the real client extension with a mock BeamNG environment and exercises
-- the random finish/start pickers. Run from the repository root:
--   dofile("scripts/tests/lua/client_pick_harness.lua")
-- No game client and no real map are needed.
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
_G.quatFromDir = function() return vec(0, 0, 0) end -- only used by teleport code
-- Colour helper used in load-time constant tables.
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

local vehicle = nil
local camera = nil
_G.be = { getPlayerVehicle = function() return vehicle end }
_G.getCameraTransform = function() return camera end

local mapData = { nodes = {} }
_G.map = { getMap = function() return mapData end }

local spawns = {}
_G.scenetree = {
  findClassObjects = function(class)
    local names = {}
    if class == "SpawnSphere" then
      for name in pairs(spawns) do names[#names + 1] = name end
    end
    return names
  end,
  findObject = function(name)
    local s = spawns[name]
    if not s then return nil end
    return {
      uiName = s.name,
      getPosition = function() return vec(s.x, s.y, s.z) end,
    }
  end,
}

local function makeVehicle(x, y, z, fx, fy)
  return {
    getPosition = function() return vec(x, y, z) end,
    getDirectionVector = function() return vec(fx or 0, fy or 1, 0) end,
  }
end

-- Node without links: only used by the nearest-node fallback.
local function addNode(id, x, y, z, links)
  mapData.nodes[id] = { pos = { x = x, y = y, z = z }, links = links or {} }
end

-- Road links are what collectRoadCandidates treats as drivable.
local function link(id, target, drivability)
  local node = mapData.nodes[id]
  if node then
    node.links[target] = { drivability = drivability or 1.0 }
  end
end

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

local function reset()
  vehicle = nil
  camera = nil
  mapData.nodes = {}
  spawns = {}
  sent = {}
  logs = {}
  if M and M._pickState then
    M._pickState.diagKey = ""
    M._pickState.diagAt = 0
  end
end

local function lastSent()
  return sent[#sent]
end

local function split(data)
  local parts = {}
  for token in (tostring(data) .. "|"):gmatch("([^|]*)|") do
    parts[#parts + 1] = token
  end
  return parts
end

local function countLogs(needle)
  local n = 0
  for _, line in ipairs(logs) do
    if line:find(needle, 1, true) then n = n + 1 end
  end
  return n
end

local function pickFinish(raw)
  sent = {}
  local ok, err = pcall(M.ke_pick_random_finish, raw or "auto|700|3200")
  return ok, err
end

local function pickStart(raw)
  sent = {}
  local ok, err = pcall(M.ke_pick_random_start, raw or "0|0|0|1000|4000")
  return ok, err
end

-- 1. Empty map + vehicle: finish and start still answer with coordinates.
reset()
vehicle = makeVehicle(100, 200, 300, 0, 1)
local ok, err = pickFinish()
local pos = lastSent()
local parts = split(pos and pos.data)
report("finish_empty_map_answers", ok and #sent == 1 and pos.name == "ke_send_pos"
  and pos.data ~= "NONE" and #parts >= 4, tostring(err) .. " data=" .. tostring(pos and pos.data))
report("finish_empty_map_origin_fallback", tonumber(parts[1]) == 100 and tonumber(parts[2]) == 200
  and tonumber(parts[3]) == 300, pos and pos.data)
report("finish_empty_map_label", tostring(parts[4]):find("текущая", 1, true) ~= nil, tostring(parts[4]))
report("finish_diag_logged", countLogs("pick finish: origin fallback") == 1, table.concat(logs, " / "))

ok, err = pickStart("0|0|0|1000|4000")
pos = lastSent()
parts = split(pos and pos.data)
report("start_empty_map_answers", ok and #sent == 1 and pos.name == "ke_send_start"
  and pos.data ~= "NONE" and #parts >= 7, tostring(err) .. " data=" .. tostring(pos and pos.data))
report("start_empty_map_uses_actor", tonumber(parts[1]) == 100 and tonumber(parts[2]) == 200, pos and pos.data)

-- 2. No vehicle and no camera: the only honest answer is NONE.
reset()
ok = pickFinish()
pos = lastSent()
report("finish_no_origin_none", ok and #sent == 1 and pos.name == "ke_send_pos" and pos.data == "NONE",
  pos and pos.data)
ok = pickStart()
pos = lastSent()
report("start_no_origin_none", ok and #sent == 1 and pos.name == "ke_send_start" and pos.data == "NONE",
  pos and pos.data)

-- 3. Camera instead of a car (on foot / free camera).
reset()
camera = { pos = vec(50, 60, 70) }
ok = pickFinish()
pos = lastSent()
parts = split(pos and pos.data)
report("finish_camera_origin", ok and pos and pos.data ~= "NONE"
  and tonumber(parts[1]) == 50 and tonumber(parts[2]) == 60 and tonumber(parts[3]) == 70,
  pos and pos.data)

-- 4. Map with nodes but no drivable links: nearest-node fallback answers.
reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
addNode(1, 0, -900, 0, {})
addNode(2, 0, 1500, 0, {})
ok = pickFinish("road|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
report("finish_nearest_node_answers", ok and #sent == 1 and pos.data ~= "NONE"
  and #parts >= 4, pos and pos.data)
report("finish_nearest_node_prefers_ahead", tonumber(parts[1]) == 0 and tonumber(parts[2]) == 1500,
  pos and pos.data)
report("finish_nearest_node_label", tostring(parts[4]):find("ближайший узел", 1, true) ~= nil,
  tostring(parts[4]))
report("finish_nearest_diag", countLogs("roads=2 (nearest)") == 1, table.concat(logs, " / "))

-- 5. All candidates inside the window: a proper road pick, distance respected.
reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
addNode(1, 0, 1000, 0)
addNode(2, 0, 2000, 0)
link(1, 2)
link(2, 1)
ok = pickFinish("auto|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
local pickedDist = tonumber(parts[2])
report("finish_window_pick", ok and pos.data ~= "NONE" and (pickedDist == 1000 or pickedDist == 2000),
  pos and pos.data)
report("finish_window_label", tostring(parts[4]):find("случайная дорога", 1, true) ~= nil,
  tostring(parts[4]))

-- 6. Window empty but a 500 m drivable node exists: relaxed ring is used.
reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
addNode(1, 0, 500, 0)
link(1, 2) -- neighbour id is absent on purpose; only drivability matters
ok = pickFinish("auto|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
report("finish_relaxed_ring", ok and tonumber(parts[2]) == 500, pos and pos.data)
report("finish_relaxed_diag", countLogs("roads=1 (relaxed)") == 1, table.concat(logs, " / "))

-- 7. Mode poi with no SpawnSphere falls back to roads, not to silence.
reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
addNode(1, 0, 1200, 0)
link(1, 2)
ok = pickFinish("poi|700|3200")
pos = lastSent()
report("finish_poi_falls_back_to_road", ok and pos.data ~= "NONE"
  and tostring(split(pos.data)[4]):find("случайная дорога", 1, true) ~= nil, pos and pos.data)

-- 8. Spawn spheres are preferred in poi mode.
reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
spawns["pt1"] = { name = "Мост", x = 0, y = 1400, z = 0 }
ok = pickFinish("poi|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
report("finish_poi_sphere", ok and tonumber(parts[2]) == 1400
  and tostring(parts[4]):find("место: Мост", 1, true) ~= nil, pos and pos.data)

-- 9. One request == one reply, even when called repeatedly.
reset()
vehicle = makeVehicle(10, 10, 10, 0, 1)
sent = {}
M.ke_pick_random_finish("auto|700|3200")
M.ke_pick_random_finish("auto|700|3200")
report("finish_one_reply_per_request", #sent == 2, "sent=" .. #sent)
sent = {}
M.ke_pick_random_start("0|0|0|1000|4000")
M.ke_pick_random_start("0|0|0|1000|4000")
report("start_one_reply_per_request", #sent == 2, "sent=" .. #sent)

-- 10. Start direction points from the start node toward the finish.
reset()
vehicle = makeVehicle(0, 0, 0, 1, 0)
addNode(1, 900, 0, 0, {})
ok = pickStart("1000|0|0|500|3000")
pos = lastSent()
parts = split(pos and pos.data)
report("start_answers_coords", ok and pos.data ~= "NONE" and #parts >= 7, pos and pos.data)
report("start_dir_toward_finish", tonumber(parts[4]) > 0.9, pos and pos.data)

-- 11. No player actor but valid finish coordinates: still pick a start near
-- the finish instead of going silent.
reset()
addNode(1, 1200, 0, 0)
link(1, 2)
ok = pickStart("1000|0|0|500|3000")
pos = lastSent()
parts = split(pos and pos.data)
report("start_without_origin_uses_finish", ok and pos.data ~= "NONE" and #parts >= 7
  and tonumber(parts[1]) == 1200, pos and pos.data)

-- 12. Diagnostics are throttled: the same reason twice within a window logs once.
reset()
pickFinish()
pickFinish()
report("finish_diag_not_spammed", countLogs("pick finish: no origin") <= 1,
  table.concat(logs, " / "))
report("start_diag_not_spammed", (function()
  reset()
  pickStart()
  pickStart()
  return countLogs("pick start: no origin or finish") <= 1
end)(), table.concat(logs, " / "))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
