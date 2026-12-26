-- Client route-builder rules: simple ring loops, finish plane, grid layout,
-- checkpoint windows/triggers/penalties, strict drag tiers/runoff/fallback,
-- sprint minimum length and rally stage validation.
-- Run from the repository root:
--   dofile("scripts/tests/lua/route_builder_client_harness.lua")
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
local lastQuatDir = nil
_G.quatFromDir = function(dir, up)
  lastQuatDir = dir
  return { x = 0, y = 0, z = 0, w = 1 }
end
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
local guiEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    guiEvents[#guiEvents + 1] = { name = tostring(name), payload = payload }
  end,
}

local vehicle = nil
_G.be = { getPlayerVehicle = function() return vehicle end }
_G.getCameraTransform = function() return nil end
_G.extensions = {}
_G.scenetree = {
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
}

local mapData = { nodes = {} }
_G.map = { getMap = function() return mapData end }

local lastSafeTeleport = nil
_G.spawn = {
  safeTeleport = function(v, targetPos, rot, a, b, c, d, resetFlag)
    lastSafeTeleport = { veh = v, pos = targetPos, rot = rot, reset = resetFlag }
    return true
  end,
}
local forcedRoute = nil
_G.core_groundMarkers = {
  setPath = function() end,
  routePlanner = {
    setRouteParams = function() end,
    setupPathMulti = function(self, points)
      local path = {}
      if forcedRoute then
        for _, p in ipairs(forcedRoute) do
          path[#path + 1] = { pos = vec(p.x, p.y, p.z) }
        end
        self.path = path
        return
      end
      local a, b = points[1], points[2]
      if a and b then
        local d = a:distance(b)
        local n = math.max(1, math.ceil(d / 20))
        for i = 0, n do
          local t = i / n
          path[#path + 1] = { pos = vec(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t) }
        end
      end
      self.path = path
    end,
  },
}

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")
M.ui.lang = "ru"
-- Most synthetic routes below are hand-built U-turns for builder/matcher tests.
-- Keep them eligible; the self-overlap rejection is exercised explicitly.
_G.__realRouteSelfOverlapIssue = M._routeSelfOverlapIssue
M._routeSelfOverlapIssue = function() return nil end

local function makeVehicle(x, y, z, vx, vy, vz, opts)
  local v = {
    getPosition = function() return vec(x, y, z) end,
    getDirectionVector = function() return vec(0, 1, 0) end,
    getVelocity = function() return vec(vx or 0, vy or 0, vz or 0) end,
    getID = function() return 4242 end,
    setPositionRotation = function(self, nx, ny, nz) self._last = { nx, ny, nz } end,
    queueLuaCommand = function(self, cmd) self._cmd = cmd end,
  }
  opts = opts or {}
  if opts.length then v.getLength = function() return opts.length end end
  if opts.dims then v.getDims = function() return opts.dims end end
  return v
end

local function addNode(id, x, y, z, radius)
  mapData.nodes[id] = { pos = { x = x, y = y, z = z }, radius = radius, links = {} }
end
local function link(id, target, driv)
  local node = mapData.nodes[id]
  if node then node.links[target] = { drivability = driv or 1.0 } end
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
local function hasToast(needle)
  for _, item in ipairs(toasts) do
    if (item.msg .. " " .. item.title):find(needle, 1, true) then return true end
  end
  return false
end

local function reset()
  vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
  mapData.nodes = {}
  sent = {}
  logs = {}
  toasts = {}
  messages = {}
  guiEvents = {}
  lastSafeTeleport = nil
  lastQuatDir = nil
  forcedRoute = nil
  M._blockedGraphCache = nil
  M._roadGraphCache = nil
  M._ringAdjCache = nil
  M._ringRouteCache = nil
  M._ringPickDeadline = nil
  M._zCache = nil
  M._barrierPtsCache = nil
  M._cpMeta = {}
  M._ringActive = false
  if M._pickState then
    M._pickState.diagKey = ""
    M._pickState.diagAt = 0
  end
end

local function buildLoopMap(w, h, step)
  mapData.nodes = {}
  local pts = {}
  local x = 0
  while x < w do pts[#pts + 1] = { x, 0 }; x = x + step end
  local y = 0
  while y < h do pts[#pts + 1] = { w, y }; y = y + step end
  x = w
  while x > 0 do pts[#pts + 1] = { x, h }; x = x - step end
  y = h
  while y > 0 do pts[#pts + 1] = { 0, y }; y = y - step end
  for i, p in ipairs(pts) do addNode(i, p[1], p[2], 0, 4.0) end
  for i = 1, #pts do
    local j = (i % #pts) + 1
    link(i, j, 1.0)
    link(j, i, 1.0)
  end
  return pts
end

local function buildStraightMap(points, driv, step)
  mapData.nodes = {}
  local ids = {}
  for i, p in ipairs(points) do
    local id = i
    addNode(id, p[1], p[2], p[3] or 0, 4.0)
    ids[#ids + 1] = id
  end
  for i = 1, #ids - 1 do
    link(ids[i], ids[i + 1], driv or 1.0)
    link(ids[i + 1], ids[i], driv or 1.0)
  end
  return ids
end

local function lineRoad(x0, y0, x1, y1, step, driv, zfn)
  local pts = {}
  local dx, dy = x1 - x0, y1 - y0
  local total = math.sqrt(dx * dx + dy * dy)
  local n = math.max(1, math.floor(total / step + 0.5))
  for i = 0, n do
    local t = i / n
    local x, y = x0 + dx * t, y0 + dy * t
    local z = zfn and zfn(x, y, t) or 0
    pts[#pts + 1] = { x, y, z }
  end
  return buildStraightMap(pts, driv)
end

local function preparePayload(fx, fy, fz, sx, sy, sz, opts)
  opts = opts or {}
  local fields = {
    opts.model or "covet", opts.cfg or "base", "1", "Covet",
    string.format("%.2f", fx), string.format("%.2f", fy), string.format("%.2f", fz),
    tostring(opts.radius or 15),
    "0", "race", opts.hasStart == false and "0" or "1",
    string.format("%.2f", sx or 0), string.format("%.2f", sy or 0), string.format("%.2f", sz or 0),
    "0", "1", tostring(opts.slot or 0), "1",
    "off", "off", "0", tostring(opts.checkpoints or 0), "disq", "10", "1",
    tostring(opts.ringLaps or 3),
  }
  return table.concat(fields, "|")
end

local function prepareRace(fmt, fx, fy, fz, sx, sy, sz, opts)
  sent = {}
  logs = {}
  toasts = {}
  messages = {}
  guiEvents = {}
  lastSafeTeleport = nil
  lastQuatDir = nil
  forcedRoute = opts and opts.route or nil
  M._cpMeta = {}
  M._ringActive = false
  M._repairStartChances = 0
  M._repairChancesSeed = nil
  M._repairDebounceAt = nil
  M._recoverUntil = nil
  if fmt then M.ke_race_format(fmt) end
  vehicle = makeVehicle(sx or 0, sy or 0, sz or 0, 0, 0, 0, opts and opts.vehicle or nil)
  local ok, err = pcall(M.ke_prepare, preparePayload(fx, fy, fz, sx, sy, sz, opts))
  return ok, err
end

-- ===========================================================================
-- 1. Ring loops: bounds, simplicity, bridges, orientation and fallback
-- ===========================================================================
reset()
buildLoopMap(250, 250, 50)
local r1000, l1000 = M._buildRingRoute(vec(125, 0, 0))
report("ring_accepts_target_1000",
  r1000 ~= nil and math.abs((l1000 or 0) - 1000) < 1
    and r1000[1].pos:distance(vec(125, 0, 0)) < 0.5
    and r1000[1].pos:distance(r1000[#r1000].pos) < 0.5,
  string.format("len=%s first=%s", tostring(l1000), r1000 and r1000[1].pos.x .. "," .. r1000[1].pos.y or "nil"))

reset()
buildLoopMap(200, 200, 50)
local r800, l800 = M._buildRingRoute(vec(100, 0, 0))
report("ring_accepts_soft_800", r800 ~= nil and math.abs((l800 or 0) - 800) < 1,
  string.format("len=%s", tostring(l800)))

reset()
buildLoopMap(375, 375, 75)
local r1500, l1500 = M._buildRingRoute(vec(150, 0, 0))
report("ring_accepts_soft_1500", r1500 ~= nil and math.abs((l1500 or 0) - 1500) < 1,
  string.format("len=%s", tostring(l1500)))

reset()
buildLoopMap(100, 100, 50)
report("ring_rejects_short_400", M._buildRingRoute(vec(50, 0, 0)) == nil, "accepted 400 m loop")

reset()
buildLoopMap(600, 600, 100)
report("ring_rejects_long_2400", M._buildRingRoute(vec(300, 0, 0)) == nil, "accepted 2400 m loop")

reset()
for _, p in ipairs({ { 50, 0, 0 }, { 150, 0, 0 }, { 150, 150, 0 }, { 100, 150, 0 },
  { 100, 100, 0 }, { 100, 0, 0 }, { 0, 0, 0 }, { 0, 100, 0 }, { 50, 100, 0 } }) do
  addNode(#mapData.nodes + 1, p[1], p[2], p[3], 4.0)
end
for i = 1, 9 do
  local j = (i % 9) + 1
  link(i, j, 1.0)
  link(j, i, 1.0)
end
report("ring_rejects_self_intersection_same_z", M._buildRingRoute(vec(50, 0, 0)) == nil,
  "crossing loop accepted at same height")

-- A loop that crosses itself at the same height is rejected; the same
-- crossing on a bridge (|dz| > 8 m) is allowed.
local bowtie = {
  vec(-100, 0, 0), vec(100, 0, 0), vec(-100, 100, 0),
  vec(100, 100, 0), vec(-100, 0, 0),
}
local flatOk = M._ringGeometryValid(bowtie)
local bridgePts = {
  vec(-100, 0, 0), vec(100, 0, 0), vec(-100, 100, 0),
  vec(100, 100, 24), vec(-100, 0, 0),
}
local bridgeOk = M._ringGeometryValid(bridgePts)
report("ring_accepts_bridge_crossing", flatOk == false and bridgeOk == true,
  string.format("flat=%s bridge=%s", tostring(flatOk), tostring(bridgeOk)))

reset()
lineRoad(0, 0, 500, 0, 50, 1.0)
report("ring_rejects_dead_end_out_and_back", M._buildRingRoute(vec(250, 0, 0)) == nil,
  "dead-end loop accepted")

do
-- Narrow folded loop: opposite straights 25 m apart are normal on a race
-- park (infield loops, pit lanes) and must not be rejected as parallel
-- branches. Old 60 m branch rule refused such loops. The real overlap check
-- must accept 25 m as well (ring threshold is 18 m).
reset()
buildLoopMap(325, 25, 25)
local rNarrow, lNarrow = M._buildRingRoute(vec(150, 0, 0))
M._routeSelfOverlapIssue = _G.__realRouteSelfOverlapIssue
reset()
buildLoopMap(325, 25, 25)
local rNarrowReal, lNarrowReal = M._buildRingRoute(vec(150, 0, 0))
report("ring_accepts_parallel_track_branches",
  rNarrow ~= nil and lNarrow ~= nil and lNarrow >= 600 and lNarrow <= 2000
    and rNarrowReal ~= nil and lNarrowReal ~= nil and lNarrowReal >= 600 and lNarrowReal <= 2000,
  string.format("stub=%s real=%s", tostring(lNarrow), tostring(lNarrowReal)))

-- Same layout 10 m apart is an out-and-back along one road: the matcher would
-- snap to the return leg and the server would charge route-jump cuts.
reset()
buildLoopMap(325, 10, 25)
local rOutBack = M._buildRingRoute(vec(150, 0, 0))
-- A library ring track with that geometry must also fail validation.
_G.getMissionFilename = function() return "levels/river_highway/info.json" end
local badTrack = {
  algo = "ke-route-v1", format = "ring",
  map_path = "/levels/river_highway/info.json",
  finish = { x = 150, y = 0, z = 0 },
  start = { x = 150, y = 0, z = 0 }, length = 670, total_length = 670,
  route = {},
}
for x = 0, 325, 25 do badTrack.route[#badTrack.route + 1] = { x = x, y = 0, z = 0 } end
for x = 325, 0, -25 do badTrack.route[#badTrack.route + 1] = { x = x, y = 10, z = 0 } end
local badTrackOk = M._trackValidateForPrepare(
  badTrack, "ring", 150, 0, 0, 150, 0, 0, true, 15)
local badReason = M._trackValidateReason
_G.getMissionFilename = nil
M._routeSelfOverlapIssue = function() return nil end
report("ring_rejects_out_and_back_parallel_branches",
  rOutBack == nil and badTrackOk == false and badReason == "ring_overlap",
  string.format("build=%s valid=%s reason=%s", tostring(rOutBack),
    tostring(badTrackOk), tostring(badReason)))

-- BeamNG vec3 is a userdata struct: reading a missing member like .pos
-- throws instead of returning nil. _ringOverlapIssue must accept raw vec3
-- points without crashing the ring picker.
local strictVecMeta = {}
strictVecMeta.__index = function(_, key)
  if key == "pos" then error("'struct __luaVec3_t' has no member named 'pos'") end
  return nil
end
local strictPts = {}
for i = 0, 39 do
  local a = (i / 40) * math.pi * 2
  strictPts[#strictPts + 1] = setmetatable(
    { x = math.cos(a) * 400, y = math.sin(a) * 400, z = 0 }, strictVecMeta)
end
local strictOk, strictErr = pcall(M._ringOverlapIssue, strictPts)
report("ring_overlap_accepts_userdata_like_points",
  strictOk and strictErr == nil,
  string.format("ok=%s result=%s", tostring(strictOk), tostring(strictErr)))
end

do
-- map.lua optimizeNodes collapses straight chains into long edges on
-- standalone ovals/circuits; a 300x200 m square has only 200/300 m edges.
reset()
addNode(1, 0, 0, 0, 4.0)
addNode(2, 300, 0, 0, 4.0)
addNode(3, 300, 200, 0, 4.0)
addNode(4, 0, 200, 0, 4.0)
for i = 1, 4 do
  local j = (i % 4) + 1
  link(i, j, 1.0)
  link(j, i, 1.0)
end
local rLongEdge, lLongEdge = M._buildRingRoute(vec(150, 0, 0))
report("ring_accepts_long_optimized_edges",
  rLongEdge ~= nil and lLongEdge ~= nil and math.abs((lLongEdge or 0) - 1000) < 1,
  string.format("len=%s", tostring(lLongEdge)))
end

do
-- Real map.getMap().nodes are single-sided after map.lua
-- convertToSingleSided(): each edge is stored in only one endpoint's links.
-- With edges stored only at nodes 1 and 3 (2 and 4 have empty links), the
-- directed view has no cycle and old ring building returned nil on every map.
reset()
addNode(1, 0, 0, 0, 4.0)
addNode(2, 300, 0, 0, 4.0)
addNode(3, 300, 200, 0, 4.0)
addNode(4, 0, 200, 0, 4.0)
link(1, 2, 1.0)
link(3, 2, 1.0)
link(3, 4, 1.0)
link(1, 4, 1.0)
local rSingle, lSingle = M._buildRingRoute(vec(150, 0, 0))
report("ring_accepts_single_sided_map_links",
  rSingle ~= nil and lSingle ~= nil and math.abs((lSingle or 0) - 1000) < 1,
  string.format("len=%s", tostring(lSingle)))
local cgSingle = M._blockedGraph and M._blockedGraph() or nil
report("blocked_graph_uses_single_sided_links",
  cgSingle ~= nil and (cgSingle.mainCount or 0) >= 4 and cgSingle.mainNodes
    and cgSingle.mainNodes[1] and cgSingle.mainNodes[2]
    and cgSingle.mainNodes[3] and cgSingle.mainNodes[4],
  string.format("count=%s", tostring(cgSingle and cgSingle.mainCount)))
end

do
-- Ring picker must skip a straight road with no loop and choose a finish on
-- a closed loop even if that loop is not in the straightest-road pool.
reset()
M.ke_race_format("ring")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
for i = 0, 10 do addNode(1 + i, 0, 800 + i * 100, 0, 4.0) end
for i = 0, 9 do
  link(1 + i, 2 + i, 1.0)
  link(2 + i, 1 + i, 1.0)
end
local loopPts = { { 200, 1100 }, { 400, 1100 }, { 400, 1300 }, { 200, 1300 } }
for i, p in ipairs(loopPts) do addNode(20 + i, p[1], p[2], 0, 4.0) end
for i = 1, 4 do
  local j = (i % 4) + 1
  link(20 + i, 20 + j, 1.0)
  link(20 + j, 20 + i, 1.0)
end
sent = {}
toasts = {}
local okRingPick, errRingPick = pcall(M.ke_pick_random_finish, "ring|700|3200")
local ringPick = lastSent()
local ringParts = split(ringPick and ringPick.data)
local ringX, ringY, ringZ = tonumber(ringParts[1]), tonumber(ringParts[2]), tonumber(ringParts[3])
local ringOnLoop = ringX and ringX >= 190 and ringX <= 410
  and ringY and ringY >= 1090 and ringY <= 1310
local ringRouteOk = ringX and ringY and M._buildRingRoute(vec(ringX, ringY, ringZ or 0)) ~= nil
report("ring_picker_chooses_loop_finish",
  okRingPick and ringPick and ringPick.name == "ke_send_pos"
    and ringOnLoop and ringRouteOk,
  tostring(errRingPick) .. " data=" .. tostring(ringPick and ringPick.data))
end

do
-- Direct picker contract: dead-end stubs (degree 1) must not consume the
-- ring retry budget. With 40 dead-end stubs and maxTries=1 the loop node must
-- still be the candidate that is evaluated.
reset()
M.ke_race_format("ring")
local loopProps = { { 200, 1100 }, { 450, 1100 }, { 450, 1350 }, { 200, 1350 } }
for i, p in ipairs(loopProps) do addNode(i, p[1], p[2], 0, 4.0) end
for i = 1, 4 do
  local j = (i % 4) + 1
  link(i, j, 1.0)
  link(j, i, 1.0)
end
local stubItems = {}
for i = 1, 40 do
  local a, b = 100 + i, 1100 + i
  local y = 800 + i * 30
  addNode(a, 0, y, 0, 4.0)
  addNode(b, 100, y, 0, 4.0)
  link(a, b, 1.0)
  link(b, a, 1.0)
  stubItems[#stubItems + 1] = { id = a, pos = vec(0, y, 0), dist = 1000 }
end
stubItems[#stubItems + 1] = { id = 1, pos = vec(200, 1100, 0), dist = 1000 }
local filterOk = true
for _ = 1, 20 do
  if not M._ringPickFromCandidates(stubItems, 1) then filterOk = false break end
end
report("ring_candidate_filter_skips_dead_ends", filterOk,
  "valid loop candidate was skipped with maxTries=1")
end

do
-- A compact circuit loop near the player lies entirely inside 700 m. It must
-- still be considered even when a distant straight road fills the old
-- 700-3200 m finish window.
reset()
M.ke_race_format("ring")
vehicle = makeVehicle(100, 100, 0, 0, 1, 0)
local nearLoop = { { 0, 0 }, { 200, 0 }, { 200, 200 }, { 0, 200 } }
for i, p in ipairs(nearLoop) do addNode(i, p[1], p[2], 0, 4.0) end
for i = 1, 4 do
  local j = (i % 4) + 1
  link(i, j, 1.0)
  link(j, i, 1.0)
end
for i = 0, 6 do addNode(20 + i, 0, 900 + i * 100, 0, 4.0) end
for i = 0, 5 do
  link(20 + i, 21 + i, 1.0)
  link(21 + i, 20 + i, 1.0)
end
sent = {}
toasts = {}
local okNear, errNear = pcall(M.ke_pick_random_finish, "ring|700|3200")
local nearPick = lastSent()
local nearParts = split(nearPick and nearPick.data)
local nx, ny, nz = tonumber(nearParts[1]), tonumber(nearParts[2]), tonumber(nearParts[3])
local nearOnLoop = nx and nx >= -10 and nx <= 210 and ny and ny >= -10 and ny <= 210
local nearRouteOk = nx and ny and M._buildRingRoute(vec(nx, ny, nz or 0)) ~= nil
report("ring_picker_finds_nearby_loop_before_window",
  okNear and nearPick and nearPick.name == "ke_send_pos" and nearOnLoop and nearRouteOk,
  tostring(errNear) .. " data=" .. tostring(nearPick and nearPick.data))
end

-- No closed loop at all: the ring picker must reply NONE instead of silently
-- falling back to a plain road/POI finish.
_newTest = function()
  reset()
  lineRoad(0, 0, 0, 600, 50, 1.0)
  M.ke_race_format("ring")
  vehicle = makeVehicle(300, 0, 0, 0, 1, 0)
  sent = {}
  local okNoLoop, errNoLoop = pcall(M.ke_pick_random_finish, "ring|700|3200")
  local noLoopItem = lastSent()
  report("ring_picker_no_loop_replies_none",
    okNoLoop and noLoopItem and noLoopItem.name == "ke_send_pos"
      and noLoopItem.data == "NONE",
    tostring(errNoLoop) .. " data=" .. tostring(noLoopItem and noLoopItem.data))
end
_newTest()
_newTest = nil

do
-- 2-core picker filter: a 300-node tree attached to a 4-node loop must not
-- consume the retry budget (maxTries=1 succeeds every time). Old degree>=2
-- filter kept every internal tree node (degree 2), so random picks failed.
reset()
M.ke_race_format("ring")
local loopProps = { { 200, 1100 }, { 450, 1100 }, { 450, 1350 }, { 200, 1350 } }
for i, p in ipairs(loopProps) do addNode(i, p[1], p[2], 0, 4.0) end
for i = 1, 4 do
  local j = (i % 4) + 1
  link(i, j, 1.0)
  link(j, i, 1.0)
end
local parent = 1
for i = 1, 300 do
  local id = 100 + i
  addNode(id, 200 - (i % 10) * 8, 1080 - math.floor(i / 10) * 10, 0, 4.0)
  link(parent, id, 1.0)
  link(id, parent, 1.0)
  parent = id
end
local treeItems = {}
for id = 1, 4 do
  local n = mapData.nodes[id].pos
  treeItems[#treeItems + 1] = { id = id, pos = vec(n.x, n.y, 0), dist = 1000 }
end
for i = 1, 300 do
  local id = 100 + i
  local n = mapData.nodes[id].pos
  treeItems[#treeItems + 1] = { id = id, pos = vec(n.x, n.y, 0), dist = 1000 }
end
local ctx = M._ringGetContext()
local coreCount = 0
for _ in pairs((ctx and ctx.core) or {}) do coreCount = coreCount + 1 end
local treeInCore = false
for i = 1, 300 do
  if ctx and ctx.core and ctx.core[100 + i] then treeInCore = true end
end
local pickHits = 0
for _ = 1, 10 do
  if M._ringPickFromCandidates(treeItems, 1) then pickHits = pickHits + 1 end
end
report("ring_core_picker_skips_large_tree",
  ctx ~= nil and coreCount == 4 and not treeInCore and pickHits == 10,
  string.format("ctx=%s core=%d treeCore=%s hits=%d", tostring(ctx ~= nil),
    coreCount, tostring(treeInCore), pickHits))
end

do
-- A large graph without any cycle (600-node road + 200 side branches) has an
-- empty 2-core: the picker answers NONE immediately without building routes.
reset()
M.ke_race_format("ring")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
for i = 1, 600 do addNode(i, 0, i * 10, 0, 4.0) end
for i = 1, 599 do
  link(i, i + 1, 1.0)
  link(i + 1, i, 1.0)
end
for i = 1, 200 do
  local a, b = 1000 + i * 2 - 1, 1000 + i * 2
  local y = i * 25
  addNode(a, 50, y, 0, 4.0)
  addNode(b, 100, y, 0, 4.0)
  link(i, a, 1.0)
  link(a, i, 1.0)
  link(a, b, 1.0)
  link(b, a, 1.0)
end
local noLoopItems = {}
for id, node in pairs(mapData.nodes) do
  noLoopItems[#noLoopItems + 1] = { id = id, pos = vec(node.pos.x, node.pos.y, 0), dist = 1000 }
end
local origBuild = M._buildRingRoute
local buildCalls = 0
M._buildRingRoute = function(...)
  buildCalls = buildCalls + 1
  return origBuild(...)
end
local pickNil = M._ringPickFromCandidates(noLoopItems, 256) == nil
sent = {}
local okBig, errBig = pcall(M.ke_pick_random_finish, "ring|700|3200")
local bigItem = lastSent()
M._buildRingRoute = origBuild
report("ring_big_tree_no_loop_fast_none",
  pickNil and okBig and bigItem and bigItem.name == "ke_send_pos"
    and bigItem.data == "NONE" and buildCalls == 0,
  string.format("pickNil=%s ok=%s data=%s builds=%d err=%s",
    tostring(pickNil), tostring(okBig), tostring(bigItem and bigItem.data),
    buildCalls, tostring(errBig)))
end

do
-- Route cache: repeated calls on the same point hit the cache, do not rerun
-- refinement, and returned tables are fresh copies (mutations are isolated).
reset()
buildLoopMap(250, 250, 50)
local cachedAt = vec(125, 0, 0)
local r1, l1 = M._buildRingRoute(cachedAt)
r1[1].pos.x = 99999
r1[1].dist = -5
r1.finishPos = nil
r1.shifted = not r1.shifted
table.remove(r1, 1)
local origRefine = M._refinePolyline
local refineCalls = 0
M._refinePolyline = function(...)
  refineCalls = refineCalls + 1
  return origRefine(...)
end
local r2, l2 = M._buildRingRoute(cachedAt)
M._refinePolyline = origRefine
local freshOk = r2 ~= nil and l2 ~= nil and math.abs((l2 or 0) - (l1 or 0)) < 0.001
  and r2 ~= r1 and r2.finishPos ~= nil and r2[1] and math.abs(r2[1].pos.x) < 1000
  and r2[1].dist == 0 and type(r2.shifted) == "boolean"
report("ring_route_cache_hit_and_copy_isolation",
  r1 ~= nil and freshOk and refineCalls == 0,
  string.format("l1=%s l2=%s refine=%d fresh=%s",
    tostring(l1), tostring(l2), refineCalls, tostring(freshOk)))

local pickItems = { { id = 1, pos = cachedAt, dist = 1000 } }
M._ringRouteCache = nil
local origRefine2 = M._refinePolyline
local refineCalls2 = 0
M._refinePolyline = function(...)
  refineCalls2 = refineCalls2 + 1
  return origRefine2(...)
end
local p1 = M._ringPickFromCandidates(pickItems, 1)
local refineAfterFirst = refineCalls2
if p1 and p1.route then
  p1.route.finishPos = nil
  p1.route.shifted = true
  p1.route[1].dist = -1
  p1.route[1].pos.x = 123456
end
local p2 = M._ringPickFromCandidates(pickItems, 1)
M._refinePolyline = origRefine2
local pickOk = p1 and p2 and p1.route and p2.route and p1.route ~= p2.route
  and p2.route.finishPos ~= nil and p2.route[1] and p2.route[1].dist == 0
  and math.abs(p2.route[1].pos.x) < 1000
  and refineAfterFirst == 1 and refineCalls2 == refineAfterFirst
report("ring_picker_repeat_uses_route_cache",
  pickOk, string.format("p1=%s p2=%s refine1=%d refine=%d",
    tostring(p1 ~= nil), tostring(p2 ~= nil), refineAfterFirst, refineCalls2))
end

do
-- Cache resets when the map nodes/key changes or the ring context cache is
-- rebuilt; a stale route from map A must never be returned for map B.
reset()
buildLoopMap(250, 250, 50)
local rA, lA = M._buildRingRoute(vec(50, 0, 0))
local cacheA, ctxA = M._ringRouteCache, M._ringAdjCache
buildLoopMap(200, 200, 50)
local rB, lB = M._buildRingRoute(vec(50, 0, 0))
local mapResetOk = rA and rB and math.abs((lA or 0) - 1000) < 1
  and math.abs((lB or 0) - 800) < 1 and cacheA ~= nil and ctxA ~= nil
  and M._ringRouteCache ~= cacheA and M._ringAdjCache ~= ctxA
  and M._ringRouteCache.ctx == M._ringAdjCache
local cacheB, ctxB = M._ringRouteCache, M._ringAdjCache
M._ringAdjCache = nil
local rC, lC = M._buildRingRoute(vec(50, 0, 0))
local ctxResetOk = rC ~= nil and math.abs((lC or 0) - 800) < 1
  and M._ringRouteCache ~= cacheB and M._ringAdjCache ~= ctxB
  and M._ringRouteCache.ctx == M._ringAdjCache
report("ring_route_cache_resets_on_map_and_context_change",
  mapResetOk and ctxResetOk,
  string.format("lA=%s lB=%s lC=%s map=%s ctx=%s",
    tostring(lA), tostring(lB), tostring(lC), tostring(mapResetOk), tostring(ctxResetOk)))
end

do
-- Single-sided map links are normalized by _roadGraph before the 2-core
-- computation, so a valid loop still survives the core picker filter.
reset()
addNode(1, 0, 0, 0, 4.0)
addNode(2, 300, 0, 0, 4.0)
addNode(3, 300, 200, 0, 4.0)
addNode(4, 0, 200, 0, 4.0)
link(1, 2, 1.0)
link(3, 2, 1.0)
link(3, 4, 1.0)
link(1, 4, 1.0)
local sideItems = { { id = 1, pos = vec(0, 0, 0), dist = 1000 } }
local sideFound = M._ringPickFromCandidates(sideItems, 1)
local sideCtx = M._ringAdjCache
local sideCore = sideCtx and sideCtx.core
local sideCoreOk = sideCore and sideCore[1] and sideCore[2]
  and sideCore[3] and sideCore[4]
report("ring_core_keeps_single_sided_loop",
  sideFound ~= nil and sideFound.route ~= nil and sideCoreOk == true,
  string.format("found=%s core=%s", tostring(sideFound ~= nil), tostring(sideCoreOk)))
end

do
-- Expired picker deadline aborts the route build without poisoning the cache.
reset()
buildLoopMap(250, 250, 50)
M._ringPickDeadline = os.clock() - 1
local expired = M._buildRingRoute(vec(125, 0, 0))
M._ringPickDeadline = nil
local recovered = M._buildRingRoute(vec(125, 0, 0))
report("ring_build_respects_pick_deadline",
  expired == nil and recovered ~= nil,
  string.format("expired=%s recovered=%s", tostring(expired), tostring(recovered)))
end

-- Ring unavailable in prepare: event to server, no route, no freeze, no synthetic.
lineRoad(0, 0, 500, 0, 50, 1.0)
M.ke_race_format("ring")
vehicle = makeVehicle(250, 0, 0, 0, 0, 0)
sent = {}
toasts = {}
local prepOk, prepErr = pcall(M.ke_prepare, preparePayload(250, 0, 0, 250, 0, 0, { ringLaps = 3, checkpoints = 1 }))
report("ring_unavailable_prepare_sends_event",
  prepOk and countSent("ke_ring_unavailable") == 1 and M._ringActive == false
    and M._racePath.route == nil and countSent("ke_cp_total") == 0
    and hasToast("Кольцо недоступно"),
  tostring(prepErr) .. " event=" .. countSent("ke_ring_unavailable")
    .. " active=" .. tostring(M._ringActive) .. " cp=" .. countSent("ke_cp_total"))

-- ===========================================================================
-- 2. Ring checkpoints and finish plane
-- ===========================================================================
buildLoopMap(250, 250, 50)
local ringPrepOk, ringPrepErr = prepareRace("ring", 125, 0, 0, 125, 0, 0, { checkpoints = 1, ringLaps = 3 })
local cpTotalMsg = tonumber(sentData("ke_cp_total")[#sentData("ke_cp_total")] or "")
local meta = M._cpMeta or {}
local cpOk = ringPrepOk and cpTotalMsg == 5 and #meta == 5
local minGap, firstD, lastD = 1e9, 1e9, 0
local metaFieldsOk = true
for i, m in ipairs(meta) do
  if not (m.pos and m.dir and m.routeDist and m.radius) then metaFieldsOk = false end
  if m.routeDist < firstD then firstD = m.routeDist end
  if m.routeDist > lastD then lastD = m.routeDist end
  if i > 1 then
    local gap = m.routeDist - meta[i - 1].routeDist
    if gap < minGap then minGap = gap end
  end
end
report("ring_checkpoints_count_and_spacing",
  cpOk and metaFieldsOk and firstD >= 60 and lastD <= 1000 - 70 + 0.1
    and minGap >= 85 - 0.1 and meta[1].radius == 18,
  string.format("err=%s total=%s n=%d first=%.0f last=%.0f gap=%.0f fields=%s",
    tostring(ringPrepErr), tostring(cpTotalMsg), #meta, firstD, lastD, minGap, tostring(metaFieldsOk)))

if #meta > 0 then
  local m = meta[1]
  local forward = vec(m.pos.x + m.dir.x * 1, m.pos.y + m.dir.y * 1, m.pos.z)
  local behind = vec(m.pos.x - m.dir.x * 5, m.pos.y - m.dir.y * 5, m.pos.z)
  local far = vec(m.pos.x + m.dir.x * 25, m.pos.y + m.dir.y * 25, m.pos.z)
  report("ring_cp_trigger_direction_and_progress",
    M._checkpointHit(1, forward, m.routeDist) == true
      and M._checkpointHit(1, behind, m.routeDist) == false
      and M._checkpointHit(1, far, m.routeDist) == false
      and M._checkpointHit(1, forward, m.routeDist + 140) == false
      and M._checkpointHit(1, forward, m.routeDist - 140) == false,
    string.format("d=%.1f", m.routeDist))
end

local routeRing = M._racePath.route
local fpos = routeRing[#routeRing].pos
local normal = M._racePath.finishNormal
local right = vec(normal.y, -normal.x, 0)
local lenRing = M._racePath.len
M._racePath.lastAt = lenRing - 10
local planeOk = M._finishCrossed(vec(fpos.x + normal.x * 2, fpos.y + normal.y * 2, fpos.z), true) == true
  and M._finishCrossed(vec(fpos.x - normal.x * 2, fpos.y - normal.y * 2, fpos.z), true) == false
  and M._finishCrossed(vec(fpos.x + right.x * 20, fpos.y + right.y * 20, fpos.z), true) == false
  and M._finishCrossed(vec(fpos.x + normal.x * 2, fpos.y + normal.y * 2, fpos.z + 6), true) == false
M._racePath.lastAt = lenRing - 125
local behindLineOk = M._finishCrossed(vec(fpos.x + normal.x * 2, fpos.y + normal.y * 2, fpos.z), true) == false
M._racePath.lastAt = lenRing - 95
local progressLagOk = M._finishCrossed(vec(fpos.x + normal.x * 2, fpos.y + normal.y * 2, fpos.z), true) == true
local farAheadOk = M._finishCrossed(vec(fpos.x + normal.x * 80, fpos.y + normal.y * 80, fpos.z), true) == false
M._racePath.lastAt = 0
local startLineOk = M._finishCrossed(vec(fpos.x + normal.x * 2, fpos.y + normal.y * 2, fpos.z), true) == false
report("ring_finish_plane_rejects_behind_side_height_and_start",
  planeOk and behindLineOk and progressLagOk and farAheadOk and startLineOk and normal ~= nil,
  string.format("plane=%s behind=%s lag=%s ahead=%s start=%s normal=%s", tostring(planeOk),
    tostring(behindLineOk), tostring(progressLagOk), tostring(farAheadOk),
    tostring(startLineOk), tostring(normal ~= nil)))

-- Sprint finish plane ignores start-line proximity but blocks behind/side.
buildStraightMap({ { 0, 0, 0 }, { 0, 500, 0 }, { 0, 1000, 0 } }, 1.0)
local spPrepOk, spErr = prepareRace("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 0 })
local spRoute = M._racePath.route
local spFinish = spRoute and spRoute[#spRoute].pos or vec(0, 1000, 0)
local spNormal = M._racePath.finishNormal or vec(0, 1, 0)
local spRight = vec(spNormal.y, -spNormal.x, 0)
report("sprint_finish_plane",
  spPrepOk and M._finishCrossed(vec(spFinish.x, spFinish.y, spFinish.z), false) == true
    and M._finishCrossed(vec(spFinish.x, spFinish.y - 3, spFinish.z), false) == false
    and M._finishCrossed(vec(spFinish.x + spRight.x * 18, spFinish.y + spRight.y * 18, spFinish.z), false) == false,
  tostring(spErr))

-- ===========================================================================
-- 3. Grid slots, direction, long vehicle and narrow road.
-- ===========================================================================
local g = M._gridOptions("covet", "base", false, nil, 4.0)
local l0, b0 = M._gridSlot(0, g)
local l1, b1 = M._gridSlot(1, g)
local l5, b5 = M._gridSlot(5, g)
report("grid_default_rows_and_lateral",
  g.gap == 8.0 and g.firstRow == 5.5 and g.lateral == 2.2 and g.twoColumns == true
    and math.abs(l0 + 2.2) < 1e-6 and math.abs(l1 - 2.2) < 1e-6
    and math.abs(b0 - 5.5) < 1e-6 and math.abs(b1 - 5.5) < 1e-6
    and math.abs(b5 - 21.5) < 1e-6,
  string.format("gap=%.1f first=%.1f l0=%.1f l1=%.1f b0=%.1f b5=%.1f", g.gap, g.firstRow, l0, l1, b0, b5))

local gLong = M._gridOptions("pickup", "base", false, { getLength = function() return 7.0 end }, 4.0)
local _, bLong6 = M._gridSlot(5, gLong)
local gDims = M._gridOptions("covet", "base", false, { getDims = function() return { x = 2, y = 6.5, z = 2 } end }, 4.0)
local gBus = M._gridOptions("citybus", "base", false, nil, 4.0)
report("grid_long_vehicle_gap",
  gLong.gap == 11.5 and gLong.long == true and math.abs(bLong6 - 28.5) < 1e-6
    and gDims.gap == 11.5 and gBus.gap == 11.5,
  string.format("lenGap=%.1f b6=%.1f dims=%.1f bus=%.1f", gLong.gap, bLong6, gDims.gap, gBus.gap))

local gNarrow = M._gridOptions("covet", "base", false, nil, 2.5)
local nl0, nb0 = M._gridSlot(0, gNarrow)
local nl2, nb2 = M._gridSlot(2, gNarrow)
local gDrag = M._gridOptions("covet", "base", true, nil, 4.0)
local gDragNarrow = M._gridOptions("covet", "base", true, nil, 3.5)
local dl0 = M._gridSlot(0, gDrag)
report("grid_narrow_single_column_and_drag_lateral",
  gNarrow.twoColumns == false and nl0 == 0 and nl2 == 0 and math.abs(nb2 - 21.5) < 1e-6
    and gDrag.lateral == 2.5 and gDrag.twoColumns == true and math.abs(dl0 + 2.5) < 1e-6
    and gDragNarrow.twoColumns == false,
  string.format("narrow2=%s dragLat=%.1f", tostring(gNarrow.twoColumns), gDrag.lateral))

-- Ring grid teleport direction follows the real loop edge and the slot tail.
buildLoopMap(200, 200, 50)
prepareRace("ring", 100, 0, 0, 100, 0, 0, { checkpoints = 1, ringLaps = 2, slot = 0 })
vehicle = makeVehicle(500, 500, 0, 0, 0, 0)
M.onUpdate(1.3)
local tp = lastSafeTeleport
local rNormal = M._racePath.finishNormal
local rFinish = M._racePath.route[M._racePath.route and #M._racePath.route].pos
local alongTp = tp and ((tp.pos.x - rFinish.x) * rNormal.x + (tp.pos.y - rFinish.y) * rNormal.y) or 0
local ringDirOk = lastQuatDir and rNormal
  and (lastQuatDir.x * rNormal.x + lastQuatDir.y * rNormal.y) > 0.99
report("grid_ring_direction_and_tail",
  tp ~= nil and ringDirOk and alongTp < -3 and alongTp > -8
    and math.abs(math.abs(tp.pos.y) - 2.2) < 0.2,
  string.format("pos=%s,%s along=%.1f dir=%s,%s n=%s,%s", tp and tp.pos.x or -1, tp and tp.pos.y or -1,
    alongTp, lastQuatDir and lastQuatDir.x or -1, lastQuatDir and lastQuatDir.y or -1,
    rNormal and rNormal.x or -1, rNormal and rNormal.y or -1))

-- Sprint grid: straight behind the start line, slot 4 -> row 2, lateral -2.2.
lineRoad(0, -100, 0, 1000, 50, 1.0)
prepareRace("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 0, slot = 4 })
vehicle = makeVehicle(500, 500, 0, 0, 0, 0)
M.onUpdate(1.3)
tp = lastSafeTeleport
report("grid_sprint_straight_back",
  tp ~= nil and math.abs(tp.pos.y + 21.5) < 0.3 and math.abs(tp.pos.x + 2.2) < 0.3
    and lastQuatDir and math.abs(lastQuatDir.y - 1) < 0.05,
  string.format("pos=%s,%s", tp and tp.pos.x or -1, tp and tp.pos.y or -1))

-- Narrow road: single column on the centre line.
mapData.nodes = {}
for i, y in ipairs({ -100, -50, 0, 50, 100, 150, 200, 250, 300, 350, 400, 450, 500, 550, 600, 650, 700, 750, 800, 850, 900, 950, 1000 }) do
  addNode(i, 0, y, 0, 2.5)
end
for i = 1, 22 do link(i, i + 1, 1.0); link(i + 1, i, 1.0) end
prepareRace("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 0, slot = 1 })
vehicle = makeVehicle(500, 500, 0, 0, 0, 0)
M.onUpdate(1.3)
tp = lastSafeTeleport
report("grid_narrow_road_center_line",
  tp ~= nil and math.abs(tp.pos.x) < 0.3 and math.abs(tp.pos.y + 13.5) < 0.3,
  string.format("pos=%s,%s", tp and tp.pos.x or -1, tp and tp.pos.y or -1))

-- Drag grid fallback: a narrow road with a long vehicle and a slot far beyond
-- the 20 m pre-start must shift back in 2 m steps until it lies on the road,
-- never keep the last off-road candidate.
do
  reset()
  for i = 0, 25 do
    addNode(i + 1, 0, -20 + i * 25, 10, 2.5)
  end
  for i = 1, 25 do
    link(i, i + 1, 1.0)
    link(i + 1, i, 1.0)
  end
  local dragTpOk, dragTpErr = prepareRace("drag", 0, 402, 10, 0, 0, 10,
    { checkpoints = 0, slot = 9, vehicle = { length = 7.0 } })
  vehicle = makeVehicle(500, 500, 0, 0, 0, 0, { length = 7.0 })
  M.onUpdate(1.3)
  local dragTp = lastSafeTeleport
  local segG, segC = M._racePath.roadSegGrid, M._racePath.roadSegCell
  local dragOnSeg = dragTp and M._roadProbe(segG, segC, dragTp.pos, 12, 6) ~= nil
  report("grid_drag_long_slot_fallback_on_road",
    dragTpOk and dragTp ~= nil and dragOnSeg
      and math.abs(dragTp.pos.x) < 0.5 and dragTp.pos.y <= -20
      and math.abs(dragTp.pos.z - 10) < 0.5
      and countSent("ke_drag_unavailable") == 0
      and lastQuatDir and math.abs(lastQuatDir.y - 1) < 0.05,
    string.format("err=%s pos=%s,%s,%s onSeg=%s dir=%s,%s", tostring(dragTpErr),
      dragTp and dragTp.pos.x or -999, dragTp and dragTp.pos.y or -999,
      dragTp and dragTp.pos.z or -999, tostring(dragOnSeg),
      lastQuatDir and lastQuatDir.x or -9, lastQuatDir and lastQuatDir.y or -9))
end

-- Duel grid fallback: every slot candidate misses segments (road 20 m to the
-- side) -> snap the nominal slot onto the nearest road edge; direction kept.
do
  reset()
  for i = 0, 28 do
    addNode(i + 1, 20, -100 + i * 25, 10, 2.5)
  end
  for i = 1, 28 do
    link(i, i + 1, 1.0)
    link(i + 1, i, 1.0)
  end
  local snapOk, snapErr = prepareRace("duel", 0, 402, 10, 0, 0, 10,
    { checkpoints = 0, slot = 0 })
  vehicle = makeVehicle(500, 500, 0, 0, 0, 0)
  M.onUpdate(1.3)
  local snapTp = lastSafeTeleport
  local segG2, segC2 = M._racePath.roadSegGrid, M._racePath.roadSegCell
  report("grid_duel_slot_snaps_to_nearest_road",
    snapOk and snapTp ~= nil and math.abs(snapTp.pos.x - 20) < 0.6
      and math.abs(snapTp.pos.z - 10) < 0.5
      and M._roadProbe(segG2, segC2, snapTp.pos, 1, 6) ~= nil
      and lastQuatDir and math.abs(lastQuatDir.y - 1) < 0.05
      and countSent("ke_drag_unavailable") == 0,
    string.format("err=%s pos=%s,%s,%s dir=%s,%s", tostring(snapErr),
      snapTp and snapTp.pos.x or -999, snapTp and snapTp.pos.y or -999,
      snapTp and snapTp.pos.z or -999,
      lastQuatDir and lastQuatDir.x or -9, lastQuatDir and lastQuatDir.y or -9))
end

-- Duel grid fallback: no segment/node within snap radii -> the start/finish
-- point (on the road) is the safe last resort instead of an off-road slot.
do
  reset()
  for i = 0, 28 do
    addNode(i + 1, 100, -100 + i * 25, 10, 2.5)
  end
  for i = 1, 28 do
    link(i, i + 1, 1.0)
    link(i + 1, i, 1.0)
  end
  local lineOk, lineErr = prepareRace("duel", 0, 402, 10, 0, 0, 10,
    { checkpoints = 0, slot = 2 })
  vehicle = makeVehicle(500, 500, 0, 0, 0, 0)
  M.onUpdate(1.3)
  local lineTp = lastSafeTeleport
  report("grid_duel_no_near_road_falls_back_to_line",
    lineOk and lineTp ~= nil and math.abs(lineTp.pos.x) < 0.1
      and math.abs(lineTp.pos.y) < 0.1 and math.abs(lineTp.pos.z - 10) < 0.1
      and lastQuatDir and math.abs(lastQuatDir.y - 1) < 0.05
      and countSent("ke_drag_unavailable") == 0,
    string.format("err=%s pos=%s,%s,%s", tostring(lineErr),
      lineTp and lineTp.pos.x or -999, lineTp and lineTp.pos.y or -999,
      lineTp and lineTp.pos.z or -999))
end

-- A map without any road graph keeps the plain grid slot placement.
do
  reset()
  local noRoadOk, noRoadErr = prepareRace("duel", 0, 402, 0, 0, 0, 0,
    { checkpoints = 0, slot = 0 })
  vehicle = makeVehicle(500, 500, 0, 0, 0, 0)
  M.onUpdate(1.3)
  local noRoadTp = lastSafeTeleport
  report("grid_no_road_graph_keeps_slot",
    noRoadOk and noRoadTp ~= nil
      and math.abs(noRoadTp.pos.x + 2.2) < 0.2
      and math.abs(noRoadTp.pos.y + 5.5) < 0.2
      and math.abs(noRoadTp.pos.z) < 0.1
      and lastQuatDir and math.abs(lastQuatDir.y - 1) < 0.05,
    string.format("err=%s pos=%s,%s,%s", tostring(noRoadErr),
      noRoadTp and noRoadTp.pos.x or -999, noRoadTp and noRoadTp.pos.y or -999,
      noRoadTp and noRoadTp.pos.z or -999))
end

-- ===========================================================================
-- 4. Unified checkpoints: sprint windows, rally count, junction and crest
-- ===========================================================================
local function straightRoute(len)
  local route = {}
  local n = math.max(1, math.ceil(len / 10))
  for i = 0, n do
    local d = len * i / n
    route[#route + 1] = { pos = vec(0, d, 0), dist = d }
  end
  return route
end

local windowsOk = true
local winDetail = {}
for _, len in ipairs({ 250, 270, 290 }) do
  reset()
  M._cpMeta = {}
  local okCnt = M._placeCheckpoints(straightRoute(len), { kind = "sprint", len = len })
  local metaL = M._cpMeta or {}
  local good = okCnt >= 1
  local prevD = 0
  for i = 1, #metaL do
    local d = metaL[i].routeDist
    if d < 80 - 0.01 or d > len - 60 + 0.01 or (i > 1 and d - prevD < 80 - 0.01) then good = false end
    prevD = d
  end
  if not good then windowsOk = false end
  winDetail[#winDetail + 1] = string.format("%d:n%d", len, okCnt)
end
report("sprint_cp_windows_250_290_never_outside", windowsOk, table.concat(winDetail, " "))

reset()
M._cpMeta = {}
local n4 = M._placeCheckpoints(straightRoute(1000), { kind = "sprint", len = 1000 })
local fourOk = n4 == 4
for i, m in ipairs(M._cpMeta) do
  local ideal = 1000 * (i / 5)
  if math.abs(m.routeDist - ideal) > 1.5 then fourOk = false end
end
reset()
M._cpMeta = {}
local nRally = M._placeCheckpoints(straightRoute(1000), { kind = "rally", len = 1000 })
local rallyCpOk = nRally == 4 and M._cpMeta[1].radius == 20
report("checkpoint_count_sprint_rally", fourOk and rallyCpOk,
  string.format("sprint=%d rally=%d radius=%s", n4, nRally, tostring(M._cpMeta[1] and M._cpMeta[1].radius)))

-- Junction near the ideal point pushes the checkpoint away (>20 m).
reset()
mapData.nodes = {}
addNode(1, 0, 280, 0, 4.0); addNode(2, 0, 300, 0, 4.0); addNode(3, 0, 320, 0, 4.0)
addNode(4, 30, 300, 0, 4.0); addNode(5, -30, 300, 0, 4.0)
link(1, 2, 1.0); link(2, 1, 1.0); link(2, 3, 1.0); link(3, 2, 1.0)
link(2, 4, 1.0); link(4, 2, 1.0); link(2, 5, 1.0); link(5, 2, 1.0)
M._cpMeta = {}
M._placeCheckpoints(straightRoute(900), { kind = "sprint", len = 900, count = 2 })
local junctionCp = M._cpMeta[1] and M._cpMeta[1].routeDist or 0
report("checkpoint_avoids_junction",
  junctionCp > 0 and math.abs(junctionCp - 300) >= 20,
  string.format("d=%.1f", junctionCp))

-- Crest near the ideal point pushes the checkpoint away.
reset()
local crestRoute = {}
for i = 0, 90 do
  local d = i * 10
  local z = 0
  if d >= 280 and d <= 300 then z = (d - 280) * 0.2
  elseif d > 300 and d <= 320 then z = (320 - d) * 0.2 end
  crestRoute[#crestRoute + 1] = { pos = vec(0, d, z), dist = d }
end
M._cpMeta = {}
M._placeCheckpoints(crestRoute, { kind = "sprint", len = 900, count = 2 })
local crestCp = M._cpMeta[1] and M._cpMeta[1].routeDist or 0
report("checkpoint_avoids_crest",
  crestCp > 0 and math.abs(crestCp - 300) >= 30,
  string.format("d=%.1f", crestCp))

-- ===========================================================================
-- 5. Drag tiers, runoff, pre-start, S-shape, slope, fallback and NONE
-- ===========================================================================
local function pickDrag()
  sent = {}
  toasts = {}
  local ok, err = pcall(M.ke_pick_drag, "")
  local item = lastSent()
  local parts = split(item and item.data)
  return ok, err, item and item.data or "", parts
end

reset()
lineRoad(0, 0, 1100, 0, 25, 1.0, function(x) return 10 end)
local okD, errD, dataD, partsD = pickDrag()
local distD = nil
if partsD[1] and partsD[4] then
  local sx, sy, sz, fx, fy, fz = tonumber(partsD[1]), tonumber(partsD[2]), tonumber(partsD[3]),
    tonumber(partsD[4]), tonumber(partsD[5]), tonumber(partsD[6])
  distD = math.sqrt((fx - sx) ^ 2 + (fy - sy) ^ 2 + (fz - sz) ^ 2)
end
report("drag_quarter_straight_tier_a",
  okD and dataD ~= "NONE" and distD and math.abs(distD - 402.336) < 0.2
    and tonumber(partsD[9]) == 402.3 and partsD[10] == "A",
  tostring(errD) .. " " .. dataD)

-- S-shaped road within +/-6 m of the chord: old local-turn check passed it,
-- per-segment course deviation to the chord must reject it.
reset()
do
  local pts = {}
  for i = 0, 36 do
    local x = i * 25
    local y = 4 * math.sin(2 * math.pi * x / 150)
    pts[#pts + 1] = { x, y, 10 }
  end
  buildStraightMap(pts, 1.0)
end
local okS, errS, dataS = pickDrag()
report("drag_rejects_s_shaped_straight", okS and dataS == "NONE",
  tostring(errS) .. " " .. tostring(dataS))

-- No enough runoff for either mile (300 m road).
reset()
lineRoad(0, 0, 300, 0, 25, 1.0, function(x) return 10 end)
local okR, errR, dataR = pickDrag()
report("drag_rejects_no_runoff", okR and dataR == "NONE", tostring(errR) .. " " .. tostring(dataR))

-- B tier: 100-150 m runoff on a lower-drivability road (575 m gives a 35 m
-- pre-start plus 402 m run and 100+ m runoff).
reset()
lineRoad(0, 0, 575, 0, 25, 0.4, function(x) return 10 end)
local okB, errB, dataB, partsB = pickDrag()
report("drag_tier_b_runoff_100",
  okB and dataB ~= "NONE" and partsB[10] == "B" and tonumber(partsB[9]) == 402.3,
  tostring(errB) .. " " .. tostring(dataB))

-- Quarter mile impossible, 1/8 mile fits with 150 m runoff.
reset()
lineRoad(0, 0, 400, 0, 25, 1.0, function(x) return 10 end)
local okE, errE, dataE, partsE = pickDrag()
local distE = nil
if partsE[1] and partsE[4] then
  local sx, sy, sz, fx, fy, fz = tonumber(partsE[1]), tonumber(partsE[2]), tonumber(partsE[3]),
    tonumber(partsE[4]), tonumber(partsE[5]), tonumber(partsE[6])
  distE = math.sqrt((fx - sx) ^ 2 + (fy - sy) ^ 2 + (fz - sz) ^ 2)
end
report("drag_eighth_mile_fallback",
  okE and dataE ~= "NONE" and distE and math.abs(distE - 201.168) < 0.2
    and partsE[9] == "201.2",
  tostring(errE) .. " " .. tostring(dataE))

-- Sloped road (~3%) is not a drag strip.
reset()
lineRoad(0, 0, 1100, 0, 25, 1.0, function(x) return 10 + x * 0.03 end)
local okZ, errZ, dataZ = pickDrag()
report("drag_rejects_steep_slope", okZ and dataZ == "NONE", tostring(errZ) .. " " .. tostring(dataZ))

-- Pre-start straight: a single long edge has no road behind the start node.
reset()
buildStraightMap({ { 0, 0, 10 }, { 700, 0, 10 } }, 1.0)
local okP, errP, dataP = pickDrag()
report("drag_requires_prestart_straight", okP and dataP == "NONE",
  tostring(errP) .. " " .. tostring(dataP))

-- No road at all -> NONE.
reset()
sent = {}
local okN, errN = pcall(M.ke_pick_drag, "")
local itemN = lastSent()
report("drag_no_road_none", okN and itemN and itemN.name == "ke_send_drag" and itemN.data == "NONE",
  tostring(errN) .. " " .. tostring(itemN and itemN.data))

do
-- A mid-edge drag finish on one long optimized edge can make routePlanner
-- return a reversed final tail. The explicit start->finish dx/dy must set the
-- finish normal so the start grid is behind the plane, never an instant finish.
reset()
lineRoad(0, 0, 0, 1100, 25, 1.0)
forcedRoute = { vec(0, 0, 0), vec(0, 402, 0), vec(0, 400, 0) }
local dragDirOk, dragDirErr = prepareRace("drag", 0, 402, 0, 0, 0, 0,
  { checkpoints = 0, route = forcedRoute })
local dragNormal = M._racePath and M._racePath.finishNormal or nil
local startBehind = dragDirOk and dragNormal and not M._finishCrossed(vec(0, 0, 0), false)
local finishCrossed = dragDirOk and dragNormal and M._finishCrossed(vec(0, 402, 0), false)
report("drag_finish_normal_uses_explicit_direction",
  dragDirOk and dragNormal and dragNormal.y > 0.99 and startBehind and finishCrossed,
  string.format("ok=%s err=%s ny=%s behind=%s cross=%s", tostring(dragDirOk),
    tostring(dragDirErr), tostring(dragNormal and dragNormal.y),
    tostring(startBehind), tostring(finishCrossed)))
forcedRoute = nil
end

do
-- One-way links only allow travel inNode -> outNode. The drag picker must
-- follow the legal direction instead of choosing a reverse one-way run that
-- makes routePlanner build a detour.
reset()
local owIds = lineRoad(0, 0, 0, 1100, 25, 1.0)
for _, id in ipairs(owIds) do mapData.nodes[id].links = {} end
for i = 1, #owIds - 1 do
  local a, b = owIds[i], owIds[i + 1]
  mapData.nodes[b].links[a] = { drivability = 1.0, oneWay = true,
    inNode = b, outNode = a }
end
-- A legal reverse edge behind the top start (40 m) so the 35 m grid fits
-- behind the line while the chosen drag run follows the one-way road down.
local topId = owIds[#owIds]
addNode(9001, 0, 1140, 0, 4.0)
mapData.nodes[9001].links[topId] = {
  drivability = 1.0, oneWay = true, inNode = topId, outNode = 9001 }
local okOW, errOW, dataOW, partsOW = pickDrag()
local owSx, owSy = tonumber(partsOW[1]), tonumber(partsOW[2])
local owFx, owFy = tonumber(partsOW[4]), tonumber(partsOW[5])
local helperFwd = M._linkAllowsTravel({ oneWay = true, inNode = 2, outNode = 1 }, 2, 1)
local helperRev = M._linkAllowsTravel({ oneWay = true, inNode = 2, outNode = 1 }, 1, 2)
report("drag_picker_respects_one_way_direction",
  okOW and dataOW ~= "NONE" and owSx and owSy and owFx and owFy
    and owFy < owSy and helperFwd and not helperRev,
  string.format("err=%s data=%s fwd=%s rev=%s", tostring(errOW), tostring(dataOW),
    tostring(helperFwd), tostring(helperRev)))
end

do
-- Pre-start straight is 35 m for drag and duel: a 34.9 m run-up before the
-- only valid start must fail, while exactly 35 m passes.
local function prestartGraph(backLen, forwardLen)
  reset()
  buildStraightMap({
    { 0, 0, 0 },
    { backLen, 0, 0 },
    { backLen + forwardLen, 0, 0 },
  }, 1.0)
end
prestartGraph(34.9, 552.4)
sent = {}
local okD34, errD34 = pcall(M.ke_pick_drag, "")
local d34 = lastSent()
report("drag_prestart_349_rejected",
  okD34 and d34 and d34.name == "ke_send_drag" and d34.data == "NONE",
  string.format("ok=%s data=%s err=%s", tostring(okD34),
    tostring(d34 and d34.data), tostring(errD34)))
prestartGraph(35, 552.4)
sent = {}
local okD35, errD35 = pcall(M.ke_pick_drag, "")
local d35 = lastSent()
local d35Parts = split(d35 and d35.data)
report("drag_prestart_35_accepted",
  okD35 and d35 and d35.name == "ke_send_drag" and d35.data ~= "NONE"
    and #d35Parts == 10 and d35Parts[10] == "A",
  string.format("ok=%s data=%s err=%s", tostring(okD35),
    tostring(d35 and d35.data), tostring(errD35)))

prestartGraph(34.9, 462.4)
sent = {}
local okU34, errU34 = pcall(M.ke_duel_pick_route, "")
local u34 = lastSent()
report("duel_prestart_349_rejected",
  okU34 and u34 and u34.name == "ke_duel_finish" and u34.data == "NONE",
  string.format("ok=%s data=%s err=%s", tostring(okU34),
    tostring(u34 and u34.data), tostring(errU34)))
prestartGraph(35, 462.4)
sent = {}
local okU35, errU35 = pcall(M.ke_duel_pick_route, "")
local u35 = lastSent()
local u35Parts = split(u35 and u35.data)
report("duel_prestart_35_accepted",
  okU35 and u35 and u35.name == "ke_duel_finish" and u35.data ~= "NONE"
    and #u35Parts == 10 and u35Parts[10] == "A",
  string.format("ok=%s data=%s err=%s", tostring(okU35),
    tostring(u35 and u35.data), tostring(errU35)))
end

do
-- One shared straight-road fixture, two tier rule sets: a ~1.2% slope passes
-- duel tier A (<=1.5%) but rejects drag tier A (<=1%), so drag falls to tier B.
reset()
lineRoad(0, 0, 0, 600, 25, 1.0, function(x, y) return y * 0.012 end)
sent = {}
local okSharedDrag, errSharedDrag = pcall(M.ke_pick_drag, "")
local sharedDrag = lastSent()
local sharedDragParts = split(sharedDrag and sharedDrag.data)
local sharedDragDist = nil
if sharedDragParts[3] and sharedDragParts[6] then
  local sx, sy, sz = tonumber(sharedDragParts[1]), tonumber(sharedDragParts[2]), tonumber(sharedDragParts[3])
  local fx, fy, fz = tonumber(sharedDragParts[4]), tonumber(sharedDragParts[5]), tonumber(sharedDragParts[6])
  if sx and sy and sz and fx and fy and fz then
    sharedDragDist = math.sqrt((fx - sx) ^ 2 + (fy - sy) ^ 2 + (fz - sz) ^ 2)
  end
end
sent = {}
local okSharedDuel, errSharedDuel = pcall(M.ke_duel_pick_route, "")
local sharedDuel = lastSent()
local sharedDuelParts = split(sharedDuel and sharedDuel.data)
local sharedDuelDist = nil
if sharedDuelParts[3] and sharedDuelParts[6] then
  local sx, sy, sz = tonumber(sharedDuelParts[1]), tonumber(sharedDuelParts[2]), tonumber(sharedDuelParts[3])
  local fx, fy, fz = tonumber(sharedDuelParts[4]), tonumber(sharedDuelParts[5]), tonumber(sharedDuelParts[6])
  if sx and sy and sz and fx and fy and fz then
    sharedDuelDist = math.sqrt((fx - sx) ^ 2 + (fy - sy) ^ 2 + (fz - sz) ^ 2)
  end
end
report("drag_duel_shared_fixture_tier_criteria",
  okSharedDrag and sharedDrag and sharedDrag.name == "ke_send_drag"
    and #sharedDragParts == 10 and sharedDragParts[10] == "B"
    and sharedDragDist and math.abs(sharedDragDist - 402.336) < 0.5
    and okSharedDuel and sharedDuel and sharedDuel.name == "ke_duel_finish"
    and #sharedDuelParts == 10 and sharedDuelParts[10] == "A"
    and sharedDuelDist and math.abs(sharedDuelDist - 402.336) < 0.5,
  string.format("drag=%s tier=%s dist=%s err=%s | duel=%s tier=%s dist=%s err=%s",
    tostring(sharedDrag and sharedDrag.data), tostring(sharedDragParts[10]),
    tostring(sharedDragDist), tostring(errSharedDrag),
    tostring(sharedDuel and sharedDuel.data), tostring(sharedDuelParts[10]),
    tostring(sharedDuelDist), tostring(errSharedDuel)))
end

do
-- Drag keeps its 1.8 s budget: with an artificial clock ticking 0.7 s per
-- call it answers NONE quickly, while the same road normally yields a route.
reset()
lineRoad(0, 0, 0, 650, 25, 1.0, function(x, y) return 10 end)
sent = {}
local okNormalDrag = pcall(M.ke_pick_drag, "")
local normalDrag = lastSent()
local normalFound = normalDrag and normalDrag.name == "ke_send_drag"
  and normalDrag.data ~= "NONE"
local realClock = os.clock
local fakeClock = 1000
local clockCalls = 0
os.clock = function()
  clockCalls = clockCalls + 1
  fakeClock = fakeClock + 0.7
  return fakeClock
end
sent = {}
local okDeadline, errDeadline = pcall(M.ke_pick_drag, "")
os.clock = realClock
local deadlineItem = lastSent()
report("drag_picker_deadline_aborts_1_8s",
  okNormalDrag and normalFound and okDeadline and deadlineItem
    and deadlineItem.name == "ke_send_drag" and deadlineItem.data == "NONE"
    and clockCalls < 50,
  string.format("normal=%s dead=%s calls=%d err=%s data=%s",
    tostring(normalFound), tostring(okDeadline), clockCalls, tostring(errDeadline),
    tostring(deadlineItem and deadlineItem.data)))
end

-- ===========================================================================
-- 6. Sprint / rally validation and surface mismatch
-- ===========================================================================
-- A drag route that detours far beyond the straight chord is rejected in
-- ke_prepare and reported to the server instead of being submitted to the cache.
_newDragTest = function()
  reset()
  lineRoad(0, 0, 0, 1100, 25, 1.0)
  forcedRoute = { vec(0, 0, 0), vec(0, 900, 0), vec(0, 402, 0) }
  local dragDetourOk, dragDetourErr = prepareRace("drag", 0, 402, 0, 0, 0, 0,
    { checkpoints = 0, route = forcedRoute })
  local dragDetourRejected = dragDetourOk and countSent("ke_drag_unavailable") == 1
    and countSent("ke_cp_total") == 0 and hasToast("Драг отменён")
  report("drag_detour_route_cancelled", dragDetourRejected,
    string.format("ok=%s err=%s ev=%d cp=%d toast=%s", tostring(dragDetourOk),
      tostring(dragDetourErr), countSent("ke_drag_unavailable"), countSent("ke_cp_total"),
      tostring(hasToast("Драг отменён"))))
  forcedRoute = nil

  -- Sprint with a routePlanner available but no built route must be cancelled,
  -- not turned into a straight-line checkpoint race.
  reset()
  lineRoad(0, 0, 0, 700, 50, 1.0)
  local savedSetupPath = _G.core_groundMarkers.routePlanner.setupPathMulti
  _G.core_groundMarkers.routePlanner.setupPathMulti = function(self) self.path = {} end
  local spNoRouteOk, spNoRouteErr = prepareRace("sprint", 0, 500, 0, 0, 0, 0,
    { checkpoints = 0 })
  _G.core_groundMarkers.routePlanner.setupPathMulti = savedSetupPath
  report("sprint_no_route_cancelled",
    spNoRouteOk and countSent("ke_sprint_unavailable") == 1 and countSent("ke_cp_total") == 0,
    tostring(spNoRouteErr) .. " ev=" .. countSent("ke_sprint_unavailable")
      .. " cp=" .. countSent("ke_cp_total"))
end
_newDragTest()
_newDragTest = nil

-- Sprint/heat_final checkpoints use the same 120 m lag window as rings and a
-- swept segment check so a frame hitch cannot tunnel through a checkpoint.
_newCpTest = function()
  reset()
  lineRoad(0, 0, 0, 1000, 25, 1.0)
  local cpPrepOk, cpPrepErr = prepareRace("sprint", 0, 1000, 0, 0, 0, 0,
    { checkpoints = 1, route = nil })
  local cpMeta = M._cpMeta and M._cpMeta[1]
  local hitForward = cpMeta and M._checkpointHit(1,
    vec(cpMeta.pos.x + cpMeta.dir.x * 1, cpMeta.pos.y + cpMeta.dir.y * 1, cpMeta.pos.z), cpMeta.routeDist - 100)
  local hitFar = cpMeta and M._checkpointHit(1,
    vec(cpMeta.pos.x + cpMeta.dir.x * 1, cpMeta.pos.y + cpMeta.dir.y * 1, cpMeta.pos.z), cpMeta.routeDist - 140)
  local hitHeight = cpMeta and M._checkpointHit(1,
    vec(cpMeta.pos.x, cpMeta.pos.y, cpMeta.pos.z + 7), cpMeta.routeDist)
  local heightDiag = false
  for _, line in ipairs(logs) do
    if tostring(line):find("pick cp:", 1, true) and tostring(line):find("height", 1, true) then
      heightDiag = true
    end
  end
  report("sprint_cp_lag_window_and_height_diag",
    cpPrepOk and cpMeta ~= nil and hitForward == true and hitFar == false
      and hitHeight == false and heightDiag,
    tostring(cpPrepErr) .. " fwd=" .. tostring(hitForward) .. " far=" .. tostring(hitFar)
      .. " h=" .. tostring(hitHeight) .. " diag=" .. tostring(heightDiag))

  -- Swept pass: prev 20 m before the plane, one 0.4 s frame 20 m past it at
  -- >18 m lateral radius (single-point check would miss both sides).
  reset()
  lineRoad(0, 0, 0, 1000, 25, 1.0)
  prepareRace("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
  local meta2 = M._cpMeta and M._cpMeta[1]
  M.ke_countdown("GO")
  if meta2 then
    local dir = meta2.dir or vec(0, 1, 0)
    local prev = vec(meta2.pos.x - dir.x * 20, meta2.pos.y - dir.y * 20, meta2.pos.z)
    local cur = vec(meta2.pos.x + dir.x * 20, meta2.pos.y + dir.y * 20, meta2.pos.z)
    M._racePath.lastAt = meta2.routeDist - 20
    sent = {}
    vehicle = makeVehicle(prev.x, prev.y, prev.z)
    M.onUpdate(0.05)
    local before = countSent("ke_cp")
    sent = {}
    vehicle = makeVehicle(cur.x, cur.y, cur.z)
    M.onUpdate(0.4)
    local sweptHits = countSent("ke_cp")
    local sweptPayload = sentData("ke_cp")[1]
    -- A teleport far past the checkpoint must not count as a swept pass.
    sent = {}
    vehicle = makeVehicle(cur.x + 400, cur.y, cur.z)
    M._cpPrevPos = vec(prev.x, prev.y, prev.z)
    M.onUpdate(0.05)
    local teleportHits = countSent("ke_cp")
    report("sprint_cp_swept_segment_and_teleport_guard",
      before == 0 and sweptHits == 1 and sweptPayload == "1|" .. tostring(#(M._cpMeta or {}))
        and teleportHits == 0,
      string.format("before=%d swept=%d payload=%s tp=%d", before, sweptHits,
        tostring(sweptPayload), teleportHits))
  else
    report("sprint_cp_swept_segment_and_teleport_guard", false, "no checkpoint meta")
  end
end
_newCpTest()
_newCpTest = nil

-- Self-overlapping sprint: the return leg runs parallel to the outgoing leg
-- 2.5 m away and crosses the start. With no anchor yet the first scan used to
-- latch onto the later return leg (routeDist ~1400), so the real CP1 at ~420 m
-- was refused by the 120 m progress window. The initial scan must prefer the
-- earlier leg and CP1 must register while driving the outgoing leg.
do
  reset()
  lineRoad(0, 0, 0, 700, 25, 1.0)
  local overlap = { vec(0, 0, 0) }
  for i = 1, 35 do overlap[#overlap + 1] = vec(i * 20, 0, 0) end
  overlap[#overlap + 1] = vec(700, 2.5, 0)
  for i = 1, 35 do overlap[#overlap + 1] = vec(700 - i * 20, 2.5, 0) end
  for i = 1, 15 do overlap[#overlap + 1] = vec(0, 2.5 - i * 20, 0) end
  for i = 1, 20 do overlap[#overlap + 1] = vec(-i * 20, -297.5, 0) end
  local ovFinish = overlap[#overlap]
  local savedOverlapCheck = M._routeSelfOverlapIssue
  M._routeSelfOverlapIssue = function() return nil end
  local ovPrepOk, ovPrepErr = prepareRace("sprint", ovFinish.x, ovFinish.y, 0, 0, 0.8, 0,
    { checkpoints = 1, route = overlap })
  M._routeSelfOverlapIssue = savedOverlapCheck
  forcedRoute = nil
  local ovMeta = M._cpMeta and M._cpMeta[1]
  local cpAt = ovMeta and ovMeta.routeDist or -1
  local len = M._racePath.len or 0
  M.ke_countdown("GO")
  vehicle = makeVehicle(0, 0.8, 0, 0, 0, 0)
  M.onUpdate(0.5)
  local anchor = M._racePath.lastAt
  local anchorOk = anchor ~= nil and anchor < 100
  local cpHit = false
  for x = 20, math.ceil(cpAt) + 40, 20 do
    vehicle = makeVehicle(x, 0.3, 0, 0, 0, 0)
    M.onUpdate(0.5)
    if countSent("ke_cp") >= 1 then cpHit = true break end
  end
  local ovPayload = sentData("ke_cp")[1]
  report("sprint_self_overlap_start_prefers_early_leg",
    ovPrepOk and ovMeta ~= nil and len > 2000 and cpAt > 200 and cpAt < 700
      and anchorOk and cpHit and ovPayload == "1|" .. tostring(#(M._cpMeta or {})),
    string.format("err=%s len=%.0f cp=%.0f anchor=%s hit=%s payload=%s",
      tostring(ovPrepErr), len, cpAt, tostring(anchor), tostring(cpHit), tostring(ovPayload)))
  -- Teleport to CP2 on the return leg next to the outgoing leg: the anchor
  -- after a teleport must follow the current checkpoint, not a free scan of
  -- the nearest (earlier) leg, or CP2 would be refused by the progress window.
  local tvMeta = M._cpMeta and M._cpMeta[2]
  local tpAnchorOk = false
  if tvMeta and tvMeta.dir then
    M._resetAfterTeleport(3)
    vehicle = makeVehicle(tvMeta.pos.x, tvMeta.pos.y, tvMeta.pos.z, 0, 0, 0)
    M.onUpdate(0.6)
    local tpAt = M._racePath.lastAt
    local hit2 = M._checkpointHit(2,
      vec(tvMeta.pos.x + tvMeta.dir.x, tvMeta.pos.y + tvMeta.dir.y, tvMeta.pos.z))
    tpAnchorOk = tpAt ~= nil and math.abs(tpAt - tvMeta.routeDist) <= 5 and hit2 == true
  end
  report("sprint_self_overlap_teleport_anchor_follows_checkpoint",
    ovPrepOk and tpAnchorOk,
    string.format("tp=%s", tostring(tpAnchorOk)))
  M.ke_stop("")
end

-- Out-and-back routes are rejected for fresh generation, but an already
-- cached/old route still counts a physical checkpoint pass when the matcher
-- lags on the parallel leg and re-anchors to the passed checkpoint.
(function()
  reset()
  lineRoad(0, 0, 0, 700, 25, 1.0)
  local overlap = { vec(0, 0, 0) }
  for i = 1, 35 do overlap[#overlap + 1] = vec(i * 20, 0, 0) end
  overlap[#overlap + 1] = vec(700, 2.5, 0)
  for i = 1, 35 do overlap[#overlap + 1] = vec(700 - i * 20, 2.5, 0) end
  for i = 1, 15 do overlap[#overlap + 1] = vec(0, 2.5 - i * 20, 0) end
  for i = 1, 20 do overlap[#overlap + 1] = vec(-i * 20, -297.5, 0) end
  local ovFinish = overlap[#overlap]
  M._routeSelfOverlapIssue = _G.__realRouteSelfOverlapIssue
  local rejPrepOk, rejPrepErr = prepareRace("sprint", ovFinish.x, ovFinish.y, 0, 0, 0.8, 0,
    { checkpoints = 1, route = overlap })
  M._routeSelfOverlapIssue = function() return nil end
  report("sprint_self_overlap_route_rejected",
    rejPrepOk and countSent("ke_sprint_unavailable") == 1
      and countSent("ke_cp_total") == 0 and hasToast("Спринт отменён"),
    string.format("ok=%s err=%s unavailable=%d cp_total=%d toast=%s",
      tostring(rejPrepOk), tostring(rejPrepErr),
      countSent("ke_sprint_unavailable"), countSent("ke_cp_total"),
      tostring(hasToast("Спринт отменён"))))

  local savedOverlapCheck = M._routeSelfOverlapIssue
  M._routeSelfOverlapIssue = function() return nil end
  local cpPrepOk, cpPrepErr = prepareRace("sprint", ovFinish.x, ovFinish.y, 0, 0, 0.8, 0,
    { checkpoints = 1, route = overlap })
  M._routeSelfOverlapIssue = savedOverlapCheck
  local passOk, passDetail = false, ""
  if cpPrepOk and M._cpMeta and M._cpMeta[1] then
    local cpAt = M._cpMeta[1].routeDist or -1
    M.ke_countdown("GO")
    vehicle = makeVehicle(0, 0.8, 0, 0, 0, 0)
    M.onUpdate(0.5)
    for x = 20, math.ceil(cpAt) + 40, 20 do
      vehicle = makeVehicle(x, 0.3, 0, 0, 0, 0)
      M.onUpdate(0.5)
    end
    local m2 = M._cpMeta and M._cpMeta[2]
    if m2 then
      sent = {}
      M._racePath.lastAt = math.max(0, m2.routeDist - 700)
      M._racePath.lastPos = vec(m2.pos.x, m2.pos.y, m2.pos.z)
      M._routeIdx = 2
      vehicle = makeVehicle(m2.pos.x + m2.dir.x, m2.pos.y + m2.dir.y, m2.pos.z, 0, 0, 0)
      M.onUpdate(0.05)
      local cps = sentData("ke_cp")
      local realign = sentData("ke_cp_realign")[1]
      local wantRemain = (M._racePath.len or 0) - m2.routeDist
      passOk = cps[1] ~= nil and cps[1]:sub(1, 2) == "2|"
        and M._racePath.lastAt ~= nil
        and math.abs(M._racePath.lastAt - m2.routeDist) <= 1
        and tonumber(realign) ~= nil
        and math.abs(tonumber(realign) - wantRemain) <= 2
      passDetail = string.format("cp=%s lastAt=%s want=%.1f idx=%s realign=%s wantRemain=%.1f",
        tostring(cps[1]), tostring(M._racePath.lastAt),
        m2.routeDist, tostring(M._routeIdx), tostring(realign), wantRemain)
    end
  end
  report("sprint_self_overlap_physical_cp_counts_and_reanchors",
    cpPrepOk and passOk, tostring(cpPrepErr) .. " " .. passDetail)
  M.ke_stop("")
end)()

-- Sprint 350 m route is cancelled.
lineRoad(0, 0, 0, 400, 50, 1.0)
local spShortOk, spShortErr = prepareRace("sprint", 0, 350, 0, 0, 0, 0, { checkpoints = 0 })
report("sprint_short_route_cancelled",
  spShortOk and countSent("ke_sprint_unavailable") == 1 and countSent("ke_cp_total") == 0
    and hasToast("Спринт отменён"),
  tostring(spShortErr) .. " ev=" .. countSent("ke_sprint_unavailable") .. " cp=" .. countSent("ke_cp_total"))

-- Sprint 450 m is accepted for a slow car, 450 m cancelled for a 600 hp car.
lineRoad(0, 0, 0, 600, 50, 1.0)
local sp450Ok, sp450Err = prepareRace("sprint", 0, 450, 0, 0, 0, 0, { checkpoints = 0 })
local ok450 = sp450Ok and countSent("ke_sprint_unavailable") == 0 and countSent("ke_cp_total") == 1
lineRoad(0, 0, 0, 600, 50, 1.0)
local spFastOk, spFastErr = prepareRace("sprint", 0, 450, 0, 0, 0, 0, { checkpoints = 0, cfg = "600hp" })
local fastCancel = spFastOk and countSent("ke_sprint_unavailable") == 1
report("sprint_min_400_and_fast_500",
  ok450 and fastCancel,
  string.format("450=%s/%s fast=%s/%s", tostring(ok450), tostring(sp450Err), tostring(fastCancel), tostring(spFastErr)))

-- Valid rally gravel stage 1600 m with straight finish and runoff to 2000 m.
lineRoad(0, 0, 0, 2000, 50, 0.4)
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
sent = {}
toasts = {}
local okRally, errRally = pcall(M.ke_prepare, preparePayload(0, 1600, 0, 0, 0, 0, { checkpoints = 1 }))
report("rally_stage_accepted",
  okRally and countSent("ke_rally_unavailable") == 0 and countSent("ke_cp_total") == 1
    and tonumber(sentData("ke_cp_total")[1] or "0") >= 4,
  tostring(errRally) .. " ev=" .. countSent("ke_rally_unavailable") .. " cp=" .. tostring(sentData("ke_cp_total")[1]))

-- River Highway gravel roads can have drivability 0.2. The runoff check used
-- to require 0.35 and rejected every such rally with "runoff 0"; it must use
-- the same drivable threshold as the gravel picker.
lineRoad(0, 0, 0, 2000, 50, 0.2)
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
sent = {}
toasts = {}
forcedRoute = nil
local okRLow, errRLow = pcall(M.ke_prepare, preparePayload(0, 1600, 0, 0, 0, 0, { checkpoints = 1 }))
report("rally_low_drivability_runoff_accepted",
  okRLow and countSent("ke_rally_unavailable") == 0 and countSent("ke_cp_total") == 1,
  tostring(errRLow) .. " ev=" .. countSent("ke_rally_unavailable")
    .. " why=" .. tostring(sentData("ke_rally_unavailable")[1]))

-- Rally shorter than 1.2 km is cancelled.
lineRoad(0, 0, 0, 1200, 50, 0.4)
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
sent = {}
toasts = {}
local okRShort, errRShort = pcall(M.ke_prepare, preparePayload(0, 800, 0, 0, 0, 0, { checkpoints = 1 }))
report("rally_short_stage_cancelled",
  okRShort and countSent("ke_rally_unavailable") == 1 and countSent("ke_cp_total") == 0
    and hasToast("Ралли отменено"),
  tostring(errRShort) .. " ev=" .. countSent("ke_rally_unavailable"))

-- Rally longer than 6 km is cancelled.
lineRoad(0, 0, 0, 1200, 50, 0.4)
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
sent = {}
toasts = {}
forcedRoute = {}
for i = 0, 325 do forcedRoute[#forcedRoute + 1] = vec(0, i * 20, 0) end
local okRLong, errRLong = pcall(M.ke_prepare, preparePayload(0, 6500, 0, 0, 0, 0, { checkpoints = 1 }))
report("rally_long_stage_cancelled",
  okRLong and countSent("ke_rally_unavailable") == 1 and countSent("ke_cp_total") == 0,
  tostring(errRLong) .. " ev=" .. countSent("ke_rally_unavailable"))

-- Rally finish with a 90-degree corner in the last 60 m is cancelled.
lineRoad(0, 0, 0, 1600, 50, 0.4)
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
sent = {}
toasts = {}
forcedRoute = {}
for i = 0, 72 do forcedRoute[#forcedRoute + 1] = vec(0, i * 20, 0) end
for i = 1, 4 do forcedRoute[#forcedRoute + 1] = vec(i * 20, 1440, 0) end
local okRTurn, errRTurn = pcall(M.ke_prepare, preparePayload(80, 1440, 0, 0, 0, 0, { checkpoints = 1 }))
local turnMsg = sentData("ke_rally_unavailable")[1] or ""
report("rally_curved_finish_cancelled",
  okRTurn and countSent("ke_rally_unavailable") == 1 and turnMsg:find("finish_not_straight", 1, true) ~= nil,
  tostring(errRTurn) .. " ev=" .. countSent("ke_rally_unavailable") .. " why=" .. turnMsg)

-- Rally detour factor > 3 is cancelled.
lineRoad(0, 0, 0, 1600, 50, 0.4)
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
sent = {}
toasts = {}
forcedRoute = {}
for i = 0, 30 do forcedRoute[#forcedRoute + 1] = vec(0, i * 20, 0) end
for i = 1, 30 do forcedRoute[#forcedRoute + 1] = vec(0, 600 - i * 20, 0) end
for i = 1, 20 do forcedRoute[#forcedRoute + 1] = vec(0, i * 20, 0) end
local okRDet, errRDet = pcall(M.ke_prepare, preparePayload(0, 400, 0, 0, 0, 0, { checkpoints = 1 }))
report("rally_detour_cancelled",
  okRDet and countSent("ke_rally_unavailable") == 1 and (sentData("ke_rally_unavailable")[1] == "detour"),
  tostring(errRDet) .. " " .. tostring(sentData("ke_rally_unavailable")[1]))

-- Rally runoff shorter than 80 m is cancelled (road ends at the finish).
lineRoad(0, 0, 0, 1500, 50, 0.4)
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
sent = {}
toasts = {}
forcedRoute = nil
local okRRun, errRRun = pcall(M.ke_prepare, preparePayload(0, 1500, 0, 0, 0, 0, { checkpoints = 1 }))
local runWhy = sentData("ke_rally_unavailable")[1] or ""
report("rally_short_runoff_cancelled",
  okRRun and countSent("ke_rally_unavailable") == 1 and runWhy:find("runoff", 1, true) ~= nil,
  tostring(errRRun) .. " " .. runWhy)

-- Rally length inside hard bounds but outside target warns without cancelling.
lineRoad(0, 0, 0, 1700, 50, 0.4)
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
sent = {}
toasts = {}
forcedRoute = nil
local okRWarn, errRWarn = pcall(M.ke_prepare, preparePayload(0, 1300, 0, 0, 0, 0, { checkpoints = 1 }))
report("rally_outside_target_warns_only",
  okRWarn and countSent("ke_rally_unavailable") == 0 and countSent("ke_cp_total") == 1
    and hasToast("Длина ралли вне цели"),
  tostring(errRWarn) .. " ev=" .. countSent("ke_rally_unavailable") .. " toast=" .. tostring(hasToast("Длина ралли вне цели")))

-- Surface mismatch: gravel requested, only asphalt road exists -> picker
-- reports asphalt and logs a warning so the server can sync the car config.
reset()
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
lineRoad(0, 1000, 0, 2200, 100, 1.0)
sent = {}
toasts = {}
local okMis, errMis = pcall(M.ke_pick_random_finish, "rally_gravel|700|3200")
local misItem = lastSent()
local misParts = split(misItem and misItem.data)
local misLogged = false
for _, line in ipairs(logs) do
  if line:find("surface mismatch", 1, true) then misLogged = true end
end
report("rally_surface_mismatch_logged_and_reported",
  okMis and misItem and misItem.name == "ke_send_pos" and misParts[5] == "asphalt"
    and misLogged and hasToast("Покрытие не совпало"),
  tostring(errMis) .. " data=" .. tostring(misItem and misItem.data) .. " log=" .. tostring(misLogged))

do
-- Rally finish picker: a long straight beats a gently bent road whose local
-- turn is small but only ~60 m stays straight before the bend. The old
-- minSide<30 penalty let the bend into the same pool and cause finish_not_straight.
reset()
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
for i = 0, 10 do addNode(1 + i, 0, 800 + i * 100, 0, 4.0) end
for i = 0, 9 do
  link(1 + i, 2 + i, 0.4)
  link(2 + i, 1 + i, 0.4)
end
local bendPts = { { 250, 1050 }, { 250, 1120 }, { 255, 1180 },
  { 270, 1235 }, { 300, 1280 }, { 345, 1310 } }
for i, p in ipairs(bendPts) do addNode(40 + i, p[1], p[2], 0, 4.0) end
for i = 1, #bendPts - 1 do
  link(40 + i, 40 + i + 1, 0.4)
  link(40 + i + 1, 40 + i, 0.4)
end
sent = {}
toasts = {}
local okLong, errLong = pcall(M.ke_pick_random_finish, "rally_gravel|700|3200")
local longPick = lastSent()
local longParts = split(longPick and longPick.data)
local longX, longY = tonumber(longParts[1]), tonumber(longParts[2])
report("rally_finish_picker_prefers_long_straight",
  okLong and longPick and longPick.name == "ke_send_pos"
    and longX == 0 and longY and longY >= 800 and longY <= 1800,
  tostring(errLong) .. " data=" .. tostring(longPick and longPick.data))
end

do
  reset()
  M.ke_race_format("rally")
  M.ke_rally_surface("gravel")
  local function linearRoute(len)
    local route = {}
    local n = math.max(1, math.ceil(len / 10))
    for i = 0, n do
      local d = len * i / n
      route[#route + 1] = { pos = vec(0, d, 0), dist = d }
    end
    return route
  end
  local okIssue = M._rallyStageIssue(vec(0, 0, 0), vec(0, 1600, 0), linearRoute(1600), 1600)
  local shortIssue = M._rallyStageIssue(vec(0, 0, 0), vec(0, 800, 0), linearRoute(800), 800)
  local longIssue = M._rallyStageIssue(vec(0, 0, 0), vec(0, 6500, 0), linearRoute(6500), 6500)
  local detourIssue = M._rallyStageIssue(vec(0, 1500, 0), vec(0, 1600, 0), linearRoute(1600), 1600)
  report("rally_stage_issue_helper_reasons",
    okIssue == nil
      and shortIssue ~= nil and shortIssue:find("length", 1, true) ~= nil
      and longIssue ~= nil and longIssue:find("length", 1, true) ~= nil
      and detourIssue == "detour",
    string.format("ok=%s short=%s long=%s detour=%s", tostring(okIssue),
      tostring(shortIssue), tostring(longIssue), tostring(detourIssue)))
end

do
  -- Rally start picker tries road candidates and skips a start whose full
  -- route fails the stage rules (here: length 100), choosing the valid one.
  reset()
  lineRoad(0, 0, 0, 2600, 20, 0.4)
  M.ke_race_format("rally")
  M.ke_rally_surface("gravel")
  vehicle = makeVehicle(0, 2500, 0, 0, 1, 0)
  local savedPick = M._rallyStartPool
  M._rallyStartPool = function()
    return {
      { id = 901, pos = vec(0, 2400, 0), dist = 100, dirt = true, rawDirt = true },
      { id = 902, pos = vec(0, 500, 0), dist = 2000, dirt = true, rawDirt = true },
    }
  end
  sent = {}
  toasts = {}
  logs = {}
  local ok, err = pcall(M.ke_pick_random_start, "0.00|2500.00|0.00|1000|4000")
  M._rallyStartPool = savedPick
  local startItem = lastSent()
  local parts = split(startItem and startItem.data)
  local sx, sy = tonumber(parts[1]), tonumber(parts[2])
  report("rally_start_picker_chooses_valid_candidate",
    ok and startItem and startItem.name == "ke_send_start" and parts[1] ~= "NONE"
      and sx == 0 and sy == 500,
    tostring(err) .. " data=" .. tostring(startItem and startItem.data))
end

do
  -- No valid start under the chosen finish: answer NONE with diagnostics and
  -- never fall back to a POI or the current player position.
  reset()
  lineRoad(0, 0, 0, 2600, 20, 0.4)
  M.ke_race_format("rally")
  M.ke_rally_surface("gravel")
  vehicle = makeVehicle(0, 2500, 0, 0, 1, 0)
  local savedPick = M._rallyStartPool
  M._rallyStartPool = function()
    return {
      { id = 903, pos = vec(0, 2400, 0), dist = 100, dirt = true, rawDirt = true },
    }
  end
  sent = {}
  toasts = {}
  logs = {}
  local ok, err = pcall(M.ke_pick_random_start, "0.00|2500.00|0.00|1000|4000")
  M._rallyStartPool = savedPick
  local startItem = lastSent()
  local diag = false
  for _, line in ipairs(logs) do
    if line:find("pick rally: no valid start", 1, true) then diag = true end
  end
  report("rally_start_picker_none_without_valid_start",
    ok and startItem and startItem.name == "ke_send_start"
      and startItem.data == "NONE" and diag,
    tostring(err) .. " data=" .. tostring(startItem and startItem.data)
      .. " diag=" .. tostring(diag))
end

do
-- Mixed junction: a node with three asphalt edges and one short dirt stub must
-- not be classified as a dirt finish. With a pure dirt road elsewhere in the
-- window the picker picks the pure dirt road; with only the junction in the
-- window it answers NONE instead of presenting an asphalt junction as gravel.
reset()
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
for i = 0, 20 do addNode(100 + i, 0, 2000 + i * 100, 0, 4.0) end
for i = 0, 19 do
  link(100 + i, 101 + i, 0.4)
  link(101 + i, 100 + i, 0.4)
end
addNode(10, 200, 1200, 0, 4.0)
addNode(11, 300, 1200, 0, 4.0)
addNode(12, 200, 1300, 0, 4.0)
addNode(13, 200, 1100, 0, 4.0)
addNode(14, 208.4, 1200, 0, 4.0)
link(10, 11, 1.0); link(11, 10, 1.0)
link(10, 12, 1.0); link(12, 10, 1.0)
link(10, 13, 1.0); link(13, 10, 1.0)
link(10, 14, 0.5); link(14, 10, 0.5)
sent = {}
logs = {}
toasts = {}
local okIso, errIso = pcall(M.ke_pick_random_finish, "rally_gravel|1200|1230")
local isoItem = lastSent()
local isoDiag = false
for _, line in ipairs(logs) do
  if tostring(line):find("pick rally: no valid finish", 1, true)
    or tostring(line):find("pick rally: no pure surface road", 1, true) then
    isoDiag = true
  end
end
sent = {}
logs = {}
toasts = {}
if M._pickState then M._pickState.diagKey = ""; M._pickState.diagAt = 0 end
local okFull, errFull = pcall(M.ke_pick_random_finish, "rally_gravel|700|3200")
local fullItem = lastSent()
local fullParts = split(fullItem and fullItem.data)
local fullX, fullY = tonumber(fullParts[1]), tonumber(fullParts[2])
report("rally_mixed_junction_not_dirt_finish",
  okIso and isoItem and isoItem.name == "ke_send_pos" and isoItem.data == "NONE" and isoDiag
    and okFull and fullItem and fullItem.name == "ke_send_pos" and fullItem.data ~= "NONE"
    and fullX == 0 and fullY and fullY >= 2000 and fullY <= 3300
    and fullParts[5] == "gravel",
  string.format("iso=%s/%s diag=%s full=%s x=%s y=%s err=%s/%s",
    tostring(isoItem and isoItem.data), tostring(okIso), tostring(isoDiag),
    tostring(fullItem and fullItem.data), tostring(fullX), tostring(fullY),
    tostring(errIso), tostring(errFull)))
end

do
-- Finish validation before reply: a finish with less than 80 m runoff (or no
-- straight approach) is rejected by the picker itself and NONE is returned.
reset()
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
lineRoad(0, 900, 0, 1050, 10, 0.4)
sent = {}
logs = {}
toasts = {}
local okRun, errRun = pcall(M.ke_pick_random_finish, "rally_gravel|995|1005")
local runItem = lastSent()
local runDiag = false
for _, line in ipairs(logs) do
  if tostring(line):find("pick rally: no valid finish", 1, true) then runDiag = true end
end
report("rally_finish_picker_rejects_short_runoff",
  okRun and runItem and runItem.name == "ke_send_pos" and runItem.data == "NONE"
    and runDiag,
  string.format("ok=%s data=%s diag=%s err=%s", tostring(okRun),
    tostring(runItem and runItem.data), tostring(runDiag), tostring(errRun)))
end

do
-- Finish validation catches a crest in the last 30 m before the finish.
reset()
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
lineRoad(0, 800, 0, 1200, 10, 0.4, function(x, y)
  if math.abs(y - 990) < 0.01 or math.abs(y - 1010) < 0.01 then return 5 end
  return 0
end)
sent = {}
logs = {}
toasts = {}
local okCrest, errCrest = pcall(M.ke_pick_random_finish, "rally_gravel|995|1005")
local crestItem = lastSent()
local crestDiag = false
for _, line in ipairs(logs) do
  if tostring(line):find("pick rally: no valid finish", 1, true) then crestDiag = true end
end
report("rally_finish_picker_rejects_crest",
  okCrest and crestItem and crestItem.name == "ke_send_pos" and crestItem.data == "NONE"
    and crestDiag,
  string.format("ok=%s data=%s diag=%s err=%s", tostring(okCrest),
    tostring(crestItem and crestItem.data), tostring(crestDiag), tostring(errCrest)))
end

do
-- The finish picker must scan past the first 24 candidates: valid pure dirt
-- finishes can sit deeper in the pool on real maps.
reset()
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
lineRoad(0, 0, 0, 4000, 20, 0.4)
local origIssue = M._rallyFinishIssue
local issueCalls = 0
M._rallyFinishIssue = function(pos, item)
  issueCalls = issueCalls + 1
  if issueCalls <= 30 then return "test_reject" end
  return origIssue(pos, item)
end
sent = {}
logs = {}
toasts = {}
local okScan, errScan = pcall(M.ke_pick_random_finish, "rally_gravel|700|3200")
M._rallyFinishIssue = origIssue
local scanItem = lastSent()
report("rally_finish_picker_scans_beyond_24",
  okScan and scanItem and scanItem.name == "ke_send_pos" and scanItem.data ~= "NONE"
    and issueCalls > 30,
  string.format("ok=%s data=%s calls=%d err=%s", tostring(okScan),
    tostring(scanItem and scanItem.data), issueCalls, tostring(errScan)))
end

do
-- A valid pure dirt finish must not be hidden just because it is behind the
-- car heading after the previous race: only the north 150 m stub is ahead
-- and cannot satisfy approach+runoff, the long south road is valid.
reset()
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
for i = 0, 2 do addNode(1 + i, 0, 700 + i * 75, 0, 4.0) end
for i = 0, 1 do
  link(1 + i, 2 + i, 0.4)
  link(2 + i, 1 + i, 0.4)
end
for i = 0, 18 do addNode(20 + i, 0, -800 - i * 100, 0, 4.0) end
for i = 0, 17 do
  link(20 + i, 21 + i, 0.4)
  link(21 + i, 20 + i, 0.4)
end
sent = {}
logs = {}
toasts = {}
local okHead, errHead = pcall(M.ke_pick_random_finish, "rally_gravel|700|3200")
local headItem = lastSent()
local headParts = split(headItem and headItem.data)
local headY = tonumber(headParts[2])
report("rally_finish_picker_ignores_vehicle_heading",
  okHead and headItem and headItem.name == "ke_send_pos" and headItem.data ~= "NONE"
    and headParts[5] == "gravel" and headY and headY < 0,
  string.format("ok=%s data=%s y=%s err=%s", tostring(okHead),
    tostring(headItem and headItem.data), tostring(headY), tostring(errHead)))
end

do
-- Large dirt pool (>24 candidates): the rally start picker no longer collapses
-- the pool to one node; it makes several attempts and finds a valid start.
reset()
lineRoad(0, 0, 0, 3000, 20, 0.4)
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 2500, 0, 0, 1, 0)
local origPool = M._rallyStartPool
local poolCount = 0
M._rallyStartPool = function(...)
  local out = origPool(...)
  poolCount = #out
  return out
end
local origStage = M._rallyStageIssue
local stageCalls = 0
M._rallyStageIssue = function(...)
  stageCalls = stageCalls + 1
  return origStage(...)
end
local origRandom = math.random
math.random = function(a, b)
  if b == nil then return 1 end
  return a
end
sent = {}
toasts = {}
logs = {}
local okBig, errBig = pcall(M.ke_pick_random_start, "0.00|2500.00|0.00|1000|4000")
math.random = origRandom
M._rallyStageIssue = origStage
M._rallyStartPool = origPool
local bigItem = lastSent()
local bigParts = split(bigItem and bigItem.data)
local sx, sy = tonumber(bigParts[1]), tonumber(bigParts[2])
report("rally_start_picker_large_dirt_pool_multiple_attempts",
  okBig and bigItem and bigItem.name == "ke_send_start" and bigItem.data ~= "NONE"
    and poolCount > 24 and stageCalls > 1 and sx == 0 and sy == 1300,
  string.format("ok=%s data=%s pool=%d attempts=%d err=%s",
    tostring(okBig), tostring(bigItem and bigItem.data), poolCount, stageCalls,
    tostring(errBig)))
end

do
-- No pure road on the map (all nodes mixed asphalt+dirt): both rally pickers
-- answer NONE predictably instead of mislabeling a mixed junction.
reset()
M.ke_race_format("rally")
M.ke_rally_surface("gravel")
vehicle = makeVehicle(0, 0, 0, 0, 1, 0)
addNode(1, 1000, 0, 0, 4.0)
addNode(2, 2000, 0, 0, 4.0)
addNode(3, 2000, 1000, 0, 4.0)
addNode(4, 1000, 1000, 0, 4.0)
link(1, 2, 1.0); link(2, 1, 1.0)
link(2, 3, 0.4); link(3, 2, 0.4)
link(3, 4, 1.0); link(4, 3, 1.0)
link(4, 1, 0.4); link(1, 4, 0.4)
sent = {}
logs = {}
toasts = {}
local okNoPureF, errNoPureF = pcall(M.ke_pick_random_finish, "rally_gravel|700|3200")
local noPureFItem = lastSent()
local noPureFDiag = false
for _, line in ipairs(logs) do
  if tostring(line):find("pick rally: no pure surface road", 1, true) then noPureFDiag = true end
end
sent = {}
logs = {}
toasts = {}
if M._pickState then M._pickState.diagKey = ""; M._pickState.diagAt = 0 end
local okNoPureS, errNoPureS = pcall(M.ke_pick_random_start, "1000.00|0.00|0.00|1000|4000")
local noPureSItem = lastSent()
local noPureSDiag = false
for _, line in ipairs(logs) do
  if tostring(line):find("pick rally: no pure surface road", 1, true) then noPureSDiag = true end
end
report("rally_pickers_no_pure_surface_none",
  okNoPureF and noPureFItem and noPureFItem.name == "ke_send_pos"
    and noPureFItem.data == "NONE" and noPureFDiag
    and okNoPureS and noPureSItem and noPureSItem.name == "ke_send_start"
    and noPureSItem.data == "NONE" and noPureSDiag,
  string.format("finish=%s/%s diag=%s start=%s/%s diag=%s err=%s/%s",
    tostring(noPureFItem and noPureFItem.data), tostring(okNoPureF), tostring(noPureFDiag),
    tostring(noPureSItem and noPureSItem.data), tostring(okNoPureS), tostring(noPureSDiag),
    tostring(errNoPureF), tostring(errNoPureS)))
end

-- ===========================================================================
-- 7. Spawn / recover / repair orientation follows the route tangent, not the
--    vector toward the finish.
-- ===========================================================================
local function flatDot(a, b)
  if not a or not b then return 0 end
  local ax, ay = a.x or 0, a.y or 0
  local bx, by = b.x or 0, b.y or 0
  local l = math.sqrt((ax * ax + ay * ay) * (bx * bx + by * by))
  if l < 1e-6 then return 0 end
  return (ax * bx + ay * by) / l
end

-- Curved sprint route: east 200 m, then north 300 m. Finish is mostly north
-- of the start while the first segment heads east.
local curved = {}
for i = 0, 10 do curved[#curved + 1] = vec(i * 20, 0, 0) end
for i = 1, 15 do curved[#curved + 1] = vec(200, i * 20, 0) end
reset()
lineRoad(-100, 0, 250, 0, 25, 1.0)
local curPrepOk, curPrepErr = prepareRace("sprint", 200, 300, 0, 0, 0, 0,
  { checkpoints = 1, slot = 0, route = curved })
vehicle = makeVehicle(500, 500, 0, 0, 0, 0)
M.onUpdate(1.3)
local curTp = lastSafeTeleport
local curDir = lastQuatDir
local finishVec = vec(200, 300, 0):normalized()
report("grid_start_faces_route_tangent_not_finish",
  curPrepOk and curTp ~= nil and lastQuatDir ~= nil
    and flatDot(curDir, vec(1, 0, 0)) > 0.99
    and flatDot(curDir, finishVec) < 0.7,
  string.format("err=%s dir=%.2f,%.2f dotFinish=%.2f", tostring(curPrepErr),
    curDir and curDir.x or 0, curDir and curDir.y or 0, flatDot(curDir, finishVec)))

-- Repair to the start line (no checkpoint passed): outgoing route tangent.
reset()
lineRoad(-100, 0, 250, 0, 25, 1.0)
local cur2Ok = prepareRace("sprint", 200, 300, 0, 0, 0, 0,
  { checkpoints = 1, slot = 0, route = curved })
vehicle = makeVehicle(80, 80, 0, 0, 0, 0)
lastSafeTeleport = nil
M.ke_repair_checkpoint()
local cur2Start = lastSafeTeleport
local cur2Dir = lastQuatDir
report("repair_start_faces_route_not_finish",
  cur2Ok and cur2Start ~= nil and flatDot(cur2Dir, vec(1, 0, 0)) > 0.99
    and flatDot(cur2Dir, finishVec) < 0.7
    and math.abs(cur2Start.pos.x) < 0.5 and math.abs(cur2Start.pos.y) < 0.5,
  string.format("dir=%.2f,%.2f dotFinish=%.2f", cur2Dir and cur2Dir.x or 0,
    cur2Dir and cur2Dir.y or 0, flatDot(cur2Dir, finishVec)))

-- Pass CP1 on the east straight, then recover/repair back to it: the car must
-- face east along the route, not NE toward the finish.
if cur2Ok and #M._cpMeta > 0 then
  local cp1 = M._cpMeta[1]
  local cpDir = vec(1, 0, 0)
  M.ke_countdown("GO")
  vehicle = makeVehicle(cp1.pos.x + cpDir.x * 1, cp1.pos.y + cpDir.y * 1, 0, 0, 0, 0)
  M.onUpdate(0.05)
  local cpPassed = countSent("ke_cp") >= 1
  -- Recovery near the CP anchor (vehicle off route by 30 m).
  vehicle = makeVehicle(cp1.pos.x, cp1.pos.y + 30, 0, 0, 0, 0)
  lastSafeTeleport = nil
  lastQuatDir = nil
  M._recoverUntil = nil
  M.ke_recover_ok("")
  local recTp = lastSafeTeleport
  local recDir = lastQuatDir
  local toFinish = vec(200 - cp1.pos.x, 300 - cp1.pos.y, 0):normalized()
  report("recover_checkpoint_faces_route_not_finish",
    cpPassed and recTp ~= nil and flatDot(recDir, cpDir) > 0.99
      and flatDot(recDir, toFinish) < 0.8
      and math.abs(recTp.pos.y) < 1.0,
    string.format("cpPassed=%s dir=%.2f,%.2f dotFinish=%.2f pos=%.1f,%.1f",
      tostring(cpPassed), recDir and recDir.x or 0, recDir and recDir.y or 0,
      flatDot(recDir, toFinish), recTp and recTp.pos.x or -1, recTp and recTp.pos.y or -1))
  -- Repair back to the last checkpoint.
  M._repairDebounceAt = nil
  vehicle = makeVehicle(200, 200, 0, 0, 0, 0)
  lastSafeTeleport = nil
  lastQuatDir = nil
  M.ke_repair_checkpoint()
  local repTp = lastSafeTeleport
  local repDir = lastQuatDir
  report("repair_checkpoint_faces_route_not_finish",
    repTp ~= nil and flatDot(repDir, cpDir) > 0.99
      and flatDot(repDir, toFinish) < 0.8
      and math.abs(repTp.pos.x - cp1.pos.x) < 1.0 and math.abs(repTp.pos.y) < 1.0,
    string.format("dir=%.2f,%.2f dotFinish=%.2f", repDir and repDir.x or 0,
      repDir and repDir.y or 0, flatDot(repDir, toFinish)))
end

-- Ring: start/repair face the loop's outgoing edge; recovery on the first
-- segment faces forward along the lap (away from the finish/start line).
reset()
buildLoopMap(200, 200, 50)
local ringPrep3, ringPrep3Err = prepareRace("ring", 100, 0, 0, 100, 0, 0,
  { checkpoints = 1, ringLaps = 2 })
local rRoute = M._racePath.route
local rFirst = vec(rRoute[2].pos.x - rRoute[1].pos.x, rRoute[2].pos.y - rRoute[1].pos.y, 0):normalized()
lastSafeTeleport = nil
lastQuatDir = nil
vehicle = makeVehicle(100, 100, 0, 0, 0, 0)
M.ke_repair_checkpoint()
local ringRepStart = lastSafeTeleport
local ringRepDir = lastQuatDir
report("ring_repair_start_faces_loop_tangent",
  ringPrep3 and ringRepStart ~= nil and flatDot(ringRepDir, rFirst) > 0.99,
  string.format("err=%s dot=%.2f dir=%.2f,%.2f first=%.2f,%.2f", tostring(ringPrep3Err),
    flatDot(ringRepDir, rFirst), ringRepDir and ringRepDir.x or 0, ringRepDir and ringRepDir.y or 0,
    rFirst.x, rFirst.y))

M.ke_countdown("GO")
local aheadPos = vec(rRoute[1].pos.x + rFirst.x * 30, rRoute[1].pos.y + rFirst.y * 30, 0)
local perp = vec(-rFirst.y, rFirst.x, 0)
vehicle = makeVehicle(aheadPos.x + perp.x * 5, aheadPos.y + perp.y * 5, 0, 0, 0, 0)
lastSafeTeleport = nil
lastQuatDir = nil
M._recoverUntil = nil
M.onUpdate(0.05)
M.ke_recover_ok("")
local ringRecTp = lastSafeTeleport
local ringRecDir = lastQuatDir
local toFinishRing = vec(100 - (aheadPos.x or 0), 0 - (aheadPos.y or 0), 0)
report("ring_recover_faces_forward_away_from_finish",
  ringRecTp ~= nil and flatDot(ringRecDir, rFirst) > 0.99
    and flatDot(ringRecDir, toFinishRing) < -0.5
    and math.abs(ringRecTp.pos.x - aheadPos.x) < 2 and math.abs(ringRecTp.pos.y - aheadPos.y) < 2,
  string.format("dir=%.2f,%.2f dotFirst=%.2f dotFinish=%.2f pos=%.1f,%.1f",
    ringRecDir and ringRecDir.x or 0, ringRecDir and ringRecDir.y or 0,
    flatDot(ringRecDir, rFirst), flatDot(ringRecDir, toFinishRing),
    ringRecTp and ringRecTp.pos.x or -1, ringRecTp and ringRecTp.pos.y or -1))

-- Ring checkpoint repair uses the stored CP tangent.
if #M._cpMeta > 0 then
  local rcp = M._cpMeta[1]
  lastSafeTeleport = nil
  lastQuatDir = nil
  vehicle = makeVehicle(rcp.pos.x + rcp.dir.x, rcp.pos.y + rcp.dir.y, 0, 0, 0, 0)
  M.onUpdate(0.05)
  local passedRingCp = countSent("ke_cp") >= 1
  M._repairDebounceAt = nil
  vehicle = makeVehicle(50, 50, 0, 0, 0, 0)
  lastSafeTeleport = nil
  lastQuatDir = nil
  M.ke_repair_checkpoint()
  report("ring_repair_checkpoint_faces_route_tangent",
    passedRingCp and lastSafeTeleport ~= nil and flatDot(lastQuatDir, rcp.dir) > 0.99
      and math.abs(lastSafeTeleport.pos.x - rcp.pos.x) < 1
      and math.abs(lastSafeTeleport.pos.y - rcp.pos.y) < 1,
    string.format("passed=%s dot=%.2f", tostring(passedRingCp), flatDot(lastQuatDir, rcp.dir)))
end

-- Without a route the helper falls back to the supplied direction, not silence.
reset()
M._racePath.route = nil
M._racePath.len = 0
local fallbackDir = M._routeTangentAt(vec(0, 0, 0), nil, vec(0, 1, 0))
report("route_tangent_fallback_without_route",
  math.abs(fallbackDir.x) < 0.01 and math.abs(fallbackDir.y - 1) < 0.01,
  string.format("%.2f,%.2f", fallbackDir.x, fallbackDir.y))

-- ===========================================================================
-- 8. Off-route: 35 m enter, 25 m exit, >100 m progress, suppression rules
-- ===========================================================================
local function extraRules()
local offRoute = {}
for i = 0, 50 do offRoute[#offRoute + 1] = vec(0, i * 20, 0) end
lineRoad(0, 0, 0, 1000, 25, 1.0)
local offPrepOk, offPrepErr = prepareRace("sprint", 0, 1000, 0, 0, 0, 0,
  { checkpoints = 0, route = offRoute })
M.ke_fairness_config("penalty|10|3|penalty|20|3")
vehicle = makeVehicle(60, 100, 0, 0, 0, 0)
M.onUpdate(0.5)
report("offroute_suppressed_before_go",
  offPrepOk and M._offRouteSince == nil and countSent("ke_offroute") == 0,
  tostring(offPrepErr) .. " since=" .. tostring(M._offRouteSince)
    .. " sent=" .. countSent("ke_offroute"))

M.ke_countdown("GO")
M.onUpdate(0.05)
sent = {}
toasts = {}
M._clearOffRoute()
vehicle = makeVehicle(30, 100, 0, 0, 0, 0)
M.onUpdate(0.5)
report("offroute_30m_below_threshold",
  M._offRouteSince == nil and countSent("ke_offroute") == 0
    and not hasToast("ВНЕ МАРШРУТА"),
  "since=" .. tostring(M._offRouteSince) .. " toast=" .. tostring(hasToast("ВНЕ МАРШРУТА")))

vehicle = makeVehicle(38, 100, 0, 0, 0, 0)
M.onUpdate(0.5)
local entered38 = M._offRouteSince ~= nil and M._offRouteWarned == false
  and countSent("ke_offroute") == 0
M._offRouteSince = os.clock() - 4
vehicle = makeVehicle(38, 120, 0, 0, 0, 0)
M.onUpdate(0.5)
report("offroute_warns_after_3s_above_35",
  entered38 and M._offRouteWarned == true and countSent("ke_offroute") == 0
    and hasToast("ВНЕ МАРШРУТА"),
  "entered=" .. tostring(entered38) .. " warned=" .. tostring(M._offRouteWarned)
    .. " sent=" .. countSent("ke_offroute") .. " toast=" .. tostring(hasToast("ВНЕ МАРШРУТА")))

vehicle = makeVehicle(38, 190, 0, 0, 0, 0)
M.onUpdate(0.5)
local under100 = countSent("ke_offroute") == 0
vehicle = makeVehicle(38, 200, 0, 0, 0, 0)
M.onUpdate(0.5)
local at100 = countSent("ke_offroute") == 0
vehicle = makeVehicle(38, 201, 0, 0, 0, 0)
M.onUpdate(0.5)
local offMsgItem = nil
for _, it in ipairs(sent) do
  if it.name == "ke_offroute" then offMsgItem = it end
end
local offAdv, offDist = nil, nil
if offMsgItem then offAdv, offDist = tostring(offMsgItem.data):match("^(%d+)|(%d+)$") end
report("offroute_reports_after_100m",
  under100 and at100 and countSent("ke_offroute") == 1 and M._offRouteReported == true
    and offAdv ~= nil and tonumber(offAdv) > 100 and tonumber(offDist) >= 35,
  string.format("under=%s at100=%s sent=%d data=%s", tostring(under100), tostring(at100),
    countSent("ke_offroute"), tostring(offMsgItem and offMsgItem.data)))

vehicle = makeVehicle(25, 201, 0, 0, 0, 0)
M.onUpdate(0.5)
report("offroute_resets_between_20_25m",
  M._offRouteSince == nil and M._offRouteReported == nil and M._offRouteWarned == nil,
  "since=" .. tostring(M._offRouteSince) .. " reported=" .. tostring(M._offRouteReported))

M._recoverUntil = os.clock() + 3
vehicle = makeVehicle(60, 400, 0, 0, 0, 0)
M.onUpdate(0.5)
local graceOk = M._offRouteSince == nil and countSent("ke_offroute") == 1
M._recoverUntil = nil
report("offroute_suppressed_in_recovery_grace", graceOk,
  "since=" .. tostring(M._offRouteSince) .. " sent=" .. countSent("ke_offroute"))

M.ke_fairness_config("off|10|3|penalty|20|3")
toasts = {}
vehicle = makeVehicle(60, 420, 0, 0, 0, 0)
M.onUpdate(0.5)
local cutOffOk = M._offRouteSince == nil and countSent("ke_offroute") == 1
  and not hasToast("ВНЕ МАРШРУТА")
M.ke_fairness_config("penalty|10|3|penalty|20|3")
report("offroute_suppressed_cut_mode_off", cutOffOk,
  "since=" .. tostring(M._offRouteSince) .. " sent=" .. countSent("ke_offroute")
    .. " toast=" .. tostring(hasToast("ВНЕ МАРШРУТА")))

-- Drag and derby do not use cut rules: no off-route tracking at all.
prepareRace("drag", 0, 1000, 0, 0, 0, 0, { checkpoints = 0, route = offRoute })
M.ke_countdown("GO")
M.onUpdate(0.05)
sent = {}
toasts = {}
vehicle = makeVehicle(60, 100, 0, 0, 0, 0)
M.onUpdate(0.5)
local dragOffOk = M._offRouteSince == nil and countSent("ke_offroute") == 0
  and not hasToast("ВНЕ МАРШРУТА")
prepareRace("derby", 0, 1000, 0, 0, 0, 0, { checkpoints = 0, route = offRoute })
M.ke_countdown("GO")
M.onUpdate(0.05)
sent = {}
toasts = {}
vehicle = makeVehicle(60, 100, 0, 0, 0, 0)
M.onUpdate(0.5)
local derbyOffOk = M._offRouteSince == nil and countSent("ke_offroute") == 0
  and not hasToast("ВНЕ МАРШРУТА")
report("offroute_suppressed_in_drag_and_derby", dragOffOk and derbyOffOk,
  string.format("drag=%s derby=%s", tostring(dragOffOk), tostring(derbyOffOk)))

-- ===========================================================================
-- 9. Safe recovery points: straight before corner/junction, fallback to CP/start
-- ===========================================================================
do
reset()
local routeCorner = {}
for i = 0, 10 do routeCorner[#routeCorner + 1] = vec(0, i * 20, 0) end
for i = 1, 10 do routeCorner[#routeCorner + 1] = vec(i * 20, 200, 0) end
lineRoad(0, 0, 0, 300, 25, 1.0)
local cornerOk = prepareRace("sprint", 200, 200, 0, 0, 0, 0,
  { checkpoints = 0, route = routeCorner })
M.ke_countdown("GO")
M.onUpdate(0.05)
M._routeIdx = #M._racePath.route
vehicle = makeVehicle(-30, 230, 0, 0, 0, 0)
lastSafeTeleport = nil
lastQuatDir = nil
M._recoverUntil = nil
M.ke_recover_ok("")
local cTp, cDir = lastSafeTeleport, lastQuatDir
report("recover_corner_rolls_back_before_turn",
  cornerOk and cTp ~= nil and math.abs(cTp.pos.x) < 0.5
    and cTp.pos.y < 199 and cTp.pos.y >= 180
    and flatDot(cDir, vec(0, 1, 0)) > 0.99,
  string.format("pos=%s,%s dir=%s,%s", cTp and cTp.pos.x or -1, cTp and cTp.pos.y or -1,
    cDir and cDir.x or -1, cDir and cDir.y or -1))
end

-- Hairpin (180-degree U-turn at the top): never place the car on the turn.
do
reset()
local routeHairpin = {}
for i = 0, 15 do routeHairpin[#routeHairpin + 1] = vec(0, i * 20, 0) end
for i = 1, 15 do routeHairpin[#routeHairpin + 1] = vec(20, 300 - i * 20, 0) end
lineRoad(0, 0, 0, 320, 20, 1.0)
local hairpinOk = prepareRace("sprint", 20, 0, 0, 0, 0, 0,
  { checkpoints = 0, route = routeHairpin })
M.ke_countdown("GO")
M.onUpdate(0.05)
M._routeIdx = #M._racePath.route
vehicle = makeVehicle(-30, 320, 0, 0, 0, 0)
lastSafeTeleport = nil
lastQuatDir = nil
M._recoverUntil = nil
M.ke_recover_ok("")
local hTp, hDir = lastSafeTeleport, lastQuatDir
report("recover_hairpin_rolls_back_before_turn",
  hairpinOk and hTp ~= nil and math.abs(hTp.pos.x) < 0.5
    and hTp.pos.y < 298 and hTp.pos.y >= 275
    and flatDot(hDir, vec(0, 1, 0)) > 0.99,
  string.format("pos=%s,%s dir=%s,%s", hTp and hTp.pos.x or -1, hTp and hTp.pos.y or -1,
    hDir and hDir.x or -1, hDir and hDir.y or -1))
end

-- Junction at (0,200): keep recovery at least 10 m away from it.
do
reset()
lineRoad(0, 0, 0, 400, 20, 1.0)
addNode(100, 40, 200, 0, 4.0)
addNode(101, -40, 200, 0, 4.0)
local junctionId = nil
for id, node in pairs(mapData.nodes) do
  if node.pos and math.abs(node.pos.x) < 0.01 and math.abs(node.pos.y - 200) < 0.01 then
    junctionId = id
  end
end
if junctionId then
  link(junctionId, 100, 1.0); link(100, junctionId, 1.0)
  link(junctionId, 101, 1.0); link(101, junctionId, 1.0)
end
local routeJunction = {}
for i = 0, 20 do routeJunction[#routeJunction + 1] = vec(0, i * 20, 0) end
local junctionOk = prepareRace("sprint", 0, 400, 0, 0, 0, 0,
  { checkpoints = 0, route = routeJunction })
M.ke_countdown("GO")
M.onUpdate(0.05)
M._routeIdx = #M._racePath.route
vehicle = makeVehicle(-25, 205, 0, 0, 0, 0)
lastSafeTeleport = nil
lastQuatDir = nil
M._recoverUntil = nil
M.ke_recover_ok("")
local jTp, jDir = lastSafeTeleport, lastQuatDir
local junctionDist = jTp and math.sqrt(jTp.pos.x * jTp.pos.x + (jTp.pos.y - 200) ^ 2) or 0
report("recover_avoids_junction_10m",
  junctionOk and junctionId ~= nil and jTp ~= nil and junctionDist > 10
    and math.abs(jTp.pos.x) < 0.5 and flatDot(jDir, vec(0, 1, 0)) > 0.99,
  string.format("junction=%s pos=%s,%s dist=%.1f", tostring(junctionId),
    jTp and jTp.pos.x or -1, jTp and jTp.pos.y or -1, junctionDist))
end

-- Tight circular route (radius 30 m, ~23 deg over +-12 m everywhere): no safe
-- straight exists, so recovery falls back to the last CP, and without a CP to
-- the start. The car is never teleported ahead of the driven progress.
do
reset()
local circleRoute = {}
for i = 0, 340 do
  local a = (i * 5) / 30
  circleRoute[#circleRoute + 1] = vec(30 * math.cos(a), 30 * math.sin(a), 0)
end
local circleFinish = circleRoute[#circleRoute]
lineRoad(-100, -100, 100, -100, 25, 1.0)
local circleOk = prepareRace("sprint", circleFinish.x, circleFinish.y, 0, 30, 0, 0,
  { checkpoints = 1, route = circleRoute })
M.ke_countdown("GO")
M.onUpdate(0.05)
local cpPassed = false
if #M._cpMeta > 0 then
  local cp1 = M._cpMeta[1]
  vehicle = makeVehicle(cp1.pos.x + cp1.dir.x, cp1.pos.y + cp1.dir.y, 0, 0, 0, 0)
  M.onUpdate(0.05)
  cpPassed = countSent("ke_cp") >= 1
  M._routeIdx = 100
  local mid = circleRoute[100]
  vehicle = makeVehicle(mid.x * 1.5, mid.y * 1.5, 0, 0, 0, 0)
  lastSafeTeleport = nil
  lastQuatDir = nil
  M._recoverUntil = nil
  M.ke_recover_ok("")
  local fTp, fDir = lastSafeTeleport, lastQuatDir
  report("recover_no_safe_point_falls_back_to_cp",
    circleOk and cpPassed and fTp ~= nil
      and math.abs(fTp.pos.x - cp1.pos.x) < 0.5 and math.abs(fTp.pos.y - cp1.pos.y) < 0.5
      and flatDot(fDir, cp1.dir) > 0.99,
    string.format("circle=%s cp=%s pos=%s,%s cp1=%s,%s", tostring(circleOk), tostring(cpPassed),
      fTp and fTp.pos.x or -1, fTp and fTp.pos.y or -1, cp1.pos.x, cp1.pos.y))
end
prepareRace("sprint", circleFinish.x, circleFinish.y, 0, 30, 0, 0,
  { checkpoints = 0, route = circleRoute })
M.ke_countdown("GO")
M.onUpdate(0.05)
M._routeIdx = 100
local mid2 = circleRoute[100]
vehicle = makeVehicle(mid2.x * 1.5, mid2.y * 1.5, 0, 0, 0, 0)
lastSafeTeleport = nil
lastQuatDir = nil
M._recoverUntil = nil
M.ke_recover_ok("")
local sTp = lastSafeTeleport
report("recover_no_safe_point_falls_back_to_start",
  sTp ~= nil and math.abs(sTp.pos.x - 30) < 0.5 and math.abs(sTp.pos.y) < 0.5,
  string.format("pos=%s,%s", sTp and sTp.pos.x or -1, sTp and sTp.pos.y or -1))
end
end
extraRules()

-- ===========================================================================
-- 7. Early finish zone / finish gate during a checkpoint race.
-- A route can legitimately pass near the final finish early; the finish gate
-- must stay hidden until every checkpoint is passed, and entering the finish
-- area early must not penalize the driver or report a cut.
-- ===========================================================================
do
  reset()
  lineRoad(0, 0, 1000, 0, 20, 1.0)
  local created = {}
  local dropped = {}
  M._markerState = { checked = true, module = {} }
  M._markerModule = function() return true end
  M._markerCreate = function(kind)
    local marker = {
      kind = kind,
      setToCheckpoint = function() end,
      setMode = function() end,
      clearMarkers = function() end,
      update = function() end,
    }
    created[#created + 1] = { kind = kind }
    return marker
  end
  M._markerApply = function() end
  M._markerDrop = function(key)
    dropped[#dropped + 1] = key
    M._markerState[key] = nil
    M._markerState[key .. "Key"] = nil
  end
  local ok = prepareRace("sprint", 1000, 0, 0, 0, 0, 0, { checkpoints = 1 })
  local hiddenInCountdown = not M._finishMarkerVisible()
  M._markerSync(true)
  hiddenInCountdown = hiddenInCountdown and M._markerState.finish == nil
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  local cpCount = #M._cpMeta
  created = {}
  M._markerSync(true)
  local finishBefore = 0
  for _, item in ipairs(created) do
    if item.kind == "ringMarker" then finishBefore = finishBefore + 1 end
  end
  report("finish_marker_hidden_until_last_checkpoint",
    ok and cpCount > 0 and hiddenInCountdown and M._markerState.finish == nil
      and finishBefore == 0 and not M._finishMarkerVisible()
      and countSent("ke_cp_total") == 1,
    string.format("prep=%s cp=%d countdownHidden=%s finishState=%s finishMarkers=%d visible=%s total=%d",
      tostring(ok), cpCount, tostring(hiddenInCountdown), tostring(M._markerState.finish),
      finishBefore, tostring(M._finishMarkerVisible()), countSent("ke_cp_total")))

  -- Drive along the route; the finish arch appears only after all checkpoints.
  local route = M._racePath and M._racePath.route or {}
  local function driveStraight(step)
    for i = 2, #route do
      local a, b = route[i - 1].pos, route[i].pos
      local dx, dy = b.x - a.x, b.y - a.y
      local dist = math.sqrt(dx * dx + dy * dy)
      local n = math.max(1, math.ceil(dist / step))
      for k = 1, n do
        local t = k / n
        vehicle = makeVehicle(a.x + dx * t, a.y + dy * t, a.z, 0, 0, 0)
        M.onUpdate(0.05)
      end
      if countSent("ke_cp") >= cpCount then break end
    end
  end
  driveStraight(4)
  created = {}
  M._markerSync(true)
  local finishAfter = 0
  for _, item in ipairs(created) do
    if item.kind == "ringMarker" then finishAfter = finishAfter + 1 end
  end
  report("finish_marker_shown_after_last_checkpoint",
    countSent("ke_cp") == cpCount and M._markerState.finish ~= nil
      and M._finishMarkerVisible(),
    string.format("cp=%d/%d finishState=%s finishMarkers=%d visible=%s",
      countSent("ke_cp"), cpCount, tostring(M._markerState.finish), finishAfter,
      tostring(M._finishMarkerVisible())))

  -- A fresh checkpoint race: entering the finish zone early sends no cut and
  -- no arrived, and shows no "finish locked" warning.
  reset()
  lineRoad(0, 0, 1000, 0, 20, 1.0)
  M._markerState = { checked = true, module = {} }
  local prepOk2 = prepareRace("sprint", 1000, 0, 0, 0, 0, 0, { checkpoints = 1 })
  M.ke_countdown("GO")
  M.onUpdate(0.05)
  vehicle = makeVehicle(1000, 0, 0, 0, 0, 0)
  M.onUpdate(0.1)
  M.onUpdate(0.1)
  report("finish_zone_early_does_not_penalize",
    prepOk2 and countSent("ke_cut") == 0 and countSent("ke_arrived") == 0
      and not hasToast("ФИНИШ ЗАКРЫТ") and not hasToast("FINISH LOCKED"),
    string.format("cut=%d arrived=%d toast=%s", countSent("ke_cut"), countSent("ke_arrived"), tostring(hasToast("ФИНИШ ЗАКРЫТ"))))
end

-- ===========================================================================
-- 8. ke_finish_rejected: rollback of a premature local finish.
-- ===========================================================================
do
  reset()
  lineRoad(0, 0, 0, 400, 20, 1.0)
  local prepOk = prepareRace("sprint", 0, 400, 0, 0, 0, 0, { checkpoints = 0 })
  M.ke_countdown("GO")
  sent = {}
  guiEvents = {}
  toasts = {}
  vehicle = makeVehicle(0, 400, 0, 0, 0, 0)
  M.onUpdate(0.1)
  local firstArrived = countSent("ke_arrived")
  local resultShown = false
  for _, ev in ipairs(guiEvents) do
    if ev.name == "KunetskaRaceResult" and ev.payload and ev.payload.show == true then
      resultShown = true
    end
  end
  local localFinishOk = prepOk and firstArrived == 1 and resultShown
    and M._race.localFinished == true and M._race.finishFreeze == true
    and M._arrivedSent == true and (M._finishFreezeUntil or 0) > 0
    and vehicle._cmd and tostring(vehicle._cmd):find("setFreeze(1)", 1, true) ~= nil
  report("finish_rejected_setup_local_finish", localFinishOk,
    string.format("prep=%s arrived=%d result=%s local=%s freeze=%s arrivedFlag=%s cmd=%s",
      tostring(prepOk), firstArrived, tostring(resultShown), tostring(M._race.localFinished),
      tostring(M._race.finishFreeze), tostring(M._arrivedSent), tostring(vehicle._cmd)))

  local finishPosBefore = M._race.finishPos
  local routeBefore = M._racePath.route
  local raceActiveBefore = M._race.raceActive
  local goTimeBefore = M._race.raceGoTime
  sent = {}
  M.ke_finish_rejected("too_fast")
  local lastResultShow = nil
  for i = #guiEvents, 1, -1 do
    if guiEvents[i].name == "KunetskaRaceResult" then
      lastResultShow = guiEvents[i].payload and guiEvents[i].payload.show
      break
    end
  end
  local resetOk = M._race.localFinished == false and M._race.finishFreeze == false
    and M._finishFreezeUntil == nil and M._arrivedSent == nil
    and lastResultShow == false and vehicle._cmd
    and tostring(vehicle._cmd):find("setFreeze(0)", 1, true) ~= nil
  local raceKept = raceActiveBefore == true and M._race.raceActive == true
    and M._race.raceGoTime >= goTimeBefore
    and M._race.finishPos == finishPosBefore
    and M._racePath.route == routeBefore
  local toastSeen = hasToast("Слишком рано") or hasToast("ФИНИШ НЕ ЗАСЧИТАН")
  vehicle = makeVehicle(0, 400, 0, 0, 0, 0)
  M.onUpdate(0.1)
  local secondArrived = countSent("ke_arrived")
  local repeatOk = secondArrived == 1 and M._race.localFinished == true
    and M._race.finishFreeze == true and M._arrivedSent == true
    and vehicle._cmd and tostring(vehicle._cmd):find("setFreeze(1)", 1, true) ~= nil
  report("finish_rejected_resets_and_allows_repeat",
    resetOk and raceKept and toastSeen and repeatOk,
    string.format("reset=%s race=%s toast=%s repeat=%s secondArrived=%d",
      tostring(resetOk), tostring(raceKept), tostring(toastSeen),
      tostring(repeatOk), secondArrived))
  M.ke_stop("")
end

do
  reset()
  toasts = {}
  local okNil, errNil = pcall(M.ke_finish_rejected, nil)
  local okEmpty, errEmpty = pcall(M.ke_finish_rejected, "")
  report("finish_rejected_safe_payload",
    okNil and okEmpty and #toasts > 0
      and M._race.localFinished == false and M._race.finishFreeze == false
      and M._finishFreezeUntil == nil and M._arrivedSent == nil,
    string.format("nil=%s/%s empty=%s/%s toasts=%d",
      tostring(okNil), tostring(errNil), tostring(okEmpty), tostring(errEmpty), #toasts))
end

do
  reset()
  buildLoopMap(250, 250, 50)
  local prepOk = prepareRace("ring", 125, 0, 0, 125, 0, 0,
    { checkpoints = 1, ringLaps = 2 })
  M.ke_countdown("GO")
  M._race.currentCpIdx = #M._race.checkpoints + 1
  M._ringLap = 2
  M._ringLapStart = os.clock() - 5
  M._ringCooldown = 0
  M._racePath.lastAt = math.max(0, (M._racePath.len or 0) - 10)
  local fp = M._race.finishPos
  sent = {}
  guiEvents = {}
  toasts = {}
  vehicle = makeVehicle(fp.x, fp.y, fp.z, 0, 0, 0)
  M.onUpdate(0.05)
  local firstLaps = countSent("ke_lap")
  local finishedHud = false
  for i = #guiEvents, 1, -1 do
    local ev = guiEvents[i]
    if ev.name == "KunetskaRing" and ev.payload then
      finishedHud = ev.payload.show ~= false and ev.payload.finished == true
      break
    end
  end
  local localRingFinish = prepOk and firstLaps == 1
    and M._race.localFinished == true and M._ringActive == false
    and M._race.finishFreeze == true and finishedHud
  M.ke_finish_rejected("cut")
  local runningHud = false
  for i = #guiEvents, 1, -1 do
    local ev = guiEvents[i]
    if ev.name == "KunetskaRing" and ev.payload then
      runningHud = ev.payload.show ~= false and ev.payload.finished == false
        and ev.payload.running == true
      break
    end
  end
  local restored = M._race.localFinished == false and M._race.finishFreeze == false
    and M._finishFreezeUntil == nil and M._arrivedSent == nil
    and M._ringActive == true and M._race.raceActive == true
    and M._racePath.route ~= nil and runningHud
  sent = {}
  M._racePath.lastAt = math.max(0, (M._racePath.len or 0) - 10)
  vehicle = makeVehicle(fp.x, fp.y, fp.z, 0, 0, 0)
  M.onUpdate(0.05)
  local secondLaps = countSent("ke_lap")
  local lapPayload = sentData("ke_lap")[1]
  report("finish_rejected_ring_restores_final_lap",
    prepOk and localRingFinish and restored and secondLaps == 1 and lapPayload == "2|2",
    string.format("prep=%s first=%s restored=%s second=%d payload=%s",
      tostring(prepOk), tostring(localRingFinish),
      tostring(restored), secondLaps, tostring(lapPayload)))
  M.ke_stop("")
end

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(logs, "\n")
