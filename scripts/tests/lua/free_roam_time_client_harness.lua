-- Loads the real client extension and verifies free-roam night/dynasty use
-- the server time sync (ke_froam_time), keep an offline local-track fallback,
-- and preserve the race/??? claim-token path and track dedupe.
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
function vecmt:length() return math.sqrt(self.x*self.x + self.y*self.y + self.z*self.z) end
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
local function serverRecorder(name, data)
  sent[#sent + 1] = { name = tostring(name), data = tostring(data) }
end
_G.TriggerServerEvent = serverRecorder
_G.AddEventHandler = function() end
_G.RemoveEventHandler = function() end

local toasts = {}
_G.ui_toast = function(msg, title, kind, opts)
  toasts[#toasts + 1] = { msg = tostring(msg), title = tostring(title), kind = tostring(kind) }
end
local screenMessages = {}
_G.ui_message = function(txt, ttl, id, icon)
  screenMessages[#screenMessages + 1] = tostring(txt)
end
_G.guihooks = { trigger = function() end }

local vehiclePos = vec(0, 0, 0)
local function setVehiclePos(x, y, z) vehiclePos = vec(x, y, z) end
local vehicle = {
  getPosition = function() return vec(vehiclePos.x, vehiclePos.y, vehiclePos.z) end,
  getVelocity = function() return vec(0, 0, 0) end,
  getDirectionVector = function() return vec(0, 1, 0) end,
  getID = function() return 4242 end,
  getRefNodeId = function() return 0 end,
  getClassName = function() return "BeamNGVehicle" end,
  queueLuaCommand = function() end,
}
_G.be = {
  getPlayerVehicle = function() return vehicle end,
  getObjectCount = function() return 0 end,
  getObject = function() return nil end,
}
_G.MPVehicleGE = { isOwn = function() return false end, getServerVehicleID = function() return nil end }
_G.getCameraTransform = function() return nil end
_G.extensions = {}
_G.map = { getMap = function() return { nodes = {} } end }

local nextSourceId = 100
local sources = {}
local createCount, playCount = 0, 0
_G.Engine = {
  Audio = {
    playOnce = function() return true end,
    createSource = function(bus, file)
      nextSourceId = nextSourceId + 1
      local id = nextSourceId
      createCount = createCount + 1
      sources[id] = { bus = bus, file = file, volume = 0, playing = false }
      return id
    end,
    deleteSource = function(id)
      if sources[id] then sources[id].deleted = true end
    end,
  },
}
_G.scenetree = {
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
  findObjectById = function(id)
    local src = sources[tonumber(id)]
    if not src then return nil end
    return {
      setVolume = function(_, v) src.volume = v end,
      play = function(_)
        src.playing = true
        playCount = playCount + 1
      end,
      stop = function(_) src.playing = false end,
    }
  end,
}
_G.FS = {
  fileExists = function(self, path)
    path = tostring(path or "")
    return path:find("ke_night", 1, true) ~= nil
      or path:find("ke_dynasty", 1, true) ~= nil
  end,
}

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

local function reset()
  sent = {}
  toasts = {}
  screenMessages = {}
  createCount, playCount = 0, 0
end

local function countSent(name)
  local n = 0
  for _, item in ipairs(sent) do
    if item.name == name then n = n + 1 end
  end
  return n
end

local function lastSent(name)
  local last = nil
  for _, item in ipairs(sent) do
    if item.name == name then last = item.data end
  end
  return last
end

local function toastText()
  local parts = {}
  for _, t in ipairs(toasts) do
    parts[#parts + 1] = t.title .. " | " .. t.msg
  end
  return table.concat(parts, " || ")
end

local function screenText()
  return table.concat(screenMessages, " || ")
end

local function spawnFreeRoam(kind)
  setVehiclePos(0, 0, 0)
  M._froamBags = { fun = { kind } }
  -- Same seed/pool as the defaults keeps the manually seeded bag; count 1
  -- with an empty map creates one fallback sphere at (120, 0, 1).
  M.ke_froam("1|fun|0|1|100|25|30|0")
  setVehiclePos(120, 0, 0)
end

-- 1. Online free-roam night: sends ke_froam_time and does not start the
-- local track (the server's ke_night_track does that for every client).
reset()
spawnFreeRoam("night")
M.onUpdate(0.1)
local nightToast = toastText()
local nightScreen = screenText()
report("froam_night_sends_server_time",
  countSent("ke_froam_time") == 1 and lastSent("ke_froam_time") == "night"
    and countSent("ke_powerup") == 0 and createCount == 0 and playCount == 0
    and nightToast:find("Night on the track!", 1, true) ~= nil
    and not nightToast:find("does not change", 1, true)
    and not nightToast:find("Небо не меняется", 1, true)
    and not nightScreen:find("does not change", 1, true),
  "froam=" .. tostring(countSent("ke_froam_time"))
    .. " data=" .. tostring(lastSent("ke_froam_time"))
    .. " powerup=" .. tostring(countSent("ke_powerup"))
    .. " create=" .. tostring(createCount)
    .. " toast=" .. nightToast)

-- 2. Online free-roam dynasty: sends ke_froam_time("dynasty"), no local audio.
reset()
spawnFreeRoam("dynasty")
M.onUpdate(2.0)
local dynastyToast = toastText()
report("froam_dynasty_sends_server_time",
  countSent("ke_froam_time") == 1 and lastSent("ke_froam_time") == "dynasty"
    and countSent("ke_powerup") == 0 and createCount == 0 and playCount == 0
    and dynastyToast:find("Dynasty on the track!", 1, true) ~= nil
    and not dynastyToast:find("does not change", 1, true)
    and not dynastyToast:find("Небо не меняется", 1, true),
  "froam=" .. tostring(countSent("ke_froam_time"))
    .. " data=" .. tostring(lastSent("ke_froam_time"))
    .. " create=" .. tostring(createCount)
    .. " toast=" .. dynastyToast)

-- 3. Race and ??? branches still use ke_powerup with the claim token and do
-- not call ke_froam_time (or start a local track when the server exists).
reset()
M.ke_powerup_granted("81|night")
local raceNight = lastSent("ke_powerup")
reset()
M.ke_powerup_granted("82|dynasty")
local raceDynasty = lastSent("ke_powerup")
report("race_tokens_unchanged",
  raceNight == "night|81" and raceDynasty == "dynasty|82"
    and countSent("ke_froam_time") == 0 and createCount == 0,
  "night=" .. tostring(raceNight) .. " dynasty=" .. tostring(raceDynasty)
    .. " froam=" .. tostring(countSent("ke_froam_time"))
    .. " create=" .. tostring(createCount))

-- 4. Offline fallback without TriggerServerEvent: local track still plays.
_G.TriggerServerEvent = nil
reset()
spawnFreeRoam("night")
M.onUpdate(2.0)
local offlineNight = toastText()
local offlineNightCreate = createCount
local offlineNightPlay = playCount
report("offline_night_local_fallback",
  #sent == 0 and offlineNightCreate >= 1 and offlineNightPlay >= 1
    and offlineNight:find("Offline", 1, true) ~= nil,
  "sent=" .. tostring(#sent) .. " create=" .. tostring(offlineNightCreate)
    .. " play=" .. tostring(offlineNightPlay) .. " toast=" .. offlineNight)

reset()
spawnFreeRoam("dynasty")
M.onUpdate(2.0)
local offlineDynasty = toastText()
report("offline_dynasty_local_fallback",
  #sent == 0 and createCount >= 1 and playCount >= 1
    and offlineDynasty:find("Offline", 1, true) ~= nil,
  "sent=" .. tostring(#sent) .. " create=" .. tostring(createCount)
    .. " play=" .. tostring(playCount) .. " toast=" .. offlineDynasty)

_G.TriggerServerEvent = serverRecorder

-- 5. Track dedupe by event id still works for server retries and sharing
-- between night and dynasty.
pcall(M.ke_stop, "")
reset()
M.ke_night_track("25|evt-night")
M.ke_night_track("25|evt-night")
local firstTrack = createCount
M.ke_dynasty_track("22|evt-night")
local crossTrack = createCount
M.ke_dynasty_track("22|evt-dyn")
M.ke_dynasty_track("22|evt-dyn")
local secondTrack = createCount
M.ke_night_track("25|evt-dyn")
local reverseCross = createCount
report("track_dedupe_by_event_id",
  firstTrack == 1 and crossTrack == 1 and secondTrack == 2 and reverseCross == 2,
  "first=" .. tostring(firstTrack) .. " cross=" .. tostring(crossTrack)
    .. " second=" .. tostring(secondTrack) .. " reverse=" .. tostring(reverseCross))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(prints, "\n")
