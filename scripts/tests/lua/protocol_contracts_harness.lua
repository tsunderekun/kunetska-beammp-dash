-- Protocol contracts: server payload builders and client parsers must agree
-- on field counts (ke_prepare 26, wire item 12, ke_car_vote 12 header tokens,
-- ke_car_pick v2 9 header tokens) and malformed packets must be rejected.
local fake_now = 1000000
local fake_clock = 100
os.time = function() return fake_now end
os.clock = function() return fake_clock end

local sent = {}
local events = {}
local players = { [0] = "Player0", [1] = "Player1" }
local vehicles = {}

MP = {
  RegisterEvent = function() end,
  CreateEventTimer = function() end,
  GetPlayers = function() return players end,
  GetPlayerCount = function()
    local n = 0
    for _ in pairs(players) do n = n + 1 end
    return n
  end,
  GetPlayerName = function(pid) return players[pid] or ("Player" .. tostring(pid)) end,
  SendChatMessage = function(pid, msg) sent[#sent + 1] = tostring(msg) end,
  TriggerClientEvent = function(pid, event, data)
    events[#events + 1] = { pid = pid, event = tostring(event), data = data }
  end,
  GetPlayerIdentifiers = function(pid)
    return { beammp = tostring(100000 + (tonumber(pid) or 0)), ip = "10.0.0.1" }
  end,
  GetPlayerVehicles = function(pid)
    if vehicles[pid] then return { [1] = "vehicle" } end
    return {}
  end,
  GetPositionRaw = function(pid) return vehicles[pid] end,
  IsPlayerGuest = function() return false end,
  IsPlayerConnected = function(pid) return players[pid] ~= nil end,
  DropPlayer = function() end,
}
Util = { JsonDecode = function() return false, "no json" end }
local printed = {}
print = function(msg) printed[#printed + 1] = tostring(msg) end
local real_open, real_rename = io.open, os.rename
io.open = function(path, ...)
  if path:match("^/tmp/kunetska_") then return nil end
  return real_open(path, ...)
end
os.rename = function(source, target)
  if source:match("^/tmp/kunetska_") then return nil end
  if source:match("%.tmp%-%d+%-%d+$") then os.remove(target) end
  return real_rename(source, target)
end
os.execute = function() return true end

-- Client-side environment (loaded after the server plugin in the same VM).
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
  if len > 0 then self.x, self.y, self.z = self.x / len, self.y / len, self.z / len end
  return self
end
function vecmt:normalized() return vec(self.x, self.y, self.z):normalize() end
vecmt.__sub = function(a, b) return vec(a.x - b.x, a.y - b.y, a.z - b.z) end
vecmt.__add = function(a, b) return vec(a.x + b.x, a.y + b.y, a.z + b.z) end
vecmt.__unm = function(a) return vec(-a.x, -a.y, -a.z) end
vecmt.__mul = function(a, b)
  if type(b) == "number" then return vec(a.x * b, a.y * b, a.z * b) end
  return vec(a.x * b.x, a.y * b.y, a.z * b.z)
end
_G.vec3 = vec
_G.quatFromDir = function() return { x = 0, y = 0, z = 0, w = 1 } end
_G.ColorF = function(r, g, b, a) return { r = r, g = g, b = b, a = a } end
_G.TriggerServerEvent = function(name, data)
  sent[#sent + 1] = { name = tostring(name), data = tostring(data) }
end
_G.AddEventHandler = function() end
_G.RemoveEventHandler = function() end
_G.log = nil
local guiEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    guiEvents[#guiEvents + 1] = { name = tostring(name), payload = payload }
  end,
}
_G.ui_toast = function() end
_G.ui_message = function() end
_G.be = { getPlayerVehicle = function() return nil end }
_G.getCameraTransform = function() return nil end
_G.extensions = {}
_G.scenetree = {
  findClassObject = function() return nil end,
  findClassObjects = function() return {} end,
  findObject = function() return nil end,
}
_G.map = { getMap = function() return { nodes = {} } end }
_G.spawn = { safeTeleport = function() return true end }
_G.core_groundMarkers = {
  setPath = function() end,
  routePlanner = {
    setRouteParams = function() end,
    setupPathMulti = function(self) self.path = {} end,
  },
}

dofile("Resources/Server/KunetskaEvents/main.lua")

local KE = nil
do
  local fn = rawget(_G, "ke_onVoteCar")
  if type(fn) == "function" and debug and debug.getupvalue then
    local i = 1
    while true do
      local name, value = debug.getupvalue(fn, i)
      if not name then break end
      if type(value) == "table" and value.carPool and value.carVote then
        KE = value
        break
      end
      i = i + 1
    end
  end
end

local M = dofile("kunetskaEvents.lua")

local lines = {}
local failures = 0
local function report(name, ok, detail)
  if ok then
    lines[#lines + 1] = "PASS " .. name
  else
    failures = failures + 1
    lines[#lines + 1] = "FAIL " .. name .. " " .. tostring(detail or "")
  end
end

local function split(s, sep)
  local out = {}
  sep = sep or "|"
  local text = tostring(s or "")
  local start = 1
  while true do
    local pos = text:find(sep, start, true)
    if not pos then
      out[#out + 1] = text:sub(start)
      break
    end
    out[#out + 1] = text:sub(start, pos - 1)
    start = pos + #sep
  end
  return out
end

local function split_items(raw)
  local out = {}
  for chunk in tostring(raw or ""):gmatch("([^~]+)") do out[#out + 1] = chunk end
  return out
end

local function join(list, sep, first, last)
  return table.concat(list, sep or "|", first, last)
end

local function last_gui(name)
  for i = #guiEvents, 1, -1 do
    local ev = guiEvents[i]
    if ev.name == name then return ev.payload end
  end
  return nil
end

local function clear_gui()
  guiEvents = {}
end

local function last_client_model(payload, model)
  if not payload or type(payload.models) ~= "table" then return nil end
  for _, item in ipairs(payload.models) do
    if item.model == model then return item end
  end
  return nil
end

report("server_helpers_available",
  KE ~= nil and type(KE.racePreparePayload) == "function"
    and type(KE.carPool.buildWireItem) == "function"
    and type(KE.carVote.payload) == "function"
    and type(KE.carPick.payload) == "function",
  tostring(KE ~= nil))

local prepare, wire1, wire2, votePayload, votePayloadPid1, pickPayload, pickPayloadPid1
local prepareFields, itemFields, voteHeader, voteItems, pickHeader, pickItems
local goldenRing, goldenDerby, goldenDrag, goldenDuel
if KE then
  local hpCovet = KE.carPool.hpFor and KE.carPool.hpFor("covet", "cfg_a")
  local hpHopper = KE.carPool.hpFor and KE.carPool.hpFor("hopper", "cfg_b")
  local hpMissing = KE.carPool.hpFor and KE.carPool.hpFor("missing", "cfg_x")
  report("car_pool_hp_for_active_pool",
    hpCovet == 150 and hpHopper == 300 and hpMissing == nil,
    string.format("covet=%s hopper=%s missing=%s", tostring(hpCovet),
      tostring(hpHopper), tostring(hpMissing)))
  prepare = KE.racePreparePayload(0,
    { x = 1.5, y = 2.5, z = 3.5, dx = 0, dy = 1 },
    { model = "covet", name = "Ibishu Covet", config = "cfg_a", seed = 7 })
  prepareFields = split(prepare, "|")
  report("ke_prepare_has_26_fields",
    #prepareFields == 26
      and prepareFields[1] == "covet" and prepareFields[2] == "cfg_a"
      and prepareFields[3] == "7" and prepareFields[4] == "Ibishu Covet"
      and prepareFields[18] == "1" and prepareFields[26] == "3",
    "count=" .. tostring(#prepareFields) .. " raw=" .. tostring(prepare))

  -- Golden ke_prepare strings: lock the exact 26-field wire order for
  -- sprint, ring+repair, derby/no-start, drag and duel modes. Field 9 is a
  -- legacy repair flag; clients ignore it (the repair mode lives in field 23).
  report("ke_prepare_golden_sprint",
    prepare == "covet|cfg_a|7|Ibishu Covet|0.00|0.00|0.00|15.0|0|race|1|1.50|2.50|3.50|0.000|1.000|0|1|off|off|0|0|disq|10|1|3",
    "raw=" .. tostring(prepare))
  local stateRef = nil
  do
    local i = 1
    while debug and debug.getupvalue do
      local name, value = debug.getupvalue(KE.racePreparePayload, i)
      if not name then break end
      if name == "state" then stateRef = value; break end
      i = i + 1
    end
  end
  if stateRef then
    local saved = {}
    local keys = {"mode", "race_format", "allow_repair", "repair_mode",
      "bomzh_filter", "dnf_broken", "auto_dnf_delay", "free_mech_repair",
      "checkpoints_enabled", "ring_laps", "race_ring_laps", "collision_mode",
      "powerup_mode", "finish", "finish_radius"}
    for _, k in ipairs(keys) do saved[k] = stateRef[k] end
    local function restore_prepare_state()
      for _, k in ipairs(keys) do stateRef[k] = saved[k] end
    end
    local startInfo = { x = 1.5, y = 2.5, z = 3.5, dx = 0, dy = 1 }
    local covet = { model = "covet", name = "Ibishu Covet", config = "cfg_a", seed = 7 }
    local hopper = { model = "hopper", name = "SBR Hopper", config = "cfg_b", seed = 9 }
    stateRef.race_format = "ring"
    stateRef.checkpoints_enabled = false
    stateRef.allow_repair = true
    stateRef.repair_mode = "freeze5"
    stateRef.bomzh_filter = false
    stateRef.dnf_broken = false
    stateRef.auto_dnf_delay = "off"
    stateRef.free_mech_repair = false
    stateRef.ring_laps = 4
    stateRef.race_ring_laps = 4
    stateRef.collision_mode = "soft"
    stateRef.powerup_mode = "abilities"
    goldenRing = KE.racePreparePayload(2, startInfo, covet)
    report("ke_prepare_golden_ring_repair_freeze5",
      goldenRing == "covet|cfg_a|7|Ibishu Covet|0.00|0.00|0.00|15.0|1|race|1|1.50|2.50|3.50|0.000|1.000|2|0|soft|abilities|0|1|freeze5|off|0|4",
      "raw=" .. tostring(goldenRing))
    restore_prepare_state()

    stateRef.mode = "derby"
    stateRef.race_format = "derby"
    stateRef.checkpoints_enabled = true
    stateRef.repair_mode = "allow"
    stateRef.allow_repair = true
    stateRef.auto_dnf_delay = "15"
    stateRef.free_mech_repair = true
    goldenDerby = KE.racePreparePayload(0, nil, hopper)
    report("ke_prepare_golden_derby_no_start",
      goldenDerby == "hopper|cfg_b|9|SBR Hopper|0.00|0.00|0.00|15.0|1|derby|0|0.00|0.00|0.00|0.000|1.000|0|1|off|off|0|0|allow|15|1|3",
      "raw=" .. tostring(goldenDerby))
    restore_prepare_state()

    stateRef.race_format = "drag"
    stateRef.checkpoints_enabled = true
    stateRef.powerup_mode = "arcade"
    stateRef.repair_mode = "penalty"
    stateRef.allow_repair = false
    goldenDrag = KE.racePreparePayload(1,
      { x = 10, y = 20, z = 30, dx = 1, dy = 0 }, covet)
    report("ke_prepare_golden_drag_penalty",
      goldenDrag == "covet|cfg_a|7|Ibishu Covet|0.00|0.00|0.00|15.0|0|race|1|10.00|20.00|30.00|1.000|0.000|1|1|off|off|0|0|penalty|10|1|3",
      "raw=" .. tostring(goldenDrag))
    restore_prepare_state()

    goldenDuel = KE.duel.duelPreparePayload(1, "covet", "cfg_a", 7,
      "Ibishu Covet", startInfo, { x = 0, y = 0, z = 0 })
    report("ke_prepare_golden_duel",
      goldenDuel == "covet|cfg_a|7|Ibishu Covet|0.00|0.00|0.00|15.0|0|race|1|1.50|2.50|3.50|0.000|1.000|1|1|off|off|0|0|freeze5|10|1|3",
      "raw=" .. tostring(goldenDuel))
  end

  local opt1 = {
    model = "covet", name = "Ibishu Covet", wireModel = "covet",
    wireName = "Ibishu Covet", config = "cfg_a", seed = 7,
    hp = 150, weight = 1050, drive = "FWD", trans = "manual",
    top = 180, accel = 8.5, torque = 220, induction = "turbo",
    preview = "/vehicles/covet/default.jpg",
  }
  local opt2 = {
    model = "hopper", name = "SBR Hopper", wireModel = "hopper",
    wireName = "SBR Hopper", config = "cfg_b", seed = 8,
    hp = 300, weight = 1200, drive = "RWD", trans = "auto",
    top = 160, accel = 10, torque = 300, induction = "NA",
    preview = "/vehicles/hopper/default.jpg",
  }
  opt1.wireItem = KE.carPool.buildWireItem(opt1)
  opt2.wireItem = KE.carPool.buildWireItem(opt2)
  wire1, wire2 = opt1.wireItem, opt2.wireItem
  itemFields = split(wire1, "|")
  local sanitized = KE.carPool.buildWireItem({
    model = "bad|model", name = "b~ad", config = "c;fg", hp = 1,
    weight = 2, drive = "FWD", trans = "auto", top = 3, accel = 4,
    torque = 5, induction = "NA", preview = "/v/a.jpg",
  })
  report("wire_item_has_12_fields",
    #itemFields == 12 and #split(wire2, "|") == 12
      and itemFields[1] == "covet" and itemFields[2] == "Ibishu Covet"
      and itemFields[3] == "cfg_a" and itemFields[4] == "150"
      and itemFields[5] == "1050" and itemFields[8] == "180"
      and itemFields[10] == "220" and itemFields[12] == "/vehicles/covet/default.jpg"
      and #split(sanitized, "|") == 12,
    "count=" .. tostring(#itemFields) .. " sanitizedCount="
      .. tostring(#split(sanitized, "|")))

  local cv = {
    seq = 11, round = 1, maxRounds = 2, deadline = os.time() + 20,
    votes = { [0] = opt1.wireModel }, current = { opt1, opt2 }, total = 2,
  }
  local counts = { 1, 2 }
  local itemsCsv = KE.carVote.itemsCsv(cv)
  local countsCsv = KE.carVote.countsCsv(cv, counts)
  votePayload = KE.carVote.payload(cv, 0, counts, itemsCsv, countsCsv, 1)
  votePayloadPid1 = KE.carVote.payload(cv, 1, counts)
  -- The prebuilt-string path and the self-contained payload path agree.
  local voteFallback = KE.carVote.payload(cv, 0, counts, nil, nil, 1)
  local vparts = split(votePayload, "|")
  -- 11 header tokens precede the items; every item has 12 pipe fields, with
  -- the "~" boundary merging one pipe-split token per extra item.
  local firstItemStart = 12
  voteHeader = firstItemStart - 1
  voteItems = split_items(table.concat(vparts, "|", firstItemStart))
  report("car_vote_payload_12_header_and_items",
    votePayload == voteFallback
      and vparts[1] == "show" and vparts[2] == "1" and vparts[3] == "11"
      and vparts[4] == "1" and vparts[5] == "2" and vparts[6] == "20"
      and vparts[7] == "0" and vparts[8] == "1" and vparts[9] == "2"
      and vparts[10] == "covet" and vparts[11] == "1=1,2=2"
      and #voteItems == 2 and #split(voteItems[1], "|") == 12
      and #split(voteItems[2], "|") == 12,
    "raw=" .. tostring(votePayload))
  report("car_vote_header_token_count",
    voteHeader == 11 and #vparts == 11 + 12 + 11
      and voteItems[2] ~= nil and split(voteItems[2], "|")[1] == "hopper",
    "parts=" .. tostring(#vparts) .. " header=" .. tostring(voteHeader))

  local cp = {
    seq = 12, deadline = os.time() + 30, turnSeconds = 30,
    order = { 0 }, asked = { [0] = true }, chosen = {},
    options = { opt1, opt2 }, current = { opt1, opt2 },
    baseHp = 150, pickedFirst = true, pending = {},
  }
  pickPayload = KE.carPick.payload(cp, 0)
  pickPayloadPid1 = KE.carPick.payload(cp, 1)
  local pparts = split(pickPayload, "|")
  local pickItemStart = 9
  pickHeader = pickItemStart - 1
  pickItems = split_items(table.concat(pparts, "|", pickItemStart))
  report("car_pick_payload_v2_9_header_and_items",
    pickHeader == 8 and #pparts == 8 + 12 + 11
      and pparts[1] == "show" and pparts[2] == "2"
      and pparts[3] == "12" and pparts[4] == "30" and pparts[5] == "1"
      and pparts[6] == "Player0" and pparts[7] == "150" and pparts[8] == "15"
      and #pickItems == 2 and #split(pickItems[1], "|") == 12
      and #split(pickItems[2], "|") == 12,
    "parts=" .. tostring(#pparts) .. " raw=" .. tostring(pickPayload))
  local ppartsPid1 = split(pickPayloadPid1, "|")
  report("car_pick_personal_acting_flag",
    ppartsPid1[5] == "0" and pparts[5] == "1",
    "pid0=" .. tostring(pparts[5]) .. " pid1=" .. tostring(ppartsPid1[5]))
end

-- ---- client acceptance / rejection ---------------------------------------
if KE and M then
  -- ke_prepare: valid 26 fields accepted, truncated 25 fields ignored.
  local okPrepare = pcall(M.ke_prepare, prepare)
  report("client_accepts_server_prepare",
    okPrepare and M._preparedSlot == 0 and M._prepareSeed == 7
      and M._preparedFinish ~= nil
      and tonumber(M._preparedFinish.radius) == 15,
    "ok=" .. tostring(okPrepare) .. " slot=" .. tostring(M._preparedSlot)
      .. " seed=" .. tostring(M._prepareSeed))
  local truncatedPrepare = join(prepareFields, "|", 1, 25)
  M._preparedSlot = -777
  M._prepareSeed = 424242
  local okTrunc = pcall(M.ke_prepare, truncatedPrepare)
  report("client_rejects_prepare_25_fields",
    okTrunc and #split(truncatedPrepare, "|") == 25
      and M._preparedSlot == -777 and M._prepareSeed == 424242,
    "ok=" .. tostring(okTrunc) .. " slot=" .. tostring(M._preparedSlot)
      .. " seed=" .. tostring(M._prepareSeed))

  -- Server-derived car stats feed the HUD race intro power class when BeamNG
  -- has no Power field for the config (mods).
  M.ke_race_format("sprint")
  pcall(M.ke_car_stats, "covet|cfg_a|150")
  local okStats = pcall(M.ke_prepare, prepare)
  report("client_car_stats_override_intro_power",
    okStats and M._race.raceIntro ~= nil
      and M._race.raceIntro.hp == 150
      and M._race.raceIntro.classKey == "c"
      and M._race.raceIntro.classLabel == "C",
    string.format("ok=%s intro=%s hp=%s class=%s", tostring(okStats),
      tostring(M._race.raceIntro ~= nil),
      tostring(M._race.raceIntro and M._race.raceIntro.hp),
      tostring(M._race.raceIntro and M._race.raceIntro.classKey)))
  local badStatsA = pcall(M.ke_car_stats, "covet|cfg_a|bad")
  local badStatsB = pcall(M.ke_car_stats, "covet|cfg_a|150")
    and pcall(M.ke_car_stats, "b|a|d|model|100")
  local badStatsC = pcall(M.ke_car_stats, "bad|model|150")
  local cachedStats = M._carStats and M._carStats["covet|cfg_a"]
  report("client_car_stats_ignores_malformed",
    badStatsA and badStatsB and badStatsC and cachedStats == 150
      and M._carStats["b|a|d|model"] == nil,
    string.format("cached=%s badA=%s badB=%s badC=%s", tostring(cachedStats),
      tostring(badStatsA), tostring(badStatsB), tostring(badStatsC)))

  -- Valid vote payload roundtrip.
  clear_gui()
  pcall(M.ke_car_vote, votePayload)
  local vEv = last_gui("KunetskaCarVote")
  local vCovet = last_client_model(vEv, "covet")
  local vHopper = last_client_model(vEv, "hopper")
  report("client_accepts_server_car_vote",
    vEv ~= nil and vEv.show == true and vEv.seq == "11"
      and vEv.round == 1 and vEv.maxRounds == 2
      and vEv.voted == 1 and vEv.total == 2 and vEv.myVote == "covet"
      and type(vEv.models) == "table" and #vEv.models == 2
      and vCovet ~= nil and vCovet.config == "cfg_a" and vCovet.hp == 150
      and vCovet.weight == 1050 and vCovet.drive == "FWD"
      and vCovet.trans == "manual" and vCovet.top == 180
      and vCovet.accel == 8.5 and vCovet.torque == 220
      and vCovet.induction == "turbo"
      and vCovet.preview == "/vehicles/covet/default.jpg"
      and vHopper ~= nil and vHopper.config == "cfg_b" and vHopper.hp == 300
      and vEv.counts[1] == 1 and vEv.counts[2] == 2,
    vEv and ("seq=" .. tostring(vEv.seq) .. " models="
      .. tostring(vEv.models and #vEv.models)) or "no event")
  clear_gui()
  pcall(M.ke_car_vote, votePayloadPid1)
  local vEv1 = last_gui("KunetskaCarVote")
  report("client_car_vote_personal_my_vote_empty",
    vEv1 ~= nil and vEv1.show == true and vEv1.myVote == "",
    vEv1 and tostring(vEv1.myVote) or "no event")

  -- Valid pick payload roundtrip for acting and waiting players.
  clear_gui()
  pcall(M.ke_car_pick, pickPayload)
  local pEv = last_gui("KunetskaCarPick")
  local pCovet = last_client_model(pEv, "covet")
  report("client_accepts_server_car_pick",
    pEv ~= nil and pEv.show == true and pEv.seq == "12"
      and pEv.seconds == 30 and pEv.acting == true
      and pEv.turnName == "Player0" and pEv.baseHp == 150
      and pEv.windowPct == 15 and type(pEv.models) == "table"
      and #pEv.models == 2 and pCovet ~= nil and pCovet.config == "cfg_a"
      and pCovet.hp == 150 and pCovet.weight == 1050
      and pCovet.preview == "/vehicles/covet/default.jpg",
    pEv and ("show=" .. tostring(pEv.show) .. " acting=" .. tostring(pEv.acting)
      .. " models=" .. tostring(pEv.models and #pEv.models)) or "no event")
  clear_gui()
  pcall(M.ke_car_pick, pickPayloadPid1)
  local pEv1 = last_gui("KunetskaCarPick")
  report("client_car_pick_acting_false_for_waiting_player",
    pEv1 ~= nil and pEv1.show == true and pEv1.acting == false,
    pEv1 and tostring(pEv1.acting) or "no event")

  -- Golden ke_prepare payloads parse into the same client state; field 9 is
  -- legacy and ignored, the repair mode is field 23.
  if goldenRing then
    M.ke_race_format("ring")
    local okRing = pcall(M.ke_prepare, goldenRing)
    -- The harness has no road graph, so the ring route is rejected after
    -- parsing (M._ringActive returns to false); the prepare fields still parse.
    report("client_parses_golden_ring_prepare",
      okRing and M._preparedSlot == 2 and M._prepareSeed == 7
        and tonumber(M._preparedFinish.radius) == 15
        and M._race.collisionMode == "soft" and M._race.powerupMode == "abilities"
        and M._ringLaps == 4 and M._autoDnfDelay == "off"
        and M._freeMechRepair == false and M._race.lastPreparedMode == "race",
      "ok=" .. tostring(okRing) .. " slot=" .. tostring(M._preparedSlot)
        .. " laps=" .. tostring(M._ringLaps)
        .. " dnf=" .. tostring(M._autoDnfDelay) .. " free=" .. tostring(M._freeMechRepair)
        .. " collision=" .. tostring(M._race.collisionMode)
        .. " pu=" .. tostring(M._race.powerupMode)
        .. " cp=" .. tostring(M._race.checkpointsEnabled)
        .. " mode=" .. tostring(M._race.lastPreparedMode))
  end
  if goldenDerby then
    M.ke_race_format("derby")
    local okDerby = pcall(M.ke_prepare, goldenDerby)
    report("client_parses_golden_derby_prepare",
      okDerby and M._preparedSlot == 0 and M._prepareSeed == 9
        and M._race.derbyMode == true and M._race.lastPreparedMode == "derby"
        and M._race.checkpointsEnabled == false
        and M._autoDnfDelay == "15" and M._freeMechRepair == true,
      "slot=" .. tostring(M._preparedSlot) .. " mode=" .. tostring(M._race.lastPreparedMode)
        .. " cp=" .. tostring(M._race.checkpointsEnabled))
  end
  if goldenDrag then
    M.ke_race_format("drag")
    local okDrag = pcall(M.ke_prepare, goldenDrag)
    report("client_parses_golden_drag_prepare",
      okDrag and M._preparedSlot == 1 and M._prepareSeed == 7
        and M._race.checkpointsEnabled == false
        and M._race.powerupMode == "off"
        and tonumber(M._preparedFinish.x) == 0 and tonumber(M._preparedFinish.radius) == 15,
      "slot=" .. tostring(M._preparedSlot) .. " pu=" .. tostring(M._race.powerupMode))
  end
  if goldenDuel then
    M.ke_race_format("duel")
    local okDuel = pcall(M.ke_prepare, goldenDuel)
    report("client_parses_golden_duel_prepare",
      okDuel and M._raceFormatKey == "duel" and M._preparedSlot == 1
        and M._prepareSeed == 7 and M._autoDnfDelay == "10"
        and M._freeMechRepair == true and M._ringLaps == 3,
      "slot=" .. tostring(M._preparedSlot) .. " fmt=" .. tostring(M._raceFormatKey)
        .. " dnf=" .. tostring(M._autoDnfDelay))
  end
  M.ke_race_format("sprint")
  -- Field 9 repairFlag is legacy and must not affect any parsed client state.
  local f9parts = split(prepare, "|")
  local field9Changed = join(f9parts, "|", 1, 8) .. "|1|" .. join(f9parts, "|", 10, 26)
  pcall(M.ke_prepare, prepare)
  local f9a = {
    slot = M._preparedSlot, seed = M._prepareSeed, dnf = M._autoDnfDelay,
    free = M._freeMechRepair, cp = M._race.checkpointsEnabled,
    collision = M._race.collisionMode, powerup = M._race.powerupMode,
    mode = M._race.lastPreparedMode,
  }
  pcall(M.ke_prepare, field9Changed)
  local f9b = {
    slot = M._preparedSlot, seed = M._prepareSeed, dnf = M._autoDnfDelay,
    free = M._freeMechRepair, cp = M._race.checkpointsEnabled,
    collision = M._race.collisionMode, powerup = M._race.powerupMode,
    mode = M._race.lastPreparedMode,
  }
  local f9same = #split(field9Changed, "|") == 26 and split(field9Changed, "|")[9] == "1"
  for k, v in pairs(f9a) do
    if f9b[k] ~= v then f9same = false end
  end
  report("client_ignores_prepare_field9_repair_flag", f9same,
    "a=" .. tostring(f9a.mode) .. " b=" .. tostring(f9b.mode))

  -- Broken wire items: 11 or 13 fields, extra pipe, empty ~.
  local item11 = wire1:match("^(.*)|[^|]*$") or ""
  local item13 = wire1 .. "|extra"
  local function voteRaw(seq, counts, items)
    return join({ "show", "1", seq, "1", "2", "20", "0", "1", "2", "-",
      counts or "-", items or "" }, "|")
  end
  local function pickRaw(seq, sec, acting, turn, hp, pct, items)
    return join({ "show", "2", seq, sec or "30", acting or "0", turn or "P",
      hp or "150", pct or "15", items or "" }, "|")
  end

  local function expect_vote_hidden(raw, label)
    clear_gui()
    pcall(M.ke_car_vote, raw)
    local ev = last_gui("KunetskaCarVote")
    report(label, ev ~= nil and ev.show == false,
      ev and ("show=" .. tostring(ev.show)) or "no event")
  end
  local function expect_pick_hidden(raw, label)
    clear_gui()
    pcall(M.ke_car_pick, raw)
    local ev = last_gui("KunetskaCarPick")
    report(label, ev ~= nil and ev.show == false,
      ev and ("show=" .. tostring(ev.show)) or "no event")
  end

  expect_vote_hidden(voteRaw("21", "-", item11), "client_vote_rejects_item_11_fields")
  expect_vote_hidden(voteRaw("21", "-", item13), "client_vote_rejects_item_13_fields")
  expect_vote_hidden(voteRaw("21", "-", wire1 .. "|extra"),
    "client_vote_rejects_extra_pipe_item")
  expect_vote_hidden(voteRaw("21", "-", ""), "client_vote_rejects_empty_items")
  expect_vote_hidden(voteRaw("21", "-", "~"), "client_vote_rejects_empty_tilde_items")
  expect_vote_hidden(voteRaw("21", "-", "~~"), "client_vote_rejects_only_tildes")
  expect_vote_hidden(join({ "show", "1", "21", "1", "2", "20", "0", "1", "2",
    "-", "-" }, "|"), "client_vote_rejects_missing_items_token")
  expect_vote_hidden(voteRaw("-1", "-", wire1), "client_vote_rejects_seq_minus_one")
  expect_vote_hidden(voteRaw("bad/seq", "-", wire1), "client_vote_rejects_seq_bad_chars")
  expect_vote_hidden(voteRaw("", "-", wire1), "client_vote_rejects_seq_empty")

  -- Empty ~ chunks around a valid item do not produce phantom cards.
  clear_gui()
  pcall(M.ke_car_vote, voteRaw("22", "-", "~" .. wire1 .. "~~" .. wire2 .. "~"))
  local vEvEmpty = last_gui("KunetskaCarVote")
  report("client_vote_ignores_empty_tilde_chunks",
    vEvEmpty ~= nil and vEvEmpty.show == true
      and type(vEvEmpty.models) == "table" and #vEvEmpty.models == 2,
    vEvEmpty and ("models=" .. tostring(vEvEmpty.models and #vEvEmpty.models))
      or "no event")

  -- Broken pick payloads.
  expect_pick_hidden(pickRaw("21", "30", "0", "P", "150", "15", item11),
    "client_pick_rejects_item_11_fields")
  expect_pick_hidden(pickRaw("21", "30", "0", "P", "150", "15", item13),
    "client_pick_rejects_item_13_fields")
  expect_pick_hidden(pickRaw("21", "30", "0", "P", "150", "15", wire1 .. "|extra"),
    "client_pick_rejects_extra_pipe_item")
  expect_pick_hidden(pickRaw("21", "30", "0", "P", "150", "15", ""),
    "client_pick_rejects_empty_items")
  expect_pick_hidden(pickRaw("21", "30", "0", "P", "150", "15", "~"),
    "client_pick_rejects_empty_tilde_items")
  expect_pick_hidden(join({ "show", "2", "21", "30", "0", "P", "150", "15" }, "|"),
    "client_pick_rejects_missing_items_token")
  expect_pick_hidden(pickRaw("-1", "30", "0", "P", "150", "15", wire1),
    "client_pick_rejects_seq_minus_one")
  expect_pick_hidden(pickRaw("bad/seq", "30", "0", "P", "150", "15", wire1),
    "client_pick_rejects_seq_bad_chars")
  expect_pick_hidden(pickRaw("", "30", "0", "P", "150", "15", wire1),
    "client_pick_rejects_seq_empty")

  -- Mixed list: broken chunks are dropped, valid card still parsed.
  clear_gui()
  pcall(M.ke_car_pick, pickRaw("23", "30", "1", "P", "150", "15",
    item11 .. "~" .. wire1 .. "~" .. item13))
  local pMixed = last_gui("KunetskaCarPick")
  report("client_pick_drops_broken_items_keeps_valid",
    pMixed ~= nil and pMixed.show == true
      and type(pMixed.models) == "table" and #pMixed.models == 1
      and pMixed.models[1].model == "covet",
    pMixed and ("models=" .. tostring(pMixed.models and #pMixed.models))
      or "no event")
end

results_text = table.concat(lines, "\n")
results_fail = failures
prints_text = table.concat(printed, "\n")
