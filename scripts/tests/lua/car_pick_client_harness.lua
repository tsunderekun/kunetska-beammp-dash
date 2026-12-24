-- Loads the real client extension with a mock BeamNG environment and exercises
-- the player car-pick protocol (v2): ke_car_pick parsing, per-turn acting,
-- stats/preview payload, HUD payloads, expiry, late-mount re-emit and the
-- ke_send_car global bridge.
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

local function item(model, name, config, hp, weight, drive, trans, top, accel, torque, induction, preview)
  return table.concat({ model, name, config, hp, weight, drive, trans, top, accel, torque, induction, preview }, "|")
end

local function v2(seq, sec, acting, turn, baseHp, pct, items)
  return "show|2|" .. seq .. "|" .. sec .. "|" .. acting .. "|" .. turn .. "|"
    .. baseHp .. "|" .. pct .. "|" .. table.concat(items, "~")
end

local COVET = item("covet", "Ibishu Covet", "covet_config", "150", "1050", "FWD",
  "manual", "180", "8.5", "220", "turbo", "/vehicles/covet/covet_config.jpg")
local HOPPER = item("hopper", "SBR Hopper", "hopper_cfg", "", "1200", "RWD",
  "", "", "", "", "super", "")

-- 1. v2 show parses every header field and all 12 item fields; empty numeric
-- fields become 0, empty strings stay empty.
carPickEvents = {}
M.ke_car_pick(v2("7", "30", "1", "Alice", "150", "15", { COVET, HOPPER }))
local pick = lastPick()
local covet = findModel(pick, "covet")
local hopper = findModel(pick, "hopper")
report("car_pick_v2_payload",
  pick ~= nil and pick.show == true and pick.seq == "7" and pick.seconds == 30
    and pick.acting == true and pick.turnName == "Alice"
    and pick.baseHp == 150 and pick.windowPct == 15
    and type(pick.models) == "table" and #pick.models == 2
    and covet ~= nil and covet.name == "Ibishu Covet"
    and covet.config == "covet_config" and covet.hp == 150 and covet.weight == 1050
    and covet.drive == "FWD" and covet.trans == "manual" and covet.top == 180
    and covet.accel == 8.5 and covet.torque == 220 and covet.induction == "turbo"
    and covet.preview == "/vehicles/covet/covet_config.jpg"
    and hopper ~= nil and hopper.name == "SBR Hopper" and hopper.config == "hopper_cfg"
    and hopper.hp == 0 and hopper.weight == 1200 and hopper.drive == "RWD"
    and hopper.trans == "" and hopper.top == 0 and hopper.accel == 0
    and hopper.torque == 0 and hopper.induction == "super" and hopper.preview == ""
    and M._carPick.show == true and M._carPick.seq == "7"
    and M._carPick.seconds == 30 and M._carPick.deadline == now + 30
    and M._carPick.acting == true and M._carPick.turnName == "Alice"
    and M._carPick.baseHp == 150 and M._carPick.windowPct == 15
    and M._carPick.sent == false and M._carPick.model == "" and M._carPick.nextCheck == 0,
  pick and string.format("show=%s seq=%s sec=%s acting=%s n=%s", tostring(pick.show),
    tostring(pick.seq), tostring(pick.seconds), tostring(pick.acting),
    tostring(pick.models and #pick.models)))

-- 2. Turn ownership: acting=0 blocks sending and names the current player,
-- acting=1 opens the picker; unknown acting values fall back to false.
M.ke_car_pick(v2("7", "30", "0", "Bob", "150", "15", { COVET, HOPPER }))
pick = lastPick()
sent = {}
local notMyTurn = pick ~= nil and pick.acting == false and pick.turnName == "Bob"
  and M._carPick.acting == false and ke_send_car("covet") == false and #sent == 0
M.ke_car_pick(v2("7", "30", "1", "Alice", "150", "15", { COVET, HOPPER }))
pick = lastPick()
local myTurn = pick ~= nil and pick.acting == true and pick.turnName == "Alice"
  and M._carPick.acting == true
M.ke_car_pick(v2("7", "30", "yes", "Bob", "150", "15", { COVET, HOPPER }))
pick = lastPick()
local badActing = pick ~= nil and pick.acting == false and M._carPick.acting == false
report("car_pick_v2_acting_and_turn",
  notMyTurn and myTurn and badActing,
  string.format("notMyTurn=%s myTurn=%s badActing=%s", tostring(notMyTurn),
    tostring(myTurn), tostring(badActing)))

-- 3. Lengths, numbers, seconds, turn name, window and preview are clamped /
-- sanitized; empty name falls back to model; non-finite numbers become 0.
carPickEvents = {}
local longName = string.rep("A", 100)
local longConfig = string.rep("C", 140)
local longDrive = string.rep("D", 40)
local longTrans = string.rep("T", 40)
local longInduction = string.rep("I", 50)
local longPreview = "/vehicles/covet/" .. string.rep("p", 190) .. ".jpg"
local longItem = item("covet", longName, longConfig, "1e999", "999999", longDrive,
  longTrans, "5000", "999", "-5", longInduction, longPreview)
M.ke_car_pick(v2("8", "999", "1", string.rep("N", 100), "999999", "200", { longItem }))
pick = lastPick()
local c = pick and pick.models and pick.models[1]
local clampOk = pick ~= nil and pick.show == true and pick.seconds == 120
  and pick.baseHp == 20000 and pick.windowPct == 100
  and #pick.turnName == 80
  and c ~= nil and #c.name == 80 and #c.config == 120
  and c.hp == 0 and c.weight == 100000 and c.top == 1000 and c.accel == 120
  and c.torque == 0 and #c.drive == 24 and #c.trans == 24
  and #c.induction == 32 and #c.preview == 160
local emptyItem = item("covet", "", "", "", "", "", "", "", "", "", "", "/bad/../x.jpg")
M.ke_car_pick(v2("9", "0.4", "1", "", "0", "0", { emptyItem }))
pick = lastPick()
local minOk = pick ~= nil and pick.show == true and pick.seconds == 1
  and pick.windowPct == 0
  and pick.models[1].model == "covet" and pick.models[1].name == "covet"
  and pick.models[1].preview == "" and M._carPick.seconds == 1
report("car_pick_clamps_fields",
  clampOk and minOk,
  pick and string.format("sec=%s clamp=%s min=%s", tostring(pick.seconds),
    tostring(clampOk), tostring(minOk)))

-- 4. Legacy v1 fallback (mixed server version): acting=true, empty stats.
carPickEvents = {}
M.ke_car_pick("show|14|20|covet|Ibishu Covet~hopper|SBR Hopper")
pick = lastPick()
local legacyModel = findModel(pick, "hopper")
report("car_pick_v1_fallback",
  pick ~= nil and pick.show == true and pick.seq == "14" and pick.seconds == 20
    and pick.acting == true and pick.turnName == "" and pick.baseHp == 0
    and pick.windowPct == 0 and pick.models and #pick.models == 2
    and legacyModel ~= nil and legacyModel.name == "SBR Hopper"
    and legacyModel.config == "" and legacyModel.hp == 0 and legacyModel.preview == "",
  pick and string.format("seq=%s acting=%s n=%s", tostring(pick.seq),
    tostring(pick.acting), tostring(pick.models and #pick.models)))

-- 5. hide and invalid/empty payloads close the window safely and emit hide.
M.ke_car_pick(v2("10", "15", "1", "Alice", "150", "15", { COVET }))
carPickEvents = {}
M.ke_car_pick("hide")
local hideOk = lastPick() ~= nil and lastPick().show == false
  and M._carPick.show == false and #M._carPick.models == 0
carPickEvents = {}
M.ke_car_pick(v2("bad seq!", "15", "1", "Alice", "150", "15", { COVET }))
M.ke_car_pick(v2("-1", "15", "1", "Alice", "150", "15", { COVET }))
M.ke_car_pick(v2("11", "0", "1", "Alice", "150", "15", { COVET }))
M.ke_car_pick(v2("11", "-5", "1", "Alice", "150", "15", { COVET }))
M.ke_car_pick(v2("11", "15", "1", "Alice", "150", "15", { "" }))
M.ke_car_pick(v2("11", "15", "1", "Alice", "150", "15", { "covet|Ibishu Covet|short" }))
M.ke_car_pick(v2("11", "15", "1", "Alice", "150", "15", { item("bad;model", "Bad", "cfg", "1", "1", "FWD", "auto", "1", "1", "1", "na", "") }))
M.ke_car_pick("show|2|11|15|1|Alice|150|15")
M.ke_car_pick("show|2|11")
M.ke_car_pick("garbage")
M.ke_car_pick("")
M.ke_car_pick(nil)
M.ke_car_pick({})
local invalidOk = #carPickEvents >= 13
for _, ev in ipairs(carPickEvents) do
  if ev.show ~= false then invalidOk = false end
end
report("car_pick_invalid_and_empty_hides",
  hideOk and invalidOk and M._carPick.show == false,
  string.format("hide=%s invalid=%s events=%d", tostring(hideOk),
    tostring(invalidOk), #carPickEvents))

-- 6. ke_send_car sends seq|model once for an offered model on the local
-- player's turn; outside the turn, unknown models, calls before show and
-- duplicates are ignored; a new seq narrows the list and uses its own seq.
sent = {}
local beforeShow = ke_send_car("covet")
M.ke_car_pick(v2("7", "30", "0", "Alice", "150", "15", { COVET, HOPPER }))
sent = {}
local beforeTurn = ke_send_car("covet")
M.ke_car_pick(v2("7", "30", "1", "Alice", "150", "15", { COVET, HOPPER }))
local unknown = ke_send_car("not_offered")
local emptyArg = ke_send_car("")
local nilArg = ke_send_car(nil)
local good = ke_send_car("hopper")
local duplicate = ke_send_car("covet")
local wire = sentFor("ke_send_car")
local wireOk = beforeShow == false and beforeTurn == false and unknown == false
  and emptyArg == false and nilArg == false and good == true and duplicate == false
  and #wire == 1 and wire[1] == "7|hopper"
  and M._carPick.sent == true and M._carPick.model == "hopper"
M.ke_car_pick(v2("8", "30", "1", "Bob", "150", "15", { COVET }))
sent = {}
local staleModel = ke_send_car("hopper")
local nextSeq = ke_send_car("covet")
local wire2 = sentFor("ke_send_car")
report("car_pick_wire_payloads",
  wireOk and staleModel == false and nextSeq == true
    and #wire2 == 1 and wire2[1] == "8|covet",
  table.concat(wire, ",") .. " / " .. table.concat(wire2, ","))

-- 7. Re-showing the same seq keeps the sent state even when the turn changes
-- (acting=0); a new seq resets it; acting=1 with sent=false opens the choice;
-- hide closes the window and rejects late choices.
M.ke_car_pick(v2("20", "30", "1", "Alice", "150", "15", { COVET, HOPPER }))
ke_send_car("hopper")
M.ke_car_pick(v2("20", "30", "0", "Bob", "150", "15", { COVET, HOPPER }))
local sameSeqOk = M._carPick.sent == true and M._carPick.model == "hopper"
  and lastPick().sent == true and lastPick().model == "hopper"
  and lastPick().acting == false and lastPick().turnName == "Bob"
  and lastPick().seconds == 30 and M._carPick.acting == false
M.ke_car_pick(v2("21", "30", "0", "Bob", "150", "15", { COVET, HOPPER }))
local newSeqOk = M._carPick.sent == false and M._carPick.model == ""
  and lastPick().sent == nil and lastPick().acting == false
sent = {}
local outsideTurn = ke_send_car("covet")
M.ke_car_pick(v2("21", "30", "1", "Alice", "150", "15", { COVET, HOPPER }))
local turnAgain = ke_send_car("covet")
local wire3 = sentFor("ke_send_car")
local turnOk = outsideTurn == false and turnAgain == true
  and #wire3 == 1 and wire3[1] == "21|covet"
M.ke_car_pick("hide")
sent = {}
local afterHide = ke_send_car("covet")
local clearOk = M._carPick.show == false and M._carPick.acting == false
  and M._carPick.turnName == "" and M._carPick.baseHp == 0
  and M._carPick.windowPct == 0 and #M._carPick.models == 0
  and M._carPick.sent == false and M._carPick.model == ""
report("car_pick_state_and_hide",
  sameSeqOk and newSeqOk and turnOk and afterHide == false and #sent == 0
    and clearOk and lastPick() ~= nil and lastPick().show == false,
  string.format("same=%s new=%s turn=%s afterHide=%s clear=%s", tostring(sameSeqOk),
    tostring(newSeqOk), tostring(turnOk), tostring(afterHide), tostring(clearOk)))

-- 8. Expiry via the tick closes the window: late clicks are dropped and the
-- HUD receives show=false.
M.ke_car_pick(v2("9", "10", "1", "Alice", "150", "15", { COVET }))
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
M.ke_car_pick(v2("10", "5", "1", "Alice", "150", "15", { COVET }))
now = now + 5
sent = {}
carPickEvents = {}
local deadlineVote = ke_send_car("covet")
report("car_pick_deadline_rejects_click",
  deadlineVote == false and #sent == 0 and M._carPick.show == false
    and lastPick() ~= nil and lastPick().show == false,
  string.format("send=%s sent=%d show=%s", tostring(deadlineVote), #sent,
    tostring(M._carPick.show)))

-- 9. Late-mounting HUD: ke_uiHudReady re-emits the active window with the
-- remaining seconds, turn/stat fields and the sent choice if any; a closed
-- window emits nothing.
M.ke_car_pick(v2("32", "30", "1", "Alice", "180", "15", { COVET, HOPPER }))
now = now + 5
carPickEvents = {}
ke_uiHudReady()
pick = lastPick()
local readyOk = pick ~= nil and pick.show == true and pick.seq == "32"
  and pick.seconds == 25 and #pick.models == 2 and pick.sent == nil
  and pick.acting == true and pick.turnName == "Alice"
  and pick.baseHp == 180 and pick.windowPct == 15
  and findModel(pick, "covet").preview == "/vehicles/covet/covet_config.jpg"
  and findModel(pick, "covet").accel == 8.5
ke_send_car("covet")
carPickEvents = {}
ke_uiHudReady()
pick = lastPick()
local readySentOk = pick ~= nil and pick.show == true and pick.seq == "32"
  and pick.sent == true and pick.model == "covet" and pick.acting == true
  and pick.turnName == "Alice" and pick.baseHp == 180
M.ke_car_pick("hide")
carPickEvents = {}
ke_uiHudReady()
report("car_pick_hud_ready_reemits_active",
  readyOk and readySentOk and #carPickEvents == 0,
  pick and string.format("ready=%s sent=%s extra=%d", tostring(readyOk),
    tostring(readySentOk), #carPickEvents))

-- 10. Global engineLua bridge exists and delegates to the same protocol;
-- the M mirror is present for direct BeamMP calls.
M.ke_car_pick(v2("33", "30", "1", "Alice", "150", "15", { COVET }))
sent = {}
local globalOk = type(ke_send_car) == "function"
  and M.ke_send_car == ke_send_car
  and ke_send_car("covet") == true
  and type(M.ke_car_pick) == "function"
  and type(M._hideCarPick) == "function"
  and type(M._carPickTick) == "function"
report("car_pick_global_bridge",
  globalOk and #sent == 1 and sent[1].name == "ke_send_car"
    and sent[1].data == "33|covet",
  sent[1] and (sent[1].name .. "=" .. sent[1].data) or tostring(globalOk))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
