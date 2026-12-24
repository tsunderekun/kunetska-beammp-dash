-- Loads the real client extension with a mock BeamNG environment and exercises
-- the player car-pick protocol: ke_car_pick parsing, HUD payloads, expiry,
-- late-mount re-emit and the ke_send_car global bridge.
-- Run from the repository root:
--   dofile("scripts/tests/lua/car_pick_client_harness.lua")
-- No game client and no real server are needed.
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
_G.quatFromDir = function() return vec(0, 0, 0) end
_G.ColorF = function(r, g, b, a) return { r = r, g = g, b = b, a = a } end
_G.print = function() end

local sent = {}
_G.TriggerServerEvent = function(name, data)
  sent[#sent + 1] = { name = tostring(name), data = tostring(data) }
end

local eventRegistry = {}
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

local carPickEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    if name == "KunetskaCarPick" then
      carPickEvents[#carPickEvents + 1] = payload
    end
  end,
}

_G.be = { getPlayerVehicle = function() return nil end }
_G.getCameraTransform = function() return nil end
_G.map = { getMap = function() return { nodes = {} } end }
_G.scenetree = {
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
}

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

-- Controllable clocks: the protocol stores a deadline from os.time() and
-- throttles its tick with os.clock().
local now = 2000000
local clock = 100
os.time = function() return now end
os.clock = function() return clock end

local function lastPick()
  return carPickEvents[#carPickEvents]
end

local function sentFor(name)
  local out = {}
  for _, item in ipairs(sent) do
    if item.name == name then out[#out + 1] = item.data end
  end
  return out
end

local function findModel(payload, model)
  if not payload or type(payload.models) ~= "table" then return nil end
  for _, entry in ipairs(payload.models) do
    if entry.model == model then return entry end
  end
  return nil
end

-- 1. show|<seq>|<seconds>|<model>|<name>~... parses into the HUD payload and
-- stores the active window.
carPickEvents = {}
M.ke_car_pick("show|7|20|covet|Ibishu Covet~hopper|SBR Hopper~mod_x|Mod Car")
local pick = lastPick()
local covet = findModel(pick, "covet")
local hopper = findModel(pick, "hopper")
local modX = findModel(pick, "mod_x")
report("car_pick_show_payload",
  pick ~= nil and pick.show == true and pick.seq == "7" and pick.seconds == 20
    and type(pick.models) == "table" and #pick.models == 3
    and covet ~= nil and covet.name == "Ibishu Covet"
    and hopper ~= nil and hopper.name == "SBR Hopper"
    and modX ~= nil and modX.name == "Mod Car"
    and M._carPick.show == true and M._carPick.seq == "7"
    and M._carPick.deadline == now + 20
    and M._carPick.sent == false,
  pick and string.format("show=%s seq=%s sec=%s n=%s", tostring(pick.show),
    tostring(pick.seq), tostring(pick.seconds),
    tostring(pick.models and #pick.models)))

-- 2. Seconds are clamped to 1..120; a missing name falls back to the model.
carPickEvents = {}
M.ke_car_pick("show|8|999|covet|Ibishu Covet")
pick = lastPick()
local clampOk = pick ~= nil and pick.show == true and pick.seq == "8"
  and pick.seconds == 120 and #pick.models == 1
  and pick.models[1].model == "covet" and pick.models[1].name == "Ibishu Covet"
M.ke_car_pick("show|9|0.4|covet|")
pick = lastPick()
local minOk = pick ~= nil and pick.show == true and pick.seconds == 1
  and pick.models[1].name == "covet"
report("car_pick_clamps_seconds_and_name",
  clampOk and minOk and M._carPick.seconds == 1,
  pick and string.format("sec=%s clamp=%s min=%s", tostring(pick.seconds),
    tostring(clampOk), tostring(minOk)))

-- 3. hide and invalid/empty payloads close the window safely and emit hide.
M.ke_car_pick("show|10|15|covet|Covet")
carPickEvents = {}
M.ke_car_pick("hide")
local hideOk = lastPick() ~= nil and lastPick().show == false
  and M._carPick.show == false and #M._carPick.models == 0
carPickEvents = {}
M.ke_car_pick("show|bad seq!|15|covet|Covet")
M.ke_car_pick("show|-1|15|covet|Covet")
M.ke_car_pick("show|11|0|covet|Covet")
M.ke_car_pick("show|11|-5|covet|Covet")
M.ke_car_pick("show|11|15|")
M.ke_car_pick("show|11|15|no_name_separator")
M.ke_car_pick("show|11|15")
M.ke_car_pick("garbage")
M.ke_car_pick("")
M.ke_car_pick(nil)
M.ke_car_pick({})
local invalidOk = #carPickEvents >= 11
for _, item in ipairs(carPickEvents) do
  if item.show ~= false then invalidOk = false end
end
report("car_pick_invalid_and_empty_hides",
  hideOk and invalidOk and M._carPick.show == false,
  string.format("hide=%s invalid=%s events=%d", tostring(hideOk),
    tostring(invalidOk), #carPickEvents))

-- 4. ke_send_car sends seq|model once for an offered model before the deadline;
-- unknown models, calls before show and duplicates are ignored.
sent = {}
local beforeShow = ke_send_car("covet")
M.ke_car_pick("show|7|20|covet|Ibishu Covet~hopper|SBR Hopper")
sent = {}
local unknown = ke_send_car("not_offered")
local emptyArg = ke_send_car("")
local nilArg = ke_send_car(nil)
local good = ke_send_car("hopper")
local duplicate = ke_send_car("covet")
local wire = sentFor("ke_send_car")
report("car_pick_wire_payloads",
  beforeShow == false and unknown == false and emptyArg == false and nilArg == false
    and good == true and duplicate == false and #wire == 1 and wire[1] == "7|hopper"
    and M._carPick.sent == true and M._carPick.model == "hopper",
  table.concat(wire, ","))

-- 5. Re-showing the same seq keeps the sent state; a new seq resets it; hide
-- closes the window and rejects late choices.
M.ke_car_pick("show|7|18|covet|Ibishu Covet~hopper|SBR Hopper")
local sameSeqOk = M._carPick.sent == true and M._carPick.model == "hopper"
  and lastPick().sent == true and lastPick().model == "hopper"
  and lastPick().seconds == 18
M.ke_car_pick("show|8|20|covet|Ibishu Covet~hopper|SBR Hopper")
local newSeqOk = M._carPick.sent == false and M._carPick.model == ""
  and lastPick().sent == nil
M.ke_car_pick("hide")
sent = {}
local afterHide = ke_send_car("covet")
report("car_pick_state_and_hide",
  sameSeqOk and newSeqOk and afterHide == false and #sent == 0
    and lastPick() ~= nil and lastPick().show == false and M._carPick.show == false,
  string.format("same=%s new=%s afterHide=%s", tostring(sameSeqOk),
    tostring(newSeqOk), tostring(afterHide)))

-- 6. Expiry via the tick closes the window: late clicks are dropped and the
-- HUD receives show=false.
M.ke_car_pick("show|9|10|covet|Covet")
sent = {}
carPickEvents = {}
now = now + 11
M._carPickTick()
local expiredVote = ke_send_car("covet")
report("car_pick_expiry",
  expiredVote == false and #sent == 0 and M._carPick.show == false
    and lastPick() ~= nil and lastPick().show == false,
  string.format("send=%s sent=%d show=%s events=%d", tostring(expiredVote),
    #sent, tostring(M._carPick.show), #carPickEvents))

-- Also: a click exactly at the deadline hides the picker and sends nothing.
M.ke_car_pick("show|10|5|covet|Covet")
now = now + 5
sent = {}
carPickEvents = {}
local deadlineVote = ke_send_car("covet")
report("car_pick_deadline_rejects_click",
  deadlineVote == false and #sent == 0 and M._carPick.show == false
    and lastPick() ~= nil and lastPick().show == false,
  string.format("send=%s sent=%d show=%s", tostring(deadlineVote), #sent,
    tostring(M._carPick.show)))

-- 7. Late-mounting HUD: ke_uiHudReady re-emits the active window with the
-- remaining seconds (and the sent choice if any); a closed window emits
-- nothing.
M.ke_car_pick("show|11|30|covet|Ibishu Covet~hopper|SBR Hopper")
now = now + 5
carPickEvents = {}
ke_uiHudReady()
pick = lastPick()
local readyOk = pick ~= nil and pick.show == true and pick.seq == "11"
  and pick.seconds == 25 and #pick.models == 2 and pick.sent == nil
M.ke_car_pick("show|12|30|covet|Ibishu Covet")
ke_send_car("covet")
carPickEvents = {}
ke_uiHudReady()
pick = lastPick()
local readySentOk = pick ~= nil and pick.show == true and pick.seq == "12"
  and pick.sent == true and pick.model == "covet"
M.ke_car_pick("hide")
carPickEvents = {}
ke_uiHudReady()
report("car_pick_hud_ready_reemits_active",
  readyOk and readySentOk and #carPickEvents == 0,
  pick and string.format("ready=%s sent=%s extra=%d", tostring(readyOk),
    tostring(readySentOk), #carPickEvents))

-- 8. Global engineLua bridge exists and delegates to the same protocol;
-- the M mirror is present for direct BeamMP calls.
M.ke_car_pick("show|13|30|covet|Ibishu Covet")
sent = {}
local globalOk = type(ke_send_car) == "function"
  and M.ke_send_car == ke_send_car
  and ke_send_car("covet") == true
  and type(M.ke_car_pick) == "function"
  and type(M._hideCarPick) == "function"
  and type(M._carPickTick) == "function"
report("car_pick_global_bridge",
  globalOk and #sent == 1 and sent[1].name == "ke_send_car"
    and sent[1].data == "13|covet",
  sent[1] and (sent[1].name .. "=" .. sent[1].data) or tostring(globalOk))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
