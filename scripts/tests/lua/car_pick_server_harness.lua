-- Server per-player car picker: car_pick_mode (random|player), ke_car_pick /
-- ke_send_car protocol, ready-check ordering, timeout fallback, disconnect,
-- heat_final final cars, late join, abilities/swap and race_start payload.
-- Run from a temporary directory with Resources/Server/KunetskaEvents/
-- {main.lua,admins.txt,finish_point.txt,active_pool.txt,settings.txt} and a
-- writable runtime/ directory. No game client is involved.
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

local function event_count(name, pid, wantData)
  local n = 0
  for _, ev in ipairs(events) do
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

local function show_events(pid)
  local out = {}
  for _, ev in ipairs(events) do
    if ev.event == "ke_car_pick" and tostring(ev.data or ""):sub(1, 5) == "show|"
      and (pid == nil or ev.pid == pid) then out[#out + 1] = ev end
  end
  return out
end

local function hide_count(pid, from)
  local n = 0
  for i = (from or 0) + 1, #events do
    local ev = events[i]
    if ev.event == "ke_car_pick" and ev.pid == pid and tostring(ev.data) == "hide" then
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

local function parse_car_pick(data)
  local text = tostring(data or "")
  local out = { raw = text, kind = text:match("^([^|]+)") }
  if out.kind == "show" then
    local seq, secs, rest = text:match("^show|(%d+)|(%d+)|(.*)$")
    out.seq = tonumber(seq)
    out.seconds = tonumber(secs)
    out.items = {}
    for item in ((rest or "") .. "~"):gmatch("(.-)~") do
      local m, n = item:match("^([^|]*)|(.*)$")
      if m then out.items[#out.items + 1] = { model = m, name = n or "" } end
    end
  end
  return out
end

local function prepare_fields(pid, from)
  local raw = last_event_data("ke_prepare", pid, from)
  if not raw then return nil, nil end
  return split_pipe(raw), raw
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

local function write_pool(content)
  write_file(pluginDir .. "active_pool.txt", content)
end

local function write_classes(content)
  write_file(runtime .. "vehicle_classes.txt", content)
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

local function choose(pid, seq, model)
  ke_onSendCar(pid, tostring(seq) .. "|" .. tostring(model))
end

local function mp3_pool()
  return "covet|Ibishu Covet|cfg_covet\n"
    .. "pessima|Ibishu Pessima|cfg_pessima\n"
    .. "grand|Grand|cfg_grand\n"
end

local CONFIG_BY_MODEL = {
  covet = "cfg_covet",
  pessima = "cfg_pessima",
  grand = "cfg_grand",
  etk = "cfg_etk",
  w1 = "ke_winter_a",
  w2 = "ke_winter_b",
  winter = "ke_winter_base",
  b = "rally_gravel",
  c = "rally_asphalt",
}

local function config_matches(parts)
  if not parts then return false end
  local want = CONFIG_BY_MODEL[parts[1]]
  return want == nil or parts[2] == want
end

local function all_prepare_26(ids, from)
  for _, pid in ipairs(ids) do
    local parts = prepare_fields(pid, from)
    if not parts or #parts ~= 26 then return false, pid end
  end
  return true
end

local function arrive(pid, seconds)
  advance(seconds or 1)
  ke_onArrived(pid, "")
end

-- ---------------------------------------------------------------------------
-- 0. Event registration and global mode defaults / commands / settings file.
-- ---------------------------------------------------------------------------
report("car_pick_event_registered",
  registered["ke_send_car"] == "ke_onSendCar",
  tostring(registered["ke_send_car"]))

write_settings({})
write_pool(mp3_pool())
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
report("default_random_mode_no_picker",
  state_phase() == "countdown" and #show_events() == 0
    and event_count("ke_roulette") > 0 and state_pick_mode() == "random",
  string.format("phase=%s shows=%d roulette=%d mode=%s",
    state_phase(), #show_events(), event_count("ke_roulette"), state_pick_mode()))
stop_all()

send_cmd("SET_CAR_PICK_MODE|player")
report("command_set_car_pick_player",
  state_pick_mode() == "player", state_pick_mode())
reset_logs()
start_race()
report("command_player_enables_picker",
  state_phase() == "ready" and #show_events(0) == 1 and #show_events(1) == 1
    and event_count("ke_roulette") == 0,
  string.format("phase=%s s0=%d s1=%d roulette=%d",
    state_phase(), #show_events(0), #show_events(1), event_count("ke_roulette")))
stop_all()

send_cmd("SET_CAR_PICK_MODE|random")
report("command_set_car_pick_random", state_pick_mode() == "random", state_pick_mode())
reset_logs()
start_race()
report("command_random_disables_picker",
  state_phase() == "countdown" and #show_events() == 0 and event_count("ke_roulette") > 0,
  string.format("phase=%s shows=%d roulette=%d",
    state_phase(), #show_events(), event_count("ke_roulette")))
stop_all()

send_cmd("SET_CAR_PICK_MODE|bogus")
report("command_unknown_mode_ignored", state_pick_mode() == "random", state_pick_mode())

write_settings({ car_pick_mode = "player" })
reset_logs()
start_race()
report("settings_file_player_mode",
  state_phase() == "ready" and #show_events(0) == 1 and state_pick_mode() == "player",
  string.format("phase=%s s0=%d mode=%s", state_phase(), #show_events(0), state_pick_mode()))
stop_all()

write_settings({ car_pick_mode = "bogus" })
reset_logs()
start_race()
report("settings_file_unknown_mode_is_random",
  state_phase() == "countdown" and #show_events() == 0 and state_pick_mode() == "random",
  string.format("phase=%s shows=%d mode=%s",
    state_phase(), #show_events(), state_pick_mode()))
stop_all()

-- ---------------------------------------------------------------------------
-- 1. Pool: limit 40, dedupe by model, sanitize separators, shared seq.
-- ---------------------------------------------------------------------------
local poolLines = { "dup~x;y|Dup;Name\tOne|base" }
for i = 1, 44 do
  poolLines[#poolLines + 1] = "m" .. tostring(i) .. "|Model " .. tostring(i) .. "|base"
end
poolLines[#poolLines + 1] = "dup~x;y|Duplicate Name|base"
write_pool(table.concat(poolLines, "\n") .. "\n")
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1 })
stop_all()
reset_logs()
start_race()
local poolShow0 = last_event_data("ke_car_pick", 0)
local poolShow1 = last_event_data("ke_car_pick", 1)
local poolPick = parse_car_pick(poolShow0)
local dupCount, badItem = 0, false
for _, item in ipairs(poolPick.items or {}) do
  if item.model == "dup x y" then dupCount = dupCount + 1 end
  local rawItem = tostring(item.model) .. "|" .. tostring(item.name)
  if rawItem:find("~", 1, true) or rawItem:find(";", 1, true)
    or rawItem:find("\t", 1, true) then
    badItem = true
  end
end
report("pool_limit_40_dedupe_sanitize",
  poolPick.kind == "show" and poolPick.seconds == 20 and #(poolPick.items or {}) == 40
    and dupCount == 1 and (poolPick.items or {})[1]
    and poolPick.items[1].model == "dup x y"
    and poolPick.items[1].name == "Dup Name One"
    and not badItem and poolShow0 == poolShow1,
  string.format("kind=%s secs=%s items=%d dup=%d first=%s/%s same=%s bad=%s",
    tostring(poolPick.kind), tostring(poolPick.seconds), #(poolPick.items or {}),
    dupCount, tostring(poolPick.items and poolPick.items[1] and poolPick.items[1].model),
    tostring(poolPick.items and poolPick.items[1] and poolPick.items[1].name),
    tostring(poolShow0 == poolShow1), tostring(badItem)))
stop_all()

-- ---------------------------------------------------------------------------
-- 2. Winter filter + single-choice skip.
-- ---------------------------------------------------------------------------
write_pool("summer|Summer|base\nw1|Winter One|ke_winter_a\nw2|Winter Two|ke_winter_b\n")
write_settings({ car_pick_mode = "player", winter_tires = true })
set_world({ 0, 1 })
reset_logs()
start_race()
local winterPick = parse_car_pick(last_event_data("ke_car_pick", 0))
local winterModels = {}
for _, item in ipairs(winterPick.items or {}) do winterModels[item.model] = true end
report("winter_picker_only_winter_models",
  winterPick.kind == "show" and #(winterPick.items or {}) == 2
    and winterModels.w1 and winterModels.w2 and not winterModels.summer,
  string.format("items=%d w1=%s w2=%s summer=%s",
    #(winterPick.items or {}), tostring(winterModels.w1), tostring(winterModels.w2),
    tostring(winterModels.summer)))
if winterPick.seq then
  choose(0, winterPick.seq, "w1")
  choose(1, winterPick.seq, "w2")
end
local wParts0 = prepare_fields(0)
local wParts1 = prepare_fields(1)
report("winter_picker_prepare_configs",
  wParts0 and wParts1 and #wParts0 == 26 and #wParts1 == 26
    and wParts0[1] == "w1" and wParts0[2] == "ke_winter_a"
    and wParts1[1] == "w2" and wParts1[2] == "ke_winter_b"
    and event_count("ke_roulette") == 0,
  string.format("p0=%s/%s p1=%s/%s", tostring(wParts0 and wParts0[1]), tostring(wParts0 and wParts0[2]),
    tostring(wParts1 and wParts1[1]), tostring(wParts1 and wParts1[2])))
stop_all()

write_pool("summer|Summer|base\nwinter|Winter|ke_winter_base\n")
write_settings({ car_pick_mode = "player", winter_tires = true })
set_world({ 0, 1 })
reset_logs()
start_race()
local singleParts0 = prepare_fields(0)
local singleParts1 = prepare_fields(1)
report("single_choice_skips_picker",
  state_phase() == "countdown" and #show_events() == 0
    and singleParts0 and singleParts1 and singleParts0[1] == "winter"
    and singleParts0[2] == "ke_winter_base"
    and singleParts1[1] == "winter" and singleParts1[2] == "ke_winter_base"
    and event_count("ke_roulette") == 0,
  string.format("phase=%s shows=%d p0=%s/%s p1=%s/%s roulette=%d",
    state_phase(), #show_events(), tostring(singleParts0 and singleParts0[1]),
    tostring(singleParts0 and singleParts0[2]), tostring(singleParts1 and singleParts1[1]),
    tostring(singleParts1 and singleParts1[2]), event_count("ke_roulette")))
stop_all()

-- ---------------------------------------------------------------------------
-- 3. Rally surface filtering and config selection.
-- ---------------------------------------------------------------------------
local function rally_pick_flow(surface)
  write_pool("a|Alpha|base\nb|Bravo|rally_gravel\nb2|Bravo Two|rally_gravel\n"
    .. "c|Charlie|rally_asphalt\nc2|Charlie Two|rally_asphalt\n")
  write_settings({ car_pick_mode = "player", format = "rally" })
  set_world({ 0, 1 })
  stop_all()
  reset_logs()
  start_race()
  local pickEv = last_event("ke_pick_random_finish")
  if pickEv then
    ke_onSendPos(pickEv.pid, "10.00|20.00|30.00|Rally Finish|" .. surface)
  end
  local show0 = last_event_data("ke_car_pick", 0)
  local parsed = parse_car_pick(show0)
  local models = {}
  for _, item in ipairs(parsed.items or {}) do models[item.model] = true end
  return parsed, models
end

local gravelPick, gravelModels = rally_pick_flow("gravel")
report("rally_picker_gravel_only_gravel",
  gravelPick.kind == "show" and #(gravelPick.items or {}) == 2
    and gravelModels.b and gravelModels.b2 and not gravelModels.a and not gravelModels.c,
  string.format("items=%d b=%s b2=%s a=%s c=%s", #(gravelPick.items or {}),
    tostring(gravelModels.b), tostring(gravelModels.b2),
    tostring(gravelModels.a), tostring(gravelModels.c)))
if gravelPick.seq then
  choose(0, gravelPick.seq, "b")
  choose(1, gravelPick.seq, "b")
end
local gravelParts = prepare_fields(0)
report("rally_gravel_prepare_config",
  gravelParts and #gravelParts == 26 and gravelParts[1] == "b"
    and gravelParts[2] == "rally_gravel",
  string.format("model=%s cfg=%s", tostring(gravelParts and gravelParts[1]),
    tostring(gravelParts and gravelParts[2])))
stop_all()

local asphaltPick, asphaltModels = rally_pick_flow("asphalt")
report("rally_picker_asphalt_only_asphalt",
  asphaltPick.kind == "show" and #(asphaltPick.items or {}) == 2
    and asphaltModels.c and asphaltModels.c2 and not asphaltModels.a and not asphaltModels.b,
  string.format("items=%d c=%s c2=%s a=%s b=%s", #(asphaltPick.items or {}),
    tostring(asphaltModels.c), tostring(asphaltModels.c2),
    tostring(asphaltModels.a), tostring(asphaltModels.b)))
if asphaltPick.seq then
  choose(0, asphaltPick.seq, "c")
  choose(1, asphaltPick.seq, "c")
end
local asphaltParts = prepare_fields(0)
report("rally_asphalt_prepare_config",
  asphaltParts and #asphaltParts == 26 and asphaltParts[1] == "c"
    and asphaltParts[2] == "rally_asphalt",
  string.format("model=%s cfg=%s", tostring(asphaltParts and asphaltParts[1]),
    tostring(asphaltParts and asphaltParts[2])))
stop_all()

-- ---------------------------------------------------------------------------
-- 4. Main player flow: validation, per-pid prepare, 26 fields, no roulette,
--    race_start participants car.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local showByPid = {}
for pid = 0, 2 do
  local raw = last_event_data("ke_car_pick", pid)
  showByPid[pid] = parse_car_pick(raw)
end
local sharedSeq = showByPid[0].seq
local samePayloads = last_event_data("ke_car_pick", 0) == last_event_data("ke_car_pick", 1)
  and last_event_data("ke_car_pick", 0) == last_event_data("ke_car_pick", 2)
report("player_start_shows_picker_to_participants",
  state_phase() == "ready" and #show_events() == 3
    and showByPid[0].kind == "show" and showByPid[0].seconds == 20
    and #showByPid[0].items == 3 and samePayloads,
  string.format("phase=%s shows=%d seq=%s secs=%s items=%d same=%s",
    state_phase(), #show_events(), tostring(sharedSeq), tostring(showByPid[0].seconds),
    #showByPid[0].items, tostring(samePayloads)))

run_ticks(5)
report("player_picker_waits_before_deadline",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and event_count("ke_countdown") == 0 and #show_events() == 3,
  string.format("phase=%s prep=%d cd=%d shows=%d", state_phase(),
    event_count("ke_prepare"), event_count("ke_countdown"), #show_events()))

local hideMark = 0
choose(0, sharedSeq + 1, "pessima")
choose(0, sharedSeq, "not_a_model")
choose(9, sharedSeq, "pessima")
ke_onSendCar(0, "garbage")
choose(0, sharedSeq, "pessima|extra")
report("player_choice_invalid_ignored",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and hide_count(0, hideMark) == 0,
  string.format("phase=%s prep=%d hide0=%d", state_phase(),
    event_count("ke_prepare"), hide_count(0, hideMark)))

choose(0, sharedSeq, "pessima")
report("player_choice_accept_hides_chosen",
  hide_count(0, hideMark) == 1 and state_phase() == "ready"
    and event_count("ke_prepare") == 0,
  string.format("hide0=%d phase=%s prep=%d", hide_count(0, hideMark),
    state_phase(), event_count("ke_prepare")))
choose(0, sharedSeq, "covet")
report("player_duplicate_choice_ignored",
  hide_count(0, hideMark) == 1 and state_phase() == "ready"
    and event_count("ke_prepare") == 0,
  string.format("hide0=%d phase=%s prep=%d", hide_count(0, hideMark),
    state_phase(), event_count("ke_prepare")))

choose(1, sharedSeq, "grand")
report("player_partial_choice_waits",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and hide_count(1, hideMark) == 1,
  string.format("phase=%s prep=%d hide1=%d", state_phase(),
    event_count("ke_prepare"), hide_count(1, hideMark)))
choose(2, sharedSeq, "covet")
report("player_all_chosen_starts_countdown",
  state_phase() == "countdown" and event_count("ke_prepare", 0) == 1
    and event_count("ke_prepare", 1) == 1 and event_count("ke_prepare", 2) == 1
    and event_count("ke_roulette") == 0,
  string.format("phase=%s prep=%d/%d/%d roulette=%d", state_phase(),
    event_count("ke_prepare", 0), event_count("ke_prepare", 1),
    event_count("ke_prepare", 2), event_count("ke_roulette")))

local p0parts = prepare_fields(0)
local p1parts = prepare_fields(1)
local p2parts = prepare_fields(2)
report("player_prepare_per_model_26_fields",
  p0parts and p1parts and p2parts and #p0parts == 26 and #p1parts == 26 and #p2parts == 26
    and p0parts[1] == "pessima" and p0parts[2] == "cfg_pessima" and p0parts[4] == "Ibishu Pessima"
    and p1parts[1] == "grand" and p1parts[2] == "cfg_grand" and p1parts[4] == "Grand"
    and p2parts[1] == "covet" and p2parts[2] == "cfg_covet" and p2parts[4] == "Ibishu Covet"
    and tonumber(p0parts[3]) and tonumber(p0parts[3]) > 0,
  string.format("p0=%s/%s/%s n=%d p1=%s/%s/%s n=%d p2=%s/%s/%s n=%d",
    tostring(p0parts and p0parts[1]), tostring(p0parts and p0parts[2]),
    tostring(p0parts and p0parts[4]), p0parts and #p0parts or -1,
    tostring(p1parts and p1parts[1]), tostring(p1parts and p1parts[2]),
    tostring(p1parts and p1parts[4]), p1parts and #p1parts or -1,
    tostring(p2parts and p2parts[1]), tostring(p2parts and p2parts[2]),
    tostring(p2parts and p2parts[4]), p2parts and #p2parts or -1))

local racingOk = to_racing(20)
local heatStartLine = last_log_event("race_start") or ""
report("player_race_start_participants_car",
  racingOk and heatStartLine:find('"pid":0,"name":"Player0","car":"Ibishu Pessima"', 1, true) ~= nil
    and heatStartLine:find('"pid":1,"name":"Player1","car":"Grand"', 1, true) ~= nil
    and heatStartLine:find('"pid":2,"name":"Player2","car":"Ibishu Covet"', 1, true) ~= nil
    and heatStartLine:find('"car":"Ibishu Pessima"', 1, true) ~= nil,
  heatStartLine)
stop_all()

-- ---------------------------------------------------------------------------
-- 5. Timeout 20s: unchosen get random fallback and hide, still per-pid prepare.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
reset_logs()
start_race()
local timeoutShow = parse_car_pick(last_event_data("ke_car_pick", 0))
choose(0, timeoutShow.seq, "pessima")
run_ticks(15)
report("timeout_not_early",
  state_phase() == "ready" and event_count("ke_prepare") == 0,
  string.format("phase=%s prep=%d", state_phase(), event_count("ke_prepare")))
run_ticks(6)
local timeoutP0 = prepare_fields(0)
local timeoutP1 = prepare_fields(1)
local timeoutP2 = prepare_fields(2)
report("timeout_random_fallback_and_hide",
  state_phase() == "countdown"
    and hide_count(0) == 1 and hide_count(1) >= 1 and hide_count(2) >= 1
    and timeoutP0 and timeoutP0[1] == "pessima" and timeoutP0[2] == "cfg_pessima"
    and timeoutP1 and timeoutP1[1] ~= "" and config_matches(timeoutP1)
    and timeoutP2 and timeoutP2[1] ~= "" and config_matches(timeoutP2)
    and event_count("ke_roulette") == 0,
  string.format("phase=%s hide=%d/%d/%d p0=%s p1=%s/%s p2=%s/%s roulette=%d",
    state_phase(), hide_count(0), hide_count(1), hide_count(2),
    tostring(timeoutP0 and timeoutP0[1]), tostring(timeoutP1 and timeoutP1[1]),
    tostring(timeoutP1 and timeoutP1[2]), tostring(timeoutP2 and timeoutP2[1]),
    tostring(timeoutP2 and timeoutP2[2]), event_count("ke_roulette")))
report("timeout_prepare_26_fields",
  all_prepare_26({ 0, 1, 2 }), "prepare fields mismatch")
stop_all()

-- ---------------------------------------------------------------------------
-- 6. Ready-check ordering: picker starts only after all ready / timeout.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player", ready_check_enabled = true })
set_world({ 0, 1 })
reset_logs()
start_race()
local raceId = state_text():match('"race_id":"([^"]*)"') or ""
report("ready_check_defers_picker",
  state_phase() == "ready" and #show_events() == 0
    and event_count("ke_ready_check") >= 1 and state_pick_mode() == "player",
  string.format("phase=%s shows=%d readyEv=%d", state_phase(), #show_events(),
    event_count("ke_ready_check")))
ke_onReady(0, raceId .. "|1")
report("ready_partial_still_no_picker",
  state_phase() == "ready" and #show_events() == 0,
  string.format("phase=%s shows=%d", state_phase(), #show_events()))
ke_onReady(1, raceId .. "|1")
local readyShow = parse_car_pick(last_event_data("ke_car_pick", 0))
report("ready_all_starts_picker",
  state_phase() == "ready" and #show_events() == 2 and readyShow.kind == "show"
    and #readyShow.items == 3 and event_count("ke_prepare") == 0,
  string.format("phase=%s shows=%d items=%d prep=%d", state_phase(),
    #show_events(), #(readyShow.items or {}), event_count("ke_prepare")))
run_ticks(10)
report("ready_picker_survives_old_deadline",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and #show_events() == 2,
  string.format("phase=%s prep=%d shows=%d", state_phase(),
    event_count("ke_prepare"), #show_events()))
choose(0, readyShow.seq, "covet")
choose(1, readyShow.seq, "grand")
local readyP0 = prepare_fields(0)
local readyP1 = prepare_fields(1)
report("ready_picker_finishes_to_countdown",
  state_phase() == "countdown" and readyP0 and readyP1
    and readyP0[1] == "covet" and readyP0[2] == "cfg_covet"
    and readyP1[1] == "grand" and readyP1[2] == "cfg_grand"
    and event_count("ke_roulette") == 0,
  string.format("phase=%s p0=%s p1=%s", state_phase(),
    tostring(readyP0 and readyP0[1]), tostring(readyP1 and readyP1[1])))
stop_all()

write_pool(mp3_pool())
write_settings({ car_pick_mode = "player", ready_check_enabled = true })
set_world({ 0, 1, 2 })
reset_logs()
start_race()
local timeoutRaceId = state_text():match('"race_id":"([^"]*)"') or ""
ke_onReady(0, timeoutRaceId .. "|1")
ke_onReady(1, timeoutRaceId .. "|1")
run_ticks(31)
local timeoutReadyShows = show_events()
local shownPids = {}
for _, ev in ipairs(timeoutReadyShows) do shownPids[ev.pid] = true end
report("ready_timeout_drops_unready_and_opens_picker",
  state_phase() == "ready" and shownPids[0] and shownPids[1] and not shownPids[2]
    and participant_count() == 2 and event_count("ke_prepare") == 0,
  string.format("phase=%s pids=%s/%s/%s count=%d prep=%d", state_phase(),
    tostring(shownPids[0]), tostring(shownPids[1]), tostring(shownPids[2]),
    participant_count(), event_count("ke_prepare")))
local readyTimeoutSeq = parse_car_pick(last_event_data("ke_car_pick", 0)).seq
choose(0, readyTimeoutSeq, "covet")
choose(1, readyTimeoutSeq, "pessima")
report("ready_timeout_picker_finishes_two_participants",
  state_phase() == "countdown" and event_count("ke_prepare", 0) == 1
    and event_count("ke_prepare", 1) == 1 and event_count("ke_prepare", 2) == 0
    and participant_count() == 2,
  string.format("phase=%s prep=%d/%d/%d count=%d", state_phase(),
    event_count("ke_prepare", 0), event_count("ke_prepare", 1),
    event_count("ke_prepare", 2), participant_count()))
stop_all()

-- ---------------------------------------------------------------------------
-- 7. Disconnect during car pick.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
reset_logs()
start_race()
local discSeq = parse_car_pick(last_event_data("ke_car_pick", 0)).seq
choose(0, discSeq, "covet")
choose(1, discSeq, "pessima")
players[2] = nil
ke_onPlayerDisconnect(2)
report("disconnect_chosen_remaining_finishes_picker",
  state_phase() == "countdown" and event_count("ke_prepare", 0) == 1
    and event_count("ke_prepare", 1) == 1 and event_count("ke_prepare", 2) == 0
    and participant_count() == 2,
  string.format("phase=%s prep=%d/%d/%d count=%d", state_phase(),
    event_count("ke_prepare", 0), event_count("ke_prepare", 1),
    event_count("ke_prepare", 2), participant_count()))
stop_all()

write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1 })
reset_logs()
start_race()
players[0] = nil
ke_onPlayerDisconnect(0)
local stillReady = state_phase() == "ready" and participant_count() == 1
players[1] = nil
ke_onPlayerDisconnect(1)
report("disconnect_all_cancels_picker",
  stillReady and state_phase() == "idle" and event_count("ke_prepare") == 0
    and participant_count() == 0,
  string.format("still=%s phase=%s prep=%d count=%d",
    tostring(stillReady), state_phase(), event_count("ke_prepare"), participant_count()))
stop_all()

-- ---------------------------------------------------------------------------
-- 8. Cancel / stop / format change / new start / roll hide the picker.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1 })
reset_logs()
start_race()
local stopMark = 0
send_cmd("STOP_RACE")
report("stop_hides_picker",
  state_phase() == "idle" and hide_count(0, stopMark) >= 1 and hide_count(1, stopMark) >= 1
    and event_count("ke_prepare") == 0,
  string.format("phase=%s hide=%d/%d prep=%d", state_phase(),
    hide_count(0, stopMark), hide_count(1, stopMark), event_count("ke_prepare")))
stop_all()

reset_logs()
start_race()
local fmtMark = 0
send_cmd("SET_RACE_FORMAT|sprint")
report("format_change_cancels_picker",
  state_phase() == "idle" and hide_count(0, fmtMark) >= 1
    and hide_count(1, fmtMark) >= 1 and event_count("ke_prepare") == 0,
  string.format("phase=%s hide=%d/%d prep=%d", state_phase(),
    hide_count(0, fmtMark), hide_count(1, fmtMark), event_count("ke_prepare")))
stop_all()

reset_logs()
start_race()
local oldSeq = parse_car_pick(last_event_data("ke_car_pick", 0)).seq
local newMark = #events
start_race()
local newSeq = parse_car_pick(last_event_data("ke_car_pick", 0)).seq
local newShows = 0
for i = newMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_pick" and tostring(ev.data):sub(1, 5) == "show|" then
    newShows = newShows + 1
  end
end
local newHide0 = hide_count(0, newMark)
local newHide1 = hide_count(1, newMark)
choose(0, oldSeq, "covet")
local oldSeqIgnored = state_phase() == "ready" and event_count("ke_prepare") == 0
  and hide_count(0, newMark) == newHide0
report("new_start_hides_old_picker_and_new_seq",
  state_phase() == "ready" and newSeq and newSeq ~= oldSeq
    and newShows == 2 and newHide0 >= 1 and newHide1 >= 1 and oldSeqIgnored,
  string.format("phase=%s old=%s new=%s shows=%d hide=%d/%d oldIgnored=%s",
    state_phase(), tostring(oldSeq), tostring(newSeq), newShows,
    newHide0, newHide1, tostring(oldSeqIgnored)))
stop_all()

reset_logs()
start_race()
local rollMark = #events
local rollShowBefore = #show_events()
ke_onChatMessage(0, players[0] or "Player0", "/roll")
local rollShows = #show_events() - rollShowBefore
local rollHide0 = hide_count(0, rollMark)
local rollHide1 = hide_count(1, rollMark)
local rollPrep = last_event_data("ke_prepare", -1, rollMark)
report("roll_hides_picker_and_no_show",
  rollHide0 >= 1 and rollHide1 >= 1 and rollShows == 0
    and rollPrep ~= nil and state_mode() == "roll",
  string.format("hide=%d/%d shows=%d prepOnAll=%s mode=%s",
    rollHide0, rollHide1, rollShows, tostring(rollPrep ~= nil), state_mode()))
stop_all()

-- Player-mode /roll never shows a picker and keeps the shared random car.
write_settings({ car_pick_mode = "player" })
write_pool(mp3_pool())
set_world({ 0, 1 })
reset_logs()
send_cmd("ROLL_CAR")
local rollParts = split_pipe(last_event_data("ke_prepare", -1))
report("roll_player_mode_no_picker",
  #show_events() == 0 and event_count("ke_roulette") == 0
    and #rollParts == 26 and rollParts[1] ~= "",
  string.format("shows=%d parts=%d model=%s", #show_events(), #rollParts,
    tostring(rollParts[1])))
stop_all()

-- Player-mode duel never shows a picker and keeps the shared duel car.
write_settings({ car_pick_mode = "player" })
write_pool(mp3_pool())
set_world({ 0, 1 })
reset_logs()
ke_onChatMessage(0, players[0] or "Player0", "/duel Player1")
ke_onChatMessage(1, players[1] or "Player1", "/accept")
reset_logs()
ke_onDuelFinish(0, "10.00|20.00|0.00|10.00|422.34|0.00|0.000|1.000|402.3")
local duelP0 = prepare_fields(0)
local duelP1 = prepare_fields(1)
report("duel_player_mode_no_picker",
  #show_events() == 0 and event_count("ke_roulette") == 0
    and duelP0 and duelP1 and #duelP0 == 26 and #duelP1 == 26
    and duelP0[1] == duelP1[1] and state_text():find('"duel_active":true', 1, true) ~= nil,
  string.format("shows=%d p0=%s p1=%s duel=%s", #show_events(),
    tostring(duelP0 and duelP0[1]), tostring(duelP1 and duelP1[1]),
    tostring(state_text():find('"duel_active":true', 1, true) ~= nil)))
stop_all()

-- ---------------------------------------------------------------------------
-- 9. Late join during countdown uses a random car in player mode.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1 })
reset_logs()
start_race()
local lateSeq = parse_car_pick(last_event_data("ke_car_pick", 0)).seq
choose(0, lateSeq, "covet")
choose(1, lateSeq, "pessima")
players[2] = "Player2"
vehicles[2] = { pos = { x = 60, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
local lateMark = #events
ke_onPlayerJoin(2)
local lateParts = prepare_fields(2, lateMark)
report("late_join_player_mode_random_car_prepare",
  state_phase() == "countdown" and has_participant(2) and participant_count() == 3
    and lateParts and #lateParts == 26 and lateParts[1] ~= ""
    and config_matches(lateParts) and lateParts[4] ~= ""
    and event_count("ke_prepare", 2) == 1
    and event_count("ke_roulette", 2) == 0,
  string.format("phase=%s part2=%s count=%d model=%s cfg=%s prep2=%d roulette2=%d",
    state_phase(), tostring(has_participant(2)), participant_count(),
    tostring(lateParts and lateParts[1]), tostring(lateParts and lateParts[2]),
    event_count("ke_prepare", 2), event_count("ke_roulette", 2)))
stop_all()

-- Random mode late join keeps the old roulette path and global car.
write_pool("covet|Ibishu Covet|cfg_covet\n")
write_settings({ car_pick_mode = "random" })
set_world({ 0, 1 })
reset_logs()
start_race()
local randomModel = prepare_fields(0).model
players[2] = "Player2"
vehicles[2] = { pos = { x = 60, y = 0, z = 0 }, vel = { x = 0, y = 1, z = 0 } }
local randomLateMark = #events
ke_onPlayerJoin(2)
local randomLateParts = prepare_fields(2, randomLateMark)
report("late_join_random_mode_keeps_roulette",
  randomLateParts and #randomLateParts == 26
    and randomLateParts[1] == (last_event_data("ke_prepare", 0) or ""):match("^([^|]+)")
    and event_count("ke_roulette", 2, nil) >= 0
    and randomLateParts[1] == "covet",
  string.format("model=%s default=%s", tostring(randomLateParts and randomLateParts[1]),
    tostring(randomModel)))
-- Count the roulette sent after the late join mark.
local lateRoulette = 0
for i = randomLateMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_roulette" and ev.pid == 2 then lateRoulette = lateRoulette + 1 end
end
report("late_join_random_mode_sends_roulette", lateRoulette >= 1, tostring(lateRoulette))
stop_all()

-- ---------------------------------------------------------------------------
-- 10. heat_final: heat/single picker, final keeps finalist cars, no picker.
-- ---------------------------------------------------------------------------
write_pool("covet|Ibishu Covet|cfg_covet\npessima|Ibishu Pessima|cfg_pessima\n"
  .. "grand|Grand|cfg_grand\netk|ETK|cfg_etk\n")
write_settings({ car_pick_mode = "player", format = "heat_final" })
set_world({ 0, 1, 2, 3 })
stop_all()
reset_logs()
start_race()
local hfShow = parse_car_pick(last_event_data("ke_car_pick", 0))
choose(0, hfShow.seq, "covet")
choose(1, hfShow.seq, "pessima")
choose(2, hfShow.seq, "grand")
choose(3, hfShow.seq, "etk")
local heatP0 = prepare_fields(0)
local heatP1 = prepare_fields(1)
report("heat_final_heat_picker_cars",
  state_phase() == "countdown" and #(hfShow.items or {}) == 4
    and heatP0 and heatP0[1] == "covet" and heatP0[2] == "cfg_covet"
    and heatP1 and heatP1[1] == "pessima" and heatP1[2] == "cfg_pessima",
  string.format("phase=%s items=%d p0=%s p1=%s", state_phase(),
    #(hfShow.items or {}), tostring(heatP0 and heatP0[1]), tostring(heatP1 and heatP1[1])))
to_racing(20)
arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
local hfIntermission = state_phase() == "intermission"
reset_logs()
advance(10)
ke_onTick()
local finalP0 = prepare_fields(0)
local finalP1 = prepare_fields(1)
report("heat_final_final_keeps_cars_no_picker",
  hfIntermission and state_phase() == "countdown"
    and #show_events() == 0 and event_count("ke_roulette") == 0
    and finalP0 and #finalP0 == 26 and finalP0[1] == "covet" and finalP0[2] == "cfg_covet"
    and finalP1 and #finalP1 == 26 and finalP1[1] == "pessima" and finalP1[2] == "cfg_pessima"
    and event_count("ke_prepare", 2) == 0 and event_count("ke_prepare", 3) == 0,
  string.format("inter=%s phase=%s shows=%d roulette=%d p0=%s/%s p1=%s/%s prep2=%d",
    tostring(hfIntermission), state_phase(), #show_events(), event_count("ke_roulette"),
    tostring(finalP0 and finalP0[1]), tostring(finalP0 and finalP0[2]),
    tostring(finalP1 and finalP1[1]), tostring(finalP1 and finalP1[2]),
    event_count("ke_prepare", 2)))
local finalStart = last_log_event("race_start") or ""
report("heat_final_final_race_start_cars",
  finalStart:find('"stage":"final"', 1, true) ~= nil
    and finalStart:find('"pid":0,"name":"Player0","car":"Ibishu Covet"', 1, true) ~= nil
    and finalStart:find('"pid":1,"name":"Player1","car":"Ibishu Pessima"', 1, true) ~= nil,
  finalStart)
stop_all()

write_pool(mp3_pool())
write_settings({ car_pick_mode = "player", format = "heat_final" })
set_world({ 0, 1 })
reset_logs()
start_race()
local singleShow = parse_car_pick(last_event_data("ke_car_pick", 0))
choose(0, singleShow.seq, "covet")
choose(1, singleShow.seq, "pessima")
local singleStartOk = state_phase() == "countdown"
to_racing(20)
local singleStart = last_log_event("race_start") or ""
report("heat_final_single_uses_picker",
  singleShow.kind == "show" and singleStartOk
    and singleStart:find('"stage":"single"', 1, true) ~= nil
    and singleStart:find('"car":"Ibishu Covet"', 1, true) ~= nil
    and singleStart:find('"car":"Ibishu Pessima"', 1, true) ~= nil,
  singleStart)
stop_all()

-- ---------------------------------------------------------------------------
-- 11. Abilities use the participant's car model, not the global default.
-- ---------------------------------------------------------------------------
write_pool("covet|Ibishu Covet|cfg_covet\npessima|Ibishu Pessima|cfg_pessima\n")
write_classes("covet|passenger\npessima|truck\n")
write_settings({ car_pick_mode = "player", powerup_mode = "abilities" })
set_world({ 0, 1 })
reset_logs()
start_race()
local abShow = parse_car_pick(last_event_data("ke_car_pick", 0))
choose(0, abShow.seq, "covet")
choose(1, abShow.seq, "pessima")
reset_logs()
to_racing(20)
local abRoster0 = last_event_data("ke_ability_roster", 0) or ""
local abRoster1 = last_event_data("ke_ability_roster", 1) or ""
ke_onAbilityStateReq(0, "")
ke_onAbilityStateReq(1, "")
local abReq0 = last_event_data("ke_ability_roster", 0) or ""
local abReq1 = last_event_data("ke_ability_roster", 1) or ""
report("ability_roster_uses_participant_model",
  state_phase() == "racing"
    and abRoster0:sub(1, 10) == "passenger|" and abRoster1:sub(1, 6) == "truck|"
    and abReq0:sub(1, 10) == "passenger|" and abReq1:sub(1, 6) == "truck|",
  string.format("go0=%s go1=%s req0=%s req1=%s",
    abRoster0:sub(1, 20), abRoster1:sub(1, 20), abReq0:sub(1, 20), abReq1:sub(1, 20)))
reset_logs()
ke_onUseAbility(0, "5")
local passengerTrampoline = last_event_data("ke_ability_effect", 0)
ke_onUseAbility(1, "4")
local truckTrampoline = last_event_data("ke_ability_effect", 1)
report("ability_use_uses_participant_model",
  passengerTrampoline == "trampoline" and truckTrampoline == "trampoline"
    and event_count("ke_target_debuff") == 0,
  string.format("p0=%s p1=%s debuffs=%d", tostring(passengerTrampoline),
    tostring(truckTrampoline), event_count("ke_target_debuff")))
stop_all()

-- ---------------------------------------------------------------------------
-- 12. swap_car updates the participant car and later recovery ke_prepare.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player", powerup_mode = "arcade" })
set_world({ 0, 1 })
reset_logs()
start_race()
local swapShow = parse_car_pick(last_event_data("ke_car_pick", 0))
choose(0, swapShow.seq, "covet")
choose(1, swapShow.seq, "pessima")
to_racing(20)
reset_logs()
local veh0 = vehicles[0]
local pos0 = veh0 and veh0.pos or { x = 0, y = 0, z = 0 }
ke_onPowerupClaim(0, string.format("swap1|swap_car|%.3f|%.3f|%.3f",
  tonumber(pos0.x) or 0, tonumber(pos0.y) or 0, tonumber(pos0.z) or 0))
ke_onPowerup(0, "swap_car|swap1")
local swapEv = last_event_data("ke_swap_car", 0)
local swapParts = swapEv and split_pipe(swapEv) or {}
local recoveryMark = #events
advance(9)
ke_onTick()
local recParts = prepare_fields(0, recoveryMark)
local recoveryRoulette = 0
for i = recoveryMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_roulette" then recoveryRoulette = recoveryRoulette + 1 end
end
report("swap_car_updates_participant_car_and_recovery_prepare",
  #swapParts >= 5 and swapParts[1] ~= ""
    and recParts and #recParts == 26
    and recParts[1] == swapParts[1] and recParts[2] == swapParts[2]
    and recParts[4] == swapParts[4] and recoveryRoulette == 0,
  string.format("swap=%s rec=%s/%s/%s roulette=%d", tostring(swapEv),
    tostring(recParts and recParts[1]), tostring(recParts and recParts[2]),
    tostring(recParts and recParts[4]), recoveryRoulette))
stop_all()

-- ---------------------------------------------------------------------------
-- 13. Map change (CLEAR_FINISH) hides an active picker (last: clears finish).
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1 })
reset_logs()
start_race()
send_cmd("CLEAR_FINISH")
report("map_change_clear_finish_hides_picker",
  state_phase() == "idle" and hide_count(0) >= 1 and hide_count(1) >= 1
    and event_count("ke_prepare") == 0,
  string.format("phase=%s hide=%d/%d prep=%d", state_phase(),
    hide_count(0), hide_count(1), event_count("ke_prepare")))

_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
