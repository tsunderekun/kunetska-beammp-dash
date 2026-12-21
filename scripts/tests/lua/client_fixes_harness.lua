-- Loads the real client extension with a mock BeamNG environment and checks
-- P1-C client fixes:
--   1. ke_arrived is sent once per finish attempt and retried after a reset.
--   2. boost/nitro/trampoline/field-repair velocity jumps do not fire ke_crash,
--      while a real sudden stop still does.
--   3. ke_player_hit carries the relative closing speed, not own speed.
-- Run from the repository root:
--   dofile("scripts/tests/lua/client_fixes_harness.lua")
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
local guiEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    guiEvents[#guiEvents + 1] = { name = tostring(name), payload = payload }
  end,
}

local vehicle = nil
local objects = {}
_G.be = {
  getPlayerVehicle = function() return vehicle end,
  getObjectCount = function() return #objects end,
  getObject = function(self, i) return objects[i + 1] end,
}
_G.MPVehicleGE = {
  isOwn = function(id) return tonumber(id) == 4242 end,
  getServerVehicleID = function(id)
    if tonumber(id) == 7777 then return "555-0" end
    return nil
  end,
}
_G.getCameraTransform = function() return nil end
_G.extensions = {}

local mapData = { nodes = {} }
_G.map = { getMap = function() return mapData end }
_G.scenetree = {
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
}

local function makeVehicle(x, y, z, vx, vy, vz, id)
  local pos = vec(x or 0, y or 0, z or 0)
  local vel = vec(vx or 0, vy or 0, vz or 0)
  local commands = {}
  return {
    _commands = commands,
    getPosition = function() return vec(pos.x, pos.y, pos.z) end,
    setPos = function(self, nx, ny, nz) pos = vec(nx, ny, nz) end,
    setVel = function(self, nx, ny, nz) vel = vec(nx, ny, nz) end,
    getDirectionVector = function() return vec(0, 1, 0) end,
    getVelocity = function() return vec(vel.x, vel.y, vel.z) end,
    getID = function() return id or 4242 end,
    getRefNodeId = function() return 0 end,
    getClassName = function() return "BeamNGVehicle" end,
    applyClusterVelocityScaleAdd = function(self, refNode, scale, ax, ay, az)
      vel.x = vel.x + (ax or 0)
      vel.y = vel.y + (ay or 0)
      vel.z = vel.z + (az or 0)
    end,
    queueLuaCommand = function(self, cmd) commands[#commands + 1] = tostring(cmd) end,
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
    if resetFlag and v and v.setVel then v:setVel(0, 0, 0) end
    return true
  end,
}

local function countSent(name)
  local n = 0
  for _, item in ipairs(sent) do
    if item.name == name then n = n + 1 end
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

local function hasGuiEvent(name)
  for _, ev in ipairs(guiEvents) do
    if ev.name == name then return true end
  end
  return false
end

local function tick(dt)
  clock = clock + (dt or 0.1)
  M.onUpdate(dt or 0.1)
end

local function prepareRace(repairMode, repairFlag)
  pcall(M.ke_stop, "")
  objects = {}
  mapData.nodes = {}
  for i = 0, 20 do
    addNode(i + 1, 0, i * 50, 0)
  end
  for i = 1, 20 do
    link(i, i + 1, 1.0)
    link(i + 1, i, 1.0)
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
  guiEvents = {}
  lastSafeTeleport = nil
  vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
  -- model|cfg|seed|name|fx|fy|fz|radius|allowRepair|mode|hasStart|sx|sy|sz|dx|dy|slot|bomzh|collision|powerups|dnf|checkpoints[|repairMode]
  local flag = repairFlag ~= nil and tostring(repairFlag) or "0"
  local payload = "covet|base|1|Covet|0|1000|0|15|" .. flag
    .. "|race|1|0|0|0|0|1|0|1|penalty|off|0|0"
  if repairMode ~= nil then payload = payload .. "|" .. tostring(repairMode) end
  local ok, err = pcall(M.ke_prepare, payload)
  return ok, err
end

local function lastGuiMessage()
  for i = #guiEvents, 1, -1 do
    local ev = guiEvents[i]
    if ev.name == "Message" then
      return tostring(ev.payload and ev.payload.msg or "")
    end
  end
  return ""
end

local function warmSpeed(mps)
  vehicle = makeVehicle(0, 0, 0, 0, mps or 25, 0)
  tick(0.05)
  tick(0.2)
end

-- 1. Finish hand-off: one ke_arrived per attempt, repeatable after reset.
local finishOk1, finishErr1 = prepareRace()
M.ke_countdown("GO")
local finishSentBefore = countSent("ke_arrived")
vehicle = makeVehicle(0, 1000, 0, 0, 0, 0)
tick(0.1)
tick(0.1)
tick(0.1)
tick(0.1)
local finishSent1 = countSent("ke_arrived") - finishSentBefore
local frozenAfterFinish = false
local vehCommands = vehicle._commands or {}
for i = #vehCommands, 1, -1 do
  if vehCommands[i]:find("setFreeze(1)", 1, true) then frozenAfterFinish = true; break end
end
report("finish_sends_arrived_once",
  finishOk1 and finishSent1 == 1 and M._arrivedSent == true and frozenAfterFinish
    and hasGuiEvent("KunetskaRaceResult"),
  "err=" .. tostring(finishErr1) .. " sent=" .. tostring(finishSent1)
    .. " flag=" .. tostring(M._arrivedSent) .. " freeze=" .. tostring(frozenAfterFinish))

-- Reset on stop: flag clears; the next prepared race may send again.
M.ke_stop("")
local clearedOnStop = M._arrivedSent == nil
local finishOk2, finishErr2 = prepareRace()
M.ke_countdown("GO")
local finishSentBefore2 = countSent("ke_arrived")
vehicle = makeVehicle(0, 1000, 0, 0, 0, 0)
tick(0.1)
tick(0.1)
local finishSent2 = countSent("ke_arrived") - finishSentBefore2
report("finish_arrived_retries_after_reset",
  clearedOnStop and finishOk2 and finishSent2 == 1 and M._arrivedSent == true,
  "cleared=" .. tostring(clearedOnStop) .. " err=" .. tostring(finishErr2)
    .. " sent=" .. tostring(finishSent2) .. " flag=" .. tostring(M._arrivedSent))

-- Reset on GO/unfreeze even if a stale guard survived.
M.ke_stop("")
local prepGoOk = prepareRace()
M._arrivedSent = true
M.ke_countdown("GO")
local clearedOnGo = M._arrivedSent == nil
report("finish_arrived_flag_cleared_on_go", prepGoOk and clearedOnGo,
  "prep=" .. tostring(prepGoOk) .. " flag=" .. tostring(M._arrivedSent))
M.ke_stop("")

-- 2a. Sanity: a real sudden stop still produces ke_crash.
local crashPrepOk = prepareRace()
M.ke_countdown("GO")
warmSpeed(25) -- 90 km/h
vehicle = makeVehicle(0, 0, 0, 0, 0, 0)
tick(0.2)
report("crash_real_sudden_stop_still_detected",
  crashPrepOk and countSent("ke_crash") == 1,
  "prep=" .. tostring(crashPrepOk) .. " crash=" .. tostring(countSent("ke_crash")))
M.ke_stop("")

-- 2b. Nitro ability (+16 m/s = +57.6 km/h) must not fire ke_crash.
local nitroPrepOk = prepareRace()
M.ke_countdown("GO")
warmSpeed(25)
sent = {}
M.onAbilityEffect("nitro")
tick(0.2)
tick(0.2)
tick(2.0)
tick(0.2)
tick(0.2)
report("crash_no_false_positive_nitro",
  nitroPrepOk and countSent("ke_crash") == 0,
  "prep=" .. tostring(nitroPrepOk) .. " crash=" .. tostring(countSent("ke_crash")))
M.ke_stop("")

-- 2c. Powerup boost path must not fire ke_crash either.
local boostPrepOk = prepareRace()
M.ke_countdown("GO")
warmSpeed(25)
sent = {}
M.ke_powerup_granted("|boost")
tick(0.2)
tick(2.0)
tick(0.2)
report("crash_no_false_positive_boost",
  boostPrepOk and countSent("ke_crash") == 0,
  "prep=" .. tostring(boostPrepOk) .. " crash=" .. tostring(countSent("ke_crash")))
M.ke_stop("")

-- 2d. Trampoline launch must not fire ke_crash.
local rampPrepOk = prepareRace()
M.ke_countdown("GO")
warmSpeed(25)
sent = {}
M.onAbilityEffect("trampoline")
tick(0.2)
tick(2.0)
tick(0.2)
report("crash_no_false_positive_trampoline",
  rampPrepOk and countSent("ke_crash") == 0,
  "prep=" .. tostring(rampPrepOk) .. " crash=" .. tostring(countSent("ke_crash")))
M.ke_stop("")

-- 2e. Field repair teleport/velocity restore must not fire ke_crash.
local repairPrepOk = prepareRace()
M.ke_countdown("GO")
warmSpeed(25)
sent = {}
M.ke_powerup_granted("|field_repair")
tick(0.1)
tick(0.1)
tick(0.1) -- restore at +0.25 s
tick(0.2)
tick(2.0)
tick(0.2)
report("crash_no_false_positive_field_repair",
  repairPrepOk and lastSafeTeleport ~= nil and lastSafeTeleport.reset == true
    and countSent("ke_crash") == 0,
  "prep=" .. tostring(repairPrepOk) .. " tp=" .. tostring(lastSafeTeleport ~= nil)
    .. " crash=" .. tostring(countSent("ke_crash")))
M.ke_stop("")

-- 3. ke_player_hit: relative closing speed (own 20 m/s north, rival 10 m/s south
-- => 30 m/s = 108 km/h; old code sent own 72 km/h).
local colPrepOk = prepareRace()
M.ke_countdown("GO")
vehicle = makeVehicle(0, 0, 0, 0, 20, 0)
objects = { makeVehicle(0, 0, 0, 0, -10, 0, 7777) }
tick(5.0)
tick(0.2)
local hitData = lastSentData("ke_player_hit")
report("player_hit_reports_relative_speed",
  colPrepOk and hitData == "108|555",
  "prep=" .. tostring(colPrepOk) .. " hit=" .. tostring(hitData))
M.ke_stop("")

-- 4. Refuel pickup has a real pictogram instead of the star fallback.
local refuelKey = M._pickupGlyphMap and M._pickupGlyphMap.refuel
local refuelStrokes = refuelKey and M._pickupGlyphs and M._pickupGlyphs[refuelKey]
report("refuel_glyph_mapped",
  type(refuelKey) == "string" and refuelKey ~= "star"
    and type(refuelStrokes) == "table" and #refuelStrokes >= 4,
  "key=" .. tostring(refuelKey) .. " strokes=" .. tostring(refuelStrokes and #refuelStrokes))

-- 5. Targeted fire trusts a positive duration (server sends fire|1 in a race);
-- only a missing/non-positive duration falls back to FIRE_DURATION (10 s).
local firePrepOk = prepareRace()
M.ke_target_debuff("fire|1")
local oneSecMsg = toasts[#toasts] and toasts[#toasts].msg or ""
report("target_fire_trusts_one_second",
  firePrepOk and oneSecMsg:find("1", 1, true) ~= nil and oneSecMsg:find("10", 1, true) == nil,
  oneSecMsg)
M.ke_target_debuff("fire")
local defaultFireMsg = toasts[#toasts] and toasts[#toasts].msg or ""
report("target_fire_defaults_missing_duration",
  defaultFireMsg:find("10", 1, true) ~= nil, defaultFireMsg)
-- Server-originated sabotage is already announced by the server; the target
-- must not echo ke_debuff_hit back into chat (it duplicated the chat line).
sent = {}
M.ke_target_debuff("fire|1")
M.ke_target_debuff("flat_tire|1")
M.ke_target_debuff("misfire|10")
report("target_debuff_does_not_echo_server_announcement",
  countSent("ke_debuff_hit") == 0,
  "ke_debuff_hit=" .. tostring(countSent("ke_debuff_hit")))
M.ke_stop("")

-- 6. Bots: race stop halts the owner's bot so it does not drive the old path
-- in the lobby; a local finish keeps it driving (v1.1.46); the next race starts
-- it again; leaving the map halts and clears it.
local function commandCount(veh, needle)
  local n = 0
  for _, cmd in ipairs(veh._commands or {}) do
    if tostring(cmd):find(needle, 1, true) then n = n + 1 end
  end
  return n
end

local botPrepOk = prepareRace()
local bot = makeVehicle(4, 4, 0, 0, 0, 0)
M._bots.mine[1] = bot
M.ke_countdown("GO")
local botStarted = commandCount(bot, "driveUsingPath") > 0
M.ke_stop("stopped")
local botHalted = commandCount(bot, 'ai.setMode("stop")') > 0
report("bot_halts_on_race_stop",
  botPrepOk and botStarted and botHalted,
  "prep=" .. tostring(botPrepOk) .. " started=" .. tostring(botStarted)
    .. " halted=" .. tostring(botHalted))

local restartPrepOk = prepareRace()
local beforeRestart = #(bot._commands or {})
M.ke_countdown("GO")
local droveAgain = false
for i = beforeRestart + 1, #(bot._commands or {}) do
  if tostring(bot._commands[i]):find("driveUsingPath", 1, true) then droveAgain = true end
end
report("bot_restarts_next_race", restartPrepOk and droveAgain,
  "prep=" .. tostring(restartPrepOk) .. " droveAgain=" .. tostring(droveAgain))

local finishBotPrepOk = prepareRace()
local stopsBeforeFinish = commandCount(bot, 'ai.setMode("stop")')
M.ke_countdown("GO")
vehicle = makeVehicle(0, 1000, 0, 0, 0, 0)
tick(0.1)
tick(0.1)
tick(0.1)
tick(0.1)
local finishedLocally = M._arrivedSent == true
M.ke_stop("finished")
local stopsAfterFinish = commandCount(bot, 'ai.setMode("stop")')
report("bot_keeps_driving_after_local_finish",
  finishBotPrepOk and finishedLocally and stopsAfterFinish == stopsBeforeFinish,
  "prep=" .. tostring(finishBotPrepOk) .. " finished=" .. tostring(finishedLocally)
    .. " stops=" .. tostring(stopsBeforeFinish) .. "->" .. tostring(stopsAfterFinish))

local stopsBeforeEnd = commandCount(bot, 'ai.setMode("stop")')
M.onClientEndMission()
report("bot_halts_and_clears_on_end_mission",
  commandCount(bot, 'ai.setMode("stop")') > stopsBeforeEnd and next(M._bots.mine) == nil,
  "stops=" .. tostring(stopsBeforeEnd) .. "->" .. tostring(commandCount(bot, 'ai.setMode("stop")'))
    .. " mine=" .. tostring(next(M._bots.mine)))
M._bots.mine = {}
M._bots.proxies = {}

-- 7. Powerup claim tokens: ke_powerup_granted id is forwarded as the
-- single-use token in ke_powerup; local effects work without a token.
local tokenPrepOk = prepareRace()
M.ke_countdown("GO")
sent = {}
toasts = {}
M.ke_powerup_granted("7|time_bonus")
local tokenData = lastSentData("ke_powerup")
report("powerup_granted_token_forwarded",
  tokenPrepOk and tokenData == "time_bonus|7" and countSent("ke_powerup") == 1,
  "prep=" .. tostring(tokenPrepOk) .. " data=" .. tostring(tokenData)
    .. " n=" .. tostring(countSent("ke_powerup")))

sent = {}
M.ke_powerup_granted("8|swap_car")
local swapTokenData = lastSentData("ke_powerup")
M.ke_powerup_granted("9|shield")
local shieldTokenData = lastSentData("ke_powerup")
M.ke_powerup_granted("10|target_overheat")
local targetTokenData = lastSentData("ke_powerup")
report("powerup_tokens_forwarded_all_branches",
  swapTokenData == "swap_car|8" and shieldTokenData == "shield|9"
    and targetTokenData == "target_overheat|10",
  "swap=" .. tostring(swapTokenData) .. " shield=" .. tostring(shieldTokenData)
    .. " target=" .. tostring(targetTokenData))

sent = {}
M.ke_powerup_granted("|boost")
report("legacy_grant_without_token_local_boost",
  countSent("ke_powerup") == 0 and #sent == 0,
  "ke_powerup=" .. tostring(countSent("ke_powerup")) .. " sent=" .. tostring(#sent))

-- 8. Mystery keeps its claim token until the deferred effect resolves, and
-- sends the effect kind with that token; clear/stop drops the token.
local oldMysteryDraw, oldMysterySound, oldMysteryMark =
  M._mysteryDraw, M._playMysterySound, M._markMysteryUsed
M._mysteryDraw = function() return "time_bonus" end
M._playMysterySound = function() return true end
M._markMysteryUsed = function() end
sent = {}
M.ke_powerup_granted("42|mystery")
local mysteryTokenSaved = M._mysteryToken == "42"
local mysteryPending = M._mysteryAt ~= nil and M._mysteryEffect == "time_bonus"
local mysteryNoEarlySend = countSent("ke_powerup") == 0
tick(5.2)
local mysteryLateData = lastSentData("ke_powerup")
report("mystery_token_deferred_effect",
  mysteryTokenSaved and mysteryPending and mysteryNoEarlySend
    and mysteryLateData == "time_bonus|42" and M._mysteryToken == nil,
  "saved=" .. tostring(mysteryTokenSaved) .. " pending=" .. tostring(mysteryPending)
    .. " early=" .. tostring(mysteryNoEarlySend) .. " late=" .. tostring(mysteryLateData))

sent = {}
M.ke_powerup_granted("43|mystery")
local mysteryTokenBeforeStop = M._mysteryToken == "43"
M.ke_stop("")
report("mystery_token_cleared_on_stop",
  mysteryTokenBeforeStop and M._mysteryToken == nil and M._mysteryAt == nil,
  "before=" .. tostring(mysteryTokenBeforeStop) .. " token=" .. tostring(M._mysteryToken)
    .. " at=" .. tostring(M._mysteryAt))
M._mysteryDraw, M._playMysterySound, M._markMysteryUsed =
  oldMysteryDraw, oldMysterySound, oldMysteryMark

-- 9. ke_prepare optional repair mode field (parts[23]) drives the message;
-- empty/older payloads fall back to the allowRepair flag.
M.ke_language("ru")
local function prepareMessage(repairMode, repairFlag)
  local ok, err = prepareRace(repairMode, repairFlag)
  if not ok then return "PREPARE_ERROR: " .. tostring(err) end
  return lastGuiMessage()
end
local msgAllow = prepareMessage("allow", "1")
report("repair_message_allow",
  msgAllow:find("Ремонт разрешён", 1, true) ~= nil
    and msgAllow:find("ЗАПРЕЩЁН", 1, true) == nil,
  msgAllow)
local msgPenalty = prepareMessage("penalty", "0")
report("repair_message_penalty",
  msgPenalty:find("Ремонт разрешён, но со штрафом", 1, true) ~= nil,
  msgPenalty)
local msgFreeze = prepareMessage("freeze5", "0")
report("repair_message_freeze5",
  msgFreeze:find("Ремонт разрешён, но заморозит на 5 сек", 1, true) ~= nil,
  msgFreeze)
local msgCheckpoint = prepareMessage("checkpoint", "0")
report("repair_message_checkpoint",
  msgCheckpoint:find("Ремонт вернёт на последний чекпоинт", 1, true) ~= nil,
  msgCheckpoint)
local msgDisq = prepareMessage("disq", "0")
local msgLegacyForbidden = prepareMessage(nil, "0")
local msgLegacyAllowed = prepareMessage(nil, "1")
report("repair_message_disq_and_legacy_fallback",
  msgDisq:find("Ремонт ЗАПРЕЩЁН!", 1, true) ~= nil
    and msgLegacyForbidden:find("Ремонт ЗАПРЕЩЁН!", 1, true) ~= nil
    and msgLegacyAllowed:find("Ремонт разрешён", 1, true) ~= nil,
  "disq=" .. msgDisq .. " old0=" .. msgLegacyForbidden .. " old1=" .. msgLegacyAllowed)
M.ke_stop("")

-- 10. Pickup glyph bounds match the documented icon range.
local glyphMaxAbs = 0
for _, strokes in pairs(M._pickupGlyphs or {}) do
  for _, s in ipairs(strokes) do
    for i = 1, 4 do
      local v = math.abs(tonumber(s[i]) or 0)
      if v > glyphMaxAbs then glyphMaxAbs = v end
    end
  end
end
report("pickup_glyph_bounds_documented",
  glyphMaxAbs <= 0.55 and glyphMaxAbs > 0.5,
  "maxAbs=" .. tostring(glyphMaxAbs))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(logs, "\n")
