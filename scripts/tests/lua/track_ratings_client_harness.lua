-- Loads the real client extension with a mock BeamNG environment and exercises
-- the track-rating protocol: ke_track_vote parsing, HUD payloads, expiry,
-- late-mount re-emit and the ke_vote_track global bridge.
-- Run from the repository root:
--   dofile("scripts/tests/lua/track_ratings_client_harness.lua")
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

local trackVoteEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    if name == "KunetskaTrackVote" then
      trackVoteEvents[#trackVoteEvents + 1] = payload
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

-- Controllable wall clock: the protocol stores a deadline from os.time().
local now = 1000000
os.time = function() return now end

local function lastVote()
  return trackVoteEvents[#trackVoteEvents]
end

local function sentFor(name)
  local out = {}
  for _, item in ipairs(sent) do
    if item.name == name then out[#out + 1] = item.data end
  end
  return out
end

-- 1. show|race_id|seconds parses into the HUD payload and stores the window.
trackVoteEvents = {}
M.ke_track_vote("show|r1|30")
local vote = lastVote()
report("track_vote_show_payload",
  vote ~= nil and vote.show == true and vote.race_id == "r1" and vote.seconds == 30
    and vote.vote == nil and M._trackVote.show == true and M._trackVote.race_id == "r1"
    and M._trackVote.deadline == now + 30,
  vote and string.format("show=%s id=%s sec=%s", tostring(vote.show),
    tostring(vote.race_id), tostring(vote.seconds)))

-- 2. Dashed race ids (time-counter) work; seconds are clamped and invalid
-- payloads close the window instead of leaving a half-broken prompt.
trackVoteEvents = {}
M.ke_track_vote("show|1700000-5|9999")
vote = lastVote()
local dashedOk = vote ~= nil and vote.show == true and vote.race_id == "1700000-5"
  and vote.seconds == 600
M.ke_track_vote("hide")
local hideOk = lastVote() ~= nil and lastVote().show == false
trackVoteEvents = {}
M.ke_track_vote("show|bad id|30")
M.ke_track_vote("show|-1|30")
M.ke_track_vote("show|r1|0")
M.ke_track_vote("show|r1|-5")
M.ke_track_vote("garbage")
M.ke_track_vote("")
M.ke_track_vote(nil)
local invalidOk = #trackVoteEvents >= 7
for _, item in ipairs(trackVoteEvents) do
  if item.show ~= false then invalidOk = false end
end
report("track_vote_clamps_and_invalid_hides",
  dashedOk and hideOk and invalidOk and M._trackVote.show == false,
  string.format("dashed=%s hide=%s invalid=%s", tostring(dashedOk), tostring(hideOk),
    tostring(invalidOk)))

-- 3. ke_vote_track sends race_id|1 / race_id|-1 / race_id|0 and accepts
-- numeric and string forms. Invalid votes are dropped without a packet.
M.ke_track_vote("show|r1|30")
sent = {}
local v1 = M.ke_vote_track(1)
local v2 = M.ke_vote_track(-1)
local v3 = M.ke_vote_track(0)
local s1 = M.ke_vote_track("1")
local s2 = M.ke_vote_track("-1")
local s0 = M.ke_vote_track("0")
local bad1 = M.ke_vote_track(2)
local bad2 = M.ke_vote_track("x")
local bad3 = M.ke_vote_track(nil)
local wire = sentFor("ke_vote_track")
report("track_vote_wire_payloads",
  v1 == true and v2 == true and v3 == true and s1 == true and s2 == true and s0 == true
    and bad1 == false and bad2 == false and bad3 == false
    and #wire == 6
    and wire[1] == "r1|1" and wire[2] == "r1|-1" and wire[3] == "r1|0"
    and wire[4] == "r1|1" and wire[5] == "r1|-1" and wire[6] == "r1|0"
    and M._trackVote.vote == 0 and M._trackVote.sent == true,
  table.concat(wire, ","))

-- 4. Re-sent show for the same race keeps the local choice; a new race_id
-- resets it; hide closes the window and rejects further votes.
M.ke_track_vote("show|r1|25")
vote = lastVote()
local sameRaceOk = vote ~= nil and vote.show == true and vote.seconds == 25
  and vote.vote == 0
M.ke_track_vote("show|r2|30")
vote = lastVote()
local newRaceOk = vote ~= nil and vote.show == true and vote.race_id == "r2"
  and vote.vote == nil
M.ke_track_vote("hide")
sent = {}
local afterHide = M.ke_vote_track(1)
report("track_vote_state_and_hide",
  sameRaceOk and newRaceOk and afterHide == false and #sent == 0
    and lastVote() ~= nil and lastVote().show == false and M._trackVote.show == false,
  string.format("same=%s new=%s afterHide=%s sent=%d", tostring(sameRaceOk),
    tostring(newRaceOk), tostring(afterHide), #sent))

-- 5. Expiry closes the window: clicks after the deadline are dropped and the
-- HUD receives show=false.
M.ke_track_vote("show|r3|10")
sent = {}
now = now + 11
local expiredVote = M.ke_vote_track(1)
report("track_vote_expiry",
  expiredVote == false and #sent == 0 and M._trackVote.show == false
    and lastVote() ~= nil and lastVote().show == false,
  string.format("vote=%s sent=%d show=%s", tostring(expiredVote), #sent,
    tostring(M._trackVote.show)))

-- 6. Late-mounting HUD: ke_uiHudReady re-emits the active window with the
-- remaining seconds, and emits nothing for a closed window.
M.ke_track_vote("show|r4|30")
now = now + 5
trackVoteEvents = {}
ke_uiHudReady()
vote = lastVote()
local readyOk = vote ~= nil and vote.show == true and vote.race_id == "r4"
  and vote.seconds == 25
M.ke_track_vote("hide")
trackVoteEvents = {}
ke_uiHudReady()
report("track_vote_hud_ready_reemits_active",
  readyOk and #trackVoteEvents == 0,
  vote and string.format("show=%s id=%s sec=%s extra=%d", tostring(vote.show),
    tostring(vote.race_id), tostring(vote.seconds), #trackVoteEvents))

-- 7. Global engineLua bridge exists and delegates to the same protocol.
M.ke_track_vote("show|r5|30")
sent = {}
local globalOk = type(ke_vote_track) == "function"
  and M.ke_vote_track == ke_vote_track
  and ke_vote_track(1) == true
report("track_vote_global_bridge",
  globalOk and #sent == 1 and sent[1].name == "ke_vote_track"
    and sent[1].data == "r5|1",
  sent[1] and (sent[1].name .. "=" .. sent[1].data) or tostring(globalOk))

-- 8. Handler mirror and safe entry: ke_track_vote can be called directly by
-- BeamMP and through the M mirror.
report("track_vote_handler_present",
  type(M.ke_track_vote) == "function" and type(ke_vote_track) == "function",
  tostring(type(M.ke_track_vote)) .. "/" .. tostring(type(ke_vote_track)))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
