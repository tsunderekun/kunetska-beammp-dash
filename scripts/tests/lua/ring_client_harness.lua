-- Loads the real client extension with a mock BeamNG environment and exercises
-- the ring format: closed loop from the road graph, checkpoints, lap counting
-- through ke_lap, local checkpoint reset and monotonic distance across laps.
-- Run from the repository root:
--   dofile("scripts/tests/lua/ring_client_harness.lua")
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
local messages = {}
_G.ui_message = function(txt, ttl, category, kind)
  messages[#messages + 1] = tostring(txt)
end
local ringLapEvents = {}
local guiEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    guiEvents[#guiEvents + 1] = { name = tostring(name), payload = payload }
    if name == "KunetskaRingLap" then
      ringLapEvents[#ringLapEvents + 1] = payload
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

local function makeVehicle(x, y, z, vx, vy, vz)
  return {
    getPosition = function() return vec(x, y, z) end,
    getDirectionVector = function() return vec(0, 1, 0) end,
    getVelocity = function() return vec(vx or 0, vy or 0, vz or 0) end,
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

local lastSafeTeleport = nil
_G.spawn = {
  safeTeleport = function(v, targetPos, rot, a, b, c, d, resetFlag)
    lastSafeTeleport = { veh = v, pos = targetPos, rot = rot, reset = resetFlag }
    return true
  end,
}

_G.core_groundMarkers = {
  setPath = function() end,
  routePlanner = {
    setRouteParams = function() end,
    setupPathMulti = function(self, points) self.path = {} end,
  },
}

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

local function buildSquareMap()
  mapData.nodes = {}
  -- 200 x 200 m loop with 100 m road edges (edges over 150 m are rejected as
  -- too coarse to follow a bend).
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

local function prepareRing(laps, fx, fy, fz)
  local fields = {
    "covet", "base", "1", "Covet",
    string.format("%.2f", fx or 0), string.format("%.2f", fy or 0), string.format("%.2f", fz or 0), "15",
    "0", "race", "1",
    string.format("%.2f", fx or 0), string.format("%.2f", fy or 0), string.format("%.2f", fz or 0), "0", "1",
    "0", "1", "off", "off", "0", "1", "disq", "10", "1",
  }
  if laps ~= nil then fields[#fields + 1] = tostring(laps) end
  M.ke_race_format("ring")
  sent = {}
  toasts = {}
  messages = {}
  lastSafeTeleport = nil
  vehicle = makeVehicle(fx or 0, fy or 0, fz or 0, 0, 0, 0)
  local ok, err = pcall(M.ke_prepare, table.concat(fields, "|"))
  return ok, err
end

local function driveSegment(x0, y0, x1, y1, step)
  local dx, dy = x1 - x0, y1 - y0
  local dist = math.sqrt(dx * dx + dy * dy)
  local n = math.max(1, math.ceil(dist / step))
  for i = 1, n do
    local t = i / n
    vehicle = makeVehicle(x0 + dx * t, y0 + dy * t, 0, 0, 0, 0)
    M.onUpdate(0.05)
  end
end

local function driveLoop(route, step)
  for i = 2, #route do
    local a, b = route[i - 1].pos, route[i].pos
    driveSegment(a.x, a.y, b.x, b.y, step)
  end
end

-- 1. Closed loop route from a square road graph, checkpoints around it.
buildSquareMap()
local ringRoute, ringLen = M._buildRingRoute(vec(0, 0, 0))
local closedOk = ringRoute ~= nil and #ringRoute >= 4
  and ringRoute[1].pos:distance(ringRoute[#ringRoute].pos) < 0.5
  and ringRoute[1].pos:distance(vec(0, 0, 0)) < 110
  and math.abs((ringLen or 0) - 800) < 5
report("ring_route_closed_square", closedOk,
  string.format("len=%s pts=%s first=%.1f,%.1f", tostring(ringLen), tostring(ringRoute and #ringRoute),
    ringRoute and ringRoute[1].pos.x or -1, ringRoute and ringRoute[1].pos.y or -1))
local hasOutAndBack = false
if ringRoute then
  -- A real circuit visits the far corners; an out-and-back only repeats one line.
  local distinct = {}
  for _, node in ipairs(ringRoute) do
    local key = string.format("%.0f|%.0f", node.pos.x, node.pos.y)
    distinct[key] = true
  end
  local n = 0
  for _ in pairs(distinct) do n = n + 1 end
  hasOutAndBack = n < 4
end
report("ring_route_is_circuit_not_out_and_back", not hasOutAndBack)

local prepOk, prepErr = prepareRing(3)
report("ring_prepare_active", prepOk and M._ringActive == true and M._ringLaps == 3,
  tostring(prepErr) .. " active=" .. tostring(M._ringActive) .. " laps=" .. tostring(M._ringLaps))
local cpTotals = sentData("ke_cp_total")
local cpTotal = tonumber(cpTotals[#cpTotals] or "")
report("ring_checkpoints_generated", cpTotal ~= nil and cpTotal >= 3 and cpTotal <= 6,
  tostring(cpTotals[#cpTotals]))

-- 2. Crossing the start/finish line without checkpoints must not count a lap.
M.ke_countdown("GO")
sent = {}
for _ = 1, 6 do
  vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
  M.onUpdate(0.05)
end
report("ring_no_lap_without_checkpoints",
  countSent("ke_lap") == 0 and countSent("ke_arrived") == 0 and countSent("ke_cut") == 0
    and (M._ringLap or 1) == 1,
  string.format("lap=%s ke_lap=%d arrived=%d cut=%d", tostring(M._ringLap),
    countSent("ke_lap"), countSent("ke_arrived"), countSent("ke_cut")))

-- 3. Drive three laps around the loop: one ke_lap per lap, CP reset between
-- laps, final lap finishes locally without ke_arrived, distance monotonic.
local routeForDrive = M._buildRingRoute(vec(0, 0, 0))
sent = {}
toasts = {}
messages = {}
driveLoop(routeForDrive, 4)
local lapAfter1 = countSent("ke_lap")
local lap1Payload = sentData("ke_lap")[#sentData("ke_lap")]
local cpAfter1 = countSent("ke_cp")
report("ring_lap_one_sent",
  lapAfter1 == 1 and lap1Payload == "1|3" and cpAfter1 == cpTotal
    and M._ringLap == 2 and M._ringActive == true and countSent("ke_arrived") == 0,
  string.format("ke_lap=%d payload=%s cp=%d/%s lap=%s active=%s",
    lapAfter1, tostring(lap1Payload), cpAfter1, tostring(cpTotal),
    tostring(M._ringLap), tostring(M._ringActive)))

sent = {}
driveLoop(routeForDrive, 4)
local lapAfter2 = countSent("ke_lap")
local lap2Payload = sentData("ke_lap")[#sentData("ke_lap")]
report("ring_lap_two_sent",
  lapAfter2 == 1 and lap2Payload == "2|3" and countSent("ke_cp") == cpTotal
    and M._ringLap == 3 and M._ringActive == true and countSent("ke_arrived") == 0,
  string.format("ke_lap=%d payload=%s cp=%d lap=%s active=%s",
    lapAfter2, tostring(lap2Payload), countSent("ke_cp"), tostring(M._ringLap), tostring(M._ringActive)))

sent = {}
messages = {}
driveLoop(routeForDrive, 4)
local lap3Payload = sentData("ke_lap")[#sentData("ke_lap")]
local finishedToast = false
for _, m in ipairs(messages) do
  if m:find("ФИНИШ", 1, true) or m:find("FINISH", 1, true) then finishedToast = true end
end
report("ring_final_lap_finishes_locally",
  countSent("ke_lap") == 1 and lap3Payload == "3|3"
    and countSent("ke_arrived") == 0 and finishedToast and M._ringActive == false,
  string.format("ke_lap=%d payload=%s arrived=%d toast=%s active=%s",
    countSent("ke_lap"), tostring(lap3Payload), countSent("ke_arrived"),
    tostring(finishedToast), tostring(M._ringActive)))

-- 4. Distance across laps is monotonic and continuous at the lap boundary.
local function monotonicCheck()
  buildSquareMap()
  prepareRing(3)
  M.ke_countdown("GO")
  sent = {}
  local route = M._buildRingRoute(vec(0, 0, 0))
  for _ = 1, 3 do driveLoop(route, 4) end
  local values = {}
  for _, d in ipairs(sentData("ke_pos_update")) do
    values[#values + 1] = tonumber(d) or 0
  end
  if #values < 10 then return false, "too few samples: " .. tostring(#values) end
  local maxJump = 0
  local wentUp = 0
  for i = 2, #values do
    local diff = values[i - 1] - values[i]
    if diff < -0.5 then wentUp = wentUp + 1 end
    if math.abs(diff) > maxJump then maxJump = math.abs(diff) end
  end
  local ok = wentUp == 0 and maxJump <= 80 and values[1] > values[#values] + 1500
  return ok, string.format("n=%d first=%.1f last=%.1f maxJump=%.1f wentUp=%d",
    #values, values[1], values[#values], maxJump, wentUp)
end
local monoOk, monoDetail = monotonicCheck()
report("ring_distance_monotonic_across_laps", monoOk, monoDetail)

do
  -- Compact circuit: the grid sits behind the finish line on the closing
  -- segment, and the parallel sides are only 100 m apart. Route matching must
  -- start at distance 0 (not latch onto the end of the loop), otherwise the
  -- first checkpoints get rejected by the route-progress window.
  mapData.nodes = {}
  local pts = {}
  for x = 0, 100, 25 do pts[#pts + 1] = { x, 0 } end
  for y = 25, 300, 25 do pts[#pts + 1] = { 100, y } end
  for x = 75, 0, -25 do pts[#pts + 1] = { x, 300 } end
  for y = 275, 25, -25 do pts[#pts + 1] = { 0, y } end
  for i, p in ipairs(pts) do addNode(i, p[1], p[2], 0) end
  for i = 1, #pts do
    local j = (i % #pts) + 1
    link(i, j, 1.0)
    link(j, i, 1.0)
  end
  local cpOk, cpErr = prepareRing(2, 50, 0, 0)
  local route = M._racePath and M._racePath.route or nil
  local startPos = route and route[1] and route[1].pos or nil
  local nextPos = route and route[2] and route[2].pos or nil
  local dir = nil
  if startPos and nextPos then
    dir = vec(nextPos.x - startPos.x, nextPos.y - startPos.y, 0)
    if dir:length() > 0.01 then dir:normalize() end
  end
  local gridPos = nil
  if startPos and dir then
    local lateral, back = M._gridSlot(0, M._racePath.grid or {})
    gridPos = M._gridPoint(startPos, dir, lateral, back)
  end
  sent = {}
  toasts = {}
  messages = {}
  M.ke_countdown("GO")
  local gridFramesOk = gridPos ~= nil
  if gridPos then
    for _ = 1, 12 do
      vehicle = makeVehicle(gridPos.x, gridPos.y, gridPos.z, 0, 0, 0)
      M.onUpdate(0.05)
    end
  end
  local driveOk = route ~= nil
  if route then driveLoop(route, 4) end
  local cpSent = countSent("ke_cp")
  local lapSent = countSent("ke_lap")
  report("ring_compact_loop_checkpoints_from_grid",
    cpOk and gridFramesOk and driveOk and cpTotal ~= nil and cpSent == cpTotal and lapSent == 1,
    tostring(cpErr) .. string.format(" grid=%s cp=%d/%s lap=%d", tostring(gridFramesOk), cpSent,
      tostring(cpTotal), lapSent))
end

do
  -- A ring checkpoint must tolerate progress samples lagging by more than
  -- 60 m at speed; the radius+direction gate still prevents wrong-branch hits.
  buildSquareMap()
  prepareRing(2)
  local meta1 = M._cpMeta and M._cpMeta[1]
  local hit = meta1 and M._checkpointHit(1, meta1.pos, meta1.routeDist - 100) or false
  report("ring_checkpoint_accepts_lagged_progress", hit == true,
    "hit=" .. tostring(hit) .. " meta=" .. tostring(meta1 ~= nil))
  M.ke_stop("")
end

-- 5. ring_laps parsing from parts[26]: valid 3/5, clamp 2..5.
prepareRing(3)
local defaultLaps = M._ringLaps
prepareRing(5)
local fiveLaps = M._ringLaps
prepareRing(9)
local clampHigh = M._ringLaps
prepareRing(1)
local clampLow = M._ringLaps
report("ring_laps_payload_parse",
  defaultLaps == 3 and fiveLaps == 5 and clampHigh == 5 and clampLow == 2,
  string.format("default=%s five=%s high=%s low=%s", tostring(defaultLaps),
    tostring(fiveLaps), tostring(clampHigh), tostring(clampLow)))

-- 6. Server ke_lap broadcast handler forwards to the HUD without errors.
ringLapEvents = {}
local handlerOk, handlerErr = pcall(M.ke_lap, "3|2|5|61.25|59.90")
local ev = ringLapEvents[1]
report("ring_server_lap_event",
  handlerOk and ev ~= nil and ev.pid == 3 and ev.laps_done == 2
    and ev.laps_total == 5 and math.abs(ev.lap_time - 61.25) < 0.01,
  tostring(handlerErr) .. " ev=" .. tostring(ev and (ev.pid .. "|" .. ev.laps_done .. "|" .. ev.laps_total)))

-- 7. Ordinary formats stay on the classic finish path.
M.ke_race_format("sprint")
M.ke_prepare("covet|base|1|Covet|0|0|0|15|0|race|1|0|0|0|0|1|0|1|off|off|0|1|disq|10|1|3")
report("ring_ordinary_format_not_active", M._ringActive == false,
  tostring(M._ringActive))
M.ke_stop("")

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(logs, "\n")
