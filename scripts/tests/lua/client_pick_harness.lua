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
-- BeamMP event registry mock. Real MPGameNetwork keys handlers by a source
-- string: AddEventHandler(event, func, name) stores `name or caller source`
-- and RemoveEventHandler(event, name) removes by that string. Keeping the same
-- shape here catches a wrapper-as-source regression.
local eventRegistry = {}
local function countHandlers(name)
  return #(eventRegistry[name] or {})
end
_G.AddEventHandler = function(name, func, source)
  source = source or "@harness"
  local calls = eventRegistry[name]
  if not calls then
    calls = {}
    eventRegistry[name] = calls
  end
  for index, call in ipairs(calls) do
    if call.source == source then
      calls[index] = { source = source, func = func }
      return
    end
  end
  calls[#calls + 1] = { source = source, func = func }
end
_G.RemoveEventHandler = function(name, source)
  local calls = eventRegistry[name]
  if not calls then return end
  for index, call in ipairs(calls) do
    if call.source == source then
      table.remove(calls, index)
      return
    end
  end
end
_G.log = nil

-- HUD bridge: only the /ke command stream matters for these checks, plus the
-- ready-check payloads (the HUD hides the panel when it cannot parse the id).
local uiCommands = {}
local uiLangs = {}
local readyChecks = {}
local fairnessViolations = {}
local modulesEvents = {}
local carPicks = {}
local carVotes = {}
local trackVotes = {}
_G.guihooks = {
  trigger = function(name, payload)
    if name == "KunetskaUiCommand" then
      uiCommands[#uiCommands + 1] = tostring(payload and payload.action or "")
      uiLangs[#uiLangs + 1] = tostring(payload and payload.lang or "")
    elseif name == "KunetskaReadyCheck" then
      readyChecks[#readyChecks + 1] = payload
    elseif name == "KunetskaFairnessViolation" then
      fairnessViolations[#fairnessViolations + 1] = payload
    elseif name == "KunetskaModules" then
      modulesEvents[#modulesEvents + 1] = payload
    elseif name == "KunetskaCarPick" then
      carPicks[#carPicks + 1] = payload
    elseif name == "KunetskaCarVote" then
      carVotes[#carVotes + 1] = payload
    elseif name == "KunetskaTrackVote" then
      trackVotes[#trackVotes + 1] = payload
    end
  end,
}

local vehicle = nil
local camera = nil
_G.be = { getPlayerVehicle = function() return vehicle end }
_G.getCameraTransform = function() return camera end

local mapData = { nodes = {} }
_G.map = { getMap = function() return mapData end }

local spawns = {}
local statics = {}
_G.scenetree = {
  findClassObjects = function(class)
    local names = {}
    if class == "SpawnSphere" then
      for name in pairs(spawns) do names[#names + 1] = name end
    elseif class == "TSStatic" then
      for name in pairs(statics) do names[#names + 1] = name end
    end
    return names
  end,
  findObject = function(name)
    local s = spawns[name]
    if s then
      return {
        uiName = s.name,
        getPosition = function() return vec(s.x, s.y, s.z) end,
      }
    end
    local t = statics[name]
    if t then
      return {
        getPosition = function() return vec(t.x, t.y, t.z) end,
        getField = function(_, field) if field == "shapeName" then return t.shape end end,
      }
    end
    return nil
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
  statics = {}
  sent = {}
  logs = {}
  if M then
    M._barrierPtsCache = nil
    M._blockedGraphCache = nil
    M._roadGraphCache = nil
    M._zCache = nil
  end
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

-- 8b. A SpawnSphere far above the road is not a valid race finish.
reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
addNode(1, 0, 1400, 0)
link(1, 2) -- neighbour absent on purpose; drivability is what matters
spawns["sky"] = { name = "Спавн в небе", x = 0, y = 1400, z = 163 }
ok = pickFinish("poi|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
report("finish_sky_poi_rejected", ok and pos.data ~= "NONE"
  and tostring(parts[4]):find("случайная дорога", 1, true) ~= nil, pos and pos.data)

-- 8d. Auto finish prefers a straight main road: a POI in a yard, a dead end
-- and a curved driveway must not win over the straight section.
reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
for i, y in ipairs({ 1000, 1100, 1200, 1300 }) do
  addNode(100 + i, 0, y, 0, {})
end
for i = 1, 3 do
  link(100 + i, 101 + i, 1.0)
  link(101 + i, 100 + i, 1.0)
end
local curvePts = {
  { 300, 1000 }, { 330, 1040 }, { 370, 1070 }, { 420, 1080 }, { 480, 1075 },
}
for i, p in ipairs(curvePts) do addNode(200 + i, p[1], p[2], 0, {}) end
for i = 1, #curvePts - 1 do
  link(200 + i, 201 + i, 1.0)
  link(201 + i, 200 + i, 1.0)
end
-- A short dead-end driveway near the road and two yard POIs.
addNode(301, 60, 900, 0, {})
addNode(302, 60, 960, 0, {})
link(301, 302, 1.0)
link(302, 301, 1.0)
spawns["house"] = { name = "Дом", x = 0, y = 1250, z = 0 }
spawns["yard"] = { name = "Двор", x = 10, y = 1150, z = 0 }
ok = pickFinish("auto|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
local pickX, pickY = tonumber(parts[1]), tonumber(parts[2])
report("finish_auto_prefers_straight_road",
  ok and pos and pos.name == "ke_send_pos" and pickX == 0
    and (pickY == 1100 or pickY == 1200),
  pos and pos.data)
report("finish_auto_ignores_poi_yard",
  ok and pos and pos.data ~= "NONE"
    and tostring(parts[4]):find("место:", 1, true) == nil,
  pos and pos.data)

-- 8e. Random start uses the same straight-road ranking.
reset()
for i, y in ipairs({ 2200, 2300, 2400, 2500 }) do
  addNode(400 + i, 0, y, 0, {})
end
for i = 1, 3 do
  link(400 + i, 401 + i, 1.0)
  link(401 + i, 400 + i, 1.0)
end
for i, p in ipairs(curvePts) do addNode(500 + i, p[1] + 100, p[2] + 1200, 0, {}) end
for i = 1, #curvePts - 1 do
  link(500 + i, 501 + i, 1.0)
  link(501 + i, 500 + i, 1.0)
end
ok = pickStart("0|1000|0|1000|4000")
pos = lastSent()
parts = split(pos and pos.data)
local startX, startY = tonumber(parts[1]), tonumber(parts[2])
report("start_picker_prefers_straight_road",
  ok and pos and pos.name == "ke_send_start" and startX == 0
    and (startY == 2300 or startY == 2400),
  pos and pos.data)

-- 8f. Avoid points: finish picker skips the first straight road when the
-- server marked it as already used and picks the second one.
local function buildTwoStraightRoads(ax, bx, ys)
  for i, y in ipairs(ys) do
    addNode(1000 + i, ax, y, 0, {})
    addNode(2000 + i, bx, y, 0, {})
  end
  for i = 1, #ys - 1 do
    link(1000 + i, 1000 + i + 1, 1.0)
    link(1000 + i + 1, 1000 + i, 1.0)
    link(2000 + i, 2000 + i + 1, 1.0)
    link(2000 + i + 1, 2000 + i, 1.0)
  end
end

reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
buildTwoStraightRoads(0, 800, { 900, 1000, 1100 })
ok = pickFinish("auto|700|3200|avoid=0:1000")
pos = lastSent()
parts = split(pos and pos.data)
report("finish_avoid_skips_used_road",
  ok and #sent == 1 and pos.name == "ke_send_pos" and pos.data ~= "NONE"
    and tonumber(parts[1]) == 800 and tonumber(parts[2]) == 1000,
  pos and pos.data)

-- Old 3-field payload without avoid still works and picks one of the roads.
ok = pickFinish("auto|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
local oldX, oldY = tonumber(parts[1]), tonumber(parts[2])
report("finish_without_avoid_old_payload",
  ok and #sent == 1 and pos.data ~= "NONE" and oldY == 1000
    and (oldX == 0 or oldX == 800),
  pos and pos.data)

-- 8g. Start picker avoids used start spots the same way.
reset()
buildTwoStraightRoads(1000, 2000, { 0, 100, 200 })
ok = pickStart("0|0|100|1000|4000|avoid=1000:100")
pos = lastSent()
parts = split(pos and pos.data)
report("start_avoid_skips_used_road",
  ok and #sent == 1 and pos.name == "ke_send_start" and pos.data ~= "NONE"
    and tonumber(parts[1]) == 2000 and tonumber(parts[2]) == 100,
  pos and pos.data)
ok = pickStart("0|0|100|1000|4000")
pos = lastSent()
parts = split(pos and pos.data)
local oldSX, oldSY = tonumber(parts[1]), tonumber(parts[2])
report("start_without_avoid_old_payload",
  ok and #sent == 1 and pos.data ~= "NONE" and oldSY == 100
    and (oldSX == 1000 or oldSX == 2000),
  pos and pos.data)

-- 8h. Every candidate is next to an avoid point: smaller radii are tried,
-- then only the farthest candidate(s) are kept instead of returning NONE.
reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
for i, y in ipairs({ 800, 815, 830 }) do addNode(3000 + i, 0, y, 0, {}) end
link(3001, 3002, 1.0); link(3002, 3001, 1.0)
link(3002, 3003, 1.0); link(3003, 3002, 1.0)
ok = pickFinish("auto|700|3200|avoid=0:800")
pos = lastSent()
parts = split(pos and pos.data)
report("finish_avoid_falls_back_to_farthest",
  ok and #sent == 1 and pos.data ~= "NONE"
    and tonumber(parts[1]) == 0 and tonumber(parts[2]) == 830,
  pos and pos.data)

reset()
for i, y in ipairs({ 0, 15, 30 }) do addNode(4000 + i, 1000, y, 0, {}) end
link(4001, 4002, 1.0); link(4002, 4001, 1.0)
link(4002, 4003, 1.0); link(4003, 4002, 1.0)
ok = pickStart("0|0|100|1000|4000|avoid=1000:0")
pos = lastSent()
parts = split(pos and pos.data)
report("start_avoid_falls_back_to_farthest",
  ok and #sent == 1 and pos.data ~= "NONE"
    and tonumber(parts[1]) == 1000 and tonumber(parts[2]) == 30,
  pos and pos.data)

-- 8c. A finish left over from another map hovers far above the road; the race
-- point is moved onto the nearest drivable node, not left in the air.
reset()
vehicle = makeVehicle(0, 0, 0, 0, 1)
addNode(1, 0, 0, 40)
link(1, 2)
local roadGrid, roadCell = M._buildRoadGrid(64)
local snapped, moved = M._snapToRoad(roadGrid, roadCell, vec3(0, 0, 163.2), 100, 15)
report("snap_sky_finish_to_road", moved == true and snapped and snapped.z == 40,
  tostring(moved) .. " z=" .. tostring(snapped and snapped.z))
local kept, movedGround = M._snapToRoad(roadGrid, roadCell, vec3(0, 0, 41), 100, 15)
report("snap_grounded_finish_kept", movedGround == false and kept and math.abs(kept.z - 41) < 0.01,
  tostring(movedGround))
local untouched, movedEmpty = M._snapToRoad({}, 64, vec3(0, 0, 163.2), 100, 15)
report("snap_without_roads_keeps_point",
  movedEmpty == false and untouched and math.abs(untouched.z - 163.2) < 0.01, tostring(movedEmpty))
-- A valid road point must stay put when a road on another level is closer in
-- 3D: multi-level maps (River Highway) put checkpoints on the wrong road.
reset()
addNode(1, 0, 0, 40)
link(1, 2)
addNode(2, 20, 60, 20)
link(2, 3)
local multiGrid, multiCell = M._buildRoadGrid(64)
local keptMulti, movedMulti = M._snapToRoad(multiGrid, multiCell, vec3(0, 60, 40), 60, 15)
report("snap_same_level_node_kept_over_closer_other_level",
  movedMulti == false and keptMulti and math.abs(keptMulti.z - 40) < 0.01,
  tostring(movedMulti) .. " z=" .. tostring(keptMulti and keptMulti.z))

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

-- 13. `/ke compact|reset` typed before the HUD exists must wait, then apply
-- exactly once. A KunetskaUiSync-triggered ke_uiHudReady must not replay them.
local function resetUi()
  uiCommands = {}
  uiLangs = {}
  M.ui.hudReady = false
  M.ui.pending = {}
  M.ui.pendingLang = nil
  M.ui.lang = nil
  M.ui.serverLang = nil
  M.ui.settingsOpen = false
end

resetUi()
M.ke_ui_command("/ke compact")
report("ke_early_compact_queued", #uiCommands == 0 and #M.ui.pending == 1,
  "cmds=" .. #uiCommands .. " pending=" .. #M.ui.pending)
M.ke_uiHudReady()
report("ke_early_compact_applied_once", #uiCommands == 1 and uiCommands[1] == "compact",
  table.concat(uiCommands, ","))
M.ke_uiHudReady()
report("ke_early_compact_sync_no_replay", #uiCommands == 1, table.concat(uiCommands, ","))

resetUi()
M.ke_ui_command("/ke reset")
report("ke_early_reset_queued", #uiCommands == 0 and #M.ui.pending == 1, #uiCommands)
M.ke_uiHudReady()
report("ke_early_reset_applied_once", #uiCommands == 1 and uiCommands[1] == "reset",
  table.concat(uiCommands, ","))

-- A live HUD gets the command immediately and nothing is queued for a remount.
resetUi()
M.ke_uiHudReady()
uiCommands = {}
M.ke_ui_command("/ke compact")
report("ke_live_compact_immediate", #uiCommands == 1 and uiCommands[1] == "compact" and #M.ui.pending == 0,
  table.concat(uiCommands, ","))

-- 14. An early `/ke ru` outranks the localStorage language the app pushes at
-- mount, and reaches the app exactly once.
resetUi()
M.ke_ui_command("/ke ru")
report("ke_early_lang_stored", M.ui.lang == "ru" and M.ui.pendingLang == "ru",
  tostring(M.ui.lang) .. "/" .. tostring(M.ui.pendingLang))
ke_uiSetLanguage("", "init")
report("ke_init_push_keeps_early_lang", M.ui.lang == "ru", tostring(M.ui.lang))
M.ke_uiHudReady()
report("ke_late_hud_lang_once", #uiCommands == 1 and uiCommands[1] == "lang" and uiLangs[1] == "ru",
  table.concat(uiCommands, ",") .. " lang=" .. table.concat(uiLangs, ","))
ke_uiSetLanguage("ru")
report("ke_lang_confirmed", M.ui.pendingLang == nil and M.ui.lang == "ru",
  tostring(M.ui.pendingLang) .. "/" .. tostring(M.ui.lang))
M.ke_uiHudReady()
report("ke_lang_sync_no_replay", #uiCommands == 1, table.concat(uiCommands, ","))

-- A HUD that was removed must not swallow the next command: it is queued and
-- replayed on the remount.
resetUi()
M.ke_uiHudReady()
uiCommands = {}
M.ke_uiHudGone()
M.ke_ui_command("/ke compact")
report("ke_compact_requeued_after_unmount", #uiCommands == 0 and #M.ui.pending == 1,
  "cmds=" .. #uiCommands .. " pending=" .. #M.ui.pending)
M.ke_uiHudReady()
report("ke_compact_after_remount_once", #uiCommands == 1 and uiCommands[1] == "compact",
  table.concat(uiCommands, ","))

-- A `/ke` popover toggle typed in the lobby survives the mount as well.
resetUi()
M.ke_ui_command("/ke")
report("ke_open_queued", M.ui.settingsOpen == true and #uiCommands == 0, #uiCommands)
M.ke_uiHudReady()
report("ke_open_applied_once", #uiCommands == 1 and uiCommands[1] == "open",
  table.concat(uiCommands, ","))

-- 15. DNF sends a stable code; the toast stays localized.
resetUi()
local dnfWire, dnfMsg = M._dnfPayload("engine", "engine_boost")
report("dnf_code_engine", dnfWire == "engine|engine_boost", tostring(dnfWire))
report("dnf_toast_en", dnfMsg == "Engine broken (engine_boost)!", tostring(dnfMsg))
M.ui.lang = "ru"
dnfWire, dnfMsg = M._dnfPayload("driveshaft", "")
report("dnf_code_driveshaft", dnfWire == "driveshaft", tostring(dnfWire))
report("dnf_toast_ru", dnfMsg == "Сломан кардан / полуось!", tostring(dnfMsg))
M.ui.lang = nil
dnfWire = M._dnfPayload("powertrain", "shaft|one\ntwo")
report("dnf_detail_sanitized", dnfWire == "powertrain|shaft one two", tostring(dnfWire))
dnfWire, dnfMsg = M._dnfPayload("", "")
report("dnf_code_unknown", dnfWire == "unknown" and dnfMsg == "Breakdown!", tostring(dnfWire) .. " / " .. tostring(dnfMsg))

-- 16. BeamMP removes handlers by source string. Load -> unload -> load must
-- leave exactly one handler per event, including ke_language/ChatMessageSent.
eventRegistry = {}
M._loaded = false
M.onExtensionLoaded()
report("handlers_registered_once",
  countHandlers("ke_modules") == 1 and countHandlers("ke_language") == 1 and countHandlers("ChatMessageSent") == 1,
  countHandlers("ke_modules") .. "/" .. countHandlers("ke_language") .. "/" .. countHandlers("ChatMessageSent"))
report("handler_source_stable",
  eventRegistry["ke_language"] and eventRegistry["ke_language"][1].source == "kunetskaEvents.ke_language",
  tostring(eventRegistry["ke_language"] and eventRegistry["ke_language"][1].source))
M.onExtensionUnloaded()
report("handlers_removed_on_unload",
  countHandlers("ke_modules") == 0 and countHandlers("ke_language") == 0 and countHandlers("ChatMessageSent") == 0,
  countHandlers("ke_modules") .. "/" .. countHandlers("ke_language") .. "/" .. countHandlers("ChatMessageSent"))
M.onExtensionLoaded()
report("handlers_single_after_reload",
  countHandlers("ke_modules") == 1 and countHandlers("ChatMessageSent") == 1 and countHandlers("ke_language") == 1,
  countHandlers("ke_modules") .. "/" .. countHandlers("ke_language") .. "/" .. countHandlers("ChatMessageSent"))

-- 17. The ready-check keeps the server race id "<epoch>-<counter>". A digits-only
-- check used to throw the whole panel away, so the HUD never showed it.
reset()
readyChecks = {}
sent = {}
M.ke_ready_check("1797186278-1|" .. tostring(os.time() + 25) .. "|0|1|1")
local readyPayload = readyChecks[#readyChecks]
report("ready_check_dashed_id_shows",
  readyPayload ~= nil and readyPayload.show == true and readyPayload.race_id == "1797186278-1"
    and readyPayload.seconds > 0 and readyPayload.total == 1,
  readyPayload and (tostring(readyPayload.show) .. " id=" .. tostring(readyPayload.race_id)))

local voted = M.ke_ready_vote("1797186278-1|1")
report("ready_vote_dashed_id", voted == true and sent[1] ~= nil
  and sent[1].name == "ke_ready" and sent[1].data == "1797186278-1|1", sent[1] and sent[1].data)

local cancelled = M.ke_ready_vote("-1|1")
report("ready_vote_rejects_cancel", cancelled == false and #sent == 1, "sent=" .. #sent)

-- 17b. Ready-check runs before ke_prepare. On the first race of a session the
-- HUD app is not in the layout yet; the event must queue the auto-add so the
-- panel mounts and picks up the stored ready-check state.
local hudTest = {
  added = 0,
  notified = 0,
  layout = { filename = "/settings/ui_apps/layouts/default.uilayout.json", apps = {} },
}
local prevExtensions = extensions
extensions = {
  ui_appLayouts = {
    getCurrentLayout = function() return { filename = hudTest.layout.filename } end,
    getAvailableLayouts = function() return { hudTest.layout } end,
    addApp = function(filename, appName, placement)
      hudTest.added = hudTest.added + 1
      hudTest.layout.apps[#hudTest.layout.apps + 1] = { appName = appName, placement = placement }
      return true
    end,
  },
  ui_apps = { notifyLayoutsChanged = function() hudTest.notified = hudTest.notified + 1 end },
}
readyChecks = {}
M.ke_ready_check("1797186278-9|" .. tostring(os.time() + 25) .. "|0|2|2")
report("ready_check_queues_hud", hudTest.added == 0,
  "added=" .. hudTest.added)
M.onUpdate(0.5)
report("ready_check_autoadds_hud",
  hudTest.added == 1 and hudTest.notified == 1
    and hudTest.layout.apps[1] ~= nil
    and hudTest.layout.apps[1].appName == "kunetskaLeaderboard",
  "added=" .. hudTest.added .. " notified=" .. hudTest.notified)
readyChecks = {}
M.ke_readyCheckHudReady()
local lateReady = readyChecks[#readyChecks]
report("ready_check_late_hud_replayed",
  lateReady ~= nil and lateReady.show == true and lateReady.race_id == "1797186278-9",
  lateReady and tostring(lateReady.race_id))

-- 17c. hud=0 hides the leaderboard and extra panels, does not auto-add the
-- app in the lobby or outside the three required windows, but still pulls it
-- in for ready-check, car pick and car vote (first race + late mount).
M._hideReadyCheck()
M._hideCarPick()
M._hideCarVote()
hudTest.added = 0
hudTest.notified = 0
hudTest.layout.apps = {}
M.ke_uiHudGone()
modulesEvents = {}
M.ke_modules("hud=0;time=1")
report("hud0_module_flag_emitted",
  #modulesEvents > 0 and modulesEvents[#modulesEvents].hud == false,
  #modulesEvents > 0 and tostring(modulesEvents[#modulesEvents].hud))
M.ke_ui_command("/ke")
M.onUpdate(0.5)
report("hud0_no_lobby_autoadd", hudTest.added == 0,
  "added=" .. hudTest.added)

hudTest.added = 0
hudTest.notified = 0
hudTest.layout.apps = {}
readyChecks = {}
M.ke_ready_check("1797186278-10|" .. tostring(os.time() + 25) .. "|0|1|1")
report("hud0_ready_check_queues_hud", hudTest.added == 0 and #readyChecks == 1,
  "added=" .. hudTest.added)
M.onUpdate(0.25)
M.ke_modules("hud=0;time=1")
M.onUpdate(0.25)
report("hud0_ready_check_autoadds_hud",
  hudTest.added == 1 and hudTest.notified == 1,
  "added=" .. hudTest.added .. " notified=" .. hudTest.notified)
modulesEvents = {}
readyChecks = {}
M.ke_uiHudReady()
M.ke_readyCheckHudReady()
report("hud0_late_mount_gets_module_state",
  #modulesEvents > 0 and modulesEvents[#modulesEvents].hud == false
    and #readyChecks == 1 and readyChecks[1].show and readyChecks[1].race_id == "1797186278-10",
  #modulesEvents > 0 and tostring(modulesEvents[#modulesEvents].hud))

M._hideReadyCheck()
hudTest.added = 0
hudTest.notified = 0
hudTest.layout.apps = {}
M.ke_uiHudGone()
carPicks = {}
M.ke_car_pick("show|1|30|covet|Covet")
M.onUpdate(0.5)
report("hud0_car_pick_autoadds_hud",
  hudTest.added == 1 and #carPicks > 0 and carPicks[#carPicks].show == true,
  "added=" .. hudTest.added .. " picks=" .. #carPicks)
carPicks = {}
M.ke_uiHudReady()
report("hud0_car_pick_late_hud_replayed",
  #carPicks > 0 and carPicks[#carPicks].show == true,
  "picks=" .. #carPicks)

M._hideCarPick()
M._hideReadyCheck()
M._hideCarVote()
hudTest.added = 0
hudTest.notified = 0
hudTest.layout.apps = {}
M.ke_uiHudGone()
M.ke_ready_check("1797186278-11|" .. tostring(os.time() + 25) .. "|0|1|1")
M.ke_ready_check("-1|0|0|0|0")
M.onUpdate(0.5)
report("hud0_window_closed_cancels_autoadd", hudTest.added == 0,
  "added=" .. hudTest.added)
M.ke_ready_check("1797186278-12|" .. tostring(os.time() - 1) .. "|0|1|1")
M.onUpdate(0.5)
report("hud0_expired_ready_skips_autoadd", hudTest.added == 0,
  "added=" .. hudTest.added)
M._hideReadyCheck()

hudTest.added = 0
hudTest.layout.apps = {}
M.ke_uiHudGone()
trackVotes = {}
M.ke_track_vote("show|track-1|30")
M.ke_ui_command("/ke")
M.onUpdate(0.5)
report("hud0_no_autoadd_outside_window",
  hudTest.added == 0 and #trackVotes == 0,
  "added=" .. hudTest.added .. " votes=" .. #trackVotes)

M._hideReadyCheck()
M._hideCarPick()
M._hideCarVote()
hudTest.added = 0
hudTest.notified = 0
hudTest.layout.apps = {}
M.ke_uiHudGone()
carVotes = {}
M.ke_car_vote("show|1|seq1|1|1|30|0|0|1|-|-|covet|Covet|c|100|1000|AWD|AT|200|5|200|NA|")
M.onUpdate(0.5)
report("hud0_car_vote_autoadds_hud",
  hudTest.added == 1 and #carVotes > 0 and carVotes[#carVotes].show == true,
  "added=" .. hudTest.added .. " votes=" .. #carVotes)
carVotes = {}
M.ke_uiHudReady()
report("hud0_car_vote_late_hud_replayed",
  #carVotes > 0 and carVotes[#carVotes].show == true,
  "votes=" .. #carVotes)

M._hideCarVote()
M._hideReadyCheck()
M._hideCarPick()
hudTest.added = 0
hudTest.notified = 0
hudTest.layout.apps = {}
M.ke_uiHudGone()
modulesEvents = {}
M.ke_modules("hud=1;time=1")
M.onUpdate(0.5)
report("hud1_restores_autoadd",
  hudTest.added == 1
    and #modulesEvents > 0 and modulesEvents[#modulesEvents].hud == true,
  "added=" .. hudTest.added .. " modules=" .. #modulesEvents)

hudTest.added = 0
hudTest.layout.apps = {}
M.ke_uiHudGone()
M.ke_modules("hud=1;time=1")
M.ke_modules("hud=0;time=1")
M.onUpdate(0.5)
report("hud0_toggle_cancels_pending_autoadd", hudTest.added == 0,
  "added=" .. hudTest.added)
M.modulesHud = true
extensions = prevExtensions

-- 18. Native BeamNG markers: the HUD toggle round-trips, and a game without
-- scenario/race_marker falls back to the debug beams instead of erroring.
reset()
local markersOn = M.ke_uiSetMarkers(1)
report("markers_toggle_on", markersOn == true and M.ui.markers == true, tostring(M.ui.markers))
local markersOff = M.ke_uiSetMarkers(0)
report("markers_toggle_off", markersOff == false and M.ui.markers == false, tostring(M.ui.markers))
local nativeModule = M._markerModule()
report("markers_missing_module_falls_back",
  nativeModule == nil and M._markerState.failed == true, tostring(nativeModule))

-- 19. Mystery bag: consecutive draws never repeat and joke effects are gone.
reset()
M._mysteryBag = nil
M._mysteryRecent = {}
local draws = {}
local repeats = 0
for i = 1, 12 do
  local eff = M._mysteryDraw()
  if not eff then break end
  draws[#draws + 1] = eff
  if i > 1 and draws[i] == draws[i - 1] then repeats = repeats + 1 end
end
local jokeSeen = false
for _, eff in ipairs(draws) do
  if eff == "cigarette" or eff == "disco" or eff == "confetti" then jokeSeen = true end
end
report("mystery_no_repeats", #draws == 12 and repeats == 0, table.concat(draws, ","))
report("mystery_no_jokes", not jokeSeen, table.concat(draws, ","))

-- 21. Mystery penalty: an effect recently rolled by another player is skipped.
reset()
M._mysteryBag = nil
M._mysteryRecent = {}
M._mysteryPenalty = {}
M._penalizeMysteryEffect("misfire", 60)
local penalizedSeen = false
for i = 1, 20 do
  local eff = M._mysteryDraw()
  if eff == "misfire" then penalizedSeen = true end
end
report("mystery_penalty_skips_effect", not penalizedSeen, tostring(penalizedSeen))
sent = {}
M._mysteryPenalty = {}
M._markMysteryUsed("boost")
report("mystery_mark_used_broadcasts", sent[1] and sent[1].name == "ke_mystery_used" and sent[1].data == "boost"
  and (M._mysteryPenalty["boost"] or 0) > os.clock(), sent[1] and sent[1].name)
M._mysteryPenalty = {}
M.ke_mystery_penalty("fire|30")
report("mystery_penalty_event_sets_cooldown", (M._mysteryPenalty["fire"] or 0) > os.clock(),
  tostring(M._mysteryPenalty["fire"]))

-- 22. Drag picker: straight road graph yields a 1/4 mile start/finish pair.
reset()
for i = 0, 44 do
  addNode(i + 1, i * 25, 0, 10)
end
for i = 1, 44 do
  link(i, i + 1, 1.0)
  link(i + 1, i, 1.0)
end
sent = {}
local dragOk, dragErr = pcall(M.ke_pick_drag, "")
pos = lastSent()
parts = split(pos and pos.data)
local dragDist = nil
if #parts >= 8 then
  local sx, sy, sz, fx, fy, fz = tonumber(parts[1]), tonumber(parts[2]), tonumber(parts[3]),
    tonumber(parts[4]), tonumber(parts[5]), tonumber(parts[6])
  if sx and sy and sz and fx and fy and fz then
    dragDist = math.sqrt((fx - sx) ^ 2 + (fy - sy) ^ 2 + (fz - sz) ^ 2)
  end
end
report("drag_picker_straight_road", dragOk and pos and pos.name == "ke_send_drag" and pos.data ~= "NONE"
  and #parts == 10 and dragDist and math.abs(dragDist - 402.336) < 0.5,
  tostring(dragErr) .. " " .. tostring(pos and pos.data))
local dragLen = tonumber(parts[9]) or -1
local dragTier = tostring(parts[10] or "")
report("drag_picker_direction", pos and #parts == 10 and math.abs(math.abs(tonumber(parts[7])) - 1) < 0.01
  and math.abs(tonumber(parts[8])) < 0.01 and dragLen >= 150 and dragLen <= 500
  and (dragTier == "A" or dragTier == "B"), pos and pos.data)
reset()
sent = {}
local dragNoneOk = pcall(M.ke_pick_drag, "")
pos = lastSent()
report("drag_picker_no_road_none", dragNoneOk and pos and pos.name == "ke_send_drag" and pos.data == "NONE",
  pos and pos.data)

-- 23. Rally surface: picker returns the road surface and the event updates state.
reset()
M.ke_race_format("rally")
M.ke_rally_surface("asphalt")
report("rally_surface_event_sets_asphalt", M._rallySurface == "asphalt", tostring(M._rallySurface))
M.ke_rally_surface("gravel")
report("rally_surface_event_sets_gravel", M._rallySurface == "gravel", tostring(M._rallySurface))

vehicle = makeVehicle(0, 0, 10, 1, 0)
for i = 0, 18 do
  addNode(1 + i, 800, 800 + i * 100, 10)
end
for i = 1, 18 do
  link(i, i + 1, 1.0)
  link(i + 1, i, 1.0)
end
for i = 0, 12 do
  addNode(100 + i, 0, 900 + i * 100, 10)
end
for i = 1, 12 do
  link(100 + i - 1, 100 + i, 0.4)
  link(100 + i, 100 + i - 1, 0.4)
end
pickFinish("rally_asphalt|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
report("rally_picker_asphalt_reply",
  pos and pos.name == "ke_send_pos" and #parts >= 5 and parts[5] == "asphalt"
  and tonumber(parts[1]) and tonumber(parts[1]) >= 799
  and tostring(parts[4]):find("асфальт", 1, true) ~= nil,
  pos and pos.data)
pickFinish("rally_gravel|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
report("rally_picker_gravel_reply",
  pos and pos.name == "ke_send_pos" and #parts >= 5 and parts[5] == "gravel"
  and tonumber(parts[2]) and tonumber(parts[2]) >= 899
  and tostring(parts[4]):find("проселочная", 1, true) ~= nil,
  pos and pos.data)
M.ke_race_format("sprint")
report("rally_surface_clears_on_sprint", M._rallySurface == nil, tostring(M._rallySurface))

-- Barrier detection: a row of barrier props across an edge blocks it, while
-- roadside barriers running along the road do not.
local bpts = {}
for i = 0, 4 do bpts[#bpts + 1] = { x = 50, y = -6 + i * 3, z = 0 } end
local bgrid = M._barrierGrid(bpts, 32)
report("barrier_blocks_crossing",
  M._barrierBlocksEdge(0, 0, 0, 100, 0, 0, bgrid, 32) == true, "crossing")
local side = {}
for i = 0, 20 do side[#side + 1] = { x = i * 5, y = 7, z = 0 } end
local sgrid = M._barrierGrid(side, 32)
report("barrier_allows_roadside",
  M._barrierBlocksEdge(0, 0, 0, 100, 0, 0, sgrid, 32) == false, "roadside")

-- A gated link is skipped by the picker and disconnects the closed arm.
reset()
vehicle = makeVehicle(0, 0, 0, 1, 0)
addNode(1, 800, 0, 10)
addNode(2, 810, 0, 10)
link(1, 2, 1.0)
link(2, 1, 1.0)
addNode(3, 900, 0, 10)
addNode(4, 910, 0, 10)
mapData.nodes[3].links[4] = { drivability = 1.0, gatedRoad = true }
mapData.nodes[4].links[3] = { drivability = 1.0, gatedRoad = true }
pickFinish("road|700|3200")
pos = lastSent()
parts = split(pos and pos.data)
report("picker_skips_gated_road",
  pos and tonumber(parts[1]) and tonumber(parts[1]) == 800 or tonumber(parts[1]) == 810,
  pos and pos.data)

-- Static TSStatic barrier detection feeds the edge filter.
reset()
statics["b1"] = { shape = "art/shapes/objects/jerseybarrier_3m.dae", x = 50, y = -5, z = 0 }
statics["b2"] = { shape = "art/shapes/objects/jerseybarrier_3m.dae", x = 50, y = 5, z = 0 }
statics["sign"] = { shape = "/assets/signs/road_blocked.dae", x = 10, y = 10, z = 0 }
local ptsSeen = M._barrierPoints(mapData)
report("barrier_scan_reads_static_shapes", #ptsSeen == 2, "pts=" .. #ptsSeen)

-- Placeholder AI road nodes at z=0 under a 1400 m map are rejected, while
-- grounded road nodes are accepted.
reset()
_G.core_terrain = { getTerrainHeight = function() return 1400 end }
local zBad = M._nodeHeightOk({ key = "z-test" }, "low",
  { pos = { x = 10, y = 20, z = 0 } })
local zGood = M._nodeHeightOk({ key = "z-test" }, "ok",
  { pos = { x = 10, y = 20, z = 1400 } })
_G.core_terrain = nil
report("height_filter_rejects_underground_ai_node", zBad == false and zGood == true,
  tostring(zBad) .. "|" .. tostring(zGood))

-- ---------------------------------------------------------------------------
-- Fairness: ke_cp_total after prepare, _cutReported reset after CP, and the
-- Ctrl nodegrabber guard during an active race.
-- ---------------------------------------------------------------------------
local function makeFairVehicle(x, y, z, fx, fy)
  return {
    getPosition = function() return vec(x, y, z) end,
    getDirectionVector = function() return vec(fx or 0, fy or 1, 0) end,
    getVelocity = function() return vec(0, 0, 0) end,
    getID = function() return 4242 end,
  }
end

local function prepareFairnessRace()
  reset()
  extensions = { core_nodegrabberGamepad = { state = { active = false, mouseActive = false, grabbing = false, vehId = 4242 } } }
  be.nodeGrabber = {
    released = 0,
    onMouseButton = function(self, down)
      if down == false then self.released = self.released + 1 end
    end,
  }
  vehicle = makeFairVehicle(0, 0, 0, 0, 1)
  for i = 0, 20 do
    addNode(i + 1, 0, i * 50, 0)
  end
  for i = 1, 20 do
    link(i, i + 1, 1.0)
    link(i + 1, i, 1.0)
  end
  sent = {}
  local ok, err = pcall(M.ke_prepare,
    "covet|base|1|Covet|0|1000|0|15|0|race|1|0|0|0|0|1|0|1|off|off|0|1|disq|10|1|3")
  return ok, err
end

local function countSent(name)
  local n = 0
  for _, item in ipairs(sent) do
    if item.name == name then n = n + 1 end
  end
  return n
end

do
  local original, spawned = M._spawnOrReplaceCar, {}
  M._spawnOrReplaceCar = function(model) spawned[#spawned + 1] = model end
  M.ke_modules("hud=0")
  M.ke_roulette("Covet;Pessima|base|10")
  local ok, err = prepareFairnessRace()
  local queued = M._pendingSpawn ~= nil
  M.onUpdate(0.05)
  M.onUpdate(0.05)
  report("hud0_roulette_spawns_without_ack", ok and queued and M._rouletteHud == nil
    and M._pendingSpawn == nil and #spawned == 1 and spawned[1] == "covet", tostring(err))
  M._spawnOrReplaceCar = original
  M.ke_stop("")
  M.ke_modules("hud=1")
end

local prepOk, prepErr = prepareFairnessRace()
local cpTotalMsg = nil
for _, item in ipairs(sent) do
  if item.name == "ke_cp_total" then cpTotalMsg = item end
end
report("prepare_sends_cp_total",
  prepOk and cpTotalMsg ~= nil and tonumber(cpTotalMsg.data) and tonumber(cpTotalMsg.data) >= 3,
  tostring(prepErr) .. " data=" .. tostring(cpTotalMsg and cpTotalMsg.data))

-- Nodegrabber: holding the grab for ~0.25s reports once and releases the node.
if prepOk then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  sent = {}
  be.nodeGrabber.released = 0
  extensions.core_nodegrabberGamepad.state = { active = true, mouseActive = true, grabbing = true, vehId = 4242 }
  M.onUpdate(0.05)
  report("nodegrab_no_report_before_threshold", countSent("ke_nodegrab") == 0,
    "sent=" .. countSent("ke_nodegrab"))
  M.onUpdate(0.25)
  report("nodegrab_in_race_reports_and_releases",
    countSent("ke_nodegrab") == 1 and be.nodeGrabber.released == 1,
    "sent=" .. countSent("ke_nodegrab") .. " released=" .. tostring(be.nodeGrabber.released))
  -- Once per capture: continued holding does not spam.
  M.onUpdate(0.4)
  report("nodegrab_one_report_per_grab", countSent("ke_nodegrab") == 1,
    "sent=" .. countSent("ke_nodegrab"))
  -- Release resets, then a new grab with a 2 m pull reports immediately.
  extensions.core_nodegrabberGamepad.state.grabbing = false
  M.onUpdate(0.05)
  vehicle = makeFairVehicle(0, 2, 0, 0, 1)
  extensions.core_nodegrabberGamepad.state.grabbing = true
  M.onUpdate(0.02)
  vehicle = makeFairVehicle(0, 4, 0, 0, 1)
  M.onUpdate(0.02)
  report("nodegrab_new_grab_move_reports",
    countSent("ke_nodegrab") == 2 and be.nodeGrabber.released == 2,
    "sent=" .. countSent("ke_nodegrab") .. " released=" .. tostring(be.nodeGrabber.released))

  -- Outside a race (after stop) the same grabbing state is ignored.
  M.ke_stop("")
  sent = {}
  extensions.core_nodegrabberGamepad.state = { active = true, mouseActive = true, grabbing = true, vehId = 4242 }
  M.onUpdate(0.5)
  report("nodegrab_not_sent_outside_race", countSent("ke_nodegrab") == 0,
    "sent=" .. countSent("ke_nodegrab"))
end

-- Countdown before GO is not an active race either.
local prepOk2 = prepareFairnessRace()
if prepOk2 then
  sent = {}
  extensions.core_nodegrabberGamepad.state = { active = true, mouseActive = true, grabbing = true, vehId = 4242 }
  M.onUpdate(0.5)
  report("nodegrab_not_sent_before_go", countSent("ke_nodegrab") == 0,
    "sent=" .. countSent("ke_nodegrab"))
end

-- Passing a checkpoint resets the cut report guard so the next cut reports.
if prepOk2 then
  M._cutReported = true
  M.ke_countdown("GO")
  M.onUpdate(4.0)
  extensions.core_nodegrabberGamepad.state.grabbing = false
  sent = {}
  local cpSeen = false
  local cpData = ""
  for y = 0, 950, 20 do
    vehicle = makeFairVehicle(0, y, 0, 0, 1)
    M.onUpdate(0.05)
    for _, item in ipairs(sent) do
      if item.name == "ke_cp" then
        cpSeen = true
        cpData = tostring(item.data)
      end
    end
    if cpSeen then break end
  end
  report("checkpoint_resets_cut_reported",
    cpSeen and M._cutReported == nil and cpData:match("%d+|%d+") ~= nil,
    "cpSeen=" .. tostring(cpSeen) .. " cutReported=" .. tostring(M._cutReported) .. " data=" .. cpData)
end

-- After disqualification the nodegrabber guard is off.
local prepOk3 = prepareFairnessRace()
if prepOk3 then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  M.ke_disq("test")
  sent = {}
  extensions.core_nodegrabberGamepad.state = { active = true, mouseActive = true, grabbing = true, vehId = 4242 }
  M.onUpdate(0.5)
  report("nodegrab_not_sent_after_disq", countSent("ke_nodegrab") == 0,
    "sent=" .. countSent("ke_nodegrab"))
end

-- Grabbing another vehicle (vehId != own id) is not a Ctrl pull of the race car.
local prepOwn = prepareFairnessRace()
if prepOwn then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  sent = {}
  be.nodeGrabber.released = 0
  extensions.core_nodegrabberGamepad.state = { active = true, mouseActive = true, grabbing = true, vehId = "999" }
  M.onUpdate(0.3)
  report("nodegrab_other_vehicle_ignored",
    countSent("ke_nodegrab") == 0 and be.nodeGrabber.released == 0,
    "sent=" .. countSent("ke_nodegrab") .. " released=" .. tostring(be.nodeGrabber.released))
  extensions.core_nodegrabberGamepad.state = { active = true, mouseActive = true, grabbing = true, vehId = "4242" }
  M.onUpdate(0.3)
  report("nodegrab_own_vehicle_reports_and_releases",
    countSent("ke_nodegrab") == 1 and be.nodeGrabber.released == 1,
    "sent=" .. countSent("ke_nodegrab") .. " released=" .. tostring(be.nodeGrabber.released))
  M.ke_stop("")
end

-- ---------------------------------------------------------------------------
-- Fairness settings, violation HUD, off-mode nodegrab and off-route reports.
-- ---------------------------------------------------------------------------
local cfgDefault = M._fairnessCfg
report("fairness_cfg_defaults",
  cfgDefault and cfgDefault.cut_mode == "penalty" and cfgDefault.cut_penalty_sec == 10
    and cfgDefault.cut_limit == 3 and cfgDefault.drag_mode == "penalty"
    and cfgDefault.drag_penalty_sec == 20 and cfgDefault.drag_limit == 3,
  tostring(cfgDefault and cfgDefault.cut_mode))

M.ke_fairness_config("off|25|5|disq|45|7")
local cfg1 = M._fairnessCfg
report("fairness_cfg_parses",
  cfg1.cut_mode == "off" and cfg1.cut_penalty_sec == 25 and cfg1.cut_limit == 5
    and cfg1.drag_mode == "disq" and cfg1.drag_penalty_sec == 45 and cfg1.drag_limit == 7,
  tostring(cfg1 and cfg1.cut_mode))

M.ke_fairness_config("bogus|999|99|bogus|999|99")
local cfg2 = M._fairnessCfg
report("fairness_cfg_clamps_and_defaults",
  cfg2.cut_mode == "penalty" and cfg2.cut_penalty_sec == 60 and cfg2.cut_limit == 10
    and cfg2.drag_mode == "penalty" and cfg2.drag_penalty_sec == 120 and cfg2.drag_limit == 10,
  tostring(cfg2 and cfg2.cut_penalty_sec))

M.ke_fairness_config("")
local cfg3 = M._fairnessCfg
report("fairness_cfg_empty_resets_defaults",
  cfg3.cut_mode == "penalty" and cfg3.cut_penalty_sec == 10 and cfg3.cut_limit == 3
    and cfg3.drag_mode == "penalty" and cfg3.drag_penalty_sec == 20 and cfg3.drag_limit == 3,
  tostring(cfg3 and cfg3.cut_mode))

fairnessViolations = {}
M.ke_fairness_violation("cut|2|3|10|penalty")
local fv = fairnessViolations[#fairnessViolations]
report("fairness_violation_hud_parse_emit",
  fv ~= nil and fv.kind == "cut" and fv.count == 2 and fv.limit == 3
    and fv.penalty_sec == 10 and fv.mode == "penalty"
    and M._fairnessViolationHud.kind == "cut" and M._fairnessViolationHud.count == 2,
  tostring(fv and fv.kind) .. "/" .. tostring(fv and fv.count))

fairnessViolations = {}
ke_fairnessViolationHudReady()
local fvReady = fairnessViolations[#fairnessViolations]
report("fairness_violation_hud_ready",
  fvReady ~= nil and fvReady.kind == "cut" and fvReady.count == 2 and fvReady.limit == 3
    and fvReady.penalty_sec == 10 and fvReady.mode == "penalty",
  tostring(fvReady and fvReady.kind))

M.ke_fairness_violation("drag|1|0|20|disq")
local fvDrag = fairnessViolations[#fairnessViolations]
report("fairness_violation_hud_drag_disq",
  fvDrag ~= nil and fvDrag.kind == "drag" and fvDrag.count == 1 and fvDrag.limit == 0
    and fvDrag.penalty_sec == 20 and fvDrag.mode == "disq",
  tostring(fvDrag and fvDrag.kind) .. "/" .. tostring(fvDrag and fvDrag.mode))

sent = {}
M._fairnessCfgReceived = false
M._requestFairnessConfig()
M._fairnessReqAt = os.clock()
report("fairness_config_request_sent",
  sent[1] ~= nil and sent[1].name == "ke_fairness_req",
  tostring(sent[1] and sent[1].name))

-- The request is retried every 3 s until ke_fairness_config arrives.
sent = {}
M.onUpdate(0.01)
report("fairness_config_retry_waits",
  M._fairnessCfgReceived == false and countSent("ke_fairness_req") == 0,
  "sent=" .. countSent("ke_fairness_req"))
M._fairnessReqAt = os.clock() - 4
M.onUpdate(0.01)
report("fairness_config_retry_resends",
  countSent("ke_fairness_req") == 1,
  "sent=" .. countSent("ke_fairness_req"))
M.ke_fairness_config("penalty|10|3|penalty|20|3")
sent = {}
M._fairnessReqAt = os.clock() - 10
M.onUpdate(0.01)
report("fairness_config_retry_stops_after_receive",
  M._fairnessCfgReceived == true and countSent("ke_fairness_req") == 0,
  "received=" .. tostring(M._fairnessCfgReceived) .. " sent=" .. countSent("ke_fairness_req"))

fairnessViolations = {}
local prepCfgOk = prepareFairnessRace()
report("fairness_prepare_requests_config_and_resets_hud",
  prepCfgOk and countSent("ke_fairness_req") == 1
    and fairnessViolations[#fairnessViolations] ~= nil
    and fairnessViolations[#fairnessViolations].kind == "",
  "req=" .. tostring(countSent("ke_fairness_req"))
    .. " last=" .. tostring(fairnessViolations[#fairnessViolations]
      and fairnessViolations[#fairnessViolations].kind))

-- Nodegrab guard is disabled in drag_mode=off, and works in disq mode.
local prepOff = prepareFairnessRace()
if prepOff then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  M.ke_fairness_config("penalty|10|3|off|20|3")
  sent = {}
  be.nodeGrabber.released = 0
  extensions.core_nodegrabberGamepad.state = { active = true, mouseActive = true, grabbing = true, vehId = 4242 }
  M.onUpdate(0.5)
  report("nodegrab_off_mode_no_report_no_release",
    countSent("ke_nodegrab") == 0 and be.nodeGrabber.released == 0,
    "sent=" .. countSent("ke_nodegrab") .. " released=" .. tostring(be.nodeGrabber.released))
  M.onUpdate(0.5)
  report("nodegrab_off_mode_holds_ignored",
    countSent("ke_nodegrab") == 0 and be.nodeGrabber.released == 0,
    "released=" .. tostring(be.nodeGrabber.released))
  M.ke_fairness_config("penalty|10|3|disq|20|3")
  M.onUpdate(0.05)
  M.onUpdate(0.25)
  report("nodegrab_disq_mode_reports_and_releases",
    countSent("ke_nodegrab") == 1 and be.nodeGrabber.released == 1,
    "sent=" .. countSent("ke_nodegrab") .. " released=" .. tostring(be.nodeGrabber.released))
  M.ke_fairness_config("penalty|10|3|penalty|20|3")
  M.ke_stop("")
end

-- Off-route monitoring: 40m corridor, 3s warning, +120m progress report once.
-- A route planner mock gives prepareFairnessRace a real 1000 m route.
_G.core_groundMarkers = {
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
local prepRoute = prepareFairnessRace()
if prepRoute then
  M.ke_fairness_config("penalty|10|3|penalty|20|3")
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  sent = {}
  M._clearOffRoute()
  vehicle = makeFairVehicle(0, 10, 0, 0, 1)
  M.onUpdate(0.5)
  report("offroute_on_route_no_report",
    countSent("ke_offroute") == 0 and M._offRouteSince == nil
      and (M._routeOffset or 999) < 40,
    "off=" .. tostring(M._offRouteSince) .. " offset=" .. tostring(M._routeOffset))
  vehicle = makeFairVehicle(60, 10, 0, 0, 1)
  M.onUpdate(0.5)
  report("offroute_starts_state",
    M._offRouteSince ~= nil and M._offRouteReported == false and countSent("ke_offroute") == 0,
    "since=" .. tostring(M._offRouteSince) .. " reported=" .. tostring(M._offRouteReported))
  vehicle = makeFairVehicle(60, 90, 0, 0, 1)
  M.onUpdate(0.5)
  report("offroute_under_100_no_report",
    countSent("ke_offroute") == 0 and M._offRouteReported == false,
    "sent=" .. countSent("ke_offroute"))
  M._offRouteSince = os.clock() - 4
  vehicle = makeFairVehicle(60, 120, 0, 0, 1)
  M.onUpdate(0.5)
  report("offroute_warns_after_3s", M._offRouteWarned == true,
    "warned=" .. tostring(M._offRouteWarned))
  vehicle = makeFairVehicle(60, 200, 0, 0, 1)
  M.onUpdate(0.5)
  local offMsg = nil
  for _, item in ipairs(sent) do
    if item.name == "ke_offroute" then offMsg = item end
  end
  local offAdv, offDist = nil, nil
  if offMsg then offAdv, offDist = tostring(offMsg.data):match("^(%d+)|(%d+)$") end
  report("offroute_reports_after_100",
    countSent("ke_offroute") == 1 and M._offRouteReported == true
      and offAdv ~= nil and tonumber(offAdv) > 100 and tonumber(offDist) >= 35,
    "sent=" .. countSent("ke_offroute") .. " data=" .. tostring(offMsg and offMsg.data))
  vehicle = makeFairVehicle(60, 250, 0, 0, 1)
  M.onUpdate(0.5)
  report("offroute_reports_once", countSent("ke_offroute") == 1,
    "sent=" .. countSent("ke_offroute"))
  vehicle = makeFairVehicle(0, 250, 0, 0, 1)
  M.onUpdate(0.5)
  report("offroute_resets_on_return",
    M._offRouteSince == nil and M._offRouteReported == nil and M._offRouteWarned == nil,
    "since=" .. tostring(M._offRouteSince) .. " reported=" .. tostring(M._offRouteReported))
  M.ke_fairness_config("off|10|3|penalty|20|3")
  local beforeOff = countSent("ke_offroute")
  vehicle = makeFairVehicle(60, 250, 0, 0, 1)
  M.onUpdate(0.5)
  vehicle = makeFairVehicle(60, 450, 0, 0, 1)
  M.onUpdate(0.5)
  report("offroute_not_reported_when_cut_off",
    countSent("ke_offroute") == beforeOff and M._offRouteReported == nil
      and M._offRouteSince == nil,
    "sent=" .. countSent("ke_offroute") .. " reported=" .. tostring(M._offRouteReported)
      .. " since=" .. tostring(M._offRouteSince))
  M.ke_stop("")
  report("offroute_reset_on_stop",
    M._offRouteSince == nil and M._offRouteReported == nil and M._offRouteWarned == nil,
    "since=" .. tostring(M._offRouteSince))
  M.ke_fairness_config("penalty|10|3|penalty|20|3")

  -- Driving back toward the track while off-route is not a shortcut.
  local prepReturn = prepareFairnessRace()
  if prepReturn then
    M.ke_countdown("GO")
    M.onUpdate(0.05)
    sent = {}
    M._clearOffRoute()
    vehicle = makeFairVehicle(80, 10, 0, 0, 1)
    M.onUpdate(0.5)
    vehicle = makeFairVehicle(70, 60, 0, 0, 1)
    M.onUpdate(0.5)
    vehicle = makeFairVehicle(60, 130, 0, 0, 1)
    M.onUpdate(0.5)
    vehicle = makeFairVehicle(50, 220, 0, 0, 1)
    M.onUpdate(0.5)
    report("offroute_returning_not_reported",
      countSent("ke_offroute") == 0 and M._offRouteReported == false,
      "sent=" .. countSent("ke_offroute") .. " reported=" .. tostring(M._offRouteReported))

    vehicle = makeFairVehicle(0, 220, 0, 0, 1)
    M.onUpdate(0.5)
    M._clearOffRoute()
    sent = {}
    vehicle = makeFairVehicle(80, 10, 0, 0, 1)
    M.onUpdate(0.5)
    vehicle = makeFairVehicle(85, 80, 0, 0, 1)
    M.onUpdate(0.5)
    vehicle = makeFairVehicle(90, 160, 0, 0, 1)
    M.onUpdate(0.5)
    report("offroute_moving_away_still_reported",
      countSent("ke_offroute") == 1 and M._offRouteReported == true,
      "sent=" .. countSent("ke_offroute") .. " reported=" .. tostring(M._offRouteReported))
    M.ke_stop("")
  end
end
_G.core_groundMarkers = nil

-- A looping route: the outbound and return legs run 20 m apart. On the way out
-- the return leg is spatially closer, but progress must stay on the current leg
-- instead of jumping hundreds of metres ahead (the server treats such a drop in
-- remaining distance as a route-jump cut).
_G.core_groundMarkers = {
  routePlanner = {
    setRouteParams = function() end,
    setupPathMulti = function(self, points)
      local path = {}
      for i = 0, 20 do path[#path + 1] = { pos = vec(0, i * 20, 0) } end
      for i = 0, 20 do path[#path + 1] = { pos = vec(20, 400 - i * 20, 0) } end
      self.path = path
    end,
  },
}
local savedOverlapCheck = M._routeSelfOverlapIssue
M._routeSelfOverlapIssue = function() return nil end
local prepLoop = prepareFairnessRace()
M._routeSelfOverlapIssue = savedOverlapCheck
if prepLoop then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  vehicle = makeFairVehicle(0, 10, 0, 0, 1)
  M.onUpdate(0.5)
  sent = {}
  vehicle = makeFairVehicle(14, 30, 0, 0, 1)
  M.onUpdate(0.5)
  local loopRemain = nil
  for _, item in ipairs(sent) do
    if item.name == "ke_pos_update" then loopRemain = tonumber(item.data) end
  end
  report("route_progress_stays_on_current_leg_when_route_overlaps",
    loopRemain ~= nil and loopRemain > 500,
    "remaining=" .. tostring(loopRemain))
  M.ke_stop("")
end
_G.core_groundMarkers = nil

-- ---------------------------------------------------------------------------
-- Stuck recovery: server-mediated request, cooldown, denied replies and
-- target selection that never moves ahead of the current route segment.
-- ---------------------------------------------------------------------------
M.ui.lang = nil
M.ui.serverLang = nil
local toasts = {}
_G.ui_toast = function(msg, title, kind, opts)
  toasts[#toasts + 1] = { msg = tostring(msg), title = tostring(title), kind = tostring(kind) }
end
local function lastToastMsg()
  local item = toasts[#toasts]
  return item and item.msg or ""
end

local lastSafeTeleport = nil
local lastQuatDir = nil
_G.spawn = {
  safeTeleport = function(v, targetPos, rot, a, b, c, d, resetFlag)
    lastSafeTeleport = { veh = v, pos = targetPos, rot = rot, reset = resetFlag }
    return true
  end,
}
_G.quatFromDir = function(dir, up)
  lastQuatDir = dir
  return { x = 0, y = 0, z = 0, w = 1 }
end

local function prepareRecoverRace(cpFlag)
  reset()
  vehicle = makeFairVehicle(0, 0, 0, 0, 1)
  extensions = {
    core_nodegrabberGamepad = { state = { active = false, mouseActive = false, grabbing = false, vehId = 4242 } },
  }
  for i = 0, 20 do
    addNode(i + 1, 0, i * 50, 0)
  end
  for i = 1, 20 do
    link(i, i + 1, 1.0)
    link(i + 1, i, 1.0)
  end
  sent = {}
  local ok, err = pcall(M.ke_prepare,
    "covet|base|1|Covet|0|1000|0|15|0|race|1|0|0|0|0|1|0|1|off|off|0|" .. tostring(cpFlag)
      .. "|disq|10|1|3")
  return ok, err
end

report("recover_handlers_registered",
  countHandlers("ke_recover_ok") == 1 and countHandlers("ke_recover_denied") == 1,
  countHandlers("ke_recover_ok") .. "/" .. countHandlers("ke_recover_denied"))

-- Outside a race the request is not sent and the player gets a clear toast.
reset()
vehicle = nil
M._recoverReadyAt = nil
M._recoverReqAt = nil
M._recoverUntil = nil
toasts = {}
sent = {}
local outOk = M.recoverVehicle()
report("recover_not_outside_race",
  outOk == false and countSent("ke_recover_req") == 0
    and lastToastMsg() == "Recovery is available only during a race.",
  "ok=" .. tostring(outOk) .. " sent=" .. countSent("ke_recover_req") .. " toast=" .. lastToastMsg())

-- Request in an active race, then anti-spam within 0.5 s.
local reqPrep = prepareRecoverRace(0)
if reqPrep then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  toasts = {}
  sent = {}
  local reqOk = M.recoverVehicle()
  local reqItem = sent[#sent]
  report("recover_request_in_race",
    reqOk == true and countSent("ke_recover_req") == 1 and reqItem and reqItem.data == "",
    "ok=" .. tostring(reqOk) .. " sent=" .. countSent("ke_recover_req")
      .. " data=" .. tostring(reqItem and reqItem.data))
  local spamOk = M.recoverVehicle()
  report("recover_antispam_blocks",
    spamOk == false and countSent("ke_recover_req") == 1,
    "ok=" .. tostring(spamOk) .. " sent=" .. countSent("ke_recover_req"))
end

-- Route candidate: only segments up to M._routeIdx are scanned. The car sits
-- near segment 5, but with M._routeIdx = 4 the target must stay on segment 4
-- (x = 0), never on the future part of the route (x = 50).
local routePoints = {
  { 0, 0, 0 }, { 0, 100, 0 }, { 0, 200, 0 },
  { 0, 300, 0 }, { 200, 300, 0 }, { 200, 400, 0 },
}
_G.core_groundMarkers = {
  setPath = function() end,
  routePlanner = {
    setRouteParams = function() end,
    setupPathMulti = function(self, points)
      local path = {}
      for _, p in ipairs(routePoints) do
        path[#path + 1] = { pos = vec(p[1], p[2], p[3]) }
      end
      self.path = path
    end,
  },
}
local routePrep = prepareRecoverRace(0)
if routePrep then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  M._routeIdx = 4
  vehicle = makeFairVehicle(50, 350, 0, 0, 1)
  sent = {}
  toasts = {}
  lastSafeTeleport = nil
  lastQuatDir = nil
  M.ke_recover_ok("")
  local tp = lastSafeTeleport
  report("recover_ok_route_candidate_not_ahead",
    tp ~= nil and math.abs(tp.pos.x) < 0.01 and tp.pos.y <= 295 and tp.pos.y >= 280
      and math.abs(tp.pos.z) < 0.01,
    tp and string.format("%.1f,%.1f,%.1f", tp.pos.x, tp.pos.y, tp.pos.z) or "no teleport")
  report("recover_ok_route_direction",
    lastQuatDir ~= nil and math.abs(lastQuatDir.x) < 0.01 and math.abs(lastQuatDir.y - 1) < 0.01,
    lastQuatDir and string.format("%.2f,%.2f", lastQuatDir.x, lastQuatDir.y) or "no dir")
  report("recover_ok_no_damage_reset", tp ~= nil and tp.reset == false,
    tp and tostring(tp.reset) or "no teleport")
  report("recover_ok_sets_cooldown",
    (M._recoverReadyAt or 0) > os.clock() and (M._recoverReadyAt or 0) <= os.clock() + 5.5
      and (M._recoverUntil or 0) > os.clock(),
    "readyAt=" .. tostring(M._recoverReadyAt) .. " until=" .. tostring(M._recoverUntil))
  toasts = {}
  sent = {}
  lastSafeTeleport = nil
  local blocked = M.recoverVehicle()
  report("recover_cooldown_blocks",
    blocked == false and countSent("ke_recover_req") == 0
      and lastToastMsg():find("Recovery is available", 1, true) ~= nil,
    "ok=" .. tostring(blocked) .. " sent=" .. countSent("ke_recover_req") .. " toast=" .. lastToastMsg())
end
_G.core_groundMarkers = nil

-- No route: the anchor is the start position (no checkpoint passed yet).
local startPrep = prepareRecoverRace(0)
if startPrep then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  vehicle = makeFairVehicle(200, 500, 0, 0, 1)
  lastSafeTeleport = nil
  lastQuatDir = nil
  M.ke_recover_ok("")
  local tp = lastSafeTeleport
  report("recover_ok_uses_start_without_route",
    tp ~= nil and math.abs(tp.pos.x) < 0.01 and math.abs(tp.pos.y) < 0.01
      and math.abs(tp.pos.z) < 0.01,
    tp and string.format("%.1f,%.1f,%.1f", tp.pos.x, tp.pos.y, tp.pos.z) or "no teleport")
end

-- Checkpoint race without a route: after passing CP1 the anchor is that
-- checkpoint instead of the start line.
local cpPrep = prepareRecoverRace(1)
if cpPrep then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  local cpSeen = false
  for y = 0, 950, 20 do
    vehicle = makeFairVehicle(0, y, 0, 0, 1)
    M.onUpdate(0.05)
    for _, item in ipairs(sent) do
      if item.name == "ke_cp" then cpSeen = true end
    end
    if cpSeen then break end
  end
  vehicle = makeFairVehicle(150, 400, 0, 0, 1)
  lastSafeTeleport = nil
  lastQuatDir = nil
  M.ke_recover_ok("")
  local tp = lastSafeTeleport
  local cp1Y = (M._cpMeta and M._cpMeta[1] and M._cpMeta[1].pos.y) or 200
  report("recover_ok_uses_last_checkpoint",
    cpSeen and tp ~= nil and math.abs(tp.pos.x) < 0.01
      and math.abs(tp.pos.y - cp1Y) < 1 and math.abs(tp.pos.z) < 0.01,
    "cpSeen=" .. tostring(cpSeen) .. " cp1Y=" .. tostring(cp1Y) .. " "
      .. (tp and string.format("%.1f,%.1f,%.1f", tp.pos.x, tp.pos.y, tp.pos.z) or "no teleport"))
end

-- Denied replies: localized toasts, no teleport, no request.
local denyPrep = prepareRecoverRace(0)
if denyPrep then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  toasts = {}
  sent = {}
  lastSafeTeleport = nil
  M.ke_recover_denied("cooldown")
  local cdMsg = lastToastMsg()
  M.ke_recover_denied("not_racing")
  local nrMsg = lastToastMsg()
  M.ke_recover_denied("unavailable")
  local unMsg = lastToastMsg()
  report("recover_denied_toasts",
    cdMsg == "Recovery is on cooldown."
      and nrMsg == "Recovery is not available right now."
      and unMsg == "Recovery is not available right now.",
    cdMsg .. " | " .. nrMsg .. " | " .. unMsg)
  report("recover_denied_no_teleport",
    lastSafeTeleport == nil and countSent("ke_recover_req") == 0,
    "teleport=" .. tostring(lastSafeTeleport) .. " sent=" .. countSent("ke_recover_req"))
end

-- ke_recover_ok is ignored after disqualification and after the local finish.
local disqPrep = prepareRecoverRace(0)
if disqPrep then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  M.ke_disq("test")
  lastSafeTeleport = nil
  M.ke_recover_ok("")
  report("recover_ok_ignored_after_disq", lastSafeTeleport == nil,
    tostring(lastSafeTeleport))
end

local finishPrep = prepareRecoverRace(0)
if finishPrep then
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  vehicle = makeFairVehicle(0, 1000, 0, 0, 1)
  M.onUpdate(0.05)
  lastSafeTeleport = nil
  M.ke_recover_ok("")
  report("recover_ok_ignored_after_finish", lastSafeTeleport == nil,
    tostring(lastSafeTeleport))
end

-- ---------------------------------------------------------------------------
-- Picker request token seq=N: echo only when present, legacy stays identical;
-- finish/start avoid tails survive both `;seq=N` and `|seq=N`; drag/duel
-- accept "seq=N"; repeated requests are never dropped.
-- ---------------------------------------------------------------------------
do
  local function buildPickStraight()
    for i = 0, 44 do
      addNode(i + 1, i * 25, 0, 10)
    end
    for i = 1, 44 do
      link(i, i + 1, 1.0)
      link(i + 1, i, 1.0)
    end
  end

  -- Legacy payloads without seq stay byte-identical and NONE is exactly NONE.
  reset()
  M.ke_race_format("sprint")
  vehicle = makeVehicle(100, 200, 300, 0, 1)
  ok, err = pickFinish("auto|700|3200")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_legacy_finish_payload_unchanged",
    ok and pos and pos.data ~= "NONE" and #parts == 4
      and tonumber(parts[1]) == 100 and tonumber(parts[2]) == 200,
    tostring(err) .. " data=" .. tostring(pos and pos.data))

  reset()
  vehicle = makeVehicle(10, 10, 10, 0, 1)
  ok, err = pickStart("0|1000|0|1000|4000")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_legacy_start_payload_unchanged",
    ok and pos and pos.data ~= "NONE" and #parts == 7,
    tostring(err) .. " data=" .. tostring(pos and pos.data))

  reset()
  sent = {}
  pcall(M.ke_pick_drag, "")
  local legacyDragNone = lastSent()
  sent = {}
  pcall(M.ke_duel_pick_route, "")
  local legacyDuelNone = lastSent()
  reset()
  ok, err = pickFinish("auto|700|3200")
  pos = lastSent()
  local legacyFinishNone = pos and pos.data
  ok, err = pickStart("0|0|0|1000|4000")
  pos = lastSent()
  local legacyStartNone = pos and pos.data
  report("seq_legacy_none_exactly_unchanged",
    legacyDragNone and legacyDragNone.name == "ke_send_drag" and legacyDragNone.data == "NONE"
      and legacyDuelNone and legacyDuelNone.name == "ke_duel_finish" and legacyDuelNone.data == "NONE"
      and legacyFinishNone == "NONE" and legacyStartNone == "NONE",
    tostring(legacyDragNone and legacyDragNone.data) .. "/"
      .. tostring(legacyDuelNone and legacyDuelNone.data) .. "/"
      .. tostring(legacyFinishNone) .. "/" .. tostring(legacyStartNone))

  -- Finish with seq and no surface: explicit empty 5th field, seq is 6th.
  reset()
  M.ke_race_format("sprint")
  vehicle = makeVehicle(100, 200, 300, 0, 1)
  ok, err = pickFinish("auto|700|3200|seq=5")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_finish_echo_empty_surface",
    ok and pos and pos.name == "ke_send_pos" and pos.data ~= "NONE"
      and #parts == 5 + 1 and parts[5] == "" and parts[6] == "seq=5"
      and tonumber(parts[1]) == 100 and tonumber(parts[2]) == 200,
    tostring(err) .. " data=" .. tostring(pos and pos.data))

  -- A later legacy request must not inherit the previous request's seq.
  ok, err = pickFinish("auto|700|3200")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_not_reused_after_legacy_request",
    ok and pos and #parts == 4 and tostring(pos.data):find("seq=", 1, true) == nil,
    pos and pos.data)

  -- Finish with surface: surface stays 5th, seq is 6th.
  reset()
  M.ke_race_format("sprint")
  vehicle = makeVehicle(0, 0, 0, 0, 1)
  for i = 0, 14 do
    addNode(1 + i, 0, 800 + i * 100, 0)
  end
  for i = 1, 14 do
    link(i, i + 1, 1.0)
    link(i + 1, i, 1.0)
  end
  ok, err = pickFinish("rally_asphalt|700|3200|seq=5")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_finish_echo_surface",
    ok and pos and pos.name == "ke_send_pos" and #parts == 6
      and parts[5] == "asphalt" and parts[6] == "seq=5",
    tostring(err) .. " data=" .. tostring(pos and pos.data))

  -- NONE is echoed with the seq suffix.
  reset()
  ok, err = pickFinish("auto|700|3200|seq=5")
  pos = lastSent()
  report("seq_finish_none_echo",
    ok and pos and pos.name == "ke_send_pos" and pos.data == "NONE|seq=5",
    pos and pos.data)
  ok, err = pickStart("0|0|0|1000|4000|seq=9")
  pos = lastSent()
  report("seq_start_none_echo",
    ok and pos and pos.name == "ke_send_start" and pos.data == "NONE|seq=9",
    pos and pos.data)

  -- Finish avoid tail plus ;seq=N keeps the avoid point and skips that road.
  reset()
  M.ke_race_format("sprint")
  vehicle = makeVehicle(0, 0, 0, 0, 1)
  buildTwoStraightRoads(0, 800, { 900, 1000, 1100 })
  ok, err = pickFinish("auto|700|3200|avoid=0:1000;seq=5")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_finish_avoid_semicolon_kept",
    ok and pos and #parts == 6 and parts[6] == "seq=5" and parts[5] == ""
      and tonumber(parts[1]) == 800 and tonumber(parts[2]) == 1000,
    tostring(err) .. " data=" .. tostring(pos and pos.data))

  -- Finish avoid tail plus |seq=N last field keeps the avoid point too.
  ok, err = pickFinish("auto|700|3200|avoid=0:1000|seq=6")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_finish_avoid_pipe_kept",
    ok and pos and #parts == 6 and parts[6] == "seq=6" and parts[5] == ""
      and tonumber(parts[1]) == 800 and tonumber(parts[2]) == 1000,
    tostring(err) .. " data=" .. tostring(pos and pos.data))

  -- Start avoid tail and seq echo (8th field), both tail forms.
  reset()
  M.ke_race_format("sprint")
  buildTwoStraightRoads(1000, 2000, { 0, 100, 200 })
  ok, err = pickStart("0|0|100|1000|4000|avoid=1000:100;seq=7")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_start_avoid_semicolon_kept",
    ok and pos and pos.name == "ke_send_start" and #parts == 8
      and parts[8] == "seq=7" and tonumber(parts[1]) == 2000 and tonumber(parts[2]) == 100,
    tostring(err) .. " data=" .. tostring(pos and pos.data))

  ok, err = pickStart("0|0|100|1000|4000|avoid=1000:100|seq=8")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_start_avoid_pipe_kept",
    ok and pos and #parts == 8 and parts[8] == "seq=8"
      and tonumber(parts[1]) == 2000 and tonumber(parts[2]) == 100,
    tostring(err) .. " data=" .. tostring(pos and pos.data))

  -- Drag: legacy 10 fields, seq echo as 11th field.
  reset()
  buildPickStraight()
  sent = {}
  pcall(M.ke_pick_drag, "")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_legacy_drag_ten_fields",
    pos and pos.name == "ke_send_drag" and pos.data ~= "NONE" and #parts == 10,
    pos and pos.data)

  sent = {}
  pcall(M.ke_pick_drag, "seq=5")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_drag_echo_11th_field",
    pos and pos.name == "ke_send_drag" and pos.data ~= "NONE" and #parts == 11
      and parts[11] == "seq=5" and tonumber(parts[9]) ~= nil
      and (parts[10] == "A" or parts[10] == "B"),
    pos and pos.data)

  sent = {}
  pcall(M.ke_pick_drag, "seq=5")
  pcall(M.ke_pick_drag, "seq=5")
  local dragReplies = {}
  for _, item in ipairs(sent) do
    if item.name == "ke_send_drag" then dragReplies[#dragReplies + 1] = item.data end
  end
  report("seq_drag_repeat_same_seq_answers_twice",
    #dragReplies == 2
      and split(dragReplies[1])[11] == "seq=5"
      and split(dragReplies[2])[11] == "seq=5",
    table.concat(dragReplies, " / "))

  -- Drag NONE with seq.
  reset()
  sent = {}
  pcall(M.ke_pick_drag, "seq=9")
  pos = lastSent()
  report("seq_drag_none_echo",
    pos and pos.name == "ke_send_drag" and pos.data == "NONE|seq=9",
    pos and pos.data)

  -- Duel: legacy 10 fields, seq echo as 11th field; stale/lower seq answered.
  reset()
  buildPickStraight()
  sent = {}
  pcall(M.ke_duel_pick_route, "")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_legacy_duel_ten_fields",
    pos and pos.name == "ke_duel_finish" and pos.data ~= "NONE" and #parts == 10
      and (parts[10] == "A" or parts[10] == "B"),
    pos and pos.data)

  sent = {}
  pcall(M.ke_duel_pick_route, "seq=7")
  pos = lastSent()
  parts = split(pos and pos.data)
  report("seq_duel_echo_11th_field",
    pos and pos.name == "ke_duel_finish" and pos.data ~= "NONE" and #parts == 11
      and parts[11] == "seq=7" and (parts[10] == "A" or parts[10] == "B"),
    pos and pos.data)

  sent = {}
  pcall(M.ke_duel_pick_route, "seq=7")
  pcall(M.ke_duel_pick_route, "seq=3")
  local duelReplies = {}
  for _, item in ipairs(sent) do
    if item.name == "ke_duel_finish" then duelReplies[#duelReplies + 1] = item.data end
  end
  report("seq_duel_repeat_and_lower_seq_answered",
    #duelReplies == 2
      and split(duelReplies[1])[11] == "seq=7"
      and split(duelReplies[2])[11] == "seq=3",
    table.concat(duelReplies, " / "))

  reset()
  sent = {}
  pcall(M.ke_duel_pick_route, "seq=8")
  pos = lastSent()
  report("seq_duel_none_echo",
    pos and pos.name == "ke_duel_finish" and pos.data == "NONE|seq=8",
    pos and pos.data)
end

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
