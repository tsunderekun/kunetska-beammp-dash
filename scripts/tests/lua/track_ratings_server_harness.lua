-- Server track ratings: post-race vote lifecycle (ke_track_vote/ke_vote_track,
-- runtime/track_votes.ndjson) and weighted library selection driven by the
-- runtime/tracks_rating.txt sidecar. Run from a temporary directory with
-- Resources/Server/KunetskaEvents/{main.lua,admins.txt,finish_point.txt,
-- settings.txt,active_pool.txt} and a writable runtime/ directory. No game
-- client is involved.
local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local sent = {}
local events = {}
local players = {}
local vehicles = {}
local registered = {}

MP = {
  RegisterEvent = function(name, handler) registered[name] = handler end,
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
    if pid == 0 then return { beammp = "111111", ip = "10.0.0.1" } end
    return { beammp = tostring(100000 + (tonumber(pid) or 0)), ip = "10.0.0." .. tostring(pid) }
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
local real_rename = os.rename
os.rename = function(source, target)
  if source:match("%.tmp%-%d+%-%d+$") then os.remove(target) end
  return real_rename(source, target)
end
os.execute = function() return true end

dofile("Resources/Server/KunetskaEvents/main.lua")
local runtime = "Resources/Server/KunetskaEvents/runtime/"
local MAP_PATH = "/levels/utah/info.json"
local MAP_FP = "7f3a1b2c4d5e6f70"
local MAP_SIG = "9a8b7c6d5e4f3a21"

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

local function read_file(path)
  local f = io.open(path, "rb")
  if not f then return "" end
  local content = f:read("*all") or ""
  f:close()
  return content
end

local function write_file(path, content)
  local f = assert(io.open(path, "wb"))
  f:write(content)
  f:close()
end

local function state_text() return read_file(runtime .. "state.json") end
local function state_phase()
  return state_text():match('"phase":"([^"]+)"') or ""
end
local function state_race_id()
  return state_text():match('"race_id":"([^"]*)"') or ""
end

local function reset_logs()
  sent = {}
  events = {}
end

local function event_count(name, pid, data, from)
  local n = 0
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == name
      and (pid == nil or ev.pid == pid)
      and (data == nil or tostring(ev.data) == tostring(data)) then
      n = n + 1
    end
  end
  return n
end

local function event_data(name, pid)
  local last = nil
  for _, ev in ipairs(events) do
    if ev.event == name and (pid == nil or ev.pid == pid) then
      last = tostring(ev.data or "")
    end
  end
  return last
end

local function event_index(name, pid, data)
  local found = nil
  for i, ev in ipairs(events) do
    if ev.event == name
      and (pid == nil or ev.pid == pid)
      and (data == nil or tostring(ev.data) == tostring(data)) then
      found = i
    end
  end
  return found
end

local function show_events(from)
  local out = {}
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == "ke_track_vote" and tostring(ev.data or ""):sub(1, 5) == "show|" then
      out[#out + 1] = ev
    end
  end
  return out
end

local function split(data)
  local parts = {}
  for token in (tostring(data or "") .. "|"):gmatch("([^|]*)|") do
    parts[#parts + 1] = token
  end
  return parts
end

local function make_track_text(opts)
  opts = opts or {}
  local id = opts.id or 0
  local fmt = opts.format or "sprint"
  local surface = opts.surface or "asphalt"
  local route = opts.route or { { 0, 0, 0 }, { 0, 200, 0 }, { 0, 400, 0 } }
  local finish = opts.finish or { 0, 400, 0 }
  local start = opts.start or { 0, 0, 0 }
  local closed = fmt == "ring"
  local total = 0
  for i = 2, #route do
    local a, b = route[i - 1], route[i]
    total = total + math.sqrt((b[1] - a[1]) ^ 2 + (b[2] - a[2]) ^ 2 + (b[3] - a[3]) ^ 2)
  end
  if closed and #route > 1 then
    local a, b = route[#route], route[1]
    total = total + math.sqrt((b[1] - a[1]) ^ 2 + (b[2] - a[2]) ^ 2 + (b[3] - a[3]) ^ 2)
  end
  local length = opts.length or total
  local out = {
    "KETRK|1",
    "ID|" .. tostring(id),
    "RACE_ID|" .. tostring(opts.race_id or ""),
    "MAP_PATH|" .. tostring(opts.map_path or MAP_PATH),
    "MAP_FP|" .. tostring(opts.map_fp or MAP_FP),
    "MAP_SIG|" .. tostring(opts.map_sig or MAP_SIG),
    "ALGO|ke-route-v1",
    "FORMAT|" .. fmt,
    "SURFACE|" .. surface,
    "NAME|" .. tostring(opts.name or "Test track"),
    string.format("FINISH|%.2f|%.2f|%.2f", finish[1], finish[2], finish[3]),
    string.format("START|%.2f|%.2f|%.2f", start[1], start[2], start[3]),
    string.format("RADIUS|%.2f", opts.radius or 15),
    string.format("LENGTH|%.2f", length),
    "CLIENT_BUILD|test",
  }
  for _, p in ipairs(opts.checkpoints or {}) do
    out[#out + 1] = string.format("CP|%d|%.2f|%.2f|%.2f", p[1], p[2], p[3], p[4])
  end
  for _, p in ipairs(route) do
    out[#out + 1] = string.format("P|%.2f|%.2f|%.2f", p[1], p[2], p[3])
  end
  out[#out + 1] = "END"
  return table.concat(out, "\n") .. "\n"
end

local function write_current_map()
  write_file(runtime .. "current_map.txt",
    string.format("%s|%s|%s|ke-route-v1|Utah\n", MAP_PATH, MAP_FP, MAP_SIG))
end

local function write_index(rows)
  local out = { string.format("INDEX|1|ke-route-v1|%s|%s", MAP_FP, MAP_SIG) }
  for _, r in ipairs(rows) do
    out[#out + 1] = string.format("T|%d|%s|%s|%.2f|%d|%d|%d|%d|%s",
      r.id, r.format or "sprint", r.surface or "asphalt", r.length or 400,
      r.favorite and 1 or 0, r.enabled == false and 0 or 1,
      r.times or 0, r.last or 0, r.name or ("Track " .. tostring(r.id)))
  end
  write_file(runtime .. "tracks_index.txt", table.concat(out, "\n") .. "\n")
end

local fillerSeq = 0
local function pad_bucket(rows, fmt, surface, target)
  target = target or 10
  local count = 0
  for _, r in ipairs(rows) do
    if (r.format or "sprint") == (fmt or "sprint")
        and (r.surface or "asphalt") == (surface or "asphalt") then
      count = count + 1
    end
  end
  while count < target do
    fillerSeq = fillerSeq + 1
    rows[#rows + 1] = {
      id = 80000 + fillerSeq, format = fmt or "sprint",
      surface = surface or "asphalt", enabled = false,
      name = "Hidden filler " .. tostring(fillerSeq),
    }
    count = count + 1
  end
  return rows
end

local function write_track_file(id, text)
  write_file(runtime .. "tracks/" .. tostring(id) .. ".trk", text)
end

local function write_ratings(rows, opts)
  opts = opts or {}
  local out = { string.format("KERATE|1|%s|%s|%s",
    opts.algo or "ke-route-v1", opts.fp or MAP_FP, opts.sig or MAP_SIG) }
  for _, line in ipairs(rows or {}) do out[#out + 1] = line end
  write_file(runtime .. "tracks_rating.txt", table.concat(out, "\n") .. "\n")
end

local function set_world(ids, names)
  players = {}
  vehicles = {}
  for index, pid in ipairs(ids) do
    players[pid] = (names and names[pid]) or ("Player" .. tostring(pid))
    vehicles[pid] = { pos = { x = index * 20, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
  end
end

local function write_settings(opts)
  opts = opts or {}
  local parts = {
    "language=ru",
    "allow_repair=0",
    "repair_mode=disq",
    "race_format=" .. tostring(opts.format or "sprint"),
    "ring_laps=3",
    "random_start=" .. tostring(opts.random_start and 1 or 0),
    "ready_check_enabled=0",
    "countdown_sec=3",
    "finish_timeout=" .. tostring(opts.finish_timeout or 30),
    "checkpoints_enabled=0",
    "dnf_broken=0",
    "powerup_mode=off",
    "balance_enabled=0",
    "finish_radius=15",
    "tracks_mode=" .. tostring(opts.tracks_mode or "library"),
    "tracks_max=" .. tostring(opts.tracks_max or 10),
  }
  write_file("Resources/Server/KunetskaEvents/settings.txt", table.concat(parts, "\n") .. "\n")
end

local function send_cmd(line)
  write_file(runtime .. "cmd.txt", line .. "\n")
  advance(1)
  ke_onTick()
end

local function start_race()
  ke_onChatMessage(0, players[0] or "Player0", "/race")
end

local function stop_race()
  ke_onChatMessage(0, players[0] or "Player0", "/stoprace")
  advance(1)
  ke_onTick()
end

local function run_ticks(count)
  for _ = 1, count do
    advance(1)
    ke_onTick()
  end
end

local function to_racing(maxTicks)
  for _ = 1, maxTicks or 20 do
    if state_phase() == "racing" then return true end
    advance(1)
    ke_onTick()
  end
  return state_phase() == "racing"
end

local function arrive(pid, seconds)
  advance(seconds or 1)
  ke_onArrived(pid, "")
end

local function read_votes() return read_file(runtime .. "track_votes.ndjson") end
local function remove_votes() os.remove(runtime .. "track_votes.ndjson") end
local function line_count(text)
  local n = 0
  for _ in (text or ""):gmatch("[^\n]+") do n = n + 1 end
  return n
end

local function submit_text(pid, race_id, text)
  local body = text:gsub("\r", "")
  if body:sub(-1) == "\n" then body = body:sub(1, -2) end
  local list = {}
  for line in (body .. "\n"):gmatch("(.-)\n") do list[#list + 1] = line end
  local joined = table.concat(list, "~")
  local crc = string.format("%08x", KE_TRACK.crc32(text))
  ke_onTrackSubmit(pid, string.format("H|%s|1|%s|%d", race_id, crc, #text))
  ke_onTrackSubmit(pid, string.format("C|%s|0|%s", race_id, joined))
end

local function fresh(ids, names)
  stop_race()
  reset_logs()
  remove_votes()
  set_world(ids, names)
end

local function write_pool()
  write_file("Resources/Server/KunetskaEvents/active_pool.txt", "covet|Ibishu Covet|base_a\n")
end

local function setup_sprint_library(trackText)
  write_current_map()
  local rows = { { id = 10, format = "sprint", favorite = false, enabled = true, times = 0, last = 1, name = "Vote sprint" } }
  pad_bucket(rows, "sprint", "asphalt", 10)
  write_index(rows)
  write_track_file(10, trackText or make_track_text({ id = 10, name = "Vote sprint" }))
end

local function start_forced(id)
  send_cmd("START_TRACK|" .. tostring(id) .. "|0||")
end

write_pool()

-- ===========================================================================
-- 1. Library forced track, normal finish: show after ke_stop to all
--    participants (including DNF), invalid votes ignored, valid votes written
--    as JSON lines with escaped names, duplicate ignored, skip 0 accepted,
--    expiry hides on tick.
-- ===========================================================================
local specialName = 'Pla"yer0\\q'
fresh({ 0, 1, 2 }, { [0] = specialName })
setup_sprint_library()
write_settings({ format = "sprint", random_start = false, tracks_mode = "library", tracks_max = 10 })
start_forced(10)
local s1Started = to_racing(20)
local s1RaceId = state_race_id()
arrive(0, 6)
arrive(1, 1)
ke_onChatMessage(2, players[2] or "Player2", "/dnf")
local s1Finished = state_phase() == "finished"
local s1Shows = show_events()
local s1ShowByPid = {}
for _, ev in ipairs(s1Shows) do s1ShowByPid[ev.pid] = tostring(ev.data or "") end
local s1StopIdx = event_index("ke_stop", -1)
local s1OrderOk = s1StopIdx ~= nil and #s1Shows == 3
for _, ev in ipairs(s1Shows) do
  local idx = event_index("ke_track_vote", ev.pid, ev.data)
  if not idx or idx <= s1StopIdx then s1OrderOk = false end
end
report("vote_library_forced_show_after_stop",
  s1Started and s1Finished and s1OrderOk
    and s1ShowByPid[0] == ("show|" .. s1RaceId .. "|30")
    and s1ShowByPid[1] == ("show|" .. s1RaceId .. "|30")
    and s1ShowByPid[2] == ("show|" .. s1RaceId .. "|30"),
  state_phase() .. " shows=" .. tostring(#s1Shows) .. " stop=" .. tostring(s1StopIdx)
    .. " d0=" .. tostring(s1ShowByPid[0]) .. " d1=" .. tostring(s1ShowByPid[1])
    .. " d2=" .. tostring(s1ShowByPid[2]) .. " race=" .. s1RaceId)

local s1VotesEmpty = read_votes() == ""
ke_onVoteTrack(9, s1RaceId .. "|1")
ke_onVoteTrack(0, "other-race|1")
ke_onVoteTrack(0, s1RaceId .. "|2")
ke_onVoteTrack(0, s1RaceId .. "|-2")
ke_onVoteTrack(0, s1RaceId .. "|")
local s1InvalidIgnored = s1VotesEmpty and read_votes() == ""
  and event_count("ke_track_vote", 0, "hide") == 0
report("vote_invalid_foreign_wrong_race_ignored", s1InvalidIgnored,
  "votes=" .. read_votes() .. " hide0=" .. tostring(event_count("ke_track_vote", 0, "hide")))

ke_onVoteTrack(0, s1RaceId .. "|-1")
local s1VoteLine = read_votes()
local s1Hide0 = event_count("ke_track_vote", 0, "hide")
local s1JsonOk = line_count(s1VoteLine) == 1
  and s1VoteLine:find('"race_id":"' .. s1RaceId .. '"', 1, true) ~= nil
  and s1VoteLine:find('"vote_ref_race_id":"' .. s1RaceId .. '"', 1, true) ~= nil
  and s1VoteLine:find('"track_id":10', 1, true) ~= nil
  and s1VoteLine:find('"pid":0', 1, true) ~= nil
  and s1VoteLine:find('"vote":-1', 1, true) ~= nil
  and s1VoteLine:find('"map_path":"' .. MAP_PATH .. '"', 1, true) ~= nil
  and s1VoteLine:find('"created":', 1, true) ~= nil
  and s1Hide0 == 1
report("vote_accept_writes_json_and_hide", s1JsonOk,
  "line=" .. s1VoteLine .. " hide0=" .. tostring(s1Hide0))

ke_onVoteTrack(0, s1RaceId .. "|1")
local s1DuplicateIgnored = line_count(read_votes()) == 1
  and event_count("ke_track_vote", 0, "hide") == s1Hide0
report("vote_duplicate_ignored", s1DuplicateIgnored,
  "lines=" .. tostring(line_count(read_votes()))
    .. " hide0=" .. tostring(event_count("ke_track_vote", 0, "hide")))

ke_onVoteTrack(2, s1RaceId .. "|0")
local s1SkipOk = line_count(read_votes()) == 2
  and read_votes():find('"pid":2', 1, true) ~= nil
  and read_votes():find('"vote":0', 1, true) ~= nil
  and event_count("ke_track_vote", 2, "hide") == 1
report("vote_skip_zero_accepted", s1SkipOk,
  "votes=" .. read_votes() .. " hide2=" .. tostring(event_count("ke_track_vote", 2, "hide")))
_G.votes_scenario1 = read_votes()

advance(29)
ke_onTick()
local s1NoEarlyHide = event_count("ke_track_vote", 1, "hide") == 0
advance(1)
ke_onTick()
local s1ExpiryHide = event_count("ke_track_vote", 1, "hide") >= 1
ke_onVoteTrack(1, s1RaceId .. "|1")
local s1LateIgnored = line_count(read_votes()) == 2
report("vote_expiry_hides_and_late_ignored",
  s1NoEarlyHide and s1ExpiryHide and s1LateIgnored,
  "early=" .. tostring(s1NoEarlyHide) .. " expiry=" .. tostring(s1ExpiryHide)
    .. " lateLines=" .. tostring(line_count(read_votes())))

-- ===========================================================================
-- 2. New start hides the active prompt; manual stop never shows one.
-- ===========================================================================
fresh({ 0, 1 })
setup_sprint_library()
write_settings({ format = "sprint", random_start = false, tracks_mode = "library", tracks_max = 10 })
start_forced(10)
to_racing(20)
arrive(0, 6)
arrive(1, 1)
local s2ShowActive = #show_events() == 2
local s2Mark = #events
start_forced(10)
local s2Hide0 = event_count("ke_track_vote", 0, "hide", s2Mark)
local s2Hide1 = event_count("ke_track_vote", 1, "hide", s2Mark)
local s2NewShows = #show_events(s2Mark)
report("vote_new_start_hides_previous",
  s2ShowActive and s2Hide0 >= 1 and s2Hide1 >= 1 and s2NewShows == 0,
  "active=" .. tostring(s2ShowActive) .. " hide0=" .. tostring(s2Hide0)
    .. " hide1=" .. tostring(s2Hide1) .. " newShows=" .. tostring(s2NewShows))

to_racing(20)
local s2Racing = state_phase() == "racing"
local s2StopMark = #events
stop_race()
local s2NoShowOnStop = #show_events(s2StopMark) == 0 and state_phase() == "idle"
report("vote_manual_stop_no_show", s2Racing and s2NoShowOnStop,
  "racing=" .. tostring(s2Racing) .. " phase=" .. state_phase()
    .. " shows=" .. tostring(#show_events(s2StopMark)))

-- ===========================================================================
-- 3. Finish timeout (stopRace timeout) still shows the prompt, including the
--    disqualified remaining participant.
-- ===========================================================================
fresh({ 0, 1 })
setup_sprint_library()
write_settings({ format = "sprint", random_start = false, tracks_mode = "library", tracks_max = 10, finish_timeout = 30 })
start_forced(10)
to_racing(20)
local s3RaceId = state_race_id()
arrive(0, 6)
advance(31)
ke_onTick()
local s3Shows = show_events()
local s3ShowOk = #s3Shows == 2
for _, ev in ipairs(s3Shows) do
  if tostring(ev.data or "") ~= ("show|" .. s3RaceId .. "|30") then s3ShowOk = false end
end
ke_onVoteTrack(1, s3RaceId .. "|-1")
local s3VoteOk = line_count(read_votes()) == 1
  and read_votes():find('"pid":1', 1, true) ~= nil
  and read_votes():find('"track_id":10', 1, true) ~= nil
report("vote_timeout_end_shows_including_dq",
  state_phase() == "idle" and s3ShowOk and s3VoteOk,
  "phase=" .. state_phase() .. " shows=" .. tostring(#s3Shows)
    .. " votes=" .. read_votes() .. " data=" .. tostring(s3Shows[1] and s3Shows[1].data))
_G.votes_scenario_timeout = read_votes()

-- ===========================================================================
-- 4. generate mode without a forced track: no show; forced track: show.
-- ===========================================================================
fresh({ 0, 1 })
setup_sprint_library()
write_settings({ format = "sprint", random_start = false, tracks_mode = "generate", tracks_max = 10 })
start_race()
local s4Started = to_racing(20)
arrive(0, 6)
arrive(1, 1)
local s4NoShow = #show_events() == 0 and state_phase() == "finished"
report("vote_generate_no_forced_no_show", s4Started and s4NoShow,
  "started=" .. tostring(s4Started) .. " phase=" .. state_phase()
    .. " shows=" .. tostring(#show_events()))

fresh({ 0, 1 })
setup_sprint_library()
write_settings({ format = "sprint", random_start = false, tracks_mode = "generate", tracks_max = 10 })
start_forced(10)
local s4bStarted = to_racing(20)
local s4bRaceId = state_race_id()
arrive(0, 6)
arrive(1, 1)
local s4bShows = #show_events() == 2
ke_onVoteTrack(0, s4bRaceId .. "|1")
local s4bVoteOk = read_votes():find('"track_id":10', 1, true) ~= nil
  and read_votes():find('"vote_ref_race_id":"' .. s4bRaceId .. '"', 1, true) ~= nil
report("vote_generate_forced_shows", s4bStarted and s4bShows and s4bVoteOk,
  "shows=" .. tostring(#show_events()) .. " votes=" .. read_votes())

-- ===========================================================================
-- 5. Derby, duel and /roll never show a vote (and /roll hides an active one).
-- ===========================================================================
fresh({ 0, 1 })
setup_sprint_library()
write_settings({ format = "derby", random_start = false, tracks_mode = "library", tracks_max = 10 })
start_race()
local s5Started = to_racing(20)
arrive(0, 6)
arrive(1, 1)
report("vote_derby_no_show",
  s5Started and state_phase() == "finished" and #show_events() == 0,
  "started=" .. tostring(s5Started) .. " phase=" .. state_phase()
    .. " shows=" .. tostring(#show_events()))

fresh({ 0, 1 })
write_settings({ format = "sprint", random_start = false, tracks_mode = "library", tracks_max = 10 })
write_pool()
ke_onDuelChallenge(0, "1")
ke_onDuelRespond(1, "0|1")
ke_onDuelFinish(0, "10.00|20.00|0.00|10.00|422.34|0.00|0.000|1.000|402.3")
run_ticks(18)
local s5DuelRacing = state_text():find('"duel_active":true', 1, true) ~= nil
advance(5)
ke_onArrived(1, "")
local s5DuelOver = state_text():find('"duel_active":false', 1, true) ~= nil
report("vote_duel_no_show",
  s5DuelRacing and s5DuelOver and #show_events() == 0,
  "racing=" .. tostring(s5DuelRacing) .. " over=" .. tostring(s5DuelOver)
    .. " shows=" .. tostring(#show_events()))

fresh({ 0, 1 })
setup_sprint_library()
write_settings({ format = "sprint", random_start = false, tracks_mode = "library", tracks_max = 10 })
start_forced(10)
to_racing(20)
arrive(0, 6)
arrive(1, 1)
local s5RollActive = #show_events() == 2
local s5RollMark = #events
write_pool()
ke_onChatMessage(0, players[0] or "Player0", "/roll")
local s5RollHides = event_count("ke_track_vote", 0, "hide", s5RollMark) >= 1
  and event_count("ke_track_vote", 1, "hide", s5RollMark) >= 1
local s5RollNoShow = #show_events(s5RollMark) == 0
report("vote_roll_hides_active_and_no_show",
  s5RollActive and s5RollHides and s5RollNoShow,
  "active=" .. tostring(s5RollActive) .. " hides=" .. tostring(s5RollHides)
    .. " shows=" .. tostring(#show_events(s5RollMark)))

-- ===========================================================================
-- 6. heat_final library track: no prompt after the heat, prompt only for the
--    finalists after the final; library track_id > 0.
-- ===========================================================================
fresh({ 0, 1, 2, 3 })
write_current_map()
write_index({ { id = 30, format = "heat_final", favorite = false, enabled = true, times = 0, last = 1, name = "Heat final track" } })
write_track_file(30, make_track_text({ id = 30, format = "heat_final", name = "Heat final track" }))
write_settings({ format = "heat_final", random_start = false, tracks_mode = "library", tracks_max = 10 })
start_forced(30)
local s6Started = to_racing(20)
local s6HeatId = state_race_id()
arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
local s6Inter = state_phase() == "intermission"
local s6HeatShows = #show_events()
advance(10)
ke_onTick()
local s6FinalId = state_race_id()
local s6FinalStarted = s6FinalId ~= s6HeatId and state_phase() == "countdown"
run_ticks(8)
local s6FinalRacing = state_phase() == "racing"
arrive(0, 10)
arrive(1, 2)
local s6Shows = show_events()
local s6Show0 = event_data("ke_track_vote", 0)
local s6Show1 = event_data("ke_track_vote", 1)
local s6NoElim = event_count("ke_track_vote", 2) == 0 and event_count("ke_track_vote", 3) == 0
local s6ShowOk = #s6Shows == 2
  and s6Show0 == ("show|" .. s6FinalId .. "|30")
  and s6Show1 == ("show|" .. s6FinalId .. "|30")
  and s6NoElim
report("heat_stage_no_vote_show",
  s6Started and s6Inter and s6HeatShows == 0 and s6FinalStarted,
  "started=" .. tostring(s6Started) .. " inter=" .. tostring(s6Inter)
    .. " heatShows=" .. tostring(s6HeatShows) .. " final=" .. tostring(s6FinalStarted))
report("heat_final_library_show_finalists_only",
  s6FinalRacing and state_phase() == "finished" and s6ShowOk,
  "finalRacing=" .. tostring(s6FinalRacing) .. " phase=" .. state_phase()
    .. " shows=" .. tostring(#s6Shows) .. " s0=" .. tostring(s6Show0)
    .. " s1=" .. tostring(s6Show1))
ke_onVoteTrack(0, s6FinalId .. "|1")
local s6Vote = read_votes()
local s6VoteOk = s6Vote:find('"race_id":"' .. s6FinalId .. '"', 1, true) ~= nil
  and s6Vote:find('"vote_ref_race_id":"' .. s6FinalId .. '"', 1, true) ~= nil
  and s6Vote:find('"track_id":30', 1, true) ~= nil
report("heat_final_library_vote_json", s6VoteOk, s6Vote)
_G.votes_heat_library = s6Vote

-- ===========================================================================
-- 7. heat_final single (two players) on a library track shows after the race.
-- ===========================================================================
fresh({ 0, 1 })
write_current_map()
write_index({ { id = 31, format = "heat_final", favorite = false, enabled = true, times = 0, last = 1, name = "Single heat track" } })
write_track_file(31, make_track_text({ id = 31, format = "heat_final", name = "Single heat track" }))
write_settings({ format = "heat_final", random_start = false, tracks_mode = "library", tracks_max = 10 })
start_forced(31)
local s7Started = to_racing(20)
local s7RaceId = state_race_id()
arrive(0, 6)
arrive(1, 1)
local s7Shows = show_events()
local s7Ok = #s7Shows == 2
  and event_data("ke_track_vote", 0) == ("show|" .. s7RaceId .. "|30")
  and event_data("ke_track_vote", 1) == ("show|" .. s7RaceId .. "|30")
report("heat_final_single_shows",
  s7Started and state_phase() == "finished" and s7Ok,
  "started=" .. tostring(s7Started) .. " phase=" .. state_phase()
    .. " shows=" .. tostring(#s7Shows) .. " s0=" .. tostring(event_data("ke_track_vote", 0)))

-- ===========================================================================
-- 8. heat_final submit track (id=0): the final reuses the shared heat track
--    and keeps the original heat race id as vote_ref_race_id.
-- ===========================================================================
fresh({ 0, 1, 2, 3 })
write_current_map()
write_index({})
write_settings({ format = "heat_final", random_start = true, tracks_mode = "library", tracks_max = 10 })
start_race()
local s8Pick = nil
for _, ev in ipairs(events) do
  if ev.event == "ke_pick_random_start" then s8Pick = ev end
end
local s8Launched = false
if s8Pick then
  ke_onSendStart(s8Pick.pid, "0|0|0|0|1|1000")
  s8Launched = state_phase() == "countdown"
end
local s8HeatId = state_race_id()
if s8HeatId ~= "" then
  submit_text(0, s8HeatId, make_track_text({ id = 0, format = "heat_final", name = "Submitted heat" }))
end
local s8Pending = read_file(runtime .. "track_pending/" .. tostring(s8HeatId) .. ".trk") ~= ""
local s8Started = to_racing(20)
arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
local s8Inter = state_phase() == "intermission"
local s8HeatShows = #show_events()
advance(10)
ke_onTick()
local s8FinalId = state_race_id()
local s8FinalStarted = s8FinalId ~= s8HeatId and state_phase() == "countdown"
run_ticks(8)
arrive(0, 10)
arrive(1, 2)
local s8Shows = show_events()
local s8ShowOk = #s8Shows == 2
  and event_data("ke_track_vote", 0) == ("show|" .. s8FinalId .. "|30")
  and event_data("ke_track_vote", 1) == ("show|" .. s8FinalId .. "|30")
report("heat_final_submit_launch_and_pending",
  s8Launched and s8Pending and s8Started and s8Inter and s8FinalStarted and s8ShowOk,
  "launched=" .. tostring(s8Launched) .. " pending=" .. tostring(s8Pending)
    .. " started=" .. tostring(s8Started) .. " inter=" .. tostring(s8Inter)
    .. " final=" .. tostring(s8FinalStarted) .. " heat=" .. tostring(s8HeatId)
    .. " finalId=" .. tostring(s8FinalId) .. " shows=" .. tostring(#s8Shows))
ke_onVoteTrack(0, s8FinalId .. "|1")
local s8Vote = read_votes()
local s8VoteOk = s8Vote:find('"race_id":"' .. s8FinalId .. '"', 1, true) ~= nil
  and s8Vote:find('"vote_ref_race_id":"' .. s8HeatId .. '"', 1, true) ~= nil
  and s8Vote:find('"track_id":0', 1, true) ~= nil
report("heat_final_submit_ref_preserved",
  s8HeatId ~= "" and s8FinalId ~= s8HeatId and s8VoteOk, s8Vote)
_G.votes_heat_submit = s8Vote

-- ===========================================================================
-- 9. tracks_rating.txt sidecar: missing/mismatched/empty -> old LRU order.
-- ===========================================================================
fresh({ 0, 1 })
write_current_map()
write_settings({ format = "sprint", random_start = false, tracks_mode = "library", tracks_max = 10 })
local function write_rating_index(favorites)
  local rows = {}
  for id = 200, 207 do
    rows[#rows + 1] = {
      id = id, format = "sprint", favorite = favorites and favorites[id] or false,
      enabled = true, times = 0, last = id - 199, name = "Rating " .. id,
    }
  end
  pad_bucket(rows, "sprint", "asphalt", 10)
  write_index(rows)
  for id = 200, 207 do
    write_track_file(id, make_track_text({ id = id, name = "Rating " .. id }))
  end
  return rows
end
local function selected_id(sel)
  return sel and sel.record and sel.record.id or nil
end
local orig_random = math.random

write_rating_index(nil)
KE_TRACK.recentIds = nil
os.remove(runtime .. "tracks_rating.txt")
local r9Ctx = KE_TRACK.currentMap()
local r9Pick = KE_TRACK.selectForRace("sprint")
report("rating_missing_sidecar_old_order",
  selected_id(r9Pick) == 200 and next(KE_TRACK.readRatings(r9Ctx)) == nil,
  "pick=" .. tostring(selected_id(r9Pick)))

write_rating_index({ [207] = true })
KE_TRACK.recentIds = nil
local r9FavPick = KE_TRACK.selectForRace("sprint")
KE_TRACK.recentIds = { 207 }
local r9RecentPick = KE_TRACK.selectForRace("sprint")
report("rating_old_favorite_recent_priority",
  selected_id(r9FavPick) == 207 and selected_id(r9RecentPick) == 200,
  "fav=" .. tostring(selected_id(r9FavPick)) .. " recent=" .. tostring(selected_id(r9RecentPick)))
write_rating_index(nil)

write_ratings({ "202|10|2|0", "205|100|5|0" }, { fp = "deadbeefdeadbeef" })
local r9Mismatch = KE_TRACK.readRatings(r9Ctx)
local r9MismatchPick = KE_TRACK.selectForRace("sprint")
write_ratings({}, { algo = "other" })
local r9AlgoMismatch = KE_TRACK.readRatings(r9Ctx)
local r9AlgoPick = KE_TRACK.selectForRace("sprint")
report("rating_header_mismatch_old_order",
  next(r9Mismatch) == nil and selected_id(r9MismatchPick) == 200
    and next(r9AlgoMismatch) == nil and selected_id(r9AlgoPick) == 200,
  "mismatch=" .. tostring(selected_id(r9MismatchPick))
    .. " algo=" .. tostring(selected_id(r9AlgoPick)))

write_ratings({})
local r9Empty = KE_TRACK.readRatings(r9Ctx)
local r9EmptyPick = KE_TRACK.selectForRace("sprint")
report("rating_empty_sidecar_old_order",
  next(r9Empty) == nil and selected_id(r9EmptyPick) == 200,
  "pick=" .. tostring(selected_id(r9EmptyPick)))

write_ratings({
  "202|2.5|4|1",
  "203|0|0|0",
  "bad|1|0|0",
  "204|-1|0|0",
  "205|nan|0|0",
  "206|0.5|0|2",
})
local r9Parsed = KE_TRACK.readRatings(r9Ctx)
local r9ParseOk = r9Parsed[202] and r9Parsed[202].score == 2.5
  and r9Parsed[202].likes == 4 and r9Parsed[202].dislikes == 1
  and r9Parsed[203] == nil and r9Parsed[204] == nil and r9Parsed[205] == nil
  and r9Parsed[206] and r9Parsed[206].score == 0.5
  and r9Parsed[201] == nil
report("rating_parse_valid_rows", r9ParseOk,
  "202=" .. tostring(r9Parsed[202] and r9Parsed[202].score)
    .. " 203=" .. tostring(r9Parsed[203]) .. " 204=" .. tostring(r9Parsed[204])
    .. " 205=" .. tostring(r9Parsed[205]) .. " 206=" .. tostring(r9Parsed[206] and r9Parsed[206].score))

-- ===========================================================================
-- 10. Weighted window: recent excluded, only oldest K candidates considered,
--     high weights inside the window win more often, outside never picked.
-- ===========================================================================
write_rating_index(nil)
KE_TRACK.recentIds = { 200, 201 }
write_ratings({
  "200|999|1|0", "201|999|1|0",
  "202|1|1|0", "203|5|1|0", "204|0.05|0|0",
  "205|100|1|0", "206|1000|1|0", "207|1000|1|0",
})
local function pick_with_roll(roll)
  math.random = function() return roll end
  local sel = KE_TRACK.selectForRace("sprint")
  return selected_id(sel)
end
local r10First = pick_with_roll(0)
local r10Mid = pick_with_roll(0.5)
local r10Last = pick_with_roll(0.999)
math.random = orig_random
local r10Counts = {}
local r10OnlyWindow = true
for i = 0, 99 do
  local id = pick_with_roll(i / 100)
  r10Counts[id] = (r10Counts[id] or 0) + 1
  if id ~= 202 and id ~= 203 and id ~= 204 then r10OnlyWindow = false end
end
math.random = orig_random
report("rating_window_only_oldest",
  r10First == 202 and r10Mid == 203 and r10Last == 204 and r10OnlyWindow
    and (r10Counts[200] or 0) == 0 and (r10Counts[201] or 0) == 0
    and (r10Counts[205] or 0) == 0 and (r10Counts[206] or 0) == 0
    and (r10Counts[207] or 0) == 0,
  string.format("first=%s mid=%s last=%s only=%s c202=%s c203=%s c204=%s",
    tostring(r10First), tostring(r10Mid), tostring(r10Last), tostring(r10OnlyWindow),
    tostring(r10Counts[202]), tostring(r10Counts[203]), tostring(r10Counts[204])))
report("rating_weight_bias",
  (r10Counts[203] or 0) > (r10Counts[202] or 0) and (r10Counts[202] or 0) > 0,
  string.format("c202=%s c203=%s c204=%s",
    tostring(r10Counts[202]), tostring(r10Counts[203]), tostring(r10Counts[204])))

-- ===========================================================================
-- 11. Favourite priority: favourites restrict the pool; non-favourites with
--     huge weights are not selected.
-- ===========================================================================
write_rating_index({ [202] = true, [205] = true })
KE_TRACK.recentIds = { 200, 201 }
write_ratings({
  "202|1|0|0", "203|1000|0|0", "204|1|0|0",
  "205|10|0|0", "206|1000|0|0", "207|1000|0|0",
})
local r11Low = pick_with_roll(0)
local r11High = pick_with_roll(0.99)
math.random = orig_random
report("rating_favorite_priority",
  r11Low == 202 and r11High == 205,
  "low=" .. tostring(r11Low) .. " high=" .. tostring(r11High))

-- ===========================================================================
-- 12. needLen / corrupt candidate inside the window does not break selection.
-- ===========================================================================
write_rating_index(nil)
KE_TRACK.recentIds = { 200, 201 }
write_track_file(202, "not a valid track\n")
write_track_file(203, make_track_text({ id = 203, name = "Short one" }))
write_track_file(204, make_track_text({
  id = 204, name = "Long one",
  route = { { 0, 0, 0 }, { 0, 350, 0 }, { 0, 700, 0 } },
  finish = { 0, 700, 0 },
}))
write_ratings({
  "202|1000|0|0", "203|100|0|0", "204|1|0|0",
  "205|1000|0|0", "206|1000|0|0", "207|1000|0|0",
})
math.random = function() return 0 end
local r12Pick = KE_TRACK.selectForRace("sprint", nil, false, 500)
math.random = orig_random
report("rating_needlen_skips_invalid",
  selected_id(r12Pick) == 204,
  "pick=" .. tostring(selected_id(r12Pick)))

KE_TRACK.recentIds = nil
os.remove(runtime .. "tracks_rating.txt")

report("vote_event_registered", registered["ke_vote_track"] == "ke_onVoteTrack",
  tostring(registered["ke_vote_track"]))

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
