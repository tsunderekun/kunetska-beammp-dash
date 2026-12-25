-- Server car vote: car_pick_mode=vote, ke_car_vote / ke_vote_car protocol,
-- random sample K=max(3,min(9,N+1)), fixed cards, live counts, early finish,
-- deadline resolution, run-off, random fallback, disconnect, ready-check,
-- cleanup, retry preservation, heat_final, late join and no regressions for
-- random/player modes. No game client is involved.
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

dofile("Resources/Server/KunetskaEvents/main.lua")
local runtime = "Resources/Server/KunetskaEvents/runtime/"
local pluginDir = "Resources/Server/KunetskaEvents/"

-- KE is local to main.lua; recover it through ke_onVoteCar's upvalues for the
-- direct carPool / duel-invite helpers (wire behaviour is tested separately).
local KE = nil
do
  local fn = rawget(_G, "ke_onVoteCar")
  if type(fn) == "function" and debug and debug.getupvalue then
    local i = 1
    while true do
      local name, value = debug.getupvalue(fn, i)
      if not name then break end
      if type(value) == "table" and value.carPool then KE = value; break end
      i = i + 1
    end
  end
end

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
local function state_mode()
  return state_text():match('"mode":"([^"]+)"') or ""
end
local function state_pick_mode()
  return state_text():match('"car_pick_mode":"([^"]+)"') or ""
end
local function participants_blob()
  return state_text():match('"participants":%[(.-)%],"finish_order"') or ""
end
local function participant_count()
  local n = 0
  for _ in participants_blob():gmatch('"pid"%s*:') do n = n + 1 end
  return n
end
local function has_participant(pid)
  return participants_blob():find('"pid":' .. tostring(pid) .. ',', 1, true) ~= nil
end

local function events_text() return read_file(runtime .. "events.ndjson") end
local function last_log_event(kind)
  local found
  for line in events_text():gmatch("[^\n]+") do
    if line:find('"type":"' .. kind .. '"', 1, true) then found = line end
  end
  return found
end

local function reset_logs()
  sent = {}
  events = {}
end

local function event_count(name, pid, wantData, from)
  local n = 0
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == name and (pid == nil or ev.pid == pid)
      and (wantData == nil or tostring(ev.data) == tostring(wantData)) then
      n = n + 1
    end
  end
  return n
end

local function last_event_data(name, pid, from)
  local last = nil
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == name and (pid == nil or ev.pid == pid) then
      last = tostring(ev.data or "")
    end
  end
  return last
end

local function last_event(name, pid)
  for i = #events, 1, -1 do
    local ev = events[i]
    if ev.event == name and (pid == nil or ev.pid == pid) then return ev end
  end
  return nil
end

local function show_events(pid, from)
  local out = {}
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == "ke_car_vote" and tostring(ev.data or ""):sub(1, 5) == "show|"
      and (pid == nil or ev.pid == pid) then out[#out + 1] = ev end
  end
  return out
end

local function pick_shows(pid, from)
  local out = {}
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == "ke_car_pick" and tostring(ev.data or ""):sub(1, 5) == "show|"
      and (pid == nil or ev.pid == pid) then out[#out + 1] = ev end
  end
  return out
end

local function hide_count(pid, from)
  local n = 0
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == "ke_car_vote" and ev.pid == pid and tostring(ev.data) == "hide" then
      n = n + 1
    end
  end
  return n
end

local function split_pipe(raw)
  local parts = {}
  local text = tostring(raw or "")
  for token in (text .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = token end
  return parts
end

local function split_tilde(raw)
  local out = {}
  local text = tostring(raw or "")
  for token in (text .. "~"):gmatch("(.-)~") do out[#out + 1] = token end
  return out
end

local function parse_num(raw)
  if raw == nil or raw == "" then return nil end
  return tonumber(raw)
end

local function parse_car_vote(data)
  local text = tostring(data or "")
  local out = { raw = text, kind = text:match("^([^|]+)") }
  if out.kind == "show" then
    local version, seq, round, maxRounds, secs, blind, voted, total, myVote, counts, rest =
      text:match("^show|(%d+)|(%d+)|(%d+)|(%d+)|(%d+)|(%d+)|(%d+)|(%d+)|([^|]*)|([^|]*)|(.*)$")
    out.version = tonumber(version)
    out.seq = tonumber(seq)
    out.round = tonumber(round)
    out.maxRounds = tonumber(maxRounds)
    out.seconds = tonumber(secs)
    out.blind = tonumber(blind)
    out.voted = tonumber(voted)
    out.total = tonumber(total)
    out.myVote = myVote or ""
    out.counts = counts or ""
    out.countsMap = {}
    if out.counts ~= "" and out.counts ~= "-" then
      for idx, c in out.counts:gmatch("(%d+)=(%d+)") do
        out.countsMap[tonumber(idx)] = tonumber(c)
      end
    end
    out.items = {}
    if rest and rest ~= "" then
      for _, item in ipairs(split_tilde(rest)) do
        local f = split_pipe(item)
        out.items[#out.items + 1] = {
          model = f[1] or "",
          name = f[2] or "",
          config = f[3] or "",
          hp = parse_num(f[4]),
          weight = parse_num(f[5]),
          drive = f[6] or "",
          trans = f[7] or "",
          top = parse_num(f[8]),
          accel = parse_num(f[9]),
          torque = parse_num(f[10]),
          induction = f[11] or "",
          preview = f[12] or "",
          fieldCount = #f,
          raw = item,
        }
      end
    end
  end
  return out
end

local function last_vote_event_data(pid, from)
  local last = nil
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == "ke_car_vote" and ev.pid == pid then
      last = tostring(ev.data or "")
    end
  end
  return last
end

local function vote_show_for(pid, from)
  return parse_car_vote(last_vote_event_data(pid, from))
end

local function items_key(show)
  local parts = {}
  for _, item in ipairs((show and show.items) or {}) do parts[#parts + 1] = item.raw end
  return table.concat(parts, "~")
end

local function same_items_all(pids, from)
  local want = items_key(vote_show_for(pids[1], from))
  if want == "" then return false end
  for i = 2, #pids do
    if items_key(vote_show_for(pids[i], from)) ~= want then return false end
  end
  return true
end

local function item_by_model(show, model)
  for _, item in ipairs((show and show.items) or {}) do
    if item.model == model then return item end
  end
  return nil
end

local function prepare_fields(pid, from)
  local raw = last_event_data("ke_prepare", pid, from)
  if not raw then return nil, nil end
  return split_pipe(raw), raw
end

local function all_prepare_26(ids, from)
  for _, pid in ipairs(ids) do
    local parts = prepare_fields(pid, from)
    if not parts or #parts ~= 26 then return false, pid end
  end
  return true
end

local function set_world(ids)
  players = {}
  vehicles = {}
  for index, pid in ipairs(ids) do
    players[pid] = "Player" .. tostring(pid)
    vehicles[pid] = {
      pos = { x = (index - 1) * 20, y = 0, z = 0 },
      vel = { x = 0, y = 0, z = 0 },
    }
  end
end

local function write_settings(opts)
  opts = opts or {}
  local parts = {
    "language=ru",
    "allow_repair=0",
    "repair_mode=disq",
    "race_format=" .. tostring(opts.format or "sprint"),
    "random_start=0",
    "bomzh_filter=" .. (opts.bomzh_filter and "1" or "0"),
    "winter_tires=" .. (opts.winter_tires and "1" or "0"),
    "ready_check_enabled=" .. (opts.ready_check_enabled and "1" or "0"),
    "countdown_sec=" .. tostring(opts.countdown_sec or 3),
    "finish_timeout=30",
    "checkpoints_enabled=" .. (opts.checkpoints_enabled and "1" or "0"),
    "dnf_broken=0",
    "powerup_mode=" .. tostring(opts.powerup_mode or "off"),
    "balance_enabled=0",
    "reset_limit=2",
    "finish_radius=15",
    "sabotage_target=top_self",
  }
  if opts.car_pick_mode ~= nil then
    parts[#parts + 1] = "car_pick_mode=" .. tostring(opts.car_pick_mode)
  end
  write_file(pluginDir .. "settings.txt", table.concat(parts, "\n") .. "\n")
end

local function write_settings_with_random_start(opts)
  write_settings(opts)
  local path = pluginDir .. "settings.txt"
  local text = read_file(path):gsub("random_start=0", "random_start=1", 1)
  write_file(path, text)
end

local function write_pool(content)
  write_file(pluginDir .. "active_pool.txt", content)
end

local function ten_pool()
  local rows = {}
  for i = 1, 10 do
    rows[#rows + 1] = string.format(
      "m%d|Model %d|cfg_m%d|%d|%d|RWD|auto|%d|%.1f|%d|NA|/vehicles/m%d/default.jpg",
      i, i, i, 100 + i, 1000 + i * 10, 150 + i, 10 - i * 0.1, 200 + i, i)
  end
  return table.concat(rows, "\n") .. "\n"
end

local function send_cmd(line)
  write_file(runtime .. "cmd.txt", line .. "\n")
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
  for _ = 1, maxTicks or 30 do
    if state_phase() == "racing" then return true end
    advance(1)
    ke_onTick()
  end
  return state_phase() == "racing"
end

local function stop_all()
  send_cmd("STOP_RACE")
  advance(1)
  ke_onTick()
end

local function start_race()
  ke_onChatMessage(0, players[0] or "Player0", "/race")
end

local function vote(pid, seq, model)
  return ke_onVoteCar(pid, tostring(seq) .. "|" .. tostring(model))
end

local function arrive(pid, seconds)
  advance(seconds or 1)
  ke_onArrived(pid, "")
end

local function sent_contains(needle)
  for _, msg in ipairs(sent) do
    if tostring(msg):find(needle, 1, true) then return true end
  end
  return false
end

local function has_winter_model_set(show)
  if not show or show.kind ~= "show" then return false end
  for _, item in ipairs(show.items or {}) do
    if not tostring(item.model):find("^w") then return false end
  end
  return #(show.items or {}) > 0
end

local function all_items_models_in(show, wanted)
  if not show or show.kind ~= "show" or #(show.items or {}) == 0 then return false end
  for _, item in ipairs(show.items) do
    if not wanted[item.model] then return false end
  end
  return true
end

local function run_vote_to_award(ids, format, surface, voteModel, opts)
  opts = opts or {}
  write_pool(opts.pool or ten_pool())
  write_settings({
    car_pick_mode = "vote",
    format = format or "sprint",
    ready_check_enabled = opts.ready_check_enabled,
    powerup_mode = opts.powerup_mode,
  })
  set_world(ids)
  stop_all()
  reset_logs()
  start_race()
  if format == "rally" then
    local pickEv = last_event("ke_pick_random_finish")
    if pickEv then
      local surf = tostring(pickEv.data or ""):find("asphalt", 1, true) and "asphalt" or "gravel"
      ke_onSendPos(pickEv.pid, "10.00|20.00|30.00|Rally Finish|" .. surf)
    end
  end
  local show = vote_show_for(ids[1])
  local seq = show.seq
  for _, pid in ipairs(ids) do
    vote(pid, seq, voteModel)
  end
  return show
end

do
-- ---------------------------------------------------------------------------
-- 0. Registration, constants, mode setting/commands, random/player regressions.
-- ---------------------------------------------------------------------------
report("car_vote_event_registered",
  registered["ke_vote_car"] == "ke_onVoteCar",
  tostring(registered["ke_vote_car"]))
report("car_vote_constants",
  KE.const.CAR_VOTE_SECONDS == 20 and KE.const.CAR_VOTE_RERUN_SECONDS == 15
    and KE.const.CAR_VOTE_MAX_ROUNDS == 2 and KE.const.CAR_VOTE_MAX_CHOICES == 9
    and KE.const.CAR_VOTE_TIEBREAK == "rerun",
  string.format("sec=%s rerun=%s maxRounds=%s maxChoices=%s tie=%s",
    tostring(KE.const.CAR_VOTE_SECONDS), tostring(KE.const.CAR_VOTE_RERUN_SECONDS),
    tostring(KE.const.CAR_VOTE_MAX_ROUNDS), tostring(KE.const.CAR_VOTE_MAX_CHOICES),
    tostring(KE.const.CAR_VOTE_TIEBREAK)))

write_pool(ten_pool())
write_settings({})
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
report("random_mode_no_vote_and_roulette",
  state_phase() == "countdown" and state_pick_mode() == "random"
    and #show_events() == 0 and event_count("ke_roulette") > 0
    and all_prepare_26({ 0, 1 })
    and prepare_fields(0)[1] == prepare_fields(1)[1]
    and prepare_fields(0)[3] == prepare_fields(1)[3],
  string.format("phase=%s mode=%s voteShows=%d roulette=%d",
    state_phase(), state_pick_mode(), #show_events(), event_count("ke_roulette")))
stop_all()

write_settings({ car_pick_mode = "player" })
set_world({ 0, 1 })
reset_logs()
start_race()
report("player_mode_no_vote_regression",
  state_phase() == "ready" and state_pick_mode() == "player"
    and #show_events() == 0 and #pick_shows() >= 2
    and event_count("ke_roulette") == 0 and event_count("ke_prepare") == 0,
  string.format("phase=%s mode=%s voteShows=%d pickShows=%d roulette=%d",
    state_phase(), state_pick_mode(), #show_events(), #pick_shows(),
    event_count("ke_roulette")))
stop_all()

write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
reset_logs()
start_race()
local sv0 = vote_show_for(0)
local sv1 = vote_show_for(1)
report("settings_file_vote_mode",
  state_phase() == "ready" and state_pick_mode() == "vote"
    and sv0.kind == "show" and sv1.kind == "show"
    and sv0.version == 1 and sv0.round == 1 and sv0.maxRounds == 2
    and sv0.seconds == 20 and sv0.blind == 0 and sv0.voted == 0
    and sv0.total == 2 and sv0.myVote == "-" and sv0.counts == "-"
    and #sv0.items == 3 and sv0.seq == sv1.seq
    and same_items_all({ 0, 1 }) and event_count("ke_prepare") == 0
    and event_count("ke_roulette") == 0,
  string.format("phase=%s mode=%s kind=%s ver=%s round=%s max=%s sec=%s items=%d seqSame=%s prep=%d",
    state_phase(), state_pick_mode(), tostring(sv0.kind), tostring(sv0.version),
    tostring(sv0.round), tostring(sv0.maxRounds), tostring(sv0.seconds),
    #(sv0.items or {}), tostring(sv0.seq == sv1.seq), event_count("ke_prepare")))
stop_all()

write_settings({ car_pick_mode = "random" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
stop_all()
send_cmd("SET_CAR_PICK_MODE|vote")
report("command_set_car_pick_vote", state_pick_mode() == "vote", state_pick_mode())
reset_logs()
start_race()
report("command_vote_enables_vote",
  state_phase() == "ready" and #show_events(0) == 1 and #show_events(1) == 1
    and vote_show_for(0).kind == "show" and event_count("ke_roulette") == 0,
  string.format("phase=%s s0=%d s1=%d roulette=%d", state_phase(),
    #show_events(0), #show_events(1), event_count("ke_roulette")))
stop_all()

send_cmd("SET_CAR_PICK_MODE|random")
report("command_set_car_pick_random", state_pick_mode() == "random", state_pick_mode())
reset_logs()
start_race()
report("command_random_disables_vote",
  state_phase() == "countdown" and #show_events() == 0 and event_count("ke_roulette") > 0,
  string.format("phase=%s shows=%d roulette=%d", state_phase(),
    #show_events(), event_count("ke_roulette")))
stop_all()

send_cmd("SET_CAR_PICK_MODE|bogus")
report("command_unknown_mode_ignored", state_pick_mode() == "random", state_pick_mode())

write_settings({ car_pick_mode = "bogus" })
set_world({ 0, 1 })
reset_logs()
start_race()
report("settings_file_unknown_mode_is_random",
  state_phase() == "countdown" and #show_events() == 0 and state_pick_mode() == "random",
  string.format("phase=%s shows=%d mode=%s", state_phase(), #show_events(), state_pick_mode()))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 1. randomChoices / optionsForChoices: sample without repeats, fixed cards,
--    12 wire fields with metadata, winter and rally filters.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({})
stop_all()
local rc5 = KE.carPool.randomChoices("sprint", nil, 5)
local seen5, unique5 = {}, true
for _, c in ipairs(rc5) do
  if seen5[c.model] then unique5 = false end
  seen5[c.model] = true
end
local rcAll = KE.carPool.randomChoices("sprint", nil, 100)
local seenAll, uniqueAll = {}, true
for _, c in ipairs(rcAll) do
  if seenAll[c.model] then uniqueAll = false end
  seenAll[c.model] = true
end
local rc0 = KE.carPool.randomChoices("sprint", nil, 0)
local opts5 = KE.carPool.optionsForChoices(rc5, "sprint", nil)
local optFieldsOk = #opts5 == 5
local optSeen = {}
for _, opt in ipairs(opts5) do
  local fields = split_pipe(opt.wireItem)
  if #fields ~= 12 or opt.config ~= "cfg_" .. opt.model
    or type(opt.seed) ~= "number" or opt.seed < 1 or opt.seed > 999999
    or fields[1] ~= opt.model or fields[3] ~= opt.config
    or fields[4] == "" then
    optFieldsOk = false
  end
  optSeen[opt.model] = true
end
local rcPool = ten_pool()
local metaOpts = KE.carPool.optionsForChoices(KE.carPool.choices("sprint", nil, 10), "sprint", nil)
local metaOk = #metaOpts == 10
for _, opt in ipairs(metaOpts) do
  local idx = tonumber(opt.model:match("^m(%d+)$")) or 0
  local fields = split_pipe(opt.wireItem)
  if #fields ~= 12 or fields[4] ~= tostring(100 + idx)
    or fields[5] ~= tostring(1000 + idx * 10)
    or fields[6] ~= "RWD" or fields[7] ~= "auto"
    or fields[8] ~= tostring(150 + idx)
    or fields[12] ~= ("/vehicles/m" .. idx .. "/default.jpg") then
    metaOk = false
  end
end
report("random_choices_sampling_and_cards",
  #rc5 == 5 and unique5 and #rcAll == 10 and uniqueAll and #rc0 == 0
    and optFieldsOk and metaOk,
  string.format("rc5=%d unique5=%s rcAll=%d uniqueAll=%s rc0=%d opts=%d fieldsOk=%s metaOk=%s",
    #rc5, tostring(unique5), #rcAll, tostring(uniqueAll), #rc0, #opts5,
    tostring(optFieldsOk), tostring(metaOk)))

-- Winter filter.
write_pool("summer1|Summer 1|base\nsummer2|Summer 2|base\n"
  .. "w1|Winter 1|ke_winter_a\nw2|Winter 2|ke_winter_b\n")
send_cmd("SET_WINTER_TIRES|1")
local rcWinter = KE.carPool.randomChoices("sprint", nil, 10)
local winterOk = #rcWinter == 2
for _, c in ipairs(rcWinter) do
  if not tostring(c.model):find("^w") then winterOk = false end
end
local wOpts = KE.carPool.optionsForChoices(KE.carPool.randomChoices("sprint", nil, 2), "sprint", nil)
local wCfgOk = #wOpts == 2
for _, opt in ipairs(wOpts) do
  if opt.config ~= "ke_winter_a" and opt.config ~= "ke_winter_b" then wCfgOk = false end
end
send_cmd("SET_WINTER_TIRES|0")
report("random_choices_winter_filter", winterOk and wCfgOk,
  string.format("count=%d winterOk=%s cfgOk=%s", #rcWinter, tostring(winterOk), tostring(wCfgOk)))

-- Rally surface filter.
write_pool("a|Alpha|base\nb|Bravo|rally_gravel\nb2|Bravo Two|rally_gravel\n"
  .. "c|Charlie|rally_asphalt\nc2|Charlie Two|rally_asphalt\n")
local rcGravel = KE.carPool.randomChoices("rally", "gravel", 10)
local rcAsphalt = KE.carPool.randomChoices("rally", "asphalt", 10)
local gravelOk = #rcGravel == 2 and #rcAsphalt == 2
for _, c in ipairs(rcGravel) do
  if c.model ~= "b" and c.model ~= "b2" then gravelOk = false end
end
for _, c in ipairs(rcAsphalt) do
  if c.model ~= "c" and c.model ~= "c2" then gravelOk = false end
end
report("random_choices_rally_filter", gravelOk,
  string.format("gravel=%d asphalt=%d ok=%s", #rcGravel, #rcAsphalt, tostring(gravelOk)))

-- Fallback when active_pool is missing: built-in pool still sampled.
os.remove(pluginDir .. "active_pool.txt")
local rcFallback = KE.carPool.randomChoices("sprint", nil, 3)
report("random_choices_fallback_pool", #rcFallback == 3,
  string.format("count=%d", #rcFallback))

end

do
-- ---------------------------------------------------------------------------
-- 2. 0 and 1 candidate cards.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote", ready_check_enabled = true })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local zeroRaceId = state_text():match('"race_id":"([^"]*)"') or ""
local zeroBeforePhase = state_phase()
local zeroBeforeShows = #show_events()
write_pool("# empty\n")
ke_onReady(0, zeroRaceId .. "|1")
ke_onReady(1, zeroRaceId .. "|1")
local zeroP0 = prepare_fields(0)
local zeroP1 = prepare_fields(1)
report("zero_cards_fallback_random_start",
  zeroBeforePhase == "ready" and zeroBeforeShows == 0
    and state_phase() == "countdown" and #show_events() == 0
    and event_count("ke_roulette") > 0 and all_prepare_26({ 0, 1 })
    and zeroP0 and zeroP1 and zeroP0[1] ~= "" and zeroP0[1] == zeroP1[1]
    and zeroP0[2] == zeroP1[2] and zeroP0[3] == zeroP1[3],
  string.format("before=%s/%d phase=%s shows=%d model=%s/%s roulette=%d",
    zeroBeforePhase, zeroBeforeShows, state_phase(), #show_events(),
    tostring(zeroP0 and zeroP0[1]), tostring(zeroP1 and zeroP1[1]),
    event_count("ke_roulette")))
stop_all()

write_pool("solo|Solo Car|cfg_solo\n")
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
reset_logs()
start_race()
local soloP0 = prepare_fields(0)
local soloP1 = prepare_fields(1)
report("single_card_auto_grant_no_vote",
  state_phase() == "countdown" and #show_events() == 0
    and all_prepare_26({ 0, 1 }) and soloP0 and soloP1
    and soloP0[1] == "solo" and soloP0[2] == "cfg_solo"
    and soloP0[4] == "Solo Car"
    and soloP1[1] == "solo" and soloP1[2] == "cfg_solo"
    and soloP0[3] == soloP1[3] and event_count("ke_roulette") > 0,
  string.format("phase=%s shows=%d p0=%s/%s p1=%s/%s roulette=%d",
    state_phase(), #show_events(), tostring(soloP0 and soloP0[1]),
    tostring(soloP0 and soloP0[2]), tostring(soloP1 and soloP1[1]),
    tostring(soloP1 and soloP1[2]), event_count("ke_roulette")))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 3. Main vote flow: identical items, personal myVote, live counts, vote
--    validation/change/duplicate, early finish with a unique leader, winner
--    on the shared random path (26 fields, roulette, race_start.car).
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local mainShow0 = vote_show_for(0)
local mainShow1 = vote_show_for(1)
local mainShow2 = vote_show_for(2)
local mainSeq = mainShow0.seq
local mainItems = mainShow0.items or {}
local mainA, mainB = mainItems[1], mainItems[2]
local mainInitialOk = mainShow0.kind == "show" and mainShow0.round == 1
  and mainShow0.maxRounds == 2 and mainShow0.seconds == 20
  and mainShow0.blind == 0 and mainShow0.voted == 0 and mainShow0.total == 3
  and mainShow0.myVote == "-" and mainShow0.counts == "-"
  and #mainItems == 4 and mainShow1.kind == "show" and mainShow2.kind == "show"
  and mainShow0.seq == mainShow1.seq and mainShow0.seq == mainShow2.seq
  and same_items_all({ 0, 1, 2 })
local mainFieldsOk = true
for _, item in ipairs(mainItems) do
  if item.fieldCount ~= 12 then mainFieldsOk = false end
end
report("vote_start_personal_shows_same_items",
  mainInitialOk and mainFieldsOk and state_phase() == "ready"
    and state_pick_mode() == "vote" and event_count("ke_prepare") == 0
    and event_count("ke_roulette") == 0,
  string.format("ok=%s fields=%s items=%d s0=%d s1=%d s2=%d",
    tostring(mainInitialOk), tostring(mainFieldsOk), #mainItems,
    #show_events(0), #show_events(1), #show_events(2)))

local joinMark = #events
players[3] = "Player3"
vehicles[3] = { pos = { x = 60, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
ke_onPlayerJoin(3)
local joinVoteEvents = 0
for i = joinMark + 1, #events do
  local ev = events[i]
  if ev.pid == 3 and ev.event == "ke_car_vote" then joinVoteEvents = joinVoteEvents + 1 end
end
report("new_player_during_vote_not_added",
  participant_count() == 3 and not has_participant(3)
    and joinVoteEvents == 0 and state_phase() == "ready",
  string.format("count=%d part3=%s voteEvents3=%d", participant_count(),
    tostring(has_participant(3)), joinVoteEvents))
players[3] = nil
vehicles[3] = nil

local mark = #events
local wrongSeq = vote(0, mainSeq + 999, mainA.model)
local unknownModel = vote(0, mainSeq, "no_such_model")
local foreignPid = ke_onVoteCar(99, tostring(mainSeq) .. "|" .. mainA.model)
local malformed = ke_onVoteCar(0, "garbage")
local invalidOk = wrongSeq == false and unknownModel == false
  and foreignPid == false and malformed == false
  and #events == mark and state_phase() == "ready"
report("vote_invalid_inputs_ignored", invalidOk,
  string.format("wrongSeq=%s unknown=%s foreign=%s malformed=%s eventsAdded=%d",
    tostring(wrongSeq), tostring(unknownModel), tostring(foreignPid),
    tostring(malformed), #events - mark))

local markA = #events
local accA = vote(0, mainSeq, mainA.model)
local showA0 = vote_show_for(0)
local showA1 = vote_show_for(1)
local showA2 = vote_show_for(2)
report("vote_accept_and_personal_my_vote",
  accA == true and state_phase() == "ready"
    and showA0.kind == "show" and showA0.seq == mainSeq
    and showA0.voted == 1 and showA0.total == 3
    and showA0.myVote == mainA.model and showA1.myVote == "-"
    and showA2.myVote == "-"
    and showA0.countsMap[1] == 1
    and showA1.countsMap[1] == 1 and showA2.countsMap[1] == 1
    and same_items_all({ 0, 1, 2 })
    and event_count("ke_car_vote", 0, nil, markA) == 1
    and event_count("ke_car_vote", 1, nil, markA) == 1
    and event_count("ke_car_vote", 2, nil, markA) == 1,
  string.format("acc=%s my0=%s my1=%s my2=%s c0=%s v=%s/%s",
    tostring(accA), showA0.myVote, showA1.myVote, showA2.myVote,
    showA0.counts, tostring(showA0.voted), tostring(showA0.total)))

local dupMark = #events
local dup = vote(0, mainSeq, mainA.model)
report("vote_duplicate_is_noop",
  dup == false and #events == dupMark and state_phase() == "ready",
  string.format("dup=%s eventsAdded=%d", tostring(dup), #events - dupMark))

local changeMark = #events
local changed = vote(0, mainSeq, mainB.model)
local showB0 = vote_show_for(0)
local showB1 = vote_show_for(1)
local showB2 = vote_show_for(2)
report("vote_change_overwrites",
  changed == true and showB0.myVote == mainB.model
    and showB0.voted == 1 and showB0.total == 3
    and showB0.countsMap[1] == nil and showB0.countsMap[2] == 1
    and showB1.countsMap[2] == 1 and showB2.countsMap[2] == 1
    and event_count("ke_car_vote", 0, nil, changeMark) == 1
    and event_count("ke_car_vote", 1, nil, changeMark) == 1
    and event_count("ke_car_vote", 2, nil, changeMark) == 1,
  string.format("changed=%s my0=%s counts=%s",
    tostring(changed), showB0.myVote, showB0.counts))

local partialOk = vote(1, mainSeq, mainB.model)
local partialShow = vote_show_for(0)
report("vote_partial_waits",
  partialOk == true and state_phase() == "ready" and #show_events() >= 3
    and partialShow.voted == 2 and partialShow.total == 3
    and partialShow.countsMap[2] == 2,
  string.format("phase=%s voted=%s counts=%s", state_phase(),
    tostring(partialShow.voted), partialShow.counts))

local awardMark = #events
local lastVote = vote(2, mainSeq, mainA.model)
local pMain0 = prepare_fields(0)
local pMain1 = prepare_fields(1)
local pMain2 = prepare_fields(2)
local mainStart = last_log_event("race_start") or ""
report("vote_early_finish_unique_leader",
  lastVote == true and state_phase() == "countdown"
    and hide_count(0, awardMark) >= 1 and hide_count(1, awardMark) >= 1
    and hide_count(2, awardMark) >= 1
    and all_prepare_26({ 0, 1, 2 })
    and pMain0[1] == mainB.model and pMain1[1] == mainB.model and pMain2[1] == mainB.model
    and pMain0[2] == mainB.config and pMain1[2] == mainB.config and pMain2[2] == mainB.config
    and pMain0[3] == pMain1[3] and pMain1[3] == pMain2[3]
    and pMain0[4] == mainB.name and pMain1[4] == mainB.name and pMain2[4] == mainB.name
    and event_count("ke_roulette") >= 1
    and mainStart:find('"car":"' .. mainB.name .. '"', 1, true) ~= nil
    and mainStart:find('"pid":0,"name":"Player0","car":"' .. mainB.name .. '"', 1, true) ~= nil
    and mainStart:find('"pid":2,"name":"Player2","car":"' .. mainB.name .. '"', 1, true) ~= nil,
  string.format("vote=%s phase=%s hides=%d/%d/%d p0=%s/%s p2=%s/%s start=%s",
    tostring(lastVote), state_phase(), hide_count(0, awardMark),
    hide_count(1, awardMark), hide_count(2, awardMark),
    tostring(pMain0 and pMain0[1]), tostring(pMain0 and pMain0[2]),
    tostring(pMain2 and pMain2[1]), tostring(pMain2 and pMain2[2]), mainStart))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 4. Deadline: late votes ignored, partial votes win, 1 of 8 wins, 0 votes
--    picks a random card from the current list.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1, 2, 3 })
stop_all()
reset_logs()
start_race()
local dlShow = vote_show_for(0)
local dlSeq = dlShow.seq
local dlA = dlShow.items[1]
vote(0, dlSeq, dlA.model)
advance(20)
local lateMark = #events
local lateVote = vote(1, dlSeq, dlShow.items[2].model)
local lateIgnored = lateVote == false and #events == lateMark
ke_onTick()
local dlP0 = prepare_fields(0)
report("vote_deadline_partial_one_vote_wins",
  lateIgnored and #(dlShow.items or {}) == 5 and state_phase() == "countdown"
    and all_prepare_26({ 0, 1, 2, 3 })
    and dlP0 and dlP0[1] == dlA.model and dlP0[2] == dlA.config
    and dlP0[4] == dlA.name and event_count("ke_roulette") > 0,
  string.format("lateIgnored=%s items=%d phase=%s model=%s/%s",
    tostring(lateIgnored), #(dlShow.items or {}), state_phase(),
    tostring(dlP0 and dlP0[1]), tostring(dlP0 and dlP0[2])))
stop_all()

-- 1 vote out of 8 wins; K = max(3, min(9, N+1)) = 9 with a 10-model pool.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1, 2, 3, 4, 5, 6, 7 })
stop_all()
reset_logs()
start_race()
local eightShow = vote_show_for(0)
local eightSeq = eightShow.seq
local eightA = eightShow.items[1]
vote(0, eightSeq, eightA.model)
local eightPartial = vote_show_for(3)
advance(20)
ke_onTick()
local eightStart = last_log_event("race_start") or ""
local eightPrepOk = all_prepare_26({ 0, 1, 2, 3, 4, 5, 6, 7 })
local eightP0 = prepare_fields(0)
local eightP7 = prepare_fields(7)
report("vote_one_vote_of_eight_wins",
  #(eightShow.items or {}) == 9 and eightPartial.voted == 1 and eightPartial.total == 8
    and state_phase() == "countdown" and eightPrepOk
    and eightP0 and eightP7 and eightP0[1] == eightA.model
    and eightP7[1] == eightA.model and eightP0[2] == eightA.config
    and eightP0[3] == eightP7[3]
    and eightStart:find('"car":"' .. eightA.name .. '"', 1, true) ~= nil,
  string.format("items=%d voted=%s phase=%s p0=%s p7=%s config=%s",
    #(eightShow.items or {}), tostring(eightPartial.voted), state_phase(),
    tostring(eightP0 and eightP0[1]), tostring(eightP7 and eightP7[1]),
    tostring(eightP0 and eightP0[2])))
stop_all()

-- 0 votes -> random card from the current list.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local zeroVoteShow = vote_show_for(0)
local zeroMark = #events
advance(20)
ke_onTick()
local zeroWinP0 = prepare_fields(0)
local zeroWinP1 = prepare_fields(1)
local zeroWinItem = zeroWinP0 and item_by_model(zeroVoteShow, zeroWinP0[1])
report("vote_zero_votes_random_card",
  state_phase() == "countdown" and zeroWinItem ~= nil
    and zeroWinP0[2] == zeroWinItem.config and zeroWinP1[1] == zeroWinP0[1]
    and zeroWinP1[2] == zeroWinP0[2] and zeroWinP1[3] == zeroWinP0[3]
    and hide_count(0, zeroMark) >= 1 and hide_count(1, zeroMark) >= 1
    and event_count("ke_roulette") > 0,
  string.format("phase=%s model=%s inList=%s cfg=%s/%s",
    state_phase(), tostring(zeroWinP0 and zeroWinP0[1]),
    tostring(zeroWinItem ~= nil), tostring(zeroWinP0 and zeroWinP0[2]),
    tostring(zeroWinItem and zeroWinItem.config)))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 5. Ties: all voted tie waits for the deadline; 1-1-1 run-off; 3-3-2 only
--    leaders; repeated tie random leader; 2 players 1-1 random immediately.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local tieShow = vote_show_for(0)
local tieSeq = tieShow.seq
vote(0, tieSeq, tieShow.items[1].model)
vote(1, tieSeq, tieShow.items[2].model)
local beforeLast = #events
vote(2, tieSeq, tieShow.items[3].model)
local tieAfterAll = vote_show_for(0)
local tieWaitOk = state_phase() == "ready" and tieAfterAll.voted == 3
  and tieAfterAll.total == 3 and hide_count(0, beforeLast) == 0
  and tieAfterAll.countsMap[1] == 1 and tieAfterAll.countsMap[2] == 1
  and tieAfterAll.countsMap[3] == 1
report("vote_all_voted_tie_waits_deadline", tieWaitOk,
  string.format("phase=%s voted=%s/%s counts=%s hides=%d",
    state_phase(), tostring(tieAfterAll.voted), tostring(tieAfterAll.total),
    tieAfterAll.counts, hide_count(0, beforeLast)))

local rerunMark = #events
advance(19)
ke_onTick()
local stillBeforeDeadline = state_phase() == "ready"
advance(1)
ke_onTick()
local rerun0 = vote_show_for(0)
local rerun1 = vote_show_for(1)
local rerun2 = vote_show_for(2)
local rerunModels = {}
for _, item in ipairs(rerun0.items or {}) do rerunModels[item.model] = true end
local rerunOk = stillBeforeDeadline and state_phase() == "ready"
  and rerun0.kind == "show" and rerun0.round == 2 and rerun0.maxRounds == 2
  and rerun0.seconds == 15 and rerun0.seq ~= tieSeq
  and rerun0.voted == 0 and rerun0.total == 3
  and rerun0.myVote == "-" and rerun0.counts == "-"
  and #(rerun0.items or {}) == 3
  and rerun1.seq == rerun0.seq and rerun2.seq == rerun0.seq
  and rerunModels[tieShow.items[1].model] and rerunModels[tieShow.items[2].model]
  and rerunModels[tieShow.items[3].model]
  and same_items_all({ 0, 1, 2 })
  and event_count("ke_car_vote", 0, nil, rerunMark) == 1
  and event_count("ke_car_vote", 1, nil, rerunMark) == 1
  and event_count("ke_car_vote", 2, nil, rerunMark) == 1
report("vote_tie_rerun_round2_leaders_15s",
  rerunOk,
  string.format("before=%s phase=%s round=%s seq=%s/%s secs=%s items=%d votes=%s",
    tostring(stillBeforeDeadline), state_phase(), tostring(rerun0.round),
    tostring(tieSeq), tostring(rerun0.seq), tostring(rerun0.seconds),
    #(rerun0.items or {}), rerun0.counts))

local rerunSeq = rerun0.seq
local rerunModelsList = { rerun0.items[1], rerun0.items[2] }
vote(0, rerunSeq, rerunModelsList[1].model)
vote(1, rerunSeq, rerunModelsList[2].model)
local round2FinalMark = #events
advance(15)
ke_onTick()
local r2p0 = prepare_fields(0)
local r2Win = r2p0 and item_by_model(rerun0, r2p0[1])
local rerunNoRound3 = true
for i = round2FinalMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_vote" and tostring(ev.data):sub(1, 5) == "show|"
    and tostring(ev.data):find("|3|", 1, true) then rerunNoRound3 = false end
end
report("vote_round2_tie_random_leader",
  state_phase() == "countdown" and r2Win ~= nil
    and (r2Win.model == rerunModelsList[1].model
      or r2Win.model == rerunModelsList[2].model)
    and r2p0[2] == r2Win.config and rerunNoRound3,
  string.format("phase=%s model=%s cfg=%s noRound3=%s hide=%d",
    state_phase(), tostring(r2p0 and r2p0[1]), tostring(r2p0 and r2p0[2]),
    tostring(rerunNoRound3), hide_count(0, round2FinalMark)))
stop_all()

-- 4 players, 2-2 tie -> run-off with the two leaders, 15 s, reset votes.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1, 2, 3 })
stop_all()
reset_logs()
start_race()
local t22Show = vote_show_for(0)
local t22Seq = t22Show.seq
local t22A, t22B = t22Show.items[1], t22Show.items[2]
vote(0, t22Seq, t22A.model)
vote(1, t22Seq, t22A.model)
vote(2, t22Seq, t22B.model)
vote(3, t22Seq, t22B.model)
advance(20)
ke_onTick()
local t22Rerun = vote_show_for(0)
report("vote_tie_2_2_rerun_two_leaders",
  state_phase() == "ready" and t22Rerun.round == 2
    and t22Rerun.seconds == 15 and t22Rerun.seq ~= t22Seq
    and #(t22Rerun.items or {}) == 2
    and t22Rerun.items[1].model == t22A.model
    and t22Rerun.items[2].model == t22B.model
    and t22Rerun.voted == 0 and t22Rerun.total == 4
    and t22Rerun.myVote == "-" and t22Rerun.counts == "-",
  string.format("phase=%s round=%s secs=%s items=%d votes=%s/%s",
    state_phase(), tostring(t22Rerun.round), tostring(t22Rerun.seconds),
    #(t22Rerun.items or {}), tostring(t22Rerun.voted), tostring(t22Rerun.total)))
stop_all()

-- 8 players, 3-3-2 distribution -> run-off only among the two 3-vote leaders.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1, 2, 3, 4, 5, 6, 7 })
stop_all()
reset_logs()
start_race()
local distShow = vote_show_for(0)
local distSeq = distShow.seq
local distX, distY, distZ = distShow.items[1], distShow.items[2], distShow.items[3]
for _, pid in ipairs({ 0, 1, 2 }) do vote(pid, distSeq, distX.model) end
for _, pid in ipairs({ 3, 4, 5 }) do vote(pid, distSeq, distY.model) end
for _, pid in ipairs({ 6, 7 }) do vote(pid, distSeq, distZ.model) end
local distReady = state_phase() == "ready"
local distRerunMark = #events
advance(20)
ke_onTick()
local distRerun = vote_show_for(0)
local distModelsOk = #(distRerun.items or {}) == 2
  and distRerun.round == 2 and distRerun.seconds == 15
  and distRerun.seq ~= distSeq
  and distRerun.items[1].model == distX.model
  and distRerun.items[2].model == distY.model
  and item_by_model(distRerun, distZ.model) == nil
  and distRerun.voted == 0 and distRerun.total == 8
report("vote_tie_3_3_2_rerun_only_leaders",
  distReady and distModelsOk,
  string.format("ready=%s phase=%s round=%s items=%d models=%s/%s z=%s",
    tostring(distReady), state_phase(), tostring(distRerun.round),
    #(distRerun.items or {}),
    tostring(distRerun.items and distRerun.items[1] and distRerun.items[1].model),
    tostring(distRerun.items and distRerun.items[2] and distRerun.items[2].model),
    tostring(distRerun.items and distRerun.items[3] and distRerun.items[3].model)))
local distSeq2 = distRerun.seq
vote(0, distSeq2, distX.model)
vote(1, distSeq2, distX.model)
vote(3, distSeq2, distY.model)
vote(4, distSeq2, distY.model)
advance(15)
ke_onTick()
local distFinalP0 = prepare_fields(0)
report("vote_round2_repeated_tie_random_leader",
  state_phase() == "countdown" and distFinalP0
    and (distFinalP0[1] == distX.model or distFinalP0[1] == distY.model)
    and distFinalP0[1] ~= distZ.model,
  string.format("phase=%s model=%s", state_phase(),
    tostring(distFinalP0 and distFinalP0[1])))
stop_all()

-- 2 players 1-1: waits to deadline and immediately picks a random leader.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local twoShow = vote_show_for(0)
local twoSeq = twoShow.seq
vote(0, twoSeq, twoShow.items[1].model)
vote(1, twoSeq, twoShow.items[2].model)
local twoWait = state_phase() == "ready" and vote_show_for(0).voted == 2
  and vote_show_for(0).total == 2
local twoMark = #events
advance(20)
ke_onTick()
local twoP0 = prepare_fields(0)
local twoRound2 = 0
for i = twoMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_vote" and tostring(ev.data):sub(1, 5) == "show|"
    and tostring(ev.data):find("|2|2|", 1, true) then twoRound2 = twoRound2 + 1 end
end
report("vote_two_players_1_1_random_immediately",
  twoWait and state_phase() == "countdown" and twoP0
    and (twoP0[1] == twoShow.items[1].model or twoP0[1] == twoShow.items[2].model)
    and twoRound2 == 0,
  string.format("wait=%s phase=%s model=%s round2Shows=%d",
    tostring(twoWait), state_phase(), tostring(twoP0 and twoP0[1]), twoRound2))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 6. Single participant: own vote picks the car; AFK timeout picks a random
--    card from the current list.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0 })
stop_all()
reset_logs()
start_race()
local soloShow = vote_show_for(0)
local soloPick = soloShow.items[2]
local soloOk = vote(0, soloShow.seq, soloPick.model) == true
  and state_phase() == "countdown"
local soloPrep = prepare_fields(0)
report("vote_single_participant_vote_wins",
  soloShow.kind == "show" and #soloShow.items == 3
    and soloShow.total == 1 and soloShow.voted == 0
    and soloOk and soloPrep and soloPrep[1] == soloPick.model
    and soloPrep[2] == soloPick.config and soloPrep[4] == soloPick.name
    and hide_count(0) >= 1 and event_count("ke_roulette") > 0,
  string.format("items=%d total=%s ok=%s model=%s/%s",
    #(soloShow.items or {}), tostring(soloShow.total), tostring(soloOk),
    tostring(soloPrep and soloPrep[1]), tostring(soloPrep and soloPrep[2])))
stop_all()

write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0 })
reset_logs()
start_race()
local afkShow = vote_show_for(0)
advance(20)
ke_onTick()
local afkPrep = prepare_fields(0)
local afkItem = afkPrep and item_by_model(afkShow, afkPrep[1])
report("vote_single_participant_afk_random_card",
  state_phase() == "countdown" and afkItem ~= nil
    and afkPrep[2] == afkItem.config,
  string.format("phase=%s model=%s inList=%s cfg=%s",
    state_phase(), tostring(afkPrep and afkPrep[1]), tostring(afkItem ~= nil),
    tostring(afkPrep and afkPrep[2])))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 7. Disconnect: voter/non-voter, all remaining voted, one left voted/not,
--    tie after disconnect waits, everyone left cancels.
-- ---------------------------------------------------------------------------
-- Voter leaves: vote removed, total/voted recalculated.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local d1Show = vote_show_for(0)
local d1Seq = d1Show.seq
local d1X, d1Y = d1Show.items[1], d1Show.items[2]
vote(0, d1Seq, d1X.model)
vote(1, d1Seq, d1Y.model)
local d1Mark = #events
players[0] = nil
ke_onPlayerDisconnect(0)
local d1After1 = vote_show_for(1)
local d1After2 = vote_show_for(2)
report("disconnect_voter_updates_total_and_removes_vote",
  state_phase() == "ready" and not has_participant(0)
    and participant_count() == 2
    and d1After1.kind == "show" and d1After1.voted == 1 and d1After1.total == 2
    and d1After1.myVote == d1Y.model and d1After2.myVote == "-"
    and d1After1.countsMap[1] == nil and d1After1.countsMap[2] == 1
    and d1After2.countsMap[2] == 1
    and event_count("ke_prepare") == 0,
  string.format("phase=%s count=%d voted=%s/%s counts=%s",
    state_phase(), participant_count(), tostring(d1After1.voted),
    tostring(d1After1.total), d1After1.counts))
stop_all()

-- Non-voter leaves and all remaining voted for the same unique leader -> award.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local d2Show = vote_show_for(0)
local d2Seq = d2Show.seq
local d2X = d2Show.items[1]
vote(0, d2Seq, d2X.model)
vote(1, d2Seq, d2X.model)
local d2Before = state_phase()
local d2Mark = #events
players[2] = nil
ke_onPlayerDisconnect(2)
local d2P0 = prepare_fields(0)
local d2P1 = prepare_fields(1)
report("disconnect_non_voter_all_voted_unique_awards",
  d2Before == "ready" and state_phase() == "countdown"
    and participant_count() == 2 and d2P0 and d2P1
    and d2P0[1] == d2X.model and d2P1[1] == d2X.model
    and d2P0[2] == d2X.config
    and hide_count(0, d2Mark) >= 1 and hide_count(1, d2Mark) >= 1
    and event_count("ke_prepare", 2) == 0,
  string.format("before=%s phase=%s p0=%s p1=%s",
    d2Before, state_phase(), tostring(d2P0 and d2P0[1]),
    tostring(d2P1 and d2P1[1])))
stop_all()

-- One participant left and already voted -> award.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local d3Show = vote_show_for(0)
local d3Seq = d3Show.seq
local d3X = d3Show.items[2]
vote(0, d3Seq, d3X.model)
local d3Mark = #events
players[1] = nil
ke_onPlayerDisconnect(1)
local d3P0 = prepare_fields(0)
report("disconnect_leaves_one_voted_awards",
  state_phase() == "countdown" and d3P0 and d3P0[1] == d3X.model
    and d3P0[2] == d3X.config and hide_count(0, d3Mark) >= 1
    and event_count("ke_prepare", 1) == 0,
  string.format("phase=%s model=%s hide=%d",
    state_phase(), tostring(d3P0 and d3P0[1]), hide_count(0, d3Mark)))
stop_all()

-- One participant left and not voted -> wait deadline then random card.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local d4Show = vote_show_for(0)
advance(5)
players[1] = nil
ke_onPlayerDisconnect(1)
local d4WaitShow = vote_show_for(0)
local d4Wait = state_phase() == "ready" and d4WaitShow.voted == 0
  and d4WaitShow.total == 1
advance(15)
ke_onTick()
local d4P0 = prepare_fields(0)
local d4Item = d4P0 and item_by_model(d4Show, d4P0[1])
report("disconnect_leaves_one_not_voted_waits_deadline",
  d4Wait and state_phase() == "countdown" and d4Item ~= nil
    and d4P0[2] == d4Item.config,
  string.format("wait=%s phase=%s model=%s inList=%s",
    tostring(d4Wait), state_phase(), tostring(d4P0 and d4P0[1]),
    tostring(d4Item ~= nil)))
stop_all()

-- All remaining voted tie after a disconnect -> waits for deadline, no award.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1, 2, 3 })
stop_all()
reset_logs()
start_race()
local d5Show = vote_show_for(0)
local d5Seq = d5Show.seq
vote(0, d5Seq, d5Show.items[1].model)
vote(1, d5Seq, d5Show.items[2].model)
vote(2, d5Seq, d5Show.items[3].model)
advance(3)
players[3] = nil
ke_onPlayerDisconnect(3)
local d5After = vote_show_for(0)
local d5Wait = state_phase() == "ready" and d5After.voted == 3
  and d5After.total == 3 and d5After.countsMap[1] == 1
  and d5After.countsMap[2] == 1 and d5After.countsMap[3] == 1
advance(17)
ke_onTick()
local d5Rerun = vote_show_for(0)
report("disconnect_all_voted_tie_waits_then_rerun",
  d5Wait and state_phase() == "ready" and d5Rerun.round == 2
    and d5Rerun.seconds == 15 and #(d5Rerun.items or {}) == 3,
  string.format("wait=%s phase=%s round=%s items=%d",
    tostring(d5Wait), state_phase(), tostring(d5Rerun.round),
    #(d5Rerun.items or {})))
stop_all()

-- Everyone leaves during the vote -> cancelPendingReady.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
players[0] = nil
ke_onPlayerDisconnect(0)
local dAllMid = state_phase()
players[1] = nil
ke_onPlayerDisconnect(1)
report("disconnect_all_cancels_vote",
  dAllMid == "ready" and state_phase() == "idle"
    and participant_count() == 0 and event_count("ke_prepare") == 0,
  string.format("mid=%s phase=%s count=%d prep=%d",
    dAllMid, state_phase(), participant_count(), event_count("ke_prepare")))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 8. Ready-check integration and guards (ke_onReady / finishReadyTimeout).
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote", ready_check_enabled = true })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local rvRaceId = state_text():match('"race_id":"([^"]*)"') or ""
local rvDefer = state_phase() == "ready" and #show_events() == 0
  and event_count("ke_ready_check") >= 1
ke_onReady(0, rvRaceId .. "|1")
local rvPartial = state_phase() == "ready" and #show_events() == 0
advance(25)
ke_onReady(1, rvRaceId .. "|1")
local rvShow = vote_show_for(0)
local rvStarted = state_phase() == "ready" and rvShow.kind == "show"
  and rvShow.round == 1 and #show_events(0) == 1 and event_count("ke_prepare") == 0
report("ready_check_defers_vote_then_starts",
  rvDefer and rvPartial and rvStarted,
  string.format("defer=%s partial=%s started=%s phase=%s shows=%d",
    tostring(rvDefer), tostring(rvPartial), tostring(rvStarted),
    state_phase(), #show_events(0)))

-- Guards: ke_onReady and finishReadyTimeout must ignore an active vote.
local rvGuardMark = #events
ke_onReady(0, rvRaceId .. "|1")
local rvAfterReadyCall = state_phase() == "ready"
  and event_count("ke_car_vote", nil, nil, rvGuardMark) == 0
  and event_count("ke_prepare", nil, nil, rvGuardMark) == 0
advance(6) -- now past the old ready-check deadline (T+30), before vote deadline (T+45)
ke_onTick()
local rvAfterTimeout = state_phase() == "ready"
  and event_count("ke_car_vote", nil, nil, rvGuardMark) == 0
  and event_count("ke_prepare", nil, nil, rvGuardMark) == 0
  and not sent_contains("Время готовности истекло")
report("vote_guards_ke_onReady_and_finishReadyTimeout",
  rvAfterReadyCall and rvAfterTimeout,
  string.format("readyGuard=%s timeoutGuard=%s phase=%s voteEvents=%d prep=%d",
    tostring(rvAfterReadyCall), tostring(rvAfterTimeout), state_phase(),
    event_count("ke_car_vote", nil, nil, rvGuardMark),
    event_count("ke_prepare", nil, nil, rvGuardMark)))

local rvSeq = rvShow.seq
vote(0, rvSeq, rvShow.items[1].model)
vote(1, rvSeq, rvShow.items[1].model)
local rvP0 = prepare_fields(0)
report("ready_check_vote_finishes_to_countdown",
  state_phase() == "countdown" and rvP0
    and rvP0[1] == rvShow.items[1].model and all_prepare_26({ 0, 1 }),
  string.format("phase=%s model=%s", state_phase(),
    tostring(rvP0 and rvP0[1])))
stop_all()

-- Ready timeout drops the unready player and opens the vote with the rest.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote", ready_check_enabled = true })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local rvToRaceId = state_text():match('"race_id":"([^"]*)"') or ""
ke_onReady(0, rvToRaceId .. "|1")
ke_onReady(1, rvToRaceId .. "|1")
run_ticks(31)
local rvToShow = vote_show_for(0)
local rvToPids = {}
for _, ev in ipairs(show_events()) do rvToPids[ev.pid] = true end
report("ready_timeout_drops_unready_and_opens_vote",
  state_phase() == "ready" and rvToShow.kind == "show"
    and rvToShow.total == 2 and #rvToPids > 0
    and rvToPids[0] and rvToPids[1] and not rvToPids[2]
    and participant_count() == 2 and event_count("ke_prepare") == 0,
  string.format("phase=%s total=%s pids=%s/%s/%s count=%d",
    state_phase(), tostring(rvToShow.total), tostring(rvToPids[0]),
    tostring(rvToPids[1]), tostring(rvToPids[2]), participant_count()))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 9. Cancel/cleanup: stop, format change, map change, new start, /roll, duel.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local stopMark = #events
send_cmd("STOP_RACE")
report("stop_hides_vote",
  state_phase() == "idle" and hide_count(0, stopMark) >= 1
    and hide_count(1, stopMark) >= 1 and event_count("ke_prepare") == 0,
  string.format("phase=%s hide=%d/%d prep=%d", state_phase(),
    hide_count(0, stopMark), hide_count(1, stopMark), event_count("ke_prepare")))
stop_all()

reset_logs()
start_race()
local fmtMark = #events
send_cmd("SET_RACE_FORMAT|sprint")
local fmtSeq = vote_show_for(0).seq
local fmtStale = vote(0, fmtSeq, "m1")
report("format_change_cancels_vote",
  state_phase() == "idle" and hide_count(0, fmtMark) >= 1
    and hide_count(1, fmtMark) >= 1 and fmtStale == false
    and event_count("ke_prepare") == 0,
  string.format("phase=%s hide=%d/%d stale=%s prep=%d", state_phase(),
    hide_count(0, fmtMark), hide_count(1, fmtMark), tostring(fmtStale),
    event_count("ke_prepare")))
stop_all()

-- New /race during a vote hides the old vote and opens a new one with a new seq.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local oldSeq = vote_show_for(0).seq
local newMark = #events
start_race()
local newShow = vote_show_for(0)
local newShows = 0
for i = newMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_vote" and tostring(ev.data):sub(1, 5) == "show|" then
    newShows = newShows + 1
  end
end
local oldIgnored = vote(0, oldSeq, "m1") == false and state_phase() == "ready"
report("new_start_hides_old_vote_and_new_seq",
  state_phase() == "ready" and newShow.kind == "show"
    and newShow.seq ~= oldSeq and newShows == 2
    and hide_count(0, newMark) >= 1 and hide_count(1, newMark) >= 1
    and oldIgnored and event_count("ke_prepare") == 0,
  string.format("phase=%s old=%s new=%s shows=%d hide=%d/%d oldIgnored=%s",
    state_phase(), tostring(oldSeq), tostring(newShow.seq), newShows,
    hide_count(0, newMark), hide_count(1, newMark), tostring(oldIgnored)))
stop_all()

-- /roll cancels the active vote and keeps the shared random car path.
reset_logs()
start_race()
local rollMark = #events
ke_onChatMessage(0, players[0] or "Player0", "/roll")
local rollPrep = split_pipe(last_event_data("ke_prepare", -1, rollMark))
local rollShowAfter = 0
for i = rollMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_vote" and tostring(ev.data):sub(1, 5) == "show|" then
    rollShowAfter = rollShowAfter + 1
  end
end
report("roll_hides_vote_and_rolls",
  hide_count(0, rollMark) >= 1 and hide_count(1, rollMark) >= 1
    and rollShowAfter == 0 and #rollPrep == 26 and rollPrep[1] ~= ""
    and state_mode() == "roll",
  string.format("hide=%d/%d shows=%d prepFields=%d mode=%s model=%s",
    hide_count(0, rollMark), hide_count(1, rollMark), rollShowAfter,
    #rollPrep, state_mode(), tostring(rollPrep[1])))
stop_all()

-- Duel accepted during an active vote cancels the vote with hide.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local duelMark = #events
KE.duelInvites[1] = { from_pid = 0, from_name = "Player0", expires_at = fake_now + 30 }
ke_onChatMessage(1, players[1] or "Player1", "/accept")
report("duel_cancels_vote_with_hide",
  hide_count(0, duelMark) >= 1 and hide_count(1, duelMark) >= 1
    and event_count("ke_prepare") == 0
    and state_text():find('"duel_active":true', 1, true) ~= nil,
  string.format("hide=%d/%d prep=%d duel=%s",
    hide_count(0, duelMark), hide_count(1, duelMark),
    event_count("ke_prepare"),
    tostring(state_text():find('"duel_active":true', 1, true) ~= nil)))
stop_all()

-- Duel in vote mode from idle never shows a vote and keeps the shared car.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
ke_onChatMessage(0, players[0] or "Player0", "/duel Player1")
ke_onChatMessage(1, players[1] or "Player1", "/accept")
reset_logs()
ke_onDuelFinish(0, "10.00|20.00|0.00|10.00|422.34|0.00|0.000|1.000|402.3")
local duelP0 = prepare_fields(0)
local duelP1 = prepare_fields(1)
report("duel_vote_mode_no_vote_shared_car",
  #show_events() == 0 and event_count("ke_roulette") == 0
    and duelP0 and duelP1 and #duelP0 == 26 and #duelP1 == 26
    and duelP0[1] == duelP1[1] and duelP0[2] == duelP1[2]
    and state_text():find('"duel_active":true', 1, true) ~= nil,
  string.format("shows=%d roulette=%d p0=%s p1=%s",
    #show_events(), event_count("ke_roulette"),
    tostring(duelP0 and duelP0[1]), tostring(duelP1 and duelP1[1])))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 10. Late join during countdown gets the vote winner with the shared path.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local lateShow = vote_show_for(0)
local lateWin = lateShow.items[3]
vote(0, lateShow.seq, lateWin.model)
vote(1, lateShow.seq, lateWin.model)
local latePrep0 = prepare_fields(0)
local lateMark = #events
players[2] = "Player2"
vehicles[2] = { pos = { x = 60, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
ke_onPlayerJoin(2)
local lateParts = prepare_fields(2, lateMark)
local lateRoulette = 0
for i = lateMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_roulette" and ev.pid == 2 then lateRoulette = lateRoulette + 1 end
end
local lateVoteShows2 = 0
for i = lateMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_vote" and ev.pid == 2 then lateVoteShows2 = lateVoteShows2 + 1 end
end
report("late_join_vote_winner_shared_prepare",
  state_phase() == "countdown" and has_participant(2)
    and lateParts and #lateParts == 26
    and lateParts[1] == lateWin.model and lateParts[2] == lateWin.config
    and lateParts[4] == lateWin.name and lateParts[3] == latePrep0[3]
    and lateRoulette >= 1 and lateVoteShows2 == 0,
  string.format("phase=%s model=%s/%s seed=%s/%s roulette=%d voteShows=%d",
    state_phase(), tostring(lateParts and lateParts[1]),
    tostring(lateParts and lateParts[2]), tostring(lateParts and lateParts[3]),
    tostring(latePrep0 and latePrep0[3]), lateRoulette, lateVoteShows2))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 11. heat_final: heat votes, final keeps the winner without a vote; single
--     heat_final votes too.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote", format = "heat_final" })
set_world({ 0, 1, 2, 3 })
stop_all()
reset_logs()
start_race()
local hfShow = vote_show_for(0)
local hfWin = hfShow.items[2]
local hfSeq = hfShow.seq
for pid = 0, 3 do vote(pid, hfSeq, hfWin.model) end
local hfHeatOk = state_phase() == "countdown"
  and prepare_fields(0) and prepare_fields(0)[1] == hfWin.model
  and all_prepare_26({ 0, 1, 2, 3 })
local hfHeatStarted = to_racing(20)
local hfHeatStartLog = last_log_event("race_start") or ""
arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
local hfInter = state_phase() == "intermission"
local hfFinalMark = #events
advance(10)
ke_onTick()
local hfFinalP0 = prepare_fields(0, hfFinalMark)
local hfFinalP1 = prepare_fields(1, hfFinalMark)
local hfFinalStart = last_log_event("race_start") or ""
local hfFinalVoteShows = 0
for i = hfFinalMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_vote" then hfFinalVoteShows = hfFinalVoteShows + 1 end
end
report("heat_final_heat_votes_final_keeps_winner",
  hfHeatOk and hfHeatStarted and hfInter and state_phase() == "countdown"
    and hfHeatStartLog:find('"stage":"heat"', 1, true) ~= nil
    and hfHeatStartLog:find('"car":"' .. hfWin.name .. '"', 1, true) ~= nil
    and hfFinalP0 and hfFinalP1 and #hfFinalP0 == 26 and #hfFinalP1 == 26
    and hfFinalP0[1] == hfWin.model and hfFinalP1[1] == hfWin.model
    and hfFinalP0[2] == hfWin.config and hfFinalP1[2] == hfWin.config
    and hfFinalP0[3] == hfFinalP1[3]
    and hfFinalVoteShows == 0
    and hfFinalStart:find('"stage":"final"', 1, true) ~= nil
    and hfFinalStart:find('"car":"' .. hfWin.name .. '"', 1, true) ~= nil,
  string.format("heat=%s racing=%s inter=%s phase=%s finalShows=%d p0=%s p1=%s",
    tostring(hfHeatOk), tostring(hfHeatStarted), tostring(hfInter),
    state_phase(), hfFinalVoteShows, tostring(hfFinalP0 and hfFinalP0[1]),
    tostring(hfFinalP1 and hfFinalP1[1])))
stop_all()

write_pool(ten_pool())
write_settings({ car_pick_mode = "vote", format = "heat_final" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local singleShow = vote_show_for(0)
local singleWin = singleShow.items[1]
vote(0, singleShow.seq, singleWin.model)
vote(1, singleShow.seq, singleWin.model)
local singleVoteOk = state_phase() == "countdown"
to_racing(20)
local singleStartLog = last_log_event("race_start") or ""
local singleP0 = prepare_fields(0)
local singleP1 = prepare_fields(1)
report("heat_final_single_votes",
  singleShow.kind == "show" and singleVoteOk
    and singleP0 and singleP1 and #singleP0 == 26 and #singleP1 == 26
    and singleP0[1] == singleWin.model and singleP1[1] == singleWin.model
    and singleStartLog:find('"stage":"single"', 1, true) ~= nil
    and singleStartLog:find('"car":"' .. singleWin.name .. '"', 1, true) ~= nil,
  string.format("phase=%s stageSingle=%s car=%s",
    state_phase(),
    tostring(singleStartLog:find('"stage":"single"', 1, true) ~= nil),
    tostring(singleP0 and singleP0[1])))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 12. Retry (route and rally) preserves the vote winner and does not vote
--     again.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local rtShow = vote_show_for(0)
local rtWin = rtShow.items[1]
vote(0, rtShow.seq, rtWin.model)
vote(1, rtShow.seq, rtWin.model)
local rtWinPrep = prepare_fields(0)
local rtWinModel, rtWinCfg, rtWinSeed = rtWinPrep[1], rtWinPrep[2], rtWinPrep[3]
local rtMark = #events
ke_onSprintUnavailable(0, "100|400")
local rtPick = last_event("ke_pick_random_finish")
local rtPickOk = rtPick ~= nil
if rtPick then
  ke_onSendPos(rtPick.pid, "10.00|20.00|30.00|Route Retry Finish")
end
local rtP0 = prepare_fields(0, rtMark)
local rtP1 = prepare_fields(1, rtMark)
local rtVoteShows = 0
for i = rtMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_vote" and tostring(ev.data):sub(1, 5) == "show|" then
    rtVoteShows = rtVoteShows + 1
  end
end
report("route_retry_preserves_winner_no_vote",
  rtPickOk and state_phase() == "countdown"
    and rtP0 and rtP1 and #rtP0 == 26 and #rtP1 == 26
    and rtP0[1] == rtWinModel and rtP0[2] == rtWinCfg and rtP0[3] == rtWinSeed
    and rtP1[1] == rtWinModel and rtP1[2] == rtWinCfg and rtP1[3] == rtWinSeed
    and rtVoteShows == 0,
  string.format("pick=%s phase=%s model=%s/%s/%s cfg=%s/%s seed=%s/%s voteShows=%d",
    tostring(rtPickOk), state_phase(), tostring(rtP0 and rtP0[1]),
    tostring(rtP0 and rtP0[2]), tostring(rtP0 and rtP0[3]),
    tostring(rtWinModel), tostring(rtWinCfg), tostring(rtWinSeed),
    tostring(rtP0 and rtP0[3]), rtVoteShows))
stop_all()

-- Rally retry: vote on gravel cards, reject in countdown, get a new finish,
-- keep the winner and skip the vote.
write_pool("a|Alpha|base\nb|Bravo|rally_gravel\nb2|Bravo Two|rally_gravel\n"
  .. "c|Charlie|rally_asphalt\nc2|Charlie Two|rally_asphalt\n")
write_settings({ car_pick_mode = "vote", format = "rally" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local rallyPick = last_event("ke_pick_random_finish")
local rallySurf = "gravel"
if rallyPick and tostring(rallyPick.data or ""):find("asphalt", 1, true) then
  rallySurf = "asphalt"
end
if rallyPick then
  ke_onSendPos(rallyPick.pid, "10.00|20.00|30.00|Rally Finish|" .. rallySurf)
end
local rallyShow = vote_show_for(0)
local rallyWin = rallyShow.items[1]
local rallyVoteOk = rallyShow.kind == "show" and #(rallyShow.items or {}) == 2
vote(0, rallyShow.seq, rallyWin.model)
vote(1, rallyShow.seq, rallyWin.model)
local rallyPrep = prepare_fields(0)
local rallyWinModel, rallyWinCfg, rallyWinSeed = rallyPrep[1], rallyPrep[2], rallyPrep[3]
local rallyMark = #events
ke_onRallyUnavailable(0, "length 100")
local rallyPick2 = last_event("ke_pick_random_finish")
local rallyPick2Ok = rallyPick2 ~= nil
if rallyPick2 then
  local surf2 = tostring(rallyWinCfg):find("asphalt", 1, true) and "asphalt" or "gravel"
  ke_onSendPos(rallyPick2.pid, "11.00|21.00|31.00|Rally Retry Finish|" .. surf2)
end
local rallyP0 = prepare_fields(0, rallyMark)
local rallyP1 = prepare_fields(1, rallyMark)
local rallyVoteShows = 0
for i = rallyMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_vote" and tostring(ev.data):sub(1, 5) == "show|" then
    rallyVoteShows = rallyVoteShows + 1
  end
end
report("rally_retry_preserves_winner_no_vote",
  rallyVoteOk and rallyPick2Ok and state_phase() == "countdown"
    and rallyP0 and rallyP1 and #rallyP0 == 26 and #rallyP1 == 26
    and rallyP0[1] == rallyWinModel and rallyP0[2] == rallyWinCfg
    and rallyP0[3] == rallyWinSeed and rallyP1[1] == rallyWinModel
    and rallyP1[2] == rallyWinCfg and rallyP1[3] == rallyWinSeed
    and rallyVoteShows == 0,
  string.format("voteOk=%s pick2=%s phase=%s model=%s/%s/%s cfg=%s seed=%s/%s voteShows=%d",
    tostring(rallyVoteOk), tostring(rallyPick2Ok), state_phase(),
    tostring(rallyP0 and rallyP0[1]), tostring(rallyP0 and rallyP0[2]),
    tostring(rallyP0 and rallyP0[3]), tostring(rallyWinCfg),
    tostring(rallyWinSeed), tostring(rallyP0 and rallyP0[3]), rallyVoteShows))
stop_all()

-- A fresh launch that falls back to a library track is not a retry: it must
-- use the current car_pick_mode and select a new car/vote instead of reusing
-- the previous race's winner with the frozen mode.
local function fakeRallySelection(surface)
  return {
    record = { id = 777, format = "rally", surface = surface or "gravel",
      enabled = true, name = "Fake Library Rally" },
    parsed = {
      id = 777, format = "rally", surface = surface or "gravel",
      name = "Fake Library Rally", length = 1500, radius = 15,
      start = { x = 0, y = 0, z = 0 },
      finish = { x = 0, y = 100, z = 0 },
      route = {
        { x = 0, y = 0, z = 0 }, { x = 0, y = 50, z = 0 },
        { x = 0, y = 100, z = 0 },
      },
    },
  }
end
local savedSelectForRace = KE_TRACK.selectForRace
KE_TRACK.selectForRace = function(format, surface, force)
  if force == true and format == "rally" then
    return fakeRallySelection(surface or "gravel")
  end
  return nil
end

local function freshRallyLibraryFallback()
  ke_onChatMessage(0, players[0] or "Player0", "/race")
  local pick = last_event("ke_pick_random_finish")
  if pick then
    local data = tostring(pick.data or "")
    local surface = data:find("asphalt", 1, true) and "asphalt" or "gravel"
    ke_onSendPos(pick.pid, "10.00|20.00|30.00|Fresh Rally Finish|" .. surface)
  end
  local startPick = last_event("ke_pick_random_start")
  if startPick then ke_onSendStart(startPick.pid, "NONE") end
  return startPick ~= nil
end

local function voteShowsFrom(from)
  local n = 0
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == "ke_car_vote" and tostring(ev.data or ""):sub(1, 5) == "show|" then
      n = n + 1
    end
  end
  return n
end

local rallyPoolA = "alpha|Alpha Rally|rally_gravel|100|1000|RWD|auto|150|10|200|NA|p1\n"
  .. "bravo|Bravo Rally|rally_gravel|110|1100|RWD|auto|160|9|210|NA|p2\n"
  .. "charlie|Charlie Rally|rally_gravel|120|1200|RWD|auto|170|8|220|NA|p3\n"
local rallyPoolB = "delta|Delta Rally|rally_gravel|130|1300|RWD|auto|180|7|230|NA|p4\n"
  .. "echo|Echo Rally|rally_gravel|140|1400|RWD|auto|190|6|240|NA|p5\n"
  .. "foxtrot|Foxtrot Rally|rally_gravel|150|1500|RWD|auto|200|5|250|NA|p6\n"

-- Previous vote race: charlie wins and freezes vote mode.
write_pool(rallyPoolA)
write_settings({ car_pick_mode = "vote", format = "rally" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local fbPick = last_event("ke_pick_random_finish")
if fbPick then
  local data = tostring(fbPick.data or "")
  local surface = data:find("asphalt", 1, true) and "asphalt" or "gravel"
  ke_onSendPos(fbPick.pid, "1.00|2.00|3.00|Seed Finish|" .. surface)
end
local seedShow = vote_show_for(0)
local seedWin = item_by_model(seedShow, "charlie")
local seedVoteOk = seedShow.kind == "show" and seedWin ~= nil
if seedWin then
  vote(0, seedShow.seq, seedWin.model)
  vote(1, seedShow.seq, seedWin.model)
end
local seedPrep = prepare_fields(0)
local seedModel = seedPrep and seedPrep[1]
local seedCountdown = state_phase() == "countdown"
stop_all()

-- Current mode is random and the pool changed: fresh fallback must pick from
-- the new pool via the random path, not keep charlie/vote.
write_pool(rallyPoolB)
write_settings_with_random_start({ car_pick_mode = "random", format = "rally" })
reset_logs()
local randomMark = #events
local randomFallbackOk = freshRallyLibraryFallback()
local randomPrep = prepare_fields(0)
local randomModel = randomPrep and randomPrep[1]
local randomPoolOk = randomModel == "delta" or randomModel == "echo"
  or randomModel == "foxtrot"
report("fresh_rally_library_fallback_uses_current_random_mode",
  seedVoteOk and seedCountdown and seedPrep and seedModel == "charlie"
    and randomFallbackOk and state_phase() == "countdown"
    and randomPrep and #randomPrep == 26 and randomPoolOk
    and randomModel ~= seedModel and voteShowsFrom(randomMark) == 0
    and event_count("ke_roulette", nil, nil, randomMark) > 0,
  string.format("seedOk=%s seed=%s fallback=%s phase=%s model=%s poolOk=%s votes=%d",
    tostring(seedVoteOk), tostring(seedModel), tostring(randomFallbackOk),
    state_phase(), tostring(randomModel), tostring(randomPoolOk),
    voteShowsFrom(randomMark)))
stop_all()

-- Current mode is vote: fresh fallback must start a new vote and not reuse
-- the previous winner.
write_pool(rallyPoolA)
write_settings({ car_pick_mode = "vote", format = "rally" })
reset_logs()
start_race()
local fb2Pick = last_event("ke_pick_random_finish")
if fb2Pick then
  local data = tostring(fb2Pick.data or "")
  local surface = data:find("asphalt", 1, true) and "asphalt" or "gravel"
  ke_onSendPos(fb2Pick.pid, "2.00|3.00|4.00|Seed Finish 2|" .. surface)
end
local seed2Show = vote_show_for(0)
local seed2Win = item_by_model(seed2Show, "charlie")
local seed2Ok = false
if seed2Win then
  vote(0, seed2Show.seq, seed2Win.model)
  vote(1, seed2Show.seq, seed2Win.model)
  seed2Ok = state_phase() == "countdown"
end
stop_all()
write_pool(rallyPoolB)
write_settings_with_random_start({ car_pick_mode = "vote", format = "rally" })
reset_logs()
local voteMark = #events
local voteFallbackOk = freshRallyLibraryFallback()
local freshShow = vote_show_for(0, voteMark)
report("fresh_rally_library_fallback_in_vote_mode_starts_new_vote",
  seed2Ok and voteFallbackOk and state_phase() == "ready"
    and freshShow.kind == "show" and #(freshShow.items or {}) == 3
    and voteShowsFrom(voteMark) > 0
    and event_count("ke_prepare", nil, nil, voteMark) == 0,
  string.format("seed2=%s fallback=%s phase=%s vote=%s items=%d shows=%d prepares=%d",
    tostring(seed2Ok), tostring(voteFallbackOk), state_phase(),
    tostring(freshShow.kind), #(freshShow.items or {}),
    voteShowsFrom(voteMark), event_count("ke_prepare", nil, nil, voteMark)))
stop_all()
KE_TRACK.selectForRace = savedSelectForRace

end

do
-- ---------------------------------------------------------------------------
-- 13. Recovery resend in vote mode behaves like random (sends roulette).
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local recShow = vote_show_for(0)
local recWin = recShow.items[2]
vote(0, recShow.seq, recWin.model)
vote(1, recShow.seq, recWin.model)
to_racing(20)
local recMark = #events
advance(8)
ke_onTick()
local recRoulette = 0
for i = recMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_roulette" then recRoulette = recRoulette + 1 end
end
local recPrep0 = prepare_fields(0, recMark)
report("vote_recovery_resend_uses_random_path",
  state_phase() == "racing" and recRoulette >= 1
    and recPrep0 and #recPrep0 == 26 and recPrep0[1] == recWin.model,
  string.format("phase=%s roulette=%d model=%s fields=%d",
    state_phase(), recRoulette, tostring(recPrep0 and recPrep0[1]),
    recPrep0 and #recPrep0 or 0))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 15. A1 guards: forged built-in events via TriggerServerEvent (two args:
--     pid + data) are ignored; real built-in events and console commands work.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local gShow = vote_show_for(0)
local gSeq = gShow.seq
local gModel = gShow.items[1].model
local gTextBefore = state_text()
local gLogBefore = events_text()
local gFakeDisc = ke_onPlayerDisconnect(0, "forged")
local gFakeJoin = ke_onPlayerJoin(0, "forged")
local gFakeJoinOffline = ke_onPlayerJoin(99)
report("fake_disconnect_and_join_ignored",
  gFakeDisc == nil and gFakeJoin == nil and gFakeJoinOffline == nil
    and state_phase() == "ready" and participant_count() == 2
    and has_participant(0) and has_participant(1)
    and state_text() == gTextBefore and events_text() == gLogBefore,
  string.format("phase=%s count=%d p0=%s stateSame=%s logSame=%s",
    state_phase(), participant_count(), tostring(has_participant(0)),
    tostring(state_text() == gTextBefore), tostring(events_text() == gLogBefore)))

local gFakeConsole1 = ke_onConsoleInput(0)
local gFakeConsole2 = ke_onConsoleInput(0, "ke-stop")
local gFakeChat1 = ke_onChatMessage(0, "/stoprace")
local gFakeChat2 = ke_onChatMessage(0, "/roll", nil)
local gFakeAuth = ke_onPlayerAuth(0, "forged")
report("fake_console_chat_and_auth_ignored",
  gFakeConsole1 == nil and gFakeConsole2 == nil
    and gFakeChat1 == 0 and gFakeChat2 == 0 and gFakeAuth == 0
    and state_phase() == "ready" and participant_count() == 2
    and state_text() == gTextBefore and events_text() == gLogBefore,
  string.format("console=%s/%s chat=%s/%s auth=%s phase=%s stateSame=%s",
    tostring(gFakeConsole1), tostring(gFakeConsole2),
    tostring(gFakeChat1), tostring(gFakeChat2), tostring(gFakeAuth),
    state_phase(), tostring(state_text() == gTextBefore)))

-- Real joining a new pid still logs player_join and works with one argument.
players[2] = "Player2"
local gJoinMark = events_text()
ke_onPlayerJoin(2)
report("real_player_join_still_works",
  events_text() ~= gJoinMark
    and events_text():find('"type":"player_join"', 1, true) ~= nil
    and state_phase() == "ready" and not has_participant(2),
  string.format("logGrew=%s p2=%s", tostring(events_text() ~= gJoinMark),
    tostring(has_participant(2))))
players[2] = nil

-- Real console input still starts a race after the forged call was ignored.
stop_all()
reset_logs()
local gStartRes = ke_onConsoleInput("ke-start")
report("real_console_input_still_works",
  gStartRes == 1 and state_phase() == "ready"
    and vote_show_for(0).kind == "show" and event_count("ke_stop") == 0,
  string.format("res=%s phase=%s vote=%s", tostring(gStartRes),
    state_phase(), tostring(vote_show_for(0).kind)))
stop_all()

-- Real vote vote still succeeds after all the forged calls.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local g2Show = vote_show_for(0)
local g2Ok = vote(0, g2Show.seq, g2Show.items[1].model) == true
  and vote(1, g2Show.seq, g2Show.items[1].model) == true
  and state_phase() == "countdown"
  and prepare_fields(0)[1] == g2Show.items[1].model
report("vote_still_works_after_forged_events",
  g2Ok and participant_count() == 2,
  string.format("ok=%s phase=%s", tostring(g2Ok), state_phase()))
stop_all()

-- Forged disconnect does not end a duel; the real one still does.
write_pool(ten_pool())
write_settings({ car_pick_mode = "random" })
set_world({ 0, 1 })
stop_all()
reset_logs()
KE.duelInvites[1] = { from_pid = 0, from_name = "Player0", expires_at = fake_now + 30 }
ke_onChatMessage(1, players[1] or "Player1", "/accept")
local gDuelBefore = state_text()
local gDuelLog = events_text()
ke_onPlayerDisconnect(0, "forged")
local gDuelStill = state_text():find('"duel_active":true', 1, true) ~= nil
  and players[0] ~= nil and events_text() == gDuelLog
players[0] = nil
ke_onPlayerDisconnect(0)
local gDuelEnded = state_text():find('"duel_active":false', 1, true) ~= nil
  and events_text() ~= gDuelLog
report("fake_disconnect_duel_ignored_real_works",
  gDuelStill and gDuelEnded,
  string.format("still=%s ended=%s", tostring(gDuelStill), tostring(gDuelEnded)))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 16. A2 frozen car_pick_mode: switching during vote/ready-check/retry does
--     not break the active race; the next launch uses the new mode.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local fzShow = vote_show_for(0)
local fzWin = fzShow.items[2]
local fzVoteOk = vote(0, fzShow.seq, fzWin.model) == true
send_cmd("SET_CAR_PICK_MODE|player")
local fzModeNow = state_pick_mode()
local fzStillVote = state_phase() == "ready"
  and vote_show_for(0).kind == "show"
local fzSel = fzVoteOk and vote(1, fzShow.seq, fzWin.model) == true
local fzP0 = prepare_fields(0)
local fzP1 = prepare_fields(1)
report("mode_switch_during_vote_keeps_winner_shared",
  fzModeNow == "player" and fzStillVote and fzSel
    and state_phase() == "countdown"
    and fzP0 and fzP1 and #fzP0 == 26 and #fzP1 == 26
    and fzP0[1] == fzWin.model and fzP1[1] == fzWin.model
    and fzP0[2] == fzWin.config and fzP1[2] == fzWin.config
    and fzP0[3] == fzP1[3]
    and event_count("ke_roulette") > 0 and #pick_shows() == 0,
  string.format("mode=%s stillVote=%s sel=%s phase=%s p0=%s p1=%s roulette=%d pickerShows=%d",
    fzModeNow, tostring(fzStillVote), tostring(fzSel), state_phase(),
    tostring(fzP0 and fzP0[1]), tostring(fzP1 and fzP1[1]),
    event_count("ke_roulette"), #pick_shows()))
stop_all()

reset_logs()
start_race()
local fzNextShows = pick_shows()
local fzNextPick = #fzNextShows >= 2 and #show_events() == 0
  and state_phase() == "ready" and state_pick_mode() == "player"
report("mode_switch_during_vote_applies_next_launch",
  fzNextPick,
  string.format("phase=%s mode=%s pickerShows=%d voteShows=%d",
    state_phase(), state_pick_mode(), #fzNextShows, #show_events()))
stop_all()

-- Ready-check launch frozen in random mode ignores a switch to vote.
write_pool(ten_pool())
write_settings({ car_pick_mode = "random", ready_check_enabled = true })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local fzRaceId = state_text():match('"race_id":"([^"]*)"') or ""
local fzReadyStart = state_phase() == "ready" and #show_events() == 0
send_cmd("SET_CAR_PICK_MODE|vote")
local fzReadyMode = state_pick_mode()
ke_onReady(0, fzRaceId .. "|1")
ke_onReady(1, fzRaceId .. "|1")
report("mode_switch_during_ready_check_keeps_pending_mode",
  fzReadyStart and fzReadyMode == "vote" and state_phase() == "countdown"
    and #show_events() == 0 and event_count("ke_roulette") > 0
    and all_prepare_26({ 0, 1 }),
  string.format("readyStart=%s mode=%s phase=%s voteShows=%d roulette=%d",
    tostring(fzReadyStart), fzReadyMode, state_phase(), #show_events(),
    event_count("ke_roulette")))
stop_all()

-- Retry in vote mode keeps the winner and skips the vote even after a switch
-- to random during countdown.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local fzrShow = vote_show_for(0)
local fzrWin = fzrShow.items[1]
vote(0, fzrShow.seq, fzrWin.model)
vote(1, fzrShow.seq, fzrWin.model)
local fzrPrep = prepare_fields(0)
local fzrModel, fzrCfg, fzrSeed = fzrPrep[1], fzrPrep[2], fzrPrep[3]
send_cmd("SET_CAR_PICK_MODE|random")
local fzrMark = #events
ke_onSprintUnavailable(0, "100|400")
local fzrPick = last_event("ke_pick_random_finish")
local fzrPickOk = fzrPick ~= nil
if fzrPick then
  ke_onSendPos(fzrPick.pid, "10.00|20.00|30.00|Mode Switch Retry Finish")
end
local fzrP0 = prepare_fields(0, fzrMark)
local fzrP1 = prepare_fields(1, fzrMark)
local fzrVoteShows = 0
for i = fzrMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_vote" and tostring(ev.data):sub(1, 5) == "show|" then
    fzrVoteShows = fzrVoteShows + 1
  end
end
report("retry_after_mode_switch_preserves_vote_winner",
  fzrPickOk and state_phase() == "countdown" and state_pick_mode() == "random"
    and fzrP0 and fzrP1 and #fzrP0 == 26 and #fzrP1 == 26
    and fzrP0[1] == fzrModel and fzrP0[2] == fzrCfg and fzrP0[3] == fzrSeed
    and fzrP1[1] == fzrModel and fzrP1[2] == fzrCfg and fzrP1[3] == fzrSeed
    and fzrVoteShows == 0 and #pick_shows() == 0,
  string.format("pick=%s phase=%s mode=%s p0=%s/%s seed=%s/%s voteShows=%d",
    tostring(fzrPickOk), state_phase(), state_pick_mode(),
    tostring(fzrP0 and fzrP0[1]), tostring(fzrP0 and fzrP0[2]),
    tostring(fzrP0 and fzrP0[3]), tostring(fzrSeed), fzrVoteShows))
stop_all()

-- clearCarSelection hides and clears an active vote.
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
send_cmd("SET_CAR_PICK_MODE|vote")
reset_logs()
start_race()
local ccShow = vote_show_for(0)
local ccMark = #events
KE.clearCarSelection(true)
local ccStale = vote(0, ccShow.seq, ccShow.items[1].model)
report("clear_car_selection_clears_vote_and_hides",
  hide_count(0, ccMark) >= 1 and hide_count(1, ccMark) >= 1
    and ccStale == false and state_phase() == "ready",
  string.format("hide=%d/%d stale=%s phase=%s",
    hide_count(0, ccMark), hide_count(1, ccMark), tostring(ccStale),
    state_phase()))
stop_all()

-- Forged vehicle reset/edit events during racing are ignored; real events work.
write_pool(ten_pool())
write_settings({ car_pick_mode = "random" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local vehRacing = to_racing(20)
advance(13)
local vehBefore = state_text()
ke_onVehicleReset(0, "0-0")
ke_onVehicleEdited(1, "1-0")
local vehFakeIgnored = state_text() == vehBefore
  and event_count("ke_disq") == 0
ke_onVehicleReset(0, "0-0", "")
ke_onVehicleEdited(1, "1-0", "")
report("fake_vehicle_events_ignored_real_works",
  vehRacing and vehFakeIgnored and event_count("ke_disq", 0) >= 1
    and event_count("ke_disq", 1) >= 1,
  string.format("racing=%s fakeIgnored=%s disq0=%d disq1=%d",
    tostring(vehRacing), tostring(vehFakeIgnored),
    event_count("ke_disq", 0), event_count("ke_disq", 1)))
stop_all()

end

do
-- ---------------------------------------------------------------------------
-- 14. Map change (CLEAR_FINISH) hides an active vote. Kept last because it
--     clears the saved finish point.
-- ---------------------------------------------------------------------------
write_pool(ten_pool())
write_settings({ car_pick_mode = "vote" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local mapMark = #events
send_cmd("CLEAR_FINISH")
local mapSeq = vote_show_for(0).seq
local mapStale = vote(0, mapSeq, "m1")
report("map_change_clear_finish_hides_vote",
  state_phase() == "idle" and hide_count(0, mapMark) >= 1
    and hide_count(1, mapMark) >= 1 and mapStale == false
    and event_count("ke_prepare") == 0
    and state_text():find('"finish":null', 1, true) ~= nil,
  string.format("phase=%s hide=%d/%d stale=%s prep=%d finishNull=%s",
    state_phase(), hide_count(0, mapMark), hide_count(1, mapMark),
    tostring(mapStale), event_count("ke_prepare"),
    tostring(state_text():find('"finish":null', 1, true) ~= nil)))
stop_all()

end

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
