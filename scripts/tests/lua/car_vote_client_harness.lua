-- Loads the real client extension with a mock BeamNG environment and exercises
-- the car vote protocol (car_pick_mode=vote): ke_car_vote parsing, counts by
-- 1-based item index, blind mode, HUD payloads, expiry, late-mount re-emit,
-- lifecycle cleanup and the ke_vote_car global bridge.
-- Run from the repository root:
--   dofile("scripts/tests/lua/car_vote_client_harness.lua")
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

local carVoteEvents = {}
local carPickEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    if name == "KunetskaCarVote" then
      carVoteEvents[#carVoteEvents + 1] = payload
    elseif name == "KunetskaCarPick" then
      carPickEvents[#carPickEvents + 1] = payload
    end
  end,
}

_G.be = { getPlayerVehicle = function() return nil end }
_G.getCameraTransform = function() return nil end
_G.map = { getMap = function() return { nodes = {} } end }
_G.scenetree = {
  findClassObject = function() return nil end,
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
}

local M = dofile("plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua")

-- Controllable clocks: the vote stores a monotonic local deadline from
-- os.clock() and throttles its tick with os.clock(). os.time() is kept as a
-- decoy to prove the vote TTL no longer depends on the wall clock.
local now = 2000000
local clock = 100
os.time = function() return now end
os.clock = function() return clock end

local function lastVote()
  return carVoteEvents[#carVoteEvents]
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

local function voteShow(seq, round, maxRounds, sec, blind, voted, total, myVote, counts, items)
  return "show|1|" .. seq .. "|" .. round .. "|" .. maxRounds .. "|" .. sec .. "|" .. blind .. "|"
    .. voted .. "|" .. total .. "|" .. myVote .. "|" .. counts .. "|" .. table.concat(items, "~")
end

local COVET = item("covet", "Ibishu Covet", "covet_config", "150", "1050", "FWD",
  "manual", "180", "8.5", "220", "turbo", "/vehicles/covet/covet_config.jpg")
local HOPPER = item("hopper", "SBR Hopper", "hopper_cfg", "", "1200", "RWD",
  "", "", "", "", "super", "")

-- 1. Full show parses header fields, counts by 1-based item index, myVote,
-- items (12 fields each) and sets the clock-based deadline.
carVoteEvents = {}
M.ke_car_vote(voteShow("7", "1", "2", "20", "0", "1", "3", "covet", "1=2,2=1", { COVET, HOPPER }))
local ev = lastVote()
local covet = findModel(ev, "covet")
local hopper = findModel(ev, "hopper")
local st = M._carVote
report("car_vote_show_parses_fields",
  ev ~= nil and ev.show == true and ev.seq == "7" and ev.round == 1
    and ev.maxRounds == 2 and ev.seconds == 20 and ev.blind == false
    and ev.voted == 1 and ev.total == 3 and ev.myVote == "covet"
    and type(ev.counts) == "table" and ev.counts[1] == 2 and ev.counts[2] == 1
    and type(ev.models) == "table" and #ev.models == 2
    and covet ~= nil and covet.name == "Ibishu Covet"
    and covet.config == "covet_config" and covet.hp == 150 and covet.weight == 1050
    and covet.drive == "FWD" and covet.trans == "manual" and covet.top == 180
    and covet.accel == 8.5 and covet.torque == 220 and covet.induction == "turbo"
    and covet.preview == "/vehicles/covet/covet_config.jpg"
    and hopper ~= nil and hopper.name == "SBR Hopper" and hopper.config == "hopper_cfg"
    and hopper.hp == 0 and hopper.weight == 1200 and hopper.drive == "RWD"
    and hopper.trans == "" and hopper.top == 0 and hopper.accel == 0
    and hopper.torque == 0 and hopper.induction == "super" and hopper.preview == ""
    and st.show == true and st.seq == "7" and st.round == 1 and st.maxRounds == 2
    and st.seconds == 20 and st.localDeadline == clock + 20 and st.deadline == nil
    and st.blind == false
    and st.voted == 1 and st.total == 3 and st.myVote == "covet"
    and st.counts[1] == 2 and st.counts[2] == 1 and #st.models == 2
    and st.nextCheck == 0,
  ev and string.format("show=%s seq=%s round=%s max=%s sec=%s voted=%s total=%s my=%s n=%s",
    tostring(ev.show), tostring(ev.seq), tostring(ev.round), tostring(ev.maxRounds),
    tostring(ev.seconds), tostring(ev.voted), tostring(ev.total), tostring(ev.myVote),
    tostring(ev.models and #ev.models)))

-- 2. Rerun round with "-" myVote/counts clears them; same-seq updates replace
-- counts and myVote; a new seq resets prior local state.
M.ke_car_vote(voteShow("8", "2", "2", "15", "0", "0", "2", "-", "-", { COVET }))
ev = lastVote()
local rerunOk = ev ~= nil and ev.show == true and ev.seq == "8" and ev.round == 2
  and ev.maxRounds == 2 and ev.seconds == 15 and ev.myVote == ""
  and type(ev.counts) == "table" and next(ev.counts) == nil
  and #ev.models == 1 and M._carVote.myVote == "" and M._carVote.seq == "8"
M.ke_car_vote(voteShow("8", "2", "2", "15", "0", "1", "2", "hopper", "1=1", { COVET, HOPPER }))
ev = lastVote()
local sameSeqOk = ev ~= nil and ev.seq == "8" and ev.myVote == "hopper"
  and ev.counts[1] == 1 and ev.voted == 1 and M._carVote.myVote == "hopper"
M.ke_car_vote(voteShow("9", "1", "2", "20", "0", "0", "1", "-", "-", { COVET }))
ev = lastVote()
local newSeqOk = ev ~= nil and ev.seq == "9" and ev.myVote == ""
  and next(ev.counts) == nil and #ev.models == 1 and M._carVote.myVote == ""
report("car_vote_rounds_and_new_seq_reset",
  rerunOk and sameSeqOk and newSeqOk,
  string.format("rerun=%s same=%s new=%s", tostring(rerunOk),
    tostring(sameSeqOk), tostring(newSeqOk)))

-- 3. Counts are filtered to 1..#entries, clamped 0..255; blind=1 ignores
-- counts even when present, including on a same-seq update after live counts.
carVoteEvents = {}
M.ke_car_vote(voteShow("10", "1", "2", "20", "0", "2", "3", "-",
  "1=2,3=9,bad,0=5,-1=2,2=300", { COVET, HOPPER }))
ev = lastVote()
local boundsOk = ev ~= nil and ev.counts[1] == 2 and ev.counts[2] == 255
  and ev.counts[3] == nil and ev.counts[0] == nil and ev.counts[-1] == nil
M.ke_car_vote(voteShow("10", "1", "2", "20", "1", "2", "3", "-",
  "1=2,2=1", { COVET, HOPPER }))
ev = lastVote()
local blindOk = ev ~= nil and ev.blind == true and type(ev.counts) == "table"
  and next(ev.counts) == nil and M._carVote.blind == true
  and next(M._carVote.counts) == nil
report("car_vote_counts_and_blind",
  boundsOk and blindOk,
  ev and string.format("bounds=%s blind=%s", tostring(boundsOk), tostring(blindOk)))

-- 4. Seconds, voted/total and item fields are clamped/sanitized; empty name
-- falls back to the model; a path-like preview with ".." is rejected.
carVoteEvents = {}
local longName = string.rep("A", 100)
local longConfig = string.rep("C", 140)
local longDrive = string.rep("D", 40)
local longTrans = string.rep("T", 40)
local longInduction = string.rep("I", 50)
local longPreview = "/vehicles/covet/" .. string.rep("p", 190) .. ".jpg"
local longItem = item("covet", longName, longConfig, "1e999", "999999", longDrive,
  longTrans, "5000", "999", "-5", longInduction, longPreview)
M.ke_car_vote(voteShow("11", "1", "2", "999", "0", "999", "-5", "-", "-", { longItem }))
ev = lastVote()
local c = ev and ev.models and ev.models[1]
local clampOk = ev ~= nil and ev.show == true and ev.seconds == 120
  and ev.voted == 0 and ev.total == 0
  and c ~= nil and #c.name == 80 and #c.config == 120
  and c.hp == 0 and c.weight == 100000 and c.top == 1000 and c.accel == 120
  and c.torque == 0 and #c.drive == 24 and #c.trans == 24
  and #c.induction == 32 and #c.preview == 160
-- voted is clamped to total (9 of 2 -> 2 of 2).
M.ke_car_vote(voteShow("11", "1", "2", "20", "0", "9", "2", "-", "-", { COVET }))
ev = lastVote()
local votedClampOk = ev ~= nil and ev.voted == 2 and ev.total == 2
  and M._carVote.voted == 2 and M._carVote.total == 2
M.ke_car_vote(voteShow("12", "1", "2", "0.4", "0", "0", "1", "-", "-",
  { item("covet", "", "", "", "", "", "", "", "", "", "", "/bad/../x.jpg") }))
ev = lastVote()
local minOk = ev ~= nil and ev.show == true and ev.seconds == 1
  and ev.models[1].model == "covet" and ev.models[1].name == "covet"
  and ev.models[1].preview == "" and M._carVote.seconds == 1
  and M._carVote.localDeadline == clock + 1
report("car_vote_clamps_fields",
  clampOk and votedClampOk and minOk,
  ev and string.format("sec=%s clamp=%s votedClamp=%s min=%s", tostring(ev.seconds),
    tostring(clampOk), tostring(votedClampOk), tostring(minOk)))

-- 5. hide and invalid/incomplete payloads close the window and emit hide.
M.ke_car_vote(voteShow("13", "1", "2", "15", "0", "0", "1", "-", "-", { COVET }))
carVoteEvents = {}
M.ke_car_vote("hide")
ev = lastVote()
local hideOk = ev ~= nil and ev.show == false
  and M._carVote.show == false and #M._carVote.models == 0
  and M._carVote.seq == "" and M._carVote.myVote == ""
  and next(M._carVote.counts) == nil and M._carVote.round == 0
  and M._carVote.maxRounds == 0 and M._carVote.seconds == 0
  and M._carVote.localDeadline == 0
carVoteEvents = {}
M.ke_car_vote(voteShow("bad seq!", "1", "2", "15", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("-1", "1", "2", "15", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "0", "2", "15", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "3", "2", "15", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "100", "2", "15", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "1", "0", "15", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "1", "100", "15", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "1", "2", "0", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "1", "2", "-5", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "1", "2", "abc", "0", "0", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "1", "2", "15", "0", "x", "1", "-", "-", { COVET }))
M.ke_car_vote(voteShow("14", "1", "2", "15", "0", "0", "1", "-", "-", { "" }))
M.ke_car_vote(voteShow("14", "1", "2", "15", "0", "0", "1", "-", "-", { "covet|Ibishu Covet|short" }))
M.ke_car_vote(voteShow("14", "1", "2", "15", "0", "0", "1", "-", "-",
  { item("bad;model", "Bad", "cfg", "1", "1", "FWD", "auto", "1", "1", "1", "na", "") }))
M.ke_car_vote("show|2|14|1|2|15|0|0|1|-|-|" .. COVET)
M.ke_car_vote("show|1|14|1|2|15|0|0|1|-|-")
M.ke_car_vote("show|1|14")
M.ke_car_vote("garbage")
M.ke_car_vote("")
M.ke_car_vote(nil)
M.ke_car_vote({})
local invalidOk = #carVoteEvents == 21
for _, e in ipairs(carVoteEvents) do
  if e.show ~= false then invalidOk = false end
end
report("car_vote_invalid_and_empty_hides",
  hideOk and invalidOk and M._carVote.show == false,
  string.format("hide=%s invalid=%s events=%d", tostring(hideOk),
    tostring(invalidOk), #carVoteEvents))

-- 6. ke_vote_car sends seq|model for an offered model before the deadline;
-- unknown/empty calls, repeats of the same vote and calls outside the vote
-- send nothing; changing the vote sends again; a new seq uses its own seq.
sent = {}
local beforeShow = ke_vote_car("covet")
M.ke_car_vote(voteShow("20", "1", "2", "20", "0", "0", "2", "-", "-", { COVET, HOPPER }))
local unknown = ke_vote_car("not_offered")
local emptyArg = ke_vote_car("")
local nilArg = ke_vote_car(nil)
local firstVote = ke_vote_car("hopper")
local repeatVote = ke_vote_car("hopper")
local changeVote = ke_vote_car("covet")
local wire = sentFor("ke_vote_car")
local wireOk = beforeShow == false and unknown == false and emptyArg == false
  and nilArg == false and firstVote == true and repeatVote == false
  and changeVote == true and #wire == 2 and wire[1] == "20|hopper"
  and wire[2] == "20|covet" and M._carVote.myVote == "covet"
M.ke_car_vote(voteShow("21", "2", "2", "15", "0", "0", "2", "-", "-", { COVET }))
sent = {}
local staleModel = ke_vote_car("hopper")
local nextSeq = ke_vote_car("covet")
local wire2 = sentFor("ke_vote_car")
report("car_vote_wire_payloads",
  wireOk and staleModel == false and nextSeq == true
    and #wire2 == 1 and wire2[1] == "21|covet"
    and M._carVote.myVote == "covet",
  table.concat(wire, ",") .. " / " .. table.concat(wire2, ","))

-- 7. Same seq re-show keeps a locally submitted vote when the server echoes
-- it; a new seq with "-" clears it; hide closes the window and rejects late
-- votes. A click exactly at the deadline hides and sends nothing.
M.ke_car_vote(voteShow("22", "1", "2", "20", "0", "1", "2", "-", "-", { COVET, HOPPER }))
ke_vote_car("hopper")
local optimistic = M._carVote.myVote == "hopper"
M.ke_car_vote(voteShow("22", "1", "2", "20", "0", "1", "2", "hopper", "2=1", { COVET, HOPPER }))
local echoed = M._carVote.myVote == "hopper" and lastVote().counts[2] == 1
M.ke_car_vote(voteShow("23", "2", "2", "15", "0", "0", "2", "-", "-", { COVET, HOPPER }))
local cleared = M._carVote.myVote == ""
M.ke_car_vote("hide")
sent = {}
local afterHide = ke_vote_car("covet")
local afterHideOk = afterHide == false and #sent == 0 and M._carVote.show == false
M.ke_car_vote(voteShow("24", "1", "2", "5", "0", "0", "1", "-", "-", { COVET }))
-- Wall-clock skew must not expire the vote; only the monotonic clock does.
now = now + 9999
clock = clock + 5
sent = {}
carVoteEvents = {}
local deadlineVote = ke_vote_car("covet")
report("car_vote_state_hide_and_deadline",
  optimistic and echoed and cleared and afterHideOk and deadlineVote == false
    and #sent == 0 and M._carVote.show == false
    and lastVote() ~= nil and lastVote().show == false,
  string.format("optimistic=%s echoed=%s cleared=%s afterHide=%s deadline=%s",
    tostring(optimistic), tostring(echoed), tostring(cleared),
    tostring(afterHideOk), tostring(deadlineVote)))

-- 8. Expiry via the tick closes the window: late votes are dropped and the
-- HUD receives show=false.
M.ke_car_vote(voteShow("30", "1", "2", "10", "0", "0", "1", "-", "-", { COVET }))
sent = {}
carVoteEvents = {}
now = now + 99999 -- wall-clock jump: the vote is still live locally
clock = clock + 4
M._carVoteTick()
local openAfterSkew = M._carVote.show == true
clock = clock + 7 -- local deadline passed
M._carVoteTick()
local expiredVote = ke_vote_car("covet")
-- A re-emit after local expiry also closes the state instead of leaving it open.
M.ke_car_vote(voteShow("31", "1", "2", "5", "0", "0", "1", "-", "-", { COVET }))
clock = clock + 6
carVoteEvents = {}
M._emitCarVote(M._carVote)
local emitExpiredOk = M._carVote.show == false and M._carVote.localDeadline == 0
  and lastVote() ~= nil and lastVote().show == false
report("car_vote_expiry",
  openAfterSkew and expiredVote == false and #sent == 0 and M._carVote.show == false
    and lastVote() ~= nil and lastVote().show == false and emitExpiredOk,
  string.format("skewOpen=%s vote=%s sent=%d show=%s events=%d emitExpired=%s",
    tostring(openAfterSkew), tostring(expiredVote),
    #sent, tostring(M._carVote.show), #carVoteEvents, tostring(emitExpiredOk)))

-- 9. Late-mounting HUD: ke_uiHudReady re-emits the active vote with the
-- remaining seconds, round/counters/myVote and models; a closed vote emits
-- nothing for KunetskaCarVote.
M.ke_car_vote(voteShow("32", "1", "2", "20", "0", "1", "3", "hopper", "1=2,2=1", { COVET, HOPPER }))
now = now + 5000 -- wall-clock skew does not change the remaining seconds
clock = clock + 5
carVoteEvents = {}
ke_uiHudReady()
ev = lastVote()
local readyOk = ev ~= nil and ev.show == true and ev.seq == "32"
  and ev.round == 1 and ev.maxRounds == 2 and ev.seconds == 15
  and ev.blind == false and ev.voted == 1 and ev.total == 3
  and ev.myVote == "hopper" and ev.counts[1] == 2 and ev.counts[2] == 1
  and #ev.models == 2
  and findModel(ev, "covet").preview == "/vehicles/covet/covet_config.jpg"
  and findModel(ev, "covet").accel == 8.5
M.ke_car_vote("hide")
carVoteEvents = {}
ke_uiHudReady()
local mutePickEvents = 0
for _, e in ipairs(carPickEvents) do
  if e.show == true then mutePickEvents = mutePickEvents + 1 end
end
report("car_vote_hud_ready_reemits_active",
  readyOk and #carVoteEvents == 0 and mutePickEvents == 0,
  ev and string.format("ready=%s extra=%d", tostring(readyOk), #carVoteEvents))

-- 10. Lifecycle cleanup: ke_stop, onClientEndMission and ke_prepare close an
-- active vote through the shared hook.
local function lifecycleCase(label, fn)
  M.ke_car_vote(voteShow("40", "1", "2", "20", "0", "0", "1", "-", "-", { COVET }))
  carVoteEvents = {}
  local ok, err = pcall(fn)
  local closed = ok and M._carVote.show == false and #M._carVote.models == 0
    and lastVote() ~= nil and lastVote().show == false
  return closed, (ok and label or (label .. ":" .. tostring(err)))
end
local stopOk, stopWhy = lifecycleCase("stop", function() M.ke_stop("harness") end)
local endOk, endWhy = lifecycleCase("end", function() M.onClientEndMission() end)
local prepareOk, prepareWhy = lifecycleCase("prepare", function()
  M.ke_prepare("covet|covet_config|1|Ibishu Covet|0|0|0|15|0|race|0|0|0|0|0|1|0|1|off|arcade|1|0|0|10|1|3")
end)
report("car_vote_lifecycle_cleanup",
  stopOk and endOk and prepareOk,
  string.format("stop=[%s] end=[%s] prepare=[%s]", stopWhy, endWhy, prepareWhy))

-- 11. Global engineLua bridge exists and delegates to the same protocol; the
-- M mirror is present for direct BeamMP calls; the ke_car_pick v2 state stays
-- untouched by vote events.
M.ke_car_pick("show|2|77|30|1|Alice|150|15|" .. COVET)
local pickBefore = M._carPick.show == true and M._carPick.seq == "77"
M.ke_car_vote(voteShow("33", "1", "2", "20", "0", "0", "1", "-", "-", { COVET }))
sent = {}
local globalOk = type(ke_vote_car) == "function"
  and M.ke_vote_car == ke_vote_car
  and ke_vote_car("covet") == true
  and type(M.ke_car_vote) == "function"
  and type(M._hideCarVote) == "function"
  and type(M._emitCarVote) == "function"
  and type(M._carVoteTick) == "function"
local pickUntouched = M._carPick.show == true and M._carPick.seq == "77"
report("car_vote_global_bridge",
  globalOk and pickBefore and pickUntouched and #sent == 1
    and sent[1].name == "ke_vote_car" and sent[1].data == "33|covet",
  sent[1] and (sent[1].name .. "=" .. sent[1].data) or tostring(globalOk))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
