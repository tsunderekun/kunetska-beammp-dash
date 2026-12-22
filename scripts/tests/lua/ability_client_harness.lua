-- Loads the real client extension with a mock BeamNG environment and exercises
-- the class-ability protocol: roster parsing, self effects, denial toasts,
-- slot requests, bridge functions, hiding on stop/end-mission, and the removal
-- of race powerup spheres from ke_prepare/onPreRender. Run from repo root:
--   dofile("scripts/tests/lua/ability_client_harness.lua")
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
_G.quatFromDir = function() return vec(0, 0, 0) end
_G.ColorF = function(r, g, b, a) return { r = r, g = g, b = b, a = a } end
_G.ColorI = function(r, g, b, a) return { r = r, g = g, b = b, a = a } end
_G.print = function() end

local sent = {}
_G.TriggerServerEvent = function(name, data)
  sent[#sent + 1] = { name = tostring(name), data = tostring(data) }
end

local eventRegistry = {}
local function handlerCount(name)
  return #(eventRegistry[name] or {})
end
local function fireEvent(name, ...)
  local list = eventRegistry[name] or {}
  for _, entry in ipairs(list) do
    entry.func(...)
  end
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

local abilityEvents = {}
local toasts = {}
_G.guihooks = {
  trigger = function(name, payload)
    if name == "KunetskaAbilities" then
      abilityEvents[#abilityEvents + 1] = payload
    elseif name == "toastrMsg" and type(payload) == "table" then
      toasts[#toasts + 1] = {
        type = tostring(payload.type or ""),
        title = tostring(payload.title or ""),
        msg = tostring(payload.msg or ""),
      }
    end
  end,
}

local boostCalls = 0
local function makeVehicle(x, y, z, fx, fy)
  return {
    getPosition = function() return vec(x, y, z) end,
    getDirectionVector = function() return vec(fx or 0, fy or 1, 0) end,
    getVelocity = function() return vec(0, 0, 0) end,
    getRefNodeId = function() return 0 end,
    getID = function() return 4242 end,
    applyClusterVelocityScaleAdd = function() boostCalls = boostCalls + 1 end,
    queueLuaCommand = function() end,
  }
end
local vehicle = nil
_G.be = { getPlayerVehicle = function() return vehicle end }
_G.getCameraTransform = function() return nil end

local mapData = { nodes = {} }
_G.map = { getMap = function() return mapData end }
_G.scenetree = {
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
}
local function addNode(id, x, y, z)
  mapData.nodes[id] = { pos = { x = x, y = y, z = z }, links = {} }
end
local function link(id, target)
  local node = mapData.nodes[id]
  if node then node.links[target] = { drivability = 1.0 } end
end
_G.extensions = {}

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

local function countSent(name)
  local n = 0
  for _, item in ipairs(sent) do
    if item.name == name then n = n + 1 end
  end
  return n
end

local function lastSent(name)
  for i = #sent, 1, -1 do
    if sent[i].name == name then return sent[i] end
  end
  return nil
end

local function lastAbilities()
  return abilityEvents[#abilityEvents]
end

local function lastToast()
  return toasts[#toasts]
end

local function hasToast(titleNeedle)
  for i = #toasts, 1, -1 do
    if toasts[i].title:find(titleNeedle, 1, true) then return true end
  end
  return false
end

-- 0. Extension load registers the ability handlers once and sets mirrors.
local loadOk, loadErr = pcall(M.onExtensionLoaded)
report("extension_loaded", loadOk == true and M._loaded == true, tostring(loadErr))
report("handlers_registered",
  handlerCount("ke_ability_roster") == 1
    and handlerCount("ke_ability_effect") == 1
    and handlerCount("ke_ability_denied") == 1
    and handlerCount("ke_target_debuff") == 1
    and handlerCount("ke_freeze_temp") == 1,
  "roster=" .. tostring(handlerCount("ke_ability_roster"))
    .. " effect=" .. tostring(handlerCount("ke_ability_effect"))
    .. " denied=" .. tostring(handlerCount("ke_ability_denied"))
    .. " debuff=" .. tostring(handlerCount("ke_target_debuff")))

-- 1. Roster "off" hides the panel and emits show=false.
abilityEvents = {}
M.onAbilityRoster("off")
local ev = lastAbilities()
report("roster_off_hides",
  ev ~= nil and ev.show == false and type(ev.abilities) == "table" and #ev.abilities == 0,
  ev and (tostring(ev.show) .. " " .. tostring(ev.abilities and #ev.abilities)))

-- 2. A 5-slot passenger roster is parsed in order with server cooldowns.
abilityEvents = {}
M.onAbilityRoster("passenger|nitro:25:0|shield:45:12|freeze_rival:55:55|misfire:40:5|trampoline:90:0")
ev = lastAbilities()
local orderOk = ev ~= nil and ev.show == true and ev.className == "passenger"
  and type(ev.abilities) == "table" and #ev.abilities == 5
if orderOk then
  local expected = {
    { "nitro", 25, 0 },
    { "shield", 45, 12 },
    { "freeze_rival", 55, 55 },
    { "misfire", 40, 5 },
    { "trampoline", 90, 0 },
  }
  for i, item in ipairs(expected) do
    local got = ev.abilities[i]
    if not got or got.id ~= item[1] or got.cooldown ~= item[2]
      or got.remaining ~= item[3] or got.slot ~= i then
      orderOk = false
    end
  end
end
report("roster_five_slots_parse", orderOk,
  ev and ev.abilities and ("first=" .. tostring(ev.abilities[1] and ev.abilities[1].id)
    .. " last=" .. tostring(ev.abilities[5] and ev.abilities[5].id)))

-- 3. Garbage tokens are filtered, numbers clamped, max 5 slots, contiguous ids.
abilityEvents = {}
M.onAbilityRoster(
  "pickup_van|bogus:10:5|nitro:99999:-7|shield:abc:999|!!|misfire:40:12:extra|fuel_leak:50:3|flat_tire:55:1|extra:1:1")
ev = lastAbilities()
local garbageOk = ev ~= nil and ev.show == true and ev.className == "pickup_van"
  and #ev.abilities == 4
if garbageOk then
  local a1, a2, a3, a4 = ev.abilities[1], ev.abilities[2], ev.abilities[3], ev.abilities[4]
  garbageOk = a1.id == "nitro" and a1.cooldown == 3600 and a1.remaining == 0 and a1.slot == 1
    and a2.id == "shield" and a2.cooldown == 45 and a2.remaining == 45 and a2.slot == 2
    and a3.id == "fuel_leak" and a3.cooldown == 50 and a3.remaining == 3 and a3.slot == 3
    and a4.id == "flat_tire" and a4.cooldown == 55 and a4.remaining == 1 and a4.slot == 4
end
report("roster_garbage_clamped_filtered", garbageOk,
  ev and ("n=" .. tostring(ev.abilities and #ev.abilities)
    .. " a1=" .. tostring(ev.abilities and ev.abilities[1] and ev.abilities[1].id)
    .. " cd=" .. tostring(ev.abilities and ev.abilities[1] and ev.abilities[1].cooldown)))

-- 4. Empty / nil / unknown-only payloads hide the panel.
abilityEvents = {}
M.onAbilityRoster("")
M.onAbilityRoster(nil)
M.onAbilityRoster("passenger|nope:10:0|still_bogus:5:1")
local allHidden = #abilityEvents == 3
for _, item in ipairs(abilityEvents) do
  if item.show ~= false or #(item.abilities or {}) ~= 0 then allHidden = false end
end
report("roster_empty_and_unknown_hide", allHidden, "events=" .. tostring(#abilityEvents))

-- 5. Nitro applies a local impulse + toast and never sends ke_powerup.
sent = {}
toasts = {}
boostCalls = 0
vehicle = makeVehicle(0, 0, 0, 0, 1)
fireEvent("ke_ability_effect", "nitro")
report("effect_nitro_local_boost",
  boostCalls == 1 and countSent("ke_powerup") == 0 and #sent == 0
    and hasToast("NITRO BOOST"),
  "boost=" .. tostring(boostCalls) .. " sent=" .. tostring(#sent)
    .. " toast=" .. tostring(lastToast() and lastToast().title))

-- 6. Shield sets the local shield timer + toast, no ke_powerup packet, and
-- blocks an incoming sabotage debuff via the existing onTargetDebuff handler.
sent = {}
toasts = {}
fireEvent("ke_ability_effect", "shield")
local shieldToast = hasToast("SHIELD ACTIVE")
fireEvent("ke_target_debuff", "misfire|10")
report("effect_shield_blocks_debuff_without_packet",
  shieldToast and countSent("ke_powerup") == 0 and #sent == 0
    and hasToast("SHIELD HELD"),
  "toasts=" .. tostring(#toasts) .. " sent=" .. tostring(#sent)
    .. " last=" .. tostring(lastToast() and lastToast().title))

-- 7. Denial codes map to localized toasts; unknown code falls back.
local function deniedTitle(code)
  toasts = {}
  fireEvent("ke_ability_denied", code)
  return lastToast() and lastToast().title or ""
end
local deniedOk = deniedTitle("cooldown"):find("cooldown", 1, true) ~= nil
  and deniedTitle("no_target"):find("No valid target", 1, true) ~= nil
  and deniedTitle("target_shielded"):find("Target is shielded", 1, true) ~= nil
  and deniedTitle("weird"):find("Ability unavailable", 1, true) ~= nil
report("denied_codes_toast", deniedOk,
  "cooldown=" .. deniedTitle("cooldown"))

-- 8. Requests and bridges send the contract packets; useAbility is gated by
-- raceActive and slot validation.
sent = {}
local reqOk = M.requestAbilities()
local bridgeReqOk = ke_ability_request()
report("request_and_bridge_send_state_req",
  reqOk == true and bridgeReqOk == true
    and countSent("ke_ability_state_req") == 2
    and sent[1].data == "" and sent[2].data == ""
    and M.ke_ability_request == ke_ability_request
    and M.ke_use_ability == ke_use_ability
    and M.ke_ability_roster == M.onAbilityRoster
    and M.ke_ability_effect == M.onAbilityEffect
    and M.ke_ability_denied == M.onAbilityDenied,
  "sent=" .. tostring(#sent) .. " reqOk=" .. tostring(reqOk))

sent = {}
local outsideOk = M.useAbility(1) == false and ke_use_ability(2) == false and #sent == 0
report("use_ability_outside_race_rejected", outsideOk, "sent=" .. tostring(#sent))

-- 9. ke_prepare with powerup mode "abilities" creates no race spheres:
-- onPreRender must not draw any powerup sphere during the race, and the HUD
-- is asked for a fresh roster on GO.
mapData.nodes = {}
for i = 0, 20 do addNode(i + 1, 0, i * 50, 0) end
for i = 1, 20 do link(i, i + 1); link(i + 1, i) end
vehicle = makeVehicle(0, 0, 0, 0, 1)
sent = {}
abilityEvents = {}
local prepOk, prepErr = pcall(M.ke_prepare,
  "covet|base|1|Covet|0|1000|0|15|0|race|1|0|0|0|0|1|0|1|off|abilities|0|1|disq|10|1|3")
report("prepare_race_ok", prepOk == true, tostring(prepErr))

sent = {}
M.ke_countdown("GO")
report("go_requests_abilities",
  countSent("ke_ability_state_req") == 1 and sent[1].data == "",
  "sent=" .. tostring(#sent))

local sphereDraws, cylinderDraws = 0, 0
_G.debugDrawer = {
  drawSphere = function() sphereDraws = sphereDraws + 1 end,
  drawCylinder = function() cylinderDraws = cylinderDraws + 1 end,
  drawTextAdvanced = function() end,
}
M.onPreRender(0.016)
report("prepare_abilities_draws_no_spheres", sphereDraws == 0,
  "spheres=" .. tostring(sphereDraws))

-- 10. In-race slot validation and dispatch (direct and via global bridge).
sent = {}
local validOk = M.useAbility(3) == true
  and lastSent("ke_use_ability") ~= nil and lastSent("ke_use_ability").data == "3"
local bridgeOk = ke_use_ability(2) == true
  and lastSent("ke_use_ability").data == "2"
report("use_ability_in_race_valid_slots", validOk and bridgeOk,
  "sent=" .. tostring(#sent) .. " last=" .. tostring(lastSent("ke_use_ability") and lastSent("ke_use_ability").data))

sent = {}
local invalidOk = M.useAbility(0) == false
  and M.useAbility(6) == false
  and M.useAbility(1.5) == false
  and M.useAbility("abc") == false
  and M.useAbility(nil) == false
  and M.useAbility("2") == true
report("use_ability_invalid_and_string_slots",
  invalidOk and #sent == 1 and sent[1].data == "2",
  "sent=" .. tostring(#sent) .. " invalidOk=" .. tostring(invalidOk))

-- 10b. Switching the dashboard track mode back to spheres restores pickups.
M.ke_stop("")
abilityEvents = {}
local prepArcadeOk, prepArcadeErr = pcall(M.ke_prepare,
  "covet|base|1|Covet|0|1000|0|15|0|race|1|0|0|0|0|1|0|1|off|arcade|0|1|disq|10|1|3")
sent = {}
if prepArcadeOk then M.ke_countdown("GO") end
sphereDraws, cylinderDraws = 0, 0
M.onPreRender(0.016)
report("prepare_arcade_draws_pictograms",
  prepArcadeOk and sphereDraws == 0 and cylinderDraws > 0,
  tostring(prepArcadeErr) .. " spheres=" .. tostring(sphereDraws)
    .. " cylinders=" .. tostring(cylinderDraws))
M.ke_stop("")

-- 11. Hiding on clearMarkers/onStop, onDisq and onClientEndMission.
local function showRoster()
  abilityEvents = {}
  M.onAbilityRoster("truck|nitro:25:0|shield:45:0|freeze_rival:55:0")
  return lastAbilities() ~= nil and lastAbilities().show == true
end
local shownBeforeStop = showRoster()
abilityEvents = {}
M.ke_stop("")
ev = lastAbilities()
report("stop_hides_abilities",
  shownBeforeStop and ev ~= nil and ev.show == false and #(ev.abilities or {}) == 0
    and M.abilityState.show == false,
  ev and tostring(ev.show))

local shownBeforeEnd = showRoster()
abilityEvents = {}
M.onClientEndMission()
ev = lastAbilities()
report("end_mission_hides_abilities",
  shownBeforeEnd and ev ~= nil and ev.show == false and #(ev.abilities or {}) == 0,
  ev and tostring(ev.show))

sent = {}
local afterStopOk = M.useAbility(1) == false and #sent == 0
report("use_ability_after_stop_rejected", afterStopOk, "sent=" .. tostring(#sent))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
