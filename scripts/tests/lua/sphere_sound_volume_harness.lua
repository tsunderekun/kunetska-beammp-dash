-- Loads the real client extension with a minimal BeamNG mock and checks the
-- sphere / powerup sound volume setting: defaults, clamping, JSON persistence,
-- volume routing per sound kind, and the modScript stubs.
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

local jsonStore = {}
local jsonWrites = {}
_G.jsonReadFile = function(path) return jsonStore[path] end
_G.jsonWriteFile = function(path, data, pretty)
  jsonStore[path] = data
  jsonWrites[#jsonWrites + 1] = { path = path, data = data, pretty = pretty }
end

local soundFileExists = true
_G.FS = {
  fileExists = function(self, path) return soundFileExists end,
  findFiles = function() return {} end,
}
local soundCalls = {}
_G.Engine = {
  Audio = {
    playOnce = function(bus, name, opts)
      soundCalls[#soundCalls + 1] = {
        bus = bus,
        name = tostring(name),
        volume = opts and opts.volume,
      }
      return 1
    end,
  },
}

_G.TriggerServerEvent = function() end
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

local function near(a, b)
  return type(a) == "number" and math.abs(a - b) < 0.0001
end

report("sphere_default_volume",
  near(M.getSphereVolume(), 1.0) and near(ke_uiGetSphereVolume(), 1.0),
  "get=" .. tostring(M.getSphereVolume()) .. " ui=" .. tostring(ke_uiGetSphereVolume()))

local setLow = M.setSphereVolume(-5)
local setHigh = M.setSphereVolume(150)
report("sphere_set_get_clamp",
  near(setLow, 0) and near(setHigh, 1) and near(M.getSphereVolume(), 1),
  "low=" .. tostring(setLow) .. " high=" .. tostring(setHigh))

local pct = ke_uiSetSphereVolume(50)
local frac = ke_uiSetSphereVolume(0.25)
local zero = ke_uiSetSphereVolume(0)
local one = ke_uiSetSphereVolume(1)
report("sphere_bridge_fraction_and_percent",
  near(pct, 0.5) and near(frac, 0.25) and near(zero, 0) and near(one, 1)
    and near(ke_uiGetSphereVolume(), 1),
  string.format("pct=%s frac=%s zero=%s one=%s", tostring(pct), tostring(frac),
    tostring(zero), tostring(one)))

jsonWrites = {}
ke_uiSetSphereVolume(50)
local lastWrite = jsonWrites[#jsonWrites]
report("sphere_persists_json",
  lastWrite ~= nil
    and lastWrite.path == "/settings/kunetskaEvents_sounds.json"
    and type(lastWrite.data) == "table"
    and near(lastWrite.data.sphereVolume, 0.5),
  "writes=" .. tostring(#jsonWrites) .. " path=" .. tostring(lastWrite and lastWrite.path)
    .. " value=" .. tostring(lastWrite and lastWrite.data and lastWrite.data.sphereVolume))

M._audio.sphereVolume = 1.0
M._audio.loadSphereVolume()
local loaded = ke_uiGetSphereVolume()
jsonStore["/settings/kunetskaEvents_sounds.json"] = { sphereVolume = 3 }
M._audio.loadSphereVolume()
local loadedHigh = ke_uiGetSphereVolume()
jsonStore["/settings/kunetskaEvents_sounds.json"] = { sphereVolume = -2 }
M._audio.loadSphereVolume()
local loadedLow = ke_uiGetSphereVolume()
jsonStore["/settings/kunetskaEvents_sounds.json"] = { sphereVolume = "oops" }
M._audio.loadSphereVolume()
local loadedKeep = ke_uiGetSphereVolume()
report("sphere_load_persisted_and_clamps",
  near(loaded, 0.5) and near(loadedHigh, 1) and near(loadedLow, 0) and near(loadedKeep, 0),
  string.format("loaded=%s high=%s low=%s keep=%s", tostring(loaded),
    tostring(loadedHigh), tostring(loadedLow), tostring(loadedKeep)))

-- powerup raw sound uses the sphere volume
soundFileExists = true
ke_uiSetSphereVolume(0.4)
soundCalls = {}
M._audio.playEventSound("powerup")
local rawCall = soundCalls[1]
report("powerup_raw_uses_sphere_volume",
  #soundCalls == 1 and rawCall ~= nil and rawCall.name:find("ke_powerup.wav", 1, true) ~= nil
    and near(rawCall.volume, 0.4),
  "calls=" .. tostring(#soundCalls) .. " name=" .. tostring(rawCall and rawCall.name)
    .. " vol=" .. tostring(rawCall and rawCall.volume))

-- powerup fallback event uses the sphere volume
soundFileExists = false
soundCalls = {}
M._audio.playEventSound("powerup")
local fallbackCall = soundCalls[1]
report("powerup_fallback_uses_sphere_volume",
  #soundCalls == 1 and fallbackCall ~= nil and fallbackCall.name == "event:UI_Checkpoint"
    and near(fallbackCall.volume, 0.4),
  "calls=" .. tostring(#soundCalls) .. " name=" .. tostring(fallbackCall and fallbackCall.name)
    .. " vol=" .. tostring(fallbackCall and fallbackCall.volume))

-- other sounds stay at full volume regardless of the sphere slider
soundFileExists = true
ke_uiSetSphereVolume(0.4)
local otherKinds = {
  { kind = "go", file = "ke_go.wav" },
  { kind = "prepare", file = "ke_prepare.wav" },
  { kind = "penalty", file = "ke_alert.wav" },
  { kind = "finish", file = "ke_finish.wav" },
  { kind = "countdown", file = "ke_beep.wav" },
  { kind = "disq", file = "ke_alert.wav" },
  { kind = "crash", file = "ke_alert.wav" },
}
local othersOk = true
local otherDetail = ""
for _, item in ipairs(otherKinds) do
  soundCalls = {}
  M._audio.playEventSound(item.kind)
  local call = soundCalls[1]
  if #soundCalls ~= 1 or not call or not call.name:find(item.file, 1, true)
      or not near(call.volume, 1.0) then
    othersOk = false
    otherDetail = item.kind .. " n=" .. tostring(#soundCalls) .. " name="
      .. tostring(call and call.name) .. " vol=" .. tostring(call and call.volume)
    break
  end
end
report("other_sounds_ignore_sphere_volume", othersOk, otherDetail)

soundFileExists = false
soundCalls = {}
M._audio.playEventSound("go")
local goFallback = soundCalls[1]
report("other_fallback_volume_one",
  #soundCalls == 1 and goFallback ~= nil and goFallback.name == "event:UI_CountdownGo"
    and near(goFallback.volume, 1.0),
  "calls=" .. tostring(#soundCalls) .. " name=" .. tostring(goFallback and goFallback.name)
    .. " vol=" .. tostring(goFallback and goFallback.volume))

-- zero sphere volume skips powerup entirely (no raw file and no fallback event)
ke_uiSetSphereVolume(0)
M._audio.failedSoundKinds = {}
soundCalls = {}
soundFileExists = true
local okRaw, errRaw = pcall(M._audio.playEventSound, "powerup")
soundFileExists = false
local okEvt, errEvt = pcall(M._audio.playEventSound, "powerup")
local failedLogged = M._audio.failedSoundKinds.powerup == true
report("powerup_zero_skips_playback",
  okRaw and okEvt and #soundCalls == 0 and not failedLogged,
  "okRaw=" .. tostring(okRaw) .. " okEvt=" .. tostring(okEvt)
    .. " err=" .. tostring(errRaw or errEvt) .. " calls=" .. tostring(#soundCalls)
    .. " failed=" .. tostring(failedLogged))

soundCalls = {}
soundFileExists = true
M._audio.playEventSound("go")
local goAtZero = soundCalls[1]
report("go_still_plays_at_sphere_zero",
  #soundCalls == 1 and goAtZero ~= nil and near(goAtZero.volume, 1.0),
  "calls=" .. tostring(#soundCalls) .. " vol=" .. tostring(goAtZero and goAtZero.volume))

-- playRawSound takes an explicit volume and skips at <= 0
soundCalls = {}
local rawOk = M._audio.playRawSound("art/sound/ke_powerup.wav", 0.3)
local rawZero = M._audio.playRawSound("art/sound/ke_powerup.wav", 0)
report("play_raw_sound_volume_argument",
  rawOk == true and #soundCalls == 1 and near(soundCalls[1].volume, 0.3) and rawZero == false,
  "rawOk=" .. tostring(rawOk) .. " calls=" .. tostring(#soundCalls)
    .. " vol=" .. tostring(soundCalls[1] and soundCalls[1].volume)
    .. " rawZero=" .. tostring(rawZero))

-- modScript defines safe fallback stubs when the extension is not loaded yet
local realGet, realSet = ke_uiGetSphereVolume, ke_uiSetSphereVolume
_G.ke_uiGetSphereVolume = nil
_G.ke_uiSetSphereVolume = nil
local oldLoad, oldRegister = _G.load, _G.registerCoreModule
_G.registerCoreModule = function() end
_G.load = function() end
local stubLoadOk, stubLoadErr = pcall(dofile,
  "plugins/client/KunetskaEvents/scripts/KunetskaEvents/modScript.lua")
local stubGet = stubLoadOk and ke_uiGetSphereVolume and ke_uiGetSphereVolume()
local stubSetOk, stubSetErr = true, nil
if stubLoadOk and ke_uiSetSphereVolume then
  stubSetOk, stubSetErr = pcall(ke_uiSetSphereVolume, 0.5)
end
report("modscript_sphere_stubs_safe",
  stubLoadOk and stubSetOk and type(stubGet) == "number" and near(stubGet, 1.0),
  "load=" .. tostring(stubLoadOk) .. " " .. tostring(stubLoadErr)
    .. " set=" .. tostring(stubSetOk) .. " " .. tostring(stubSetErr)
    .. " get=" .. tostring(stubGet))
_G.load, _G.registerCoreModule = oldLoad, oldRegister
_G.ke_uiGetSphereVolume, _G.ke_uiSetSphereVolume = realGet, realSet

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(prints, "\n")
