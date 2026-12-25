-- Loads the real server plugin with a mock BeamMP API and exercises player
-- race proposals based on runtime/race_configs.json: config list payload,
-- random built-in choice, the 11-field show payload, the race_request.json
-- dashboard handoff, pending locks and result handling. Run from a temporary
-- directory with Resources/Server/KunetskaEvents/{main.lua,admins.txt,
-- finish_point.txt, active_pool.txt,settings.txt} and a writable runtime/.

local fake_now = 1000000
os.time = function() return fake_now end
local function advance(seconds) fake_now = fake_now + seconds end

local players = { [1] = "Player1", [2] = "Player2" }
local events = {}
local sent = {}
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
  SendChatMessage = function(pid, msg)
    sent[#sent + 1] = { pid = pid, msg = tostring(msg) }
  end,
  TriggerClientEvent = function(pid, event, data)
    events[#events + 1] = { pid = pid, event = event, data = data }
  end,
  GetPlayerIdentifiers = function(pid)
    -- Deliberately not the admin id from admins.txt (999999): ordinary
    -- players must be able to propose every available race config.
    return { beammp = tostring(300000 + tonumber(pid or 0)), ip = "10.0.0." .. tostring(pid) }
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
-- Minimal decoder for the flat race_configs.json fixture written below.
Util = {
  JsonDecode = function(raw)
    if type(raw) ~= "string" or not raw:find('"configs"', 1, true) then
      return false, "no json"
    end
    local body = raw:match('"configs"%s*:%s*%[(.*)%]')
    if not body then return false, "no configs" end
    local configs = {}
    local index = 1
    while true do
      local startPos = body:find("{", index, true)
      if not startPos then break end
      local endPos = body:find("}", startPos, true)
      if not endPos then break end
      local obj = body:sub(startPos + 1, endPos - 1)
      local function strField(name)
        return obj:match('"' .. name .. '"%s*:%s*"([^"]*)"')
      end
      local builtinRaw = obj:match('"builtin"%s*:%s*(%a+)')
      configs[#configs + 1] = {
        id = strField("id") or "",
        name = strField("name") or "",
        name_en = strField("name_en") or "",
        format = strField("format") or "",
        builtin = builtinRaw == "true",
        summary = strField("summary") or "",
        summary_en = strField("summary_en") or "",
      }
      index = endPos + 1
    end
    return { configs = configs }
  end,
}
print = function() end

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
  local f = io.open(path, "r")
  if not f then return "" end
  local content = f:read("*all") or ""
  f:close()
  return content
end

local function write_file(path, content)
  local f = assert(io.open(path, "w"))
  f:write(content)
  f:close()
end

local function split(text, sep)
  local out = {}
  local start = 1
  local s = tostring(text or "")
  while true do
    local pos = s:find(sep, start, true)
    if not pos then
      out[#out + 1] = s:sub(start)
      break
    end
    out[#out + 1] = s:sub(start, pos - 1)
    start = pos + 1
  end
  return out
end

local function reset_world(ids)
  players = {}
  vehicles = {}
  for _, pid in ipairs(ids) do
    players[pid] = "Player" .. tostring(pid)
    vehicles[pid] = {
      pos = { x = pid * 10, y = 0, z = 0 },
      vel = { x = 0, y = 0, z = 0 },
    }
  end
end

local function reset_logs()
  events = {}
  sent = {}
end

local function last_event(name, pid)
  for i = #events, 1, -1 do
    local e = events[i]
    if e.event == name and (pid == nil or e.pid == pid) then return e end
  end
  return nil
end

local function event_count(name)
  local n = 0
  for _, e in ipairs(events) do
    if e.event == name then n = n + 1 end
  end
  return n
end

local function chat_any(needle, pid)
  for _, item in ipairs(sent) do
    if (pid == nil or item.pid == pid) and item.msg:find(needle, 1, true) then return true end
  end
  return false
end

local CONFIGS_JSON = [[
{"configs":[
  {"id":"builtin:sprint","name":"Спринт","name_en":"Sprint","format":"sprint","builtin":true,"summary":"Гонка до финиша","summary_en":"Point-to-point"},
  {"id":"builtin:rally","name":"Ралли","name_en":"Rally","format":"rally","builtin":true,"summary":"Гравий или асфальт","summary_en":"Gravel or asphalt"},
  {"id":"builtin:ring","name":"Кольцо","name_en":"Ring","format":"ring","builtin":true,"summary":"2–5 кругов","summary_en":"2–5 laps"},
  {"id":"builtin:drag","name":"Драг","name_en":"Drag","format":"drag","builtin":true,"summary":"Прямая","summary_en":"Straight"},
  {"id":"builtin:derby","name":"Дерби","name_en":"Derby","format":"derby","builtin":true,"summary":"Таран","summary_en":"Demolition"},
  {"id":"builtin:heat_final","name":"Хит + финал","name_en":"Heat + final","format":"heat_final","builtin":true,"summary":"Отбор и финал","summary_en":"Heat then final"},
  {"id":"builtin:abilities","name":"Способности","name_en":"Abilities","format":"sprint","builtin":true,"summary":"Классовые способности","summary_en":"Class abilities"},
  {"id":"user:custom","name":"Мой дерби","name_en":"My derby","format":"derby","builtin":false,"summary":"Пользовательский","summary_en":"Custom"},
  {"id":"user:weird","name":"Bad|Name~X%Y","name_en":"Bad","format":"sprint","builtin":false,"summary":"S","summary_en":"S"}
]}
]]

local function write_configs()
  write_file(runtime .. "race_configs.json", CONFIGS_JSON)
end

local function remove_paths()
  os.remove(runtime .. "race_request.json")
  os.remove(runtime .. "race_request_result.json")
end

local function stop_race()
  write_file(runtime .. "cmd.txt", "STOP_RACE\n")
  advance(1)
  ke_onTick()
  reset_logs()
end

local function prepare_lobby()
  stop_race()
  remove_paths()
  reset_world({ 1, 2 })
  advance(61)
  ke_onTick()
  reset_logs()
end

local function propose(pid, configId)
  ke_propose_race(pid, configId)
  return last_event("ke_race_proposal")
end

local function pass_vote()
  ke_vote_race(1, "1")
  ke_vote_race(2, "1")
end

local function request_fields(req)
  local id = req and req:match('"id":"([^"]+)"') or ""
  local created = req and tonumber(req:match('"created":(%d+)')) or 0
  return id, created
end

local function write_result(id, created, status, reason)
  write_file(runtime .. "race_request_result.json", string.format(
    '{"id":"%s","status":"%s","reason":"%s","created":%d}',
    tostring(id or ""), tostring(status or ""), tostring(reason or ""),
    tonumber(created) or 0))
end

-- 1. Missing race_configs.json never crashes and rejects proposals clearly.
prepare_lobby()
os.remove(runtime .. "race_configs.json")
reset_logs()
local okReq, errReq = pcall(ke_onProposalConfigsReq, 1, "")
local cfgEv = last_event("ke_proposal_configs", 1)
report("missing_configs_no_crash",
  okReq and cfgEv ~= nil and tostring(cfgEv.data) == "",
  string.format("err=%s data=%s", tostring(errReq), tostring(cfgEv and cfgEv.data)))
ke_propose_race(1, "random")
report("empty_configs_rejected",
  last_event("ke_race_proposal") == nil and chat_any("Список конфигов заезда пуст", 1),
  "events=" .. tostring(event_count("ke_race_proposal")))
write_configs()

-- 2. Config list payload: records via ~, fields via |, sanitized fields.
reset_logs()
ke_onProposalConfigsReq(1, "")
cfgEv = last_event("ke_proposal_configs", 1)
local configsRaw = tostring(cfgEv and cfgEv.data or "")
local records = split(configsRaw, "~")
local firstFields = split(records[1] or "", "|")
local weirdRecord = ""
for _, rec in ipairs(records) do
  if tostring(rec):sub(1, 11) == "user:weird|" then weirdRecord = tostring(rec) end
end
report("configs_payload_protocol",
  #records == 9 and #firstFields == 7
    and firstFields[1] == "builtin:sprint"
    and firstFields[2] == "Спринт"
    and firstFields[3] == "Sprint"
    and firstFields[4] == "sprint"
    and firstFields[5] == "1"
    and firstFields[6] == "Гонка до финиша"
    and firstFields[7] == "Point-to-point",
  "records=" .. tostring(#records) .. " first=" .. tostring(records[1]))
report("configs_payload_sanitized",
  weirdRecord == "user:weird|Bad Name X Y|Bad|sprint|0|S|S",
  weirdRecord)

-- 3. Unknown id is rejected before the rate limit and consumes no attempt.
prepare_lobby()
reset_logs()
ke_propose_race(1, "bogus")
ke_propose_race(1, "bad id!")
report("unknown_id_rejected_before_rate_limit",
  last_event("ke_race_proposal") == nil and chat_any("Неизвестный конфиг заезда", 1),
  table.concat({ tostring(sent[1] and sent[1].msg), tostring(sent[2] and sent[2].msg) }, " | "))
reset_logs()
local showSprint = propose(1, "builtin:sprint")
local showParts = split(tostring(showSprint and showSprint.data or ""), "|")
report("direct_config_show_11_fields",
  showSprint ~= nil and showSprint.pid == -1 and #showParts == 11
    and showParts[1] == "show" and showParts[2] == "Player1"
    and showParts[3] == "20" and showParts[4] == "0" and showParts[5] == "0"
    and showParts[6] == "sprint" and showParts[7] == "builtin:sprint"
    and showParts[8] == "Спринт" and showParts[9] == "Sprint"
    and showParts[10] == "Гонка до финиша" and showParts[11] == "Point-to-point"
    and chat_any("предлагает заезд: Спринт!"),
  tostring(showSprint and showSprint.data))
-- Second immediate attempt from the same player hits the 10s rate limit.
reset_logs()
ke_propose_race(1, "builtin:rally")
report("rate_limit_after_valid_proposal",
  chat_any("Не так часто", 1) and event_count("ke_race_proposal") == 0,
  table.concat({ tostring(sent[1] and sent[1].msg) }, " | "))

-- 4. Empty/random/auto pick a random built-in config; timeout hides the vote.
for _, token in ipairs({ "", "random", "auto" }) do
  prepare_lobby()
  reset_logs()
  local showRandom = propose(1, token)
  local rParts = split(tostring(showRandom and showRandom.data or ""), "|")
  report("random_selects_builtin_" .. (token == "" and "empty" or token),
    showRandom ~= nil and #rParts == 11
      and tostring(rParts[7]):match("^builtin:") ~= nil
      and rParts[7] ~= "user:custom" and rParts[7] ~= "user:weird"
      and chat_any("случайный заезд: "),
    tostring(showRandom and showRandom.data))
  advance(21)
  ke_onTick()
  local hidden = last_event("ke_race_proposal")
  report("random_proposal_timeout_hides_" .. (token == "" and "empty" or token),
    hidden ~= nil and tostring(hidden.data) == "hide",
    tostring(hidden and hidden.data))
end

-- 5. Passing a vote writes race_request.json; the server does not launch the
-- race itself (no finish/start/drag picker and no race format push).
prepare_lobby()
reset_logs()
local showCustom = propose(1, "user:custom")
local customParts = split(tostring(showCustom and showCustom.data or ""), "|")
report("custom_config_proposal_show",
  showCustom ~= nil and #customParts == 11
    and customParts[6] == "derby" and customParts[7] == "user:custom"
    and customParts[8] == "Мой дерби" and customParts[9] == "My derby"
    and chat_any("предлагает заезд: Мой дерби!")
    and not chat_any("случайный заезд: "),
  tostring(showCustom and showCustom.data))
pass_vote()
local reqRaw = read_file(runtime .. "race_request.json")
local reqId, reqCreated = request_fields(reqRaw)
local lastProposalEvent = last_event("ke_race_proposal")
report("vote_writes_race_request",
  reqRaw ~= "" and reqId ~= "" and (tonumber(reqCreated) or 0) == fake_now
    and reqRaw:find('"config_id":"user:custom"', 1, true) ~= nil
    and reqRaw:find('"config_name":"Мой дерби"', 1, true) ~= nil
    and reqRaw:find('"format":"derby"', 1, true) ~= nil
    and reqRaw:find('"proposer":"Player1"', 1, true) ~= nil
    and reqRaw:find('"yes":2', 1, true) ~= nil
    and reqRaw:find('"total":2', 1, true) ~= nil
    and lastProposalEvent ~= nil and tostring(lastProposalEvent.data) == "hide"
    and chat_any("Голосование принято (Да: 2, Нет: 0)! Player1 запускает заезд: Мой дерби..."),
  reqRaw .. " last=" .. tostring(lastProposalEvent and lastProposalEvent.data))
report("vote_does_not_launch_race_itself",
  event_count("ke_pick_random_finish") == 0 and event_count("ke_pick_drag") == 0
    and event_count("ke_pick_random_start") == 0 and event_count("ke_race_format") == 0,
  string.format("finish=%d drag=%d start=%d format=%d",
    event_count("ke_pick_random_finish"), event_count("ke_pick_drag"),
    event_count("ke_pick_random_start"), event_count("ke_race_format")))

-- 6. Pending request blocks another proposal (other player, past their own
-- rate limit) and a map vote.
reset_logs()
ke_propose_race(2, "builtin:sprint")
local blockedProposal = last_event("ke_race_proposal") == nil
  and chat_any("Заезд уже запускается по голосованию", 2)
reset_logs()
ke_propose_map(1, "/levels/italy/info.json")
report("pending_blocks_proposal_and_map_vote",
  blockedProposal and chat_any("Заезд уже запускается по голосованию", 1)
    and event_count("ke_map_proposal") == 0 and not mapVoteCanStart(),
  tostring(blockedProposal))

-- 7. Mismatched result id/created are ignored; matching started clears pending.
write_result("wrong-id", reqCreated, "started", "")
ke_onTick()
local stillPendingId = not mapVoteCanStart()
write_result(reqId, reqCreated + 1, "started", "")
ke_onTick()
local stillPendingCreated = not mapVoteCanStart()
report("pending_ignores_mismatched_id_and_created",
  stillPendingId and stillPendingCreated,
  tostring(stillPendingId) .. "/" .. tostring(stillPendingCreated))
reset_logs()
write_result(reqId, reqCreated, "started", "")
ke_onTick()
report("started_result_clears_pending_silently",
  mapVoteCanStart() == true and not chat_any("Заезд не запущен")
    and not chat_any("Голосование принято"),
  table.concat({ tostring(sent[1] and sent[1].msg) }, " | "))

-- 8. Rejected result clears pending and reports the localized reason code.
prepare_lobby()
reset_logs()
propose(1, "builtin:rally")
pass_vote()
reqRaw = read_file(runtime .. "race_request.json")
reqId, reqCreated = request_fields(reqRaw)
reset_logs()
write_result(reqId, reqCreated, "rejected", "config_missing")
ke_onTick()
report("rejected_result_reports_reason",
  mapVoteCanStart() == true and chat_any("Заезд не запущен: конфиг недоступен."),
  table.concat({ tostring(sent[1] and sent[1].msg) }, " | "))
local reasonCases = {
  { "config_missing", "конфиг недоступен" },
  { "invalid_config", "конфиг недоступен" },
  { "busy", "сервер занят" },
  { "apply_failed", "не удалось применить конфиг" },
  { "start_failed", "не удалось запустить заезд" },
  { "stale_request", "запрос устарел или повреждён" },
  { "invalid_request", "запрос устарел или повреждён" },
  { "invalid_json", "запрос устарел или повреждён" },
  { "watcher_recovered", "панель перезапустилась во время обработки запроса" },
  { "weird_code", "weird_code" },
}
local reasonsOk, reasonsDetail = true, ""
for _, item in ipairs(reasonCases) do
  local text = proposalReasonText(item[1])
  if text ~= item[2] then
    reasonsOk = false
    reasonsDetail = item[1] .. "=" .. tostring(text)
  end
end
report("rejected_reason_codes_localized", reasonsOk, reasonsDetail)

-- 9. Pending timeout clears the lock and reports the dashboard silence.
prepare_lobby()
reset_logs()
propose(1, "builtin:ring")
pass_vote()
reset_logs()
advance(16)
ke_onTick()
report("pending_timeout_reports_dashboard_silent",
  mapVoteCanStart() == true and chat_any("Заезд не запущен: дашборд не ответил."),
  table.concat({ tostring(sent[1] and sent[1].msg) }, " | "))

-- 10. CLEAR_FINISH (map change) clears a pending race request.
prepare_lobby()
reset_logs()
propose(1, "builtin:drag")
pass_vote()
local clearPendingBefore = not mapVoteCanStart()
reset_logs()
write_file(runtime .. "cmd.txt", "CLEAR_FINISH\n")
advance(1)
ke_onTick()
report("clear_finish_clears_pending_request",
  clearPendingBefore and mapVoteCanStart() == true,
  "before=" .. tostring(clearPendingBefore))

-- 11. Failed vote and 60s cooldown still work.
prepare_lobby()
reset_logs()
local showRally = propose(1, "builtin:rally")
report("rally_proposal_show", showRally ~= nil
  and tostring(showRally.data):match("|rally|builtin:rally|") ~= nil,
  tostring(showRally and showRally.data))
advance(21)
ke_onTick()
local failedHide = last_event("ke_race_proposal")
report("proposal_timeout_fails_without_votes",
  failedHide ~= nil and tostring(failedHide.data) == "hide"
    and chat_any("Голосование за заезд не прошло (Да: 0, Нет: 0)."),
  tostring(failedHide and failedHide.data))
reset_logs()
ke_propose_race(1, "builtin:rally")
report("cooldown_blocks_after_vote_closed",
  last_event("ke_race_proposal") == nil
    and chat_any("Новое предложение будет доступно через"),
  table.concat({ tostring(sent[1] and sent[1].msg) }, " | "))
advance(61)
reset_logs()
ke_propose_race(1, "builtin:rally")
report("cooldown_expires",
  last_event("ke_race_proposal") ~= nil,
  tostring(last_event("ke_race_proposal") and last_event("ke_race_proposal").data))

stop_race()
_G.results_text = table.concat(lines, "\n")
_G.results_fail = failures
