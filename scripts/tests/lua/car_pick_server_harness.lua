-- Server per-player car picker: car_pick_mode (random|player), ke_car_pick v2 /
-- ke_send_car protocol, fixed cards (config+seed+metadata), shuffled turns,
-- +/-15% hp window, per-turn 30 s timeout, disconnect, ready-check, late join,
-- heat_final final cars, abilities/swap and race_start payload.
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

-- KE is local to main.lua; recover it through ke_onSendCar's upvalues for the
-- direct carPool helper smoke checks (the wire behaviour is tested separately).
local KE = nil
do
  local fn = rawget(_G, "ke_onSendCar")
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

local function stats_before_prepare(pid)
  local data, statsIdx, prepIdx = nil, nil, nil
  for i, ev in ipairs(events) do
    if ev.pid == pid then
      if ev.event == "ke_car_stats" then
        data, statsIdx = tostring(ev.data or ""), i
      elseif ev.event == "ke_prepare" then
        prepIdx = i
      end
    end
  end
  return data, statsIdx, prepIdx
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

local function parse_car_pick(data)
  local text = tostring(data or "")
  local out = { raw = text, kind = text:match("^([^|]+)") }
  if out.kind == "show" then
    local version, seq, secs, acting, turnName, baseHp, windowPct, rest =
      text:match("^show|(%d+)|(%d+)|(%d+)|(%d+)|([^|]*)|([^|]*)|([^|]*)|(.*)$")
    out.version = tonumber(version)
    out.seq = tonumber(seq)
    out.seconds = tonumber(secs)
    out.acting = acting
    out.turnName = turnName or ""
    out.baseHp = tonumber(baseHp)
    out.rawBaseHp = baseHp
    out.windowPct = tonumber(windowPct)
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

local function show_for(pid)
  return parse_car_pick(last_event_data("ke_car_pick", pid))
end

local function actor_of(ids)
  for _, pid in ipairs(ids) do
    local sh = show_for(pid)
    if sh.kind == "show" and sh.acting == "1" then return pid, sh end
  end
  return nil
end

local function item_by_model(show, model)
  for _, item in ipairs((show and show.items) or {}) do
    if item.model == model then return item end
  end
  return nil
end

local function model_set(show)
  local out = {}
  for _, item in ipairs((show and show.items) or {}) do out[item.model] = item end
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
  return ke_onSendCar(pid, tostring(seq) .. "|" .. tostring(model))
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

local function sent_contains(needle)
  for _, msg in ipairs(sent) do
    if tostring(msg):find(needle, 1, true) then return true end
  end
  return false
end

local function remove_pid(ids, pid)
  local out = {}
  for _, q in ipairs(ids) do
    if q ~= pid then out[#out + 1] = q end
  end
  return out
end

do
-- ---------------------------------------------------------------------------
-- 0. Event registration and global mode defaults / commands / settings file.
-- ---------------------------------------------------------------------------
report("car_pick_event_registered",
  registered["ke_send_car"] == "ke_onSendCar",
  tostring(registered["ke_send_car"]))
report("car_pick_constants",
  KE.const.CAR_PICK_TURN_SECONDS == 30 and KE.const.CAR_PICK_WINDOW_PCT == 15
    and KE.const.CAR_PICK_MAX_CHOICES == 40,
  string.format("turn=%s pct=%s max=%s", tostring(KE.const.CAR_PICK_TURN_SECONDS),
    tostring(KE.const.CAR_PICK_WINDOW_PCT), tostring(KE.const.CAR_PICK_MAX_CHOICES)))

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
local cmdShow0 = show_for(0)
local cmdShow1 = show_for(1)
report("command_player_enables_picker",
  state_phase() == "ready" and #show_events(0) == 1 and #show_events(1) == 1
    and cmdShow0.kind == "show" and cmdShow1.kind == "show"
    and cmdShow0.version == 2 and cmdShow0.seconds == 30
    and cmdShow0.seq == cmdShow1.seq
    and ((cmdShow0.acting == "1" and cmdShow1.acting == "0")
      or (cmdShow0.acting == "0" and cmdShow1.acting == "1"))
    and event_count("ke_roulette") == 0,
  string.format("phase=%s s0=%d s1=%d kind=%s act=%s/%s roulette=%d",
    state_phase(), #show_events(0), #show_events(1), tostring(cmdShow0.kind),
    tostring(cmdShow0.acting), tostring(cmdShow1.acting), event_count("ke_roulette")))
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

end
do
-- ---------------------------------------------------------------------------
-- 1. Pool: limit 40, dedupe by model, sanitize separators, shared seq,
--    personal acting, legacy rows have empty metadata.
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
local poolPick0 = show_for(0)
local poolPick1 = show_for(1)
local poolItems = poolPick0.items or {}
local dupCount, badItem, badFields, badMeta = 0, false, false, false
for _, item in ipairs(poolItems) do
  if item.model == "dup x y" then dupCount = dupCount + 1 end
  if item.raw:find("~", 1, true) or item.raw:find(";", 1, true)
    or item.raw:find("\t", 1, true) then
    badItem = true
  end
  if item.fieldCount ~= 12 then badFields = true end
  if item.hp ~= nil or item.weight ~= nil or item.drive ~= ""
    or item.trans ~= "" or item.top ~= nil or item.accel ~= nil
    or item.torque ~= nil or item.induction ~= "" or item.preview ~= "" then
    badMeta = true
  end
end
local personalOk = (poolPick0.acting == "1" and poolPick1.acting == "0")
  or (poolPick0.acting == "0" and poolPick1.acting == "1")
report("pool_limit_40_dedupe_sanitize",
  poolPick0.kind == "show" and poolPick0.version == 2 and poolPick0.seconds == 30
    and #poolItems == 40 and dupCount == 1 and poolItems[1]
    and poolItems[1].model == "dup x y" and poolItems[1].name == "Dup Name One"
    and not badItem and not badFields and not badMeta
    and poolPick0.seq == poolPick1.seq and personalOk
    and poolPick0.baseHp == 0 and poolPick0.windowPct == 15,
  string.format("kind=%s ver=%s secs=%s items=%d dup=%d first=%s/%s seqSame=%s act=%s/%s bad=%s/%s/%s/%s",
    tostring(poolPick0.kind), tostring(poolPick0.version), tostring(poolPick0.seconds),
    #poolItems, dupCount, tostring(poolItems[1] and poolItems[1].model),
    tostring(poolItems[1] and poolItems[1].name),
    tostring(poolPick0.seq == poolPick1.seq), tostring(poolPick0.acting),
    tostring(poolPick1.acting), tostring(badItem), tostring(badFields),
    tostring(badMeta), tostring(personalOk)))
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 2. Active pool metadata + fixed config/seed + auto-grant single remainder.
-- ---------------------------------------------------------------------------
local metaPool = "covet|Ibishu Covet|cfg_low,cfg_high|80,120|900,1000|FWD,RWD|auto,manual"
  .. "|150,220|12.5,7.5|120,210|NA,turbo|/vehicles/covet/low.jpg,/vehicles/covet/high.jpg\n"
  .. "pessima|Ibishu Pessima|cfg_pessima|100|1100|RWD|auto|180|9.5|200|NA|/vehicles/pessima/p.jpg\n"
  .. "legacy|Legacy Car|cfg_legacy\n"
write_pool(metaPool)
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local metaAct, metaShow = actor_of({ 0, 1, 2 })
local metaByModel = model_set(metaShow)
local covetItem = metaByModel.covet
local pessimaItem = metaByModel.pessima
local legacyItem = metaByModel.legacy
local covetMetaOk = false
if covetItem then
  if covetItem.config == "cfg_low" then
    covetMetaOk = covetItem.hp == 80 and covetItem.weight == 900
      and covetItem.drive == "FWD" and covetItem.trans == "auto"
      and covetItem.top == 150 and covetItem.accel == 12.5
      and covetItem.torque == 120 and covetItem.induction == "NA"
      and covetItem.preview == "/vehicles/covet/low.jpg"
  elseif covetItem.config == "cfg_high" then
    covetMetaOk = covetItem.hp == 120 and covetItem.weight == 1000
      and covetItem.drive == "RWD" and covetItem.trans == "manual"
      and covetItem.top == 220 and covetItem.accel == 7.5
      and covetItem.torque == 210 and covetItem.induction == "turbo"
      and covetItem.preview == "/vehicles/covet/high.jpg"
  end
end
local legacyMetaOk = legacyItem and legacyItem.hp == nil and legacyItem.weight == nil
  and legacyItem.drive == "" and legacyItem.trans == "" and legacyItem.top == nil
  and legacyItem.accel == nil and legacyItem.torque == nil
  and legacyItem.induction == "" and legacyItem.preview == "" and legacyItem.fieldCount == 12
report("metadata_and_legacy_parse",
  metaShow and #metaShow.items == 3 and covetMetaOk
    and pessimaItem and pessimaItem.config == "cfg_pessima" and pessimaItem.hp == 100
    and pessimaItem.weight == 1100 and pessimaItem.drive == "RWD"
    and pessimaItem.trans == "auto" and pessimaItem.top == 180
    and pessimaItem.accel == 9.5 and pessimaItem.torque == 200
    and pessimaItem.induction == "NA"
    and pessimaItem.preview == "/vehicles/pessima/p.jpg"
    and legacyMetaOk and metaShow.baseHp == 0 and metaShow.windowPct == 15,
  string.format("items=%d covet=%s/%s hp=%s pessima=%s hp=%s legacy=%s/%s/%s",
    #(metaShow and metaShow.items or {}), tostring(covetItem and covetItem.config),
    tostring(covetMetaOk), tostring(covetItem and covetItem.hp),
    tostring(pessimaItem and pessimaItem.config), tostring(pessimaItem and pessimaItem.hp),
    tostring(legacyItem and legacyItem.config), tostring(legacyItem and legacyItem.hp),
    tostring(legacyMetaOk)))

local metaAccepted = covetItem and choose(metaAct, metaShow.seq, "covet")
local metaP0 = prepare_fields(0)
local metaP1 = prepare_fields(1)
local metaP2 = prepare_fields(2)
local metaSeedsSame = metaP0 and metaP1 and metaP2 and metaP0[3] == metaP1[3]
  and metaP1[3] == metaP2[3]
report("picker_autogrants_single_remaining",
  metaAccepted == true and state_phase() == "countdown"
    and #show_events() == 3 and all_prepare_26({ 0, 1, 2 })
    and metaP0 and metaP1 and metaP2
    and metaP0[1] == "covet" and metaP1[1] == "covet" and metaP2[1] == "covet"
    and metaP0[2] == covetItem.config and metaP1[2] == covetItem.config
    and metaP2[2] == covetItem.config
    and metaP0[4] == "Ibishu Covet" and metaP1[4] == "Ibishu Covet"
    and metaP2[4] == "Ibishu Covet" and metaSeedsSame
    and hide_count(metaAct) >= 1,
  string.format("acc=%s phase=%s shows=%d p0=%s/%s/%s p1=%s/%s/%s p2=%s/%s/%s seedsSame=%s hide=%d",
    tostring(metaAccepted), state_phase(), #show_events(),
    tostring(metaP0 and metaP0[1]), tostring(metaP0 and metaP0[2]), tostring(metaP0 and metaP0[3]),
    tostring(metaP1 and metaP1[1]), tostring(metaP1 and metaP1[2]), tostring(metaP1 and metaP1[3]),
    tostring(metaP2 and metaP2[1]), tostring(metaP2 and metaP2[2]), tostring(metaP2 and metaP2[3]),
    tostring(metaSeedsSame), hide_count(metaAct)))

local stats0, statsIdx0, prepIdx0 = stats_before_prepare(0)
local stats1, statsIdx1, prepIdx1 = stats_before_prepare(1)
local statsWant = "covet|" .. tostring(covetItem.config) .. "|"
  .. string.format("%g", tonumber(covetItem.hp) or 0)
report("car_stats_event_before_prepare",
  stats0 == statsWant and stats1 == statsWant
    and statsIdx0 and prepIdx0 and statsIdx0 < prepIdx0
    and statsIdx1 and prepIdx1 and statsIdx1 < prepIdx1
    and KE.carPool.hpFor("legacy", "cfg_legacy") == nil,
  string.format("want=%s s0=%s s1=%s idx0=%s/%s idx1=%s/%s legacy=%s",
    statsWant, tostring(stats0), tostring(stats1), tostring(statsIdx0),
    tostring(prepIdx0), tostring(statsIdx1), tostring(prepIdx1),
    tostring(KE.carPool.hpFor and KE.carPool.hpFor("legacy", "cfg_legacy"))))
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 3. Winter filter, rally surface filtering and single-choice skip.
-- ---------------------------------------------------------------------------
write_pool("summer|Summer|base\nw1|Winter One|ke_winter_a\nw2|Winter Two|ke_winter_b\n")
write_settings({ car_pick_mode = "player", winter_tires = true })
set_world({ 0, 1 })
reset_logs()
start_race()
local winterAct1, winterShow1 = actor_of({ 0, 1 })
local winterItems = model_set(winterShow1)
report("winter_picker_only_winter_models",
  winterShow1.kind == "show" and #(winterShow1.items or {}) == 2
    and winterItems.w1 and winterItems.w2 and not winterItems.summer
    and winterItems.w1.hp == nil and winterShow1.seconds == 30,
  string.format("items=%d w1=%s w2=%s summer=%s",
    #(winterShow1.items or {}), tostring(winterItems.w1 ~= nil),
    tostring(winterItems.w2 ~= nil), tostring(winterItems.summer ~= nil)))
local winterOther = winterAct1 == 0 and 1 or 0
choose(winterAct1, winterShow1.seq, "w1")
choose(winterOther, winterShow1.seq, "w2")
local wPartsFirst = prepare_fields(winterAct1)
local wPartsOther = prepare_fields(winterOther)
report("winter_picker_prepare_configs",
  wPartsFirst and wPartsOther and #wPartsFirst == 26 and #wPartsOther == 26
    and wPartsFirst[1] == "w1" and wPartsFirst[2] == "ke_winter_a"
    and wPartsOther[1] == "w2" and wPartsOther[2] == "ke_winter_b"
    and event_count("ke_roulette") == 0,
  string.format("p1=%s/%s p2=%s/%s", tostring(wPartsFirst and wPartsFirst[1]),
    tostring(wPartsFirst and wPartsFirst[2]), tostring(wPartsOther and wPartsOther[1]),
    tostring(wPartsOther and wPartsOther[2])))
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
    and singleParts0[3] == singleParts1[3]
    and event_count("ke_roulette") == 0,
  string.format("phase=%s shows=%d p0=%s/%s/%s p1=%s/%s/%s roulette=%d",
    state_phase(), #show_events(), tostring(singleParts0 and singleParts0[1]),
    tostring(singleParts0 and singleParts0[2]), tostring(singleParts0 and singleParts0[3]),
    tostring(singleParts1 and singleParts1[1]), tostring(singleParts1 and singleParts1[2]),
    tostring(singleParts1 and singleParts1[3]), event_count("ke_roulette")))
stop_all()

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
  local act, show = actor_of({ 0, 1 })
  return show, model_set(show), act
end

local gravelPick, gravelModels, gravelAct = rally_pick_flow("gravel")
report("rally_picker_gravel_only_gravel",
  gravelPick.kind == "show" and #(gravelPick.items or {}) == 2
    and gravelModels.b and gravelModels.b2
    and not gravelModels.a and not gravelModels.c,
  string.format("items=%d b=%s b2=%s a=%s c=%s", #(gravelPick.items or {}),
    tostring(gravelModels.b ~= nil), tostring(gravelModels.b2 ~= nil),
    tostring(gravelModels.a ~= nil), tostring(gravelModels.c ~= nil)))
local gravelOther = gravelAct == 0 and 1 or 0
choose(gravelAct, gravelPick.seq, "b")
choose(gravelOther, gravelPick.seq, "b")
local gravelParts = prepare_fields(gravelAct)
report("rally_gravel_prepare_config",
  gravelParts and #gravelParts == 26 and gravelParts[1] == "b"
    and gravelParts[2] == "rally_gravel",
  string.format("model=%s cfg=%s", tostring(gravelParts and gravelParts[1]),
    tostring(gravelParts and gravelParts[2])))
stop_all()

local asphaltPick, asphaltModels, asphaltAct = rally_pick_flow("asphalt")
report("rally_picker_asphalt_only_asphalt",
  asphaltPick.kind == "show" and #(asphaltPick.items or {}) == 2
    and asphaltModels.c and asphaltModels.c2
    and not asphaltModels.a and not asphaltModels.b,
  string.format("items=%d c=%s c2=%s a=%s b=%s", #(asphaltPick.items or {}),
    tostring(asphaltModels.c ~= nil), tostring(asphaltModels.c2 ~= nil),
    tostring(asphaltModels.a ~= nil), tostring(asphaltModels.b ~= nil)))
local asphaltOther = asphaltAct == 0 and 1 or 0
choose(asphaltAct, asphaltPick.seq, "c")
choose(asphaltOther, asphaltPick.seq, "c")
local asphaltParts = prepare_fields(asphaltAct)
report("rally_asphalt_prepare_config",
  asphaltParts and #asphaltParts == 26 and asphaltParts[1] == "c"
    and asphaltParts[2] == "rally_asphalt",
  string.format("model=%s cfg=%s", tostring(asphaltParts and asphaltParts[1]),
    tostring(asphaltParts and asphaltParts[2])))
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 4. HP window (+/-15%), unknown hp exclusion, stable order, fixed cards.
-- ---------------------------------------------------------------------------
local windowPool = table.concat({
  "w80|Car 80|cfg_w80|80|900|FWD|auto|150|12|100|NA|/v/80.jpg",
  "w85|Car 85|cfg_w85|85|910|FWD|auto|151|12|100|NA|/v/85.jpg",
  "w86|Car 86|cfg_w86|86|920|FWD|auto|152|12|100|NA|/v/86.jpg",
  "w100|Car 100|cfg_w100|100|1000|RWD|manual|180|9|150|turbo|/v/100.jpg",
  "w115|Car 115|cfg_w115|115|1050|RWD|manual|190|8.5|160|turbo|/v/115.jpg",
  "w116|Car 116|cfg_w116|116|1060|RWD|manual|191|8.4|160|turbo|/v/116.jpg",
  "wunk|Car Unknown|cfg_wunk|||||||||",
}, "\n") .. "\n"
write_pool(windowPool)
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local winAct1, winShow1 = actor_of({ 0, 1, 2 })
local winIds = { 0, 1, 2 }
local winSeq = winShow1.seq
local initialOrder = {}
for _, item in ipairs(winShow1.items or {}) do initialOrder[#initialOrder + 1] = item.model end
local notTurnPid = winAct1 == 0 and 1 or 0
local notTurnOk = choose(notTurnPid, winSeq, "w100") == false
local wrongSeqOk = choose(winAct1, winSeq + 99, "w100") == false
local wrongModelOk = choose(winAct1, winSeq, "not_a_model") == false
local garbageOk = ke_onSendCar(winAct1, "garbage") == false
local extraOk = choose(winAct1, winSeq, "w100|extra") == false
report("player_choice_invalid_ignored",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and hide_count(winAct1) == 0 and notTurnOk and wrongSeqOk
    and wrongModelOk and garbageOk and extraOk,
  string.format("phase=%s prep=%d hide=%d nt=%s ws=%s wm=%s g=%s ex=%s",
    state_phase(), event_count("ke_prepare"), hide_count(winAct1),
    tostring(notTurnOk), tostring(wrongSeqOk), tostring(wrongModelOk),
    tostring(garbageOk), tostring(extraOk)))

local winAccepted = choose(winAct1, winSeq, "w100") == true
local winRemaining = remove_pid(winIds, winAct1)
local winAct2, winShow2 = actor_of(winRemaining)
local narrowedModels = {}
local narrowedOrder = {}
local hpInRange = true
for _, item in ipairs((winShow2 and winShow2.items) or {}) do
  narrowedModels[item.model] = item
  narrowedOrder[#narrowedOrder + 1] = item.model
  if item.hp == nil or item.hp < 85 or item.hp > 115 then hpInRange = false end
end
local orderOk = #narrowedOrder == 4 and narrowedOrder[1] == "w85"
  and narrowedOrder[2] == "w86" and narrowedOrder[3] == "w100"
  and narrowedOrder[4] == "w115"
local excludedReject = choose(winAct2, winSeq, "w80") == false
  and choose(winAct2, winSeq, "w116") == false
  and choose(winAct2, winSeq, "wunk") == false
report("window_first_choice_narrows_and_rejects",
  winAccepted and hide_count(winAct1) == 1 and winShow2 and winShow2.kind == "show"
    and winShow2.seq == winSeq and winShow2.baseHp == 100 and winShow2.windowPct == 15
    and winShow2.acting == "1" and #narrowedOrder == 4 and orderOk and hpInRange
    and narrowedModels.w85 and narrowedModels.w115
    and not narrowedModels.w80 and not narrowedModels.w116 and not narrowedModels.wunk
    and excludedReject and #initialOrder == 7,
  string.format("acc=%s seq=%s base=%s pct=%s items=%d order=%s hpOk=%s excluded=%s",
    tostring(winAccepted), tostring(winShow2 and winShow2.seq),
    tostring(winShow2 and winShow2.baseHp), tostring(winShow2 and winShow2.windowPct),
    #narrowedOrder, table.concat(narrowedOrder, ","), tostring(hpInRange),
    tostring(excludedReject)))

local winPick2 = choose(winAct2, winSeq, "w85") == true
local winRemaining2 = remove_pid(winRemaining, winAct2)
local winAct3 = actor_of(winRemaining2)
local winPick3 = choose(winAct3, winSeq, "w100") == true
local winP1 = prepare_fields(winAct1)
local winP2 = prepare_fields(winAct2)
local winP3 = prepare_fields(winAct3)
report("window_finishes_with_fixed_cards",
  winPick2 and winPick3 and state_phase() == "countdown"
    and all_prepare_26({ 0, 1, 2 })
    and winP1 and winP2 and winP3
    and winP1[1] == "w100" and winP1[2] == "cfg_w100"
    and winP2[1] == "w85" and winP2[2] == "cfg_w85"
    and winP3[1] == "w100" and winP3[2] == "cfg_w100"
    and winP1[3] == winP3[3] and winP1[4] == "Car 100"
    and winP2[4] == "Car 85" and event_count("ke_roulette") == 0,
  string.format("pick=%s/%s phase=%s p1=%s/%s/%s p2=%s/%s/%s p3=%s/%s/%s roulette=%d",
    tostring(winPick2), tostring(winPick3), state_phase(),
    tostring(winP1 and winP1[1]), tostring(winP1 and winP1[2]), tostring(winP1 and winP1[3]),
    tostring(winP2 and winP2[1]), tostring(winP2 and winP2[2]), tostring(winP2 and winP2[3]),
    tostring(winP3 and winP3[1]), tostring(winP3 and winP3[2]), tostring(winP3 and winP3[3]),
    event_count("ke_roulette")))
stop_all()

-- Unknown hp of the first choice: no window, list stays full for the rest.
local unknownHpPool = "u1|Unknown One|cfg_u1\n"
  .. "u2|Unknown Two|cfg_u2\n"
  .. "k100|Known|cfg_k100|100|1000|RWD|manual|180|9|150|turbo|/v/k100.jpg\n"
write_pool(unknownHpPool)
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local unkIds = { 0, 1, 2 }
local unkAct1, unkShow1 = actor_of(unkIds)
local unkSeq = unkShow1.seq
choose(unkAct1, unkSeq, "u1")
local unkRem1 = remove_pid(unkIds, unkAct1)
local unkAct2, unkShow2 = actor_of(unkRem1)
local unkFull = unkShow2 and unkShow2.kind == "show" and #(unkShow2.items or {}) == 3
  and unkShow2.baseHp == 0 and unkShow2.windowPct == 15
  and model_set(unkShow2).u1 and model_set(unkShow2).u2 and model_set(unkShow2).k100
choose(unkAct2, unkSeq, "k100")
local unkRem2 = remove_pid(unkRem1, unkAct2)
local unkAct3, unkShow3 = actor_of(unkRem2)
local unkStillFull = unkShow3 and unkShow3.kind == "show"
  and #(unkShow3.items or {}) == 3 and unkShow3.baseHp == 0
local unkLastOk = unkAct3 ~= nil and choose(unkAct3, unkSeq, "u2") == true
local unkP1 = prepare_fields(unkAct1)
local unkP2 = prepare_fields(unkAct2)
local unkP3 = prepare_fields(unkAct3)
report("unknown_hp_first_no_window",
  unkFull and unkStillFull and unkLastOk and state_phase() == "countdown"
    and unkP1 and unkP2 and unkP3 and unkP1[1] == "u1" and unkP1[2] == "cfg_u1"
    and unkP2[1] == "k100" and unkP2[2] == "cfg_k100"
    and unkP3[1] == "u2" and unkP3[2] == "cfg_u2",
  string.format("first=%s second=%s last=%s phase=%s",
    tostring(unkFull), tostring(unkStillFull), tostring(unkLastOk), state_phase()))
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 5. Main player flow: personal shows, validation, turn order, per-pid
--    prepare, 26 fields, no roulette, race_start participants car.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local mainIds = { 0, 1, 2 }
local mainSeq = show_for(0).seq
local mainShows = { show_for(0), show_for(1), show_for(2) }
local actorsAtStart, personalOk, namesOk = 0, true, true
for pid = 0, 2 do
  local sh = mainShows[pid + 1]
  if sh.kind == "show" and sh.acting == "1" then actorsAtStart = actorsAtStart + 1 end
  if sh.kind ~= "show" or sh.version ~= 2 or sh.seconds ~= 30
    or sh.seq ~= mainSeq or sh.baseHp ~= 0 or sh.windowPct ~= 15
    or #(sh.items or {}) ~= 3 or sh.turnName == "" then
    personalOk = false
  end
  if sh.turnName ~= "" and sh.turnName ~= "Player" .. tostring(pid) then
    -- only the current player's sanitized name is in the payload
  end
end
local mainAct1 = actor_of(mainIds)
if mainAct1 and mainShows[mainAct1 + 1].turnName ~= "Player" .. tostring(mainAct1) then
  namesOk = false
end
local mainCardByModel = model_set(mainShows[1])
report("player_start_shows_picker_to_participants",
  state_phase() == "ready" and #show_events() == 3 and personalOk
    and actorsAtStart == 1 and namesOk and #mainIds == 3
    and (mainShows[1].raw ~= mainShows[2].raw
      or mainShows[1].raw ~= mainShows[3].raw
      or mainShows[2].raw ~= mainShows[3].raw),
  string.format("phase=%s shows=%d personal=%s actors=%d names=%s seq=%s",
    state_phase(), #show_events(), tostring(personalOk), actorsAtStart,
    tostring(namesOk), tostring(mainSeq)))

run_ticks(5)
report("player_picker_waits_before_deadline",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and event_count("ke_countdown") == 0 and #show_events() == 3,
  string.format("phase=%s prep=%d cd=%d shows=%d", state_phase(),
    event_count("ke_prepare"), event_count("ke_countdown"), #show_events()))

local mainNotTurn = mainAct1 == 0 and 1 or 0
local invalidAll = choose(mainNotTurn, mainSeq, "pessima") == false
  and choose(mainAct1, mainSeq + 1, "pessima") == false
  and choose(mainAct1, mainSeq, "not_a_model") == false
  and choose(9, mainSeq, "pessima") == false
  and ke_onSendCar(mainAct1, "garbage") == false
  and choose(mainAct1, mainSeq, "pessima|extra") == false
report("player_choice_invalid_ignored",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and hide_count(mainAct1) == 0 and invalidAll,
  string.format("phase=%s prep=%d hide=%d invalid=%s", state_phase(),
    event_count("ke_prepare"), hide_count(mainAct1), tostring(invalidAll)))

local mark1 = #events
local accepted1 = choose(mainAct1, mainSeq, "pessima") == true
report("player_choice_accept_hides_chosen",
  accepted1 and hide_count(mainAct1, mark1) == 1 and state_phase() == "ready"
    and event_count("ke_prepare") == 0,
  string.format("acc=%s hide=%d phase=%s prep=%d", tostring(accepted1),
    hide_count(mainAct1, mark1), state_phase(), event_count("ke_prepare")))

local mainRem1 = remove_pid(mainIds, mainAct1)
local mainAct2, mainShow2 = actor_of(mainRem1)
local showUpdateOk = mainShow2 and mainShow2.kind == "show" and mainShow2.seq == mainSeq
  and #(mainShow2.items or {}) == 3 and mainShow2.baseHp == 0
  and mainShow2.acting == "1" and mainShow2.turnName == "Player" .. tostring(mainAct2)
  and show_for(mainRem1[1] == mainAct2 and mainRem1[2] or mainRem1[1]).acting == "0"
report("player_choice_updates_remaining_show",
  showUpdateOk and show_for(mainAct2).kind == "show",
  string.format("act2=%s act=%s seq=%s items=%d base=%s name=%s",
    tostring(mainAct2), tostring(mainShow2 and mainShow2.acting),
    tostring(mainShow2 and mainShow2.seq), #((mainShow2 and mainShow2.items) or {}),
    tostring(mainShow2 and mainShow2.baseHp), tostring(mainShow2 and mainShow2.turnName)))

local dupOk = choose(mainAct1, mainSeq, "covet") == false
  and hide_count(mainAct1) == 1
  and choose(mainNotTurn == mainAct1 and mainAct2 or mainNotTurn, mainSeq, "grand") == false
report("player_duplicate_choice_ignored",
  dupOk and state_phase() == "ready" and event_count("ke_prepare") == 0,
  string.format("dup=%s hide=%d phase=%s prep=%d", tostring(dupOk),
    hide_count(mainAct1), state_phase(), event_count("ke_prepare")))

local mark2 = #events
local accepted2 = choose(mainAct2, mainSeq, "grand") == true
report("player_partial_choice_waits",
  accepted2 and state_phase() == "ready" and event_count("ke_prepare") == 0
    and hide_count(mainAct2, mark2) == 1,
  string.format("acc=%s phase=%s prep=%d hide2=%d", tostring(accepted2),
    state_phase(), event_count("ke_prepare"), hide_count(mainAct2, mark2)))

local mainRem2 = remove_pid(mainRem1, mainAct2)
local mainAct3 = actor_of(mainRem2)
local accepted3 = choose(mainAct3, mainSeq, "covet") == true
report("player_all_chosen_starts_countdown",
  accepted3 and state_phase() == "countdown" and event_count("ke_prepare", 0) == 1
    and event_count("ke_prepare", 1) == 1 and event_count("ke_prepare", 2) == 1
    and event_count("ke_roulette") == 0,
  string.format("acc=%s phase=%s prep=%d/%d/%d roulette=%d", tostring(accepted3),
    state_phase(), event_count("ke_prepare", 0), event_count("ke_prepare", 1),
    event_count("ke_prepare", 2), event_count("ke_roulette")))

local mainModelByPid = {
  [mainAct1] = "pessima", [mainAct2] = "grand", [mainAct3] = "covet",
}
local mainNameByPid = {
  pessima = "Ibishu Pessima", grand = "Grand", covet = "Ibishu Covet",
}
local prepOk, prepDetail = true, {}
for pid = 0, 2 do
  local parts = prepare_fields(pid)
  local model = mainModelByPid[pid]
  local card = mainCardByModel[model]
  if not parts or #parts ~= 26 or parts[1] ~= model or parts[2] ~= card.config
    or parts[4] ~= mainNameByPid[model] then
    prepOk = false
  end
  prepDetail[#prepDetail + 1] = pid .. ":" .. tostring(parts and parts[1])
    .. "/" .. tostring(parts and parts[2]) .. "/" .. tostring(parts and parts[4])
end
report("player_prepare_per_model_26_fields",
  prepOk and all_prepare_26({ 0, 1, 2 }), table.concat(prepDetail, " "))

local racingOk = to_racing(20)
local heatStartLine = last_log_event("race_start") or ""
local startCarsOk = racingOk
for pid = 0, 2 do
  local needle = string.format('"pid":%d,"name":"Player%d","car":"%s"',
    pid, pid, mainNameByPid[mainModelByPid[pid]])
  if not heatStartLine:find(needle, 1, true) then startCarsOk = false end
end
local allHidden = hide_count(0) >= 1 and hide_count(1) >= 1 and hide_count(2) >= 1
report("player_race_start_participants_car",
  startCarsOk and allHidden and event_count("ke_roulette") == 0,
  heatStartLine)
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 6. Per-turn timeout 30s: auto card from current list, next turn, last turn
--    finishes; fixed card configs, 26 fields, hide for everyone.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
reset_logs()
start_race()
local toIds = { 0, 1, 2 }
local toAct1, toShow1 = actor_of(toIds)
local toSeq = toShow1.seq
local toCard = model_set(toShow1)
local toMark = #events
run_ticks(29)
report("timeout_not_early",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and hide_count(toAct1, toMark) == 0,
  string.format("phase=%s prep=%d hide=%d", state_phase(),
    event_count("ke_prepare"), hide_count(toAct1, toMark)))
run_ticks(1)
local toRem1 = remove_pid(toIds, toAct1)
local toAct2, toShow2 = actor_of(toRem1)
local timeout1Ok = hide_count(toAct1, toMark) == 1
  and state_phase() == "ready" and event_count("ke_prepare") == 0
  and toShow2 and toShow2.kind == "show" and toShow2.seq == toSeq
  and toShow2.acting == "1" and toShow2.seconds == 30
  and toAct2 ~= toAct1 and #(toShow2.items or {}) == 3
  and sent_contains("не выбрал")
report("timeout_turn_auto_grants_and_passes_turn",
  timeout1Ok and #toRem1 == 2,
  string.format("hide=%d act2=%s seq=%s secs=%s items=%d chat=%s", hide_count(toAct1, toMark),
    tostring(toAct2), tostring(toShow2 and toShow2.seq), tostring(toShow2 and toShow2.seconds),
    #((toShow2 and toShow2.items) or {}), tostring(sent_contains("не выбрал"))))

local toPick2 = choose(toAct2, toSeq, "pessima") == true
local toRem2 = remove_pid(toRem1, toAct2)
local toAct3, toShow3 = actor_of(toRem2)
local timeout3Mark = #events
run_ticks(30)
local toP1 = prepare_fields(toAct1)
local toP2 = prepare_fields(toAct2)
local toP3 = prepare_fields(toAct3)
local timedOutCardsOk = toP1 and toP2 and toP3
  and toP2[1] == "pessima" and toP2[2] == "cfg_pessima"
  and toP1[2] == (toCard[toP1[1]] and toCard[toP1[1]].config)
  and toP3[2] == (toCard[toP3[1]] and toCard[toP3[1]].config)
  and toCard[toP1[1]] ~= nil and toCard[toP3[1]] ~= nil
report("timeout_last_turn_finishes_with_cards",
  toPick2 and state_phase() == "countdown" and timedOutCardsOk
    and all_prepare_26({ 0, 1, 2 })
    and hide_count(toAct3, timeout3Mark) >= 1
    and event_count("ke_roulette") == 0,
  string.format("pick2=%s phase=%s p1=%s/%s p2=%s/%s p3=%s/%s roulette=%d",
    tostring(toPick2), state_phase(), tostring(toP1 and toP1[1]), tostring(toP1 and toP1[2]),
    tostring(toP2 and toP2[1]), tostring(toP2 and toP2[2]),
    tostring(toP3 and toP3[1]), tostring(toP3 and toP3[2]), event_count("ke_roulette")))
report("timeout_prepare_26_fields",
  all_prepare_26({ 0, 1, 2 }), "prepare fields mismatch")
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 7. Ready-check ordering: picker starts only after all ready / timeout.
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
local readyAct1, readyShow = actor_of({ 0, 1 })
report("ready_all_starts_picker",
  state_phase() == "ready" and #show_events() == 2 and readyShow.kind == "show"
    and #(readyShow.items or {}) == 3 and event_count("ke_prepare") == 0,
  string.format("phase=%s shows=%d items=%d prep=%d", state_phase(),
    #show_events(), #(readyShow.items or {}), event_count("ke_prepare")))
run_ticks(10)
report("ready_picker_survives_old_deadline",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and #show_events() == 2,
  string.format("phase=%s prep=%d shows=%d", state_phase(),
    event_count("ke_prepare"), #show_events()))
local readyOther = readyAct1 == 0 and 1 or 0
choose(readyAct1, readyShow.seq, "covet")
choose(readyOther, readyShow.seq, "grand")
local readyP1 = prepare_fields(readyAct1)
local readyP2 = prepare_fields(readyOther)
report("ready_picker_finishes_to_countdown",
  state_phase() == "countdown" and readyP1 and readyP2
    and readyP1[1] == "covet" and readyP1[2] == "cfg_covet"
    and readyP2[1] == "grand" and readyP2[2] == "cfg_grand"
    and event_count("ke_roulette") == 0,
  string.format("phase=%s p1=%s p2=%s", state_phase(),
    tostring(readyP1 and readyP1[1]), tostring(readyP2 and readyP2[1])))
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
local readyTimeoutAct = actor_of({ 0, 1 })
local readyTimeoutSeq = show_for(readyTimeoutAct).seq
local readyTimeoutOther = readyTimeoutAct == 0 and 1 or 0
choose(readyTimeoutAct, readyTimeoutSeq, "covet")
choose(readyTimeoutOther, readyTimeoutSeq, "pessima")
report("ready_timeout_picker_finishes_two_participants",
  state_phase() == "countdown" and event_count("ke_prepare", 0) == 1
    and event_count("ke_prepare", 1) == 1 and event_count("ke_prepare", 2) == 0
    and participant_count() == 2,
  string.format("phase=%s prep=%d/%d/%d count=%d", state_phase(),
    event_count("ke_prepare", 0), event_count("ke_prepare", 1),
    event_count("ke_prepare", 2), participant_count()))
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 8. Disconnect: current -> next turn (no auto-pick), non-current -> update
--    show without resetting deadline, chosen remaining finishes, all cancels.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
reset_logs()
start_race()
local dcIds = { 0, 1, 2 }
local dcAct1, dcShow1 = actor_of(dcIds)
local dcSeq = dcShow1.seq
local dcRem = remove_pid(dcIds, dcAct1)
advance(5)
players[dcAct1] = nil
ke_onPlayerDisconnect(dcAct1)
local dcAct2, dcShow2 = actor_of(dcRem)
report("disconnect_current_passes_turn_no_autopick",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and participant_count() == 2 and not has_participant(dcAct1)
    and dcAct2 ~= nil and dcAct2 ~= dcAct1 and dcShow2.kind == "show"
    and dcShow2.acting == "1" and dcShow2.seq == dcSeq and dcShow2.seconds == 30
    and dcShow2.turnName == "Player" .. tostring(dcAct2),
  string.format("phase=%s prep=%d count=%d act2=%s secs=%s name=%s",
    state_phase(), event_count("ke_prepare"), participant_count(), tostring(dcAct2),
    tostring(dcShow2 and dcShow2.seconds), tostring(dcShow2 and dcShow2.turnName)))
local dcAct3 = remove_pid(dcRem, dcAct2)[1]
choose(dcAct2, dcSeq, "covet")
choose(dcAct3, dcSeq, "pessima")
report("disconnect_current_finishes_remaining",
  state_phase() == "countdown"
    and event_count("ke_prepare", dcAct1) == 0
    and event_count("ke_prepare", dcAct2) == 1
    and event_count("ke_prepare", dcAct3) == 1
    and participant_count() == 2,
  string.format("phase=%s prep=%d/%d/%d count=%d", state_phase(),
    event_count("ke_prepare", dcAct1), event_count("ke_prepare", dcAct2),
    event_count("ke_prepare", dcAct3), participant_count()))
stop_all()

write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
reset_logs()
start_race()
local ncIds = { 0, 1, 2 }
local ncAct1, ncShow1 = actor_of(ncIds)
local ncSeq = ncShow1.seq
local ncNonActor = ncIds[1] == ncAct1 and ncIds[3] or ncIds[1]
if ncNonActor == ncAct1 then ncNonActor = ncIds[2] end
local ncRemain = remove_pid(ncIds, ncNonActor)
advance(5)
players[ncNonActor] = nil
ke_onPlayerDisconnect(ncNonActor)
local ncActAfter, ncShowAfter = actor_of(ncRemain)
report("disconnect_non_current_updates_show_keeps_deadline",
  state_phase() == "ready" and event_count("ke_prepare") == 0
    and participant_count() == 2 and not has_participant(ncNonActor)
    and ncActAfter == ncAct1 and ncShowAfter.kind == "show"
    and ncShowAfter.acting == "1" and ncShowAfter.seq == ncSeq
    and ncShowAfter.seconds == 25,
  string.format("phase=%s count=%d act=%s/%s secs=%s", state_phase(),
    participant_count(), tostring(ncAct1), tostring(ncActAfter),
    tostring(ncShowAfter and ncShowAfter.seconds)))
local ncOther = ncRemain[1] == ncAct1 and ncRemain[2] or ncRemain[1]
choose(ncAct1, ncSeq, "covet")
choose(ncOther, ncSeq, "pessima")
report("disconnect_non_current_finishes_remaining",
  state_phase() == "countdown" and event_count("ke_prepare", ncNonActor) == 0
    and event_count("ke_prepare", ncAct1) == 1
    and event_count("ke_prepare", ncOther) == 1,
  string.format("phase=%s prep=%d/%d/%d", state_phase(),
    event_count("ke_prepare", ncNonActor), event_count("ke_prepare", ncAct1),
    event_count("ke_prepare", ncOther)))
stop_all()

write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
reset_logs()
start_race()
local dcChosenIds = { 0, 1, 2 }
local dcChAct1, dcChShow1 = actor_of(dcChosenIds)
local dcChSeq = dcChShow1.seq
choose(dcChAct1, dcChSeq, "covet")
local dcChRem1 = remove_pid(dcChosenIds, dcChAct1)
local dcChAct2 = actor_of(dcChRem1)
choose(dcChAct2, dcChSeq, "pessima")
local dcChLast = remove_pid(dcChRem1, dcChAct2)[1]
players[dcChLast] = nil
ke_onPlayerDisconnect(dcChLast)
report("disconnect_chosen_remaining_finishes_picker",
  state_phase() == "countdown" and event_count("ke_prepare", dcChAct1) == 1
    and event_count("ke_prepare", dcChAct2) == 1
    and event_count("ke_prepare", dcChLast) == 0
    and participant_count() == 2,
  string.format("phase=%s prep=%d/%d/%d count=%d", state_phase(),
    event_count("ke_prepare", dcChAct1), event_count("ke_prepare", dcChAct2),
    event_count("ke_prepare", dcChLast), participant_count()))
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

end
do
-- ---------------------------------------------------------------------------
-- 9. Cancel / stop / format change / new start / roll / map change hide.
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
local oldSeq = show_for(0).seq
local newMark = #events
start_race()
local newSeq = show_for(0).seq
local newShows = 0
for i = newMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_car_pick" and tostring(ev.data):sub(1, 5) == "show|" then
    newShows = newShows + 1
  end
end
local newHide0 = hide_count(0, newMark)
local newHide1 = hide_count(1, newMark)
local oldSeqIgnored = choose(0, oldSeq, "covet") == false
  and state_phase() == "ready" and event_count("ke_prepare") == 0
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

end
do
-- ---------------------------------------------------------------------------
-- 10. Late join: random car in player mode, old roulette path in random mode.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1 })
reset_logs()
start_race()
local lateIds = { 0, 1 }
local lateAct1, lateShow1 = actor_of(lateIds)
choose(lateAct1, lateShow1.seq, "covet")
local lateAct2 = remove_pid(lateIds, lateAct1)[1]
choose(lateAct2, lateShow1.seq, "pessima")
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
    and randomLateParts[1] == "covet",
  string.format("model=%s default=%s", tostring(randomLateParts and randomLateParts[1]),
    tostring(randomModel)))
local lateRoulette = 0
for i = randomLateMark + 1, #events do
  local ev = events[i]
  if ev.event == "ke_roulette" and ev.pid == 2 then lateRoulette = lateRoulette + 1 end
end
report("late_join_random_mode_sends_roulette", lateRoulette >= 1, tostring(lateRoulette))
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 11. heat_final: heat/single picker, final keeps finalist cars, no picker.
-- ---------------------------------------------------------------------------
write_pool("covet|Ibishu Covet|cfg_covet\npessima|Ibishu Pessima|cfg_pessima\n"
  .. "grand|Grand|cfg_grand\netk|ETK|cfg_etk\n")
write_settings({ car_pick_mode = "player", format = "heat_final" })
set_world({ 0, 1, 2, 3 })
stop_all()
reset_logs()
start_race()
local hfIds = { 0, 1, 2, 3 }
local hfAct1, hfShow = actor_of(hfIds)
local hfSeq = hfShow.seq
local hfModels = { "covet", "pessima", "grand", "etk" }
local hfNames = {
  covet = "Ibishu Covet", pessima = "Ibishu Pessima",
  grand = "Grand", etk = "ETK",
}
local hfConfig = {
  covet = "cfg_covet", pessima = "cfg_pessima",
  grand = "cfg_grand", etk = "cfg_etk",
}
local hfRem = hfIds
local hfPidModel = {}
for _, model in ipairs(hfModels) do
  local act = actor_of(hfRem)
  if act then
    choose(act, hfSeq, model)
    hfPidModel[act] = model
    hfRem = remove_pid(hfRem, act)
  end
end
local hfPrepOk = state_phase() == "countdown"
for pid = 0, 3 do
  local parts = prepare_fields(pid)
  local model = hfPidModel[pid]
  if not parts or #parts ~= 26 or not model or parts[1] ~= model
    or parts[2] ~= hfConfig[model] then
    hfPrepOk = false
  end
end
report("heat_final_heat_picker_cars",
  hfPrepOk and #(hfShow.items or {}) == 4 and #hfRem == 0,
  string.format("phase=%s items=%d remaining=%d p0=%s/%s p1=%s/%s",
    state_phase(), #(hfShow.items or {}), #hfRem,
    tostring(prepare_fields(0) and prepare_fields(0)[1]),
    tostring(prepare_fields(0) and prepare_fields(0)[2]),
    tostring(prepare_fields(1) and prepare_fields(1)[1]),
    tostring(prepare_fields(1) and prepare_fields(1)[2])))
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
local finalModel0, finalModel1 = hfPidModel[0], hfPidModel[1]
report("heat_final_final_keeps_cars_no_picker",
  hfIntermission and state_phase() == "countdown"
    and #show_events() == 0 and event_count("ke_roulette") == 0
    and finalP0 and #finalP0 == 26 and finalP0[1] == finalModel0
    and finalP0[2] == hfConfig[finalModel0]
    and finalP1 and #finalP1 == 26 and finalP1[1] == finalModel1
    and finalP1[2] == hfConfig[finalModel1]
    and event_count("ke_prepare", 2) == 0 and event_count("ke_prepare", 3) == 0,
  string.format("inter=%s phase=%s shows=%d roulette=%d p0=%s/%s p1=%s/%s prep2=%d",
    tostring(hfIntermission), state_phase(), #show_events(), event_count("ke_roulette"),
    tostring(finalP0 and finalP0[1]), tostring(finalP0 and finalP0[2]),
    tostring(finalP1 and finalP1[1]), tostring(finalP1 and finalP1[2]),
    event_count("ke_prepare", 2)))
local finalStart = last_log_event("race_start") or ""
report("heat_final_final_race_start_cars",
  finalStart:find('"stage":"final"', 1, true) ~= nil
    and finalStart:find(string.format('"pid":0,"name":"Player0","car":"%s"',
      hfNames[finalModel0]), 1, true) ~= nil
    and finalStart:find(string.format('"pid":1,"name":"Player1","car":"%s"',
      hfNames[finalModel1]), 1, true) ~= nil,
  finalStart)
stop_all()

write_pool(mp3_pool())
write_settings({ car_pick_mode = "player", format = "heat_final" })
set_world({ 0, 1 })
reset_logs()
start_race()
local singleAct1, singleShow = actor_of({ 0, 1 })
local singleAct2 = singleAct1 == 0 and 1 or 0
choose(singleAct1, singleShow.seq, "covet")
choose(singleAct2, singleShow.seq, "pessima")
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

end
do
-- ---------------------------------------------------------------------------
-- 12. Abilities use the participant's car model, not the global default.
-- ---------------------------------------------------------------------------
write_pool("covet|Ibishu Covet|cfg_covet\npessima|Ibishu Pessima|cfg_pessima\n")
write_classes("covet|passenger\npessima|truck\n")
write_settings({ car_pick_mode = "player", powerup_mode = "abilities" })
set_world({ 0, 1 })
reset_logs()
start_race()
local abAct1, abShow = actor_of({ 0, 1 })
local abAct2 = abAct1 == 0 and 1 or 0
choose(abAct1, abShow.seq, "covet")
choose(abAct2, abShow.seq, "pessima")
reset_logs()
to_racing(20)
local pidCovet, pidPessima = abAct1, abAct2
local abRosterC = last_event_data("ke_ability_roster", pidCovet) or ""
local abRosterP = last_event_data("ke_ability_roster", pidPessima) or ""
ke_onAbilityStateReq(pidCovet, "")
ke_onAbilityStateReq(pidPessima, "")
local abReqC = last_event_data("ke_ability_roster", pidCovet) or ""
local abReqP = last_event_data("ke_ability_roster", pidPessima) or ""
report("ability_roster_uses_participant_model",
  state_phase() == "racing"
    and abRosterC:sub(1, 10) == "passenger|" and abRosterP:sub(1, 6) == "truck|"
    and abReqC:sub(1, 10) == "passenger|" and abReqP:sub(1, 6) == "truck|",
  string.format("goC=%s goP=%s reqC=%s reqP=%s",
    abRosterC:sub(1, 20), abRosterP:sub(1, 20), abReqC:sub(1, 20), abReqP:sub(1, 20)))
reset_logs()
ke_onUseAbility(pidCovet, "5")
local passengerTrampoline = last_event_data("ke_ability_effect", pidCovet)
ke_onUseAbility(pidPessima, "4")
local truckTrampoline = last_event_data("ke_ability_effect", pidPessima)
report("ability_use_uses_participant_model",
  passengerTrampoline == "trampoline" and truckTrampoline == "trampoline"
    and event_count("ke_target_debuff") == 0,
  string.format("c=%s p=%s debuffs=%d", tostring(passengerTrampoline),
    tostring(truckTrampoline), event_count("ke_target_debuff")))
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 13. swap_car updates the participant car and later recovery ke_prepare.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player", powerup_mode = "arcade" })
set_world({ 0, 1 })
reset_logs()
start_race()
local swapAct1, swapShow = actor_of({ 0, 1 })
local swapAct2 = swapAct1 == 0 and 1 or 0
choose(swapAct1, swapShow.seq, "covet")
choose(swapAct2, swapShow.seq, "pessima")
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

end
do
-- ---------------------------------------------------------------------------
-- 13b. A2 frozen car_pick_mode: switching during an active picker, before the
--      heat_final final, and A9 retry-keep in player mode + clearCarSelection.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1, 2 })
stop_all()
reset_logs()
start_race()
local fzpIds = { 0, 1, 2 }
local fzpAct1, fzpShow = actor_of(fzpIds)
local fzpSeq = fzpShow.seq
local fzpOk1 = choose(fzpAct1, fzpSeq, "pessima") == true
send_cmd("SET_CAR_PICK_MODE|vote")
local fzpModeNow = state_pick_mode()
local fzpRem1 = remove_pid(fzpIds, fzpAct1)
local fzpAct2 = actor_of(fzpRem1)
local fzpStill = state_phase() == "ready" and show_for(fzpAct2).kind == "show"
local fzpOk2 = fzpAct2 ~= nil and choose(fzpAct2, fzpSeq, "grand") == true
local fzpRem2 = remove_pid(fzpRem1, fzpAct2)
local fzpAct3 = actor_of(fzpRem2)
local fzpOk3 = fzpAct3 ~= nil and choose(fzpAct3, fzpSeq, "covet") == true
local fzpModelByPid = {
  [fzpAct1] = "pessima", [fzpAct2] = "grand", [fzpAct3] = "covet",
}
local fzpCfg = { pessima = "cfg_pessima", grand = "cfg_grand", covet = "cfg_covet" }
local fzpPrepOk = state_phase() == "countdown"
for pid = 0, 2 do
  local parts = prepare_fields(pid)
  local model = fzpModelByPid[pid]
  if not parts or #parts ~= 26 or not model or parts[1] ~= model
    or parts[2] ~= fzpCfg[model] then
    fzpPrepOk = false
  end
end
report("mode_switch_during_picker_keeps_player_choices",
  fzpModeNow == "vote" and fzpOk1 and fzpOk2 and fzpOk3 and fzpStill
    and fzpPrepOk and event_count("ke_roulette") == 0
    and event_count("ke_car_vote") == 0,
  string.format("mode=%s picks=%s/%s/%s still=%s prepOk=%s phase=%s roulette=%d vote=%d",
    fzpModeNow, tostring(fzpOk1), tostring(fzpOk2), tostring(fzpOk3),
    tostring(fzpStill), tostring(fzpPrepOk), state_phase(),
    event_count("ke_roulette"), event_count("ke_car_vote")))
stop_all()

reset_logs()
start_race()
local fzpNextShow = last_event("ke_car_vote")
local fzpNext = #show_events() == 0 and fzpNextShow ~= nil
  and tostring(fzpNextShow.data or ""):sub(1, 5) == "show|"
  and state_phase() == "ready" and state_pick_mode() == "vote"
report("mode_switch_during_picker_applies_next_launch",
  fzpNext,
  string.format("phase=%s mode=%s pickerShows=%d vote=%s",
    state_phase(), state_pick_mode(), #show_events(),
    tostring(fzpNextShow and fzpNextShow.data and tostring(fzpNextShow.data):sub(1, 5))))
stop_all()
send_cmd("SET_CAR_PICK_MODE|player")

-- Route retry in player mode reuses car_by_pid/prepare and does not reopen
-- the picker or start a vote.
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1 })
stop_all()
send_cmd("SET_CAR_PICK_MODE|player")
reset_logs()
start_race()
local prIds = { 0, 1 }
local prAct1, prShow = actor_of(prIds)
local prAct2 = prAct1 == 0 and 1 or 0
choose(prAct1, prShow.seq, "pessima")
choose(prAct2, prShow.seq, "grand")
local prP0 = prepare_fields(0)
local prP1 = prepare_fields(1)
local prModel = { [prAct1] = "pessima", [prAct2] = "grand" }
local prCfg = { pessima = "cfg_pessima", grand = "cfg_grand" }
local prBeforeOk = state_phase() == "countdown" and prP0 and prP1
  and #prP0 == 26 and #prP1 == 26
  and prP0[1] == prModel[0] and prP1[1] == prModel[1]
local prSeed0, prSeed1 = prP0 and prP0[3], prP1 and prP1[3]
reset_logs()
ke_onSprintUnavailable(0, "100|400")
local prPick = last_event("ke_pick_random_finish")
local prPickOk = prPick ~= nil
if prPick then
  ke_onSendPos(prPick.pid, "10.00|20.00|30.00|Player Retry Finish")
end
local prAfter0 = prepare_fields(0)
local prAfter1 = prepare_fields(1)
local prVotes = event_count("ke_car_vote")
report("route_retry_reuses_player_cars_no_picker",
  prBeforeOk and prPickOk and state_phase() == "countdown"
    and prAfter0 and prAfter1 and #prAfter0 == 26 and #prAfter1 == 26
    and prAfter0[1] == prModel[0] and prAfter0[2] == prCfg[prModel[0]]
    and prAfter0[3] == prSeed0
    and prAfter1[1] == prModel[1] and prAfter1[2] == prCfg[prModel[1]]
    and prAfter1[3] == prSeed1
    and #show_events() == 0 and event_count("ke_roulette") == 0
    and prVotes == 0,
  string.format("before=%s pick=%s phase=%s p0=%s/%s seed=%s/%s p1=%s/%s seed=%s/%s shows=%d roulette=%d votes=%d",
    tostring(prBeforeOk), tostring(prPickOk), state_phase(),
    tostring(prAfter0 and prAfter0[1]), tostring(prAfter0 and prAfter0[2]),
    tostring(prAfter0 and prAfter0[3]), tostring(prSeed0),
    tostring(prAfter1 and prAfter1[1]), tostring(prAfter1 and prAfter1[2]),
    tostring(prAfter1 and prAfter1[3]), tostring(prSeed1),
    #show_events(), event_count("ke_roulette"), prVotes))
stop_all()

-- clearCarSelection hides and clears an active picker.
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
set_world({ 0, 1 })
stop_all()
send_cmd("SET_CAR_PICK_MODE|player")
reset_logs()
start_race()
local cpClearShow = show_for(0)
local cpClearMark = #events
KE.clearCarSelection(true)
local cpClearStale = choose(0, cpClearShow.seq, "covet")
report("clear_car_selection_clears_picker_and_hides",
  hide_count(0, cpClearMark) >= 1 and hide_count(1, cpClearMark) >= 1
    and cpClearStale == false and state_phase() == "ready",
  string.format("hide=%d/%d stale=%s phase=%s",
    hide_count(0, cpClearMark), hide_count(1, cpClearMark),
    tostring(cpClearStale), state_phase()))
stop_all()

-- heat_final final keeps the frozen player mode even after a switch to random.
write_pool("covet|Ibishu Covet|cfg_covet\npessima|Ibishu Pessima|cfg_pessima\n"
  .. "grand|Grand|cfg_grand\netk|ETK|cfg_etk\n")
write_settings({ car_pick_mode = "player", format = "heat_final" })
set_world({ 0, 1, 2, 3 })
stop_all()
send_cmd("SET_CAR_PICK_MODE|player")
reset_logs()
start_race()
local hffIds = { 0, 1, 2, 3 }
local hffModels = { "covet", "pessima", "grand", "etk" }
local hffCfg = {
  covet = "cfg_covet", pessima = "cfg_pessima",
  grand = "cfg_grand", etk = "cfg_etk",
}
local hffRem = hffIds
local hffPidModel = {}
local hffShow = show_for(0)
local hffSeq = hffShow.seq
for _, model in ipairs(hffModels) do
  local act = actor_of(hffRem)
  if act then
    choose(act, hffSeq, model)
    hffPidModel[act] = model
    hffRem = remove_pid(hffRem, act)
  end
end
local hffHeatOk = state_phase() == "countdown"
to_racing(20)
arrive(0, 6)
arrive(1, 1)
arrive(2, 1)
arrive(3, 1)
local hffInter = state_phase() == "intermission"
send_cmd("SET_CAR_PICK_MODE|random")
local hffModeNow = state_pick_mode()
reset_logs()
advance(10)
ke_onTick()
local hffP0 = prepare_fields(0)
local hffP1 = prepare_fields(1)
report("heat_final_final_freezes_player_mode_after_switch",
  hffHeatOk and hffInter and hffModeNow == "random"
    and state_phase() == "countdown"
    and hffP0 and hffP1 and #hffP0 == 26 and #hffP1 == 26
    and hffP0[1] == hffPidModel[0] and hffP0[2] == hffCfg[hffPidModel[0]]
    and hffP1[1] == hffPidModel[1] and hffP1[2] == hffCfg[hffPidModel[1]]
    and #show_events() == 0 and event_count("ke_roulette") == 0
    and event_count("ke_car_vote") == 0,
  string.format("heat=%s inter=%s mode=%s phase=%s p0=%s/%s p1=%s/%s shows=%d roulette=%d vote=%d",
    tostring(hffHeatOk), tostring(hffInter), hffModeNow, state_phase(),
    tostring(hffP0 and hffP0[1]), tostring(hffP0 and hffP0[2]),
    tostring(hffP1 and hffP1[1]), tostring(hffP1 and hffP1[2]),
    #show_events(), event_count("ke_roulette"), event_count("ke_car_vote")))
stop_all()
send_cmd("SET_CAR_PICK_MODE|player")

end

do
-- ---------------------------------------------------------------------------
-- 14. Map change (CLEAR_FINISH) hides an active picker.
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
stop_all()

end
do
-- ---------------------------------------------------------------------------
-- 15. No regression for randomFor / pickForModel / choices / pickOptions.
-- ---------------------------------------------------------------------------
write_pool(mp3_pool())
write_settings({ car_pick_mode = "player" })
local ch = KE.carPool.choices("sprint", nil, 40)
local chModels = {}
for _, item in ipairs(ch) do chModels[item.wireModel] = item.wireName end
local pfModel, pfName, pfCfg, pfSeed = KE.carPool.pickForModel("covet", "sprint", nil)
local rfOk, rfDetail = true, {}
local rfVariety = {}
for i = 1, 24 do
  local m, n, c, s = KE.carPool.randomFor("sprint", nil, i)
  if not m or not CONFIG_BY_MODEL[m] or CONFIG_BY_MODEL[m] ~= c
    or not tonumber(s) or tonumber(s) < 1 or tonumber(s) > 999999 or not n then
    rfOk = false
  end
  rfVariety[tostring(m)] = true
  if i <= 3 then rfDetail[#rfDetail + 1] = tostring(m) .. "/" .. tostring(c) end
end
local varietyCount = 0
for _ in pairs(rfVariety) do varietyCount = varietyCount + 1 end
local opts = KE.carPool.pickOptions("sprint", nil, 40)
local optOk = #opts == 3
for _, opt in ipairs(opts) do
  local fields = split_pipe(opt.wireItem)
  if #fields ~= 12 or opt.config ~= CONFIG_BY_MODEL[opt.model]
    or not tonumber(opt.seed) or opt.seed < 1 or opt.seed > 999999 then
    optOk = false
  end
end
report("random_helpers_no_regression",
  #ch == 3 and chModels.covet == "Ibishu Covet" and chModels.pessima == "Ibishu Pessima"
    and chModels.grand == "Grand" and pfModel == "covet" and pfName == "Ibishu Covet"
    and pfCfg == "cfg_covet" and tonumber(pfSeed) and tonumber(pfSeed) >= 1
    and rfOk and rfDetail[1] ~= nil and optOk and varietyCount >= 1,
  string.format("choices=%d pf=%s/%s/%s/%s rfOk=%s variety=%d opts=%d optOk=%s rf=%s",
    #ch, tostring(pfModel), tostring(pfName), tostring(pfCfg), tostring(pfSeed),
    tostring(rfOk), varietyCount, #opts, tostring(optOk), table.concat(rfDetail, ",")))

end
_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
_G.prints_text = table.concat(printed, "\n")
