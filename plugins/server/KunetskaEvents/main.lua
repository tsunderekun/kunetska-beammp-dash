-- KunetskaEvents Server Plugin: Kunetska Race / Vehicle Roulette
-- Communicates with beammp-dashboard via:
--   Resources/Server/KunetskaEvents/active_pool.txt
--   Resources/Server/KunetskaEvents/runtime/{cmd.txt,state.json}

local PLUGIN_DIR = "Resources/Server/KunetskaEvents"
local RUNTIME_DIR = PLUGIN_DIR .. "/runtime"
local okLfs, lfsLib = pcall(require, "lfs")
if not okLfs or type(lfsLib) ~= "table" then lfsLib = nil end
local runtimeDir, runtimeReady, runtimeFallback = nil, false, false
local function preparePrivateRuntimeDir(dir)
    -- Private runtime directory: owned by us, not a symlink, mode 0700.
    if type(dir) ~= "string" or dir == "" or dir:find("%.%.") then return false end
    local quoted = "'" .. dir:gsub("'", "'\\''") .. "'"
    if lfsLib then pcall(lfsLib.mkdir, dir) end
    local setup = lfsLib and ("test ! -L " .. quoted .. " && chmod 700 ")
        or ("test ! -L " .. quoted .. " && mkdir -p " .. quoted .. " && chmod 700 ")
    local result = os.execute(setup .. quoted ..
        " && test -d " .. quoted .. " && test ! -L " .. quoted ..
        " && test \"$(stat -c %u " .. quoted .. ")\" = \"$(id -u)\"")
    local ready = result == true or result == 0
    if lfsLib and lfsLib.attributes then
        local attrs = lfsLib.attributes(dir)
        ready = ready and attrs and attrs.mode == "directory"
    end
    return ready
end
local function xdgRuntimeFallbackDir()
    local base = os.getenv and os.getenv("XDG_RUNTIME_DIR") or nil
    if type(base) ~= "string" or base == "" or base:sub(1, 1) ~= "/" then return nil end
    while #base > 1 and base:sub(-1) == "/" do base = base:sub(1, -2) end
    if base == "" or base == "/" or base:find("%.%.") then return nil end
    local quoted = "'" .. base:gsub("'", "'\\''") .. "'"
    local check = os.execute("test -d " .. quoted .. " && test ! -L " .. quoted ..
        " && test \"$(stat -c %u " .. quoted .. ")\" = \"$(id -u)\"")
    if not (check == true or check == 0) then return nil end
    return base .. "/kunetska_events_runtime"
end
if preparePrivateRuntimeDir(RUNTIME_DIR) then
    runtimeDir, runtimeReady = RUNTIME_DIR, true
else
    print("[KunetskaEvents] WARNING: private runtime unavailable; trying XDG_RUNTIME_DIR")
    local fallbackDir = xdgRuntimeFallbackDir()
    if fallbackDir and preparePrivateRuntimeDir(fallbackDir) then
        runtimeDir, runtimeReady, runtimeFallback = fallbackDir, true, true
        print("[KunetskaEvents] WARNING: using private XDG_RUNTIME_DIR runtime")
    else
        print("[KunetskaEvents] ERROR: private runtime unavailable; file fallback disabled")
    end
end
local KE = {
    files = {}, const = {}, rt = {},
    time = {}, duel = {}, proposal = {}, mapVote = {},
    io = {}, standings = {},
}
local function runtimePath(name, old)
    if runtimeReady then return runtimeDir .. "/" .. name end
    -- No safe private runtime: keep paths inside the (unavailable) plugin
    -- runtime so reads/writes fail instead of touching a shared temp file.
    return RUNTIME_DIR .. "/.unavailable/" .. name
end
KE.files.MODULE_FLAGS_FILE = PLUGIN_DIR .. "/modules.runtime"
KE.files.POOL_FILE  = PLUGIN_DIR .. "/active_pool.txt"
KE.files.SETTINGS_FILE = PLUGIN_DIR .. "/settings.txt"
KE.files.MISSION_CONFIG_FILE = PLUGIN_DIR .. "/mission_config.txt"
KE.files.LB_FILE    = PLUGIN_DIR .. "/leaderboard.txt"
KE.files.TELEMETRY_STATS_FILE = runtimePath("telemetry_stats.json", "telemetry_stats.json")
KE.files.CMD_FILE   = runtimePath("cmd.txt", "events_cmd.txt")
KE.files.CMD_APPEND_MARKER = KE.files.CMD_FILE .. ".append"
KE.files.CMD_OFFSET_FILE = KE.files.CMD_FILE .. ".offset"
KE.files.STATE_FILE = runtimePath("state.json", "events_state.json")
KE.files.EVENTS_LOG_FILE = runtimePath("events.ndjson", "events.ndjson")
KE.files.TRACK_VOTES_FILE = runtimePath("track_votes.ndjson", "track_votes.ndjson")
KE.files.TIME_STATE_FILE = PLUGIN_DIR .. "/time_state.json"
KE.files.PLAYERS_FILE = runtimePath("players.json", "players.json")
KE.files.MISSION_STATS_FILE = runtimePath("mission_stats.json", "mission_stats.json")
KE.files.MISSION_ROUTES_FILE = runtimePath("mission_routes.txt", "mission_routes.txt")
KE.files.BUS_ROUTES_FILE = runtimePath("bus_routes.txt", "bus_routes.txt")
KE.files.BUS_ROUTES_ACK_FILE = runtimePath("bus_routes_ack.txt", "bus_routes_ack.txt")
KE.files.PLAYER_RESET_ACK_FILE = runtimePath("player_reset_ack.txt", "player_reset_ack.txt")
KE.files.MISSION_UID_SALT_FILE = PLUGIN_DIR .. "/mission_uid.salt"
KE.files.FINISH_FILE = PLUGIN_DIR .. "/finish_point.txt"
KE.const.NIGHT_TIME = "00:00"
KE.const.EVENING_TIME = "18:30"
KE.const.EVENTS_ROTATE_BYTES = 8 * 1024 * 1024

local moduleFlags = {
    core = true,
    race = true,
    missions = true,
    time = true,
    powerups = true,
    hud = true,
    history = true,
    admin = true,
}

local function loadModuleFlags()
    local f = io.open(KE.files.MODULE_FLAGS_FILE, "r")
    if f then
        for line in f:lines() do
            line = line:gsub("\r", ""):gsub("^%s+", ""):gsub("%s+$", "")
            local id = line:match("^([%w_]+)")
            local rawValue = line:match("^[%w_]+=(.*)$")
            if id and moduleFlags[id] ~= nil then
                -- A malformed value is fail-open for that module.
                if rawValue == "0" then
                    moduleFlags[id] = false
                else
                    moduleFlags[id] = true
                end
            end
        end
        f:close()
    end
    -- These modules are mandatory regardless of the runtime projection.
    moduleFlags.core = true
    moduleFlags.race = true
end

loadModuleFlags()

KE.const.FALLBACK_POOL = {
    { model = "covet",     name = "Ibishu Covet",         configs = {} },
    { model = "pessima",   name = "Ibishu Pessima (1988-1991)", configs = {} },
    { model = "pigeon",    name = "Ibishu Pigeon",        configs = {} },
    { model = "wigeon",    name = "Ibishu Wigeon",        configs = {} },
    { model = "autobello", name = "Autobello Piccolina",  configs = {} },
    { model = "etki",      name = "ETK I-Series",         configs = {} },
    { model = "legran",    name = "Bruckell LeGran",      configs = {} },
    { model = "miramar",   name = "Ibishu Miramar",       configs = {} },
    { model = "sunburst2", name = "Hirochi Sunburst",     configs = {} },
    { model = "vivace",    name = "Cherrier FCV",         configs = {} },
}

KE.const.FINISH_TIMEOUT_DEFAULT = 45
KE.const.FINISH_TIMEOUT_MIN = 30
KE.const.FINISH_TIMEOUT_MAX = 120
-- A finish faster than this is a misplaced finish point, not a race.
KE.const.MIN_FINISH_SECONDS = 5
-- Temporary pass-through window after GO, recovery and checkpoint return.
KE.const.GHOST_SECONDS = 12

-- heat_final: a qualifying heat followed by a final for the fastest half.
-- The final field is capped so the break does not turn into a second full race.
KE.const.HEAT_FINAL_MIN_PARTICIPANTS = 3
KE.const.HEAT_FINAL_MAX_FIELD = 8
KE.const.HEAT_FINAL_INTERMISSION_SEC = 10
-- Player car picker: global setting car_pick_mode (random|player|vote).
KE.const.CAR_PICK_TURN_SECONDS = 30
KE.const.CAR_PICK_SECONDS = KE.const.CAR_PICK_TURN_SECONDS
KE.const.CAR_PICK_MAX_CHOICES = 40
KE.const.CAR_PICK_WINDOW_PCT = 15
-- Car vote: all participants vote for one shared card from a random sample.
KE.const.CAR_VOTE_SECONDS = 20
KE.const.CAR_VOTE_RERUN_SECONDS = 15
KE.const.CAR_VOTE_MAX_ROUNDS = 2
KE.const.CAR_VOTE_MAX_CHOICES = 9
KE.const.CAR_VOTE_TIEBREAK = "rerun"

-- Solo missions (Beam.Taxi / Beam.Delivery)
KE.const.MISSION_TARIFFS = {
    econom      = { maxHp = 100, base = 50,  perKm = 25,  ru = "Эконом",   en = "Economy" },
    comfort     = { maxHp = 200, base = 80,  perKm = 40,  ru = "Комфорт",  en = "Comfort" },
    comfortPlus = { maxHp = 300, base = 120, perKm = 60,  ru = "Комфорт+", en = "Comfort+" },
    business    = { maxHp = 1e9, base = 200, perKm = 100, ru = "Бизнес",   en = "Business" },
    cargo       = { maxHp = 1e9, base = 80,  perKm = 40,  ru = "Груз",     en = "Cargo" },
}
KE.const.MISSION_STAR_MULT = { [5] = 1.2, [4] = 0.9, [3] = 0.75, [2] = 0.5, [1] = 0.25 }
KE.const.MISSION_NAMES = { "Анна", "Мария", "Иван", "Сергей", "Ольга", "Дмитрий", "Елена", "Павел" }
KE.const.MISSION_DESTINATIONS = { "ТЦ Меркурий", "Аэропорт", "Вокзал", "Больница", "Университет", "Порт", "Стадион", "Рынок" }
KE.const.MISSION_CARGO = { "Мебель", "Продукты", "Электроника", "Стройматериалы", "Запчасти", "Одежда" }
KE.const.MISSION_ARRIVE_RADIUS = 10
KE.const.MISSION_DOOR_SECONDS = 1
KE.const.MISSION_OFFER_TIMEOUT = 90
KE.const.MISSION_ACTIVE_TIMEOUT = 1200
KE.const.MISSION_OFFER_SPACING = 6
KE.const.MISSION_MAX_OFFERS = 3
KE.const.MISSION_MARKET_TARGET = 8
KE.const.MISSION_MARKET_TTL = 300
KE.const.MISSION_MAX_ROUTES = 300
KE.const.MISSION_URGENT_CHANCE = 0.25
KE.const.MISSION_URGENT_MIN = 1.1
KE.const.MISSION_URGENT_MAX = 2.0
KE.const.MISSION_URGENT_WAIT_FACTOR = 0.65
KE.const.MISSION_URGENT_TIME_FACTOR = 0.8
KE.const.MISSION_TRIP_TIME_FACTOR = 2.0
KE.const.MISSION_WAIT_MIN = 30
KE.const.MISSION_WAIT_SPEED = 12
KE.const.MISSION_TRIP_SPEED = 12
KE.const.MISSION_CLASSES = {
    passenger = true, pickup_van = true, truck = true,
    bus = true, offroad = true, other = true,
}

local function clampFinishTimeout(value)
    return math.max(KE.const.FINISH_TIMEOUT_MIN, math.min(KE.const.FINISH_TIMEOUT_MAX, tonumber(value) or KE.const.FINISH_TIMEOUT_DEFAULT))
end

local state = {
    phase = "idle",         -- idle | ready | countdown | racing | finished
    mode = "race",          -- race | roll
    duel_active = false,
    car_model = "",
    car_name = "",
    car_config = "__random__",
    car_seed = 0,
    car_by_pid = {},        -- [pid] = { model=, name=, config=, seed= } (player pick / per-player)
    car_pick_mode = "random", -- random | player | vote (global setting, not a race config field)
    car_pick_mode_override = nil, -- SET_CAR_PICK_MODE until settings.txt changes
    car_pick_mode_file = "?", -- last car_pick_mode value parsed from settings.txt
    race_car_pick_mode = nil, -- car_pick_mode frozen for the active race/launch
    car_pick = nil,         -- active picker: { seq, deadline, asked, chosen, candidates, pending }
    car_vote = nil,         -- active car vote: { seq, round, maxRounds, deadline, votes, options, current, leaders, tiebreak, total, pending }
    finish = nil,           -- { x = 0, y = 0, z = 0, radius = 15 }
    allow_repair = false,
    countdown_left = 0,
    ready_check_enabled = false,
    ready_check_override = nil,
    ready_votes = {},
    ready_count = 0,
    ready_total = 0,
    ready_deadline = 0,
    ready_required = 0,
    pending_ready_start = nil,
    countdown_announced = {},
    race_start_time = 0,
    grace_until = 0,
    participants = {},      -- [pid] = { name=..., finished=false, finish_time=nil, place=nil, resets=0, disq=false, dist=nil }
    taken_powerups = moduleFlags.powerups and {} or nil, -- [powerupId] = pid (shared pickups per race)
    current_time = nil,     -- computed authoritative HH:MM
    pending_time_event = nil,
    pending_time_restore = false,
    night_until = nil,      -- temporary night event end time
    night_restore_time = nil, -- HH:MM to restore after the night event
    night_track_broadcast = nil, -- retry state for synchronising ke_night_track
    evening_until = nil,    -- temporary evening event ("Династия")
    evening_restore_time = nil,
    evening_track_broadcast = nil,
    finish_order = {},      -- array of { name=..., time=..., place=..., resets=... }
    race_format = "sprint",
    configured_format = "sprint", -- dashboard/settings format; race_format is the active race
    results_finalized = false, -- final places/leaderboard written once per race
    finish_seq_counter = 0, -- deterministic tie-breaker for equal finish times
    heat_final = nil,       -- { stage="heat|final|single", final_size, qualifiers, ... }
    race_id = nil,
    race_id_counter = 0,
    race_logged_active = false,
    race_log_deferred = false, -- rally logs race_start at GO, not at prepare
    last_winner = nil,
    prepare_payloads = {},  -- [pid] = last ke_prepare payload for late-start recovery
    pending_random_race = nil,
    pending_start_race = nil,
    pending_drag = nil,     -- [drag] awaiting a straight-road pick from a client
    rally_surface = nil,    -- [rally] "gravel" or "asphalt" chosen for this stage
    rally_retry = nil,      -- [rally] launch retry/fallback context across countdown
    route_retry = nil,      -- [sprint/heat_final/ring/drag] countdown retry/fallback context
    race_ring_laps = nil,   -- [ring] frozen lap count for the active race
    drag_dist = nil,        -- [drag] last chosen quarter/eighth mile target
    derby_hit_pairs = {},   -- [derby] pair key -> last accepted contact time
    ring_laps = 3,          -- [ring] total laps, 2..5 (start and finish share one point)
    race_selection = nil,   -- [pid] = true from the dashboard, nil/* = all players
    countdown_selection = nil, -- locked selected roster while countdown runs
    start_info = nil,       -- grid point/dir of the current race (for late joins)
    race_next_slot = 0,     -- next free grid slot index during countdown
    random_start = true,
    bomzh_filter = true,
    winter_tires = false,
    collision_mode = "off",
    collision_both = true,
    countdown_sec = 10,
    finish_timeout_sec = KE.const.FINISH_TIMEOUT_DEFAULT, -- post-first-finish limit (30..120)
    reset_limit = 2,
    cut_mode = "penalty",
    cut_penalty_sec = 10,
    cut_limit = 3,
    drag_mode = "penalty",
    drag_penalty_sec = 20,
    drag_limit = 3,
    finish_deadline = nil,  -- os.time() deadline once the first participant finishes
    finish_warned = {},     -- countdown thresholds already announced
    finish_warn_steps = {}, -- thresholds selected for the current deadline
    proposal = nil,         -- player-proposed random race: { active, votes, ... }
    map_vote = nil,         -- server map vote for the HUD: { active, votes, target_path, ... }
    map_vote_pending = nil, -- { id, target_path, target_name, created, deadline } awaiting dashboard ack
    race_proposal_pending = nil, -- { id, created, config_id, ... } awaiting dashboard race_request_result.json
    map_propose_at = {},    -- [pid] = os.time() of the last map proposal attempt
    powerups_enabled = moduleFlags.powerups,
    powerup_mode = moduleFlags.powerups and "arcade" or "off",
    repair_mode = "disq",
    dnf_broken = true,
    free_mech_repair = true,
    auto_dnf_delay = "10",
    checkpoints_enabled = false,
    checkpoints_default = false,
    balance_enabled = moduleFlags.powerups,
    sabotage_target = "top_self",
    finish_radius = 15,
    -- ru | en for player-facing chat and HUD strings. English is the default;
    -- Russian is opt-in with language=ru in settings.txt. The panel is the only
    -- writer of that file: SET_LANGUAGE here changes runtime state only.
    language = "en",
    tracks_mode = "library",
    tracks_max = 25,
    tracks_dedupe = true,
    current_track = nil,        -- cached track record used by the current race
    pending_library_track = nil, -- selected library track waiting for launch
    drag_label = nil,           -- finish label set by the drag picker (cleared on format change)
    track_vote = nil,           -- active post-race track rating prompt snapshot
    track_assemblies = {},      -- [race_id] = incoming ke_track_submit chunks
    track_submit_done = {},     -- [race_id] = one submission attempt accepted
    missions = {},      -- [pid] = active solo mission
    mission_stats = {}, -- [uid] = { name, total=0, score=0, stars_sum=0, best_streak=0, streak=0, failures=0, tariff=..., recent={...} }
    mission_stats_legacy = {}, -- [playerName] = old name-keyed stats waiting for migration
    mission_routes = {}, -- [id] = shared road route library entry
    mission_route_seq = 0,
    mission_route_keys = {}, -- dedupe key -> route id
    mission_orders = {}, -- [id] = shared open order from the route library
    mission_order_seq = 0,
    mission_route_tokens = {}, -- [pid] = { tokens, at } anti-spam budget for route uploads
}

-- Player-facing text is English unless settings.txt says language=ru. Code,
-- logs, history records and the protocol payloads stay language-neutral.
local function T(ru, en)
    if state.language == "ru" then return ru end
    return en or ru
end

local function languageCode()
    return state.language == "ru" and "ru" or "en"
end

-- ================= VEHICLE ABILITIES =================
-- Active class-based abilities replace track powerup spheres. Tables and
-- functions stay global because the LuaJIT top-level local budget is full.
KE_ABILITY_CLASSES = {
    passenger = true,
    pickup_van = true,
    truck = true,
    bus = true,
    offroad = true,
    other = true,
}

KE_ABILITY_ROSTERS = {
    passenger = { "nitro", "shield", "freeze_rival", "misfire", "trampoline" },
    pickup_van = { "nitro", "shield", "misfire", "fuel_leak", "trampoline" },
    truck = { "nitro", "shield", "freeze_rival", "trampoline" },
    bus = { "shield", "freeze_rival", "misfire", "trampoline" },
    offroad = { "nitro", "shield", "freeze_rival", "flat_tire", "trampoline" },
    other = { "nitro", "shield", "freeze_rival", "trampoline" },
}

KE_ABILITY_META = {
    nitro = { cooldown = 25, name_ru = "Форсаж", name_en = "Nitro", self_effect = "nitro" },
    shield = { cooldown = 45, name_ru = "Щит", name_en = "Shield", self_effect = "shield" },
    freeze_rival = { cooldown = 55, name_ru = "Стоп-соперник", name_en = "Freeze Rival", target_event = "ke_freeze_temp", target_payload = "2" },
    misfire = { cooldown = 40, name_ru = "Троит двигатель", name_en = "Engine Misfire", target_event = "ke_target_debuff", target_payload = "misfire|10" },
    fuel_leak = { cooldown = 50, name_ru = "Течь топлива", name_en = "Fuel Leak", target_event = "ke_target_debuff", target_payload = "fuel_leak|15" },
    flat_tire = { cooldown = 55, name_ru = "Прокол колеса", name_en = "Flat Tire", target_event = "ke_target_debuff", target_payload = "flat_tire|1" },
    trampoline = { cooldown = 90, name_ru = "Трамплин", name_en = "Trampoline", self_effect = "trampoline" },
}

KE_POWERUP_MODES = {
    off = true,
    arcade = true,
    hardcore = true,
    mixed = true,
    mystery = true,
    abilities = true,
}

function powerupModeAllowsSpheres(mode)
    return mode == "arcade" or mode == "hardcore" or mode == "mixed" or mode == "mystery"
end

function powerupsAllowed()
    return moduleFlags.powerups and powerupModeAllowsSpheres(state.powerup_mode)
end

function powerupModeLocked()
    local phase = state.phase
    return phase == "ready" or phase == "countdown" or phase == "racing" or phase == "intermission"
        or (KE.duelState ~= nil and KE.duelState.active)
end

function applyPowerupMode(mode)
    if not moduleFlags.powerups or not KE_POWERUP_MODES[mode] then mode = "off" end
    local prev = state.powerup_mode
    state.powerup_mode = mode
    state.powerups_enabled = moduleFlags.powerups and mode ~= "off"
    if prev ~= mode then
        state.taken_powerups = moduleFlags.powerups and {} or nil
        if prev == "abilities" then abilityOffToParticipants() end
        if moduleFlags.powerups and powerupModeAllowsSpheres(prev) and not powerupModeAllowsSpheres(mode) then
            for pid in pairs(MP.GetPlayers() or {}) do
                MP.TriggerClientEvent(pid, "ke_balance", "off|0|0|0")
            end
        end
        for _, p in pairs(state.participants) do
            p.shield_until = 0
            p.ability_ready = {}
            p.derby_armor_until = 0
            p.free_repairs = 0
            p.damage_mult = 1
            p.damage_mult_until = 0
            p.powerup_tokens = nil
        end
    end
    return prev ~= mode
end

KE_VEHICLE_CLASSES_FILE = runtimePath("vehicle_classes.txt", "vehicle_classes.txt")

local function clearFinishDeadline()
    state.finish_deadline = nil
    state.finish_warned = {}
    state.finish_warn_steps = {}
end

KE.rt.tickCounter = 0
KE.rt.lastStandingsAt = 0
KE.rt.lastStandingsPhase = nil
KE.rt.pickSeq = 0
KE.rt.stateDirty = false
KE.rt.stateLastWriteTick = -1
KE.rt.stateLastTime = nil
KE.rt.playersSig = nil
KE.rt.playerIds = {}
KE.rt.playerUids = {}

local function jsonEscape(s)
    s = tostring(s or "")
    s = s:gsub('\\', '\\\\'):gsub('"', '\\"'):gsub('\n', '\\n'):gsub('\r', '\\r'):gsub('\t', '\\t')
    -- Remaining C0 control chars and DEL are invalid raw JSON.
    s = s:gsub('[%z\1-\8\11\12\14-\31\127]', function(c)
        return string.format('\\u%04x', string.byte(c))
    end)
    return s
end

-- Numbers reported by clients may be NaN, inf ("1e400") or absurd. They break
-- JSON files and table.sort comparators, so reject them at the door.
local function finiteNum(value, minValue, maxValue)
    local n = tonumber(value)
    if not n or n ~= n or n == math.huge or n == -math.huge then return nil end
    if minValue and n < minValue then return nil end
    if maxValue and n > maxValue then return nil end
    return n
end

KE.integrity = {
    powerups = {},
    effects = {},
}
for kind in ("boost shield time_bonus freeze_leader field_repair swap_car clear_penalties cigarette disco confetti honk target_overheat target_fuel_leak target_misfire target_freeze target_jump target_trampoline target_break_panels target_fire target_flat_tire derby_rage derby_repair derby_steal derby_time derby_armor troll_boost night jump trampoline break_panels refuel fuel_leak oil_burn overheat high_fuel misfire flat_tire fire dynasty mystery"):gmatch("%S+") do
    KE.integrity.powerups[kind] = true
end
for kind in ("shield time_bonus field_repair clear_penalties swap_car freeze_leader night dynasty target_overheat target_fuel_leak target_misfire target_freeze target_jump target_trampoline target_break_panels target_fire target_flat_tire troll_boost"):gmatch("%S+") do
    KE.integrity.effects[kind] = true
end
for kind in ("derby_rage derby_repair derby_time derby_armor derby_steal"):gmatch("%S+") do
    KE.integrity.effects[kind] = "derby"
end

function KE.integrity.read(pid, vid)
    if type(MP.GetPositionRaw) ~= "function" then return end
    local success, raw, extra = pcall(MP.GetPositionRaw, pid, vid)
    if not success then return end
    if type(raw) ~= "table" and type(extra) == "table" then raw = extra end
    if type(raw) == "string" and Util and type(Util.JsonDecode) == "function" then
        local decoded, value = pcall(Util.JsonDecode, raw)
        raw = decoded and value or nil
    end
    if type(raw) ~= "table" then return end
    local function vector(v, bound)
        if type(v) ~= "table" then return end
        local x = finiteNum(v.x or v[1], -bound, bound)
        local y = finiteNum(v.y or v[2], -bound, bound)
        local z = finiteNum(v.z or v[3], -bound, bound)
        if x and y and z then return { x = x, y = y, z = z } end
    end
    return vector(raw.pos, 1e6), vector(raw.vel, 1e6)
end

function KE.integrity.vehicle(pid)
    if type(MP.GetPlayerVehicles) ~= "function" then return end
    local ok, vehicles = pcall(MP.GetPlayerVehicles, pid)
    if not ok or type(vehicles) ~= "table" then return end
    -- BeamMP does not identify the active vehicle here; use the lowest ID.
    local vid
    for id in pairs(vehicles) do
        id = tonumber(id)
        if id and (not vid or id < vid) then vid = id end
    end
    if not vid then return end
    return KE.integrity.read(pid, vid)
end

function KE.integrity.nearest(pid, point)
    if type(MP.GetPlayerVehicles) ~= "function" or type(MP.GetPositionRaw) ~= "function" then return end
    local ok, vehicles = pcall(MP.GetPlayerVehicles, pid)
    if not ok or type(vehicles) ~= "table" then return end
    -- A player can keep a stale car after roulette/swap; the active one is the
    -- nearest to the claimed orb, not necessarily the lowest vehicle ID.
    local bestDist, bestVel
    for id in pairs(vehicles) do
        local pos, vel = KE.integrity.read(pid, tonumber(id) or id)
        if pos then
            local distance = KE.integrity.distanceSquared(pos, point)
            if not bestDist or distance < bestDist then
                bestDist, bestVel = distance, vel
            end
        end
    end
    if bestDist then return math.sqrt(bestDist), bestVel end
end

function KE.integrity.distanceSquared(a, b)
    return (a.x - b.x)^2 + (a.y - b.y)^2 + (a.z - b.z)^2
end

-- /tmp is world-writable, so a predictable "<target>.tmp" can be pre-planted
-- as a symlink. Use a random name, drop any stale file and never write
-- through a link when lfs is available.
KE.io.tmpPathFor = function(target)
    local path = target .. ".tmp-" .. tostring(os.time()) .. "-" .. tostring(math.random(100000, 999999))
    os.remove(path)
    if lfsLib and lfsLib.symlinkattributes then
        local ok, attrs = pcall(lfsLib.symlinkattributes, path)
        if ok and type(attrs) == "table" and attrs.mode == "link" then return nil end
    end
    return path
end

KE.io.rotateEventsLogIfNeeded = function()
    if state.race_logged_active then return false end
    local path = KE.files.EVENTS_LOG_FILE
    local current = io.open(path, "r")
    if not current then return false end
    local size = current:seek("end") or 0
    current:close()
    if size <= KE.const.EVENTS_ROTATE_BYTES then return false end
    -- Never overwrite an older generation: the dashboard may not have read
    -- it yet. The renamed file gets a unique generation name and the panel
    -- drains it by inode/offset before the new current file.
    local stamp = tostring(os.time())
    local target = nil
    local seq = tonumber(KE.rt.eventsRotationSeq) or 0
    for _ = 1, 10000 do
        seq = seq + 1
        local candidate = path .. "." .. stamp .. "-" .. tostring(seq)
        local existing = io.open(candidate, "r")
        if existing then
            existing:close()
        else
            target = candidate
            break
        end
    end
    if not target then return false end
    KE.rt.eventsRotationSeq = seq
    if os.rename(path, target) then
        print("[KunetskaEvents] Rotated events.ndjson to " .. target:match("[^/\\]+$"))
        return true
    end
    return false
end

KE.io.logEvent = function(eventType, dataJson)
    pcall(function()
        local payload = string.format('{"ts":%d,"type":"%s","data":%s}\n',
            os.time(), jsonEscape(eventType), dataJson or "{}")
        -- Keep a complete race_start/race_end pair in one file. A race is
        -- considered active from race_start until KE.io.logRaceEnd closes it.
        if not state.race_logged_active then
            KE.io.rotateEventsLogIfNeeded()
        end
        local f = io.open(KE.files.EVENTS_LOG_FILE, "a")
        if not f then return end
        f:write(payload)
        f:close()
    end)
end

KE.moderation = {}

function KE.moderation.clean(value)
    return tostring(value or ""):gsub("[|%c<>]", ""):sub(1, 120)
end

function KE.moderation.log(action, pid, name, beammp, reason)
    -- Text fields are untrusted: do not put IP addresses in the event stream.
    local function public(value)
        return KE.moderation.clean(value):gsub("[%x:%.]*[%.:][%x:%.]+", "[redacted]")
    end
    KE.io.logEvent("moderation", string.format('{"action":"%s","pid":%s,"name":"%s","beammp":"%s","reason":"%s"}',
        jsonEscape(action), pid and tostring(pid) or "null", jsonEscape(public(name)),
        jsonEscape(tostring(beammp or ""):match("^%d+$") or ""), jsonEscape(public(reason))))
end

function KE.moderation.matches(entry, ids)
    if type(entry) ~= "table" then return false end
    local beammp = type(entry.beammp) == "string" and entry.beammp or ""
    local current = type(ids.beammp) == "string" and ids.beammp or ""
    if beammp ~= "" and current ~= "" then return beammp == current end
    local ip = type(entry.ip) == "string" and entry.ip or ""
    local currentIp = type(ids.ip) == "string" and ids.ip or ""
    return ip ~= "" and currentIp ~= "" and ip == currentIp
end

KE.moderation.muteNotices = {}

function KE.moderation.hasMute(pid)
    local f = io.open(PLUGIN_DIR .. "/moderation.json", "r")
    if not f then return nil end
    local content = f:read("*a")
    f:close()
    local ok, data = pcall(Util.JsonDecode, content)
    if not ok or type(data) ~= "table" or type(data.mutes) ~= "table" then return nil end
    local ids = MP.GetPlayerIdentifiers(pid)
    if type(ids) ~= "table" then return nil end
    for _, entry in ipairs(data.mutes) do
        if KE.moderation.matches(entry, ids) then
            local expires = tonumber(entry["until"]) or 0
            if expires == 0 or expires > os.time() then return entry end
        end
    end
    return nil
end

function keNormalizeRole(role)
    if type(role) ~= "string" then return "" end
    local r = role:lower()
    r = r:gsub("^%s+", ""):gsub("%s+$", "")
    if r == "adm" or r == "admin" then return "admin" end
    if r == "mod" or r == "moderator" then return "moderator" end
    if r == "owner" then return "owner" end
    return r
end

function keAuthIdentifiers(name, identifiers)
    local ids = type(identifiers) == "table" and identifiers or nil
    if ids and next(ids) ~= nil then return ids end
    if type(MP.GetPlayers) == "function" and type(MP.GetPlayerIdentifiers) == "function" then
        local okPlayers, players = pcall(MP.GetPlayers)
        if okPlayers and type(players) == "table" then
            for pid, pname in pairs(players) do
                if pname == name then
                    local okIds, resolved = pcall(MP.GetPlayerIdentifiers, pid)
                    if okIds and type(resolved) == "table" then return resolved end
                end
            end
        end
    end
    return ids or {}
end

function ke_onPlayerAuth(name, role, isGuest, identifiers)
    -- Client TriggerServerEvent can reach onPlayerAuth with (pid, data):
    -- reject anything that is not the built-in (string, string, bool, ...) shape.
    if type(name) ~= "string" or type(role) ~= "string"
        or type(isGuest) ~= "boolean" then
        return 0
    end
    local ids = keAuthIdentifiers(name, identifiers)
    local f = io.open(PLUGIN_DIR .. "/moderation.json", "r")
    if not f then return 0 end
    local content = f:read("*a")
    f:close()
    local ok, data = pcall(Util.JsonDecode, content)
    if not ok or type(data) ~= "table" then return 0 end
    if type(data.bans) == "table" then
        for _, entry in ipairs(data.bans) do
            if type(entry) == "table" and KE.moderation.matches(entry, ids) then
                local expires = tonumber(entry["until"]) or 0
                if expires == 0 or expires > os.time() then
                    local reason = KE.moderation.clean(entry.reason)
                    local message = "Banned: " .. reason
                    if expires > 0 then
                        local dateOk, date = pcall(os.date, "!%Y-%m-%d %H:%M:%S UTC", expires)
                        if dateOk and date then message = message .. " (until " .. date .. ")" end
                    end
                    KE.moderation.log("ban_denied", nil, name, ids.beammp, reason)
                    return message
                end
            end
        end
    end
    local rank = keNormalizeRole(role)
    if data.whitelist_enabled == true and rank ~= "admin" and rank ~= "moderator" and rank ~= "owner" then
        if type(data.whitelist) == "table" then
            for _, entry in ipairs(data.whitelist) do
                if KE.moderation.matches(entry, ids) then return 0 end
            end
        end
        KE.moderation.log("whitelist_denied", nil, name, ids.beammp, "Whitelist only")
        return "Whitelist only"
    end
    return 0
end

KE.io.logIncident = function(pid, kind, detail, otherPid)
    pcall(function()
        local p = state.participants[pid]
        local other = otherPid and state.participants[otherPid] or nil
        KE.io.logEvent("incident", string.format(
            '{"race_id":"%s","pid":%d,"name":"%s","kind":"%s","detail":"%s","other_pid":%s,"other_name":"%s"}',
            jsonEscape(state.race_id or ""), tonumber(pid) or 0, jsonEscape(p and p.name or MP.GetPlayerName(pid) or ""),
            jsonEscape(kind), jsonEscape(detail or ""), otherPid and tostring(tonumber(otherPid) or 0) or "null",
            jsonEscape(other and other.name or "")))
    end)
end

KE.io.raceResultsJsonFrom = function(entries)
    local rows = {}
    for _, entry in ipairs(entries or {}) do
        local pid, p = entry.pid, entry.p
        if type(p) == "table" then
            local dnf = p.dnf == true
            local disq = (p.disq == true) and not dnf
            local uid = (type(entry.uid) == "string" and KE.uid.isDurable(entry.uid)) and entry.uid
                or KE.uid.participantUid(pid, p)
            rows[#rows + 1] = string.format(
                '{"pid":%d,"name":"%s","place":%s,"time":%.2f,"penalty_sec":%d,"score":%d,"cp_progress":%d,"cp_total":%d,"dnf":%s,"disq":%s,"uid":"%s"}',
                tonumber(pid) or 0, jsonEscape(p.name or ""), p.place and tostring(p.place) or "null",
                tonumber(p.finish_time) or 0, tonumber(p.penalty_sec) or 0, tonumber(p.score) or 0,
                tonumber(p.cp_progress) or 0, tonumber(p.cp_total) or 0,
                tostring(dnf), tostring(disq), jsonEscape(uid or ""))
        end
    end
    return table.concat(rows, ",")
end

KE.io.raceResultsJson = function()
    local entries = {}
    for pid, p in pairs(state.participants or {}) do
        entries[#entries + 1] = { pid = pid, p = p }
    end
    return KE.io.raceResultsJsonFrom(entries)
end

KE.raceTrackLabel = nil

KE.io.logRaceEnd = function(reason)
    if not state.race_logged_active then return end
    pcall(function()
        KE.io.logEvent("race_end", string.format('{"race_id":"%s","reason":"%s","track":"%s","results":[%s]}',
            jsonEscape(state.race_id or ""), jsonEscape(reason or "stopped"),
            jsonEscape(KE.raceTrackLabel()), KE.io.raceResultsJson()))
    end)
    state.race_logged_active = false
    -- The end record has now landed beside its start. Rotation is safe after
    -- the pair is closed, even if the race state is still being finalized.
    pcall(function()
        KE.io.rotateEventsLogIfNeeded()
    end)
end

KE.io.newRaceId = function()
    state.race_id_counter = (state.race_id_counter or 0) + 1
    state.race_id = tostring(os.time()) .. "-" .. tostring(state.race_id_counter)
    return state.race_id
end

-- The heat and the final are separate race records. The track label carries
-- the stage so the history table and notifications can tell them apart
-- without a schema change; the optional stage field keeps the raw event
-- self-describing for future ingest work.
KE.raceTrackLabel = function()
    -- Derby has no finish/track: a leftover label from a previous drag or
    -- point race must not appear in the derby race record.
    if state.mode == "derby" then return "" end
    local label = state.finish and state.finish.label or ""
    local stage = state.heat_final and state.heat_final.stage
    if stage == "heat" then
        return label ~= "" and (label .. " · отбор") or "Отбор"
    elseif stage == "final" then
        return label ~= "" and (label .. " · финал") or "Финал"
    elseif stage == "single" then
        return label ~= "" and (label .. " · заезд") or "Заезд"
    end
    return label
end

KE.io.logRaceStart = function()
    pcall(function()
        local participants, pids = {}, {}
        for pid, p in pairs(state.participants) do
            pids[#pids + 1] = pid
            local car = (state.car_by_pid and state.car_by_pid[pid]) or nil
            local carLabel = (car and (car.name or car.model))
                or state.car_name or state.car_model or ""
            participants[#participants + 1] = string.format('{"pid":%d,"name":"%s","car":"%s","uid":"%s"}',
                tonumber(pid) or 0, jsonEscape(p.name or ""), jsonEscape(carLabel),
                jsonEscape(KE.uid.participantUid(pid, p)))
        end
        table.sort(pids, function(a, b)
            return (tonumber(a) or 0) < (tonumber(b) or 0)
        end)
        local globalCar = state.car_name or state.car_model or ""
        if (state.race_car_pick_mode or state.car_pick_mode) == "player" and pids[1] ~= nil then
            local firstCar = state.car_by_pid and state.car_by_pid[pids[1]]
            if firstCar then
                globalCar = firstCar.name or firstCar.model or globalCar
            end
        end
        local stage = state.heat_final and state.heat_final.stage
        local stageField = ""
        if stage == "heat" or stage == "final" or stage == "single" then
            stageField = ',"stage":"' .. jsonEscape(stage) .. '"'
        end
        KE.io.logEvent("race_start", string.format(
            '{"race_id":"%s","mode":"%s","format":"%s"%s,"car":"%s","track":"%s","participants":[%s]}',
            jsonEscape(state.race_id or ""), jsonEscape(state.mode or "race"), jsonEscape(state.race_format or "sprint"),
            stageField, jsonEscape(globalCar), jsonEscape(KE.raceTrackLabel()),
            table.concat(participants, ",")))
    end)
    state.race_logged_active = true
end

KE.io.logRaceFinish = function(pid, p)
    pcall(function()
        local dnf = p.dnf == true
        local disq = (p.disq == true) and not dnf
        KE.io.logEvent("race_finish", string.format(
            '{"race_id":"%s","pid":%d,"name":"%s","place":%s,"time":%.2f,"penalty_sec":%d,"score":%d,"cp_progress":%d,"cp_total":%d,"dnf":%s,"disq":%s,"uid":"%s"}',
            jsonEscape(state.race_id or ""), tonumber(pid) or 0, jsonEscape(p.name or ""),
            p.place and tostring(p.place) or "null", tonumber(p.finish_time) or 0,
            tonumber(p.penalty_sec) or 0, tonumber(p.score) or 0,
            tonumber(p.cp_progress) or 0, tonumber(p.cp_total) or 0,
            tostring(dnf), tostring(disq), jsonEscape(KE.uid.participantUid(pid, p))))
    end)
end

KE.io.cmdPathExists = function(path)
    local f = io.open(path, "r")
    if f then f:close(); return true end
    return false
end

KE.io.cmdReadOffset = function()
    local f = io.open(KE.files.CMD_OFFSET_FILE, "r")
    if not f then return 0 end
    local raw = f:read("*a") or ""
    f:close()
    local value = tonumber(raw:match("^%s*(%d+)"))
    return value or 0
end

KE.io.cmdWriteOffset = function(offset)
    local tmp = KE.io.tmpPathFor(KE.files.CMD_OFFSET_FILE)
    if not tmp then return end
    local f = io.open(tmp, "w")
    if not f then return end
    f:write(tostring(offset or 0))
    f:close()
    if not os.rename(tmp, KE.files.CMD_OFFSET_FILE) then os.remove(tmp) end
end

KE.io.cmdArchiveDropped = function(content, reason)
    if not content or content == "" then return 0 end
    local count = 0
    for line in content:gmatch("[^\n]+") do
        if line:gsub("%s+", "") ~= "" then count = count + 1 end
    end
    if count == 0 then return 0 end
    local stamp = tostring(os.time())
    local target = KE.files.CMD_FILE .. ".dropped-" .. stamp
    local n = 0
    while true do
        local existing = io.open(target, "r")
        if not existing then break end
        existing:close()
        n = n + 1
        target = KE.files.CMD_FILE .. ".dropped-" .. stamp .. "-" .. tostring(n)
    end
    local out = io.open(target, "w")
    if out then
        out:write(content)
        if content:sub(-1) ~= "\n" then out:write("\n") end
        out:close()
    end
    local label = target:match("[^/\\]+$") or target
    print("[KunetskaEvents] Dropped " .. tostring(count) .. " stale dashboard command(s) on init (" .. tostring(reason) .. "); saved to " .. label)
    KE.io.logEvent("cmd_dropped", string.format('{"count":%d,"reason":"%s","file":"%s"}',
        count, jsonEscape(reason or "server_restart"), jsonEscape(label)))
    return count
end

KE.io.cmdInit = function()
    local path = KE.files.CMD_FILE
    KE.rt.cmdAppendMode = KE.io.cmdPathExists(KE.files.CMD_APPEND_MARKER)
    KE.rt.cmdOffset = KE.io.cmdReadOffset()
    local size = 0
    local current = io.open(path, "rb")
    if current then
        size = current:seek("end") or 0
        current:close()
    end
    local processing = path .. ".processing"
    local leftover = io.open(processing, "rb")
    if leftover then
        local raw = leftover:read("*a") or ""
        leftover:close()
        if #raw > 0 then KE.io.cmdArchiveDropped(raw, "server_restart") end
        os.remove(processing)
    end
    if KE.rt.cmdAppendMode then
        if size < KE.rt.cmdOffset then
            KE.rt.cmdOffset = 0
            KE.io.cmdWriteOffset(0)
        elseif size > KE.rt.cmdOffset then
            -- Commands queued right before a restart/crash are preserved in
            -- an archive and logged instead of being silently replayed/lost.
            local af = io.open(path, "rb")
            if af then
                af:seek("set", KE.rt.cmdOffset)
                local tail = af:read("*a") or ""
                af:close()
                KE.io.cmdArchiveDropped(tail, "server_restart")
            end
            KE.rt.cmdOffset = size
            KE.io.cmdWriteOffset(size)
        end
    else
        if size > 0 then
            local lf = io.open(path, "rb")
            local raw = lf and (lf:read("*a") or "") or ""
            if lf then lf:close() end
            KE.io.cmdArchiveDropped(raw, "server_restart")
            os.remove(path)
        end
    end
end

KE.io.cmdTick = function(processLine)
    if not KE.rt.cmdAppendMode then
        local marker = io.open(KE.files.CMD_APPEND_MARKER, "r")
        if marker then
            marker:close()
            KE.rt.cmdAppendMode = true
            KE.rt.cmdOffset = KE.io.cmdReadOffset()
        end
    end
    if KE.rt.cmdAppendMode then
        local path = KE.files.CMD_FILE
        local f = io.open(path, "rb")
        if not f then
            if (KE.rt.cmdOffset or 0) ~= 0 then
                KE.rt.cmdOffset = 0
                KE.io.cmdWriteOffset(0)
            end
            return
        end
        local size = f:seek("end") or 0
        if size < (KE.rt.cmdOffset or 0) then
            KE.rt.cmdOffset = 0
        end
        f:seek("set", KE.rt.cmdOffset or 0)
        local content = f:read("*a") or ""
        f:close()
        if content ~= "" then
            local lastNl = content:match(".*()\n")
            if lastNl then
                local complete = content:sub(1, lastNl)
                for line in complete:gmatch("[^\n]+") do
                    local clean = line:gsub("\r", ""):gsub("^%s+", ""):gsub("%s+$", "")
                    if clean ~= "" and clean:sub(1, 1) ~= "#" then
                        processLine(clean)
                    end
                end
                KE.rt.cmdOffset = (KE.rt.cmdOffset or 0) + lastNl
                KE.io.cmdWriteOffset(KE.rt.cmdOffset)
            end
        end
        return
    end
    -- Legacy rename protocol for harnesses and older dashboards. New
    -- dashboards create the .append marker and never rename cmd.txt.
    local processingFile = KE.files.CMD_FILE .. ".processing"
    if os.rename(KE.files.CMD_FILE, processingFile) then
        local f = io.open(processingFile, "r")
        if f then
            local content = f:read("*all")
            f:close()
            if content and content ~= "" then
                for line in content:gmatch("[^\n]+") do
                    processLine(line)
                end
            end
        end
        os.remove(processingFile)
    end
end

KE.io.reconcileOrphanRace = function()
    pcall(function()
        local path = KE.files.EVENTS_LOG_FILE
        local f = io.open(path, "rb")
        if not f then return end
        local content = f:read("*a") or ""
        f:close()
        local open = {}
        local order = {}
        for line in content:gmatch("[^\n]+") do
            local kind = line:match('"type"%s*:%s*"([^"]+)"')
            if kind == "race_start" or kind == "race_end" then
                local rid = line:match('"race_id"%s*:%s*"([^"]*)"')
                if rid and rid ~= "" then
                    if kind == "race_start" then
                        if not open[rid] then
                            open[rid] = true
                            order[#order + 1] = rid
                        end
                    else
                        open[rid] = nil
                    end
                end
            end
        end
        for _, rid in ipairs(order) do
            if open[rid] then
                local payload = string.format(
                    '{"race_id":"%s","reason":"server_restart","track":"","results":[]}',
                    jsonEscape(rid))
                local previous = state.race_logged_active
                state.race_logged_active = true
                KE.io.logEvent("race_end", payload)
                state.race_logged_active = previous
                print("[KunetskaEvents] Closed orphaned race " .. tostring(rid) .. " (server_restart)")
            end
        end
    end)
end

KE.time.validTime = function(value)
    local hh, mm = tostring(value or ""):match("^(%d%d):(%d%d)$")
    hh, mm = tonumber(hh), tonumber(mm)
    if not hh or not mm or hh > 23 or mm > 59 then return nil end
    return string.format("%02d:%02d", hh, mm)
end

KE.writeStateJson = nil
KE.currentClockTime = function() end
KE.timeState = { base_todo = nil, base_epoch = nil, day_length = 1800, frozen = false, override = nil }
KE.time.timeToTodo = function(value)
    local time = KE.time.validTime(value)
    if not time then return nil end
    local hh, mm = time:match("^(%d%d):(%d%d)$")
    return ((tonumber(hh) * 60 + tonumber(mm)) / 1440 + 0.5) % 1
end

KE.time.todoToTime = function(todo)
    local minutes = math.floor((((todo + 0.5) % 1) * 1440) + 0.5) % 1440
    return string.format("%02d:%02d", math.floor(minutes / 60), minutes % 60)
end

KE.time.baseTodoNow = function()
    if KE.timeState.base_todo == nil then return nil end
    if KE.timeState.frozen then return KE.timeState.base_todo end
    return (KE.timeState.base_todo + (os.time() - (KE.timeState.base_epoch or os.time())) / (KE.timeState.day_length or 1800)) % 1
end

KE.time.nowTodo = function()
    if KE.timeState.override then return KE.time.timeToTodo(KE.timeState.override) end
    return KE.time.baseTodoNow()
end

KE.currentClockTime = function()
    local todo = KE.time.nowTodo()
    return todo and KE.time.todoToTime(todo) or nil
end

KE.time.persistTimeState = function()
    if not moduleFlags.time then return end
    if KE.timeState.base_todo == nil or not KE.timeState.base_epoch then return end
    local tmp = KE.io.tmpPathFor(KE.files.TIME_STATE_FILE)
    if not tmp then return end
    local f = io.open(tmp, "w")
    if not f then return end
    f:write(string.format('{"base_todo":%.9f,"base_epoch":%d,"day_length":%d,"frozen":%s}\n',
        KE.timeState.base_todo, KE.timeState.base_epoch, KE.timeState.day_length, tostring(KE.timeState.frozen == true)))
    f:close()
    os.rename(tmp, KE.files.TIME_STATE_FILE)
end

KE.time.loadTimeState = function()
    if not moduleFlags.time then return end
    local f = io.open(KE.files.TIME_STATE_FILE, "r")
    if f then
        local raw = f:read("*all") or ""
        f:close()
        local todo = tonumber(raw:match('"base_todo"%s*:%s*([%d%.%-]+)'))
        local epoch = tonumber(raw:match('"base_epoch"%s*:%s*(%d+)'))
        local length = tonumber(raw:match('"day_length"%s*:%s*(%d+)'))
        local frozenValue = raw:match('"frozen"%s*:%s*(%a+)')
        local frozen = frozenValue == "true"
        local validLength = length == 900 or length == 1800 or length == 7200 or length == 86400
        if todo and todo >= 0 and todo < 1 and epoch and epoch > 0
            and validLength and (frozenValue == "true" or frozenValue == "false") then
            KE.timeState.base_todo = todo
            KE.timeState.base_epoch = epoch
            KE.timeState.day_length = length
            KE.timeState.frozen = frozen
            if not frozen then KE.timeState.base_todo = (todo + (os.time() - epoch) / KE.timeState.day_length) % 1 end
            KE.timeState.base_epoch = os.time()
            KE.time.persistTimeState()
            return
        end
    end
    KE.timeState.base_todo = KE.time.timeToTodo("12:00")
    KE.timeState.base_epoch = os.time()
    KE.timeState.day_length = 1800
    KE.timeState.frozen = false
    KE.timeState.override = nil
    KE.time.persistTimeState()
end

KE.time.broadcastTime = function(playerID)
    if not moduleFlags.time then return end
    local current = KE.currentClockTime()
    if not current then return end
    state.current_time = current
    local payload = string.format("%s|%d|%d", current, KE.timeState.day_length, KE.timeState.frozen and 1 or 0)
    MP.TriggerClientEvent(playerID or -1, "ke_time_sync", payload)
end

KE.time.setClockTime = function(value)
    if not moduleFlags.time then return false end
    local todo = KE.time.timeToTodo(value)
    if not todo then return false end
    KE.timeState.base_todo, KE.timeState.base_epoch, KE.timeState.override = todo, os.time(), nil
    state.current_time = KE.time.validTime(value)
    KE.time.persistTimeState()
    KE.time.broadcastTime(-1)
    KE.writeStateJson()
    return true
end

KE.beginPendingTimeEvent = nil

KE.writeStateJson = function()
    local tmpFile = KE.io.tmpPathFor(KE.files.STATE_FILE)
    if not tmpFile then return end
    local f = io.open(tmpFile, "w")
    if not f then return end

    local finishJson = "null"
    if state.finish then
        finishJson = string.format('{"x":%.2f,"y":%.2f,"z":%.2f,"radius":%.1f,"label":"%s"}',
            finiteNum(state.finish.x) or 0, finiteNum(state.finish.y) or 0,
            finiteNum(state.finish.z) or 0, finiteNum(state.finish.radius) or 0,
            jsonEscape(state.finish.label or ""))
    end

    local partsArr = {}
    for pid, p in pairs(state.participants) do
        local distVal = p.dist and string.format("%.1f", finiteNum(p.dist) or 0) or "null"
        local ftVal = p.finish_time and string.format("%.2f", finiteNum(p.finish_time) or 0) or "null"
        local plVal = p.place and tostring(p.place) or "null"
        local dqVal = (p.dq_reason and p.dq_reason ~= "") and ('"' .. jsonEscape(p.dq_reason) .. '"') or "null"
        partsArr[#partsArr + 1] = string.format(
            '{"pid":%d,"name":"%s","finished":%s,"finish_time":%s,"place":%s,"resets":%d,"penalty_sec":%d,"disq":%s,"dnf":%s,"dist":%s,' ..
            '"damage_points":%d,"time_points":%d,"repair_points":%d,"score":%d,"hits":%d,' ..
            '"cut_count":%d,"cut_penalties":%d,"cp_progress":%d,"cp_total":%d,"ring_laps_done":%d,"drag_violations":%d,"recoveries":%d,"dq_reason":%s}',
            pid, jsonEscape(p.name), tostring(p.finished), ftVal, plVal, p.resets or 0, p.penalty_sec or 0, tostring(p.disq), tostring(p.dnf == true), distVal,
            p.damage_points or 0, p.time_points or 0, p.repair_points or 0, p.score or 0, p.hits or 0,
            p.cut_count or 0, p.cut_penalties or 0, p.cp_progress or 0, p.cp_total or 0, p.ring_laps_done or 0, p.drag_violations or 0, p.recoveries or 0, dqVal
        )
    end

    local orderArr = {}
    for _, item in ipairs(state.finish_order) do
        orderArr[#orderArr + 1] = string.format(
            '{"place":%d,"name":"%s","time":%.2f,"resets":%d,"penalty_sec":%d,"score":%d}',
            item.place, jsonEscape(item.name), finiteNum(item.time) or 0, item.resets or 0, item.penalty_sec or 0, item.score or 0
        )
    end

    local elapsed = 0
    if state.phase == "racing" and state.race_start_time > 0 then
        elapsed = os.time() - state.race_start_time
    end

    local proposalJson = "null"
    if state.proposal then
        local pr = state.proposal
        proposalJson = string.format(
            '{"active":%s,"proposer":"%s","yes":%d,"no":%d,"seconds_left":%d,"cooldown_until":%d}',
            tostring(pr.active), jsonEscape(pr.proposer_name or ""), pr.yes or 0, pr.no or 0,
            math.max(0, math.ceil((pr.expires_at or 0) - os.time())), pr.cooldown_until or 0)
    end

    local currentTime = KE.currentClockTime()
    state.current_time = currentTime
    local payload = string.format(
        '{"phase":"%s","mode":"%s","duel_active":%s,"race_id":"%s","race_format":"%s","ring_laps":%d,"rally_surface":"%s","time":"%s","time_available":%s,"time_module":%s,"time_frozen":%s,"time_day_length":%d,"car_model":"%s","car_name":"%s","car_config":"%s","winter_tires":%s,"allow_repair":%s,"countdown":%d,"elapsed":%d,"finish":%s,"participants":[%s],"finish_order":[%s],' ..
            '"powerup_mode":"%s","checkpoints_enabled":%s,"dnf_broken":%s,"collision_mode":"%s","collision_both":%s,"repair_mode":"%s","free_mech_repair":%s,"auto_dnf_delay":"%s","reset_limit":%d,"finish_radius":%.1f,"proposal":%s,' ..
            '"ready_count":%d,"ready_total":%d,"ready_deadline":%d,"ready_required":%d,"car_pick_mode":"%s"}',
        jsonEscape(state.phase),
        jsonEscape(state.mode),
        tostring(state.duel_active == true),
        jsonEscape(state.race_id or ""),
        jsonEscape(state.race_format or "sprint"),
        math.max(2, math.min(5, math.floor(tonumber(state.ring_laps) or 3))),
        jsonEscape(state.rally_surface or ""),
        jsonEscape(currentTime or ""),
        tostring(moduleFlags.time and currentTime ~= nil),
        tostring(moduleFlags.time),
        tostring(KE.timeState.frozen == true),
        KE.timeState.day_length or 1800,
        jsonEscape(state.car_model),
        jsonEscape(state.car_name),
        jsonEscape(state.car_config),
        tostring(state.winter_tires == true),
        tostring(state.allow_repair),
        state.countdown_left or 0,
        elapsed,
        finishJson,
        table.concat(partsArr, ","),
        table.concat(orderArr, ","),
        jsonEscape(moduleFlags.powerups and (state.powerup_mode or "arcade") or "off"),
        tostring(state.checkpoints_enabled),
        tostring(state.dnf_broken),
        jsonEscape(state.collision_mode or "off"),
        tostring(state.collision_both),
        jsonEscape(state.repair_mode or "disq"),
        tostring(state.free_mech_repair == true),
        jsonEscape(state.auto_dnf_delay or "10"),
        tonumber(state.reset_limit) or 2,
        tonumber(state.finish_radius) or 15,
        proposalJson,
        tonumber(state.ready_count) or 0,
        tonumber(state.ready_total) or 0,
        tonumber(state.ready_deadline) or 0,
        tonumber(state.ready_required) or 0,
        jsonEscape(state.car_pick_mode or "random")
    )
    f:write(payload)
    f:close()
    os.rename(tmpFile, KE.files.STATE_FILE)
    KE.rt.stateDirty = false
    KE.rt.stateLastWriteTick = KE.rt.tickCounter or 0
    KE.rt.stateLastTime = currentTime
end

KE.io.stateFileExists = function()
    local f = io.open(KE.files.STATE_FILE, "r")
    if f then f:close() return true end
    return false
end

local function writePlayersJson(force, excludePid)
    local players = MP.GetPlayers() or {}
    local cache = KE.rt.playerIds or {}
    KE.rt.playerIds = cache
    local skipPid = excludePid ~= nil and tonumber(excludePid) or nil
    if skipPid then cache[skipPid] = nil end
    local sigParts = {}
    local entries = {}
    for pid, name in pairs(players) do
        local npid = tonumber(pid) or 0
        if not (skipPid and npid == skipPid) then
            local pname = tostring(name or "")
            local cached = cache[npid]
            if cached and cached.name ~= pname then cached = nil end
            if not cached and type(MP.GetPlayerIdentifiers) == "function" then
                local ok, raw = pcall(MP.GetPlayerIdentifiers, npid)
                if ok and type(raw) == "table" then
                    cached = {
                        name = pname,
                        beammp = raw.beammp or "",
                        ip = runtimeFallback and "" or (raw.ip or ""),
                    }
                    cache[npid] = cached
                end
            end
            entries[#entries + 1] = {
                pid = npid, name = pname,
                ids = cached or { beammp = "", ip = "" },
            }
            sigParts[#sigParts + 1] = tostring(npid) .. ":" .. pname
        end
    end
    if skipPid then cache[skipPid] = nil end
    table.sort(sigParts)
    local sig = table.concat(sigParts, ",")
    local changed = KE.rt.playersSig ~= sig
    if not force and not changed and #entries == 0 then
        return false
    end
    local rows = {}
    for _, entry in ipairs(entries) do
        local ids = entry.ids
        if runtimeFallback then
            -- Fallback runtime: never persist client IP addresses.
            rows[#rows + 1] = string.format('{"id":%d,"name":"%s","beammp":"%s"}',
                entry.pid, jsonEscape(entry.name), jsonEscape(ids.beammp))
        else
            rows[#rows + 1] = string.format('{"id":%d,"name":"%s","beammp":"%s","ip":"%s"}',
                entry.pid, jsonEscape(entry.name), jsonEscape(ids.beammp), jsonEscape(ids.ip))
        end
    end
    table.sort(rows)
    local tmp = KE.io.tmpPathFor(KE.files.PLAYERS_FILE)
    if not tmp then return false end
    local f = io.open(tmp, "w")
    if not f then return false end
    f:write('{"players":[' .. table.concat(rows, ",") .. '],"updated":' .. os.time() .. '}')
    f:close()
    os.rename(tmp, KE.files.PLAYERS_FILE)
    KE.rt.playersSig = sig
    return true
end

local function loadSettings()
    state.reset_limit = 2
    state.winter_tires = false
    state.free_mech_repair = true
    state.auto_dnf_delay = "10"
    state.cut_mode = "penalty"
    state.cut_penalty_sec = 10
    state.cut_limit = 3
    state.drag_mode = "penalty"
    state.drag_penalty_sec = 20
    state.drag_limit = 3
    state.ring_laps = 3
    state.tracks_mode = "library"
    state.tracks_max = 25
    state.tracks_dedupe = true
    if not powerupModeLocked() then
        state.powerup_mode = moduleFlags.powerups and "arcade" or "off"
        state.powerups_enabled = moduleFlags.powerups
        state.pending_powerup_mode = nil
    end
    local carPickModeFromFile = nil
    local f = io.open(KE.files.SETTINGS_FILE, "r")
    if f then
    for line in f:lines() do
        line = line:gsub("\r", "")
        local k, v = line:match("^([^=]+)=(.+)$")
        if k and v then
            if k == "allow_repair" then state.allow_repair = (v == "1")
            elseif k == "cut_mode" then
                if v == "off" or v == "penalty" or v == "disq" then state.cut_mode = v end
            elseif k == "cut_penalty_sec" then
                local n = tonumber(v)
                if n then state.cut_penalty_sec = math.max(5, math.min(60, math.floor(n))) end
            elseif k == "cut_limit" then
                local n = tonumber(v)
                if n then state.cut_limit = math.max(0, math.min(10, math.floor(n))) end
            elseif k == "drag_mode" then
                if v == "off" or v == "penalty" or v == "disq" then state.drag_mode = v end
            elseif k == "drag_penalty_sec" then
                local n = tonumber(v)
                if n then state.drag_penalty_sec = math.max(5, math.min(120, math.floor(n))) end
            elseif k == "drag_limit" then
                local n = tonumber(v)
                if n then state.drag_limit = math.max(0, math.min(10, math.floor(n))) end
            elseif k == "ring_laps" then
                local n = tonumber(v)
                if n then state.ring_laps = math.max(2, math.min(5, math.floor(n))) end
            elseif k == "race_format" then
                local fmt = "sprint"
                if v == "sprint" or v == "heat_final" or v == "drag" or v == "rally"
                    or v == "ring" or v == "derby" then
                    fmt = v
                end
                state.configured_format = fmt
                state.race_format = fmt
            elseif k == "repair_mode" then state.repair_mode = v
            elseif k == "random_start" then state.random_start = (v == "1")
            elseif k == "bomzh_filter" then state.bomzh_filter = (v == "1")
            elseif k == "winter_tires" then state.winter_tires = (v == "1")
            elseif k == "collision_mode" then state.collision_mode = v
            elseif k == "collision_both" then state.collision_both = (v == "1")
            elseif k == "countdown_sec" then state.countdown_sec = tonumber(v) or 10
            elseif k == "finish_timeout" then
                state.finish_timeout_sec = clampFinishTimeout(v)
            elseif k == "reset_limit" and v:match("^[0-5]$") then
                state.reset_limit = tonumber(v)
            elseif (k == "ready_check_enabled" or k == "ready_check") and state.ready_check_override == nil then
                state.ready_check_enabled = (v == "1")
            elseif k == "dnf_broken" then state.dnf_broken = (v == "1")
            elseif k == "free_mech_repair" then
                if v == "1" then state.free_mech_repair = true
                elseif v == "0" then state.free_mech_repair = false end
            elseif k == "auto_dnf_delay" then
                if v == "0" or v == "5" or v == "10" or v == "15" or v == "off" then
                    state.auto_dnf_delay = v
                end
            elseif k == "checkpoints_enabled" then
                state.checkpoints_default = (v == "1")
                state.checkpoints_enabled = state.checkpoints_default
            elseif k == "language" then
                -- Missing key keeps the English default; anything but "ru" is en.
                state.language = (v == "ru") and "ru" or "en"
            elseif k == "finish_radius" then state.finish_radius = tonumber(v) or state.finish_radius
            elseif k == "powerup_mode" then
                if not powerupModeLocked() then
                    local mode = KE_POWERUP_MODES[v] and v or "off"
                    state.powerup_mode = moduleFlags.powerups and mode or "off"
                    state.powerups_enabled = moduleFlags.powerups and state.powerup_mode ~= "off"
                end
            elseif k == "balance_enabled" then
                state.balance_enabled = (v == "1")
            elseif k == "sabotage_target" then
                if v == "random" then
                    state.sabotage_target = "random"
                elseif v == "top_self" or v == "self" or v == "first" or v == "second" then
                    -- top_self is the combined pool; old single-target values fold into it.
                    state.sabotage_target = "top_self"
                end
            elseif k == "tracks_mode" then
                local mode = v:lower()
                if mode == "generate" then
                    state.tracks_mode = "generate"
                else
                    state.tracks_mode = "library"
                end
            elseif k == "tracks_max" then
                local n = tonumber(v)
                if n then state.tracks_max = math.max(10, math.min(100, math.floor(n))) end
            elseif k == "tracks_dedupe" then
                -- Deduplication is always on; the key stays for old configs.
                state.tracks_dedupe = true
            elseif k == "car_pick_mode" then
                -- Missing or unknown value falls back to random.
                if v == "player" or v == "vote" then
                    carPickModeFromFile = v
                else
                    carPickModeFromFile = "random"
                end
            end
        end
    end
    f:close()
    end
    -- settings.txt wins when its car_pick_mode changed; a dashboard command
    -- (SET_CAR_PICK_MODE) applies immediately for the next launch while the
    -- file still carries the previous value.
    local seenPickMode = carPickModeFromFile or ""
    if seenPickMode ~= (state.car_pick_mode_file or "") then
        state.car_pick_mode_file = seenPickMode
        state.car_pick_mode_override = nil
        state.car_pick_mode = carPickModeFromFile or "random"
    elseif state.car_pick_mode_override ~= nil then
        state.car_pick_mode = state.car_pick_mode_override
    elseif carPickModeFromFile ~= nil then
        state.car_pick_mode = carPickModeFromFile
    else
        state.car_pick_mode = "random"
    end
    -- A checkpoint repair policy or the ring format needs checkpoints
    -- generated on the client.
    if state.repair_mode == "checkpoint" or state.race_format == "ring"
        or state.configured_format == "ring" then
        state.checkpoints_enabled = true
    end
    if state.finish and state.finish_radius then
        state.finish.radius = state.finish_radius
    end
    if not moduleFlags.powerups then
        state.powerups_enabled = false
        state.powerup_mode = "off"
        state.pending_powerup_mode = nil
        state.balance_enabled = false
        state.taken_powerups = nil
    end
end

-- settings.txt is owned by the dashboard: the panel writes it and then sends
-- SET_LANGUAGE. Lua never writes the file, so there is exactly one writer.
local function saveFinishPoint()
    if not state.finish then return end
    local f = io.open(KE.files.FINISH_FILE, "w")
    if not f then return end
    local label = tostring(state.finish.label or ""):gsub("[|\r\n]", " ")
    -- Drag labels are ephemeral: the picker recomputes them, and a persisted
    -- drag label would leak into the next non-drag race after a restart.
    if state.drag_label and label == state.drag_label:gsub("[|\r\n]", " ") then
        label = ""
    end
    f:write(string.format("%.2f|%.2f|%.2f|%.1f|%s\n",
        finiteNum(state.finish.x) or 0, finiteNum(state.finish.y) or 0, finiteNum(state.finish.z) or 0,
        finiteNum(state.finish.radius or state.finish_radius) or 0,
        label))
    f:close()
end

local function loadFinishPoint()
    local f = io.open(KE.files.FINISH_FILE, "r")
    if not f then return end
    local line = f:read("*l") or ""
    f:close()
    local x, y, z, r, label = line:match("^([%-%.%d]+)|([%-%.%d]+)|([%-%.%d]+)|([%-%.%d]+)|?(.*)$")
    x, y, z, r = tonumber(x), tonumber(y), tonumber(z), tonumber(r)
    if x and y and z then
        state.finish = { x = x, y = y, z = z, radius = r or state.finish_radius or 15, label = label }
        -- Keep the scalar radius in sync with the restored point. loadSettings
        -- mirrors finish_radius back onto finish.radius, so a stale default
        -- here used to silently shrink the saved finish circle.
        state.finish_radius = state.finish.radius
    end
end

local function loadPool()
    local pool = {}
    local f = io.open(KE.files.POOL_FILE, "r")
    if not f then
        -- Missing or unreadable pool file: keep the built-in stock list so a
        -- fresh install still works.
        return KE.const.FALLBACK_POOL
    end
    local function splitCsv(raw)
        local out = {}
        for token in (tostring(raw or "") .. ","):gmatch("([^,]*),") do
            out[#out + 1] = token
        end
        return out
    end
    local function trimStr(v)
        return (tostring(v or ""):gsub("^%s+", ""):gsub("%s+$", ""))
    end
    local function parseNum(v)
        local t = trimStr(v)
        if t == "" then return nil end
        return tonumber(t)
    end
    for line in f:lines() do
        line = line:gsub("\r", "")
        if line ~= "" and not line:match("^#") then
            local parts = {}
            for token in (line .. "|"):gmatch("([^|]*)|") do
                parts[#parts + 1] = token
            end
            local model = parts[1]
            local name = parts[2]
            local cfgTokens = splitCsv(parts[3] or "")
            local hpTokens = splitCsv(parts[4] or "")
            local weightTokens = splitCsv(parts[5] or "")
            local driveTokens = splitCsv(parts[6] or "")
            local transTokens = splitCsv(parts[7] or "")
            local topTokens = splitCsv(parts[8] or "")
            local accelTokens = splitCsv(parts[9] or "")
            local torqueTokens = splitCsv(parts[10] or "")
            local inductionTokens = splitCsv(parts[11] or "")
            local previewTokens = splitCsv(parts[12] or "")
            if model and model ~= "" then
                local cfgs, metas = {}, {}
                for idx, rawCfg in ipairs(cfgTokens) do
                    if rawCfg ~= "" then
                        cfgs[#cfgs + 1] = rawCfg
                        local mi = #cfgs
                        metas[mi] = {
                            hp = parseNum(hpTokens[idx]),
                            weight = parseNum(weightTokens[idx]),
                            drive = trimStr(driveTokens[idx]),
                            trans = trimStr(transTokens[idx]),
                            top = parseNum(topTokens[idx]),
                            accel = parseNum(accelTokens[idx]),
                            torque = parseNum(torqueTokens[idx]),
                            induction = trimStr(inductionTokens[idx]),
                            preview = trimStr(previewTokens[idx]),
                        }
                    end
                end
                pool[#pool + 1] = {
                    model = model,
                    name = (name and name ~= "") and name or model,
                    configs = cfgs,
                    meta = metas,
                }
            end
        end
    end
    f:close()
    -- A file with only a comment is a deliberately empty pool (all cars were
    -- filtered out). Do not silently fall back to unrelated stock cars.
    return pool
end

KE.const.BAD_MOD_CFGS = {
    "drag", "race", "track", "drift", "rally", "hillclimb", "time", "gt3", "gt4",
    "jato", "jet", "rocket", "81v8", "496", "turbine", "prostock", "supercar",
    "hyper", "tuned", "stage", "biturbo", "twinturbo", "brabus", "mansory",
    "competition", "sport", "rs", "amg", "tuning"
}

local function isBadModConfig(c)
    local low = tostring(c or ""):lower()
    for _, kw in ipairs(KE.const.BAD_MOD_CFGS) do
        if low:find(kw, 1, true) then
            return true
        end
    end
    return false
end

-- Winter map support: configs generated for winter start with ke_winter_.
-- In winter mode prefer those configs; off-season hide them. If a filter
-- would leave nothing, fall back to the unfiltered list so a race still starts.
local function seasonConfigCandidates(configs, winter, useBomzh)
    local source = {}
    for _, c in ipairs(configs or {}) do
        if not (useBomzh and isBadModConfig(c)) then
            source[#source + 1] = c
        end
    end
    if #source == 0 and configs and #configs > 0 then
        for _, c in ipairs(configs) do source[#source + 1] = c end
    end
    local winterOnly, normalOnly = {}, {}
    for _, c in ipairs(source) do
        if tostring(c or ""):lower():sub(1, 10) == "ke_winter_" then
            winterOnly[#winterOnly + 1] = c
        else
            normalOnly[#normalOnly + 1] = c
        end
    end
    if winter then
        if #winterOnly > 0 then return winterOnly end
    elseif #normalOnly > 0 then
        return normalOnly
    end
    return source
end

local function pickRandomCar(ignoreFormat)
    local pool = loadPool()
    if not pool or #pool == 0 then return nil end
    math.randomseed(os.time() + KE.rt.tickCounter * 31)
    local winter = state.winter_tires == true
    if not ignoreFormat and state.race_format == "rally" then
        local surface = state.rally_surface or "gravel"
        local options, fallback = {}, {}
        for _, entry in ipairs(pool) do
            local modelLow = tostring(entry.model or ""):lower()
            local nameLow = tostring(entry.name or ""):lower()
            local cfgs = seasonConfigCandidates(entry.configs, winter, false)
            for _, c in ipairs(cfgs) do
                local cLow = tostring(c):lower()
                if cLow:find("rally", 1, true) or modelLow:find("rally", 1, true) or nameLow:find("rally", 1, true) then
                    local item = { entry = entry, cfg = c }
                    local isAsphalt = cLow:find("asphalt", 1, true) ~= nil
                        or cLow:find("_asp", 1, true) ~= nil
                    local isGravel = cLow:find("gravel", 1, true) ~= nil
                        or cLow:find("dirt", 1, true) ~= nil
                    local wrong = (surface == "asphalt" and isGravel)
                        or (surface == "gravel" and isAsphalt)
                    if not wrong then options[#options + 1] = item end
                    fallback[#fallback + 1] = item
                end
            end
        end
        if #options == 0 then options = fallback end
        if #options > 0 then
            local pick = options[math.random(1, #options)]
            local seed = math.random(1, 999999)
            return pick.entry.model, pick.entry.name, pick.cfg, seed
        end
    end
    -- Prefer models that actually have a config for the current season; fall
    -- back to the whole pool when none do.
    local eligible = {}
    for _, item in ipairs(pool) do
        local hasSeason = false
        for _, c in ipairs(item.configs or {}) do
            local isWinter = tostring(c or ""):lower():sub(1, 10) == "ke_winter_"
            if isWinter == winter then
                hasSeason = true
                break
            end
        end
        if hasSeason then eligible[#eligible + 1] = item end
    end
    local entry
    if #eligible > 0 then
        entry = eligible[math.random(1, #eligible)]
    else
        entry = pool[math.random(1, #pool)]
    end
    local cfg = "__random__"
    if entry.configs and #entry.configs > 0 then
        local candidates = seasonConfigCandidates(entry.configs, winter, state.bomzh_filter)
        cfg = candidates[math.random(1, #candidates)]
    end
    local seed = math.random(1, 999999)
    return entry.model, entry.name, cfg, seed
end

-- Strip the field separators used by the roulette packet so a car name or
-- config with "|" or ";" cannot break parsing on the client.
local function sanitizeRouletteToken(value)
    local s = tostring(value or "")
    s = s:gsub("[|;]", " ")
    s = s:gsub("[\r\n\t]", " ")
    return s
end

-- ================= PLAYER CAR PICKER POOL =================
-- Unified eligible candidate list for the per-player car picker. Mirrors the
-- seasonal/winter and rally surface filtering of pickRandomCar, deduplicated by
-- model, stable order, capped at CAR_PICK_MAX_CHOICES (40).
KE.carPool = {}

KE.carPool.sanitizeText = function(value, maxChars)
    local s = tostring(value or "")
    s = s:gsub("[|~;\r\n\t%c]", " ")
    s = s:gsub("%s+", " ")
    s = s:gsub("^%s+", ""):gsub("%s+$", "")
    local limit = tonumber(maxChars) or 64
    local out, chars, i = {}, 0, 1
    while i <= #s and chars < limit do
        local b = s:byte(i)
        local len = 1
        if b >= 240 then len = 4
        elseif b >= 224 then len = 3
        elseif b >= 192 then len = 2 end
        if i + len - 1 > #s then len = 1 end
        out[#out + 1] = s:sub(i, i + len - 1)
        chars = chars + 1
        i = i + len
    end
    return (table.concat(out):gsub("%s+$", ""))
end

KE.carPool.numberText = function(value)
    local n = tonumber(value)
    if n == nil then return "" end
    if n == math.floor(n) then
        return string.format("%d", math.floor(n))
    end
    return tostring(n)
end

KE.carPool.metaForConfig = function(entry, cfg)
    if not entry then return {} end
    local cfgs = entry.configs or {}
    local metas = entry.meta or {}
    for i, c in ipairs(cfgs) do
        if c == cfg then return metas[i] or {} end
    end
    return {}
end

-- Power displayed by the race intro: use the panel-derived active_pool
-- metadata (covers mods whose info_*.json has no Power field).  Fall back to
-- any positive hp of the same model when the exact config is absent.
KE.carPool.hpFor = function(model, cfg)
    local m = tostring(model or "")
    if m == "" then return nil end
    local c = tostring(cfg or "")
    local pool = loadPool() or {}
    local fallback = nil
    for _, entry in ipairs(pool) do
        if entry.model == m then
            local meta = KE.carPool.metaForConfig(entry, c)
            local hp = tonumber(meta and meta.hp)
            if hp and hp > 0 then return hp end
            if not fallback then
                for _, item in ipairs(entry.meta or {}) do
                    local v = tonumber(item and item.hp)
                    if v and v > 0 then fallback = v; break end
                end
            end
        end
    end
    return fallback
end

KE.carPool.buildWireItem = function(opt)
    local S = KE.carPool.sanitizeText
    return table.concat({
        S(opt.wireModel or opt.model, 64),
        S(opt.wireName or opt.name or opt.model, 80),
        S(opt.config or "__random__", 120),
        KE.carPool.numberText(opt.hp),
        KE.carPool.numberText(opt.weight),
        S(opt.drive or "", 24),
        S(opt.trans or "", 24),
        KE.carPool.numberText(opt.top),
        KE.carPool.numberText(opt.accel),
        KE.carPool.numberText(opt.torque),
        S(opt.induction or "", 32),
        S(opt.preview or "", 160),
    }, "|")
end

KE.carPool.entryRallyCfgs = function(entry, surface, winter)
    local modelLow = tostring(entry.model or ""):lower()
    local nameLow = tostring(entry.name or ""):lower()
    local cfgs = seasonConfigCandidates(entry.configs, winter, false)
    local options, fallback = {}, {}
    for _, c in ipairs(cfgs) do
        local cLow = tostring(c):lower()
        if cLow:find("rally", 1, true) or modelLow:find("rally", 1, true)
            or nameLow:find("rally", 1, true) then
            fallback[#fallback + 1] = c
            local isAsphalt = cLow:find("asphalt", 1, true) ~= nil
                or cLow:find("_asp", 1, true) ~= nil
            local isGravel = cLow:find("gravel", 1, true) ~= nil
                or cLow:find("dirt", 1, true) ~= nil
            local wrong = (surface == "asphalt" and isGravel)
                or (surface == "gravel" and isAsphalt)
            if not wrong then options[#options + 1] = c end
        end
    end
    return options, fallback
end

KE.carPool.choices = function(format, surface, limit)
    local pool = loadPool()
    if not pool or #pool == 0 then return {} end
    local winter = state.winter_tires == true
    local fmt = format or state.race_format or "sprint"
    local surf = surface or state.rally_surface or "gravel"
    local maxChoices = tonumber(limit) or KE.const.CAR_PICK_MAX_CHOICES or 40
    local ordered = {}
    if fmt == "rally" then
        local optionSet, optionOrder, fallbackSet, fallbackOrder = {}, {}, {}, {}
        local seenModels = {}
        for _, entry in ipairs(pool) do
            local model = tostring(entry.model or "")
            if model ~= "" and not seenModels[model] then
                seenModels[model] = true
                local options, fallback = KE.carPool.entryRallyCfgs(entry, surf, winter)
                if #options > 0 and not optionSet[model] then
                    optionSet[model] = true
                    optionOrder[#optionOrder + 1] = entry
                end
                if #fallback > 0 and not fallbackSet[model] then
                    fallbackSet[model] = true
                    fallbackOrder[#fallbackOrder + 1] = entry
                end
            end
        end
        if #optionOrder > 0 then ordered = optionOrder
        elseif #fallbackOrder > 0 then ordered = fallbackOrder end
    end
    if #ordered == 0 then
        local eligible = {}
        for _, entry in ipairs(pool) do
            local hasSeason = false
            for _, c in ipairs(entry.configs or {}) do
                local isWinter = tostring(c or ""):lower():sub(1, 10) == "ke_winter_"
                if isWinter == winter then hasSeason = true; break end
            end
            if hasSeason then eligible[#eligible + 1] = entry end
        end
        if #eligible == 0 then eligible = pool end
        ordered = eligible
    end
    local out, seen = {}, {}
    for _, entry in ipairs(ordered) do
        local model = tostring(entry.model or "")
        if model ~= "" and not seen[model] then
            seen[model] = true
            local wireModel = KE.carPool.sanitizeText(model, 64)
            if wireModel ~= "" then
                local wireName = KE.carPool.sanitizeText(entry.name or model, 80)
                if wireName == "" then wireName = wireModel end
                out[#out + 1] = {
                    model = entry.model,
                    name = entry.name or model,
                    wireModel = wireModel,
                    wireName = wireName,
                }
                if #out >= maxChoices then break end
            end
        end
    end
    return out
end

KE.carPool.entryConfigFor = function(entry, format, surface)
    local winter = state.winter_tires == true
    local fmt = format or state.race_format or "sprint"
    local surf = surface or state.rally_surface or "gravel"
    local cfg = nil
    if fmt == "rally" then
        local options, fallback = KE.carPool.entryRallyCfgs(entry, surf, winter)
        if #options > 0 then cfg = options[math.random(1, #options)]
        elseif #fallback > 0 then cfg = fallback[math.random(1, #fallback)] end
    end
    if not cfg then
        cfg = "__random__"
        if entry.configs and #entry.configs > 0 then
            local candidates = seasonConfigCandidates(entry.configs, winter, state.bomzh_filter)
            if #candidates > 0 then cfg = candidates[math.random(1, #candidates)] end
        end
    end
    local seed = math.random(1, 999999)
    local meta = KE.carPool.metaForConfig(entry, cfg)
    return cfg, seed, meta
end

KE.carPool.pickForModel = function(model, format, surface)
    local pool = loadPool()
    if not pool then return nil end
    local entry = nil
    for _, item in ipairs(pool) do
        if item.model == model then entry = item; break end
    end
    if not entry then return nil end
    local cfg, seed = KE.carPool.entryConfigFor(entry, format, surface)
    return entry.model, entry.name or entry.model, cfg, seed
end

-- Build fixed cards for a given choice list: one random config and seed per
-- model, plus the matching active_pool metadata and 12-field wire item.
KE.carPool.optionsForChoices = function(choices, format, surface)
    local pool = loadPool() or {}
    local byModel = {}
    for _, entry in ipairs(pool) do
        local m = tostring(entry.model or "")
        if m ~= "" and not byModel[m] then byModel[m] = entry end
    end
    local out = {}
    for _, item in ipairs(choices or {}) do
        local entry = byModel[item.model]
        if entry then
            local cfg, seed, meta = KE.carPool.entryConfigFor(entry, format, surface)
            local opt = {
                model = item.model,
                name = item.name or item.model,
                wireModel = item.wireModel,
                wireName = item.wireName,
                config = cfg,
                seed = seed,
                hp = meta.hp,
                weight = meta.weight,
                drive = meta.drive or "",
                trans = meta.trans or "",
                top = meta.top,
                accel = meta.accel,
                torque = meta.torque,
                induction = meta.induction or "",
                preview = meta.preview or "",
            }
            opt.wireItem = KE.carPool.buildWireItem(opt)
            out[#out + 1] = opt
        end
    end
    return out
end

-- Fixed cards for the picker: each shown model gets one random config and
-- seed chosen once at picker open, plus the matching active_pool metadata.
KE.carPool.pickOptions = function(format, surface, limit)
    local choices = KE.carPool.choices(format, surface, limit)
    return KE.carPool.optionsForChoices(choices, format, surface)
end

-- Random sample without duplicates from the whole filtered pool (not the
-- first N models in stable order). Used by the car vote.
KE.carPool.randomChoices = function(format, surface, count)
    local all = KE.carPool.choices(format, surface, 100000)
    local n = #all
    local want = math.floor(tonumber(count) or 0)
    if n == 0 or want <= 0 then return {} end
    KE.rt.carVoteNonce = (KE.rt.carVoteNonce or 0) + 1
    math.randomseed(os.time() + (KE.rt.tickCounter or 0) * 31
        + KE.rt.carVoteNonce * 401 + n * 13)
    local copy = {}
    for i = 1, n do copy[i] = all[i] end
    local take = math.min(want, n)
    for i = 1, take do
        local j = math.random(i, n)
        copy[i], copy[j] = copy[j], copy[i]
    end
    local out = {}
    for i = 1, take do out[i] = copy[i] end
    return out
end

KE.carPool.randomFor = function(format, surface, extraSeed)
    -- Random fallback may land on any eligible pool model, not only on the
    -- first 40 offered in the picker payload.
    local choices = KE.carPool.choices(format, surface, 100000)
    if #choices == 0 then return nil end
    math.randomseed(os.time() + (KE.rt.tickCounter or 0) * 31
        + (tonumber(extraSeed) or 0) * 7919 + #choices * 13)
    local pick = choices[math.random(1, #choices)]
    local model, name, cfg, seed = KE.carPool.pickForModel(pick.model, format, surface)
    if not model then return nil end
    return model, name, cfg, seed
end

-- Roulette payload: modelsCsv | configsCsv | cdSec
-- modelsCsv is the display names of the whole pool (max 40), configsCsv the
-- configs of the chosen model, cdSec the real countdown length in seconds.
local function roulettePayload(model, cfg, cdSec)
    local pool = loadPool() or {}
    local names = {}
    for i = 1, math.min(#pool, 40) do
        local entry = pool[i] or {}
        names[#names + 1] = sanitizeRouletteToken(entry.name or entry.model)
    end

    local configs = {}
    for _, entry in ipairs(pool) do
        if entry.model == model then
            for _, c in ipairs(entry.configs or {}) do
                configs[#configs + 1] = sanitizeRouletteToken(c)
            end
            break
        end
    end
    if #configs == 0 then
        local fallback = (cfg and cfg ~= "__random__") and cfg or T("случайный", "random")
        configs[1] = sanitizeRouletteToken(fallback)
    end

    local cd = math.max(1, math.floor(tonumber(cdSec) or 10))
    return table.concat(names, ";") .. "|" .. table.concat(configs, ";") .. "|" .. tostring(cd)
end

KE.time.formatTime = function(sec)
    if not sec then return "0:00" end
    local m = math.floor(sec / 60)
    local s = sec % 60
    return string.format("%d:%05.2f", m, s)
end

-- Unified signed time delta for penalties and time bonuses:
-- "+10с" for a penalty, "бонус -5с" for a bonus, "0с" for zero.
KE.time.formatTimeDelta = function(sec)
    local n = math.floor(tonumber(sec) or 0)
    local unit = T("с", "s")
    if n > 0 then return string.format("+%d%s", n, unit) end
    if n < 0 then return T("бонус ", "bonus ") .. string.format("%d%s", n, unit) end
    return "0" .. unit
end


local function loadLeaderboard()
    local lb = {}
    local f = io.open(KE.files.LB_FILE, "r")
    if f then
        for line in f:lines() do
            line = line:gsub("\r", "")
            if line ~= "" then
                local n, w, pod, fin, bt = line:match("([^|]+)|(%d+)|(%d+)|(%d+)|([%d%.]+)")
                if n then
                    lb[n] = {
                        name = n,
                        wins = tonumber(w) or 0,
                        podiums = tonumber(pod) or 0,
                        finishes = tonumber(fin) or 0,
                        best_time = tonumber(bt) or 99999,
                    }
                end
            end
        end
        f:close()
    end
    return lb
end

local function saveLeaderboard(lb)
    local target = KE.files.LB_FILE
    local tmp = target .. ".tmp-" .. tostring(os.time()) .. "-"
        .. tostring(math.random(100000, 999999))
    local f = io.open(tmp, "w")
    if not f then return false end
    local ok = true
    for _, r in pairs(lb) do
        local safeName = tostring(r.name):gsub("[|\r\n]", " ")
        local wok, wrote = pcall(f.write, f, string.format("%s|%d|%d|%d|%.2f\n",
            safeName, r.wins or 0, r.podiums or 0, r.finishes or 0, r.best_time or 99999))
        if not wok or not wrote then
            ok = false
            break
        end
    end
    if ok then
        local cok, closed = pcall(f.close, f)
        f = nil
        if not cok or not closed then ok = false end
    else
        pcall(f.close, f)
        f = nil
    end
    if not ok then
        pcall(os.remove, tmp)
        return false
    end
    local rok, renamed = pcall(os.rename, tmp, target)
    if not rok or not renamed then
        pcall(os.remove, tmp)
        return false
    end
    return true
end

KE.loadLeaderboard = loadLeaderboard
KE.saveLeaderboard = saveLeaderboard

local function recordFinishInLeaderboard(playerName, place, totalTime)
    if not playerName or playerName == "" then return end
    local lb = loadLeaderboard()
    local rec = lb[playerName] or { name = playerName, wins = 0, podiums = 0, finishes = 0, best_time = 99999 }
    rec.finishes = rec.finishes + 1
    if place <= 3 then rec.podiums = rec.podiums + 1 end
    if place == 1 then rec.wins = rec.wins + 1 end
    if totalTime and totalTime > 0 and totalTime < rec.best_time then
        rec.best_time = totalTime
    end
    lb[playerName] = rec
    saveLeaderboard(lb)
end

local function sendLeaderboardToChat(targetPid)
    local lb = loadLeaderboard()
    local arr = {}
    for _, r in pairs(lb) do
        arr[#arr + 1] = r
    end
    if #arr == 0 then
        MP.SendChatMessage(targetPid, T("[Кунецка] Таблица рекордов пока пуста — прокатите первый заезд!", "[Kunetska] The leaderboard is empty — run the first race!"))
        return
    end
    table.sort(arr, function(a, b)
        if a.wins ~= b.wins then return a.wins > b.wins end
        if a.podiums ~= b.podiums then return a.podiums > b.podiums end
        if a.finishes ~= b.finishes then return a.finishes > b.finishes end
        return a.best_time < b.best_time
    end)
    MP.SendChatMessage(targetPid, T("[Кунецка] === ТАБЛИЦА РЕКОРДОВ (ТОП-5) ===", "[Kunetska] === LEADERBOARD (TOP-5) ==="))
    local lim = math.min(5, #arr)
    for i = 1, lim do
        local r = arr[i]
        local btStr = (r.best_time < 99990) and KE.time.formatTime(r.best_time) or "—"
        MP.SendChatMessage(targetPid, string.format(T("%d. %s — Побед: %d | Топ-3: %d | Финишей: %d | Рекорд: %s", "%d. %s — Wins: %d | Top-3: %d | Finishes: %d | Best: %s"),
            i, r.name, r.wins, r.podiums, r.finishes, btStr))
    end
end


-- ================= CRASH KILL-FEED & SESSION STATS =================
KE.sessionStats = {} -- [playerName] = { name=..., dist_m=0, max_speed=0, crashes=0 }
KE.eventFeed = {}    -- array of { ts=..., type=..., text=... } (max 30)

-- Assigned further down, before ke_onChatMessage uses it.
KE.guardAdminCommand = nil

-- Per-player flood gate for client-triggered broadcast events: one packet per
-- key per window. Keys are dropped when the player disconnects.
KE.throttleAt = {}   -- ["<pid>|<key>"] = os.time() of the last accepted packet

KE.io.allowAt = function(playerID, key, seconds)
    local now = os.time()
    local k = tostring(playerID) .. "|" .. tostring(key)
    if now - (KE.throttleAt[k] or 0) < (tonumber(seconds) or 1) then return false end
    KE.throttleAt[k] = now
    return true
end

-- Telemetry stats are rewritten on the tick instead of once per event.
KE.rt.telemetryStatsDirty = false

KE.io.pushFeed = function(evType, text)
    local ts = os.date("%H:%M:%S")
    table.insert(KE.eventFeed, 1, { ts = ts, type = evType, text = text })
    if #KE.eventFeed > 30 then
        table.remove(KE.eventFeed)
    end
end

KE.io.ensurePlayerStat = function(name)
    if not name or name == "" then return nil end
    if not KE.sessionStats[name] then
        KE.sessionStats[name] = { name = name, dist_m = 0, max_speed = 0, crashes = 0 }
    end
    return KE.sessionStats[name]
end

KE.io.writeTelemetryStatsJson = function()
    local tmp = KE.io.tmpPathFor(KE.files.TELEMETRY_STATS_FILE)
    if not tmp then return end
    local f = io.open(tmp, "w")
    if not f then return end

    local sArr = {}
    for _, s in pairs(KE.sessionStats) do
        sArr[#sArr + 1] = string.format(
            '{"name":"%s","dist_km":%.2f,"max_speed":%.0f,"crashes":%d}',
            jsonEscape(s.name), (finiteNum(s.dist_m) or 0) / 1000.0, finiteNum(s.max_speed) or 0, s.crashes or 0
        )
    end

    local fArr = {}
    for _, ev in ipairs(KE.eventFeed) do
        fArr[#fArr + 1] = string.format(
            '{"ts":"%s","type":"%s","text":"%s"}',
            jsonEscape(ev.ts), jsonEscape(ev.type), jsonEscape(ev.text)
        )
    end

    f:write(string.format('{"stats":[%s],"feed":[%s]}',
        table.concat(sArr, ","), table.concat(fArr, ",")))
    f:close()
    os.rename(tmp, KE.files.TELEMETRY_STATS_FILE)
end

function ke_onCrash(playerID, data)
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local spdStr, otherFlag = tostring(data or ""):match("([^|]*)|([^|]*)")
    local spd = finiteNum(spdStr, 0, 450)
    if not spd then return end
    -- One crash announcement per player per second.
    if not KE.io.allowAt(playerID, "ke_crash", 1) then return end
    local pname = p.name or MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
    local st = KE.io.ensurePlayerStat(pname)
    if st then
        st.crashes = (st.crashes or 0) + 1
    end
    local hitOther = tostring(otherFlag or ""):match("^%d+$") ~= nil
    local msg
    if hitOther then
        msg = string.format(T("%s впечатался в другого игрока на %.0f км/ч!", "%s slammed into another player at %.0f km/h!"), pname, spd)
    else
        msg = string.format(T("%s жёстко разложился на %.0f км/ч!", "%s crashed hard at %.0f km/h!"), pname, spd)
    end
    MP.TriggerClientEvent(playerID, "ke_sound", "crash")
    MP.SendChatMessage(-1, T("[Авария] ", "[Crash] ") .. msg)
    KE.io.pushFeed("crash", msg)
    KE.rt.telemetryStatsDirty = true
end

function ke_onTelemetry(playerID, data)
    -- Telemetry is a per-frame packet; the session stat only needs 2 s.
    if not KE.io.allowAt(playerID, "ke_telemetry", 2) then return end
    local distStr, spdStr = tostring(data or ""):match("([^|]+)|([^|]+)")
    local d = finiteNum(distStr, 0, 1e7) or 0
    local spd = finiteNum(spdStr) or 0
    local pname = MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
    local st = KE.io.ensurePlayerStat(pname)
    if st then
        st.dist_m = (st.dist_m or 0) + d
        -- The client can report absurd velocities for one frame while a car is
        -- spawned or rebuilt. Keep the raw distance, but never let such a
        -- value become max_speed for the whole session.
        if spd == spd and spd >= 0 and spd <= 1000 and spd > (st.max_speed or 0) then
            st.max_speed = spd
        end
    end
end

KE.sendStandings = nil
KE.sendStandingsClear = nil
-- Forward declarations: the actual implementations live next to the race
-- launcher so they can reuse the participant/payload builders.
KE.addCountdownParticipant = nil
-- Proposal helpers are assigned in the player-proposed race section below,
-- but launch/stop/join paths earlier in the file need them.
KE.closeProposal = nil
KE.proposalPayload = nil
KE.clearReadyCheck = nil
KE.cancelPendingReady = nil
KE.startPendingReadyRace = nil

-- The client HUD picks its own strings from this value. Sent on join, on every
-- ke_prepare/start path and on a language switch.
local function sendLanguage(playerID)
    MP.TriggerClientEvent(playerID, "ke_language", languageCode())
end

local function sendRallySurface(playerID)
    local value = ""
    if state.race_format == "rally" then value = state.rally_surface or "gravel" end
    MP.TriggerClientEvent(playerID or -1, "ke_rally_surface", value)
end

-- Track name for the HUD intro, header and results. Empty outside a race and
-- in duels/roll so the client clears a stale name; forceRace lets the launch
-- path announce the name before the countdown phase is set.
local function raceTrackHudLabel(forceRace)
    if state.duel_active or state.mode == "roll" then return "" end
    local phase = state.phase
    if not forceRace and phase ~= "ready" and phase ~= "countdown"
        and phase ~= "racing" and phase ~= "finished" then
        return ""
    end
    local label = tostring(KE.raceTrackLabel() or "")
    label = label:gsub("[|%c]+", " "):gsub("%s+", " "):gsub("^%s+", ""):gsub("%s+$", "")
    if #label > 80 then label = label:sub(1, 80) end
    return label
end

local function sendRaceTrack(playerID, forceRace)
    MP.TriggerClientEvent(playerID or -1, "ke_race_track", raceTrackHudLabel(forceRace))
end

-- Optional car stats for the HUD race intro (model|config|hp), sent before
-- ke_prepare without changing the 26-field prepare wire format.  The client
-- caches it and falls back to BeamNG core_vehicles when no event arrives.
local function sendPrepareCarStats(playerID, payload)
    local model, cfg = tostring(payload or ""):match("^([^|]*)|([^|]*)")
    if not model or model == "" or not KE.carPool or not KE.carPool.hpFor then return end
    local hp = KE.carPool.hpFor(model, cfg)
    if not hp or hp <= 0 then return end
    local S = KE.carPool.sanitizeText
    MP.TriggerClientEvent(playerID or -1, "ke_car_stats",
        S(model, 64) .. "|" .. S(cfg or "", 120) .. "|" .. KE.carPool.numberText(hp))
end

-- Deterministic picker order: selected participants first, then all online
-- players sorted by id. The old next(players) order depended on Lua's table
-- layout and could keep targeting a client that never answered.
local function pickOrder(players, selected)
    local rest = {}
    for pid in pairs(players) do rest[#rest + 1] = pid end
    table.sort(rest, function(a, b)
        local na, nb = tonumber(a), tonumber(b)
        if na and nb then return na < nb end
        return tostring(a) < tostring(b)
    end)
    local ordered, seen = {}, {}
    if selected then
        for _, pid in ipairs(rest) do
            if selected[pid] then
                seen[pid] = true
                ordered[#ordered + 1] = pid
            end
        end
    end
    for _, pid in ipairs(rest) do
        if not seen[pid] then
            seen[pid] = true
            ordered[#ordered + 1] = pid
        end
    end
    return ordered
end

local function sendModuleFlags(playerID)
    MP.TriggerClientEvent(playerID, "ke_modules", string.format("hud=%d;time=%d;missions=%d",
        moduleFlags.hud and 1 or 0, moduleFlags.time and 1 or 0, moduleFlags.missions and 1 or 0))
    sendLanguage(playerID)
end

-- ================= TRACK CACHE =================
-- The panel owns the SQLite track library and publishes a small projection in
-- runtime/: current_map.txt, tracks_index.txt and tracks/<id>.trk.  The server
-- picks a compatible track, ships it to clients as ke_track before ke_prepare
-- and accepts a client-built track through ke_track_submit.  State stays on the
-- state table (and this global table) to preserve the LuaJIT local budget.
KE_TRACK = {}

function KE_TRACK.split(text, sep)
    local parts, start = {}, 1
    local needle = sep or "|"
    while true do
        local at = text:find(needle, start, true)
        if not at then
            parts[#parts + 1] = text:sub(start)
            break
        end
        parts[#parts + 1] = text:sub(start, at - 1)
        start = at + #needle
    end
    return parts
end

function KE_TRACK.clean(value, limit)
    local s = tostring(value or "")
    s = s:gsub("[%c|~]+", " ")
    s = s:gsub("%s+", " ")
    s = s:gsub("^%s+", ""):gsub("%s+$", "")
    limit = limit or 80
    if #s > limit then s = s:sub(1, limit) end
    return s
end

function KE_TRACK.num(value, maxAbs)
    if type(value) ~= "string" then return nil end
    if not value:match("^[%-%+]?%d+%.?%d*$") and not value:match("^[%-%+]?%.%d+$") then
        return nil
    end
    local n = tonumber(value)
    if not n or n ~= n or n == math.huge or n == -math.huge then return nil end
    if math.abs(n) > (maxAbs or 1000000) then return nil end
    return n
end

function KE_TRACK.ringGeometryOk(route)
    if type(route) ~= "table" or #route < 4 then return false end
    local pts = {}
    for i = 1, #route do
        local p = route[i]
        if not p then return false end
        pts[#pts + 1] = p
    end
    local first, last = pts[1], pts[#pts]
    if first.x ~= last.x or first.y ~= last.y or first.z ~= last.z then
        pts[#pts + 1] = { x = first.x, y = first.y, z = first.z }
    end
    local n = #pts - 1
    if n < 3 then return false end
    local cs = 48
    local grid = {}
    for i = 1, n do
        local a, b = pts[i], pts[i + 1]
        local dx, dy, dz = b.x - a.x, b.y - a.y, b.z - a.z
        local l = math.sqrt(dx * dx + dy * dy + dz * dz)
        if l < 0.01 then return false end
        local gx0, gx1 = math.floor(math.min(a.x, b.x) / cs), math.floor(math.max(a.x, b.x) / cs)
        local gy0, gy1 = math.floor(math.min(a.y, b.y) / cs), math.floor(math.max(a.y, b.y) / cs)
        for gx = gx0, gx1 do
            for gy = gy0, gy1 do
                local key = gx .. "|" .. gy
                local list = grid[key]
                if not list then list = {}; grid[key] = list end
                if list[#list] ~= i then list[#list + 1] = i end
            end
        end
    end
    local function adjacent(i, j)
        if i == j then return true end
        if math.abs(i - j) == 1 then return true end
        if (i == 1 and j == n) or (j == 1 and i == n) then return true end
        return false
    end
    local seen = {}
    for _, list in pairs(grid) do
        for x = 1, #list do
            for y = x + 1, #list do
                local i, j = list[x], list[y]
                if i > j then i, j = j, i end
                local pk = i .. "|" .. j
                if not seen[pk] and not adjacent(i, j) then
                    seen[pk] = true
                    local a, b = pts[i], pts[i + 1]
                    local c, d = pts[j], pts[j + 1]
                    local rx, ry = b.x - a.x, b.y - a.y
                    local sx, sy = d.x - c.x, d.y - c.y
                    local den = rx * sy - ry * sx
                    if math.abs(den) > 1e-9 then
                        local qx, qy = c.x - a.x, c.y - a.y
                        local t = (qx * sy - qy * sx) / den
                        local u = (qx * ry - qy * rx) / den
                        if t >= -1e-6 and t <= 1 + 1e-6 and u >= -1e-6 and u <= 1 + 1e-6 then
                            local za = a.z + (b.z - a.z) * t
                            local zb = c.z + (d.z - c.z) * u
                            if math.abs(za - zb) <= 8 then return false end
                        end
                    end
                end
            end
        end
    end
    return true
end

function KE_TRACK.ringRouteOk(d)
    if type(d) ~= "table" or type(d.route) ~= "table" or #d.route < 4 then return false end
    if not d.finish then return false end
    local p1 = d.route[1]
    local dx, dy, dz = p1.x - d.finish.x, p1.y - d.finish.y, p1.z - d.finish.z
    if math.sqrt(dx * dx + dy * dy + dz * dz) > 30 then return false end
    local total = tonumber(d.total_length) or 0
    if total < 600 - 0.01 or total > 2000 + 0.01 then return false end
    return KE_TRACK.ringGeometryOk(d.route)
end

function KE_TRACK.dragRouteOk(d)
    if type(d) ~= "table" or type(d.route) ~= "table" or #d.route < 2 then return false end
    if not d.start or not d.finish then return false end
    local hx, hy = d.finish.x - d.start.x, d.finish.y - d.start.y
    local hdist = math.sqrt(hx * hx + hy * hy)
    local isQuarter = math.abs(hdist - 402.336) <= 12
    local isEighth = math.abs(hdist - 201.168) <= 12
    if not isQuarter and not isEighth then return false end
    if not d.length or d.length <= 0 then return false end
    if math.abs(d.length - hdist) > math.max(15, hdist * 0.06) then return false end
    local a, b = d.route[1], d.route[#d.route]
    local ax, ay = a.x - d.start.x, a.y - d.start.y
    if math.sqrt(ax * ax + ay * ay) > 15 then return false end
    local bx, by = b.x - d.finish.x, b.y - d.finish.y
    if math.sqrt(bx * bx + by * by) > 15 then return false end
    local ux, uy = hx / hdist, hy / hdist
    for i = 1, #d.route do
        local p = d.route[i]
        local px, py = p.x - d.start.x, p.y - d.start.y
        local lat = math.abs(px * uy - py * ux)
        if lat > math.max(12, hdist * 0.035) then return false end
        if math.abs(p.z - (d.start.z + (d.finish.z - d.start.z) * ((px * ux + py * uy) / hdist))) > math.max(6, hdist * 0.03) then
            return false
        end
    end
    local sx, sy = d.route[2].x - d.route[1].x, d.route[2].y - d.route[1].y
    local sl = math.sqrt(sx * sx + sy * sy)
    if sl < 0.01 then return false end
    if (sx * ux + sy * uy) / sl < 0.7 then return false end
    return true
end

function KE_TRACK.crc32(text)
    local bitlib = rawget(_G, "bit") or rawget(_G, "bit32")
    local function norm(x) return math.floor(x) % 4294967296 end
    local bxor, rshift
    if bitlib then
        bxor = function(a, b) return norm(bitlib.bxor(a, b)) end
        rshift = function(a, n) return norm(bitlib.rshift(a, n)) end
    else
        local nib = {}
        for a = 0, 15 do
            for b = 0, 15 do
                local aa, bb, res, p = a, b, 0, 1
                for _ = 1, 4 do
                    local x, y = aa % 2, bb % 2
                    if x ~= y then res = res + p end
                    aa = math.floor((aa - x) / 2)
                    bb = math.floor((bb - y) / 2)
                    p = p * 2
                end
                nib[a * 16 + b] = res
            end
        end
        local function arxor(a, b)
            a, b = math.floor(a), math.floor(b)
            local res, mul = 0, 1
            for _ = 1, 8 do
                local an, bn = a % 16, b % 16
                res = res + nib[math.floor(an) * 16 + math.floor(bn)] * mul
                a = math.floor((a - an) / 16)
                b = math.floor((b - bn) / 16)
                mul = mul * 16
            end
            return res
        end
        bxor = arxor
        rshift = function(a, n) return math.floor(math.floor(a) / (2 ^ n)) % 4294967296 end
    end
    local tbl = KE_TRACK.crcTable
    if not tbl then
        tbl = {}
        for i = 0, 255 do
            local c = i
            for _ = 1, 8 do
                if c % 2 == 1 then
                    c = bxor(rshift(c, 1), 3988292384)
                else
                    c = rshift(c, 1)
                end
            end
            tbl[i] = c
        end
        KE_TRACK.crcTable = tbl
    end
    local crc = 4294967295
    for i = 1, #text do
        local b = string.byte(text, i)
        crc = bxor(crc, b)
        local idx = crc % 256
        crc = bxor(rshift(crc, 8), tbl[math.floor(idx)])
    end
    return bxor(crc, 4294967295)
end

function KE_TRACK.crcHex(text)
    return string.format("%08x", KE_TRACK.crc32(text))
end

function KE_TRACK.readText(path, maxBytes)
    local f = io.open(path, "rb")
    if not f then return nil end
    local size = f:seek("end")
    if not size or size > (maxBytes or 524288) then f:close(); return nil end
    f:seek("set", 0)
    local text = f:read("*a")
    f:close()
    if type(text) ~= "string" then return nil end
    return text
end

function KE_TRACK.currentMap()
    local text = KE_TRACK.readText(runtimePath("current_map.txt", "current_map.txt"), 8192)
    if not text then return nil end
    local line = text:gsub("\r", ""):match("^([^\n]*)")
    if not line or line == "" then return nil end
    local parts = KE_TRACK.split(line, "|")
    local mapPath = (parts[1] or ""):gsub("^%s+", ""):gsub("%s+$", "")
    if not mapPath:match("^/levels/[%w_%.%-]+/info%.json$") then return nil end
    local fp = ((parts[2] or ""):lower():gsub("%s+", ""))
    local sig = ((parts[3] or ""):lower():gsub("%s+", ""))
    local algo = ((parts[4] or ""):lower():gsub("%s+", ""))
    if not fp:match("^%x%x%x%x%x%x%x%x%x*$") or #fp > 64 or #fp < 8 then return nil end
    if not sig:match("^%x%x%x%x%x%x%x%x%x*$") or #sig > 64 or #sig < 8 then return nil end
    if algo == "" then return nil end
    local nameParts = {}
    for i = 5, #parts do nameParts[#nameParts + 1] = parts[i] end
    local key = table.concat({ mapPath, fp, sig, algo }, "|")
    if KE_TRACK.lastContextKey ~= key then
        -- Map/mod context changed: drop session-memory submit/generated lists.
        KE_TRACK.lastContextKey = key
        KE_TRACK.recent = nil
        KE_TRACK.generatedRecent = nil
    end
    return {
        map_path = mapPath,
        map_fp = fp,
        map_sig = sig,
        algo = algo,
        name = table.concat(nameParts, "|"),
    }
end

function KE_TRACK.parseIndex(ctx)
    local rows = {}
    if not ctx then return rows end
    local text = KE_TRACK.readText(runtimePath("tracks_index.txt", "tracks_index.txt"), 2097152)
    if not text then return rows end
    local headerOk = false
    local body = text:gsub("\r", "")
    if body:sub(-1) == "\n" then body = body:sub(1, -2) end
    for raw in (body .. "\n"):gmatch("(.-)\n") do
        local line = raw:gsub("^%s+", ""):gsub("%s+$", "")
        if line ~= "" and line:sub(1, 1) ~= "#" then
            local parts = KE_TRACK.split(line, "|")
            if not headerOk then
                if parts[1] ~= "INDEX" or parts[2] ~= "1"
                    or parts[3] ~= ctx.algo or parts[4] ~= ctx.map_fp or parts[5] ~= ctx.map_sig then
                    return rows
                end
                headerOk = true
            elseif parts[1] == "T" then
                local id = tonumber(parts[2])
                if id and id > 0 and id == math.floor(id) then
                    local nameParts = {}
                    for i = 10, #parts do nameParts[#nameParts + 1] = parts[i] end
                    rows[#rows + 1] = {
                        id = id,
                        format = (parts[3] or ""):lower(),
                        surface = (parts[4] or ""):lower(),
                        length = tonumber(parts[5]) or 0,
                        favorite = tonumber(parts[6]) == 1,
                        enabled = parts[7] == "1",
                        times_used = tonumber(parts[8]) or 0,
                        last_used = tonumber(parts[9]) or 0,
                        name = table.concat(nameParts, "|"),
                    }
                end
            end
        end
    end
    return rows
end

-- Per-bucket limit: format, and for rally separately gravel/asphalt.  The
-- index only contains active rows (within the limit plus favourites/manual),
-- so counting its T-lines for the bucket tells whether new tracks are allowed.
function KE_TRACK.bucketCount(rows, format, surface)
    local count = 0
    for _, row in ipairs(rows or {}) do
        if row.format == format then
            if format == "rally" then
                if row.surface == surface then count = count + 1 end
            else
                count = count + 1
            end
        end
    end
    return count
end

function KE_TRACK.maxTracks()
    local n = tonumber(state.tracks_max) or 25
    return math.max(10, math.min(100, math.floor(n)))
end

function KE_TRACK.bucketFull(ctx, format, surface)
    if not ctx or ctx.algo ~= "ke-route-v1" then return true end
    if format == "rally" and surface ~= "gravel" and surface ~= "asphalt" then
        return false
    end
    local rows = KE_TRACK.parseIndex(ctx)
    return KE_TRACK.bucketCount(rows, format, surface) >= KE_TRACK.maxTracks()
end

function KE_TRACK.parse(text, opts)
    opts = opts or {}
    if type(text) ~= "string" or #text == 0 or #text > 524288 then return nil, "size" end
    local d = {
        id = 0, race_id = "", map_path = "", map_fp = "", map_sig = "", algo = "",
        format = "", surface = "asphalt", name = "", client_build = "",
        radius = 15, length = nil, finish = nil, start = nil,
        route = {}, checkpoints = {},
    }
    local seenHeader, seenEnd = false, false
    local unknown = nil
    local function parseCoord(parts, offset, label)
        if #parts ~= offset + 3 then unknown = "bad " .. label; return nil end
        local x = KE_TRACK.num(parts[offset + 1], 1000000)
        local y = KE_TRACK.num(parts[offset + 2], 1000000)
        local z = KE_TRACK.num(parts[offset + 3], 1000000)
        if not x or not y or not z then unknown = "bad " .. label; return nil end
        return { x = x, y = y, z = z }
    end
    local body = text:gsub("\r\n", "\n"):gsub("\r", "\n")
    if body:sub(-1) == "\n" then body = body:sub(1, -2) end
    for raw in (body .. "\n"):gmatch("(.-)\n") do
        local line = raw:gsub("^%s+", ""):gsub("%s+$", "")
        if line ~= "" and line:sub(1, 1) ~= "#" then
            if not seenHeader then
                if line ~= "KETRK|1" then return nil, "header" end
                seenHeader = true
            elseif seenEnd then
                return nil, "after-end"
            elseif line == "END" then
                seenEnd = true
            elseif line:sub(1, 2) == "P|" then
                local parts = KE_TRACK.split(line, "|")
                if #parts ~= 4 then return nil, "bad P" end
                local x = KE_TRACK.num(parts[2], 1000000)
                local y = KE_TRACK.num(parts[3], 1000000)
                local z = KE_TRACK.num(parts[4], 1000000)
                if not x or not y or not z then return nil, "bad P" end
                d.route[#d.route + 1] = { x = x, y = y, z = z }
            elseif line:sub(1, 3) == "CP|" then
                local parts = KE_TRACK.split(line, "|")
                if #parts ~= 5 then return nil, "bad CP" end
                local idx = tonumber(parts[2])
                if not idx or idx < 0 or idx > 1000000 or idx ~= math.floor(idx) then
                    return nil, "bad CP"
                end
                local x = KE_TRACK.num(parts[3], 1000000)
                local y = KE_TRACK.num(parts[4], 1000000)
                local z = KE_TRACK.num(parts[5], 1000000)
                if not x or not y or not z then return nil, "bad CP" end
                d.checkpoints[#d.checkpoints + 1] = { index = idx, x = x, y = y, z = z }
            elseif line:sub(1, 7) == "FINISH|" then
                local parts = KE_TRACK.split(line, "|")
                d.finish = parseCoord(parts, 1, "FINISH")
                if unknown then return nil, unknown end
            elseif line:sub(1, 6) == "START|" then
                local parts = KE_TRACK.split(line, "|")
                d.start = parseCoord(parts, 1, "START")
                if unknown then return nil, unknown end
            elseif line:find("|", 1, true) then
                local key, value = line:match("^([^|]*)|(.*)$")
                if key == "ID" then
                    local n = tonumber((value or ""):match("^%s*(.-)%s*$"))
                    if not n or n < 0 or n ~= math.floor(n) then return nil, "bad ID" end
                    d.id = n
                elseif key == "RACE_ID" then d.race_id = (value or ""):gsub("^%s+", ""):gsub("%s+$", "")
                elseif key == "MAP_PATH" then d.map_path = (value or ""):gsub("^%s+", ""):gsub("%s+$", "")
                elseif key == "MAP_FP" then d.map_fp = (value or ""):lower():gsub("%s+", "")
                elseif key == "MAP_SIG" then d.map_sig = (value or ""):lower():gsub("%s+", "")
                elseif key == "ALGO" then d.algo = (value or ""):gsub("^%s+", ""):gsub("%s+$", "")
                elseif key == "FORMAT" then d.format = (value or ""):lower():gsub("%s+", "")
                elseif key == "SURFACE" then d.surface = (value or ""):lower():gsub("%s+", "")
                elseif key == "NAME" then d.name = KE_TRACK.clean(value, 80)
                elseif key == "RADIUS" then
                    local n = KE_TRACK.num((value or ""):gsub("^%s+", ""):gsub("%s+$", ""), 150)
                    if not n then return nil, "bad RADIUS" end
                    d.radius = n
                elseif key == "LENGTH" then
                    local n = KE_TRACK.num((value or ""):gsub("^%s+", ""):gsub("%s+$", ""), 1000000)
                    if not n then return nil, "bad LENGTH" end
                    d.length = n
                elseif key == "CLIENT_BUILD" then d.client_build = KE_TRACK.clean(value, 80)
                end
            else
                return nil, "unknown line"
            end
        end
    end
    if not seenHeader or not seenEnd then return nil, "envelope" end
    if #d.route < 2 or #d.route > 2000 then return nil, "route count" end
    if #d.checkpoints > 64 then return nil, "cp count" end
    if not d.finish or not d.start or not d.length then return nil, "mandatory" end
    local fmtBounds = {
        sprint = { 50, 30000 }, heat_final = { 50, 30000 },
        rally = { 100, 50000 }, ring = { 600, 2000 }, drag = { 150, 500 },
    }
    local bounds = fmtBounds[d.format]
    if not bounds then return nil, "format" end
    local surfaces = { asphalt = true, gravel = true, mixed = true, dirt = true, snow = true }
    if not surfaces[d.surface] then return nil, "surface" end
    if d.radius < 2 or d.radius > 150 then return nil, "radius" end
    if d.length <= 0 then return nil, "length" end
    local closed = d.format == "ring"
    local total = 0
    for i = 2, #d.route do
        local a, b = d.route[i - 1], d.route[i]
        local dx, dy, dz = b.x - a.x, b.y - a.y, b.z - a.z
        total = total + math.sqrt(dx * dx + dy * dy + dz * dz)
    end
    if closed and #d.route > 1 then
        local a, b = d.route[#d.route], d.route[1]
        local dx, dy, dz = b.x - a.x, b.y - a.y, b.z - a.z
        total = total + math.sqrt(dx * dx + dy * dy + dz * dz)
    end
    if total <= 0 or total < bounds[1] - 0.01 or total > bounds[2] + 0.01 then
        return nil, "route length"
    end
    if math.abs(d.length - total) > math.max(50, 0.15 * total) then
        return nil, "length mismatch"
    end
    if d.format == "ring" then
        local dx, dy, dz = d.start.x - d.finish.x, d.start.y - d.finish.y, d.start.z - d.finish.z
        if math.sqrt(dx * dx + dy * dy + dz * dz) > 2.0 then
            return nil, "ring start/finish"
        end
        d.total_length = total
        if not KE_TRACK.ringRouteOk(d) then return nil, "ring route" end
    elseif d.format == "drag" then
        d.total_length = total
        if not KE_TRACK.dragRouteOk(d) then return nil, "drag route" end
    end
    if opts.allowBlankContext then
        if d.map_path ~= "" and not d.map_path:match("^/levels/[%w_%.%-]+/info%.json$") then
            return nil, "map path"
        end
    else
        if not d.map_path:match("^/levels/[%w_%.%-]+/info%.json$") then return nil, "map path" end
        if d.algo ~= "ke-route-v1" then return nil, "algo" end
        if not d.map_fp:match("^%x+$") or #d.map_fp < 8 or #d.map_fp > 64 then return nil, "map_fp" end
        if not d.map_sig:match("^%x+$") or #d.map_sig < 8 or #d.map_sig > 64 then return nil, "map_sig" end
    end
    if d.race_id ~= "" and not d.race_id:match("^[%w_%.%-]+$") then return nil, "race_id" end
    d.total_length = total
    return d
end

function KE_TRACK.chunk(text)
    if type(text) ~= "string" or #text == 0 or #text > 524288 then return nil end
    local chunks = {}
    local body = text:gsub("\r\n", "\n"):gsub("\r", "\n")
    if body:sub(-1) == "\n" then body = body:sub(1, -2) end
    local tokens = KE_TRACK.split(body, "\n")
    local cur, hasCur = "", false
    for _, raw in ipairs(tokens) do
        if raw:find("~", 1, true) or raw:find("\r", 1, true) then return nil end
        if #raw > 16384 then return nil end
        local candidate = hasCur and (cur .. "~" .. raw) or raw
        if hasCur and #candidate > 16384 then
            chunks[#chunks + 1] = cur
            if #chunks >= 64 then return nil end
            cur, hasCur = raw, true
        else
            cur, hasCur = candidate, true
        end
    end
    if hasCur then chunks[#chunks + 1] = cur end
    if #chunks == 0 or #chunks > 64 then return nil end
    return {
        chunks = chunks,
        parts = #chunks,
        crc = KE_TRACK.crcHex(text),
        bytes = #text,
    }
end

function KE_TRACK.makeRecord(parsed, text, id, source, raceId)
    local info = KE_TRACK.chunk(text)
    if not info then return nil end
    return {
        id = tonumber(id) or tonumber(parsed.id) or 0,
        source = source or "library",
        race_id = raceId or "",
        vote_ref_race_id = (source == "submit") and tostring(raceId or "") or nil,
        format = parsed.format,
        surface = parsed.surface,
        algo = parsed.algo or "ke-route-v1",
        chunks = info.chunks,
        parts = info.parts,
        crc = info.crc,
        bytes = info.bytes,
        start = parsed.start,
        finish = parsed.finish,
        radius = parsed.radius,
        length = parsed.length,
        name = parsed.name,
        client_build = parsed.client_build,
    }
end

function KE_TRACK.atomicWrite(path, text)
    local tmp = KE.io.tmpPathFor(path)
    if not tmp then return false end
    local f = io.open(tmp, "wb")
    if not f then return false end
    local okW = f:write(text)
    local okC = f:close()
    if not okW or not okC then os.remove(tmp); return false end
    local ok = os.rename(tmp, path)
    if not ok then
        os.remove(path)
        ok = os.rename(tmp, path)
    end
    if not ok then os.remove(tmp); return false end
    return true
end

function KE_TRACK.loadLibraryTrack(ctx, row)
    local path = runtimePath("tracks/" .. tostring(row.id) .. ".trk",
        "tracks_" .. tostring(row.id) .. ".trk")
    local text = KE_TRACK.readText(path, 524288)
    if not text then return nil end
    text = text:gsub("\r\n", "\n"):gsub("\r", "\n")
    if text:sub(-1) ~= "\n" then text = text .. "\n" end
    if #text > 524288 then return nil end
    local parsed = KE_TRACK.parse(text, {})
    if not parsed then return nil end
    if parsed.id ~= row.id then return nil end
    if parsed.format ~= row.format then return nil end
    if parsed.surface ~= row.surface then return nil end
    if parsed.map_path ~= ctx.map_path or parsed.algo ~= ctx.algo then return nil end
    if parsed.map_fp ~= ctx.map_fp or parsed.map_sig ~= ctx.map_sig then return nil end
    if row.format == "rally" and parsed.surface ~= "gravel" and parsed.surface ~= "asphalt" then
        return nil
    end
    if (row.format == "sprint" or row.format == "heat_final") and parsed.length < 400 - 0.01 then
        return nil
    end
    local record = KE_TRACK.makeRecord(parsed, text, row.id, "library", "")
    if not record then return nil end
    return { record = record, parsed = parsed }
end

function KE_TRACK.rowById(ctx, id)
    id = tonumber(id)
    if not id or id <= 0 or id ~= math.floor(id) then return nil end
    if not ctx or ctx.algo ~= "ke-route-v1" then return nil end
    local rows = KE_TRACK.parseIndex(ctx)
    for _, row in ipairs(rows) do
        if row.id == id then return row end
    end
    return nil
end

-- Forced launch from the dashboard: pick exactly this enabled track of the
-- current map projection, ignoring recent-rotation and tracks_mode.
function KE_TRACK.selectById(ctx, id)
    ctx = ctx or KE_TRACK.currentMap()
    local row = KE_TRACK.rowById(ctx, id)
    if not row or not row.enabled then return nil end
    if row.format ~= "sprint" and row.format ~= "rally" and row.format ~= "ring"
        and row.format ~= "drag" and row.format ~= "heat_final" then
        return nil
    end
    local selection = KE_TRACK.loadLibraryTrack(ctx, row)
    if selection and (selection.parsed.format == "sprint" or selection.parsed.format == "heat_final")
        and (tonumber(selection.parsed.length) or 0) < 400 - 0.01 then
        return nil
    end
    return selection
end

function KE_TRACK.noteUsedId(id)
    id = tonumber(id)
    if not id or id <= 0 then return end
    local ring = KE_TRACK.recentIds or {}
    KE_TRACK.recentIds = ring
    for i = #ring, 1, -1 do
        if ring[i] == id then table.remove(ring, i) end
    end
    ring[#ring + 1] = id
    while #ring > 4 do table.remove(ring, 1) end
end

function KE_TRACK.contextKey(ctx)
    if not ctx then return "" end
    return table.concat({
        tostring(ctx.map_path or ""), tostring(ctx.map_fp or ""),
        tostring(ctx.map_sig or ""), tostring(ctx.algo or ""),
    }, "|")
end

function KE_TRACK.recentItemsFor(ctx)
    local key = KE_TRACK.contextKey(ctx)
    local recent = KE_TRACK.recent
    if not recent or recent.key ~= key then
        recent = { key = key, items = {} }
        KE_TRACK.recent = recent
        return recent.items
    end
    return recent.items
end

function KE_TRACK.rememberRecent(ctx, parsed)
    if not ctx or not parsed or not parsed.finish or not parsed.start then return end
    local items = KE_TRACK.recentItemsFor(ctx)
    items[#items + 1] = {
        format = parsed.format,
        surface = parsed.surface,
        finish = { x = parsed.finish.x, y = parsed.finish.y },
        start = { x = parsed.start.x, y = parsed.start.y },
        at = os.time(),
    }
    while #items > 12 do table.remove(items, 1) end
end

-- In `generate` mode the server keeps recent generated finish/start points in
-- session memory (no SQLite, no pending files) so pickers avoid repeats.  The
-- list is scoped to the current map context and reset when it changes.
function KE_TRACK.generatedItemsFor(ctx)
    local key = KE_TRACK.contextKey(ctx)
    local recent = KE_TRACK.generatedRecent
    if not recent or recent.key ~= key then
        recent = { key = key, items = {} }
        KE_TRACK.generatedRecent = recent
        return recent.items
    end
    return recent.items
end

function KE_TRACK.rememberGenerated(ctx, format, surface, finish, start)
    if not ctx or not format then return end
    if not finish and not start then return end
    local items = KE_TRACK.generatedItemsFor(ctx)
    local item = { format = format, surface = surface, at = os.time() }
    if finish and tonumber(finish.x) and tonumber(finish.y) then
        item.finish = { x = tonumber(finish.x), y = tonumber(finish.y) }
    end
    if start and tonumber(start.x) and tonumber(start.y) then
        item.start = { x = tonumber(start.x), y = tonumber(start.y) }
    end
    if not item.finish and not item.start then return end
    items[#items + 1] = item
    while #items > 12 do table.remove(items, 1) end
end

function KE_TRACK.noteGeneratedRace(opts)
    if state.tracks_mode ~= "generate" then return end
    if state.mode ~= "race" then return end
    if opts and opts.stage == "final" then return end
    local fmt = state.race_format or state.configured_format or "sprint"
    if fmt == "derby" or fmt == "drag" then return end
    local ctx = KE_TRACK.currentMap()
    if not ctx or ctx.algo ~= "ke-route-v1" then return end
    local surface = "asphalt"
    if fmt == "rally" then
        surface = state.rally_surface
        if surface ~= "gravel" and surface ~= "asphalt" then return end
    end
    KE_TRACK.rememberGenerated(ctx, fmt, surface, state.finish, state.start_info)
end

function KE_TRACK.addAvoidPoint(points, x, y)
    for i = 1, #points do
        local dx = points[i].x - x
        local dy = points[i].y - y
        if dx * dx + dy * dy < 625 then return false end
    end
    points[#points + 1] = { x = x, y = y }
    return true
end

function KE_TRACK.readTrackPoint(ctx, row, kind)
    local path = runtimePath("tracks/" .. tostring(row.id) .. ".trk",
        "tracks_" .. tostring(row.id) .. ".trk")
    local text = KE_TRACK.readText(path, 524288)
    if not text then return nil end
    text = text:gsub("\r\n", "\n"):gsub("\r", "\n")
    if text:sub(-1) ~= "\n" then text = text .. "\n" end
    if #text > 524288 then return nil end
    local parsed = KE_TRACK.parse(text, {})
    if not parsed then return nil end
    if parsed.id ~= row.id or parsed.format ~= row.format or parsed.surface ~= row.surface then
        return nil
    end
    if parsed.map_path ~= ctx.map_path or parsed.algo ~= ctx.algo then return nil end
    if parsed.map_fp ~= ctx.map_fp or parsed.map_sig ~= ctx.map_sig then return nil end
    if row.format == "rally" and parsed.surface ~= "gravel" and parsed.surface ~= "asphalt" then
        return nil
    end
    if kind == "start" then return parsed.start end
    return parsed.finish
end

-- Build the `avoid=x:y;...` field.  In `generate` it uses only recent generated
-- finish/start points from session memory.  In `library` it uses enabled
-- library tracks of the current map/format(/surface) plus tracks recently
-- accepted via ke_track_submit.
function KE_TRACK.buildAvoid(kind, format, surface)
    local mode = state.tracks_mode or "library"
    if not format or format == "derby" or format == "drag" then
        return nil
    end
    if kind == "start" and format == "ring" then return nil end
    if kind ~= "start" then kind = "finish" end
    local ctx = KE_TRACK.currentMap()
    if not ctx or ctx.algo ~= "ke-route-v1" then return nil end
    if format == "rally" then
        if surface ~= "gravel" and surface ~= "asphalt" then return nil end
    else
        surface = nil
    end
    local limit = 32
    local points = {}
    local function add(p)
        if not p or #points >= limit then return end
        local x, y = tonumber(p.x), tonumber(p.y)
        if not x or not y or x ~= x or y ~= y then return end
        KE_TRACK.addAvoidPoint(points, x, y)
    end
    if mode == "generate" then
        local generated = KE_TRACK.generatedItemsFor(ctx)
        for i = #generated, 1, -1 do
            if #points >= limit then break end
            local item = generated[i]
            if item and item.format == format
                and (format ~= "rally" or item.surface == surface) then
                add(item[kind])
            end
        end
    else
        local recent = KE_TRACK.recentItemsFor(ctx)
        for i = #recent, 1, -1 do
            if #points >= limit then break end
            local item = recent[i]
            if item and item.format == format
                and (format ~= "rally" or item.surface == surface) then
                add(item[kind])
            end
        end
        if #points < limit then
            local rows = KE_TRACK.parseIndex(ctx)
            for _, row in ipairs(rows) do
                if #points >= limit then break end
                if row.enabled and row.format == format
                    and (format ~= "rally" or row.surface == surface) then
                    add(KE_TRACK.readTrackPoint(ctx, row, kind))
                end
            end
        end
    end
    if #points == 0 then return nil end
    local parts = {}
    for i = 1, #points do
        parts[#parts + 1] = string.format("%.1f:%.1f", points[i].x, points[i].y)
    end
    return "avoid=" .. table.concat(parts, ";")
end

-- Avoid field for a race picker request. Disabled for derby/drag/roll and for
-- finish-only picks without a pending race.
function KE_TRACK.avoidForRace(kind, pending, mode)
    if not pending then return nil end
    if pending.derby then return nil end
    local fmt = pending.race_format
    if not fmt or fmt == "" then fmt = state.configured_format or state.race_format or "sprint" end
    if fmt == "derby" or fmt == "drag" then return nil end
    local surface = pending.surface
    if fmt == "rally" then
        local m = tostring(mode or "")
        if m == "rally_asphalt" or m == "asphalt" then surface = "asphalt"
        elseif m == "rally_gravel" or m == "gravel" or m == "rally" or m == "dirt" then
            surface = "gravel"
        end
        if surface ~= "asphalt" and surface ~= "gravel" then surface = state.rally_surface end
    end
    return KE_TRACK.buildAvoid(kind, fmt, surface)
end

-- Monotonic picker request token: every new picker request or candidate gets a
-- fresh seq stored on its pending table, so a late reply to an older picker
-- cannot consume or advance the current one. Counter lives on KE.rt.
function KE_TRACK.nextPickSeq(target)
    KE.rt.pickSeq = (KE.rt.pickSeq or 0) + 1
    local seq = KE.rt.pickSeq
    if target then target.pick_seq = seq end
    return seq
end

-- Picker replies may carry an optional trailing `seq=N` field. Non-numeric or
-- missing seq is treated as a legacy reply and accepted as before.
function KE_TRACK.splitPickSeq(raw)
    local text = tostring(raw or "")
    local body, seq = text:match("^(.-)|seq=(%d+)$")
    if body ~= nil then return body, tonumber(seq) end
    return text, nil
end

function KE_TRACK.pickSeqAccepted(expected, seq)
    if seq == nil or expected == nil then return true end
    return tonumber(expected) == tonumber(seq)
end

function KE_TRACK.finishPickPayload(mode, minDist, maxDist, avoid, seq)
    local out = string.format("%s|%d|%d", tostring(mode or "auto"),
        tonumber(minDist) or 700, tonumber(maxDist) or 3200)
    local token = nil
    if seq ~= nil then token = "seq=" .. tostring(seq) end
    if type(avoid) == "string" and avoid ~= "" then
        out = out .. "|" .. avoid
        if token then out = out .. ";" .. token end
    elseif token then
        out = out .. "|" .. token
    end
    return out
end

function KE_TRACK.startPickPayload(finish, avoid, seq)
    local fx = (finish and tonumber(finish.x)) or 0
    local fy = (finish and tonumber(finish.y)) or 0
    local fz = (finish and tonumber(finish.z)) or 0
    local out = string.format("%.2f|%.2f|%.2f|1000|4000", fx, fy, fz)
    local token = nil
    if seq ~= nil then token = "seq=" .. tostring(seq) end
    if type(avoid) == "string" and avoid ~= "" then
        out = out .. "|" .. avoid
        if token then out = out .. ";" .. token end
    elseif token then
        out = out .. "|" .. token
    end
    return out
end

-- Library selection for a race:
--   below the bucket limit -> return nil so the client generates and submits a
--   new track until the bucket is full (never replay a track before that);
--   once the bucket is full -> rotate enabled tracks (least recently used
--   first, favourites break ties among equally fresh tracks).
-- `surface` optionally narrows rally to one gravel/asphalt bucket.
-- `force` lets a rally fallback take any enabled track of the selected surface
-- even while the bucket is below its limit (library mode only).
-- Sidecar written by the dashboard with per-track vote weights for the
-- current map context: header KERATE|1|<algo>|<map_fp>|<map_sig>, rows
-- <track_id>|<score>|<likes>|<dislikes>. Missing/mismatched/empty sidecar
-- returns an empty table so selection keeps its plain LRU order.
function KE_TRACK.readRatings(ctx)
    local out = {}
    if not ctx then return out end
    local text = KE_TRACK.readText(runtimePath("tracks_rating.txt", "tracks_rating.txt"), 262144)
    if not text then return out end
    local headerOk = false
    local body = text:gsub("\r", "")
    if body:sub(-1) == "\n" then body = body:sub(1, -2) end
    for raw in (body .. "\n"):gmatch("(.-)\n") do
        local line = raw:gsub("^%s+", ""):gsub("%s+$", "")
        if line ~= "" and line:sub(1, 1) ~= "#" then
            local parts = KE_TRACK.split(line, "|")
            if not headerOk then
                if parts[1] ~= "KERATE" or parts[2] ~= "1"
                    or parts[3] ~= ctx.algo or parts[4] ~= ctx.map_fp or parts[5] ~= ctx.map_sig then
                    return {}
                end
                headerOk = true
            else
                local id = tonumber(parts[1])
                if id and id > 0 and id == math.floor(id) then
                    local score = finiteNum(parts[2])
                    if score and score > 0 then
                        out[id] = {
                            score = score,
                            likes = tonumber(parts[3]) or 0,
                            dislikes = tonumber(parts[4]) or 0,
                        }
                    end
                end
            end
        end
    end
    return out
end

function KE_TRACK.selectForRace(format, surface, force, minLen)
    if (state.tracks_mode or "library") ~= "library" then return nil end
    if not format or format == "derby" then return nil end
    local needLen = tonumber(minLen)
    if (format == "sprint" or format == "heat_final") and not needLen then needLen = 400 end
    local ctx = KE_TRACK.currentMap()
    if not ctx or ctx.algo ~= "ke-route-v1" then return nil end
    local rows = KE_TRACK.parseIndex(ctx)
    local wantSurface = nil
    if format == "rally" and (surface == "gravel" or surface == "asphalt") then
        wantSurface = surface
    end
    local maxTracks = KE_TRACK.maxTracks()
    if force ~= true then
        local full
        if format == "rally" then
            if wantSurface then
                full = KE_TRACK.bucketCount(rows, format, wantSurface) >= maxTracks
            else
                full = KE_TRACK.bucketCount(rows, format, "gravel") >= maxTracks
                    and KE_TRACK.bucketCount(rows, format, "asphalt") >= maxTracks
            end
        else
            full = KE_TRACK.bucketCount(rows, format, nil) >= maxTracks
        end
        if not full then return nil end
    end
    local candidates = {}
    for _, row in ipairs(rows) do
        if row.enabled and row.format == format then
            if format ~= "rally" or (wantSurface and row.surface == wantSurface)
                or ((not wantSurface) and (row.surface == "gravel" or row.surface == "asphalt")) then
                candidates[#candidates + 1] = row
            end
        end
    end
    if #candidates == 0 then return nil end
    local recentRank = {}
    for i, rid in ipairs(KE_TRACK.recentIds or {}) do recentRank[rid] = i end
    table.sort(candidates, function(a, b)
        local ar, br = recentRank[a.id], recentRank[b.id]
        if (ar ~= nil) ~= (br ~= nil) then return ar == nil end
        if ar and br and ar ~= br then return ar < br end
        if a.favorite ~= b.favorite then return a.favorite end
        local al, bl = tonumber(a.last_used) or 0, tonumber(b.last_used) or 0
        if al ~= bl then return al < bl end
        local at, bt = tonumber(a.times_used) or 0, tonumber(b.times_used) or 0
        if at ~= bt then return at < bt end
        return a.id < b.id
    end)
    local ratings = KE_TRACK.readRatings(ctx)
    local hasWeights = false
    for _, entry in pairs(ratings) do
        if tonumber(entry.score) and tonumber(entry.score) > 0 then hasWeights = true; break end
    end
    if hasWeights then
        -- Hard priorities stay: never prefer a recent track when a non-recent
        -- one is available, and prefer favourites when any favourite remains.
        local nonRecent = {}
        for _, row in ipairs(candidates) do
            if recentRank[row.id] == nil then nonRecent[#nonRecent + 1] = row end
        end
        local base = #nonRecent > 0 and nonRecent or candidates
        local hasFavorite = false
        for _, row in ipairs(base) do
            if row.favorite then hasFavorite = true; break end
        end
        local pool = {}
        for _, row in ipairs(base) do
            if (not hasFavorite) or row.favorite then pool[#pool + 1] = row end
        end
        table.sort(pool, function(a, b)
            local al, bl = tonumber(a.last_used) or 0, tonumber(b.last_used) or 0
            if al ~= bl then return al < bl end
            local at, bt = tonumber(a.times_used) or 0, tonumber(b.times_used) or 0
            if at ~= bt then return at < bt end
            return a.id < b.id
        end)
        local window = {}
        local k = math.max(3, math.ceil(#pool / 4))
        if k > #pool then k = #pool end
        for i = 1, k do window[i] = pool[i] end
        while #window > 0 do
            local total = 0
            local weights = {}
            for i, row in ipairs(window) do
                local entry = ratings[row.id]
                local score = entry and tonumber(entry.score) or 1.0
                if score <= 0 then score = 1.0 end
                local weight = math.max(score, 0.05)
                weights[i] = weight
                total = total + weight
            end
            local pick = 1
            if total > 0 then
                local roll = math.random() * total
                local acc = 0
                for i = 1, #window do
                    acc = acc + weights[i]
                    pick = i
                    if roll < acc then break end
                end
            end
            local row = window[pick]
            table.remove(window, pick)
            local selection = KE_TRACK.loadLibraryTrack(ctx, row)
            if selection and (not needLen or (tonumber(selection.parsed.length) or 0) >= needLen - 0.01) then
                return selection
            end
        end
    end
    for _, row in ipairs(candidates) do
        local selection = KE_TRACK.loadLibraryTrack(ctx, row)
        if selection and (not needLen or (tonumber(selection.parsed.length) or 0) >= needLen - 0.01) then
            return selection
        end
    end
    return nil
end

function KE_TRACK.startInfo(selection)
    local parsed = selection.parsed
    if not parsed or not parsed.start then return nil end
    local start = parsed.start
    local dx, dy = 0, 1
    if parsed.format ~= "ring" then
        for i = 2, #parsed.route do
            local a, b = parsed.route[i - 1], parsed.route[i]
            local vx, vy = b.x - a.x, b.y - a.y
            local l = math.sqrt(vx * vx + vy * vy)
            if l >= 1 then dx, dy = vx / l, vy / l; break end
        end
    end
    return { x = start.x, y = start.y, z = start.z, dx = dx, dy = dy }
end

function KE_TRACK.applySelection(selection, format)
    local parsed = selection.parsed
    local record = selection.record
    local label = KE_TRACK.clean(parsed.name ~= "" and parsed.name or ("track #" .. tostring(record.id)), 80)
    local startInfo = KE_TRACK.startInfo(selection)
    if startInfo then
        -- Keep the previous finish/selection state so a failed launch can
        -- restore it without touching the saved finish_point.txt.
        startInfo._rollback = {
            finish = state.finish,
            finish_radius = state.finish_radius,
            rally_surface = state.rally_surface,
            pending_library_track = state.pending_library_track,
            current_track = state.current_track,
            drag_dist = state.drag_dist,
        }
    end
    state.finish = {
        x = parsed.finish.x, y = parsed.finish.y, z = parsed.finish.z,
        radius = parsed.radius, label = label,
    }
    state.finish_radius = parsed.radius
    if format == "rally" then state.rally_surface = parsed.surface end
    state.pending_library_track = record
    return startInfo
end

function KE_TRACK.rollbackSelection(startInfo)
    local rb = startInfo and startInfo._rollback
    if not rb then return end
    state.finish = rb.finish
    state.finish_radius = rb.finish_radius
    state.rally_surface = rb.rally_surface
    state.pending_library_track = rb.pending_library_track
    state.current_track = rb.current_track
    state.drag_dist = rb.drag_dist
    startInfo._rollback = nil
    KE.writeStateJson()
end

function KE_TRACK.writeUsed(record, raceId)
    if not record or not record.id or record.id <= 0 then return end
    KE_TRACK.noteUsedId(record.id)
    local path = runtimePath("track_used.txt", "track_used.txt")
    KE_TRACK.atomicWrite(path, tostring(record.id) .. "|" .. tostring(raceId) ..
        "|" .. tostring(os.time()) .. "\n")
end

function KE_TRACK.beginRace(opts)
    opts = opts or {}
    local raceId = tostring(state.race_id or "")
    state.track_assemblies = {}
    state.track_submit_done = {}
    state.ring_track_broadcast = nil
    if opts.stage == "final" then
        local rec = state.current_track
        state.pending_library_track = nil
        -- A shared final grid can reuse the heat track cache. Per-finalist
        -- starts (startByPid) cannot: the cached .trk carries the heat START.
        if rec and rec.format == "heat_final" and opts.startByPid == nil then
            -- Keep the original submit race id for vote resolution; the
            -- library track always references the current race.
            if rec.source ~= "submit" then
                rec.vote_ref_race_id = raceId
            else
                rec.vote_ref_race_id = rec.vote_ref_race_id or rec.race_id
            end
            rec.race_id = raceId
            if rec.source == "library" then KE_TRACK.writeUsed(rec, raceId) end
        else
            state.current_track = nil
        end
    else
        local rec = state.pending_library_track
        state.pending_library_track = nil
        if rec then
            rec.race_id = raceId
            rec.source = "library"
            rec.vote_ref_race_id = raceId
            state.current_track = rec
            KE_TRACK.writeUsed(rec, raceId)
        else
            state.current_track = nil
        end
    end
end

function KE_TRACK.clearRace()
    state.current_track = nil
    state.pending_library_track = nil
    state.track_assemblies = {}
    state.track_submit_done = {}
    state.ring_track_broadcast = nil
end

function KE_TRACK.sendRecord(playerID, record, raceId)
    if not record or not record.chunks then return end
    local rid = raceId or record.race_id or ""
    local header = string.format("H|%s|%d|%s|%s|%s|%d|%s|%d",
        tostring(rid), tonumber(record.id) or 0, tostring(record.format),
        tostring(record.surface), tostring(record.algo or "ke-route-v1"),
        #record.chunks, tostring(record.crc), tonumber(record.bytes) or 0)
    MP.TriggerClientEvent(playerID, "ke_track", header)
    for i = 1, #record.chunks do
        MP.TriggerClientEvent(playerID, "ke_track",
            "C|" .. tostring(rid) .. "|" .. tostring(i - 1) .. "|" .. record.chunks[i])
    end
end

function KE_TRACK.sendNone(playerID, raceId)
    local fmt = state.race_format or "sprint"
    local surface = "asphalt"
    if fmt == "rally" then surface = state.rally_surface or "gravel" end
    MP.TriggerClientEvent(playerID, "ke_track",
        "H|" .. tostring(raceId or state.race_id or "") .. "|0|" .. tostring(fmt) ..
        "|" .. surface .. "|ke-route-v1|0|00000000|0")
end

function KE_TRACK.sendPrepareTrack(playerID, raceId)
    local forced = state.current_track and state.current_track.forced == true
    -- `generate` mode never sends ke_track except for an explicit dashboard
    -- pick: that cached track still has to reach clients before ke_prepare.
    if (state.tracks_mode or "library") ~= "library" and not forced then return end
    local fmt = state.race_format or "sprint"
    if state.mode == "roll" or state.mode == "derby" or fmt == "derby" then
        return
    end
    local rec = state.current_track
    if rec and rec.race_id == tostring(raceId or "") and rec.format == fmt then
        KE_TRACK.sendRecord(playerID, rec, raceId)
        return
    end
    -- No chosen track: only announce the submit context when the bucket can
    -- still accept a new track.  When the bucket is full and nothing enabled
    -- can be used the client builds locally without submitting anything.
    local ctx = KE_TRACK.currentMap()
    if not ctx or ctx.algo ~= "ke-route-v1" then return end
    local surface = nil
    if fmt == "rally" then
        surface = state.rally_surface
        if surface ~= "gravel" and surface ~= "asphalt" then surface = "gravel" end
    end
    if KE_TRACK.bucketFull(ctx, fmt, surface) then return end
    KE_TRACK.sendNone(playerID, raceId)
end

function KE_TRACK.ensurePendingDir()
    local dir = runtimePath("track_pending", "track_pending")
    if lfsLib and lfsLib.attributes then
        local attrs = lfsLib.attributes(dir)
        if attrs and attrs.mode == "directory" then return dir end
        pcall(lfsLib.mkdir, dir)
        attrs = lfsLib.attributes(dir)
        if attrs and attrs.mode == "directory" then return dir end
    end
    local quoted = "'" .. dir:gsub("'", "'\\''") .. "'"
    pcall(os.execute, "mkdir -p " .. quoted .. " && chmod 700 " .. quoted)
    return dir
end

function KE_TRACK.formatCanonical(parsed, raceId, ctx)
    local out = {
        "KETRK|1",
        "ID|0",
        "RACE_ID|" .. tostring(raceId),
        "MAP_PATH|" .. ctx.map_path,
        "MAP_FP|" .. ctx.map_fp,
        "MAP_SIG|" .. ctx.map_sig,
        "ALGO|" .. ctx.algo,
        "FORMAT|" .. parsed.format,
        "SURFACE|" .. parsed.surface,
        "NAME|" .. (parsed.name or ""),
        string.format("FINISH|%.2f|%.2f|%.2f", parsed.finish.x, parsed.finish.y, parsed.finish.z),
        string.format("START|%.2f|%.2f|%.2f", parsed.start.x, parsed.start.y, parsed.start.z),
        string.format("RADIUS|%.2f", parsed.radius),
        string.format("LENGTH|%.2f", parsed.length),
        "CLIENT_BUILD|" .. (parsed.client_build or ""),
    }
    for _, p in ipairs(parsed.route) do
        out[#out + 1] = string.format("P|%.2f|%.2f|%.2f", p.x, p.y, p.z)
    end
    for _, cp in ipairs(parsed.checkpoints) do
        out[#out + 1] = string.format("CP|%d|%.2f|%.2f|%.2f", cp.index, cp.x, cp.y, cp.z)
    end
    out[#out + 1] = "END"
    return table.concat(out, "\n") .. "\n"
end

function KE_TRACK.onSubmit(playerID, data)
    -- Submissions are accepted only in library mode; `generate` ignores them
    -- without writing track_pending or remembering anything.
    if (state.tracks_mode or "library") ~= "library" then return end
    if type(data) ~= "string" or #data > 18000 then return end
    if not state.participants or not state.participants[playerID] then return end
    if state.phase ~= "countdown" and state.phase ~= "racing" then return end
    local fmt = state.race_format or "sprint"
    if state.mode == "roll" or state.mode == "derby" or fmt == "derby" then
        return
    end
    local raceId = tostring(state.race_id or "")
    if raceId == "" then return end
    if data:find("[\r\n]") then return end
    local submitCtx = KE_TRACK.currentMap()
    if not submitCtx or submitCtx.algo ~= "ke-route-v1" then return end
    local submitSurface = nil
    if fmt == "rally" then
        submitSurface = state.rally_surface
        if submitSurface ~= "gravel" and submitSurface ~= "asphalt" then return end
    end
    if KE_TRACK.bucketFull(submitCtx, fmt, submitSurface) then return end
    local head = data:sub(1, 2)
    if head == "H|" then
        local parts = KE_TRACK.split(data, "|")
        if #parts ~= 5 then return end
        if parts[2] ~= raceId or not raceId:match("^[%w_%.%-]+$") or #raceId > 64 then return end
        if state.track_submit_done[raceId] then return end
        state.track_assemblies = state.track_assemblies or {}
        -- One assembly slot per race: a broken/abandoned first attempt is
        -- cleared on error/timeout and then another client may take the slot.
        if state.track_assemblies[raceId] then return end
        local nParts = tonumber(parts[3])
        local bytes = tonumber(parts[5])
        local crc = (parts[4] or ""):lower()
        if not nParts or nParts < 1 or nParts > 64 or nParts ~= math.floor(nParts) then return end
        if not bytes or bytes < 1 or bytes > 524288 or bytes ~= math.floor(bytes) then return end
        if not crc:match("^%x%x%x%x%x%x%x%x$") then return end
        -- The client sends H and all chunks synchronously; keep a short TTL
        -- so an abandoned partial upload does not block other clients for long.
        state.track_assemblies[raceId] = {
            pid = playerID, parts = nParts, crc = crc, bytes = bytes,
            chunks = {}, received = 0, textBytes = 0, deadline = os.time() + 4,
        }
        return
    end
    if head == "C|" then
        local rid, rawIdx, lines = data:match("^C|([^|]*)|([^|]*)|(.*)$")
        if not rid or rid ~= raceId then return end
        local entry = state.track_assemblies and state.track_assemblies[raceId]
        if not entry or entry.pid ~= playerID then return end
        if os.time() > (entry.deadline or 0) then
            state.track_assemblies[raceId] = nil
            return
        end
        local idx = tonumber(rawIdx)
        if not idx or idx < 0 or idx >= entry.parts or idx ~= math.floor(idx) then return end
        if entry.chunks[idx + 1] ~= nil then return end
        if type(lines) ~= "string" or #lines > 16384 then return end
        entry.textBytes = entry.textBytes + #lines
        if entry.textBytes > 600000 then
            state.track_assemblies[raceId] = nil
            return
        end
        entry.chunks[idx + 1] = lines
        entry.received = entry.received + 1
        if entry.received < entry.parts then return end
        state.track_assemblies[raceId] = nil
        local joined = table.concat(entry.chunks, "~")
        local tokens = KE_TRACK.split(joined, "~")
        local canonical = table.concat(tokens, "\n") .. "\n"
        if #canonical ~= entry.bytes then return end
        if KE_TRACK.crcHex(canonical) ~= entry.crc then return end
        local parsed = KE_TRACK.parse(canonical, { allowBlankContext = true })
        if not parsed then return end
        if parsed.format ~= fmt then return end
        if fmt == "rally" and state.rally_surface and parsed.surface ~= state.rally_surface then
            return
        end
        if fmt == "ring" then
            if state.phase ~= "countdown" then return end
            if #parsed.checkpoints < 1 then return end
            if not state.finish then return end
            local fx, fy, fz = parsed.finish.x - state.finish.x, parsed.finish.y - state.finish.y,
                parsed.finish.z - state.finish.z
            if math.sqrt(fx * fx + fy * fy + fz * fz) > 35 then return end
            if math.abs((tonumber(parsed.radius) or 15) - (tonumber(state.finish.radius) or 15)) > 2 then
                return
            end
        elseif fmt == "drag" then
            if not state.finish then return end
            local fx, fy, fz = parsed.finish.x - state.finish.x, parsed.finish.y - state.finish.y,
                parsed.finish.z - state.finish.z
            if math.sqrt(fx * fx + fy * fy + fz * fz) > 25 then return end
        end
        local ctx = KE_TRACK.currentMap()
        if not ctx or ctx.algo ~= "ke-route-v1" then return end
        if KE_TRACK.bucketFull(ctx, fmt, submitSurface) then return end
        local outText = KE_TRACK.formatCanonical(parsed, raceId, ctx)
        local dir = KE_TRACK.ensurePendingDir()
        local path = dir .. "/" .. raceId .. ".trk"
        if not KE_TRACK.atomicWrite(path, outText) then return end
        KE_TRACK.rememberRecent(ctx, parsed)
        state.track_submit_done[raceId] = true
        local recordParsed = {
            id = 0, format = parsed.format, surface = parsed.surface, algo = ctx.algo,
            start = parsed.start, finish = parsed.finish, radius = parsed.radius,
            length = parsed.length, name = parsed.name, client_build = parsed.client_build,
        }
        local record = KE_TRACK.makeRecord(recordParsed, outText, 0, "submit", raceId)
        if record then
            local cur = state.current_track
            local sharedLibrary = cur and cur.race_id == raceId and cur.source == "library"
            if sharedLibrary then
                -- Library track stays the shared geometry for late joiners/final.
            else
                state.current_track = record
            end
            -- Ring routes can differ between locally built clients even with
            -- the same finish point. The first submitted ring track becomes
            -- the authoritative route for everyone during the countdown.
            if fmt == "ring" and state.phase == "countdown" and not sharedLibrary
                and not state.ring_track_broadcast then
                state.ring_track_broadcast = raceId
                KE_TRACK.sendRecord(-1, record, raceId)
            end
        end
        return
    end
end

function KE_TRACK.tick()
    if not state.track_assemblies then return end
    local now = os.time()
    for raceId, entry in pairs(state.track_assemblies) do
        if now > (entry.deadline or 0) then state.track_assemblies[raceId] = nil end
    end
end

-- ================= POST-RACE TRACK RATING =================
-- After a completed race on a library/forced or submitted library track the
-- server shows a short HUD prompt to every participant (including DNF/DQ):
--   S->C ke_track_vote: show|<race_id>|<seconds> | hide
--   C->S ke_vote_track: <race_id>|<vote>  (vote = 1, -1 or 0)
-- Accepted votes are appended to runtime/track_votes.ndjson for the dashboard
-- to ingest into SQLite and to project runtime/tracks_rating.txt.
KE.trackVote = {}

KE.trackVote.TTL = 30

KE.trackVote.snapshot = function()
    if state.mode ~= "race" then return nil end
    local fmt = state.race_format or state.configured_format or "sprint"
    if fmt == "derby" or state.mode == "derby" then return nil end
    if state.duel_active or (KE.duelState and KE.duelState.active) then return nil end
    -- Never ask for a vote between the heat and the final: only the final or
    -- single race result (or a cancelled final scored by the heat) counts.
    if state.heat_final and state.heat_final.stage == "heat" then return nil end
    local rec = state.current_track
    if not rec then return nil end
    local trackId = tonumber(rec.id) or 0
    local isSubmit = (rec.source == "submit") and trackId <= 0
        and (state.tracks_mode or "library") == "library"
    if trackId <= 0 and not isSubmit then return nil end
    local raceId = tostring(state.race_id or "")
    if raceId == "" then return nil end
    local ref = raceId
    if rec.source == "submit" then
        ref = tostring(rec.vote_ref_race_id or rec.race_id or raceId)
        if ref == "" then ref = raceId end
    end
    local allowed = {}
    for pid, p in pairs(state.participants or {}) do
        allowed[pid] = {
            name = (p and p.name) or MP.GetPlayerName(pid) or ("ID " .. tostring(pid)),
        }
    end
    if next(allowed) == nil then return nil end
    local ctx = KE_TRACK.currentMap()
    return {
        race_id = raceId,
        vote_ref_race_id = ref,
        track_id = trackId > 0 and math.floor(trackId) or 0,
        map_path = (ctx and ctx.map_path) or "",
        deadline = os.time() + (KE.trackVote.TTL or 30),
        allowed = allowed,
        voted = {},
    }
end

KE.trackVote.hide = function()
    local tv = state.track_vote
    if not tv then return end
    state.track_vote = nil
    for pid in pairs(tv.allowed or {}) do
        MP.TriggerClientEvent(pid, "ke_track_vote", "hide")
    end
end

KE.trackVote.activate = function(snap)
    if not snap then return false end
    KE.trackVote.hide()
    state.track_vote = snap
    local seconds = math.max(1, math.floor((snap.deadline or os.time()) - os.time()))
    local payload = "show|" .. tostring(snap.race_id) .. "|" .. tostring(seconds)
    for pid in pairs(snap.allowed or {}) do
        MP.TriggerClientEvent(pid, "ke_track_vote", payload)
    end
    return true
end

KE.trackVote.open = function()
    return KE.trackVote.activate(KE.trackVote.snapshot())
end

KE.trackVote.tick = function()
    local tv = state.track_vote
    if not tv then return end
    if os.time() >= (tv.deadline or 0) then KE.trackVote.hide() end
end

KE.trackVote.appendVote = function(tv, pid, vote)
    pcall(function()
        local name = (tv.allowed and tv.allowed[pid] and tv.allowed[pid].name)
            or MP.GetPlayerName(pid) or ""
        local line = string.format(
            '{"race_id":"%s","vote_ref_race_id":"%s","track_id":%d,"pid":%d,"name":"%s","vote":%d,"map_path":"%s","created":%d}\n',
            jsonEscape(tostring(tv.race_id or "")), jsonEscape(tostring(tv.vote_ref_race_id or "")),
            math.floor(tonumber(tv.track_id) or 0), math.floor(tonumber(pid) or 0),
            jsonEscape(tostring(name)), math.floor(tonumber(vote) or 0),
            jsonEscape(tostring(tv.map_path or "")), os.time())
        local f = io.open(KE.files.TRACK_VOTES_FILE, "a")
        if not f then return end
        f:write(line)
        f:close()
    end)
end

function ke_onVoteTrack(playerID, data)
    local tv = state.track_vote
    if not tv then return end
    local pid = tonumber(playerID) or playerID
    if pid == nil or not tv.allowed or not tv.allowed[pid] then return end
    if os.time() >= (tv.deadline or 0) then
        KE.trackVote.hide()
        return
    end
    local parts = {}
    for token in (tostring(data or "") .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
        if #parts >= 2 then break end
    end
    local raceId, voteRaw = parts[1], parts[2]
    if raceId ~= tostring(tv.race_id or "") then return end
    local vote = nil
    if voteRaw == "1" then vote = 1
    elseif voteRaw == "-1" then vote = -1
    elseif voteRaw == "0" then vote = 0
    else return end
    if tv.voted[pid] then return end
    tv.voted[pid] = true
    KE.trackVote.appendVote(tv, pid, vote)
    MP.TriggerClientEvent(pid, "ke_track_vote", "hide")
end

function ke_onTrackSubmit(playerID, data)
    local ok, err = pcall(KE_TRACK.onSubmit, playerID, data)
    if not ok then
        print("[KunetskaEvents] track submit ignored: " .. tostring(err))
    end
end

function ke_onPlayerJoin(playerID, ...)
    -- Built-in onPlayerJoin passes exactly one numeric pid; TriggerServerEvent
    -- always appends its data argument, and the player must already be online.
    if select("#", ...) > 0 or type(playerID) ~= "number" then return end
    local online = MP.GetPlayers() or {}
    if not online[playerID] then return end
    local joinName = MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
    -- Reuse a cached identifier only when it belongs to the same connection
    -- name. Disconnect clears both caches, so a reused pid resolves fresh ids
    -- once here and writePlayersJson below does not query it again.
    local idsCache = KE.rt.playerIds or {}
    KE.rt.playerIds = idsCache
    local cachedIds = idsCache[playerID]
    if cachedIds and cachedIds.name ~= joinName then cachedIds = nil end
    local rawBeammp = nil
    if cachedIds then
        rawBeammp = cachedIds.beammp
    else
        idsCache[playerID] = nil
        if type(MP.GetPlayerIdentifiers) == "function" then
            local ok, raw = pcall(MP.GetPlayerIdentifiers, playerID)
            if ok and type(raw) == "table" then
                rawBeammp = raw.beammp or ""
                idsCache[playerID] = {
                    name = joinName,
                    beammp = rawBeammp,
                    ip = runtimeFallback and "" or (raw.ip or ""),
                }
            end
        end
    end
    if KE.uid then
        if KE.rt.playerUids then KE.rt.playerUids[playerID] = nil end
        KE.uid.warmValue(playerID, rawBeammp)
    end
    KE.io.logEvent("player_join", string.format('{"pid":%d,"name":"%s"}', tonumber(playerID) or 0, jsonEscape(joinName)))
    sendModuleFlags(playerID)
    KE.time.broadcastTime(playerID)
    if state.race_format then MP.TriggerClientEvent(playerID, "ke_race_format", state.race_format) end
    sendRallySurface(playerID)
    sendRaceTrack(playerID)
    -- Late joiners need the race seed to hear the same shuffled playlist.
    if (state.phase == "countdown" or state.phase == "racing") and state.car_seed then
        MP.TriggerClientEvent(playerID, "ke_music_seed", tostring(state.car_seed))
    end
    -- Late joiners during a night event need the remaining seconds and the
    -- current retry id, otherwise the sky stays dark but the track is silent.
    if state.night_until and os.time() < state.night_until then
        local b = state.night_track_broadcast
        -- Retries must reuse the event id so clients that already play the
        -- track do not restart it. If the retry slot is missing, build a
        -- stable per-event id for this joiner only instead of installing a
        -- brand new global id (which would restart the track for everyone).
        local id = b and b.id or ("resume-" .. tostring(state.night_until) .. "-n")
        local left = math.max(1, state.night_until - os.time())
        MP.TriggerClientEvent(playerID, "ke_night_track", tostring(left) .. "|" .. id)
    end
    -- Late joiners during a "Династия" evening would otherwise hear nothing:
    -- send the remaining seconds with the current event id.
    if state.evening_until and os.time() < state.evening_until
        and not (state.night_until and os.time() < state.night_until) then
        local b = state.evening_track_broadcast
        -- Same retry-id rule as the night event: never install a fresh global
        -- id from a late join, or every client restarts the track.
        local id = b and b.id or ("resume-" .. tostring(state.evening_until) .. "-d")
        local left = math.max(1, state.evening_until - os.time())
        MP.TriggerClientEvent(playerID, "ke_dynasty_track", tostring(left) .. "|" .. id)
    end
    -- A player who joins during the countdown must not be silently ignored:
    -- put them on the grid with the next slot and the same car. During an
    -- active race they are a spectator until the next start.
    if state.phase == "countdown" and KE.addCountdownParticipant then
        KE.addCountdownParticipant(playerID)
    elseif state.phase == "racing" then
        MP.SendChatMessage(playerID, T("[Кунецка] Заезд уже идёт — ты в свободном руме до следующего старта.", "[Kunetska] A race is already running — you are in free roam until the next start."))
    end
    -- A player joining mid-vote must see the running proposal in the HUD.
    if state.proposal and state.proposal.active and KE.proposalPayload then
        MP.TriggerClientEvent(playerID, "ke_race_proposal", KE.proposalPayload(state.proposal, os.time()))
    end
    if KE.proposal.keProposalConfigsPayload then
        MP.TriggerClientEvent(playerID, "ke_proposal_configs", KE.proposal.keProposalConfigsPayload())
    end
    -- Send the map voting options and the current map vote state (if any).
    KE.mapVote.mapVoteOnJoin(playerID)
    writePlayersJson(true)
end

function ke_onTimeReport(playerID, data)
    if not moduleFlags.time then
        MP.SendChatMessage(playerID, T("[time] Модуль времени выключен", "[time] The time module is off"))
        return
    end
    -- Legacy client reports are diagnostic-only; they never set the clock.
end

function ke_onTimeRequest(playerID, data)
    sendModuleFlags(playerID)
    if not moduleFlags.time then
        MP.SendChatMessage(playerID, T("[time] Модуль времени выключен", "[time] The time module is off"))
        return
    end
    KE.time.broadcastTime(playerID)
end

function ke_onRaceFormatRequest(playerID, data)
    MP.TriggerClientEvent(playerID, "ke_race_format", state.race_format or "sprint")
    sendRallySurface(playerID)
    sendRaceTrack(playerID)
end

KE.io.sendSessionStatsToChat = function(targetPid)
    local arr = {}
    for _, s in pairs(KE.sessionStats) do arr[#arr + 1] = s end
    if #arr == 0 then
        MP.SendChatMessage(targetPid, T("[Статистика] Данных за эту сессию пока нет.", "[Stats] No data for this session yet."))
        return
    end
    local topSpd, topCrash, topDist = arr[1], arr[1], arr[1]
    for _, s in ipairs(arr) do
        if s.max_speed > topSpd.max_speed then topSpd = s end
        if s.crashes > topCrash.crashes then topCrash = s end
        if s.dist_m > topDist.dist_m then topDist = s end
    end
    MP.SendChatMessage(targetPid, T("[Статистика вечера]", "[Evening stats]"))
    MP.SendChatMessage(targetPid, string.format(T("Самый быстрый: %s (%.0f км/ч)", "Fastest: %s (%.0f km/h)"), topSpd.name, topSpd.max_speed))
    MP.SendChatMessage(targetPid, string.format(T("Главный крашер: %s (%d аварий)", "Top crasher: %s (%d crashes)"), topCrash.name, topCrash.crashes))
    MP.SendChatMessage(targetPid, string.format(T("Дальнобойщик: %s (%.2f км)", "Long hauler: %s (%.2f km)"), topDist.name, topDist.dist_m / 1000.0))
end


-- ================= 1v1 DUEL =================
KE.duelInvites = {} -- [targetPid] = { from_pid=..., from_name=..., expires_at=... }
KE.duelState = {
    active = false,
    phase = "idle", -- idle | picking | countdown | racing
    p1 = nil,
    p2 = nil,
    picking_deadline = nil,
    countdown_left = 0,
    countdown_announced = {},
    start_time = 0,
    race_deadline = nil,
    pick_seq = nil,
    car_name = "",
    start_info = nil,
    finish = nil,
    route_len = 0,
    route_min = 150,
    route_max = 1000,
    invite_ttl = 30,
}

KE.duel.findPlayerByPartialName = function(query, excludePid)
    local q = tostring(query or ""):lower()
    if q == "" then return nil end
    local players = MP.GetPlayers() or {}
    local partialPid, partialName = nil, nil
    local bestPid, bestName, bestExact = nil, nil, false
    for pid, pname in pairs(players) do
        local low = tostring(pname):lower()
        if pid ~= excludePid and low:find(q, 1, true) then
            local exact = (low == q)
            if exact then
                if not bestExact or tonumber(pid) < tonumber(bestPid) then
                    bestPid, bestName, bestExact = pid, pname, true
                end
            elseif not bestExact then
                if not bestPid or tonumber(pid) < tonumber(bestPid) then
                    bestPid, bestName = pid, pname
                end
            end
        end
    end
    if bestPid ~= nil then return bestPid, bestName end
    return nil
end

-- Protocol fields use `|`, `~` and `;` as separators; strip them and control
-- characters before sending names to the HUD.
KE.duel.duelCleanName = function(name)
    local s = tostring(name or "")
    s = s:gsub("[|~;]", " ")
    s = s:gsub("[%z\1-\31\127]", " ")
    s = s:gsub("[ \t\r\n]+", " ")
    s = s:gsub("^[ \t\r\n]+", ""):gsub("[ \t\r\n]+$", "")
    return s
end

KE.duel.duelStatus = function(pid, payload)
    if pid ~= nil then MP.TriggerClientEvent(pid, "ke_duel_status", tostring(payload or "")) end
end

KE.duel.duelHideInvite = function(pid)
    if pid ~= nil then MP.TriggerClientEvent(pid, "ke_duel_invite", "hide") end
end

KE.duel.duelNameOf = function(pid, fallback)
    local players = MP.GetPlayers() or {}
    return tostring(players[pid] or MP.GetPlayerName(pid) or fallback or ("ID " .. tostring(pid)))
end

KE.duel.duelCancelAllInvites = function()
    for tPid, inv in pairs(KE.duelInvites) do
        KE.duelInvites[tPid] = nil
        KE.duel.duelHideInvite(tPid)
        KE.duel.duelStatus(inv.from_pid, "cancelled|" .. KE.duel.duelCleanName(KE.duel.duelNameOf(tPid)))
    end
end

KE.duel.duelBusyReason = function()
    if state.phase ~= "idle" and state.phase ~= "finished" then
        if state.phase == "ready" then
            return T("Сейчас идёт проверка готовности к заезду!", "A race ready check is running!")
        end
        return T("Сейчас идёт общий заезд!", "A group race is running!")
    end
    if KE.duelState.active then
        return T("На сервере уже идёт дуэль, подождите окончания.", "A duel is already running, wait for it to end.")
    end
    if state.pending_start_race or state.pending_random_race
        or state.pending_drag or state.pending_library_track then
        return T("Сейчас уже выбирается трасса/старт — подождите пару секунд.", "A track/start is being picked — wait a couple of seconds.")
    end
    if state.proposal and state.proposal.active then
        return T("Уже идёт голосование за заезд — дуэль недоступна.", "A race vote is already running — duels are unavailable.")
    end
    if state.race_proposal_pending then
        return T("Заезд уже запускается по голосованию — дуэль недоступна.", "A voted race is already being started — duels are unavailable.")
    end
    if (state.map_vote and state.map_vote.active) or state.map_vote_pending then
        return T("Идёт голосование за смену карты — дуэль недоступна.", "A map vote is running — duels are unavailable.")
    end
    return nil
end

KE.duel.duelChallenge = function(fromPid, targetPid)
    fromPid = tonumber(fromPid)
    targetPid = tonumber(targetPid)
    local players = MP.GetPlayers() or {}
    if not fromPid or not players[fromPid] then return false end
    if not targetPid or not players[targetPid] then
        local msg = T("Игрок не найден или вышел с сервера.", "The player was not found or left the server.")
        MP.SendChatMessage(fromPid, T("[Дуэль] ", "[Duel] ") .. msg)
        KE.duel.duelStatus(fromPid, "error|" .. KE.duel.duelCleanName(msg))
        return false
    end
    if fromPid == targetPid then
        local msg = T("Нельзя вызвать самого себя.", "You cannot challenge yourself.")
        MP.SendChatMessage(fromPid, T("[Дуэль] ", "[Duel] ") .. msg)
        KE.duel.duelStatus(fromPid, "error|" .. KE.duel.duelCleanName(msg))
        return false
    end
    local busy = KE.duel.duelBusyReason()
    if busy then
        MP.SendChatMessage(fromPid, T("[Дуэль] ", "[Duel] ") .. busy)
        KE.duel.duelStatus(fromPid, "error|" .. KE.duel.duelCleanName(busy))
        return false
    end
    local fromName = KE.duel.duelNameOf(fromPid, "P1")
    local targetName = KE.duel.duelNameOf(targetPid, "P2")
    -- One active outgoing invite per challenger: a new challenge replaces the
    -- old one and tells both sides instead of leaving a stale overlay on screen.
    for pid, inv in pairs(KE.duelInvites) do
        if inv.from_pid == fromPid and tonumber(pid) ~= targetPid then
            KE.duelInvites[pid] = nil
            KE.duel.duelHideInvite(pid)
            KE.duel.duelStatus(pid, "cancelled|" .. KE.duel.duelCleanName(fromName))
            MP.SendChatMessage(pid, T("[Дуэль] ", "[Duel] ") .. fromName .. T(" отменил вызов.", " cancelled the challenge."))
        end
    end
    local existing = KE.duelInvites[targetPid]
    if existing and existing.from_pid ~= fromPid then
        KE.duel.duelStatus(existing.from_pid, "cancelled|" .. KE.duel.duelCleanName(targetName))
        MP.SendChatMessage(existing.from_pid, T("[Дуэль] Твой вызов заменён другим игроком.", "[Duel] Your challenge was replaced by another player."))
    end
    local ttl = KE.duelState.invite_ttl or 30
    KE.duelInvites[targetPid] = { from_pid = fromPid, from_name = fromName, expires_at = os.time() + ttl }
    MP.SendChatMessage(fromPid, T("[Дуэль] Вызов отправлен игроку ", "[Duel] Challenge sent to ") .. targetName .. T(" (ожидание 30 сек).", " (waiting 30 sec)."))
    MP.SendChatMessage(targetPid, T("[Дуэль] ", "[Duel] ") .. fromName .. T(" вызывает тебя на дуэль 1x1! Пиши /accept или /decline", " challenges you to a 1x1 duel! Type /accept or /decline"))
    KE.duel.duelStatus(fromPid, string.format("sent|%d|%s|%d", targetPid, KE.duel.duelCleanName(targetName), ttl))
    MP.TriggerClientEvent(targetPid, "ke_duel_invite", string.format("show|%d|%s|%d", fromPid, KE.duel.duelCleanName(fromName), ttl))
    return true
end

KE.duel.stopDuel = function(reason)
    if not KE.duelState.active then return end
    local msg = reason or T("Дуэль завершена.", "Duel is over.")
    if KE.duelState.p1 then MP.TriggerClientEvent(KE.duelState.p1, "ke_stop", msg) end
    if KE.duelState.p2 then MP.TriggerClientEvent(KE.duelState.p2, "ke_stop", msg) end
    local onlineCount = 0
    for _ in pairs(MP.GetPlayers() or {}) do onlineCount = onlineCount + 1 end
    if onlineCount > 2 then
        MP.SendChatMessage(-1, T("[Дуэль] ", "[Duel] ") .. msg)
    end
    KE.duelState.active = false
    state.duel_active = false
    KE.duelState.phase = "idle"
    KE.duelState.picking_deadline = nil
    KE.duelState.countdown_left = 0
    KE.duelState.countdown_announced = {}
    KE.duelState.race_deadline = nil
    KE.duelState.start_time = 0
    KE.duelState.p1 = nil
    KE.duelState.p2 = nil
    KE.duelState.start_info = nil
    KE.duelState.finish = nil
    KE.duelState.route_len = 0
    KE.duelState.pick_seq = nil
    if KE.sendStandingsClear then KE.sendStandingsClear() end
    if KE.writeStateJson then KE.writeStateJson() end
end

KE.duel.duelRespond = function(responderPid, fromPid, accept)
    responderPid = tonumber(responderPid)
    if not responderPid then return false end
    fromPid = tonumber(fromPid)
    local inv = KE.duelInvites[responderPid]
    local now = os.time()
    if not inv then
        if accept then
            MP.SendChatMessage(responderPid, T("[Дуэль] Нет активного вызова на дуэль.", "[Duel] No active duel challenge."))
            KE.duel.duelStatus(responderPid, "expired")
        end
        return false
    end
    if now > (inv.expires_at or 0) then
        KE.duelInvites[responderPid] = nil
        KE.duel.duelHideInvite(responderPid)
        KE.duel.duelStatus(responderPid, "expired")
        KE.duel.duelStatus(inv.from_pid, "expired")
        MP.SendChatMessage(responderPid, T("[Дуэль] Вызов истёк.", "[Duel] The challenge expired."))
        MP.SendChatMessage(inv.from_pid, T("[Дуэль] Вызов истёк (30 сек).", "[Duel] The challenge expired (30 sec)."))
        if accept then
            MP.SendChatMessage(responderPid, T("[Дуэль] Нет активного вызова на дуэль.", "[Duel] No active duel challenge."))
        end
        return false
    end
    if fromPid and fromPid ~= tonumber(inv.from_pid) then
        local msg = T("Приглашение устарело.", "The invite is stale.")
        KE.duel.duelStatus(responderPid, "error|" .. KE.duel.duelCleanName(msg))
        return false
    end
    local responderName = KE.duel.duelNameOf(responderPid, "P2")
    local challengerName = KE.duel.duelNameOf(inv.from_pid, inv.from_name or "P1")
    if not accept then
        KE.duelInvites[responderPid] = nil
        KE.duel.duelHideInvite(responderPid)
        MP.SendChatMessage(inv.from_pid, T("[Дуэль] ", "[Duel] ") .. responderName .. T(" отклонил вызов.", " declined the challenge."))
        MP.SendChatMessage(responderPid, T("[Дуэль] Вызов отклонён.", "[Duel] Challenge declined."))
        KE.duel.duelStatus(inv.from_pid, "declined|" .. KE.duel.duelCleanName(responderName))
        return true
    end
    -- Check busy state BEFORE consuming the invite: a failed accept must leave
    -- the invitation available until its TTL instead of eating someone's
    -- pending race pick or a running vote.
    local busy = nil
    if KE.duelState.active then
        busy = T("На сервере уже идёт дуэль, подождите окончания.", "A duel is already running, wait for it to end.")
    elseif state.phase ~= "idle" and state.phase ~= "finished" and state.phase ~= "ready" then
        busy = T("Сейчас уже идёт другой заезд.", "Another race is already running.")
    elseif state.pending_start_race or state.pending_random_race
        or state.pending_drag or state.pending_library_track then
        busy = T("Сейчас уже выбирается трасса/старт — подождите пару секунд.", "A track/start is being picked — wait a couple of seconds.")
    elseif state.proposal and state.proposal.active then
        busy = T("Уже идёт голосование за заезд — дуэль недоступна.", "A race vote is already running — duels are unavailable.")
    elseif state.race_proposal_pending then
        busy = T("Заезд уже запускается по голосованию — дуэль недоступна.", "A voted race is already being started — duels are unavailable.")
    elseif (state.map_vote and state.map_vote.active) or state.map_vote_pending then
        busy = T("Сейчас идёт голосование за смену карты.", "A map vote is running.")
    end
    if busy then
        MP.SendChatMessage(responderPid, T("[Дуэль] ", "[Duel] ") .. busy)
        MP.SendChatMessage(inv.from_pid, T("[Дуэль] Вызов пока не принят: ", "[Duel] Challenge not accepted yet: ") .. busy)
        KE.duel.duelStatus(responderPid, "error|" .. KE.duel.duelCleanName(busy))
        return false
    end
    if state.phase == "ready" then
        KE.cancelPendingReady(T("Проверка готовности отменена: начинается дуэль.", "Ready check cancelled: the duel is starting."))
    end
    KE.duelInvites[responderPid] = nil
    KE.duel.duelHideInvite(responderPid)
    KE.duel.duelCancelAllInvites()
    state.pending_start_race = nil
    state.pending_random_race = nil
    state.pending_drag = nil
    state.pending_library_track = nil
    state.race_selection = nil
    state.countdown_selection = nil
    if KE.clearCarSelection then KE.clearCarSelection(true) elseif KE.carPick then KE.carPick.clear(true) end
    if state.proposal and state.proposal.active and KE.closeProposal then KE.closeProposal(nil, true) end
    KE.duelState.active = true
    state.duel_active = true
    if KE.sendStandingsClear then KE.sendStandingsClear() end
    KE.duelState.phase = "picking"
    KE.duelState.picking_deadline = os.time() + 8
    KE.duelState.race_deadline = nil
    KE.duelState.start_time = 0
    KE.duelState.countdown_left = 0
    KE.duelState.countdown_announced = {}
    KE.duelState.start_info = nil
    KE.duelState.finish = nil
    KE.duelState.route_len = 0
    KE.duelState.p1 = inv.from_pid
    KE.duelState.p2 = responderPid
    MP.SendChatMessage(-1, string.format(
        T("[Дуэль 1x1] %s vs %s! Выбираю ровную прямую трассу...", "[Duel 1x1] %s vs %s! Picking a flat straight route..."),
        challengerName, responderName))
    KE.duel.duelStatus(inv.from_pid, string.format("accepted|%d|%s", responderPid, KE.duel.duelCleanName(responderName)))
    KE.duel.duelStatus(responderPid, string.format("accepted|%d|%s", tonumber(inv.from_pid) or 0, KE.duel.duelCleanName(challengerName)))
    if KE.writeStateJson then KE.writeStateJson() end
    local routeSeq = KE_TRACK.nextPickSeq(KE.duelState)
    MP.TriggerClientEvent(inv.from_pid, "ke_duel_pick_route", "seq=" .. tostring(routeSeq))
    return true
end

KE.duel.duelTickInvites = function()
    local now = os.time()
    for pid, inv in pairs(KE.duelInvites) do
        if now > (inv.expires_at or 0) then
            KE.duelInvites[pid] = nil
            KE.duel.duelHideInvite(pid)
            KE.duel.duelStatus(pid, "expired")
            KE.duel.duelStatus(inv.from_pid, "expired")
            local fromName = KE.duel.duelNameOf(inv.from_pid, inv.from_name)
            MP.SendChatMessage(inv.from_pid, T("[Дуэль] Вызов истёк (30 сек).", "[Duel] The challenge expired (30 sec)."))
            MP.SendChatMessage(pid, T("[Дуэль] Вызов от ", "[Duel] Challenge from ") .. fromName .. T(" истёк.", " expired."))
        end
    end
end

-- ke_prepare payload for one duelist: shared car/seed/start/finish, slot 0 or
-- 1, no checkpoints, no collision/powerups, repair/reset freeze5.
KE.duel.duelPreparePayload = function(slotIdx, model, cfg, seed, name, startInfo, finish)
    local bomzhFlag = state.bomzh_filter and "1" or "0"
    local dnfFlag = state.dnf_broken and "1" or "0"
    local autoDnfDelay = state.auto_dnf_delay or "10"
    if autoDnfDelay ~= "0" and autoDnfDelay ~= "5" and autoDnfDelay ~= "10"
        and autoDnfDelay ~= "15" and autoDnfDelay ~= "off" then
        autoDnfDelay = "10"
    end
    local freeMechFlag = state.free_mech_repair and "1" or "0"
    local ringLaps = math.max(2, math.min(5, math.floor(tonumber(state.ring_laps) or 3)))
    return string.format("%s|%s|%d|%s|%.2f|%.2f|%.2f|%.1f|0|race|1|%.2f|%.2f|%.2f|%.3f|%.3f|%d|%s|off|off|%s|0|freeze5|%s|%s|%d",
        model, cfg, seed, name,
        finiteNum(finish.x) or 0, finiteNum(finish.y) or 0, finiteNum(finish.z) or 0, 15,
        finiteNum(startInfo.x) or 0, finiteNum(startInfo.y) or 0, finiteNum(startInfo.z) or 0,
        finiteNum(startInfo.dx) or 0, finiteNum(startInfo.dy) or 1,
        slotIdx, bomzhFlag, dnfFlag, autoDnfDelay, freeMechFlag, ringLaps)
end

function ke_onDuelFinish(playerID, data)
    if not KE.duelState.active or KE.duelState.phase ~= "picking" then return end
    if playerID ~= KE.duelState.p1 then return end
    local raw, seq = KE_TRACK.splitPickSeq(data)
    if not KE_TRACK.pickSeqAccepted(KE.duelState.pick_seq, seq) then return end
    if state.phase == "ready" and KE.cancelPendingReady then KE.cancelPendingReady(T("Проверка готовности отменена: начинается дуэль.", "Ready check cancelled: the duel is starting.")) end
    state.pending_start_race = nil
    state.pending_random_race = nil
    state.pending_drag = nil
    state.pending_library_track = nil
    state.race_selection = nil
    state.countdown_selection = nil
    if KE.clearCarSelection then KE.clearCarSelection(true) elseif KE.carPick then KE.carPick.clear(true) end
    if KE.closeProposal then KE.closeProposal(nil, true) end
    if raw == "NONE" or raw == "" then
        KE.duel.stopDuel(T("Не удалось найти ровную прямую дорогу для дуэли.", "Could not find a flat straight road for the duel."))
        return
    end
    local parts = {}
    for token in (raw .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = token end
    local sx = finiteNum(parts[1], -1e6, 1e6)
    local sy = finiteNum(parts[2], -1e6, 1e6)
    local sz = finiteNum(parts[3], -1e6, 1e6)
    local fx = finiteNum(parts[4], -1e6, 1e6)
    local fy = finiteNum(parts[5], -1e6, 1e6)
    local fz = finiteNum(parts[6], -1e6, 1e6)
    local dxN = finiteNum(parts[7], -100, 100)
    local dyN = finiteNum(parts[8], -100, 100)
    local minLen = KE.duelState.route_min or 150
    local maxLen = KE.duelState.route_max or 1000
    local len = finiteNum(parts[9], minLen, maxLen)
    if not (sx and sy and sz and fx and fy and fz and dxN and dyN and len) then
        KE.duel.stopDuel(T("Ошибка маршрута дуэли: неверные координаты или длина.", "Invalid duel route: bad coordinates or length."))
        return
    end
    local hx, hy = fx - sx, fy - sy
    local hdist = math.sqrt(hx * hx + hy * hy)
    local dz = math.abs(fz - sz)
    if hdist < minLen * 0.9 or hdist > maxLen * 1.1
        or math.abs(len - hdist) > math.max(40, len * 0.25)
        or dz > math.max(6, len * 0.03) then
        KE.duel.stopDuel(T("Маршрут дуэли не прошёл проверку: нужна ровная прямая 150–1000 м.", "Duel route rejected: a flat 150–1000 m straight is required."))
        return
    end
    if dxN == 0 and dyN == 0 then
        dxN, dyN = hx / hdist, hy / hdist
    else
        local dl = math.sqrt(dxN * dxN + dyN * dyN)
        dxN, dyN = dxN / dl, dyN / dl
    end
    if dxN * hx + dyN * hy < 0 then dxN, dyN = -dxN, -dyN end
    if (dxN * hx + dyN * hy) < 0.5 * hdist then
        KE.duel.stopDuel(T("Ошибка маршрута дуэли: направление не совпадает со стартом и финишем.", "Invalid duel route: direction does not match start and finish."))
        return
    end

    local model, name, cfg, seed = pickRandomCar(true)
    if not model then
        KE.duel.stopDuel(T("Пул пуст: все машины отсеяны фильтром классов/мощности.", "Car pool is empty: every car was filtered out by class/power."))
        return
    end
    local startInfo = { x = sx, y = sy, z = sz, dx = dxN, dy = dyN, dist = len }
    local finish = { x = fx, y = fy, z = fz, radius = 15 }
    KE.duelState.phase = "countdown"
    KE.duelState.picking_deadline = nil
    KE.duelState.countdown_left = 18 -- grid spawn/teleport buffer + 3-2-1
    KE.duelState.countdown_announced = {}
    KE.duelState.start_time = 0
    KE.duelState.race_deadline = nil
    KE.duelState.car_name = name
    KE.duelState.start_info = startInfo
    KE.duelState.finish = finish
    KE.duelState.route_len = len
    if KE.writeStateJson then KE.writeStateJson() end

    local p1Payload = KE.duel.duelPreparePayload(0, model, cfg, seed, name, startInfo, finish)
    local p2Payload = KE.duel.duelPreparePayload(1, model, cfg, seed, name, startInfo, finish)
    -- No ke_roulette for duels: both cars must spawn and be teleported to the
    -- grid before the countdown starts, not after a spin delay.
    sendLanguage(KE.duelState.p1)
    sendLanguage(KE.duelState.p2)
    MP.TriggerClientEvent(KE.duelState.p1, "ke_race_format", "duel")
    MP.TriggerClientEvent(KE.duelState.p2, "ke_race_format", "duel")
    sendRaceTrack(KE.duelState.p1)
    sendRaceTrack(KE.duelState.p2)
    sendPrepareCarStats(KE.duelState.p1, p1Payload)
    sendPrepareCarStats(KE.duelState.p2, p2Payload)
    MP.TriggerClientEvent(KE.duelState.p1, "ke_prepare", p1Payload)
    MP.TriggerClientEvent(KE.duelState.p2, "ke_prepare", p2Payload)

    local n1 = KE.duel.duelNameOf(KE.duelState.p1, "P1")
    local n2 = KE.duel.duelNameOf(KE.duelState.p2, "P2")
    local cdSec = math.floor((KE.duelState.countdown_left or 18) / 2)
    MP.SendChatMessage(-1, string.format(T("[Дуэль 1x1] %s vs %s! Тачка: %s, дистанция ~%s м. Старт через %d сек!", "[Duel 1x1] %s vs %s! Car: %s, distance ~%s m. Start in %d sec!"), n1, n2, name, tostring(math.floor(len + 0.5)), cdSec))
end

function ke_onDuelRequest(playerID, data)
    local players = MP.GetPlayers() or {}
    local list = {}
    local me = tonumber(playerID)
    for pid, pname in pairs(players) do
        local n = tonumber(pid)
        if n and n ~= me then
            list[#list + 1] = { pid = n, name = tostring(pname or ("ID " .. tostring(n))) }
        end
    end
    table.sort(list, function(a, b) return a.pid < b.pid end)
    local entries = {}
    for _, item in ipairs(list) do
        entries[#entries + 1] = string.format("%d|%s", item.pid, KE.duel.duelCleanName(item.name))
    end
    MP.TriggerClientEvent(playerID, "ke_duel_players", table.concat(entries, "~"))
end

function ke_onDuelChallenge(playerID, data)
    local targetPid = tonumber(tostring(data or ""):match("^%s*(%d+)%s*$"))
    if not targetPid then
        local msg = T("Не выбран игрок для дуэли.", "No duel target selected.")
        KE.duel.duelStatus(playerID, "error|" .. KE.duel.duelCleanName(msg))
        return
    end
    KE.duel.duelChallenge(playerID, targetPid)
end

function ke_onDuelRespond(playerID, data)
    local fromStr, acc = tostring(data or ""):match("^%s*(%-?%d+)%s*|%s*([01])%s*$")
    if not fromStr or not acc then return end
    KE.duel.duelRespond(playerID, tonumber(fromStr), acc == "1")
end

function ke_onDuelCancel(playerID, data)
    local targetPid = tonumber(tostring(data or ""):match("^%s*(%d+)%s*$"))
    local found = false
    for pid, inv in pairs(KE.duelInvites) do
        if inv.from_pid == playerID and (not targetPid or tonumber(pid) == targetPid) then
            found = true
            KE.duelInvites[pid] = nil
            KE.duel.duelHideInvite(pid)
            local fromName = KE.duel.duelNameOf(playerID, inv.from_name)
            local targetName = KE.duel.duelNameOf(pid, "P2")
            KE.duel.duelStatus(pid, "cancelled|" .. KE.duel.duelCleanName(fromName))
            KE.duel.duelStatus(playerID, "cancelled|" .. KE.duel.duelCleanName(targetName))
            MP.SendChatMessage(pid, T("[Дуэль] ", "[Duel] ") .. fromName .. T(" отменил вызов.", " cancelled the challenge."))
            MP.SendChatMessage(playerID, T("[Дуэль] Вызов отменён.", "[Duel] Challenge cancelled."))
            break
        end
    end
    if not found then KE.duel.duelStatus(playerID, "cancelled") end
end

local function broadcast(msg)
    MP.SendChatMessage(-1, T("[Кунецка] ", "[Kunetska] ") .. msg)
end

-- True while any event owns the track/free roam. Used to reject overlapping
-- launches from stale dashboard/chat requests.
function raceEventBusy()
    return state.phase == "ready" or state.phase == "countdown" or state.phase == "racing"
        or state.phase == "intermission"
        or KE.duelState.active or state.pending_drag ~= nil
        or state.pending_start_race ~= nil or state.pending_random_race ~= nil
end

-- Fresh participant record shared by the race launcher and countdown late
-- joins so both paths produce identical fields.
local function newRaceParticipant(pname, pid)
    local participant = {
        name = pname,
        uid = (pid ~= nil and KE.uid) and (KE.uid.durableForPid(pid) or "") or "",
        finished = false,
        finish_time = nil,
        place = nil,
        resets = 0,
        reset_limit_resets = 0,
        repair_checkpoint_pending_until = 0,
        ghost_until = 0,
        penalty_sec = 0,
        disq = false,
        dnf = false,
        dq_reason = nil,
        dist = nil,
        damage_points = 0,
        time_points = 0,
        repair_points = 0,
        score = 0,
        hits = 0,
        cut_incident_logged = false,
        cut_penalties = 0,
        cut_count = 0,
        cut_since_cp = false,
        cut_finish_charged = 0,
        drag_violations = 0,
        recoveries = 0,
        cp_progress = 0,
        cp_total = 0,
        ring_laps_done = 0,
        ring_lap_started_at = nil,
        ring_last_lap = nil,
        ring_best_lap = nil,
        ability_ready = {},
    }
    if moduleFlags.powerups then
        participant.shield_until = 0
        participant.shield_absorbed = 0
        participant.free_repairs = 0
        participant.damage_mult_until = 0
        participant.damage_mult = 1
        participant.derby_armor_until = 0
        participant.powerup_tokens = {}
    end
    return participant
end

-- ke_prepare payload builder. The field order is the client protocol;
-- never reorder it.
local function racePreparePayload(slotIdx, startInfo, car)
    local carModel = car and car.model or state.car_model
    local carConfig = car and car.config or state.car_config
    local carSeed = car and car.seed or state.car_seed or 0
    local carName = car and car.name or state.car_name
    -- Field 9 (repairFlag) is legacy/reserved: kept for wire compatibility,
    -- clients ignore it; the active repair mode is field 23 (repairMode).
    local repairFlag = state.allow_repair and "1" or "0"
    local bomzhFlag = state.bomzh_filter and "1" or "0"
    local hasStartFlag = startInfo and "1" or "0"
    local sx = startInfo and startInfo.x or 0
    local sy = startInfo and startInfo.y or 0
    local sz = startInfo and startInfo.z or 0
    local dx = startInfo and startInfo.dx or 0
    local dy = startInfo and startInfo.dy or 1
    local puFlag = moduleFlags.powerups
        and (state.powerup_mode or (state.powerups_enabled and "arcade" or "off")) or "off"
    if state.race_format == "drag" then puFlag = "off" end
    local dnfFlag = state.dnf_broken and "1" or "0"
    local cpFlag = state.checkpoints_enabled and "1" or "0"
    if state.race_format == "drag" or state.race_format == "derby" or state.mode == "derby" then
        cpFlag = "0"
    elseif state.race_format == "ring" then
        cpFlag = "1"
    end
    -- Required 23rd field: repair mode code for the client's prepare message.
    local repairMode = state.repair_mode or (state.allow_repair and "allow" or "disq")
    if repairMode ~= "allow" and repairMode ~= "penalty" and repairMode ~= "freeze5"
        and repairMode ~= "checkpoint" and repairMode ~= "disq" then
        repairMode = state.allow_repair and "allow" or "disq"
    end
    -- Required 24th/25th fields: auto-DNF delay and the free mechanical
    -- breakdown repair switch.
    local autoDnfDelay = state.auto_dnf_delay or "10"
    if autoDnfDelay ~= "0" and autoDnfDelay ~= "5" and autoDnfDelay ~= "10"
        and autoDnfDelay ~= "15" and autoDnfDelay ~= "off" then
        autoDnfDelay = "10"
    end
    local freeMechFlag = state.free_mech_repair and "1" or "0"
    -- Required 26th field: total laps for the ring format (2..5, default 3).
    local ringLaps = math.max(2, math.min(5, math.floor(
        tonumber(state.race_ring_laps or state.ring_laps) or 3)))
    return string.format("%s|%s|%d|%s|%.2f|%.2f|%.2f|%.1f|%s|%s|%s|%.2f|%.2f|%.2f|%.3f|%.3f|%d|%s|%s|%s|%s|%s|%s|%s|%s|%d",
        carModel, carConfig, carSeed, carName,
        finiteNum(state.finish.x) or 0, finiteNum(state.finish.y) or 0, finiteNum(state.finish.z) or 0,
        finiteNum(state.finish.radius) or 0, repairFlag,
        state.mode, hasStartFlag, sx, sy, sz, dx, dy, slotIdx, bomzhFlag,
        state.collision_mode or "off", puFlag, dnfFlag, cpFlag, repairMode,
        autoDnfDelay, freeMechFlag, ringLaps)
end
KE.racePreparePayload = racePreparePayload

-- Add a player who joined during the countdown to the grid with the next
-- free slot. Uses the stored grid point so the client can teleport normally.
KE.addCountdownParticipant = function(playerID)
    if state.phase ~= "countdown" or state.participants[playerID] then return false end
    -- The final grid is fixed when the heat ends. Late joins during the final
    -- countdown would start from the finish area and could displace a finalist.
    if state.heat_final and state.heat_final.stage == "final" then
        MP.SendChatMessage(playerID, T("[Кунецка] Финал уже формируется — присоединиться нельзя, ты в свободном руме.", "[Kunetska] The final is being set up — you cannot join, stay in free roam."))
        return false
    end
    -- A race launched for a dashboard selection keeps that roster locked for
    -- the whole countdown: a late join must not sneak onto the grid.
    if state.countdown_selection and not state.countdown_selection[playerID] then
        MP.SendChatMessage(playerID, T("[Кунецка] Заезд идёт по выбранному составу — присоединиться нельзя, ты в свободном руме.", "[Kunetska] This race uses a selected roster — you cannot join, stay in free roam."))
        return false
    end
    local pname = MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
    -- Late joiners without a shared start keep their own car as the start; they
    -- are marked late_join so a route rejection removes only them instead of
    -- cancelling the whole countdown for everyone else.
    local slot = tonumber(state.race_next_slot) or 0
    state.race_next_slot = slot + 1
    state.participants[playerID] = newRaceParticipant(pname, playerID)
    state.participants[playerID].late_join = true
    if state.heat_final and state.heat_final.stage == "heat" then
        local okPos, pos, vel = pcall(KE.integrity.vehicle, playerID)
        if okPos and pos then
            local dx, dy = 0, 1
            local vx, vy = vel and vel.x, vel and vel.y
            if vx and vy and (vx * vx + vy * vy) > 1 then
                local len = math.sqrt(vx * vx + vy * vy)
                dx, dy = vx / len, vy / len
            end
            state.heat_final.starts = state.heat_final.starts or {}
            state.heat_final.starts[playerID] = { x = pos.x, y = pos.y, z = pos.z, dx = dx, dy = dy }
        end
    end
    KE.throttleAt[tostring(playerID) .. "|ke_use_ability"] = nil
    local playerMode = (state.race_car_pick_mode or state.car_pick_mode) == "player"
    local car = nil
    if playerMode then
        local model, name, cfg, seed = KE.carPool.randomFor(state.race_format, state.rally_surface, playerID)
        if model then
            car = { model = model, name = name, config = cfg, seed = seed }
        else
            car = { model = state.car_model, name = state.car_name,
                config = state.car_config, seed = state.car_seed }
        end
        state.car_by_pid = state.car_by_pid or {}
        state.car_by_pid[playerID] = car
    end
    local payload = racePreparePayload(slot, state.start_info, car)
    if not playerMode then
        -- Short spin so the spawn is not delayed far past GO.
        local cdLeft = math.max(1, math.ceil((state.countdown_left or 2) / 2))
        MP.TriggerClientEvent(playerID, "ke_roulette",
            roulettePayload(state.car_model, state.car_config, math.min(4, cdLeft)))
    end
    sendModuleFlags(playerID)
    sendRallySurface(playerID)
    MP.TriggerClientEvent(playerID, "ke_race_format", state.race_format or "sprint")
    sendRaceTrack(playerID)
    sendPrepareCarStats(playerID, payload)
    if KE_TRACK and KE_TRACK.sendPrepareTrack then KE_TRACK.sendPrepareTrack(playerID, state.race_id) end
    MP.TriggerClientEvent(playerID, "ke_prepare", payload)
    state.prepare_payloads[playerID] = payload
    KE.writeStateJson()
    broadcast(string.format(T("%s присоединился к заезду на позднем старте!", "%s joined the race on a late start!"), pname))
    return true
end

local function startRollOnly()
    loadSettings()
    if state.phase == "ready" and (state.car_pick or state.car_vote) and KE.cancelPendingReady then
        KE.cancelPendingReady(T("Выбор машины отменён: рулетка.", "Car pick cancelled: roulette."))
    end
    if state.phase == "ready" or state.phase == "countdown" or state.phase == "racing"
        or state.phase == "intermission" or KE.duelState.active then
        broadcast(T("Сейчас идёт заезд/дуэль — дождитесь окончания.", "A race/duel is running — wait for it to end."))
        return false
    end
    if KE.clearCarSelection then KE.clearCarSelection(true) elseif KE.carPick then KE.carPick.clear(true) end
    state.pending_start_race = nil
    state.pending_random_race = nil
    state.pending_drag = nil
    state.route_retry = nil
    local players = MP.GetPlayers()
    if not players or next(players) == nil then
        print("[KunetskaEvents] No players online for roll.")
        return false
    end
    local model, name, cfg, seed = pickRandomCar()
    if not model then
        broadcast(T("Пул пуст: все машины отсеяны фильтром классов/мощности.", "Car pool is empty: every car was filtered out by class/power."))
        return false
    end
    state.phase = "idle"
    state.mode = "roll"
    state.car_model = model
    state.car_name = name
    state.car_config = cfg
    state.car_seed = seed
    state.participants = {}
    if moduleFlags.powerups then state.taken_powerups = {} end
    state.prepare_payloads = {}
    state.finish_order = {}
    state.pending_start_race = nil
    state.pending_random_race = nil
    state.pending_drag = nil
    state.race_selection = nil
    state.countdown_selection = nil
    state.rally_retry = nil
    state.route_retry = nil
    state.race_log_deferred = false
    state.start_info = nil
    state.race_next_slot = 0
    clearFinishDeadline()
    local bomzhFlag = state.bomzh_filter and "1" or "0"
    local puFlag = moduleFlags.powerups
        and (state.powerup_mode or (state.powerups_enabled and "arcade" or "off")) or "off"
    local dnfFlag = state.dnf_broken and "1" or "0"
    local cpFlag = state.checkpoints_enabled and "1" or "0"
    local repairMode = state.repair_mode or (state.allow_repair and "allow" or "disq")
    if repairMode ~= "allow" and repairMode ~= "penalty" and repairMode ~= "freeze5"
        and repairMode ~= "checkpoint" and repairMode ~= "disq" then
        repairMode = state.allow_repair and "allow" or "disq"
    end
    local autoDnfDelay = state.auto_dnf_delay or "10"
    if autoDnfDelay ~= "0" and autoDnfDelay ~= "5" and autoDnfDelay ~= "10"
        and autoDnfDelay ~= "15" and autoDnfDelay ~= "off" then
        autoDnfDelay = "10"
    end
    local freeMechFlag = state.free_mech_repair and "1" or "0"
    local ringLaps = math.max(2, math.min(5, math.floor(tonumber(state.ring_laps) or 3)))
    local payload = string.format("%s|%s|%d|%s|0|0|0|0|1|roll|0|0|0|0|0|1|0|%s|off|%s|%s|%s|%s|%s|%s|%d",
        model, cfg, seed, name, bomzhFlag, puFlag, dnfFlag, cpFlag,
        repairMode, autoDnfDelay, freeMechFlag, ringLaps)
    -- Language first: ke_prepare can immediately surface HUD text, and the
    -- client should already have the right locale when it does.
    KE.trackVote.hide()
    sendLanguage(-1)
    sendRaceTrack(-1)
    sendPrepareCarStats(-1, payload)
    MP.TriggerClientEvent(-1, "ke_prepare", payload)
    broadcast(T("Рулетка крутанулась! Всем выпало ведро: ", "Roulette spun! Everyone gets the same car: ") .. name .. (cfg ~= "__random__" and (" (" .. cfg .. ")") or ""))
    loadSettings()
    KE.io.writeTelemetryStatsJson()
    KE.writeStateJson()
    return true
end

KE.clearReadyCheck = function(hide, cancelled, keepPending)
    local raceId = state.race_id or ""
    if hide then
        local payload = cancelled and (raceId .. "|-1|0|0|0") or (raceId .. "|0|0|0|0")
        MP.TriggerClientEvent(-1, "ke_ready_check", payload)
    end
    state.ready_votes = {}
    state.ready_count = 0
    state.ready_total = 0
    state.ready_deadline = 0
    state.ready_required = 0
    if not keepPending then state.pending_ready_start = nil end
end

KE.cancelPendingReady = function(reason)
    if KE.clearCarSelection then KE.clearCarSelection(true) elseif KE.carPick then KE.carPick.clear(true) end
    if state.phase ~= "ready" then
        KE.clearReadyCheck(true, false)
        return
    end
    KE.clearReadyCheck(true, true)
    state.phase = "idle"
    state.heat_final = nil
    state.rally_retry = nil
    state.route_retry = nil
    state.race_log_deferred = false
    state.participants = {}
    state.prepare_payloads = {}
    state.race_next_slot = 0
    state.countdown_selection = nil
    state.car_by_pid = {}
    if type(reason) == "string" and reason ~= "" then broadcast(reason) end
    KE.writeStateJson()
end

-- ================= PLAYER CAR PICKER =================
-- Contract:
--   S->C ke_car_pick: show|2|<seq>|<seconds>|<acting>|<turnName>|<baseHp>|<windowPct>|<items> | hide
--                     item = model|name|config|hp|weight|drive|trans|top|accel|torque|induction|preview
--   C->S ke_send_car: <seq>|<model>
-- The picker runs in phase "ready" after ready-check (or immediately when it
-- is off) and before startPendingReadyRace. Cards (model + fixed config/seed)
-- are prepared once at open. Players choose in a shuffled turn order, 30 s per
-- turn; the first picked hp fixes a +/-15% hp window for the rest. A timeout
-- grants a random card from the current list and moves to the next turn.
KE.carPick = {}

KE.carPick.resolvePid = function(playerID)
    if state.participants[playerID] then return playerID end
    local n = tonumber(playerID)
    if n and state.participants[n] then return n end
    return n or playerID
end

KE.carPick.clear = function(hide, keepCars)
    local cp = state.car_pick
    if cp then
        if hide then
            for pid in pairs(cp.asked or {}) do
                MP.TriggerClientEvent(pid, "ke_car_pick", "hide")
            end
        end
        state.car_pick = nil
    end
    if not keepCars then state.car_by_pid = {} end
end

KE.carPick.carFromOption = function(opt)
    if not opt then return nil end
    return { model = opt.model, name = opt.name, config = opt.config, seed = opt.seed }
end

KE.carPick.formatBaseHp = function(value)
    local n = tonumber(value)
    if not n or n <= 0 then return "0" end
    if n == math.floor(n) then
        return string.format("%d", math.floor(n))
    end
    return string.format("%.1f", n)
end

KE.carPick.secondsLeft = function(cp)
    local left = tonumber(cp and cp.deadline or 0) or 0
    local n = math.ceil(left - os.time())
    if n < 1 then n = 1 end
    return math.floor(n)
end

KE.carPick.itemsCsv = function(cp)
    local items = {}
    for _, opt in ipairs(cp.current or cp.options or {}) do
        items[#items + 1] = opt.wireItem or KE.carPool.buildWireItem(opt)
    end
    return table.concat(items, "~")
end

KE.carPick.turnNameOf = function(cp)
    local current = cp and cp.order and cp.order[1]
    if current == nil then return "" end
    local key = tostring(current)
    if cp.turnNameKey == key and cp.turnName ~= nil then return cp.turnName end
    local p = state.participants[current]
    local raw = (p and p.name) or (MP.GetPlayerName and MP.GetPlayerName(current)) or ""
    local name = KE.carPool.sanitizeText(raw, 80)
    cp.turnNameKey = key
    cp.turnName = name
    return name
end

KE.carPick.payload = function(cp, pid, itemsCsv, turnName)
    local current = cp.order and cp.order[1]
    local acting = (current ~= nil and pid ~= nil
        and tostring(current) == tostring(pid)) and "1" or "0"
    if turnName == nil then turnName = KE.carPick.turnNameOf(cp) end
    if itemsCsv == nil then itemsCsv = KE.carPick.itemsCsv(cp) end
    return string.format("show|2|%d|%d|%s|%s|%s|%s|%s",
        tonumber(cp.seq) or 0, KE.carPick.secondsLeft(cp), acting, turnName,
        KE.carPick.formatBaseHp(cp.baseHp),
        tostring(KE.const.CAR_PICK_WINDOW_PCT or 15),
        itemsCsv)
end

KE.carPick.sendShow = function(cp)
    if not cp then return end
    local itemsCsv = KE.carPick.itemsCsv(cp)
    local turnName = KE.carPick.turnNameOf(cp)
    for _, pid in ipairs(cp.order or {}) do
        if state.participants[pid] then
            MP.TriggerClientEvent(pid, "ke_car_pick",
                KE.carPick.payload(cp, pid, itemsCsv, turnName))
        end
    end
end

KE.carPick.removeFromOrder = function(cp, pid)
    local out = {}
    local target = tostring(pid)
    for _, q in ipairs(cp.order or {}) do
        if tostring(q) ~= target then out[#out + 1] = q end
    end
    cp.order = out
end

KE.carPick.applyFirstChoice = function(cp, opt)
    if not cp or cp.pickedFirst then return end
    cp.pickedFirst = true
    local hp = tonumber(opt and opt.hp)
    if hp and hp > 0 then
        cp.baseHp = hp
        local pct = tonumber(KE.const.CAR_PICK_WINDOW_PCT) or 15
        local low = hp * (100 - pct) / 100
        local high = hp * (100 + pct) / 100
        local filtered, included = {}, false
        for _, item in ipairs(cp.options or {}) do
            local ihp = tonumber(item.hp)
            if ihp and ihp > 0 and ihp >= low and ihp <= high then
                filtered[#filtered + 1] = item
                if item == opt then included = true end
            end
        end
        if not included and opt then filtered[#filtered + 1] = opt end
        cp.current = filtered
    else
        cp.baseHp = 0
    end
end

KE.carPick.grantRemaining = function(cp, opt)
    local car = KE.carPick.carFromOption(opt)
    if not car then return end
    for _, pid in ipairs(cp.order or {}) do
        if state.participants[pid] and not cp.chosen[pid] then
            cp.chosen[pid] = KE.carPick.carFromOption(opt)
        end
    end
    cp.order = {}
end

KE.carPick.randomOption = function(cp)
    local list = (cp and cp.current and #cp.current > 0) and cp.current
        or ((cp and cp.options) or {})
    if #list == 0 then return nil end
    KE.rt.carPickNonce = (KE.rt.carPickNonce or 0) + 1
    math.randomseed(os.time() + (KE.rt.tickCounter or 0) * 31
        + KE.rt.carPickNonce * 211)
    return list[math.random(1, #list)]
end

KE.carPick.advanceTurn = function(cp)
    local clean = {}
    for _, pid in ipairs(cp.order or {}) do
        if state.participants[pid] and not cp.chosen[pid] and cp.asked[pid] then
            clean[#clean + 1] = pid
        end
    end
    cp.order = clean
    if #clean == 0 then
        if next(state.participants or {}) == nil then
            KE.cancelPendingReady(T("Заезд отменён: все участники вышли во время выбора машины.",
                "Race cancelled: all participants left during the car pick."))
        else
            KE.carPick.finish(false)
        end
        return
    end
    cp.deadline = os.time() + (tonumber(cp.turnSeconds) or KE.const.CAR_PICK_TURN_SECONDS or 30)
    KE.carPick.sendShow(cp)
    KE.writeStateJson()
end

KE.carPick.start = function(pending)
    if not pending then return false end
    local options = KE.carPool.pickOptions(state.race_format, state.rally_surface,
        KE.const.CAR_PICK_MAX_CHOICES or 40)
    if #options <= 0 then return false end
    if #options == 1 then
        -- Single fixed card: grant it to everyone immediately, no picker.
        for pid in pairs(state.participants) do
            state.car_by_pid[pid] = KE.carPick.carFromOption(options[1])
        end
        return false
    end
    local seq = KE_TRACK.nextPickSeq()
    local pids = {}
    for pid in pairs(state.participants) do pids[#pids + 1] = pid end
    KE.rt.carPickNonce = (KE.rt.carPickNonce or 0) + 1
    math.randomseed(os.time() + (KE.rt.tickCounter or 0) * 31
        + KE.rt.carPickNonce * 101)
    for i = #pids, 2, -1 do
        local j = math.random(1, i)
        pids[i], pids[j] = pids[j], pids[i]
    end
    local asked = {}
    for _, pid in ipairs(pids) do asked[pid] = true end
    local seconds = tonumber(KE.const.CAR_PICK_TURN_SECONDS)
        or tonumber(KE.const.CAR_PICK_SECONDS) or 30
    local cp = {
        seq = seq,
        deadline = os.time() + seconds,
        turnSeconds = seconds,
        asked = asked,
        chosen = {},
        order = pids,
        options = options,
        current = options,
        baseHp = 0,
        pickedFirst = false,
        pending = pending,
    }
    state.car_pick = cp
    -- Hide the ready-check HUD but keep pending_ready_start for finalization.
    KE.clearReadyCheck(true, false, true)
    state.phase = "ready"
    KE.carPick.sendShow(cp)
    broadcast(string.format(T("Выбор машины: у каждого %d сек, игроки выбирают по очереди!",
        "Pick your car: %d sec per player, players choose in turn!"), seconds))
    KE.writeStateJson()
    return true
end

KE.carPick.finish = function(timedOut)
    local cp = state.car_pick
    if not cp then return false end
    local pending = cp.pending or state.pending_ready_start
    if not pending then
        if KE.clearCarSelection then KE.clearCarSelection(true) else KE.carPick.clear(true) end
        return false
    end
    local active = {}
    for pid in pairs(state.participants or {}) do active[#active + 1] = pid end
    if #active == 0 then
        KE.cancelPendingReady(T("Заезд отменён: не осталось участников выбора машины.",
            "Race cancelled: no players left in the car pick."))
        return false
    end
    for pid in pairs(cp.asked or {}) do
        if state.participants[pid] then
            MP.TriggerClientEvent(pid, "ke_car_pick", "hide")
        end
    end
    local keep = {}
    for _, pid in ipairs(active) do
        keep[pid] = true
        local car = cp.chosen[pid]
        if not car then
            local opt = KE.carPick.randomOption(cp)
            if opt then
                car = KE.carPick.carFromOption(opt)
            else
                local model, name, cfg, seed = KE.carPool.randomFor(state.race_format,
                    state.rally_surface, pid)
                if model then
                    car = { model = model, name = name, config = cfg, seed = seed }
                else
                    car = { model = state.car_model, name = state.car_name,
                        config = state.car_config, seed = state.car_seed }
                end
            end
        end
        state.car_by_pid[pid] = car
    end
    for pid in pairs(state.car_by_pid or {}) do
        if not keep[pid] then state.car_by_pid[pid] = nil end
    end
    state.car_pick = nil
    if timedOut then
        broadcast(T("Время выбора машины истекло: невыбравшие получили случайную тачку.",
            "Car pick timed out: random cars granted to those who did not choose."))
    end
    state.pending_ready_start = pending
    return KE.startPendingReadyRace()
end

KE.carPick.commitPick = function(cp, pid, opt)
    cp.chosen[pid] = KE.carPick.carFromOption(opt)
    cp.asked[pid] = nil
    MP.TriggerClientEvent(pid, "ke_car_pick", "hide")
    KE.carPick.removeFromOrder(cp, pid)
    KE.carPick.applyFirstChoice(cp, opt)
    if cp.pickedFirst and (tonumber(cp.baseHp) or 0) > 0
        and #(cp.current or {}) == 1 then
        if #(cp.order or {}) > 0 then
            KE.carPick.grantRemaining(cp, cp.current[1])
        end
        KE.carPick.finish(false)
        return true
    end
    if #(cp.order or {}) == 0 then
        KE.carPick.finish(false)
        return true
    end
    KE.carPick.advanceTurn(cp)
    return false
end

KE.carPick.tick = function()
    local cp = state.car_pick
    if not cp then return end
    if next(state.participants or {}) == nil then
        KE.cancelPendingReady(T("Заезд отменён: все участники вышли во время выбора машины.",
            "Race cancelled: all participants left during the car pick."))
        return
    end
    local currentPid = cp.order and cp.order[1]
    if not currentPid or not state.participants[currentPid]
        or cp.chosen[currentPid] or not cp.asked[currentPid] then
        KE.carPick.advanceTurn(cp)
        return
    end
    if os.time() >= (cp.deadline or 0) then
        local opt = KE.carPick.randomOption(cp)
        if not opt then
            KE.carPick.finish(true)
            return
        end
        local p = state.participants[currentPid]
        local nm = (p and p.name)
            or (MP.GetPlayerName and MP.GetPlayerName(currentPid))
            or tostring(currentPid)
        local seconds = tonumber(cp.turnSeconds) or 30
        broadcast(string.format(T("Игрок %s не выбрал машину за %d сек — выдана случайная из списка.",
            "Player %s did not pick a car in %d sec — granted a random one from the list."),
            tostring(nm), math.floor(seconds)))
        KE.carPick.commitPick(cp, currentPid, opt)
    end
end

KE.carPick.onDisconnect = function(playerID)
    local cp = state.car_pick
    if not cp then return end
    local pid = KE.carPick.resolvePid(playerID)
    local wasCurrent = (cp.order and cp.order[1] ~= nil
        and (tostring(cp.order[1]) == tostring(pid)
            or tostring(cp.order[1]) == tostring(playerID)))
    cp.asked[pid] = nil
    cp.asked[playerID] = nil
    cp.chosen[pid] = nil
    cp.chosen[playerID] = nil
    if state.car_by_pid then
        state.car_by_pid[pid] = nil
        state.car_by_pid[playerID] = nil
    end
    KE.carPick.removeFromOrder(cp, pid)
    if tostring(playerID) ~= tostring(pid) then
        KE.carPick.removeFromOrder(cp, playerID)
    end
    local clean = {}
    for _, q in ipairs(cp.order or {}) do
        if state.participants[q] and not cp.chosen[q] then
            clean[#clean + 1] = q
        end
    end
    cp.order = clean
    if next(state.participants or {}) == nil then
        KE.cancelPendingReady(T("Заезд отменён: все участники вышли во время выбора машины.",
            "Race cancelled: all participants left during the car pick."))
        return
    end
    if #clean == 0 then
        KE.carPick.finish(false)
        return
    end
    if wasCurrent then
        cp.deadline = os.time()
            + (tonumber(cp.turnSeconds) or KE.const.CAR_PICK_TURN_SECONDS or 30)
    end
    KE.carPick.sendShow(cp)
    KE.writeStateJson()
end

KE.carPick.updateParticipantCar = function(playerID, model, name, cfg, seed)
    local pid = tonumber(playerID) or playerID
    state.car_by_pid = state.car_by_pid or {}
    state.car_by_pid[pid] = { model = model, name = name, config = cfg, seed = seed }
    local payload = state.prepare_payloads and (state.prepare_payloads[pid]
        or state.prepare_payloads[playerID])
    if type(payload) == "string" and payload ~= "" then
        local parts = {}
        for token in (payload .. "|"):gmatch("([^|]*)|") do
            parts[#parts + 1] = token
        end
        if #parts >= 4 then
            parts[1], parts[3], parts[4] = tostring(model), tostring(seed or 0), tostring(name)
            parts[2] = tostring(cfg or "__random__")
            local rebuilt = table.concat(parts, "|")
            state.prepare_payloads[pid] = rebuilt
            state.prepare_payloads[playerID] = rebuilt
        end
    end
end

KE.carModelOf = function(playerID)
    local pid = tonumber(playerID) or playerID
    local car = state.car_by_pid and (state.car_by_pid[playerID] or state.car_by_pid[pid])
    if car and car.model and car.model ~= "" then return car.model end
    return state.car_model
end

KE.proceedAfterReady = function()
    local pending = state.pending_ready_start
    if not pending or state.phase ~= "ready" then return false end
    if state.car_pick or state.car_vote then return true end
    local pickMode = pending.carPickMode or state.race_car_pick_mode or state.car_pick_mode
    if pickMode == "player" and not pending.noCarPick then
        if KE.carPick.start(pending) then return true end
    elseif pickMode == "vote" and not pending.noCarPick then
        if KE.carVote.start(pending) then return true end
    end
    return KE.startPendingReadyRace()
end

KE.carPick.acceptChoice = function(playerID, data)
    local cp = state.car_pick
    if not cp then return false end
    local pid = KE.carPick.resolvePid(playerID)
    if not cp.asked[pid] or not state.participants[pid] then return false end
    if cp.chosen[pid] then return false end
    local currentPid = cp.order and cp.order[1]
    if currentPid == nil or tostring(currentPid) ~= tostring(pid) then return false end
    local text = tostring(data or "")
    local seqRaw, modelRaw = text:match("^%s*(%d+)%s*|([^|]*)$")
    if not seqRaw or not modelRaw then return false end
    if tonumber(seqRaw) ~= tonumber(cp.seq) then return false end
    local wanted = modelRaw:gsub("^%s+", ""):gsub("%s+$", "")
    local pick = nil
    for _, item in ipairs(cp.current or {}) do
        if item.wireModel == wanted or item.model == wanted then
            pick = item
            break
        end
    end
    if not pick then return false end
    KE.carPick.commitPick(cp, pid, pick)
    return true
end

function ke_onSendCar(playerID, data)
    return KE.carPick.acceptChoice(playerID, data)
end

-- ================= CAR VOTE (car_pick_mode=vote) =================
-- Contract:
--   S->C ke_car_vote: show|1|<seq>|<round>|<maxRounds>|<seconds>|<blind>|
--                     <voted>|<total>|<myVote>|<counts>|<items> | hide
--                     item = model|name|config|hp|weight|drive|trans|top|accel|torque|induction|preview
--   C->S ke_vote_car: <seq>|<model>
-- All participants get the same random sample of K = max(3, min(9, N+1))
-- fixed cards and vote simultaneously. A unique leader after everyone voted
-- finishes early; ties wait for the deadline and may get one 15 s run-off
-- among the leaders (when at least 3 votes were cast). The winner uses the
-- shared random car path (roulette, shared 26-field ke_prepare).
KE.carVote = {}

KE.carVote.resolvePid = function(playerID)
    return KE.carPick.resolvePid(playerID)
end

KE.carVote.hideAll = function()
    for pid in pairs(state.participants or {}) do
        MP.TriggerClientEvent(pid, "ke_car_vote", "hide")
    end
end

KE.carVote.clear = function(hide)
    if not state.car_vote then return end
    if hide then KE.carVote.hideAll() end
    state.car_vote = nil
end

KE.carVote.secondsLeft = function(cv)
    local left = tonumber(cv and cv.deadline or 0) or 0
    local n = math.ceil(left - os.time())
    if n < 1 then n = 1 end
    return math.floor(n)
end

KE.carVote.tally = function(cv)
    local counts = {}
    local voted = 0
    local total = 0
    for pid in pairs(state.participants or {}) do
        total = total + 1
        if cv.votes[pid] ~= nil then voted = voted + 1 end
    end
    local top = 0
    local leaders = {}
    for i, item in ipairs(cv.current or {}) do
        local c = 0
        for pid in pairs(state.participants or {}) do
            if cv.votes[pid] == item.wireModel then c = c + 1 end
        end
        counts[i] = c
        if c > top then top = c end
    end
    if top > 0 then
        for i, item in ipairs(cv.current or {}) do
            if counts[i] == top then leaders[#leaders + 1] = item end
        end
    end
    cv.total = total
    cv.leaders = leaders
    return counts, leaders, top, voted, total
end

KE.carVote.itemsCsv = function(cv)
    local items = {}
    for _, opt in ipairs(cv.current or {}) do
        items[#items + 1] = opt.wireItem or KE.carPool.buildWireItem(opt)
    end
    return table.concat(items, "~")
end

KE.carVote.countsCsv = function(cv, counts)
    local countParts = {}
    if counts then
        for i = 1, #(cv.current or {}) do
            local c = counts[i] or 0
            if c > 0 then countParts[#countParts + 1] = tostring(i) .. "=" .. tostring(c) end
        end
    end
    return #countParts > 0 and table.concat(countParts, ",") or "-"
end

KE.carVote.votedCount = function(cv)
    local voted = 0
    for p in pairs(state.participants or {}) do
        if cv.votes[p] ~= nil then voted = voted + 1 end
    end
    return voted
end

KE.carVote.payload = function(cv, pid, counts, itemsCsv, countsCsv, voted)
    if itemsCsv == nil then itemsCsv = KE.carVote.itemsCsv(cv) end
    if countsCsv == nil then countsCsv = KE.carVote.countsCsv(cv, counts) end
    if voted == nil then
        if counts then
            voted = 0
            for i = 1, #(cv.current or {}) do
                voted = voted + (tonumber(counts[i]) or 0)
            end
        else
            voted = KE.carVote.votedCount(cv)
        end
    end
    local myVote = cv.votes[pid]
    if myVote == nil or myVote == "" then myVote = "-" end
    return string.format("show|1|%d|%d|%d|%d|%d|%d|%d|%s|%s|%s",
        tonumber(cv.seq) or 0,
        tonumber(cv.round) or 1,
        tonumber(cv.maxRounds) or KE.const.CAR_VOTE_MAX_ROUNDS or 2,
        KE.carVote.secondsLeft(cv),
        0,
        voted,
        tonumber(cv.total) or 0,
        tostring(myVote),
        countsCsv,
        itemsCsv)
end

KE.carVote.sendShow = function(cv, counts, voted)
    if not cv then return end
    if counts == nil then
        local counted, countedLeaders, countedTop, countedVoted = KE.carVote.tally(cv)
        counts = counted
        voted = countedVoted
    end
    if voted == nil then voted = KE.carVote.votedCount(cv) end
    local itemsCsv = KE.carVote.itemsCsv(cv)
    local countsCsv = KE.carVote.countsCsv(cv, counts)
    for pid in pairs(state.participants or {}) do
        MP.TriggerClientEvent(pid, "ke_car_vote",
            KE.carVote.payload(cv, pid, counts, itemsCsv, countsCsv, voted))
    end
end

KE.carVote.randomOption = function(list)
    if not list or #list == 0 then return nil end
    KE.rt.carVoteNonce = (KE.rt.carVoteNonce or 0) + 1
    math.randomseed(os.time() + (KE.rt.tickCounter or 0) * 31
        + KE.rt.carVoteNonce * 211)
    return list[math.random(1, #list)]
end

KE.carVote.openRound = function(cv, options, round, seconds)
    if not cv or not options or #options == 0 then return false end
    cv.round = round
    cv.current = options
    cv.votes = {}
    cv.leaders = nil
    cv.tiebreak = KE.const.CAR_VOTE_TIEBREAK or "rerun"
    cv.seq = KE_TRACK.nextPickSeq()
    cv.voteSeconds = seconds
    cv.deadline = os.time() + seconds
    KE.carVote.sendShow(cv)
    broadcast(string.format(T("Голосование за машину: перегон, %d вариантов, %d сек!",
        "Car vote: run-off, %d options, %d sec!"), #options, seconds))
    KE.writeStateJson()
    return true
end

KE.carVote.award = function(cv, opt)
    if not cv or not opt then return false end
    local pending = cv.pending or state.pending_ready_start
    state.car_model = opt.model
    state.car_name = opt.name
    state.car_config = opt.config
    state.car_seed = opt.seed
    KE.carVote.hideAll()
    state.car_vote = nil
    broadcast(string.format(T("Голосование за машину завершено: всем выдана %s!",
        "Car vote finished: everyone gets %s!"), opt.name or opt.model))
    if not pending then return false end
    state.pending_ready_start = pending
    return KE.startPendingReadyRace()
end

KE.carVote.resolveRound = function(cv)
    if not cv or state.car_vote ~= cv then return end
    local _, leaders, top, voted, total = KE.carVote.tally(cv)
    if total == 0 then
        KE.cancelPendingReady(T("Заезд отменён: все участники вышли во время голосования за машину.",
            "Race cancelled: all participants left during the car vote."))
        return
    end
    if top == 0 then
        KE.carVote.award(cv, KE.carVote.randomOption(cv.current))
        return
    end
    if #leaders == 1 then
        KE.carVote.award(cv, leaders[1])
        return
    end
    local canRerun = cv.round == 1 and voted >= 3
        and (tonumber(cv.maxRounds) or KE.const.CAR_VOTE_MAX_ROUNDS or 2) > 1
        and tostring(cv.tiebreak or KE.const.CAR_VOTE_TIEBREAK) == "rerun"
    if canRerun then
        KE.carVote.openRound(cv, leaders, 2, KE.const.CAR_VOTE_RERUN_SECONDS or 15)
        return
    end
    KE.carVote.award(cv, KE.carVote.randomOption(leaders))
end

KE.carVote.start = function(pending)
    if not pending then return false end
    local pids = {}
    for pid in pairs(state.participants or {}) do pids[#pids + 1] = pid end
    local n = #pids
    if n == 0 then
        KE.cancelPendingReady(T("Заезд отменён: нет участников голосования за машину.",
            "Race cancelled: no participants for the car vote."))
        return false
    end
    local k = math.max(3, math.min(KE.const.CAR_VOTE_MAX_CHOICES or 9, n + 1))
    local choices = KE.carPool.randomChoices(state.race_format, state.rally_surface, k)
    local options = KE.carPool.optionsForChoices(choices, state.race_format, state.rally_surface)
    if #options <= 0 then return false end
    if #options == 1 then
        -- Single fixed card: grant it to everyone immediately, no vote.
        local opt = options[1]
        state.car_model = opt.model
        state.car_name = opt.name
        state.car_config = opt.config
        state.car_seed = opt.seed
        return false
    end
    local seconds = tonumber(KE.const.CAR_VOTE_SECONDS) or 20
    local cv = {
        seq = KE_TRACK.nextPickSeq(),
        round = 1,
        maxRounds = tonumber(KE.const.CAR_VOTE_MAX_ROUNDS) or 2,
        deadline = os.time() + seconds,
        voteSeconds = seconds,
        votes = {},
        options = options,
        current = options,
        leaders = nil,
        tiebreak = KE.const.CAR_VOTE_TIEBREAK or "rerun",
        total = n,
        pending = pending,
    }
    state.car_vote = cv
    state.phase = "ready"
    -- Hide the ready-check HUD but keep pending_ready_start for finalization.
    KE.clearReadyCheck(true, false, true)
    KE.carVote.sendShow(cv)
    broadcast(string.format(T("Голосование за машину: %d вариантов, %d сек. Голос можно менять до конца таймера!",
        "Car vote: %d options, %d sec. You can change your vote until the timer ends!"), #options, seconds))
    KE.writeStateJson()
    return true
end

KE.carVote.acceptVote = function(playerID, data)
    local cv = state.car_vote
    if not cv or state.phase ~= "ready" then return false end
    if os.time() >= (cv.deadline or 0) then return false end
    local pid = KE.carVote.resolvePid(playerID)
    if not state.participants[pid] then return false end
    local text = tostring(data or "")
    local seqRaw, modelRaw = text:match("^%s*(%d+)%s*|([^|]*)$")
    if not seqRaw or not modelRaw then return false end
    if tonumber(seqRaw) ~= tonumber(cv.seq) then return false end
    local wanted = modelRaw:gsub("^%s+", ""):gsub("%s+$", "")
    local pick = nil
    for _, item in ipairs(cv.current or {}) do
        if item.wireModel == wanted or item.model == wanted then
            pick = item
            break
        end
    end
    if not pick then return false end
    if cv.votes[pid] == pick.wireModel then return false end
    cv.votes[pid] = pick.wireModel
    local counts, leaders, top, voted, total = KE.carVote.tally(cv)
    KE.carVote.sendShow(cv, counts, voted)
    if total > 0 and voted == total and top > 0 and #leaders == 1 then
        KE.carVote.award(cv, leaders[1])
        return true
    end
    KE.writeStateJson()
    return true
end

KE.carVote.tick = function()
    local cv = state.car_vote
    if not cv then return end
    if next(state.participants or {}) == nil then
        KE.cancelPendingReady(T("Заезд отменён: все участники вышли во время голосования за машину.",
            "Race cancelled: all participants left during the car vote."))
        return
    end
    if os.time() < (cv.deadline or 0) then return end
    KE.carVote.resolveRound(cv)
end

KE.carVote.onDisconnect = function(playerID)
    local cv = state.car_vote
    if not cv then return end
    local pid = KE.carVote.resolvePid(playerID)
    cv.votes[pid] = nil
    cv.votes[playerID] = nil
    local counts, leaders, top, voted, total = KE.carVote.tally(cv)
    if total == 0 then
        KE.cancelPendingReady(T("Заезд отменён: все участники вышли во время голосования за машину.",
            "Race cancelled: all participants left during the car vote."))
        return
    end
    if voted == total and top > 0 and #leaders == 1 then
        KE.carVote.award(cv, leaders[1])
        return
    end
    KE.carVote.sendShow(cv, counts, voted)
    KE.writeStateJson()
end

function ke_onVoteCar(playerID, data)
    return KE.carVote.acceptVote(playerID, data)
end

-- Unified dispatcher for the two car-selection overlays (player picker and
-- car vote): every lifecycle point that hides/clears a picker must hide/clear
-- the vote too.
KE.clearCarSelection = function(hide, keepCars)
    if KE.carVote then KE.carVote.clear(hide) end
    if KE.carPick then KE.carPick.clear(hide, keepCars) end
end

local function recountReady()
    local count, total = 0, 0
    for pid in pairs(state.participants) do
        total = total + 1
        if state.ready_votes[pid] == true then count = count + 1 end
    end
    state.ready_count, state.ready_total = count, total
    state.ready_required = total
    return count, total
end

local function broadcastReadyCheck()
    local payload = string.format("%s|%d|%d|%d|%d", tostring(state.race_id or ""),
        tonumber(state.ready_deadline) or 0, tonumber(state.ready_count) or 0,
        tonumber(state.ready_total) or 0, tonumber(state.ready_required) or 0)
    for pid in pairs(state.participants) do
        MP.TriggerClientEvent(pid, "ke_ready_check", payload)
    end
end

local function heatFinalParticipantCount()
    local count = 0
    for _ in pairs(state.participants) do count = count + 1 end
    return count
end

local function heatFinalPlannedSize(count)
    return math.min(KE.const.HEAT_FINAL_MAX_FIELD, math.max(2, math.ceil(count / 2)))
end

-- Freeze every starter's pre-grid position. It is only a fallback: when the
-- heat used a shared random start the final reuses it. Without this, a final
-- started after the heat would begin at the finish line when random starts
-- are off.
local function captureHeatFinalStarts()
    if not state.heat_final then return end
    local starts = {}
    for pid in pairs(state.participants) do
        local ok, pos, vel = pcall(KE.integrity.vehicle, pid)
        if ok and pos then
            local dx, dy = 0, 1
            local vx = vel and vel.x
            local vy = vel and vel.y
            if vx and vy and (vx * vx + vy * vy) > 1 then
                local length = math.sqrt(vx * vx + vy * vy)
                dx, dy = vx / length, vy / length
            end
            starts[pid] = { x = pos.x, y = pos.y, z = pos.z, dx = dx, dy = dy }
        end
    end
    state.heat_final.starts = starts
end

-- Called once the grid is final (after an optional ready-check). Two players
-- are a single race, not a heat plus a final with one starter.
local function prepareHeatFinalStage()
    local hf = state.heat_final
    if not hf or hf.stage == "final" then return end
    local count = heatFinalParticipantCount()
    if count < KE.const.HEAT_FINAL_MIN_PARTICIPANTS then
        hf.stage = "single"
        hf.final_size = nil
        hf.qualifiers = nil
        hf.qualifier_set = nil
        broadcast(T("ХИТ+ФИНАЛ: участников меньше трёх — едем один заезд без финала.", "HEAT+FINAL: fewer than three drivers — one race, no final."))
        return
    end
    hf.stage = "heat"
    hf.final_size = heatFinalPlannedSize(count)
    hf.qualifiers = nil
    hf.qualifier_set = nil
    broadcast(string.format(
        T("ХИТ+ФИНАЛ: отборочный заезд, затем финал для лучших %d из %d. Выбывшие остаются в свободном руме.", "HEAT+FINAL: a qualifying race, then a final for the best %d of %d. The rest stay in free roam."),
        hf.final_size, count))
end

KE.startPendingReadyRace = function()
    local pending = state.pending_ready_start
    if not pending or state.phase ~= "ready" then return false end
    KE.clearReadyCheck(true, false)
    state.phase = "countdown"
    state.countdown_left = pending.cdSec * 2
    state.countdown_announced = {}
    local slotIdx = 0
    local players = MP.GetPlayers() or {}
    local playerMode = (pending.carPickMode or state.race_car_pick_mode
        or state.car_pick_mode) == "player"
    state.car_by_pid = state.car_by_pid or {}
    for pid in pairs(state.participants) do
        local startForPid = pending.startByPid and pending.startByPid[pid] or pending.startInfo
        local car = nil
        if playerMode then
            car = state.car_by_pid[pid]
            if not car then
                local model, name, cfg, seed = KE.carPool.randomFor(state.race_format, state.rally_surface, pid)
                if model then
                    car = { model = model, name = name, config = cfg, seed = seed }
                else
                    car = { model = state.car_model, name = state.car_name,
                        config = state.car_config, seed = state.car_seed }
                end
            end
            state.car_by_pid[pid] = car
        end
        local payload = racePreparePayload(slotIdx, startForPid, car)
        if not playerMode then
            MP.TriggerClientEvent(pid, "ke_roulette",
                roulettePayload(state.car_model, state.car_config, pending.cdSec))
        end
        sendLanguage(pid)
        MP.TriggerClientEvent(pid, "ke_race_format", state.race_format or "sprint")
        sendRaceTrack(pid)
        sendPrepareCarStats(pid, payload)
        if KE_TRACK and KE_TRACK.sendPrepareTrack then KE_TRACK.sendPrepareTrack(pid, state.race_id) end
        MP.TriggerClientEvent(pid, "ke_prepare", payload)
        state.prepare_payloads[pid] = payload
        slotIdx = slotIdx + 1
    end
    state.race_next_slot = slotIdx
    prepareHeatFinalStage()
    if state.race_format == "rally" then
        -- Rally stage validation happens in ke_prepare; log race_start only at
        -- GO so an aborted countdown leaves no history records.
        state.race_log_deferred = true
    else
        state.race_log_deferred = false
        KE.io.logRaceStart()
    end
    if playerMode then
        if pending.startInfo and pending.startInfo.dist then
            broadcast(string.format(T("Все телепортированы на общий старт (~%d м до финиша)! У каждого своя машина. Стопор %d сек...",
                "Everyone teleported to the shared start (~%d m to the finish)! Everyone has their own car. Hold %d sec..."),
                math.floor(pending.startInfo.dist), pending.cdSec))
        else
            broadcast(string.format(T("Старт! У каждого своя машина. Грузимся, стопор %d сек...",
                "Starting! Everyone has their own car. Loading, hold %d sec..."), pending.cdSec))
        end
    elseif pending.startInfo and pending.startInfo.dist then
        broadcast(string.format(T("Все телепортированы на общий старт (~%d м до финиша)! Тачка: %s. Стопор %d сек...", "Everyone teleported to the shared start (~%d m to the finish)! Car: %s. Hold %d sec..."),
            math.floor(pending.startInfo.dist), state.car_name, pending.cdSec))
    else
        broadcast(string.format(T("Всем выдана тачка: %s! Грузимся, стопор %d сек...", "Everyone got a car: %s! Loading, hold %d sec..."), state.car_name, pending.cdSec))
    end
    local rmode = state.repair_mode or (state.allow_repair and "allow" or "disq")
    if rmode == "disq" then broadcast(T("Внимание: ремонт (R/Insert) ЗАПРЕЩЁН (дисквалификация)!", "Note: repairs (R/Insert) are FORBIDDEN (disqualification)!"))
    elseif rmode == "penalty" then broadcast(T("Внимание: за ремонт (R/Insert) штраф +15 сек!", "Note: repairs (R/Insert) cost a 15 sec penalty!"))
    elseif rmode == "freeze5" then broadcast(T("Внимание: за ремонт (R/Insert) стопор на 5 сек!", "Note: repairs (R/Insert) freeze you for 5 sec!"))
    elseif rmode == "checkpoint" then broadcast(T("Внимание: за ремонт (R/Insert) возврат на последний чекпоинт!", "Note: repairs (R/Insert) send you back to the last checkpoint!")) end
    if state.race_format == "drag" then
        local dragLen = tonumber(state.drag_dist)
            or (state.start_info and tonumber(state.start_info.dist)) or 402.336
        if dragLen > 0 and dragLen < 300 then
            broadcast(T("Драг: 1/8 мили, без сфер и бустов.", "Drag: 1/8 mile, no spheres or boosts."))
        else
            broadcast(T("Драг: 1/4 мили, без сфер и бустов.", "Drag: 1/4 mile, no spheres or boosts."))
        end
    elseif state.race_format == "ring" then
        broadcast(string.format(T("Кольцо: %d кругов, старт и финиш в одной точке.", "Ring: %d laps, start and finish at the same point."),
            math.max(2, math.min(5, math.floor(tonumber(state.race_ring_laps or state.ring_laps) or 3)))))
    elseif moduleFlags.powerups and state.powerup_mode == "hardcore" then broadcast(T("Режим трассы: ХАРДКОР (на дороге ловушки-дебаффы!)", "Track mode: HARDCORE (trap debuffs on the road!)"))
    elseif moduleFlags.powerups and state.powerup_mode == "arcade" then broadcast(T("Режим трассы: АРКАДА (собирай баффы по пути!)", "Track mode: ARCADE (collect buffs on the way!)"))
    elseif moduleFlags.powerups and state.powerup_mode == "abilities" then broadcast(T("Режим трассы: СПОСОБНОСТИ (классовые способности в HUD!)", "Track mode: ABILITIES (class abilities in the HUD!)"))
    elseif moduleFlags.powerups and state.powerup_mode == "mixed" then broadcast(T("Режим трассы: СМЕШАННЫЙ (баффы и дебаффы вперемешку!)", "Track mode: MIXED (buffs and debuffs mixed!)"))
    elseif moduleFlags.powerups and state.powerup_mode == "mystery" then broadcast(T("Режим трассы: ??? (на трассе случайные эффекты — бафф, дебафф или прикол!)", "Track mode: ??? (random effects on the track — buff, debuff or prank!)")) end
    if state.mode == "derby" then broadcast(T("РЕЖИМ ДЕРБИ: тарань соперников! Очки = урон + время - ремонт.", "DERBY MODE: ram your rivals! Score = damage + time - repairs.")) end
    KE.writeStateJson()
    return true
end

local function beginReadyCheck(startInfo, cdSec, skipReady, startByPid, carPickEnabled)
    local count, total = recountReady()
    if total == 0 then
        state.phase = "idle"
        state.heat_final = nil
        state.rally_retry = nil
        state.route_retry = nil
        state.race_log_deferred = false
        KE.clearReadyCheck(false)
        broadcast(T("Заезд отменён: нет участников.", "Race cancelled: no participants."))
        KE.writeStateJson()
        return false
    end
    state.pending_ready_start = {
        startInfo = startInfo, cdSec = cdSec, startByPid = startByPid,
        noCarPick = carPickEnabled == false or nil,
        carPickMode = state.race_car_pick_mode or state.car_pick_mode,
    }
    state.phase = "ready"
    if skipReady or not state.ready_check_enabled then return KE.proceedAfterReady() end
    state.ready_deadline = os.time() + 30
    state.ready_required = total
    broadcastReadyCheck()
    broadcast(string.format(T("Проверка готовности: 30 секунд, готовы %d/%d.", "Ready check: 30 seconds, %d/%d ready."), count, total))
    KE.writeStateJson()
    return true
end

function ke_onReady(playerID, data)
    if state.phase ~= "ready" or not state.pending_ready_start or state.car_pick or state.car_vote then return end
    local raceId, vote = tostring(data or ""):match("^([^|]+)|([01])$")
    if raceId ~= tostring(state.race_id or "") or os.time() >= (state.ready_deadline or 0)
        or not state.participants[playerID] then return end
    state.ready_votes[playerID] = vote == "1"
    local count, total = recountReady()
    broadcastReadyCheck()
    KE.writeStateJson()
    -- Same contract as finishReadyTimeout: a ready-check needs at least two
    -- ready participants; a solo grid waits for the timeout and cancels.
    if count == total and count >= 2 then
        broadcast(string.format(T("Все готовы (%d/%d) — старт!", "Everyone is ready (%d/%d) — starting!"), count, total))
        KE.proceedAfterReady()
    end
end

local function finishReadyTimeout()
    if state.car_pick or state.car_vote then return end
    if state.phase ~= "ready" or os.time() < (state.ready_deadline or 0) then return end
    local originalTotal = state.ready_total
    local ready = {}
    for pid in pairs(state.participants) do
        if state.ready_votes[pid] == true then ready[pid] = true end
    end
    for pid in pairs(state.participants) do
        if not ready[pid] then
            state.participants[pid] = nil
            state.prepare_payloads[pid] = nil
        end
    end
    local count, total = recountReady()
    if count >= 2 then
        broadcast(string.format(T("Время готовности истекло: %d игрока исключено, стартуют %d.", "Ready time is over: %d players dropped, %d starting."), originalTotal - count, count))
        KE.proceedAfterReady()
    else
        KE.clearReadyCheck(true, true)
        state.phase = "idle"
        state.heat_final = nil
        state.rally_retry = nil
        state.route_retry = nil
        state.race_log_deferred = false
        state.participants = {}
        state.prepare_payloads = {}
        state.race_next_slot = 0
        state.countdown_selection = nil
        state.car_by_pid = {}
        broadcast(T("Заезд отменён: к старту готовы меньше двух игроков.", "Race cancelled: fewer than two players are ready."))
        KE.writeStateJson()
    end
end

local function launchRaceWithStart(allowRepair, radiusOverride, startInfo, derby, opts)
    opts = opts or {}
    local selectionStart = startInfo
    loadSettings()
    state.race_format = state.configured_format or state.race_format or "sprint"
    if opts.raceFormat then state.race_format = opts.raceFormat end
    local isRetryLaunch = opts.skipCarPick == true or opts.routeContinue == true
        or (state.route_retry ~= nil and state.route_retry.pending_retry == true)
        or (state.rally_retry ~= nil and state.rally_retry.skip_ready == true)
    -- Freeze car_pick_mode for the whole launch: retries and the heat_final
    -- final continue the mode of the active race, every other launch takes the
    -- current global setting. A dashboard change mid-race affects the next race.
    local launchPickMode = state.car_pick_mode
    if (isRetryLaunch or opts.stage == "final") and state.race_car_pick_mode then
        launchPickMode = state.race_car_pick_mode
    end
    state.race_car_pick_mode = launchPickMode
    -- A start request left pending by a client/dashboard can arrive after a
    -- different event already took over. Never let it start a second race.
    state.pending_start_race = nil
    state.pending_random_race = nil
    state.pending_drag = nil
    if state.phase == "ready" and (state.car_pick or state.car_vote) and KE.cancelPendingReady then
        KE.cancelPendingReady(T("Выбор машины отменён: запускается новый заезд.",
            "Car pick cancelled: a new race is starting."))
    end
    if state.phase == "ready" or state.phase == "countdown" or state.phase == "racing"
        or (state.phase == "intermission" and opts.stage ~= "final") then
        broadcast(T("Заезд уже идёт — новый старт отменён.", "A race is already running — new start cancelled."))
        KE_TRACK.rollbackSelection(selectionStart)
        return false
    end
    if KE.duelState.active then
        broadcast(T("Сейчас идёт дуэль 1x1 — заезд не запущен.", "A 1x1 duel is running — race not started."))
        KE_TRACK.rollbackSelection(selectionStart)
        return false
    end
    if not state.finish then
        broadcast(T("Финиш не выбран — старт отменён.", "Finish point is not set — launch cancelled."))
        KE_TRACK.rollbackSelection(selectionStart)
        return false
    end
    -- A new group race owns the lobby: pending duel invites are stale.
    KE.duel.duelCancelAllInvites()
    if state.race_format == "ring" then
        -- Ring: start and finish share the saved finish point; the grid is
        -- built behind it along the loop direction on the client.
        startInfo = { x = state.finish.x, y = state.finish.y, z = state.finish.z, dx = 0, dy = 1 }
    end
    if derby == nil then derby = state.race_format == "derby" end
    if not moduleFlags.powerups then
        state.powerup_mode = "off"
        state.powerups_enabled = false
        state.balance_enabled = false
        state.taken_powerups = nil
    end
    local players = MP.GetPlayers()
    if not players or next(players) == nil then
        print("[KunetskaEvents] No players online for race.")
        KE_TRACK.rollbackSelection(selectionStart)
        return false
    end
    -- Selection is a one-shot dashboard value: consume it even if the launch
    -- below fails, so a stale list cannot affect a later event.
    local selected = state.race_selection
    state.race_selection = nil
    state.countdown_selection = nil
    local anySelected = selected and next(selected) ~= nil
    if anySelected then
        local onlineSelected = 0
        for pid in pairs(players) do
            if selected[pid] then onlineSelected = onlineSelected + 1 end
        end
        if onlineSelected == 0 then
            broadcast(T("Выбранные участники не в сети — заезд отменён. Обновите выбор в дашборде.", "Selected players are offline — race cancelled. Refresh the selection in the dashboard."))
            KE_TRACK.rollbackSelection(selectionStart)
            return false
        end
    end

    state.map_vote_pending = nil
    state.race_proposal_pending = nil
    KE.trackVote.hide()
    if allowRepair ~= nil then
        state.allow_repair = allowRepair
    end
    if radiusOverride and radiusOverride > 0 and state.finish then
        state.finish.radius = radiusOverride
        state.finish_radius = radiusOverride
    end

    local model, name, cfg, seed
    if (opts.keepCar or (launchPickMode == "vote" and isRetryLaunch))
        and state.car_model and state.car_model ~= "" then
        model, name, cfg, seed = state.car_model, state.car_name, state.car_config, state.car_seed
    else
        model, name, cfg, seed = pickRandomCar()
    end
    if not model then
        broadcast(T("Пул пуст: все машины отсеяны фильтром классов/мощности. Ослабьте фильтры в дашборде.", "Car pool is empty: every car was filtered out by class/power. Loosen the filters in the dashboard."))
        KE_TRACK.rollbackSelection(selectionStart)
        return false
    end
    if KE.closeProposal then KE.closeProposal(T("Голосование за заезд отменено: запускается заезд.", "Race vote cancelled: the race is starting.")) end
    KE.clearReadyCheck(false)
    if KE.clearCarSelection then
        if state.car_pick or state.car_vote then KE.clearCarSelection(true, true) end
    elseif KE.carPick and state.car_pick then
        KE.carPick.clear(true, true)
    end
    local playerMode = launchPickMode == "player"
    local keepHeatCars = opts.stage == "final" or opts.keepCar == true or isRetryLaunch
    if not (playerMode and keepHeatCars) then state.car_by_pid = {} end
    state.phase = "idle"
    if derby then
        state.race_format = "derby"
    elseif state.race_format == "derby" then
        -- An explicit derby=false must reset a stale active derby format so
        -- the next /race cannot inherit it.
        state.race_format = "sprint"
    end
    KE.time.broadcastTime(-1)
    state.mode = derby and "derby" or "race"
    state.checkpoints_enabled = state.checkpoints_default or state.repair_mode == "checkpoint"
    if state.race_format == "rally" or state.race_format == "ring" then state.checkpoints_enabled = true
    elseif state.race_format == "drag" or state.race_format == "derby" or derby then state.checkpoints_enabled = false end
    -- Freeze format-specific race parameters for the active race: dashboard
    -- changes affect only the next launch.
    state.race_ring_laps = math.max(2, math.min(5, math.floor(tonumber(state.ring_laps) or 3)))
    if state.race_format == "ring" then state.checkpoints_enabled = true end
    if state.race_format == "derby" or derby then state.checkpoints_enabled = false end
    if state.race_format == "drag" then state.checkpoints_enabled = false end
    if state.race_format == "drag" and opts.stage ~= "final" then
        if not state.drag_dist and startInfo and startInfo.dist then state.drag_dist = startInfo.dist end
    end
    KE.io.newRaceId()
    if KE_TRACK and KE_TRACK.beginRace then KE_TRACK.beginRace(opts) end
    state.car_model = model
    state.car_name = name
    state.car_config = cfg
    state.car_seed = seed
    state.start_info = startInfo or nil
    if KE_TRACK and KE_TRACK.noteGeneratedRace then KE_TRACK.noteGeneratedRace(opts) end
    local cdSec = math.max(3, math.min(30, tonumber(state.countdown_sec) or 10))
    state.countdown_left = 0
    state.countdown_announced = {}
    state.race_start_time = 0
    state.grace_until = 0
    clearFinishDeadline()
    state.participants = {}
    state.prepare_payloads = {}
    if moduleFlags.powerups then state.taken_powerups = {} end
    state.finish_order = {}
    state.results_finalized = false
    state.finish_seq_counter = 0
    state.derby_hit_pairs = {}
    if state.race_format ~= "rally" then state.rally_surface = nil end
    if state.race_format ~= "drag" then
        state.drag_dist = nil
        -- A leftover drag finish label must not leak into the next format's
        -- track reporting (derby/heat_final showed "drag: 1/8 mile straight").
        if state.drag_label then
            if state.finish and state.finish.label == state.drag_label then
                state.finish.label = ""
            end
            state.drag_label = nil
        end
    end
    MP.TriggerClientEvent(-1, "ke_race_format", state.race_format or "sprint")
    sendRallySurface(-1)
    if state.race_format == "rally" then
        local r = state.rally_retry
        if not r then
            r = KE_RALLY.resetForStart(allowRepair, radiusOverride, state.rally_surface,
                nil, anySelected and selected or nil)
        end
        r.allow_repair = allowRepair
        if radiusOverride ~= nil then r.radius = radiusOverride end
        local surf = KE_RALLY.validSurface(state.rally_surface)
        if surf then r.surface = surf end
        if anySelected then r.selection = selected end
        state.rally_retry = r
        state.race_log_deferred = true
        state.route_retry = nil
    elseif KE_ROUTE and KE_ROUTE.supported(state.race_format)
        and opts.stage ~= "final" then
        state.rally_retry = nil
        state.race_log_deferred = false
        local r = state.route_retry
        if opts.routeContinue and r and r.format == state.race_format then
            r.allow_repair = allowRepair
            if radiusOverride ~= nil then r.radius = radiusOverride end
            if anySelected then r.selection = selected end
            r.derby = derby == true
            r.pending_retry = false
        elseif r and r.pending_retry and r.format == state.race_format then
            r.allow_repair = allowRepair
            if radiusOverride ~= nil then r.radius = radiusOverride end
            if anySelected then r.selection = selected end
            r.derby = derby == true
            r.pending_retry = false
        else
            state.route_retry = KE_ROUTE.resetForStart(state.race_format, allowRepair,
                radiusOverride, state.random_start, derby == true,
                anySelected and selected or state.race_selection)
        end
    else
        state.rally_retry = nil
        state.route_retry = nil
        state.race_log_deferred = false
    end

    if anySelected then
        local lockedSelection = {}
        for pid in pairs(selected) do lockedSelection[pid] = true end
        state.countdown_selection = lockedSelection
        if state.rally_retry then state.rally_retry.selection = lockedSelection end
    end
    local skipReady = opts.skipReady
    if state.race_format == "rally" and state.rally_retry and state.rally_retry.skip_ready then
        skipReady = true
        state.rally_retry.skip_ready = nil
    end
    -- Without an optional ready-check a player on an active solo mission is
    -- not pulled into the race: the mission keeps running untouched.
    local excludeBusy = (skipReady == true) or (state.ready_check_enabled ~= true)
    local eligiblePlayers = {}
    local excludedBusy = {}
    for pid, pname in pairs(players) do
        if not anySelected or selected[pid] then
            if excludeBusy and ((state.missions and state.missions[pid])
                or (KE.bus and KE.bus.isBusy and KE.bus.isBusy(pid))) then
                excludedBusy[pid] = pname
            else
                eligiblePlayers[pid] = pname
                state.participants[pid] = newRaceParticipant(pname, pid)
                KE.throttleAt[tostring(pid) .. "|ke_use_ability"] = nil
            end
        end
    end
    for pid in pairs(excludedBusy) do
        MP.SendChatMessage(pid, T("Заезд не взят: вы на активном заказе — завершите или отмените его.",
            "Race skipped: you are on an active order — finish or cancel it first."))
    end
    if playerMode and keepHeatCars then
        -- Final / route retry: finalists keep the cars from the qualifying heat
        -- (or the interrupted countdown); fill only missing participants.
        state.car_by_pid = state.car_by_pid or {}
        for pid in pairs(state.car_by_pid) do
            if not state.participants[pid] then state.car_by_pid[pid] = nil end
        end
        for pid in pairs(state.participants) do
            if not state.car_by_pid[pid] then
                local m, n, c, s = KE.carPool.randomFor(state.race_format, state.rally_surface, pid)
                if m then
                    state.car_by_pid[pid] = { model = m, name = n, config = c, seed = s }
                else
                    state.car_by_pid[pid] = { model = state.car_model, name = state.car_name,
                        config = state.car_config, seed = state.car_seed }
                end
            end
        end
    end
    if state.rally_retry then
        local order = pickOrder(eligiblePlayers, anySelected and selected or nil)
        if order[1] ~= nil then state.rally_retry.reporter_pid = order[1] end
    end
    -- heat_final bookkeeping is per event: a normal race must not inherit a
    -- stale stage, and the final must keep the heat's qualifier list.
    if opts.stage == "final" then
        state.heat_final = state.heat_final or { format = "heat_final" }
        state.heat_final.stage = "final"
        state.heat_final.format = "heat_final"
    elseif state.race_format == "heat_final" then
        state.heat_final = { stage = "heat", format = "heat_final" }
        captureHeatFinalStarts()
    else
        state.heat_final = nil
    end
    sendRaceTrack(-1, true)
    local voteMode = launchPickMode == "vote"
    local carPickEnabled = (playerMode or voteMode) and not keepHeatCars
    local started = beginReadyCheck(startInfo, cdSec, skipReady, opts.startByPid, carPickEnabled)
    if started then
        if selectionStart then selectionStart._rollback = nil end
        saveFinishPoint()
    else
        KE_TRACK.rollbackSelection(selectionStart)
    end
    return started
end

local function startRace(allowRepair, radiusOverride, useRandomStart, derby, skipFormatPick, formatOverride, rallyContinue)
    loadSettings()
    -- The forced track id is one-shot: consume it before any early return so
    -- it can never leak into the next normal race.
    local forcedId = state.forced_track_id
    state.forced_track_id = nil
    if KE.duelState.active then
        broadcast(T("Сейчас идёт дуэль 1x1 — дождитесь её окончания.", "A 1x1 duel is running — wait for it to end."))
        return false
    end
    if state.phase == "ready" and (state.car_pick or state.car_vote) and KE.cancelPendingReady then
        KE.cancelPendingReady(T("Выбор машины отменён: запускается новый заезд.",
            "Car pick cancelled: a new race is starting."))
    end
    if state.phase == "ready" or state.phase == "countdown" or state.phase == "racing"
        or state.phase == "intermission" then
        broadcast(T("Заезд уже идёт — дождитесь финиша.", "A race is already running — wait for the finish."))
        return false
    end
    if state.pending_start_race or state.pending_random_race or state.pending_drag then
        state.pending_start_race = nil
        state.pending_random_race = nil
        state.pending_drag = nil
        state.route_retry = nil
        broadcast(T("Предыдущий выбор трассы отменён — запускается новый заезд.",
            "The previous track pick was cancelled — a new race is starting."))
    end
    local players = MP.GetPlayers()
    if not players or next(players) == nil then
        print("[KunetskaEvents] No players online for race.")
        return false
    end

    if forcedId then
        local ctx = KE_TRACK.currentMap()
        local selection = ctx and KE_TRACK.selectById(ctx, forcedId) or nil
        if not selection then
            broadcast(T("Трасса не найдена в кэше текущей карты — запуск отменён.",
                "Track not found in the current map cache — launch cancelled."))
            return false
        end
        local fmt = selection.parsed.format
        selection.record.forced = true
        if fmt == "rally" then
            KE_RALLY.resetForStart(allowRepair, radiusOverride, selection.parsed.surface,
                useRandomStart, state.race_selection)
        else
            state.rally_retry = nil
        end
        local startInfo = KE_TRACK.applySelection(selection, fmt)
        if fmt == "drag" then state.drag_dist = selection.parsed.length end
        return launchRaceWithStart(allowRepair, radiusOverride, startInfo, false,
            { raceFormat = fmt })
    end

    local configuredFormat = formatOverride or state.configured_format or state.race_format or "sprint"
    local wantDerby = (derby == true) or (derby == nil and configuredFormat == "derby")
    state.race_format = configuredFormat
    if configuredFormat ~= "rally" then
        state.rally_retry = nil
    elseif not rallyContinue or not state.rally_retry then
        KE_RALLY.resetForStart(allowRepair, radiusOverride, state.rally_surface,
            useRandomStart, state.race_selection)
    else
        KE_RALLY.ensureContext(allowRepair, radiusOverride, state.rally_surface,
            nil, state.race_selection)
    end
    if not wantDerby and not skipFormatPick and KE_TRACK and KE_TRACK.selectForRace then
        local selection = KE_TRACK.selectForRace(configuredFormat)
        if selection then
            local startInfo = KE_TRACK.applySelection(selection, configuredFormat)
            if configuredFormat == "drag" then state.drag_dist = selection.parsed.length end
            return launchRaceWithStart(allowRepair, radiusOverride, startInfo, false,
                { raceFormat = configuredFormat })
        end
    end
    if not wantDerby and not skipFormatPick then
        local order = pickOrder(players, state.race_selection)
        local pid = order[1]
        if not pid then return false end
        if configuredFormat == "drag" then
            state.pending_start_race = nil
            state.pending_random_race = nil
            state.pending_drag = {
                allow_repair = allowRepair,
                radius = radiusOverride,
                race_format = configuredFormat,
                asked_pid = pid,
                candidates = order,
                candidate_index = 1,
                deadline = os.time() + 4,
            }
            local dragSeq = KE_TRACK.nextPickSeq(state.pending_drag)
            MP.TriggerClientEvent(pid, "ke_pick_drag", "seq=" .. tostring(dragSeq))
            broadcast(T("Драг: ищу прямую дорогу на 1/4 или 1/8 мили...", "Drag: looking for a 1/4 or 1/8 mile straight road..."))
            return true
        elseif configuredFormat == "rally" then
            state.pending_start_race = nil
            state.pending_drag = nil
            math.randomseed(os.time() + KE.rt.tickCounter * 17 + (state.race_id_counter or 0))
            local surface = (math.random(1, 2) == 2) and "asphalt" or "gravel"
            state.rally_surface = surface
            if state.rally_retry then state.rally_retry.surface = surface end
            -- The client picker needs the rally format and surface before the
            -- finish/start selection; the normal broadcast happens at launch,
            -- which is too late for a proposal that overrides the panel format.
            MP.TriggerClientEvent(-1, "ke_race_format", configuredFormat)
            sendRallySurface(-1)
            if (state.tracks_mode or "library") == "library" and KE_TRACK
                and KE_TRACK.selectForRace then
                -- Fresh picks were already tried above; with the chosen surface
                -- this rotates a full bucket or returns nil for generation.
                local selection = KE_TRACK.selectForRace(configuredFormat, surface)
                if selection then
                    local startInfo = KE_TRACK.applySelection(selection, configuredFormat)
                    return launchRaceWithStart(allowRepair, nil, startInfo, false,
                        { raceFormat = configuredFormat })
                end
            end
            state.pending_random_race = {
                allow_repair = allowRepair,
                radius = radiusOverride,
                race_format = configuredFormat,
                derby = false,
                random_start = useRandomStart,
                skip_format_pick = true,
                surface = surface,
                deadline = os.time() + 4,
            }
            local mode = (surface == "asphalt") and "rally_asphalt" or "rally_gravel"
            if requestRandomFinish(pid, mode, 700, 3200) then
                if surface == "asphalt" then
                    broadcast(T("Ралли: ищу асфальтовую трассу...", "Rally: looking for an asphalt road..."))
                else
                    broadcast(T("Ралли: ищу проселочную трассу...", "Rally: looking for a dirt road..."))
                end
                return true
            end
            state.pending_random_race = nil
        elseif configuredFormat == "ring" then
            state.pending_start_race = nil
            state.pending_drag = nil
            -- Ring needs a finish that actually lies on a closed loop. Send the
            -- format before picking so the client can test candidates with its
            -- ring builder instead of picking a random straight road first.
            MP.TriggerClientEvent(-1, "ke_race_format", configuredFormat)
            state.pending_random_race = {
                allow_repair = allowRepair,
                radius = radiusOverride,
                race_format = configuredFormat,
                derby = false,
                random_start = false,
                skip_format_pick = true,
                deadline = os.time() + 4,
            }
            if requestRandomFinish(pid, "ring", 700, 3200) then
                return true
            end
            state.pending_random_race = nil
        end
    end

    if not state.finish then
        -- A launch without a saved finish (fresh install, map change, or a
        -- dashboard start that always picks a fresh finish) requests a random
        -- finish on the road graph first, then resumes this launch so the
        -- normal format rules (ring start = finish, random start for race and
        -- derby) apply. Drag and rally already picked their own road above.
        state.pending_random_race = {
            allow_repair = allowRepair,
            radius = radiusOverride,
            race_format = configuredFormat,
            derby = wantDerby,
            random_start = true,
            skip_format_pick = skipFormatPick,
        }
        if requestRandomFinish(nil, "auto", 700, 3200) then
            broadcast(T("Финиш выбирается автоматически...", "Picking the finish automatically..."))
            return true
        end
        state.pending_random_race = nil
        broadcast(T("Не удалось выбрать финиш автоматически — запуск отменён.", "Could not pick the finish automatically — launch cancelled."))
        return false
    end

    local doRandStart = state.random_start
    if useRandomStart ~= nil then doRandStart = useRandomStart end
    -- Ring starts at the finish line: a random start 1-4 km away makes no sense.
    if configuredFormat == "ring" or state.race_format == "ring" then doRandStart = false end

    if doRandStart then
        -- Prefer a player who is actually in the dashboard's selection so the
        -- random start is computed from a participant's position.
        local order = pickOrder(players, state.race_selection)
        local pid = order[1]
        if not pid then return false end
        local startPending = {
            allow_repair = allowRepair,
            radius = radiusOverride,
            race_format = configuredFormat,
            derby = wantDerby,
            asked_pid = pid,
            candidates = order,
            candidate_index = 1,
            deadline = os.time() + 4,
        }
        local startAvoid = KE_TRACK.avoidForRace("start", startPending)
        startPending.start_avoid = startAvoid or ""
        local startSeq = KE_TRACK.nextPickSeq(startPending)
        state.pending_start_race = startPending
        MP.TriggerClientEvent(pid, "ke_race_format", configuredFormat or state.race_format or "sprint")
        if configuredFormat == "rally" or state.race_format == "rally" then
            local surface = (state.rally_retry and state.rally_retry.surface)
                or state.rally_surface or "gravel"
            MP.TriggerClientEvent(pid, "ke_rally_surface", surface)
        end
        MP.TriggerClientEvent(pid, "ke_pick_random_start",
            KE_TRACK.startPickPayload(state.finish, startAvoid, startSeq))
        return true
    else
        return launchRaceWithStart(allowRepair, radiusOverride, nil, wantDerby,
            formatOverride and { raceFormat = formatOverride } or nil)
    end
end

function ke_onSendStart(playerID, data)
    local pr = state.pending_start_race
    if not pr then return end
    if pr.asked_pid and playerID ~= pr.asked_pid then return end
    local raw, seq = KE_TRACK.splitPickSeq(data)
    if not KE_TRACK.pickSeqAccepted(pr.pick_seq, seq) then return end
    if state.phase == "ready" or state.phase == "countdown" or state.phase == "racing"
        or state.phase == "intermission" or KE.duelState.active then
        state.pending_start_race = nil
        MP.SendChatMessage(playerID, T("[Кунецка] Старт отменён: уже идёт другой ивент.", "[Kunetska] Start cancelled: another event is running."))
        return
    end
    state.pending_start_race = nil

    local launchOpts = pr.race_format and { raceFormat = pr.race_format } or nil
    if raw == "NONE" or raw == "" then
        KE_ROUTE.startFallback(pr, "none", playerID)
        return
    end
    local parts = {}
    for token in (raw .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    local x = finiteNum(parts[1], -1e6, 1e6)
    local y = finiteNum(parts[2], -1e6, 1e6)
    local z = finiteNum(parts[3], -1e6, 1e6)
    local dx = finiteNum(parts[4], -100, 100)
    local dy = finiteNum(parts[5], -100, 100)
    local dist
    if parts[7] ~= nil then
        if not finiteNum(parts[6], -100, 100) then dx = nil end
        dist = finiteNum(parts[7], 0.01, 1e6)
    else
        dist = finiteNum(parts[6], 0.01, 1e6)
    end
    if dx == 0 and dy == 0 then dx = nil end
    if x and y and z and dx and dy and dist then
        launchRaceWithStart(pr.allow_repair, pr.radius, { x = x, y = y, z = z, dx = dx, dy = dy, dist = dist }, pr.derby, launchOpts)
    else
        KE_ROUTE.startFallback(pr, "invalid", playerID)
    end
end

function ke_onSendDrag(playerID, data)
    local pr = state.pending_drag
    if not pr then return end
    if pr.asked_pid and playerID ~= pr.asked_pid then return end
    local raw, seq = KE_TRACK.splitPickSeq(data)
    if not KE_TRACK.pickSeqAccepted(pr.pick_seq, seq) then return end
    if state.phase ~= "idle" and state.phase ~= "finished" then
        state.pending_drag = nil
        return
    end
    local function reject(text, en)
        if KE_ROUTE.advanceDrag(pr) then
            broadcast(T("Драг отменён: ", "Drag cancelled: ") .. T(text, en or text))
            KE.writeStateJson()
            return
        end
        state.pending_drag = nil
        if pr.route_retry then
            state.route_retry = nil
            broadcast(KE_ROUTE.message("drag", "no_straight", false))
        else
            broadcast(T("Драг отменён: ", "Drag cancelled: ") .. T(text, en or text))
        end
        KE.writeStateJson()
    end
    if raw == "NONE" or raw == "" then
        reject("не найдена достаточно прямая дорога с выкатом.",
            "no straight enough road with runoff was found.")
        return
    end
    local parts = {}
    for token in (raw .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    if #parts < 10 then
        reject("неполный ответ выбора дороги.", "incomplete road pick reply.")
        return
    end
    local sxN, syN, szN = finiteNum(parts[1], -1e6, 1e6), finiteNum(parts[2], -1e6, 1e6),
        finiteNum(parts[3], -1e6, 1e6)
    local fxN, fyN, fzN = finiteNum(parts[4], -1e6, 1e6), finiteNum(parts[5], -1e6, 1e6),
        finiteNum(parts[6], -1e6, 1e6)
    if not (sxN and syN and szN and fxN and fyN and fzN) then
        reject("не найдена достаточно прямая дорога с выкатом.",
            "no straight enough road with runoff was found.")
        return
    end
    local dragDist = finiteNum(parts[9], 150, 500)
    local dragTier = tostring(parts[10] or ""):upper()
    local nearEighth = dragDist and math.abs(dragDist - 201.168) <= 12
    local nearQuarter = dragDist and math.abs(dragDist - 402.336) <= 12
    if not dragDist or (not nearEighth and not nearQuarter)
        or (dragTier ~= "A" and dragTier ~= "B") then
        reject("неверная длина или класс прямой.", "invalid straight length or tier.")
        return
    end
    local hx, hy = fxN - sxN, fyN - syN
    local hdist = math.sqrt(hx * hx + hy * hy)
    if hdist < 20 or math.abs(hdist - dragDist) > math.max(10, dragDist * 0.05) then
        reject("неверная длина или направление прямой.",
            "invalid straight length or direction.")
        return
    end
    local dx, dy = finiteNum(parts[7], -100, 100), finiteNum(parts[8], -100, 100)
    if not dx or not dy or (dx == 0 and dy == 0) then
        dx, dy = hx / hdist, hy / hdist
    else
        local dl = math.sqrt(dx * dx + dy * dy)
        dx, dy = dx / dl, dy / dl
    end
    local dot = (dx * hx + dy * hy) / hdist
    if dot < 0.7 then
        reject("неверная длина или направление прямой.",
            "invalid straight length or direction.")
        return
    end
    state.pending_drag = nil
    local r = math.max(1, math.min(1000, finiteNum(pr.radius) or finiteNum(state.finish_radius) or 15))
    local isEighth = dragDist < 300
    local dragLabel = isEighth and T("драг: прямая 1/8 мили", "drag: 1/8 mile straight")
        or T("драг: прямая 1/4 мили", "drag: 1/4 mile straight")
    local prevFinish = state.finish
    local prevFinishRadius = state.finish_radius
    local prevDragDist = state.drag_dist
    local prevDragLabel = state.drag_label
    state.finish = { x = fxN, y = fyN, z = fzN, radius = r, label = dragLabel }
    state.drag_label = dragLabel
    state.finish_radius = r
    state.drag_dist = dragDist
    if isEighth then
        broadcast(string.format(T("Драг: найдена прямая дорога на 1/8 мили (%.1f, %.1f, %.1f).",
            "Drag: found a 1/8 mile straight road (%.1f, %.1f, %.1f)."), fxN, fyN, fzN))
    else
        broadcast(string.format(T("Драг: найдена прямая дорога на 1/4 мили (%.1f, %.1f, %.1f).",
            "Drag: found a 1/4 mile straight road (%.1f, %.1f, %.1f)."), fxN, fyN, fzN))
    end
    local started = launchRaceWithStart(pr.allow_repair, pr.radius,
        { x = sxN, y = syN, z = szN, dx = dx, dy = dy, dist = math.floor(dragDist + 0.5) }, false,
        { raceFormat = pr.race_format or "drag", routeContinue = pr.route_retry == true })
    if not started then
        state.finish = prevFinish
        state.finish_radius = prevFinishRadius
        state.drag_dist = prevDragDist
        state.drag_label = prevDragLabel
        if pr.route_retry then state.route_retry = nil end
        KE.writeStateJson()
        return
    end
    saveFinishPoint()
    KE.writeStateJson()
end

local function heatFinalBalanceOff()
    if not moduleFlags.powerups then return end
    for pid in pairs(state.participants) do
        MP.TriggerClientEvent(pid, "ke_balance", "off|0|0|0")
    end
end

-- Final classification, race_finish events, /top stats and the final chat
-- table are written once, when the race closes (all finished, timeout, stop).
-- A finish only stores the time; provisional places are never persisted, so a
-- later faster driver cannot leave a duplicate place/win behind.
local function finalizeRaceResults(reason)
    if state.results_finalized then return end
    state.results_finalized = true
    local isDerby = (state.mode == "derby") or (state.race_format == "derby")
    local hf = state.heat_final
    -- Non-derby races award season points by place plus one finish bonus for
    -- every classified finisher (10/8/6/4/2/1 -> 11/9/7/5/3/2, 7th+ -> 1).
    -- DNF/DQ score 0. The intermediate heat of heat_final is not scored; points
    -- belong to the final or single race, or to the heat only when it stands
    -- as the final result (fewer than two finishers, final cancelled).
    local awardPoints = not isDerby and not (hf ~= nil and hf.stage == "heat" and not hf.heat_counts)
    local placePoints = { 10, 8, 6, 4, 2, 1 }
    local finished = {}
    for pid, p in pairs(state.participants) do
        p.place = nil
        if not isDerby then
            -- Drop any live derby-style score snapshot; only classified
            -- finishers receive points below.
            p.score = 0
        end
        if p.finished and not p.disq then
            finished[#finished + 1] = { pid = pid, p = p }
        end
    end
    local function tieKey(item)
        local p = item.p
        local seq = tonumber(p.finish_seq) or 1e9
        local npid = tonumber(item.pid)
        return seq, npid or 1e9, tostring(p.name or ""), tostring(item.pid)
    end
    local function tieLess(a, b)
        local sa, na, nama, ida = tieKey(a)
        local sb, nb, namb, idb = tieKey(b)
        if sa ~= sb then return sa < sb end
        if na ~= nb then return na < nb end
        if nama ~= namb then return nama < namb end
        return ida < idb
    end
    if isDerby then
        table.sort(finished, function(a, b)
            local sa = tonumber(a.p.score) or ((tonumber(a.p.damage_points) or 0) + (tonumber(a.p.time_points) or 0) - (tonumber(a.p.repair_points) or 0))
            local sb = tonumber(b.p.score) or ((tonumber(b.p.damage_points) or 0) + (tonumber(b.p.time_points) or 0) - (tonumber(b.p.repair_points) or 0))
            if sa ~= sb then return sa > sb end
            local ta, tb = tonumber(a.p.finish_time) or 1e9, tonumber(b.p.finish_time) or 1e9
            if ta ~= tb then return ta < tb end
            return tieLess(a, b)
        end)
    else
        table.sort(finished, function(a, b)
            local ta, tb = tonumber(a.p.finish_time) or 1e9, tonumber(b.p.finish_time) or 1e9
            if ta ~= tb then return ta < tb end
            return tieLess(a, b)
        end)
    end
    local order = {}
    for idx, item in ipairs(finished) do
        local p = item.p
        p.place = idx
        if not isDerby then
            if awardPoints and p.dnf ~= true and not p.disq then
                p.score = (placePoints[idx] or 0) + 1
            else
                p.score = 0
            end
        end
        local row = {
            place = idx,
            name = p.name,
            time = p.finish_time,
            resets = p.resets or 0,
            penalty_sec = p.penalty_sec or 0,
            score = p.score or 0,
        }
        if isDerby then
            row.damage_points = p.damage_points or 0
            row.time_points = p.time_points or 0
            row.repair_points = p.repair_points or 0
        end
        order[idx] = row
        KE.io.logRaceFinish(item.pid, p)
    end
    state.finish_order = order
    local skipLeaderboard = isDerby or (hf ~= nil and hf.stage == "heat" and not hf.heat_counts)
    if not skipLeaderboard then
        for idx, item in ipairs(finished) do
            recordFinishInLeaderboard(item.p.name, idx, item.p.finish_time)
        end
    end
    if #order > 0 then
        local rows = {}
        local lim = math.min(#order, 10)
        for i = 1, lim do
            local item = order[i]
            local value
            if isDerby then
                value = string.format(T("%d очков", "%d points"), math.floor(tonumber(item.score) or 0))
            else
                value = KE.time.formatTime(item.time or 0)
            end
            rows[#rows + 1] = string.format("%d. %s — %s", item.place, tostring(item.name or "?"), value)
        end
        broadcast(string.format(isDerby and T("Итоги дерби: %s", "Derby results: %s")
            or T("Итоги заезда: %s", "Race results: %s"), table.concat(rows, " | ")))
    end
end

-- If the final is cancelled after a scored heat, the qualifying race stands as
-- the event result: recompute season points and write its finishers to /top.
KE_HEAT = {}
function KE_HEAT.qualifierIsOriginal(hf, pid)
    local snap = type(hf) == "table" and type(hf.qualifier_snapshot) == "table"
        and hf.qualifier_snapshot[pid] or nil
    if type(snap) ~= "table" then return false end
    local snapUid = type(snap.uid) == "string" and snap.uid or ""
    if KE.uid.isDurable(snapUid) then
        local current = KE.uid.durableForPid(pid)
        return current ~= nil and current == snapUid
    end
    -- Non-durable qualifiers have no stable key: require same nickname too.
    local name = KE.uid.playerName(pid)
    return name ~= "" and name == tostring(snap.name or "")
end

function KE_HEAT.scoreStandingHeat()
    local hf = state.heat_final
    if not hf or hf.stage ~= "heat" or hf.heat_counts then return false end
    hf.heat_counts = true
    -- The heat result comes from the frozen snapshot captured when the heat
    -- ended: a finalist may disconnect (and their pid may be reused) before
    -- the cancelled final is scored.
    local source, frozen = {}, type(hf.heat_snapshot) == "table" and #hf.heat_snapshot > 0
    if frozen then
        for i = 1, #hf.heat_snapshot do
            local e = hf.heat_snapshot[i]
            if type(e) == "table" and type(e.p) == "table" then
                source[#source + 1] = { pid = e.pid, p = e.p, uid = e.uid }
            end
        end
    else
        for pid, p in pairs(state.participants or {}) do
            source[#source + 1] = { pid = pid, p = p, uid = KE.uid.participantUid(pid, p) }
        end
    end
    local finished = {}
    for _, item in ipairs(source) do
        local p = item.p
        p.place = nil
        p.score = 0
        if p.finished and not p.disq then
            finished[#finished + 1] = item
        end
    end
    table.sort(finished, function(a, b)
        local ta = tonumber(a.p.finish_time) or 1e9
        local tb = tonumber(b.p.finish_time) or 1e9
        if ta ~= tb then return ta < tb end
        local sa = tonumber(a.p.finish_seq) or 1e9
        local sb = tonumber(b.p.finish_seq) or 1e9
        if sa ~= sb then return sa < sb end
        return tostring(a.p.name or "") < tostring(b.p.name or "")
    end)
    local points = { 10, 8, 6, 4, 2, 1 }
    local order = {}
    for idx, item in ipairs(finished) do
        local p = item.p
        p.place = idx
        p.score = (points[idx] or 0) + 1
        local live = state.participants and state.participants[item.pid]
        if live and live ~= p then
            live.place = p.place
            live.score = p.score
        end
        order[idx] = {
            place = idx, name = p.name, time = p.finish_time,
            resets = p.resets or 0, penalty_sec = p.penalty_sec or 0, score = p.score,
        }
        recordFinishInLeaderboard(p.name, idx, p.finish_time)
    end
    state.finish_order = order
    KE.io.logEvent("race_amend", string.format(
        '{"race_id":"%s","format":"heat_final","stage":"heat","results":[%s]}',
        jsonEscape(hf.heat_race_id or state.race_id or ""), KE.io.raceResultsJsonFrom(source)))
    KE.writeStateJson()
    return true
end

local function announceHeatFinalWinner()
    local winner = state.finish_order and state.finish_order[1]
    if not winner or not winner.name then return end
    local timeText = winner.time and (" (" .. KE.time.formatTime(winner.time) .. ")") or ""
    broadcast(string.format(T("[ХИТ+ФИНАЛ] Победитель: %s%s.", "[HEAT+FINAL] Winner: %s%s."), winner.name, timeText))
end

-- End the event after a logged final race (all finished or finish timeout).
local function finishHeatFinalEvent(reason, message)
    finalizeRaceResults(reason or "all_finished")
    KE.io.logRaceEnd(reason or "all_finished")
    state.phase = "finished"
    clearFinishDeadline()
    heatFinalBalanceOff()
    abilityOffToParticipants()
    MP.TriggerClientEvent(-1, "ke_stop", message or T("Гонка завершена!", "The race is over!"))
    broadcast(message or T("Гонка завершена!", "The race is over!"))
    announceHeatFinalWinner()
    state.heat_final = nil
    KE.trackVote.open()
    KE.writeStateJson()
end

-- End the event without a final. The heat race_end has already been logged
-- when this is called from finishHeatStage; the final-start guards call it
-- before any new race exists.
local function abortHeatFinal(reason)
    if KE_HEAT and KE_HEAT.scoreStandingHeat() then
        broadcast(T("Финал отменён — итог по отборочному заезду.", "The final is cancelled — the heat result stands."))
    end
    state.phase = "finished"
    clearFinishDeadline()
    heatFinalBalanceOff()
    abilityOffToParticipants()
    announceHeatFinalWinner()
    state.heat_final = nil
    MP.TriggerClientEvent(-1, "ke_stop", reason or T("Финал отменён.", "The final is cancelled."))
    if type(reason) == "string" and reason ~= "" then broadcast(reason) end
    KE.trackVote.open()
    KE.writeStateJson()
end

-- Called when the qualifying heat is over. Writes the heat result, picks the
-- finalists, and parks the event in a short intermission. The final itself is
-- launched from tickHeatFinalIntermission.
local function finishHeatStage(reason)
    local hf = state.heat_final
    if not hf or hf.stage ~= "heat" then return false end
    -- If fewer than two drivers finished, the final cannot run and the heat
    -- stands as the event result: score it like a final before finalizing.
    local heatFinishers = 0
    for _, p in pairs(state.participants) do
        if p.finished and not p.disq then heatFinishers = heatFinishers + 1 end
    end
    if heatFinishers < 2 then hf.heat_counts = true end
    hf.heat_race_id = state.race_id
    finalizeRaceResults(reason or "all_finished")
    KE.io.logRaceEnd(reason or "all_finished")
    -- Freeze the heat classification with durable UIDs before the intermission:
    -- disconnects/pid reuse must not remove or replace finalists in the
    -- standing heat result or race_amend.
    local heatSnapshot = {}
    for pid, p in pairs(state.participants or {}) do
        local uid = KE.uid.participantUid(pid, p)
        heatSnapshot[#heatSnapshot + 1] = {
            pid = pid, uid = uid,
            p = {
                name = p.name, uid = uid, finished = p.finished,
                finish_time = p.finish_time, finish_seq = p.finish_seq,
                place = p.place, resets = p.resets, penalty_sec = p.penalty_sec,
                score = p.score, cp_progress = p.cp_progress, cp_total = p.cp_total,
                dnf = p.dnf, disq = p.disq,
            },
        }
    end
    hf.heat_snapshot = heatSnapshot
    local rows = {}
    for pid, p in pairs(state.participants) do
        rows[#rows + 1] = { pid = pid, p = p }
    end
    table.sort(rows, function(a, b)
        local fa = a.p.finished and not a.p.disq
        local fb = b.p.finished and not b.p.disq
        if fa and fb then
            local pa, pb = tonumber(a.p.place), tonumber(b.p.place)
            if pa and pb and pa ~= pb then return pa < pb end
            local ta = tonumber(a.p.finish_time) or 1e9
            local tb = tonumber(b.p.finish_time) or 1e9
            if ta ~= tb then return ta < tb end
        elseif fa ~= fb then
            return fa
        end
        return tostring(a.pid) < tostring(b.pid)
    end)
    local planned = heatFinalPlannedSize(#rows)
    local qualifiers, qualifierSet, qualifierInfo, outNames = {}, {}, {}, {}
    for _, item in ipairs(rows) do
        local p = item.p
        if p.finished and not p.disq and #qualifiers < planned then
            qualifiers[#qualifiers + 1] = item.pid
            qualifierSet[item.pid] = true
            qualifierInfo[item.pid] = {
                uid = KE.uid.participantUid(item.pid, p),
                name = p.name or "",
            }
        else
            outNames[#outNames + 1] = p.name or ("ID " .. tostring(item.pid))
        end
    end
    hf.qualifiers = qualifiers
    hf.qualifier_set = qualifierSet
    hf.qualifier_snapshot = qualifierInfo
    hf.final_size = #qualifiers
    state.phase = "intermission"
    clearFinishDeadline()
    heatFinalBalanceOff()
    abilityOffToParticipants()
    MP.TriggerClientEvent(-1, "ke_stop", T("Отборочный заезд завершён.", "The qualifying race is over."))
    if #qualifiers < 2 then
        broadcast(T("Финал отменён: меньше двух финишировавших. Итог по отборочному заезду.", "Final cancelled: fewer than two finishers. The heat result stands."))
        announceHeatFinalWinner()
        state.heat_final = nil
        state.phase = "finished"
        KE.writeStateJson()
        return false
    end
    local qualifierNames = {}
    for _, pid in ipairs(qualifiers) do
        local p = state.participants[pid]
        qualifierNames[#qualifierNames + 1] = p and p.name or ("ID " .. tostring(pid))
    end
    broadcast(string.format(T("Отбор завершён. В финал прошли (%d): %s.", "Heat finished. Finalists (%d): %s."),
        #qualifiers, table.concat(qualifierNames, ", ")))
    if #outNames > 0 then
        broadcast(T("Вне финала: ", "Out of the final: ") .. table.concat(outNames, ", ") .. T(". Остаются в свободном руме.", ". They stay in free roam."))
    end
    hf.intermission_until = os.time() + KE.const.HEAT_FINAL_INTERMISSION_SEC
    hf.intermission_announced = {}
    broadcast(string.format(T("Финал стартует через %d сек.", "The final starts in %d sec."), KE.const.HEAT_FINAL_INTERMISSION_SEC))
    KE.writeStateJson()
    return true
end

local function startHeatFinalFinal()
    local hf = state.heat_final
    if not hf or hf.stage ~= "heat" then return false end
    local players = MP.GetPlayers() or {}
    local online = {}
    for _, pid in ipairs(hf.qualifiers or {}) do
        if players[pid] and KE_HEAT.qualifierIsOriginal(hf, pid) then
            online[#online + 1] = pid
        end
    end
    if #online < 2 then
        abortHeatFinal(T("Финал отменён: в игре меньше двух финалистов. Итог по отборочному заезду.", "Final cancelled: fewer than two finalists online. The heat result stands."))
        return false
    end
    local selection, starts, startByPid = {}, hf.starts or {}, nil
    local fallback
    for _, pid in ipairs(online) do
        selection[pid] = true
        if not fallback and starts[pid] then fallback = starts[pid] end
    end
    if not state.start_info then
        if not fallback then
            abortHeatFinal(T("Финал не запущен: нет стартовой точки. Включи общий рандом-старт.", "Final not started: no start point. Enable the shared random start."))
            return false
        end
        -- No shared grid: put each finalist back on their own heat-start spot.
        startByPid = {}
        for _, pid in ipairs(online) do
            startByPid[pid] = starts[pid] or fallback
        end
    end
    state.race_selection = selection
    local started = launchRaceWithStart(nil, nil, state.start_info, false, {
        stage = "final",
        keepCar = true,
        skipReady = true,
        startByPid = startByPid,
        raceFormat = hf.format or "heat_final",
    })
    if not started then
        abortHeatFinal(T("Финал не запущен: старт отменён.", "Final not started: the start was cancelled."))
    end
    return started
end

local function tickHeatFinalIntermission()
    if state.phase ~= "intermission" then return end
    local hf = state.heat_final
    if not hf then
        state.phase = "idle"
        return
    end
    local now = os.time()
    local left = (hf.intermission_until or now) - now
    if left > 0 then
        hf.intermission_announced = hf.intermission_announced or {}
        for _, sec in ipairs({ 5, 3, 1 }) do
            if left <= sec and not hf.intermission_announced[sec] then
                hf.intermission_announced[sec] = true
                broadcast(string.format(T("Финал через %d сек.", "Final in %d sec."), sec))
            end
        end
        return
    end
    startHeatFinalFinal()
end

-- reasonCode keeps race_end.reason stable and language-independent: timeouts
-- send "timeout", every manual stop (player, dashboard, console, empty grid)
-- sends "stopped". The human text stays in `reason`.
local function stopRace(reason, reasonCode)
    local wasActive = (state.phase ~= "idle")
    local wasReady = (state.phase == "ready")
    local wasRacing = (state.phase == "racing")
    local wasDeferred = state.race_log_deferred == true
    local voteSnap = nil
    if wasActive and wasRacing and reasonCode == "timeout" then
        voteSnap = KE.trackVote.snapshot()
    end
    if wasActive and not wasDeferred then
        finalizeRaceResults(reasonCode == "timeout" and "timeout" or "stopped")
        KE.io.logRaceEnd(reasonCode == "timeout" and "timeout" or "stopped")
    end
    state.race_log_deferred = false
    state.rally_retry = nil
    state.route_retry = nil
    state.drag_dist = nil
    state.derby_hit_pairs = {}
    if KE.clearCarSelection then KE.clearCarSelection(true) elseif KE.carPick then KE.carPick.clear(true) end
    KE.clearReadyCheck(true, wasReady)
    -- Clear catch-up/leader assist on every client that was on the grid so a
    -- stale chase tag does not survive into the next free-roam session.
    if moduleFlags.powerups then
        for pid in pairs(state.participants) do
            MP.TriggerClientEvent(pid, "ke_balance", "off|0|0|0")
        end
    end
    state.phase = "idle"
    abilityOffToParticipants()
    state.countdown_left = 0
    state.countdown_announced = {}
    state.pending_start_race = nil
    state.pending_random_race = nil
    state.pending_drag = nil
    state.map_vote_pending = nil
    state.race_proposal_pending = nil
    KE.duel.duelCancelAllInvites()
    if KE.closeProposal then KE.closeProposal(nil, true) end
    KE.trackVote.hide()
    state.heat_final = nil
    if KE_TRACK and KE_TRACK.clearRace then KE_TRACK.clearRace() end
    state.participants = {}
    if moduleFlags.powerups then state.taken_powerups = {} end
    state.prepare_payloads = {}
    state.race_selection = nil
    state.countdown_selection = nil
    state.start_info = nil
    state.race_next_slot = 0
    state.finish_order = {}
    if state.mode == "derby" then state.mode = "race" end
    clearFinishDeadline()
    -- A night/dynasty event may still be running: keep its track retry state
    -- alive so the next tick can re-send it after ke_stop cleared the client.
    if KE.duelState.active then
        KE.duel.stopDuel(reason or T("Заезд остановлен", "Race stopped"))
    end
    MP.TriggerClientEvent(-1, "ke_stop", reason or T("Заезд остановлен", "Race stopped"))
    if voteSnap then KE.trackVote.activate(voteSnap) end
    if wasActive then
        broadcast(reason or T("Заезд завершён.", "The race is finished."))
    end
    KE.writeStateJson()
end

-- Route builders reject impossible starts before GO: ring without a simple
-- 600-2000 m loop, sprint shorter than the class minimum, rally outside the
-- stage limits or with a bad finish. During countdown the server cancels the
-- start with a clear chat message; clients receive ke_stop and unfreeze.
function ke_cancelRouteStart(playerID, expected, message)
    if state.phase ~= "countdown" then return end
    if not state.participants[playerID] then return end
    local ok = false
    if expected == "sprint" then
        ok = (state.race_format == "sprint" or state.race_format == "heat_final")
    else
        ok = (state.race_format == expected)
    end
    if not ok then return end
    local part = state.participants[playerID]
    if part and part.late_join then
        state.participants[playerID] = nil
        state.prepare_payloads[playerID] = nil
        MP.TriggerClientEvent(playerID, "ke_stop", message or T("Заезд отменён для тебя.", "Race cancelled for you."))
        broadcast(string.format(T("%s не прошёл проверку маршрута и остался в свободном руме.",
            "%s failed the route check and stays in free roam."), part.name or ("ID " .. tostring(playerID))))
        if next(state.participants) == nil then
            if expected == "rally" then KE_RALLY.restoreSavedFinish(state.rally_retry) end
            stopRace(message, "stopped")
        else
            KE.writeStateJson()
        end
        return
    end
    if expected == "rally" then KE_RALLY.restoreSavedFinish(state.rally_retry) end
    stopRace(message, "stopped")
end

local function routeCancelText(expectedFormat, detail)
    if expectedFormat == "ring" then
        return T("Кольцо недоступно: на карте нет простой замкнутой петли 600–2000 м. Заезд отменён.",
                "Ring unavailable: the map has no simple 600–2000 m closed loop. Race cancelled.")
            .. detail
    elseif expectedFormat == "drag" then
        return T("Драг отменён: прямая дорога не найдена.", "Drag cancelled: no straight road was found.")
            .. detail
    end
    if state.race_format == "heat_final" then
        return T("Хит+финал отменён: трасса слишком короткая или маршрут не построен",
                "Heat+final cancelled: the track is too short or the route failed") .. detail .. "."
    end
    return T("Спринт отменён: трасса слишком короткая", "Sprint cancelled: the track is too short")
        .. detail .. "."
end

function ke_onRingUnavailable(playerID, data)
    local why = tostring(data or ""):gsub("[|\r\n]", " "):sub(1, 60)
    if state.phase == "countdown" and state.race_format == "ring"
        and KE_ROUTE and KE_ROUTE.onUnavailable(playerID, "ring", why) then
        return
    end
    ke_cancelRouteStart(playerID, "ring",
        routeCancelText("ring", why ~= "" and (" [" .. why .. "]") or ""))
end

function ke_onSprintUnavailable(playerID, data)
    local len, need = tostring(data or ""):match("^([%d%.]+)|(%d+)$")
    local detail = ""
    if tonumber(len) and tonumber(need) then
        detail = string.format(T(" (%.0f м, нужно минимум %s м)", " (%.0f m, minimum %s m)"),
            tonumber(len), tostring(need))
    end
    if state.phase == "countdown" and (state.race_format == "sprint" or state.race_format == "heat_final")
        and KE_ROUTE and KE_ROUTE.onUnavailable(playerID, "sprint", tostring(data or ""), tonumber(need)) then
        return
    end
    ke_cancelRouteStart(playerID, "sprint", routeCancelText("sprint", detail))
end

-- ================= RALLY LAUNCH RETRY / LIBRARY FALLBACK =================
-- Rally is validated by the client after ke_prepare. A bad random start or
-- finish must not cancel the event while a usable library stage exists. The
-- context lives on state.rally_retry (no extra top-level locals).
KE_RALLY = {}
KE_RALLY.MAX_ATTEMPTS = 2
KE.rally = KE_RALLY

function KE_RALLY.validSurface(surface)
    if surface == "gravel" or surface == "asphalt" then return surface end
    return nil
end

function KE_RALLY.resetForStart(allowRepair, radius, surface, randomStart, selection)
    local cur = state.finish
    local saved = nil
    if type(cur) == "table" then
        saved = { x = cur.x, y = cur.y, z = cur.z, radius = cur.radius, label = cur.label }
    end
    state.rally_retry = {
        allow_repair = allowRepair,
        radius = radius,
        surface = KE_RALLY.validSurface(surface),
        random_start = randomStart,
        attempts = 0,
        fallback_used = false,
        avoid = {},
        selection = selection,
        skip_ready = false,
        saved_finish = saved,
        saved_finish_radius = state.finish_radius,
        saved_finish_captured = true,
    }
    return state.rally_retry
end

function KE_RALLY.restoreSavedFinish(retry)
    if not retry or not retry.saved_finish_captured then return end
    retry.saved_finish_captured = false
    state.finish = retry.saved_finish
    state.finish_radius = retry.saved_finish_radius
    if state.finish then
        saveFinishPoint()
    else
        os.remove(KE.files.FINISH_FILE)
    end
end

function KE_RALLY.ensureContext(allowRepair, radius, surface, randomStart, selection)
    local r = state.rally_retry
    if not r then
        return KE_RALLY.resetForStart(allowRepair, radius, surface, randomStart, selection)
    end
    if type(r.avoid) ~= "table" then r.avoid = {} end
    if r.attempts == nil then r.attempts = 0 end
    r.allow_repair = allowRepair
    if radius ~= nil then r.radius = radius end
    local surf = KE_RALLY.validSurface(surface)
    if surf then r.surface = surf end
    if selection ~= nil and r.selection == nil then r.selection = selection end
    return r
end

function KE_RALLY.addAvoid(retry, finish)
    if not retry or not finish then return end
    local x, y = tonumber(finish.x), tonumber(finish.y)
    if not x or not y or x ~= x or y ~= y then return end
    retry.avoid = retry.avoid or {}
    if KE_TRACK and KE_TRACK.addAvoidPoint then
        KE_TRACK.addAvoidPoint(retry.avoid, x, y)
    end
end

function KE_RALLY.finishAvoid(retry, pending, mode)
    local parts = {}
    local base = KE_TRACK.avoidForRace("finish", pending, mode)
    if type(base) == "string" and base ~= "" then
        base = base:match("^avoid=(.*)$") or base
        if base ~= "" then parts[#parts + 1] = base end
    end
    for _, p in ipairs((retry and retry.avoid) or {}) do
        if #parts >= 48 then break end
        parts[#parts + 1] = string.format("%.1f:%.1f", p.x, p.y)
    end
    if #parts == 0 then return "" end
    return "avoid=" .. table.concat(parts, ";")
end

function KE_RALLY.abortCountdown(savedSel)
    if moduleFlags.powerups then
        for pid in pairs(state.participants or {}) do
            MP.TriggerClientEvent(pid, "ke_balance", "off|0|0|0")
        end
    end
    if abilityOffToParticipants then abilityOffToParticipants() end
    -- Retry launches reuse the chosen cars; only hide any dangling picker.
    if KE.clearCarSelection then KE.clearCarSelection(true, true) elseif KE.carPick then KE.carPick.clear(true, true) end
    KE.clearReadyCheck(true, false)
    state.phase = "idle"
    state.countdown_left = 0
    state.countdown_announced = {}
    state.pending_start_race = nil
    state.pending_random_race = nil
    state.pending_drag = nil
    state.map_vote_pending = nil
    state.race_proposal_pending = nil
    KE.duel.duelCancelAllInvites()
    if KE.closeProposal then KE.closeProposal(nil, true) end
    state.heat_final = nil
    if KE_TRACK and KE_TRACK.clearRace then KE_TRACK.clearRace() end
    state.participants = {}
    if moduleFlags.powerups then state.taken_powerups = {} end
    state.prepare_payloads = {}
    state.countdown_selection = nil
    state.start_info = nil
    state.race_next_slot = 0
    state.finish_order = {}
    state.results_finalized = false
    state.race_log_deferred = false
    clearFinishDeadline()
    if savedSel ~= nil then state.race_selection = savedSel end
    MP.TriggerClientEvent(-1, "ke_stop", "")
    KE.writeStateJson()
end

function KE_RALLY.cancel(why)
    why = tostring(why or ""):gsub("[|\r\n]", " "):sub(1, 60)
    local msg = T("Ралли отменено: этап не прошёл проверку длины/финиша/покрытия",
        "Rally cancelled: the stage failed the length/finish/surface check")
        .. (why ~= "" and (" [" .. why .. "]") or "") .. "."
    local retry = state.rally_retry
    state.rally_retry = nil
    KE_RALLY.restoreSavedFinish(retry)
    state.pending_random_race = nil
    state.pending_start_race = nil
    state.pending_drag = nil
    state.race_selection = nil
    state.countdown_selection = nil
    if state.phase == "ready" or state.phase == "countdown" then
        KE_RALLY.abortCountdown(nil)
    end
    if KE.clearCarSelection then KE.clearCarSelection(true) elseif KE.carPick then KE.carPick.clear(true) end
    state.race_log_deferred = false
    broadcast(msg)
    KE.writeStateJson()
end

function KE_RALLY.tryLibrary(retry, allowRepair, radius, skipReady, savedSel)
    if not retry or not KE_TRACK or not KE_TRACK.selectForRace then return false end
    local surface = KE_RALLY.validSurface(retry.surface)
        or KE_RALLY.validSurface(state.rally_surface) or "gravel"
    local selection = KE_TRACK.selectForRace("rally", surface, true)
    if not selection then return false end
    local prevFinish = state.finish
    local prevSurface = state.rally_surface
    local prevPending = state.pending_library_track
    retry.fallback_used = true
    retry.surface = surface
    if savedSel ~= nil then
        retry.selection = savedSel
        state.race_selection = savedSel
    end
    state.rally_surface = surface
    local startInfo = KE_TRACK.applySelection(selection, "rally")
    -- Only an in-countdown retry keeps the chosen car and frozen pick mode.
    -- A fresh launch that falls back to a library track is not a retry: it
    -- must use the current car_pick_mode and roll/vote/pick a new car.
    local opts = { raceFormat = "rally" }
    if skipReady then
        opts.skipReady = true
        opts.skipCarPick = true
    end
    local started = launchRaceWithStart(allowRepair, radius, startInfo, false, opts)
    if not started then
        state.finish = prevFinish
        state.rally_surface = prevSurface
        state.pending_library_track = prevPending
        return false
    end
    return true
end

function KE_RALLY.requestRetryFinish(retry, pickerPid, why)
    if not retry then
        KE_RALLY.cancel(why or "no_stage")
        return false
    end
    retry.attempts = (retry.attempts or 0) + 1
    if retry.attempts > KE_RALLY.MAX_ATTEMPTS then
        KE_RALLY.cancel(why or "no_stage")
        return false
    end
    local surface = KE_RALLY.validSurface(retry.surface)
        or KE_RALLY.validSurface(state.rally_surface) or "gravel"
    retry.surface = surface
    KE_RALLY.addAvoid(retry, state.finish)
    state.rally_surface = surface
    if retry.selection ~= nil then state.race_selection = retry.selection end
    local mode = (surface == "asphalt") and "rally_asphalt" or "rally_gravel"
    local pending = {
        allow_repair = retry.allow_repair,
        radius = retry.radius,
        race_format = "rally",
        derby = false,
        random_start = retry.random_start,
        skip_format_pick = true,
        surface = surface,
        deadline = os.time() + 4,
        rally_retry = true,
    }
    pending.finish_avoid = KE_RALLY.finishAvoid(retry, pending, mode)
    state.pending_random_race = pending
    -- A retry must look beyond the usual 700-3200 m window: after finishing
    -- a previous race on far asphalt the valid pure dirt finishes may sit
    -- elsewhere on the map.
    if not requestRandomFinish(pickerPid, mode, 0, 100000) then
        state.pending_random_race = nil
        KE_RALLY.cancel(why or "no_finish")
        return false
    end
    KE.writeStateJson()
    if surface == "asphalt" then
        broadcast(T("Ралли: ищу другой асфальтовый финиш...", "Rally: looking for another asphalt finish..."))
    else
        broadcast(T("Ралли: ищу другой проселочный финиш...", "Rally: looking for another dirt finish..."))
    end
    return true
end

function KE_RALLY.onStartNone(playerID, pr)
    local r = KE_RALLY.ensureContext(pr.allow_repair, pr.radius, state.rally_surface,
        nil, state.race_selection)
    r.reporter_pid = playerID
    if not r.fallback_used
        and KE_RALLY.tryLibrary(r, pr.allow_repair, pr.radius, false, state.race_selection) then
        broadcast(T("Ралли: для случайного финиша не нашлось валидного старта — беру готовую трассу из библиотеки.",
            "Rally: no valid start for the random finish — using a ready library track."))
        return
    end
    KE_RALLY.addAvoid(r, state.finish)
    KE_RALLY.requestRetryFinish(r, playerID, "start_not_found")
end

function KE_RALLY.onCountdownUnavailable(playerID, why)
    local r = state.rally_retry
    if not r then
        ke_cancelRouteStart(playerID, "rally",
            T("Ралли отменено: этап не прошёл проверку длины/финиша/покрытия",
              "Rally cancelled: the stage failed the length/finish/surface check")
            .. (why ~= "" and (" [" .. why .. "]") or "") .. ".")
        return
    end
    local savedSel = r.selection or state.countdown_selection or state.race_selection
    if savedSel ~= nil then r.selection = savedSel end
    KE_RALLY.abortCountdown(savedSel)
    r.skip_ready = true
    if not r.fallback_used
        and KE_RALLY.tryLibrary(r, r.allow_repair, r.radius, true, savedSel) then
        r.suppress_tick = KE.rt.tickCounter
        r.suppress_clock = os.clock()
        broadcast(T("Ралли: этап отклонён", "Rally: stage rejected")
            .. (why ~= "" and (" [" .. why .. "]") or "")
            .. T(" — беру готовую трассу из библиотеки.", " — using a ready library track."))
        return
    end
    KE_RALLY.addAvoid(r, state.finish)
    KE_RALLY.requestRetryFinish(r, playerID, why)
    r.suppress_tick = KE.rt.tickCounter
    r.suppress_clock = os.clock()
end

function ke_onRallyUnavailable(playerID, data)
    local why = tostring(data or ""):gsub("[|\r\n]", " "):sub(1, 60)
    if state.phase == "countdown" and state.race_format == "rally" then
        local latePart = state.participants[playerID]
        if latePart and latePart.late_join then
            ke_cancelRouteStart(playerID, "rally",
                T("Ралли отменено: этап не прошёл проверку длины/финиша/покрытия",
                  "Rally cancelled: the stage failed the length/finish/surface check")
                .. (why ~= "" and (" [" .. why .. "]") or "") .. ".")
            return
        end
        local r = state.rally_retry
        if r and state.participants[playerID] then
            if r.suppress_tick == KE.rt.tickCounter
                and (os.clock() - (r.suppress_clock or 0)) < 0.05 then
                return
            end
            if r.reporter_pid ~= nil and playerID ~= r.reporter_pid then return end
            KE_RALLY.onCountdownUnavailable(playerID, why)
            return
        end
    end
    ke_cancelRouteStart(playerID, "rally",
        T("Ралли отменено: этап не прошёл проверку длины/финиша/покрытия",
          "Rally cancelled: the stage failed the length/finish/surface check")
        .. (why ~= "" and (" [" .. why .. "]") or "") .. ".")
end

-- ================= SPRINT / HEAT_FINAL / RING / DRAG RETRY =================
-- These formats are also validated by the client in ke_prepare. A rejected
-- start/route must not leave the event dead: retry a new picker candidate and
-- fall back to an enabled library track of the same format (even while the
-- bucket is below tracks_max). The context lives on state.route_retry.
KE_ROUTE = {}
KE_ROUTE.MAX_ATTEMPTS = 2

function KE_ROUTE.supported(fmt)
    return fmt == "sprint" or fmt == "heat_final" or fmt == "ring" or fmt == "drag"
end

function KE_ROUTE.resetForStart(fmt, allowRepair, radius, randomStart, derby, selection)
    state.route_retry = {
        format = fmt,
        allow_repair = allowRepair,
        radius = radius,
        random_start = randomStart,
        derby = derby,
        selection = selection,
        attempts = 0,
        fallback_used = false,
        avoid = {},
        skip_ready = false,
        min_len = nil,
    }
    return state.route_retry
end

function KE_ROUTE.addAvoid(retry, finish)
    if not retry or not finish then return end
    local x, y = tonumber(finish.x), tonumber(finish.y)
    if not x or not y or x ~= x or y ~= y then return end
    retry.avoid = retry.avoid or {}
    if KE_TRACK and KE_TRACK.addAvoidPoint then
        KE_TRACK.addAvoidPoint(retry.avoid, x, y)
    end
end

function KE_ROUTE.avoidPayload(retry)
    local parts = {}
    for _, p in ipairs((retry and retry.avoid) or {}) do
        if #parts >= 48 then break end
        parts[#parts + 1] = string.format("%.1f:%.1f", p.x, p.y)
    end
    if #parts == 0 then return nil end
    return "avoid=" .. table.concat(parts, ";")
end

function KE_ROUTE.message(fmt, why, retry)
    local detail = ""
    if why and why ~= "" then
        detail = " [" .. tostring(why):gsub("[|\r\n]", " "):sub(1, 60) .. "]"
    end
    if fmt == "ring" then
        return (retry and T("Кольцо недоступно: нет валидной петли", "Ring unavailable: no valid loop")
            or T("Кольцо недоступно: на карте нет простой замкнутой петли 600–2000 м. Заезд отменён.",
                "Ring unavailable: the map has no simple 600–2000 m closed loop. Race cancelled."))
            .. detail .. "."
    elseif fmt == "drag" then
        return (retry and T("Драг отменён: прямая отклонена", "Drag cancelled: straight rejected")
            or T("Драг отменён: прямая дорога не найдена.", "Drag cancelled: no straight road was found."))
            .. detail .. "."
    elseif fmt == "heat_final" then
        return (retry and T("Хит+финал отменён: трасса отклонена", "Heat+final cancelled: route rejected")
            or T("Хит+финал отменён: трасса слишком короткая или маршрут не построен",
                "Heat+final cancelled: the track is too short or the route failed"))
            .. detail .. "."
    end
    return (retry and T("Спринт отменён: трасса отклонена", "Sprint cancelled: route rejected")
        or T("Спринт отменён: трасса слишком короткая", "Sprint cancelled: the track is too short"))
        .. detail .. "."
end

function KE_ROUTE.tryLibrary(retry, allowRepair, radius, skipReady, savedSel, minLen)
    if not retry or not KE_TRACK or not KE_TRACK.selectForRace then return false end
    local fmt = retry.format
    if not KE_ROUTE.supported(fmt) then return false end
    local selection = KE_TRACK.selectForRace(fmt, nil, true, minLen or retry.min_len)
    if not selection then return false end
    local prevFinish = state.finish
    local prevRadius = state.finish_radius
    local prevFinishLabel = prevFinish and prevFinish.label or nil
    local prevPending = state.pending_library_track
    local prevFormat = state.race_format
    retry.fallback_used = true
    if savedSel ~= nil then
        retry.selection = savedSel
        state.race_selection = savedSel
    end
    local startInfo = KE_TRACK.applySelection(selection, fmt)
    if fmt == "drag" then state.drag_dist = selection.parsed.length end
    local opts = { raceFormat = fmt, routeContinue = true, skipCarPick = true }
    if skipReady then opts.skipReady = true end
    local started = launchRaceWithStart(retry.allow_repair, retry.radius, startInfo, retry.derby, opts)
    if not started then
        state.finish = prevFinish
        state.finish_radius = prevRadius
        if prevFinish and prevFinishLabel then prevFinish.label = prevFinishLabel end
        state.pending_library_track = prevPending
        state.race_format = prevFormat
        return false
    end
    return true
end

function KE_ROUTE.requestRetry(r, pickerPid, why)
    if not r then return false end
    r.attempts = (r.attempts or 0) + 1
    if r.attempts > KE_ROUTE.MAX_ATTEMPTS then return false end
    local fmt = r.format
    local players = MP.GetPlayers() or {}
    local selection = r.selection or state.race_selection
    if selection then r.selection = selection end
    if fmt == "drag" then
        local order = pickOrder(players, selection)
        if #order == 0 then return false end
        r.pending_retry = true
        state.pending_drag = {
            allow_repair = r.allow_repair,
            radius = r.radius,
            race_format = "drag",
            asked_pid = order[1],
            candidates = order,
            candidate_index = 1,
            deadline = os.time() + 4,
            route_retry = true,
        }
        local dragSeq = KE_TRACK.nextPickSeq(state.pending_drag)
        MP.TriggerClientEvent(order[1], "ke_race_format", "drag")
        MP.TriggerClientEvent(order[1], "ke_pick_drag", "seq=" .. tostring(dragSeq))
        broadcast(T("Драг: ищу другую прямую дорогу...", "Drag: looking for another straight road..."))
        KE.writeStateJson()
        return true
    end
    r.pending_retry = true
    state.pending_random_race = {
        allow_repair = r.allow_repair,
        radius = r.radius,
        race_format = fmt,
        derby = r.derby == true,
        random_start = r.random_start,
        skip_format_pick = true,
        route_retry = true,
        finish_avoid = KE_ROUTE.avoidPayload(r),
        deadline = os.time() + 4,
    }
    local mode = (fmt == "ring") and "ring" or "auto"
    if not requestRandomFinish(pickerPid, mode, 700, 3200) then
        state.pending_random_race = nil
        return false
    end
    KE.writeStateJson()
    if fmt == "ring" then
        broadcast(T("Кольцо: ищу другой финиш на петле...", "Ring: looking for another loop finish..."))
    elseif fmt == "heat_final" then
        broadcast(T("Хит+финал: ищу другую трассу...", "Heat+final: looking for another route..."))
    else
        broadcast(T("Спринт: ищу другую трассу...", "Sprint: looking for another route..."))
    end
    return true
end

function KE_ROUTE.onUnavailable(playerID, expectedFormat, why, minLen)
    if state.phase ~= "countdown" then return false end
    local latePart = state.participants[playerID]
    if latePart and latePart.late_join then
        ke_cancelRouteStart(playerID, expectedFormat, KE_ROUTE.message(expectedFormat, why, false))
        return true
    end
    if state.heat_final and state.heat_final.stage == "final" then
        ke_cancelRouteStart(playerID, expectedFormat, KE_ROUTE.message(expectedFormat, why, false))
        return true
    end
    local r = state.route_retry
    if not r then return false end
    local matches = false
    if expectedFormat == "sprint" then
        matches = (r.format == "sprint" or r.format == "heat_final")
            and (state.race_format == "sprint" or state.race_format == "heat_final")
    else
        matches = (r.format == expectedFormat and state.race_format == expectedFormat)
    end
    if not matches then return false end
    if not state.participants[playerID] then return false end
    if r.suppress_tick == KE.rt.tickCounter
        and (os.clock() - (r.suppress_clock or 0)) < 0.05 then
        return true
    end
    if minLen and minLen > (r.min_len or 0) then r.min_len = minLen end
    local savedSel = r.selection or state.countdown_selection or state.race_selection
    if savedSel ~= nil then r.selection = savedSel end
    -- Close the aborted countdown history pair unless logging was deferred.
    if state.race_logged_active and not state.race_log_deferred then
        finalizeRaceResults("stopped")
        KE.io.logRaceEnd("stopped")
    end
    KE_RALLY.abortCountdown(savedSel)
    r.skip_ready = true
    r.pending_retry = false
    if not r.fallback_used
        and KE_ROUTE.tryLibrary(r, r.allow_repair, r.radius, true, savedSel, r.min_len) then
        r.suppress_tick = KE.rt.tickCounter
        r.suppress_clock = os.clock()
        broadcast(KE_ROUTE.message(r.format, why, true)
            .. T(" — беру готовую трассу из библиотеки.", " — using a ready library track."))
        return true
    end
    KE_ROUTE.addAvoid(r, state.finish)
    if KE_ROUTE.requestRetry(r, playerID, why) then
        r.suppress_tick = KE.rt.tickCounter
        r.suppress_clock = os.clock()
        broadcast(KE_ROUTE.message(r.format, why, true)
            .. T(" — ищу другой вариант.", " — looking for another option."))
        return true
    end
    state.route_retry = nil
    broadcast(KE_ROUTE.message(r.format, why, false))
    KE.writeStateJson()
    return true
end

function KE_ROUTE.askFinishCandidate(pr, pid)
    if not pr or not pid then return false end
    pr.asked_pid = pid
    pr.deadline = os.time() + 4
    local seq = KE_TRACK.nextPickSeq(pr)
    local fmt = pr.race_format or state.configured_format or state.race_format or "sprint"
    MP.TriggerClientEvent(pid, "ke_race_format", fmt)
    if fmt == "rally" then
        local surface = pr.surface or state.rally_surface or "gravel"
        MP.TriggerClientEvent(pid, "ke_rally_surface", surface)
    end
    MP.TriggerClientEvent(pid, "ke_pick_random_finish",
        KE_TRACK.finishPickPayload(pr.request_mode or "auto",
            tonumber(pr.request_min) or 700, tonumber(pr.request_max) or 3200,
            pr.finish_avoid, seq))
    return true
end

function KE_ROUTE.advanceFinish(pr)
    if not pr then return false end
    local cands = pr.candidates or {}
    local idx = tonumber(pr.candidate_index) or 1
    if idx < #cands then
        pr.candidate_index = idx + 1
        return KE_ROUTE.askFinishCandidate(pr, cands[idx + 1])
    end
    return false
end

function KE_ROUTE.tryLibraryNoRace(fmt, allowRepair, radius, minLen)
    if not KE_TRACK or not KE_TRACK.selectForRace then return false end
    local selection = KE_TRACK.selectForRace(fmt, nil, true, minLen)
    if not selection then return false end
    local startInfo = KE_TRACK.applySelection(selection, fmt)
    if fmt == "drag" then state.drag_dist = selection.parsed.length end
    return launchRaceWithStart(allowRepair, radius, startInfo, false,
        { raceFormat = fmt })
end

function KE_ROUTE.finishExhausted(pending, why)
    if not pending then return end
    if pending.rally_retry or pending.race_format == "rally" then
        state.pending_random_race = nil
        local r = state.rally_retry
        if not r then
            r = KE_RALLY.ensureContext(pending.allow_repair, pending.radius,
                pending.surface or state.rally_surface, pending.random_start, state.race_selection)
        end
        r.reporter_pid = pending.asked_pid
        if not r.fallback_used
            and KE_RALLY.tryLibrary(r, pending.allow_repair, pending.radius, false, state.race_selection) then
            broadcast(T("Ралли: для случайного финиша не нашлось валидного варианта — беру готовую трассу из библиотеки.",
                "Rally: no valid finish was found — using a ready library track."))
            return
        end
        KE_RALLY.addAvoid(r, state.finish)
        KE_RALLY.requestRetryFinish(r, pending.asked_pid, why or "finish_timeout")
        return
    end
    if pending.route_retry then
        local r = state.route_retry
        if r and not r.fallback_used
            and KE_ROUTE.tryLibraryNoRace(r.format, pending.allow_repair, pending.radius, r.min_len) then
            r.pending_retry = false
            if state.route_retry then
                state.route_retry.fallback_used = true
                state.route_retry.attempts = r.attempts or 0
            end
            broadcast(KE_ROUTE.message(r.format, why, true)
                .. T(" — беру готовую трассу из библиотеки.", " — using a ready library track."))
            return
        end
        state.route_retry = nil
        broadcast(KE_ROUTE.message(pending.race_format, why, false))
        KE.writeStateJson()
        return
    end
    if pending.race_format == "ring" then
        if KE_ROUTE.tryLibraryNoRace("ring", pending.allow_repair, pending.radius, nil) then
            broadcast(T("Кольцо: беру готовую петлю из библиотеки.", "Ring: using a ready loop from the library."))
            return
        end
        broadcast(KE_ROUTE.message("ring", why or "no_loop", false))
        KE.writeStateJson()
        return
    end
    if state.finish then
        broadcast(T("Случайный финиш не выбран — стартуем с текущей точки.", "No random finish picked — starting from the current point."))
        local raceFormat = pending.race_format
        startRace(pending.allow_repair, pending.radius, pending.random_start, pending.derby,
            pending.skip_format_pick or raceFormat == "rally" or raceFormat == "ring"
                or (state.configured_format or state.race_format) == "rally"
                or (state.configured_format or state.race_format) == "ring",
            raceFormat, true)
    else
        broadcast(T("Клиент не смог выбрать точку финиша — запуск отменён.", "The client could not pick a finish point — launch cancelled."))
        KE.writeStateJson()
    end
end

function KE_ROUTE.advanceStart(pr)
    if not pr then return false end
    local cands = pr.candidates or {}
    local idx = tonumber(pr.candidate_index) or 1
    if idx < #cands then
        pr.candidate_index = idx + 1
        pr.asked_pid = cands[idx + 1]
        pr.deadline = os.time() + 4
        local seq = KE_TRACK.nextPickSeq(pr)
        local fmt = pr.race_format or state.configured_format or state.race_format or "sprint"
        MP.TriggerClientEvent(pr.asked_pid, "ke_race_format", fmt)
        if fmt == "rally" then
            local surface = (state.rally_retry and state.rally_retry.surface)
                or state.rally_surface or "gravel"
            MP.TriggerClientEvent(pr.asked_pid, "ke_rally_surface", surface)
        end
        MP.TriggerClientEvent(pr.asked_pid, "ke_pick_random_start",
            KE_TRACK.startPickPayload(state.finish, pr.start_avoid, seq))
        return true
    end
    return false
end

-- Shared fallback for a failed start picker (NONE, invalid coordinates,
-- disconnect or timeout) in non-rally formats. Tries the next candidate and,
-- when nobody is left, starts from the current positions with a clear message.
function KE_ROUTE.startFallback(pr, note, playerID)
    if not pr then return false end
    local fmt = pr.race_format or state.configured_format or state.race_format or "sprint"
    if fmt == "rally" then
        state.pending_start_race = nil
        KE_RALLY.onStartNone(playerID or pr.asked_pid or 0, pr)
        return true
    end
    pr.asked_pid = nil
    if state.finish and KE_ROUTE.advanceStart(pr) then
        state.pending_start_race = pr
        KE.writeStateJson()
        return true
    end
    state.pending_start_race = nil
    local started = launchRaceWithStart(pr.allow_repair, pr.radius, nil, pr.derby,
        pr.race_format and { raceFormat = pr.race_format } or nil)
    if started then
        if note == "none" then
            MP.SendChatMessage(-1, T("[Кунецка] Общий старт не выбран — стартуем с текущих позиций.",
                "[Kunetska] No shared start was picked — starting from current positions."))
        elseif note == "invalid" then
            MP.SendChatMessage(-1, T("[Кунецка] Клиент прислал неверный выбор старта — стартуем с текущих позиций.",
                "[Kunetska] The client sent an invalid start pick — starting from current positions."))
        elseif note == "left" then
            broadcast(T("Клиент выбора старта вышел — старт с текущих позиций.",
                "The start picker left — starting from current positions."))
        else
            MP.SendChatMessage(-1, T("[Кунецка] Клиент не ответил на выбор старта — стартовали с текущих позиций.",
                "[Kunetska] The client did not answer the start pick — starting from current positions."))
        end
    end
    return started
end

function KE_ROUTE.advanceDrag(pr)
    if not pr then return false end
    local cands = pr.candidates or {}
    local idx = tonumber(pr.candidate_index) or 1
    if idx < #cands then
        pr.candidate_index = idx + 1
        pr.asked_pid = cands[idx + 1]
        pr.deadline = os.time() + 4
        local seq = KE_TRACK.nextPickSeq(pr)
        MP.TriggerClientEvent(pr.asked_pid, "ke_race_format", "drag")
        MP.TriggerClientEvent(pr.asked_pid, "ke_pick_drag", "seq=" .. tostring(seq))
        return true
    end
    return false
end

function KE_ROUTE.cancelPending(reason, silent)
    local pending = state.pending_random_race
    state.pending_random_race = nil
    state.pending_start_race = nil
    state.pending_drag = nil
    if pending and pending.route_retry and not silent then
        broadcast(KE_ROUTE.message(pending.race_format, reason, false))
    elseif reason == "expired" then
        state.route_retry = nil
        return true
    end
    return pending ~= nil
end

function ke_onDragUnavailable(playerID, data)
    local why = tostring(data or ""):gsub("[|\r\n]", " "):sub(1, 60)
    if state.phase == "countdown" and state.race_format == "drag" then
        if KE_ROUTE.onUnavailable(playerID, "drag", why) then return end
    end
    ke_cancelRouteStart(playerID, "drag",
        T("Драг отменён: прямая не прошла проверку.", "Drag cancelled: the straight failed validation.")
        .. (why ~= "" and (" [" .. why .. "]") or "") .. ".")
end

local function checkAllFinished()
    if state.phase ~= "racing" then return end
    local activeCount = 0
    local doneCount = 0
    for _, p in pairs(state.participants) do
        activeCount = activeCount + 1
        if p.finished or p.disq then
            doneCount = doneCount + 1
        end
    end
    if activeCount == 0 then
        stopRace(T("Все участники вышли.", "All participants left."), "stopped")
        return
    end
    if doneCount >= activeCount then
        if state.heat_final then
            if state.heat_final.stage == "heat" then
                finishHeatStage("all_finished")
            else
                finishHeatFinalEvent("all_finished",
                    state.heat_final.stage == "final" and T("Финал завершён!", "The final is over!") or T("Заезд завершён!", "The race is over!"))
            end
            return
        end
        finalizeRaceResults("all_finished")
        KE.io.logRaceEnd("all_finished")
        state.phase = "finished"
        clearFinishDeadline()
        if moduleFlags.powerups then
            for pid in pairs(state.participants) do
                MP.TriggerClientEvent(pid, "ke_balance", "off|0|0|0")
            end
        end
        abilityOffToParticipants()
        MP.TriggerClientEvent(-1, "ke_stop", T("Все финишировали!", "Everyone finished!"))
        broadcast(T("Все участники завершили заезд!", "All participants finished the race!"))
        KE.trackVote.open()
        KE.writeStateJson()
    end
end

-- Post-first-finish limit. The clock starts when the first participant
-- finishes and applies to classic races and derby alike: in derby, arriving
-- at the finish is the only way to bank time points, so the remaining players
-- need the same deadline to reach the finish. It is deliberately not used for
-- duels, which have their own deadline.
KE.const.FINISH_WARN_THRESHOLDS = { 60, 30, 10, 5 }

-- Thresholds announced for the current timeout. Filtering per timeout avoids
-- repeating the full limit as a countdown right after the first finish:
-- 120/90 -> 60/30/10/5, 60/45 -> 30/10/5, 30 -> 10/5.
local function finishWarnSteps(timeout)
    local steps = {}
    for _, sec in ipairs(KE.const.FINISH_WARN_THRESHOLDS) do
        if sec < timeout then steps[#steps + 1] = sec end
    end
    return steps
end

local function maybeStartFinishDeadline()
    if state.phase ~= "racing" or state.finish_deadline then return end
    local remaining = 0
    for _, p in pairs(state.participants) do
        if not p.finished and not p.disq then
            remaining = remaining + 1
        end
    end
    -- Everyone is already done: checkAllFinished() closes the race instead.
    if remaining == 0 then return end
    local timeout = clampFinishTimeout(state.finish_timeout_sec)
    state.finish_timeout_sec = timeout
    state.finish_deadline = os.time() + timeout
    state.finish_warned = {}
    state.finish_warn_steps = finishWarnSteps(timeout)
    broadcast(string.format(T("Первый финиш! У остальных %d сек.", "First finish! The others have %d sec."), timeout))
end

local function tickFinishDeadline()
    if state.phase ~= "racing" or not state.finish_deadline then return end
    local now = os.time()
    local left = state.finish_deadline - now
    if left > 0 then
        state.finish_warned = state.finish_warned or {}
        for _, sec in ipairs(state.finish_warn_steps or {}) do
            if left <= sec and not state.finish_warned[sec] then
                state.finish_warned[sec] = true
                broadcast(string.format(T("До конца лимита после первого финиша: %d сек.", "Time left after the first finish: %d sec."), sec))
            end
        end
        return
    end
    -- Deadline reached: everyone still on track is disqualified. Finished and
    -- already-disqualified players keep their result.
    for pid, p in pairs(state.participants) do
        if not p.finished and not p.disq then
            p.disq = true
            KE.io.logIncident(pid, "dq", "finish timeout")
            MP.TriggerClientEvent(pid, "ke_disq", T("Время после первого финиша истекло", "Time after the first finish is over"))
        end
    end
    broadcast(T("Время после первого финиша истекло — оставшиеся сняты с дистанции.", "Time after the first finish is over — the rest are disqualified."))
    if state.heat_final then
        if state.heat_final.stage == "heat" then
            finishHeatStage("timeout")
        else
            finishHeatFinalEvent("timeout",
                state.heat_final.stage == "final" and T("Время финала истекло.", "Final time is over.") or T("Время заезда истекло.", "Race time is over."))
        end
        return
    end
    stopRace(T("Время после первого финиша истекло.", "Finish deadline expired."), "timeout")
end

function keSanitizeFinishLabel(raw)
    local s = tostring(raw or "")
    s = s:gsub("[%c|]+", " ")
    s = s:gsub("%s+", " ")
    s = s:gsub("^%s+", ""):gsub("%s+$", "")
    if #s <= 80 then return s end
    local out = {}
    local chars, i = 0, 1
    while i <= #s and chars < 80 do
        local b = s:byte(i)
        local len = 1
        if b >= 240 then len = 4
        elseif b >= 224 then len = 3
        elseif b >= 192 then len = 2 end
        if i + len - 1 > #s then len = 1 end
        out[#out + 1] = s:sub(i, i + len - 1)
        chars = chars + 1
        i = i + len
    end
    return (table.concat(out):gsub("%s+$", ""))
end

requestRandomFinish = function(targetPid, mode, minDist, maxDist)
    local players = MP.GetPlayers()
    if not players or next(players) == nil then
        print("[KunetskaEvents] No players online for random finish.")
        return false
    end
    local m = mode or "auto"
    local mn = tonumber(minDist) or 700
    local mx = tonumber(maxDist) or 3200
    local pending = state.pending_random_race
    if not pending then return false end
    local priority = nil
    if targetPid and players[targetPid] then
        priority = { [targetPid] = true }
    else
        priority = state.race_selection
    end
    local order = pickOrder(players, priority)
    if #order == 0 then return false end
    pending.candidates = order
    pending.candidate_index = 1
    pending.request_mode = m
    pending.request_min = mn
    pending.request_max = mx
    pending.asked_pid = order[1]
    pending.deadline = os.time() + 4
    if pending.finish_avoid == nil then
        pending.finish_avoid = KE_TRACK.avoidForRace("finish", pending, m) or ""
    end
    local fmt = pending.race_format
    if fmt and fmt ~= "" then
        MP.TriggerClientEvent(order[1], "ke_race_format", tostring(fmt))
    else
        MP.TriggerClientEvent(order[1], "ke_race_format",
            state.configured_format or state.race_format or "sprint")
    end
    if fmt == "rally" then
        local surface = pending.surface
        if surface ~= "gravel" and surface ~= "asphalt" then
            surface = state.rally_surface
            if surface ~= "gravel" and surface ~= "asphalt" then
                if m == "rally_asphalt" or m == "asphalt" then
                    surface = "asphalt"
                elseif m == "rally_gravel" or m == "gravel" or m == "dirt" then
                    surface = "gravel"
                else
                    math.randomseed(os.time() + KE.rt.tickCounter * 17 + (state.race_id_counter or 0))
                    surface = (math.random(1, 2) == 2) and "asphalt" or "gravel"
                end
            end
            pending.surface = surface
            state.rally_surface = surface
        end
        MP.TriggerClientEvent(order[1], "ke_rally_surface", surface)
    end
    local seq = KE_TRACK.nextPickSeq(pending)
    MP.TriggerClientEvent(order[1], "ke_pick_random_finish",
        KE_TRACK.finishPickPayload(m, mn, mx, pending.finish_avoid, seq))
    return true
end

-- ================= PLAYER-PROPOSED RACE =================
-- Any player may propose a race config when nothing else is running. The
-- configs come from runtime/race_configs.json written by the dashboard (all
-- built-in presets plus user configs). "random" picks a random built-in
-- config on the server. The vote passes by simple majority in the HUD; then
-- the server writes runtime/race_request.json and waits for the dashboard
-- watcher to apply the config and launch the race via START_RACE.
KE.const.PROPOSAL_DURATION = 20
KE.const.PROPOSAL_COOLDOWN = 60
KE.const.PROPOSE_RATE_LIMIT = 10

KE.proposalProposeAt = {} -- [pid] = os.time() of the last proposal attempt

-- Accept only plain printable fields: separators for the wire payloads and
-- control characters become spaces; lengths are capped per field.
KE.proposal.proposalSanitizeText = function(value, maxLen)
    local s = tostring(value or "")
    s = s:gsub("[|~%%\r\n%c]", " ")
    s = s:gsub("%s+", " ")
    s = s:gsub("^%s+", ""):gsub("%s+$", "")
    if maxLen and #s > maxLen then s = s:sub(1, maxLen) end
    return s
end

KE.proposal.keProposalReadConfigs = function()
    local configs = {}
    local ok = pcall(function()
        local path = runtimePath("race_configs.json", "race_configs.json")
        local f = io.open(path, "r")
        if not f then return end
        local content = f:read("*a") or ""
        f:close()
        if not Util or type(Util.JsonDecode) ~= "function" then return end
        local decoded, data = pcall(Util.JsonDecode, content)
        if not decoded or type(data) ~= "table" or type(data.configs) ~= "table" then return end
        for _, item in ipairs(data.configs) do
            if #configs >= 100 then break end
            if type(item) == "table" then
                local id = KE.proposal.proposalSanitizeText(item.id, 80)
                if id ~= "" then
                    local format = tostring(item.format or ""):lower():gsub("[^%w_]", "")
                    local rawBuiltin = item.builtin
                    local builtin = rawBuiltin == true or rawBuiltin == 1
                        or rawBuiltin == "1" or rawBuiltin == "true"
                    configs[#configs + 1] = {
                        id = id,
                        name = KE.proposal.proposalSanitizeText(item.name, 80),
                        name_en = KE.proposal.proposalSanitizeText(item.name_en, 80),
                        format = KE.proposal.proposalSanitizeText(format, 40),
                        builtin = builtin,
                        summary = KE.proposal.proposalSanitizeText(item.summary, 240),
                        summary_en = KE.proposal.proposalSanitizeText(item.summary_en, 240),
                    }
                end
            end
        end
    end)
    if not ok then return {} end
    return configs
end

KE.proposal.keProposalConfigsPayload = function()
    local configs = KE.proposal.keProposalReadConfigs()
    local parts = {}
    for _, cfg in ipairs(configs) do
        parts[#parts + 1] = table.concat({
            cfg.id, cfg.name, cfg.name_en, cfg.format, cfg.builtin and "1" or "0",
            cfg.summary, cfg.summary_en,
        }, "|")
    end
    return table.concat(parts, "~")
end

function ke_onProposalConfigsReq(playerID, data)
    MP.TriggerClientEvent(playerID, "ke_proposal_configs", KE.proposal.keProposalConfigsPayload())
end

KE.proposal.keProposalPickConfig = function(rawId)
    local configs = KE.proposal.keProposalReadConfigs()
    if #configs == 0 then return nil, "empty" end
    local id = tostring(rawId or "")
    id = id:gsub("^%s+", ""):gsub("%s+$", "")
    local low = id:lower()
    if id == "" or low == "auto" or low == "random" then
        local builtins = {}
        for _, cfg in ipairs(configs) do
            if cfg.builtin then builtins[#builtins + 1] = cfg end
        end
        local pool = #builtins > 0 and builtins or configs
        math.randomseed(os.time() + KE.rt.tickCounter * 17 + math.random(1, 100000))
        return pool[math.random(1, #pool)], nil, true
    end
    if #id > 80 or not id:match("^[%w_:%.%-]+$") then return nil, "invalid", false end
    for _, cfg in ipairs(configs) do
        if cfg.id == id then return cfg, nil, false end
    end
    return nil, "unknown", false
end

KE.proposal.proposalConfigDisplayName = function(name, nameEn)
    local ru = tostring(name or "")
    local en = tostring(nameEn or "")
    if ru == "" then ru = en end
    if en == "" then en = ru end
    return T(ru, en)
end

KE.proposal.proposalPlayerCount = function()
    local players = MP.GetPlayers() or {}
    local n = 0
    for _ in pairs(players) do n = n + 1 end
    return n, players
end

-- Required yes votes: majority of online players, but never fewer than two.
KE.proposal.proposalRequiredYes = function(online)
    return math.max(2, math.ceil(online / 2))
end

KE.proposal.proposalSanitizeName = function(name)
    return KE.proposal.proposalSanitizeText(name, 80)
end

KE.proposalPayload = function(pr, now)
    local left = math.max(0, math.ceil((pr.expires_at or 0) - (now or os.time())))
    local format = KE.proposal.proposalSanitizeText(pr.format or "", 40)
    return table.concat({
        "show",
        KE.proposal.proposalSanitizeName(pr.proposer_name),
        tostring(left),
        tostring(tonumber(pr.yes) or 0),
        tostring(tonumber(pr.no) or 0),
        format,
        KE.proposal.proposalSanitizeText(pr.config_id, 80),
        KE.proposal.proposalSanitizeText(pr.config_name, 80),
        KE.proposal.proposalSanitizeText(pr.config_name_en, 80),
        KE.proposal.proposalSanitizeText(pr.summary, 240),
        KE.proposal.proposalSanitizeText(pr.summary_en, 240),
    }, "|")
end

KE.proposal.proposalRecount = function(pr)
    local players = MP.GetPlayers() or {}
    local yes, no = 0, 0
    for pid, vote in pairs(pr.votes) do
        if players[pid] then
            if vote then yes = yes + 1 else no = no + 1 end
        else
            pr.votes[pid] = nil
        end
    end
    pr.yes, pr.no = yes, no
end

KE.proposal.broadcastProposalShow = function()
    local pr = state.proposal
    if not pr or not pr.active then return end
    MP.TriggerClientEvent(-1, "ke_race_proposal", KE.proposalPayload(pr, os.time()))
end

KE.proposal.proposalCanStart = function()
    return (state.phase == "idle" or state.phase == "finished")
        and not KE.duelState.active
        and not state.race_proposal_pending
        and not state.pending_start_race and not state.pending_random_race
        and not state.pending_drag
end

-- Clears the proposal and starts the global 60s cooldown. Silent when a race
-- launch/stop path takes over the HUD; the expiry/cancel path passes a reason.
KE.closeProposal = function(reason, silent)
    local pr = state.proposal
    if not pr then return end
    local wasActive = pr.active
    pr.active = false
    pr.proposer_pid = nil
    pr.proposer_name = ""
    pr.expires_at = 0
    pr.votes = {}
    pr.yes = 0
    pr.no = 0
    pr.format = nil
    pr.config_id = nil
    pr.config_name = nil
    pr.config_name_en = nil
    pr.summary = nil
    pr.summary_en = nil
    pr.random_pick = nil
    pr.last_show_sec = nil
    if wasActive then
        pr.cooldown_until = os.time() + KE.const.PROPOSAL_COOLDOWN
    end
    MP.TriggerClientEvent(-1, "ke_race_proposal", "hide")
    if wasActive and reason and not silent then
        broadcast(reason)
    end
end

KE.proposal.proposalWriteRequest = function(pr, total, now)
    local written = false
    local targetPath = runtimePath("race_request.json", "race_request.json")
    local id = tostring(now) .. "-" .. tostring(math.random(100000, 999999))
    local payload = string.format(
        '{"id":"%s","config_id":"%s","config_name":"%s","format":"%s","proposer":"%s","yes":%d,"total":%d,"created":%d}',
        jsonEscape(id), jsonEscape(KE.proposal.proposalSanitizeText(pr.config_id, 80)),
        jsonEscape(KE.proposal.proposalSanitizeText(pr.config_name, 80)),
        jsonEscape(KE.proposal.proposalSanitizeText(pr.format, 40)),
        jsonEscape(KE.proposal.proposalSanitizeName(pr.proposer_name)),
        tonumber(pr.yes) or 0, tonumber(total) or 0, tonumber(now) or os.time())
    pcall(function()
        local tmp = KE.io.tmpPathFor(targetPath)
        if not tmp then return end
        local f = io.open(tmp, "w")
        if not f then return end
        local okWrite = f:write(payload)
        f:close()
        if not okWrite then os.remove(tmp); return end
        if not os.rename(tmp, targetPath) then os.remove(tmp); return end
        written = true
    end)
    return written, id
end

KE.proposal.proposalReadResult = function()
    local ok, result = pcall(function()
        local path = runtimePath("race_request_result.json", "race_request_result.json")
        local f = io.open(path, "r")
        if not f then return nil end
        local raw = f:read("*a") or ""
        f:close()
        local function strField(name)
            return raw:match('"' .. name .. '"%s*:%s*"([^"]*)"')
        end
        local id = strField("id")
        local status = strField("status")
        if not id or not status then return nil end
        return {
            id = id,
            status = status,
            reason = strField("reason") or "",
            created = tonumber(raw:match('"created"%s*:%s*(%-?%d+)')),
        }
    end)
    if not ok then return nil end
    return result
end

KE.proposal.proposalReasonText = function(reason)
    local code = tostring(reason or "")
    if code == "config_missing" or code == "invalid_config" then
        return T("конфиг недоступен", "the race config is unavailable")
    elseif code == "busy" then
        return T("сервер занят", "the server is busy")
    elseif code == "apply_failed" then
        return T("не удалось применить конфиг", "the config could not be applied")
    elseif code == "start_failed" then
        return T("не удалось запустить заезд", "the race could not be started")
    elseif code == "stale_request" or code == "invalid_request" or code == "invalid_json" then
        return T("запрос устарел или повреждён", "the request is stale or malformed")
    elseif code == "server_down" then
        return T("сервер не запущен", "the server is not running")
    elseif code == "state_stale" then
        return T("состояние сервера устарело", "the server state is stale")
    elseif code == "watcher_recovered" then
        return T("панель перезапустилась во время обработки запроса", "the dashboard restarted while handling the request")
    end
    return code ~= "" and code or T("неизвестная ошибка", "unknown error")
end

KE.proposal.proposalPendingResolve = function()
    local pending = state.race_proposal_pending
    if type(pending) ~= "table" then return false end
    local result = KE.proposal.proposalReadResult()
    if type(result) ~= "table" then return false end
    if tostring(result.id or "") ~= tostring(pending.id or "") then return false end
    local resultCreated = tonumber(result.created)
    if not resultCreated or resultCreated ~= tonumber(pending.created) then return false end
    state.race_proposal_pending = nil
    local status = tostring(result.status or "")
    if status == "rejected" then
        broadcast(string.format(T("Заезд не запущен: %s.", "Race was not started: %s."),
            KE.proposal.proposalReasonText(result.reason)))
    elseif status ~= "started" then
        broadcast(string.format(T("Заезд не запущен: %s.", "Race was not started: %s."),
            KE.proposal.proposalReasonText(result.reason)))
    end
    return true
end

KE.proposal.proposalPendingTick = function()
    local pending = state.race_proposal_pending
    if type(pending) ~= "table" then return end
    if KE.proposal.proposalPendingResolve() then return end
    if os.time() > (pending.expires_at or 0) then
        state.race_proposal_pending = nil
        broadcast(T("Заезд не запущен: дашборд не ответил.", "Race was not started: the dashboard did not respond."))
    end
end

KE.proposal.startProposalRace = function()
    local pr = state.proposal
    if not pr or not pr.active then return false end
    local name = pr.proposer_name
    local yes, no = pr.yes or 0, pr.no or 0
    local configId = pr.config_id or ""
    local configName = pr.config_name or ""
    local configNameEn = pr.config_name_en or ""
    local format = pr.format or ""
    local online = KE.proposal.proposalPlayerCount()
    -- Close before requesting the launch so the HUD is clear and a second
    -- vote cannot reuse the same result.
    KE.closeProposal(nil, true)
    if not KE.proposal.proposalCanStart() then
        broadcast(T("Голосование за заезд закрыто: уже идёт другой ивент.", "Race vote closed: another event is running."))
        return false
    end
    if state.pending_start_race or state.pending_random_race or state.pending_drag then
        broadcast(T("Голосование за заезд закрыто: уже запускается другой заезд.", "Race vote closed: another race is already starting."))
        return false
    end
    if online < 2 then
        broadcast(T("Голосование за заезд отменено: недостаточно игроков.", "Race vote cancelled: not enough players."))
        return false
    end
    local now = os.time()
    local written, requestId = KE.proposal.proposalWriteRequest({
        config_id = configId,
        config_name = configName,
        format = format,
        proposer_name = name,
        yes = yes,
    }, online, now)
    if not written then
        broadcast(T("Голосование прошло, но не удалось записать запрос на запуск заезда.",
            "The vote passed, but the race request could not be written."))
        return false
    end
    state.race_proposal_pending = {
        id = tostring(requestId or ""),
        created = now,
        config_id = configId,
        config_name = configName,
        config_name_en = configNameEn,
        format = format,
        proposer_name = KE.proposal.proposalSanitizeName(name),
        expires_at = now + 15,
    }
    local displayName = KE.proposal.proposalConfigDisplayName(configName, configNameEn)
    broadcast(string.format(T("Голосование принято (Да: %d, Нет: %d)! %s запускает заезд: %s...",
        "Vote passed (Yes: %d, No: %d)! %s starts a race: %s..."), yes, no, name, displayName))
    return true
end

function ke_propose_race(playerID, data)
    local cfg, pickErr, isRandom = KE.proposal.keProposalPickConfig(data)
    if not cfg then
        if pickErr == "empty" then
            MP.SendChatMessage(playerID, T("[Кунецка] Список конфигов заезда пуст — попробуйте позже.",
                "[Kunetska] The race config list is empty — try again later."))
        else
            MP.SendChatMessage(playerID, T("[Кунецка] Неизвестный конфиг заезда — выберите другой в HUD.",
                "[Kunetska] Unknown race config — pick another one in the HUD."))
        end
        return
    end
    local now = os.time()
    -- Per-player attempt limit, on top of the global cooldown.
    if now - (KE.proposalProposeAt[playerID] or 0) < KE.const.PROPOSE_RATE_LIMIT then
        MP.SendChatMessage(playerID, T("[Кунецка] Не так часто — предложение можно отправить раз в 10 сек.", "[Kunetska] Not so fast — one proposal per 10 sec."))
        return
    end
    KE.proposalProposeAt[playerID] = now
    if state.phase == "ready" then KE.cancelPendingReady(T("Проверка готовности отменена: начато новое предложение заезда.", "Ready check cancelled: a new race proposal started.")) end
    if state.phase ~= "idle" and state.phase ~= "finished" then
        MP.SendChatMessage(playerID, T("[Кунецка] Предложить заезд можно только между заездами.", "[Kunetska] You can propose a race only between races."))
        return
    end
    if KE.duelState.active then
        MP.SendChatMessage(playerID, T("[Кунецка] Сейчас идёт дуэль 1x1 — дождитесь окончания.",
            "[Kunetska] A 1x1 duel is running — wait for it to end."))
        return
    end
    if state.map_vote and state.map_vote.active then
        MP.SendChatMessage(playerID, T("[Кунецка] Уже идёт голосование за смену карты — голосуй в HUD.", "[Kunetska] A map vote is already running — vote in the HUD."))
        return
    end
    if state.map_vote_pending then
        MP.SendChatMessage(playerID, T("[Кунецка] Смена карты уже подтверждается панелью — предложение заезда недоступно.", "[Kunetska] A map change is already being confirmed by the dashboard — race proposals are unavailable."))
        return
    end
    if state.race_proposal_pending then
        MP.SendChatMessage(playerID, T("[Кунецка] Заезд уже запускается по голосованию — подождите результата.",
            "[Kunetska] A voted race is already being started — wait for the result."))
        return
    end
    local pr = state.proposal
    if pr and pr.active then
        MP.SendChatMessage(playerID, T("[Кунецка] Уже идёт голосование за заезд — голосуй в HUD.", "[Kunetska] A race vote is already running — vote in the HUD."))
        return
    end
    if pr and now < (pr.cooldown_until or 0) then
        MP.SendChatMessage(playerID, string.format(
            T("[Кунецка] Новое предложение будет доступно через %d сек.", "[Kunetska] A new proposal will be available in %d sec."),
            math.max(1, pr.cooldown_until - now)))
        return
    end
    if state.pending_start_race or state.pending_random_race or state.pending_drag then
        MP.SendChatMessage(playerID, T("[Кунецка] Сейчас уже выбирается финиш/старт — попробуй через пару секунд.", "[Kunetska] A finish/start is being picked — try again in a couple of seconds."))
        return
    end
    local online = KE.proposal.proposalPlayerCount()
    if online < 2 then
        MP.SendChatMessage(playerID, T("[Кунецка] Для заезда нужно минимум 2 игрока онлайн.", "[Kunetska] A race needs at least 2 players online."))
        return
    end
    local pname = MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
    local displayName = KE.proposal.proposalConfigDisplayName(cfg.name, cfg.name_en)
    state.proposal = {
        active = true,
        proposer_pid = playerID,
        proposer_name = pname,
        config_id = cfg.id,
        config_name = cfg.name,
        config_name_en = cfg.name_en,
        summary = cfg.summary,
        summary_en = cfg.summary_en,
        format = cfg.format,
        random_pick = isRandom and true or false,
        expires_at = now + KE.const.PROPOSAL_DURATION,
        votes = {},
        yes = 0,
        no = 0,
        cooldown_until = (pr and pr.cooldown_until) or 0,
        last_show_sec = nil,
    }
    local announceName = displayName
    if isRandom then
        announceName = T("случайный заезд: ", "random race: ") .. displayName
    end
    broadcast(string.format(T("%s предлагает заезд: %s! Голосуйте в HUD: Да/Нет (20с).", "%s proposes a race: %s! Vote in the HUD: Yes/No (20s)."),
        pname, announceName))
    KE.proposal.broadcastProposalShow()
end

function ke_vote_race(playerID, data)
    local pr = state.proposal
    if not pr or not pr.active then return end
    if not KE.proposal.proposalCanStart() then
        KE.closeProposal(T("Голосование за заезд отменено: уже идёт другой ивент.", "Race vote cancelled: another event is running."))
        return
    end
    local raw = tostring(data or ""):lower()
    local vote
    if raw == "1" or raw == "yes" or raw == "true" then
        vote = true
    elseif raw == "0" or raw == "no" or raw == "false" then
        vote = false
    else
        return
    end
    local _, players = KE.proposal.proposalPlayerCount()
    if not players[playerID] then return end
    -- One vote per player; voting again replaces the previous choice.
    pr.votes[playerID] = vote
    KE.proposal.proposalRecount(pr)
    local online = KE.proposal.proposalPlayerCount()
    if online >= 2 and pr.yes >= KE.proposal.proposalRequiredYes(online) then
        KE.proposal.startProposalRace()
    else
        pr.last_show_sec = nil
        KE.proposal.broadcastProposalShow()
    end
end

-- ================= PLAYER-PROPOSED MAP CHANGE =================
-- Any player may propose changing the map to one from runtime/map_options.txt
-- (written by the dashboard). The vote passes only with 100% Yes among all
-- online players. On success the server writes runtime/map_request.json and
-- the dashboard watcher performs the actual map change and restart.
KE.mapVote.mapVoteConfig = { duration = 30, cooldown = 60, rate_limit = 10, ack_timeout = 15 }

KE.mapVote.mapVoteSanitize = function(value)
    local s = tostring(value or "")
    s = s:gsub("[%c|~]", " ")
    return s
end

KE.mapVote.mapVoteValidPath = function(path)
    if type(path) ~= "string" then return false end
    if #path > 200 then return false end
    if path:find("..", 1, true) then return false end
    return path:match("^/levels/[%w_%.%-]+/info%.json$") ~= nil
end

KE.mapVote.mapVoteReadOptions = function()
    local currentPath, currentName = "", ""
    local maps = {}
    local ok = pcall(function()
        local path = runtimePath("map_options.txt", "map_options.txt")
        local f = io.open(path, "r")
        if not f then return end
        local first = true
        for raw in f:lines() do
            local line = tostring(raw or ""):gsub("\r", "")
            if first then
                line = line:gsub("^\239\187\191", "")
                first = false
            end
            line = line:gsub("^%s+", ""):gsub("%s+$", "")
            if line ~= "" then
                if line:sub(1, 8) == "CURRENT|" then
                    local p, n = line:sub(9):match("^([^|]*)|([^|]*)$")
                    if p and KE.mapVote.mapVoteValidPath(p) then
                        currentPath = p
                        currentName = KE.mapVote.mapVoteSanitize(n or "")
                    end
                elseif line:sub(1, 4) == "MAP|" then
                    local p, n, kind = line:sub(5):match("^([^|]+)|([^|]*)|([^|]*)$")
                    if p and KE.mapVote.mapVoteValidPath(p) then
                        maps[#maps + 1] = {
                            path = p,
                            name = KE.mapVote.mapVoteSanitize(n or ""),
                            type = KE.mapVote.mapVoteSanitize(kind or ""),
                        }
                    end
                end
            end
        end
        f:close()
    end)
    if not ok then return currentPath, currentName, maps end
    return currentPath, currentName, maps
end

KE.mapVote.mapVoteOptionsPayload = function()
    local currentPath, currentName, maps = KE.mapVote.mapVoteReadOptions()
    local parts = { "current|" .. KE.mapVote.mapVoteSanitize(currentPath) .. "|" .. KE.mapVote.mapVoteSanitize(currentName) }
    for _, item in ipairs(maps) do
        parts[#parts + 1] = "~" .. KE.mapVote.mapVoteSanitize(item.path) .. "|"
            .. KE.mapVote.mapVoteSanitize(item.name) .. "|" .. KE.mapVote.mapVoteSanitize(item.type or "")
    end
    return table.concat(parts)
end

KE.mapVote.mapVoteState = function()
    local mv = state.map_vote
    if type(mv) ~= "table" then
        mv = {
            active = false,
            votes = {},
            yes = 0,
            no = 0,
            cooldown_until = 0,
            proposer_pid = nil,
            proposer_name = "",
            target_path = "",
            target_name = "",
            expires_at = 0,
            last_show_sec = nil,
        }
        state.map_vote = mv
    end
    if type(mv.votes) ~= "table" then mv.votes = {} end
    return mv
end

KE.mapVote.mapVoteCanStart = function()
    return (state.phase == "idle" or state.phase == "finished")
        and not KE.duelState.active
        and not state.pending_start_race and not state.pending_random_race
        and not state.pending_drag
        and not (state.proposal and state.proposal.active)
        and not state.map_vote_pending
        and not state.race_proposal_pending
end

KE.mapVote.mapVotePayload = function(mv, now, online)
    local left = math.max(0, math.ceil((mv.expires_at or 0) - (now or os.time())))
    if online == nil then online = KE.proposal.proposalPlayerCount() end
    return string.format("show|%s|%d|%d|%d|%d|%s|%s",
        KE.mapVote.mapVoteSanitize(mv.proposer_name), left, mv.yes or 0, mv.no or 0,
        tonumber(online) or 0, KE.mapVote.mapVoteSanitize(mv.target_path), KE.mapVote.mapVoteSanitize(mv.target_name))
end

KE.mapVote.mapVoteRecount = function(mv)
    local players = MP.GetPlayers() or {}
    local yes, no = 0, 0
    for pid, vote in pairs(mv.votes or {}) do
        if players[pid] then
            if vote then yes = yes + 1 else no = no + 1 end
        else
            mv.votes[pid] = nil
        end
    end
    mv.yes, mv.no = yes, no
end

KE.mapVote.mapVoteBroadcastShow = function()
    local mv = state.map_vote
    if type(mv) ~= "table" or not mv.active then return end
    local now = os.time()
    mv.last_show_sec = math.max(0, math.ceil((mv.expires_at or 0) - now))
    MP.TriggerClientEvent(-1, "ke_map_proposal", KE.mapVote.mapVotePayload(mv, now, KE.proposal.proposalPlayerCount()))
end

KE.mapVote.mapVoteWriteRequest = function(mv, total, yes, now)
    local written = false
    local targetPath = runtimePath("map_request.json", "map_request.json")
    local id = tostring(now) .. "-" .. tostring(math.random(100000, 999999))
    local payload = string.format(
        '{"id":"%s","map":"%s","name":"%s","proposer":"%s","yes":%d,"total":%d,"created":%d}',
        jsonEscape(id), jsonEscape(KE.mapVote.mapVoteSanitize(mv.target_path)),
        jsonEscape(KE.mapVote.mapVoteSanitize(mv.target_name)), jsonEscape(KE.mapVote.mapVoteSanitize(mv.proposer_name)),
        tonumber(yes) or 0, tonumber(total) or 0, tonumber(now) or os.time())
    pcall(function()
        local tmp = KE.io.tmpPathFor(targetPath)
        if not tmp then return end
        local f = io.open(tmp, "w")
        if not f then return end
        local okWrite = f:write(payload)
        f:close()
        if not okWrite then os.remove(tmp); return end
        if not os.rename(tmp, targetPath) then os.remove(tmp); return end
        written = true
    end)
    return written, id
end

KE.mapVote.mapVoteReadResult = function()
    local path = runtimePath("map_request_result.json", "map_request_result.json")
    local f = io.open(path, "r")
    if not f then return nil end
    local raw = f:read("*a") or ""
    f:close()
    local function strField(name)
        return raw:match('"' .. name .. '"%s*:%s*"([^"]*)"')
    end
    local id = strField("id")
    local status = strField("status")
    if not id or not status then return nil end
    return {
        id = id,
        status = status,
        reason = strField("reason") or "",
        map = strField("map") or "",
        created = tonumber(raw:match('"created"%s*:%s*(%-?%d+)')),
    }
end

KE.mapVote.mapVoteReasonText = function(reason)
    local code = tostring(reason or "")
    if code == "unknown_map" or code == "invalid_map_path" then
        return T("карта недоступна для смены", "the map is not available")
    elseif code == "restart_scheduled" then
        return T("уже запланирован другой рестарт", "another restart is already scheduled")
    elseif code == "stale_request" or code == "invalid_created"
        or code == "invalid_json" or code == "unreadable" then
        return T("запрос устарел или повреждён", "the request is stale or malformed")
    elseif code == "toml_write_failed" or code == "apply_failed" then
        return T("не удалось применить смену карты", "the map change could not be applied")
    end
    return code ~= "" and code or T("неизвестная ошибка", "unknown error")
end

KE.mapVote.mapVotePendingResolve = function()
    local pending = state.map_vote_pending
    if type(pending) ~= "table" then return false end
    local result = KE.mapVote.mapVoteReadResult()
    if type(result) ~= "table" then return false end
    if tostring(result.id or "") ~= tostring(pending.id or "") then return false end
    local resultCreated = tonumber(result.created)
    if not resultCreated or resultCreated ~= tonumber(pending.created) then return false end
    state.map_vote_pending = nil
    local status = tostring(result.status or "")
    local reason = tostring(result.reason or "")
    local targetName = pending.target_name or ""
    KE.io.logEvent("map_vote", string.format(
        '{"action":"result","id":"%s","status":"%s","reason":"%s","map":"%s"}',
        jsonEscape(tostring(pending.id or "")), jsonEscape(status),
        jsonEscape(reason), jsonEscape(KE.mapVote.mapVoteSanitize(pending.target_path))))
    if status == "changed" then
        broadcast(string.format(T("Все согласились! Карта меняется на %s.", "Everyone agreed! Changing map to %s."), targetName))
    elseif status == "skipped" then
        broadcast(string.format(T("Карта %s уже активна — смена не требуется.", "Map %s is already active — no change needed."), targetName))
    else
        broadcast(string.format(T("Смена карты на %s не применена: %s.", "Map change to %s was not applied: %s."),
            targetName, KE.mapVote.mapVoteReasonText(reason)))
    end
    return true
end

KE.mapVote.mapVotePendingTick = function()
    local pending = state.map_vote_pending
    if type(pending) ~= "table" then return end
    if KE.mapVote.mapVotePendingResolve() then return end
    if os.time() >= (pending.deadline or 0) then
        state.map_vote_pending = nil
        KE.io.logEvent("map_vote", string.format(
            '{"action":"timeout","id":"%s","map":"%s"}',
            jsonEscape(tostring(pending.id or "")),
            jsonEscape(KE.mapVote.mapVoteSanitize(pending.target_path))))
        broadcast(T("Панель не подтвердила смену карты — запрос отменён.", "The dashboard did not confirm the map change — request cancelled."))
    end
end

KE.mapVote.mapVoteClose = function(reason, silent)
    local mv = state.map_vote
    if type(mv) ~= "table" then return end
    local wasActive = mv.active
    mv.active = false
    mv.proposer_pid = nil
    mv.proposer_name = ""
    mv.expires_at = 0
    mv.votes = {}
    mv.yes = 0
    mv.no = 0
    mv.last_show_sec = nil
    if wasActive then
        mv.cooldown_until = os.time() + (KE.mapVote.mapVoteConfig.cooldown or 60)
    end
    MP.TriggerClientEvent(-1, "ke_map_proposal", "hide")
    if wasActive and reason and not silent then
        broadcast(reason)
    end
    if wasActive and not silent then
        KE.io.logEvent("map_vote", string.format('{"action":"closed","map":"%s","name":"%s"}',
            jsonEscape(KE.mapVote.mapVoteSanitize(mv.target_path)), jsonEscape(KE.mapVote.mapVoteSanitize(mv.target_name))))
    end
end

KE.mapVote.mapVoteSucceed = function(online)
    local mv = state.map_vote
    if type(mv) ~= "table" or not mv.active then return false end
    local now = os.time()
    local total = tonumber(online) or KE.proposal.proposalPlayerCount()
    local yes = mv.yes or 0
    local targetName = mv.target_name or ""
    local targetPath = mv.target_path or ""
    local proposer = mv.proposer_name or ""
    local written, requestId = KE.mapVote.mapVoteWriteRequest(mv, total, yes, now)
    KE.io.logEvent("map_vote", string.format(
        '{"action":"success","map":"%s","name":"%s","proposer":"%s","yes":%d,"total":%d,"written":%s}',
        jsonEscape(KE.mapVote.mapVoteSanitize(targetPath)), jsonEscape(KE.mapVote.mapVoteSanitize(targetName)),
        jsonEscape(KE.mapVote.mapVoteSanitize(proposer)), yes, total, tostring(written)))
    KE.mapVote.mapVoteClose(nil, true)
    if written then
        state.map_vote_pending = {
            id = tostring(requestId or ""),
            target_path = targetPath,
            target_name = targetName,
            created = now,
            deadline = now + (KE.mapVote.mapVoteConfig.ack_timeout or 15),
        }
        broadcast(string.format(
            T("Голосование принято, запрос на смену карты на %s отправлен панели.",
                "Vote accepted, the map change request for %s was sent to the dashboard."),
            targetName))
    else
        state.map_vote_pending = nil
        broadcast(T("Все согласились, но не удалось записать запрос на смену карты.", "Everyone agreed, but the map change request could not be written."))
    end
    return written
end

KE.mapVote.mapVoteTick = function()
    KE.mapVote.mapVotePendingTick()
    local mv = state.map_vote
    if type(mv) ~= "table" or not mv.active then return end
    local now = os.time()
    if not KE.mapVote.mapVoteCanStart() then
        KE.mapVote.mapVoteClose(T("Голосование за смену карты отменено: уже идёт другой ивент.", "Map vote cancelled: another event is running."))
        return
    end
    KE.mapVote.mapVoteRecount(mv)
    local online = KE.proposal.proposalPlayerCount()
    if online == 0 then
        KE.mapVote.mapVoteClose(T("Голосование за смену карты отменено: нет игроков.", "Map vote cancelled: no players."))
        return
    end
    if mv.yes == online and (mv.no or 0) == 0 then
        KE.mapVote.mapVoteSucceed(online)
        return
    end
    if now >= (mv.expires_at or 0) then
        KE.mapVote.mapVoteClose(string.format(
            T("Голосование за смену карты не прошло (Да: %d, Нет: %d).", "Map vote failed (Yes: %d, No: %d)."),
            mv.yes or 0, mv.no or 0))
        return
    end
    local left = math.max(0, math.ceil((mv.expires_at or 0) - now))
    if left ~= mv.last_show_sec then
        mv.last_show_sec = left
        KE.mapVote.mapVoteBroadcastShow()
    end
end

KE.mapVote.mapVoteOnJoin = function(playerID)
    local payload = KE.mapVote.mapVoteOptionsPayload()
    MP.TriggerClientEvent(playerID, "ke_map_options", payload)
    local mv = state.map_vote
    if type(mv) == "table" and mv.active then
        KE.mapVote.mapVoteRecount(mv)
        KE.mapVote.mapVoteBroadcastShow()
    else
        MP.TriggerClientEvent(playerID, "ke_map_proposal", "hide")
    end
end

KE.mapVote.mapVoteOnDisconnect = function(playerID)
    if type(state.map_propose_at) == "table" then state.map_propose_at[playerID] = nil end
    local mv = state.map_vote
    if type(mv) ~= "table" or not mv.active then return end
    mv.votes[playerID] = nil
    KE.mapVote.mapVoteRecount(mv)
    local online = KE.proposal.proposalPlayerCount()
    if online == 0 then
        KE.mapVote.mapVoteClose(T("Голосование за смену карты отменено: нет игроков.", "Map vote cancelled: no players."))
    elseif mv.yes == online and (mv.no or 0) == 0 then
        KE.mapVote.mapVoteSucceed(online)
    else
        KE.mapVote.mapVoteBroadcastShow()
    end
end

function ke_onMapOptionsReq(playerID, data)
    MP.TriggerClientEvent(playerID, "ke_map_options", KE.mapVote.mapVoteOptionsPayload())
end

function ke_onMapVoteStateReq(playerID, data)
    local mv = state.map_vote
    if type(mv) == "table" and mv.active then
        MP.TriggerClientEvent(playerID, "ke_map_proposal", KE.mapVote.mapVotePayload(mv, os.time(), KE.proposal.proposalPlayerCount()))
    else
        MP.TriggerClientEvent(playerID, "ke_map_proposal", "hide")
    end
end

function ke_propose_map(playerID, data)
    local now = os.time()
    if type(playerID) ~= "number" and type(playerID) ~= "string" then return end
    local _, players = KE.proposal.proposalPlayerCount()
    if not players[playerID] then return end
    if type(state.map_propose_at) ~= "table" then state.map_propose_at = {} end
    local proposeAt = state.map_propose_at
    if now - (proposeAt[playerID] or 0) < (KE.mapVote.mapVoteConfig.rate_limit or 10) then
        MP.SendChatMessage(playerID, T("[Кунецка] Не так часто — предложение смены карты можно отправить раз в 10 сек.", "[Kunetska] Not so fast — one map proposal per 10 sec."))
        return
    end
    proposeAt[playerID] = now
    local mv = KE.mapVote.mapVoteState()
    if mv.active then
        MP.SendChatMessage(playerID, T("[Кунецка] Уже идёт голосование за смену карты — голосуй в HUD.", "[Kunetska] A map vote is already running — vote in the HUD."))
        return
    end
    if state.map_vote_pending then
        MP.SendChatMessage(playerID, T("[Кунецка] Смена карты уже подтверждается панелью — подожди результата.", "[Kunetska] A map change is already being confirmed by the dashboard — wait for the result."))
        return
    end
    if state.race_proposal_pending then
        MP.SendChatMessage(playerID, T("[Кунецка] Заезд уже запускается по голосованию — подожди результата.", "[Kunetska] A voted race is already being started — wait for the result."))
        return
    end
    if state.phase ~= "idle" and state.phase ~= "finished" then
        MP.SendChatMessage(playerID, T("[Кунецка] Предложить смену карты можно только между заездами.", "[Kunetska] You can propose a map change only between races."))
        return
    end
    if KE.duelState.active then
        MP.SendChatMessage(playerID, T("[Кунецка] Сейчас идёт другой ивент — смена карты недоступна.", "[Kunetska] Another event is running — map change is unavailable."))
        return
    end
    if state.proposal and state.proposal.active then
        MP.SendChatMessage(playerID, T("[Кунецка] Уже идёт голосование за заезд — смена карты недоступна.", "[Kunetska] A race vote is already running — map change is unavailable."))
        return
    end
    if now < (mv.cooldown_until or 0) then
        MP.SendChatMessage(playerID, string.format(
            T("[Кунецка] Новое предложение смены карты будет доступно через %d сек.", "[Kunetska] A new map proposal will be available in %d sec."),
            math.max(1, mv.cooldown_until - now)))
        return
    end
    if state.pending_start_race or state.pending_random_race or state.pending_drag then
        MP.SendChatMessage(playerID, T("[Кунецка] Сейчас уже выбирается финиш/старт — попробуй через пару секунд.", "[Kunetska] A finish/start is being picked — try again in a couple of seconds."))
        return
    end
    local targetPath = tostring(data or ""):gsub("^%s+", ""):gsub("%s+$", "")
    if not KE.mapVote.mapVoteValidPath(targetPath) then
        MP.SendChatMessage(playerID, T("[Кунецка] Эта карта недоступна для голосования.", "[Kunetska] This map is not available for voting."))
        return
    end
    local currentPath, _, maps = KE.mapVote.mapVoteReadOptions()
    if currentPath ~= "" and targetPath == currentPath then
        MP.SendChatMessage(playerID, T("[Кунецка] Эта карта уже загружена.", "[Kunetska] This map is already loaded."))
        return
    end
    local targetName = nil
    for _, item in ipairs(maps) do
        if item.path == targetPath then
            targetName = item.name or ""
            break
        end
    end
    if targetName == nil then
        MP.SendChatMessage(playerID, T("[Кунецка] Эта карта недоступна для голосования.", "[Kunetska] This map is not available for voting."))
        return
    end
    local pname = KE.mapVote.mapVoteSanitize(MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID)))
    mv.active = true
    mv.proposer_pid = playerID
    mv.proposer_name = pname
    mv.target_path = targetPath
    mv.target_name = targetName
    mv.expires_at = now + (KE.mapVote.mapVoteConfig.duration or 30)
    mv.votes = {}
    mv.yes = 0
    mv.no = 0
    mv.last_show_sec = nil
    KE.io.logEvent("map_vote", string.format(
        '{"action":"propose","pid":%d,"proposer":"%s","map":"%s","name":"%s"}',
        tonumber(playerID) or 0, jsonEscape(pname), jsonEscape(targetPath), jsonEscape(targetName)))
    broadcast(string.format(
        T("%s предлагает сменить карту на %s! Голосуйте в HUD: Да/Нет (30с).", "%s proposes changing the map to %s! Vote in the HUD: Yes/No (30s)."),
        pname, targetName))
    KE.mapVote.mapVoteBroadcastShow()
end

function ke_vote_map(playerID, data)
    local mv = state.map_vote
    if type(mv) ~= "table" or not mv.active then return end
    if not KE.mapVote.mapVoteCanStart() then
        KE.mapVote.mapVoteClose(T("Голосование за смену карты отменено: уже идёт другой ивент.", "Map vote cancelled: another event is running."))
        return
    end
    local raw = tostring(data or ""):lower()
    local vote
    if raw == "1" or raw == "yes" or raw == "true" then
        vote = true
    elseif raw == "0" or raw == "no" or raw == "false" then
        vote = false
    else
        return
    end
    local _, players = KE.proposal.proposalPlayerCount()
    if not players[playerID] then return end
    mv.votes[playerID] = vote
    KE.mapVote.mapVoteRecount(mv)
    local online = KE.proposal.proposalPlayerCount()
    if online >= 1 and mv.yes == online and (mv.no or 0) == 0 then
        KE.mapVote.mapVoteSucceed(online)
    else
        mv.last_show_sec = nil
        KE.mapVote.mapVoteBroadcastShow()
    end
end


-- Compatibility aliases for existing global helpers (server harnesses and
-- external callers); implementations live in KE.proposal / KE.mapVote.
proposalSanitizeText = KE.proposal.proposalSanitizeText
keProposalReadConfigs = KE.proposal.keProposalReadConfigs
keProposalConfigsPayload = KE.proposal.keProposalConfigsPayload
keProposalPickConfig = KE.proposal.keProposalPickConfig
proposalConfigDisplayName = KE.proposal.proposalConfigDisplayName
proposalWriteRequest = KE.proposal.proposalWriteRequest
proposalReadResult = KE.proposal.proposalReadResult
proposalReasonText = KE.proposal.proposalReasonText
proposalPendingResolve = KE.proposal.proposalPendingResolve
proposalPendingTick = KE.proposal.proposalPendingTick
mapVoteConfig = KE.mapVote.mapVoteConfig
mapVoteSanitize = KE.mapVote.mapVoteSanitize
mapVoteValidPath = KE.mapVote.mapVoteValidPath
mapVoteReadOptions = KE.mapVote.mapVoteReadOptions
mapVoteOptionsPayload = KE.mapVote.mapVoteOptionsPayload
mapVoteState = KE.mapVote.mapVoteState
mapVoteCanStart = KE.mapVote.mapVoteCanStart
mapVotePayload = KE.mapVote.mapVotePayload
mapVoteRecount = KE.mapVote.mapVoteRecount
mapVoteBroadcastShow = KE.mapVote.mapVoteBroadcastShow
mapVoteWriteRequest = KE.mapVote.mapVoteWriteRequest
mapVoteReadResult = KE.mapVote.mapVoteReadResult
mapVoteReasonText = KE.mapVote.mapVoteReasonText
mapVotePendingResolve = KE.mapVote.mapVotePendingResolve
mapVotePendingTick = KE.mapVote.mapVotePendingTick
mapVoteClose = KE.mapVote.mapVoteClose
mapVoteSucceed = KE.mapVote.mapVoteSucceed
mapVoteTick = KE.mapVote.mapVoteTick
mapVoteOnJoin = KE.mapVote.mapVoteOnJoin
mapVoteOnDisconnect = KE.mapVote.mapVoteOnDisconnect

-- Randomly picks derby or classic race, then asks the client for a random
-- finish. Keeps the chosen mode in pending_random_race so ke_onSendPos can
-- launch with the right flags once coordinates arrive.
local function startAutoEvent(targetPid, allowRepair, radius, useRandomStart)
    local players = MP.GetPlayers()
    if not players or next(players) == nil then
        print("[KunetskaEvents] No players online for auto event.")
        if targetPid and targetPid ~= -1 then
            MP.SendChatMessage(targetPid, T("[Кунецка] Нет игроков онлайн для запуска авто-режима.", "[Kunetska] No players online to start auto mode."))
        end
        return false
    end

    if state.phase == "ready" or state.phase == "countdown" or state.phase == "racing"
        or KE.duelState.active then
        if targetPid and targetPid ~= -1 then
            MP.SendChatMessage(targetPid, T("[Кунецка] Сейчас идёт другой ивент — авто-режим не запущен.", "[Kunetska] Another event is running — auto mode not started."))
        end
        return false
    end
    if state.pending_start_race or state.pending_random_race or state.pending_drag then
        state.pending_start_race = nil
        state.pending_random_race = nil
        state.pending_drag = nil
        state.route_retry = nil
        broadcast(T("Предыдущий выбор трассы отменён — запускается авто-режим.",
            "The previous track pick was cancelled — starting auto mode."))
    end

    math.randomseed(os.time() + KE.rt.tickCounter * 13)
    local derby = (math.random(1, 2) == 2)
    local autoFormat = state.configured_format or state.race_format or "sprint"
    if autoFormat == "ring" then
        derby = false
    elseif autoFormat == "rally" then
        derby = false
    elseif autoFormat ~= "derby" then
        autoFormat = nil
    end

    if useRandomStart ~= nil then
        state.random_start = (useRandomStart == true)
    end

    state.pending_random_race = {
        allow_repair = allowRepair,
        radius = tonumber(radius) or state.finish_radius or 15,
        race_format = autoFormat,
        derby = derby,
        random_start = useRandomStart,
    }
    if autoFormat == "rally" then
        KE_RALLY.resetForStart(allowRepair, tonumber(radius) or state.finish_radius or 15,
            state.rally_surface, useRandomStart, state.race_selection)
    else
        state.rally_retry = nil
    end
    state.route_retry = nil
    state.race_log_deferred = false

    local autoMode = (autoFormat == "ring") and "ring" or "auto"
    if not requestRandomFinish(targetPid, autoMode, 700, 3200) then
        state.pending_random_race = nil
        if autoFormat == "rally" then state.rally_retry = nil end
        return false
    end
    if autoFormat == "ring" then
        broadcast(T("Авто-режим: кольцо", "Auto mode: ring"))
    elseif autoFormat == "rally" then
        broadcast(T("Авто-режим: ралли", "Auto mode: rally"))
    else
        broadcast(derby and T("Авто-режим: дерби", "Auto mode: derby") or T("Авто-режим: заезд", "Auto mode: race"))
    end
    return true
end

function ke_onSendPos(playerID, data)
    local raw, seq = KE_TRACK.splitPickSeq(data)
    local asked = state.pending_random_race
    if asked and asked.asked_pid == playerID
        and not KE_TRACK.pickSeqAccepted(asked.pick_seq, seq) then
        return
    end
    if state.phase ~= "idle" and state.phase ~= "finished" then
        -- A picker reply that arrives after the event changed must not leave a
        -- pending launch behind.
        state.pending_random_race = nil
        MP.SendChatMessage(playerID, T("[Кунецка] Нельзя менять финиш во время заезда/старта.", "[Kunetska] You cannot move the finish during a race/start."))
        return
    end
    -- Only the player the server asked may answer the picker (same rule as
    -- ke_onSendStart): a stranger's reply must not move the finish or clear
    -- the pending launch.
    if not asked then
        MP.SendChatMessage(playerID, T("[Кунецка] Случайный финиш сейчас не выбирается.", "[Kunetska] No random finish is being picked right now."))
        return
    end
    if asked.asked_pid and playerID ~= asked.asked_pid then
        MP.SendChatMessage(playerID, T("[Кунецка] Финиш сейчас выбирает другой игрок — подожди.", "[Kunetska] Another player is picking the finish — wait."))
        return
    end
    if raw == "NONE" or raw == "" then
        local pending = state.pending_random_race
        if pending and KE_ROUTE.advanceFinish(pending) then
            KE.writeStateJson()
            return
        end
        state.pending_random_race = nil
        KE_ROUTE.finishExhausted(pending, "finish_not_found")
        return
    end
    local parts = {}
    for token in (raw .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    local x, y, z = finiteNum(parts[1], -1e6, 1e6), finiteNum(parts[2], -1e6, 1e6), finiteNum(parts[3], -1e6, 1e6)
    local label = keSanitizeFinishLabel(parts[4] or "")
    local surface = parts[5] and tostring(parts[5]):lower() or ""
    if not x or not y or not z then
        local badPending = state.pending_random_race
        if badPending and KE_ROUTE.advanceFinish(badPending) then
            KE.writeStateJson()
            return
        end
        state.pending_random_race = nil
        if badPending and (badPending.route_retry or badPending.race_format == "ring"
            or badPending.rally_retry or badPending.race_format == "rally") then
            KE_ROUTE.finishExhausted(badPending, "bad_finish")
        else
            MP.SendChatMessage(playerID, T("[Кунецка] Не удалось определить координаты (сядь в машину).", "[Kunetska] Could not get your coordinates (get in a car)."))
            if badPending then KE_ROUTE.finishExhausted(badPending, "bad_finish") end
        end
        return
    end
    if surface == "asphalt" or surface == "gravel" then
        state.rally_surface = surface
        if state.pending_random_race then state.pending_random_race.surface = surface end
        if (state.pending_random_race and state.pending_random_race.race_format == "rally")
            or (state.configured_format or state.race_format) == "rally" then
            sendRallySurface(-1)
        end
    end
    if asked and asked.race_format == "rally" and not state.rally_retry then
        -- Keep the pre-rally saved finish for rollback on cancel.
        KE_RALLY.resetForStart(asked.allow_repair, asked.radius,
            asked.surface or state.rally_surface, asked.random_start, state.race_selection)
    end
    local r = (state.finish and state.finish.radius) or state.finish_radius or 15
    if state.pending_random_race and state.pending_random_race.radius then
        r = state.pending_random_race.radius
    end
    r = math.max(1, math.min(1000, finiteNum(r) or 15))
    state.finish = { x = x, y = y, z = z, radius = r, label = label }
    state.finish_radius = r
    local pname = MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
    if label ~= "" and label ~= "вручную" then
        broadcast(string.format(T("Выбран случайный финиш: %s (радиус %dм).", "Random finish selected: %s (radius %d m)."), label, r))
    else
        broadcast(string.format(T("%s установил точку финиша (%.1f, %.1f, %.1f, радиус %dм).", "%s set the finish point (%.1f, %.1f, %.1f, radius %d m)."), pname, x, y, z, r))
    end
    saveFinishPoint()
    KE.writeStateJson()

    local racePending = state.pending_random_race
    state.pending_random_race = nil
    if racePending then
        local raceFormat = racePending.race_format
        startRace(racePending.allow_repair, racePending.radius, racePending.random_start, racePending.derby,
            racePending.skip_format_pick or raceFormat == "rally" or raceFormat == "ring"
                or (state.configured_format or state.race_format) == "rally"
                or (state.configured_format or state.race_format) == "ring",
            raceFormat, true)
    end
end

-- ================= STANDINGS / TARGETING =================
KE.const.STANDINGS_FRESH_SEC = 15

-- Live derby score. p.score is a snapshot refreshed only on repair/finish, so
-- derive it from the component counters; otherwise active derby players all
-- look like 0 points between hits.
KE.standings.standingsScore = function(p)
    local score = (tonumber(p.damage_points) or 0)
        + (tonumber(p.time_points) or 0)
        - (tonumber(p.repair_points) or 0)
    return math.max(0, score)
end

-- Ordered standings used for leader/sabotage targeting:
--   race  -> active racers by smallest dist, then finishers by finish_time
--   derby -> active racers by highest score, then finishers by score
-- Disqualified players are excluded. Active players without a recent position
-- report are only used when no fresh active racer exists. The HUD
-- (sendStandings) keeps its own display ordering.
KE.standings.buildStandings = function()
    local now = os.time()
    local derby = (state.mode == "derby")
    local fresh, stale, finished = {}, {}, {}

    for pid, p in pairs(state.participants) do
        if not p.disq then
            if p.finished then
                finished[#finished + 1] = { pid = pid, p = p }
            else
                local seen = tonumber(p.last_pos_at)
                if seen and (now - seen) <= KE.const.STANDINGS_FRESH_SEC then
                    fresh[#fresh + 1] = { pid = pid, p = p }
                else
                    stale[#stale + 1] = { pid = pid, p = p }
                end
            end
        end
    end

    local active = (#fresh > 0) and fresh or stale

    local function byName(a, b)
        return tostring(a.p.name or "") < tostring(b.p.name or "")
    end

    local function activeRace(a, b)
        local da, db = tonumber(a.p.dist), tonumber(b.p.dist)
        if da and db then
            if da ~= db then return da < db end
        elseif da then
            return true
        elseif db then
            return false
        end
        return byName(a, b)
    end

    local function activeDerby(a, b)
        local sa, sb = KE.standings.standingsScore(a.p), KE.standings.standingsScore(b.p)
        if sa ~= sb then return sa > sb end
        return byName(a, b)
    end

    local function finishedRace(a, b)
        local ta = tonumber(a.p.finish_time) or 1e9
        local tb = tonumber(b.p.finish_time) or 1e9
        if ta ~= tb then return ta < tb end
        return byName(a, b)
    end

    local function finishedDerby(a, b)
        local sa, sb = KE.standings.standingsScore(a.p), KE.standings.standingsScore(b.p)
        if sa ~= sb then return sa > sb end
        return byName(a, b)
    end

    table.sort(active, derby and activeDerby or activeRace)
    table.sort(finished, derby and finishedDerby or finishedRace)

    local ordered = {}
    for _, item in ipairs(active) do ordered[#ordered + 1] = item end
    for _, item in ipairs(finished) do ordered[#ordered + 1] = item end
    for place, item in ipairs(ordered) do item.place = place end
    return ordered
end

-- Active targets in standings places 1..maxPlace, excluding the caster.
-- Finished players are not valid targets (an effect on them does nothing).
local function topStandingCandidates(excludePid, maxPlace)
    local candidates = {}
    for _, item in ipairs(KE.standings.buildStandings()) do
        if item.place <= (maxPlace or 2)
            and item.pid ~= excludePid
            and not item.p.finished
            and not item.p.disq then
            candidates[#candidates + 1] = item
        end
    end
    return candidates
end

-- Target modes for "порча" spheres:
--   random   -> any active racer other than the caster
--   top_self -> standings places 1 and 2 plus the caster as one deduplicated pool
local function pickSabotageCandidates(casterPid, mode)
    local out = {}
    local seen = {}
    if mode == "top_self" then
        local function add(pid, p)
            if not pid or seen[pid] then return end
            if not p or p.finished or p.disq then return end
            seen[pid] = true
            out[#out + 1] = { pid = pid, p = p }
        end
        add(casterPid, state.participants[casterPid])
        for _, item in ipairs(KE.standings.buildStandings()) do
            if item.place <= 2 then
                add(item.pid, item.p)
            end
        end
        return out
    end
    for _, item in ipairs(KE.standings.buildStandings()) do
        if item.pid ~= casterPid and not item.p.finished and not item.p.disq then
            out[#out + 1] = item
        end
    end
    return out
end

local function pickLeaderPid(excludePid)
    for _, item in ipairs(KE.standings.buildStandings()) do
        if item.pid ~= excludePid and not item.p.finished then
            return item.pid
        end
    end
    return nil
end

-- ================= VEHICLE ABILITIES (LOGIC) =================
function abilitiesAllowed()
    if not moduleFlags.powerups then return false end
    if state.powerup_mode ~= "abilities" then return false end
    if state.race_format == "drag" then return false end
    return state.phase == "racing"
end

function abilityVehicleClass(model)
    local wanted = tostring(model or ""):gsub("^%s+", ""):gsub("%s+$", ""):lower()
    if wanted == "" then return "other" end
    local f = io.open(KE_VEHICLE_CLASSES_FILE, "r")
    if not f then return "other" end
    local found = nil
    for line in f:lines() do
        line = line:gsub("\r", "")
        local key, cls = line:match("^([^|]+)|([^|]+)")
        if key and cls then
            key = key:gsub("^%s+", ""):gsub("%s+$", ""):lower()
            cls = cls:gsub("^%s+", ""):gsub("%s+$", ""):lower()
            if key == wanted and KE_ABILITY_CLASSES[cls] then
                found = cls
                break
            end
        end
    end
    f:close()
    return found or "other"
end

function abilityRosterForClass(class)
    return KE_ABILITY_ROSTERS[class] or KE_ABILITY_ROSTERS.other
end

function abilityRosterPayload(playerID)
    if not abilitiesAllowed() then return "off" end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return "off" end
    local class = abilityVehicleClass(KE.carModelOf(playerID))
    local roster = abilityRosterForClass(class)
    local now = os.time()
    local ready = p.ability_ready or {}
    local parts = {}
    for _, id in ipairs(roster) do
        local meta = KE_ABILITY_META[id]
        local cd = meta and meta.cooldown or 0
        local remaining = math.max(0, math.floor((tonumber(ready[id]) or 0) - now))
        parts[#parts + 1] = id .. ":" .. tostring(cd) .. ":" .. tostring(remaining)
    end
    return class .. "|" .. table.concat(parts, "|")
end

function sendAbilityRoster(playerID)
    if playerID == nil then return end
    MP.TriggerClientEvent(playerID, "ke_ability_roster", abilityRosterPayload(playerID))
end

function abilityOffToParticipants()
    for pid in pairs(state.participants) do
        MP.TriggerClientEvent(pid, "ke_ability_roster", "off")
    end
end

function abilityDeny(playerID, reason)
    MP.TriggerClientEvent(playerID, "ke_ability_denied", reason)
end

-- Other active participants ordered by standings, plus a deterministic
-- participant-table fallback for anything KE.standings.buildStandings() did not cover.
function abilityActiveTargets(casterPid)
    local targets, seen = {}, {}
    for _, item in ipairs(KE.standings.buildStandings()) do
        if item.pid ~= casterPid and not item.p.finished and not item.p.disq then
            targets[#targets + 1] = { pid = item.pid, p = item.p }
            seen[item.pid] = true
        end
    end
    local extra = {}
    for pid, tp in pairs(state.participants) do
        if pid ~= casterPid and not seen[pid] and not tp.finished and not tp.disq then
            extra[#extra + 1] = { pid = pid, p = tp }
        end
    end
    table.sort(extra, function(a, b)
        local na, nb = tonumber(a.pid), tonumber(b.pid)
        if na and nb then return na < nb end
        return tostring(a.pid) < tostring(b.pid)
    end)
    for _, item in ipairs(extra) do targets[#targets + 1] = item end
    return targets
end

function ke_onAbilityStateReq(playerID, data)
    sendAbilityRoster(playerID)
end

function ke_onUseAbility(playerID, data)
    if not abilitiesAllowed() then
        if state.participants[playerID] then abilityDeny(playerID, "unavailable") end
        return
    end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then
        if p then abilityDeny(playerID, "unavailable") end
        return
    end
    local slot = tonumber(data)
    if not slot or slot ~= math.floor(slot) then return end
    slot = math.floor(slot)
    local class = abilityVehicleClass(KE.carModelOf(playerID))
    local roster = abilityRosterForClass(class)
    if slot < 1 or slot > #roster then return end
    local id = roster[slot]
    local meta = KE_ABILITY_META[id]
    if not meta then return end
    if not KE.io.allowAt(playerID, "ke_use_ability", 1) then
        abilityDeny(playerID, "cooldown")
        return
    end
    local now = os.time()
    p.ability_ready = p.ability_ready or {}
    if now < (tonumber(p.ability_ready[id]) or 0) then
        abilityDeny(playerID, "cooldown")
        return
    end
    local targetPid, targetP = nil, nil
    if not meta.self_effect then
        local targets = abilityActiveTargets(playerID)
        if #targets == 0 then
            abilityDeny(playerID, "no_target")
            return
        end
        local chosen
        if state.sabotage_target == "random" then
            chosen = targets[math.random(1, #targets)]
        else
            chosen = targets[1]
        end
        targetPid, targetP = chosen.pid, chosen.p
        if now < (tonumber(targetP.shield_until) or 0)
            or (state.mode == "derby" and now < (tonumber(targetP.derby_armor_until) or 0)) then
            abilityDeny(playerID, "target_shielded")
            return
        end
    end
    p.ability_ready[id] = now + (meta.cooldown or 0)
    if meta.self_effect == "nitro" then
        MP.TriggerClientEvent(playerID, "ke_ability_effect", "nitro")
    elseif meta.self_effect == "shield" then
        p.shield_until = math.max(p.shield_until or 0, now + 10)
        MP.TriggerClientEvent(playerID, "ke_ability_effect", "shield")
    elseif meta.self_effect == "trampoline" then
        MP.TriggerClientEvent(playerID, "ke_ability_effect", "trampoline")
    else
        MP.TriggerClientEvent(targetPid, meta.target_event, meta.target_payload)
        local casterName = p.name or MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
        local targetName = targetP.name or ("ID " .. tostring(targetPid))
        broadcast(string.format(T("[Способности] %s применил «%s» против %s!", "[Abilities] %s used %s on %s!"),
            casterName, T(meta.name_ru, meta.name_en), targetName))
    end
    sendAbilityRoster(playerID)
end

-- Race balance: trailing players get a catch-up boost, the leader of a pack
-- gets a periodic shield. Packets go straight to each client so no state file
-- or dashboard round-trip is involved.
--   ke_balance payload: mode|level|gap|place
--   ke_powerup_granted payload: "0|shield" (dummy id + shield kind)
local function sendBalanceUpdates()
    if not powerupsAllowed() or not state.balance_enabled or state.phase ~= "racing" then return end
    if state.race_format == "drag" then return end
    local active = {}
    for pid, p in pairs(state.participants) do
        local dist = tonumber(p.dist)
        if dist and not p.finished and not p.disq then
            active[#active + 1] = { pid = pid, p = p, dist = dist }
        end
    end
    if #active == 0 then return end
    table.sort(active, function(a, b)
        if a.dist ~= b.dist then return a.dist < b.dist end
        return a.pid < b.pid
    end)

    local leaderDist = active[1].dist
    local total = #active
    for place, item in ipairs(active) do
        local gap = math.max(0, math.floor(item.dist - leaderDist))
        local mode, level = "pack", 0
        if gap >= 900 then
            mode, level = "chase", 3
        elseif gap >= 500 then
            mode, level = "chase", 2
        elseif gap >= 250 then
            mode, level = "chase", 1
        end
        if place == 1 and total >= 3 then
            mode, level = "leader", 0
        end
        MP.TriggerClientEvent(item.pid, "ke_balance",
            string.format("%s|%d|%d|%d", mode, level, gap, place))

        if place == 1 and total >= 3 then
            local now = os.time()
            if now - (item.p.last_leader_shield_at or 0) >= 25 then
                item.p.last_leader_shield_at = now
                item.p.shield_until = math.max(item.p.shield_until or 0, now + 10)
                -- Old clients require a non-empty id before the pipe, so send
                -- a harmless "0" id plus the shield kind.
                MP.TriggerClientEvent(item.pid, "ke_powerup_granted", "0|shield")
            end
        end
    end
end

KE.files.NIGHT_STATE_FILE = runtimePath("night.txt", "night.txt")
KE.files.EVENING_STATE_FILE = runtimePath("evening.txt", "evening.txt")

KE.time.restoreBaseTime = function()
    KE.timeState.override = nil
    state.pending_time_restore = false
    state.current_time = KE.currentClockTime()
    KE.time.broadcastTime(-1)
    KE.writeStateJson()
    return state.current_time ~= nil
end

KE.time.persistTimedEvent = function(file, untilT, base, eventId)
    local f = io.open(file, "w")
    if not f then return end
    -- Format: until|base[|eventId]. The id is optional so files written by an
    -- older plugin version keep loading.
    f:write(string.format("%d|%s|%s\n", untilT, tostring(base or ""),
        (tostring(eventId or ""):gsub("[|\r\n]", ""))))
    f:close()
end

-- Both temporary events share one restore baseline. Only the first event to
-- start captures the clock; the second is refused so the baseline cannot be
-- overwritten.
KE.time.startNightEvent = function(seconds)
    local now = os.time()
    if state.night_until and now < state.night_until then
        broadcast(string.format(T("Ночь уже идёт (осталось %d сек).", "Night is already running (%d sec left)."), state.night_until - now))
        return false
    end
    if state.evening_until and now < state.evening_until then
        broadcast(T("Сейчас идёт «Династия» — ночь не включена, дождитесь окончания.", "Dynasty is running — night not enabled, wait for it to end."))
        return false
    end
    if state.pending_time_event then
        broadcast(T("Другое событие времени уже ожидает ответа клиента.", "Another time event is waiting for the client response."))
        return false
    end
    local dur = math.max(5, tonumber(seconds) or 25)
    return KE.beginPendingTimeEvent({ time = KE.const.NIGHT_TIME, duration = dur, kind = "night" })
end

KE.time.restoreNightNow = function()
    if not state.night_until then return end
    local restore = state.night_restore_time or state.evening_restore_time
    state.night_until = nil
    state.night_restore_time = nil
    state.night_track_broadcast = nil
    os.remove(KE.files.NIGHT_STATE_FILE)
    local now = os.time()
    if state.evening_until and now < state.evening_until then
        -- Another temporary event is still running: keep its sky/time, do not
        -- overwrite it with the base restore yet.
        KE.timeState.override = KE.const.EVENING_TIME
        KE.time.broadcastTime(-1)
        broadcast(T("Ночь закончилась. Время остаётся вечерним («Династия» ещё идёт).", "Night is over. The clock stays at evening (Dynasty is still running)."))
        return
    end
    state.evening_until = nil
    state.evening_restore_time = nil
    state.evening_track_broadcast = nil
    os.remove(KE.files.EVENING_STATE_FILE)
    KE.time.restoreBaseTime()
    broadcast(T("Ночь закончилась. Время возвращено на ", "Night is over. Clock restored to ") .. tostring(state.current_time or restore or T("прежнее", "previous")) .. ".")
end

KE.time.tickNightEvent = function()
    if state.night_until and os.time() >= state.night_until then
        KE.time.restoreNightNow()
    end
end

-- Re-send the night track until the event ends. Clients ignore retries with
-- the same event id, so packet timing cannot leave half the server silent.
KE.time.tickNightTrackBroadcast = function()
    if not moduleFlags.time then
        state.night_track_broadcast = nil
        return
    end
    local b = state.night_track_broadcast
    if not b then return end
    local now = os.time()
    local untilAt = state.night_until or b.until_at
    if not untilAt or now >= untilAt then
        state.night_track_broadcast = nil
        return
    end
    if now >= b.next_at then
        b.next_at = now + 1
        MP.TriggerClientEvent(-1, "ke_night_track", tostring(math.max(1, untilAt - now)) .. "|" .. b.id)
    end
end

-- "Династия": evening time + a 22 s track cut. Same shared baseline and
-- persistence pattern as the night event.
KE.time.startEveningEvent = function(seconds)
    local now = os.time()
    if state.evening_until and now < state.evening_until then
        broadcast(string.format(T("«Династия» уже идёт (осталось %d сек).", "Dynasty is already running (%d sec left)."), state.evening_until - now))
        return false
    end
    if state.night_until and now < state.night_until then
        broadcast(T("Сейчас ночь на трассе — «Династия» не включена, дождитесь окончания.", "Night is on the track — Dynasty not enabled, wait for it to end."))
        return false
    end
    if state.pending_time_event then
        broadcast(T("Другое событие времени уже ожидает ответа клиента.", "Another time event is waiting for the client response."))
        return false
    end
    local dur = math.max(5, tonumber(seconds) or 22)
    return KE.beginPendingTimeEvent({ time = KE.const.EVENING_TIME, duration = dur, kind = "evening" })
end

KE.beginPendingTimeEvent = function(pending)
    if not moduleFlags.time then
        broadcast(T("Модуль времени отключён — эффект времени недоступен.", "Time module is disabled - time effects are unavailable."))
        return false
    end
    if not pending or not KE.currentClockTime() then return false end
    if pending.kind == "night" then
        state.pending_time_event = nil
        local now = os.time()
        local dur = math.max(5, tonumber(pending.duration) or 25)
        state.night_until = now + dur
        state.night_restore_time = KE.currentClockTime()
        KE.timeState.override = KE.const.NIGHT_TIME
        KE.time.broadcastTime(-1)
        local id = tostring(now) .. "-n" .. tostring(math.random(1000, 9999))
        KE.time.persistTimedEvent(KE.files.NIGHT_STATE_FILE, state.night_until, state.night_restore_time, id)
        state.night_track_broadcast = { duration = dur, id = id, next_at = now + 1, until_at = state.night_until }
        MP.TriggerClientEvent(-1, "ke_night_track", tostring(dur) .. "|" .. id)
        broadcast(string.format(T("НОЧЬ НА ТРАССЕ! %d сек, потом время вернётся на %s.", "NIGHT ON THE TRACK! %d sec, then the clock returns to %s."), dur, state.night_restore_time))
        return true
    end
    if pending.kind == "evening" then
        state.pending_time_event = nil
        local now = os.time()
        local dur = math.max(5, tonumber(pending.duration) or 22)
        state.evening_until = now + dur
        state.evening_restore_time = KE.currentClockTime()
        KE.timeState.override = KE.const.EVENING_TIME
        KE.time.broadcastTime(-1)
        local id = tostring(now) .. "-d" .. tostring(math.random(1000, 9999))
        KE.time.persistTimedEvent(KE.files.EVENING_STATE_FILE, state.evening_until, state.evening_restore_time, id)
        state.evening_track_broadcast = { duration = dur, id = id, next_at = now + 1, until_at = state.evening_until }
        MP.TriggerClientEvent(-1, "ke_dynasty_track", tostring(dur) .. "|" .. id)
        broadcast(string.format(T("ДИНАСТИЯ! Вечер на трассе на %d сек.", "DYNASTY! Evening on the track for %d sec."), dur))
        return true
    end
    return false
end

KE.time.restoreEveningNow = function()
    if not state.evening_until then return end
    local restore = state.evening_restore_time or state.night_restore_time
    state.evening_until = nil
    state.evening_restore_time = nil
    state.evening_track_broadcast = nil
    os.remove(KE.files.EVENING_STATE_FILE)
    local now = os.time()
    if state.night_until and now < state.night_until then
        KE.timeState.override = KE.const.NIGHT_TIME
        KE.time.broadcastTime(-1)
        broadcast(T("Вечер закончился. Время остаётся ночным (ночь ещё идёт).", "Evening is over. The clock stays at night (night is still running)."))
        return
    end
    state.night_until = nil
    state.night_restore_time = nil
    state.night_track_broadcast = nil
    os.remove(KE.files.NIGHT_STATE_FILE)
    KE.time.restoreBaseTime()
    broadcast(T("Вечер закончился. Время возвращено на ", "Evening is over. Clock restored to ") .. tostring(state.current_time or restore or T("прежнее", "previous")) .. ".")
end

KE.time.tickEveningEvent = function()
    if state.evening_until and os.time() >= state.evening_until then
        KE.time.restoreEveningNow()
    end
end

KE.time.tickEveningTrackBroadcast = function()
    if not moduleFlags.time then
        state.evening_track_broadcast = nil
        return
    end
    local b = state.evening_track_broadcast
    if not b then return end
    local now = os.time()
    local untilAt = state.evening_until or b.until_at
    if not untilAt or now >= untilAt then
        state.evening_track_broadcast = nil
        return
    end
    if now >= b.next_at then
        b.next_at = now + 1
        -- Retries carry the remaining seconds, never the original duration.
        MP.TriggerClientEvent(-1, "ke_dynasty_track", tostring(math.max(1, untilAt - now)) .. "|" .. b.id)
    end
end

KE.time.readTimedEventFile = function(path)
    local f = io.open(path, "r")
    if not f then return nil, nil, nil end
    local line = f:read("*l") or ""
    f:close()
    -- until|base[|eventId]; the id is optional for pre-upgrade files.
    local untilT, base, eventId = line:match("^(%d+)|([^|]*)|?(.*)$")
    untilT = tonumber(untilT)
    if not untilT or untilT <= 0 then
        os.remove(path)
        return nil, nil, nil
    end
    eventId = (eventId ~= nil and eventId ~= "") and eventId or nil
    return untilT, ((base and base ~= "") and base or nil), eventId
end

-- Resume or expire persistent night/evening state after a plugin restart.
KE.time.loadTimedEventsState = function()
    if not moduleFlags.time then
        -- The time module owns the clock; never revive old night/evening
        -- timers or track broadcasts while it is disabled.
        os.remove(KE.files.NIGHT_STATE_FILE)
        os.remove(KE.files.EVENING_STATE_FILE)
        state.night_until = nil
        state.night_restore_time = nil
        state.night_track_broadcast = nil
        state.evening_until = nil
        state.evening_restore_time = nil
        state.evening_track_broadcast = nil
        KE.timeState.override = nil
        return
    end
    local now = os.time()
    local nUntil, nBase, nId = KE.time.readTimedEventFile(KE.files.NIGHT_STATE_FILE)
    local eUntil, eBase, eId = KE.time.readTimedEventFile(KE.files.EVENING_STATE_FILE)
    local base = nBase or eBase
    local nightActive = (nUntil and nUntil > now) or false
    local eveningActive = (eUntil and eUntil > now) or false

    if nightActive then
        state.night_until = nUntil
        state.night_restore_time = base
    else
        os.remove(KE.files.NIGHT_STATE_FILE)
    end
    if eveningActive then
        state.evening_until = eUntil
        state.evening_restore_time = base
    else
        os.remove(KE.files.EVENING_STATE_FILE)
    end
    if base and KE.timeState.base_todo == nil then
        KE.timeState.base_todo, KE.timeState.base_epoch = KE.time.timeToTodo(base), now
        KE.time.persistTimeState()
    end

    if nightActive then KE.timeState.override = KE.const.NIGHT_TIME
    elseif eveningActive then KE.timeState.override = KE.const.EVENING_TIME end

    if not nightActive and not eveningActive then
        KE.time.broadcastTime(-1)
        return
    end

    if nightActive then
        -- Reuse the persisted event id so clients that are still playing the
        -- track during a plugin reload do not restart it.
        local id = nId or (tostring(now) .. "-n" .. tostring(math.random(1000, 9999)))
        state.night_track_broadcast = { id = id, next_at = now + 1, until_at = nUntil }
    end
    -- Never run both tracks at once; if legacy state has both, night wins.
    if eveningActive and not nightActive then
        local id = eId or (tostring(now) .. "-d" .. tostring(math.random(1000, 9999)))
        state.evening_track_broadcast = { id = id, next_at = now + 1, until_at = eUntil }
    end
end

-- Fairness helpers shared by cut and Ctrl-nodegrabber checks. They live here
-- (after every dependency is declared) to keep the top-level local count low.
local function cutPenaltyAllowed()
    return state.checkpoints_enabled == true
        and state.mode ~= "derby" and state.race_format ~= "derby"
        and state.race_format ~= "drag"
end

function ke_broadcastFairnessConfig(playerID)
    local payload = string.format("%s|%d|%d|%s|%d|%d",
        state.cut_mode or "penalty",
        tonumber(state.cut_penalty_sec) or 10,
        tonumber(state.cut_limit) or 3,
        state.drag_mode or "penalty",
        tonumber(state.drag_penalty_sec) or 20,
        tonumber(state.drag_limit) or 3)
    MP.TriggerClientEvent(playerID or -1, "ke_fairness_config", payload)
end

function ke_onFairnessReq(playerID, data)
    local players = MP.GetPlayers() or {}
    if not (players[playerID] or players[tostring(playerID)]) then return end
    ke_broadcastFairnessConfig(playerID)
end

function ke_onRecoverReq(playerID, data)
    if state.phase ~= "racing" then
        MP.TriggerClientEvent(playerID, "ke_recover_denied", "not_racing")
        return
    end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then
        MP.TriggerClientEvent(playerID, "ke_recover_denied", "unavailable")
        return
    end
    if not KE.io.allowAt(playerID, "ke_recover", 5) then
        MP.TriggerClientEvent(playerID, "ke_recover_denied", "cooldown")
        return
    end
    p.recoveries = (p.recoveries or 0) + 1
    -- Client teleports back to the route/checkpoint; do not treat that jump
    -- as a route cut or an impossibly fast sector, but keep reset accounting
    -- independent so a real reset after recovery is still counted.
    p.ignore_route_until = math.max(p.ignore_route_until or 0, os.time() + 6)
    -- Temporary ghosting after the recovery teleport: the client ghosts its
    -- own car and every other client ghosts the recovered player's cars.
    local ghostSec = KE.const.GHOST_SECONDS
    p.ghost_until = math.max(p.ghost_until or 0, os.time() + ghostSec)
    KE.writeStateJson()
    MP.TriggerClientEvent(-1, "ke_ghost", tostring(playerID) .. "|" .. tostring(ghostSec))
    MP.TriggerClientEvent(playerID, "ke_recover_ok", string.format("%d", p.recoveries))
end

local function applyCutPenalty(playerID, p, missing, detail)
    if not p or p.disq then return 0 end
    local mode = state.cut_mode or "penalty"
    local text = detail or ""
    if mode == "off" then
        KE.io.logIncident(playerID, "cut", text)
        return 0
    end
    local limit = math.max(0, math.min(10, math.floor(tonumber(state.cut_limit) or 3)))
    if mode == "disq" then
        p.cut_count = (p.cut_count or 0) + 1
        KE.io.logIncident(playerID, "cut", text)
        MP.TriggerClientEvent(playerID, "ke_fairness_violation",
            string.format("cut|%d|%d|0|disq", p.cut_count, limit))
        p.disq = true
        p.dq_reason = "cut"
        KE.io.logIncident(playerID, "dq", "cut disqualification")
        MP.TriggerClientEvent(playerID, "ke_disq", T("Дисквалификация: срез трассы!", "Disqualified: track cut!"))
        broadcast(string.format(T("%s дисквалифицирован за срез трассы!", "%s was disqualified for cutting the track!"), p.name))
        KE.writeStateJson()
        if KE.sendStandings then KE.sendStandings() end
        checkAllFinished()
        return 0
    end
    local perCp = math.max(5, math.min(60, math.floor(tonumber(state.cut_penalty_sec) or 10)))
    local count = math.max(0, math.floor(tonumber(missing) or 0))
    local amount = math.min(perCp * 6, count * perCp)
    if amount <= 0 then return 0 end
    local willDq = limit > 0 and ((p.cut_count or 0) + 1) >= limit
    p.penalty_sec = (p.penalty_sec or 0) + amount
    p.cut_penalties = (p.cut_penalties or 0) + amount
    p.cut_count = (p.cut_count or 0) + 1
    KE.io.logIncident(playerID, "cut", text)
    MP.TriggerClientEvent(playerID, "ke_fairness_violation",
        string.format("cut|%d|%d|%d|%s", p.cut_count, limit, amount, willDq and "disq" or "penalty"))
    if willDq then
        p.disq = true
        p.dq_reason = "cut_limit"
        KE.io.logIncident(playerID, "dq", "cut limit exceeded")
        MP.TriggerClientEvent(playerID, "ke_disq", T("Дисквалификация: превышен лимит срезов!", "Disqualified: track cut limit exceeded!"))
        broadcast(string.format(T("%s дисквалифицирован за срезы трассы, нарушений: %d!", "%s was disqualified for track cuts, violations: %d!"), p.name, p.cut_count))
        KE.writeStateJson()
        if KE.sendStandings then KE.sendStandings() end
        checkAllFinished()
    end
    return amount
end

local function recordDragViolation(playerID, p, detail)
    if not p or p.disq then return false end
    local mode = state.drag_mode or "penalty"
    if mode == "off" then return false end
    if not KE.io.allowAt(playerID, "ke_nodegrab", 1) then return false end
    local penaltySec = math.max(5, math.min(120, math.floor(tonumber(state.drag_penalty_sec) or 20)))
    local limit = math.max(0, math.min(10, math.floor(tonumber(state.drag_limit) or 3)))
    local text = detail or "nodegrabber drag"
    p.drag_violations = (p.drag_violations or 0) + 1
    local count = p.drag_violations
    local willDq = limit > 0 and count >= limit
    KE.io.logIncident(playerID, "drag", text)
    if mode == "disq" then
        MP.TriggerClientEvent(playerID, "ke_fairness_violation",
            string.format("drag|%d|%d|0|disq", count, limit))
        p.disq = true
        p.dq_reason = "nodegrabber_drag"
        KE.io.logIncident(playerID, "dq", "nodegrabber drag disqualification")
        MP.TriggerClientEvent(playerID, "ke_disq", T("Дисквалификация: перетягивание машины (Ctrl)!", "Disqualified: pulling the car (Ctrl)!"))
        broadcast(string.format(T("%s дисквалифицирован за перетягивание машины (Ctrl), нарушений: %d!", "%s was disqualified for pulling the car (Ctrl), violations: %d!"), p.name, count))
        KE.writeStateJson()
        if KE.sendStandings then KE.sendStandings() end
        checkAllFinished()
        return true
    end
    p.penalty_sec = (p.penalty_sec or 0) + penaltySec
    MP.TriggerClientEvent(playerID, "ke_fairness_violation",
        string.format("drag|%d|%d|%d|%s", count, limit, penaltySec, willDq and "disq" or "penalty"))
    local limitText = limit > 0 and string.format("%d/%d", count, limit) or tostring(count)
    if willDq then
        p.disq = true
        p.dq_reason = "nodegrabber_drag"
        KE.io.logIncident(playerID, "dq", "nodegrabber drag limit exceeded")
        MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Перетягивание машины (Ctrl)! Штраф %s", "Pulling the car (Ctrl)! %s penalty"), KE.time.formatTimeDelta(penaltySec)))
        MP.TriggerClientEvent(playerID, "ke_disq", T("Дисквалификация: перетягивание машины (Ctrl)!", "Disqualified: pulling the car (Ctrl)!"))
        broadcast(string.format(T("%s дисквалифицирован за перетягивание машины (Ctrl), нарушений: %d!", "%s was disqualified for pulling the car (Ctrl), violations: %d!"), p.name, count))
        KE.writeStateJson()
        if KE.sendStandings then KE.sendStandings() end
        checkAllFinished()
        return true
    end
    MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Перетягивание машины (Ctrl)! Штраф %s", "Pulling the car (Ctrl)! %s penalty"), KE.time.formatTimeDelta(penaltySec)))
    broadcast(string.format(T("%s тянет машину через Ctrl! Штраф %s (всего штраф: %s, нарушение %s)", "%s is pulling the car with Ctrl! %s penalty (total penalty: %s, violation %s)"), p.name, KE.time.formatTimeDelta(penaltySec), KE.time.formatTimeDelta(p.penalty_sec), limitText))
    KE.writeStateJson()
    return true
end

-- Throttled server-side diagnostics for rejected ke_cp/ke_cp_total packets so
-- a stuck checkpoint can be diagnosed from events.ndjson without log spam.
KE_CP = {}
function KE_CP.logIgnored(pid, reason, detail)
    if not KE.io.allowAt(pid or -1, "ke_cp_ignored:" .. tostring(reason), 2) then return end
    local extra = detail and tostring(detail):gsub("[|\r\n]", " "):sub(1, 120) or ""
    KE.io.logIncident(pid or -1, "cp_ignored", tostring(reason) .. (extra ~= "" and (" " .. extra) or ""))
end

function ke_onCpTotal(playerID, data)
    if state.phase ~= "countdown" and state.phase ~= "racing" then
        KE_CP.logIgnored(playerID, "phase_total", tostring(state.phase))
        return
    end
    local p = state.participants[playerID]
    if not p then
        KE_CP.logIgnored(playerID, "not_participant_total")
        return
    end
    if p.finished or p.disq then
        KE_CP.logIgnored(playerID, "closed_total", p.finished and "finished" or "disq")
        return
    end
    local total = tonumber(tostring(data or ""):match("^%s*(%d+)%s*$"))
    if not total or total < 0 or total > 1000 then
        KE_CP.logIgnored(playerID, "malformed_total", tostring(data or ""):sub(1, 40))
        return
    end
    total = math.floor(total)
    if p.cp_total ~= nil and p.cp_total ~= total and (tonumber(p.cp_total) or 0) > 0 then
        KE_CP.logIgnored(playerID, "cp_total_changed",
            tostring(p.cp_total) .. "->" .. tostring(total))
    end
    if p.cp_total ~= total then
        p.cp_total = total
        KE.writeStateJson()
    end
end

function ke_onPosUpdate(playerID, data)
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local d = finiteNum(data, 0, 1e7)
    if d then
        local now = os.time()
        local prev = p.dist
        local jumped = false
        if prev ~= nil then
            local dt = math.max(0, now - (p.last_pos_at or now))
            local drop = prev - d
            local protected = now < (state.grace_until or 0) or now < (p.ignore_reset_until or 0)
                or now < (p.ignore_route_until or 0)
            if not protected and drop > math.max(100, dt * 150) then
                -- A forward teleport/pull along the route is a track cut, not
                -- a Ctrl-drag. Accept the new distance after reporting it once
                -- so the same jump cannot be punished again on the next tick.
                local detail = string.format("route jump -%.0fm", drop)
                if cutPenaltyAllowed() then
                    local amount = applyCutPenalty(playerID, p, 1, detail)
                    if amount and amount > 0 and not p.disq then
                        MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Резкий скачок по маршруту! Штраф %s", "Route jump! %s penalty"), KE.time.formatTimeDelta(amount)))
                        broadcast(string.format(T("%s резко скачнул по маршруту! Штраф %s (всего штраф: %s)", "%s jumped along the route! %s penalty (total penalty: %s)"), p.name, KE.time.formatTimeDelta(amount), KE.time.formatTimeDelta(p.penalty_sec)))
                    end
                else
                    KE.io.logIncident(playerID, "cut", detail)
                end
                p.cut_since_cp = true
                jumped = true
            end
        end
        p.dist = d
        p.last_pos_at = now
        if jumped then
            p.cp_last_at = now
            p.cp_last_dist = d
            KE.writeStateJson()
        end
    end
end

-- Client-reported off-route shortcut. The client tracks the episode (>35 m
-- off the route, 3 s warning, >100 m forward progress, reset within 25 m)
-- and sends the payload only in cut formats with cut_mode != off; the server
-- keeps its own 3 s throttle and cut penalty/DQ rules.
function ke_onOffroute(playerID, data)
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    if not KE.io.allowAt(playerID, "ke_offroute", 3) then return end
    local payload = tostring(data or ""):gsub("[\r\n\t]", " "):sub(1, 80)
    local detail = "offroute shortcut" .. (payload ~= "" and (" " .. payload) or "")
    if cutPenaltyAllowed() then
        local amount = applyCutPenalty(playerID, p, 1, detail)
        if amount and amount > 0 and not p.disq then
            MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Срез вне трассы! Штраф %s", "Off-route shortcut! %s penalty"), KE.time.formatTimeDelta(amount)))
            broadcast(string.format(T("%s срезал вне трассы! Штраф %s (всего штраф: %s)", "%s cut off-route! %s penalty (total penalty: %s)"), p.name, KE.time.formatTimeDelta(amount), KE.time.formatTimeDelta(p.penalty_sec)))
        end
        KE.writeStateJson()
    else
        KE.io.logIncident(playerID, "cut", detail)
    end
    p.cut_since_cp = true
end

function ke_onNodegrab(playerID, data)
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local detail = "nodegrabber drag"
    local moved = tonumber(tostring(data or ""):match("^%s*([%d%.]+)"))
    if moved and moved == moved and moved >= 0 and moved < 1e6 then
        detail = string.format("nodegrabber drag %.1fm", moved)
    end
    recordDragViolation(playerID, p, detail)
end

function ke_onCheckpoint(playerID, data)
    if state.phase ~= "racing" then
        KE_CP.logIgnored(playerID, "phase", tostring(state.phase))
        return
    end
    local p = state.participants[playerID]
    if not p then
        KE_CP.logIgnored(playerID, "not_participant")
        return
    end
    if p.finished or p.disq then
        KE_CP.logIgnored(playerID, p.finished and "finished" or "disq")
        return
    end

    local indexRaw, totalRaw = tostring(data or ""):match("^(%d+)|(%d+)$")
    local index, total = tonumber(indexRaw), tonumber(totalRaw)
    if not index or not total or index == math.huge or total == math.huge
        or index ~= math.floor(index) or total ~= math.floor(total)
        or total <= 0 or index < 1 or index > total then
        KE_CP.logIgnored(playerID, "malformed", tostring(data or ""):sub(1, 40))
        return
    end

    local progress = tonumber(p.cp_progress) or 0
    if index <= progress then
        KE_CP.logIgnored(playerID, "duplicate",
            string.format("index=%d progress=%d total=%d", index, progress, total))
        return
    end
    local now = os.time()
    if index > progress + 1 then
        local skipped = index - progress - 1
        if p.cut_since_cp then
            skipped = math.max(0, skipped - 1)
            p.cut_since_cp = false
        end
        if skipped > 0 then
            local detail = string.format("checkpoint %d/%d", progress, total)
            if cutPenaltyAllowed() then
                local amount = applyCutPenalty(playerID, p, skipped, detail)
                if amount and amount > 0 and not p.disq then
                    MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Пропущен чекпоинт! Штраф %s", "Checkpoint skipped! %s penalty"), KE.time.formatTimeDelta(amount)))
                    broadcast(string.format(T("%s пропустил чекпоинт! Штраф %s (всего штраф: %s)", "%s skipped a checkpoint! %s penalty (total penalty: %s)"), p.name, KE.time.formatTimeDelta(amount), KE.time.formatTimeDelta(p.penalty_sec)))
                end
                KE.writeStateJson()
            else
                KE.io.logIncident(playerID, "cut", detail)
            end
        end
    elseif p.cp_last_at and p.cp_last_dist and p.dist then
        local dt = now - p.cp_last_at
        local protected = now < (state.grace_until or 0) or now < (p.ignore_reset_until or 0)
            or now < (p.ignore_route_until or 0)
        local moved = p.cp_last_dist - p.dist
        if not protected and dt >= 2 and moved > 0 and moved / dt > 150 then
            local detail = string.format("sector too fast %.0fm in %.0fs", moved, dt)
            if cutPenaltyAllowed() then
                local amount = applyCutPenalty(playerID, p, 1, detail)
                if amount and amount > 0 and not p.disq then
                    MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Слишком быстрый участок! Штраф %s", "Sector too fast! %s penalty"), KE.time.formatTimeDelta(amount)))
                    broadcast(string.format(T("%s проскочил участок слишком быстро! Штраф %s (всего штраф: %s)", "%s went through a sector too fast! %s penalty (total penalty: %s)"), p.name, KE.time.formatTimeDelta(amount), KE.time.formatTimeDelta(p.penalty_sec)))
                end
                KE.writeStateJson()
            else
                KE.io.logIncident(playerID, "cut", detail)
            end
        end
    end
    p.cut_since_cp = false
    p.cp_last_at = now
    p.cp_last_dist = p.dist
    p.cp_progress = index
    local knownTotal = tonumber(p.cp_total) or 0
    if knownTotal > 0 and knownTotal ~= total then
        KE_CP.logIgnored(playerID, "cp_total_mismatch",
            string.format("known=%d packet=%d index=%d", knownTotal, total, index))
    elseif knownTotal <= 0 then
        p.cp_total = total
    end
    KE.writeStateJson()
end

-- Client explicitly reports route-matcher alignment after a physical
-- checkpoint pass on a self-overlapping track (the matcher re-anchors to the
-- passed checkpoint's route distance). Resync the distance and sector baseline
-- so the one-time alignment is not charged as a route jump or fast sector.
function ke_onCpRealign(playerID, data)
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local d = finiteNum(data, 0, 1e7)
    if not d then return end
    local now = os.time()
    p.dist = d
    p.last_pos_at = now
    if p.cp_last_dist ~= nil then
        p.cp_last_dist = d
    end
    KE.writeStateJson()
end

function ke_onCut(playerID, data)
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local currentRaw, totalRaw = tostring(data or ""):match("^(%d+)|(%d+)$")
    local current, total = tonumber(currentRaw), tonumber(totalRaw)
    if not current or not total or total <= 0 or current < 1 then return end
    if current > total then return end
    if not KE.io.allowAt(playerID, "ke_cut", 2) then return end
    local passed = current - 1
    local originalMissing = total - passed
    local missing = originalMissing
    if p.cut_since_cp then
        missing = math.max(0, missing - 1)
        p.cut_since_cp = false
    end
    local charged = p.cut_finish_charged or 0
    local effective = math.max(0, missing - charged)
    p.cut_finish_charged = math.max(charged, originalMissing)
    if effective < 1 then return end
    local detail = string.format("checkpoint %d/%d", passed, total)
    if cutPenaltyAllowed() then
        local amount = applyCutPenalty(playerID, p, effective, detail)
        if amount and amount > 0 and not p.disq then
            MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Срез трассы! Штраф %s", "Track cut! %s penalty"), KE.time.formatTimeDelta(amount)))
            broadcast(string.format(T("%s срезал трассу (%d/%d)! Штраф %s (всего штраф: %s)", "%s cut the track (%d/%d)! %s penalty (total penalty: %s)"), p.name, passed, total, KE.time.formatTimeDelta(amount), KE.time.formatTimeDelta(p.penalty_sec)))
        end
        KE.writeStateJson()
    else
        KE.io.logIncident(playerID, "cut", detail)
    end
end

function ke_onArrived(playerID, data)
    if KE.duelState.active and KE.duelState.phase == "racing" and (playerID == KE.duelState.p1 or playerID == KE.duelState.p2) then
        local elapsed = os.time() - (KE.duelState.start_time or 0)
        if elapsed < 3 then
            -- A duel cannot be won in three seconds. The client has already
            -- marked itself finished and cannot resend ke_arrived, so leaving
            -- the duel active would block every event until the 20 min timeout.
            MP.TriggerClientEvent(playerID, "ke_finish_rejected", "too_fast")
            local msg = T("Слишком быстро — точка финиша слишком близко, дуэль отменена.",
                "Too fast — the finish point is too close, duel cancelled.")
            MP.SendChatMessage(-1, T("[Дуэль 1x1] ", "[Duel 1x1] ") .. msg)
            KE.duel.stopDuel(msg)
            return
        end
        local winName = MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
        local loserPid = (playerID == KE.duelState.p1) and KE.duelState.p2 or KE.duelState.p1
        local loseName = MP.GetPlayerName(loserPid) or T("Соперник", "Opponent")
        -- Duel wins stay out of /top: only group races feed the race leaderboard.
        MP.SendChatMessage(-1, string.format(T("[Дуэль 1x1] ПОБЕДА: %s обогнал %s за %s!", "[Duel 1x1] WIN: %s beat %s in %s!"), winName, loseName, KE.time.formatTime(elapsed)))
        KE.duel.stopDuel(T("Победил " .. winName .. " (" .. KE.time.formatTime(elapsed) .. ")!", "Winner: " .. winName .. " (" .. KE.time.formatTime(elapsed) .. ")!"))
        return
    end
    if state.phase ~= "racing" then
        local lateP = state.participants[playerID]
        if lateP and not lateP.finished and not lateP.disq then
            MP.TriggerClientEvent(playerID, "ke_finish_rejected", "invalid")
        end
        return
    end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    -- Ring finishes only through ke_lap after all checkpoints of the last lap.
    if state.race_format == "ring" then
        MP.TriggerClientEvent(playerID, "ke_finish_rejected", "invalid")
        return
    end
    local rejectNotice = KE.io.allowAt(playerID, "ke_arrived_reject", 2)

    if cutPenaltyAllowed() and (p.cp_total or 0) > 0 and (p.cp_progress or 0) < p.cp_total then
        local progress = p.cp_progress or 0
        local total = p.cp_total
        local originalMissing = total - progress
        local missing = originalMissing
        if p.cut_since_cp then
            missing = math.max(0, missing - 1)
            p.cut_since_cp = false
        end
        local charged = p.cut_finish_charged or 0
        local effective = math.max(0, missing - charged)
        p.cut_finish_charged = math.max(charged, originalMissing)
        local detail = string.format("checkpoint %d/%d", progress, total)
        local cutMode = state.cut_mode or "penalty"
        if KE.io.allowAt(playerID, "ke_cut", 2) and effective > 0 then
            local amount = applyCutPenalty(playerID, p, effective, detail)
            if amount and amount > 0 and not p.disq then
                MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Финиш без чекпоинтов! Штраф %s", "Finish without checkpoints! %s penalty"), KE.time.formatTimeDelta(amount)))
                broadcast(string.format(T("%s попытался финишировать без чекпоинтов (%d/%d)! Штраф %s (всего штраф: %s)", "%s tried to finish without checkpoints (%d/%d)! %s penalty (total penalty: %s)"), p.name, progress, total, KE.time.formatTimeDelta(amount), KE.time.formatTimeDelta(p.penalty_sec)))
            end
        end
        if cutMode ~= "off" then
            local reason = (p.disq or cutMode == "disq") and "cut" or "checkpoints"
            MP.TriggerClientEvent(playerID, "ke_finish_rejected", reason)
            if rejectNotice then
                MP.SendChatMessage(playerID, string.format(
                    T("Финиш отклонён: не пройдены чекпоинты (%d/%d)", "Finish rejected: checkpoints not passed (%d/%d)"), progress, total))
            end
            KE.writeStateJson()
            return
        end
        KE.writeStateJson()
    end

    if state.mode == "derby" then
        local rawElapsed = os.time() - (state.race_start_time or os.time())
        if rawElapsed < KE.const.MIN_FINISH_SECONDS then
            -- Same misplaced-finish guard as a classic race: a finish in the
            -- first seconds is not a real run and must not bank ~300 points.
            MP.TriggerClientEvent(playerID, "ke_finish_rejected", "too_fast")
            if rejectNotice then
                MP.SendChatMessage(playerID, T("[Кунецка] Финиш слишком близко к старту — результат не записан.",
                    "[Kunetska] The finish is too close to the start — result not recorded."))
            end
            return
        end
        local elapsed = math.max(KE.const.MIN_FINISH_SECONDS, rawElapsed)
        p.finished = true
        p.finish_time = elapsed
        state.finish_seq_counter = (state.finish_seq_counter or 0) + 1
        p.finish_seq = state.finish_seq_counter
        p.dist = 0
        -- Keep time points already collected from orbs; the finish window is
        -- an additive term, not the whole value.
        p.time_points = math.max(0, 300 - elapsed) + (p.time_points or 0)
        p.score = KE.standings.standingsScore(p)
        -- Places and leaderboard are written once in finalizeRaceResults().
        broadcast(string.format(T("[ДЕРБИ] %s: %d очков (урон %d + время %d - ремонт %d).", "[DERBY] %s: %d points (damage %d + time %d - repairs %d)."),
            p.name, p.score, p.damage_points or 0, p.time_points or 0, p.repair_points or 0))
        maybeStartFinishDeadline()
        KE.writeStateJson()
        checkAllFinished()
        return
    end

    local rawElapsed = os.time() - state.race_start_time
    local minFinish = KE.const.MIN_FINISH_SECONDS
    if state.race_format == "drag" and tonumber(state.drag_dist)
        and tonumber(state.drag_dist) < 300 then
        minFinish = 3
    end
    if rawElapsed < minFinish then
        -- The server clock cannot be forged; a sub-minimum finish means the
        -- finish point is misplaced, so do not record a result.
        MP.TriggerClientEvent(playerID, "ke_finish_rejected", "too_fast")
        if rejectNotice then
            MP.SendChatMessage(playerID, T("[Кунецка] Финиш слишком близко к старту — результат не записан.", "[Kunetska] The finish is too close to the start — result not recorded."))
        end
        return
    end
    local pen = p.penalty_sec or 0
    -- A time bonus must not push the result below the same floor used to
    -- reject an impossibly short finish.
    local totalTime = math.max(minFinish, rawElapsed + pen)
    p.finished = true
    p.finish_time = totalTime
    state.finish_seq_counter = (state.finish_seq_counter or 0) + 1
    p.finish_seq = state.finish_seq_counter
    p.dist = 0
    local penTxt = pen ~= 0 and string.format(T(" (итого %s)", " (total %s)"), KE.time.formatTimeDelta(pen)) or ""
    -- Neutral finish notice: final places and wins are announced once at the
    -- end, when the whole order is known.
    broadcast(string.format(T("%s финишировал: %s%s", "%s finished: %s%s"), p.name, KE.time.formatTime(totalTime), penTxt))
    maybeStartFinishDeadline()
    KE.writeStateJson()
    checkAllFinished()
end

-- Ring format: the client reports a completed lap after passing every
-- checkpoint of the current lap and crossing the start/finish point. The
-- payload from the client (lap|laps_total) is informational; the server
-- validates format, phase, checkpoint progress and its own lap counter.
-- Server -> clients ke_lap payload: pid|laps_done|laps_total|lap_time|best_lap.
function ke_onLap(playerID, data)
    if state.phase ~= "racing" then return end
    if state.race_format ~= "ring" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    if not KE.io.allowAt(playerID, "ke_lap", 2) then return end
    local total = math.max(2, math.min(5, math.floor(
        tonumber(state.race_ring_laps or state.ring_laps) or 3)))
    local progress = tonumber(p.cp_progress) or 0
    local cpTotal = tonumber(p.cp_total) or 0
    local nextDone = (tonumber(p.ring_laps_done) or 0) + 1
    -- A lap cannot be claimed without passing the lap checkpoints.
    if cpTotal <= 0 or progress < cpTotal then
        if nextDone >= total then
            MP.TriggerClientEvent(playerID, "ke_finish_rejected", "checkpoints")
        end
        return
    end
    local now = os.time()
    local rawElapsed = now - (state.race_start_time or now)
    if nextDone >= total and rawElapsed < KE.const.MIN_FINISH_SECONDS then
        MP.TriggerClientEvent(playerID, "ke_finish_rejected", "too_fast")
        if KE.io.allowAt(playerID, "ke_arrived_reject", 2) then
            MP.SendChatMessage(playerID, T("[Кунецка] Финиш слишком близко к старту — результат не записан.", "[Kunetska] The finish is too close to the start — result not recorded."))
        end
        return
    end
    local lapStart = p.ring_lap_started_at or state.race_start_time or now
    local lapTime = math.max(0, now - lapStart)
    p.ring_laps_done = nextDone
    p.ring_last_lap = lapTime
    if not p.ring_best_lap or lapTime < p.ring_best_lap then p.ring_best_lap = lapTime end
    local name = p.name or MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
    MP.TriggerClientEvent(-1, "ke_lap", string.format("%d|%d|%d|%.2f|%.2f",
        tonumber(playerID) or 0, nextDone, total, lapTime, p.ring_best_lap))
    if nextDone < total then
        -- Reset checkpoint progress for the next lap.
        p.cp_progress = 0
        p.cp_last_at = nil
        p.cp_last_dist = nil
        p.cut_since_cp = false
        p.cut_finish_charged = 0
        p.ring_lap_started_at = now
        -- Ring lap pickups use lap-prefixed ids ("<lap>:<n>") from lap 2.
        -- Tell this player which orbs of the new lap were already collected by
        -- other racers so they are hidden as soon as the client rebuilds them.
        if state.taken_powerups then
            local nextLap = nextDone + 1
            local prefix = tostring(nextLap) .. ":"
            for id in pairs(state.taken_powerups) do
                local sid = tostring(id)
                if sid:sub(1, #prefix) == prefix then
                    MP.TriggerClientEvent(playerID, "ke_powerup_taken", sid)
                end
            end
        end
        broadcast(string.format(T("%s: круг %d/%d (%s).", "%s: lap %d/%d (%s)."),
            name, nextDone, total, KE.time.formatTime(lapTime)))
        KE.writeStateJson()
        return
    end
    -- Final lap: same finish path as a classic race finish.
    local pen = p.penalty_sec or 0
    local totalTime = math.max(KE.const.MIN_FINISH_SECONDS, rawElapsed + pen)
    p.finished = true
    p.finish_time = totalTime
    state.finish_seq_counter = (state.finish_seq_counter or 0) + 1
    p.finish_seq = state.finish_seq_counter
    p.dist = 0
    local penTxt = pen ~= 0 and string.format(T(" (итого %s)", " (total %s)"), KE.time.formatTimeDelta(pen)) or ""
    broadcast(string.format(T("%s финишировал: %s%s", "%s finished: %s%s"), name, KE.time.formatTime(totalTime), penTxt))
    maybeStartFinishDeadline()
    KE.writeStateJson()
    checkAllFinished()
end

-- The client reports a stable DNF code (engine, driveshaft, powertrain,
-- unknown), optionally as "code|detail". Older clients send localized free
-- text instead: it is kept verbatim under "unknown" so it still shows.
KE.const.DNF_REASONS = {
    engine = { ru = "отказ двигателя", en = "engine failure" },
    driveshaft = { ru = "отрыв кардана", en = "driveshaft failure" },
    powertrain = { ru = "поломка трансмиссии", en = "powertrain failure" },
    unknown = { ru = "поломка", en = "breakdown" },
}

-- Returns the stable code for logs and the localized text for players.
local function dnfReason(data)
    local raw = tostring(data or ""):gsub("[\r\n]", " ")
    local head = raw:match("^([^|]*)|") or raw
    local code = tostring(head):lower():gsub("^%s+", ""):gsub("%s+$", "")
    local entry = KE.const.DNF_REASONS[code]
    if not entry then
        -- Legacy client: the whole payload is already localized text.
        local legacy = raw:gsub("^%s+", ""):gsub("%s+$", "")
        local fallback = KE.const.DNF_REASONS.unknown
        return "unknown", legacy ~= "" and legacy or T(fallback.ru, fallback.en)
    end
    return code, T(entry.ru, entry.en)
end

function ke_onDnf(playerID, data)
    local code, reason = dnfReason(data)
    if KE.duelState.active and (playerID == KE.duelState.p1 or playerID == KE.duelState.p2) then
        local name = MP.GetPlayerName(playerID) or ("ID " .. tostring(playerID))
        KE.duel.stopDuel(name .. T(" выбыл из дуэли (", " dropped out of the duel (") .. reason .. ").")
        return
    end
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    p.dnf = true
    p.dq_reason = "dnf"
    p.disq = true
    -- History and NDJSON stay language-neutral: the stable code, not the text.
    KE.io.logIncident(playerID, "dq", "DNF: " .. code)
    broadcast(string.format(T("%s выбыл из заезда (%s)!", "%s dropped out of the race (%s)!"), p.name, reason))
    KE.writeStateJson()
    checkAllFinished()
end

function ke_onDebuffHit(playerID, data)
    if not powerupsAllowed() then return end
    -- One trap announcement per player per second.
    if not KE.io.allowAt(playerID, "ke_debuff_hit", 1) then return end
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local title = tostring(data or T("Ловушка", "Trap"))
    if state.powerup_mode == "hardcore" then
        broadcast(string.format(T("[ХАРДКОР] %s словил ловушку: %s!", "[HARDCORE] %s hit a trap: %s!"), p.name, title))
    else
        broadcast(string.format(T("[ЛОВУШКА] %s словил: %s!", "[TRAP] %s hit: %s!"), p.name, title))
    end
end

-- A mystery orb rolls its effect client-side. Broadcast a short penalty for
-- the effect so other players' mystery draws skip it instead of getting the
-- same result in a row.
function ke_onMysteryUsed(playerID, data)
    if not powerupsAllowed() then return end
    if state.phase ~= "racing" then return end
    local kind = tostring(data or "")
    if kind == "" or kind == "mystery" or not KE.integrity.powerups[kind] then return end
    if not KE.io.allowAt(playerID, "ke_mystery_used", 1) then return end
    MP.TriggerClientEvent(-1, "ke_mystery_penalty", kind .. "|30")
end

function ke_onPowerup(playerID, data)
    if not powerupsAllowed() then return end
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    -- Payload: "kind|claimToken" (a bare legacy "kind" has no token and is
    -- rejected). The token comes from ke_powerup_claim, is single-use and
    -- belongs to this player, so a client cannot apply arbitrary effects.
    local payload = tostring(data or "")
    local kind, token = payload:match("^([^|]+)|?(.*)$")
    kind, token = tostring(kind or ""), tostring(token or "")
    if not KE.integrity.effects[kind] or (KE.integrity.effects[kind] == "derby" and state.mode ~= "derby") then return end
    local now = os.time()
    local tokens = p.powerup_tokens
    local entry = (tokens and token ~= "" and token ~= "0") and tokens[token] or nil
    if type(entry) ~= "table" or (tonumber(entry.expires) or 0) <= now then
        if tokens and token ~= "" and token ~= "0" then tokens[token] = nil end
        return
    end
    -- A drawn ??? orb stores kind="mystery" and may apply any valid effect
    -- once; every other token must match the effect it was granted for.
    if kind ~= entry.kind and entry.kind ~= "mystery" then return end
    -- Cheap anti-spam: one effect request per player per second. Report the
    -- dropped effect instead of silently desyncing the client's pickup.
    if now - (p.last_powerup_at or 0) < 1 then
        MP.SendChatMessage(playerID, T("[Кунецка] Слишком часто: эффект сферы не применён.", "[Kunetska] Too fast: the sphere effect was not applied."))
        return
    end
    p.last_powerup_at = now
    tokens[token] = nil
    if kind == "shield" then
        -- Refresh, never shorten an already active shield.
        p.shield_until = math.max(p.shield_until or 0, os.time() + 10)
    elseif kind == "time_bonus" then
        if state.mode == "derby" then
            -- Derby has no final-time penalty; the orb is flat time points.
            p.time_points = math.min(90, (p.time_points or 0) + 5)
            p.score = KE.standings.standingsScore(p)
            broadcast(string.format(T("[ДЕРБИ] %s подобрал бонус времени: +5 очков (время %d).", "[DERBY] %s picked a time bonus: +5 points (time %d)."),
                p.name, p.time_points))
        else
            local before = tonumber(p.penalty_sec) or 0
            p.penalty_sec = math.max(-30, before - 5)
            local applied = p.penalty_sec - before
            broadcast(string.format(T("%s подобрал бонус времени: %s (итого штраф: %s).",
                "%s picked a time bonus: %s (total penalty: %s)."),
                p.name, KE.time.formatTimeDelta(applied), KE.time.formatTimeDelta(p.penalty_sec)))
        end
        KE.writeStateJson()
    elseif kind == "derby_rage" then
        if state.mode ~= "derby" then return end
        p.damage_mult_until = math.max(p.damage_mult_until or 0, os.time() + 12)
        p.damage_mult = 1.5
        broadcast(string.format(T("[ДЕРБИ] %s в ЯРОСТИ: очки за таран x1.5 (12с)!", "[DERBY] %s is ENRAGED: ram points x1.5 (12s)!"), p.name))
    elseif kind == "derby_repair" then
        if state.mode ~= "derby" then return end
        p.free_repairs = math.min(2, (p.free_repairs or 0) + 1)
        broadcast(string.format(T("[ДЕРБИ] %s получил РЕМОНТНЫЙ ЩИТ (бесплатных ремонтов: %d).", "[DERBY] %s got a REPAIR SHIELD (free repairs: %d)."),
            p.name, p.free_repairs))
    elseif kind == "derby_time" then
        if state.mode ~= "derby" then return end
        p.time_points = math.min(90, (p.time_points or 0) + 30)
        p.score = KE.standings.standingsScore(p)
        broadcast(string.format(T("[ДЕРБИ] %s взял ХРОНО-БОНУС: +30 к времени (всего +%d).", "[DERBY] %s took a TIME BONUS: +30 time (total +%d)."),
            p.name, p.time_points))
        KE.writeStateJson()
    elseif kind == "derby_armor" then
        if state.mode ~= "derby" then return end
        p.derby_armor_until = math.max(p.derby_armor_until or 0, os.time() + 12)
        broadcast(string.format(T("[ДЕРБИ] %s под БРОНЁЙ: 12с диверсии не проходят.", "[DERBY] %s is ARMORED: sabotage fails for 12s."), p.name))
    elseif kind == "field_repair" then
        p.ignore_reset_until = os.time() + 4
    elseif kind == "clear_penalties" then
        if (p.penalty_sec or 0) > 0 then
            p.penalty_sec = 0
            broadcast(p.name .. T(" подобрал снятие штрафов — все штрафы обнулены!", " picked a penalty wipe — all penalties cleared!"))
            KE.writeStateJson()
        end
    elseif kind == "swap_car" then
        p.ignore_reset_until = os.time() + 8
        local model, name, cfg, seed = pickRandomCar()
        if not model then
            MP.SendChatMessage(playerID, T("[KunetskaEvents] Пул пуст — свап невозможен.", "[KunetskaEvents] Car pool is empty — swap impossible."))
            return
        end
        local bomzhFlag = state.bomzh_filter and "1" or "0"
        if KE.carPick and KE.carPick.updateParticipantCar then
            KE.carPick.updateParticipantCar(playerID, model, name, cfg, seed)
        end
        MP.TriggerClientEvent(playerID, "ke_swap_car", string.format("%s|%s|%d|%s|%s", model, cfg, seed, name, bomzhFlag))
        broadcast(string.format(T("%s крутанул Свап-рулетку и пересел на %s!", "%s spun the Swap roulette and moved to %s!"), p.name, name))
    elseif kind == "freeze_leader" then
        -- Only first place is a valid target; the caster is never frozen.
        local target = topStandingCandidates(playerID, 1)[1]
        if target then
            if os.time() < (target.p.shield_until or 0) then
                MP.TriggerClientEvent(playerID, "ke_shield_blocked", target.p.name)
                MP.SendChatMessage(playerID, T("[Кунецка] Лидер под щитом — стопор не сработал.", "[Kunetska] The leader is shielded — freeze failed."))
                broadcast(string.format(T("%s пытался заморозить лидера, но щит выдержал!", "%s tried to freeze the leader, but the shield held!"), p.name))
            else
                MP.TriggerClientEvent(target.pid, "ke_freeze_temp", "2")
                broadcast(string.format(T("%s заморозил лидера (%s) на 2 секунды!", "%s froze the leader (%s) for 2 seconds!"), p.name, target.p.name))
            end
        else
            -- No other active player: only a real place-1 caster gets the
            -- consolation shield; a shielded leader never grants one.
            local casterPlace = nil
            for _, item in ipairs(KE.standings.buildStandings()) do
                if item.pid == playerID then
                    casterPlace = item.place
                    break
                end
            end
            if casterPlace == 1 then
                p.shield_until = math.max(p.shield_until or 0, os.time() + 5)
                broadcast(string.format(T("%s — лидер и получил щит вместо стопора!", "%s is the leader and got a shield instead of the freeze!"), p.name))
            else
                MP.SendChatMessage(playerID, T("[Кунецка] Лидер недоступен (под щитом или не в заезде).", "[Kunetska] The leader is unavailable (shielded or not racing)."))
            end
        end
    elseif kind == "night" then
        KE.time.startNightEvent(math.random(20, 30))
    elseif kind == "dynasty" then
        KE.time.startEveningEvent(22)
    elseif kind == "target_overheat" or kind == "target_fuel_leak" or kind == "target_misfire"
        or kind == "target_freeze" or kind == "target_jump" or kind == "target_trampoline"
        or kind == "target_break_panels" or kind == "target_fire" or kind == "target_flat_tire"
        or kind == "troll_boost" or kind == "derby_steal" then
        local mode = state.sabotage_target or "top_self"
        local candidates = pickSabotageCandidates(playerID, mode)
        if kind == "derby_steal" then
            -- Stealing from yourself is pointless: drop the caster and keep the
            -- old "no points" message when the caster is the only option.
            local others = {}
            for _, c in ipairs(candidates) do
                if c.pid ~= playerID then others[#others + 1] = c end
            end
            if #candidates > 0 and #others == 0 then
                broadcast(string.format(T("%s хотел отжать очки у себя — не вышло.", "%s tried to steal points from himself — no luck."), p.name))
                return
            end
            candidates = others
        end
        if #candidates == 0 then
            p.shield_until = math.max(p.shield_until or 0, os.time() + 5)
            broadcast(string.format(T("%s хотел подложить свинью, но цели нет — получил щит!", "%s tried to sabotage someone, but there was no target — got a shield!"), p.name))
            return
        end
        local now = os.time()
        local open = {}
        for _, c in ipairs(candidates) do
            local shielded = now < (c.p.shield_until or 0)
            local armored = state.mode == "derby" and now < (c.p.derby_armor_until or 0)
            if not shielded and not armored then
                open[#open + 1] = c
            end
        end
        if #open == 0 then
            -- Every eligible target is shielded/armored: sabotage is spent.
            MP.TriggerClientEvent(playerID, "ke_shield_blocked", "")
            MP.SendChatMessage(playerID, T("[Кунецка] Цель под защитой — саботаж не сработал.", "[Kunetska] The target is protected — sabotage failed."))
            broadcast(string.format(T("%s пытался подложить свинью, но защита выдержала!", "%s tried to sabotage someone, but the protection held!"), p.name))
            return
        end
        do
            local target = open[math.random(1, #open)]
            local targetPid = target.pid
            local tp = target.p
            if kind == "derby_steal" then
                local dmg = tonumber(tp.damage_points) or 0
                local steal = math.min(40, math.floor(dmg * 0.15))
                if steal > 0 then
                    tp.damage_points = dmg - steal
                    p.damage_points = (p.damage_points or 0) + steal
                    tp.score = KE.standings.standingsScore(tp)
                    p.score = KE.standings.standingsScore(p)
                    MP.TriggerClientEvent(targetPid, "ke_target_debuff", "score_steal|" .. tostring(steal))
                    broadcast(string.format(T("[ДЕРБИ] %s отжал %d очков у %s!", "[DERBY] %s stole %d points from %s!"), p.name, steal, tp.name))
                    KE.writeStateJson()
                else
                    broadcast(string.format(T("[ДЕРБИ] %s хотел отжать очки у %s, но у того пусто.", "[DERBY] %s tried to steal points from %s, but there was nothing."),
                        p.name, tp.name))
                end
                return
            end
            local payload, label, labelEn
            if kind == "target_overheat" then
                payload, label, labelEn = "overheat|12", "ПЕРЕГРЕВ", "OVERHEAT"
            elseif kind == "target_fuel_leak" then
                payload, label, labelEn = "fuel_leak|15", "ПРОТЕЧКА БАКА", "FUEL LEAK"
            elseif kind == "target_misfire" then
                payload, label, labelEn = "misfire|10", "ТРОИТ ДВИЖОК", "ENGINE MISFIRE"
            elseif kind == "target_freeze" then
                payload = (state.mode == "derby") and "freeze|1.5" or "freeze|2.5"
                label, labelEn = "СТОПОР", "FREEZE"
            elseif kind == "target_jump" then
                payload, label, labelEn = "jump|1", "ПРЫЖОК 2-3М", "JUMP 2-3 M"
            elseif kind == "target_trampoline" then
                payload, label, labelEn = "trampoline|1", "ТРАМПЛИН 25°", "TRAMPOLINE 25 DEG"
            elseif kind == "target_break_panels" then
                payload, label, labelEn = "break_panels|1", "ОТВАЛ ПАНЕЛЕЙ", "PANELS FALL OFF"
            elseif kind == "target_fire" then
                payload = (state.mode == "derby") and "fire|6" or "fire|1"
                label, labelEn = "ПОДЖОГ", "FIRE"
            elseif kind == "target_flat_tire" then
                payload, label, labelEn = "flat_tire|1", "ПРОКОЛ КОЛЕСА", "FLAT TIRE"
            else
                payload, label, labelEn = "boost|1", "ВНЕЗАПНОЕ УСКОРЕНИЕ", "SUDDEN BOOST"
            end
            MP.TriggerClientEvent(targetPid, "ke_target_debuff", payload)
            if targetPid == playerID then
                broadcast(string.format(T("%s сам наступил на порчу: %s!", "%s stepped on his own sabotage: %s!"), p.name, T(label, labelEn)))
            else
                broadcast(string.format(T("%s подложил свинью %s: %s!", "%s sabotaged %s: %s!"), p.name, tp.name, T(label, labelEn)))
            end
        end
    end
end

KE.rt.lastCollisionPenaltyAt = 0

function ke_onPowerupClaim(playerID, data)
    if not powerupsAllowed() then return end
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local now = os.time()
    -- One claim per 1.5 s per player stops packet-spam farming.
    if now - (p.last_claim_at or 0) < 1.5 then return end
    local payload = tostring(data or "")
    local id, kind = payload:match("^([^|]+)|([^|]+)")
    id = tostring(id or "")
    if id == "" or #id > 64 then return end
    p.last_claim_at = now
    if not KE.integrity.powerups[kind] then
        MP.TriggerClientEvent(playerID, "ke_powerup_denied", id)
        return
    end
    -- Every claim must carry orb coordinates. The old "id|kind" shortcut
    -- skipped distance verification and let a client claim any sphere.
    local x, y, z = payload:match("^[^|]+|[^|]+|([^|]+)|([^|]+)|([^|]+)$")
    x, y, z = finiteNum(x, -1e6, 1e6), finiteNum(y, -1e6, 1e6), finiteNum(z, -1e6, 1e6)
    if not x or not y or not z then
        MP.TriggerClientEvent(playerID, "ke_powerup_denied", id)
        return
    end
    local distance, velocity = KE.integrity.nearest(playerID, { x = x, y = y, z = z })
    if distance then
        local speedKmh = 0
        if velocity then
            speedKmh = math.sqrt(velocity.x^2 + velocity.y^2 + velocity.z^2) * 3.6
        end
        -- The server position lags the client by up to a second. Allow the
        -- distance covered in that window, but cap it so a remote claim
        -- still fails.
        local limit = math.min(60, 8 + math.max(0, speedKmh) * 1.2)
        if distance > limit then
            MP.TriggerClientEvent(playerID, "ke_powerup_denied", id)
            return
        end
    end
    -- Unavailable position data cannot be verified; grants still require the
    -- sphere mode and a valid claim payload with coordinates.
    state.taken_powerups = state.taken_powerups or {}
    local claimCount = 0
    for _ in pairs(state.taken_powerups) do claimCount = claimCount + 1 end
    if claimCount > 400 then state.taken_powerups = {} end
    if state.taken_powerups[id] then
        MP.TriggerClientEvent(playerID, "ke_powerup_denied", id)
        return
    end
    state.taken_powerups[id] = playerID
    -- Single-use effect token bound to this player and this orb kind. Purge
    -- expired entries and cap the table before inserting the new token.
    p.powerup_tokens = p.powerup_tokens or {}
    local tokenCount = 0
    for tid, tok in pairs(p.powerup_tokens) do
        if type(tok) ~= "table" or (tonumber(tok.expires) or 0) <= now then
            p.powerup_tokens[tid] = nil
        else
            tokenCount = tokenCount + 1
        end
    end
    while tokenCount >= 16 do
        local oldestId, oldestAt = nil, nil
        for tid, tok in pairs(p.powerup_tokens) do
            local exp = tonumber(tok.expires) or 0
            if not oldestAt or exp < oldestAt then oldestId, oldestAt = tid, exp end
        end
        if not oldestId then break end
        p.powerup_tokens[oldestId] = nil
        tokenCount = tokenCount - 1
    end
    p.powerup_tokens[id] = { kind = tostring(kind or ""), expires = now + 30 }
    MP.TriggerClientEvent(playerID, "ke_powerup_granted", id .. "|" .. tostring(kind or ""))
    MP.TriggerClientEvent(-1, "ke_powerup_taken", id)
end

function ke_onPlayerHit(playerID, data)
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local now = os.time()
    -- Temporary ghosting (start, recovery, checkpoint return): a ghost neither
    -- deals nor takes contact scoring/penalties.
    if now < (p.ghost_until or 0) then return end

    -- Derby: collisions are the score source, not penalties.
    if state.mode == "derby" then
        local speedStr, targetStr = tostring(data or ""):match("([^|]*)|?([^|]*)")
        local speed = math.max(0, math.min(180, finiteNum(speedStr) or 0))
        -- 5 sec "collision timer" after GO + 2 sec per-player cooldown.
        if os.time() - (state.race_start_time or os.time()) < 5 then return end
        if os.time() - (p.last_derby_hit_at or 0) < 2 then return end
        local targetPid = tonumber(targetStr or "")
        if not targetPid and targetStr then
            targetPid = tonumber(tostring(targetStr):match("^(%d+)"))
        end
        local tp = targetPid and state.participants[targetPid] or nil
        -- Only a real, still-active, non-self participant is a valid target.
        if not tp or targetPid == playerID or tp.finished or tp.disq then return end
        if now < (tp.ghost_until or 0) then return end
        local attackerPos, attackerVel = KE.integrity.vehicle(playerID)
        local targetPos, targetVel = KE.integrity.vehicle(targetPid)
        local dxdt, dydt = 0, 0
        if attackerPos and targetPos then
            local ax, ay = targetPos.x - attackerPos.x, targetPos.y - attackerPos.y
            local ad = math.sqrt(ax * ax + ay * ay)
            if ad * ad > 144 then return end
            if ad > 0.1 then dxdt, dydt = ax / ad, ay / ad end
        end
        if attackerVel and targetVel then
            -- Relative closing speed: shoving a slow rival is not a full-speed ram.
            local dx = attackerVel.x - targetVel.x
            local dy = attackerVel.y - targetVel.y
            local dz = attackerVel.z - targetVel.z
            speed = math.min(300, math.sqrt(dx^2 + dy^2 + dz^2) * 3.6)
            -- A victim reporting the contact as a hit must not score: if the
            -- target itself is driving into the reporter much faster than the
            -- reporter drives toward it, this report is the victim's side of
            -- the same collision.
            if dxdt ~= 0 or dydt ~= 0 then
                local ownReporter = attackerVel.x * dxdt + attackerVel.y * dydt
                local ownTarget = -(targetVel.x * dxdt + targetVel.y * dydt)
                if ownTarget > 1.0 and ownReporter < ownTarget * 0.5 then
                    return
                end
            end
        end
        -- Align the minimum impact with the 20 km/h shield threshold; zero or
        -- gentle contact scores nothing and does not burn cooldowns.
        if speed < 20 then return end
        -- One accepted contact per pair per 2 s window: both clients report the
        -- same OBB contact, so the second report must not pay out or burn a
        -- second shield.
        state.derby_hit_pairs = state.derby_hit_pairs or {}
        local pairA, pairB = tonumber(playerID), tonumber(targetPid)
        local pairKey = nil
        if pairA and pairB then
            if pairA > pairB then pairA, pairB = pairB, pairA end
            pairKey = tostring(pairA) .. ":" .. tostring(pairB)
            local lastPair = state.derby_hit_pairs[pairKey]
            if lastPair and os.time() - lastPair < 2 then return end
            state.derby_hit_pairs[pairKey] = os.time()
        end
        KE.io.logIncident(playerID, "contact", string.format("derby contact at %.0f km/h", speed), targetPid)
        p.last_derby_hit_at = os.time()
        if os.time() < (tp.shield_until or 0) then
            -- A real ram consumes the shield.
            tp.shield_until = 0
            tp.shield_absorbed = (tp.shield_absorbed or 0) + 1
            MP.SendChatMessage(playerID, string.format(T("[ДЕРБИ] Щит %s выдержал удар — очков нет!", "[DERBY] The shield of %s took the hit — no points!"), tp.name))
            MP.TriggerClientEvent(playerID, "ke_shield_blocked", tp.name)
            MP.TriggerClientEvent(targetPid, "ke_shield_break", p.name)
            broadcast(string.format(T("[ДЕРБИ] %s таранил %s, но щит выдержал удар!", "[DERBY] %s rammed %s, but the shield held!"), p.name, tp.name))
            KE.writeStateJson()
            return
        end
        local base = math.max(0, math.min(120, math.floor(speed * 0.4)))
        local mult = 1
        if p.damage_mult_until and os.time() < p.damage_mult_until then
            mult = p.damage_mult or 1.5
        end
        local pts = math.min(180, math.floor(base * mult))
        p.damage_points = (p.damage_points or 0) + pts
        p.hits = (p.hits or 0) + 1
        p.score = KE.standings.standingsScore(p)
        local tag = (mult > 1) and T(" [ЯРОСТЬ]", " [RAGE]") or ""
        broadcast(string.format(T("[ДЕРБИ] %s таранит соперника на %.0f км/ч: +%d очков!%s", "[DERBY] %s rams a rival at %.0f km/h: +%d points!%s"),
            p.name, speed, pts, tag))
        KE.writeStateJson()
        return
    end

    if state.collision_mode == "off" then return end
    -- The payload also carries the hit car's owner pid. Passing through a
    -- ghosted rival must not charge the reporter with a collision.
    local _, hitTargetStr = tostring(data or ""):match("([^|]*)|?([^|]*)")
    local hitTargetPid = hitTargetStr and tonumber(tostring(hitTargetStr):match("^(%d+)"))
    if hitTargetPid and hitTargetPid ~= playerID then
        local hitTarget = state.participants[hitTargetPid]
        if hitTarget and now < (hitTarget.ghost_until or 0) then return end
    end
    if os.time() < (p.shield_until or 0) then return end
    -- Per-player cooldown prevents a client from spamming the same bump.
    if os.time() - (p.last_hit_at or 0) < 3 then return end
    -- In "both" mode each car's report penalises its own driver, so a real
    -- two-car contact gives both drivers a penalty. In single mode only the
    -- first report is handled (old behaviour).
    if state.collision_both == false and os.time() - KE.rt.lastCollisionPenaltyAt < 3 then return end
    p.last_hit_at = os.time()
    KE.rt.lastCollisionPenaltyAt = os.time()

    if state.collision_mode == "disq" then
        p.disq = true
        KE.io.logIncident(playerID, "dq", "collision disqualification")
        MP.TriggerClientEvent(playerID, "ke_disq", T("Дисквалификация за столкновение с игроком!", "Disqualified for hitting a player!"))
        broadcast(p.name .. T(" врезался в соперника и дисквалифицирован!", " hit a rival and was disqualified!"))
        KE.writeStateJson()
        checkAllFinished()
    elseif state.collision_mode == "penalty" then
        p.penalty_sec = (p.penalty_sec or 0) + 10
        KE.io.logIncident(playerID, "contact", "collision penalty +10 sec")
        MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Столкновение с игроком! Штраф %s", "Contact with a player! %s penalty"), KE.time.formatTimeDelta(10)))
        broadcast(string.format(T("%s задел соперника! Штраф %s (всего штраф: %s)", "%s touched a rival! %s penalty (total penalty: %s)"), p.name, KE.time.formatTimeDelta(10), KE.time.formatTimeDelta(p.penalty_sec)))
        KE.writeStateJson()
    elseif state.collision_mode == "freeze" then
        MP.TriggerClientEvent(playerID, "ke_freeze_temp", "2.5")
        broadcast(string.format(T("%s задел соперника! Стопор на 2.5 сек!", "%s touched a rival! Frozen for 2.5 sec!"), p.name))
    end
end

-- BeamMP attributes every local vehicle to its owner: an extra car arrives as
-- the player's own reset/edit and used to send them back to the last
-- checkpoint. Only the race car, "<pid>-0", counts.
local function isRaceCarEvent(playerID, vehID)
    local id = tostring(vehID or "")
    if id:match("^%d+%-%d+$") then
        return id == (tostring(playerID) .. "-0")
    end
    return true
end

function recordFairnessReset(playerID, p)
    p.reset_limit_resets = (p.reset_limit_resets or 0) + 1
    local count = p.reset_limit_resets
    local limit = math.max(0, math.min(5, tonumber(state.reset_limit) or 2))
    if limit > 0 and count > limit and not p.disq then
        p.disq = true
        p.dq_reason = p.dq_reason or "reset_limit"
        KE.io.logIncident(playerID, "dq", "reset limit exceeded")
        MP.TriggerClientEvent(playerID, "ke_disq", T("Дисквалификация: превышен лимит ресетов!", "Disqualified: reset limit exceeded!"))
        MP.TriggerClientEvent(-1, "ke_fairness_reset", string.format("%d|%d|dq", count, limit))
        broadcast(p.name .. T(" дисквалифицирован за превышение лимита ресетов!", " was disqualified for exceeding the reset limit!"))
        KE.writeStateJson()
        if KE.sendStandings then KE.sendStandings() end
        checkAllFinished()
        return true
    end
    MP.TriggerClientEvent(playerID, "ke_fairness_reset", string.format("%d|%d|warn", count, limit))
    KE.writeStateJson()
    return false
end

-- Client reports a complete mechanical breakdown (engine, gearbox, shafts or
-- wheels; never tires). The flag is honored only during an active race for an
-- active participant; a heartbeat refreshes mech_broken_at about once a second.
function ke_onMechBroken(playerID, data)
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    if not state.free_mech_repair then
        p.mech_broken_at = nil
        p.mech_broken_kind = nil
        p.mech_free_until = nil
        return
    end
    local flag, kind = tostring(data or ""):match("^([^|]*)|?(.*)$")
    if flag ~= "1" then return end
    local now = os.time()
    -- Ignore late heartbeats while the paired free-repair window is active so
    -- they cannot re-arm mech_broken_at after the car was already fixed.
    if (p.mech_free_until or 0) >= now then return end
    kind = tostring(kind or ""):lower():gsub("[^%w_]", ""):sub(1, 24)
    if kind ~= "engine" and kind ~= "gearbox" and kind ~= "shafts" and kind ~= "wheels" then
        kind = "unknown"
    end
    p.mech_broken_at = now
    p.mech_broken_kind = kind
end

-- Returns true when a repair/reset is a free mechanical breakdown repair.
-- The first callback consumes the fresh breakdown and opens a 2 s window for
-- the paired edit/reset callback; the next ordinary repair is charged again.
function mechanicalBreakRepairFree(playerID, p)
    if not p then return false end
    if not state.free_mech_repair then
        p.mech_broken_at = nil
        p.mech_broken_kind = nil
        p.mech_free_until = nil
        return false
    end
    local now = os.time()
    local brokenAt = tonumber(p.mech_broken_at)
    local fresh = brokenAt ~= nil and (now - brokenAt) >= 0 and (now - brokenAt) <= 4
    if fresh then
        p.mech_broken_at = nil
        p.mech_broken_kind = nil
        p.mech_free_until = now + 2
        if playerID ~= nil then
            MP.SendChatMessage(playerID, T(
                "[Кунецка] Механическая поломка — ремонт бесплатный, машина починена на месте.",
                "[Kunetska] Mechanical breakdown — repair is free, the car is fixed in place."))
        end
        return true
    end
    local freeUntil = tonumber(p.mech_free_until) or 0
    if freeUntil > 0 and now <= freeUntil then
        return true
    end
    return false
end

function ke_onVehicleEdited(playerID, vehID, data)
    -- Built-in shape is (pid:number, vid:number, data:string); a forged
    -- TriggerServerEvent reaches this handler as (pid, data) without data.
    if type(playerID) ~= "number" or vehID == nil or type(data) ~= "string" then return end
    if not isRaceCarEvent(playerID, vehID) then return end
    if KE.duelState.active and KE.duelState.phase == "racing" and (playerID == KE.duelState.p1 or playerID == KE.duelState.p2) then
        MP.TriggerClientEvent(playerID, "ke_freeze_temp", "5")
        MP.SendChatMessage(playerID, T("[Дуэль] Ремонт/ресет — стопор на 5 секунд.", "[Duel] Repair/reset — frozen for 5 seconds."))
        return
    end
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local now = os.time()
    -- Absorb the paired callback from a checkpoint return once.
    if (p.repair_checkpoint_pending_until or 0) > 0 then
        if now <= p.repair_checkpoint_pending_until then
            p.repair_checkpoint_pending_until = 0
            return
        end
        p.repair_checkpoint_pending_until = 0
    end
    if mechanicalBreakRepairFree(playerID, p) then
        KE.writeStateJson()
        return
    end
    if state.mode == "derby" then
        if now < (p.ignore_reset_until or 0) then return end
        if (p.free_repairs or 0) > 0 then
            p.free_repairs = p.free_repairs - 1
            p.resets = (p.resets or 0) + 1
            p.score = KE.standings.standingsScore(p)
            if recordFairnessReset(playerID, p) then return end
            broadcast(string.format(T("[ДЕРБИ] %s использовал бесплатный ремонт (осталось %d).", "[DERBY] %s used a free repair (%d left)."),
                p.name, p.free_repairs))
            KE.writeStateJson()
            return
        end
        p.repair_points = (p.repair_points or 0) + 20
        p.resets = (p.resets or 0) + 1
        p.score = KE.standings.standingsScore(p)
        if recordFairnessReset(playerID, p) then return end
        broadcast(string.format(T("[ДЕРБИ] %s меняет детали: -20 очков (ремонт %d).", "[DERBY] %s is changing parts: -20 points (repairs %d)."), p.name, p.repair_points))
        KE.writeStateJson()
        return
    end
    if now < (state.grace_until or 0) then return end
    if now < (p.ignore_reset_until or 0) then return end
    local rmode = state.repair_mode or (state.allow_repair and "allow" or "disq")
    if rmode == "allow" then return end
    if rmode == "checkpoint" then
        p.repair_checkpoint_pending_until = now + 3
        -- The client teleport back to the checkpoint must not read as a route
        -- jump or fast sector. This window is separate from reset accounting.
        p.ignore_route_until = math.max(p.ignore_route_until or 0, now + 6)
        local ghostSec = KE.const.GHOST_SECONDS
        p.ghost_until = math.max(p.ghost_until or 0, now + ghostSec)
        MP.TriggerClientEvent(-1, "ke_ghost", tostring(playerID) .. "|" .. tostring(ghostSec))
        MP.TriggerClientEvent(playerID, "ke_repair_checkpoint", "")
        broadcast(string.format(T("%s полез менять детали — возврат на последний чекпоинт!", "%s went for repairs — back to the last checkpoint!"), p.name))
        KE.writeStateJson()
        return
    end

    if rmode == "penalty" then
        p.penalty_sec = (p.penalty_sec or 0) + 15
        MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Замена деталей! Штраф %s", "Parts replaced! %s penalty"), KE.time.formatTimeDelta(15)))
        broadcast(string.format(T("%s меняет детали: штраф %s (всего %s).", "%s is changing parts: %s penalty (total %s)."), p.name, KE.time.formatTimeDelta(15), KE.time.formatTimeDelta(p.penalty_sec)))
        KE.writeStateJson()
    elseif rmode == "freeze5" then
        MP.TriggerClientEvent(playerID, "ke_freeze_temp", "5")
        broadcast(string.format(T("%s меняет детали и получает стопор на 5 сек!", "%s changed parts and is frozen for 5 sec!"), p.name))
    else
        p.disq = true
        KE.io.logIncident(playerID, "dq", "vehicle edit disqualification")
        MP.TriggerClientEvent(playerID, "ke_disq", T("Дисквалификация за замену деталей / тюнинг!", "Disqualified for changing parts / tuning!"))
        broadcast(p.name .. T(" полез менять детали во время заезда и дисквалифицирован!", " went for repairs during the race and was disqualified!"))
        KE.writeStateJson()
        checkAllFinished()
    end
end

function ke_onVehicleReset(playerID, vehID, data)
    -- Same argument-shape guard as ke_onVehicleEdited: fake events have no data.
    if type(playerID) ~= "number" or vehID == nil or type(data) ~= "string" then return end
    if not isRaceCarEvent(playerID, vehID) then return end
    if KE.duelState.active and KE.duelState.phase == "racing" and (playerID == KE.duelState.p1 or playerID == KE.duelState.p2) then
        MP.TriggerClientEvent(playerID, "ke_freeze_temp", "5")
        MP.SendChatMessage(playerID, T("[Дуэль] Ремонт/ресет — стопор на 5 секунд.", "[Duel] Repair/reset — frozen for 5 seconds."))
        return
    end
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    local now = os.time()
    if (p.repair_checkpoint_pending_until or 0) > 0 then
        if now <= p.repair_checkpoint_pending_until then
            p.repair_checkpoint_pending_until = 0
            return
        end
        p.repair_checkpoint_pending_until = 0
    end
    if mechanicalBreakRepairFree(playerID, p) then
        KE.writeStateJson()
        return
    end
    if now < (state.grace_until or 0) then return end
    if now < (p.ignore_reset_until or 0) then return end

    if state.mode == "derby" then
        KE.io.logIncident(playerID, "reset", "vehicle reset/repair")
        if (p.free_repairs or 0) > 0 then
            p.free_repairs = p.free_repairs - 1
            p.resets = (p.resets or 0) + 1
            p.score = KE.standings.standingsScore(p)
            if recordFairnessReset(playerID, p) then return end
            broadcast(string.format(T("[ДЕРБИ] %s использовал бесплатный ремонт (осталось %d).", "[DERBY] %s used a free repair (%d left)."),
                p.name, p.free_repairs))
            KE.writeStateJson()
            return
        end
        p.repair_points = (p.repair_points or 0) + 25
        p.resets = (p.resets or 0) + 1
        p.score = KE.standings.standingsScore(p)
        if recordFairnessReset(playerID, p) then return end
        broadcast(string.format(T("[ДЕРБИ] %s починился: -25 очков (ремонт %d).", "[DERBY] %s repaired: -25 points (repairs %d)."), p.name, p.repair_points))
        KE.writeStateJson()
        return
    end

    local rmode = state.repair_mode or (state.allow_repair and "allow" or "disq")
    -- BeamNG's own reset can move the car to a nearby road spot; give the
    -- route matcher a short window to resync instead of charging a route jump.
    p.ignore_route_until = math.max(p.ignore_route_until or 0, now + 3)
    if rmode == "allow" then
        -- Allowed repair/reset must not consume the reset limit.
        return
    end
    p.resets = (p.resets or 0) + 1
    if recordFairnessReset(playerID, p) then return end
    KE.io.logIncident(playerID, "reset", "vehicle reset/repair")
    if rmode == "disq" then
        p.disq = true
        KE.io.logIncident(playerID, "dq", "vehicle reset disqualification")
        MP.TriggerClientEvent(playerID, "ke_disq", T("Вы дисквалифицированы за ремонт/ресет!", "You are disqualified for repair/reset!"))
        broadcast(p.name .. T(" починился и выбыл из заезда!", " repaired and dropped out of the race!"))
        KE.writeStateJson()
        checkAllFinished()
    elseif rmode == "penalty" then
        p.penalty_sec = (p.penalty_sec or 0) + 15
        MP.TriggerClientEvent(playerID, "ke_penalty", string.format(T("Ремонт/ресет! Штраф %s", "Repair/reset! %s penalty"), KE.time.formatTimeDelta(15)))
        broadcast(string.format(T("%s починился! Штраф %s (всего: %s)", "%s repaired! %s penalty (total: %s)"), p.name, KE.time.formatTimeDelta(15), KE.time.formatTimeDelta(p.penalty_sec)))
        KE.writeStateJson()
    elseif rmode == "freeze5" then
        MP.TriggerClientEvent(playerID, "ke_freeze_temp", "5")
        broadcast(string.format(T("%s починился и получил стопор на 5 сек!", "%s repaired and is frozen for 5 sec!"), p.name))
    elseif rmode == "checkpoint" then
        p.repair_checkpoint_pending_until = now + 3
        p.ignore_route_until = math.max(p.ignore_route_until or 0, now + 6)
        local ghostSec = KE.const.GHOST_SECONDS
        p.ghost_until = math.max(p.ghost_until or 0, now + ghostSec)
        MP.TriggerClientEvent(-1, "ke_ghost", tostring(playerID) .. "|" .. tostring(ghostSec))
        MP.TriggerClientEvent(playerID, "ke_repair_checkpoint", "")
        broadcast(string.format(T("%s починился — возврат на последний чекпоинт!", "%s repaired — back to the last checkpoint!"), p.name))
        KE.writeStateJson()
    end
end

function ke_repair_no_checkpoint(playerID, data)
    if state.phase ~= "racing" then return end
    local p = state.participants[playerID]
    if not p or p.finished or p.disq then return end
    p.disq = true
    KE.io.logIncident(playerID, "dq", "repair before first checkpoint")
    MP.TriggerClientEvent(playerID, "ke_disq", T("Ремонт до первого чекпоинта — дисквалификация!", "Repair before the first checkpoint — disqualification!"))
    broadcast(p.name .. T(" починился до первого чекпоинта и дисквалифицирован!", " repaired before the first checkpoint and was disqualified!"))
    KE.writeStateJson()
    checkAllFinished()
end

-- Destructive chat commands are admin-only, see guardAdminCommand below.

function ke_onPlayerDisconnect(playerID, ...)
    -- Built-in onPlayerDisconnect passes exactly one numeric pid. A client
    -- TriggerServerEvent always carries its data argument, so fake events have
    -- an extra value. Do not test MP.GetPlayers(): BeamMP fires this event
    -- before RemoveClient, so the leaving player is still listed there.
    if select("#", ...) > 0 or type(playerID) ~= "number" then return end
    if KE.rt.playerIds then KE.rt.playerIds[playerID] = nil end
    if KE.uid then KE.uid.forget(playerID) end
    KE.mission.releaseReservation(playerID, state.missions[playerID])
    state.missions[playerID] = nil
    if KE.bus and KE.bus.onDisconnect then KE.bus.onDisconnect(playerID) end
    if state.mission_stats_dirty then KE.mission.persistStats() end
    if state.mission_route_tokens then state.mission_route_tokens[playerID] = nil end
    KE.moderation.muteNotices[playerID] = nil
    local leaveName = MP.GetPlayerName(playerID) or (state.participants[playerID] and state.participants[playerID].name) or ("ID " .. tostring(playerID))
    KE.io.logEvent("player_leave", string.format('{"pid":%d,"name":"%s"}', tonumber(playerID) or 0, jsonEscape(leaveName)))
    if state.pending_start_race and state.pending_start_race.asked_pid == playerID then
        KE_ROUTE.startFallback(state.pending_start_race, "left", playerID)
    end
    if state.pending_random_race and state.pending_random_race.asked_pid == playerID then
        local lostPending = state.pending_random_race
        if not KE_ROUTE.advanceFinish(lostPending) then
            state.pending_random_race = nil
            KE_ROUTE.finishExhausted(lostPending, "picker_left")
        else
            KE.writeStateJson()
        end
    end
    if state.pending_drag and state.pending_drag.asked_pid == playerID then
        local dragPending = state.pending_drag
        if not KE_ROUTE.advanceDrag(dragPending) then
            state.pending_drag = nil
            if dragPending.route_retry then
                state.route_retry = nil
                broadcast(KE_ROUTE.message("drag", "picker_left", false))
            else
                broadcast(T("Драг отменён: клиент выбора прямой вышел.", "Drag cancelled: the road picker left."))
            end
            KE.writeStateJson()
        else
            KE.writeStateJson()
        end
    end
    -- Drop this player's vote from a running proposal and refresh the HUD.
    KE.proposalProposeAt[playerID] = nil
    if state.proposal and state.proposal.active then
        local pr = state.proposal
        pr.votes[playerID] = nil
        KE.proposal.proposalRecount(pr)
        if KE.proposal.proposalPlayerCount() == 0 then
            KE.closeProposal(T("Голосование за заезд отменено: нет игроков.", "Race vote cancelled: no players."))
        else
            KE.proposal.broadcastProposalShow()
        end
    end
    KE.mapVote.mapVoteOnDisconnect(playerID)
    state.prepare_payloads[playerID] = nil
    -- Drop per-player recovery/claim timers even if the participant record is
    -- inspected again before the removal below.
    local dp = state.participants[playerID]
    if dp then
        dp.recovery_go_at = nil
        dp.prepare_resends = nil
        dp.last_claim_at = nil
        dp.powerup_tokens = nil
    end
    if state.taken_powerups then
        for id, owner in pairs(state.taken_powerups) do
            if owner == playerID then state.taken_powerups[id] = nil end
        end
    end
    -- Drop this player's flood-gate keys so the table cannot grow forever.
    local throttlePrefix = tostring(playerID) .. "|"
    for key in pairs(KE.throttleAt) do
        if key:sub(1, #throttlePrefix) == throttlePrefix then KE.throttleAt[key] = nil end
    end
    local leavingInvite = KE.duelInvites[playerID]
    if leavingInvite then
        KE.duelInvites[playerID] = nil
        KE.duel.duelHideInvite(playerID)
        KE.duel.duelStatus(leavingInvite.from_pid, "cancelled|" .. KE.duel.duelCleanName(leaveName))
        MP.SendChatMessage(leavingInvite.from_pid, T("[Дуэль] ", "[Duel] ") .. tostring(leaveName) .. T(" вышел с сервера — вызов отменён.", " left the server — challenge cancelled."))
    end
    for pid, inv in pairs(KE.duelInvites) do
        if inv.from_pid == playerID then
            KE.duelInvites[pid] = nil
            KE.duel.duelHideInvite(pid)
            KE.duel.duelStatus(pid, "cancelled|" .. KE.duel.duelCleanName(leaveName))
            MP.SendChatMessage(pid, T("[Дуэль] ", "[Duel] ") .. tostring(leaveName) .. T(" вышел с сервера — вызов отменён.", " left the server — challenge cancelled."))
        end
    end
    if KE.duelState.active and (playerID == KE.duelState.p1 or playerID == KE.duelState.p2) then
        KE.duel.stopDuel(T("Один из дуэлянтов вышел с сервера.", "One of the duelists left the server."))
    end
    if state.participants[playerID] then
        state.participants[playerID] = nil
        if state.car_by_pid then state.car_by_pid[playerID] = nil end
        if state.phase == "ready" then
            if state.car_vote then
                KE.carVote.onDisconnect(playerID)
            elseif state.car_pick then
                KE.carPick.onDisconnect(playerID)
            else
                state.ready_votes[playerID] = nil
                local readyCount, readyTotal = recountReady()
                if readyTotal == 0 then
                    KE.cancelPendingReady(T("Заезд отменён: все участники вышли во время проверки готовности.", "Race cancelled: all participants left during the ready check."))
                else
                    broadcastReadyCheck()
                    KE.writeStateJson()
                    if readyCount == readyTotal and readyCount >= 2 then
                        broadcast(string.format(T("Все готовы (%d/%d) — старт!", "Everyone is ready (%d/%d) — starting!"), readyCount, readyTotal))
                        KE.proceedAfterReady()
                    end
                end
            end
        end
        KE.writeStateJson()
        if state.phase == "countdown" and next(state.participants) == nil then
            stopRace(T("Все участники вышли.", "All participants left."), "stopped")
        else
            checkAllFinished()
        end
    end
    -- BeamMP still lists the leaving player during onPlayerDisconnect: never
    -- persist or re-cache its identifiers under this pid.
    writePlayersJson(true, playerID)
end

-- With an empty allowlist, unknown ranks retain the legacy cooldown.
KE.gameAdmins = {ids = {}}

function KE.gameAdmins.load()
    local path = PLUGIN_DIR .. "/admins.txt"
    local attrs = lfsLib and lfsLib.attributes(path)
    if attrs and attrs.ino and attrs.modification and os.time() > attrs.modification + 1
        and KE.gameAdmins.mtime == attrs.modification
        and KE.gameAdmins.ino == attrs.ino and KE.gameAdmins.size == attrs.size then
        return KE.gameAdmins.ids, KE.gameAdmins.count
    end
    local ids, count = {}, 0
    local file = io.open(path, "r")
    if file then
        for line in file:lines() do
            local id = line:match("^%s*(%d+)%s*$")
            if id and not ids[id] then
                ids[id], count = true, count + 1
                if count >= 100 then break end
            end
        end
        file:close()
    end
    KE.gameAdmins.ids, KE.gameAdmins.count = ids, count
    KE.gameAdmins.mtime = attrs and attrs.modification
    KE.gameAdmins.ino = attrs and attrs.ino
    KE.gameAdmins.size = attrs and attrs.size
    return ids, count
end

local function playerIsAdmin(pid)
    if type(MP.IsPlayerAdmin) == "function" then
        local ok, res = pcall(MP.IsPlayerAdmin, pid)
        return ok and (res == true or res == 1)
    end
    -- Older builds expose the backend role instead of MP.IsPlayerAdmin.
    if type(MP.GetPlayerRole) == "function" then
        local ok, role = pcall(MP.GetPlayerRole, pid)
        if ok then
            role = keNormalizeRole(role)
            if role == "admin" or role == "owner" then return true end
        end
    end
    local ids, count = KE.gameAdmins.load()
    if type(MP.GetPlayerIdentifiers) == "function" then
        local ok, identifiers = pcall(MP.GetPlayerIdentifiers, pid)
        if ok and type(identifiers) == "table" and identifiers.beammp
            and ids[tostring(identifiers.beammp)] then return true end
    end
    if count > 0 then return false end
    return nil
end

KE.guardAdminCommand = function(pid, command)
    local admin = playerIsAdmin(pid)
    if admin == true then return true end
    if admin == false then
        MP.SendChatMessage(pid, T("[Кунецка] Команда доступна только администраторам.", "[Kunetska] This command is for admins only."))
        return false
    end
    -- No rank source on this build: same 5 s per-command cooldown as before the
    -- hardening, instead of denying /stoprace and friends outright.
    if not KE.io.allowAt(pid, "admin:" .. tostring(command), 5) then
        MP.SendChatMessage(pid, T("[Кунецка] Не так часто — подожди пару секунд.", "[Kunetska] Not so fast — wait a couple of seconds."))
        return false
    end
    return true
end

function ke_onChatMessage(playerID, playerName, message)
    -- Built-in onChatMessage passes (pid, name, message); a forged
    -- TriggerServerEvent call arrives as (pid, data) with message == nil.
    if type(playerID) ~= "number" or type(playerName) ~= "string"
        or type(message) ~= "string" then
        return 0
    end
    local mute = KE.moderation.hasMute(playerID)
    if mute then
        local now = os.time()
        local last = KE.moderation.muteNotices[playerID]
        if not last or now - last >= 10 or now < last then
            KE.moderation.muteNotices[playerID] = now
            local reason = KE.moderation.clean(mute.reason)
            local notice = T("[Кунецка] Мут: ", "[Kunetska] Muted: ") .. reason
            local expires = tonumber(mute["until"]) or 0
            if expires > 0 then
                local ok, date = pcall(os.date, "!%Y-%m-%d %H:%M:%S UTC", expires)
                if ok and date then notice = notice .. " (until " .. date .. ")" end
            end
            MP.SendChatMessage(playerID, notice)
        end
        return 1
    end
    local msg = tostring(message or ""):gsub("^%s+", ""):gsub("%s+$", "")
    local low = msg:lower()

    -- /ke is a client-only HUD command. It is handled locally through
    -- ChatMessageSent; the server must stay silent instead of treating it as
    -- an unknown command.
    if low == "/ke" or low:match("^/ke%s") then return 1 end

    local adminCommands = {
        ["/stoprace"] = true, ["/auto"] = true,
    }
    if adminCommands[low] then
        local key = low:match("^/[%w]+") or low
        if not KE.guardAdminCommand(playerID, key) then return 1 end
    end

    if low == "/roll" then
        startRollOnly()
        return 1
    elseif low == "/race" then
        startRace(nil, nil)
        return 1
    elseif low == "/auto" then
        startAutoEvent(playerID, nil, state.finish_radius or 15, nil)
        return 1
    elseif low == "/top" or low == "/records" or low == "/lb" then
        sendLeaderboardToChat(playerID)
        return 1
    elseif low == "/top all" then
        sendLeaderboardToChat(-1)
        return 1
    elseif low == "/dnf" or low == "/surrender" or low == "/leave" then
        if state.phase == "racing" and state.participants[playerID] and not state.participants[playerID].finished and not state.participants[playerID].disq then
            state.participants[playerID].dnf = true
            state.participants[playerID].dq_reason = "dnf"
            state.participants[playerID].disq = true
            KE.io.logIncident(playerID, "dq", "player DNF")
            MP.TriggerClientEvent(playerID, "ke_disq", T("Вы сошли с дистанции!", "You retired from the race!"))
            broadcast(tostring(playerName) .. T(" добровольно сошёл с дистанции!", " retired from the race voluntarily!"))
            KE.writeStateJson()
            checkAllFinished()
        elseif KE.duelState.active and (playerID == KE.duelState.p1 or playerID == KE.duelState.p2) then
            KE.duel.stopDuel(tostring(playerName) .. T(" сдался в дуэли!", " gave up the duel!"))
        else
            MP.SendChatMessage(playerID, T("[Кунецка] Ты сейчас не в активном заезде.", "[Kunetska] You are not in an active race."))
        end
        return 1
    elseif low == "/stoprace" then
        stopRace(T("Заезд остановлен игроком ", "Race stopped by player ") .. tostring(playerName), "stopped")
        return 1
    elseif low:match("^/duel%s+(.+)$") then
        local targetQ = msg:match("^/[Dd][Uu][Ee][Ll]%s+(.+)$")
        local tPid = KE.duel.findPlayerByPartialName(targetQ, playerID)
        if not tPid then
            local busy = KE.duel.duelBusyReason()
            if busy then
                MP.SendChatMessage(playerID, T("[Дуэль] ", "[Duel] ") .. busy)
            else
                MP.SendChatMessage(playerID, T("[Дуэль] Игрок с таким ником не найден.", "[Duel] No player with that name."))
            end
            return 1
        end
        KE.duel.duelChallenge(playerID, tPid)
        return 1
    elseif low == "/accept" then
        KE.duel.duelRespond(playerID, nil, true)
        return 1
    elseif low == "/decline" then
        KE.duel.duelRespond(playerID, nil, false)
        return 1
    elseif low == "/stats" then
        KE.io.sendSessionStatsToChat(playerID)
        return 1
    elseif low == "/rhelp" then
        MP.SendChatMessage(playerID, T("[Кунецка] Команды: /race (старт заезда), /auto (авто-режим: заезд или дерби), /roll (выдать всем тачку), /top (рекорды), /stats (статистика), /duel Ник (дуэль), /dnf (сойти с дистанции), /stoprace (стоп)", "[Kunetska] Commands: /race (start a race), /auto (auto mode: race or derby), /roll (hand out a car to everyone), /top (records), /stats (stats), /duel Nick (duel), /dnf (retire), /stoprace (stop)"))
        return 1
    end
    return nil
end

local function processCommandLine(line)
    line = tostring(line or ""):gsub("\r", ""):gsub("^%s+", ""):gsub("%s+$", "")
    if line == "" then return end

    if line:match("^RESET_PLAYER_STATS|") then
        local parts = KE.mission.split(line)
        local req = tostring(parts[2] or "")
        local reqOk = #req >= 1 and #req <= 32 and req:match("^[%w_%-]+$") ~= nil
        if not reqOk then return end
        local cachedStatus, cachedRemoved = nil, 0
        local cached = state.player_reset_done and state.player_reset_done[req]
        if type(cached) == "string" then
            local st, n = cached:match("^([^|]+)|(%d+)$")
            if st then cachedStatus, cachedRemoved = st, tonumber(n) or 0 end
        end
        if not cachedStatus and KE.mission.findPlayerResetAck then
            local st, n = KE.mission.findPlayerResetAck(req)
            if st then cachedStatus, cachedRemoved = st, n or 0 end
        end
        if cachedStatus then
            KE.mission.finishPlayerReset(req, cachedStatus, cachedRemoved)
            return
        end
        if #parts ~= 4 then
            KE.mission.finishPlayerReset(req, "error", 0)
            return
        end
        local uid = tostring(parts[3] or "")
        local hex = tostring(parts[4] or "")
        local uidOk = #uid == 18
            and (uid:sub(1, 2) == "b:" or uid:sub(1, 2) == "n:")
            and uid:sub(3):match("^%x+$") ~= nil
        local hexOk = (#hex % 2 == 0) and (hex == "" or hex:match("^[0-9a-fA-F]+$") ~= nil)
        local name = nil
        if uidOk and hexOk and #hex <= 240 then
            name = KE.mission.decodeHex(hex)
            if name == nil or #name > 120 then hexOk = false; name = nil end
        end
        if not uidOk or not hexOk or name == nil then
            KE.mission.finishPlayerReset(req, "error", 0)
            return
        end
        state.mission_stats = state.mission_stats or {}
        state.mission_stats_legacy = state.mission_stats_legacy or {}
        local normalized = KE.mission.normalizeResetName(name)
        local ambiguous = false
        if name ~= "" then
            for key, rec in pairs(state.mission_stats) do
                if key ~= uid and KE.uid.isDurable(key) and type(rec) == "table"
                    and KE.mission.normalizeResetName(rec.name) == normalized then
                    ambiguous = true
                    break
                end
            end
        end
        local statsOld = state.mission_stats[uid]
        local legacyKey, legacyOld = nil, nil
        if name ~= "" and not ambiguous then
            if state.mission_stats_legacy[name] ~= nil then
                legacyKey = name
            elseif normalized ~= name and state.mission_stats_legacy[normalized] ~= nil then
                legacyKey = normalized
            end
            if legacyKey then legacyOld = state.mission_stats_legacy[legacyKey] end
        end
        local lbToSave = nil
        if name ~= "" and not ambiguous and KE.loadLeaderboard and KE.saveLeaderboard then
            local lb = KE.loadLeaderboard()
            if type(lb) == "table" then
                local matchKeys = {}
                for key in pairs(lb) do
                    if KE.mission.normalizeResetName(key) == normalized then
                        matchKeys[#matchKeys + 1] = key
                    end
                end
                if #matchKeys == 1 then
                    lb[matchKeys[1]] = nil
                    lbToSave = lb
                end
            end
        end
        local removed = 0
        if statsOld ~= nil then
            state.mission_stats[uid] = nil
            removed = removed + 1
        end
        if legacyKey and legacyOld ~= nil then
            state.mission_stats_legacy[legacyKey] = nil
            removed = removed + 1
        end
        if lbToSave ~= nil then removed = removed + 1 end
        local function restoreSnapshots()
            if statsOld ~= nil then state.mission_stats[uid] = statsOld end
            if legacyKey and legacyOld ~= nil then state.mission_stats_legacy[legacyKey] = legacyOld end
        end
        local persistOk = false
        if KE.mission and KE.mission.persistStats then
            persistOk = KE.mission.persistStats() == true
        end
        if not persistOk then
            restoreSnapshots()
            KE.mission.finishPlayerReset(req, "error", 0)
            return
        end
        if lbToSave ~= nil then
            local lbOk = false
            if KE.saveLeaderboard then lbOk = KE.saveLeaderboard(lbToSave) == true end
            if not lbOk then
                restoreSnapshots()
                local rollbackOk = false
                if KE.mission and KE.mission.persistStats then
                    rollbackOk = KE.mission.persistStats() == true
                end
                if rollbackOk then
                    KE.mission.finishPlayerReset(req, "error", 0)
                else
                    print("[KunetskaEvents] RESET_PLAYER_STATS req=" .. tostring(req)
                        .. " partial rollback_persist_failed")
                    KE.mission.finishPlayerReset(req, "partial", 0)
                end
                return
            end
        end
        KE.mission.finishPlayerReset(req, "ok", removed)
        return
    end

    if line == "MISSION_STATS_RELOAD" then
        if KE.mission and KE.mission.loadStats then KE.mission.loadStats() end
        return
    end

    if line == "BUS_ROUTES_RELOAD" then
        if KE.bus and KE.bus.ensureState and KE.bus.loadRoutes then
            KE.bus.ensureState()
            KE.bus.loadRoutes()
        end
        return
    elseif line == "BUS_ROUTES_CLEAR" then
        if KE.bus and KE.bus.clearRoutes then KE.bus.clearRoutes() end
        return
    elseif line:match("^BUS_ROUTES_CLEAR|") then
        local parts = KE.mission.split(line)
        local req = parts[2]
        local reqOk = req ~= nil and #req >= 1 and #req <= 32
            and req:match("^[%w_%-]+$") ~= nil
        if #parts ~= 3 or not reqOk then
            if reqOk and KE.bus and KE.bus.writeAck then
                KE.bus.writeAck(req, "error", 0)
            end
            return
        end
        local snap = tonumber(parts[3])
        if not snap or snap ~= math.floor(snap) or snap < 1 or snap > 1e9 then
            if KE.bus and KE.bus.writeAck then KE.bus.writeAck(req, "error", 0) end
            return
        end
        if KE.bus and KE.bus.clearRoutes then KE.bus.clearRoutes(math.floor(snap), req) end
        return
    elseif line:match("^BUS_ROUTE_DELETE|") then
        local parts = KE.mission.split(line)
        local idRaw = parts[2] or ""
        local req = nil
        if #parts >= 3 then req = parts[3] end
        if req ~= nil then
            local reqOk = #req >= 1 and #req <= 32 and req:match("^[%w_%-]+$") ~= nil
            if not reqOk then return end
            if #parts > 3 then
                if KE.bus and KE.bus.writeAck then KE.bus.writeAck(req, "error", 0) end
                return
            end
        elseif #parts > 2 then
            return
        end
        if KE.bus and KE.bus.deleteRoute then
            if req ~= nil then
                KE.bus.deleteRoute(idRaw, req)
            else
                KE.bus.deleteRoute(idRaw)
            end
        end
        return
    end

    if not moduleFlags.time and (line:match("^TIME_FREEZE|")
        or line:match("^SET_DAY_LENGTH|") or line == "TIME_SYNC" or line:match("^SET_TIME|")) then
        print(T("[time] Модуль времени выключен", "[time] The time module is off"))
        return
    end

    if line:match("^ADMIN|KICK|") then
        local rawPid, reason = line:match("^ADMIN|KICK|(%d+)|(.*)$")
        local pid = tonumber(rawPid)
        local players = MP.GetPlayers() or {}
        if pid and pid >= 0 and pid < 2147483648 and (players[pid] or players[tostring(pid)]) then
            local name = players[pid] or players[tostring(pid)]
            local ids = MP.GetPlayerIdentifiers(pid) or {}
            reason = KE.moderation.clean(reason)
            MP.DropPlayer(pid, reason)
            KE.moderation.log("kick", pid, name, ids.beammp, reason)
        end
    elseif line == "ROLL_CAR" then
        startRollOnly()
    elseif line:match("^SET_TIME|") then
        local requested = KE.time.validTime(line:match("^SET_TIME|(.+)$"))
        if requested then
            KE.time.setClockTime(requested)
            state.pending_time_restore = false
        end
    elseif line:match("^TIME_FREEZE|[01]$") then
        local freeze = line:match("^TIME_FREEZE|(.)$") == "1"
        local current = KE.time.nowTodo()
        if current == nil then current = KE.time.timeToTodo("12:00") end
        if current ~= nil then
            KE.timeState.base_todo = current
            KE.timeState.base_epoch = os.time()
            KE.timeState.frozen, KE.timeState.override = freeze, nil
            KE.time.persistTimeState()
            KE.time.broadcastTime(-1)
            KE.writeStateJson()
        end
    elseif line:match("^SET_DAY_LENGTH|%d+$") then
        local length = tonumber(line:match("^SET_DAY_LENGTH|(%d+)$"))
        if length == 900 or length == 1800 or length == 7200 or length == 86400 then
            local current = KE.time.nowTodo()
            if current == nil then current = KE.time.timeToTodo("12:00") end
            if current ~= nil then
                KE.timeState.base_todo = current
                KE.timeState.base_epoch, KE.timeState.day_length = os.time(), length
            end
            KE.time.persistTimeState()
            KE.time.broadcastTime(-1)
            KE.writeStateJson()
        end
    elseif line == "TIME_SYNC" then
        KE.time.broadcastTime(-1)
    elseif line:match("^SET_CAR_PICK_MODE|") then
        local mode = line:match("^SET_CAR_PICK_MODE|([%a_]+)$")
        if mode == "player" or mode == "random" or mode == "vote" then
            state.car_pick_mode = mode
            state.car_pick_mode_override = mode
            if mode == "player" then
                broadcast(T("Выбор машины игроками включён (со следующего заезда).",
                    "Player car pick enabled (from the next race)."))
            elseif mode == "vote" then
                broadcast(T("Выбор машины голосованием включён (со следующего заезда).",
                    "Car voting enabled (from the next race)."))
            else
                broadcast(T("Выбор машины сервером включён (со следующего заезда).",
                    "Server random car pick enabled (from the next race)."))
            end
            KE.writeStateJson()
        end
    elseif line:match("^SET_RACE_FORMAT|") then
        local format = line:match("^SET_RACE_FORMAT|([%w_]+)$")
        if format == "sprint" or format == "heat_final" or format == "drag"
            or format == "rally" or format == "ring" or format == "derby" then
            if state.phase == "ready" then KE.cancelPendingReady(T("Проверка готовности отменена: изменён формат заезда.", "Ready check cancelled: the race format changed.")) end
            local active = (state.phase == "countdown" or state.phase == "racing"
                or state.phase == "intermission" or KE.duelState.active)
            -- Freeze the live format of a running ring race/duel: changing it
            -- mid-race desyncs lap/checkpoint handling. Other active formats
            -- keep the legacy command effect used by fairness tooling.
            local frozen = active and (KE.duelState.active or state.race_format == "ring")
            state.configured_format = format
            if not frozen then
                state.race_format = format
                if format == "ring" then state.checkpoints_enabled = true end
                if format ~= "rally" then state.rally_surface = nil end
                MP.TriggerClientEvent(-1, "ke_race_format", format)
                sendRallySurface(-1)
            end
            KE.writeStateJson()
        end
    elseif line:match("^SET_RING_LAPS|(%-?%d+)$") then
        local n = tonumber(line:match("^SET_RING_LAPS|(%-?%d+)$"))
        if n and state.phase ~= "countdown" and state.phase ~= "racing"
            and state.phase ~= "intermission" and not KE.duelState.active then
            state.ring_laps = math.max(2, math.min(5, math.floor(n)))
            KE.writeStateJson()
        end
    elseif line:match("^SET_LANGUAGE|(%a+)$") then
        local lang = line:match("^SET_LANGUAGE|(%a+)$")
        if lang == "ru" or lang == "en" then
            state.language = lang
            MP.TriggerClientEvent(-1, "ke_language", languageCode())
            broadcast(T("Язык сервера: русский.", "Server language: English."))
            KE.writeStateJson()
        end
    elseif line:match("^SET_CUT_MODE|(%a+)$") then
        local cm = line:match("^SET_CUT_MODE|(%a+)$")
        if cm == "off" or cm == "penalty" or cm == "disq" then
            state.cut_mode = cm
            ke_broadcastFairnessConfig(-1)
            KE.writeStateJson()
        end
    elseif line:match("^SET_CUT_PENALTY|(%-?%d+)$") then
        local n = tonumber(line:match("^SET_CUT_PENALTY|(%-?%d+)$"))
        if n then
            state.cut_penalty_sec = math.max(5, math.min(60, math.floor(n)))
            ke_broadcastFairnessConfig(-1)
            KE.writeStateJson()
        end
    elseif line:match("^SET_CUT_LIMIT|(%-?%d+)$") then
        local n = tonumber(line:match("^SET_CUT_LIMIT|(%-?%d+)$"))
        if n then
            state.cut_limit = math.max(0, math.min(10, math.floor(n)))
            ke_broadcastFairnessConfig(-1)
            KE.writeStateJson()
        end
    elseif line:match("^SET_DRAG_MODE|(%a+)$") then
        local dm = line:match("^SET_DRAG_MODE|(%a+)$")
        if dm == "off" or dm == "penalty" or dm == "disq" then
            state.drag_mode = dm
            ke_broadcastFairnessConfig(-1)
            KE.writeStateJson()
        end
    elseif line:match("^SET_DRAG_PENALTY|(%-?%d+)$") then
        local n = tonumber(line:match("^SET_DRAG_PENALTY|(%-?%d+)$"))
        if n then
            state.drag_penalty_sec = math.max(5, math.min(120, math.floor(n)))
            ke_broadcastFairnessConfig(-1)
            KE.writeStateJson()
        end
    elseif line:match("^SET_DRAG_LIMIT|(%-?%d+)$") then
        local n = tonumber(line:match("^SET_DRAG_LIMIT|(%-?%d+)$"))
        if n then
            state.drag_limit = math.max(0, math.min(10, math.floor(n)))
            ke_broadcastFairnessConfig(-1)
            KE.writeStateJson()
        end
    elseif line:match("^SET_READY_CHECK|[01]$") then
        local enabled = line:match("^SET_READY_CHECK|([01])$") == "1"
        if state.phase == "ready" then
            KE.cancelPendingReady(enabled
                and T("Проверка готовности отменена из дашборда: настройка изменена.",
                    "Ready check cancelled from the dashboard: the setting changed.")
                or T("Проверка готовности отменена из дашборда: проверка выключена.",
                    "Ready check cancelled from the dashboard: ready check turned off."))
        end
        state.ready_check_enabled = enabled
        state.ready_check_override = enabled
        KE.writeStateJson()
    elseif line == "STOP_RACE" then
        if state.phase == "ready" then
            stopRace(T("Проверка готовности отменена из дашборда.", "Ready check cancelled from the dashboard."), "stopped")
        else
            stopRace(T("Заезд остановлен из дашборда.", "Race stopped from the dashboard."), "stopped")
        end
    elseif line:match("^SET_RANDOM_START|([01])") then
        local rs = line:match("^SET_RANDOM_START|([01])")
        state.random_start = (rs == "1")
        KE.rt.stateDirty = true
    elseif line:match("^SET_BOMZH_FILTER|([01])") then
        local bf = line:match("^SET_BOMZH_FILTER|([01])")
        state.bomzh_filter = (bf == "1")
        KE.rt.stateDirty = true
    elseif line:match("^SET_WINTER_TIRES|[01]$") then
        state.winter_tires = (line:match("^SET_WINTER_TIRES|([01])$") == "1")
        KE.writeStateJson()
    elseif line == "RESET_STATS" then
        KE.sessionStats = {}
        KE.eventFeed = {}
        KE.io.writeTelemetryStatsJson()
    elseif line:match("^SET_COLLISION_MODE|(%a+)") then
        local cm = line:match("^SET_COLLISION_MODE|(%a+)")
        if cm == "off" or cm == "penalty" or cm == "disq" or cm == "freeze" then
            state.collision_mode = cm
            KE.rt.stateDirty = true
        end
    elseif line:match("^SET_COLLISION_BOTH|([01])") then
        state.collision_both = (line:match("^SET_COLLISION_BOTH|([01])") == "1")
        KE.rt.stateDirty = true
    elseif line:match("^SET_COUNTDOWN|(%d+)") then
        local cs = tonumber(line:match("^SET_COUNTDOWN|(%d+)")) or 10
        state.countdown_sec = math.max(3, math.min(30, cs))
        KE.rt.stateDirty = true
    elseif line:match("^SET_RESET_LIMIT|([0-5])$") then
        local limit = tonumber(line:match("^SET_RESET_LIMIT|([0-5])$"))
        if limit and state.phase ~= "countdown" and state.phase ~= "racing" then
            state.reset_limit = limit
            KE.writeStateJson()
        end
    elseif line:match("^SET_FINISH_TIMEOUT|(%d+)") then
        local ft = tonumber(line:match("^SET_FINISH_TIMEOUT|(%d+)"))
        if ft then
            state.finish_timeout_sec = clampFinishTimeout(ft)
            KE.rt.stateDirty = true
        end
    elseif line:match("^SET_POWERUPS|([01])") then
        local pu = line:match("^SET_POWERUPS|([01])")
        local target = "off"
        if pu == "1" then
            -- Keep the active enabled mode (e.g. abilities); only fall back to
            -- arcade when powerups were completely off.
            local current = state.powerup_mode
            target = (current ~= "off" and KE_POWERUP_MODES[current] and current) or "arcade"
        end
        if moduleFlags.powerups then
            if powerupModeLocked() then
                state.pending_powerup_mode = target
            else
                state.pending_powerup_mode = nil
                applyPowerupMode(target)
            end
        else
            applyPowerupMode("off")
        end
        KE.rt.stateDirty = true
    elseif line:match("^SET_DNF_BROKEN|([01])") then
        state.dnf_broken = (line:match("^SET_DNF_BROKEN|([01])") == "1")
        KE.rt.stateDirty = true
    elseif line:match("^SET_FREE_MECH_REPAIR|([01])") then
        state.free_mech_repair = (line:match("^SET_FREE_MECH_REPAIR|([01])") == "1")
        KE.rt.stateDirty = true
        if not state.free_mech_repair then
            for _, p in pairs(state.participants or {}) do
                p.mech_broken_at = nil
                p.mech_broken_kind = nil
                p.mech_free_until = nil
            end
        end
    elseif line:match("^SET_AUTO_DNF_DELAY|([%w]+)") then
        local dd = line:match("^SET_AUTO_DNF_DELAY|([%w]+)")
        if dd == "0" or dd == "5" or dd == "10" or dd == "15" or dd == "off" then
            state.auto_dnf_delay = dd
            KE.rt.stateDirty = true
        end
    elseif line:match("^SET_CHECKPOINTS|([01])") then
        local cp = line:match("^SET_CHECKPOINTS|([01])")
        -- Checkpoint repair mode requires checkpoints; ignore a stale "off".
        -- Never flip live checkpoints while a race or duel is running.
        if not KE.duelState.active and state.phase ~= "countdown" and state.phase ~= "racing"
            and state.phase ~= "intermission"
            and not (state.repair_mode == "checkpoint" and cp == "0") then
            state.checkpoints_enabled = (cp == "1")
            KE.rt.stateDirty = true
        end
    elseif line:match("^SET_BALANCE|([01])") then
        local prev = state.balance_enabled
        state.balance_enabled = moduleFlags.powerups and (line:match("^SET_BALANCE|([01])") == "1")
        KE.rt.stateDirty = true
        -- Clients must drop a chase/leader tag that is no longer being
        -- refreshed, otherwise the HUD keeps showing a stale catch-up boost.
        if prev and not state.balance_enabled then
            for pid in pairs(state.participants) do
                MP.TriggerClientEvent(pid, "ke_balance", "off|0|0|0")
            end
        end
    elseif line:match("^SET_SABOTAGE_TARGET|([%w_]+)") then
        local st = line:match("^SET_SABOTAGE_TARGET|([%w_]+)")
        if st == "random" then
            state.sabotage_target = "random"
            KE.rt.stateDirty = true
        elseif st == "top_self" or st == "self" or st == "first" or st == "second" then
            -- Old single-target values from a stale dashboard map to top_self.
            state.sabotage_target = "top_self"
            KE.rt.stateDirty = true
        end
    elseif line:match("^DNF_PLAYER|(%d+)") then
        local tPid = tonumber(line:match("^DNF_PLAYER|(%d+)"))
        if tPid and state.participants[tPid] and not state.participants[tPid].finished and not state.participants[tPid].disq then
            state.participants[tPid].disq = true
            KE.io.logIncident(tPid, "dq", "administrator disqualification")
            MP.TriggerClientEvent(tPid, "ke_disq", T("Вы сняты с заезда администратором!", "You were removed from the race by an admin!"))
            broadcast(state.participants[tPid].name .. T(" снят с дистанции!", " was removed from the race!"))
            KE.writeStateJson()
            checkAllFinished()
        end
    elseif line:match("^SET_POWERUP_MODE|(%a+)") then
        local pm = line:match("^SET_POWERUP_MODE|(%a+)")
        if KE_POWERUP_MODES[pm] then
            if moduleFlags.powerups then
                if powerupModeLocked() then
                    -- Mid-event switches would desync spheres/abilities on
                    -- clients; hold the new mode until the event ends.
                    state.pending_powerup_mode = pm
                else
                    state.pending_powerup_mode = nil
                    applyPowerupMode(pm)
                end
            else
                applyPowerupMode("off")
            end
            KE.rt.stateDirty = true
        end
    elseif line:match("^SET_REPAIR_MODE|([%w_]+)") then
        local rm = line:match("^SET_REPAIR_MODE|([%w_]+)")
        if rm == "allow" or rm == "penalty" or rm == "disq" or rm == "freeze5" or rm == "checkpoint" then
            state.repair_mode = rm
            state.allow_repair = (rm == "allow")
            if rm == "checkpoint" then state.checkpoints_enabled = true end
            KE.rt.stateDirty = true
        end
    elseif line:match("^START_AUTO") then
        local parts = {}
        for t in (line .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = t end
        local rep, rad, rs = parts[2], parts[3], parts[4]
        local allowRep = (rep == "1") and true or ((rep == "0") and false or nil)
        local useRs = (rs == "1") and true or ((rs == "0") and false or nil)
        startAutoEvent(nil, allowRep, tonumber(rad), useRs)
    elseif line:match("^START_RANDOM_RACE") then
        local parts = {}
        for t in (line .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = t end
        local rep, rad, m, mn, mx, fmt, rs = parts[2], parts[3], parts[4], parts[5], parts[6], parts[7], parts[8]
        if #parts >= 8 and (fmt == "sprint" or fmt == "drag" or fmt == "rally"
            or fmt == "ring" or fmt == "derby" or fmt == "heat_final") then
            if raceEventBusy() then
                state.pending_random_race = nil
                if KE.duelState.active then
                    broadcast(T("Случайный финиш не выбран: идёт дуэль 1x1.",
                        "No random finish picked: a 1x1 duel is running."))
                else
                    broadcast(T("Случайный финиш не выбран: идёт заезд/старт.",
                        "No random finish picked: a race/start is running."))
                end
            else
                if rs == "0" or rs == "1" then state.random_start = (rs == "1") end
                state.rally_retry = nil
                state.route_retry = nil
                state.race_log_deferred = false
                local allowRep = (rep == "1")
                local radNum = tonumber(rad) or 15
                if fmt == "rally" then
                    KE.rally.resetForStart(allowRep, radNum, state.rally_surface, true, state.race_selection)
                end
                local launchedFromLibrary = false
                if fmt ~= "derby" and (state.tracks_mode or "library") == "library"
                    and KE_TRACK and KE_TRACK.selectForRace then
                    local selection = KE_TRACK.selectForRace(fmt)
                    if selection then
                        local startInfo = KE_TRACK.applySelection(selection, fmt)
                        if fmt == "drag" then state.drag_dist = selection.parsed.length end
                        if launchRaceWithStart(allowRep, radNum, startInfo, false,
                            { raceFormat = fmt }) then
                            launchedFromLibrary = true
                        end
                    end
                end
                if not launchedFromLibrary then
                    state.pending_random_race = {
                        allow_repair = allowRep,
                        radius = radNum,
                        race_format = fmt,
                        derby = fmt == "derby",
                        random_start = true,
                    }
                    if not requestRandomFinish(nil, m or "auto", tonumber(mn) or 700, tonumber(mx) or 3200) then
                        state.pending_random_race = nil
                        if fmt == "rally" then state.rally_retry = nil end
                    end
                end
            end
        end
    elseif line:match("^SET_RACE_SELECTION|") then
        local raw = line:match("^SET_RACE_SELECTION|(.*)$") or ""
        if raw == "" or raw == "*" then
            -- Empty or "*" means every online player.
            state.race_selection = nil
        else
            local sel = {}
            for id in raw:gmatch("(%d+)") do
                sel[tonumber(id)] = true
            end
            state.race_selection = next(sel) and sel or nil
        end
    elseif line:match("^START_TRACK|") then
        local parts = {}
        for t in (line .. "|"):gmatch("([^|]*)|") do parts[#parts + 1] = t end
        local id = tonumber(parts[2])
        if not id or id <= 0 or id ~= math.floor(id) then
            broadcast(T("Неверный id трассы для запуска.", "Invalid track id for launch."))
        else
            local rep, rad, rs = parts[3], parts[4], parts[5]
            local allowRep = (rep == "1") and true or ((rep == "0") and false or nil)
            local radNum = tonumber(rad)
            if radNum and radNum <= 0 then radNum = nil end
            local useRs = (rs == "1") and true or ((rs == "0") and false or nil)
            state.forced_track_id = id
            local started = startRace(allowRep, radNum, useRs)
            if not started then state.forced_track_id = nil end
        end
    elseif line:match("^START_RACE") then
        local rep, rad, rs = line:match("^START_RACE|([01])|([%d%.]+)|?([01]?)")
        local allowRep = (rep == "1")
        local radNum = tonumber(rad)
        local useRs = (rs == "1") and true or ((rs == "0") and false or nil)
        startRace(allowRep, radNum, useRs)
    elseif line == "CLEAR_FINISH" then
        if KE.duelState.active then
            broadcast(T("Сброс финиша недоступен во время дуэли.", "Finish reset is unavailable during a duel."))
        else
        -- The dashboard drops the saved point when the map changes: a finish
        -- from another map hangs in the air and makes the race unfinishable.
        state.finish = nil
        state.pending_start_race = nil
        state.pending_random_race = nil
        state.pending_drag = nil
        state.route_retry = nil
        state.rally_retry = nil
        state.drag_dist = nil
        if (state.car_pick or state.car_vote) and KE.cancelPendingReady then
            KE.cancelPendingReady(T("Выбор машины отменён: карта меняется из дашборда.",
                "Car pick cancelled: the map is changing from the dashboard."))
        elseif KE.clearCarSelection then
            KE.clearCarSelection(true)
        elseif KE.carPick then
            KE.carPick.clear(true)
        end
        os.remove(KE.files.FINISH_FILE)
        if KE.closeProposal then
            KE.closeProposal(T("Голосование за заезд отменено: карта меняется из дашборда.",
                "Race vote cancelled: the map is changing from the dashboard."))
        end
        KE.trackVote.hide()
        KE.mapVote.mapVoteClose(T("Голосование за смену карты отменено: карта меняется из дашборда.",
            "Map vote cancelled: the map is changing from the dashboard."))
        if not KE.mapVote.mapVotePendingResolve() then
            state.map_vote_pending = nil
        end
        if KE.proposal.proposalPendingResolve and not KE.proposal.proposalPendingResolve() then
            state.race_proposal_pending = nil
        end
        broadcast(T("Точка финиша сброшена: карта сменилась. Сервер выберет новую автоматически.",
                    "Finish point cleared: the map changed. The server will pick a new one automatically."))
        KE.writeStateJson()
        end
    elseif line:match("^SET_REPAIR|([01])") then
        local rep = line:match("^SET_REPAIR|([01])")
        state.allow_repair = (rep == "1")
        state.repair_mode = state.allow_repair and "allow" or "disq"
        KE.writeStateJson()
    end
end

function ke_onConsoleInput(cmd, ...)
    -- Built-in console input passes exactly one string; a forged
    -- TriggerServerEvent call delivers (pid:number, data:string).
    if select("#", ...) > 0 or type(cmd) ~= "string" then return nil end
    local low = cmd:gsub("^%s+", ""):gsub("%s+$", "")
    if low == "ke-roll" then
        startRollOnly()
        return 1
    elseif low == "ke-start" then
        startRace(nil, nil)
        return 1
    elseif low == "ke-stop" then
        stopRace(T("Заезд остановлен из консоли.", "Race stopped from the console."), "stopped")
        return 1
    end
    return nil
end

-- ================= LIVE STANDINGS HUD =================
-- Compact, pipe/semicolon-safe packet consumed by the KunetskaLeaderboard
-- in-game app. Header: mode|phase|elapsed|row|row|...
-- Row: place;name;score;dist;finished;disq;damage;time_points;repair_points;penalty;finish_time;resets
KE.standings.sanitizeStandingsName = function(name)
    local s = tostring(name or "")
    s = s:gsub("[;|]", " ")
    s = s:gsub("[\r\n\t]", " ")
    return s
end

KE.sendStandings = function()
    local mode = (state.mode == "derby") and "derby" or "race"
    local derby = (mode == "derby")
    local elapsed = 0
    if state.phase == "racing" and (state.race_start_time or 0) > 0 then
        elapsed = math.max(0, os.time() - state.race_start_time)
    end

    local list = {}
    for pid, p in pairs(state.participants) do
        list[#list + 1] = { pid = pid, p = p }
    end

    table.sort(list, function(a, b)
        local pa, pb = a.p, b.p
        local da = pa.disq and 1 or 0
        local db = pb.disq and 1 or 0
        if da ~= db then return da < db end
        if derby then
            -- KE.standings.standingsScore() includes time points picked up mid-race, so the
            -- live table and the target selection stay consistent.
            local sa = KE.standings.standingsScore(pa)
            local sb = KE.standings.standingsScore(pb)
            if sa ~= sb then return sa > sb end
        else
            local fa = pa.finished and 1 or 0
            local fb = pb.finished and 1 or 0
            if fa ~= fb then return fa > fb end
            if fa == 1 then
                local ta = tonumber(pa.finish_time) or 1e9
                local tb = tonumber(pb.finish_time) or 1e9
                if ta ~= tb then return ta < tb end
            else
                local distA = tonumber(pa.dist)
                local distB = tonumber(pb.dist)
                if distA and distB then
                    if distA ~= distB then return distA < distB end
                elseif distA then
                    return true
                elseif distB then
                    return false
                end
            end
        end
        return tostring(pa.name or "") < tostring(pb.name or "")
    end)

    local rows = {}
    local placeCounter = 0
    for _, item in ipairs(list) do
        local p = item.p
        local place = 0
        if not p.disq then
            placeCounter = placeCounter + 1
            place = placeCounter
        end
        local dist = finiteNum(p.dist)
        local distStr = dist and string.format("%.1f", dist) or ""
        local rowScore = derby and KE.standings.standingsScore(p) or (tonumber(p.score) or 0)
        rows[#rows + 1] = string.format("%d;%s;%d;%s;%d;%d;%d;%d;%d;%d;%.1f;%d",
            place,
            KE.standings.sanitizeStandingsName(p.name),
            math.floor(rowScore),
            distStr,
            p.finished and 1 or 0,
            p.disq and 1 or 0,
            math.floor(tonumber(p.damage_points) or 0),
            math.floor(tonumber(p.time_points) or 0),
            math.floor(tonumber(p.repair_points) or 0),
            math.floor(tonumber(p.penalty_sec) or 0),
            tonumber(p.finish_time) or 0,
            math.floor(tonumber(p.resets) or 0))
    end

    local payload = string.format("%s|%s|%d|%s|%s", mode, tostring(state.phase), elapsed,
        tostring(state.car_seed or 0), table.concat(rows, "|"))
    MP.TriggerClientEvent(-1, "ke_standings", payload)
end

KE.standings.sendStandingsClear = function()
    local mode = (state.mode == "derby") and "derby" or "race"
    MP.TriggerClientEvent(-1, "ke_standings", string.format("%s|%s|0|%s", mode,
        tostring(state.phase), tostring(state.car_seed or 0)))
end
KE.sendStandingsClear = KE.standings.sendStandingsClear

function ke_onTick(playerID)
    -- Any MP.RegisterEvent event is reachable from clients via
    -- TriggerServerEvent, so renaming the timer event would not help; ignore
    -- the call when it arrives with a real player id (the timer passes nil/0).
    local callerPid = tonumber(playerID)
    if callerPid and callerPid > 0 then return end
    KE.rt.tickCounter = KE.rt.tickCounter + 1
    if KE_TRACK and KE_TRACK.tick then KE_TRACK.tick() end
    if KE.trackVote then KE.trackVote.tick() end
    if state.pending_powerup_mode and not powerupModeLocked() then
        local pendingMode = state.pending_powerup_mode
        state.pending_powerup_mode = nil
        applyPowerupMode(pendingMode)
        KE.rt.stateDirty = true
    end
    local phaseNow = state.phase or "idle"
    local lastWrite = KE.rt.stateLastWriteTick or -1
    local writeNow = false
    if phaseNow == "ready" then
        -- Events write immediately; the heartbeat keeps state.json fresh for
        -- calendar/proposal freshness (15 s) without spinning every second.
        writeNow = (KE.rt.tickCounter % 4 == 0)
            and (KE.rt.tickCounter - lastWrite >= 2)
    elseif phaseNow == "intermission" then
        writeNow = (KE.rt.tickCounter % 2 == 0) and lastWrite ~= KE.rt.tickCounter
    else
        -- countdown/racing write from their phase blocks below (~1/s);
        -- idle/finished write when state or the displayed clock minute changes
        -- (a frozen clock stays quiet).  The dashboard accepts an old mtime in
        -- idle/finished while the server process is alive.
        local currentClock = KE.currentClockTime()
        local clockChanged = currentClock ~= KE.rt.stateLastTime
        writeNow = KE.rt.stateDirty == true or not KE.io.stateFileExists()
            or clockChanged
    end
    if writeNow then
        state.current_time = KE.currentClockTime()
        KE.writeStateJson()
        if state.current_time and KE.rt.tickCounter % 24 == 0 then KE.time.broadcastTime(-1) end
    end
    KE.time.tickNightEvent()
    KE.time.tickNightTrackBroadcast()
    KE.time.tickEveningEvent()
    KE.time.tickEveningTrackBroadcast()
    if KE.rt.tickCounter % 4 == 0 then writePlayersJson(false) end
    -- Crash events mark the stats dirty; the 5 s write also flushes the
    -- session stats that telemetry updates quietly.
    if KE.rt.telemetryStatsDirty or KE.rt.tickCounter % 10 == 0 then
        KE.rt.telemetryStatsDirty = false
        KE.io.writeTelemetryStatsJson()
    end

    -- Dashboard commands: append-only offset reader for new dashboards,
    -- legacy rename protocol for older dashboards/harness fixtures.
    KE.io.cmdTick(processCommandLine)

    if KE.mission and KE.mission.tick then KE.mission.tick() end

    KE.duel.duelTickInvites()

    if KE.duelState.active and KE.duelState.phase == "picking" and KE.duelState.picking_deadline
        and os.time() > KE.duelState.picking_deadline then
        KE.duel.stopDuel(T("Клиент не ответил на выбор маршрута дуэли.", "The client did not answer the duel route pick."))
    end

    if KE.duelState.active and KE.duelState.phase == "countdown" then
        KE.duelState.countdown_left = KE.duelState.countdown_left - 1
        KE.duelState.countdown_announced = KE.duelState.countdown_announced or {}
        local dRemaining = KE.duelState.countdown_left / 2
        for _, n in ipairs({ 3, 2, 1 }) do
            if dRemaining <= n and not KE.duelState.countdown_announced[n] then
                KE.duelState.countdown_announced[n] = true
                MP.TriggerClientEvent(KE.duelState.p1, "ke_countdown", tostring(n))
                MP.TriggerClientEvent(KE.duelState.p2, "ke_countdown", tostring(n))
            end
        end
        if KE.duelState.countdown_left <= 0 then
            KE.duelState.phase = "racing"
            KE.duelState.start_time = os.time()
            KE.duelState.race_deadline = os.time() + 1200
            MP.TriggerClientEvent(KE.duelState.p1, "ke_countdown", "GO")
            MP.TriggerClientEvent(KE.duelState.p2, "ke_countdown", "GO")
            MP.SendChatMessage(-1, T("[Дуэль 1x1] ПОГНАЛИ!", "[Duel 1x1] GO!"))
        end
    end

    if KE.duelState.active and KE.duelState.phase == "racing" and KE.duelState.race_deadline
        and os.time() > KE.duelState.race_deadline then
        KE.duel.stopDuel(T("Время дуэли истекло (20 минут).", "Duel time is over (20 minutes)."))
    end

    if state.pending_start_race and state.pending_start_race.deadline
        and os.time() > state.pending_start_race.deadline then
        local pr = state.pending_start_race
        KE_ROUTE.startFallback(pr, "timeout", pr.asked_pid)
    end

    if state.pending_random_race and state.pending_random_race.deadline
        and os.time() > state.pending_random_race.deadline then
        local pr = state.pending_random_race
        if KE_ROUTE.advanceFinish(pr) then
            KE.writeStateJson()
        else
            state.pending_random_race = nil
            KE_ROUTE.finishExhausted(pr, "finish_timeout")
        end
    end

    if state.pending_drag and state.pending_drag.deadline and os.time() > state.pending_drag.deadline then
        local pr = state.pending_drag
        if KE_ROUTE.advanceDrag(pr) then
            KE.writeStateJson()
        else
            state.pending_drag = nil
            if pr.route_retry then
                state.route_retry = nil
                broadcast(KE_ROUTE.message("drag", "finish_timeout", false))
            else
                broadcast(T("Драг отменён: прямая дорога не найдена.", "Drag cancelled: no straight road was found."))
            end
            KE.writeStateJson()
        end
    end

    -- Resolve the dashboard handoff for a passed race-config proposal before
    -- checking for a new vote in the same tick.
    KE.proposal.proposalPendingTick()

    -- Player-proposed random race: close on a conflicting event, start when
    -- the yes threshold is reached, otherwise expire after the 20s window.
    if state.proposal and state.proposal.active then
        local pr = state.proposal
        local now = os.time()
        if not KE.proposal.proposalCanStart() or state.pending_start_race or state.pending_random_race
            or state.pending_drag then
            if state.pending_start_race or state.pending_random_race or state.pending_drag then
                KE.closeProposal(T("Голосование за заезд отменено: запускается заезд.", "Race vote cancelled: the race is starting."))
            else
                KE.closeProposal(T("Голосование за заезд отменено: уже идёт другой ивент.", "Race vote cancelled: another event is running."))
            end
        else
            KE.proposal.proposalRecount(pr)
            local online = KE.proposal.proposalPlayerCount()
            if online == 0 then
                KE.closeProposal(T("Голосование за заезд отменено: нет игроков.", "Race vote cancelled: no players."))
            elseif pr.yes >= KE.proposal.proposalRequiredYes(online) then
                KE.proposal.startProposalRace()
            elseif now >= (pr.expires_at or 0) then
                if pr.yes > pr.no and pr.yes >= 2 then
                    KE.proposal.startProposalRace()
                else
                    KE.closeProposal(string.format(
                        T("Голосование за заезд не прошло (Да: %d, Нет: %d).", "Race vote failed (Yes: %d, No: %d)."),
                        pr.yes or 0, pr.no or 0))
                end
            else
                local left = math.max(0, math.ceil((pr.expires_at or 0) - now))
                if left ~= pr.last_show_sec then
                    pr.last_show_sec = left
                    KE.proposal.broadcastProposalShow()
                end
            end
        end
    end

    KE.mapVote.mapVoteTick()

    if state.phase == "ready" then
        KE.carPick.tick()
        if KE.carVote then KE.carVote.tick() end
        finishReadyTimeout()
    end

    if state.phase == "intermission" then
        tickHeatFinalIntermission()
    end

    if state.phase == "countdown" then
        if next(state.participants) == nil then
            stopRace(T("Все участники вышли.", "All participants left."), "stopped")
        else
            state.countdown_left = state.countdown_left - 1
            state.countdown_announced = state.countdown_announced or {}
            local remaining = state.countdown_left / 2
            for _, n in ipairs({ 3, 2, 1 }) do
                if remaining <= n and not state.countdown_announced[n] then
                    state.countdown_announced[n] = true
                    MP.TriggerClientEvent(-1, "ke_countdown", tostring(n))
                    broadcast(tostring(n) .. "...")
                end
            end
            if state.countdown_left <= 0 then
                if next(state.participants) == nil then
                    stopRace(T("Все участники вышли.", "All participants left."), "stopped")
                else
                    state.phase = "racing"
                    state.countdown_selection = nil
                    KE.time.broadcastTime(-1)
                    state.race_start_time = os.time()
                    state.grace_until = os.time() + 12
                    if state.race_log_deferred then
                        state.race_log_deferred = false
                        KE.io.logRaceStart()
                    end
                    -- Temporary ghosting: the first GHOST_SECONDS after GO are
                    -- pass-through for every participant (clients ghost local
                    -- vehicles, server ignores contact reports).
                    for _, p in pairs(state.participants) do
                        p.ghost_until = state.race_start_time + KE.const.GHOST_SECONDS
                    end
                    MP.TriggerClientEvent(-1, "ke_countdown", "GO")
                    for pid in pairs(state.participants) do sendAbilityRoster(pid) end
                    broadcast(T("ПОГНАЛИ! Едем до финиша!", "GO! Race to the finish!"))
                end
            end
            if KE.rt.tickCounter % 2 == 0 or state.phase ~= "countdown"
                or KE.rt.stateDirty then
                KE.writeStateJson()
            end
        end
    elseif state.phase == "racing" then
        -- Drop clients that never report after the start (crashed/left client
        -- side) and hard-stop a race that runs for over an hour.
        local now = os.time()
        local changed = false
        for pid, p in pairs(state.participants) do
            if not p.finished and not p.disq then
                local lastSeen = p.last_pos_at or state.race_start_time
                if lastSeen and now - lastSeen > 300 then
                    p.disq = true
                    KE.io.logIncident(pid, "dq", "client telemetry timeout")
                    changed = true
                    MP.TriggerClientEvent(pid, "ke_disq", T("Нет данных от клиента более 5 минут.", "No data from the client for over 5 minutes."))
                    broadcast((p.name or ("ID " .. tostring(pid))) .. T(" выбыл: нет данных от клиента.", " dropped out: no client data."))
                end
            end
        end
        if changed then
            KE.writeStateJson()
            checkAllFinished()
        end
        if now - (state.race_start_time or now) > 3600 then
            stopRace(T("Время заезда истекло (1 час).", "Race time expired (1 hour)."), "timeout")
        elseif KE.rt.tickCounter % 2 == 0
            and (KE.rt.stateLastWriteTick or -1) ~= KE.rt.tickCounter then
            KE.writeStateJson()
        end
        if moduleFlags.powerups and KE.rt.tickCounter % 4 == 0 then sendBalanceUpdates() end

        -- Deliver a delayed GO for recovery starts so the client's grid
        -- teleport is not cancelled by an immediate countdown packet.
        for pid, p in pairs(state.participants) do
            if p.recovery_go_at and now >= p.recovery_go_at then
                p.recovery_go_at = nil
                MP.TriggerClientEvent(pid, "ke_countdown", "GO")
                sendAbilityRoster(pid)
            end
        end

        -- Late-start recovery: a client can miss ke_prepare while the mod is
        -- still loading/syncing. Re-send the prepare once (it resets repair
        -- start chances and track powerups), only in the first ~20 s, then GO
        -- two seconds later.
        if now - (state.race_start_time or now) >= 8
            and now - (state.race_start_time or now) <= 20 then
            for pid, p in pairs(state.participants) do
                if not p.finished and not p.disq and not p.dist
                    and (tonumber(p.cp_progress) or 0) <= 0
                    and (p.prepare_resends or 0) < 1 then
                    local payload = state.prepare_payloads and state.prepare_payloads[pid]
                    if payload then
                        p.last_prepare_resend = now
                        p.prepare_resends = 1
                        p.recovery_go_at = now + 2
                        -- Empty roulette data forces an immediate car spawn in
                        -- random mode; in player mode ke_prepare spawns the
                        -- chosen per-player car directly (same as a duel).
                        sendModuleFlags(pid)
                        if (state.race_car_pick_mode or state.car_pick_mode) ~= "player" then
                            MP.TriggerClientEvent(pid, "ke_roulette", "||0")
                        end
                        sendRaceTrack(pid)
                        sendPrepareCarStats(pid, payload)
                        if KE_TRACK and KE_TRACK.sendPrepareTrack then KE_TRACK.sendPrepareTrack(pid, state.race_id) end
                        MP.TriggerClientEvent(pid, "ke_prepare", payload)
                        MP.SendChatMessage(pid, T("[Кунецка] Поздний старт: машина выдана, поехали через 2 сек!", "[Kunetska] Late start: car granted, go in 2 sec!"))
                    end
                end
            end
        end
    end

    -- Post-first-finish timeout: checked outside the racing branch so a stop
    -- in the same tick is immediately reflected by the standings-clear pass.
    tickFinishDeadline()

    -- Live standings HUD: at most one packet per second while racing, plus a
    -- single clearing packet when the phase changes away from racing.
    local standingsPhase = tostring(state.phase)
    if standingsPhase == "racing" then
        local now = os.time()
        if now ~= KE.rt.lastStandingsAt then
            KE.rt.lastStandingsAt = now
            KE.sendStandings()
        end
        KE.rt.lastStandingsPhase = standingsPhase
    elseif KE.rt.lastStandingsPhase ~= nil and standingsPhase ~= KE.rt.lastStandingsPhase then
        KE.rt.lastStandingsPhase = standingsPhase
        KE.rt.lastStandingsAt = 0
        if standingsPhase == "finished" then
            -- Keep the final table on screen (full-screen result overlay).
            KE.sendStandings()
        else
            KE.standings.sendStandingsClear()
        end
    elseif KE.rt.lastStandingsPhase == nil then
        KE.rt.lastStandingsPhase = standingsPhase
    end
end

-- ================= STABLE PLAYER UID =================
-- UID is b:<16hex> from BeamMP ID, n:<16hex> from normalized nickname, or
-- p:<pid> as the last fallback. The salt lives beside the plugin and must never
-- be written to events, state, stats or the API.
KE.uid = {}

function KE.uid.hasControlChars(s)
    for i = 1, #s do
        local b = s:byte(i)
        if b < 32 or b == 127 then return true end
    end
    return false
end

function KE.uid.beammpValue(raw)
    if type(raw) == "string" then
        local s = raw:gsub("^%s+", ""):gsub("%s+$", "")
        if s == "" or #s > 128 then return nil end
        if KE.uid.hasControlChars(s) then return nil end
        return s
    elseif type(raw) == "number" then
        if raw ~= raw or raw == math.huge or raw == -math.huge then return nil end
        if raw ~= math.floor(raw) or raw < 0 or raw > 9e15 then return nil end
        return string.format("%.0f", raw)
    end
    return nil
end

function KE.uid.normalizeNick(raw)
    if type(raw) ~= "string" then return "" end
    local kept = {}
    for i = 1, #raw do
        local b = raw:byte(i)
        if not (b < 32 or b == 127) then
            if b >= 65 and b <= 90 then b = b + 32 end
            kept[#kept + 1] = string.char(b)
        end
    end
    local s = table.concat(kept)
    s = s:gsub("^ +", ""):gsub(" +$", "")
    s = s:gsub("  +", " ")
    if KE.mission and KE.mission.trimUtf8 then
        s = KE.mission.trimUtf8(s, 64)
    elseif #s > 64 then
        s = s:sub(1, 64)
    end
    s = s:gsub("^ +", ""):gsub(" +$", "")
    return s
end

-- XOR only the low byte of a 32-bit value without bitwise operators
-- (LuaJIT 5.1 and Lua 5.3 compatible).
function KE.uid.xorLowByte(h, b)
    local low = h % 256
    local high = h - low
    local out = 0
    local bit = 1
    for _ = 1, 8 do
        local a = low % 2
        local c = b % 2
        if a ~= c then out = out + bit end
        low = (low - a) / 2
        b = (b - c) / 2
        bit = bit * 2
    end
    return high + out
end

-- Multiply by the FNV prime modulo 2^32 using 16-bit halves. Keep the carry
-- from the low half in pure double arithmetic (LuaJIT has no 32-bit ints).
function KE.uid.fnvStep(h, b)
    h = KE.uid.xorLowByte(h, b)
    local lo = h % 65536
    local hi = (h - lo) / 65536
    local p = lo * 16777619
    local carry = math.floor(p / 65536)
    local res = (p % 65536) + (((hi * 16777619 + carry) % 65536) * 65536)
    return res % 4294967296
end

function KE.uid.hashHex(salt, tag, raw)
    local text = "ke-uid-v1|" .. tostring(salt or "") .. "|" .. tostring(tag or "")
        .. "|" .. tostring(raw or "")
    local h1 = 2166136261
    local h2 = 2654435769
    for i = 1, #text do
        local b = text:byte(i)
        h1 = KE.uid.fnvStep(h1, b)
        h2 = KE.uid.fnvStep(h2, b)
    end
    return string.format("%08x%08x", h1, h2)
end

function KE.uid.isHex32(s)
    return type(s) == "string" and #s == 32 and s:match("^[0-9a-fA-F]+$") ~= nil
end

function KE.uid.logError(message)
    pcall(function()
        print("[KunetskaEvents] UID: " .. tostring(message))
    end)
end

function KE.uid.fallbackRandomHex32()
    pcall(math.randomseed, math.floor(os.time()) + math.floor((os.clock() or 0) * 1e6))
    local out = {}
    for i = 1, 16 do out[i] = string.char(math.random(0, 255)) end
    local hex = {}
    for i = 1, 16 do hex[i] = string.format("%02x", out[i]:byte(1)) end
    return table.concat(hex)
end

function KE.uid.randomHex32()
    local okOpen, f = pcall(io.open, "/dev/urandom", "rb")
    if okOpen and f then
        local okRead, data = pcall(f.read, f, 16)
        pcall(f.close, f)
        if okRead and type(data) == "string" and #data == 16 then
            local hex = {}
            for i = 1, 16 do hex[i] = string.format("%02x", data:byte(i)) end
            return table.concat(hex)
        end
    end
    -- Only used when the OS random device is unavailable.
    return KE.uid.fallbackRandomHex32()
end

function KE.uid.saltFileExists()
    local path = KE.files.MISSION_UID_SALT_FILE
    if lfsLib and lfsLib.attributes then
        local ok, attrs = pcall(lfsLib.attributes, path)
        if ok and attrs then return true end
    end
    return false
end

function KE.uid.writeSaltFile(salt)
    local path = KE.files.MISSION_UID_SALT_FILE
    local tmp = KE.io.tmpPathFor(path)
    if not tmp then
        KE.uid.logError("cannot allocate temp path for salt")
        return false
    end
    local w, oerr = io.open(tmp, "w")
    if not w then
        KE.uid.logError("cannot open temp salt file: " .. tostring(oerr))
        return false
    end
    local okw, wrote, werr = pcall(w.write, w, salt)
    if not okw then wrote, werr = nil, wrote end
    if not wrote then
        pcall(w.close, w)
        pcall(os.remove, tmp)
        KE.uid.logError("salt write failed: " .. tostring(werr))
        return false
    end
    local okc, closed, cerr = pcall(w.close, w)
    if not okc then closed, cerr = nil, closed end
    if not closed then
        pcall(os.remove, tmp)
        KE.uid.logError("salt close failed: " .. tostring(cerr))
        return false
    end
    local okr, renamed, rerr = pcall(os.rename, tmp, path)
    if not okr then renamed, rerr = nil, renamed end
    if not renamed then
        pcall(os.remove, tmp)
        KE.uid.logError("salt rename failed: " .. tostring(rerr))
        return false
    end
    return true
end

function KE.uid.loadSalt()
    KE.uid.salt = nil
    local path = KE.files.MISSION_UID_SALT_FILE
    local f, oerr = io.open(path, "r")
    if f then
        local okRead, content = pcall(f.read, f, "*a")
        pcall(f.close, f)
        if okRead and type(content) == "string" then
            local trimmed = content:gsub("^%s+", ""):gsub("%s+$", "")
            if KE.uid.isHex32(trimmed) then
                KE.uid.salt = trimmed:lower()
                return KE.uid.salt
            end
        end
        -- Existing corrupt/unreadable salt: keep the file untouched and
        -- disable durable b:/n: UIDs instead of silently rotating identity.
        KE.uid.logError("invalid or unreadable salt file; durable UID disabled")
        return nil
    end
    local errText = tostring(oerr or ""):lower()
    local looksMissing = errText == "" or errText:find("no such file", 1, true) ~= nil
        or errText:find("not found", 1, true) ~= nil
        or errText:find("does not exist", 1, true) ~= nil
    if KE.uid.saltFileExists() or not looksMissing then
        KE.uid.logError("salt file exists but cannot be read; durable UID disabled")
        return nil
    end
    local salt = KE.uid.randomHex32()
    if not KE.uid.writeSaltFile(salt) then
        KE.uid.logError("cannot persist new salt; durable UID disabled")
        return nil
    end
    KE.uid.salt = salt
    return salt
end

function KE.uid.beammpForPid(pid)
    if type(MP) ~= "table" or type(MP.GetPlayerIdentifiers) ~= "function" then return nil end
    local ok, ids = pcall(MP.GetPlayerIdentifiers, pid)
    if not ok or type(ids) ~= "table" then return nil end
    return KE.uid.beammpValue(ids.beammp)
end

function KE.uid.playerName(pid)
    if type(MP) ~= "table" or type(MP.GetPlayerName) ~= "function" then return "" end
    local ok, name = pcall(MP.GetPlayerName, pid)
    if ok and type(name) == "string" then return name end
    return ""
end

function KE.uid.computeForPid(pid)
    local salt = KE.uid.salt
    if type(salt) ~= "string" or salt == "" then
        -- No valid persisted salt: never emit durable b:/n: identifiers.
        return "p:" .. tostring(pid)
    end
    local raw = KE.uid.beammpForPid(pid)
    if raw then return "b:" .. KE.uid.hashHex(salt, "b", raw) end
    local nick = KE.uid.normalizeNick(KE.uid.playerName(pid))
    if nick ~= "" then return "n:" .. KE.uid.hashHex(salt, "n", nick) end
    return "p:" .. tostring(pid)
end

function KE.uid.forPid(pid)
    KE.rt.playerUids = KE.rt.playerUids or {}
    local cached = KE.rt.playerUids[pid]
    if type(cached) == "table" and KE.uid.isDurable(cached.uid)
        and cached.uid:sub(1, 2) == "b:" then
        return cached.uid
    end
    local uid = KE.uid.computeForPid(pid)
    -- Cache only confirmed durable b: bindings. n:/p: may change when the
    -- BeamMP id appears later or the nickname changes, so re-evaluate them.
    if uid:sub(1, 2) == "b:" then
        KE.rt.playerUids[pid] = { uid = uid }
    end
    return uid
end

function KE.uid.durableForPid(pid)
    local uid = KE.uid.forPid(pid)
    if KE.uid.isDurable(uid) then return uid end
    return nil
end

function KE.uid.warmValue(pid, raw)
    if pid == nil then return end
    local salt = KE.uid.salt
    if type(salt) ~= "string" or salt == "" then return end
    local value = KE.uid.beammpValue(raw)
    if not value then return end
    KE.rt.playerUids = KE.rt.playerUids or {}
    local cached = KE.rt.playerUids[pid]
    if type(cached) ~= "table" or not KE.uid.isDurable(cached.uid)
        or cached.uid:sub(1, 2) ~= "b:" then
        KE.rt.playerUids[pid] = { uid = "b:" .. KE.uid.hashHex(salt, "b", value) }
    end
end

function KE.uid.warm(pid)
    if pid == nil then return end
    local raw = KE.uid.beammpForPid(pid)
    if not raw then return end
    KE.uid.warmValue(pid, raw)
end

function KE.uid.forget(pid)
    if KE.rt.playerUids then KE.rt.playerUids[pid] = nil end
    if KE.rt.playerIds then KE.rt.playerIds[pid] = nil end
end

function KE.uid.clearCache()
    KE.rt.playerUids = {}
end

function KE.uid.isDurable(uid)
    if type(uid) ~= "string" then return false end
    if uid:sub(1, 2) ~= "b:" and uid:sub(1, 2) ~= "n:" then return false end
    return #uid == 18 and uid:match("^[bn]:[0-9a-f]+$") ~= nil
end

function KE.uid.isValid(uid)
    if type(uid) ~= "string" then return false end
    if KE.uid.isDurable(uid) then return true end
    if uid:match("^p:%d+$") then return true end
    return false
end

function KE.uid.participantUid(pid, p)
    if type(p) == "table" and p.uid ~= nil then
        if KE.uid.isDurable(p.uid) then return p.uid end
        return ""
    end
    if pid ~= nil then return KE.uid.durableForPid(pid) or "" end
    return ""
end

-- ================= SOLO MISSIONS (Beam.Taxi / Beam.Delivery) =================
KE.mission = {}

function KE.mission.defaultConfig()
    return {
        taxi_classes = { "passenger" },
        delivery_classes = { "pickup_van" },
        bus_classes = { "bus", "pickup_van" },
        bus_stops_min = 3,
        bus_stops_max = 6,
        bus_capacity_max = 60,
        bus_stop_radius = 15,
        bus_damage_limit = 75,
        bus_shift_max_trips = 10,
        bus_route_max_km = 50,
        bus_base = 250,
        bus_per_km = 11,
        bus_per_stop = 3,
        bus_per_pax = 4,
        bus_occupancy_bonus = 10,
        offer_timeout = KE.const.MISSION_OFFER_TIMEOUT,
        active_timeout = KE.const.MISSION_ACTIVE_TIMEOUT,
        class_overrides = {},
        tariff_scale = 1.0,
        taxi_damage_limit = 50,
        harsh_cooldown = 2,
        loading_timeout = 45,
        trip_extra_time = 0,
        rating_window = 100,
        pickup_grace = 30,
        pickup_late_fee = 15,
        waiting_free_seconds = 10,
        waiting_pay_per_sec = 2,
        events_enabled = 0,
        no_show_chance = 10,
        address_change_chance = 15,
        multi_stop_enabled = 0,
        multi_stop_chance = 25,
        chaining_enabled = 0,
        rating_bonus_max = 10,
        cargo_weight_bonus_max = 10,
    }
end

function KE.mission.loadConfig()
    local cfg = KE.mission.defaultConfig()
    local function boundedNumber(raw, minV, maxV, isInt)
        local n = tonumber(raw)
        if not n or n ~= n then return nil end
        if n < minV then n = minV end
        if n > maxV then n = maxV end
        if isInt then return math.floor(n) end
        n = math.floor(n * 100 + 0.5) / 100
        if n < minV then n = minV end
        if n > maxV then n = maxV end
        return n
    end
    local intRanges = {
        pickup_grace = { 0, 120 }, pickup_late_fee = { 0, 50 },
        waiting_free_seconds = { 0, 60 }, waiting_pay_per_sec = { 0, 10 },
        events_enabled = { 0, 1 }, no_show_chance = { 0, 50 },
        address_change_chance = { 0, 50 }, multi_stop_enabled = { 0, 1 },
        multi_stop_chance = { 0, 50 }, chaining_enabled = { 0, 1 },
        rating_bonus_max = { 0, 25 }, cargo_weight_bonus_max = { 0, 25 },
        bus_stops_min = { 2, 6 }, bus_stops_max = { 2, 6 },
        bus_capacity_max = { 5, 80 }, bus_stop_radius = { 8, 25 },
        bus_damage_limit = { 40, 95 }, bus_shift_max_trips = { 1, 50 },
        bus_route_max_km = { 1, 100 }, bus_base = { 0, 10000 },
        bus_per_km = { 0, 1000 }, bus_per_stop = { 0, 1000 },
        bus_per_pax = { 0, 1000 }, bus_occupancy_bonus = { 0, 100 },
    }
    local f = io.open(KE.files.MISSION_CONFIG_FILE, "r")
    if f then
        for line in f:lines() do
            line = line:gsub("\r", "")
            local key, value = line:match("^%s*([%w_]+)%s*=%s*(.-)%s*$")
            if key then
                local range = intRanges[key]
                if range then
                    local n = boundedNumber(value, range[1], range[2], true)
                    if n then cfg[key] = n end
                elseif key == "taxi_classes" or key == "delivery_classes" or key == "bus_classes" then
                    local list, seen = {}, {}
                    for token in value:gmatch("[^,]+") do
                        local cls = token:gsub("^%s+", ""):gsub("%s+$", ""):lower()
                        if KE.const.MISSION_CLASSES[cls] and not seen[cls] then
                            seen[cls] = true
                            list[#list + 1] = cls
                        end
                    end
                    if #list > 0 then cfg[key] = list end
                elseif key == "offer_timeout" then
                    local n = boundedNumber(value, 10, 600, true)
                    if n then cfg.offer_timeout = n end
                elseif key == "active_timeout" then
                    local n = boundedNumber(value, 60, 7200, true)
                    if n then cfg.active_timeout = n end
                elseif key == "tariff_scale" then
                    local n = boundedNumber(value, 0.5, 2.0, false)
                    if n then cfg.tariff_scale = n end
                elseif key == "taxi_damage_limit" then
                    local n = boundedNumber(value, 20, 90, true)
                    if n then cfg.taxi_damage_limit = n end
                elseif key == "harsh_cooldown" then
                    local n = boundedNumber(value, 1, 10, true)
                    if n then cfg.harsh_cooldown = n end
                elseif key == "loading_timeout" then
                    local n = boundedNumber(value, 10, 120, true)
                    if n then cfg.loading_timeout = n end
                elseif key == "trip_extra_time" then
                    local n = boundedNumber(value, 0, 300, true)
                    if n then cfg.trip_extra_time = n end
                elseif key == "rating_window" then
                    local n = boundedNumber(value, 20, 500, true)
                    if n then cfg.rating_window = n end
                elseif key == "class_override" then
                    local model, cls = value:match("^([^|]+)|([%w_]+)$")
                    if model and cls then
                        model = model:gsub("^%s+", ""):gsub("%s+$", ""):lower()
                        cls = cls:lower()
                        if model ~= "" and KE.const.MISSION_CLASSES[cls] then
                            cfg.class_overrides[model] = cls
                        end
                    end
                end
            end
        end
        f:close()
    end
    if cfg.bus_stops_max < cfg.bus_stops_min then cfg.bus_stops_max = cfg.bus_stops_min end
    KE.mission.config = cfg
    return cfg
end

KE.mission.config = KE.mission.defaultConfig()

function KE.mission.sanitizeLabel(raw)
    local s = tostring(raw or ""):gsub("[|\r\n]", " "):gsub("^%s+", ""):gsub("%s+$", "")
    if s == "" then return "" end
    return KE.mission.trimUtf8(s, 60)
end

function KE.mission.routeKey(mapKey, pickup, dropoff)
    return string.format("%s#%d|%d|%d|%d|%d|%d", tostring(mapKey or ""),
        math.floor((pickup.x or 0) + 0.5), math.floor((pickup.y or 0) + 0.5),
        math.floor((pickup.z or 0) + 0.5), math.floor((dropoff.x or 0) + 0.5),
        math.floor((dropoff.y or 0) + 0.5), math.floor((dropoff.z or 0) + 0.5))
end

function KE.mission.clampRouteDistance(dist, straight)
    if not straight or straight < 0 then straight = 0 end
    local maxDist = math.min(15000, math.max(straight * 12, straight + 1500))
    if dist < straight then dist = straight end
    if dist > maxDist then dist = maxDist end
    if dist < 50 then dist = 50 end
    if dist > 15000 then dist = 15000 end
    return dist
end

function KE.mission.routeEtaFor(dist)
    local d = tonumber(dist) or 0
    if d ~= d or d < 0 then d = 0 end
    local speed = tonumber(KE.const.MISSION_TRIP_SPEED) or 12
    if speed <= 0 then speed = 12 end
    local eta = math.floor(d / speed + 0.5)
    if eta < 10 then eta = 10 end
    if eta > 1800 then eta = 1800 end
    return eta
end

function KE.mission.clampRouteEta(eta, dist)
    return KE.mission.routeEtaFor(dist)
end

function KE.mission.loadRoutes()
    state.mission_routes = {}
    state.mission_route_keys = {}
    state.mission_route_seq = 0
    local f = io.open(KE.files.MISSION_ROUTES_FILE, "r")
    if not f then return end
    for line in f:lines() do
        line = line:gsub("\r$", "")
        local p = KE.mission.split(line)
        local id = finiteNum(p[1], 1, 1e9)
        local px = finiteNum(p[2], -1e6, 1e6)
        local py = finiteNum(p[3], -1e6, 1e6)
        local pz = finiteNum(p[4], -1e6, 1e6)
        local dx = finiteNum(p[6], -1e6, 1e6)
        local dy = finiteNum(p[7], -1e6, 1e6)
        local dz = finiteNum(p[8], -1e6, 1e6)
        local dist = finiteNum(p[10], 1, 15000)
        if id and px and py and pz and dx and dy and dz and dist then
            local pickup = { x = px, y = py, z = pz }
            local dropoff = { x = dx, y = dy, z = dz }
            local straight = KE.mission.distance(pickup, dropoff)
            if straight >= 50 and straight <= 4000 then
                dist = KE.mission.clampRouteDistance(dist, straight)
                local eta = KE.mission.clampRouteEta(nil, dist)
                local mapKey = tostring(p[14] or ""):gsub("[|\r\n]", "")
                if mapKey == "" then
                    -- Old rows predate map binding: adopt the current map on load.
                    mapKey = KE.mission.currentMapKey()
                end
                local route = {
                    id = math.floor(id),
                    map_key = mapKey,
                    pickup = pickup,
                    pickup_label = KE.mission.sanitizeLabel(p[5]),
                    dropoff = dropoff,
                    destination = KE.mission.sanitizeLabel(p[9]),
                    distance = dist, eta = eta,
                    uses = math.max(1, math.floor(finiteNum(p[12], 1, 1e9) or 1)),
                    created_at = math.floor(finiteNum(p[13], 0, 1e12) or 0),
                }
                if not state.mission_routes[route.id] then
                    state.mission_routes[route.id] = route
                    state.mission_route_keys[KE.mission.routeKey(mapKey, pickup, dropoff)] = route.id
                    if route.id > state.mission_route_seq then state.mission_route_seq = route.id end
                end
            end
        end
    end
    f:close()
end

function KE.mission.logIoError(stage, err)
    pcall(function()
        print("[KunetskaEvents] " .. tostring(stage) .. ": " .. tostring(err))
    end)
end

function KE.mission.writeFileAtomic(target, content)
    local tmp = KE.io.tmpPathFor(target)
    if not tmp then return false, "tmp path unavailable" end
    local f = io.open(tmp, "w")
    if not f then return false, "open failed" end
    local wok, wrote, werr = pcall(f.write, f, content)
    if not wok then wrote, werr = nil, wrote end
    if not wrote then
        pcall(f.close, f)
        pcall(os.remove, tmp)
        KE.mission.logIoError("write " .. tostring(target), werr)
        return false, werr
    end
    local cok, closed, cerr = pcall(f.close, f)
    if not cok then closed, cerr = nil, closed end
    if not closed then
        pcall(os.remove, tmp)
        KE.mission.logIoError("close " .. tostring(target), cerr)
        return false, cerr
    end
    local rok, renamed, rerr = pcall(os.rename, tmp, target)
    if not rok then renamed, rerr = nil, renamed end
    if not renamed then
        pcall(os.remove, tmp)
        KE.mission.logIoError("rename " .. tostring(target), rerr)
        return false, rerr
    end
    return true
end

function KE.mission.persistRoutes()
    local ids = {}
    for id in pairs(state.mission_routes or {}) do ids[#ids + 1] = id end
    table.sort(ids)
    local rows = {}
    for _, id in ipairs(ids) do
        local r = state.mission_routes[id]
        if type(r) == "table" and r.pickup and r.dropoff then
            rows[#rows + 1] = string.format("%d|%.1f|%.1f|%.1f|%s|%.1f|%.1f|%.1f|%s|%.0f|%d|%d|%d|%s",
                r.id, r.pickup.x or 0, r.pickup.y or 0, r.pickup.z or 0,
                KE.mission.sanitizeLabel(r.pickup_label), r.dropoff.x or 0, r.dropoff.y or 0,
                r.dropoff.z or 0, KE.mission.sanitizeLabel(r.destination),
                r.distance or 0, math.floor(r.eta or 0), math.floor(r.uses or 1),
                math.floor(r.created_at or 0), tostring(r.map_key or ""):gsub("[|\r\n]", ""))
        end
    end
    local content = table.concat(rows, "\n") .. (#rows > 0 and "\n" or "")
    local ok = KE.mission.writeFileAtomic(KE.files.MISSION_ROUTES_FILE, content)
    return ok == true
end

function KE.mission.addRoute(route)
    local mapKey = route.map_key or KE.mission.currentMapKey()
    local key = KE.mission.routeKey(mapKey, route.pickup, route.dropoff)
    local existingId = state.mission_route_keys[key]
    local existing = existingId and state.mission_routes[existingId]
    if existing then
        existing.uses = (existing.uses or 1) + 1
        KE.mission.persistRoutes()
        return existing, false
    end
    state.mission_route_seq = (state.mission_route_seq or 0) + 1
    local id = state.mission_route_seq
    local stored = {
        id = id,
        map_key = mapKey,
        pickup = { x = route.pickup.x, y = route.pickup.y, z = route.pickup.z },
        pickup_label = KE.mission.sanitizeLabel(route.pickup_label),
        dropoff = { x = route.dropoff.x, y = route.dropoff.y, z = route.dropoff.z },
        destination = KE.mission.sanitizeLabel(route.destination),
        distance = route.distance,
        eta = KE.mission.clampRouteEta(route.eta, route.distance),
        uses = 1, created_at = os.time(),
    }
    state.mission_routes[id] = stored
    state.mission_route_keys[key] = id
    local count = 0
    for _ in pairs(state.mission_routes) do count = count + 1 end
    if count > (KE.const.MISSION_MAX_ROUTES or 300) then
        local oldestId, oldestAt = nil, nil
        for rid, r in pairs(state.mission_routes) do
            if rid ~= id and (not oldestAt or (r.created_at or 0) < oldestAt) then
                oldestId, oldestAt = rid, (r.created_at or 0)
            end
        end
        if oldestId then
            state.mission_routes[oldestId] = nil
            for k, rid in pairs(state.mission_route_keys) do
                if rid == oldestId then state.mission_route_keys[k] = nil end
            end
        end
    end
    KE.mission.persistRoutes()
    return stored, true
end

-- Rating history stores only rated (positive-star) entries, capped to the
-- newest `window`; zero-star failures are tracked via `failures` instead.
function KE.mission.ratingRecent(st, window)
    local list = {}
    if type(st) ~= "table" or type(st.recent) ~= "table" then return list end
    for i = 1, #st.recent do
        local e = st.recent[i]
        if type(e) == "table" and (tonumber(e.stars) or 0) > 0 then
            list[#list + 1] = e
        end
    end
    local w = math.max(1, math.floor(tonumber(window) or 100))
    while #list > w do table.remove(list, 1) end
    return list
end

function KE.mission.ratedStarsFallback(st)
    if type(st) ~= "table" then return nil end
    local total = tonumber(st.total) or 0
    local failures = tonumber(st.failures) or 0
    local rated = total - failures
    if rated <= 0 then return nil end
    return (tonumber(st.stars_sum) or 0) / rated
end

function KE.mission.avgStarsFor(pid)
    if pid == nil then return 0 end
    local key = KE.mission.statsKey(pid)
    local st = state.mission_stats and state.mission_stats[key]
    if type(st) ~= "table" or ((tonumber(st.total) or 0) <= 0 and #(st.recent or {}) == 0) then
        local legacy = KE.mission.legacyRecordFor(pid, key)
        if legacy then st = legacy end
    end
    if type(st) ~= "table" then return 0 end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local window = math.max(1, math.floor(tonumber(cfg.rating_window) or 100))
    local recent = KE.mission.ratingRecent(st, window)
    if #recent > 0 then
        local sum = 0
        for i = 1, #recent do sum = sum + (tonumber(recent[i].stars) or 0) end
        return sum / #recent
    end
    return KE.mission.ratedStarsFallback(st) or 0
end

function KE.mission.fareBaseFor(tariffKey, order, pid)
    local tariff = KE.const.MISSION_TARIFFS[tariffKey]
        or (order.format == "delivery" and KE.const.MISSION_TARIFFS.cargo or KE.const.MISSION_TARIFFS.econom)
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local scale = tonumber(cfg.tariff_scale) or 1
    local base = (tariff.base + ((tonumber(order.distance) or 0) / 1000) * tariff.perKm) * scale
    if order.urgent then base = base * (tonumber(order.urgent_mult) or 1.1) end
    if pid ~= nil then
        local ratingMax = math.max(0, tonumber(cfg.rating_bonus_max) or 0)
        if ratingMax > 0 then
            local avg = KE.mission.avgStarsFor(pid)
            if avg > 0 then base = base * (1 + (avg / 5) * (ratingMax / 100)) end
        end
        if order.format == "delivery" then
            local cargoMax = math.max(0, tonumber(cfg.cargo_weight_bonus_max) or 0)
            local weight = math.max(0, math.min(250, tonumber(order.weight_kg) or 0))
            if cargoMax > 0 and weight > 0 then
                base = base * (1 + (weight / 250) * (cargoMax / 100))
            end
        end
    end
    return math.floor(base + 0.5)
end

function KE.mission.makeOrder(route, format, mapKey)
    format = (format == "delivery") and "delivery" or "taxi"
    state.mission_order_seq = (state.mission_order_seq or 0) + 1
    local urgent = math.random() < (KE.const.MISSION_URGENT_CHANCE or 0.25)
    local mult = 1
    if urgent then
        local lo, hi = KE.const.MISSION_URGENT_MIN or 1.1, KE.const.MISSION_URGENT_MAX or 2.0
        mult = math.floor((lo + math.random() * (hi - lo)) * 10 + 0.5) / 10
    end
    local now = os.time()
    local list = format == "delivery" and KE.const.MISSION_CARGO or KE.const.MISSION_NAMES
    local passenger = KE.mission.pick(list)
    if passenger == "" then passenger = format == "delivery" and "Cargo" or "Passenger" end
    local weightKg = nil
    if format == "delivery" then
        weightKg = math.random(20, 250)
        if type(weightKg) ~= "number" or weightKg ~= weightKg then weightKg = 20 end
        weightKg = math.floor(weightKg)
        if weightKg < 20 then weightKg = 20 end
        if weightKg > 250 then weightKg = 250 end
    end
    local order = {
        id = state.mission_order_seq, route_id = route.id, format = format,
        map_key = mapKey or route.map_key or "",
        passenger = passenger,
        pickup = { x = route.pickup.x, y = route.pickup.y, z = route.pickup.z },
        pickup_label = route.pickup_label or "",
        dropoff = { x = route.dropoff.x, y = route.dropoff.y, z = route.dropoff.z },
        destination = route.destination or "",
        distance = route.distance,
        eta = KE.mission.clampRouteEta(route.eta, route.distance),
        urgent = urgent, urgent_mult = mult,
        weight_kg = weightKg,
        created_at = now,
        expires_at = now + (KE.const.MISSION_MARKET_TTL or 300),
    }
    state.mission_orders[order.id] = order
    return order
end

function KE.mission.ensureMarket()
    local now = os.time()
    local mapKey = KE.mission.currentMapKey()
    for id, order in pairs(state.mission_orders or {}) do
        if now > (tonumber(order.expires_at) or 0) or (order.map_key or "") ~= mapKey then
            state.mission_orders[id] = nil
        end
    end
    local routeIds = {}
    for id, route in pairs(state.mission_routes or {}) do
        if (route.map_key or "") == mapKey then routeIds[#routeIds + 1] = id end
    end
    if #routeIds == 0 then return end
    local counts = { taxi = 0, delivery = 0 }
    local perRoute = {}
    local routeFormat = {}
    for _, order in pairs(state.mission_orders or {}) do
        if counts[order.format] ~= nil then counts[order.format] = counts[order.format] + 1 end
        if order.route_id then
            perRoute[order.route_id] = (perRoute[order.route_id] or 0) + 1
            routeFormat[tostring(order.route_id) .. "|" .. tostring(order.format)] = true
        end
    end
    local capPerRoute = 2
    local target = math.min(KE.const.MISSION_MARKET_TARGET or 8, math.max(1, #routeIds * 2))
    -- Round 1 gives every route one order per format; round 2 fills the
    -- second slot on a route when the target still asks for more.
    for round = 1, 2 do
        for _, format in ipairs({ "taxi", "delivery" }) do
            local attempts = 0
            while counts[format] < target and attempts < #routeIds * 3 do
                attempts = attempts + 1
                local routeId = routeIds[math.random(1, #routeIds)]
                local fmtKey = tostring(routeId) .. "|" .. format
                local route = state.mission_routes[routeId]
                if route and (perRoute[routeId] or 0) < capPerRoute
                    and (round == 2 or not routeFormat[fmtKey]) then
                    KE.mission.makeOrder(route, format, mapKey)
                    counts[format] = counts[format] + 1
                    perRoute[routeId] = (perRoute[routeId] or 0) + 1
                    routeFormat[fmtKey] = true
                end
            end
        end
    end
end

function KE.mission.findOrder(pid, m)
    local mapKey = KE.mission.currentMapKey()
    local candidates = {}
    for _, order in pairs(state.mission_orders or {}) do
        if order.format == m.format and (order.map_key or "") == mapKey
            and (order.reserved_by == nil or order.reserved_by == pid)
            and not (m.seen_orders and m.seen_orders[order.id]) then
            local dist = KE.mission.minDistanceToPlayer(pid, order.pickup)
            if not dist then
                local origin = m.origin or KE.mission.playerPos(pid)
                dist = origin and KE.mission.distance(origin, order.pickup) or nil
            end
            if dist and dist <= 3500 then
                candidates[#candidates + 1] = order
            end
        end
    end
    if #candidates == 0 then return nil end
    return candidates[math.random(1, #candidates)]
end

function KE.mission.sendOffers(pid, m)
    local encoded = {}
    for _, orderId in ipairs(m.offers or {}) do
        local order = state.mission_orders[orderId]
        if order then
            encoded[#encoded + 1] = table.concat({
                tostring(order.id), tostring(order.passenger or ""),
                KE.mission.sanitizeLabel(order.pickup_label),
                KE.mission.sanitizeLabel(order.destination) ~= "" and KE.mission.sanitizeLabel(order.destination)
                    or T("Точка на карте", "Map point"),
                string.format("%.1f", order.pickup.x), string.format("%.1f", order.pickup.y),
                string.format("%.1f", order.pickup.z), string.format("%.1f", order.dropoff.x),
                string.format("%.1f", order.dropoff.y), string.format("%.1f", order.dropoff.z),
                string.format("%.0f", order.distance or 0), string.format("%d", math.floor(order.eta or 0)),
                tostring(KE.mission.fareBaseFor(m.tariff, order, pid)), order.urgent and "1" or "0",
                string.format("%d", math.floor(tonumber(order.weight_kg) or 0)),
            }, "|")
        end
    end
    KE.mission.send(pid, "offers|" .. tostring(m.format or "") .. "|" .. tostring(m.tariff or "")
        .. "|" .. table.concat(encoded, "|"))
end

function KE.mission.refreshOffers(pid, m)
    local now = os.time()
    local changed = false
    local kept = {}
    local mapKey = KE.mission.currentMapKey()
    for _, orderId in ipairs(m.offers or {}) do
        local order = state.mission_orders[orderId]
        if order and order.format == m.format and (order.map_key or "") == mapKey
            and now <= (tonumber(order.expires_at) or 0)
            and (order.reserved_by == nil or order.reserved_by == pid) then
            kept[#kept + 1] = orderId
        else
            changed = true
        end
    end
    m.offers = kept
    local maxOffers = KE.const.MISSION_MAX_OFFERS or 3
    if #m.offers < maxOffers and (not m.next_offer_at or now >= m.next_offer_at) then
        local order = KE.mission.findOrder(pid, m)
        if not order then
            KE.mission.ensureMarket()
            order = KE.mission.findOrder(pid, m)
        end
        if order then
            m.seen_orders = m.seen_orders or {}
            m.seen_orders[order.id] = true
            m.offers[#m.offers + 1] = order.id
            changed = true
            local statsKey = KE.mission.ensureStatsFor(pid, false)
            KE.mission.addStatCounter(statsKey, "offers_shown", 1, false)
            if #m.offers >= maxOffers then
                m.next_offer_at = nil
            else
                local rateStats = KE.mission.rateStatsFor(pid, statsKey)
                local _, _, priority = KE.mission.playerRates(statsKey, rateStats)
                local spacing = tonumber(KE.const.MISSION_OFFER_SPACING) or 6
                m.next_offer_at = now + spacing * (1.25 - (tonumber(priority) or 50) / 200)
            end
        else
            m.next_offer_at = now + 2
        end
    end
    if changed then KE.mission.sendOffers(pid, m) end
    return changed
end

function KE.mission.split(raw)
    local parts = {}
    for token in (tostring(raw or "") .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    return parts
end

function KE.mission.playerPos(pid)
    local ok, pos = pcall(KE.integrity.vehicle, pid)
    if ok and type(pos) == "table" and finiteNum(pos.x) and finiteNum(pos.y) and finiteNum(pos.z) then
        return { x = pos.x, y = pos.y, z = pos.z }
    end
    return nil
end

-- BeamMP does not tell the server which of a player's vehicles is active, and
-- a player may keep a stale car after a swap/roulette. Validate client points
-- against ANY of the player's cars instead of the lowest vehicle id.
function KE.mission.playerPositions(pid)
    local list = {}
    if type(MP.GetPlayerVehicles) ~= "function" or type(MP.GetPositionRaw) ~= "function" then
        return list
    end
    local ok, vehicles = pcall(MP.GetPlayerVehicles, pid)
    if not ok or type(vehicles) ~= "table" then return list end
    for id in pairs(vehicles) do
        local pos = KE.integrity.read(pid, tonumber(id) or id)
        if pos and finiteNum(pos.x, -1e6, 1e6) and finiteNum(pos.y, -1e6, 1e6)
            and finiteNum(pos.z, -1e6, 1e6) then
            list[#list + 1] = { x = pos.x, y = pos.y, z = pos.z }
        end
    end
    return list
end

function KE.mission.minDistanceToPlayer(pid, point)
    if not point then return nil end
    local best = nil
    for _, pos in ipairs(KE.mission.playerPositions(pid)) do
        local d = KE.mission.distance(pos, point)
        if not best or d < best then best = d end
    end
    return best
end

function KE.mission.playerNear(pid, point, limit)
    if not point then return false end
    local maxDist = tonumber(limit) or 30
    for _, pos in ipairs(KE.mission.playerPositions(pid)) do
        if KE.mission.distance2D(pos, point) <= maxDist then return true end
    end
    return false
end

function KE.mission.currentMapKey()
    local ok, ctx = pcall(function()
        return KE_TRACK and KE_TRACK.currentMap and KE_TRACK.currentMap()
    end)
    if ok and type(ctx) == "table" and type(ctx.map_path) == "string" and ctx.map_path ~= "" then
        return table.concat({
            ctx.map_path, tostring(ctx.map_fp or ""), tostring(ctx.map_sig or ""), tostring(ctx.algo or ""),
        }, ":")
    end
    return ""
end

function KE.mission.routeAllowed(pid)
    local now = os.time()
    state.mission_route_tokens = state.mission_route_tokens or {}
    local bucket = state.mission_route_tokens[pid]
    if not bucket then
        bucket = { tokens = 9, at = now }
        state.mission_route_tokens[pid] = bucket
    end
    local elapsed = now - (tonumber(bucket.at) or now)
    if elapsed > 0 then
        bucket.tokens = math.min(9, (tonumber(bucket.tokens) or 0) + elapsed * 0.5)
        bucket.at = now
    end
    if (tonumber(bucket.tokens) or 0) < 1 then return false end
    bucket.tokens = bucket.tokens - 1
    return true
end

function KE.mission.distance(a, b)
    local dx = (a.x or 0) - (b.x or 0)
    local dy = (a.y or 0) - (b.y or 0)
    local dz = (a.z or 0) - (b.z or 0)
    return math.sqrt(dx * dx + dy * dy + dz * dz)
end

function KE.mission.distance2D(a, b)
    local dx = (a.x or 0) - (b.x or 0)
    local dy = (a.y or 0) - (b.y or 0)
    return math.sqrt(dx * dx + dy * dy)
end

-- Cut a UTF-8 string to a byte cap without splitting a multibyte sequence.
function KE.mission.trimUtf8(s, limit)
    s = tostring(s or "")
    limit = tonumber(limit) or 60
    if #s <= limit then return s end
    local cut = limit
    while cut > 0 do
        local nextByte = s:byte(cut + 1)
        if not nextByte or nextByte < 0x80 or nextByte > 0xBF then break end
        cut = cut - 1
    end
    return s:sub(1, cut)
end

function KE.mission.playerKey(pid)
    return KE.uid.forPid(pid)
end

-- claim=true (accept/finish only): migrate a legacy name-keyed record into a
-- confirmed durable b: UID. Read-only lookups never delete legacy records.
function KE.mission.statsKey(pid, claim)
    local uid = KE.mission.playerKey(pid)
    if claim == true then
        KE.mission.migrateLegacyStats(pid, uid)
    end
    local st = state.mission_stats[uid]
    local name = KE.uid.playerName(pid)
    if type(st) == "table" and name ~= "" then st.name = name end
    return uid
end

function KE.mission.ensureStatsFor(pid, claim)
    local uid = KE.mission.statsKey(pid, claim)
    local st = KE.mission.ensureStats(uid)
    local name = KE.uid.playerName(pid)
    if name ~= "" then st.name = name end
    return uid
end

function KE.mission.jsonField(line, field)
    local key = '"' .. field .. '":'
    local at = line:find(key, 1, true)
    if not at then return nil end
    local i = at + #key
    while line:sub(i, i) == " " do i = i + 1 end
    if line:sub(i, i) ~= '"' then return nil end
    i = i + 1
    local out = {}
    while i <= #line do
        local c = line:sub(i, i)
        if c == '"' then return table.concat(out) end
        if c == "\\" then
            local n = line:sub(i + 1, i + 1)
            if n == "n" then out[#out + 1] = "\n"
            elseif n == "r" then out[#out + 1] = "\r"
            elseif n == "t" then out[#out + 1] = "\t"
            elseif n == "u" then
                local code = tonumber(line:sub(i + 2, i + 5), 16)
                if code and code >= 0 and code <= 255 then out[#out + 1] = string.char(code) end
                i = i + 4
            else
                out[#out + 1] = n
            end
            i = i + 2
        else
            out[#out + 1] = c
            i = i + 1
        end
    end
    return nil
end

function KE.mission.numField(line, field)
    return tonumber(line:match('"' .. field .. '"%s*:%s*(-?%d+)'))
end

-- Known rating reasons stored in mission_stats.json; only these tokens are
-- serialized and parsed back so the file format stays delimiter-safe.
KE.mission.knownReasons = {
    completed = true, wait_timeout = true, load_timeout = true,
    abandoned = true, passenger_left = true, timeout = true,
    bus_disabled = true, other = true, legacy = true,
}

function KE.mission.sanitizeReason(reason)
    local r = tostring(reason or ""):lower()
    if KE.mission.knownReasons[r] then return r end
    return "other"
end

-- Recent rating entries are kept chronologically (oldest first, newest last)
-- in memory and in the `recent` field of mission_stats.json, encoded as
-- `reason,stars,score,ts` entries joined by `;`. The profile wire history is
-- reversed (newest first) for the HUD.
function KE.mission.encodeRecent(list)
    local out = {}
    if type(list) == "table" then
        for i = 1, #list do
            local e = list[i]
            if type(e) == "table" then
                local stars = math.max(0, math.min(5, math.floor(tonumber(e.stars) or 0)))
                if stars > 0 then
                    out[#out + 1] = string.format("%s,%d,%d,%d",
                        KE.mission.sanitizeReason(e.reason),
                        stars,
                        math.max(0, math.min(5000, math.floor(tonumber(e.score) or 0))),
                        math.max(0, math.floor(tonumber(e.ts) or 0)))
                end
            end
        end
    end
    return table.concat(out, ";")
end

function KE.mission.decodeRecent(encoded, window)
    local list = {}
    local text = tostring(encoded or "")
    if text ~= "" then
        for token in text:gmatch("[^;]+") do
            local reason, stars, score, ts = token:match("^([%a_]+),(-?%d+),(-?%d+),(-?%d+)$")
            if reason and KE.mission.knownReasons[reason] then
                local starCount = math.max(0, math.min(5, math.floor(tonumber(stars) or 0)))
                if starCount > 0 then
                    list[#list + 1] = {
                        reason = reason,
                        stars = starCount,
                        score = math.max(0, math.min(5000, math.floor(tonumber(score) or 0))),
                        ts = math.max(0, math.floor(tonumber(ts) or 0)),
                    }
                end
            end
        end
    end
    local w = math.max(1, math.floor(tonumber(window) or 100))
    while #list > w do table.remove(list, 1) end
    return list
end

function KE.mission.ensureStats(key)
    state.mission_stats = state.mission_stats or {}
    local st = state.mission_stats[key]
    if type(st) ~= "table" then
        st = {
            total = 0, score = 0, stars_sum = 0, best_streak = 0, streak = 0, failures = 0,
            recent = {}, offers_shown = 0, offers_accepted = 0,
            cancel_driver = 0, cancel_client = 0,
        }
        state.mission_stats[key] = st
    end
    if type(st.recent) ~= "table" then st.recent = {} end
    st.total = tonumber(st.total) or 0
    st.score = tonumber(st.score) or 0
    st.stars_sum = tonumber(st.stars_sum) or 0
    st.best_streak = tonumber(st.best_streak) or 0
    st.streak = tonumber(st.streak) or 0
    st.failures = tonumber(st.failures) or 0
    st.offers_shown = tonumber(st.offers_shown) or 0
    st.offers_accepted = tonumber(st.offers_accepted) or 0
    st.cancel_driver = tonumber(st.cancel_driver) or 0
    st.cancel_client = tonumber(st.cancel_client) or 0
    return st
end

function KE.mission.playerRates(key, stOverride)
    local st = stOverride or (state.mission_stats and state.mission_stats[key])
    local shown = st and tonumber(st.offers_shown) or 0
    local accepted = st and tonumber(st.offers_accepted) or 0
    local cancelDriver = st and tonumber(st.cancel_driver) or 0
    local acceptance = shown > 0 and math.floor(accepted / shown * 100 + 0.5) or 50
    if acceptance < 0 then acceptance = 0 elseif acceptance > 100 then acceptance = 100 end
    local cancellation = accepted > 0 and math.floor(cancelDriver / accepted * 100 + 0.5) or 50
    if cancellation < 0 then cancellation = 0 elseif cancellation > 100 then cancellation = 100 end
    local priority = math.floor((acceptance + (100 - cancellation)) / 2 + 0.5)
    if priority < 0 then priority = 0 elseif priority > 100 then priority = 100 end
    return acceptance, cancellation, priority
end

function KE.mission.addStatCounter(key, field, delta, persist)
    local st = KE.mission.ensureStats(key)
    st[field] = (tonumber(st[field]) or 0) + (tonumber(delta) or 1)
    if not state.mission_stats_dirty then
        state.mission_stats_dirty = true
        state.mission_stats_flush_at = os.time() + 10
    end
    if persist ~= false then KE.mission.persistStats() end
    return st
end

function KE.mission.releaseReservation(pid, m)
    if type(m) ~= "table" or not m.chained_order_id then return end
    local order = state.mission_orders and state.mission_orders[m.chained_order_id]
    if order and order.reserved_by == pid then order.reserved_by = nil end
    m.chained_order_id = nil
end

function KE.mission.seedRecentFromTotals(st, window)
    if type(st) ~= "table" then return end
    if type(st.recent) ~= "table" then st.recent = {} end
    if #st.recent > 0 then return end
    local total = tonumber(st.total) or 0
    local failures = tonumber(st.failures) or 0
    local rated = math.max(0, math.floor(total - failures))
    if rated <= 0 then return end
    local starsSum = tonumber(st.stars_sum) or 0
    local avgStars = math.max(0, math.min(5, math.floor((starsSum / rated) + 0.5)))
    if avgStars <= 0 then return end
    local seedCount = math.min(rated, math.max(1, math.floor(tonumber(window) or 100)))
    for _ = 1, seedCount do
        st.recent[#st.recent + 1] = { reason = "legacy", stars = avgStars, score = 0, ts = 0 }
    end
end

function KE.mission.legacyRecordFor(pid, uid)
    if type(uid) ~= "string" or uid:sub(1, 2) ~= "b:" then return nil end
    local legacyMap = state.mission_stats_legacy
    if type(legacyMap) ~= "table" then return nil end
    local name = KE.uid.playerName(pid)
    if name == "" then return nil end
    local legacy = legacyMap[name]
    if type(legacy) ~= "table" then return nil end
    return legacy
end

function KE.mission.rateStatsFor(pid, key)
    local st = state.mission_stats and state.mission_stats[key]
    local legacy = KE.mission.legacyRecordFor(pid, key)
    if not legacy then return st end
    if type(st) == "table" then
        local total = tonumber(st.total) or 0
        local recent = type(st.recent) == "table" and st.recent or {}
        if total > 0 or #recent > 0 then return st end
    end
    -- Legacy fallback for an empty b: record: combine without deleting legacy.
    local merged = {}
    for _, field in ipairs({ "total", "score", "stars_sum", "failures", "offers_shown", "offers_accepted", "cancel_driver", "cancel_client" }) do
        merged[field] = (tonumber(legacy[field]) or 0) + (type(st) == "table" and (tonumber(st[field]) or 0) or 0)
    end
    return merged
end

function KE.mission.migrateLegacyStats(pid, uid)
    local legacyMap = state.mission_stats_legacy
    if type(legacyMap) ~= "table" then return false end
    if type(uid) ~= "string" or uid:sub(1, 2) ~= "b:" then return false end
    local name = KE.uid.playerName(pid)
    if name == "" then return false end
    local legacy = legacyMap[name]
    if type(legacy) ~= "table" then return false end
    local existing = state.mission_stats and state.mission_stats[uid]
    local existed = type(existing) == "table"
    local hadResult = existed and (
        (tonumber(existing.total) or 0) > 0
        or (tonumber(existing.failures) or 0) > 0
        or (tonumber(existing.best_streak) or 0) > 0
        or (tonumber(existing.streak) or 0) > 0
        or #(type(existing.recent) == "table" and existing.recent or {}) > 0)
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local window = math.max(1, math.floor(tonumber(cfg.rating_window) or 100))
    -- Seed each source from its own pre-merge totals before combining so old
    -- aggregate ratings are not dropped from the sliding window (and never
    -- double-seeded after the sum below).
    if existed then KE.mission.seedRecentFromTotals(existing, window) end
    KE.mission.seedRecentFromTotals(legacy, window)
    local st = KE.mission.ensureStats(uid)
    local newTotalBefore = tonumber(st.total) or 0
    local newTariffBefore = st.tariff
    local sumFields = {
        "total", "score", "stars_sum", "failures", "offers_shown",
        "offers_accepted", "cancel_driver", "cancel_client",
    }
    for _, field in ipairs(sumFields) do
        st[field] = (tonumber(st[field]) or 0) + (tonumber(legacy[field]) or 0)
    end
    local legacyBest = tonumber(legacy.best_streak) or 0
    if legacyBest > (tonumber(st.best_streak) or 0) then st.best_streak = legacyBest end
    -- A newer UID record owns its streak even when it is exactly 0 (e.g. after
    -- a failed mission); only an empty/new record inherits the legacy streak.
    if not hadResult then
        st.streak = tonumber(legacy.streak) or 0
    end
    if newTotalBefore <= 0 or newTariffBefore == nil or newTariffBefore == "" then
        if type(legacy.tariff) == "string" and legacy.tariff ~= "" then
            st.tariff = legacy.tariff
        end
    end
    if type(legacy.name) == "string" and legacy.name ~= "" and (type(st.name) ~= "string" or st.name == "") then
        st.name = legacy.name
    end
    if name ~= "" then st.name = name end
    local entries, seq = {}, 0
    local function collect(list)
        if type(list) ~= "table" then return end
        for i = 1, #list do
            local e = list[i]
            if type(e) == "table" and (tonumber(e.stars) or 0) > 0 then
                seq = seq + 1
                entries[#entries + 1] = { e = e, seq = seq }
            end
        end
    end
    collect(st.recent)
    collect(legacy.recent)
    table.sort(entries, function(a, b)
        local ta = tonumber(a.e.ts) or 0
        local tb = tonumber(b.e.ts) or 0
        if ta ~= tb then return ta < tb end
        return a.seq < b.seq
    end)
    local merged = {}
    local start = math.max(1, #entries - window + 1)
    for i = start, #entries do merged[#merged + 1] = entries[i].e end
    st.recent = merged
    legacyMap[name] = nil
    state.mission_stats_dirty = true
    KE.mission.persistStats()
    return true
end

function KE.mission.loadStats()
    state.mission_stats = {}
    state.mission_stats_legacy = {}
    state.mission_stats_dirty = false
    state.mission_stats_flush_at = 0
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local window = math.max(1, math.floor(tonumber(cfg.rating_window) or 100))
    local f = io.open(KE.files.MISSION_STATS_FILE, "r")
    if not f then return end
    local content = f:read("*a") or ""
    f:close()
    for line in content:gmatch("[^\n]+") do
        local uid = KE.mission.jsonField(line, "uid")
        local name = KE.mission.jsonField(line, "name")
        local st = {
            name = name or "",
            total = KE.mission.numField(line, "total") or 0,
            score = KE.mission.numField(line, "score") or 0,
            stars_sum = KE.mission.numField(line, "stars_sum") or 0,
            best_streak = KE.mission.numField(line, "best_streak") or 0,
            streak = KE.mission.numField(line, "streak") or 0,
            failures = KE.mission.numField(line, "failures") or 0,
            tariff = KE.mission.jsonField(line, "tariff") or "econom",
            recent = KE.mission.decodeRecent(KE.mission.jsonField(line, "recent"), window),
            offers_shown = KE.mission.numField(line, "offers_shown") or 0,
            offers_accepted = KE.mission.numField(line, "offers_accepted") or 0,
            cancel_driver = KE.mission.numField(line, "cancel_driver") or 0,
            cancel_client = KE.mission.numField(line, "cancel_client") or 0,
        }
        if KE.uid.isDurable(uid) then
            state.mission_stats[uid] = st
        elseif type(uid) == "string" and uid:match("^p:%d+$") then
            -- Session-only fallback UIDs never belong to the durable stats DB.
        elseif name and name ~= "" then
            state.mission_stats_legacy[name] = st
        end
    end
end

function KE.mission.persistStats()
    local uidEntries, legacyEntries, seenLegacy = {}, {}, {}
    for key, st in pairs(state.mission_stats or {}) do
        if type(st) == "table" then
            if KE.uid.isDurable(key) then
                uidEntries[#uidEntries + 1] = { key = key, st = st }
            elseif type(key) == "string" and key:match("^p:%d+$") then
                -- Session-only fallback UID: never persist it as a durable uid.
            elseif not seenLegacy[key] then
                seenLegacy[key] = true
                legacyEntries[#legacyEntries + 1] = { name = key, st = st }
            end
        end
    end
    for name, st in pairs(state.mission_stats_legacy or {}) do
        if type(st) == "table" and not seenLegacy[name] then
            seenLegacy[name] = true
            legacyEntries[#legacyEntries + 1] = { name = name, st = st }
        end
    end
    table.sort(uidEntries, function(a, b) return a.key < b.key end)
    table.sort(legacyEntries, function(a, b) return a.name < b.name end)
    local rows = {}
    for _, entry in ipairs(uidEntries) do
        local st = entry.st
        rows[#rows + 1] = string.format(
            '{"uid":"%s","name":"%s","total":%d,"score":%d,"stars_sum":%d,"best_streak":%d,"streak":%d,"failures":%d,"tariff":"%s","recent":"%s","offers_shown":%d,"offers_accepted":%d,"cancel_driver":%d,"cancel_client":%d}',
            jsonEscape(entry.key), jsonEscape(st.name or ""),
            math.floor(tonumber(st.total) or 0), math.floor(tonumber(st.score) or 0),
            math.floor(tonumber(st.stars_sum) or 0), math.floor(tonumber(st.best_streak) or 0),
            math.floor(tonumber(st.streak) or 0), math.floor(tonumber(st.failures) or 0),
            jsonEscape(st.tariff or "econom"), jsonEscape(KE.mission.encodeRecent(st.recent)),
            math.floor(tonumber(st.offers_shown) or 0),
            math.floor(tonumber(st.offers_accepted) or 0),
            math.floor(tonumber(st.cancel_driver) or 0),
            math.floor(tonumber(st.cancel_client) or 0))
    end
    for _, entry in ipairs(legacyEntries) do
        local st = entry.st
        rows[#rows + 1] = string.format(
            '{"name":"%s","total":%d,"score":%d,"stars_sum":%d,"best_streak":%d,"streak":%d,"failures":%d,"tariff":"%s","recent":"%s","offers_shown":%d,"offers_accepted":%d,"cancel_driver":%d,"cancel_client":%d}',
            jsonEscape(entry.name), math.floor(tonumber(st.total) or 0), math.floor(tonumber(st.score) or 0),
            math.floor(tonumber(st.stars_sum) or 0), math.floor(tonumber(st.best_streak) or 0),
            math.floor(tonumber(st.streak) or 0), math.floor(tonumber(st.failures) or 0),
            jsonEscape(st.tariff or "econom"), jsonEscape(KE.mission.encodeRecent(st.recent)),
            math.floor(tonumber(st.offers_shown) or 0),
            math.floor(tonumber(st.offers_accepted) or 0),
            math.floor(tonumber(st.cancel_driver) or 0),
            math.floor(tonumber(st.cancel_client) or 0))
    end
    local content = '{"records":[\n' .. table.concat(rows, ",\n") .. '\n]}\n'
    if not KE.mission.writeFileAtomic(KE.files.MISSION_STATS_FILE, content) then
        state.mission_stats_dirty = true
        return false
    end
    state.mission_stats_dirty = false
    state.mission_stats_flush_at = 0
    return true
end

function KE.mission.decodeHex(hex)
    local s = tostring(hex or "")
    if #s % 2 ~= 0 then return nil end
    local out = {}
    for i = 1, #s, 2 do
        local b = tonumber(s:sub(i, i + 1), 16)
        if not b then return nil end
        out[#out + 1] = string.char(b)
    end
    return table.concat(out)
end

function KE.mission.normalizeResetName(raw)
    return tostring(raw or ""):gsub("[|\r\n]", " ")
end

KE.mission.writePlayerResetAckFile = function(content)
    return KE.mission.writeFileAtomic(KE.files.PLAYER_RESET_ACK_FILE, content) == true
end

function KE.mission.readPlayerResetAckLines()
    local lines = {}
    local f = io.open(KE.files.PLAYER_RESET_ACK_FILE, "r")
    if f then
        for line in f:lines() do
            local clean = line:gsub("\r$", "")
            if clean ~= "" then lines[#lines + 1] = clean end
        end
        f:close()
    end
    return lines
end

function KE.mission.writePlayerResetAckBatch(entries)
    local lines = KE.mission.readPlayerResetAckLines()
    for i = 1, #(entries or {}) do lines[#lines + 1] = tostring(entries[i]) end
    while #lines > 20 do table.remove(lines, 1) end
    local content = table.concat(lines, "\n")
    if #lines > 0 then content = content .. "\n" end
    return KE.mission.writePlayerResetAckFile(content) == true
end

function KE.mission.flushPlayerResetAcks()
    local pending = state.player_reset_pending_acks
    if type(pending) ~= "table" or #pending == 0 then return true end
    for _ = 1, 3 do
        if KE.mission.writePlayerResetAckBatch(pending) then
            state.player_reset_pending_acks = {}
            return true
        end
    end
    return false
end

function KE.mission.findPlayerResetAck(req)
    local want = tostring(req or "")
    local lines = KE.mission.readPlayerResetAckLines()
    for i = #lines, 1, -1 do
        local id, st, n = lines[i]:match("^([^|]+)|([^|]+)|(%d+)$")
        if id == want and (st == "ok" or st == "error" or st == "partial") then
            return st, tonumber(n) or 0
        end
    end
    return nil, 0
end

function KE.mission.cachePlayerResetResult(req, status, removed)
    state.player_reset_done = state.player_reset_done or {}
    state.player_reset_done_order = state.player_reset_done_order or {}
    if state.player_reset_done[req] == nil then
        state.player_reset_done_order[#state.player_reset_done_order + 1] = req
    end
    state.player_reset_done[req] = tostring(status) .. "|" .. tostring(removed)
    while #state.player_reset_done_order > 50 do
        local old = table.remove(state.player_reset_done_order, 1)
        state.player_reset_done[old] = nil
    end
end

function KE.mission.writePlayerResetAck(req, status, removed)
    local id = tostring(req or "")
    if #id < 1 or #id > 32 or not id:match("^[%w_%-]+$") then return false end
    local st = tostring(status or "")
    if st ~= "ok" and st ~= "error" and st ~= "partial" then st = "error" end
    local n = math.max(0, math.floor(tonumber(removed) or 0))
    local entry = id .. "|" .. st .. "|" .. tostring(n)
    state.player_reset_pending_acks = state.player_reset_pending_acks or {}
    local pending = state.player_reset_pending_acks
    local batch = {}
    for i = 1, #pending do
        if pending[i] ~= entry then batch[#batch + 1] = pending[i] end
    end
    batch[#batch + 1] = entry
    for _ = 1, 3 do
        if KE.mission.writePlayerResetAckBatch(batch) then
            state.player_reset_pending_acks = {}
            return true
        end
    end
    state.player_reset_pending_acks = batch
    return false
end

function KE.mission.finishPlayerReset(req, status, removed)
    KE.mission.cachePlayerResetResult(req, status, removed)
    KE.mission.writePlayerResetAck(req, status, removed)
    print("[KunetskaEvents] RESET_PLAYER_STATS req=" .. tostring(req)
        .. " status=" .. tostring(status) .. " removed=" .. tostring(removed))
end

function KE.mission.pick(list)
    if type(list) ~= "table" or #list == 0 then return "" end
    return tostring(list[math.random(1, #list)] or "")
end

function KE.mission.pickMany(list, count)
    local pool = {}
    if type(list) == "table" then
        for i = 1, #list do pool[i] = list[i] end
    end
    local out = {}
    for i = 1, count do
        if #pool == 0 then break end
        local idx = math.random(1, #pool)
        out[#out + 1] = tostring(pool[idx] or "")
        table.remove(pool, idx)
    end
    return out
end

function KE.mission.send(pid, payload)
    pcall(MP.TriggerClientEvent, pid, "ke_mission", payload)
end

function KE.mission.sendError(pid, code, format)
    KE.mission.send(pid, "error|" .. tostring(code or "start_failed") .. "|" .. tostring(format or ""))
end

function KE.mission.vehicleClassOf(model)
    local wanted = tostring(model or ""):gsub("^%s+", ""):gsub("%s+$", ""):lower()
    if wanted == "" then return nil end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local override = cfg.class_overrides and cfg.class_overrides[wanted]
    if override and KE.const.MISSION_CLASSES[override] then return override end
    local f = io.open(KE_VEHICLE_CLASSES_FILE, "r")
    if not f then return nil end
    local found = nil
    for line in f:lines() do
        line = line:gsub("\r", "")
        local key, cls = line:match("^([^|]+)|([^|]+)")
        if key and cls then
            key = key:gsub("^%s+", ""):gsub("%s+$", ""):lower()
            cls = cls:gsub("^%s+", ""):gsub("%s+$", ""):lower()
            if key == wanted then
                found = cls
                break
            end
        end
    end
    f:close()
    if found and found ~= "" then return found end
    return nil
end

function KE.mission.hasClassFile()
    local f = io.open(KE_VEHICLE_CLASSES_FILE, "r")
    if f then f:close(); return true end
    return false
end

function KE.mission.checkVehicleClass(playerID, format, model)
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local required = nil
    if format == "taxi" then
        required = cfg.taxi_classes
    elseif format == "delivery" then
        required = cfg.delivery_classes
    elseif format == "bus" then
        required = cfg.bus_classes
    end
    if type(required) ~= "table" or #required == 0 then return true end
    local wanted = tostring(model or ""):gsub("^%s+", ""):gsub("%s+$", "")
    if wanted == "" then
        MP.SendChatMessage(playerID, T("Не удалось определить модель автомобиля для миссии.", "Could not determine the vehicle model for the mission."))
        return false, "no_model"
    end
    local cls = KE.mission.vehicleClassOf(wanted)
    if not cls then
        if KE.mission.hasClassFile() then
            MP.SendChatMessage(playerID, T("Модель автомобиля не найдена в списке классов для миссий.", "The vehicle model is not listed in the mission class list."))
            return false, "class_unknown"
        end
        return true
    end
    for _, allowed in ipairs(required) do
        if cls == allowed then return true end
    end
    if format == "taxi" then
        MP.SendChatMessage(playerID, T("Класс автомобиля не подходит для такси.", "This vehicle class is not allowed for taxi."))
    elseif format == "bus" then
        MP.SendChatMessage(playerID, T("Класс автомобиля не подходит для автобуса.", "This vehicle class is not allowed for bus."))
    else
        MP.SendChatMessage(playerID, T("Класс автомобиля не подходит для доставки.", "This vehicle class is not allowed for delivery."))
    end
    return false, "wrong_class"
end

function KE.mission.calcScore(m, now)
    if not m then return 0, 0 end
    now = now or os.time()
    local distance = math.min(50000, finiteNum(m.distance) or 0)
    local stars = math.max(0, math.min(5, math.floor(tonumber(m.stars) or 5)))
    local base = tonumber(m.fare_base)
    if not base then
        local tariff = KE.const.MISSION_TARIFFS[m.tariff]
            or (m.format == "delivery" and KE.const.MISSION_TARIFFS.cargo or KE.const.MISSION_TARIFFS.econom)
        base = tariff.base + (distance / 1000) * tariff.perKm
    end
    local timeFactor = 1
    local limit = tonumber(m.trip_limit) or 0
    -- Transport time ends on arrival at the final dropoff, not when unloading
    -- finishes; waiting to open/close doors must not penalize the trip timer.
    local at = tonumber(m.transport_finished_at) or now
    if limit > 0 and m.trip_deadline then
        local late = at - m.trip_deadline
        if late <= 0 then
            local early = math.max(0, -late) / limit
            timeFactor = 1 + math.min(0.15, early * 0.3)
        else
            local steps = math.ceil(late / math.max(1, limit * 0.25))
            timeFactor = math.max(0.5, 1 - 0.1 * steps)
            stars = math.max(1, stars - 1 - (late > limit * 0.25 and 1 or 0))
        end
    end
    local starMult = KE.const.MISSION_STAR_MULT[stars] or 0
    local cargoFactor = 1
    if m.format == "delivery" then
        local damage = math.max(0, math.min(100, tonumber(m.damage_pct) or 0))
        cargoFactor = (100 - damage) / 100
    end
    -- Wait bonus is earned pay for the time spent at the stop: it scales with
    -- stars and cargo condition like the rest of the fare, so 100% delivery
    -- damage still yields zero.
    local bonus = tonumber(m.wait_bonus) or 0
    local score = math.floor((base * timeFactor + bonus) * starMult * cargoFactor)
    return math.max(0, math.min(math.floor(score + 0.5), 5000)), stars
end

KE.mission.MAX_PENALTIES = 6

function KE.mission.penaltyNum(value)
    local n = tonumber(value) or 0
    if n == math.floor(n) then return string.format("%d", n) end
    return (string.format("%.2f", n):gsub("0+$", ""):gsub("%.$", ""))
end

function KE.mission.isPenaltyAggregate(token)
    if type(token) ~= "string" then return false end
    if token:match("^damage:") then return true end
    if token == "harsh" then return true end
    local harshText = token:match("^harsh:(.+)$")
    local count = harshText and tonumber(harshText)
    return count ~= nil and count >= 1 and count == math.floor(count)
end

function KE.mission.appendPenalty(penalties, token)
    penalties[#penalties + 1] = token
    while #penalties > KE.mission.MAX_PENALTIES do
        local removeAt = 1
        for i = 1, #penalties do
            if not KE.mission.isPenaltyAggregate(penalties[i]) then
                removeAt = i
                break
            end
        end
        table.remove(penalties, removeAt)
    end
end

function KE.mission.addPenalty(m, token)
    if type(m) ~= "table" or type(token) ~= "string" or token == "" then return end
    if type(m.penalties) ~= "table" then m.penalties = {} end
    local penalties = m.penalties
    local dmgText = token:match("^damage:(.+)$")
    local dmgAmount = dmgText and tonumber(dmgText)
    if dmgAmount then
        for i = 1, #penalties do
            local old = penalties[i]
            if type(old) == "string" then
                local oldText = old:match("^damage:(.+)$")
                local oldAmount = oldText and tonumber(oldText)
                if oldAmount then
                    penalties[i] = "damage:" .. KE.mission.penaltyNum(oldAmount + dmgAmount)
                    return
                end
            end
        end
    end
    local harshCount = nil
    if token == "harsh" then
        harshCount = 1
    else
        local harshText = token:match("^harsh:(.+)$")
        local count = harshText and tonumber(harshText)
        if count and count >= 1 and count == math.floor(count) then
            harshCount = count
        end
    end
    if harshCount then
        for i = 1, #penalties do
            local old = penalties[i]
            if type(old) == "string" then
                local oldCount = nil
                if old == "harsh" then
                    oldCount = 1
                else
                    local oldText = old:match("^harsh:(.+)$")
                    local count = oldText and tonumber(oldText)
                    if count and count >= 1 and count == math.floor(count) then
                        oldCount = count
                    end
                end
                if oldCount then
                    local total = oldCount + harshCount
                    penalties[i] = total > 1 and ("harsh:" .. KE.mission.penaltyNum(total)) or "harsh"
                    return
                end
            end
        end
        local initial = harshCount > 1 and ("harsh:" .. KE.mission.penaltyNum(harshCount)) or "harsh"
        KE.mission.appendPenalty(penalties, initial)
        return
    end
    for i = 1, #penalties do
        if penalties[i] == token then return end
    end
    KE.mission.appendPenalty(penalties, token)
end

function KE.mission.setDamagePenalty(m, total)
    if type(m) ~= "table" then return end
    total = tonumber(total) or 0
    if total <= 0 then return end
    if type(m.penalties) ~= "table" then m.penalties = {} end
    local penalties = m.penalties
    local token = "damage:" .. KE.mission.penaltyNum(total)
    for i = 1, #penalties do
        local old = penalties[i]
        if type(old) == "string" and old:match("^damage:") then
            penalties[i] = token
            return
        end
    end
    KE.mission.appendPenalty(penalties, token)
end

function KE.mission.penaltiesText(m)
    if type(m) ~= "table" or type(m.penalties) ~= "table" or #m.penalties == 0 then
        return ""
    end
    return table.concat(m.penalties, ";")
end

function KE.mission.sendState(pid, m, now)
    if type(m) ~= "table" then return end
    local previewScore, previewStars = KE.mission.calcScore(m, now)
    m.score = previewScore
    KE.mission.send(pid, string.format("state|%d|%d|%d|%s|%d|%d",
        math.floor(previewStars or 0), math.floor(previewScore or 0),
        math.floor(tonumber(m.damage_pct) or 0), KE.mission.penaltiesText(m),
        math.floor(tonumber(m.fare_base) or 0),
        math.floor(tonumber(m.wait_bonus) or 0)))
end

function KE.mission.activeDeadline(m, now)
    now = tonumber(now) or os.time()
    if type(m) ~= "table" then return now end
    local explicit = tonumber(m.active_deadline)
    if explicit then return explicit end
    local startedAt = tonumber(m.accepted_at) or tonumber(m.started_at) or now
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local activeTimeout = tonumber(m.active_timeout) or tonumber(cfg.active_timeout)
        or KE.const.MISSION_ACTIVE_TIMEOUT or 1200
    return startedAt + activeTimeout
end

function KE.mission.checkExpired(pid, m, now)
    if type(m) ~= "table" then return false end
    now = tonumber(now) or os.time()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    if m.stage == "browsing" then
        local startedAt = tonumber(m.started_at) or now
        local offerTimeout = tonumber(m.offer_timeout) or tonumber(cfg.offer_timeout)
            or KE.const.MISSION_OFFER_TIMEOUT or 90
        if now - startedAt > offerTimeout then
            KE.mission.releaseReservation(pid, m)
            state.missions[pid] = nil
            KE.mission.send(pid, "abandoned|browse_timeout")
            return true
        end
        return false
    end
    if m.stage == "to_pickup" and m.wait_deadline and now > m.wait_deadline then
        KE.mission.send(pid, "abandoned|wait_timeout")
        KE.mission.finish(pid, "wait_timeout", true)
        return true
    end
    if (m.stage == "loading" or m.stage == "unloading")
        and m.load_deadline and now > m.load_deadline then
        KE.mission.send(pid, "abandoned|load_timeout")
        KE.mission.finish(pid, "load_timeout", true)
        return true
    end
    if now > KE.mission.activeDeadline(m, now) then
        KE.mission.finish(pid, "timeout", true)
        return true
    end
    return false
end

function KE.mission.finish(pid, reason, zero)
    local m = state.missions[pid]
    if not m then return end
    -- Clear the active mission first: a failed client send or a re-entrant
    -- tick must never apply the same completion twice.
    state.missions[pid] = nil
    local now = os.time()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local chainedOrder = nil
    if m.chained_order_id then
        local ro = state.mission_orders and state.mission_orders[m.chained_order_id]
        local completedOk = (not zero) and (reason == "completed")
        if completedOk and tonumber(cfg.chaining_enabled) == 1 and ro
            and ro.reserved_by == pid
            and now <= (tonumber(ro.expires_at) or 0)
            and ro.format == m.format
            and (ro.map_key or "") == KE.mission.currentMapKey() then
            -- Chaining confirmation: keep the order reserved on the market and
            -- open a fresh browsing mission offering it; the driver accepts or
            -- declines explicitly (no auto-start).
            chainedOrder = ro
        elseif ro and ro.reserved_by == pid then
            -- Any non-chained completion (failure, zero outcome, timeout,
            -- abandon) releases the reservation back to the shared market.
            ro.reserved_by = nil
        end
        m.chained_order_id = nil
    end
    local distance = math.min(50000, finiteNum(m.distance) or 0)
    local startedAt = tonumber(m.accepted_at or m.started_at) or now
    local timeSec = math.max(0, now - startedAt)
    m.load_deadline = nil
    local stars = 0
    local score = 0
    if not zero then
        local computedStars
        score, computedStars = KE.mission.calcScore(m, now)
        stars = computedStars or 0
    end
    local key = KE.mission.ensureStatsFor(pid, true)
    local st = KE.mission.ensureStats(key)
    local currentName = KE.uid.playerName(pid)
    if currentName ~= "" then st.name = currentName end
    local ratingWindow = math.max(1, math.floor(tonumber(cfg.rating_window) or 100))
    local totalBefore = tonumber(st.total) or 0
    local starsSumBefore = tonumber(st.stars_sum) or 0
    local ratedStars = math.max(0, math.min(5, math.floor(tonumber(stars) or 0)))
    local failed = zero == true or (reason or "") ~= "completed"
    -- Old/summed stats without `recent`: seed only when this result is a
    -- positive completed rating, using the counters before this result, so a
    -- failure/timeout never changes the historical rating window/average.
    if not failed and ratedStars > 0 then
        KE.mission.seedRecentFromTotals(st, ratingWindow)
    end
    st.total = totalBefore + 1
    st.score = (st.score or 0) + score
    st.stars_sum = starsSumBefore + (ratedStars > 0 and ratedStars or 0)
    if failed then
        st.failures = (st.failures or 0) + 1
        st.streak = 0
    else
        st.streak = (st.streak or 0) + 1
        if st.streak > (st.best_streak or 0) then st.best_streak = st.streak end
    end
    st.tariff = m.tariff
    -- Zero-star/failed results count in total/failures but never enter the
    -- rating history window or lower the driver's average.
    if not failed and ratedStars > 0 then
        st.recent[#st.recent + 1] = {
            reason = "completed",
            stars = ratedStars,
            score = math.max(0, math.min(5000, math.floor(tonumber(score) or 0))),
            ts = now,
        }
    end
    while #st.recent > ratingWindow do table.remove(st.recent, 1) end
    KE.mission.persistStats()
    local penaltyText = KE.mission.penaltiesText(m)
    local durableUid = KE.uid.isDurable(key) and key or ""
    KE.io.logEvent("mission_complete", string.format(
        '{"pid":%d,"name":"%s","uid":"%s","format":"%s","tariff":"%s","score":%d,"stars":%d,"distance":%.1f,"time":%d,"reason":"%s","penalties":"%s"}',
        tonumber(pid) or 0, jsonEscape(MP.GetPlayerName(pid) or ""), jsonEscape(durableUid),
        jsonEscape(m.format or ""), jsonEscape(m.tariff or ""),
        score, stars, distance, timeSec, jsonEscape(reason or ""), jsonEscape(penaltyText)))
    KE.mission.send(pid, string.format("end|%d|%d|%.0f|%d|%s|%s",
        score, stars, distance, timeSec, tostring(reason or ""), penaltyText))
    if chainedOrder then
        local origin = KE.mission.playerPos(pid) or m.origin
            or { x = chainedOrder.pickup.x, y = chainedOrder.pickup.y, z = chainedOrder.pickup.z }
        chainedOrder.reserved_by = pid
        local nextM = {
            format = m.format, tariff = m.tariff, stage = "browsing",
            origin = origin, passenger = nil, destination = "", pickup = nil, dropoff = nil,
            distance = 0, eta = 0, offers = { chainedOrder.id },
            seen_orders = { [chainedOrder.id] = true }, next_offer_at = now + 2,
            accepted_at = nil, started_at = now,
            stars = 5, damage_pct = 0, door_open_at = nil, wait_deadline = nil,
            trip_deadline = nil, transport_finished_at = nil, fill_deadline = nil,
            offer_timeout = tonumber(cfg.offer_timeout) or KE.const.MISSION_OFFER_TIMEOUT or 90,
            loading_timeout = tonumber(cfg.loading_timeout) or 45,
            active_timeout = nil, routes_accepted = 0, penalties = {},
            chained_order_id = chainedOrder.id,
            route_query_seq = 0, route_protocol_seen = false,
        }
        state.mission_search_seq = (tonumber(state.mission_search_seq) or 0) + 1
        nextM.route_search_id = "r" .. tostring(state.mission_search_seq)
        state.missions[pid] = nextM
        KE.mission.addStatCounter(KE.mission.ensureStatsFor(pid), "offers_shown", 1, false)
        KE.mission.sendOffers(pid, nextM)
    end
end

function KE.mission.tick()
    if KE.mission.flushPlayerResetAcks then KE.mission.flushPlayerResetAcks() end
    if not moduleFlags.missions then return end
    if KE.bus and KE.bus.tick then KE.bus.tick() end
    if state.mission_stats_dirty
        and os.time() >= (tonumber(state.mission_stats_flush_at) or 0) then
        KE.mission.persistStats()
    end
    if KE.duelState and KE.duelState.active then
        local d1, d2 = KE.duelState.p1, KE.duelState.p2
        local cancelAll = (d1 == nil and d2 == nil)
        for pid in pairs(state.missions or {}) do
            if cancelAll or (d1 ~= nil and pid == d1) or (d2 ~= nil and pid == d2) then
                KE.mission.releaseReservation(pid, state.missions[pid])
                state.missions[pid] = nil
                KE.mission.send(pid, "abandoned|abandoned")
            end
        end
        if not next(state.missions or {}) then return end
    end
    local phase = tostring(state.phase or "")
    if phase == "ready" or phase == "countdown" or phase == "racing" then
        -- A race takes over the car/markers/timers of its participants: cancel
        -- their solo missions without adding failures. Players excluded from a
        -- race without ready-check keep working on their order.
        for pid in pairs(state.missions or {}) do
            if state.participants and state.participants[pid] then
                KE.mission.releaseReservation(pid, state.missions[pid])
                state.missions[pid] = nil
                KE.mission.send(pid, "abandoned|abandoned")
            end
        end
        if not next(state.missions or {}) then return end
    end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local defaultOfferTimeout = tonumber(cfg.offer_timeout) or KE.const.MISSION_OFFER_TIMEOUT or 90
    local now = os.time()
    if next(state.mission_routes or {}) then KE.mission.ensureMarket() end
    local offerTimeouts, activeTimeouts, waitTimeouts, loadTimeouts, browsing = {}, {}, {}, {}, {}
    local pendingRouteTimeouts, clientCancels = {}, {}
    for pid, m in pairs(state.missions or {}) do
        if type(m) == "table" then
            local startedAt = tonumber(m.started_at) or now
            local elapsed = now - startedAt
            local offerTimeout = tonumber(m.offer_timeout) or defaultOfferTimeout
            if m.stage == "loading" and m.pending_route_event then
                if now > (tonumber(m.pending_route_event.expires_at) or 0) then
                    pendingRouteTimeouts[#pendingRouteTimeouts + 1] = pid
                end
            elseif m.stage == "browsing" then
                if elapsed > offerTimeout then
                    offerTimeouts[#offerTimeouts + 1] = pid
                else
                    browsing[#browsing + 1] = pid
                end
            elseif m.stage == "to_pickup" and m.wait_deadline and now > m.wait_deadline then
                waitTimeouts[#waitTimeouts + 1] = pid
            elseif (m.stage == "loading" or m.stage == "unloading")
                and m.load_deadline and now > m.load_deadline then
                loadTimeouts[#loadTimeouts + 1] = pid
            elseif now > KE.mission.activeDeadline(m, now) then
                activeTimeouts[#activeTimeouts + 1] = pid
            elseif m.stage == "to_pickup" and not m.client_cancel_checked
                and m.client_cancel_at and now >= (tonumber(m.client_cancel_at) or 0) then
                clientCancels[#clientCancels + 1] = pid
            end
        end
    end
    -- Before the offer is accepted nothing was earned or failed: drop quietly.
    for _, pid in ipairs(offerTimeouts) do
        if state.missions[pid] then
            KE.mission.releaseReservation(pid, state.missions[pid])
            state.missions[pid] = nil
            KE.mission.send(pid, "abandoned|browse_timeout")
        end
    end
    for _, pid in ipairs(pendingRouteTimeouts) do
        local m = state.missions[pid]
        if m and m.stage == "loading" and m.pending_route_event then
            m.pending_route_event = nil
            KE.mission.completeLoading(pid, m, now)
        end
    end
    for _, pid in ipairs(waitTimeouts) do
        local m = state.missions[pid]
        if m then
            KE.mission.send(pid, "abandoned|wait_timeout")
            KE.mission.finish(pid, "wait_timeout", true)
        end
    end
    for _, pid in ipairs(loadTimeouts) do
        local m = state.missions[pid]
        if m then
            KE.mission.send(pid, "abandoned|load_timeout")
            KE.mission.finish(pid, "load_timeout", true)
        end
    end
    for _, pid in ipairs(activeTimeouts) do
        if state.missions[pid] then
            KE.mission.finish(pid, "timeout", true)
        end
    end
    -- Client/passenger may cancel a solo order while the driver is still on the
    -- way to pickup. One chance per order, halfway to the pickup wait limit;
    -- never after arrival/loading and never after the wait/active timeout.
    for _, pid in ipairs(clientCancels) do
        local m = state.missions[pid]
        if m and m.stage == "to_pickup" and not m.client_cancel_checked then
            if tonumber(cfg.events_enabled) ~= 1 then
                m.client_cancel_checked = true
            else
                -- Use one position snapshot: an empty/invalid snapshot (missing
                -- vehicle, swap or lost position) must not count as "far away".
                -- Retry on the next tick until a valid position is known.
                local positions = KE.mission.playerPositions(pid)
                local hasPos, near = false, false
                if type(m.pickup) == "table" then
                    for i = 1, #positions do
                        local pos = positions[i]
                        if type(pos) == "table" then
                            local px = finiteNum(pos.x, -1e6, 1e6)
                            local py = finiteNum(pos.y, -1e6, 1e6)
                            if px and py then
                                hasPos = true
                                if KE.mission.distance2D({ x = px, y = py }, m.pickup) <= 30 then
                                    near = true
                                    break
                                end
                            end
                        end
                    end
                end
                if hasPos then
                    m.client_cancel_checked = true
                    if not near
                        and math.random() * 100 < (tonumber(cfg.no_show_chance) or 10) then
                        KE.mission.releaseReservation(pid, m)
                        KE.mission.send(pid, "abandoned|client_cancel")
                        KE.mission.addStatCounter(KE.mission.ensureStatsFor(pid), "cancel_client", 1)
                        state.missions[pid] = nil
                    end
                end
            end
        end
    end
    for _, pid in ipairs(browsing) do
        local m = state.missions[pid]
        if m and m.stage == "browsing" then KE.mission.refreshOffers(pid, m) end
    end
end

function ke_onMissionStart(playerID, data)
    if not moduleFlags.missions then return end
    KE.mission.loadConfig()
    local parts = KE.mission.split(data)
    local format = tostring(parts[1] or ""):lower()
    local players = MP.GetPlayers() or {}
    if not players[playerID] then return end
    if KE.duelState and KE.duelState.active then
        MP.SendChatMessage(playerID, T("Соло-миссии недоступны во время дуэли.", "Solo missions are unavailable during a duel."))
        KE.mission.sendError(playerID, "duel_active", format)
        return
    end
    local phase = tostring(state.phase or "")
    if (phase == "ready" or phase == "countdown" or phase == "racing")
        and state.participants and state.participants[playerID] then
        MP.SendChatMessage(playerID, T("Соло-миссии недоступны во время заезда.", "Solo missions are unavailable during a race."))
        KE.mission.sendError(playerID, "race_active", format)
        return
    end
    if format ~= "taxi" and format ~= "delivery" then
        KE.mission.sendError(playerID, "invalid_format", format)
        return
    end
    local hp = finiteNum(parts[2], 20, 2000)
    if not hp then
        MP.SendChatMessage(playerID, T("Некорректная мощность двигателя для миссии.", "Invalid engine power for the mission."))
        KE.mission.sendError(playerID, "invalid_power", format)
        return
    end
    local oldMission = nil
    if state.missions[playerID] then
        local existing = state.missions[playerID]
        if existing.stage == "browsing" then
            if tostring(existing.format or "") == format then
                MP.SendChatMessage(playerID, T("Миссия уже активна.", "A mission is already active."))
                KE.mission.sendOffers(playerID, existing)
                return
            end
            oldMission = existing
        else
            MP.SendChatMessage(playerID, T("Миссия уже активна.", "A mission is already active."))
            KE.mission.sendError(playerID, "already_active", format)
            return
        end
    end
    local existingBus = state.bus_missions and state.bus_missions[playerID]
    if type(existingBus) == "table" then
        if existingBus.stage == "result" or existingBus.stage == "browsing" then
            -- Cleared only after the new start passes every validation check.
        else
            MP.SendChatMessage(playerID, T("Миссия уже активна.", "A mission is already active."))
            KE.mission.sendError(playerID, "already_active", format)
            return
        end
    end
    local classOk, classCode = KE.mission.checkVehicleClass(playerID, format, parts[3])
    if not classOk then
        KE.mission.sendError(playerID, classCode or "wrong_class", format)
        return
    end
    local tariff
    if format == "delivery" then
        tariff = "cargo"
    elseif hp <= KE.const.MISSION_TARIFFS.econom.maxHp then
        tariff = "econom"
    elseif hp <= KE.const.MISSION_TARIFFS.comfort.maxHp then
        tariff = "comfort"
    elseif hp <= KE.const.MISSION_TARIFFS.comfortPlus.maxHp then
        tariff = "comfortPlus"
    else
        tariff = "business"
    end
    local origin = KE.mission.playerPos(playerID)
    if not origin then
        local positions = KE.mission.playerPositions(playerID)
        origin = positions[1]
    end
    if not origin then
        MP.SendChatMessage(playerID, T("Не удалось определить позицию автомобиля.", "Could not determine the vehicle position."))
        KE.mission.sendError(playerID, "no_position", format)
        return
    end
    local now = os.time()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    if oldMission then
        KE.mission.releaseReservation(playerID, oldMission)
        state.missions[playerID] = nil
        KE.mission.send(playerID, "abandoned|idle")
    end
    if type(existingBus) == "table" then
        if existingBus.stage == "result" then
            state.bus_missions[playerID] = nil
            KE.mission.send(playerID, "bus_idle|0|0")
        elseif existingBus.stage == "browsing" then
            state.bus_missions[playerID] = nil
            KE.mission.send(playerID, "bus_idle|"
                .. tostring(math.floor(tonumber(existingBus.shift_trips) or 0)) .. "|"
                .. tostring(math.floor(tonumber(existingBus.shift_total) or 0)))
        end
    end
    state.mission_search_seq = (tonumber(state.mission_search_seq) or 0) + 1
    local routeSearchId = "r" .. tostring(state.mission_search_seq)
    state.missions[playerID] = {
        format = format,
        tariff = tariff,
        stage = "browsing",
        origin = origin,
        passenger = nil,
        destination = "",
        pickup = nil,
        dropoff = nil,
        offers = {},
        seen_orders = {},
        next_offer_at = now,
        started_at = now,
        accepted_at = nil,
        stars = 5,
        damage_pct = 0,
        distance = 0,
        door_open_at = nil,
        wait_deadline = nil,
        trip_deadline = nil,
        transport_finished_at = nil,
        fill_deadline = nil,
        offer_timeout = tonumber(cfg.offer_timeout) or KE.const.MISSION_OFFER_TIMEOUT or 90,
        loading_timeout = tonumber(cfg.loading_timeout) or 45,
        active_timeout = nil,
        routes_accepted = 0,
        penalties = {},
        pending_route_event = nil,
        route_query_seq = 0,
        route_search_id = routeSearchId,
        route_protocol_seen = false,
    }
    KE.mission.send(playerID, string.format("request_route|200|3000|%.1f|%.1f|%.1f|%s",
        origin.x, origin.y, origin.z, routeSearchId))
end

function ke_onMissionRoute(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.missions[playerID]
    if not m or m.stage ~= "browsing" then return end
    local raw = tostring(data or "")
    if #raw > 1024 then return end
    if (tonumber(m.routes_accepted) or 0) >= 3 then return end
    local parts = KE.mission.split(raw)
    local reqId = tostring(parts[11] or "")
    if reqId ~= "" then
        if reqId ~= tostring(m.route_search_id or "") then return end
    elseif m.route_protocol_seen then
        return
    end
    local serverPos = KE.mission.playerPos(playerID) or m.origin
    if not serverPos then return end
    if not KE.mission.routeAllowed(playerID) then return end
    local px = finiteNum(parts[1], -1e6, 1e6)
    local py = finiteNum(parts[2], -1e6, 1e6)
    local pz = finiteNum(parts[3], -1e6, 1e6)
    local dx = finiteNum(parts[5], -1e6, 1e6)
    local dy = finiteNum(parts[6], -1e6, 1e6)
    local dz = finiteNum(parts[7], -1e6, 1e6)
    local dist = finiteNum(parts[9], 0, 1e9)
    if not (px and py and pz and dx and dy and dz and dist) then return end
    local pickup = { x = px, y = py, z = pz }
    local dropoff = { x = dx, y = dy, z = dz }
    local pickupDist = KE.mission.minDistanceToPlayer(playerID, pickup)
    if not pickupDist then pickupDist = KE.mission.distance(serverPos, pickup) end
    if pickupDist > 3500 then return end
    local straight = KE.mission.distance(pickup, dropoff)
    if straight > 4000 or straight < 50 then return end
    local dropDist = KE.mission.minDistanceToPlayer(playerID, dropoff)
    if not dropDist then dropDist = KE.mission.distance(serverPos, dropoff) end
    if dropDist > 12000 then return end
    dist = KE.mission.clampRouteDistance(dist, straight)
    local eta = KE.mission.clampRouteEta(nil, dist)
    local route = {
        pickup = pickup,
        pickup_label = KE.mission.sanitizeLabel(parts[4]),
        dropoff = dropoff,
        destination = KE.mission.sanitizeLabel(parts[8]),
        distance = dist, eta = eta,
        map_key = KE.mission.currentMapKey(),
    }
    KE.mission.addRoute(route)
    m.routes_accepted = (tonumber(m.routes_accepted) or 0) + 1
    if reqId ~= "" then m.route_protocol_seen = true end
    KE.mission.refreshOffers(playerID, m)
end

function ke_onMissionPoint(playerID, data)
    -- Legacy pre-market point flow is no longer used; keep the handler inert
    -- so an old client cannot corrupt an active market browse.
    if not moduleFlags.missions then return end
end

function KE.mission.tripLimitFor(eta, urgent, tripExtra)
    local urgentFactor = urgent and (KE.const.MISSION_URGENT_TIME_FACTOR or 0.8) or 1
    local tripFactor = KE.const.MISSION_TRIP_TIME_FACTOR or 2.0
    return math.max(20, math.ceil((tonumber(eta) or 60) * urgentFactor * tripFactor))
        + (tonumber(tripExtra) or 0)
end

function KE.mission.beginOrder(pid, m, order, now, approachDist)
    if type(m) ~= "table" then m = {} end
    now = tonumber(now) or os.time()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    m.route_id = order.route_id
    m.pickup = { x = order.pickup.x, y = order.pickup.y, z = order.pickup.z }
    m.dropoff = { x = order.dropoff.x, y = order.dropoff.y, z = order.dropoff.z }
    m.pickup_label = order.pickup_label or ""
    m.destination = order.destination ~= "" and order.destination or T("Точка на карте", "Map point")
    m.passenger = tostring(order.passenger or "")
    m.distance = order.distance
    m.eta = KE.mission.clampRouteEta(order.eta, order.distance)
    m.urgent = order.urgent == true
    m.urgent_mult = order.urgent_mult or 1
    m.fare_base = KE.mission.fareBaseFor(m.tariff, order, pid)
    m.stars = 5
    m.damage_pct = 0
    m.penalties = {}
    m.stage = "to_pickup"
    m.started_at = now
    m.accepted_at = now
    m.offers = {}
    m.seen_orders = nil
    m.next_offer_at = nil
    m.load_deadline = nil
    m.door_open_at = nil
    m.arrived_at = nil
    m.transport_finished_at = nil
    m.wait_bonus = nil
    m.legs = nil
    m.leg_index = nil
    m.pending_route_event = nil
    m.route_query_seq = 0
    m.chained_order_id = nil
    m.last_harsh_at = nil
    local activeTimeout = tonumber(cfg.active_timeout) or KE.const.MISSION_ACTIVE_TIMEOUT or 1200
    m.active_timeout = activeTimeout
    m.active_deadline = now + activeTimeout
    local pickupDist = KE.mission.minDistanceToPlayer(pid, m.pickup)
    if not pickupDist then
        pickupDist = KE.mission.distance(m.origin or m.pickup, m.pickup)
    end
    local approach = finiteNum(approachDist, 0, 1e9)
    if approach then
        approach = math.min(15000, approach)
    end
    if approach and approach > 0 then
        pickupDist = math.max(pickupDist, approach)
    end
    m.approach_dist = pickupDist
    local waitLimit = math.max(KE.const.MISSION_WAIT_MIN or 30,
        math.ceil(pickupDist / (KE.const.MISSION_WAIT_SPEED or 12)))
    if m.urgent then
        waitLimit = math.max(15, math.ceil(waitLimit * (KE.const.MISSION_URGENT_WAIT_FACTOR or 0.65)))
    end
    local grace = math.max(0, math.floor(tonumber(cfg.pickup_grace) or 30))
    -- The pickup wait deadline must never fire after the overall mission
    -- timeout: shrink the wait limit first, then grace as a last resort.
    local minWait = m.urgent and 15 or (KE.const.MISSION_WAIT_MIN or 30)
    if waitLimit + grace > activeTimeout then
        waitLimit = math.min(waitLimit, math.max(minWait, activeTimeout - grace))
    end
    if waitLimit + grace > activeTimeout then
        grace = math.min(grace, math.max(0, activeTimeout - waitLimit))
    end
    local tripExtra = math.max(0, math.floor(tonumber(cfg.trip_extra_time) or 0))
    local tripLimit = KE.mission.tripLimitFor(m.eta, m.urgent, tripExtra)
    local loadingTimeout = tonumber(m.loading_timeout) or tonumber(cfg.loading_timeout) or 45
    m.loading_timeout = loadingTimeout
    m.wait_limit = waitLimit
    m.wait_soft_deadline = now + waitLimit
    m.wait_deadline = now + waitLimit + grace
    m.client_cancel_at = now + math.max(5, math.floor(waitLimit * 0.5))
    m.client_cancel_checked = false
    m.trip_limit = tripLimit
    m.trip_deadline = nil
    KE.mission.send(pid, string.format(
        "start|%s|%s|%s|%.1f|%.1f|%.1f|%.1f|%.1f|%.1f|%s|%.0f|%d|%d|%d|%d|%d|%d|%d|%d",
        tostring(m.format or ""), tostring(m.tariff or ""), tostring(m.passenger or ""),
        m.pickup.x, m.pickup.y, m.pickup.z, m.dropoff.x, m.dropoff.y, m.dropoff.z,
        tostring(m.destination or ""), m.distance, math.floor(m.eta or 0),
        m.fare_base, m.urgent and 1 or 0, waitLimit + grace, tripLimit, loadingTimeout,
        waitLimit, math.floor(tonumber(order.weight_kg) or 0)))
    return m
end

function ke_onMissionAccept(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.missions[playerID]
    if not m or m.stage ~= "browsing" then return end
    if KE.mission.checkExpired(playerID, m) then return end
    local parts = KE.mission.split(data)
    local orderId = tonumber(parts[1])
    if not orderId or orderId ~= math.floor(orderId) or orderId <= 0 then return end
    local approachDist = finiteNum(parts[2], 0, 1e9)
    if approachDist then
        approachDist = math.min(15000, approachDist)
    end
    if approachDist and approachDist <= 0 then approachDist = nil end
    local mapKey = KE.mission.currentMapKey()
    local function refreshAfterStale()
        local now = os.time()
        local kept = {}
        for _, oid in ipairs(m.offers or {}) do
            local o = state.mission_orders[oid]
            if o and o.format == m.format and (o.map_key or "") == mapKey
                and now <= (tonumber(o.expires_at) or 0)
                and (o.reserved_by == nil or o.reserved_by == playerID) then
                kept[#kept + 1] = oid
            end
        end
        m.offers = kept
        KE.mission.sendOffers(playerID, m)
    end
    local offered = false
    for _, oid in ipairs(m.offers or {}) do
        if oid == orderId then offered = true; break end
    end
    local order = offered and state.mission_orders[orderId] or nil
    if not order or order.format ~= m.format or (order.map_key or "") ~= mapKey then
        refreshAfterStale()
        return
    end
    local now = os.time()
    if order.reserved_by ~= nil and order.reserved_by ~= playerID then
        refreshAfterStale()
        return
    end
    if now > (tonumber(order.expires_at) or now) then
        state.mission_orders[order.id] = nil
        refreshAfterStale()
        return
    end
    -- Taking the order removes it from the shared market: the first driver wins.
    -- Accepting another offer also releases any pending chained reservation.
    KE.mission.releaseReservation(playerID, m)
    order.reserved_by = nil
    state.mission_orders[order.id] = nil
    local statsKey = KE.mission.ensureStatsFor(playerID, true)
    KE.mission.addStatCounter(statsKey, "offers_accepted", 1)
    KE.mission.beginOrder(playerID, m, order, now, approachDist)
end

function KE.mission.currentDropPoint(m)
    if type(m) ~= "table" then return nil end
    if type(m.legs) == "table" then
        local idx = tonumber(m.leg_index) or 1
        local leg = m.legs[idx]
        if leg then return leg end
    end
    return m.dropoff
end

function ke_onMissionArrive(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.missions[playerID]
    if not m then return end
    if KE.mission.checkExpired(playerID, m) then return end
    if m.stage ~= "to_pickup" and m.stage ~= "to_dropoff" then return end
    local now = os.time()
    local parts = KE.mission.split(data)
    local x = finiteNum(parts[1], -1e6, 1e6)
    local y = finiteNum(parts[2], -1e6, 1e6)
    local z = finiteNum(parts[3], -1e6, 1e6)
    if not (x and y and z) then return end
    local target = m.stage == "to_pickup" and m.pickup or KE.mission.currentDropPoint(m)
    if not target then return end
    local clientPos = { x = x, y = y, z = z }
    if not KE.mission.playerNear(playerID, clientPos, 30) then return end
    if KE.mission.distance2D(clientPos, target) > (KE.const.MISSION_ARRIVE_RADIUS or 10) then return end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    if m.stage == "to_pickup" then
        if m.wait_soft_deadline and now > m.wait_soft_deadline then
            local feePct = math.max(0, math.min(50, math.floor(tonumber(cfg.pickup_late_fee) or 15)))
            local base = tonumber(m.fare_base)
            if base and base > 0 and feePct > 0 then
                m.fare_base = math.max(1, math.floor(base * (100 - feePct) / 100 + 0.5))
                KE.mission.addPenalty(m, "late_pickup:" .. tostring(feePct) .. "%")
                KE.mission.sendState(playerID, m, now)
            end
        end
        m.stage = "loading"
        m.wait_deadline = nil
        m.wait_soft_deadline = nil
    else
        -- Transport ends when the final dropoff is reached. Intermediate
        -- multi-stop legs and the unloading dwell do not touch this stamp.
        local finalLeg = true
        if type(m.legs) == "table" then
            finalLeg = (tonumber(m.leg_index) or 1) >= #m.legs
        end
        m.stage = "unloading"
        if finalLeg then
            m.transport_finished_at = now
            KE.mission.sendState(playerID, m, now)
        end
    end
    local loadingTimeout = tonumber(m.loading_timeout) or tonumber(cfg.loading_timeout) or 45
    m.arrived_at = now
    m.load_deadline = now + loadingTimeout
    if m.stage == "unloading" and not m.chained_order_id then
        local finalLeg = true
        if type(m.legs) == "table" then
            finalLeg = (tonumber(m.leg_index) or 1) >= #m.legs
        end
        if finalLeg and tonumber(cfg.chaining_enabled) == 1 then
            local order = KE.mission.findOrder(playerID, m)
            if order then
                order.reserved_by = playerID
                m.chained_order_id = order.id
                m.seen_orders = m.seen_orders or {}
                m.seen_orders[order.id] = true
            end
        end
    end
    -- The mod handles the door cycle automatically: the passenger boards or
    -- the cargo loads while the driver waits at the stop.
    KE.mission.send(playerID, "prompt|wait_loading")
end

function KE.mission.pickAddressChange(m, mapKey)
    if type(m) ~= "table" or not m.pickup then return nil end
    local candidates = {}
    for _, route in pairs(state.mission_routes or {}) do
        if (route.map_key or "") == mapKey and route.id ~= m.route_id and route.dropoff then
            local straight = KE.mission.distance(m.pickup, route.dropoff)
            if straight >= 50 and straight <= 12000 then
                candidates[#candidates + 1] = { route = route, straight = straight }
            end
        end
    end
    if #candidates == 0 then return nil end
    local pick = candidates[math.random(1, #candidates)]
    local route = pick.route
    return {
        dropoff = { x = route.dropoff.x, y = route.dropoff.y, z = route.dropoff.z },
        destination = route.destination ~= "" and route.destination or T("Точка на карте", "Map point"),
        straight = pick.straight,
        route = route,
    }
end

function KE.mission.applyAddressChange(pid, m, cand, dist, now)
    if type(m) ~= "table" or type(cand) ~= "table" or not cand.dropoff then return false end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    m.dropoff = { x = cand.dropoff.x, y = cand.dropoff.y, z = cand.dropoff.z }
    m.destination = cand.destination or T("Точка на карте", "Map point")
    local newDist = tonumber(dist) or cand.straight or 0
    local newEta = KE.mission.clampRouteEta(nil, newDist)
    local tripExtra = math.max(0, math.floor(tonumber(cfg.trip_extra_time) or 0))
    local newTripLimit = KE.mission.tripLimitFor(newEta, m.urgent, tripExtra)
    m.distance = newDist
    m.eta = newEta
    m.trip_limit = newTripLimit
    m.transport_finished_at = nil
    m.fare_base = math.floor((tonumber(m.fare_base) or 0) * 1.1 + 0.5)
    m.legs = nil
    m.leg_index = nil
    KE.mission.send(pid, string.format("retarget|%.1f|%.1f|%.1f|%s|%d|%d",
        m.dropoff.x or 0, m.dropoff.y or 0, m.dropoff.z or 0,
        tostring(m.destination or ""), math.floor(m.fare_base), math.floor(newTripLimit)))
    return true
end

function KE.mission.pickMultiStop(m, mapKey)
    if type(m) ~= "table" or not m.pickup or not m.dropoff then return nil end
    local straight = KE.mission.distance(m.pickup, m.dropoff)
    local maxPath = math.min(15000, math.max(straight * 2.2, straight + 1500))
    local best = nil
    local bestDetour = nil
    local fallbackLabel = T("Точка на карте", "Map point")
    for _, route in pairs(state.mission_routes or {}) do
        if (route.map_key or "") == mapKey and route.id ~= m.route_id then
            local points = {
                { pt = route.pickup, label = (route.pickup_label ~= "" and route.pickup_label) or fallbackLabel },
                { pt = route.dropoff, label = (route.destination ~= "" and route.destination) or fallbackLabel },
            }
            for _, entry in ipairs(points) do
                local pt = entry.pt
                if pt then
                    local d1 = KE.mission.distance(m.pickup, pt)
                    local d2 = KE.mission.distance(pt, m.dropoff)
                    local path = d1 + d2
                    if d1 >= 300 and d1 <= 4000 and d2 > 1
                        and path <= maxPath and path <= 15000 then
                        local detour = path - straight
                        if not bestDetour or detour < bestDetour then
                            bestDetour = detour
                            best = {
                                x = pt.x, y = pt.y, z = pt.z, label = entry.label, path = path,
                            }
                        end
                    end
                end
            end
        end
    end
    return best
end

function KE.mission.applyMultiStop(m, via, dist, now)
    if type(m) ~= "table" or type(via) ~= "table" then return false end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local totalDist = tonumber(dist) or via.path or 0
    local newEta = KE.mission.clampRouteEta(nil, totalDist)
    local tripExtra = math.max(0, math.floor(tonumber(cfg.trip_extra_time) or 0))
    m.distance = totalDist
    m.eta = newEta
    m.trip_limit = KE.mission.tripLimitFor(newEta, m.urgent, tripExtra)
    m.transport_finished_at = nil
    m.legs = {
        { x = via.x, y = via.y, z = via.z, label = via.label },
        { x = m.dropoff.x, y = m.dropoff.y, z = m.dropoff.z, label = m.destination or "" },
    }
    m.leg_index = 1
    return true
end

function KE.mission.tryAddressChange(pid, m, mapKey)
    local cand = KE.mission.pickAddressChange(m, mapKey)
    if not cand then return false end
    local straight = cand.straight or 0
    return KE.mission.applyAddressChange(pid, m, cand,
        KE.mission.clampRouteDistance(straight * 1.3, straight), os.time())
end

function KE.mission.tryMultiStop(m, mapKey)
    local via = KE.mission.pickMultiStop(m, mapKey)
    if not via then return false end
    local total = KE.mission.clampRouteDistance(via.path * 1.3, via.path)
    return KE.mission.applyMultiStop(m, via, total, os.time())
end

function KE.mission.completeLoading(pid, m, now)
    if type(m) ~= "table" then return end
    now = tonumber(now) or os.time()
    m.stage = "to_dropoff"
    m.load_deadline = nil
    m.transport_finished_at = nil
    m.trip_deadline = now + (tonumber(m.trip_limit) or 0)
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local loadingTimeout = tonumber(m.loading_timeout) or tonumber(cfg.loading_timeout) or 45
    local previousDeadline = KE.mission.activeDeadline(m, now)
    local tripActiveDeadline = m.trip_deadline + loadingTimeout
    if tripActiveDeadline > previousDeadline then
        m.active_deadline = tripActiveDeadline
    else
        m.active_deadline = previousDeadline
    end
    m.arrived_at = nil
    m.door_open_at = nil
    m.pending_route_event = nil
    if (tonumber(m.wait_bonus) or 0) > 0 then KE.mission.sendState(pid, m, now) end
    local tripSec = math.floor(tonumber(m.trip_limit) or 0)
    if type(m.legs) == "table" and m.legs[1] then
        local leg = m.legs[1]
        local label = tostring(leg.label or "")
        if (tonumber(m.leg_index) or 1) < #m.legs then
            if label == "" then
                label = T("Промежуточная остановка", "Intermediate stop")
            else
                label = T("Промежуточная остановка: ", "Intermediate stop: ") .. label
            end
        end
        KE.mission.send(pid, string.format("loaded|%.1f|%.1f|%.1f|%s|%d",
            leg.x or 0, leg.y or 0, leg.z or 0, label, tripSec))
    else
        local targetDrop = m.dropoff or { x = 0, y = 0, z = 0 }
        KE.mission.send(pid, string.format("loaded|%.1f|%.1f|%.1f|%s|%d",
            targetDrop.x or 0, targetDrop.y or 0, targetDrop.z or 0, tostring(m.destination or ""), tripSec))
    end
end

function ke_onMissionRouteQuery(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.missions and state.missions[playerID]
    if type(m) ~= "table" or m.stage ~= "loading" then return end
    local pending = m.pending_route_event
    if type(pending) ~= "table" then return end
    local parts = KE.mission.split(data)
    local qid = tostring(parts[1] or "")
    if qid == "" or qid ~= tostring(pending.qid or "") then return end
    local now = os.time()
    if pending.expires_at and now > (tonumber(pending.expires_at) or 0) then return end
    local d1 = finiteNum(parts[2], 0, 1e9)
    local d2 = finiteNum(parts[3], 0, 1e9)
    local planned = tostring(parts[4] or "")
    local kind = tostring(pending.kind or "")
    local valid = d1 ~= nil and d2 ~= nil and (planned == "0" or planned == "1")
    local dist = nil
    if valid then
        if kind == "retarget" then
            local drop = pending.candidate and pending.candidate.dropoff
            if not drop then
                valid = false
            else
                local straight = KE.mission.distance(m.pickup, drop)
                if d1 <= 0 or d1 < straight * 0.85 or d1 > 15000 then
                    valid = false
                else
                    dist = KE.mission.clampRouteDistance(d1, straight)
                end
            end
        elseif kind == "multi" then
            local via = pending.via
            if not via or d1 <= 0 or d2 <= 0 then
                valid = false
            else
                local straight1 = KE.mission.distance(m.pickup, via)
                local straight2 = KE.mission.distance(via, m.dropoff)
                local total = d1 + d2
                if d1 < straight1 * 0.85 or d2 < straight2 * 0.85 or total > 15000 then
                    valid = false
                else
                    dist = KE.mission.clampRouteDistance(total, straight1 + straight2)
                end
            end
        else
            valid = false
        end
    end
    m.pending_route_event = nil
    if not valid then
        KE.mission.completeLoading(playerID, m, now)
        return
    end
    if kind == "retarget" then
        KE.mission.applyAddressChange(playerID, m, pending.candidate, dist, now)
    else
        KE.mission.applyMultiStop(m, pending.via, dist, now)
    end
    KE.mission.completeLoading(playerID, m, now)
end

function ke_onMissionDoor(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.missions[playerID]
    if not m then return end
    local action = tostring(data or ""):lower()
    if action == "close" and m.pending_route_event then return end
    if KE.mission.checkExpired(playerID, m) then return end
    local inStage = m.stage == "loading" or m.stage == "unloading"
    if action == "open" then
        if inStage then
            if not m.door_open_at then m.door_open_at = os.time() end
            KE.mission.send(playerID, "prompt|wait_loading")
        end
        return
    end
    if action ~= "close" then return end
    if not inStage then return end
    if not m.door_open_at then
        KE.mission.send(playerID, "prompt|wait_loading")
        return
    end
    local target = nil
    if m.stage == "loading" then target = m.pickup
    elseif m.stage == "unloading" then target = KE.mission.currentDropPoint(m) end
    if target and not KE.mission.playerNear(playerID, target, 25) then
        KE.mission.send(playerID, "prompt|wait_loading")
        return
    end
    if not KE.io.allowAt(playerID, "ke_mission_door_close", 1) then
        KE.mission.send(playerID, "prompt|wait_loading")
        return
    end
    if os.time() - m.door_open_at < (KE.const.MISSION_DOOR_SECONDS or 1) then
        KE.mission.send(playerID, "prompt|wait_loading")
        return
    end
    m.door_open_at = nil
    local now = os.time()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    if m.arrived_at then
        local waitSec = math.max(0, now - (tonumber(m.arrived_at) or now))
        local freeSec = math.max(0, math.floor(tonumber(cfg.waiting_free_seconds) or 10))
        local extra = waitSec - freeSec
        if extra > 0 then
            local cap = tonumber(m.loading_timeout) or tonumber(cfg.loading_timeout) or 45
            local payPerSec = math.max(0, math.floor(tonumber(cfg.waiting_pay_per_sec) or 2))
            local paid = math.min(cap, extra) * payPerSec
            if paid > 0 then
                m.wait_bonus = (tonumber(m.wait_bonus) or 0) + paid
            end
        end
        m.arrived_at = nil
    end
    if m.stage == "loading" then
        local mapKey = KE.mission.currentMapKey()
        if tonumber(cfg.events_enabled) == 1
            and math.random() * 100 < (tonumber(cfg.no_show_chance) or 10) then
            KE.mission.send(playerID, "abandoned|no_show")
            KE.mission.releaseReservation(playerID, m)
            KE.mission.addStatCounter(KE.mission.ensureStatsFor(playerID), "cancel_client", 1)
            state.missions[playerID] = nil
            return
        end
        -- Address change is evaluated first and cancels any multi-stop queue;
        -- multi-stop only applies when no address change fires.
        local addressFired = tonumber(cfg.events_enabled) == 1
            and math.random() * 100 < (tonumber(cfg.address_change_chance) or 15)
        if addressFired then
            local cand = KE.mission.pickAddressChange(m, mapKey)
            if cand then
                local qidNum = (tonumber(m.route_query_seq) or 0) + 1
                m.route_query_seq = qidNum
                local qid = tostring(qidNum)
                m.pending_route_event = {
                    kind = "retarget", qid = qid, candidate = cand,
                    expires_at = now + 2,
                }
                KE.mission.send(playerID, string.format(
                    "route_query|%s|retarget|%.1f|%.1f|%.1f|%.1f|%.1f|%.1f|0.0|0.0|0.0",
                    qid, m.pickup.x, m.pickup.y, m.pickup.z,
                    cand.dropoff.x, cand.dropoff.y, cand.dropoff.z))
                return
            end
        elseif tonumber(cfg.multi_stop_enabled) == 1
            and math.random() * 100 < (tonumber(cfg.multi_stop_chance) or 25) then
            local via = KE.mission.pickMultiStop(m, mapKey)
            if via then
                local qidNum = (tonumber(m.route_query_seq) or 0) + 1
                m.route_query_seq = qidNum
                local qid = tostring(qidNum)
                m.pending_route_event = {
                    kind = "multi", qid = qid, via = via,
                    expires_at = now + 2,
                }
                KE.mission.send(playerID, string.format(
                    "route_query|%s|multi|%.1f|%.1f|%.1f|%.1f|%.1f|%.1f|%.1f|%.1f|%.1f",
                    qid, m.pickup.x, m.pickup.y, m.pickup.z,
                    via.x, via.y, via.z, m.dropoff.x, m.dropoff.y, m.dropoff.z))
                return
            end
        end
        KE.mission.completeLoading(playerID, m, now)
    elseif m.stage == "unloading" then
        if (tonumber(m.wait_bonus) or 0) > 0 then KE.mission.sendState(playerID, m, now) end
        if type(m.legs) == "table" and (tonumber(m.leg_index) or 1) < #m.legs then
            -- Intermediate multi-stop leg: the original trip timer/limit keeps
            -- running and is intentionally not recalculated or restarted.
            m.leg_index = (tonumber(m.leg_index) or 1) + 1
            m.stage = "to_dropoff"
            m.load_deadline = nil
            m.arrived_at = nil
            m.door_open_at = nil
            local leg = m.legs[m.leg_index]
            KE.mission.send(playerID, string.format("leg|%.1f|%.1f|%.1f|%s",
                leg.x or 0, leg.y or 0, leg.z or 0, tostring(leg.label or "")))
        else
            KE.mission.finish(playerID, "completed", false)
        end
    end
end

function ke_onMissionDamage(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.missions[playerID]
    if not m then return end
    local stage = m.stage
    if stage ~= "loading" and stage ~= "to_dropoff" and stage ~= "unloading" then
        return
    end
    local parts = KE.mission.split(data)
    local tag2 = tostring(parts[2] or ""):lower()
    local tag3 = tostring(parts[3] or ""):lower()
    local harsh = tag2 == "harsh"
    local final = tag2 == "final" or tag3 == "final"
    if harsh and m.format == "delivery" then return end
    local raw = finiteNum(parts[1], 0, 1e9)
    if not raw or raw <= 0 then return end
    local amount = math.min(30, raw)
    local applyDamage = amount >= 1
    if not harsh and not applyDamage then return end
    -- An expired deadline owns the outcome: a late damage packet must not
    -- turn a timeout into passenger_left. Check before the damage rate-limit
    -- gate so a throttled packet cannot hide the timeout and an expired
    -- packet does not consume the throttle window.
    local now = os.time()
    if KE.mission.checkExpired(playerID, m, now) then return end
    if not final then
        local rateKey = harsh and "ke_mission_damage_harsh" or "ke_mission_damage"
        if not KE.io.allowAt(playerID, rateKey, 1) then return end
    end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local penalize = applyDamage and amount > 3
    if applyDamage then
        local before = tonumber(m.damage_pct) or 0
        local after = math.min(100, before + amount)
        local applied = after - before
        m.damage_pct = after
        if applied > 0 then
            KE.mission.setDamagePenalty(m, after)
        end
    end
    if harsh then
        local harshCooldown = tonumber(cfg.harsh_cooldown) or 2
        if not m.last_harsh_at or now - m.last_harsh_at >= harshCooldown then
            m.last_harsh_at = now
            penalize = true
            KE.mission.addPenalty(m, "harsh")
        end
    end
    if penalize then
        m.stars = math.max(1, math.floor((tonumber(m.stars) or 5) - 1))
    end
    KE.mission.sendState(playerID, m)
    local damageLimit = tonumber(cfg.taxi_damage_limit) or 50
    if m.format == "taxi" and m.damage_pct > damageLimit then
        KE.mission.send(playerID, "abandoned|passenger_left")
        KE.mission.finish(playerID, "passenger_left", true)
        return
    end
end

function ke_onMissionAbandon(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.missions[playerID]
    if not m then
        KE.mission.send(playerID, "abandoned|idle")
        return
    end
    if m.stage == "browsing" then
        KE.mission.releaseReservation(playerID, m)
        state.missions[playerID] = nil
        KE.mission.send(playerID, "abandoned|abandoned")
        return
    end
    KE.mission.addStatCounter(KE.mission.ensureStatsFor(playerID), "cancel_driver", 1)
    KE.mission.send(playerID, "abandoned|abandoned")
    KE.mission.finish(playerID, "abandoned", true)
end

function ke_onMissionProfileRequest(playerID, data)
    if not moduleFlags.missions then return end
    local profileKey = KE.mission.statsKey(playerID, false)
    local st = state.mission_stats[profileKey]
    if type(st) == "table" then
        local profileName = KE.uid.playerName(playerID)
        if profileName ~= "" then st.name = profileName end
    end
    if type(st) ~= "table" or ((tonumber(st.total) or 0) <= 0 and #(st.recent or {}) == 0) then
        local legacy = KE.mission.legacyRecordFor(playerID, profileKey)
        if legacy then st = legacy end
    end
    local total = st and tonumber(st.total) or 0
    local score = st and tonumber(st.score) or 0
    local starsSum = st and tonumber(st.stars_sum) or 0
    local best = st and tonumber(st.best_streak) or 0
    local failures = st and tonumber(st.failures) or 0
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local window = math.max(1, math.floor(tonumber(cfg.rating_window) or 100))
    local recent = KE.mission.ratingRecent(st, window)
    local avg = 0
    if #recent > 0 then
        local sum = 0
        for i = 1, #recent do sum = sum + (tonumber(recent[i].stars) or 0) end
        avg = math.floor((sum / #recent) * 10 + 0.5) / 10
    else
        -- Old stats without rated `recent`: fall back to rated stars_sum only.
        local fallback = KE.mission.ratedStarsFallback(st)
        if fallback then avg = math.floor(fallback * 10 + 0.5) / 10 end
    end
    local history = {}
    for i = #recent, 1, -1 do
        if #history >= 10 then break end
        local e = recent[i]
        history[#history + 1] = string.format("%s,%d,%d,%d",
            KE.mission.sanitizeReason(e.reason),
            math.max(0, math.min(5, math.floor(tonumber(e.stars) or 0))),
            math.max(0, math.min(5000, math.floor(tonumber(e.score) or 0))),
            math.max(0, math.floor(tonumber(e.ts) or 0)))
    end
    local active = state.missions[playerID]
    local tariff = (active and active.tariff) or (st and st.tariff) or "econom"
    local rateStats = KE.mission.rateStatsFor(playerID, profileKey)
    local acceptance, cancellation, priority = KE.mission.playerRates(profileKey, rateStats)
    KE.mission.send(playerID, string.format("profile|%d|%d|%.1f|%d|%d|%s|%d|%s|%d|%d|%d",
        total, score, avg, best, failures, tostring(tariff), window, table.concat(history, ";"),
        acceptance, cancellation, priority))
end

-- ================= BUS MISSIONS (Автобус) =================
KE.bus = {}

function KE.bus.ensureState()
    state.bus_missions = state.bus_missions or {}
    state.bus_routes = state.bus_routes or {}
    state.bus_route_sigs = state.bus_route_sigs or {}
    state.bus_line_next = state.bus_line_next or {}
    state.bus_route_seq = tonumber(state.bus_route_seq) or 0
    state.bus_route_version_seq = tonumber(state.bus_route_version_seq) or 0
    state.bus_offer_seq = tonumber(state.bus_offer_seq) or 0
    state.bus_trip_seq = tonumber(state.bus_trip_seq) or 0
    state.bus_search_seq = tonumber(state.bus_search_seq) or 0
    state.bus_pending_acks = state.bus_pending_acks or {}
end

function KE.bus.nextRouteVersion()
    KE.bus.ensureState()
    local nextVersion = (tonumber(state.bus_route_version_seq) or 0) + 1
    state.bus_route_version_seq = nextVersion
    return nextVersion
end

function KE.bus.isBusy(pid)
    local m = state.bus_missions and state.bus_missions[pid]
    if type(m) ~= "table" then return false end
    return m.stage == "browsing" or m.stage == "active"
end

function KE.bus.onDisconnect(pid)
    if state.bus_missions then state.bus_missions[pid] = nil end
end

function KE.bus.cleanText(raw, limit)
    local s = tostring(raw or ""):gsub("[|,;\r\n]", " ")
    s = s:gsub("^%s+", ""):gsub("%s+$", "")
    if s == "" then return "" end
    return KE.mission.trimUtf8(s, limit or 60)
end

function KE.bus.cleanMapKey(raw)
    return tostring(raw or ""):gsub("[|\r\n]", "_")
end

function KE.bus.splitComma(raw)
    local out = {}
    for token in (tostring(raw or "") .. ","):gmatch("([^,]*),") do
        out[#out + 1] = token
    end
    return out
end

function KE.bus.splitSemi(raw)
    local out = {}
    for token in (tostring(raw or "") .. ";"):gmatch("([^;]*);") do
        if token ~= "" then out[#out + 1] = token end
    end
    return out
end

function KE.bus.sendError(pid, code, detail)
    KE.mission.send(pid, "bus_error|" .. tostring(code or "error") .. "|" .. KE.bus.cleanText(detail or "", 60))
end

function KE.bus.mapKey()
    return KE.bus.cleanMapKey(KE.mission.currentMapKey())
end

function KE.bus.routeMapAllowed(route, m)
    if type(route) ~= "table" then return false end
    local mapKey = KE.bus.mapKey()
    if tostring(route.map_key or "") ~= mapKey then return false end
    if type(m) == "table" and m.map_key ~= nil and tostring(m.map_key) ~= ""
        and tostring(m.map_key) ~= mapKey then
        return false
    end
    return true
end

function KE.bus.maxDistM(cfg)
    cfg = cfg or KE.mission.config or KE.mission.defaultConfig()
    local km = tonumber(cfg.bus_route_max_km) or 50
    local m = math.floor(km * 1000 + 0.5)
    if m < 1000 then m = 1000 elseif m > 100000 then m = 100000 end
    return m
end

function KE.bus.stopsBounds(cfg)
    cfg = cfg or KE.mission.config or KE.mission.defaultConfig()
    local lo = math.floor(tonumber(cfg.bus_stops_min) or 3)
    local hi = math.floor(tonumber(cfg.bus_stops_max) or 6)
    if lo < 2 then lo = 2 elseif lo > 6 then lo = 6 end
    if hi < 2 then hi = 2 elseif hi > 6 then hi = 6 end
    if hi < lo then hi = lo end
    return lo, hi
end

function KE.bus.sendRequest(pid, cfg, m)
    local lo, hi = KE.bus.stopsBounds(cfg)
    local sid = type(m) == "table" and KE.bus.cleanText(m.search_id or "", 32) or ""
    KE.mission.send(pid, string.format("bus_request|%d|%d|%d|%s",
        lo, hi, KE.bus.maxDistM(cfg), sid))
end

function KE.bus.capacityCap(model)
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local cfgCap = math.max(1, math.min(80, math.floor(tonumber(cfg.bus_capacity_max) or 60)))
    local mdl = tostring(model or ""):lower()
    local cap = 20
    if mdl:find("citybus", 1, true) then
        cap = 6
    else
        local cls = KE.mission.vehicleClassOf(model)
        if cls == "pickup_van" then
            cap = 9
        elseif cls == "bus" then
            cap = 60
        else
            cap = 20
        end
    end
    if cap > cfgCap then cap = cfgCap end
    if cap < 1 then cap = 1 end
    return cap
end

function KE.bus.clampCapacity(model, raw)
    local cap = KE.bus.capacityCap(model)
    local n = tonumber(raw)
    if n and n == n and n == math.huge then n = nil end
    if n and n == -math.huge then n = nil end
    local c = 20
    if n and n > 0 then c = math.floor(n) end
    if c < 1 then c = 1 elseif c > cap then c = cap end
    return c
end

function KE.bus.stopKey(st)
    return string.format("%d,%d,%d",
        math.floor((tonumber(st and st.x) or 0) + 0.5),
        math.floor((tonumber(st and st.y) or 0) + 0.5),
        math.floor((tonumber(st and st.z) or 0) + 0.5))
end

function KE.bus.stopSeqKey(stops, uniqueRing)
    local n = #(stops or {})
    if uniqueRing and n > 1 then n = n - 1 end
    local parts = {}
    for i = 1, n do parts[i] = KE.bus.stopKey(stops[i]) end
    return table.concat(parts, ",")
end

function KE.bus.matchExistingDir(existing, kind, dirA)
    if type(existing) ~= "table" or type(existing.directions) ~= "table" then return nil end
    local stops = (dirA and dirA.stops) or {}
    if #stops < 2 then return nil end
    local reqStart = KE.bus.stopKey(stops[1])
    local reqEnd = KE.bus.stopKey(stops[#stops])
    local reqSeq = nil
    if kind == "ring" then reqSeq = KE.bus.stopSeqKey(stops, true) end
    for di = 1, 2 do
        local d = existing.directions[di]
        if type(d) == "table" and type(d.stops) == "table" and #d.stops >= 2 then
            local es = KE.bus.stopKey(d.stops[1])
            if kind == "ring" then
                if es == reqStart and KE.bus.stopSeqKey(d.stops, true) == reqSeq then
                    return di - 1
                end
            else
                local ee = KE.bus.stopKey(d.stops[#d.stops])
                if es == reqStart and ee == reqEnd then return di - 1 end
            end
        end
    end
    return nil
end

function KE.bus.sigIds(sig)
    local v = state.bus_route_sigs and state.bus_route_sigs[sig]
    if type(v) == "table" then return v end
    if v ~= nil then return { v } end
    return {}
end

function KE.bus.addSigId(sig, id)
    local v = state.bus_route_sigs[sig]
    if v == nil then
        state.bus_route_sigs[sig] = id
    elseif type(v) == "table" then
        for _, x in ipairs(v) do
            if x == id then return end
        end
        v[#v + 1] = id
    elseif v ~= id then
        state.bus_route_sigs[sig] = { v, id }
    end
end

function KE.bus.removeSigId(sig, id)
    local v = state.bus_route_sigs[sig]
    if type(v) == "table" then
        local out = {}
        for _, x in ipairs(v) do
            if x ~= id then out[#out + 1] = x end
        end
        if #out == 0 then state.bus_route_sigs[sig] = nil
        elseif #out == 1 then state.bus_route_sigs[sig] = out[1]
        else state.bus_route_sigs[sig] = out end
    elseif v == id then
        state.bus_route_sigs[sig] = nil
    end
end

function KE.bus.nextLineNo(mapKey)
    KE.bus.ensureState()
    local nextNo = math.floor(tonumber(state.bus_line_next[mapKey]) or 1)
    if nextNo < 1 then nextNo = 1 end
    if nextNo > 999 then return nil end
    state.bus_line_next[mapKey] = nextNo + 1
    return nextNo
end

function KE.bus.encodeStops(stops)
    local out = {}
    for i = 1, #(stops or {}) do
        local s = stops[i]
        local leg = (i == 1) and 0 or (tonumber(s.leg_m) or 0)
        out[#out + 1] = string.format("%.1f,%.1f,%.1f,%s,%.1f,%s",
            tonumber(s.x) or 0, tonumber(s.y) or 0, tonumber(s.z) or 0,
            tostring(s.flags or "m"), leg, KE.bus.cleanText(s.label or "", 60))
    end
    return table.concat(out, ";")
end

function KE.bus.decodeStoredStops(raw)
    local stops = {}
    for _, rec in ipairs(KE.bus.splitSemi(raw)) do
        local p = KE.bus.splitComma(rec)
        if #p < 6 then return nil end
        local x = finiteNum(p[1], -1e6, 1e6)
        local y = finiteNum(p[2], -1e6, 1e6)
        local z = finiteNum(p[3], -1e6, 1e6)
        local flags = tostring(p[4] or ""):lower()
        local leg = finiteNum(p[5], 0, 100000)
        if not (x and y and z and leg) then return nil end
        if flags == "" or not flags:match("^[smf]+$") then return nil end
        local labelRaw = p[6]
        if #p > 6 then labelRaw = table.concat(p, ",", 6) end
        stops[#stops + 1] = {
            x = x, y = y, z = z, flags = flags, leg_m = leg,
            label = KE.bus.cleanText(labelRaw, 60),
        }
    end
    if #stops == 0 then return nil end
    stops[1].leg_m = 0
    return stops
end

function KE.bus.persistRoutes()
    KE.bus.ensureState()
    local rows = {}
    local maps = {}
    for mapKey in pairs(state.bus_line_next or {}) do maps[#maps + 1] = mapKey end
    table.sort(maps)
    for _, mapKey in ipairs(maps) do
        rows[#rows + 1] = string.format("m|%s|%d", KE.bus.cleanMapKey(mapKey),
            math.floor(tonumber(state.bus_line_next[mapKey]) or 1))
    end
    rows[#rows + 1] = string.format("s|%d", math.floor(tonumber(state.bus_route_seq) or 0))
    local ids = {}
    for id in pairs(state.bus_routes or {}) do ids[#ids + 1] = id end
    table.sort(ids)
    for _, id in ipairs(ids) do
        local r = state.bus_routes[id]
        if type(r) == "table" and r.directions and r.directions[1] and r.directions[2] then
            local a, b = r.directions[1], r.directions[2]
            rows[#rows + 1] = table.concat({
                "r", tostring(math.floor(r.id or 0)), KE.bus.cleanMapKey(r.map_key),
                tostring(math.floor(tonumber(r.line_no) or 1)), tostring(r.kind),
                tostring(r.signature or ""), tostring(math.floor(tonumber(r.approx) or 0)),
                tostring(math.floor(tonumber(r.created_at) or 0)),
                tostring(math.floor(tonumber(r.uses) or 1)),
                tostring(a.dir or ""), string.format("%.1f", tonumber(a.distance) or 0),
                tostring(math.floor(tonumber(a.eta) or 10)), KE.bus.encodeStops(a.stops),
                tostring(b.dir or ""), string.format("%.1f", tonumber(b.distance) or 0),
                tostring(math.floor(tonumber(b.eta) or 10)), KE.bus.encodeStops(b.stops),
            }, "|")
        end
    end
    local content = table.concat(rows, "\n") .. (#rows > 0 and "\n" or "")
    local ok = KE.mission.writeFileAtomic(KE.files.BUS_ROUTES_FILE, content)
    return ok == true
end

function KE.bus.loadRoutes()
    KE.bus.ensureState()
    local oldVersionSeq = tonumber(state.bus_route_version_seq) or 0
    local f = io.open(KE.files.BUS_ROUTES_FILE, "r")
    if not f then return false end
    local content = f:read("*a")
    f:close()
    if type(content) ~= "string" then return false end
    local routes, sigs, lineNext = {}, {}, {}
    local changedRoutes = {}
    local fileLineNext = {}
    local maxByMap = {}
    local highWater, maxId = 0, 0
    local sawS = false
    for line in content:gmatch("[^\n]+") do
        line = line:gsub("\r$", "")
        local p = KE.mission.split(line)
        if p[1] == "m" then
            local mapKey = KE.bus.cleanMapKey(p[2] or "")
            local nextNo = finiteNum(p[3], 1, 100000)
            if nextNo then
                local v = math.floor(nextNo)
                lineNext[mapKey] = v
                fileLineNext[mapKey] = v
            end
        elseif p[1] == "s" then
            local seq = finiteNum(p[2], 0, 1e12)
            if seq then
                sawS = true
                if seq > highWater then highWater = math.floor(seq) end
            end
        elseif p[1] == "r" then
            local id = finiteNum(p[2], 1, 1e9)
            local mapKey = KE.bus.cleanMapKey(p[3] or "")
            local lineNo = finiteNum(p[4], 1, 999)
            local kind = tostring(p[5] or "")
            local signature = tostring(p[6] or "")
            local approx = finiteNum(p[7], 0, 1)
            local createdAt = finiteNum(p[8], 0, 1e12)
            local uses = finiteNum(p[9], 1, 1e9)
            local routeId = id and math.floor(id) or nil
            if routeId and lineNo and signature ~= "" and approx and createdAt and uses
                and not routes[routeId] and (kind == "linear" or kind == "ring") then
                local approxN = math.floor(approx)
                local dirA, dirB = nil, nil
                dirA = KE.bus.parseDirection(p[10], p[11], p[12], p[13],
                    kind, 2, 6, 100000, approxN, true, true)
                if dirA then
                    dirB = KE.bus.parseDirection(p[14], p[15], p[16], p[17],
                        kind, 2, 6, 100000, approxN, true, true)
                end
                if dirA and dirB and KE.bus.directionsMatch(dirA, dirB, kind) then
                    local route = {
                        id = routeId, map_key = mapKey, line_no = math.floor(lineNo),
                        kind = kind, signature = signature, approx = approxN,
                        created_at = math.floor(createdAt), uses = math.floor(uses),
                        version = 1,
                        directions = { dirA, dirB },
                    }
                    local prev = state.bus_routes and state.bus_routes[route.id]
                    local prevSame = false
                    if type(prev) == "table" then
                        local prevDirs = prev.directions or {}
                        prevSame = KE.bus.sameDirection(prevDirs[1], route.directions[1])
                            and KE.bus.sameDirection(prevDirs[2], route.directions[2])
                            and (tonumber(prev.approx) or 0) == (tonumber(route.approx) or 0)
                            and tostring(prev.kind or "") == tostring(route.kind or "")
                            and tostring(prev.line_no or "") == tostring(route.line_no or "")
                            and tostring(prev.signature or "") == tostring(route.signature or "")
                            and tostring(prev.map_key or "") == tostring(route.map_key or "")
                    end
                    if type(prev) == "table" and not prevSame then
                        local dA, dB = route.directions[1], route.directions[2]
                        local minA = math.max(30, math.ceil((tonumber(dA.distance) or 0) / 40))
                        local minB = math.max(30, math.ceil((tonumber(dB.distance) or 0) / 40))
                        if dA.eta < minA or dB.eta < minB then
                            route = nil
                        end
                    end
                    if route then
                        if type(prev) == "table" and prevSame then
                            route.version = tonumber(prev.version) or 1
                            if route.version > (tonumber(state.bus_route_version_seq) or 0) then
                                state.bus_route_version_seq = route.version
                            end
                        else
                            route.version = KE.bus.nextRouteVersion()
                            if type(prev) == "table" then
                                changedRoutes[#changedRoutes + 1] = route.id
                            end
                        end
                        routes[route.id] = route
                        local v = sigs[signature]
                        if v == nil then
                            sigs[signature] = route.id
                        elseif type(v) == "table" then
                            local dup = false
                            for _, x in ipairs(v) do
                                if x == route.id then dup = true; break end
                            end
                            if not dup then v[#v + 1] = route.id end
                        elseif v ~= route.id then
                            sigs[signature] = { v, route.id }
                        end
                        if route.id > maxId then maxId = route.id end
                        local prevNo = maxByMap[mapKey] or 0
                        if route.line_no > prevNo then maxByMap[mapKey] = route.line_no end
                    end
                end
            end
        end
    end
    for mapKey, maxNo in pairs(maxByMap) do
        local cur = tonumber(lineNext[mapKey]) or 1
        if cur <= maxNo then lineNext[mapKey] = maxNo + 1 end
    end
    for mapKey, curNo in pairs(state.bus_line_next or {}) do
        local cur = tonumber(curNo) or 0
        local loaded = tonumber(lineNext[mapKey]) or 0
        if cur > loaded then lineNext[mapKey] = cur end
    end
    local nextSeq = math.max(highWater, maxId)
    local curSeq = tonumber(state.bus_route_seq) or 0
    if curSeq > nextSeq then nextSeq = curSeq end
    local countersChanged = not sawS
    if not countersChanged then
        for mapKey, val in pairs(lineNext) do
            if fileLineNext[mapKey] ~= val then
                countersChanged = true
                break
            end
        end
    end
    if not countersChanged and nextSeq ~= highWater then countersChanged = true end
    local oldRoutes, oldSigs = state.bus_routes, state.bus_route_sigs
    local oldLineNext, oldSeq = state.bus_line_next, state.bus_route_seq
    state.bus_routes = routes
    state.bus_route_sigs = sigs
    state.bus_line_next = lineNext
    state.bus_route_seq = nextSeq
    if countersChanged then
        if not KE.bus.persistRoutes() then
            state.bus_routes = oldRoutes
            state.bus_route_sigs = oldSigs
            state.bus_line_next = oldLineNext
            state.bus_route_seq = oldSeq
            state.bus_route_version_seq = oldVersionSeq
            return false
        end
    end
    if KE.bus.refreshRouteMissions then
        for i = 1, #changedRoutes do
            local loadedRoute = state.bus_routes and state.bus_routes[changedRoutes[i]]
            if type(loadedRoute) == "table" then
                KE.bus.refreshRouteMissions(loadedRoute)
            end
        end
    end
    if KE.bus.pruneMissions then KE.bus.pruneMissions() end
    return true
end

function KE.bus.pruneMissions()
    if not moduleFlags.missions then return end
    local routes = state.bus_routes or {}
    local pids = {}
    for pid in pairs(state.bus_missions or {}) do pids[#pids + 1] = pid end
    table.sort(pids)
    for _, pid in ipairs(pids) do
        local m = state.bus_missions and state.bus_missions[pid]
        if type(m) == "table" and m.stage ~= "active" then
            if m.stage == "browsing" then
                local offers = m.offers or {}
                local kept = {}
                local changed = false
                for i = 1, #offers do
                    local offer = offers[i]
                    local lineId = offer and offer.line_id
                    if lineId ~= nil and type(routes[lineId]) == "table" then
                        kept[#kept + 1] = offer
                    else
                        changed = true
                    end
                end
                if changed then
                    m.offers = kept
                    KE.bus.sendOffers(pid, m)
                    if #kept == 0 then
                        state.bus_missions[pid] = nil
                        KE.mission.send(pid, "bus_idle|"
                            .. tostring(math.floor(tonumber(m.shift_trips) or 0)) .. "|"
                            .. tostring(math.floor(tonumber(m.shift_total) or 0)))
                    end
                end
            end
            if m.continuation then
                local contLine = m.continuation.line_id
                if contLine == nil or type(routes[contLine]) ~= "table" then
                    m.continuation = nil
                    KE.mission.send(pid, "bus_continuation|none")
                end
            end
        end
    end
end

KE.bus.pruneDeletedRoutes = KE.bus.pruneMissions

KE.bus.writeAckFile = function(content)
    return KE.mission.writeFileAtomic(KE.files.BUS_ROUTES_ACK_FILE, content) == true
end

function KE.bus.ackReadLines()
    local lines = {}
    local f = io.open(KE.files.BUS_ROUTES_ACK_FILE, "r")
    if f then
        for line in f:lines() do
            local clean = line:gsub("\r$", "")
            if clean ~= "" then lines[#lines + 1] = clean end
        end
        f:close()
    end
    return lines
end

function KE.bus.writeAckBatch(entries)
    local lines = KE.bus.ackReadLines()
    for i = 1, #(entries or {}) do lines[#lines + 1] = tostring(entries[i]) end
    while #lines > 20 do table.remove(lines, 1) end
    local content = table.concat(lines, "\n")
    if #lines > 0 then content = content .. "\n" end
    return KE.bus.writeAckFile(content) == true
end

function KE.bus.flushAcks()
    local pending = state.bus_pending_acks
    if type(pending) ~= "table" or #pending == 0 then return true end
    for _ = 1, 3 do
        if KE.bus.writeAckBatch(pending) then
            state.bus_pending_acks = {}
            return true
        end
    end
    return false
end

function KE.bus.writeAck(req, status, removed)
    local id = tostring(req or "")
    if #id < 1 or #id > 32 or not id:match("^[%w_%-]+$") then return false end
    local st = tostring(status or "")
    if st ~= "ok" and st ~= "missing" and st ~= "error" then st = "error" end
    local n = math.floor(tonumber(removed) or 0)
    if n < 0 then n = 0 end
    KE.bus.ensureState()
    state.bus_pending_acks = state.bus_pending_acks or {}
    local entry = id .. "|" .. st .. "|" .. tostring(n)
    local batch = {}
    for i = 1, #state.bus_pending_acks do batch[#batch + 1] = state.bus_pending_acks[i] end
    batch[#batch + 1] = entry
    for _ = 1, 3 do
        if KE.bus.writeAckBatch(batch) then
            state.bus_pending_acks = {}
            return true
        end
    end
    state.bus_pending_acks[#state.bus_pending_acks + 1] = entry
    return false
end

function KE.bus.deleteRoute(routeId, req)
    KE.bus.ensureState()
    local hasReq = req ~= nil
    local id = tonumber(routeId)
    if not id or id ~= math.floor(id) or id < 1 or id > 1e9 then
        if hasReq then KE.bus.writeAck(req, "missing", 0) end
        return false
    end
    id = math.floor(id)
    local route = state.bus_routes[id]
    if type(route) ~= "table" then
        if hasReq then KE.bus.writeAck(req, "missing", 0) end
        return false
    end
    local sig = route.signature
    state.bus_routes[id] = nil
    if sig and sig ~= "" then KE.bus.removeSigId(sig, id) end
    if not KE.bus.persistRoutes() then
        state.bus_routes[id] = route
        if sig and sig ~= "" then KE.bus.addSigId(sig, id) end
        if hasReq then KE.bus.writeAck(req, "error", 0) end
        return false
    end
    KE.bus.pruneMissions()
    if hasReq then KE.bus.writeAck(req, "ok", 1) end
    return true
end

function KE.bus.clearRoutes(snapshotMaxId, req)
    KE.bus.ensureState()
    local hasReq = req ~= nil
    local snap = nil
    if snapshotMaxId ~= nil then
        local n = tonumber(snapshotMaxId)
        if not n or n ~= math.floor(n) or n < 1 or n > 1e9 then
            if hasReq then KE.bus.writeAck(req, "error", 0) end
            return false
        end
        snap = math.floor(n)
    end
    local oldRoutes, oldSigs = state.bus_routes, state.bus_route_sigs
    local keptRoutes, keptIds = {}, {}
    local removed = 0
    if snap == nil then
        for _, r in pairs(oldRoutes) do
            if type(r) == "table" then removed = removed + 1 end
        end
        state.bus_routes = {}
        state.bus_route_sigs = {}
    else
        for id, r in pairs(oldRoutes) do
            if type(r) == "table" then
                local rid = tonumber(r.id) or tonumber(id) or 0
                if rid > snap then
                    keptRoutes[id] = r
                    keptIds[#keptIds + 1] = id
                else
                    removed = removed + 1
                end
            end
        end
        table.sort(keptIds)
        state.bus_routes = keptRoutes
        state.bus_route_sigs = {}
        for _, id in ipairs(keptIds) do
            local r = keptRoutes[id]
            if type(r) == "table" and r.signature and r.signature ~= "" then
                KE.bus.addSigId(r.signature, r.id)
            end
        end
    end
    if not KE.bus.persistRoutes() then
        state.bus_routes = oldRoutes
        state.bus_route_sigs = oldSigs
        if hasReq then KE.bus.writeAck(req, "error", 0) end
        return false
    end
    KE.bus.pruneMissions()
    if hasReq then KE.bus.writeAck(req, "ok", removed) end
    return true
end

function KE.bus.signature(route)
    local mapKey = KE.bus.cleanMapKey(route.map_key)
    local canonical = nil
    if route.kind == "ring" then
        local stopsA = route.directions[1].stops
        local n = #stopsA - 1
        if n < 1 then n = #stopsA end
        local keys, rev = {}, {}
        for i = 1, n do keys[i] = KE.bus.stopKey(stopsA[i]) end
        for i = 1, n do rev[i] = keys[n + 1 - i] end
        for shift = 0, n - 1 do
            local parts = {}
            for j = 1, n do parts[j] = keys[((shift + j - 1) % n) + 1] end
            local s = table.concat(parts, ",")
            if not canonical or s < canonical then canonical = s end
        end
        for shift = 0, n - 1 do
            local parts = {}
            for j = 1, n do parts[j] = rev[((shift + j - 1) % n) + 1] end
            local s = table.concat(parts, ",")
            if not canonical or s < canonical then canonical = s end
        end
    else
        local a = KE.bus.stopSeqKey(route.directions[1].stops, false)
        local b = KE.bus.stopSeqKey(route.directions[2].stops, false)
        canonical = a < b and a or b
    end
    return mapKey .. "#" .. route.kind .. "#" .. tostring(canonical or "")
end

function KE.bus.sameDirection(a, b)
    if type(a) ~= "table" or type(b) ~= "table" then return false end
    if tostring(a.dir or "") ~= tostring(b.dir or "") then return false end
    if math.abs((tonumber(a.distance) or 0) - (tonumber(b.distance) or 0)) > 1e-9 then return false end
    if math.floor((tonumber(a.eta) or 0) + 0.5) ~= math.floor((tonumber(b.eta) or 0) + 0.5) then return false end
    local sa, sb = a.stops, b.stops
    if type(sa) ~= "table" or type(sb) ~= "table" or #sa ~= #sb then return false end
    for i = 1, #sa do
        local x, y = sa[i], sb[i]
        if type(x) ~= "table" or type(y) ~= "table" then return false end
        if math.abs((tonumber(x.x) or 0) - (tonumber(y.x) or 0)) > 1e-6
            or math.abs((tonumber(x.y) or 0) - (tonumber(y.y) or 0)) > 1e-6
            or math.abs((tonumber(x.z) or 0) - (tonumber(y.z) or 0)) > 1e-6
            or tostring(x.flags or "") ~= tostring(y.flags or "")
            or math.abs((tonumber(x.leg_m) or 0) - (tonumber(y.leg_m) or 0)) > 1e-6
            or tostring(x.label or "") ~= tostring(y.label or "") then
            return false
        end
    end
    return true
end

function KE.bus.refreshRouteMissions(route)
    if type(route) ~= "table" or route.id == nil then return end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local pids = {}
    for pid in pairs(state.bus_missions or {}) do pids[#pids + 1] = pid end
    table.sort(pids)
    for _, pid in ipairs(pids) do
        local m = state.bus_missions[pid]
        if type(m) == "table" then
            if m.stage == "browsing" then
                local oldOffers = m.offers or {}
                local newOffers = {}
                local changed = false
                for i = 1, #oldOffers do
                    local o = oldOffers[i]
                    if type(o) == "table" and o.line_id == route.id then
                        changed = true
                        local dir = (tonumber(o.dir) or 0) == 1 and 1 or 0
                        local d = route.directions and route.directions[dir + 1]
                        if d and KE.bus.directionAllowed(d, route.kind, cfg) then
                            local fresh = KE.bus.makeOffer(pid, m, route, dir)
                            if fresh then newOffers[#newOffers + 1] = fresh end
                        end
                    else
                        newOffers[#newOffers + 1] = o
                    end
                end
                if changed then
                    m.offers = newOffers
                    KE.bus.sendOffers(pid, m)
                    if #newOffers == 0 then
                        state.bus_missions[pid] = nil
                        KE.mission.send(pid, "bus_idle|"
                            .. tostring(math.floor(tonumber(m.shift_trips) or 0)) .. "|"
                            .. tostring(math.floor(tonumber(m.shift_total) or 0)))
                    end
                end
            elseif m.stage == "result" then
                local c = m.continuation
                if type(c) == "table" and c.line_id == route.id then
                    m.continuation = nil
                    KE.mission.send(pid, "bus_continuation|none")
                end
            end
        end
    end
end

function KE.bus.addRoute(route)
    KE.bus.ensureState()
    local sig = route.signature
    local ids = KE.bus.sigIds(sig)
    for _, existingId in ipairs(ids) do
        local existing = state.bus_routes[existingId]
        if existing then
            local matchedDir = KE.bus.matchExistingDir(existing, route.kind, route.directions[1])
            if matchedDir ~= nil then
                local cfg = KE.mission.config or KE.mission.defaultConfig()
                local exDirs = existing.directions or {}
                if (tonumber(existing.approx) or 0) == 0 and (tonumber(route.approx) or 0) == 1
                    and KE.bus.directionAllowed(exDirs[1], existing.kind, cfg)
                    and KE.bus.directionAllowed(exDirs[2], existing.kind, cfg) then
                    existing.uses = (tonumber(existing.uses) or 1) + 1
                    return existing, false, matchedDir
                end
                local oldDirs = existing.directions
                local old1 = oldDirs and oldDirs[1]
                local old2 = oldDirs and oldDirs[2]
                local oldApprox = existing.approx
                local new1, new2
                if matchedDir == 0 then
                    new1, new2 = route.directions[1], route.directions[2]
                else
                    new1, new2 = route.directions[2], route.directions[1]
                end
                local changed = not KE.bus.sameDirection(old1, new1)
                    or not KE.bus.sameDirection(old2, new2)
                    or (tonumber(oldApprox) or 0) ~= (tonumber(route.approx) or 0)
                if changed then
                    local oldUses = existing.uses
                    existing.directions = { new1, new2 }
                    existing.approx = route.approx
                    existing.uses = (tonumber(oldUses) or 1) + 1
                    if not KE.bus.persistRoutes() then
                        existing.directions = oldDirs
                        existing.approx = oldApprox
                        existing.uses = oldUses
                        return nil, "persist"
                    end
                    existing.version = KE.bus.nextRouteVersion()
                    KE.bus.refreshRouteMissions(existing)
                    return existing, false, matchedDir
                end
                existing.uses = (tonumber(existing.uses) or 1) + 1
                return existing, false, matchedDir
            end
        end
    end
    local mapCount = 0
    for _, r in pairs(state.bus_routes or {}) do
        if type(r) == "table" and (r.map_key or "") == (route.map_key or "") then mapCount = mapCount + 1 end
    end
    if mapCount >= 300 then return nil, "route_limit" end
    local prevLine = state.bus_line_next[route.map_key]
    local lineNo = KE.bus.nextLineNo(route.map_key)
    if not lineNo then return nil, "line_numbers_exhausted" end
    local prevSeq = tonumber(state.bus_route_seq) or 0
    state.bus_route_seq = prevSeq + 1
    local id = state.bus_route_seq
    local stored = {
        id = id, map_key = route.map_key, line_no = lineNo, kind = route.kind,
        signature = sig, approx = route.approx, created_at = os.time(),
        uses = 1, version = KE.bus.nextRouteVersion(), directions = route.directions,
    }
    state.bus_routes[id] = stored
    KE.bus.addSigId(sig, id)
    if not KE.bus.persistRoutes() then
        state.bus_routes[id] = nil
        KE.bus.removeSigId(sig, id)
        state.bus_route_seq = prevSeq
        if prevLine == nil then state.bus_line_next[route.map_key] = nil
        else state.bus_line_next[route.map_key] = prevLine end
        return nil, "persist"
    end
    return stored, true, 0
end

function KE.bus.parseDirection(dirRaw, distRaw, etaRaw, stopsRaw, kind, minStops, maxStops, maxDist, approx, legacyEta, absoluteEta)
    local function round1(v)
        return tonumber(string.format("%.1f", v))
    end
    local dirName = KE.bus.cleanText(dirRaw, 80)
    local dist = finiteNum(distRaw, 0, 1e9)
    if not dist then return nil, "distance_limit" end
    dist = round1(dist)
    if dist < 100 or dist > maxDist then return nil, "distance_limit" end
    local eta = finiteNum(etaRaw, 0, 1e9)
    if not eta then return nil, "eta" end
    local recs = KE.bus.splitSemi(stopsRaw)
    if #recs < 2 then return nil, "stops_count" end
    if kind == "ring" then
        local unique = #recs - 1
        if unique < 3 or unique > maxStops or #recs > maxStops + 1 then
            return nil, "stops_count"
        end
    else
        if #recs < minStops or #recs > maxStops then return nil, "stops_count" end
    end
    local stops = {}
    local sumLegs = 0
    for i = 1, #recs do
        local p = KE.bus.splitComma(recs[i])
        if #p < 6 then return nil, "stop_fields" end
        local x = finiteNum(p[1], -1e6, 1e6)
        local y = finiteNum(p[2], -1e6, 1e6)
        local z = finiteNum(p[3], -1e6, 1e6)
        local flags = tostring(p[4] or ""):lower()
        local leg = finiteNum(p[5], -1e6, 1e6)
        if not (x and y and z and leg) then return nil, "stop_values" end
        x, y, z = round1(x), round1(y), round1(z)
        if i == 1 then
            if math.abs(leg) > 0.01 then return nil, "legs" end
            leg = 0
        else
            leg = round1(leg)
            if leg <= 0 or leg > maxDist then return nil, "legs" end
        end
        local expected = "m"
        if i == 1 then expected = "s" elseif i == #recs then expected = "f" end
        if flags ~= expected then return nil, "stop_flags" end
        local labelRaw = p[6]
        if #p > 6 then labelRaw = table.concat(p, ",", 6) end
        stops[i] = {
            x = x, y = y, z = z, flags = flags, leg_m = leg,
            label = KE.bus.cleanText(labelRaw, 60),
        }
        sumLegs = sumLegs + leg
    end
    if sumLegs <= 0 then return nil, "legs" end
    if math.abs(math.floor(dist * 10 + 0.5) - math.floor(sumLegs * 10 + 0.5)) > 10 then
        return nil, "distance_sum"
    end
    local etaLo, etaHi
    if absoluteEta then
        etaLo, etaHi = 10, 14400
    else
        etaLo = legacyEta and 10 or math.max(30, math.ceil(dist / 40))
        etaHi = math.min(14400, math.ceil(dist / 3) + 30)
    end
    if eta < etaLo or eta > etaHi then return nil, "eta_range" end
    local uniqueCount = #stops
    if kind == "ring" then
        uniqueCount = #stops - 1
        local first, last = stops[1], stops[#stops]
        if math.abs(first.x - last.x) > 2 or math.abs(first.y - last.y) > 2
            or math.abs(first.z - last.z) > 2 then
            return nil, "ring_closed"
        end
    end
    for i = 2, #stops do
        local leg = stops[i].leg_m
        if leg <= 0 then return nil, "legs" end
        local straight = KE.mission.distance(stops[i - 1], stops[i])
        if straight <= 0 then return nil, "leg_geometry" end
        local minLeg = straight * 0.9 - 5
        local maxLeg = math.max(straight * 4.0, straight + 500)
        if leg < minLeg or leg > maxLeg then return nil, "leg_geometry" end
        if approx == 1 then
            if math.abs(leg - straight * 1.3) > math.max(20, straight * 0.35) then
                return nil, "approx_mismatch"
            end
        end
    end
    for i = 1, uniqueCount do
        for j = i + 1, uniqueCount do
            if KE.mission.distance2D(stops[i], stops[j]) < 60 then
                return nil, "dup_stops"
            end
        end
    end
    return {
        dir = dirName,
        distance = dist,
        eta = math.floor(eta + 0.5),
        stops = stops,
    }
end

function KE.bus.directionsMatch(dirA, dirB, kind)
    if type(dirA) ~= "table" or type(dirB) ~= "table" then return false end
    local aStops = dirA.stops
    local bStops = dirB.stops
    if type(aStops) ~= "table" or type(bStops) ~= "table" then return false end
    local nA, nB = #aStops, #bStops
    if nA ~= nB or nA < 2 then return false end
    local function closeEnough(a, b)
        if type(a) ~= "table" or type(b) ~= "table" then return false end
        return math.abs((tonumber(a.x) or 0) - (tonumber(b.x) or 0)) <= 2
            and math.abs((tonumber(a.y) or 0) - (tonumber(b.y) or 0)) <= 2
            and math.abs((tonumber(a.z) or 0) - (tonumber(b.z) or 0)) <= 2
    end
    if kind == "ring" then
        if not closeEnough(aStops[1], bStops[1]) then return false end
        if not closeEnough(aStops[1], aStops[nA]) then return false end
        if not closeEnough(bStops[1], bStops[nB]) then return false end
        local unique = nA - 1
        for i = 1, unique do
            local bIndex = (i == 1) and 1 or (nB - i + 1)
            if not closeEnough(aStops[i], bStops[bIndex]) then return false end
        end
        return true
    elseif kind == "linear" then
        for i = 1, nA do
            if not closeEnough(aStops[i], bStops[nB + 1 - i]) then return false end
        end
        return true
    end
    return false
end

function KE.bus.parseRoutePayload(parts, cfg)
    local kind = tostring(parts[1] or ""):lower()
    if kind ~= "linear" and kind ~= "ring" then return nil, "kind" end
    local approx = nil
    if tostring(parts[2] or "") == "0" then approx = 0
    elseif tostring(parts[2] or "") == "1" then approx = 1 end
    if not approx then return nil, "approx" end
    local _, maxStops = KE.bus.stopsBounds(cfg)
    local maxDist = KE.bus.maxDistM(cfg)
    local dirA, errA = KE.bus.parseDirection(parts[3], parts[4], parts[5], parts[6],
        kind, 2, maxStops, maxDist, approx)
    if not dirA then return nil, "dirA_" .. tostring(errA) end
    local dirB, errB = KE.bus.parseDirection(parts[7], parts[8], parts[9], parts[10],
        kind, 2, maxStops, maxDist, approx)
    if not dirB then return nil, "dirB_" .. tostring(errB) end
    if not KE.bus.directionsMatch(dirA, dirB, kind) then return nil, "directions" end
    return { kind = kind, approx = approx, directions = { dirA, dirB } }
end

function KE.bus.estimateFare(distance, stopsTotal, capacity, pid)
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local base = tonumber(cfg.bus_base) or 250
    local perKm = tonumber(cfg.bus_per_km) or 11
    local perStop = tonumber(cfg.bus_per_stop) or 3
    local perPax = tonumber(cfg.bus_per_pax) or 4
    local cap = math.max(1, math.floor(tonumber(capacity) or 20))
    local stops = math.max(0, math.floor(tonumber(stopsTotal) or 0))
    local pax = math.min(cap, 4 * stops)
    local total = base + perKm * ((tonumber(distance) or 0) / 1000) + perStop * stops + perPax * pax
    return math.floor(total + 0.5)
end

function KE.bus.directionAllowed(d, kind, cfg)
    if type(d) ~= "table" or type(d.stops) ~= "table" then return false end
    cfg = cfg or KE.mission.config or KE.mission.defaultConfig()
    local _, maxStops = KE.bus.stopsBounds(cfg)
    local maxDist = KE.bus.maxDistM(cfg)
    local dist = tonumber(d.distance)
    if not dist or dist < 100 or dist > maxDist then return false end
    local stops = d.stops
    local n = #stops
    if kind == "ring" then
        local unique = n - 1
        if unique < 3 or unique > maxStops or n > maxStops + 1 then return false end
    elseif kind == "linear" then
        if n < 2 or n > maxStops then return false end
    else
        return false
    end
    local sumLegs = 0
    for i = 1, n do
        local s = stops[i]
        if type(s) ~= "table" then return false end
        local leg = tonumber(s.leg_m)
        if not leg or leg ~= leg or leg == math.huge or leg == -math.huge then return false end
        if i == 1 then
            if math.abs(leg) > 0.01 then return false end
        else
            if leg <= 0 or leg > maxDist then return false end
            sumLegs = sumLegs + leg
        end
    end
    if math.abs(math.floor(dist * 10 + 0.5) - math.floor(sumLegs * 10 + 0.5)) > 10 then
        return false
    end
    return true
end

function KE.bus.fillOffer(pid, m, offer, route, dir)
    if not KE.bus.routeMapAllowed(route, m) then return false end
    local d = route.directions and route.directions[dir + 1]
    if not d then return false end
    local first = d.stops[1] or {}
    local last = d.stops[#d.stops] or {}
    local via = ""
    if #d.stops >= 3 then via = KE.bus.cleanText(d.stops[2].label, 60) end
    local terminal = KE.bus.cleanText(last.label, 60)
    if terminal == "" then terminal = KE.bus.cleanText(first.label, 60) end
    if terminal == "" then terminal = T("Конечная", "Terminal") end
    offer.line_id = route.id
    offer.line_no = route.line_no
    offer.kind = route.kind
    offer.dir = dir
    offer.direction = KE.bus.cleanText(d.dir, 80)
    offer.terminal = terminal
    offer.stops_total = #d.stops
    offer.distance = tonumber(d.distance) or 0
    offer.eta = math.floor(tonumber(d.eta) or 0)
    offer.fare = KE.bus.estimateFare(d.distance, #d.stops, m.capacity, pid)
    offer.approx = (tonumber(route.approx) == 1) and 1 or 0
    offer.sx = tonumber(first.x) or 0
    offer.sy = tonumber(first.y) or 0
    offer.sz = tonumber(first.z) or 0
    offer.first_label = KE.bus.cleanText(first.label, 60)
    offer.via_label = via
    offer.route_version = tonumber(route.version) or 1
    return true
end

function KE.bus.makeOffer(pid, m, route, dir)
    if not KE.bus.routeMapAllowed(route, m) then return nil end
    local d = route.directions and route.directions[dir + 1]
    if not d then return nil end
    if not KE.bus.directionAllowed(d, route.kind) then return nil end
    KE.bus.ensureState()
    state.bus_offer_seq = (tonumber(state.bus_offer_seq) or 0) + 1
    local offer = { offer_id = "o" .. tostring(state.bus_offer_seq) }
    if not KE.bus.fillOffer(pid, m, offer, route, dir) then return nil end
    return offer
end

function KE.bus.offerFields(o)
    return table.concat({
        tostring(o.offer_id), tostring(o.line_id), tostring(o.line_no),
        tostring(o.kind), tostring(o.dir), tostring(o.direction or ""),
        tostring(o.terminal or ""), tostring(math.floor(tonumber(o.stops_total) or 0)),
        string.format("%.0f", tonumber(o.distance) or 0),
        string.format("%d", math.floor(tonumber(o.eta) or 0)),
        string.format("%d", math.floor(tonumber(o.fare) or 0)),
        tostring(o.approx or 0),
        string.format("%.1f", tonumber(o.sx) or 0),
        string.format("%.1f", tonumber(o.sy) or 0),
        string.format("%.1f", tonumber(o.sz) or 0),
        tostring(o.first_label or ""),
        tostring(o.via_label or ""),
    }, ",")
end

function KE.bus.sendOffers(pid, m)
    local list = {}
    for i = 1, #((m and m.offers) or {}) do
        list[#list + 1] = KE.bus.offerFields(m.offers[i])
    end
    KE.mission.send(pid, "bus_offers|" .. table.concat(list, ";"))
end

function KE.bus.sendStart(pid, m)
    KE.mission.send(pid, table.concat({
        "bus_start", tostring(m.trip_id), tostring(m.line_id), tostring(m.line_no),
        tostring(m.kind), tostring(m.dir), tostring(m.direction or ""),
        tostring(m.terminal or ""), tostring(math.floor(tonumber(m.stops_total) or 0)),
        string.format("%.0f", tonumber(m.distance) or 0),
        string.format("%d", math.floor(tonumber(m.eta) or 0)),
        string.format("%d", math.floor(tonumber(m.fare_base) or 0)),
        tostring(m.approx or 0), KE.bus.encodeStops(m.stops),
    }, "|"))
end

function KE.bus.penaltiesString(m)
    local parts = {}
    for _, tok in ipairs(m.penalties or {}) do parts[#parts + 1] = tostring(tok) end
    local missed = math.floor(tonumber(m.missed_stops) or 0)
    if missed > 0 then parts[#parts + 1] = "missed_stop:" .. tostring(missed) end
    return table.concat(parts, ";")
end

function KE.bus.distEnd(m)
    local stops = m.stops or {}
    local idx = math.floor(tonumber(m.stop_index) or 1)
    local start = (m.phase == "service") and (idx + 1) or idx
    local total = 0
    for i = start, #stops do total = total + (tonumber(stops[i].leg_m) or 0) end
    return math.floor(total + 0.5)
end

function KE.bus.legLimitFor(m, stopIndex, cfg)
    if type(m) ~= "table" then return 1 end
    local idx = math.floor(tonumber(stopIndex) or 1)
    if type(m.leg_limits) == "table" then
        local saved = tonumber(m.leg_limits[idx])
        if saved then return math.max(1, math.floor(saved)) end
    end
    -- Legacy sessions without a fixed per-leg table fall back to the
    -- proportional estimate from the current mission eta/config.
    cfg = cfg or KE.mission.config or KE.mission.defaultConfig()
    local stops = type(m.stops) == "table" and m.stops or {}
    local stop = stops[idx]
    local leg = stop and (tonumber(stop.leg_m) or 0) or 0
    local total = 0
    for i = 1, #stops do total = total + (tonumber(stops[i] and stops[i].leg_m) or 0) end
    if total <= 0 then total = tonumber(m.distance) or 0 end
    local eta = tonumber(m.eta) or 0
    local extra = math.max(0, math.floor(tonumber(cfg.trip_extra_time) or 0))
    if total <= 0 then
        return math.max(1, math.ceil(eta + extra))
    end
    return math.max(1, math.ceil((eta + extra) * leg / total))
end

function KE.bus.timerInfo(m, now)
    if m.phase == "service" then
        local left = m.service_until and math.max(0, math.ceil(m.service_until - now)) or 0
        return "dwell", left,
            math.max(1, math.ceil(tonumber(m.service_span) or 1))
    end
    local idx = math.floor(tonumber(m.stop_index) or 1)
    if idx == 1 then
        if m.wait_soft_deadline and now < m.wait_soft_deadline then
            return "wait", math.max(0, math.ceil(m.wait_soft_deadline - now)),
                math.max(1, math.floor(tonumber(m.wait_limit) or 30))
        end
        if m.wait_deadline and now < m.wait_deadline then
            local graceSpan = math.max(0, math.floor((m.wait_deadline - (m.wait_soft_deadline or m.wait_deadline)) + 0.5))
            return "grace", math.max(0, math.ceil(m.wait_deadline - now)), math.max(1, graceSpan)
        end
        return "wait", 0, math.max(1, math.floor(tonumber(m.wait_limit) or 30))
    end
    local limit = math.max(1, math.floor(tonumber(m.stop_limit) or 0))
    if limit <= 0 then limit = KE.bus.legLimitFor(m, idx) end
    local left = m.stop_deadline and math.max(0, math.ceil(m.stop_deadline - now)) or limit
    return "trip", left, limit
end

function KE.bus.computeScore(m, now, mutateStars, pid)
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local stars = math.max(0, math.min(5, math.floor(tonumber(m.stars) or 5)))
    local distance = math.max(0, tonumber(m.distance) or 0)
    local stopsDone = math.max(0, math.floor(tonumber(m.stops_done) or 0))
    local stopsTotal = math.max(0, math.floor(tonumber(m.stops_total) or 0))
    local passengers = math.max(0, math.floor(tonumber(m.passengers_delivered) or 0))
    local lateSec = math.max(0, tonumber(m.stop_late_sec) or 0)
    local earlySec = math.max(0, tonumber(m.stop_early_sec) or 0)
    local legLimitTotal = math.max(0, tonumber(m.leg_limit_total) or 0)
    local denominator = math.max(1, legLimitTotal)
    local penalty = 0
    if lateSec > 0 then
        local steps = math.max(1, math.ceil(lateSec / math.max(1, legLimitTotal * 0.25)))
        penalty = 0.1 * steps
        stars = math.max(1, stars - 1 - (lateSec > legLimitTotal * 0.25 and 1 or 0))
    end
    local earlyBonus = 0
    if earlySec > 0 then
        earlyBonus = math.min(0.15, (earlySec / denominator) * 0.3)
    end
    local timeFactor = 1 + earlyBonus - penalty
    if timeFactor < 0.5 then timeFactor = 0.5 elseif timeFactor > 1.15 then timeFactor = 1.15 end
    local base = (tonumber(cfg.bus_base) or 250)
        + ((tonumber(cfg.bus_per_km) or 11) * (distance / 1000))
        + ((tonumber(cfg.bus_per_stop) or 3) * stopsDone)
        + ((tonumber(cfg.bus_per_pax) or 4) * passengers)
    local fullBonus = 1.1
    if stopsTotal <= 0 or stopsDone < stopsTotal or (tonumber(m.missed_stops) or 0) > 0 then
        fullBonus = 1
    end
    local cap = math.max(1, math.floor(tonumber(m.capacity) or 20))
    local occ = 0
    if distance > 0 then occ = (tonumber(m.load_distance) or 0) / (distance * cap) end
    if occ < 0 then occ = 0 elseif occ > 1 then occ = 1 end
    local occFactor = 1 + occ * ((tonumber(cfg.bus_occupancy_bonus) or 10) / 100)
    local ratingFactor = 1
    local ratingMax = math.max(0, tonumber(cfg.rating_bonus_max) or 0)
    if ratingMax > 0 and pid ~= nil then
        local avg = KE.mission.avgStarsFor(pid)
        if avg > 0 then ratingFactor = 1 + (avg / 5) * (ratingMax / 100) end
    end
    local scale = tonumber(cfg.tariff_scale) or 1
    local lateFee = math.max(0, math.min(100, tonumber(m.late_fee) or 0))
    local lateFactor = 1 - lateFee / 100
    local starMult = KE.const.MISSION_STAR_MULT[stars] or 0
    local total = base * fullBonus * timeFactor * occFactor * ratingFactor * scale * lateFactor * starMult
    local score = math.floor(total + 0.5)
    if score < 0 then score = 0 elseif score > 5000 then score = 5000 end
    if mutateStars then m.stars = stars end
    return score, stars
end

function KE.bus.sendState(pid, m, now)
    if type(m) ~= "table" or m.stage ~= "active" then return end
    now = tonumber(now) or os.time()
    local seqOut = math.floor(tonumber(m.seq) or 0)
    m.seq = seqOut + 1
    local previewScore, previewStars = KE.bus.computeScore(m, now, false, pid)
    m.score = previewScore
    local timerKind, timerSec, timerLimit = KE.bus.timerInfo(m, now)
    local states = type(m.stop_states) == "table" and table.concat(m.stop_states) or ""
    m.last_state_at = now
    KE.mission.send(pid, table.concat({
        "bus_state", tostring(m.trip_id), tostring(seqOut), tostring(m.phase or "to_stop"),
        tostring(math.floor(tonumber(m.stop_index) or 1)),
        tostring(math.floor(tonumber(m.stops_total) or 0)), states,
        tostring(math.floor(tonumber(m.onboard) or 0)),
        tostring(math.floor(tonumber(m.capacity) or 0)),
        tostring(KE.bus.distEnd(m)),
        tostring(timerKind), tostring(math.floor(timerSec)), tostring(math.floor(timerLimit)),
        tostring(math.floor(previewStars or 0)), tostring(math.floor(previewScore or 0)),
        KE.bus.penaltiesString(m),
        tostring(math.floor(tonumber(m.missed_stops) or 0)), tostring(m.doors or "closed"),
        tostring(math.floor(tonumber(m.shift_trips) or 0)),
        tostring(math.floor(tonumber(m.shift_total) or 0)),
        tostring(math.floor(tonumber(m.last_damage_seq) or 0)),
        tostring(m.service_started and 1 or 0),
    }, "|"))
end

function KE.bus.buildPlan(m, capacity)
    local n = #(m.stops or {})
    local alight, board = {}, {}
    local onboard = 0
    for i = 1, n do
        local al
        if i == 1 then al = 0
        elseif i == n then al = onboard
        else al = math.random(0, onboard) end
        local afterAl = onboard - al
        local bd = 0
        if i < n then
            local cap35 = math.max(1, math.floor(capacity * 0.35))
            bd = math.random(1, cap35)
            if i == 1 then
                local minBoard = math.min(capacity, math.random(3, 8))
                if bd < minBoard then bd = minBoard end
            end
            local room = capacity - afterAl
            if room < 0 then room = 0 end
            if bd > room then bd = room end
        end
        alight[i] = al
        board[i] = bd
        onboard = afterAl + bd
    end
    return { alight = alight, board = board }
end

function KE.bus.serviceTimeTotal(m)
    if type(m) ~= "table" then return 0 end
    local total = math.floor(tonumber(m.stops_total) or #(m.stops or {}))
    if total < 1 then return 0 end
    if type(m.plan) ~= "table" then
        m.plan = KE.bus.buildPlan(m, math.max(1, math.floor(tonumber(m.capacity) or 20)))
    end
    local plan = m.plan
    local pa = type(plan.alight) == "table" and plan.alight or {}
    local pb = type(plan.board) == "table" and plan.board or {}
    local capacity = math.max(1, math.floor(tonumber(m.capacity) or 20))
    local onboard = 0
    local sum = 0
    for i = 1, total do
        local alight, board
        if i >= total then
            alight, board = onboard, 0
        else
            alight = math.min(math.floor(tonumber(pa[i]) or 0), onboard)
            board = math.floor(tonumber(pb[i]) or 0)
        end
        alight = math.max(0, math.min(onboard, alight))
        board = math.max(0, board)
        local span = 2 + 0.4 * (alight + board)
        if span < 4 then span = 4 elseif span > 20 then span = 20 end
        sum = sum + math.ceil(span)
        onboard = math.max(0, math.min(capacity, onboard - alight + board))
    end
    return sum
end

function KE.bus.beginTrip(pid, m, route, dir, now, approachDist)
    now = tonumber(now) or os.time()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    if not KE.bus.routeMapAllowed(route, m) then return false, "map_changed" end
    local d = route.directions and route.directions[dir + 1]
    if not d or type(d.stops) ~= "table" or #d.stops < 2 then return false, "direction" end
    if not KE.bus.directionAllowed(d, route.kind, cfg) then return false, "limit" end
    local firstStop = d.stops[1]
    local direct = KE.mission.minDistanceToPlayer(pid, firstStop)
    if not direct then
        local pos = KE.mission.playerPos(pid) or m.origin
        direct = pos and KE.mission.distance(pos, firstStop) or 0
    end
    if direct > 5000 then return false, "start_far" end
    KE.bus.ensureState()
    state.bus_trip_seq = (tonumber(state.bus_trip_seq) or 0) + 1
    local stops = {}
    for i = 1, #d.stops do
        local s = d.stops[i]
        stops[i] = { x = s.x, y = s.y, z = s.z, flags = s.flags, leg_m = s.leg_m, label = s.label }
    end
    m.trip_id = "t" .. tostring(state.bus_trip_seq)
    m.stage = "active"
    m.line_id = route.id
    m.line_no = route.line_no
    m.kind = route.kind
    m.route_version = tonumber(route.version) or 1
    m.dir = dir
    m.direction = KE.bus.cleanText(d.dir, 80)
    local last = stops[#stops] or {}
    local first = stops[1] or {}
    m.terminal = KE.bus.cleanText(last.label, 60)
    if m.terminal == "" then m.terminal = KE.bus.cleanText(first.label, 60) end
    if m.terminal == "" then m.terminal = T("Конечная", "Terminal") end
    m.stops = stops
    m.stops_total = #stops
    m.distance = tonumber(d.distance) or 0
    m.eta = math.floor(tonumber(d.eta) or 0)
    m.approx = (tonumber(route.approx) == 1) and 1 or 0
    m.fare_base = KE.bus.estimateFare(m.distance, m.stops_total, m.capacity, pid)
    m.seq = 0
    m.phase = "to_stop"
    m.stop_index = 1
    m.stars = 5
    m.score = 0
    m.penalties = {}
    m.damage_pct = 0
    m.missed_stops = 0
    m.stops_done = 0
    m.passengers_delivered = 0
    m.service_started = false
    m.late_fee = 0
    m.load_distance = 0
    m.onboard = 0
    m.doors = "closed"
    m.service_until = nil
    m.service_span = nil
    m.current_alight = nil
    m.current_board = nil
    m.last_harsh_at = nil
    m.last_state_at = nil
    m.last_damage_seq = nil
    m.result = nil
    m.continuation = nil
    m.offers = {}
    m.accepted_at = now
    m.plan = KE.bus.buildPlan(m, math.max(1, math.floor(tonumber(m.capacity) or 20)))
    m.stop_states = {}
    for i = 1, m.stops_total do m.stop_states[i] = (i == 1) and "a" or "f" end
    local tripExtra = math.max(0, math.floor(tonumber(cfg.trip_extra_time) or 0))
    local arrivalLimit = math.max(60, m.eta + math.ceil(m.stops_total * 5) + tripExtra)
    local approach = finiteNum(approachDist, 0, 1e9)
    if approach then
        approach = math.min(15000, math.max(0, approach))
        if approach > direct then direct = approach end
    end
    local waitLimit = math.max(KE.const.MISSION_WAIT_MIN or 30,
        math.ceil(direct / (KE.const.MISSION_WAIT_SPEED or 12)))
    local grace = math.max(0, math.floor(tonumber(cfg.pickup_grace) or 30))
    if waitLimit > arrivalLimit then waitLimit = arrivalLimit end
    if waitLimit + grace > arrivalLimit then grace = math.max(0, arrivalLimit - waitLimit) end
    m.approach_dist = direct
    m.wait_limit = waitLimit
    m.grace_limit = grace
    m.wait_soft_deadline = now + waitLimit
    m.wait_deadline = now + waitLimit + grace
    m.stop_deadline = nil
    m.stop_limit = nil
    m.stop_arrived_at = nil
    m.stop_early_sec = 0
    m.stop_late_sec = 0
    m.stop_late_count = 0
    m.leg_limits = {}
    m.leg_limit_total = 0
    local legStops = m.stops or {}
    local totalLegDist = 0
    for i = 1, #legStops do
        totalLegDist = totalLegDist + (tonumber(legStops[i] and legStops[i].leg_m) or 0)
    end
    if totalLegDist <= 0 then totalLegDist = tonumber(m.distance) or 0 end
    local legEta = tonumber(m.eta) or 0
    local legExtra = math.max(0, math.floor(tonumber(cfg.trip_extra_time) or 0))
    for i = 2, math.floor(tonumber(m.stops_total) or #legStops) do
        local stop = legStops[i]
        local leg = stop and (tonumber(stop.leg_m) or 0) or 0
        local limit
        if totalLegDist <= 0 then
            limit = math.ceil(legEta + legExtra)
        else
            limit = math.ceil((legEta + legExtra) * leg / totalLegDist)
        end
        if limit < 1 then limit = 1 end
        m.leg_limits[i] = limit
        m.leg_limit_total = m.leg_limit_total + limit
    end
    KE.bus.sendStart(pid, m)
    KE.bus.sendState(pid, m, now)
    return true
end

function KE.bus.sendResult(pid, r)
    KE.mission.send(pid, table.concat({
        "bus_result", tostring(r.trip_id), tostring(r.line_id), tostring(r.line_no),
        tostring(r.kind), tostring(r.dir), tostring(r.direction or ""), tostring(r.terminal or ""),
        tostring(r.reason or ""), tostring(math.floor(tonumber(r.score) or 0)),
        tostring(math.floor(tonumber(r.stars) or 0)), tostring(math.floor(tonumber(r.stops_done) or 0)),
        tostring(math.floor(tonumber(r.stops_total) or 0)), tostring(math.floor(tonumber(r.passengers) or 0)),
        tostring(math.floor(tonumber(r.missed_stops) or 0)), tostring(r.penalties or ""),
        tostring(math.floor(tonumber(r.shift_trips) or 0)),
        tostring(math.floor(tonumber(r.shift_total) or 0)),
    }, "|"))
end

function KE.bus.sendContinuation(pid, m, c, now)
    if not c then
        KE.mission.send(pid, "bus_continuation|none")
        return
    end
    now = tonumber(now) or os.time()
    local left = math.max(0, math.floor((tonumber(c.expires_at) or now) - now))
    KE.mission.send(pid, table.concat({
        "bus_continuation", tostring(c.offer_id), tostring(c.line_id), tostring(c.line_no),
        tostring(c.kind), tostring(c.dir), tostring(c.direction or ""), tostring(c.terminal or ""),
        tostring(math.floor(tonumber(c.stops_total) or 0)),
        string.format("%.0f", tonumber(c.distance) or 0),
        string.format("%d", math.floor(tonumber(c.eta) or 0)),
        string.format("%d", math.floor(tonumber(c.fare) or 0)),
        tostring(c.approx or 0), tostring(left),
        tostring(math.floor(tonumber(m.shift_trips) or 0)),
        tostring(math.floor(tonumber(m.shift_total) or 0)),
        tostring(c.via_label or ""),
    }, "|"))
end

function KE.bus.finish(pid, reason, zero, at)
    KE.bus.ensureState()
    local m = state.bus_missions and state.bus_missions[pid]
    if type(m) ~= "table" or m.stage ~= "active" then return end
    m.stage = "result"
    local now = os.time()
    local completedAt = tonumber(at)
    if not completedAt or completedAt ~= completedAt then completedAt = now end
    if completedAt > now then completedAt = now end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local completed = (reason == "completed") and not zero
    local distance = math.max(0, tonumber(m.distance) or 0)
    local timeSec = math.max(0, math.floor(completedAt - (tonumber(m.accepted_at) or completedAt) + 0.5))
    local score, stars = 0, 0
    if completed then
        local computedScore, computedStars = KE.bus.computeScore(m, completedAt, true, pid)
        score = computedScore or 0
        stars = computedStars or 0
    end
    local penaltyText = KE.bus.penaltiesString(m)
    local shiftTrips = math.floor(tonumber(m.shift_trips) or 0) + 1
    local shiftTotal = math.floor(tonumber(m.shift_total) or 0) + score
    m.shift_trips = shiftTrips
    m.shift_total = shiftTotal
    local key = KE.mission.ensureStatsFor(pid, true)
    local st = KE.mission.ensureStats(key)
    local currentName = KE.uid.playerName(pid)
    if currentName ~= "" then st.name = currentName end
    local ratingWindow = math.max(1, math.floor(tonumber(cfg.rating_window) or 100))
    local totalBefore = tonumber(st.total) or 0
    local starsSumBefore = tonumber(st.stars_sum) or 0
    local ratedStars = math.max(0, math.min(5, math.floor(tonumber(stars) or 0)))
    local failed = (not completed) or zero == true or reason ~= "completed"
    -- Defer legacy recent seeding until a positive completed bus rating so a
    -- failed/zero trip never changes the rating window or average.
    if not failed and ratedStars > 0 then
        KE.mission.seedRecentFromTotals(st, ratingWindow)
    end
    st.total = totalBefore + 1
    st.score = (tonumber(st.score) or 0) + score
    st.stars_sum = starsSumBefore + (ratedStars > 0 and ratedStars or 0)
    if failed then
        st.failures = (tonumber(st.failures) or 0) + 1
        st.streak = 0
    else
        st.streak = (tonumber(st.streak) or 0) + 1
        if st.streak > (tonumber(st.best_streak) or 0) then st.best_streak = st.streak end
    end
    st.tariff = "bus"
    if not failed and ratedStars > 0 then
        st.recent[#st.recent + 1] = {
            reason = "completed", stars = ratedStars,
            score = math.max(0, math.min(5000, math.floor(score))), ts = completedAt,
        }
    end
    while #st.recent > ratingWindow do table.remove(st.recent, 1) end
    KE.mission.persistStats()
    local durableUid = KE.uid.isDurable(key) and key or ""
    local stopsDone = math.floor(tonumber(m.stops_done) or 0)
    local stopsTotal = math.floor(tonumber(m.stops_total) or 0)
    local passengers = math.floor(tonumber(m.passengers_delivered) or 0)
    KE.io.logEvent("mission_complete", string.format(
        '{"pid":%d,"name":"%s","uid":"%s","format":"bus","tariff":"bus","score":%d,"stars":%d,"distance":%.1f,"time":%d,"reason":"%s","penalties":"%s","stops_served":%d,"stops_total":%d,"passengers":%d}',
        tonumber(pid) or 0, jsonEscape(MP.GetPlayerName(pid) or ""), jsonEscape(durableUid),
        score, stars, distance, timeSec, jsonEscape(reason or ""), jsonEscape(penaltyText),
        stopsDone, stopsTotal, passengers))
    local result = {
        trip_id = m.trip_id, line_id = m.line_id, line_no = m.line_no,
        kind = m.kind, dir = m.dir, direction = m.direction or "", terminal = m.terminal or "",
        reason = reason, score = score, stars = stars, stops_done = stopsDone,
        stops_total = stopsTotal, passengers = passengers,
        missed_stops = math.floor(tonumber(m.missed_stops) or 0),
        penalties = penaltyText, shift_trips = shiftTrips, shift_total = shiftTotal,
        completed_at = completedAt, time = timeSec,
    }
    m.result = result
    m.phase = nil
    m.stop_index = nil
    m.stops = nil
    m.plan = nil
    m.stop_states = nil
    m.service_until = nil
    m.service_span = nil
    m.doors = "closed"
    m.wait_deadline = nil
    m.wait_soft_deadline = nil
    m.stop_deadline = nil
    m.stop_limit = nil
    m.stop_arrived_at = nil
    m.current_alight = nil
    m.current_board = nil
    m.offers = {}
    m.continuation = nil
    KE.bus.sendResult(pid, result)
    local shiftMax = math.max(1, math.min(50, math.floor(tonumber(cfg.bus_shift_max_trips) or 10)))
    if reason == "completed" and not zero and shiftTrips < shiftMax then
        local route = state.bus_routes and state.bus_routes[result.line_id]
        local routeMatches = type(route) == "table"
            and KE.bus.routeMapAllowed(route, m)
            and (tonumber(route.version) or 1) == (tonumber(m.route_version) or 1)
            and tostring(route.line_no or "") == tostring(m.line_no or result.line_no or "")
            and tostring(route.kind or "") == tostring(m.kind or result.kind or "")
        local nextDir = 1 - (math.floor(tonumber(result.dir) or 0) == 1 and 1 or 0)
        local d2 = routeMatches and route.directions and route.directions[nextDir + 1]
        if d2 and KE.bus.directionAllowed(d2, route.kind, cfg) then
            state.bus_offer_seq = (tonumber(state.bus_offer_seq) or 0) + 1
            local now2 = os.time()
            local offerTimeout = tonumber(cfg.offer_timeout) or KE.const.MISSION_OFFER_TIMEOUT or 90
            local first = d2.stops[1] or {}
            local last = d2.stops[#d2.stops] or {}
            local terminal = KE.bus.cleanText(last.label, 60)
            if terminal == "" then terminal = KE.bus.cleanText(first.label, 60) end
            if terminal == "" then terminal = T("Конечная", "Terminal") end
            local cont = {
                offer_id = "c" .. tostring(state.bus_offer_seq),
                line_id = result.line_id, line_no = result.line_no, kind = result.kind,
                dir = nextDir, direction = KE.bus.cleanText(d2.dir, 80), terminal = terminal,
                stops_total = #d2.stops, distance = tonumber(d2.distance) or 0,
                eta = math.floor(tonumber(d2.eta) or 0),
                fare = KE.bus.estimateFare(d2.distance, #d2.stops, m.capacity, pid),
                approx = (tonumber(route.approx) == 1) and 1 or 0, expires_at = now2 + offerTimeout,
                route_version = tonumber(route.version) or 1,
                via_label = KE.bus.cleanText((d2.stops and d2.stops[2] and d2.stops[2].label) or "", 60),
            }
            m.continuation = cont
            KE.bus.sendContinuation(pid, m, cont, now2)
        else
            KE.mission.send(pid, "bus_continuation|none")
        end
    else
        KE.mission.send(pid, "bus_continuation|none")
    end
end

function KE.bus.completeService(pid, m, now)
    now = tonumber(now) or os.time()
    local serviceUntil = tonumber(m.service_until)
    local completedAt = now
    if serviceUntil and completedAt > serviceUntil then completedAt = serviceUntil end
    local idx = math.floor(tonumber(m.stop_index) or 1)
    local total = math.floor(tonumber(m.stops_total) or #(m.stops or {}))
    local arrivedAt = tonumber(m.stop_arrived_at)
    if idx >= 2 and m.stop_deadline and arrivedAt then
        if arrivedAt > m.stop_deadline then
            m.stop_late_sec = (tonumber(m.stop_late_sec) or 0) + (arrivedAt - m.stop_deadline)
            m.stop_late_count = (tonumber(m.stop_late_count) or 0) + 1
            KE.mission.addPenalty(m, "late")
        else
            m.stop_early_sec = (tonumber(m.stop_early_sec) or 0)
                + math.max(0, m.stop_deadline - arrivedAt)
        end
    end
    m.stop_arrived_at = nil
    local onboard = math.floor(tonumber(m.onboard) or 0)
    local stop = m.stops and m.stops[idx]
    local leg = stop and (tonumber(stop.leg_m) or 0) or 0
    m.load_distance = (tonumber(m.load_distance) or 0) + leg * onboard
    local alight = m.current_alight
    local board = m.current_board
    if alight == nil then
        if idx >= total then alight = onboard
        else alight = math.min(math.floor(tonumber(m.plan and m.plan.alight[idx]) or 0), onboard) end
    end
    alight = math.max(0, math.min(onboard, math.floor(tonumber(alight) or 0)))
    if board == nil then board = (idx < total) and math.floor(tonumber(m.plan and m.plan.board[idx]) or 0) or 0 end
    board = math.max(0, math.floor(tonumber(board) or 0))
    local capacity = math.max(1, math.floor(tonumber(m.capacity) or 20))
    local newOnboard = onboard - alight + board
    if newOnboard < 0 then newOnboard = 0 elseif newOnboard > capacity then newOnboard = capacity end
    m.onboard = newOnboard
    m.stops_done = math.floor(tonumber(m.stops_done) or 0) + 1
    m.passengers_delivered = math.floor(tonumber(m.passengers_delivered) or 0) + alight
    if m.stop_states and idx <= #m.stop_states then m.stop_states[idx] = "p" end
    m.current_alight = nil
    m.current_board = nil
    m.service_until = nil
    m.service_span = nil
    m.doors = "closed"
    if idx >= total then
        KE.bus.finish(pid, "completed", false, completedAt)
    else
        m.stop_index = idx + 1
        if m.stop_states and m.stop_index <= #m.stop_states then
            m.stop_states[m.stop_index] = "a"
        end
        m.phase = "to_stop"
        m.stop_limit = KE.bus.legLimitFor(m, m.stop_index)
        m.stop_deadline = completedAt + m.stop_limit
        KE.bus.sendState(pid, m, now)
    end
end

function KE.bus.playerAtStop(pid, m, cfg)
    if type(m) ~= "table" then return false end
    local idx = math.floor(tonumber(m.stop_index) or 1)
    local stop = m.stops and m.stops[idx]
    if not stop then return false end
    local pos = KE.mission.playerPos(pid)
    if not pos then return false end
    cfg = cfg or KE.mission.config or KE.mission.defaultConfig()
    local baseR = math.max(8, math.min(25, math.floor(tonumber(cfg.bus_stop_radius) or 15)))
    if KE.mission.distance2D(pos, stop) > baseR + 15 then return false end
    if math.abs((pos.z or 0) - (stop.z or 0)) > 30 then return false end
    return true
end

function KE.bus.arrivePositionOk(playerID, stop, x, y, z, cfg)
    if type(stop) ~= "table" then return false end
    cfg = cfg or KE.mission.config or KE.mission.defaultConfig()
    local baseRadius = math.max(8, math.min(25, math.floor(tonumber(cfg.bus_stop_radius) or 15)))
    local clientPos = { x = x, y = y, z = z }
    if KE.mission.distance2D(clientPos, stop) > baseRadius + 10 then return false end
    if math.abs(z - stop.z) > 30 then return false end
    local srv = KE.mission.playerPos(playerID)
    if not srv then return false end
    if KE.mission.distance2D(srv, stop) > baseRadius + 15 then return false end
    if math.abs(srv.z - stop.z) > 30 then return false end
    if not KE.mission.playerNear(playerID, clientPos, 30) then return false end
    return true
end

function KE.bus.findOffer(m, offerId)
    for i = 1, #((m and m.offers) or {}) do
        if tostring(m.offers[i].offer_id) == tostring(offerId or "") then return m.offers[i], i end
    end
    return nil, nil
end

function KE.bus.tick()
    if KE.bus.flushAcks then KE.bus.flushAcks() end
    if not moduleFlags.missions then return end
    KE.bus.ensureState()
    local toCancel = {}
    if KE.duelState and KE.duelState.active then
        local d1, d2 = KE.duelState.p1, KE.duelState.p2
        local cancelAll = (d1 == nil and d2 == nil)
        for pid, m in pairs(state.bus_missions or {}) do
            if type(m) == "table" and (m.stage == "browsing" or m.stage == "active" or m.stage == "result")
                and (cancelAll or (d1 ~= nil and pid == d1) or (d2 ~= nil and pid == d2)) then
                toCancel[#toCancel + 1] = pid
            end
        end
        for _, pid in ipairs(toCancel) do
            local m = state.bus_missions[pid]
            local tripId = m and (m.trip_id or (m.result and m.result.trip_id)) or ""
            state.bus_missions[pid] = nil
            KE.mission.send(pid, "bus_cancel|duel_active|" .. tostring(tripId))
        end
        toCancel = {}
    end
    local phase = tostring(state.phase or "")
    if phase == "ready" or phase == "countdown" or phase == "racing" then
        for pid, m in pairs(state.bus_missions or {}) do
            if type(m) == "table" and (m.stage == "browsing" or m.stage == "active" or m.stage == "result")
                and state.participants and state.participants[pid] then
                toCancel[#toCancel + 1] = pid
            end
        end
        for _, pid in ipairs(toCancel) do
            local m = state.bus_missions[pid]
            local tripId = m and (m.trip_id or (m.result and m.result.trip_id)) or ""
            state.bus_missions[pid] = nil
            KE.mission.send(pid, "bus_cancel|race_active|" .. tostring(tripId))
        end
    end
    local now = os.time()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local pids = {}
    for pid in pairs(state.bus_missions or {}) do pids[#pids + 1] = pid end
    table.sort(pids)
    for _, pid in ipairs(pids) do
        local m = state.bus_missions[pid]
        if type(m) == "table" then
            if m.stage == "result" then
                if m.continuation and m.continuation.expires_at and now > m.continuation.expires_at then
                    m.continuation = nil
                    KE.mission.send(pid, "bus_continuation|none")
                end
            elseif m.stage == "browsing" then
                local timeout = math.max(30, math.floor(tonumber(cfg.offer_timeout) or 90))
                if now - (tonumber(m.started_at) or now) > timeout then
                    m.offers = {}
                    KE.bus.sendOffers(pid, m)
                    state.bus_missions[pid] = nil
                    KE.bus.sendError(pid, "offer_expired", "")
                end
            elseif m.stage == "active" then
                if m.phase == "to_stop" and (tonumber(m.stop_index) or 1) == 1
                    and m.wait_deadline and now > m.wait_deadline then
                    KE.bus.finish(pid, "wait_timeout", true)
                elseif m.phase == "service" then
                    if not KE.bus.playerAtStop(pid, m, cfg) then
                        m.phase = "to_stop"
                        m.stop_arrived_at = nil
                        m.service_until = nil
                        m.service_span = nil
                        m.doors = "closed"
                        m.current_alight = nil
                        m.current_board = nil
                        KE.bus.sendState(pid, m, now)
                    elseif m.service_until and now >= m.service_until then
                        KE.bus.completeService(pid, m, now)
                    elseif now - (tonumber(m.last_state_at) or now) >= 1 then
                        KE.bus.sendState(pid, m, now)
                    end
                elseif now - (tonumber(m.last_state_at) or now) >= 1 then
                    KE.bus.sendState(pid, m, now)
                end
            end
        end
    end
end

function ke_onBusHello(playerID, data)
    if not moduleFlags.missions then return end
    KE.bus.ensureState()
    local m = state.bus_missions[playerID]
    if type(m) ~= "table" then
        KE.mission.send(playerID, "bus_idle|0|0")
        return
    end
    if m.stage == "browsing" then
        local cfg = KE.mission.config or KE.mission.defaultConfig()
        if #(m.offers or {}) > 0 then
            KE.bus.sendOffers(playerID, m)
        else
            KE.bus.sendRequest(playerID, cfg, m)
        end
    elseif m.stage == "active" then
        KE.bus.sendStart(playerID, m)
        KE.bus.sendState(playerID, m, os.time())
    elseif m.stage == "result" then
        if m.result then
            KE.bus.sendResult(playerID, m.result)
            if m.continuation then KE.bus.sendContinuation(playerID, m, m.continuation, os.time())
            else KE.mission.send(playerID, "bus_continuation|none") end
        else
            KE.mission.send(playerID, "bus_idle|0|0")
        end
    else
        KE.mission.send(playerID, "bus_idle|0|0")
    end
end

function ke_onBusStart(playerID, data)
    if not moduleFlags.missions then return end
    KE.mission.loadConfig()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local players = MP.GetPlayers() or {}
    if not players[playerID] then return end
    if KE.duelState and KE.duelState.active then
        MP.SendChatMessage(playerID, T("Соло-миссии недоступны во время дуэли.", "Solo missions are unavailable during a duel."))
        KE.bus.sendError(playerID, "duel_active", "bus")
        return
    end
    local phase = tostring(state.phase or "")
    if (phase == "ready" or phase == "countdown" or phase == "racing")
        and state.participants and state.participants[playerID] then
        MP.SendChatMessage(playerID, T("Соло-миссии недоступны во время заезда.", "Solo missions are unavailable during a race."))
        KE.bus.sendError(playerID, "race_active", "bus")
        return
    end
    local oldMission = nil
    if state.missions and state.missions[playerID] then
        local existing = state.missions[playerID]
        if existing.stage == "browsing" then
            oldMission = existing
        else
            MP.SendChatMessage(playerID, T("Миссия уже активна.", "A mission is already active."))
            KE.bus.sendError(playerID, "already_active", tostring(existing.format or "mission"))
            return
        end
    end
    KE.bus.ensureState()
    local existingBus = state.bus_missions[playerID]
    if existingBus then
        if existingBus.stage == "browsing" then
            if #(existingBus.offers or {}) > 0 then
                KE.bus.sendOffers(playerID, existingBus)
                return
            end
        elseif existingBus.stage ~= "result" then
            MP.SendChatMessage(playerID, T("Миссия уже активна.", "A mission is already active."))
            KE.bus.sendError(playerID, "already_active", "bus")
            if existingBus.stage == "active" then
                KE.bus.sendStart(playerID, existingBus)
                KE.bus.sendState(playerID, existingBus, os.time())
            end
            return
        end
    end
    local parts = KE.mission.split(data)
    local model = tostring(parts[2] or "")
    local classOk, classCode = KE.mission.checkVehicleClass(playerID, "bus", model)
    if not classOk then
        KE.bus.sendError(playerID, classCode or "wrong_class", "bus")
        return
    end
    local hp = finiteNum(parts[1], 20, 2000)
    if not hp then
        MP.SendChatMessage(playerID, T("Некорректная мощность двигателя для миссии.", "Invalid engine power for the mission."))
        KE.bus.sendError(playerID, "invalid_power", "bus")
        return
    end
    local capacity = KE.bus.clampCapacity(model, parts[3])
    local origin = KE.mission.playerPos(playerID)
    if not origin then origin = KE.mission.playerPositions(playerID)[1] end
    if not origin then
        MP.SendChatMessage(playerID, T("Не удалось определить позицию автомобиля.", "Could not determine the vehicle position."))
        KE.bus.sendError(playerID, "no_position", "bus")
        return
    end
    if oldMission then
        KE.mission.releaseReservation(playerID, oldMission)
        state.missions[playerID] = nil
        KE.mission.send(playerID, "abandoned|idle")
    end
    if existingBus and existingBus.stage == "result" then
        state.bus_missions[playerID] = nil
    end
    local now = os.time()
    state.bus_search_seq = (tonumber(state.bus_search_seq) or 0) + 1
    local searchId = "s" .. tostring(state.bus_search_seq)
    state.bus_missions[playerID] = {
        stage = "browsing",
        search_id = searchId,
        search_protocol_seen = false,
        map_key = KE.bus.mapKey(),
        carModel = model, model = model, capacity = capacity, hp = hp,
        origin = origin, started_at = now, offers = {}, routes_accepted = 0, route_attempts = 0,
        shift_trips = 0, shift_total = 0, tariff = "bus", format = "bus",
    }
    KE.bus.sendRequest(playerID, cfg, state.bus_missions[playerID])
end

function ke_onBusRoute(playerID, data)
    if not moduleFlags.missions then return end
    if state.missions and state.missions[playerID] then return end
    KE.bus.ensureState()
    local m = state.bus_missions[playerID]
    if type(m) ~= "table" or m.stage ~= "browsing" then return end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local raw = tostring(data or "")
    if #raw > 4096 then
        KE.bus.sendError(playerID, "route_invalid", "payload")
        return
    end
    local parts = KE.mission.split(raw)
    local reqSearch = parts[11]
    local hasSearchId = reqSearch ~= nil and tostring(reqSearch) ~= ""
    if hasSearchId then
        if tostring(reqSearch) ~= tostring(m.search_id or "") then
            return
        end
    elseif m.search_protocol_seen then
        return
    end
    if #(m.offers or {}) >= 4 then
        KE.bus.sendError(playerID, "route_limit", "offers")
        return
    end
    if (tonumber(m.route_attempts) or 0) >= 6 then
        KE.bus.sendError(playerID, "route_limit", "attempts")
        return
    end
    local route, err = KE.bus.parseRoutePayload(parts, cfg)
    if not route then
        KE.bus.sendError(playerID, "route_invalid", err or "bad_route")
        return
    end
    m.route_attempts = (tonumber(m.route_attempts) or 0) + 1
    route.map_key = m.map_key or KE.bus.mapKey()
    route.signature = KE.bus.signature(route)
    local stored, createdOrErr, dirIdx = KE.bus.addRoute(route)
    if not stored then
        if createdOrErr == "route_limit" then
            KE.bus.sendError(playerID, "route_limit", "library")
        else
            KE.bus.sendError(playerID, "route_invalid", createdOrErr or "store_failed")
        end
        return
    end
    m.routes_accepted = (tonumber(m.routes_accepted) or 0) + 1
    if hasSearchId then m.search_protocol_seen = true end
    local chosenDir = (tonumber(dirIdx) == 1) and 1 or 0
    for i = 1, #(m.offers or {}) do
        local o = m.offers[i]
        if o.line_id == stored.id then
            local oDir = (tonumber(o.dir) or 0) == 1 and 1 or 0
            KE.bus.fillOffer(playerID, m, o, stored, oDir)
        end
    end
    local exists = false
    for i = 1, #(m.offers or {}) do
        local o = m.offers[i]
        if o.line_id == stored.id and (tonumber(o.dir) or 0) == chosenDir then exists = true; break end
    end
    if not exists then
        if #(m.offers or {}) >= 4 then
            KE.bus.sendError(playerID, "route_limit", "offers")
            return
        end
        local offer = KE.bus.makeOffer(playerID, m, stored, chosenDir)
        if not offer then
            KE.bus.sendError(playerID, "route_invalid", "limit")
            return
        end
        m.offers = m.offers or {}
        m.offers[#m.offers + 1] = offer
    end
    KE.bus.sendOffers(playerID, m)
end

function ke_onBusRouteFailed(playerID, data)
    if not moduleFlags.missions then return end
    KE.bus.ensureState()
    local m = state.bus_missions[playerID]
    if type(m) ~= "table" or m.stage ~= "browsing" then return end
    local parts = KE.mission.split(data)
    local reqSearch = parts[3]
    local hasSearchId = reqSearch ~= nil and tostring(reqSearch) ~= ""
    if hasSearchId then
        if tostring(reqSearch) ~= tostring(m.search_id or "") then
            return
        end
        m.search_protocol_seen = true
    elseif m.search_protocol_seen then
        return
    end
    if #(m.offers or {}) > 0 then
        return
    end
    state.bus_missions[playerID] = nil
    local code = KE.bus.cleanText(parts[1] or "", 40)
    if code == "" then code = "route_failed" end
    KE.bus.sendError(playerID, code, KE.bus.cleanText(parts[2] or "", 60))
end

function ke_onBusAccept(playerID, data)
    if not moduleFlags.missions then return end
    KE.bus.ensureState()
    local m = state.bus_missions[playerID]
    if type(m) ~= "table" or m.stage ~= "browsing" then
        KE.bus.sendError(playerID, "not_browsing", "accept")
        return
    end
    local now = os.time()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local function finishIfEmpty()
        if #(m.offers or {}) == 0 then
            state.bus_missions[playerID] = nil
            KE.mission.send(playerID, "bus_idle|"
                .. tostring(math.floor(tonumber(m.shift_trips) or 0)) .. "|"
                .. tostring(math.floor(tonumber(m.shift_total) or 0)))
        end
    end
    local timeout = math.max(30, math.floor(tonumber(cfg.offer_timeout) or 90))
    if now - (tonumber(m.started_at) or now) > timeout then
        m.offers = {}
        KE.bus.sendOffers(playerID, m)
        state.bus_missions[playerID] = nil
        KE.bus.sendError(playerID, "offer_expired", "")
        return
    end
    local parts = KE.mission.split(data)
    local offer, offerIdx = KE.bus.findOffer(m, parts[1])
    if not offer then
        KE.bus.sendOffers(playerID, m)
        KE.bus.sendError(playerID, "offer_invalid", "not_found")
        return
    end
    local route = state.bus_routes and state.bus_routes[offer.line_id]
    if not route then
        table.remove(m.offers, offerIdx)
        KE.bus.sendOffers(playerID, m)
        finishIfEmpty()
        KE.bus.sendError(playerID, "offer_invalid", "route_missing")
        return
    end
    if not KE.bus.routeMapAllowed(route, m) then
        table.remove(m.offers, offerIdx)
        KE.bus.sendOffers(playerID, m)
        finishIfEmpty()
        KE.bus.sendError(playerID, "offer_invalid", "map_changed")
        return
    end
    local dir = (tonumber(offer.dir) or 0) == 1 and 1 or 0
    local d = route.directions and route.directions[dir + 1]
    local routeVersion = tonumber(route.version) or 1
    if (tonumber(offer.route_version) or 0) ~= routeVersion then
        if d and KE.bus.directionAllowed(d, route.kind, cfg) then
            local fresh = KE.bus.makeOffer(playerID, m, route, dir)
            if fresh then
                m.offers[offerIdx] = fresh
            else
                table.remove(m.offers, offerIdx)
            end
        else
            table.remove(m.offers, offerIdx)
        end
        KE.bus.sendOffers(playerID, m)
        finishIfEmpty()
        KE.bus.sendError(playerID, "offer_invalid", "stale")
        return
    end
    if not KE.bus.directionAllowed(d, route.kind, cfg) then
        table.remove(m.offers, offerIdx)
        KE.bus.sendOffers(playerID, m)
        finishIfEmpty()
        KE.bus.sendError(playerID, "offer_invalid", "limit")
        return
    end
    local approach = finiteNum(parts[2], 0, 1e9)
    local ok, reason = KE.bus.beginTrip(playerID, m, route, dir, now, approach)
    if not ok then
        KE.bus.sendOffers(playerID, m)
        KE.bus.sendError(playerID, "offer_invalid", reason or "direction")
    end
end

function ke_onBusArrive(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.bus_missions and state.bus_missions[playerID]
    if type(m) ~= "table" or m.stage ~= "active" then return end
    local parts = KE.mission.split(data)
    local p1 = tostring(parts[1] or "")
    local idx, xs, ys, zs
    if m.trip_id and p1 == tostring(m.trip_id) then
        idx = tonumber(parts[2])
        xs, ys, zs = parts[3], parts[4], parts[5]
    else
        idx = tonumber(p1)
        xs, ys, zs = parts[2], parts[3], parts[4]
    end
    if not idx or idx ~= math.floor(idx) then return end
    if (tonumber(m.stop_index) or 0) ~= idx then return end
    local x = finiteNum(xs, -1e6, 1e6)
    local y = finiteNum(ys, -1e6, 1e6)
    local z = finiteNum(zs, -1e6, 1e6)
    if not (x and y and z) then return end
    local now = os.time()
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local stop = m.stops and m.stops[idx]
    if not stop then return end
    if m.phase == "service" then
        if not KE.bus.arrivePositionOk(playerID, stop, x, y, z, cfg) then return end
        if m.service_until and now >= m.service_until then
            KE.bus.completeService(playerID, m, now)
        end
        return
    end
    if m.phase ~= "to_stop" then return end
    if idx == 1 and m.wait_deadline and now > m.wait_deadline then
        KE.bus.finish(playerID, "wait_timeout", true)
        return
    end
    if not KE.bus.arrivePositionOk(playerID, stop, x, y, z, cfg) then return end
    if idx == 1 and m.wait_soft_deadline and now > m.wait_soft_deadline
        and (not m.wait_deadline or now <= m.wait_deadline) then
        local feePct = math.max(0, math.min(50, math.floor(tonumber(cfg.pickup_late_fee) or 15)))
        if feePct > 0 then
            m.late_fee = feePct
            KE.mission.addPenalty(m, "late_pickup:" .. tostring(feePct) .. "%")
        end
    end
    if idx >= 2 then m.stop_arrived_at = now end
    local total = math.floor(tonumber(m.stops_total) or #(m.stops or {}))
    local onboard = math.floor(tonumber(m.onboard) or 0)
    local alight, board
    if idx >= total then
        alight, board = onboard, 0
    else
        alight = math.min(math.floor(tonumber(m.plan and m.plan.alight[idx]) or 0), onboard)
        board = math.floor(tonumber(m.plan and m.plan.board[idx]) or 0)
    end
    alight = math.max(0, math.min(onboard, alight))
    board = math.max(0, board)
    m.phase = "service"
    m.service_started = true
    m.current_alight = alight
    m.current_board = board
    local span = 2 + 0.4 * (alight + board)
    if span < 4 then span = 4 elseif span > 20 then span = 20 end
    m.service_span = span
    m.service_until = now + span
    m.doors = "open"
    KE.bus.sendState(playerID, m, now)
end

function ke_onBusSkip(playerID, data)
    -- Bus trips require reaching every stop; skipping is disabled (inert no-op).
    return
end

function ke_onBusDamage(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.bus_missions and state.bus_missions[playerID]
    if type(m) ~= "table" or m.stage ~= "active" then return end
    if not m.service_started then return end
    local parts = KE.mission.split(data)
    local p1 = tostring(parts[1] or "")
    local raw, harsh
    local newFormat = false
    if m.trip_id and p1 == tostring(m.trip_id) then
        newFormat = true
        raw = finiteNum(parts[3], 0, 1e9)
        harsh = tostring(parts[4] or ""):lower() == "harsh"
    else
        raw = finiteNum(p1, 0, 1e9)
        harsh = tostring(parts[2] or ""):lower() == "harsh"
    end
    if harsh then return end
    if not raw then return end
    if raw < 1 then return end
    local seq = nil
    if newFormat then
        seq = finiteNum(parts[2], 0, 1e12)
        if not seq or seq ~= math.floor(seq) then return end
        if m.last_damage_seq ~= nil and seq <= m.last_damage_seq then return end
    end
    local now = os.time()
    if m.phase == "to_stop" and (tonumber(m.stop_index) or 1) == 1
        and m.wait_deadline and now > m.wait_deadline then
        KE.bus.finish(playerID, "wait_timeout", true)
        return
    end
    if newFormat then m.last_damage_seq = seq end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local amount = raw
    local before = tonumber(m.damage_pct) or 0
    local after = math.min(100, before + amount)
    m.damage_pct = after
    if after > before then
        KE.mission.setDamagePenalty(m, after)
    end
    if amount > 3 then
        m.stars = math.max(1, math.floor(tonumber(m.stars) or 5) - 1)
    end
    local limit = math.max(40, math.min(95, math.floor(tonumber(cfg.bus_damage_limit) or 75)))
    if (tonumber(m.damage_pct) or 0) > limit then
        KE.bus.finish(playerID, "bus_disabled", true)
        return
    end
    KE.bus.sendState(playerID, m, now)
end

function ke_onBusContinue(playerID, data)
    if not moduleFlags.missions then return end
    KE.bus.ensureState()
    local m = state.bus_missions and state.bus_missions[playerID]
    if type(m) ~= "table" or m.stage ~= "result" then
        KE.bus.sendError(playerID, "no_continuation", "stage")
        return
    end
    if KE.duelState and KE.duelState.active then
        m.continuation = nil
        KE.mission.send(playerID, "bus_continuation|none")
        KE.bus.sendError(playerID, "duel_active", "continue")
        return
    end
    local phase = tostring(state.phase or "")
    if (phase == "ready" or phase == "countdown" or phase == "racing")
        and state.participants and state.participants[playerID] then
        m.continuation = nil
        KE.mission.send(playerID, "bus_continuation|none")
        KE.bus.sendError(playerID, "race_active", "continue")
        return
    end
    if state.missions and state.missions[playerID] then
        KE.bus.sendError(playerID, "already_active", "mission")
        return
    end
    local parts = KE.mission.split(data)
    local offerId = tostring(parts[1] or "")
    local cont = m.continuation
    if not cont then
        KE.bus.sendError(playerID, "no_continuation", "none")
        return
    end
    if tostring(cont.offer_id) ~= offerId then
        KE.bus.sendError(playerID, "continuation_invalid", "offer")
        return
    end
    local now = os.time()
    if cont.expires_at and now > cont.expires_at then
        m.continuation = nil
        KE.mission.send(playerID, "bus_continuation|none")
        KE.bus.sendError(playerID, "continuation_expired", "timeout")
        return
    end
    local cfg = KE.mission.config or KE.mission.defaultConfig()
    local shiftMax = math.max(1, math.min(50, math.floor(tonumber(cfg.bus_shift_max_trips) or 10)))
    if math.floor(tonumber(m.shift_trips) or 0) >= shiftMax then
        KE.bus.sendError(playerID, "shift_limit", "trips")
        return
    end
    if (m.map_key or "") ~= KE.bus.mapKey() then
        m.continuation = nil
        KE.mission.send(playerID, "bus_continuation|none")
        KE.bus.sendError(playerID, "map_changed", "route")
        return
    end
    local route = state.bus_routes and state.bus_routes[cont.line_id]
    if not route then
        KE.bus.sendError(playerID, "continuation_invalid", "route")
        return
    end
    if not KE.bus.routeMapAllowed(route, m) then
        m.continuation = nil
        KE.mission.send(playerID, "bus_continuation|none")
        KE.bus.sendError(playerID, "continuation_invalid", "map_changed")
        return
    end
    local dir = (tonumber(cont.dir) or 0) == 1 and 1 or 0
    local d = route.directions and route.directions[dir + 1]
    if (tonumber(cont.route_version) or 0) ~= (tonumber(route.version) or 1)
        or tostring(route.kind or "") ~= tostring(cont.kind or "")
        or tostring(route.line_no or "") ~= tostring(cont.line_no or "") then
        m.continuation = nil
        KE.mission.send(playerID, "bus_continuation|none")
        KE.bus.sendError(playerID, "continuation_invalid", "stale")
        return
    end
    if not KE.bus.directionAllowed(d, route.kind, cfg) then
        m.continuation = nil
        KE.mission.send(playerID, "bus_continuation|none")
        KE.bus.sendError(playerID, "continuation_invalid", "limit")
        return
    end
    local ok, reason = KE.bus.beginTrip(playerID, m, route, dir, now, nil)
    if not ok then
        if reason == "limit" or reason == "map_changed" then
            m.continuation = nil
            KE.mission.send(playerID, "bus_continuation|none")
        end
        KE.bus.sendError(playerID, "continuation_invalid", reason or "direction")
    end
end

function ke_onBusDecline(playerID, data)
    if not moduleFlags.missions then return end
    local m = state.bus_missions and state.bus_missions[playerID]
    if type(m) ~= "table" or m.stage ~= "result" then return end
    local parts = KE.mission.split(data)
    local offerId = tostring(parts[1] or "")
    if m.continuation and tostring(m.continuation.offer_id) == offerId then
        m.continuation = nil
        KE.mission.send(playerID, "bus_continuation|none")
    end
end

function ke_onBusCancel(playerID, data)
    if not moduleFlags.missions then return end
    KE.bus.ensureState()
    local m = state.bus_missions[playerID]
    if type(m) ~= "table" then
        KE.mission.send(playerID, "bus_idle|0|0")
        return
    end
    local tid = tostring(data or ""):gsub("^%s+", ""):gsub("%s+$", "")
    if tid ~= "" then
        local cur = m.trip_id
        if m.stage == "result" and m.result then cur = m.result.trip_id or cur end
        if m.stage == "browsing" or tostring(cur or "") ~= tid then return end
    end
    if m.stage == "active" then
        KE.bus.finish(playerID, "abandoned", true)
        return
    end
    state.bus_missions[playerID] = nil
    KE.mission.send(playerID, "bus_idle|0|0")
end

function ke_onBusEndShift(playerID, data)
    if not moduleFlags.missions then return end
    KE.bus.ensureState()
    local m = state.bus_missions[playerID]
    if type(m) ~= "table" or m.stage ~= "result" then
        KE.bus.sendError(playerID, "stage", "end_shift")
        return
    end
    state.bus_missions[playerID] = nil
    KE.mission.send(playerID, "bus_idle|0|0")
end

function ke_onInit()
    loadSettings()
    loadFinishPoint()
    KE.time.loadTimeState()
    KE.time.loadTimedEventsState()
    KE.mission.loadConfig()
    KE.uid.loadSalt()
    KE.uid.clearCache()
    KE.mission.loadStats()
    KE.mission.loadRoutes()
    KE.bus.loadRoutes()
    -- Close an open race_start left by a crash/restart before any new event.
    KE.io.reconcileOrphanRace()
    -- Leftover commands are archived/logged, never silently deleted; the
    -- append-only protocol resumes from its saved byte offset.
    KE.io.cmdInit()
    state.map_vote_pending = nil
    state.race_proposal_pending = nil
    MP.RegisterEvent("onPlayerAuth", "ke_onPlayerAuth")
    MP.RegisterEvent("onChatMessage", "ke_onChatMessage")
    MP.RegisterEvent("onConsoleInput", "ke_onConsoleInput")
    MP.RegisterEvent("onVehicleReset", "ke_onVehicleReset")
    MP.RegisterEvent("onVehicleEdited", "ke_onVehicleEdited")
    MP.RegisterEvent("ke_repair_no_checkpoint", "ke_repair_no_checkpoint")
    MP.RegisterEvent("ke_mech_broken", "ke_onMechBroken")
    MP.RegisterEvent("onPlayerDisconnect", "ke_onPlayerDisconnect")
    MP.RegisterEvent("ke_send_pos", "ke_onSendPos")
    MP.RegisterEvent("ke_send_start", "ke_onSendStart")
    MP.RegisterEvent("ke_send_drag", "ke_onSendDrag")
    MP.RegisterEvent("ke_ring_unavailable", "ke_onRingUnavailable")
    MP.RegisterEvent("ke_sprint_unavailable", "ke_onSprintUnavailable")
    MP.RegisterEvent("ke_drag_unavailable", "ke_onDragUnavailable")
    MP.RegisterEvent("ke_rally_unavailable", "ke_onRallyUnavailable")
    MP.RegisterEvent("ke_mystery_used", "ke_onMysteryUsed")
    MP.RegisterEvent("ke_ability_state_req", "ke_onAbilityStateReq")
    MP.RegisterEvent("ke_use_ability", "ke_onUseAbility")
    MP.RegisterEvent("ke_ready", "ke_onReady")
    MP.RegisterEvent("ke_send_car", "ke_onSendCar")
    MP.RegisterEvent("ke_vote_car", "ke_onVoteCar")
    MP.RegisterEvent("ke_track_submit", "ke_onTrackSubmit")
    MP.RegisterEvent("ke_vote_track", "ke_onVoteTrack")
    MP.RegisterEvent("ke_player_hit", "ke_onPlayerHit")
    if moduleFlags.powerups then
        MP.RegisterEvent("ke_powerup_claim", "ke_onPowerupClaim")
        MP.RegisterEvent("ke_powerup", "ke_onPowerup")
        MP.RegisterEvent("ke_debuff_hit", "ke_onDebuffHit")
    end
    MP.RegisterEvent("ke_dnf", "ke_onDnf")
    MP.RegisterEvent("ke_duel_finish", "ke_onDuelFinish")
    MP.RegisterEvent("ke_duel_request", "ke_onDuelRequest")
    MP.RegisterEvent("ke_duel_challenge", "ke_onDuelChallenge")
    MP.RegisterEvent("ke_duel_respond", "ke_onDuelRespond")
    MP.RegisterEvent("ke_duel_cancel", "ke_onDuelCancel")
    MP.RegisterEvent("ke_crash", "ke_onCrash")
    MP.RegisterEvent("ke_telemetry", "ke_onTelemetry")
    MP.RegisterEvent("ke_time_report", "ke_onTimeReport")
    MP.RegisterEvent("ke_time_request", "ke_onTimeRequest")
    MP.RegisterEvent("ke_race_format_request", "ke_onRaceFormatRequest")
    MP.RegisterEvent("onPlayerJoin", "ke_onPlayerJoin")
    MP.RegisterEvent("ke_pos_update", "ke_onPosUpdate")
    MP.RegisterEvent("ke_cut", "ke_onCut")
    MP.RegisterEvent("ke_cp", "ke_onCheckpoint")
    MP.RegisterEvent("ke_cp_realign", "ke_onCpRealign")
    MP.RegisterEvent("ke_cp_total", "ke_onCpTotal")
    MP.RegisterEvent("ke_nodegrab", "ke_onNodegrab")
    MP.RegisterEvent("ke_arrived", "ke_onArrived")
    MP.RegisterEvent("ke_lap", "ke_onLap")
    MP.RegisterEvent("ke_offroute", "ke_onOffroute")
    MP.RegisterEvent("ke_fairness_req", "ke_onFairnessReq")
    MP.RegisterEvent("ke_recover_req", "ke_onRecoverReq")
    MP.RegisterEvent("ke_proposal_configs_req", "ke_onProposalConfigsReq")
    MP.RegisterEvent("ke_propose_race", "ke_propose_race")
    MP.RegisterEvent("ke_vote_race", "ke_vote_race")
    MP.RegisterEvent("ke_map_options_req", "ke_onMapOptionsReq")
    MP.RegisterEvent("ke_map_vote_state_req", "ke_onMapVoteStateReq")
    MP.RegisterEvent("ke_propose_map", "ke_propose_map")
    MP.RegisterEvent("ke_vote_map", "ke_vote_map")
    MP.RegisterEvent("ke_tick", "ke_onTick")
    MP.RegisterEvent("ke_mission_start", "ke_onMissionStart")
    MP.RegisterEvent("ke_mission_route", "ke_onMissionRoute")
    MP.RegisterEvent("ke_mission_route_query", "ke_onMissionRouteQuery")
    MP.RegisterEvent("ke_mission_point", "ke_onMissionPoint")
    MP.RegisterEvent("ke_mission_accept", "ke_onMissionAccept")
    MP.RegisterEvent("ke_mission_arrive", "ke_onMissionArrive")
    MP.RegisterEvent("ke_mission_door", "ke_onMissionDoor")
    MP.RegisterEvent("ke_mission_damage", "ke_onMissionDamage")
    MP.RegisterEvent("ke_mission_abandon", "ke_onMissionAbandon")
    MP.RegisterEvent("ke_mission_profile_request", "ke_onMissionProfileRequest")
    MP.RegisterEvent("ke_bus_hello", "ke_onBusHello")
    MP.RegisterEvent("ke_bus_start", "ke_onBusStart")
    MP.RegisterEvent("ke_bus_route", "ke_onBusRoute")
    MP.RegisterEvent("ke_bus_accept", "ke_onBusAccept")
    MP.RegisterEvent("ke_bus_arrive", "ke_onBusArrive")
    MP.RegisterEvent("ke_bus_skip", "ke_onBusSkip")
    MP.RegisterEvent("ke_bus_damage", "ke_onBusDamage")
    MP.RegisterEvent("ke_bus_continue", "ke_onBusContinue")
    MP.RegisterEvent("ke_bus_decline", "ke_onBusDecline")
    MP.RegisterEvent("ke_bus_cancel", "ke_onBusCancel")
    MP.RegisterEvent("ke_bus_end_shift", "ke_onBusEndShift")
    MP.RegisterEvent("ke_bus_route_failed", "ke_onBusRouteFailed")
    MP.CreateEventTimer("ke_tick", 500)
    KE.time.broadcastTime(-1)
    KE.writeStateJson()
    writePlayersJson(true)
    print("[KunetskaEvents] Server plugin initialized!")
end

ke_onInit()
