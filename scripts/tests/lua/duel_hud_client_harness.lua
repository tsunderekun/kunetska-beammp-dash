-- Client harness for HUD-driven duels: straight flat route picker (402 m with
-- 201 m fallback and NONE), duel prepare with shared grid teleport/freeze,
-- countdown/GO, no checkpoints/ke_cp_total/track submit, finish plane arrival,
-- Lua-HUD event payloads and the ke_duel_* bridges.
-- Run from the repository root: dofile("scripts/tests/lua/duel_hud_client_harness.lua")
local results, failures = {}, 0
local function report(name, ok, detail)
  if ok then results[#results + 1] = "PASS " .. name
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
local eventRegistry = {}
_G.AddEventHandler = function(name, func, source)
  eventRegistry[name] = eventRegistry[name] or {}
  eventRegistry[name][#eventRegistry[name] + 1] = source or func
end
_G.RemoveEventHandler = function(name, source)
  local list = eventRegistry[name]
  if not list then return end
  for i, item in ipairs(list) do
    if item == source then table.remove(list, i); return end
  end
end
_G.log = nil

local toasts, messages, guiEvents = {}, {}, {}
_G.ui_toast = function(msg, title, kind, opts)
  toasts[#toasts + 1] = { msg = tostring(msg), title = tostring(title), kind = tostring(kind) }
end
_G.ui_message = function(txt, ttl, category, kind)
  messages[#messages + 1] = tostring(txt)
end
_G.guihooks = {
  trigger = function(name, payload)
    guiEvents[#guiEvents + 1] = { name = tostring(name), payload = payload }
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
  local pos = vec(x or 0, y or 0, z or 0)
  local v = {
    _commands = {},
    freeze = nil,
    getPosition = function() return vec(pos.x, pos.y, pos.z) end,
    setPos = function(self, nx, ny, nz) pos = vec(nx, ny, nz) end,
    getDirectionVector = function() return vec(0, 1, 0) end,
    getVelocity = function() return vec(0, 0, 0) end,
    getID = function() return 4242 end,
    getRefNodeId = function() return 0 end,
    getClassName = function() return "BeamNGVehicle" end,
    applyClusterVelocityScaleAdd = function() end,
    queueLuaCommand = function(self, cmd)
      cmd = tostring(cmd)
      self._commands[#self._commands + 1] = cmd
      if cmd:find("setFreeze(1)", 1, true) then self.freeze = 1
      elseif cmd:find("setFreeze(0)", 1, true) then self.freeze = 0 end
    end,
    setPositionRotation = function(self, nx, ny, nz)
      pos = vec(nx, ny, nz)
    end,
  }
  return v
end

local function addNode(id, x, y, z)
  mapData.nodes[id] = { pos = { x = x, y = y, z = z }, links = {}, radius = 4.0 }
end
local function link(id, target, drivability)
  local node = mapData.nodes[id]
  if node then node.links[target] = { drivability = drivability or 1.0 } end
end

local function buildStraightRoad(length, step, rise)
  mapData.nodes = {}
  local count = math.floor(length / step)
  rise = rise or 0
  for i = 0, count do
    addNode(i + 1, 0, i * step, (i * step / math.max(1, length)) * rise)
  end
  for i = 1, count do
    link(i, i + 1, 1.0)
    link(i + 1, i, 1.0)
  end
end

M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

local lastSafeTeleport = nil
_G.spawn = {
  safeTeleport = function(v, targetPos, rot)
    lastSafeTeleport = { veh = v, pos = targetPos, rot = rot }
    if v and v.setPos then v:setPos(targetPos.x, targetPos.y, targetPos.z) end
    return true
  end,
}

_G.core_groundMarkers = {
  setPath = function() end,
  routePlanner = {
    setRouteParams = function() end,
    setupPathMulti = function(self, points)
      local a, b = points[1], points[2]
      local path = {}
      local steps = 20
      for i = 0, steps do
        local t = i / steps
        path[#path + 1] = vec(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t)
      end
      self.path = path
    end,
  },
}

local function resetLogs()
  sent, toasts, messages, guiEvents = {}, {}, {}, {}
end

local function sentFor(name)
  local out = {}
  for _, item in ipairs(sent) do
    if item.name == name then out[#out + 1] = item.data end
  end
  return out
end
local function countSent(name) return #sentFor(name) end
local function lastSent(name)
  local list = sentFor(name)
  return list[#list]
end
local function guiFor(name)
  local out = {}
  for _, item in ipairs(guiEvents) do
    if item.name == name then out[#out + 1] = item.payload end
  end
  return out
end

local function splitFields(text)
  local out = {}
  for token in (tostring(text or "") .. "|"):gmatch("([^|]*)|") do out[#out + 1] = token end
  return out
end

-- ---------------------------------------------------------------------------
-- 1. Straight route picker: 402 m, fallback 201 m, flatness and NONE.
-- ---------------------------------------------------------------------------
buildStraightRoad(650, 25, 0)
resetLogs()
M.ke_duel_pick_route("")
local reply = lastSent("ke_duel_finish")
local parts = splitFields(reply)
local sx, sy, sz = tonumber(parts[1]), tonumber(parts[2]), tonumber(parts[3])
local fx, fy, fz = tonumber(parts[4]), tonumber(parts[5]), tonumber(parts[6])
local dx, dy, length = tonumber(parts[7]), tonumber(parts[8]), tonumber(parts[9])
local finishDist = math.sqrt((fx - sx) ^ 2 + (fy - sy) ^ 2)
report("duel_route_picker_picks_straight_402m",
  reply ~= nil and reply ~= "NONE" and sx == 0 and fx == 0 and sz == 0 and fz == 0
    and math.abs(dy) > 0.99 and math.abs(dx) < 0.01
    and length and math.abs(length - 402.336) < 1.5
    and math.abs(finishDist - length) < 1.5
    and sy >= 20 and fy <= 650,
  tostring(reply))

buildStraightRoad(300, 25, 0)
resetLogs()
M.ke_duel_pick_route("")
local shortReply = lastSent("ke_duel_finish")
local sp = splitFields(shortReply)
local shortStartY, shortFinishY = tonumber(sp[2]), tonumber(sp[5])
local shortLen = tonumber(sp[9])
report("duel_route_picker_falls_back_to_201m",
  shortReply ~= nil and shortReply ~= "NONE"
    and tonumber(sp[1]) == 0 and tonumber(sp[4]) == 0
    and math.abs(tonumber(sp[8]) or 0) > 0.99
    and shortLen and math.abs(shortLen - 201.168) < 1.5
    and shortStartY >= 20 and shortFinishY <= 300,
  tostring(shortReply))

-- A steep straight is rejected (no flat road); no road at all is rejected.
buildStraightRoad(650, 25, 40)
resetLogs()
M.ke_duel_pick_route("")
local steepReply = lastSent("ke_duel_finish")
mapData.nodes = {}
resetLogs()
M.ke_duel_pick_route("")
local emptyReply = lastSent("ke_duel_finish")
report("duel_route_picker_rejects_steep_and_empty",
  steepReply == "NONE" and emptyReply == "NONE",
  "steep=" .. tostring(steepReply) .. " empty=" .. tostring(emptyReply))

-- ---------------------------------------------------------------------------
-- 2. Duel prepare: format, track isolation, shared grid teleport, freeze.
-- ---------------------------------------------------------------------------
local function duelPrepare(slot, sxOff, syOff, fxOff, fyOff)
  local fields = {
    "covet", "base_a", "7", "Covet",
    tostring(fxOff), tostring(fyOff), "0", "15",
    "0", "race", "1",
    tostring(sxOff), tostring(syOff), "0", "0", "1",
    tostring(slot), "0", "off", "off", "0", "0", "freeze5", "10", "1", "3",
  }
  return M.ke_prepare(table.concat(fields, "|"))
end

buildStraightRoad(650, 25, 0)
M.ke_race_format("duel")
local formatOk = M._raceFormatKey == "duel"
local formatPayload = guiFor("KunetskaRaceFormat")
formatOk = formatOk and #formatPayload >= 1
  and formatPayload[#formatPayload].format == "duel"
  and formatPayload[#formatPayload].label == ""

-- Seed an old library track context: a duel prepare must drop it and never
-- send ke_track_submit or ke_cp_total.
M.ke_track("H|oldrace|1|sprint|asphalt|ke-route-v1|0|00000000|0")
resetLogs()
vehicle = makeVehicle(5000, 5000, 0)
lastSafeTeleport = nil
vehicle.freeze = nil
duelPrepare(0, 0, 100, 0, 502.34)
local prepOk = M._track ~= nil and M._track.race_id == nil
  and countSent("ke_cp_total") == 0 and countSent("ke_track_submit") == 0
  and vehicle.freeze == 1
-- Before GO the car must not report a finish even if it sits on the plane.
vehicle:setPos(0, 504, 0)
tick(0.05)
local noArrivalOnGrid = countSent("ke_arrived") == 0
-- Wait out the teleport delay (1.2 s) and check the slot 0 grid point.
tick(1.3)
local tp0 = lastSafeTeleport
local slot0Ok = tp0 ~= nil and math.abs(tp0.pos.x - (-2.2)) < 0.2
  and math.abs(tp0.pos.y - 94.5) < 0.2
  and vehicle.freeze == 1
report("duel_prepare_slot0_teleport_freeze_no_track_or_cp",
  formatOk and prepOk and noArrivalOnGrid and slot0Ok,
  string.format("fmt=%s prep=%s noArrive=%s tp=%s freeze=%s sent=%s",
    tostring(formatOk), tostring(prepOk), tostring(noArrivalOnGrid),
    tp0 and string.format("%.2f,%.2f", tp0.pos.x, tp0.pos.y) or "nil",
    tostring(vehicle.freeze), table.concat(sentFor("ke_cp_total"), ",")))

resetLogs()
vehicle = makeVehicle(5000, 5000, 0)
lastSafeTeleport = nil
duelPrepare(1, 0, 100, 0, 502.34)
local noArrivalSlot1 = countSent("ke_arrived") == 0
tick(1.3)
local tp1 = lastSafeTeleport
local slot1Ok = tp1 ~= nil and math.abs(tp1.pos.x - 2.2) < 0.2
  and math.abs(tp1.pos.y - 94.5) < 0.2
report("duel_prepare_slot1_teleport", slot1Ok and noArrivalSlot1,
  tp1 and string.format("%.2f,%.2f", tp1.pos.x, tp1.pos.y) or "nil")

-- ---------------------------------------------------------------------------
-- 3. Countdown 3-2-1-GO: frozen until GO, then finish plane without CP.
-- ---------------------------------------------------------------------------
resetLogs()
vehicle = makeVehicle(5000, 5000, 0)
lastSafeTeleport = nil
duelPrepare(0, 0, 100, 0, 502.34)
tick(1.3)
resetLogs()
M.ke_countdown("3")
M.ke_countdown("2")
M.ke_countdown("1")
local countdownEvents = guiFor("KunetskaRaceCountdown")
local cd3 = countdownEvents[1] and countdownEvents[1].value == "3"
local cd2 = countdownEvents[2] and countdownEvents[2].value == "2"
local cd1 = countdownEvents[3] and countdownEvents[3].value == "1"
vehicle:setPos(0, 503.2, 0)
tick(0.05)
local stillFrozenNoFinish = vehicle.freeze == 1 and countSent("ke_arrived") == 0
M.ke_countdown("GO")
local goEvent = guiFor("KunetskaRaceCountdown")
local goShown = goEvent[#goEvent] and goEvent[#goEvent].value == "GO"
local unfrozen = vehicle.freeze == 0
tick(0.05)
local finishSent = countSent("ke_arrived") == 1
local finishFreeze = vehicle.freeze == 1
local noCp = countSent("ke_cp_total") == 0
report("duel_countdown_go_unfreezes_and_finish_plane_works",
  cd3 and cd2 and cd1 and stillFrozenNoFinish and goShown and unfrozen
    and finishSent and finishFreeze and noCp,
  string.format("cd=%s/%s/%s frozen=%s go=%s unfrozen=%s arrived=%d freeze=%s cp=%d",
    tostring(cd3), tostring(cd2), tostring(cd1), tostring(stillFrozenNoFinish),
    tostring(goShown), tostring(unfrozen), countSent("ke_arrived"),
    tostring(vehicle.freeze), countSent("ke_cp_total")))
local duelResultShown = false
for _, payload in ipairs(guiFor("KunetskaRaceResult")) do
  if payload.show == true then duelResultShown = true end
end
M.ke_stop("stopped")
local resultEvents = guiFor("KunetskaRaceResult")
local duelResultHidden = resultEvents[#resultEvents] ~= nil
  and resultEvents[#resultEvents].show == false
report("duel_finish_suppresses_race_result_overlay",
  not duelResultShown and duelResultHidden,
  string.format("shown=%s events=%d last=%s", tostring(duelResultShown),
    #resultEvents, tostring(resultEvents[#resultEvents] and resultEvents[#resultEvents].show)))

do
  -- A mid-edge duel finish can make the route planner end with a reversed
  -- tail; the finish plane must still follow the explicit start->finish
  -- direction, not trigger on the grid car at the start.
  local rp = core_groundMarkers.routePlanner
  local originalSetup = rp.setupPathMulti
  rp.setupPathMulti = function(self, points)
    local a, b = points[1], points[2]
    local path = {}
    for i = 0, 20 do
      local t = i / 20
      path[#path + 1] = vec(a.x + (b.x - a.x) * t,
        a.y + (b.y - a.y) * t + 60 * t, a.z)
    end
    path[#path + 1] = vec(b.x, b.y, b.z)
    self.path = path
  end
  resetLogs()
  buildStraightRoad(650, 25, 0)
  M.ke_race_format("duel")
  vehicle = makeVehicle(5000, 5000, 0)
  lastSafeTeleport = nil
  duelPrepare(0, 0, 100, 0, 502.34)
  tick(1.3)
  resetLogs()
  vehicle:setPos(0, 100, 0)
  M.ke_countdown("3")
  M.ke_countdown("2")
  M.ke_countdown("1")
  M.ke_countdown("GO")
  tick(0.05)
  local noEarlyFinish = countSent("ke_arrived") == 0
  vehicle:setPos(0, 503.0, 0)
  tick(0.05)
  local finishAtPlane = countSent("ke_arrived") == 1
  report("duel_finish_normal_uses_start_direction_not_reversed_tail",
    noEarlyFinish and finishAtPlane,
    string.format("early=%s finish=%d", tostring(noEarlyFinish), countSent("ke_arrived")))
  rp.setupPathMulti = originalSetup
end

-- ---------------------------------------------------------------------------
-- 4. Lua => HUD events and HUD => server bridges.
-- ---------------------------------------------------------------------------
resetLogs()
M.ke_duel_players("2|Bob~3|Alice~~bad|x~3|Dup")
local playersPayload = guiFor("KunetskaDuelPlayers")[1]
local playersOk = playersPayload and #playersPayload.players == 2
  and playersPayload.players[1].pid == 2 and playersPayload.players[1].name == "Bob"
  and playersPayload.players[2].pid == 3 and playersPayload.players[2].name == "Alice"

M.ke_duel_invite("show|2|Bob|30")
local invShow = guiFor("KunetskaDuelInvite")[1]
local invShowOk = invShow and invShow.show == true and invShow.fromPid == 2
  and invShow.fromName == "Bob" and invShow.seconds == 30
M.ke_duel_invite("hide")
local invHide = guiFor("KunetskaDuelInvite")[2]
local invHideOk = invHide and invHide.show == false

M.ke_duel_status("sent|3|Alice|30")
M.ke_duel_status("accepted|3|Alice")
M.ke_duel_status("declined|Alice")
M.ke_duel_status("expired")
M.ke_duel_status("cancelled|Bob")
M.ke_duel_status("error|Busy now")
local statuses = guiFor("KunetskaDuelStatus")
local statusOk = #statuses == 6
  and statuses[1].status == "sent" and statuses[1].pid == 3
  and statuses[1].name == "Alice" and statuses[1].seconds == 30
  and statuses[2].status == "accepted" and statuses[2].pid == 3
  and statuses[3].status == "declined" and statuses[3].name == "Alice"
  and statuses[4].status == "expired"
  and statuses[5].status == "cancelled" and statuses[5].name == "Bob"
  and statuses[6].status == "error" and statuses[6].message == "Busy now"
  and #toasts >= 4
report("duel_client_event_payloads_to_hud",
  playersOk and invShowOk and invHideOk and statusOk,
  string.format("players=%s inv=%s/%s statuses=%d toasts=%d",
    tostring(playersOk), tostring(invShowOk), tostring(invHideOk),
    #statuses, #toasts))

resetLogs()
local reqOk = ke_duel_request() == true
local chalOk = ke_duel_challenge(3) == true
local badChal = ke_duel_challenge(-5) == false
local respYes = ke_duel_respond(3, 1) == true
local respNo = ke_duel_respond(3, 0) == true
local cancelOk = ke_duel_cancel(3) == true
local sentNames = {}
for i, item in ipairs(sent) do sentNames[i] = item.name .. "=" .. item.data end
local bridgesOk = reqOk and chalOk and badChal and respYes and respNo and cancelOk
  and countSent("ke_duel_request") == 1 and lastSent("ke_duel_request") == ""
  and countSent("ke_duel_challenge") == 1 and lastSent("ke_duel_challenge") == "3"
  and #sentFor("ke_duel_respond") == 2 and sentFor("ke_duel_respond")[1] == "3|1"
  and sentFor("ke_duel_respond")[2] == "3|0"
  and countSent("ke_duel_cancel") == 1 and lastSent("ke_duel_cancel") == "3"
report("duel_client_bridges_to_server", bridgesOk,
  table.concat(sentNames, " | "))

-- Late HUD mount re-emits the cached invite through ke_duelHudReady.
resetLogs()
M.ke_duel_invite("show|4|Carol|25")
resetLogs()
ke_duelHudReady()
local readyPayload = guiFor("KunetskaDuelInvite")[1]
report("duel_hud_ready_reemits_cached_invite",
  readyPayload and readyPayload.show == true and readyPayload.fromPid == 4
    and readyPayload.fromName == "Carol",
  readyPayload and readyPayload.fromName or "nil")

-- Old finish-point picker is gone; the route picker is the only ke_duel_pick_*.
report("old_duel_finish_picker_removed",
  M.ke_duel_pick_finish == nil and type(M.ke_duel_pick_route) == "function",
  tostring(M.ke_duel_pick_finish) .. "/" .. tostring(M.ke_duel_pick_route))

-- ---------------------------------------------------------------------------
-- Picker time budget and adjacency cache: a 325 m road misses 402 m on both
-- tiers and picks 201 m tier A (with the 35 m pre-start and 60 m runoff); the
-- A adjacency built for the 402 m pass is reused instead of rebuilt. A dense
-- graph with a ticking clock aborts inside buildAdj's deadline checks and
-- still answers.
-- ---------------------------------------------------------------------------
do
  buildStraightRoad(325, 25, 0)
  M._roadGraphCache = nil
  resetLogs()
  local savedAllowed = M._nodeAllowed
  local allowedCalls = 0
  M._nodeAllowed = function(...)
    allowedCalls = allowedCalls + 1
    return savedAllowed(...)
  end
  M.ke_duel_pick_route("")
  M._nodeAllowed = savedAllowed
  local cachedReply = lastSent("ke_duel_finish")
  local cachedParts = splitFields(cachedReply)
  report("duel_picker_caches_adj_per_tier",
    cachedReply ~= nil and cachedReply ~= "NONE"
      and cachedParts[9] and math.abs(tonumber(cachedParts[9]) - 201.168) < 1.5
      and cachedParts[10] == "A"
      and allowedCalls > 0 and allowedCalls <= 70,
    string.format("reply=%s calls=%d", tostring(cachedReply), allowedCalls))
end

do
  buildStraightRoad(80 * 25, 25, 0)
  mapData.nodes = {}
  for i = 1, 80 do
    addNode(i, 0, (i - 1) * 25, 0)
  end
  for i = 1, 80 do
    for j = 1, 80 do
      if i ~= j then link(i, j, 1.0) end
    end
  end
  M._roadGraphCache = nil
  resetLogs()
  local savedClock = os.clock
  local savedAllowed = M._nodeAllowed
  local allowedCalls, clockCalls = 0, 0
  os.clock = function()
    clockCalls = clockCalls + 1
    clock = clock + 0.7
    return clock
  end
  M._nodeAllowed = function(...)
    allowedCalls = allowedCalls + 1
    return savedAllowed(...)
  end
  M.ke_duel_pick_route("")
  os.clock = savedClock
  M._nodeAllowed = savedAllowed
  local deadlineReply = lastSent("ke_duel_finish")
  report("duel_picker_deadline_aborts_early",
    deadlineReply ~= nil and deadlineReply == "NONE"
      and allowedCalls < 1000 and clockCalls < 100,
    string.format("reply=%s allowed=%d clocks=%d",
      tostring(deadlineReply), allowedCalls, clockCalls))
end

results_text = table.concat(results, "\n")
results_fail = failures
prints_text = table.concat(logs, "\n")
