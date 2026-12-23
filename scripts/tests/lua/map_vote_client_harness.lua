-- Loads the real client extension with a mock BeamNG environment and exercises
-- the map-vote protocol: options parsing, proposal parsing, outgoing requests
-- and the global engineLua bridges. Run from the repository root:
--   dofile("scripts/tests/lua/map_vote_client_harness.lua")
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

_G.print = function() end

local sent = {}
_G.TriggerServerEvent = function(name, data)
  sent[#sent + 1] = { name = tostring(name), data = tostring(data) }
end

local eventRegistry = {}
local function countHandlers(name)
  return #(eventRegistry[name] or {})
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

local mapOptionsEvents = {}
local mapVoteEvents = {}
local raceProposalEvents = {}
local proposalConfigsEvents = {}
_G.guihooks = {
  trigger = function(name, payload)
    if name == "KunetskaMapOptions" then
      mapOptionsEvents[#mapOptionsEvents + 1] = payload
    elseif name == "KunetskaMapVote" then
      mapVoteEvents[#mapVoteEvents + 1] = payload
    elseif name == "KunetskaRaceProposal" then
      raceProposalEvents[#raceProposalEvents + 1] = payload
    elseif name == "KunetskaProposalConfigs" then
      proposalConfigsEvents[#proposalConfigsEvents + 1] = payload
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

local function countSent(name)
  local n = 0
  for _, item in ipairs(sent) do
    if item.name == name then n = n + 1 end
  end
  return n
end

local function lastOptions()
  return mapOptionsEvents[#mapOptionsEvents]
end

local function lastVote()
  return mapVoteEvents[#mapVoteEvents]
end

-- 1. Options parser: current record + map records separated by "~".
mapOptionsEvents = {}
M.ke_map_options(
  "current|/levels/italy/info.json|Italy~"
  .. "/levels/west_coast_usa/info.json|West Coast USA|road~"
  .. "/levels/utah/info.json|Utah|offroad")
local opts = lastOptions()
report("options_parse_basic",
  opts ~= nil and opts.current == "/levels/italy/info.json" and opts.currentName == "Italy"
    and type(opts.maps) == "table" and #opts.maps == 2,
  opts and (tostring(opts.current) .. " maps=" .. tostring(opts.maps and #opts.maps)))
report("options_parse_fields",
  opts and opts.maps[1].path == "/levels/west_coast_usa/info.json"
    and opts.maps[1].name == "West Coast USA" and opts.maps[1].type == "road"
    and opts.maps[2].path == "/levels/utah/info.json" and opts.maps[2].name == "Utah"
    and opts.maps[2].type == "offroad",
  opts and opts.maps[1] and (tostring(opts.maps[1].path) .. "/" .. tostring(opts.maps[1].type)))

-- 2. Empty list ("current||") and nil / garbage payloads never crash.
mapOptionsEvents = {}
M.ke_map_options("current||")
opts = lastOptions()
report("options_empty_list",
  opts ~= nil and opts.current == "" and opts.currentName == ""
    and type(opts.maps) == "table" and #opts.maps == 0,
  opts and tostring(#(opts.maps or {})))

mapOptionsEvents = {}
M.ke_map_options(nil)
M.ke_map_options("garbage~~|~||~")
opts = lastOptions()
report("options_garbage_tolerated",
  opts ~= nil and type(opts.maps) == "table" and #opts.maps == 0,
  opts and tostring(opts.maps and #opts.maps))

-- 3. A path-less or non-table record is skipped, and the list is capped.
local huge = { "current|/levels/italy/info.json|Italy" }
for i = 1, 260 do
  huge[#huge + 1] = "/levels/map" .. tostring(i) .. "/info.json|Map " .. tostring(i) .. "|road"
end
mapOptionsEvents = {}
M.ke_map_options(table.concat(huge, "~"))
opts = lastOptions()
report("options_capped",
  opts ~= nil and #opts.maps == M._MAP_VOTE_MAX_OPTIONS and #opts.maps <= 200,
  opts and tostring(opts.maps and #opts.maps))

-- 4. Map proposal show payload.
mapVoteEvents = {}
M.ke_map_proposal("show|Bob|30|1|0|2|/levels/italy/info.json|Italy")
local vote = lastVote()
report("proposal_show_fields",
  vote ~= nil and vote.show == true and vote.proposer == "Bob" and vote.seconds == 30
    and vote.yes == 1 and vote.no == 0 and vote.online == 2
    and vote.targetPath == "/levels/italy/info.json" and vote.targetName == "Italy",
  vote and (tostring(vote.show) .. " " .. tostring(vote.proposer) .. " "
    .. tostring(vote.targetPath) .. " " .. tostring(vote.targetName)))

-- 5. Numbers are clamped and bad numbers fall back to zero.
mapVoteEvents = {}
M.ke_map_proposal("show|Ann|9999|-4|50000|oops|/levels/utah/info.json|Utah")
vote = lastVote()
report("proposal_numbers_clamped",
  vote ~= nil and vote.show == true and vote.seconds == 600 and vote.yes == 0
    and vote.no == 10000 and vote.online == 0,
  vote and string.format("%s/%s/%s/%s", tostring(vote.seconds), tostring(vote.yes),
    tostring(vote.no), tostring(vote.online)))

-- 6. hide / invalid / nil / missing target all close the overlay.
mapVoteEvents = {}
M.ke_map_proposal("hide")
M.ke_map_proposal("garbage")
M.ke_map_proposal(nil)
M.ke_map_proposal("show|Bob|30|1|0|2||Italy")
local allHidden = #mapVoteEvents == 4
for _, item in ipairs(mapVoteEvents) do
  if item.show ~= false then allHidden = false end
end
report("proposal_hide_and_invalid", allHidden, "events=" .. tostring(#mapVoteEvents))

-- 7. Request sends both options and current state queries.
sent = {}
local reqOk = M.requestMapVote()
report("request_sends_options_and_state",
  reqOk == true and #sent == 2
    and sent[1].name == "ke_map_options_req" and sent[1].data == ""
    and sent[2].name == "ke_map_vote_state_req" and sent[2].data == "",
  "sent=" .. #sent .. " first=" .. tostring(sent[1] and sent[1].name))

-- 8. Propose validates the path and sends the raw path.
sent = {}
local okPath = M.proposeMapVote("/levels/italy/info.json")
report("propose_valid_path",
  okPath == true and #sent == 1 and sent[1].name == "ke_propose_map"
    and sent[1].data == "/levels/italy/info.json",
  "ok=" .. tostring(okPath) .. " data=" .. tostring(sent[1] and sent[1].data))

local rejects = {
  nil, 123, "",
  "levels/italy/info.json",
  "/levels/../secret",
  "/levels/italy/info.json?x=1",
  "/levels/it aly/info.json",
  "/levels/" .. string.rep("a", 120),
  "/other/italy/info.json",
}
sent = {}
local rejectsOk = true
local rejectedDetail = ""
for _, bad in ipairs(rejects) do
  local res = M.proposeMapVote(bad)
  if res ~= false then
    rejectsOk = false
    rejectedDetail = tostring(bad)
  end
end
report("propose_rejects_invalid_paths", rejectsOk and #sent == 0,
  rejectedDetail .. " sent=" .. tostring(#sent))

-- 9. Vote normalization: 1/"1"/true -> "1", everything else -> "0".
sent = {}
M.voteMapVote(1)
M.voteMapVote("1")
M.voteMapVote(true)
M.voteMapVote(0)
M.voteMapVote("0")
M.voteMapVote(false)
M.voteMapVote(nil)
local voteWire = {}
for i, item in ipairs(sent) do voteWire[i] = item.name .. "=" .. item.data end
report("vote_normalized",
  #sent == 7
    and sent[1].name == "ke_vote_map" and sent[1].data == "1"
    and sent[2].data == "1" and sent[3].data == "1"
    and sent[4].data == "0" and sent[5].data == "0"
    and sent[6].data == "0" and sent[7].data == "0",
  table.concat(voteWire, ","))

-- 10. Global engineLua bridges exist and delegate to the same protocol.
report("global_bridges_present",
  type(ke_map_vote_request) == "function"
    and type(ke_map_vote_propose) == "function"
    and type(ke_map_vote_vote) == "function"
    and M.ke_map_vote_request == ke_map_vote_request
    and M.ke_map_vote_propose == ke_map_vote_propose
    and M.ke_map_vote_vote == ke_map_vote_vote,
  tostring(type(ke_map_vote_request)) .. "/" .. tostring(type(ke_map_vote_propose))
    .. "/" .. tostring(type(ke_map_vote_vote)))

sent = {}
ke_map_vote_request()
ke_map_vote_propose("/levels/utah/info.json")
ke_map_vote_vote(1)
report("global_bridges_dispatch",
  #sent == 4
    and sent[1].name == "ke_map_options_req"
    and sent[2].name == "ke_map_vote_state_req"
    and sent[3].name == "ke_propose_map" and sent[3].data == "/levels/utah/info.json"
    and sent[4].name == "ke_vote_map" and sent[4].data == "1",
  "sent=" .. tostring(#sent))

-- 11. Loaded handlers register ke_map_options / ke_map_proposal once and keep
-- the M.* mirrors that tests and reloads rely on.
report("handlers_registered_after_load",
  M.ke_map_options == M.onMapOptions and M.ke_map_proposal == M.onMapVote,
  tostring(M.ke_map_options) .. "/" .. tostring(M.ke_map_proposal))

-- 12. Race proposal config protocol (players pick a saved/built-in config).
proposalConfigsEvents = {}
M.ke_proposal_configs(
  "builtin:sprint|Спринт|Sprint|sprint|1|Гонка до финиша|Point-to-point~"
  .. "user:night_ring|Ночное кольцо|Night ring|ring|0|2 круга|2 laps")
local configsPayload = proposalConfigsEvents[#proposalConfigsEvents]
report("proposal_configs_parse",
  configsPayload ~= nil and type(configsPayload.configs) == "table"
    and #configsPayload.configs == 2
    and configsPayload.configs[1].id == "builtin:sprint"
    and configsPayload.configs[1].name == "Спринт"
    and configsPayload.configs[1].nameEn == "Sprint"
    and configsPayload.configs[1].format == "sprint"
    and configsPayload.configs[1].builtin == true
    and configsPayload.configs[1].summary == "Гонка до финиша"
    and configsPayload.configs[1].summaryEn == "Point-to-point"
    and configsPayload.configs[2].id == "user:night_ring"
    and configsPayload.configs[2].builtin == false
    and configsPayload.configs[2].format == "ring",
  configsPayload and tostring(#(configsPayload.configs or {})))

proposalConfigsEvents = {}
local hugeConfigs = {}
for i = 1, 130 do
  hugeConfigs[#hugeConfigs + 1] = "cfg:" .. tostring(i) .. "|Name " .. tostring(i) .. "|Name " .. tostring(i) .. "|sprint|1||||"
end
M.ke_proposal_configs(table.concat(hugeConfigs, "~"))
local hugePayload = proposalConfigsEvents[#proposalConfigsEvents]
M.ke_proposal_configs("|NoId|N|sprint|1|S|S~")
local badConfigPayload = proposalConfigsEvents[#proposalConfigsEvents]
report("proposal_configs_capped_and_invalid_skipped",
  hugePayload ~= nil and #hugePayload.configs == M._PROPOSAL_MAX_CONFIGS
    and #hugePayload.configs <= 100
    and badConfigPayload ~= nil and #badConfigPayload.configs == 0,
  hugePayload and tostring(#(hugePayload.configs or {})))

sent = {}
local cfgReqOk = M.requestProposalConfigs()
report("configs_request_sends_event",
  cfgReqOk == true and #sent == 1
    and sent[1].name == "ke_proposal_configs_req" and sent[1].data == "",
  "sent=" .. tostring(#sent) .. " data=" .. tostring(sent[1] and sent[1].data))

sent = {}
ke_proposal_configs_request()
report("configs_request_global_bridge",
  #sent == 1 and sent[1].name == "ke_proposal_configs_req" and sent[1].data == ""
    and M.ke_proposal_configs_request == ke_proposal_configs_request,
  "sent=" .. tostring(#sent))

raceProposalEvents = {}
M.ke_race_proposal("show|Bob|20|1|0|ring|builtin:ring|Кольцо|Ring|2–5 кругов|2–5 laps")
local racePayload = raceProposalEvents[#raceProposalEvents]
report("race_proposal_show_11_fields",
  racePayload ~= nil and racePayload.show == true and racePayload.proposer == "Bob"
    and racePayload.seconds == 20 and racePayload.yes == 1 and racePayload.no == 0
    and racePayload.format == "ring"
    and racePayload.configId == "builtin:ring"
    and racePayload.configName == "Кольцо"
    and racePayload.configNameEn == "Ring"
    and racePayload.summary == "2–5 кругов"
    and racePayload.summaryEn == "2–5 laps",
  racePayload and tostring(racePayload.configId) .. "/" .. tostring(racePayload.format))

raceProposalEvents = {}
M.ke_race_proposal("show|Bob|20|1|0|sprint|builtin:sprint|Спринт|Sprint||")
local emptySummary = raceProposalEvents[#raceProposalEvents]
report("race_proposal_empty_summary_still_show",
  emptySummary ~= nil and emptySummary.show == true
    and emptySummary.configId == "builtin:sprint"
    and emptySummary.configName == "Спринт"
    and emptySummary.summary == "" and emptySummary.summaryEn == "",
  emptySummary and tostring(emptySummary.show) .. "/" .. tostring(emptySummary.configId))

raceProposalEvents = {}
M.ke_race_proposal("show|Ann|15|0|1|ring")
racePayload = raceProposalEvents[#raceProposalEvents]
report("race_proposal_short_legacy_rejected",
  racePayload ~= nil and racePayload.show == false,
  racePayload and tostring(racePayload.show))

raceProposalEvents = {}
M.ke_race_proposal("show|Ann|15|0|1|garbage|cfg:1|Name|Name|S|S")
local badFormatPayload = raceProposalEvents[#raceProposalEvents]
M.ke_race_proposal("show|Ann|15|0|1|heat|cfg:1|Name|Name|S|S")
local aliasPayload = raceProposalEvents[#raceProposalEvents]
report("race_proposal_invalid_or_alias_format_rejected",
  badFormatPayload ~= nil and badFormatPayload.show == false
    and aliasPayload ~= nil and aliasPayload.show == false,
  tostring(badFormatPayload and badFormatPayload.show) .. "/" .. tostring(aliasPayload and aliasPayload.show))

sent = {}
local proposeSprint = M.proposeRace("builtin:sprint")
local proposeUser = M.proposeRace("user:my_config")
local proposeRandom = M.proposeRace("random")
report("propose_sends_config_id",
  proposeSprint == true and proposeUser == true and proposeRandom == true and #sent == 3
    and sent[1].name == "ke_propose_race" and sent[1].data == "builtin:sprint"
    and sent[2].name == "ke_propose_race" and sent[2].data == "user:my_config"
    and sent[3].name == "ke_propose_race" and sent[3].data == "random",
  "sent=" .. tostring(#sent)
    .. " " .. tostring(sent[1] and sent[1].data)
    .. "/" .. tostring(sent[2] and sent[2].data)
    .. "/" .. tostring(sent[3] and sent[3].data))

sent = {}
local proposeEmpty = M.proposeRace()
local proposeNil = M.proposeRace(nil)
local proposeAuto = M.proposeRace("auto")
report("propose_empty_is_random_and_auto_kept",
  proposeEmpty == true and proposeNil == true and proposeAuto == true and #sent == 3
    and sent[1].name == "ke_propose_race" and sent[1].data == "random"
    and sent[2].data == "random" and sent[3].data == "auto",
  "sent=" .. tostring(#sent)
    .. " " .. tostring(sent[1] and sent[1].data)
    .. "/" .. tostring(sent[2] and sent[2].data)
    .. "/" .. tostring(sent[3] and sent[3].data))

sent = {}
local proposeInjection = M.proposeRace("bad id'); os.exit()")
local proposeLong = M.proposeRace(string.rep("a", 81))
local proposeNumber = M.proposeRace(123)
report("propose_rejects_invalid_config_id",
  proposeInjection == false and proposeLong == false and proposeNumber == false and #sent == 0,
  "ok=" .. tostring(proposeInjection) .. "/" .. tostring(proposeLong)
    .. "/" .. tostring(proposeNumber) .. " sent=" .. tostring(#sent))

sent = {}
ke_propose_race("builtin:derby")
report("propose_global_bridge_passes_config_id",
  #sent == 1 and sent[1].name == "ke_propose_race" and sent[1].data == "builtin:derby",
  "sent=" .. tostring(#sent) .. " data=" .. tostring(sent[1] and sent[1].data))

report("proposal_configs_handler_registered",
  M.ke_proposal_configs == M.onProposalConfigs,
  tostring(M.ke_proposal_configs) .. "/" .. tostring(M.onProposalConfigs))

_G.results_text = table.concat(results, "\n")
_G.results_fail = failures
