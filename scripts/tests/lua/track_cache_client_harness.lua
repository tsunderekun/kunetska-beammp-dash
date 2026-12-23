-- Client track cache: ke_track chunk assembly/CRC, cached P/CP/START/FINISH
-- application without route builders, fallback on mismatches, one-shot
-- ke_track_submit, old-server path and ring/rally edge cases.
-- Run from the repository root:
--   dofile("scripts/tests/lua/track_cache_client_harness.lua")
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
_G.ColorI = function(r, g, b, a) return { r = r, g = g, b = b, a = a } end
local logs = {}
_G.print = function(msg) logs[#logs + 1] = tostring(msg) end

local sent = {}
_G.TriggerServerEvent = function(name, data)
  sent[#sent + 1] = { name = tostring(name), data = tostring(data) }
end
local eventRegistry = {}
_G.AddEventHandler = function(name, func, source)
  source = source or "@harness"
  local calls = eventRegistry[name]
  if not calls then calls = {}; eventRegistry[name] = calls end
  for index, call in ipairs(calls) do
    if call.source == source then calls[index] = { source = source, func = func }; return end
  end
  calls[#calls + 1] = { source = source, func = func }
end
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
local missionFilename = "/levels/utah/info.json"
_G.getMissionFilename = function() return missionFilename end

local mapData = { nodes = {} }
_G.map = { getMap = function() return mapData end }

local lastSafeTeleport = nil
_G.spawn = {
  safeTeleport = function(v, targetPos, rot, a, b, c, d, resetFlag)
    lastSafeTeleport = { veh = v, pos = targetPos, rot = rot, reset = resetFlag }
    return true
  end,
}

local routePlannerCalls = 0
local routeParamsCalls = 0
local forcedRoute = nil
_G.core_groundMarkers = {
  setPath = function() end,
  routePlanner = {
    setRouteParams = function() routeParamsCalls = routeParamsCalls + 1 end,
    setupPathMulti = function(self, points)
      routePlannerCalls = routePlannerCalls + 1
      local path = {}
      if forcedRoute then
        for _, p in ipairs(forcedRoute) do path[#path + 1] = { pos = vec(p.x, p.y, p.z) } end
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

local builderCalls = { ring = 0, cp = 0 }
local origRing = M._buildRingRoute
M._buildRingRoute = function(...)
  builderCalls.ring = builderCalls.ring + 1
  return origRing(...)
end
local origPlaceCp = M._placeCheckpoints
M._placeCheckpoints = function(...)
  builderCalls.cp = builderCalls.cp + 1
  return origPlaceCp(...)
end

local MAP_PATH = "/levels/utah/info.json"
local MAP_FP = "7f3a1b2c4d5e6f70"
local MAP_SIG = "9a8b7c6d5e4f3a21"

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
  mapData.nodes[id] = { pos = { x = x, y = y, z = z }, radius = radius or 4.0, links = {} }
end
local function link(id, target, driv)
  local node = mapData.nodes[id]
  if node then node.links[target] = { drivability = driv or 1.0 } end
end
local function lineRoad(x0, y0, x1, y1, step)
  mapData.nodes = {}
  local dx, dy = x1 - x0, y1 - y0
  local total = math.sqrt(dx * dx + dy * dy)
  local n = math.max(1, math.floor(total / step + 0.5))
  local ids = {}
  for i = 0, n do
    local t = i / n
    local id = i + 1
    addNode(id, x0 + dx * t, y0 + dy * t, 0, 4.0)
    ids[#ids + 1] = id
  end
  for i = 1, #ids - 1 do link(ids[i], ids[i + 1], 1.0); link(ids[i + 1], ids[i], 1.0) end
end

local function countSent(name)
  local n = 0
  for _, item in ipairs(sent) do if item.name == name then n = n + 1 end end
  return n
end
local function sentData(name)
  local out = {}
  for _, item in ipairs(sent) do if item.name == name then out[#out + 1] = item.data end end
  return out
end
local function hasToast(needle)
  for _, item in ipairs(toasts) do
    if (item.msg .. " " .. item.title):find(needle, 1, true) then return true end
  end
  return false
end

local function clearCounts()
  routePlannerCalls = 0
  routeParamsCalls = 0
  builderCalls.ring = 0
  builderCalls.cp = 0
end

local function resetAll()
  pcall(M.ke_stop, "")
  M._trackReset()
  sent = {}
  logs = {}
  toasts = {}
  messages = {}
  guiEvents = {}
  lastSafeTeleport = nil
  lastQuatDir = nil
  forcedRoute = nil
  missionFilename = MAP_PATH
  M._blockedGraphCache = nil
  M._roadGraphCache = nil
  M._zCache = nil
  M._barrierPtsCache = nil
  M._cpMeta = {}
  M._ringActive = false
  M._preparedRaceId = nil
  M._pickupDecks = nil
  clearCounts()
end

local function preparePayload(fx, fy, fz, sx, sy, sz, opts)
  opts = opts or {}
  local fields = {
    opts.model or "covet", opts.cfg or "base", tostring(opts.seed or 1), "Covet",
    string.format("%.2f", fx), string.format("%.2f", fy), string.format("%.2f", fz),
    tostring(opts.radius or 15),
    "0", "race", opts.hasStart == false and "0" or "1",
    string.format("%.2f", sx or 0), string.format("%.2f", sy or 0), string.format("%.2f", sz or 0),
    "0", "1", tostring(opts.slot or 0), "1",
    "off", opts.powerup or "off", "0", tostring(opts.checkpoints or 0), "disq", "10", "1",
    tostring(opts.ringLaps or 3),
  }
  return table.concat(fields, "|")
end

local function doPrepare(fmt, fx, fy, fz, sx, sy, sz, opts)
  opts = opts or {}
  sent = {}
  logs = {}
  toasts = {}
  messages = {}
  guiEvents = {}
  lastSafeTeleport = nil
  lastQuatDir = nil
  forcedRoute = opts.route or nil
  M._cpMeta = {}
  M._ringActive = false
  M._repairStartChances = 0
  M._repairChancesSeed = nil
  M._repairDebounceAt = nil
  M._recoverUntil = nil
  if fmt then M.ke_race_format(fmt) end
  if fmt == "rally" then
    M.ke_rally_surface(opts.surface or "gravel")
  else
    M.ke_rally_surface("")
  end
  vehicle = makeVehicle(sx or 0, sy or 0, sz or 0, 0, 0, 0, opts.vehicle)
  local ok, err = pcall(M.ke_prepare, preparePayload(fx, fy, fz, sx, sy, sz, opts))
  return ok, err
end

-- ---------- .trk fixtures ----------
local function make_track_text(opts)
  opts = opts or {}
  local fmt = opts.format or "sprint"
  local surface = opts.surface or "asphalt"
  local points = opts.points or { { 0, 0, 0 }, { 0, 1000, 0 } }
  local finish = opts.finish or { 0, 1000, 0 }
  local start = opts.start or { 0, 0, 0 }
  local closed = fmt == "ring"
  local total = 0
  for i = 2, #points do
    local a, b = points[i - 1], points[i]
    total = total + math.sqrt((b[1] - a[1]) ^ 2 + (b[2] - a[2]) ^ 2 + (b[3] - a[3]) ^ 2)
  end
  if closed and #points > 1 then
    local a, b = points[#points], points[1]
    total = total + math.sqrt((b[1] - a[1]) ^ 2 + (b[2] - a[2]) ^ 2 + (b[3] - a[3]) ^ 2)
  end
  local out = {
    "KETRK|1",
    "ID|" .. tostring(opts.id or 5),
    "RACE_ID|" .. tostring(opts.race_id or ""),
    "MAP_PATH|" .. tostring(opts.map_path or MAP_PATH),
    "MAP_FP|" .. tostring(opts.map_fp or MAP_FP),
    "MAP_SIG|" .. tostring(opts.map_sig or MAP_SIG),
    "ALGO|" .. tostring(opts.algo or "ke-route-v1"),
    "FORMAT|" .. fmt,
    "SURFACE|" .. surface,
    "NAME|" .. tostring(opts.name or "Fixture"),
    string.format("FINISH|%.2f|%.2f|%.2f", finish[1], finish[2], finish[3]),
    string.format("START|%.2f|%.2f|%.2f", start[1], start[2], start[3]),
    string.format("RADIUS|%.2f", opts.radius or 15),
    string.format("LENGTH|%.2f", opts.length or total),
    "CLIENT_BUILD|fixture",
  }
  for _, p in ipairs(points) do
    out[#out + 1] = string.format("P|%.2f|%.2f|%.2f", p[1], p[2], p[3])
  end
  for _, cp in ipairs(opts.cps or {}) do
    out[#out + 1] = string.format("CP|%d|%.2f|%.2f|%.2f", cp[1], cp[2], cp[3], cp[4])
  end
  out[#out + 1] = "END"
  return table.concat(out, "\n") .. "\n"
end

local function split_lines(text)
  local body = text:gsub("\r", "")
  if body:sub(-1) == "\n" then body = body:sub(1, -2) end
  local out = {}
  for line in (body .. "\n"):gmatch("(.-)\n") do out[#out + 1] = line end
  return out
end

local function send_none(raceId, fmt, surface)
  M.ke_track(string.format("H|%s|0|%s|%s|ke-route-v1|0|00000000|0",
    raceId, fmt or "sprint", surface or "asphalt"))
end

local function send_track(raceId, trackId, fmt, surface, text, opts)
  opts = opts or {}
  local lines = split_lines(text)
  local chunkSize = opts.chunkSize or 20
  local chunks = {}
  for i = 1, #lines, chunkSize do
    local part = {}
    for j = i, math.min(#lines, i + chunkSize - 1) do part[#part + 1] = lines[j] end
    chunks[#chunks + 1] = table.concat(part, "~")
  end
  local crc = opts.crc or string.format("%08x", M._crc32(text))
  local bytes = opts.bytes or #text
  local parts = opts.parts or #chunks
  local algo = opts.algo or "ke-route-v1"
  M.ke_track(string.format("H|%s|%d|%s|%s|%s|%d|%s|%d",
    raceId, trackId, fmt, surface, algo, parts, crc, bytes))
  local maxIdx = opts.sendChunks or #chunks
  for i = 1, math.min(#chunks, maxIdx) do
    M.ke_track(string.format("C|%s|%d|%s", raceId, i - 1, chunks[i]))
  end
  return chunks
end

local function straightPoints(len, step)
  local out = {}
  local n = math.floor(len / step + 0.5)
  for i = 0, n do out[#out + 1] = { 0, i * step, 0 } end
  return out
end

local function squarePoints()
  -- 100 points around a 250x250 m square, ~10 m step, closed length 1000 m.
  local out = {}
  for i = 0, 24 do out[#out + 1] = { i * 10, 0, 0 } end
  for i = 0, 24 do out[#out + 1] = { 250, i * 10, 0 } end
  for i = 0, 24 do out[#out + 1] = { 250 - i * 10, 250, 0 } end
  for i = 0, 24 do out[#out + 1] = { 0, 250 - i * 10, 0 } end
  return out
end

local sprintPoints = straightPoints(1000, 10)
local sprintText = make_track_text({
  id = 5, format = "sprint", surface = "asphalt",
  points = sprintPoints, finish = { 0, 1000, 0 }, start = { 0, 0, 0 },
  cps = { { 20, 0, 200, 0 }, { 50, 0, 500, 0 }, { 80, 0, 800, 0 } },
})
local ringPoints = squarePoints()
local ringText = make_track_text({
  id = 6, format = "ring", surface = "asphalt",
  points = ringPoints, finish = { 0, 0, 0 }, start = { 0, 0, 0 },
  cps = { { 25, 250, 0, 0 }, { 50, 240, 250, 0 }, { 75, 0, 240, 0 } },
})
local rallyPoints = straightPoints(1600, 10)
local rallyText = make_track_text({
  id = 7, format = "rally", surface = "gravel",
  points = rallyPoints, finish = { 0, 1600, 0 }, start = { 0, 0, 0 },
  cps = { { 80, 0, 800, 0 } },
})

local function collectSubmit()
  local hs, chunks, hCount = {}, {}, 0
  for _, item in ipairs(sent) do
    if item.name == "ke_track_submit" then
      local raw = item.data
      if raw:sub(1, 2) == "H|" then
        hCount = hCount + 1
        local p = {}
        for token in (raw .. "|"):gmatch("([^|]*)|") do p[#p + 1] = token end
        hs[#hs + 1] = p
        if hCount == 1 then chunks = {} end
      elseif raw:sub(1, 2) == "C|" then
        local rid, idx, body = raw:match("^C|([^|]*)|([^|]*)|(.*)$")
        chunks[tonumber(idx) + 1] = body
      end
    end
  end
  if #hs == 0 then return nil end
  local header = hs[#hs]
  local out = {}
  for i = 1, tonumber(header[3]) or 0 do
    if chunks[i] == nil then return nil, header end
    out[i] = chunks[i]
  end
  local joined = table.concat(out, "~")
  local tokens = {}
  for token in (joined .. "~"):gmatch("([^~]*)~") do tokens[#tokens + 1] = token end
  return table.concat(tokens, "\n") .. "\n", header, hCount
end

-- CRC reference value checked by the Python test against zlib.crc32.
client_crc_value = string.format("%08x", M._crc32("123456789"))
report("crc_matches_standard", client_crc_value == "cbf43926", client_crc_value)

-- ---------------------------------------------------------------------------
-- 1. ke_track chunk assembly, CRC, limits and resets.
-- ---------------------------------------------------------------------------
resetAll()
send_track("race-a", 5, "sprint", "asphalt", sprintText, { chunkSize = 20 })
report("chunks_assembled_multi",
  M._track.ready ~= nil and M._track.ready.race_id == "race-a"
    and M._track.ready.format == "sprint" and M._track.ready.map_path == MAP_PATH
    and #M._track.ready.route == #sprintPoints and #M._track.ready.checkpoints == 3,
  tostring(M._track.ready and #M._track.ready.route))

M._trackReset()
send_track("race-bad", 5, "sprint", "asphalt", sprintText, { crc = "deadbeef" })
report("track_bad_crc_rejected", M._track.ready == nil and M._track.incoming == nil, "accepted bad crc")

M._trackReset()
send_track("race-part", 5, "sprint", "asphalt", sprintText, { parts = 99 })
report("track_wrong_parts_rejected", M._track.ready == nil and M._track.incoming == nil, "accepted wrong parts")

M._trackReset()
local partChunks = send_track("race-inc", 5, "sprint", "asphalt", sprintText,
  { parts = 3, chunkSize = 40, sendChunks = 2 })
report("track_incomplete_chunks_pending",
  M._track.ready == nil and M._track.incoming ~= nil and M._track.incoming.received == 2,
  tostring(M._track.incoming and M._track.incoming.received))
M.ke_track("C|race-inc|2|" .. partChunks[3])
report("track_late_chunk_completes",
  M._track.ready ~= nil and #M._track.ready.route == #sprintPoints,
  tostring(M._track.ready and #M._track.ready.route))

M._trackReset()
local dupChunks = send_track("race-dup", 5, "sprint", "asphalt", sprintText,
  { parts = 2, chunkSize = 60, sendChunks = 0 })
M.ke_track("C|race-dup|0|" .. dupChunks[1])
M.ke_track("C|race-dup|0|" .. dupChunks[1])
M.ke_track("C|race-other|1|" .. dupChunks[2])
local dupStateOk = M._track.ready == nil and M._track.incoming ~= nil
  and M._track.incoming.received == 1
M.ke_track("C|race-dup|1|" .. dupChunks[2])
report("track_duplicate_and_foreign_chunks_ignored",
  dupStateOk and M._track.ready ~= nil and #M._track.ready.route == #sprintPoints,
  tostring(M._track.incoming and M._track.incoming.received))

resetAll()
local huge = string.rep("A", 16385)
send_track("race-oversize", 5, "sprint", "asphalt", sprintText, { parts = 2, sendChunks = 0 })
M.ke_track("C|race-oversize|0|" .. huge)
report("track_oversize_chunk_ignored",
  M._track.ready == nil and M._track.incoming ~= nil and M._track.incoming.received == 0,
  tostring(M._track.incoming and M._track.incoming.received))

M._trackReset()
send_none("race-none", "sprint", "asphalt")
report("context_header_parts_zero",
  M._track.race_id == "race-none" and M._track.ready == nil and M._track.incoming == nil,
  tostring(M._track.race_id))

-- ---------------------------------------------------------------------------
-- 2. Cached sprint: route/CP/finish plane/grid/powerups without builders.
-- ---------------------------------------------------------------------------
resetAll()
lineRoad(0, -100, 0, 1100, 25)
M.ke_race_format("sprint")
send_track("race-cached", 5, "sprint", "asphalt", sprintText, { chunkSize = 25 })
clearCounts()
local okC, errC = doPrepare("sprint", 0, 1000, 0, 0, 0, 0,
  { checkpoints = 1, slot = 0, powerup = "arcade" })
local routeC = M._racePath.route
local metaC = M._cpMeta or {}
report("cached_sprint_no_route_builders",
  okC and routePlannerCalls == 0 and routeParamsCalls == 0
    and builderCalls.ring == 0 and builderCalls.cp == 0,
  string.format("err=%s planner=%d params=%d ring=%d cp=%d",
    tostring(errC), routePlannerCalls, routeParamsCalls, builderCalls.ring, builderCalls.cp))
report("cached_sprint_route_and_cp_meta",
  okC and routeC and #routeC > 10 and math.abs((M._racePath.len or 0) - 1000) < 0.5
    and #metaC == 3 and metaC[1].routeDist == 200 and metaC[2].routeDist == 500
    and metaC[3].routeDist == 800 and metaC[1].radius == 18 and metaC[2].radius == 18
    and math.abs(metaC[1].dir.y - 1) < 0.01 and math.abs(metaC[1].pos.y - 200) < 0.1
    and countSent("ke_cp_total") == 1 and sentData("ke_cp_total")[1] == "3"
    and countSent("ke_track_submit") == 0,
  string.format("len=%s meta=%d cpTotal=%s submit=%d", tostring(M._racePath.len), #metaC,
    tostring(sentData("ke_cp_total")[1]), countSent("ke_track_submit")))
local normalC = M._racePath.finishNormal
report("cached_sprint_finish_plane",
  normalC ~= nil and math.abs(normalC.y - 1) < 0.01
    and M._finishCrossed(vec(0, 1000, 0), false) == true
    and M._finishCrossed(vec(0, 997, 0), false) == false
    and M._finishCrossed(vec(15, 1000, 0), false) == false,
  tostring(normalC and (normalC.x .. "," .. normalC.y)))
vehicle = makeVehicle(500, 500, 0, 0, 0, 0)
M.onUpdate(1.3)
report("cached_sprint_grid_and_decks",
  lastSafeTeleport ~= nil and math.abs(lastSafeTeleport.pos.y + 5.5) < 0.3
    and math.abs(math.abs(lastSafeTeleport.pos.x) - 2.2) < 0.3
    and lastQuatDir ~= nil and math.abs(lastQuatDir.y - 1) < 0.05
    and M._pickupDecks ~= nil,
  string.format("tp=%s,%s dir=%s,%s decks=%s",
    lastSafeTeleport and lastSafeTeleport.pos.x or -1,
    lastSafeTeleport and lastSafeTeleport.pos.y or -1,
    lastQuatDir and lastQuatDir.x or 0, lastQuatDir and lastQuatDir.y or 0,
    tostring(M._pickupDecks ~= nil)))
M.ke_countdown("GO")
report("cached_sprint_go_and_cp_trigger",
  countSent("ke_cp_total") == 1,
  "cp_total=" .. tostring(countSent("ke_cp_total")))
-- CP trigger through the cached route.
local cp1 = metaC[1]
sent = {}
vehicle = makeVehicle(cp1.pos.x + cp1.dir.x, cp1.pos.y + cp1.dir.y, 0, 0, 0, 0)
M.onUpdate(0.05)
report("cached_sprint_cp_hit_sends_event",
  countSent("ke_cp") >= 1 and sentData("ke_cp")[1] == "1|3",
  sentData("ke_cp")[1] or "none")
-- Off-route warning still works on the cached route.
M.ke_fairness_config("penalty|10|3|penalty|20|3")
M._offRouteSince = nil
M._offRouteWarned = nil
M._offRouteReported = nil
vehicle = makeVehicle(50, 500, 0, 0, 0, 0)
M.onUpdate(0.5)
local offEntered = M._offRouteSince ~= nil
M._offRouteSince = os.clock() - 4
vehicle = makeVehicle(50, 520, 0, 0, 0, 0)
M.onUpdate(0.5)
report("cached_sprint_offroute_tracks_route",
  offEntered and M._offRouteWarned == true and hasToast("ВНЕ МАРШРУТА"),
  "entered=" .. tostring(offEntered) .. " warned=" .. tostring(M._offRouteWarned))
-- Recover uses the cached route tangent.
vehicle = makeVehicle(30, 500, 0, 0, 0, 0)
lastSafeTeleport = nil
lastQuatDir = nil
M._recoverUntil = nil
M.ke_recover_ok("")
report("cached_sprint_recover_on_route",
  lastSafeTeleport ~= nil and math.abs(lastSafeTeleport.pos.x) < 3
    and lastQuatDir ~= nil and math.abs(lastQuatDir.y - 1) < 0.05,
  string.format("pos=%s,%s dir=%s,%s", lastSafeTeleport and lastSafeTeleport.pos.x or -1,
    lastSafeTeleport and lastSafeTeleport.pos.y or -1,
    lastQuatDir and lastQuatDir.x or 0, lastQuatDir and lastQuatDir.y or 0))

-- ---------------------------------------------------------------------------
-- 3. Cached ring loop: START/FINISH kept, no ring builder, laps still work.
-- ---------------------------------------------------------------------------
resetAll()
M.ke_race_format("ring")
local ringHeading = nil
_G.quatFromDir = function(dir, up)
  ringHeading = dir
  return { x = 0, y = 0, z = 0, w = 1 }
end
send_track("race-ring", 6, "ring", "asphalt", ringText, { chunkSize = 25 })
clearCounts()
local okR, errR = doPrepare("ring", 0, 0, 0, 0, 0, 0, { checkpoints = 1, ringLaps = 3 })
local ringRoute = M._racePath.route
local ringMeta = M._cpMeta or {}
report("cached_ring_no_builders_and_bounds",
  okR and routePlannerCalls == 0 and builderCalls.ring == 0 and builderCalls.cp == 0
    and ringRoute and math.abs((M._racePath.len or 0) - 1000) < 1
    and M._racePath.startPos ~= nil and M._racePath.startPos:distance(vec(0, 0, 0)) < 0.1
    and #ringMeta == 3 and ringMeta[1].radius == 18
    and ringMeta[1].routeDist == 250 and ringMeta[2].routeDist == 500
    and M._ringActive == true,
  string.format("err=%s len=%s meta=%d planner=%d", tostring(errR), tostring(M._racePath.len),
    #ringMeta, routePlannerCalls))
local ringNormal = M._racePath.finishNormal
report("cached_ring_finish_plane",
  ringNormal ~= nil and math.abs(ringNormal.y + 1) < 0.01
    and M._finishCrossed(vec(0, -2, 0), false) == true
    and M._finishCrossed(vec(0, 2, 0), false) == false,
  ringNormal and (ringNormal.x .. "," .. ringNormal.y) or "nil")
M.ke_countdown("GO")
sent = {}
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
for i = 2, #ringRoute do
  driveSegment(ringRoute[i - 1].pos.x, ringRoute[i - 1].pos.y,
    ringRoute[i].pos.x, ringRoute[i].pos.y, 4)
end
local lapPayload = sentData("ke_lap")[1]
report("cached_ring_lap_and_cp_reset",
  countSent("ke_lap") == 1 and lapPayload == "1|3" and countSent("ke_cp") == 3
    and M._ringLap == 2 and countSent("ke_arrived") == 0 and countSent("ke_track_submit") == 0,
  string.format("lap=%s cp=%d ringLap=%s", tostring(lapPayload), countSent("ke_cp"), tostring(M._ringLap)))

-- Applied config finish_radius wins over the .trk RADIUS metadata: a cached
-- library track with RADIUS 15 must still be accepted with prepare radius 25.
resetAll()
send_track("race-ring-radius", 6, "ring", "asphalt", ringText, { chunkSize = 25 })
clearCounts()
local okRingRadius, errRingRadius = doPrepare("ring", 0, 0, 0, 0, 0, 0,
  { checkpoints = 1, radius = 25, ringLaps = 3 })
report("cached_track_accepts_config_finish_radius",
  okRingRadius and M._preparedFinish and M._preparedFinish.radius == 25
    and routePlannerCalls == 0 and M._racePath.route
    and math.abs((M._racePath.len or 0) - 1000) < 1,
  string.format("err=%s radius=%s planner=%d len=%s", tostring(errRingRadius),
    tostring(M._preparedFinish and M._preparedFinish.radius), routePlannerCalls,
    tostring(M._racePath.len)))

-- A cached ring track saved without CP entries gets lap checkpoints generated
-- locally instead of running with an empty checkpoint list.
resetAll()
local ringNoCpText = make_track_text({
  id = 8, format = "ring", surface = "asphalt",
  points = ringPoints, finish = { 0, 0, 0 }, start = { 0, 0, 0 }, cps = {},
})
send_track("race-ring-nocp", 8, "ring", "asphalt", ringNoCpText, { chunkSize = 25 })
clearCounts()
local okRingNoCp, errRingNoCp = doPrepare("ring", 0, 0, 0, 0, 0, 0,
  { checkpoints = 1, ringLaps = 3 })
local ringNoCpMeta = M._cpMeta or {}
report("cached_ring_zero_cp_generated",
  okRingNoCp and M._ringActive == true and #ringNoCpMeta >= 3
    and (tonumber(sentData("ke_cp_total")[#sentData("ke_cp_total")] or "0") or 0) == #ringNoCpMeta,
  string.format("err=%s meta=%d cp_total=%s", tostring(errRingNoCp), #ringNoCpMeta,
    tostring(sentData("ke_cp_total")[#sentData("ke_cp_total")])))

-- ---------------------------------------------------------------------------
-- 4. Cached rally track: surface match, CP radius 20, no builder.
-- ---------------------------------------------------------------------------
resetAll()
lineRoad(0, 0, 0, 1700, 25)
send_track("race-rally", 7, "rally", "gravel", rallyText, { chunkSize = 25 })
clearCounts()
local okRally, errRally = doPrepare("rally", 0, 1600, 0, 0, 0, 0,
  { checkpoints = 1, surface = "gravel" })
local rallyMeta = M._cpMeta or {}
report("cached_rally_surface_and_cp_radius",
  okRally and routePlannerCalls == 0 and builderCalls.cp == 0
    and M._racePath.route and math.abs(M._racePath.len - 1600) < 1
    and #rallyMeta == 1 and rallyMeta[1].radius == 20
    and rallyMeta[1].routeDist == 800 and countSent("ke_track_submit") == 0,
  string.format("err=%s planner=%d meta=%d r=%s", tostring(errRally), routePlannerCalls,
    #rallyMeta, tostring(rallyMeta[1] and rallyMeta[1].radius)))

-- ---------------------------------------------------------------------------
-- 4b. Cached drag and heat_final formats use the same apply path.
-- ---------------------------------------------------------------------------
resetAll()
lineRoad(0, -100, 0, 500, 25)
local dragPoints = straightPoints(400, 10)
dragPoints[#dragPoints + 1] = { 0, 402.34, 0 }
local dragText = make_track_text({
  id = 9, format = "drag", surface = "asphalt",
  points = dragPoints, finish = { 0, 402.34, 0 }, start = { 0, 0, 0 }, cps = {},
})
send_track("race-drag", 9, "drag", "asphalt", dragText, { chunkSize = 25 })
clearCounts()
local okDrag, errDrag = doPrepare("drag", 0, 402.34, 0, 0, 0, 0, { checkpoints = 0 })
report("cached_drag_applies_without_builder",
  okDrag and routePlannerCalls == 0 and builderCalls.cp == 0
    and M._racePath.route and math.abs(M._racePath.len - 402.34) < 0.5
    and #(M._cpMeta or {}) == 0 and M._racePath.grid
    and M._racePath.grid.lateral == 2.5 and countSent("ke_track_submit") == 0,
  string.format("err=%s planner=%d len=%s", tostring(errDrag), routePlannerCalls,
    tostring(M._racePath.len)))

resetAll()
lineRoad(0, -100, 0, 1100, 25)
local heatText = make_track_text({
  id = 10, format = "heat_final", surface = "asphalt",
  points = sprintPoints, finish = { 0, 1000, 0 }, start = { 0, 0, 0 },
  cps = { { 50, 0, 500, 0 } },
})
send_track("race-heat", 10, "heat_final", "asphalt", heatText, { chunkSize = 25 })
clearCounts()
local okHeat, errHeat = doPrepare("heat_final", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
local heatMeta = M._cpMeta or {}
report("cached_heat_final_maps_format",
  okHeat and routePlannerCalls == 0 and builderCalls.cp == 0
    and M._racePath.route and math.abs(M._racePath.len - 1000) < 0.5
    and #heatMeta == 1 and heatMeta[1].radius == 18 and countSent("ke_track_submit") == 0,
  string.format("err=%s planner=%d meta=%d", tostring(errHeat), routePlannerCalls, #heatMeta))

-- ---------------------------------------------------------------------------
-- 5. Validation mismatch falls back to local generation (and submits when
--    the server announced race_id via a header).
-- ---------------------------------------------------------------------------
local function fallbackCase(name, setup, fmt, fx, fy, fz, sx, sy, sz, opts)
  resetAll()
  lineRoad(0, -100, 0, 1100, 25)
  setup()
  clearCounts()
  local ok, err = doPrepare(fmt, fx, fy, fz, sx, sy, sz, opts)
  local submitted = countSent("ke_track_submit") >= 1
  report(name,
    ok and routePlannerCalls > 0 and M._track.active == nil,
    string.format("err=%s planner=%d active=%s submit=%s", tostring(err),
      routePlannerCalls, tostring(M._track.active ~= nil), tostring(submitted)))
end

fallbackCase("fallback_map_mismatch", function()
  missionFilename = "/levels/italy/info.json"
  send_track("race-map", 5, "sprint", "asphalt", sprintText)
end, "sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
missionFilename = MAP_PATH

fallbackCase("fallback_algo_mismatch", function()
  missionFilename = MAP_PATH
  local badAlgo = sprintText:gsub("ALGO|ke%-route%-v1", "ALGO|ke-route-v0")
  send_track("race-algo", 5, "sprint", "asphalt", badAlgo)
end, "sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })

fallbackCase("fallback_format_mismatch", function()
  missionFilename = MAP_PATH
  send_track("race-fmt", 6, "ring", "asphalt", ringText)
end, "sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })

fallbackCase("fallback_surface_mismatch", function()
  missionFilename = MAP_PATH
  local asphaltRally = make_track_text({
    id = 8, format = "rally", surface = "asphalt",
    points = rallyPoints, finish = { 0, 1600, 0 }, start = { 0, 0, 0 },
    cps = { { 80, 0, 800, 0 } },
  })
  send_track("race-surf", 8, "rally", "asphalt", asphaltRally)
end, "rally", 0, 1600, 0, 0, 0, 0, { checkpoints = 1, surface = "gravel" })

fallbackCase("fallback_finish_mismatch", function()
  missionFilename = MAP_PATH
  send_track("race-fin", 5, "sprint", "asphalt", sprintText)
end, "sprint", 0, 900, 0, 0, 0, 0, { checkpoints = 1 })

fallbackCase("fallback_start_mismatch", function()
  missionFilename = MAP_PATH
  send_track("race-start", 5, "sprint", "asphalt", sprintText)
end, "sprint", 0, 1000, 0, 10, 0, 0, { checkpoints = 1 })

fallbackCase("fallback_bad_crc", function()
  missionFilename = MAP_PATH
  send_track("race-crc", 5, "sprint", "asphalt", sprintText, { crc = "12345678" })
end, "sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })

-- ---------------------------------------------------------------------------
-- 6. Local fallback builds .trk and submits once per race with context.
-- ---------------------------------------------------------------------------
resetAll()
lineRoad(0, -100, 0, 1100, 25)
send_none("race-fallback", "sprint", "asphalt")
local okFb, errFb = doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
local submitText, submitHeader, hCount = collectSubmit()
local parsedSubmit = submitText and M._trackParse(submitText) or nil
local cpLines = 0
for line in (submitText or ""):gmatch("[^\n]+") do
  if line:sub(1, 3) == "CP|" then cpLines = cpLines + 1 end
end
local pCount, pOk = 0, true
local prevP = nil
for line in (submitText or ""):gmatch("[^\n]+") do
  if line:sub(1, 2) == "P|" then
    local p = {}
    for token in (line .. "|"):gmatch("([^|]*)|") do p[#p + 1] = token end
    local x, y, z = tonumber(p[2]), tonumber(p[3]), tonumber(p[4])
    if prevP then
      local d = math.sqrt((x - prevP[1]) ^ 2 + (y - prevP[2]) ^ 2 + (z - prevP[3]) ^ 2)
      if d < 5 or d > 12 then pOk = false end
    end
    prevP = { x, y, z }
    pCount = pCount + 1
  end
end
submitted_sprint_text = submitText or ""
report("fallback_submits_valid_trk_once",
  okFb and hCount == 1 and submitHeader ~= nil
    and submitHeader[2] == "race-fallback" and submitHeader[3] == "1"
    and submitHeader[4] == string.format("%08x", M._crc32(submitText))
    and tonumber(submitHeader[5]) == #submitText
    and parsedSubmit ~= nil
    and parsedSubmit.race_id == "race-fallback" and parsedSubmit.format == "sprint"
    and parsedSubmit.surface == "asphalt"
    and parsedSubmit.algo == "ke-route-v1"
    and math.abs(parsedSubmit.finish.y - 1000) < 0.1
    and math.abs(parsedSubmit.start.y) < 0.1
    and pCount > 100 and pCount <= 2000 and pOk
    and cpLines == #M._cpMeta and cpLines > 0,
  string.format("fb=%s h=%s parts=%s text=%s parse=%s p=%d cp=%d pOk=%s",
    tostring(okFb), tostring(hCount), tostring(submitHeader and submitHeader[3]),
    tostring(submitText and #submitText), tostring(parsedSubmit ~= nil), pCount, cpLines, tostring(pOk)))

-- The server repeats the parts=0 context header before a recovery prepare;
-- the same race must still submit only once.
send_none("race-fallback", "sprint", "asphalt")
doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
report("fallback_recovery_header_no_duplicate_submit",
  countSent("ke_track_submit") == 0,
  "submit events=" .. tostring(countSent("ke_track_submit")))

-- Recovery prepare in the same race must not re-submit the same race id.
doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
report("fallback_recovery_no_duplicate_submit",
  countSent("ke_track_submit") == 0,
  "submit events=" .. tostring(countSent("ke_track_submit")))

-- A new race context announces a new race_id and allows one new submit.
send_none("race-fallback-2", "sprint", "asphalt")
local okFb2 = doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
local submitText2, submitHeader2, hCount2 = collectSubmit()
report("fallback_new_race_submits_again",
  okFb2 and hCount2 == 1 and submitHeader2 ~= nil and submitHeader2[2] == "race-fallback-2"
    and submitText2 ~= nil,
  "hCount=" .. tostring(hCount2) .. " race=" .. tostring(submitHeader2 and submitHeader2[2]))

-- Old server (no ke_track at all) keeps the local route without submitting.
resetAll()
lineRoad(0, -100, 0, 1100, 25)
local okOld, errOld = doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
report("old_server_without_ke_track_no_submit",
  okOld and M._racePath.route ~= nil and countSent("ke_track_submit") == 0
    and routePlannerCalls > 0 and M._track.race_id == nil,
  string.format("ok=%s planner=%d submit=%d", tostring(okOld), routePlannerCalls,
    countSent("ke_track_submit")))

-- Cancelled/too-short local route does not submit.
resetAll()
lineRoad(0, 0, 0, 400, 25)
send_none("race-short", "sprint", "asphalt")
local okShort = doPrepare("sprint", 0, 350, 0, 0, 0, 0, { checkpoints = 0 })
report("cancelled_route_no_submit",
  okShort and countSent("ke_sprint_unavailable") == 1 and countSent("ke_track_submit") == 0,
  "short=" .. tostring(okShort) .. " submit=" .. countSent("ke_track_submit"))

-- ---------------------------------------------------------------------------
-- 7. Stale cache from the previous race is discarded on a new context.
-- ---------------------------------------------------------------------------
resetAll()
lineRoad(0, -100, 0, 1100, 25)
send_track("race-old-cache", 5, "sprint", "asphalt", sprintText)
local okOldCache = doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
local cachedUsed = okOldCache and routePlannerCalls == 0
send_none("race-new-context", "sprint", "asphalt")
clearCounts()
sent = {}
local okNew = doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
local _, staleHeader = collectSubmit()
report("stale_cache_not_reused_in_new_race",
  cachedUsed and okNew and routePlannerCalls > 0 and builderCalls.cp > 0
    and staleHeader ~= nil and staleHeader[2] == "race-new-context",
  string.format("cached=%s planner=%d header=%s", tostring(cachedUsed), routePlannerCalls,
    tostring(staleHeader and staleHeader[2])))

-- ---------------------------------------------------------------------------
-- 7b. A prepare without a fresh ke_track header (generate mode / lost stop)
--     drops the old context: no stale cache and no ke_track_submit.
-- ---------------------------------------------------------------------------
resetAll()
lineRoad(0, -100, 0, 1100, 25)
send_track("race-old-cached", 5, "sprint", "asphalt", sprintText)
local okOldCached = doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
local oldCachedUsed = okOldCached and routePlannerCalls == 0
clearCounts()
sent = {}
local okNoHeader, errNoHeader = doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
report("prepare_without_header_clears_context_no_submit",
  oldCachedUsed and okNoHeader and routePlannerCalls > 0 and builderCalls.cp > 0
    and countSent("ke_track_submit") == 0 and M._track.race_id == nil,
  string.format("cached=%s err=%s planner=%d submit=%d race=%s", tostring(oldCachedUsed),
    tostring(errNoHeader), routePlannerCalls, countSent("ke_track_submit"),
    tostring(M._track.race_id)))

-- A malformed header never creates a submit context either.
resetAll()
lineRoad(0, -100, 0, 1100, 25)
M.ke_track("H|race-bad-header|0|sprint|asphalt|ke-route-v1|0|00000000")
local okBadHeader = doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
report("malformed_context_header_no_submit",
  okBadHeader and routePlannerCalls > 0 and countSent("ke_track_submit") == 0
    and M._track.race_id == nil,
  string.format("ok=%s planner=%d submit=%d race=%s", tostring(okBadHeader),
    routePlannerCalls, countSent("ke_track_submit"), tostring(M._track.race_id)))

-- ---------------------------------------------------------------------------
-- 8. Multi-chunk submit for a long route; every chunk <= 16 KiB.
-- ---------------------------------------------------------------------------
resetAll()
M.ke_race_format("sprint")
send_none("race-big", "sprint", "asphalt")
local bigRoute = {}
local bigLen = 0
for i = 0, 1500 do
  local d = i * 10
  bigRoute[i + 1] = { pos = vec(0, d, 0), dist = d }
  if i > 0 then bigLen = d end
end
clearCounts()
sent = {}
M._trackMaybeSubmit("sprint", bigRoute, bigLen, vec(0, 0, 0), vec(0, bigLen, 0), 15)
local bigText, bigHeader, bigH = collectSubmit()
local bigParsed = bigText and M._trackParse(bigText) or nil
local maxChunk = 0
for _, item in ipairs(sent) do
  if item.name == "ke_track_submit" and item.data:sub(1, 2) == "C|" then
    local _, _, body = item.data:match("^C|([^|]*)|([^|]*)|(.*)$")
    local len = body and #body or #item.data
    if len > maxChunk then maxChunk = len end
  end
end
report("submit_multi_chunk_limits",
  bigH == 1 and bigHeader ~= nil and tonumber(bigHeader[3]) > 1
    and maxChunk <= 16384
    and bigText ~= nil and bigParsed ~= nil
    and tonumber(bigHeader[4]) == tonumber(string.format("%08x", M._crc32(bigText)))
    and tonumber(bigHeader[5]) == #bigText,
  string.format("parts=%s max=%d h=%s parsed=%s", tostring(bigHeader and bigHeader[3]),
    maxChunk, tostring(bigH), tostring(bigParsed ~= nil)))

-- ---------------------------------------------------------------------------
-- 9. Track name: ke_race_track sanitize/cap, HUD events, intro/standings,
--    re-emit on ke_uiHudReady and clear on stop.
-- ---------------------------------------------------------------------------
local function lastGui(name)
  for i = #guiEvents, 1, -1 do
    if guiEvents[i].name == name then return guiEvents[i].payload end
  end
  return nil
end

resetAll()
guiEvents = {}
M.ke_race_track("  Jitsi | Like\r\n Name  ")
local trackEv = lastGui("KunetskaRaceTrack")
report("race_track_event_sanitized",
  M._raceTrackLabel == "Jitsi Like Name" and trackEv ~= nil and trackEv.name == "Jitsi Like Name",
  tostring(M._raceTrackLabel) .. "/" .. tostring(trackEv and trackEv.name))
M.ke_race_track(string.rep("x", 95))
report("race_track_event_capped", #M._raceTrackLabel == 80, tostring(#M._raceTrackLabel))
M.ke_race_track("Utah loop")
guiEvents = {}
M.ke_uiHudReady()
local hudReadyTrack = lastGui("KunetskaRaceTrack")
report("race_track_reemitted_on_hud_ready",
  hudReadyTrack ~= nil and hudReadyTrack.name == "Utah loop",
  tostring(hudReadyTrack and hudReadyTrack.name))
guiEvents = {}
M.ke_standings("race|racing|1|7")
local standings = lastGui("KunetskaLeaderboard")
report("race_track_in_standings",
  standings ~= nil and standings.track == "Utah loop",
  tostring(standings and standings.track))

resetAll()
lineRoad(0, -100, 0, 1100, 25)
M.ke_race_track("Utah loop")
doPrepare("sprint", 0, 1000, 0, 0, 0, 0, { checkpoints = 1 })
local intro = lastGui("KunetskaRaceIntro")
report("race_track_in_intro", intro ~= nil and intro.track == "Utah loop",
  tostring(intro and intro.track))

guiEvents = {}
M.ke_stop("")
local stoppedTrack = lastGui("KunetskaRaceTrack")
report("race_track_cleared_on_stop",
  M._raceTrackLabel == "" and stoppedTrack ~= nil and stoppedTrack.name == "",
  tostring(M._raceTrackLabel) .. "/" .. tostring(stoppedTrack and stoppedTrack.name))
M.ke_race_track("")

-- ---------------------------------------------------------------------------
-- 9b. Fresh ring broadcast: apply the authoritative track during countdown.
-- ---------------------------------------------------------------------------
resetAll()
mapData.nodes = {}
local liveLoop = {
  { -50, 0 }, { 0, 0 }, { 50, 0 }, { 100, 0 }, { 150, 0 },
  { 150, 50 }, { 150, 100 }, { 150, 150 }, { 150, 200 },
  { 100, 200 }, { 50, 200 }, { 0, 200 }, { -50, 200 },
  { -50, 150 }, { -50, 100 }, { -50, 50 },
}
for i, p in ipairs(liveLoop) do addNode(i, p[1], p[2], 0, 4.0) end
for i = 1, #liveLoop do
  local j = (i % #liveLoop) + 1
  link(i, j, 1.0); link(j, i, 1.0)
end
M.ke_race_format("ring")
send_none("race-live", "ring", "asphalt")
local okLive, errLive = doPrepare("ring", 0, 0, 0, 0, 0, 0, { checkpoints = 1, ringLaps = 2 })
local localLen = M._racePath.len or 0
sent = {}
send_track("race-live", 0, "ring", "asphalt", ringText, { chunkSize = 25 })
local liveMeta = M._cpMeta or {}
local liveOk = okLive and math.abs(localLen - 800) < 2
  and math.abs((M._racePath.len or 0) - 1000) < 1
  and #liveMeta == 3
  and math.abs(liveMeta[1].pos.x - 250) < 0.1
  and math.abs(liveMeta[2].pos.y - 250) < 0.1
  and M._track.active ~= nil and M._track.ready == nil
  and M._track.submitDoneRaceId == "race-live"
  and countSent("ke_cp_total") >= 1
report("ring_broadcast_applies_authoritative_route", liveOk,
  string.format("err=%s localLen=%.1f liveLen=%.1f meta=%d", tostring(errLive),
    localLen, M._racePath.len or -1, #liveMeta))
-- The grid must follow the authoritative loop tail (not the old local one).
vehicle = makeVehicle(0, -5, 0, 0, 0, 0)
M.onUpdate(0.5)
report("ring_broadcast_reteleports_grid",
  lastSafeTeleport ~= nil and math.abs(lastSafeTeleport.pos.y - 5.5) < 0.6
    and math.abs(lastSafeTeleport.pos.x) <= 2.6,
  string.format("pos=%s,%s", lastSafeTeleport and lastSafeTeleport.pos.x or -1,
    lastSafeTeleport and lastSafeTeleport.pos.y or -1))
M._trackReset()

-- ---------------------------------------------------------------------------
-- 10. Handler surface.
-- ---------------------------------------------------------------------------
report("ke_track_handler_available",
  type(M.ke_track) == "function" and type(M._track) == "table"
    and type(M._trackTakeForPrepare) == "function"
    and type(M.ke_race_track) == "function",
  type(M.ke_track))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(logs, "\n")
