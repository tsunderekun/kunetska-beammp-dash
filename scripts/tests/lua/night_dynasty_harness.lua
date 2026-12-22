-- Loads the real client extension with a minimal BeamNG mock and checks that
-- the returned night/dynasty spheres still route their race effect through
-- the server claim token and remain in the mystery bag.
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

local vecmt = {}
vecmt.__index = vecmt
local function vec(x, y, z)
  return setmetatable({ x = x or 0, y = y or 0, z = z or 0 }, vecmt)
end
function vecmt:length() return math.sqrt(self.x^2 + self.y^2 + self.z^2) end
function vecmt:distance(other)
  local dx, dy, dz = self.x - other.x, self.y - other.y, self.z - other.z
  return math.sqrt(dx*dx + dy*dy + dz*dz)
end
function vecmt:dot(other) return self.x*other.x + self.y*other.y + self.z*other.z end
function vecmt:normalize()
  local len = self:length()
  if len > 0 then self.x, self.y, self.z = self.x/len, self.y/len, self.z/len end
  return self
end
function vecmt:normalized() return vec(self.x, self.y, self.z):normalize() end
vecmt.__sub = function(a, b) return vec(a.x-b.x, a.y-b.y, a.z-b.z) end
vecmt.__add = function(a, b) return vec(a.x+b.x, a.y+b.y, a.z+b.z) end
vecmt.__unm = function(a) return vec(-a.x, -a.y, -a.z) end
vecmt.__mul = function(a, b)
  if type(b) == "number" then return vec(a.x*b, a.y*b, a.z*b) end
  return vec(a.x*b.x, a.y*b.y, a.z*b.z)
end

_G.vec3 = vec
_G.quatFromDir = function() return { x = 0, y = 0, z = 0, w = 1 } end
_G.ColorF = function(r, g, b, a) return { r = r, g = g, b = b, a = a } end
local prints = {}
_G.print = function(msg) prints[#prints + 1] = tostring(msg) end

local sent = {}
_G.TriggerServerEvent = function(name, data)
  sent[#sent + 1] = { name = tostring(name), data = tostring(data) }
end
_G.AddEventHandler = function() end
_G.RemoveEventHandler = function() end
_G.ui_toast = function() end
_G.guihooks = { trigger = function() end }
_G.be = {
  getPlayerVehicle = function() return nil end,
  getObjectCount = function() return 0 end,
  getObject = function() return nil end,
}
_G.MPVehicleGE = { isOwn = function() return false end, getServerVehicleID = function() return nil end }
_G.getCameraTransform = function() return nil end
_G.extensions = {}
_G.map = { getMap = function() return { nodes = {} } end }
_G.scenetree = { findClassObjects = function() return {} end, findObject = function() return nil end }

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

local effects = M._mysteryEffects or {}
local inEffects = {}
for _, kind in ipairs(effects) do inEffects[kind] = true end
report("mystery_bag_has_night_dynasty",
  inEffects.night == true and inEffects.dynasty == true,
  "night=" .. tostring(inEffects.night) .. " dynasty=" .. tostring(inEffects.dynasty))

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

sent = {}
M.ke_powerup_granted("71|night")
local nightData = lastSentData("ke_powerup")
report("race_night_forwards_claim_token",
  nightData == "night|71" and countSent("ke_powerup") == 1,
  "data=" .. tostring(nightData) .. " n=" .. tostring(countSent("ke_powerup")))

sent = {}
M.ke_powerup_granted("72|dynasty")
local dynastyData = lastSentData("ke_powerup")
report("race_dynasty_forwards_claim_token",
  dynastyData == "dynasty|72" and countSent("ke_powerup") == 1,
  "data=" .. tostring(dynastyData) .. " n=" .. tostring(countSent("ke_powerup")))

local oldDraw, oldSound, oldMark = M._mysteryDraw, M._playMysterySound, M._markMysteryUsed
M._playMysterySound = function() return false end
M._markMysteryUsed = function() end

sent = {}
M._mysteryDraw = function() return "night" end
M.ke_powerup_granted("73|mystery")
local mysteryNight = lastSentData("ke_powerup")
report("mystery_night_uses_mystery_token",
  mysteryNight == "night|73",
  "data=" .. tostring(mysteryNight))

sent = {}
M._mysteryDraw = function() return "dynasty" end
M.ke_powerup_granted("74|mystery")
local mysteryDynasty = lastSentData("ke_powerup")
report("mystery_dynasty_uses_mystery_token",
  mysteryDynasty == "dynasty|74",
  "data=" .. tostring(mysteryDynasty))

M._mysteryDraw, M._playMysterySound, M._markMysteryUsed = oldDraw, oldSound, oldMark

-- Dynasty time change must not leave hundreds of map dynamic lights enabled.
do
  local lightState = {}
  local lightObjects = {}
  for i = 1, 3 do
    local id = 100 + i
    lightState[id] = true
    lightObjects[id] = {
      obj = {
        setLightEnabled = function(self, enabled) lightState[id] = enabled end,
        isSubClassOf = function(self, cls) return cls == "LightBase" end,
      },
    }
  end
  scenetree.DynamicLights = {
    obj = {
      getCount = function() return 3 end,
      idAt = function(self, i) return 101 + i end,
    },
  }
  scenetree.MissionLights = {
    obj = {
      getCount = function() return 1 end,
      idAt = function(self, i) return 102 end,
    },
  }
  scenetree.findObjectById = function(id) return lightObjects[id] end
  local realClock = os.clock
  local fakeClock = 1000
  os.clock = function() return fakeClock end
  M._eventMapLightsQueue = nil
  M._eventMapLightsEventId = nil
  M.onDynastyTrack("22|evt-d-test")
  local scheduled = M._eventMapLightsQueue ~= nil and #M._eventMapLightsQueue == 2
  -- Simulate mainLevel.lua enabling the map light groups right after time change.
  for id = 101, 103 do lightState[id] = true end
  fakeClock = fakeClock + 0.3
  M._tickEventMapLights()
  local firstOk = true
  for id = 101, 103 do if lightState[id] ~= false then firstOk = false end end
  -- If the map re-enables once more (slow frame), the second pass catches it.
  for id = 101, 103 do lightState[id] = true end
  fakeClock = fakeClock + 0.7
  M._tickEventMapLights()
  local secondOk = true
  for id = 101, 103 do if lightState[id] ~= false then secondOk = false end end
  -- Retries with the same event id must not restart the suppression queue.
  M.onDynastyTrack("21|evt-d-test")
  local noReschedule = M._eventMapLightsQueue ~= nil and #M._eventMapLightsQueue == 0
  report("event_map_lights_suppressed",
    scheduled and firstOk and secondOk and noReschedule,
    string.format("sched=%s first=%s second=%s retry=%s", tostring(scheduled),
      tostring(firstOk), tostring(secondOk), tostring(noReschedule)))
  os.clock = realClock
end

-- Night stays at 100%; Dynasty is level-matched to it (the dynasty clip is
-- mastered ~4.7 LU louder), so both event tracks play equally loud.
do
  local oldEngine, oldFS, oldScene = _G.Engine, _G.FS, _G.scenetree
  local volumes = {}
  local sounds = {}
  local nextId = 600
  _G.FS = {
    fileExists = function(self, path)
      return type(path) == "string"
        and (path:find("ke_night.ogg", 1, true) ~= nil
          or path:find("ke_dynasty.ogg", 1, true) ~= nil)
    end,
  }
  _G.Engine = {
    Audio = {
      createSource = function(bus, file)
        nextId = nextId + 1
        local id = nextId
        sounds[id] = {
          setVolume = function(self, value) volumes[id] = value end,
          play = function() end,
          stop = function() end,
        }
        return id
      end,
      deleteSource = function(id) sounds[id] = nil end,
    },
  }
  _G.scenetree = {
    findClassObjects = function() return {} end,
    findObject = function() return nil end,
    findObjectById = function(id) return sounds[id] end,
  }
  M._eventMapLightsQueue = nil
  M._eventMapLightsEventId = nil
  M.ke_night_track("25|evt-night-vol")
  local nightVol = volumes[nextId]
  M.onDynastyTrack("22|evt-dynasty-vol")
  local dynastyVol = volumes[nextId]
  M.ke_stop("")
  report("event_tracks_matched_max_volume",
    nightVol ~= nil and dynastyVol ~= nil
      and math.abs(nightVol - 1.0) < 0.001
      and math.abs(dynastyVol - 0.58) < 0.02,
    string.format("night=%s dynasty=%s", tostring(nightVol), tostring(dynastyVol)))
  _G.Engine, _G.FS, _G.scenetree = oldEngine, oldFS, oldScene
end

results_text = table.concat(results, "\n")
results_fail = failures
prints_text = table.concat(prints, "\n")
