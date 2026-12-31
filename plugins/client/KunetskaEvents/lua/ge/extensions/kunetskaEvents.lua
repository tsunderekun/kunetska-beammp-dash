-- KunetskaEvents Client Extension
local M = {}
M.modulesHud = true
M.modulesTime = true
M.modulesMissions = true

-- ================= UI LANGUAGE =================
-- English is the default. A server `ke_language` ("ru"/"en") changes the
-- default for every client, while the local HUD choice (ke_uiSetLanguage)
-- overrides only this client's HUD and toasts. No payload and no local choice
-- means English.
M.ui = {
    lang = nil,         -- local override from the HUD settings
    serverLang = nil,   -- ke_language from the server
    settingsOpen = false,
    hudReady = false,   -- the HUD app called ke_uiHudReady and is listening
    pendingLang = nil,  -- /ke ru|en not confirmed by the HUD yet
    pending = {},       -- /ke compact|reset typed before the HUD mounted
}
local L = function(ru, en)
    local lang = M.ui.lang or M.ui.serverLang
    if lang == "ru" then return ru end
    return en
end

-- Push the current language to the HUD. `local` is empty when the HUD follows
-- the server, so a late mount can restore the exact state without guessing.
M._emitLanguage = function()
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaLanguage", {
                lang = (M.ui.lang or M.ui.serverLang or "en"),
                local_lang = M.ui.lang or "",
                server_lang = M.ui.serverLang or "",
            })
        end
    end)
end

function M.ke_language(raw)
    local text = tostring(raw or "")
    local v = text:lower():match("^%s*([a-z][a-z])")
    if v == "ru" or v == "en" then
        M.ui.serverLang = v
    elseif text:match("^%s*$") then
        -- An empty payload falls back to the English default.
        M.ui.serverLang = nil
    end
    M._emitLanguage()
end

-- HUD setting. "" / "auto" drops the override and follows the server again.
-- `origin` is "init" when the app reports the preference it restored from
-- localStorage at mount, and "command" when `/ke ru|en` set it. A `/ke` typed
-- before the app existed is newer than the stored value, so init must not
-- overwrite it, and the command itself must keep it queued for the mount.
function ke_uiSetLanguage(raw, origin)
    local v = tostring(raw or ""):lower()
    if v ~= "ru" and v ~= "en" then v = nil end
    if origin == "init" and M.ui.pendingLang then
        v = M.ui.pendingLang
    elseif origin ~= "init" and origin ~= "command" then
        -- The HUD confirmed its own state (settings or the replayed /ke lang),
        -- so the queued choice no longer has to survive a late mount.
        M.ui.pendingLang = nil
    end
    M.ui.lang = v
    M._emitLanguage()
    return M.ui.lang or "auto"
end
M.ke_uiSetLanguage = ke_uiSetLanguage

-- One-shot HUD commands. In the lobby the HUD app mounts later (or is added by
-- `/ke` itself), so compact/reset typed now wait here instead of being lost.
M._emitUiCommand = function(action, lang)
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaUiCommand", { action = action, lang = lang or M.ui.lang or "" })
        end
    end)
end

M._queueUiCommand = function(action)
    local pending = M.ui.pending
    if type(pending) ~= "table" then
        pending = {}
        M.ui.pending = pending
    end
    -- Keep a short tail only: spamming /ke must not replay as a burst on mount.
    if #pending >= 6 then table.remove(pending, 1) end
    pending[#pending + 1] = action
end

M._flushUiCommands = function()
    local pending = M.ui.pending
    if type(pending) ~= "table" or #pending == 0 then return end
    M.ui.pending = {}
    for _, action in ipairs(pending) do
        M._emitUiCommand(action)
    end
end

-- The HUD reports its popover state back, so a later `/ke` toggles from the
-- real state even after the player closed the panel with the X button.
function ke_uiSettingsState(value)
    local v = value == true or value == 1 or value == "1" or value == "true" or value == "open"
    M.ui.settingsOpen = v
    return v
end
M.ke_uiSettingsState = ke_uiSettingsState

-- A mounted HUD may have called the no-op modScript stubs before this
-- extension finished loading. This event asks it to re-send the local language
-- and fetch the current server language once the real functions exist.
M._emitUiSync = function()
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaUiSync", {})
        end
    end)
end

-- Server module handshake for the HUD. hud=0 hides the leaderboard and all
-- extra panels, but the ready-check, car pick and car vote windows stay live.
M._emitModules = function()
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaModules", {
                hud = M.modulesHud == true,
                missions = M.modulesMissions ~= false,
            })
        end
    end)
end

-- A HUD that mounted after ke_language asks for the last value instead of
-- waiting for the next server packet. modScript keeps a no-op stub.
function ke_languageHudReady()
    M._emitLanguage()
end
M.ke_languageHudReady = ke_languageHudReady

-- Accumulated catch-up boost. Charges build up while the player is chasing
-- and are spent manually, so no checkpoint/orb placement is involved.
M._boostMax = 3
M._boostCharges = 0
M._boostProgress = 0
M._boostLevel = 0

M._const = {}
M._audio = {}
M._rt = {}
M._race = {
    finishPos = nil,
    finishRadius = 15,
    raceActive = false,
    raceGoTime = 0,
    localFinished = false,
    derbyMode = false,
    checkpointsEnabled = false,
    checkpoints = {},
    currentCpIdx = 1,
    collisionMode = "off", -- off | penalty | disq
    powerupMode = "arcade", -- off | arcade | hardcore | mixed | mystery | abilities
    powerupSeed = nil, -- ring: per-race base seed for per-lap sphere layouts
    lastPreparedMode = "roll",
    pendingSwap = nil,
    preStartFreeze = false,
    finishFreeze = false, -- hold the car after the local player finishes
    raceIntro = nil,
    raceIntroVisible = false,
}
M._racePath = { route = nil, len = 0, startPos = nil, finishLockedAt = 0, lastAt = nil, lastPos = nil }
-- Track cache state: ke_track chunks, the validated .trk used by the current
-- race and the one-submit-per-race guard. All fields live on M (local budget).
M._track = {
    race_id = nil,
    incoming = nil,
    ready = nil,
    active = nil,
    announced = false,
    submitDoneRaceId = nil,
    crcTable = nil,
}
M._rt.updateTimer = 0
M._rt.pendingTeleport = nil
M._rt.teleportTimer = 0
M._rt.teleportElapsed = 0
M._rt.lastVel = nil
M._rt.hitCooldown = 0
M._rt.crashSampleTimer = 0
M._rt.prevSampleVel = nil
M._rt.prevSampleSpeed = 0
M._rt.crashCooldown = 0

M._const.BAD_CFG_KEYWORDS = {
    "drag", "race", "track", "drift", "rally", "hillclimb", "timeattack", "time_attack",
    "gt3", "gt4", "jato", "jet", "rocket", "81v8", "496", "turbine", "prostock",
    "supercar", "hyper", "tuned", "stage3", "stage_3", "biturbo", "twinturbo",
    "brabus", "mansory", "rs6", "rs7", "ttrs", "tt_rs", "m_competition", "competition"
}


M._rt.freezeActive = false
M._rt.freezeReapplyTimer = 0

M._const.SOUND_FILES = {
    prepare   = "art/sound/ke_prepare.wav",
    countdown = "art/sound/ke_beep.wav",
    go        = "art/sound/ke_go.wav",
    finish    = "art/sound/ke_finish.wav",
    penalty   = "art/sound/ke_alert.wav",
    disq      = "art/sound/ke_alert.wav",
    crash     = "art/sound/ke_alert.wav",
    powerup   = "art/sound/ke_powerup.wav",
}

-- Game-owned FMOD events are used as a guaranteed fallback: raw .wav playback
-- via Engine.Audio.playOnce is version dependent, while event: sounds always work.
M._const.SOUND_FALLBACK_EVENTS = {
    prepare   = "event:>UI>Missions>Info_Open",
    countdown = "event:UI_Countdown1",
    go        = "event:UI_CountdownGo",
    finish    = "event:UI_Checkpoint",
    penalty   = "event:>UI>Career>Buy_02",
    disq      = "event:>UI>Career>Buy_02",
    crash     = "event:>UI>Career>Buy_02",
    powerup   = "event:UI_Checkpoint",
}

M._audio.failedSoundKinds = {}
M._audio.sphereVolume = 1.0
M._audio.soundsSettingsPath = "/settings/kunetskaEvents_sounds.json"

M._audio.loadSphereVolume = function()
    pcall(function()
        local data = jsonReadFile(M._audio.soundsSettingsPath)
        if type(data) == "table" then
            local v = tonumber(data.sphereVolume)
            if v then
                M._audio.sphereVolume = math.max(0, math.min(1, v))
            end
        end
    end)
end

M._audio.saveSphereVolume = function()
    pcall(function()
        jsonWriteFile(M._audio.soundsSettingsPath, {
            sphereVolume = M._audio.sphereVolume,
        }, true)
    end)
end

M._audio.soundVolumeFor = function(kind)
    if kind == "powerup" then
        return math.max(0, math.min(1, tonumber(M._audio.sphereVolume) or 1.0))
    end
    return 1.0
end

M._audio.soundFileExists = function(path)
    local ok, res = pcall(function()
        return FS and FS.fileExists and FS:fileExists(path)
    end)
    return ok and res or false
end

M._audio.playRawSound = function(path, volume)
    if not path then return false end
    local vol = tonumber(volume)
    if not vol then vol = 1.0 end
    vol = math.max(0, math.min(1, vol))
    if vol <= 0 then return false end
    for _, candidate in ipairs({ path, "/" .. path }) do
        if M._audio.soundFileExists(candidate) then
            local ok, res = pcall(function()
                return Engine.Audio.playOnce("AudioGui", candidate, { volume = vol })
            end)
            if ok and res then return true end
        end
    end
    return false
end

M._audio.playEventSound = function(kind)
    kind = tostring(kind or "prepare")
    if not (Engine and Engine.Audio and Engine.Audio.playOnce) then return end
    local vol = M._audio.soundVolumeFor(kind)
    if vol <= 0 then return end

    if M._audio.playRawSound(M._const.SOUND_FILES[kind], vol) then return end

    local eventName = M._const.SOUND_FALLBACK_EVENTS[kind] or M._const.SOUND_FALLBACK_EVENTS.prepare
    local ok, src = pcall(function()
        return Engine.Audio.playOnce("AudioGui", eventName, { volume = vol })
    end)
    if (not ok or not src) and not M._audio.failedSoundKinds[kind] then
        M._audio.failedSoundKinds[kind] = true
        print("[KunetskaEvents] Could not play sound for '" .. kind .. "' (" .. eventName .. ")")
    end
end

-- ================= NIGHT TRACK =================
-- Optional local ambience for the "night" pickup. The asset may not exist in
-- every install, so every step is guarded and silently skipped when missing.
M._const.NIGHT_TRACK_FILES = {
    "art/sound/ke_night.ogg",
    "art/sound/ke_night.mp3",
}
M._const.NIGHT_TRACK_VOLUME = 1.00
-- ke_dynasty.ogg is mastered ~4.7 LU louder than ke_night.ogg (-5.3 vs
-- -10.0 LUFS); scale it down so both event tracks play at the same maximum
-- perceived level without clipping.
M._const.DYNASTY_TRACK_VOLUME = 0.58
M._audio.nightTrackId = nil
M._audio.nightTrackTimeLeft = 0
M._audio.nightTrackEventId = nil
M._audio.nightTrackVolume = M._const.NIGHT_TRACK_VOLUME
M._audio.setRaceMusicDuck = nil -- forward declaration, defined with the race soundtrack

M._audio.findSoundFile = function(path)
    if not path then return nil end
    for _, candidate in ipairs({ path, "/" .. path }) do
        if M._audio.soundFileExists(candidate) then return candidate end
    end
    return nil
end

-- Dynasty and mystery are optional like the night ambience. The local music
-- package may ship either format, so both names are accepted in this order.
M._dynastyTrackFiles = {
    "art/sound/ke_dynasty.ogg",
    "art/sound/ke_dynasty.mp3",
}
M._mysteryTrackFiles = {
    "art/sound/ke_mystery.ogg",
    "art/sound/ke_mystery.mp3",
}

-- Availability probes for the effect toasts. The time-of-day effect must run
-- even when the optional track is absent; only the wording changes.
M._hasNightTrack = function()
    for _, candidate in ipairs(M._const.NIGHT_TRACK_FILES) do
        if M._audio.findSoundFile(candidate) then return true end
    end
    return false
end
M._hasDynastyTrack = function()
    for _, candidate in ipairs(M._dynastyTrackFiles) do
        if M._audio.findSoundFile(candidate) then return true end
    end
    return false
end

M._audio.stopNightTrack = function()
    M._audio.nightTrackTimeLeft = 0
    M._audio.nightTrackVolume = M._const.NIGHT_TRACK_VOLUME
    if M._audio.setRaceMusicDuck then M._audio.setRaceMusicDuck(false) end
    local id = M._audio.nightTrackId
    M._audio.nightTrackId = nil
    if not id then return end
    pcall(function()
        local snd = scenetree and scenetree.findObjectById and scenetree.findObjectById(id)
        if snd then
            if type(snd.stop) == "function" then snd:stop(-1) end
            if type(snd.setVolume) == "function" then snd:setVolume(0) end
        end
        if Engine and Engine.Audio and Engine.Audio.deleteSource then
            Engine.Audio.deleteSource(id)
        end
    end)
end

M._audio.startNightTrack = function(duration, customFile, volumeOverride)
    M._audio.stopNightTrack()
    local volume = tonumber(volumeOverride) or M._const.NIGHT_TRACK_VOLUME
    if not (Engine and Engine.Audio and Engine.Audio.createSource
        and scenetree and scenetree.findObjectById) then
        return false
    end

    local file = nil
    if customFile then
        -- A string is one candidate; a table is an ordered list of names
        -- (ogg first, then mp3) so either format of the same track works.
        local candidates = type(customFile) == "table" and customFile or { customFile }
        for _, candidate in ipairs(candidates) do
            file = M._audio.findSoundFile(candidate)
            if file then break end
        end
        if not file then return false end
    else
        for _, candidate in ipairs(M._const.NIGHT_TRACK_FILES) do
            file = M._audio.findSoundFile(candidate)
            if file then break end
        end
    end
    if not file then return false end

    local ok, id = pcall(function()
        -- AudioMusic is the 2D music bus: it does not get the cockpit
        -- interior filter that AudioGui applies.
        return Engine.Audio.createSource("AudioMusic", file)
    end)
    if not ok or not id or id == 0 then return false end

    local snd = nil
    pcall(function() snd = scenetree.findObjectById(id) end)
    if not snd then
        pcall(function() Engine.Audio.deleteSource(id) end)
        return false
    end

    local started = pcall(function()
        if type(snd.setVolume) == "function" then snd:setVolume(volume) end
        snd:play(-1)
    end)
    if not started then
        pcall(function()
            if type(snd.stop) == "function" then snd:stop(-1) end
            Engine.Audio.deleteSource(id)
        end)
        return false
    end

    M._audio.nightTrackId = id
    M._audio.nightTrackTimeLeft = tonumber(duration) or 25
    M._audio.nightTrackVolume = volume
    if M._audio.setRaceMusicDuck then M._audio.setRaceMusicDuck(true) end
    return true
end

M._audio.updateNightTrack = function(dt)
    if M._audio.nightTrackTimeLeft <= 0 then return end
    -- AudioMusic is a 2D bus: the source must stay unpositioned. Calling
    -- setTransform here moves it behind/at the camera and makes the cabin
    -- sound like a bucket, so only the timer is updated.
    M._audio.nightTrackTimeLeft = M._audio.nightTrackTimeLeft - dt
    if M._audio.nightTrackTimeLeft <= 0 then M._audio.stopNightTrack() end
end

-- Custom maps toggle their whole DynamicLights/MissionLights groups from
-- mainLevel.lua at evening/night. Race parks can have hundreds of shadow-
-- casting lights there (Motorsports Playground: 797), which destroys FPS for
-- the 22-second Dynasty event. Let the sky/time change happen, then switch the
-- map light groups back off a couple of times after mainLevel.lua has reacted.
M._eventMapLightsQueue = nil
M._eventMapLightsEventId = nil
M._scheduleEventMapLightsOff = function(eventId)
    if eventId and eventId ~= "" then
        if M._eventMapLightsEventId == eventId then return end
        M._eventMapLightsEventId = eventId
    end
    local now = os.clock()
    M._eventMapLightsQueue = { now + 0.25, now + 0.9 }
end
M._suppressEventMapLights = function()
    pcall(function()
        if not (scenetree and scenetree.findObjectById) then return end
        for _, groupName in ipairs({ "DynamicLights", "MissionLights" }) do
            local group = scenetree[groupName]
            if group and group.obj and group.obj.getCount and group.obj.idAt then
                local count = tonumber(group.obj:getCount()) or 0
                for i = 0, count - 1 do
                    local id = group.obj:idAt(i)
                    local obj = id and scenetree.findObjectById(id)
                    local light = obj and obj.obj
                    if light and light.setLightEnabled
                        and (not light.isSubClassOf or light:isSubClassOf("LightBase")) then
                        pcall(function() light:setLightEnabled(false) end)
                    end
                end
            end
        end
    end)
end
M._tickEventMapLights = function()
    local queue = M._eventMapLightsQueue
    if not queue or #queue == 0 then return end
    local now = os.clock()
    local due = false
    while #queue > 0 and now >= queue[1] do
        table.remove(queue, 1)
        due = true
    end
    if due then M._suppressEventMapLights() end
end

M._audio.onNightTrack = function(raw)
    -- Packet: duration|eventId. Retries from the server share the id and must
    -- not restart the track for players who already received it. Night and
    -- dynasty share the same single AudioMusic source/timer, so an event id
    -- already playing on either path is not restarted.
    local duration, eventId = tostring(raw or ""):match("([^|]+)|?([^|]*)")
    duration = tonumber(duration) or 25
    if eventId ~= "" and M._audio.nightTrackTimeLeft > 0
        and (eventId == M._audio.nightTrackEventId or eventId == M._dynastyTrackEventId) then
        return
    end
    M._audio.nightTrackEventId = (eventId ~= "" and eventId) or nil
    M._scheduleEventMapLightsOff(eventId)
    M._audio.startNightTrack(duration)
end

-- ================= RACE SOUNDTRACK =================
-- Optional local race playlist shipped separately (for example a mounted
-- KunetskaMusic client mod) under art/sound/race. Every format in the folder
-- is merged, so a mixed ogg/mp3 playlist works. Volume is adjustable from the
-- HUD and persisted per user.
local raceMusic = {
    dir = "art/sound/race",
    settingsPath = "/settings/kunetskaEvents_music.json",
    volume = 0.65,
    saveTimer = 0,
    files = nil,
    emptyScanAt = nil,
    emptyLogged = false,
    lastReported = nil,
    seed = nil,
    order = nil,
    active = false,
    ducked = false,
    muted = false,
    hudReady = false,
    hudSeen = false,
    startedAt = 0,
    warned = false,
}

-- Playback lives in the HUD CEF player (HTML5 audio + XHR/blob). Lua only owns
-- the shuffle order and the volume/mute/duck state, so it never double-plays.
M._emitRaceMusic = function(payload)
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMusic", payload)
        end
    end)
end

M._audio.loadRaceMusicVolume = function()
    pcall(function()
        local data = jsonReadFile(raceMusic.settingsPath)
        if type(data) == "table" then
            local v = tonumber(data.volume)
            if v then
                raceMusic.volume = math.max(0, math.min(1, v))
            end
            raceMusic.muted = data.muted == true
        end
    end)
end

M._audio.saveRaceMusicVolume = function()
    pcall(function()
        jsonWriteFile(raceMusic.settingsPath, {
            volume = raceMusic.volume,
            muted = raceMusic.muted,
        }, true)
    end)
end

M._audio.getRaceMusicFiles = function(rescan)
    if not rescan and raceMusic.files and #raceMusic.files > 0 then
        return raceMusic.files
    end
    -- An empty scan is never cached forever: ke_prepare and the HUD-ready
    -- handshake force a rescan. Other callers are rate-limited so an install
    -- without the playlist does not hit the filesystem every frame.
    if not rescan and raceMusic.emptyScanAt
        and (os.clock() - raceMusic.emptyScanAt) < 10 then
        return {}
    end
    local files = {}
    local seen = {}
    pcall(function()
        local function scan(ext)
            -- Mod files are mounted as /art/...; try both forms. The same file
            -- can appear through both, and a playlist may mix ogg and mp3, so
            -- every hit is merged and de-duplicated by its normalised path.
            for _, dir in ipairs({ raceMusic.dir, "/" .. raceMusic.dir }) do
                local found = FS:findFiles(dir, ext, -1, false, false) or {}
                for _, path in ipairs(found) do
                    local key = tostring(path)
                    local normalized = key:sub(1, 1) == "/" and key or ("/" .. key)
                    if not seen[normalized] then
                        seen[normalized] = true
                        files[#files + 1] = key
                    end
                end
            end
        end
        -- Both formats are scanned unconditionally: stopping after the first
        -- ogg hit would silently drop every mp3 in a mixed folder.
        scan("*.ogg")
        scan("*.mp3")
        table.sort(files)
    end)
    if #files > 0 then
        raceMusic.files = files
        raceMusic.emptyScanAt = nil
        raceMusic.emptyLogged = false
        -- Only log when the count changes: a forced rescan at every prepare
        -- must not repeat the same line for an unchanged folder.
        if raceMusic.lastReported ~= #files then
            raceMusic.lastReported = #files
            print("[KunetskaEvents] Race music tracks: " .. tostring(#files))
        end
    else
        -- The folder was emptied or the optional mod was unmounted: drop the
        -- stale list so the HUD hides its controls instead of requesting dead
        -- paths. A mounted HUD also gets one event and tears its player down.
        local hadTracks = raceMusic.lastReported ~= nil
        raceMusic.files = nil
        raceMusic.lastReported = nil
        raceMusic.emptyScanAt = os.clock()
        if hadTracks and M._emitRaceMusic then
            M._emitRaceMusic({ action = "empty" })
        end
        -- One line per empty stretch, not one per rate-limited scan: an
        -- install without the optional playlist is a normal state.
        if not raceMusic.emptyLogged then
            raceMusic.emptyLogged = true
            print("[KunetskaEvents] No race music tracks in " .. raceMusic.dir
                .. " (optional local playlist, music stays off)")
        end
    end
    return files
end

M._audio.applyRaceMusicVolume = function()
    if M._emitRaceMusic then
        M._emitRaceMusic({ action = "volume", volume = raceMusic.volume, muted = raceMusic.muted })
    end
    -- Night/dynasty tracks are event audio, not part of the race soundtrack:
    -- keep them at their own fixed level and never mute them with race music.
    -- Only the HUD race player is affected by volume/mute/duck.
    if M._audio.nightTrackId then
        pcall(function()
            local ns = scenetree and scenetree.findObjectById and scenetree.findObjectById(M._audio.nightTrackId)
            if ns and type(ns.setVolume) == "function" then
                ns:setVolume(M._audio.nightTrackVolume or M._const.NIGHT_TRACK_VOLUME)
            end
        end)
    end
end

M._audio.setRaceMusicDuck = function(duck)
    raceMusic.ducked = duck and true or false
    if M._emitRaceMusic then
        M._emitRaceMusic({ action = "duck", ducked = raceMusic.ducked })
    end
    M._audio.applyRaceMusicVolume()
end

M._audio.stopRaceMusic = function()
    raceMusic.active = false
    raceMusic.order = nil
    raceMusic.hudReady = false
    raceMusic.warned = false
    if M._emitRaceMusic then M._emitRaceMusic({ action = "stop" }) end
end

-- Deterministic shuffle shared by every client: the server sends the race
-- seed, so all players hear the same track at the same time.
M._audio.buildMusicOrder = function(seed, count)
    local order = {}
    for i = 1, count do order[i] = i end
    local state = math.floor(math.abs(tonumber(seed) or 1)) % 2147483647
    if state < 1 then state = 1 end
    local function rnd()
        state = (state * 48271) % 2147483647
        return state
    end
    for i = count, 2, -1 do
        local j = (rnd() % i) + 1
        order[i], order[j] = order[j], order[i]
    end
    return order
end

M._audio.startRaceMusic = function(seed)
    if raceMusic.active then return true end
    -- Start is a natural rescan point: the playlist may have been mounted while
    -- the countdown was running.
    local files = M._audio.getRaceMusicFiles(true)
    if #files == 0 then return false end
    if seed ~= nil then raceMusic.seed = tonumber(seed) end
    raceMusic.seed = raceMusic.seed or 1
    raceMusic.order = M._audio.buildMusicOrder(raceMusic.seed, #files)

    -- Hand the HUD an ordered list of VFS-root paths; it XHRs each file itself.
    local tracks = {}
    for _, fileIndex in ipairs(raceMusic.order) do
        local path = files[fileIndex]
        if path then
            path = tostring(path)
            if path:sub(1, 1) ~= "/" then path = "/" .. path end
            tracks[#tracks + 1] = path
        end
    end
    if #tracks == 0 then return false end

    raceMusic.active = true
    raceMusic.startedAt = os.clock()
    raceMusic.warned = false
    if M._emitRaceMusic then
        M._emitRaceMusic({
            action = "start",
            tracks = tracks,
            volume = raceMusic.volume,
            muted = raceMusic.muted,
            ducked = raceMusic.ducked,
        })
    end
    return true
end

-- The HUD app calls this after mounting/reloading. If a race is already
-- playing, re-send the current shuffled playlist so a late HUD still gets music.
function ke_musicHudReady()
    raceMusic.hudReady = true
    raceMusic.hudSeen = true
    if not raceMusic.active then return end
    local files = M._audio.getRaceMusicFiles(true)
    if #files == 0 then return end
    local tracks = {}
    for _, fileIndex in ipairs(raceMusic.order or {}) do
        local path = files[fileIndex]
        if path then
            path = tostring(path)
            if path:sub(1, 1) ~= "/" then path = "/" .. path end
            tracks[#tracks + 1] = path
        end
    end
    if #tracks == 0 then return end
    M._emitRaceMusic({
        action = "start",
        tracks = tracks,
        volume = raceMusic.volume,
        muted = raceMusic.muted,
        ducked = raceMusic.ducked,
    })
end
M.ke_musicHudReady = ke_musicHudReady

-- Driver radio: local-only playback controls use the same race playlist.
-- This bridge only hands the current track list to the HUD; nothing is sent
-- to the server and no other player is synchronised.
function ke_radio_request()
    local tracks = {}
    local ok, files = pcall(function() return M._audio.getRaceMusicFiles(true) end)
    if ok and type(files) == "table" then
        for _, path in ipairs(files) do
            local p = tostring(path or "")
            if p ~= "" then
                if p:sub(1, 1) ~= "/" then p = "/" .. p end
                tracks[#tracks + 1] = p
            end
        end
    end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMusic", { action = "radio", tracks = tracks })
        end
    end)
    return #tracks
end
M.ke_radio_request = ke_radio_request

M._audio.onMusicSeed = function(raw)
    local seed = tonumber(raw)
    if not seed then return end
    if raceMusic.active and raceMusic.seed ~= seed then
        M._audio.stopRaceMusic()
    end
    raceMusic.seed = seed
    -- Store only. Playback starts at GO (onCountdown calls startRaceMusic), so
    -- the soundtrack never leaks into the countdown / intro.
    if M._race.raceActive then M._audio.startRaceMusic(seed) end
end

M._audio.updateRaceMusic = function(dt)
    -- Playback and track advancement live in the HUD CEF player; Lua only
    -- persists the volume setting (debounced via saveTimer).
    if raceMusic.saveTimer > 0 then
        raceMusic.saveTimer = raceMusic.saveTimer - dt
        if raceMusic.saveTimer <= 0 then M._audio.saveRaceMusicVolume() end
    end
    -- No Lua fallback and no double-play: if the HUD music player never
    -- reports ready, the soundtrack simply stays silent. Log it once so a
    -- missing/broken HUD app is diagnosable instead of a mystery.
    if raceMusic.active and not raceMusic.hudReady and not raceMusic.hudSeen
        and not raceMusic.warned
        and (os.clock() - (raceMusic.startedAt or 0)) > 8 then
        raceMusic.warned = true
        print("[KunetskaEvents] Race music is active but the HUD music player never reported ready (kunetskaMusic app missing?)")
    end
end

function M.setMusicVolume(value)
    local v = tonumber(value) or 0
    if v > 1 then v = v / 100 end
    raceMusic.volume = math.max(0, math.min(1, v))
    M._audio.applyRaceMusicVolume()
    raceMusic.saveTimer = 0.6
    return raceMusic.volume
end

function M.getMusicVolume()
    return raceMusic.volume
end

function M.setMusicMuted(value)
    raceMusic.muted = value == true
    M._audio.applyRaceMusicVolume()
    raceMusic.saveTimer = 0.6
    return raceMusic.muted
end

function M.isMusicMuted()
    return raceMusic.muted
end

function M.setSphereVolume(value)
    local v = tonumber(value) or 0
    if v > 1 then v = v / 100 end
    M._audio.sphereVolume = math.max(0, math.min(1, v))
    M._audio.saveSphereVolume()
    return M._audio.sphereVolume
end

function M.getSphereVolume()
    return M._audio.sphereVolume
end

function M.hasRaceMusic()
    return #M._audio.getRaceMusicFiles() > 0
end

-- Global bridges for the HUD app. engineLua runs commands as statements, so
-- simple function calls are used instead of `a and b` expressions.
function ke_uiHasRaceMusic()
    return #M._audio.getRaceMusicFiles() > 0
end

function ke_uiGetMusicVolume()
    return raceMusic.volume
end

function ke_uiIsMusicMuted()
    return raceMusic.muted
end

function ke_uiSetMusicVolume(value)
    return M.setMusicVolume(value)
end

function ke_uiSetMusicMuted(value)
    return M.setMusicMuted(value == true)
end

function ke_uiGetSphereVolume()
    return M._audio.sphereVolume
end

function ke_uiSetSphereVolume(value)
    return M.setSphereVolume(value)
end

local toastSeq = 0

local function showScreenMessage(txt, ttl, icon)
    toastSeq = toastSeq + 1
    pcall(function()
        if ui_message then
            ui_message(tostring(txt or ""), ttl or 4, "ke_msg_" .. tostring(toastSeq), icon or "info")
        elseif guihooks and guihooks.trigger then
            guihooks.trigger("Message", {
                msg = tostring(txt or ""),
                ttl = ttl or 4,
                category = "kunetskaEvents",
                icon = icon or "info"
            })
        end
    end)
end

M._showToast = function(title, msg, toastType, ttl)
    local titleStr = tostring(title or L("Заезд", "Race"))
    local msgStr = tostring(msg or "")
    local t = ttl or 4
    local shown = false
    pcall(function()
        if ui_toast then
            ui_toast(msgStr, titleStr, toastType or "info", { timeOut = t * 1000 })
            shown = true
        end
    end)
    if not shown then
        pcall(function()
            if guihooks and guihooks.trigger then
                guihooks.trigger("toastrMsg", {
                    type = toastType or "info",
                    title = titleStr,
                    msg = msgStr,
                    config = { timeOut = t * 1000 }
                })
                shown = true
            end
        end)
    end
    -- Fall back to the in-game Message hook only when no toast channel is
    -- available: calling both used to draw every toast twice on screen.
    if not shown then
        showScreenMessage(titleStr .. ": " .. msgStr, t, (toastType == "error") and "error" or "info")
    end
end

M._setVehicleFreeze = function(state)
    M._rt.freezeActive = state
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        if veh and veh.queueLuaCommand then
            if state then
                veh:queueLuaCommand("if controller and controller.setFreeze then controller.setFreeze(1) end")
            else
                veh:queueLuaCommand("if controller and controller.setFreeze then controller.setFreeze(0) end")
            end
        end
    end)
end

local function onSound(kind)
    M._audio.playEventSound(tostring(kind or "prepare"))
end

M._showMsg = function(txt, ttl)
    pcall(function()
        if ui_message then
            ui_message(txt, ttl or 4, "kunetskaEvents", "info")
        elseif guihooks then
            guihooks.trigger("Message", { msg = txt, ttl = ttl or 4, category = "kunetskaEvents" })
        end
    end)
end


-- Server-driven "ДИНАСТИЯ" evening track. Uses the same 2D AudioMusic source
-- as the night sphere, but with its own cut file.
function M.onDynastyTrack(raw)
    -- Packet: duration|eventId. The server retries for the whole event, so a
    -- retry that carries the same id must not restart a track already playing.
    local duration, eventId = tostring(raw or ""):match("([^|]+)|?([^|]*)")
    duration = tonumber(duration) or 22
    -- Night and dynasty share one track timer/source; do not restart an event
    -- track that is already playing for the same id on either path.
    if eventId ~= "" and M._audio.nightTrackTimeLeft > 0
        and (eventId == M._dynastyTrackEventId or eventId == M._audio.nightTrackEventId) then
        return
    end
    M._dynastyTrackEventId = (eventId ~= "" and eventId) or nil
    M._scheduleEventMapLightsOff(eventId)
    if M._audio.startNightTrack(duration, M._dynastyTrackFiles, M._const.DYNASTY_TRACK_VOLUME) then
        M._showToast(L("ДИНАСТИЯ", "DYNASTY"), L("Вечер на трассе...", "Evening on the track..."), "info", 4)
    end
end


-- ================= ARCADE POWERUPS =================
local powerups = {}
M._rt.shieldTimer = 0
local pickupClaimCooldown = 0

M._rt.tempFreezeTimer = 0

local activeDebuffs = {} -- name -> seconds remaining (never permanent)
M._rt.pendingRepairVel = nil
M._rt.pendingRepairTimer = 0
local debuffTimer = 0
M._rt.raceDistance = 0
local nextDebuffDistance = 0
M._rt.lastDistancePos = nil

M._const.DEBUFF_DURATION = {
    fuel_leak = 20,
    oil_burn  = 18,
    overheat  = 15,
    high_fuel = 20,
    misfire   = 12,
}

M._const.HARDCORE_DEBUFFS = { "fuel_leak", "oil_burn", "overheat", "high_fuel", "misfire" }
-- Targeted pickups: the player who takes it sabotages a random rival.
M._const.TARGET_PICKUPS = {
    target_overheat  = { base = "overheat",  label = "ПЕРЕГРЕВ", labelEn = "OVERHEAT" },
    target_fuel_leak = { base = "fuel_leak", label = "ПРОТЕЧКА БАКА", labelEn = "FUEL LEAK" },
    target_misfire   = { base = "misfire",   label = "ТРОИТ ДВИЖОК", labelEn = "MISFIRE" },
    target_freeze    = { base = "freeze",    label = "СТОПОР", labelEn = "FREEZE" },
    target_jump      = { base = "jump",      label = "ПРЫЖОК 2-3М", labelEn = "JUMP 2-3M" },
    target_trampoline = { base = "trampoline", label = "ТРАМПЛИН", labelEn = "RAMP" },
    target_break_panels = { base = "break_panels", label = "ОТВАЛ ПАНЕЛЕЙ", labelEn = "PANELS OFF" },
    target_fire      = { base = "fire",      label = "ПОДЖОГ", labelEn = "FIRE" },
    target_flat_tire = { base = "flat_tire", label = "ПРОКОЛ КОЛЕСА", labelEn = "FLAT TIRE" },
    derby_steal      = { base = "score_steal", label = "ОТЖАТЬ ОЧКИ", labelEn = "STEAL POINTS" },
    troll_boost      = { base = "boost",     label = "ВНЕЗАПНОЕ УСКОРЕНИЕ", labelEn = "SUDDEN BOOST" },
}
M._const.HARDCORE_PICKUPS = {
    "target_overheat", "target_fuel_leak", "target_misfire", "target_freeze", "target_jump",
    "target_trampoline", "target_break_panels", "target_fire", "target_flat_tire", "troll_boost",
    "night",
}

-- Dedicated derby pool: every row has at least one self and one targeted orb.
M._const.DERBY_PICKUPS = {
    "derby_rage",
    "target_freeze",
    "derby_repair",
    "derby_steal",
    "boost",
    "target_fire",
    "derby_time",
    "target_trampoline",
    "derby_armor",
    "target_flat_tire",
    "time_bonus",
}
-- Nitro was removed from normal buffs: a forward impulse without steering is a trap.
-- Joke orbs (cigarette/disco/confetti/honk) are no longer spawned in any normal
-- pool. Their handlers and POWERUP_META stay for old/live saves and remain
-- harmless if a server ever sends one directly.
-- field_repair no longer spawns in any pool: repairs go through the checkpoint
-- penalty flow instead. Its handler stays for old saves that still send it.
M._const.BUFF_TYPES = {
    "shield", "time_bonus", "freeze_leader", "clear_penalties", "refuel", "dynasty",
}
M._const.PICKUP_RADIUS = 2.2
-- Only show the floating powerup/debuff name when the driver is close enough.
M._const.POWERUP_LABEL_RADIUS = 250
local jokeEffects = { cigarette = 0, disco = 0, confetti = 0 }

M._const.DEBUFF_INFO = {
    fuel_leak = { title = "ПРОТЕЧКА БАКА", titleEn = "FUEL LEAK",
        desc = "Топливо вытекает на дорогу!", descEn = "Fuel is leaking onto the road!" },
    oil_burn  = { title = "МАСЛОЖОР", titleEn = "OIL BURN",
        desc = "Масло горит, температура быстро растёт!", descEn = "Oil is burning, temperature climbs fast!" },
    overheat  = { title = "ПЕРЕГРЕВ", titleEn = "OVERHEAT",
        desc = "Движок закипает!", descEn = "The engine is boiling!" },
    high_fuel = { title = "ЖОР БЕНЗИНА", titleEn = "FUEL GUZZLER",
        desc = "При газе топливо улетает в 3 раза быстрее!", descEn = "Throttle burns fuel 3x faster!" },
    misfire   = { title = "ТРОИТ ДВИЖОК", titleEn = "MISFIRE",
        desc = "Пропуски зажигания, мотор дёргается!", descEn = "Ignition misses, the engine stutters!" },
}

M._const.POWERUP_META = {
    -- Arcade buffs
    boost           = { label = "НИТРО БУСТ",     labelEn = "NITRO BOOST",     color = ColorF(0.2, 0.6, 1.0, 0.55) },
    shield          = { label = "ЩИТ (10с)",       labelEn = "SHIELD (10s)",       color = ColorF(0.2, 0.95, 0.6, 0.55) },
    time_bonus      = { label = "-5 СЕК",          labelEn = "-5 SEC",          color = ColorF(1.0, 0.85, 0.1, 0.55) },
    freeze_leader   = { label = "СТОПОР ЛИДЕРА",   labelEn = "FREEZE LEADER",   color = ColorF(0.55, 0.85, 1.0, 0.55) },
    field_repair    = { label = "ПОЛЕВОЙ РЕМОНТ",  labelEn = "FIELD REPAIR",  color = ColorF(0.3, 1.0, 0.3, 0.55) },
    swap_car        = { label = "СВАП-РУЛЕТКА",    labelEn = "CAR ROULETTE",    color = ColorF(0.85, 0.3, 1.0, 0.55) },
    clear_penalties = { label = "СНЯТЬ ШТРАФЫ",    labelEn = "CLEAR PENALTIES",    color = ColorF(0.95, 0.95, 0.95, 0.55) },
    cigarette       = { label = "СИГАРЕТКА",       labelEn = "CIGARETTE",       color = ColorF(0.7, 0.7, 0.7, 0.5) },
    disco           = { label = "ДИСКОТЕКА",       labelEn = "DISCO",       color = ColorF(0.9, 0.2, 0.9, 0.55) },
    confetti        = { label = "КОНФЕТТИ",        labelEn = "CONFETTI",        color = ColorF(1.0, 0.5, 0.8, 0.55) },
    honk            = { label = "БИ-БИП",          labelEn = "BEEP",          color = ColorF(1.0, 0.8, 0.2, 0.55) },
    -- Hardcore debuffs
    target_overheat  = { label = "ПОРЧА: ПЕРЕГРЕВ", labelEn = "SABOTAGE: OVERHEAT", color = ColorF(1.0, 0.2, 0.1, 0.6) },
    target_fuel_leak = { label = "ПОРЧА: ТЕЧКА",    labelEn = "SABOTAGE: LEAK",    color = ColorF(0.9, 0.2, 0.2, 0.6) },
    target_misfire   = { label = "ПОРЧА: ТРОИТ",    labelEn = "SABOTAGE: MISFIRE",    color = ColorF(0.8, 0.2, 0.5, 0.6) },
    target_freeze    = { label = "ПОРЧА: СТОПОР",   labelEn = "SABOTAGE: FREEZE",   color = ColorF(0.5, 0.8, 1.0, 0.6) },
    target_jump      = { label = "ПОРЧА: ПРЫЖОК",   labelEn = "SABOTAGE: JUMP",   color = ColorF(0.4, 0.7, 1.0, 0.6) },
    target_trampoline = { label = "ПОРЧА: ТРАМПЛИН", labelEn = "SABOTAGE: RAMP", color = ColorF(0.3, 0.9, 0.8, 0.6) },
    target_break_panels = { label = "ПОРЧА: ПАНЕЛИ", labelEn = "SABOTAGE: PANELS", color = ColorF(0.8, 0.3, 0.2, 0.6) },
    target_fire      = { label = "ПОРЧА: ПОДЖОГ",   labelEn = "SABOTAGE: FIRE",   color = ColorF(1.0, 0.35, 0.05, 0.7) },
    target_flat_tire = { label = "ПОРЧА: ПРОКОЛ",   labelEn = "SABOTAGE: FLAT",   color = ColorF(0.75, 0.1, 0.1, 0.65) },
    derby_rage       = { label = "ЯРОСТЬ x1.5",     labelEn = "RAGE x1.5",     color = ColorF(1.0, 0.25, 0.1, 0.65) },
    derby_repair     = { label = "РЕМОНТНЫЙ ЩИТ",   labelEn = "REPAIR SHIELD",   color = ColorF(0.2, 0.95, 0.45, 0.6) },
    derby_steal      = { label = "ОТЖАТЬ ОЧКИ",     labelEn = "STEAL POINTS",     color = ColorF(0.8, 0.2, 0.9, 0.65) },
    derby_time       = { label = "+30 ОЧКОВ ВРЕМЕНИ", labelEn = "+30 TIME POINTS", color = ColorF(1.0, 0.85, 0.1, 0.6) },
    derby_armor      = { label = "БРОНЯ 12с",       labelEn = "ARMOR 12s",       color = ColorF(0.45, 0.75, 1.0, 0.65) },
    troll_boost      = { label = "ПОРЧА: УСКОРЕНИЕ",labelEn = "SABOTAGE: BOOST",color = ColorF(0.3, 0.8, 1.0, 0.6) },
    night            = { label = "НОЧЬ",            labelEn = "NIGHT",            color = ColorF(0.1, 0.15, 0.35, 0.65) },
    jump             = { label = "ПРЫЖОК 2-3М",     labelEn = "JUMP 2-3M",     color = ColorF(0.4, 0.65, 1.0, 0.6) },
    trampoline       = { label = "ТРАМПЛИН 25°",    labelEn = "RAMP 25°",    color = ColorF(0.3, 0.9, 0.8, 0.6) },
    break_panels     = { label = "ОТВАЛ ПАНЕЛЕЙ",   labelEn = "PANELS OFF",   color = ColorF(0.8, 0.4, 0.2, 0.6) },
    refuel           = { label = "ДОЛИВ ТОПЛИВА",   labelEn = "REFUEL",   color = ColorF(0.2, 0.9, 0.4, 0.55) },
    fuel_leak       = { label = "ПРОТЕЧКА БАКА",   labelEn = "FUEL LEAK",   color = ColorF(0.95, 0.2, 0.15, 0.6) },
    oil_burn        = { label = "МАСЛОЖОР",        labelEn = "OIL BURN",        color = ColorF(0.85, 0.35, 0.05, 0.6) },
    overheat        = { label = "ПЕРЕГРЕВ",        labelEn = "OVERHEAT",        color = ColorF(1.0, 0.15, 0.05, 0.6) },
    high_fuel       = { label = "ЖОР БЕНЗИНА",     labelEn = "FUEL GUZZLER",     color = ColorF(0.9, 0.45, 0.1, 0.6) },
    misfire         = { label = "ТРОИТ ДВИЖОК",    labelEn = "MISFIRE",    color = ColorF(0.75, 0.15, 0.45, 0.6) },
    flat_tire       = { label = "ПРОКОЛ КОЛЕСА",   labelEn = "FLAT TIRE",   color = ColorF(0.6, 0.1, 0.1, 0.6) },
    fire            = { label = "ПОДЖОГ (10с)",    labelEn = "FIRE (10s)",    color = ColorF(1.0, 0.4, 0.05, 0.65) },
    dynasty         = { label = "ДИНАСТИЯ",        labelEn = "DYNASTY",        color = ColorF(0.9, 0.65, 0.2, 0.7) },
    mystery         = { label = "???",             labelEn = "???",             color = ColorF(0.75, 0.4, 1.0, 0.7) },
}

-- Pickup pictograms: a floating round sign with a neon glyph instead of the
-- old translucent spheres. Every glyph is a list of 2D strokes in [-0.55, 0.55]
-- icon units, drawn as short 3D tubes that face the local driver.
M._pickupGlyphMap = {
    boost = "bolt", derby_rage = "bolt", troll_boost = "bolt",
    shield = "shield", derby_armor = "shield",
    time_bonus = "clock", derby_time = "clock",
    freeze_leader = "snow", target_freeze = "snow",
    field_repair = "plus", derby_repair = "plus",
    clear_penalties = "check",
    swap_car = "swap", derby_steal = "swap",
    jump = "up", trampoline = "up", target_jump = "up", target_trampoline = "up",
    night = "moon", mystery = "question",
    flat_tire = "tire", target_flat_tire = "tire",
    fire = "flame", target_fire = "flame", overheat = "flame", target_overheat = "flame",
    fuel_leak = "drop", target_fuel_leak = "drop", oil_burn = "drop", high_fuel = "drop",
    refuel = "canister",
    misfire = "gear", target_misfire = "gear",
    break_panels = "warn", target_break_panels = "warn",
    cigarette = "star", disco = "star", confetti = "star", honk = "star", dynasty = "star",
}

M._pickupGlyphs = {
    bolt = { {0.18,0.55,-0.26,0.05}, {-0.26,0.05,0.2,0.05}, {0.2,0.05,-0.18,-0.55} },
    shield = {
        {-0.4,0.45,0.4,0.45}, {0.4,0.45,0.4,0.02}, {0.4,0.02,0.28,-0.28},
        {0.28,-0.28,0,-0.52}, {0,-0.52,-0.28,-0.28}, {-0.28,-0.28,-0.4,0.02},
        {-0.4,0.02,-0.4,0.45},
    },
    clock = {
        {0.46,0,0.325,0.325}, {0.325,0.325,0,0.46}, {0,0.46,-0.325,0.325},
        {-0.325,0.325,-0.46,0}, {-0.46,0,-0.325,-0.325}, {-0.325,-0.325,0,-0.46},
        {0,-0.46,0.325,-0.325}, {0.325,-0.325,0.46,0},
        {0,0,0,0.27}, {0,0,0.24,-0.05},
    },
    snow = {
        {-0.5,0,0.5,0}, {-0.25,0.43,0.25,-0.43}, {-0.25,-0.43,0.25,0.43},
        {-0.32,0, -0.22,0.1}, {0.32,0,0.22,-0.1},
    },
    plus = { {-0.46,0,0.46,0}, {0,-0.46,0,0.46} },
    swap = {
        {-0.45,0.18,0.4,0.18}, {0.2,0.38,0.4,0.18}, {0.2,-0.02,0.4,0.18},
        {-0.4,-0.18,0.45,-0.18}, {-0.2,-0.38,-0.4,-0.18}, {-0.2,0.02,-0.4,-0.18},
    },
    check = { {-0.45,0,-0.12,-0.35}, {-0.12,-0.35,0.48,0.4} },
    warn = {
        {-0.46,-0.38,0,0.46}, {0,0.46,0.46,-0.38}, {0.46,-0.38,-0.46,-0.38},
        {0,0.2,0,-0.06}, {0,-0.25,0,-0.31},
    },
    tire = {
        {0.44,0,0.311,0.311}, {0.311,0.311,0,0.44}, {0,0.44,-0.311,0.311},
        {-0.311,0.311,-0.44,0}, {-0.44,0,-0.311,-0.311}, {-0.311,-0.311,0,-0.44},
        {0,-0.44,0.311,-0.311}, {0.311,-0.311,0.44,0}, {-0.06,0,0.06,0},
    },
    drop = {
        {0,0.52,0.25,0.12}, {0.25,0.12,0.36,-0.12}, {0.36,-0.12,0.24,-0.4},
        {0.24,-0.4,0,-0.5}, {0,-0.5,-0.24,-0.4}, {-0.24,-0.4,-0.36,-0.12},
        {-0.36,-0.12,-0.25,0.12}, {-0.25,0.12,0,0.52},
    },
    -- Fuel canister: body outline, cap/handle and a cross mark.
    canister = {
        {-0.3,-0.4,0.3,-0.4}, {0.3,-0.4,0.3,0.3}, {0.3,0.3,-0.3,0.3}, {-0.3,0.3,-0.3,-0.4},
        {-0.12,0.3,-0.12,0.46}, {-0.12,0.46,0.18,0.46}, {0.18,0.46,0.18,0.3},
        {-0.12,-0.2,0.12,-0.2}, {0,-0.32,0,0.12},
    },
    flame = {
        {0,0.5,0.16,0.2}, {0.16,0.2,0.32,0}, {0.32,0,0.28,-0.28},
        {0.28,-0.28,0.1,-0.46}, {0.1,-0.46,-0.15,-0.48}, {-0.15,-0.48,-0.32,-0.3},
        {-0.32,-0.3,-0.34,-0.04}, {-0.34,-0.04,-0.18,0.14}, {-0.18,0.14,0,0.5},
    },
    gear = {
        {0.34,0,0.311,0.129}, {0.311,0.129,0.24,0.24}, {0.24,0.24,0.129,0.311},
        {0.129,0.311,0,0.34}, {0,0.34,-0.129,0.311}, {-0.129,0.311,-0.24,0.24},
        {-0.24,0.24,-0.311,0.129}, {-0.311,0.129,-0.34,0},
        {-0.34,0,-0.311,-0.129}, {-0.311,-0.129,-0.24,-0.24},
        {-0.24,-0.24,-0.129,-0.311}, {-0.129,-0.311,0,-0.34},
        {0,-0.34,0.129,-0.311}, {0.129,-0.311,0.24,-0.24},
        {0.24,-0.24,0.311,-0.129}, {0.311,-0.129,0.34,0},
        {0.34,0,0.52,0}, {-0.34,0,-0.52,0}, {0,0.34,0,0.52}, {0,-0.34,0,-0.52},
    },
    star = {
        {0,0.5,0,-0.5}, {-0.5,0,0.5,0}, {-0.28,-0.28,0.28,0.28}, {-0.28,0.28,0.28,-0.28},
    },
    moon = {
        {-0.18,0.48,-0.42,0.3}, {-0.42,0.3,-0.5,0}, {-0.5,0,-0.38,-0.32},
        {-0.38,-0.32,-0.12,-0.48}, {-0.12,-0.48,0.08,-0.36}, {0.08,-0.36,0.18,-0.1},
        {0.18,-0.1,0.14,0.18}, {0.14,0.18,-0.02,0.38}, {-0.02,0.38,-0.18,0.48},
    },
    question = {
        {-0.22,0.25,-0.12,0.42}, {-0.12,0.42,0.08,0.48}, {0.08,0.48,0.28,0.36},
        {0.28,0.36,0.3,0.14}, {0.3,0.14,0.12,-0.02}, {0.12,-0.02,0,-0.12},
        {0,-0.12,0,-0.24}, {0,-0.4,0,-0.46},
    },
    up = { {0,-0.46,0,0.46}, {-0.28,0.16,0,0.46}, {0.28,0.16,0,0.46} },
}

M._drawPickupGlyph = function(pu, meta, vp, colors)
    local pos = pu and pu.pos
    if not pos or not debugDrawer then return end
    local color = pu.color or meta.color
    local to = vp and vec3(vp.x - pos.x, vp.y - pos.y, 0) or vec3(0, 1, 0)
    if to:length() < 0.01 then to = vec3(0, 1, 0) else to:normalize() end
    local rx, ry = to.y, -to.x
    local cx, cy, cz = pos.x, pos.y, pos.z + 0.75
    -- Ground pad and a thin dark plaque facing the local driver.
    debugDrawer:drawCylinder(vec3(pos.x, pos.y, pos.z - 0.95),
        vec3(pos.x, pos.y, pos.z - 0.88), 1.2, color)
    debugDrawer:drawCylinder(vec3(cx - to.x * 0.04, cy - to.y * 0.04, cz),
        vec3(cx + to.x * 0.04, cy + to.y * 0.04, cz), 1.06, colors.pickupPlaque)
    local key = M._pickupGlyphMap[pu.type]
    if not key then
        key = (tostring(pu.type or ""):sub(1, 7) == "target_") and "warn" or "star"
    end
    local strokes = M._pickupGlyphs[key] or M._pickupGlyphs.star
    local scale = 0.98
    for _, s in ipairs(strokes) do
        local ax, ay = cx + rx * s[1] * scale, cy + ry * s[1] * scale
        local bx, by = cx + rx * s[3] * scale, cy + ry * s[3] * scale
        debugDrawer:drawCylinder(vec3(ax, ay, cz + s[2] * scale),
            vec3(bx, by, cz + s[4] * scale), 0.105, color)
    end
end

-- Mystery sphere: the colour is random per orb and never reveals the effect.
M._mysteryColor = function()
    local palette = {
        ColorF(0.95, 0.25, 0.55, 0.7),
        ColorF(0.25, 0.85, 0.95, 0.7),
        ColorF(0.55, 0.95, 0.3, 0.7),
        ColorF(1.0, 0.75, 0.2, 0.7),
        ColorF(0.8, 0.35, 1.0, 0.7),
        ColorF(1.0, 0.45, 0.2, 0.7),
        ColorF(0.3, 0.55, 1.0, 0.7),
        ColorF(0.95, 0.9, 0.3, 0.7),
    }
    return palette[math.random(1, #palette)]
end

M._mysteryEffects = {
    "boost", "shield", "time_bonus", "clear_penalties", "refuel", "dynasty",
    "night",
    "fuel_leak", "oil_burn", "overheat", "high_fuel", "misfire",
    "flat_tire", "fire", "break_panels", "jump", "trampoline",
    -- Real sabotage rolls: the bag in applyPowerup draws without replacement,
    -- so the wheel can hand out targeted debuffs as well as buffs.
    "target_overheat", "target_fuel_leak", "target_misfire", "target_freeze",
    "target_jump", "target_trampoline", "target_break_panels", "target_fire",
    "target_flat_tire", "troll_boost",
}

-- Draw one effect: skip anything that just happened locally and anything
-- another player has recently rolled (temporary penalty), refill the bag when
-- it runs out.
M._mysteryDraw = function()
    local list = M._mysteryEffects
    if not list or #list == 0 then return nil end
    M._mysteryRecent = M._mysteryRecent or {}
    M._mysteryPenalty = M._mysteryPenalty or {}
    local now = os.clock()
    local blocked = {}
    for _, recent in ipairs(M._mysteryRecent) do blocked[recent] = true end
    for eff, untilAt in pairs(M._mysteryPenalty) do
        if (tonumber(untilAt) or 0) > now then
            blocked[eff] = true
        else
            M._mysteryPenalty[eff] = nil
        end
    end
    local bag = M._mysteryBag
    if not bag or #bag == 0 then
        local seed = math.floor((os.time() or 0) * 1000 + (os.clock() or 0) * 100000)
        bag = M._mysteryBagForSeed(seed)
        M._mysteryBag = bag
    end
    local idx = nil
    for i = 1, #bag do
        if not blocked[bag[i]] then idx = i; break end
    end
    if not idx then idx = 1 end
    local eff = table.remove(bag, idx)
    if not eff then return nil end
    table.insert(M._mysteryRecent, 1, eff)
    while #M._mysteryRecent > 4 do table.remove(M._mysteryRecent) end
    return eff
end
M._mysterySoundDuration = 5.0
M._mysteryPenaltySeconds = 30

-- Penalty map: effect id -> os.clock() expiry. Effects recently rolled by any
-- player are skipped for other players for a short window so several racers
-- do not all receive the same effect in a row.
M._mysteryPenalty = {}

M._penalizeMysteryEffect = function(eff, seconds)
    if not eff or eff == "" then return end
    M._mysteryPenalty = M._mysteryPenalty or {}
    local t = tonumber(seconds) or M._mysteryPenaltySeconds or 30
    if t < 1 then t = 1 elseif t > 120 then t = 120 end
    local untilAt = (os.clock() or 0) + t
    if untilAt > (tonumber(M._mysteryPenalty[eff]) or 0) then
        M._mysteryPenalty[eff] = untilAt
    end
end

M._markMysteryUsed = function(eff)
    if not eff then return end
    M._penalizeMysteryEffect(eff, M._mysteryPenaltySeconds)
    if TriggerServerEvent then
        pcall(TriggerServerEvent, "ke_mystery_used", eff)
    end
end

function M.ke_mystery_penalty(raw)
    local kind, seconds = tostring(raw or ""):match("^([%w_]+)|?([%d%.]*)$")
    if kind and kind ~= "" and kind ~= "mystery" then
        M._penalizeMysteryEffect(kind, tonumber(seconds) or M._mysteryPenaltySeconds)
    end
end

-- Build the mystery bag deterministically from the race seed, so every client
-- in the same race sees the same effect order (and a different order next race).
M._mysteryBagForSeed = function(seed)
    local state = math.floor(math.abs(tonumber(seed) or 1)) % 2147483647
    if state < 1 then state = 1 end
    local bag = {}
    for i = 1, #M._mysteryEffects do bag[i] = M._mysteryEffects[i] end
    for i = #bag, 2, -1 do
        state = (state * 48271) % 2147483647
        local j = (state % i) + 1
        bag[i], bag[j] = bag[j], bag[i]
    end
    return bag
end
-- Repair usage from the start line: two grid resets, then disqualification.
M._repairStartChances = 0
M._repairChancesSeed = nil
M._mysteryBagSeed = nil

M._playMysterySound = function()
    local file = nil
    for _, candidate in ipairs(M._mysteryTrackFiles) do
        file = M._audio.findSoundFile(candidate)
        if file then break end
    end
    if not file then return false end
    local ok, id = pcall(function()
        -- AudioMusic is the 2D bus, so the wheel is audible in the cockpit too.
        return Engine.Audio.createSource("AudioMusic", file)
    end)
    if not ok or not id or id == 0 then return false end
    local snd = nil
    pcall(function() snd = scenetree.findObjectById(id) end)
    if not snd then
        pcall(function() Engine.Audio.deleteSource(id) end)
        return false
    end
    local started = pcall(function()
        if type(snd.setVolume) == "function" then snd:setVolume(1.0) end
        snd:play(0)
    end)
    if not started then
        pcall(function() Engine.Audio.deleteSource(id) end)
        return false
    end
    M._mysterySoundId = id
    return true
end

M._stopMysterySound = function()
    local id = M._mysterySoundId
    M._mysterySoundId = nil
    if not id then return end
    pcall(function()
        local snd = scenetree.findObjectById(id)
        if snd and type(snd.stop) == "function" then snd:stop(-1) end
        if Engine and Engine.Audio and Engine.Audio.deleteSource then
            Engine.Audio.deleteSource(id)
        end
    end)
end

-- Cancel a wheel that is still spinning (recovery ke_prepare, stop, or a new
-- race). Clears the pending effect as well, so a stale roll cannot fire after
-- the widget was hidden, and always tears the AudioMusic source down.
M._cancelMysteryWheel = function()
    M._mysteryAt = nil
    M._mysteryEffect = nil
    M._mysteryToken = nil
    if M._stopMysterySound then M._stopMysterySound() end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMystery", { show = false })
        end
    end)
end

-- Field repair needs to know automatic vs manual. The gearbox type lives in
-- vehicle Lua, so ask the vehicle and send the result back through GELua.
M._gearboxType = ""
function M.setGearboxType(t)
    M._gearboxType = tostring(t or "")
end

M._queryGearboxType = function()
    local veh = be and be:getPlayerVehicle(0)
    if not veh or not veh.queueLuaCommand then return end
    veh:queueLuaCommand([[
        local gb = powertrain and powertrain.getDevice and powertrain.getDevice("gearbox")
        local t = gb and gb.type or ""
        if obj and obj.queueGameEngineLua then
            obj:queueGameEngineLua("if extensions and extensions.kunetskaEvents and extensions.kunetskaEvents.setGearboxType then extensions.kunetskaEvents.setGearboxType('" .. tostring(t) .. "') end")
        end
    ]])
end

-- ---- Temporary fire debuff ------------------------------------------------
-- Vehicle-side API from lua/vehicle/fire.lua:
--   fire.igniteVehicle()      -- every flammable node -> max temperature
--   fire.extinguishVehicle()  -- nodes back to ambient, flames killed
-- Mod cars without any flashPoint nodes have nothing to ignite, so the call
-- is a safe no-op there. extinguishVehicleSlowly() is deliberately NOT used:
-- it zeroes chemEnergy permanently and later fire pickups would do nothing.
M._const.FIRE_DURATION = 10
local fireTimeLeft = 0

local function setPlayerVehicleFire(ignite)
    local veh = be and be:getPlayerVehicle(0)
    if not (veh and veh.queueLuaCommand) then return end
    pcall(function()
        if ignite then
            veh:queueLuaCommand([[
                if fire then
                    if fire.igniteVehicle then
                        fire.igniteVehicle()
                    elseif fire.igniteRandomNode then
                        for _ = 1, 3 do fire.igniteRandomNode() end
                    end
                end
            ]])
        else
            veh:queueLuaCommand([[
                if fire and fire.extinguishVehicle then fire.extinguishVehicle() end
            ]])
        end
    end)
end

local function updateFireDebuff(dt)
    if fireTimeLeft <= 0 then return end
    fireTimeLeft = fireTimeLeft - dt
    if fireTimeLeft <= 0 then
        fireTimeLeft = 0
        setPlayerVehicleFire(false)
    end
end

local function clearPowerups()
    powerups = {}
    M._race.powerupSeed = nil
    M._rt.shieldTimer = 0
    pickupClaimCooldown = 0
    jokeEffects.cigarette = 0
    jokeEffects.disco = 0
    jokeEffects.confetti = 0
    activeDebuffs = {}
    debuffTimer = 0
    M._rt.raceDistance = 0
    nextDebuffDistance = 0
    M._rt.lastDistancePos = nil
    M._rt.pendingRepairVel = nil
    M._rt.pendingRepairTimer = 0
    -- Race stop/prepare must never leave the car burning forever.
    if fireTimeLeft > 0 then
        fireTimeLeft = 0
        setPlayerVehicleFire(false)
    end
end

-- ================= BLOCKED / GATED ROAD FILTER =================
-- Maps like North Cascades contain road arms closed by static barriers
-- (map exit) and private/gated links. BeamNG's road graph still connects
-- them, so the stock planner can route through a barrier. Build a cached
-- map-wide view: barrier-blocked edges, gated/private links and the main
-- connected road component.
M._barrierPtsCache = nil
M._blockedGraphCache = nil

M._edgePairKey = function(a, b)
    local sa, sb = tostring(a), tostring(b)
    if sa <= sb then return sa .. "|" .. sb end
    return sb .. "|" .. sa
end

M._mapCacheKey = function(mapData)
    local level = ""
    pcall(function()
        if getMissionFilename then level = tostring(getMissionFilename() or "") end
    end)
    if level == "" and mapData then
        level = tostring(mapData.name or mapData.path or mapData.levelName or "")
    end
    return level .. "|" .. tostring(mapData and mapData.nodes or "")
end

-- map.lua convertToSingleSided() leaves each edge in only one endpoint's
-- links table (the outNode points back to its inNode), while map.getGraphpath
-- stays bidirectional. Every picker/builder here needs undirected roads, so
-- normalize both layouts (single- and double-sided) into one cached adjacency
-- with one entry per undirected edge and a pair-keyed link lookup.
M._roadGraphCache = nil
M._roadGraph = function(mapData)
    mapData = mapData or (map and map.getMap and map.getMap() or nil)
    if not mapData or not mapData.nodes then return nil end
    local key = M._mapCacheKey(mapData)
    local cache = M._roadGraphCache
    if cache and cache.key == key and cache.mapData == mapData then return cache end
    local nodes = mapData.nodes
    local byPair = {}
    for id, node in pairs(nodes) do
        if node and node.pos and node.links then
            for nb, link in pairs(node.links) do
                if nb ~= id then
                    local pk = M._edgePairKey(id, nb)
                    local prev = byPair[pk]
                    if not prev then
                        byPair[pk] = { a = id, b = nb, link = link }
                    else
                        local oldD = tonumber(prev.link and prev.link.drivability) or -1
                        local newD = tonumber(link and link.drivability) or -1
                        if newD > oldD then prev.link = link end
                    end
                end
            end
        end
    end
    local adj, links = {}, {}
    for pk, edge in pairs(byPair) do
        links[pk] = edge.link
        local la = adj[edge.a]
        if not la then la = {}; adj[edge.a] = la end
        la[#la + 1] = { id = edge.b, link = edge.link }
        local lb = adj[edge.b]
        if not lb then lb = {}; adj[edge.b] = lb end
        lb[#lb + 1] = { id = edge.a, link = edge.link }
    end
    for _, list in pairs(adj) do
        table.sort(list, function(a, b) return tostring(a.id) < tostring(b.id) end)
    end
    local rg = { key = key, mapData = mapData, adj = adj, links = links }
    M._roadGraphCache = rg
    return rg
end

M._barrierPoints = function(mapData)
    local key = M._mapCacheKey(mapData)
    local cache = M._barrierPtsCache
    if cache and cache.key == key then return cache.pts end
    local pts = {}
    pcall(function()
        if not (scenetree and scenetree.findClassObjects and scenetree.findObject) then return end
        local names = scenetree.findClassObjects("TSStatic")
        if not names then return end
        for _, objName in ipairs(names) do
            local obj = scenetree.findObject(objName)
            if obj then
                local shape = nil
                pcall(function()
                    if obj.getField then shape = obj:getField("shapeName", 0) end
                end)
                if not shape or shape == "" then
                    pcall(function() shape = obj.shapeName end)
                end
                shape = tostring(shape or ""):lower()
                if shape ~= "" and (shape:find("barrier", 1, true)
                    or shape:find("barricade", 1, true)
                    or shape:find("roadblock", 1, true)
                    or shape:find("s_metal_fence", 1, true)) then
                    local okP, pos = pcall(function() return obj:getPosition() end)
                    if (not okP or not pos) then
                        pcall(function() pos = obj.position end)
                    end
                    if pos and pos.x then
                        pts[#pts + 1] = { x = pos.x, y = pos.y, z = pos.z }
                    end
                end
            end
        end
    end)
    M._barrierPtsCache = { key = key, pts = pts }
    return pts
end

M._barrierGrid = function(pts, cs)
    local grid = {}
    for _, p in ipairs(pts or {}) do
        local key = string.format("%d|%d", math.floor(p.x / cs), math.floor(p.y / cs))
        local list = grid[key]
        if not list then list = {}; grid[key] = list end
        list[#list + 1] = p
    end
    return grid
end

M._barrierBlocksEdge = function(ax, ay, az, bx, by, bz, grid, cs)
    local dx, dy = bx - ax, by - ay
    local len = math.sqrt(dx * dx + dy * dy)
    if len < 0.5 then return false end
    local ux, uy = dx / len, dy / len
    local x0 = math.floor((math.min(ax, bx) - 12) / cs)
    local x1 = math.floor((math.max(ax, bx) + 12) / cs)
    local y0 = math.floor((math.min(ay, by) - 12) / cs)
    local y1 = math.floor((math.max(ay, by) + 12) / cs)
    local midZ = (az + bz) * 0.5
    local bins = {}
    for gx = x0, x1 do
        for gy = y0, y1 do
            local list = grid[string.format("%d|%d", gx, gy)]
            if list then
                for _, p in ipairs(list) do
                    if math.abs(p.z - midZ) <= 8 then
                        local rx, ry = p.x - ax, p.y - ay
                        local s = rx * ux + ry * uy
                        if s >= -6 and s <= len + 6 then
                            local lat = math.abs(rx * uy - ry * ux)
                            if lat <= 18 then
                                local k = math.floor(s / 4)
                                local b = bins[k]
                                if not b then
                                    bins[k] = { mn = lat, mx = lat, cnt = 1 }
                                else
                                    if lat < b.mn then b.mn = lat end
                                    if lat > b.mx then b.mx = lat end
                                    b.cnt = b.cnt + 1
                                end
                            end
                        end
                    end
                end
            end
        end
    end
    for _, b in pairs(bins) do
        if b.cnt >= 2 and (b.mx - b.mn) >= 4.0 then return true end
    end
    return false
end

M._blockedGraph = function()
    local mapData = map and map.getMap and map.getMap() or nil
    if not mapData or not mapData.nodes then return nil end
    local key = M._mapCacheKey(mapData)
    local cache = M._blockedGraphCache
    if cache and cache.key == key and cache.mapData == mapData then return cache end
    local rg = M._roadGraph(mapData)
    if not rg then return nil end
    local blockedEdges = {}
    local blockedPairs = {}
    local gp = map and map.getGraphpath and map.getGraphpath() or nil
    local graph = gp and gp.graph or nil
    local barrierPts = M._barrierPoints(mapData)
    if graph and #barrierPts > 0 then
        local cs = 32
        local bgrid = M._barrierGrid(barrierPts, cs)
        local ngrid = {}
        for nid in pairs(graph) do
            local p = gp.positions and gp.positions[nid] or (mapData.nodes[nid] and mapData.nodes[nid].pos)
            if p and p.x then
                local gkey = string.format("%d|%d", math.floor(p.x / cs), math.floor(p.y / cs))
                local list = ngrid[gkey]
                if not list then list = {}; ngrid[gkey] = list end
                list[#list + 1] = { id = nid, x = p.x, y = p.y, z = p.z }
            end
        end
        local tested = {}
        for _, bp in ipairs(barrierPts) do
            local cx = math.floor(bp.x / cs)
            local cy = math.floor(bp.y / cs)
            for gx = cx - 1, cx + 1 do
                for gy = cy - 1, cy + 1 do
                    local nodes = ngrid[string.format("%d|%d", gx, gy)]
                    if nodes then
                        for _, n in ipairs(nodes) do
                            local dx, dy = n.x - bp.x, n.y - bp.y
                            if math.abs(n.z - bp.z) <= 10 and dx * dx + dy * dy <= cs * cs then
                                local links = graph[n.id]
                                if links then
                                    for nb, ed in pairs(links) do
                                        if not tested[ed] then
                                            tested[ed] = true
                                            local a = gp.positions[ed.inNode or n.id]
                                            local b = gp.positions[ed.outNode or nb]
                                            if a and b and M._barrierBlocksEdge(
                                                a.x, a.y, a.z, b.x, b.y, b.z, bgrid, cs) then
                                                blockedEdges[ed] = true
                                                blockedPairs[M._edgePairKey(ed.inNode or n.id,
                                                    ed.outNode or nb)] = true
                                            end
                                        end
                                    end
                                end
                            end
                        end
                    end
                end
            end
        end
    end
    if graph and mapData.nodes then
        for nid, links in pairs(graph) do
            if mapData.nodes[nid] then
                for nb, ed in pairs(links) do
                    if ed then
                        local ml = rg.links[M._edgePairKey(nid, nb)]
                        local driv = tonumber(ml and ml.drivability) or 0
                        if driv >= 0.05 and (ml.gatedRoad or ml.gated
                            or ml.type == "private"
                            or blockedPairs[M._edgePairKey(nid, nb)]) then
                            blockedEdges[ed] = true
                        end
                    end
                end
            end
        end
    end
    local mainNodes = {}
    local nodes = mapData.nodes
    local visited = {}
    local bestSize = 0
    local filterComponents = false
    for startId, startNode in pairs(nodes) do
        if not visited[startId] and startNode and startNode.pos then
            local comp = {}
            local stack = { startId }
            visited[startId] = true
            while #stack > 0 do
                local id = table.remove(stack)
                comp[#comp + 1] = id
                local list = rg.adj[id]
                if list then
                    for _, edge in ipairs(list) do
                        local nbId, link = edge.id, edge.link
                        local driv = tonumber(link and link.drivability) or 0
                        if driv >= 0.05 and (link.gatedRoad or link.gated
                            or link.type == "private"
                            or blockedPairs[M._edgePairKey(id, nbId)]) then
                            filterComponents = true
                        end
                        if not visited[nbId] and nodes[nbId] and nodes[nbId].pos then
                            if driv >= 0.05 and not (link.gatedRoad or link.gated
                                or link.type == "private")
                                and not blockedPairs[M._edgePairKey(id, nbId)] then
                                visited[nbId] = true
                                stack[#stack + 1] = nbId
                            end
                        end
                    end
                end
            end
            if #comp > bestSize then
                bestSize = #comp
                mainNodes = {}
                for _, id in ipairs(comp) do mainNodes[id] = true end
            end
        end
    end
    local result = {
        key = key,
        mapData = mapData,
        blockedEdges = blockedEdges,
        blockedPairs = blockedPairs,
        mainNodes = mainNodes,
        mainCount = bestSize,
        filterComponents = filterComponents,
    }
    M._blockedGraphCache = result
    return result
end

M._zCache = nil

M._nodeHeightOk = function(cg, nodeId, node)
    if not node or not node.pos then return false end
    local cache = M._zCache
    local key = (cg and cg.key) or ""
    if not cache or cache.key ~= key then
        cache = { key = key, ok = {}, bad = {} }
        M._zCache = cache
    end
    if cache.bad[nodeId] then return false end
    if cache.ok[nodeId] then return true end
    local ok = true
    local h = nil
    pcall(function()
        local terrain = core_terrain
        if not terrain and extensions then terrain = extensions.core_terrain end
        if terrain and terrain.getTerrainHeight then
            h = terrain.getTerrainHeight(vec3(node.pos.x, node.pos.y, 0))
        end
    end)
    if type(h) ~= "number" then
        pcall(function()
            if be and be.getSurfaceHeightBelow then
                h = be:getSurfaceHeightBelow(vec3(node.pos.x, node.pos.y, 10000))
            end
        end)
    end
    if type(h) == "number" then
        -- AI-only placeholder roads can sit at z=0 far below the terrain
        -- (North Cascades road_east_end). Keep bridges/tunnels, drop those.
        if math.abs(node.pos.z - h) > 300 then ok = false end
    end
    if ok then cache.ok[nodeId] = true else cache.bad[nodeId] = true end
    return ok
end

M._nodeAllowed = function(cg, nodeId, node)
    if node and not M._nodeHeightOk(cg, nodeId, node) then
        return false
    end
    if not cg or not cg.filterComponents or not cg.mainNodes
        or (cg.mainCount or 0) == 0 then
        return true
    end
    return cg.mainNodes[nodeId] == true
end

M._noComponentCg = function(cg)
    if not cg then return nil end
    -- Keep barrier pairs and the height-cache key, but do not drop roads
    -- outside the largest connected component (rally dirt islands).
    return { key = cg.key, blockedPairs = cg.blockedPairs }
end

M._isOpenRoadLink = function(link, a, b, cg)
    if not link then return false end
    if (tonumber(link.drivability) or 0) < 0.05 then return false end
    if link.gatedRoad or link.gated or link.type == "private" then return false end
    if cg and cg.blockedPairs and cg.blockedPairs[M._edgePairKey(a, b)] then return false end
    return true
end

-- Map edges use inNode -> outNode as the legal direction for one-way roads
-- (graphpath penalises traversal into inNode). Synthetic tests omit these
-- fields and are treated as bidirectional.
M._linkAllowsTravel = function(link, fromId, toId)
    if not link or not link.oneWay then return true end
    if link.inNode == nil or link.outNode == nil then return true end
    return tostring(link.inNode) == tostring(fromId)
        and tostring(link.outNode) == tostring(toId)
end

-- Build the actual road route start -> finish with the game's route planner.
-- Returns {{pos=vec3, dist=meters}, ...}, totalLength.
local function buildRoutePath(startPos, fPos)
    local path = nil
    pcall(function()
        local rp = core_groundMarkers and core_groundMarkers.routePlanner
        if rp and rp.setupPathMulti then
            if rp.setRouteParams then
                if M._raceFormatKey == "rally" then
                    if M._rallySurface == "asphalt" then
                        -- Asphalt rally: penalise dirt roads below the cutoff.
                        rp:setRouteParams(0.75, nil, 1, 25)
                    else
                        -- Gravel rally: penalise asphalt above the cutoff.
                        rp:setRouteParams(0.75, nil, 25, 1)
                    end
                else
                    rp:setRouteParams(nil, nil, nil, nil, nil, nil)
                end
            end
            local cg = M._blockedGraph and M._blockedGraph() or nil
            local gp = map and map.getGraphpath and map.getGraphpath() or nil
            local savedLens = nil
            if gp and gp.graph and cg then
                savedLens = {}
                local seen = {}
                for _, links in pairs(gp.graph) do
                    for _, ed in pairs(links) do
                        if ed and not seen[ed] then
                            seen[ed] = true
                            local gated = ed.gated and (ed.gated == true
                                or (tonumber(ed.gated) or 0) > 0)
                            if gated or cg.blockedEdges[ed] then
                                savedLens[#savedLens + 1] = { ed = ed, len = ed.len }
                                ed.len = (tonumber(ed.len) or 1e6) + 1e8
                            end
                        end
                    end
                end
            end
            local okRun = pcall(function() rp:setupPathMulti({ startPos, fPos }) end)
            if savedLens then
                for _, s in ipairs(savedLens) do s.ed.len = s.len end
            end
            if okRun then path = rp.path end
        end
    end)
    if not path or #path < 2 then return nil end

    local points = {}
    for i = 1, #path do
        local e = path[i]
        local p = e and (e.pos or e) or nil
        if p and p.x then
            points[#points + 1] = vec3(p.x, p.y, p.z)
        end
    end
    if #points < 2 then return nil end

    -- The route planner may return target -> start; normalise to start -> target.
    if points[1]:distance(fPos) < points[1]:distance(startPos) then
        local reversed = {}
        for i = #points, 1, -1 do reversed[#reversed + 1] = points[i] end
        points = reversed
    end

    local route = {}
    local total = 0
    for i = 1, #points do
        if i > 1 then total = total + points[i]:distance(points[i - 1]) end
        route[i] = { pos = points[i], dist = total }
    end
    if total < 50 then return nil end
    return route, total
end

-- Heading for the start grid. The route planner path is normalised to
-- start -> finish, so the first meaningful route segment is the real race
-- direction. Server dx/dy is only a fallback when no route is available.
local function routeForwardDirection(startPos, fPos, route, serverDx, serverDy)
    local dir = nil
    if route and #route >= 2 and startPos then
        -- First real segment of the route: consecutive route points give the
        -- road direction. This works for ring loops too (start = finish, so
        -- the old startPos -> route[2] connector was wrong).
        for i = 2, #route do
            local seg = route[i].pos - route[i - 1].pos
            seg.z = 0
            if seg:length() >= 5 then
                dir = seg
                break
            end
        end
        if not dir then
            local seg = route[#route].pos - route[1].pos
            seg.z = 0
            if seg:length() >= 0.1 then dir = seg end
        end
    end

    if not dir then
        -- No route: use the incoming road direction from the server, but flip
        -- it if it points away from the finish (the original bug).
        dir = vec3(serverDx or 0, serverDy or 0, 0)
        if dir:length() < 0.01 then
            if startPos and fPos then
                dir = fPos - startPos
                dir.z = 0
            end
        else
            dir:normalize()
            if startPos and fPos then
                local toFinish = fPos - startPos
                toFinish.z = 0
                if toFinish:length() > 50 and dir:dot(toFinish) < 0 then
                    dir = -dir
                end
            end
        end
    end

    if not dir or dir:length() < 0.01 then return nil end
    dir:normalize()
    return dir
end

local function pointAtDistance(route, dist)
    if not route or #route == 0 then return nil end
    if dist <= 0 then
        local p = route[1].pos
        return vec3(p.x, p.y, p.z)
    end
    for i = 2, #route do
        local a, b = route[i - 1], route[i]
        if b.dist >= dist then
            local seg = b.dist - a.dist
            local t = (seg > 0) and ((dist - a.dist) / seg) or 0
            return a.pos + (b.pos - a.pos) * t
        end
    end
    local p = route[#route].pos
    return vec3(p.x, p.y, p.z)
end

local function nearestRoadHalfWidth(pos)
    local half = 4.0
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        local best = 1e9
        for _, node in pairs(mapData.nodes) do
            if node.pos then
                local p = vec3(node.pos.x, node.pos.y, node.pos.z)
                local d = p:distance(pos)
                if d < best and d < 35 then
                    best = d
                    half = math.max(2.5, math.min(7.0, node.radius or 4.0))
                end
            end
        end
    end)
    return half
end

local function pickPickupType(mode, row, slot, isDerby)
    -- Draw from a per-race shuffled deck. All clients seed the deck from the
    -- same race seed, so the order is identical for everyone but different
    -- from race to race (the old fixed modulo cycle repeated every race).
    local function draw(key, fallback)
        local decks = M._pickupDecks
        if not decks or not decks[key] or #decks[key] == 0 then
            return fallback[((row * 3 + slot - 1) % #fallback) + 1]
        end
        local posKey = key .. "Pos"
        local pos = decks[posKey] or 1
        local value = decks[key][pos]
        decks[posKey] = (pos % #decks[key]) + 1
        return value
    end

    if isDerby then
        return draw("derby", M._const.DERBY_PICKUPS)
    end
    if mode == "mystery" then
        return "mystery"
    end
    if mode == "hardcore" then
        return draw("hardcore", M._const.HARDCORE_PICKUPS)
    elseif mode == "arcade" then
        return draw("buff", M._const.BUFF_TYPES)
    end
    -- Mixed: each row always has at least one buff and one debuff, plus a
    -- random third slot, so the player can actually choose while driving.
    local buffSlot = (row % 2 == 0) and 2 or 1
    local debuffSlot = (buffSlot == 1) and 2 or 1
    if slot == buffSlot then
        return draw("buff", M._const.BUFF_TYPES)
    elseif slot == debuffSlot then
        return draw("hardcore", M._const.HARDCORE_PICKUPS)
    else
        return (math.random(1, 2) == 1) and draw("buff", M._const.BUFF_TYPES) or draw("hardcore", M._const.HARDCORE_PICKUPS)
    end
end

local function generatePowerupsAlongRoute(startPos, fPos, seed, mode, route, routeLen, isDerby, lap)
    powerups = {}
    if not startPos or not fPos then return end
    local lapNo = tonumber(lap)
    local idPrefix = (lapNo and lapNo > 1) and (tostring(math.floor(lapNo)) .. ":") or ""

    -- All clients use the same race seed, so this shuffle produces the same
    -- sphere order for everyone in the race, but a different order next race.
    local function buildPickupDecks(seedValue)
        math.randomseed(tonumber(seedValue) or os.time())
        local function shuffled(list)
            local out = {}
            for i = 1, #list do out[i] = list[i] end
            for i = #out, 2, -1 do
                local j = math.random(1, i)
                out[i], out[j] = out[j], out[i]
            end
            return out
        end
        M._pickupDecks = {
            buff = shuffled(M._const.BUFF_TYPES),
            hardcore = shuffled(M._const.HARDCORE_PICKUPS),
            derby = shuffled(M._const.DERBY_PICKUPS),
            buffPos = 1,
            hardcorePos = 1,
            derbyPos = 1,
        }
    end

    route = route or buildRoutePath(startPos, fPos)
    routeLen = routeLen or (route and route[#route].dist) or 0
    if route and #route >= 2 and routeLen > 250 then
        local rows = (mode == "mixed") and 6 or 5
        local from = math.min(200, routeLen * 0.25)
        local to = math.max(from + 50, routeLen - 120)
        rows = math.min(rows, math.max(1, math.floor((to - from) / 160)))
        buildPickupDecks(seed)
        local nextId = 1
        local cell = (to - from) / rows
        for row = 1, rows do
            local d = from + cell * (row - 0.5)
            if lapNo then
                -- Ring laps: shift each row deterministically within its own
                -- cell so every lap has new positions while all clients on the
                -- same lap build the identical layout.
                d = d + (math.random() - 0.5) * cell * 0.6
                if d < from then d = from elseif d > to then d = to end
            end
            local p = pointAtDistance(route, d)
            if p then
                local a = pointAtDistance(route, math.max(0, d - 12)) or p
                local b = pointAtDistance(route, d + 12) or p
                local dir = b - a
                dir.z = 0
                if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
                local right = vec3(dir.y, -dir.x, 0)
                local halfWidth = nearestRoadHalfWidth(p)
                for slot = 1, 3 do
                    local offset = (slot - 2) * halfWidth * 0.72
                    local t = pickPickupType(mode, row, slot, isDerby)
                    local pos = vec3(p.x + right.x * offset, p.y + right.y * offset, p.z + 1.0)
                    local puId = nextId
                    if idPrefix ~= "" then puId = idPrefix .. tostring(nextId) end
                    local pu = { id = puId, type = t, pos = pos, active = true }
                    if t == "mystery" then pu.color = M._mysteryColor() end
                    powerups[#powerups + 1] = pu
                    nextId = nextId + 1
                end
            end
        end
        if #powerups > 0 then return end
    end

    local nodesList = {}
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        local rg = M._roadGraph and M._roadGraph(mapData) or nil
        local totalDist = startPos:distance(fPos)
        local mid = (startPos + fPos) * 0.5
        local maxR = math.max(400, totalDist * 0.65)
        for nodeId, node in pairs(mapData.nodes) do
            if node.pos and rg then
                local okDr = false
                for _, edge in ipairs(rg.adj[nodeId] or {}) do
                    if edge.link and (edge.link.drivability or 0) >= 0.35 then okDr = true break end
                end
                if okDr then
                    local p = vec3(node.pos.x, node.pos.y, node.pos.z)
                    if p:distance(mid) <= maxR and p:distance(startPos) > 200 and p:distance(fPos) > 120 then
                        nodesList[#nodesList + 1] = p
                    end
                end
            end
        end
    end)
    if #nodesList == 0 then return end
    -- pairs() iteration order is not stable, so sort first: every client must
    -- generate the same powerup layout for the same seed.
    table.sort(nodesList, function(a, b)
        if a.x ~= b.x then return a.x < b.x end
        if a.y ~= b.y then return a.y < b.y end
        return a.z < b.z
    end)
    buildPickupDecks(seed)
    local rows = math.min((mode == "mixed") and 6 or 5, #nodesList)
    -- Deterministic shuffle so we never place two rows on the same node.
    local pool = {}
    for i = 1, #nodesList do pool[i] = nodesList[i] end
    for i = #pool, 2, -1 do
        local j = math.random(1, i)
        pool[i], pool[j] = pool[j], pool[i]
    end
    local dir = fPos - startPos
    dir.z = 0
    if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
    local right = vec3(dir.y, -dir.x, 0)
    local nextId = 1
    for row = 1, rows do
        local p = pool[row]
        local halfWidth = nearestRoadHalfWidth(p)
        for slot = 1, 3 do
            local offset = (slot - 2) * halfWidth * 0.72
            local pos = vec3(p.x + right.x * offset, p.y + right.y * offset, p.z + 1.0)
            local t = pickPickupType(mode, row, slot, isDerby)
            local puId = nextId
            if idPrefix ~= "" then puId = idPrefix .. tostring(nextId) end
            local pu = { id = puId, type = t, pos = pos, active = true }
            if t == "mystery" then pu.color = M._mysteryColor() end
            powerups[#powerups + 1] = pu
            nextId = nextId + 1
        end
    end
end

-- Ring: every new lap gets a fresh deterministic sphere layout for this
-- player. The race base seed plus the lap number gives the same positions and
-- effects to every client currently on that lap; ids are namespaced as
-- "<lap>:<n>" from lap 2 so the server treats each lap's pickups separately.
M._ringRefreshPowerups = function(lap)
    local mode = M._race and M._race.powerupMode
    if mode == "off" or mode == "abilities" then return false end
    local route = M._racePath and M._racePath.route
    local routeLen = M._racePath and M._racePath.len or 0
    local baseSeed = M._race and tonumber(M._race.powerupSeed)
    if not route or #route < 2 or routeLen <= 0 or not baseSeed then return false end
    local lapNo = math.max(1, math.floor(tonumber(lap) or 1))
    local lapSeed = baseSeed + (lapNo - 1) * 7919
    generatePowerupsAlongRoute(M._racePath.startPos, M._race.finishPos, lapSeed,
        mode, route, routeLen, M._race.derbyMode == true, lapNo)
    return true
end

local function notifyDebuff(title, desc, noReport)
    M._audio.playEventSound("penalty")
    M._showToast(title, desc, "error", 5)
    -- Server-originated sabotage is already announced by the server; only
    -- locally picked traps/devices report ke_debuff_hit back to the chat.
    if TriggerServerEvent and not noReport then
        TriggerServerEvent("ke_debuff_hit", title)
    end
end

local function launchCar(height)
    local h = tonumber(height) or (2.0 + math.random() * 1.0)
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        if not veh then return end
        local refNode = (veh.getRefNodeId and veh:getRefNodeId()) or 0
        local vz = math.sqrt(2 * 9.81 * h)
        veh:applyClusterVelocityScaleAdd(refNode, 1.0, 0, 0, vz)
    end)
    M._resetCrashSampler()
end

local function trampolineLaunch()
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        if not veh then return end
        local dir = veh:getDirectionVector()
        if not dir then return end
        dir.z = 0
        if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
        local speed = 26.0
        local angle = math.rad(25)
        local refNode = (veh.getRefNodeId and veh:getRefNodeId()) or 0
        veh:applyClusterVelocityScaleAdd(refNode, 1.0,
            dir.x * speed * math.cos(angle),
            dir.y * speed * math.cos(angle),
            speed * math.sin(angle))
    end)
    M._resetCrashSampler()
end

local function breakPanels()
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        if not veh or not veh.queueLuaCommand then return end
        veh:queueLuaCommand([[
            if beamstate then
                local groups = {}
                for _, b in pairs((v and v.data and v.data.beams) or {}) do
                    local bg = b.breakGroup
                    if bg ~= nil then
                        local list = type(bg) == 'table' and bg or { bg }
                        for _, name in ipairs(list) do
                            local low = tostring(name):lower()
                            if low:find('door', 1, true) or low:find('hood', 1, true)
                                or low:find('bonnet', 1, true) or low:find('trunk', 1, true)
                                or low:find('boot', 1, true) or low:find('tailgate', 1, true)
                                or low:find('hatch', 1, true) or low:find('fender', 1, true)
                                or low:find('bumper', 1, true) or low:find('grille', 1, true)
                                or low:find('mirror', 1, true) then
                                groups[name] = true
                            end
                        end
                    end
                end
                for name in pairs(groups) do
                    if beamstate.breakBreakGroup then beamstate.breakBreakGroup(name) end
                end
                if beamstate.breakHinges then beamstate.breakHinges() end
            end
        ]])
    end)
end

local function refuelCar()
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        if not veh or not veh.queueLuaCommand then return end
        veh:queueLuaCommand([[
            if energyStorage and energyStorage.getStorages then
                for _, s in pairs(energyStorage.getStorages()) do
                    local fuel = (s.type == 'fuelTank') or (s.energyType == 'gasoline') or (s.energyType == 'diesel')
                    if fuel and s.capacity and s.setRemainingVolume then
                        s:setRemainingVolume(s.capacity)
                    end
                end
            end
        ]])
    end)
end

local function applyTimedDebuff(kind, prefix, durationOverride, noReport)
    local info = M._const.DEBUFF_INFO[kind]
    if not info then return end
    local duration = tonumber(durationOverride) or M._const.DEBUFF_DURATION[kind] or 15
    activeDebuffs[kind] = duration
    local title = L(info.title, info.titleEn or info.title)
    local desc = L(info.desc, info.descEn or info.desc)
    notifyDebuff(title, (prefix or "") .. desc .. " (" .. duration .. L(" сек)", " s)"), noReport)
end

local function deflatePlayerTire()
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        if veh and veh.queueLuaCommand then
            -- Pick a real wheel id from vehicle data instead of hardcoding 0..3:
            -- mod vehicles can have a different wheel count/ids.
            veh:queueLuaCommand([[
                if beamstate and beamstate.deflateTire and v and v.data and v.data.wheels then
                    local ids = {}
                    for id in pairs(v.data.wheels) do
                        local ww = wheels and wheels.wheels and wheels.wheels[id]
                        if ww and not ww.isTireDeflated then ids[#ids + 1] = id end
                    end
                    if #ids > 0 then
                        beamstate.deflateTire(ids[math.random(1, #ids)])
                    end
                end
            ]])
        end
    end)
end

local function applyPowerup(pu)
    local token = pu.token ~= nil and tostring(pu.token) or ""
    local function serverPayload(kind)
        if token ~= "" then return kind .. "|" .. token end
        return kind
    end
    if pu.type == "mystery" then
        -- The orb only says "???". Play the wheel sound, then reveal the effect
        -- after it finishes (M.onUpdate applies M._mysteryEffect). Keep the
        -- claim token so the deferred server effect can spend it once.
        if M._mysteryAt then return end
        local eff = M._mysteryDraw and M._mysteryDraw() or nil
        if not eff then return end
        if M._markMysteryUsed then M._markMysteryUsed(eff) end
        if not M._playMysterySound() then
            applyPowerup({ type = eff, token = pu.token })
            return
        end
        M._mysteryEffect = eff
        M._mysteryToken = pu.token
        M._mysteryAt = os.clock() + (M._mysterySoundDuration or 5.0) + 0.05
        if M.modulesHud then
            pcall(function()
                guihooks.trigger("KunetskaMystery", { show = true, duration = M._mysterySoundDuration or 5.0 })
            end)
        end
        M._showToast("???", L("Колесо судьбы крутится... Что выпадет?", "The wheel of fate spins... what will you get?"), "info", 5)
        return
    end
    local targetInfo = M._const.TARGET_PICKUPS[pu.type]
    if targetInfo then
        M._audio.playEventSound("powerup")
        M._showToast(L("ПОДЛОЖИЛ СВИНЬЮ!", "YOU SET A TRAP!"),
            L(targetInfo.label .. " — цель выбирает сервер.", (targetInfo.labelEn or targetInfo.label) .. " — the server picks the target."),
            "warning", 4)
        if TriggerServerEvent then
            TriggerServerEvent("ke_powerup", serverPayload(pu.type))
        else
            -- No multiplayer event available: harmless fallback.
            M._showToast(L("НЕКОМУ ПАКОСТИТЬ", "NOBODY TO PRANK"), L("Ты один на сервере.", "You are alone on the server."), "info", 3)
        end
        return
    elseif pu.type == "cigarette" then
        jokeEffects.cigarette = 20
        M._showToast(L("СИГАРЕТКА!", "CIGARETTE!"), L("Машина дымит как паровоз 20 сек. На скорость не влияет.", "The car smokes like a train for 20 s. No effect on speed."), "info", 4)
        return
    elseif pu.type == "disco" then
        jokeEffects.disco = 15
        M._showToast(L("ДИСКОТЕКА!", "DISCO!"), L("Машина светится всеми цветами 15 сек.", "The car glows in all colours for 15 s."), "info", 4)
        return
    elseif pu.type == "confetti" then
        jokeEffects.confetti = 12
        M._showToast(L("КОНФЕТТИ!", "CONFETTI!"), L("Салют из машины на 12 сек.", "Fireworks from the car for 12 s."), "info", 4)
        return
    elseif pu.type == "honk" then
        M._audio.playEventSound("powerup")
        M._showToast(L("БИ-БИП!", "BEEP!"), L("Просто би-бип. Ни на что не влияет.", "Just a beep. No effect."), "info", 3)
        return
    elseif pu.type == "night" then
        M._audio.playEventSound("penalty")
        M._showToast(L("НОЧЬ!", "NIGHT!"), L("Сервер переводит трассу на ночное время на 20-30 сек.", "The server switches the track to night for 20-30 s."), "warning", 5)
        -- The server broadcasts ke_night_track to every client, so the
        -- caller only starts the track locally in single-player.
        if TriggerServerEvent then
            TriggerServerEvent("ke_powerup", serverPayload("night"))
        else
            M._audio.startNightTrack(25)
        end
        return
    elseif pu.type == "dynasty" then
        M._audio.playEventSound("penalty")
        local hasDynastyTrack = M._hasDynastyTrack and M._hasDynastyTrack()
        if hasDynastyTrack then
            M._showToast(L("ДИНАСТИЯ!", "DYNASTY!"), L("Вечер на трассе и трек «ДИНАСТИЯ».", "Evening on the track and the DYNASTY track."), "success", 4)
        else
            M._showToast(L("ДИНАСТИЯ!", "DYNASTY!"), L("Вечер на трассе. Трек не установлен.", "Evening on the track. Track not installed."), "success", 4)
        end
        if TriggerServerEvent then
            TriggerServerEvent("ke_powerup", serverPayload("dynasty"))
        elseif M.onDynastyTrack then
            M.onDynastyTrack("22")
        end
        return
    elseif pu.type == "jump" then
        local h = 2.0 + math.random() * 1.0
        M._audio.playEventSound("penalty")
        M._showToast(L("ПРЫЖОК!", "JUMP!"), L("Машину подкинуло на ~2-3 метра!", "The car was launched ~2-3 m up!"), "warning", 4)
        launchCar(h)
        return
    elseif pu.type == "trampoline" then
        M._audio.playEventSound("penalty")
        M._showToast(L("ТРАМПЛИН!", "RAMP!"), L("Машину запустило под 25° вверх!", "The car was launched at 25° upward!"), "warning", 4)
        trampolineLaunch()
        return
    elseif pu.type == "break_panels" then
        M._audio.playEventSound("penalty")
        M._showToast(L("ОТВАЛ ПАНЕЛЕЙ!", "PANELS OFF!"), L("Двери, капот и багажник улетели, но подвеска цела!", "Doors, hood and trunk flew off, the suspension is fine!"), "warning", 5)
        breakPanels()
        return
    elseif pu.type == "refuel" then
        M._audio.playEventSound("powerup")
        M._showToast(L("ДОЛИВ ТОПЛИВА!", "REFUELED!"), L("Бак заполнен под пробку.", "The tank is filled to the brim."), "success", 4)
        refuelCar()
        return
    elseif pu.type == "derby_rage" then
        M._audio.playEventSound("powerup")
        M._showToast(L("ЯРОСТЬ!", "RAGE!"), L("Очки за таран x1.5 на 12 сек.", "Ramming score x1.5 for 12 s."), "success", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("derby_rage")) end
        return
    elseif pu.type == "derby_repair" then
        M._audio.playEventSound("powerup")
        M._showToast(L("РЕМОНТНЫЙ ЩИТ!", "REPAIR SHIELD!"), L("Следующая замена деталей / ресет — без штрафа.", "The next parts swap / reset has no penalty."), "info", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("derby_repair")) end
        return
    elseif pu.type == "derby_time" then
        M._audio.playEventSound("powerup")
        M._showToast(L("ХРОНО-БОНУС!", "CHRONO BONUS!"), L("+30 к очкам времени на финише.", "+30 time points at the finish."), "success", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("derby_time")) end
        return
    elseif pu.type == "derby_armor" then
        M._audio.playEventSound("powerup")
        M._showToast(L("БРОНЯ!", "ARMOR!"), L("12 сек диверсии не проходят.", "Sabotage is blocked for 12 s."), "info", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("derby_armor")) end
        return
    elseif M._const.DEBUFF_DURATION[pu.type] then
        applyTimedDebuff(pu.type)
        return
    elseif pu.type == "flat_tire" then
        notifyDebuff(L("ПРОКОЛ КОЛЕСА", "FLAT TIRE"), L("Минус одно колесо!", "One wheel is flat!"))
        deflatePlayerTire()
        return
    elseif pu.type == "fire" then
        fireTimeLeft = M._const.FIRE_DURATION
        setPlayerVehicleFire(true)
        notifyDebuff(L("ПОДЖОГ", "FIRE"), L("Машина горит! Потухнет сама через " .. M._const.FIRE_DURATION .. " сек.", "The car is on fire! It burns out in " .. M._const.FIRE_DURATION .. " s."))
        return
    end
    M._audio.playEventSound("powerup")
    if pu.type == "boost" then
        local impulse = 16
        M._showToast(L("НИТРО БУСТ!", "NITRO BOOST!"), L("Ускорение +55 км/ч!", "+55 km/h!"), "success", 3)
        pcall(function()
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local dir = veh:getDirectionVector()
                if dir then
                    dir:normalize()
                    -- Cluster 0 does not exist on most vehicles; use the ref node.
                    local refNode = (veh.getRefNodeId and veh:getRefNodeId()) or 0
                    veh:applyClusterVelocityScaleAdd(refNode, 1.0, dir.x * impulse, dir.y * impulse, dir.z * 2.5)
                end
            end
        end)
        -- A boost impulse is not a crash.
        M._resetCrashSampler()
    elseif pu.type == "shield" then
        M._rt.shieldTimer = 10.0
        M._showToast(L("ЩИТ АКТИВИРОВАН!", "SHIELD ACTIVE!"),
            L("10 сек: блок саботажа + первый таран не даёт очков", "10 s: blocks sabotage + the first ram scores nothing"), "info", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("shield")) end
    elseif pu.type == "time_bonus" then
        if M._race.derbyMode then
            M._showToast(L("БОНУС ВРЕМЕНИ!", "TIME BONUS!"), L("+5 очков времени в дерби!", "+5 time points in the derby!"), "success", 4)
        else
            M._showToast(L("БОНУС ВРЕМЕНИ!", "TIME BONUS!"), L("-5 секунд к итогу заезда!", "-5 seconds off the race result!"), "success", 4)
        end
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("time_bonus")) end
    elseif pu.type == "freeze_leader" then
        M._showToast(L("СТОПОР ЛИДЕРА!", "LEADER FREEZE!"), L("Лидер гонки заморожен на 2 сек!", "The race leader is frozen for 2 s!"), "info", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("freeze_leader")) end
    elseif pu.type == "field_repair" then
        local gb = tostring(M._gearboxType or "")
        local isAuto = (gb == "automaticGearbox" or gb == "cvtGearbox" or gb == "dctGearbox")
        if isAuto then
            M._showToast(L("ПОЛЕВОЙ РЕМОНТ!", "FIELD REPAIR!"), L("Машина починена, передача сохранена, скорость возвращена.", "Car repaired, gear kept, speed restored."), "success", 4)
        else
            M._showToast(L("ПОЛЕВОЙ РЕМОНТ!", "FIELD REPAIR!"), L("Машина починена, нейтраль, скорость возвращена.", "Car repaired, neutral, speed restored."), "success", 4)
        end
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("field_repair")) end
        pcall(function()
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local v = veh:getVelocity()
                if v then
                    M._fieldRepairVel = vec3(v.x, v.y, v.z)
                    M._fieldRepairAt = os.clock() + 0.25
                end
                -- recovery.recoverInPlace() only moves the car to the last
                -- recovery point; safeTeleport with resetVehicle=true is the
                -- game's own "repair vehicle here".
                local vp = veh:getPosition()
                if vp and spawn and spawn.safeTeleport then
                    local rot = quatFromDir(veh:getDirectionVector())
                    spawn.safeTeleport(veh, vp, rot, nil, nil, nil, nil, true)
                elseif veh.queueLuaCommand then
                    veh:queueLuaCommand("if beamstate and beamstate.reset then beamstate.reset() end")
                end
                if veh.queueLuaCommand then
                    if isAuto then
                        -- Keep automatics in drive if the reset dumped them into N.
                        veh:queueLuaCommand("if electrics and electrics.values and (electrics.values.gearIndex or 0) == 0 and controller and controller.mainController and controller.mainController.shiftToGearIndex then controller.mainController.shiftToGearIndex(1) end")
                    else
                        veh:queueLuaCommand("if controller and controller.mainController and controller.mainController.shiftToGearIndex then controller.mainController.shiftToGearIndex(0) end")
                    end
                end
            end
        end)
        -- Repair teleport/velocity restore must not look like a crash.
        M._resetCrashSampler()
    elseif pu.type == "swap_car" then
        M._showToast(L("СВАП-РУЛЕТКА!", "CAR ROULETTE!"), L("Меняем твою тачку на случайную!", "Swapping your car for a random one!"), "warning", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("swap_car")) end
    elseif pu.type == "clear_penalties" then
        M._showToast(L("СНЯТИЕ ШТРАФОВ!", "PENALTIES CLEARED!"), L("Все накопленные штрафы обнулены!", "All accumulated penalties are cleared!"), "success", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", serverPayload("clear_penalties")) end
    end
end

-- ================= CLASS ABILITIES (race) =================
-- Protocol: client -> ke_ability_state_req (empty), ke_use_ability|<slot> (1..5).
-- Inbound ke_ability_roster: "off" or
--   "<class>|<id>:<cooldown>:<remaining>|<id>:<cooldown>:<remaining>|..."
-- Inbound ke_ability_effect: "nitro" | "shield" (self effects only).
-- Inbound ke_ability_denied: cooldown | no_target | target_shielded | unavailable.
M.ABILITY_COOLDOWNS = {
    nitro = 25,
    shield = 45,
    freeze_rival = 55,
    misfire = 40,
    fuel_leak = 50,
    flat_tire = 55,
    trampoline = 90,
}
M.ABILITY_MAX_SLOTS = 5
M.abilityState = { show = false, className = "", abilities = {} }

function M._emitAbilities()
    if not M.modulesHud then return end
    local st = M.abilityState or { show = false, className = "", abilities = {} }
    local out = {}
    if st.show then
        for i = 1, #(st.abilities or {}) do
            local a = st.abilities[i]
            if type(a) == "table" and a.id then
                out[#out + 1] = {
                    id = tostring(a.id),
                    cooldown = tonumber(a.cooldown) or 0,
                    remaining = tonumber(a.remaining) or 0,
                    slot = tonumber(a.slot) or i,
                }
            end
        end
    end
    local payload = {
        show = st.show == true and #out > 0,
        className = tostring(st.className or ""),
        abilities = out,
    }
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaAbilities", payload)
        end
    end)
end

function M.hideAbilities()
    M.abilityState = { show = false, className = "", abilities = {} }
    M._emitAbilities()
end

function M.onAbilityRoster(raw)
    local text = tostring(raw or "")
    local abilities = {}
    local className = ""
    if text ~= "" and text ~= "off" and text ~= "0" then
        local ok = pcall(function()
            local parts = {}
            for token in (text .. "|"):gmatch("([^|]*)|") do
                parts[#parts + 1] = token
            end
            local cls = tostring(parts[1] or ""):lower()
            if cls:match("^[a-z_]+$") and #cls <= 32 then className = cls end
            for i = 2, #parts do
                if #abilities >= M.ABILITY_MAX_SLOTS then break end
                local id, cdRaw, remRaw = tostring(parts[i]):match("^([a-z_]+):([^:]*):?([^:]*)$")
                if id and M.ABILITY_COOLDOWNS[id] then
                    local defCd = M.ABILITY_COOLDOWNS[id]
                    local cd = tonumber(cdRaw) or defCd
                    if cd ~= cd or cd == math.huge or cd == -math.huge then cd = defCd end
                    cd = math.floor(cd)
                    if cd <= 0 then cd = defCd end
                    if cd > 3600 then cd = 3600 end
                    local rem = tonumber(remRaw) or 0
                    if rem ~= rem or rem == math.huge or rem == -math.huge then rem = 0 end
                    rem = math.floor(rem)
                    if rem < 0 then rem = 0 elseif rem > cd then rem = cd end
                    abilities[#abilities + 1] = {
                        id = id,
                        cooldown = cd,
                        remaining = rem,
                        slot = #abilities + 1,
                    }
                end
            end
        end)
        if not ok then abilities = {} end
    end
    if #abilities == 0 then
        M.abilityState = { show = false, className = "", abilities = {} }
    else
        M.abilityState = {
            show = true,
            className = className ~= "" and className or "other",
            abilities = abilities,
        }
    end
    M._emitAbilities()
end

function M.onAbilityEffect(raw)
    local kind = tostring(raw or "")
    if kind == "nitro" then
        -- applyPowerup("boost") is a local-only impulse: the boost branch never
        -- sends ke_powerup to the server.
        pcall(function() applyPowerup({ type = "boost" }) end)
    elseif kind == "shield" then
        M._rt.shieldTimer = 10.0
        M._audio.playEventSound("powerup")
        M._showToast(L("Щит активен!", "SHIELD ACTIVE!"),
            L("10 с: блокирует саботаж и первый таран.", "10 s: blocks sabotage and the first ram."),
            "info", 4)
    elseif kind == "trampoline" then
        -- Local 25-degree launch; the server only owns the long cooldown.
        pcall(function() applyPowerup({ type = "trampoline" }) end)
    end
end

function M.onAbilityDenied(raw)
    local code = tostring(raw or "")
    if code == "cooldown" then
        M._audio.playEventSound("penalty")
        M._showToast(L("Способность перезаряжается", "Ability is on cooldown"),
            L("Подожди, пока кулдаун закончится.", "Wait until the cooldown finishes."), "warning", 3)
    elseif code == "no_target" then
        M._showToast(L("Нет подходящей цели", "No valid target"),
            L("Сейчас некому применить способность.", "There is nobody to use it on right now."), "info", 3)
    elseif code == "target_shielded" then
        M._showToast(L("Цель под щитом", "Target is shielded"),
            L("Щит соперника выдержал атаку.", "The rival's shield blocked the attack."), "warning", 3)
    else
        M._showToast(L("Способность недоступна", "Ability unavailable"),
            L("Сейчас её нельзя использовать.", "It cannot be used right now."), "info", 3)
    end
end

function M.useAbility(slot)
    local n = tonumber(slot)
    if not n then return false end
    if n ~= math.floor(n) or n < 1 or n > (M.ABILITY_MAX_SLOTS or 5) then return false end
    if not M._race.raceActive then return false end
    if not TriggerServerEvent then return false end
    TriggerServerEvent("ke_use_ability", tostring(n))
    return true
end

function M.requestAbilities()
    if TriggerServerEvent then
        TriggerServerEvent("ke_ability_state_req", "")
    end
    return true
end

-- Global bridges for engineLua / HUD.
function ke_use_ability(slot)
    return M.useAbility(slot)
end
M.ke_use_ability = ke_use_ability

function ke_ability_request()
    return M.requestAbilities()
end
M.ke_ability_request = ke_ability_request

-- Hardcore random debuffs are awarded by distance, never at the start.
local function maybeApplyDistanceDebuff()
    if M._race.powerupMode ~= "hardcore" or not M._race.raceActive then return end
    if nextDebuffDistance <= 0 then
        nextDebuffDistance = 1000 + math.random(0, 400)
    end
    if M._rt.raceDistance < nextDebuffDistance then return end

    local kind = M._const.HARDCORE_DEBUFFS[math.random(1, #M._const.HARDCORE_DEBUFFS)]
    applyTimedDebuff(kind, L(string.format("На %d м дистанции: ", math.floor(M._rt.raceDistance)),
        string.format("At %d m: ", math.floor(M._rt.raceDistance))))
    nextDebuffDistance = M._rt.raceDistance + 1200 + math.random(0, 1200)
end

local function onFreezeTemp(secStr)
    local sec = tonumber(secStr) or 2.0
    M._rt.tempFreezeTimer = sec
    M._setVehicleFreeze(true)
    M._audio.playEventSound("penalty")
    M._showToast(L("СТОПОР!", "FREEZE!"), L("Машина остановлена на " .. tostring(sec) .. " сек!", "The car is stopped for " .. tostring(sec) .. " s!"), "warning", sec + 1)
end

local function onTargetDebuff(raw)
    if M._rt.shieldTimer > 0 then
        M._audio.playEventSound("powerup")
        M._showToast(L("ЩИТ ВЫДЕРЖАЛ", "SHIELD HELD"), L("Порча не прошла.", "The sabotage was blocked."), "info", 3)
        return
    end
    local kind, dur = tostring(raw or ""):match("([^|]+)|?([^|]*)")
    kind = tostring(kind or "")
    if kind == "boost" then
        M._audio.playEventSound("penalty")
        M._showToast(L("ВНЕЗАПНОЕ УСКОРЕНИЕ!", "SUDDEN BOOST!"), L("Кто-то подтолкнул твою машину вперёд!", "Someone pushed your car forward!"), "warning", 4)
        pcall(function()
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local dir = veh:getDirectionVector()
                if dir then
                    dir:normalize()
                    local refNode = (veh.getRefNodeId and veh:getRefNodeId()) or 0
                    veh:applyClusterVelocityScaleAdd(refNode, 1.0, dir.x * 18, dir.y * 18, dir.z * 2.5)
                end
            end
        end)
        M._resetCrashSampler()
    elseif kind == "freeze" then
        onFreezeTemp(dur ~= "" and dur or "2")
    elseif kind == "jump" then
        local h = 2.0 + math.random() * 1.0
        M._audio.playEventSound("penalty")
        M._showToast(L("ТЕБЯ ПОДКИНУЛО!", "YOU WERE LAUNCHED!"), L("Прыжок на ~2-3 метра!", "A ~2-3 m jump!"), "warning", 4)
        launchCar(h)
    elseif kind == "trampoline" then
        M._audio.playEventSound("penalty")
        M._showToast(L("ТЕБЯ ЗАПУСТИЛИ С ТРАМПЛИНА!", "YOU WERE LAUNCHED OFF A RAMP!"), L("Ускорение под 25° вверх!", "25° launch upward!"), "warning", 4)
        trampolineLaunch()
    elseif kind == "break_panels" then
        M._audio.playEventSound("penalty")
        M._showToast(L("ТЕБЕ ОТОРВАЛИ ПАНЕЛИ!", "YOUR PANELS WERE TORN OFF!"), L("Двери, капот и багажник улетели!", "Doors, hood and trunk flew off!"), "warning", 5)
        breakPanels()
    elseif kind == "score_steal" then
        local n = tonumber(dur) or 0
        M._audio.playEventSound("penalty")
        M._showToast(L("ОЧКИ ОТЖАТЫ!", "POINTS STOLEN!"), L("Соперник отжал у тебя " .. n .. " очков!", "A rival stole " .. n .. " points from you!"), "warning", 4)
    elseif kind == "fire" then
        local durSec = tonumber(dur)
        if not durSec or durSec <= 0 then durSec = M._const.FIRE_DURATION end
        fireTimeLeft = durSec
        setPlayerVehicleFire(true)
        notifyDebuff(L("ПОДЖОГ", "FIRE"), L("Кто-то поджёг твою машину! Потухнет через " .. durSec .. " сек.", "Someone set your car on fire! It burns out in " .. durSec .. " s."), true)
    elseif kind == "flat_tire" then
        deflatePlayerTire()
        notifyDebuff(L("ПРОКОЛ КОЛЕСА", "FLAT TIRE"), L("Кто-то проколол тебе колесо!", "Someone flattened your tire!"), true)
    else
        applyTimedDebuff(kind, L("ТЕБЕ ПОДЛОЖИЛИ: ", "SABOTAGE: "), tonumber(dur), true)
    end
end

local function onShieldBreak(attackerName)
    M._rt.shieldTimer = 0
    M._audio.playEventSound("powerup")
    M._showToast(L("ЩИТ ВЫДЕРЖАЛ ТАРАН", "SHIELD ABSORBED THE RAM"),
        L("Удар " .. tostring(attackerName or "соперника") .. " не принёс очков. Щит спал.",
            "The hit from " .. tostring(attackerName or "a rival") .. " scored nothing. The shield is gone."),
        "info", 5)
end

local function onShieldBlocked(targetName)
    M._audio.playEventSound("penalty")
    local name = tostring(targetName or "")
    local text = (name ~= "")
        and L("Атака по " .. name .. " не прошла — щит выдержал.", "The attack on " .. name .. " failed — the shield held.")
        or L("Атака не прошла — цель под щитом.", "The attack failed — the target is shielded.")
    M._showToast(L("ЩИТ СОПЕРНИКА", "RIVAL SHIELD"), text, "warning", 4)
end


-- Forward declaration: onSwapCar is defined before pickDeterministicConfig.
local pickDeterministicConfig

local function onSwapCar(rawData)
    if type(rawData) ~= "string" or rawData == "" then return end
    local parts = {}
    for token in (rawData .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    local model = parts[1]
    local cfg = parts[2] or "__random__"
    local seed = tonumber(parts[3]) or 1
    local carName = parts[4] or model
    local bomzh = (parts[5] ~= "0")
    if not model or model == "" then return end

    local chosenCfg = pickDeterministicConfig(model, cfg, seed, bomzh)
    M._race.pendingSwap = { model = model, cfg = chosenCfg, carName = carName }
    print("[KunetskaEvents] Queued swap_car -> " .. tostring(model) .. " (" .. tostring(chosenCfg) .. ")")
end

local function resetDebuffEffects(kinds)
    local veh = be and be:getPlayerVehicle(0)
    if not veh or not veh.queueLuaCommand then return end
    local cmds = {}
    if kinds.overheat then
        cmds[#cmds + 1] = "if d.thermals then d.thermals.engineBlockTemperature = 90 end"
    end
    if kinds.oil_burn then
        cmds[#cmds + 1] = "if d.thermals then d.thermals.oilTemperature = 90 end"
    end
    if #cmds == 0 then return end
    veh:queueLuaCommand(
        "if powertrain and powertrain.getDevicesByCategory then " ..
        "for _, d in pairs(powertrain.getDevicesByCategory('engine')) do " ..
        table.concat(cmds, "; ") .. " end end")
end

local function updateActiveDebuffs(dt)
    if not M._race.raceActive then return end

    -- Timed effects: always tick down, even when no effect is active this frame.
    local any = false
    local expired = nil
    for kind, left in pairs(activeDebuffs) do
        local n = left - dt
        if n <= 0 then
            activeDebuffs[kind] = nil
            expired = expired or {}
            expired[kind] = true
        else
            activeDebuffs[kind] = n
            any = true
        end
    end
    if expired then resetDebuffEffects(expired) end
    if not any then return end

    debuffTimer = debuffTimer + dt
    if debuffTimer < 0.6 then return end
    debuffTimer = 0
    local veh = be and be:getPlayerVehicle(0)
    if not veh or not veh.queueLuaCommand then return end

    if activeDebuffs.fuel_leak then
        veh:queueLuaCommand([[
            if energyStorage and energyStorage.getStorages then
                for _, s in pairs(energyStorage.getStorages()) do
                    local fuel = (s.type == 'fuelTank') or (s.energyType == 'gasoline') or (s.energyType == 'diesel')
                    if fuel and (s.remainingVolume or 0) > 0 then
                        local nv = math.max(0, s.remainingVolume - 0.55)
                        if s.setRemainingVolume then s:setRemainingVolume(nv) else s.remainingVolume = nv end
                    end
                end
            end
        ]])
    end
    if activeDebuffs.high_fuel then
        veh:queueLuaCommand([[
            if energyStorage and energyStorage.getStorages and electrics then
                local thr = electrics.values and (electrics.values.throttle or 0) or 0
                if thr > 0.2 then
                    for _, s in pairs(energyStorage.getStorages()) do
                        local fuel = (s.type == 'fuelTank') or (s.energyType == 'gasoline') or (s.energyType == 'diesel')
                        if fuel and (s.remainingVolume or 0) > 0 then
                            local nv = math.max(0, s.remainingVolume - 0.9 * thr)
                            if s.setRemainingVolume then s:setRemainingVolume(nv) else s.remainingVolume = nv end
                        end
                    end
                end
            end
        ]])
    end
    if activeDebuffs.overheat then
        veh:queueLuaCommand([[
            if powertrain and powertrain.getDevicesByCategory then
                for _, d in pairs(powertrain.getDevicesByCategory('engine')) do
                    if d.thermals then
                        -- coolantTemperature is re-derived/nil in the game's
                        -- thermal update; engineBlockTemperature is persistent.
                        d.thermals.engineBlockTemperature = math.min(160, (d.thermals.engineBlockTemperature or 90) + 8.0)
                    end
                end
            end
        ]])
    end
    if activeDebuffs.oil_burn then
        veh:queueLuaCommand([[
            if powertrain and powertrain.getDevicesByCategory then
                for _, d in pairs(powertrain.getDevicesByCategory('engine')) do
                    if d.thermals then
                        d.thermals.oilTemperature = math.min(160, (d.thermals.oilTemperature or 95) + 2.5)
                    end
                end
            end
        ]])
    end
    if activeDebuffs.misfire and math.random(1, 2) == 1 then
        veh:queueLuaCommand([[
            if powertrain and powertrain.getDevicesByCategory then
                for _, d in pairs(powertrain.getDevicesByCategory('engine')) do
                    if type(d.cutIgnition) == 'function' then d:cutIgnition(0.25) end
                end
            end
        ]])
    end
end

local function findPowerupById(id)
    id = tostring(id or "")
    for _, pu in ipairs(powerups) do
        if tostring(pu.id) == id then return pu end
    end
    return nil
end

local function updatePowerups(dt)
    if not M._race.raceActive or #powerups == 0 then return end
    if pickupClaimCooldown > 0 then pickupClaimCooldown = math.max(0, pickupClaimCooldown - dt) end

    local veh = be and be:getPlayerVehicle(0)
    if not veh then return end
    local vp = veh:getPosition()
    if not vp then return end

    -- Choose the nearest orb in the row, so one hit = one effect even though
    -- the three orbs are close together.
    local best, bestDist = nil, M._const.PICKUP_RADIUS
    for _, pu in ipairs(powerups) do
        if pu.active then
            -- While the mystery wheel is spinning, its orb must not be claimed
            -- again: the second ??? would be consumed with no effect.
            if not (M._mysteryAt and pu.type == "mystery") then
                if pu.claiming and pu.claimAt and os.time() - pu.claimAt > 3 then
                    pu.claiming = false
                end
                if not pu.claiming then
                    local d = vp:distance(pu.pos)
                    if d <= bestDist then
                        best = pu
                        bestDist = d
                    end
                end
            end
        end
    end
    if not best or pickupClaimCooldown > 0 then return end

    pickupClaimCooldown = 1.2
    if TriggerServerEvent then
        best.claiming = true
        best.claimAt = os.time()
        TriggerServerEvent("ke_powerup_claim", string.format("%s|%s|%.6f|%.6f|%.6f",
            tostring(best.id), tostring(best.type), best.pos.x, best.pos.y, best.pos.z))
    else
        best.active = false
        applyPowerup(best)
    end
end

local function onPowerupGranted(raw)
    -- Packets are "id|kind" for a normal grant. The old server could send
    -- "|shield" / "0|shield" (no numeric orb id), so the first field must be
    -- allowed to be empty instead of being swallowed by the id match.
    local id, kind = tostring(raw or ""):match("^([^|]*)|?(.*)$")
    id, kind = id or "", kind or ""
    local pu = (id ~= "") and findPowerupById(id) or nil
    if pu then
        pu.active = false
        pu.claiming = false
        applyPowerup({ type = (kind ~= "" and kind) or pu.type, token = id })
    elseif kind ~= "" then
        -- Numeric id unknown (0 / stale row) but the kind is authoritative.
        -- The id still travels as the one-time claim token for the server.
        applyPowerup({ type = kind, token = id })
    end
end

local function onPowerupTaken(raw)
    local pu = findPowerupById(raw)
    if pu then
        pu.active = false
        pu.claiming = false
    end
end

local function onPowerupDenied(raw)
    local pu = findPowerupById(raw)
    if pu then
        pu.active = false
        pu.claiming = false
    end
end


local dnfOnBroken = true
local brokenCheckTimer = 0
local brokenStrikes = 0

-- Mechanical breakdown state lives on M (no new top-level locals): a complete
-- failure of engine/gearbox/shafts/wheels makes the next repair free on the
-- server. Tires are deliberately not part of this check.
M._mechBroken = false
M._mechKind = nil
M._mechCheckTimer = 0
M._mechLastSentAt = 0
M._mechLastSentKind = nil
M._autoDnfDelay = "10"
M._freeMechRepair = true

M._resetMechState = function()
    M._mechBroken = false
    M._mechKind = nil
    M._mechCheckTimer = 0
    M._mechLastSentAt = 0
    M._mechLastSentKind = nil
end

-- Forward declaration: M.onTotalled is defined before the real function.

-- Split a stable DNF code into the wire payload and the localized toast. The
-- wire never carries localized text: the server phrases its own broadcast.
-- Payload: "engine|detail", "driveshaft|detail", "powertrain|detail" or
-- "unknown". Older servers still accept the string and just print the code.
M._dnfPayload = function(code, detail)
    local c = tostring(code or ""):lower()
    local text
    if c == "engine" then
        text = L("Сломан двигатель", "Engine broken")
    elseif c == "driveshaft" then
        text = L("Сломан кардан / полуось", "Driveshaft / axle broken")
    elseif c == "powertrain" then
        text = L("Сломана трансмиссия", "Powertrain broken")
    else
        c = "unknown"
        text = L("Поломка", "Breakdown")
    end
    local extra = tostring(detail or ""):gsub("[|\r\n]", " "):sub(1, 40)
    local msg = text
    if extra ~= "" then msg = text .. " (" .. extra .. ")" end
    msg = msg .. "!"
    return (extra ~= "" and (c .. "|" .. extra) or c), msg
end

function M.onTotalled(code, detail)
    if not M._race.raceActive then return end
    M._clearMarkers()
    M._audio.stopRaceMusic()
    M._audio.playEventSound("disq")
    local wire, msg = M._dnfPayload(code, detail)
    M._showToast(L("ВЫБЫТИЕ (DNF)", "RETIRED (DNF)"), msg, "error", 6)
    if TriggerServerEvent then
        TriggerServerEvent("ke_dnf", wire)
    end
end

local function checkPowertrainBroken(veh, dt)
    if not dnfOnBroken or (M._autoDnfDelay or "10") == "off"
        or not M._race.raceActive or M._race.raceGoTime < 10.0
        or M._race.pendingSwap or M._rt.pendingRepairVel or M._rt.pendingTeleport then
        brokenStrikes = 0
        return
    end
    brokenCheckTimer = brokenCheckTimer + dt
    if brokenCheckTimer < 0.8 then return end
    brokenCheckTimer = 0
    if not veh or not veh.queueLuaCommand then return end

    -- A powertrain device tree has engine -> ... -> shaft -> wheel.  Wheels are
    -- NOT children of a shaft (shaft.wheel is a direct reference), so the old
    -- "walk the tree looking for a wheel" check always reported the car broken.
    -- Check the real damage flags on engines and all shaft devices instead.
    veh:queueLuaCommand([[
        if powertrain and powertrain.getDevicesByCategory and obj then
            local reason = nil
            local detail = nil
            local speed = 0
            if obj.getVelocity then
                local v = obj:getVelocity()
                if v then speed = v:length() end
            end

            for _, d in pairs(powertrain.getDevicesByCategory('engine') or {}) do
                if d.isBroken == true then
                    reason = 'двигатель'
                    detail = tostring(d.name or d.type or 'engine')
                    break
                end
            end

            if not reason then
                for _, d in pairs(powertrain.getDevicesByCategory('shaft') or {}) do
                    if d.isBroken == true then
                        local nm = tostring(d.name or ''):lower()
                        local isDummy = (nm == 'rangebox') or (nm:find('dummy', 1, true) ~= nil)
                        local isDiff = d.deviceCategories and d.deviceCategories.differential
                        -- Exclude placeholder/rangebox shafts (e.g. the Aria's
                        -- "Dummy Shaft") and differential carriers. A real
                        -- broken shaft also must not trigger while the car is
                        -- still moving fast: wait until it slows down.
                        if not isDummy and not isDiff and speed < 8.0 then
                            reason = 'кардан/полуось'
                            detail = tostring(d.name or d.type or 'shaft')
                            break
                        end
                    end
                end
            end

            obj:queueGameEngineLua(string.format(
                "local ke = (extensions and extensions.kunetskaEvents) or kunetskaEvents; " ..
                "if ke and ke.reportBrokenTick then ke.reportBrokenTick(%s, %q, %q) end",
                tostring(reason ~= nil), reason or "", detail or ""))
        end
    ]])
end

function M.reportBrokenTick(isBroken, reason, detail)
    if not M._race.raceActive then return end
    local delay = M._autoDnfDelay or "10"
    if isBroken then
        if delay == "off" then
            brokenStrikes = 0
            return
        end
        brokenStrikes = brokenStrikes + 1
        print("[KunetskaEvents] broken tick " .. tostring(brokenStrikes) .. ": " .. tostring(reason) .. " / " .. tostring(detail))
        -- Delay choices: 0 -> first broken tick, 5/10/15 s -> 7/13/19
        -- ticks of 0.8 s (~5.6/10.4/15.2 s); off never auto-DNFs.
        local need = 13
        if delay == "0" then
            need = 1
        elseif delay == "5" or delay == "10" or delay == "15" then
            need = math.max(1, math.ceil(tonumber(delay) / 0.8))
        end
        if brokenStrikes >= need then
            brokenStrikes = 0
            local r = tostring(reason or "")
            local code = "unknown"
            if r == "двигатель" then
                code = "engine"
            elseif r == "кардан/полуось" then
                code = "driveshaft"
            elseif r == "двигатель / кардан / полуоси" then
                code = "powertrain"
            end
            -- The vehicle-side check reports the Russian device category; it is
            -- only used to pick the stable wire code here.
            M.onTotalled(code, detail)
        end
    else
        brokenStrikes = 0
    end
end

-- Full mechanical breakdown check, polled every ~0.5 s during a race.
-- Returns the broken part kind (engine|gearbox|shafts|wheels) via
-- M.reportMechBroken; tires are not checked on purpose.
M._checkMechBroken = function(veh, dt)
    if not M._race.raceActive or not veh or not veh.queueLuaCommand then
        M._mechCheckTimer = 0
        return
    end
    M._mechCheckTimer = (M._mechCheckTimer or 0) + (dt or 0)
    if M._mechCheckTimer < 0.5 then return end
    M._mechCheckTimer = 0
    veh:queueLuaCommand([[
        if powertrain and powertrain.getDevicesByCategory and obj then
            local kind = nil
            for _, d in pairs(powertrain.getDevicesByCategory('engine') or {}) do
                if d.isBroken == true then kind = 'engine'; break end
            end
            if not kind then
                for _, d in pairs(powertrain.getDevicesByCategory('gearbox') or {}) do
                    if d.isBroken == true or d.mode == 'disconnected' then kind = 'gearbox'; break end
                end
            end
            if not kind then
                for _, d in pairs(powertrain.getDevicesByCategory('shaft') or {}) do
                    if d.isBroken == true or d.mode == 'disconnected' then
                        local nm = tostring(d.name or ''):lower()
                        local isDummy = (nm == 'rangebox') or (nm:find('dummy', 1, true) ~= nil)
                        local isDiff = d.deviceCategories and d.deviceCategories.differential
                        if not isDummy and not isDiff then kind = 'shafts'; break end
                    end
                end
            end
            if not kind and wheels then
                local wlist = wheels.wheels or wheels
                if type(wlist) == 'table' then
                    for _, w in pairs(wlist) do
                        if type(w) == 'table' then
                            local wd = w.wd
                            if (wd and wd.isBroken == true) or w.isBroken == true then
                                kind = 'wheels'
                                break
                            end
                        end
                    end
                end
            end
            obj:queueGameEngineLua(string.format(
                "local ke = (extensions and extensions.kunetskaEvents) or kunetskaEvents; " ..
                "if ke and ke.reportMechBroken then ke.reportMechBroken(%s, %q) end",
                tostring(kind ~= nil), kind or ""))
        end
    ]])
end

function M.reportMechBroken(isBroken, kind)
    if not M._race.raceActive then return end
    kind = tostring(kind or ""):lower():gsub("[^%w_]", ""):sub(1, 24)
    if kind ~= "engine" and kind ~= "gearbox" and kind ~= "shafts" and kind ~= "wheels" then
        kind = "unknown"
    end
    local now = os.clock()
    if isBroken then
        local changed = (not M._mechBroken) or (M._mechKind ~= kind)
        M._mechBroken = true
        M._mechKind = kind
        if changed or M._mechLastSentKind ~= kind
            or (now - (M._mechLastSentAt or 0)) >= 1.0 then
            M._mechLastSentAt = now
            M._mechLastSentKind = kind
            if TriggerServerEvent then
                TriggerServerEvent("ke_mech_broken", "1|" .. kind)
            end
        end
    elseif M._mechBroken then
        M._mechBroken = false
        M._mechKind = nil
        M._mechLastSentAt = now
        M._mechLastSentKind = nil
        if TriggerServerEvent then
            TriggerServerEvent("ke_mech_broken", "0")
        end
    end
end


-- ================= CHECKPOINTS =================

local function clearCheckpoints()
    M._race.checkpoints = {}
    M._cpMeta = {}
    M._race.currentCpIdx = 1
end

local function countDrivableLinks(nodeId, cg, rg)
    local n = 0
    if not rg then return 0 end
    for _, edge in ipairs(rg.adj[nodeId] or {}) do
        local link = edge.link
        if link and (link.drivability or 0) >= 0.05
            and M._isOpenRoadLink(link, nodeId, edge.id, cg) then
            n = n + 1
        end
    end
    return n
end

-- Spatial hash of junctions (nodes with >2 drivable links), so checkpoint
-- validation stays cheap even on city maps with tens of thousands of nodes.
local function buildJunctionGrid(cellSize)
    local grid, cs = {}, cellSize or 32
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        local cg = M._blockedGraph and M._blockedGraph() or nil
        local rg = M._roadGraph and M._roadGraph(mapData) or nil
        for nodeId, node in pairs(mapData.nodes) do
            if node.pos and M._nodeAllowed(cg, nodeId, node)
                and countDrivableLinks(nodeId, cg, rg) > 2 then
                local key = string.format("%d|%d",
                    math.floor(node.pos.x / cs), math.floor(node.pos.y / cs))
                local list = grid[key]
                if not list then
                    list = {}
                    grid[key] = list
                end
                list[#list + 1] = vec3(node.pos.x, node.pos.y, node.pos.z)
            end
        end
    end)
    return grid, cs
end

local function isNearJunction(pos, grid, cs, maxDist)
    local radius = maxDist or 18
    if not grid or not next(grid) then return false end
    local cx = math.floor(pos.x / cs)
    local cy = math.floor(pos.y / cs)
    local cellR = math.ceil(radius / cs)
    for gx = cx - cellR, cx + cellR do
        for gy = cy - cellR, cy + cellR do
            local list = grid[string.format("%d|%d", gx, gy)]
            if list then
                for _, np in ipairs(list) do
                    if np:distance(pos) <= radius then return true end
                end
            end
        end
    end
    return false
end

local function routeTurnAngleDeg(route, dist, span)
    if not route or #route < 2 then return 0 end
    local total = route[#route].dist or 0
    local s = span or 18
    local a = pointAtDistance(route, math.max(0, dist - s))
    local b = pointAtDistance(route, dist)
    local c = pointAtDistance(route, math.min(total, dist + s))
    if not a or not b or not c then return 0 end
    local u, v = b - a, c - b
    u.z = 0
    v.z = 0
    if u:length() < 2 or v:length() < 2 then return 0 end
    u:normalize()
    v:normalize()
    local dot = math.max(-1, math.min(1, u:dot(v)))
    return math.deg(math.acos(dot))
end

M._cpMeta = M._cpMeta or {}

local function checkpointScore(route, dist, junctionGrid, gridCell)
    local p = pointAtDistance(route, dist)
    if not p then return 1e9 end
    local total = route[#route].dist or 0
    -- A junction centre is always a bad trigger: too many ways to arrive
    -- from the wrong branch. Radius 20 m instead of the old 60 m.
    local score = isNearJunction(p, junctionGrid, gridCell, 20) and 1000 or 0
    -- Prefer a straight at the trigger itself (+-20 m).
    local localAngle = routeTurnAngleDeg(route, dist, 20)
    if localAngle > 12 then score = score + (localAngle - 12) * 4 end
    -- A sharp turn in the next 220 m is a trap at speed.
    local worst = 0
    for d = dist, math.min(total, dist + 220), 20 do
        local ang = routeTurnAngleDeg(route, d, 20)
        if ang > worst then worst = ang end
    end
    if worst > 35 then score = score + 200 + (worst - 35) * 5 end
    -- Bonus for a straight placed 20-45 m after a turn or fork: the driver
    -- has already chosen the branch and can see the gate on a straight.
    if localAngle < 12 then
        local behind = routeTurnAngleDeg(route, math.max(0, dist - 30), 15)
        if behind >= 35 then score = score - 80 end
        local backPos = pointAtDistance(route, math.max(0, dist - 30))
        if backPos and isNearJunction(backPos, junctionGrid, gridCell, 15) then
            score = score - 60
        end
    end
    -- Crests and steep gradients: a checkpoint right before a jump or on a
    -- blind hill is unsafe.
    local a = pointAtDistance(route, math.max(0, dist - 15))
    local c = pointAtDistance(route, math.min(total, dist + 15))
    if a and c then
        local crest = math.abs(c.z - 2 * p.z + a.z)
        if crest > 2.5 then score = score + 400 + (crest - 2.5) * 100 end
        local span = a:distance(c)
        if span > 1 then
            local slope = math.abs(c.z - a.z) / span
            if slope > 0.09 then score = score + 300 + (slope - 0.09) * 1000 end
        end
    end
    return score
end

-- Unified checkpoint generator for sprint, rally and ring. Windows are never
-- violated: if the requested count cannot fit, the count is reduced instead
-- of pushing a checkpoint outside [lo, hi].
M._placeCheckpoints = function(route, opts)
    opts = opts or {}
    clearCheckpoints()
    local routeLen = opts.len or (route and route[#route].dist) or 0
    if not route or #route < 2 or routeLen <= 0 then return 0 end
    local kind = opts.kind or "sprint"
    local isRing = kind == "ring"
    local count = opts.count
    if not count then
        if isRing then
            count = math.max(3, math.min(8, math.floor(routeLen / 200 + 0.5)))
        else
            count = math.max(3, math.min(16, math.ceil(routeLen / 300)))
        end
    end
    local spacing = opts.spacing or (isRing and 85 or 80)
    local finishMargin = opts.finishMargin or (isRing and 70 or 60)
    local startMargin = opts.startMargin or (isRing and 60 or 0)
    local junctionGrid, gridCell = buildJunctionGrid(32)
    local total = route[#route].dist or routeLen
    local placed = {}
    while count >= 1 do
        placed = {}
        local feasible = true
        local prevD = 0
        for i = 1, count do
            local ideal = total * (i / (count + 1))
            local nextIdeal = (i < count) and (total * ((i + 1) / (count + 1))) or total
            local lo = math.max(prevD + spacing, ideal - 60)
            if i == 1 and startMargin > lo then lo = startMargin end
            local hi = math.min(total - finishMargin, nextIdeal - spacing, ideal + 60)
            if hi < lo then
                feasible = false
                break
            end
            local bestD, bestScore = lo, nil
            local d = lo
            while d <= hi + 0.001 do
                local score = checkpointScore(route, d, junctionGrid, gridCell)
                    + math.abs(d - ideal) * 0.02
                if not bestScore or score < bestScore then
                    bestScore, bestD = score, d
                end
                d = d + 10
            end
            if hi - bestD > 0.001 then
                local score = checkpointScore(route, hi, junctionGrid, gridCell)
                    + math.abs(hi - ideal) * 0.02
                if not bestScore or score < bestScore then bestScore, bestD = score, hi end
            end
            placed[i] = bestD
            prevD = bestD
        end
        if feasible then break end
        count = count - 1
    end
    if #placed == 0 then return 0 end
    local radius = opts.radius or ((kind == "rally") and 20 or 18)
    for i, d in ipairs(placed) do
        local p = pointAtDistance(route, d)
        if p then
            local a = pointAtDistance(route, math.max(0, d - 8)) or p
            local b = pointAtDistance(route, math.min(total, d + 8)) or p
            local dir = vec3(b.x - a.x, b.y - a.y, 0)
            if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
            M._race.checkpoints[#M._race.checkpoints + 1] = p
            M._cpMeta[#M._race.checkpoints] = { pos = p, dir = dir, routeDist = d, radius = radius }
        end
    end
    M._race.currentCpIdx = 1
    return #M._race.checkpoints
end

local function generateCheckpoints(startPos, fPos, seed, route, routeLen)
    clearCheckpoints()
    if not startPos or not fPos then return end
    route = route or buildRoutePath(startPos, fPos)
    routeLen = routeLen or (route and route[#route].dist) or 0
    if route and #route >= 2 and routeLen > 80 then
        local kind = (M._raceFormatKey == "rally" and "rally") or "sprint"
        M._placeCheckpoints(route, { kind = kind, len = routeLen })
        return
    end

    -- Maps without a route planner still need checkpoints on the straight
    -- line between start and finish.
    local ab = fPos - startPos
    local totalLen = ab:length()
    if totalLen < 80 then return end
    local line = {}
    local steps = math.max(2, math.ceil(totalLen / 20))
    for i = 0, steps do
        local t = i / steps
        local p = startPos + ab * t
        line[#line + 1] = { pos = p, dist = totalLen * t }
    end
    M._placeCheckpoints(line, { kind = (M._raceFormatKey == "rally" and "rally") or "sprint", len = totalLen })
end

-- ================= RING FORMAT =================
-- A ring is a real simple closed loop (600..2000 m, target ~1000 m) through
-- the finish point snapped to a road edge. Out-and-back detours, synthetic
-- squares off the road and self-crossing loops are rejected; the caller
-- cancels the start with ke_ring_unavailable instead of faking a lap.

M._ringSegIntersect2D = function(a, b, c, d)
    local rx, ry = b.x - a.x, b.y - a.y
    local sx, sy = d.x - c.x, d.y - c.y
    local den = rx * sy - ry * sx
    local qx, qy = c.x - a.x, c.y - a.y
    if math.abs(den) < 1e-9 then
        if math.abs(qx * ry - qy * rx) > 1e-6 then return nil end
        local rr = rx * rx + ry * ry
        if rr < 1e-9 then return nil end
        local t0 = (qx * rx + qy * ry) / rr
        local t1 = ((d.x - a.x) * rx + (d.y - a.y) * ry) / rr
        local lo, hi = math.min(t0, t1), math.max(t0, t1)
        lo, hi = math.max(0, lo), math.min(1, hi)
        if hi < lo then return nil end
        local t = (lo + hi) * 0.5
        return t, t
    end
    local t = (qx * sy - qy * sx) / den
    local u = (qx * ry - qy * rx) / den
    if t >= -1e-6 and t <= 1 + 1e-6 and u >= -1e-6 and u <= 1 + 1e-6 then
        return math.max(0, math.min(1, t)), math.max(0, math.min(1, u))
    end
    return nil
end

-- Simple-loop validation on a closed polyline (first point == last point):
-- no repeated nodes and no XY self-crossing closer than 8 m vertically
-- (bridges and tunnels pass). Adjacent parallel branches are normal on race
-- parks (infield loops, pit lanes), so they are not rejected here; checkpoint
-- and finish triggers rely on route progress and direction instead.
M._ringGeometryValid = function(points)
    if not points or #points < 4 then return false, "short" end
    local n = #points - 1
    local cs = 48
    local grid = {}
    local function cellKey(gx, gy) return tostring(gx) .. "|" .. tostring(gy) end
    for i = 1, n do
        local a, b = points[i], points[i + 1]
        if not a or not b or a:distance(b) < 0.01 then return false, "zero" end
        local gx0, gx1 = math.floor(math.min(a.x, b.x) / cs), math.floor(math.max(a.x, b.x) / cs)
        local gy0, gy1 = math.floor(math.min(a.y, b.y) / cs), math.floor(math.max(a.y, b.y) / cs)
        for gx = gx0, gx1 do
            for gy = gy0, gy1 do
                local key = cellKey(gx, gy)
                local list = grid[key]
                if not list then list = {}; grid[key] = list end
                list[#list + 1] = i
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
                local pairKey = i .. "|" .. j
                if not seen[pairKey] and not adjacent(i, j) then
                    seen[pairKey] = true
                    local a, b = points[i], points[i + 1]
                    local c, d = points[j], points[j + 1]
                    local t, u = M._ringSegIntersect2D(a, b, c, d)
                    if t and u then
                        local za = a.z + (b.z - a.z) * t
                        local zb = c.z + (d.z - c.z) * u
                        if math.abs(za - zb) <= 8 then
                            return false, "self-intersection"
                        end
                    end
                end
            end
        end
    end
    return true, "ok"
end

M._ringLength = function(points)
    local total = 0
    for i = 2, #points do total = total + points[i]:distance(points[i - 1]) end
    return total
end

M._ringCutClosed = function(points, offset)
    local total = M._ringLength(points)
    if total < 1 then return nil end
    offset = offset % total
    if offset < 0 then offset = offset + total end
    local acc, startIdx, startT = 0, nil, 0
    for i = 1, #points - 1 do
        local seg = points[i]:distance(points[i + 1])
        if seg > 0.01 and acc + seg >= offset then
            startIdx = i
            startT = (offset - acc) / seg
            break
        end
        acc = acc + seg
    end
    if not startIdx then return nil end
    local a, b = points[startIdx], points[startIdx + 1]
    local startPoint = a + (b - a) * startT
    local out = { startPoint }
    local function add(p)
        if out[#out]:distance(p) > 0.5 then out[#out + 1] = p end
    end
    add(b)
    for i = startIdx + 2, #points do add(points[i]) end
    add(startPoint)
    return out
end

-- The multiplicative gather of routePlanner segments can be expensive, so it
-- only runs for a handful of long graph edges on the chosen loop.
M._refinePolyline = function(points, maxSeg)
    maxSeg = maxSeg or 80
    local rp = core_groundMarkers and core_groundMarkers.routePlanner
    if not rp or not rp.setupPathMulti then return points end
    local out = {}
    local plans = 0
    local function add(p)
        if #out == 0 or out[#out]:distance(p) > 0.5 then out[#out + 1] = p end
    end
    for i = 1, #points - 1 do
        local a, b = points[i], points[i + 1]
        add(a)
        local d = a:distance(b)
        if d > maxSeg and plans < 24 then
            local ok, path = pcall(function()
                if rp.setRouteParams then rp:setRouteParams(nil, nil, nil, nil, nil, nil) end
                rp:setupPathMulti({ a, b })
                return rp.path
            end)
            if ok and path and #path >= 2 then
                local pts = {}
                for _, e in ipairs(path) do
                    local p = e and (e.pos or e) or nil
                    if p and p.x then pts[#pts + 1] = vec3(p.x, p.y, p.z) end
                end
                if #pts >= 2 then
                    if pts[1]:distance(b) < pts[1]:distance(a) then
                        local rev = {}
                        for k = #pts, 1, -1 do rev[#rev + 1] = pts[k] end
                        pts = rev
                    end
                    if pts[1]:distance(a) <= 25 and pts[#pts]:distance(b) <= 25 then
                        local plen = 0
                        for k = 2, #pts do plen = plen + pts[k]:distance(pts[k - 1]) end
                        if plen <= d * 1.5 + 5 then
                            for k = 2, #pts - 1 do add(pts[k]) end
                            plans = plans + 1
                        end
                    end
                end
            end
        end
    end
    add(points[#points])
    return out
end

-- Orientation metrics: how sharp is the line at the finish, and how long is
-- the straight ahead before the first turn >= 25 degrees (hairpin = penalty).
M._ringStartMetrics = function(points)
    local n = #points - 1
    local depart, approach = nil, nil
    for i = 1, n do
        local a, b = points[i], points[i + 1]
        local dx, dy = b.x - a.x, b.y - a.y
        local l = math.sqrt(dx * dx + dy * dy)
        if l >= 3 then depart = { x = dx / l, y = dy / l }; break end
    end
    for i = n, 1, -1 do
        local a, b = points[i], points[i + 1]
        local dx, dy = b.x - a.x, b.y - a.y
        local l = math.sqrt(dx * dx + dy * dy)
        if l >= 3 then approach = { x = dx / l, y = dy / l }; break end
    end
    if not depart then depart = { x = 0, y = 1 } end
    if not approach then approach = depart end
    local dot = math.max(-1, math.min(1, depart.x * approach.x + depart.y * approach.y))
    local angle = math.deg(math.acos(dot))
    local straight, hairpin, driven = 0, false, 0
    for i = 1, n do
        local a, b = points[i], points[i + 1]
        local dx, dy = b.x - a.x, b.y - a.y
        local l = math.sqrt(dx * dx + dy * dy)
        if l >= 3 then
            local hx, hy = dx / l, dy / l
            local aDot = math.max(-1, math.min(1, hx * depart.x + hy * depart.y))
            local dev = math.deg(math.acos(aDot))
            if dev >= 25 then break end
            if dev >= 150 and driven < 80 then hairpin = true end
            driven = driven + l
            straight = driven
        end
    end
    return angle, straight, hairpin
end

-- Filtered ring graph plus cached undirected edge list and 2-core nodes.
-- The 2-core is the graph left after iteratively removing degree<=1 nodes,
-- i.e. every node that can belong to a closed loop. Picker candidates outside
-- the 2-core (trees, dead-end stubs) cannot start a ring and are skipped before
-- any route search; a graph without a loop has an empty core (instant NONE).
M._ringGetContext = function()
    local mapData, nodes = nil, nil
    pcall(function()
        mapData = map and map.getMap and map.getMap()
        if mapData then nodes = mapData.nodes end
    end)
    if not nodes or next(nodes) == nil then return nil end
    local cg = M._blockedGraph and M._blockedGraph() or nil
    local rg = M._roadGraph and M._roadGraph(mapData) or nil
    if not rg then return nil end
    local cacheKey = M._mapCacheKey(mapData) .. "|" .. tostring(rg.key or "")
    local cache = M._ringAdjCache
    if cache and cache.key == cacheKey and cache.mapData == mapData
        and cache.rgKey == rg.key and cache.cg == cg then
        return cache
    end
    local function nodePos(id)
        local n = nodes[id]
        if n and n.pos then return vec3(n.pos.x, n.pos.y, n.pos.z) end
        return nil
    end
    local adj, ids = {}, {}
    for id, node in pairs(nodes) do
        if node and node.pos and M._nodeAllowed(cg, id, node) and rg.adj[id] then
            local p = nodePos(id)
            local list = {}
            for _, edge in ipairs(rg.adj[id]) do
                local linkId, link = edge.id, edge.link
                local tp = nodePos(linkId)
                if tp and link and (tonumber(link.drivability) or 0) >= 0.35
                    and M._isOpenRoadLink(link, id, linkId, cg) then
                    local d = p:distance(tp)
                    -- map.lua optimizeNodes collapses straight chains into
                    -- long edges (race-park ovals have no junctions to split
                    -- them). The chord follows the straight road, so keep it;
                    -- _refinePolyline densifies only when routePlanner returns
                    -- real intermediate points.
                    if d > 0.5 and d <= 2000 then
                        list[#list + 1] = { id = linkId, dist = d }
                    end
                end
            end
            if #list > 0 then
                table.sort(list, function(a, b)
                    if a.dist ~= b.dist then return a.dist < b.dist end
                    return tostring(a.id) < tostring(b.id)
                end)
                adj[id] = list
                ids[#ids + 1] = id
            end
        end
    end
    table.sort(ids, function(a, b) return tostring(a) < tostring(b) end)
    local edges = {}
    for _, id in ipairs(ids) do
        local pa = nodePos(id)
        for _, e in ipairs(adj[id]) do
            if tostring(id) < tostring(e.id) then
                local pb = nodePos(e.id)
                if pa and pb then
                    edges[#edges + 1] = { a = id, b = e.id, posA = pa, posB = pb }
                end
            end
        end
    end
    local core, deg = {}, {}
    for id in pairs(adj) do core[id] = true; deg[id] = 0 end
    for _, edge in ipairs(edges) do
        if core[edge.a] and core[edge.b] then
            deg[edge.a] = deg[edge.a] + 1
            deg[edge.b] = deg[edge.b] + 1
        end
    end
    local queue, head = {}, 1
    for id in pairs(adj) do
        if deg[id] <= 1 then queue[#queue + 1] = id end
    end
    while head <= #queue do
        local id = queue[head]
        head = head + 1
        if core[id] then
            core[id] = nil
            for _, e in ipairs(adj[id]) do
                local nb = e.id
                if core[nb] then
                    deg[nb] = (deg[nb] or 0) - 1
                    if deg[nb] <= 1 then queue[#queue + 1] = nb end
                end
            end
        end
    end
    cache = { key = cacheKey, mapData = mapData, rgKey = rg.key,
        cg = cg, adj = adj, ids = ids, edges = edges, core = core }
    M._ringAdjCache = cache
    return cache
end

M._buildRingRoute = function(finishPos, skipRefine)
    if not finishPos then return nil end
    local ctx = M._ringGetContext and M._ringGetContext() or nil
    if not ctx or #ctx.ids == 0 then return nil end
    local nodes = ctx.mapData.nodes
    local adj, ids = ctx.adj, ctx.ids
    local edges = ctx.edges or {}
    local deadline = M._ringPickDeadline
    local function nodePos(id)
        local n = nodes[id]
        if n and n.pos then return vec3(n.pos.x, n.pos.y, n.pos.z) end
        return nil
    end
    local rcache = M._ringRouteCache
    if not rcache or rcache.ctx ~= ctx then
        rcache = { ctx = ctx, entries = {}, order = {} }
        M._ringRouteCache = rcache
    end
    local norm = string.format("%.1f,%.1f,%.1f",
        tonumber(finishPos.x) or 0, tonumber(finishPos.y) or 0, tonumber(finishPos.z) or 0)
    local baseKey = norm .. "|base"
    local fullKey = norm .. "|full"
    local wantKey = skipRefine and baseKey or fullKey
    local function copyEntry(entry)
        if not entry then return nil end
        local route, total = {}, 0
        for i = 1, #entry.pts do
            if i > 1 then total = total + entry.pts[i]:distance(entry.pts[i - 1]) end
            local p = entry.pts[i]
            route[i] = { pos = vec3(p.x, p.y, p.z), dist = total }
        end
        if M._ringOverlapIssue and M._ringOverlapIssue(route) then return nil end
        local fp = entry.finishPos or entry.pts[1]
        route.finishPos = route[1] and route[1].pos or vec3(fp.x, fp.y, fp.z)
        route.shifted = entry.shifted
        route.startAngle = entry.angle
        route.startStraight = entry.straight
        return route, entry.len or total
    end
    local function cacheGet(key)
        local entry = rcache.entries[key]
        if not entry then return nil end
        for i = #rcache.order, 1, -1 do
            if rcache.order[i] == key then table.remove(rcache.order, i); break end
        end
        rcache.order[#rcache.order + 1] = key
        return entry
    end
    local function cachePut(key, entry)
        if not rcache.entries[key] then rcache.order[#rcache.order + 1] = key end
        rcache.entries[key] = entry
        while #rcache.order > 16 do
            local old = table.remove(rcache.order, 1)
            rcache.entries[old] = nil
        end
    end
    local function storeEntry(srcPts, total, shifted, angle, straight)
        return { pts = srcPts, len = total, finishPos = srcPts[1],
            shifted = shifted, angle = angle, straight = straight }
    end
    local function refineFinal(srcPts)
        if deadline and os.clock() > deadline then return nil end
        local finalPts = srcPts
        local dense = M._refinePolyline(srcPts, 80)
        if dense and #dense >= 4 then
            local denseLen = M._ringLength(dense)
            local denseOk = M._ringGeometryValid(dense)
            -- Refinement is cosmetic: keep the raw graph loop when the denser
            -- client-side route would leave the 600..2000 m bounds or turn
            -- into an out-and-back parallel branch.
            if denseOk and denseLen >= 600 and denseLen <= 2000
                and not (M._ringOverlapIssue and M._ringOverlapIssue(dense)) then
                finalPts = dense
            end
        end
        local total = 0
        for i = 2, #finalPts do total = total + finalPts[i]:distance(finalPts[i - 1]) end
        if total < 600 or total > 2000 then return nil end
        if M._ringOverlapIssue and M._ringOverlapIssue(finalPts) then return nil end
        return finalPts, total
    end
    local cached = cacheGet(wantKey)
    if cached then
        local cRoute, cLen = copyEntry(cached)
        if cRoute then return cRoute, cLen end
        rcache.entries[wantKey] = nil
    end
    local baseEntry = (not skipRefine) and cacheGet(baseKey) or nil
    if baseEntry then
        local finalPts, total = refineFinal(baseEntry.pts)
        if not finalPts then return nil end
        local entry = storeEntry(finalPts, total, baseEntry.shifted,
            baseEntry.angle, baseEntry.straight)
        cachePut(fullKey, entry)
        return copyEntry(entry)
    end
    if deadline and os.clock() > deadline then return nil end

    -- Snap the finish onto the nearest drivable road edge within 20 m. The
    -- old _snapToRoad kept the point as soon as any same-level road was near,
    -- so ring routes started beside the road instead of on its centre line.
    local bestEdge = nil
    local scannedEdges = 0
    for _, edge in ipairs(edges) do
        scannedEdges = scannedEdges + 1
        if deadline and scannedEdges % 512 == 0 and os.clock() > deadline then
            return nil
        end
        local id, eid = edge.a, edge.b
        local a, b = edge.posA, edge.posB
        if a and b then
            local vx, vy = b.x - a.x, b.y - a.y
            local l2 = vx * vx + vy * vy
            if l2 > 1e-6 then
                local t = ((finishPos.x - a.x) * vx + (finishPos.y - a.y) * vy) / l2
                if t < 0 then t = 0 elseif t > 1 then t = 1 end
                local px, py = a.x + vx * t, a.y + vy * t
                local pz = a.z + (b.z - a.z) * t
                local hd = math.sqrt((finishPos.x - px) ^ 2 + (finishPos.y - py) ^ 2)
                if hd <= 20 and math.abs(pz - finishPos.z) <= 5 then
                    if not bestEdge or hd < bestEdge.hd - 1e-6
                        or (math.abs(hd - bestEdge.hd) <= 1e-6
                            and (tostring(id) .. "|" .. tostring(eid))
                                < (tostring(bestEdge.a) .. "|" .. tostring(bestEdge.b))) then
                        bestEdge = { a = id, b = eid, t = t, hd = hd,
                            pos = vec3(px, py, pz) }
                    end
                end
            end
        end
    end
    if not bestEdge then return nil end

    local function shortestPath(fromId, toId, blockA, blockB, maxDist)
        local dist = { [fromId] = 0 }
        local prev = {}
        local heapId, heapD, hn = {}, {}, 0
        local function push(id, d)
            hn = hn + 1
            local i = hn
            heapId[i], heapD[i] = id, d
            while i > 1 do
                local p = math.floor(i / 2)
                if heapD[p] <= heapD[i] then break end
                heapId[p], heapId[i] = heapId[i], heapId[p]
                heapD[p], heapD[i] = heapD[i], heapD[p]
                i = p
            end
        end
        local function pop()
            local id, d = heapId[1], heapD[1]
            heapId[1], heapD[1] = heapId[hn], heapD[hn]
            heapId[hn], heapD[hn] = nil, nil
            hn = hn - 1
            local i = 1
            while true do
                local l, r, m = i * 2, i * 2 + 1, i
                if l <= hn and heapD[l] < heapD[m] then m = l end
                if r <= hn and heapD[r] < heapD[m] then m = r end
                if m == i then break end
                heapId[m], heapId[i] = heapId[i], heapId[m]
                heapD[m], heapD[i] = heapD[i], heapD[m]
                i = m
            end
            return id, d
        end
        push(fromId, 0)
        local expanded = 0
        if deadline and os.clock() > deadline then return nil end
        while hn > 0 and expanded < 8000 do
            local id, d = pop()
            if d <= (dist[id] or math.huge) then
                if id == toId then break end
                expanded = expanded + 1
                if deadline and expanded % 64 == 0 and os.clock() > deadline then
                    return nil
                end
                local edges = adj[id]
                if edges then
                    for _, e in ipairs(edges) do
                        local skip = blockA and ((id == blockA and e.id == blockB)
                            or (id == blockB and e.id == blockA))
                        local nd = d + e.dist
                        if not skip and (maxDist == nil or nd <= maxDist)
                            and nd < (dist[e.id] or math.huge) then
                            dist[e.id] = nd
                            prev[e.id] = id
                            push(e.id, nd)
                        end
                    end
                end
            end
        end
        if (dist[toId] or math.huge) == math.huge then return nil end
        local path, cur, guard = {}, toId, 0
        while cur ~= nil and guard < 10000 do
            guard = guard + 1
            path[#path + 1] = cur
            if cur == fromId then break end
            cur = prev[cur]
        end
        if path[#path] ~= fromId then return nil end
        local rev = {}
        for i = #path, 1, -1 do rev[#rev + 1] = path[i] end
        return rev, dist[toId]
    end

    local best = nil
    local function consider(pts)
        if not pts or #pts < 4 then return end
        local cleaned = {}
        local function add(p)
            if not p then return end
            if #cleaned > 0 and cleaned[#cleaned]:distance(p) <= 0.5 then return end
            cleaned[#cleaned + 1] = p
        end
        for _, p in ipairs(pts) do add(p) end
        if cleaned[1]:distance(cleaned[#cleaned]) > 0.5 then add(cleaned[1]) end
        if #cleaned < 4 then return end
        local len = M._ringLength(cleaned)
        if len < 600 or len > 2000 then return end
        local ok = M._ringGeometryValid(cleaned)
        if not ok then return end
        if M._ringOverlapIssue and M._ringOverlapIssue(cleaned) then return end
        local angle, straight, hairpin = M._ringStartMetrics(cleaned)
        local outside = (len < 800 and (800 - len) or 0) + (len > 1500 and (len - 1500) or 0)
        local score = math.abs(len - 1000) + 4 * outside
        if angle > 20 then score = score + (angle - 20) * 6 end
        if angle > 45 then score = score + 200 end
        if straight < 80 then score = score + (80 - straight) * 2 end
        if straight >= 80 and straight <= 120 then score = score - 50 end
        if hairpin then score = score + 500 end
        if not best or score < best.score - 1e-6
            or (math.abs(score - best.score) <= 1e-6 and len < best.len) then
            best = { pts = cleaned, len = len, score = score, angle = angle,
                straight = straight, shifted = false }
        end
    end

    local P = bestEdge.pos
    if bestEdge.t > 0.02 and bestEdge.t < 0.98 then
        local A, B = bestEdge.a, bestEdge.b
        local pAB = shortestPath(A, B, A, B, 4000)
        if pAB and #pAB >= 2 then
            local pts = { P }
            for _, id in ipairs(pAB) do pts[#pts + 1] = nodePos(id) end
            pts[#pts + 1] = P
            consider(pts)
        end
        local pBA = shortestPath(B, A, A, B, 4000)
        if pBA and #pBA >= 2 then
            local pts = { P }
            for _, id in ipairs(pBA) do pts[#pts + 1] = nodePos(id) end
            pts[#pts + 1] = P
            consider(pts)
        end
    else
        local startNode = (bestEdge.t <= 0.02) and bestEdge.a or bestEdge.b
        for _, e in ipairs(adj[startNode] or {}) do
            local path = shortestPath(e.id, startNode, startNode, e.id, 4000)
            if path and #path >= 2 then
                local pts = { P }
                for _, id in ipairs(path) do pts[#pts + 1] = nodePos(id) end
                pts[#pts + 1] = P
                consider(pts)
            end
        end
    end
    if not best then return nil end

    -- If the line sits on a corner, try shifting start/finish 50..100 m along
    -- the loop to the nearest straight where approach and departure align.
    if best.angle > 20 or best.straight < 50 then
        local shiftedBest = nil
        for _, off in ipairs({ 50, -50, 75, -75, 100, -100 }) do
            local cut = M._ringCutClosed(best.pts, off)
            if cut and #cut >= 4 then
                local len = M._ringLength(cut)
                if len >= 600 and len <= 2000 and M._ringGeometryValid(cut)
                    and not (M._ringOverlapIssue and M._ringOverlapIssue(cut)) then
                    local angle, straight, hairpin = M._ringStartMetrics(cut)
                    if angle <= 20 and straight >= 60 and not hairpin then
                        if not shiftedBest or math.abs(off) < math.abs(shiftedBest.off) then
                            shiftedBest = { pts = cut, len = len, angle = angle,
                                straight = straight, off = off }
                        end
                    end
                end
            end
        end
        if shiftedBest then
            best.pts = shiftedBest.pts
            best.len = shiftedBest.len
            best.shifted = true
        end
    end

    local rawTotal = 0
    for i = 2, #best.pts do rawTotal = rawTotal + best.pts[i]:distance(best.pts[i - 1]) end
    if skipRefine then
        if rawTotal < 600 or rawTotal > 2000 then return nil end
        local entry = storeEntry(best.pts, rawTotal, best.shifted, best.angle, best.straight)
        cachePut(baseKey, entry)
        return copyEntry(entry)
    end
    local finalPts, total = refineFinal(best.pts)
    if not finalPts then return nil end
    if rawTotal >= 600 and rawTotal <= 2000 then
        cachePut(baseKey, storeEntry(best.pts, rawTotal, best.shifted, best.angle, best.straight))
    end
    local entry = storeEntry(finalPts, total, best.shifted, best.angle, best.straight)
    cachePut(fullKey, entry)
    return copyEntry(entry)
end

-- Try a few picker candidates until one sits on a valid simple ring loop.
-- Called only when the ring format is being picked, so the extra graph work
-- happens once per race instead of every frame.
M._ringPickFromCandidates = function(items, maxTries)
    if type(items) ~= "table" then return nil end
    M._ringPickDeadline = nil
    local ctx = M._ringGetContext and M._ringGetContext() or nil
    local core = ctx and ctx.core or nil
    local list, seen = {}, {}
    for i = 1, #items do
        local item = items[i]
        if item and item.pos then
            local key = item.id ~= nil and tostring(item.id)
                or string.format("%.2f|%.2f", item.pos.x or 0, item.pos.y or 0)
            if not seen[key] then
                local keep = true
                if core and item.id ~= nil then
                    keep = core[item.id] == true
                end
                if keep then
                    seen[key] = true
                    list[#list + 1] = item
                end
            end
        end
    end
    if #list == 0 then return nil end
    local tries = math.max(1, math.min(#list, tonumber(maxTries) or 128))
    for i = #list, 2, -1 do
        local j = math.random(1, i)
        list[i], list[j] = list[j], list[i]
    end
    local deadline = os.clock() + 1.5
    M._ringPickDeadline = deadline
    local result = nil
    for i = 1, tries do
        if os.clock() > deadline then break end
        local item = list[i]
        local quick = M._buildRingRoute(item.pos, true)
        if quick then
            local full = M._buildRingRoute(quick.finishPos or item.pos)
            if full then
                result = { item = item, route = full }
                break
            end
        end
    end
    M._ringPickDeadline = nil
    return result
end

-- 3..8 checkpoints along the closed loop, never near the start/finish line.
M._generateRingCheckpoints = function(route, routeLen)
    clearCheckpoints()
    if not route or #route < 3 or not routeLen or routeLen <= 0 then return 0 end
    return M._placeCheckpoints(route, { kind = "ring", len = routeLen })
end

-- Finish plane: normal from the last 12 m of the route, forward half-plane
-- only, half-width 13 m, |dz| <= 4.5 m. Ring laps additionally require the
-- route progress to be near the end of the current lap.
M._setFinishNormal = function(route, finishPos)
    M._racePath.finishNormal = nil
    M._racePath.finishHalfWidth = 13
    M._racePath.finishDz = 4.5
    if not route or #route < 2 or not finishPos then return nil end
    local len = route[#route].dist or M._racePath.len or 0
    if len <= 1 then return nil end
    local prev = pointAtDistance(route, math.max(0, len - 12))
    if not prev then return nil end
    local dx, dy = finishPos.x - prev.x, finishPos.y - prev.y
    local last = route[#route].pos
    if last and last:distance(finishPos) > 8 then
        dx, dy = last.x - prev.x, last.y - prev.y
    end
    local l = math.sqrt(dx * dx + dy * dy)
    if l < 0.5 then return nil end
    local n = vec3(dx / l, dy / l, 0)
    M._racePath.finishNormal = n
    return n
end

M._finishCrossed = function(pos, requireProgress)
    if not pos or not M._race.finishPos then return false end
    local n = M._racePath.finishNormal
    if not n then return pos:distance(M._race.finishPos) <= (M._race.finishRadius or 15) end
    local dx, dy, dz = pos.x - M._race.finishPos.x, pos.y - M._race.finishPos.y, pos.z - M._race.finishPos.z
    local along = dx * n.x + dy * n.y
    if along < 0 then return false end
    local lateral = math.abs(dx * n.y - dy * n.x)
    if lateral > (M._racePath.finishHalfWidth or 13) then return false end
    if math.abs(dz) > (M._racePath.finishDz or 4.5) then return false end
    if requireProgress then
        if along > 60 then return false end
        local at = M._racePath.lastAt
        if at == nil then return false end
        if at < (M._racePath.len or 0) - 120 then return false end
    end
    return true
end

M._finishZone = function(pos)
    if not pos or not M._race.finishPos then return false end
    return pos:distance(M._race.finishPos) <= math.max(M._race.finishRadius or 15, 20) + 15
end

-- Last 60-100 m before the finish: no local turn above 25 degrees and the
-- overall direction over the last ~70 m matches the final 10 m within 22.
M._finishApproachStraight = function(route, len, fPos)
    if not route or #route < 2 or not len or len < 100 or not fPos then return false end
    local worst = 0
    for d = len - 80, len, 10 do
        local ang = routeTurnAngleDeg(route, math.max(0, d), 15)
        if ang > worst then worst = ang end
    end
    if worst > 25 then return false end
    local p1 = pointAtDistance(route, len - 70)
    local p2 = pointAtDistance(route, len - 40)
    local p3 = pointAtDistance(route, len - 10)
    if not p1 or not p2 or not p3 then return false end
    local d1 = p2 - p1
    local d2 = fPos - p3
    d1.z, d2.z = 0, 0
    if d1:length() < 2 or d2:length() < 2 then return false end
    d1:normalize()
    d2:normalize()
    local dot = math.max(-1, math.min(1, d1:dot(d2)))
    return math.deg(math.acos(dot)) <= 22
end

-- Straight runoff after a finish along the road graph, in the finish
-- direction (within 25 degrees of the normal). Returns nil when the map has
-- no usable road graph (caller skips the check), otherwise meters achieved.
M._runoffLength = function(fPos, normal, maxDist)
    if not fPos or not normal then return nil end
    maxDist = maxDist or 150
    local nodes = nil
    pcall(function()
        local md = map and map.getMap and map:getMap()
        if md then nodes = md.nodes end
    end)
    if not nodes or next(nodes) == nil then return nil end
    local cg = M._blockedGraph and M._blockedGraph() or nil
    if cg and M._noComponentCg then cg = M._noComponentCg(cg) end
    local rg = M._roadGraph and M._roadGraph() or nil
    if not rg then return nil end
    local function posOf(id)
        local n = nodes[id]
        if n and n.pos then return vec3(n.pos.x, n.pos.y, n.pos.z) end
        return nil
    end
    local maxDot = math.cos(math.rad(25))
    local function walk(nodeId, prevId, startTotal)
        local total = startTotal
        local curId, prev = nodeId, prevId
        local curNode, curPos = nodes[nodeId], posOf(nodeId)
        local steps = 0
        while curNode and total < maxDist and steps < 160 do
            steps = steps + 1
            local bestNb, bestDot, bestPos = nil, nil, nil
            for _, edge in ipairs(rg.adj[curId] or {}) do
                local linkId, link = edge.id, edge.link
                if linkId ~= prev and link and (tonumber(link.drivability) or 0) >= 0.05
                    and M._isOpenRoadLink(link, curId, linkId, cg) then
                    local tp = posOf(linkId)
                    if tp then
                        local vx, vy = tp.x - curPos.x, tp.y - curPos.y
                        local l = math.sqrt(vx * vx + vy * vy)
                        if l > 0.5 then
                            local dot = (vx * normal.x + vy * normal.y) / l
                            if dot >= maxDot then
                                local lx, ly = tp.x - fPos.x, tp.y - fPos.y
                                local lateral = math.abs(lx * normal.y - ly * normal.x)
                                if lateral <= 15 and (not bestDot or dot > bestDot) then
                                    bestDot, bestNb, bestPos = dot, linkId, tp
                                end
                            end
                        end
                    end
                end
            end
            if not bestNb then break end
            total = total + curPos:distance(bestPos)
            prev, curId, curNode, curPos = curId, bestNb, nodes[bestNb], bestPos
        end
        return total
    end
    -- Start from every road edge near the finish (not only graph nodes, since
    -- nodes on highways can be far apart) and follow the road along the finish
    -- normal, allowing gentle curves up to 25 degrees and 15 m lateral drift.
    local bestRun = 0
    for id, node in pairs(nodes) do
        if node and node.pos and rg.adj[id] and M._nodeAllowed(cg, id, node) then
            local a = posOf(id)
            for _, edge in ipairs(rg.adj[id]) do
                local linkId, link = edge.id, edge.link
                if tostring(id) < tostring(linkId)
                    and link and (tonumber(link.drivability) or 0) >= 0.05
                    and M._isOpenRoadLink(link, id, linkId, cg) then
                    local b = posOf(linkId)
                    if b then
                        local vx, vy = b.x - a.x, b.y - a.y
                        local l2 = vx * vx + vy * vy
                        if l2 > 1e-6 then
                            local t = ((fPos.x - a.x) * vx + (fPos.y - a.y) * vy) / l2
                            local tc = math.max(0, math.min(1, t))
                            local qx, qy = a.x + vx * tc, a.y + vy * tc
                            local qz = a.z + (b.z - a.z) * tc
                            local hx, hy = fPos.x - qx, fPos.y - qy
                            local hd = math.sqrt(hx * hx + hy * hy)
                            if hd <= 30 and math.abs(qz - fPos.z) <= 8 then
                                local segLen = a:distance(b)
                                local hlen = math.sqrt(l2)
                                local dirx, diry = vx / hlen, vy / hlen
                                local dotFwd = dirx * normal.x + diry * normal.y
                                if dotFwd >= maxDot then
                                    local leg = (1 - tc) * segLen + hd
                                    local run = walk(linkId, id, leg)
                                    if run > bestRun then bestRun = run end
                                end
                                if -dotFwd >= maxDot then
                                    local leg = tc * segLen + hd
                                    local run = walk(id, linkId, leg)
                                    if run > bestRun then bestRun = run end
                                end
                            end
                        end
                    end
                end
            end
        end
    end
    return bestRun
end

-- Reject routes that double back on themselves along the same road: two
-- non-adjacent sections (>=250 m apart along the route) run within a
-- checkpoint radius, opposite directions, at the same height. On such routes
-- the matcher can stick to the parallel leg and the checkpoints of one leg sit
-- inside the trigger radius of the other.
M._routeSelfOverlapIssue = function(route, routeLen, gapLimit)
    if not route or #route < 16 then return nil end
    local total = tonumber(routeLen) or tonumber(route[#route] and route[#route].dist) or 0
    if total < 250 then return nil end
    local maxGap = tonumber(gapLimit) or 36
    local stride = math.max(1, math.ceil(#route / 500))
    local samples = {}
    for i = 1, #route, stride do
        local item = route[i]
        local p = item and (item.pos or item) or nil
        local nextItem = route[math.min(#route, i + stride)]
        local q = nextItem and (nextItem.pos or nextItem) or p
        if p and p.x and p.y and p.z and q and q.x and q.y then
            local dx, dy = q.x - p.x, q.y - p.y
            local l = math.sqrt(dx * dx + dy * dy)
            if l >= 0.5 then
                samples[#samples + 1] = {
                    x = p.x, y = p.y, z = p.z,
                    d = tonumber(item.dist) or 0,
                    nx = dx / l, ny = dy / l,
                }
            end
        end
    end
    local hits = 0
    for a = 1, #samples do
        local A = samples[a]
        for b = a + 1, #samples do
            local B = samples[b]
            local sep = B.d - A.d
            if sep > 250 then
                local dx, dy = A.x - B.x, A.y - B.y
                local h2 = dx * dx + dy * dy
                if h2 <= maxGap * maxGap and math.abs(A.z - B.z) <= 7
                    and A.nx * B.nx + A.ny * B.ny < -0.5 then
                    hits = hits + 1
                    if hits >= 3 then
                        return string.format("self_overlap %.0fm@%.0fm", math.sqrt(h2), A.d)
                    end
                end
            end
        end
    end
    return nil
end

-- Ring loops must not double back along a single road (parallel carriageways
-- or a U-turn loop 7-12 m apart): the matcher snaps onto the opposite leg and
-- the server sees route jumps as cuts. 18 m is below the 25 m parallel
-- branches of normal race-park loops, so those stay eligible.
M._ringOverlapIssue = function(points)
    if not points or #points < 16 then return nil end
    local route, total = {}, 0
    local prev = nil
    for i = 1, #points do
        local item = points[i]
        local p = item
        -- BeamNG vec3 is a userdata struct: reading .pos on it throws instead
        -- of returning nil, so only unwrap {pos=...} route entries in tables.
        if type(item) == "table" then
            local ok, inner = pcall(function() return item.pos end)
            if ok and inner then p = inner end
        end
        if p and p.x and p.y and p.z then
            if prev then
                local dx, dy, dz = p.x - prev.x, p.y - prev.y, p.z - prev.z
                total = total + math.sqrt(dx * dx + dy * dy + dz * dz)
            end
            route[#route + 1] = { pos = p, dist = total }
            prev = p
        end
    end
    if #route < 16 then return nil end
    local first, last = route[1], route[#route]
    if first and last then
        local dx = first.pos.x - last.pos.x
        local dy = first.pos.y - last.pos.y
        local dz = first.pos.z - last.pos.z
        local closeDist = math.sqrt(dx * dx + dy * dy + dz * dz)
        if closeDist > 0.5 then
            total = total + closeDist
            route[#route + 1] = { pos = first.pos, dist = total }
        end
    end
    if not M._routeSelfOverlapIssue then return nil end
    return M._routeSelfOverlapIssue(route, total, 18)
end

-- Shared rally stage check: hard length 1.2-6 km, detour factor <=3, a
-- straight finish approach, >=80 m runoff in the finish direction and no
-- crest in the last 30 m. Returns nil for a valid stage or the reason string
-- used by ke_rally_unavailable.
M._rallyStageIssue = function(startPos, finishPos, route, routeLen)
    if not startPos or not finishPos then return "no_route" end
    if not route or #route < 2 or not routeLen or routeLen <= 0 then
        return "no_route"
    end
    if routeLen < 1200 or routeLen > 6000 then
        return string.format("length %.0f", routeLen)
    end
    local straight = startPos:distance(finishPos)
    if straight < 50 or routeLen / math.max(1, straight) > 3 then
        return "detour"
    end
    if not M._finishApproachStraight(route, routeLen, finishPos) then
        return "finish_not_straight"
    end
    local lastP = pointAtDistance(route, routeLen)
    local prevP = pointAtDistance(route, math.max(0, routeLen - 15))
    local a = pointAtDistance(route, math.max(0, routeLen - 30))
    local b = pointAtDistance(route, math.max(0, routeLen - 15))
    if not lastP or not prevP or (lastP - prevP):length() < 0.5 then
        return "finish_direction"
    end
    local dxn, dyn = lastP.x - prevP.x, lastP.y - prevP.y
    local nl = math.sqrt(dxn * dxn + dyn * dyn)
    if nl < 1e-6 then return "finish_direction" end
    local nrm = vec3(dxn / nl, dyn / nl, 0)
    local run = M._runoffLength(lastP, nrm, 150)
    if run and run < 80 then return string.format("runoff %.0f", run) end
    if a and b and lastP
        and math.abs(lastP.z - 2 * b.z + a.z) > 3 then
        return "crest"
    end
    local overlap = M._routeSelfOverlapIssue(route, routeLen)
    if overlap then return "self_overlap" end
    return nil
end

-- Finish-only rally validation used by the finish picker before replying:
-- the finish point must have a straight road approach behind it, at least
-- 80 m of runoff in the same direction and no crest in the last 30 m. Both
-- road directions through the candidate node are checked; length/detour of
-- the full start->finish route stays in _rallyStageIssue (start picker and
-- ke_prepare). Returns nil when valid, otherwise a reason string.
M._rallyFinishIssue = function(finishPos, item)
    if not finishPos then return "no_finish" end
    local mapData = map and map.getMap and map.getMap() or nil
    if not mapData or not mapData.nodes then return nil end
    local nodes = mapData.nodes
    local rg = M._roadGraph and M._roadGraph(mapData) or nil
    if not rg then return nil end
    local cg = M._blockedGraph and M._blockedGraph() or nil
    if cg and M._noComponentCg then cg = M._noComponentCg(cg) end
    local nodeId = item and item.id
    if nodeId == nil then
        local bestD = 15
        for id, node in pairs(nodes) do
            if node and node.pos and rg.adj[id] and M._nodeAllowed(cg, id, node) then
                local dx, dy = node.pos.x - finishPos.x, node.pos.y - finishPos.y
                local d = math.sqrt(dx * dx + dy * dy)
                if d < bestD then bestD, nodeId = d, id end
            end
        end
    end
    if nodeId == nil then return nil end
    local node = nodes[nodeId]
    if not node or not node.pos then return nil end
    local startPos = vec3(node.pos.x, node.pos.y, node.pos.z)
    local function posOf(id)
        local n = nodes[id]
        if n and n.pos then return vec3(n.pos.x, n.pos.y, n.pos.z) end
        return nil
    end
    local cos25 = math.cos(math.rad(25))
    local function walk(fromId, dirx, diry, maxDist, collect)
        local curId, prevId = fromId, nil
        local curPos = posOf(curId)
        local total = 0
        local pts = collect and { curPos } or nil
        local steps = 0
        while curPos and total < maxDist and steps < 160 do
            steps = steps + 1
            local bestNb, bestDot, bestPos = nil, nil, nil
            for _, edge in ipairs(rg.adj[curId] or {}) do
                local linkId, link = edge.id, edge.link
                if linkId ~= prevId and link and (tonumber(link.drivability) or 0) >= 0.05
                    and M._isOpenRoadLink(link, curId, linkId, cg) then
                    local nb = nodes[linkId]
                    if nb and nb.pos and M._nodeAllowed(cg, linkId, nb) then
                        local tp = posOf(linkId)
                        local vx, vy = tp.x - curPos.x, tp.y - curPos.y
                        local l = math.sqrt(vx * vx + vy * vy)
                        if l > 0.5 then
                            local dot = (vx * dirx + vy * diry) / l
                            if dot >= cos25 then
                                local lx, ly = tp.x - startPos.x, tp.y - startPos.y
                                local lateral = math.abs(lx * diry - ly * dirx)
                                if lateral <= 15 and (not bestDot or dot > bestDot) then
                                    bestDot, bestNb, bestPos = dot, linkId, tp
                                end
                            end
                        end
                    end
                end
            end
            if not bestNb then break end
            total = total + curPos:distance(bestPos)
            if collect then pts[#pts + 1] = bestPos end
            prevId, curId, curPos = curId, bestNb, bestPos
        end
        return total, pts
    end
    local lastWhy = "finish_not_straight"
    for _, edge in ipairs(rg.adj[nodeId] or {}) do
        local linkId, link = edge.id, edge.link
        local driv = (link and link.drivability) or 0
        if driv >= 0.05 and M._isOpenRoadLink(link, nodeId, linkId, cg) then
            local nb = nodes[linkId]
            if nb and nb.pos and M._nodeAllowed(cg, linkId, nb) then
                local dx, dy = nb.pos.x - startPos.x, nb.pos.y - startPos.y
                local l = math.sqrt(dx * dx + dy * dy)
                if l > 0.5 then
                    local nx, ny = dx / l, dy / l
                    local run = walk(nodeId, nx, ny, 150, false)
                    if run >= 80 then
                        local backLen, backPts = walk(nodeId, -nx, -ny, 130, true)
                        if backLen >= 100 and backPts then
                            local route, routeLen, prev = {}, 0, nil
                            for i = #backPts, 1, -1 do
                                local p = backPts[i]
                                if prev then routeLen = routeLen + p:distance(prev) end
                                route[#route + 1] = { pos = vec3(p.x, p.y, p.z), dist = routeLen }
                                prev = p
                            end
                            if M._finishApproachStraight(route, routeLen, startPos) then
                                local lastP = pointAtDistance(route, routeLen)
                                local prevP = pointAtDistance(route, math.max(0, routeLen - 15))
                                if lastP and prevP and (lastP - prevP):length() >= 0.5 then
                                    local a = pointAtDistance(route, math.max(0, routeLen - 30))
                                    local b = pointAtDistance(route, math.max(0, routeLen - 15))
                                    if a and b and math.abs(lastP.z - 2 * b.z + a.z) > 3 then
                                        lastWhy = "crest"
                                    else
                                        return nil
                                    end
                                else
                                    lastWhy = "finish_direction"
                                end
                            else
                                lastWhy = "finish_not_straight"
                            end
                        else
                            lastWhy = string.format("approach %.0f", backLen)
                        end
                    else
                        lastWhy = string.format("runoff %.0f", run)
                    end
                end
            end
        end
    end
    return lastWhy
end

-- One diagnostic line per checkpoint/reason: written to the normal client log
-- via _pickDiag so a missed checkpoint can be investigated from the live log.
M._checkpointRefuse = function(idx, reason, meta, pos)
    local key = tostring(idx) .. ":" .. tostring(reason)
    M._cpDiagLogged = M._cpDiagLogged or {}
    if M._cpDiagLogged[key] then return end
    M._cpDiagLogged[key] = true
    local dx, dy, dz = 0, 0, 0
    local hdist, at, diff, dot = -1, M._racePath and M._racePath.lastAt or nil, nil, nil
    if meta and pos and meta.pos then
        dx, dy, dz = pos.x - meta.pos.x, pos.y - meta.pos.y, pos.z - meta.pos.z
        hdist = math.sqrt(dx * dx + dy * dy)
        diff = (at ~= nil and meta.routeDist) and (at - meta.routeDist) or nil
        if meta.dir then dot = dx * meta.dir.x + dy * meta.dir.y end
    end
    local speed = nil
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        local v = veh and veh:getVelocity()
        if v then speed = math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z) end
    end)
    local detail = string.format(
        "lastAt=%s routeDist=%s diff=%s hdist=%.1f dz=%.1f dot=%s dt=%s speed=%s fmt=%s cp=%d/%d ring=%s",
        tostring(at), tostring(meta and meta.routeDist), tostring(diff), hdist or -1, math.abs(dz),
        dot ~= nil and string.format("%.1f", dot) or "nil",
        tostring(M._lastFrameDt), speed and string.format("%.0f", speed) or "nil",
        tostring(M._raceFormatKey), tonumber(M._race.currentCpIdx) or 0, #(M._race.checkpoints or {}),
        tostring(M._ringActive == true))
    M._pickDiag("cp", tostring(idx) .. ":" .. tostring(reason), idx, detail)
end

M._checkpointHit = function(idx, pos, progressOverride)
    local cpPos = M._race.checkpoints[idx]
    if not cpPos or not pos then return false end
    local meta = M._cpMeta and M._cpMeta[idx]
    if not meta then return pos:distance(cpPos) <= 30 end
    local dx, dy, dz = pos.x - meta.pos.x, pos.y - meta.pos.y, pos.z - meta.pos.z
    local r = meta.radius or 18
    local h2 = dx * dx + dy * dy
    if h2 > r * r then
        if h2 <= (r + 10) * (r + 10) then M._checkpointRefuse(idx, "radius", meta, pos) end
        return false
    end
    if math.abs(dz) > 6 then
        M._checkpointRefuse(idx, "height", meta, pos)
        return false
    end
    local dir = meta.dir
    local dot = dir and (dx * dir.x + dy * dir.y) or 0
    if dir and dot < -2 then
        M._checkpointRefuse(idx, "behind_plane", meta, pos)
        return false
    end
    local at = progressOverride
    if at == nil then at = M._racePath.lastAt end
    if at ~= nil and meta.routeDist then
        -- Progress is refreshed on ~0.5 s frames; keep the same 120 m window
        -- for sprint/heat_final as for rings so a lagging sample does not
        -- silently reject a real pass.  On routes that double back along a
        -- parallel road the matcher can stay on the opposite leg for a while;
        -- the physical gate (radius, height and plane above) already proves an
        -- honest pass, so accept it and let the caller re-anchor the matcher.
        local tol = 120
        if math.abs(at - meta.routeDist) > tol then
            if progressOverride ~= nil then
                M._checkpointRefuse(idx, "progress", meta, pos)
                return false
            end
            M._checkpointRefuse(idx, "progress_accept", meta, pos)
        end
    end
    return true
end

-- Swept checkpoint test: a frame hitch can jump the car from before the
-- checkpoint plane to beyond the trigger radius. Detect a forward plane
-- crossing on the segment prevPos..pos (short segments only, so a teleport is
-- never counted).
M._checkpointSweptHit = function(idx, prevPos, pos, dt)
    if not prevPos or not pos then return false end
    local meta = M._cpMeta and M._cpMeta[idx]
    if not meta or not meta.dir or not meta.routeDist then return false end
    local segLen = prevPos:distance(pos)
    if segLen < 0.01 or segLen > 150 then return false end
    local pdx, pdy = prevPos.x - meta.pos.x, prevPos.y - meta.pos.y
    local cdx, cdy = pos.x - meta.pos.x, pos.y - meta.pos.y
    local prevDot = pdx * meta.dir.x + pdy * meta.dir.y
    local curDot = cdx * meta.dir.x + cdy * meta.dir.y
    if not (prevDot < -2 and curDot >= -2) then return false end
    local span = curDot - prevDot
    local t = span ~= 0 and ((-2 - prevDot) / span) or 1
    t = math.max(0, math.min(1, t))
    local ix = prevPos.x + (pos.x - prevPos.x) * t
    local iy = prevPos.y + (pos.y - prevPos.y) * t
    local iz = prevPos.z + (pos.z - prevPos.z) * t
    local dx, dy, dz = ix - meta.pos.x, iy - meta.pos.y, iz - meta.pos.z
    local r = meta.radius or 18
    if dx * dx + dy * dy > r * r then return false end
    if math.abs(dz) > 6 then return false end
    local at = M._racePath.lastAt
    if at ~= nil and math.abs(at - meta.routeDist) > 120 then
        M._checkpointRefuse(idx, "progress_accept", meta, pos)
    end
    M._pickDiag("cp", tostring(idx) .. ":swept_hit", idx,
        string.format("seg=%.1f dt=%s lastAt=%s routeDist=%s", segLen,
            tostring(dt or M._lastFrameDt), tostring(at), tostring(meta.routeDist)))
    return true
end

M._updateActiveGpsTarget = function()
    pcall(function()
        if not (core_groundMarkers and core_groundMarkers.setPath) then return end
        local mission = M._mission
        if M._race.checkpointsEnabled and M._race.currentCpIdx <= #M._race.checkpoints then
            -- setPath accepts a single waypoint, but a table is safest across
            -- game versions (vec3 can be a table or userdata).
            core_groundMarkers.setPath({ M._race.checkpoints[M._race.currentCpIdx] })
        elseif M._race.finishPos then
            core_groundMarkers.setPath({ M._race.finishPos })
        elseif mission and mission.active and mission.target then
            -- Solo mission target shares the GPS waypoint with the race; the
            -- race always wins while it owns the route.
            local t = mission.target
            core_groundMarkers.setPath({ vec3(t.x, t.y, t.z) })
        elseif M._bus and M._bus.active and M._bus.target then
            -- Bus shift stop marker: mission (taxi/delivery) wins over bus.
            local t = M._bus.target
            core_groundMarkers.setPath({ vec3(t.x, t.y, t.z) })
        else
            core_groundMarkers.setPath(nil)
        end
        if M._markerSync then M._markerSync() end
    end)
end

-- ================= NATIVE BEAMNG RACE MARKERS =================
-- BeamNG ships the checkpoint visuals its own scenarios use
-- (scenario/raceMarkers/*): side columns, rings, hologram gates. They are
-- plain TSStatic objects with an instance colour, so they are client-side
-- only and safe in multiplayer. The hand-drawn debug beams stay as the
-- fallback: the HUD toggle selects them, and a failed require (older build,
-- broken mod pack) selects them automatically.
M._markerState = {
    checked = false,
    module = nil,
    failed = false,
    cp = nil,
    cpKey = nil,
    finish = nil,
    finishKey = nil,
    mission = nil,
    missionKey = nil,
    bus = nil,
    busKey = nil,
    diag = nil,
}
M.ui.markers = true -- native markers on by default

M._markerDiag = function(reason)
    local st = M._markerState
    if st.diag == reason then return end
    st.diag = reason
    local msg = "[KunetskaEvents] native race markers unavailable: " .. tostring(reason)
    print(msg)
    if log then pcall(log, "W", msg) end
end

M._markerModule = function()
    local st = M._markerState
    if st.checked then return st.module end
    st.checked = true
    local ok, mod = pcall(require, "scenario/race_marker")
    if ok and type(mod) == "table" and mod.createRaceMarker then
        st.module = mod
        return mod
    end
    st.failed = true
    M._markerDiag("scenario/race_marker is not loaded")
    return nil
end

M._markerCreate = function(markerType)
    local mod = M._markerModule()
    if not mod then return nil end
    local ok, marker = pcall(function()
        local m = mod.createRaceMarker(true, markerType)
        m:createMarkers()
        return m
    end)
    if not ok or not marker then
        M._markerState.failed = true
        M._markerDiag("could not create " .. tostring(markerType))
        return nil
    end
    return marker
end

-- Recolour one mode so the race keeps its own language: blue checkpoints and
-- the green finish, instead of BeamNG's red checkpoint and blue finish.
M._markerTint = function(marker, mode, rgb)
    local info = marker and marker.modeInfos and marker.modeInfos[mode]
    if not info then return end
    info.color = { rgb[1], rgb[2], rgb[3] }
    info.baseColor = { 1, 1, 1 }
end

M._markerApply = function(marker, pos, radius, mode, normal, rgb)
    if not marker or not pos then return end
    pcall(function()
        marker:setToCheckpoint({
            pos = vec3(pos),
            radius = radius,
            normal = normal,
            up = vec3(0, 0, 1),
            mode = mode,
        })
        M._markerTint(marker, mode, rgb)
        marker:setMode(mode)
    end)
end

-- Travel direction at a race point: the route segment there, otherwise the
-- car's heading. The ring marker needs it, or the hoop lies flat on the road.
M._busStopDir = function(b, idx)
    if type(b) ~= "table" or type(b.stops) ~= "table" then return nil end
    local n = #b.stops
    if n < 2 then return nil end
    local i = tonumber(idx) or tonumber(b.stopIndex) or 1
    i = math.max(1, math.min(n, math.floor(i)))
    local a, c
    if i >= n then
        a, c = b.stops[i - 1], b.stops[i]
    else
        a, c = b.stops[i], b.stops[i + 1]
    end
    if type(a) ~= "table" or type(c) ~= "table" then return nil end
    local dx = (tonumber(c.x) or 0) - (tonumber(a.x) or 0)
    local dy = (tonumber(c.y) or 0) - (tonumber(a.y) or 0)
    local len = math.sqrt(dx * dx + dy * dy)
    if len <= 0.01 then return nil end
    return vec3(dx / len, dy / len, 0)
end

M._busMarkerDir = function(b, target)
    local dir = M._busStopDir(b, b and b.stopIndex)
    if dir then return dir end
    return M._markerDir(target)
end

M._markerDir = function(pos)
    local route = M._racePath and M._racePath.route
    if route and #route > 1 and pos then
        local bestI, bestD = nil, math.huge
        for i = 1, #route do
            local p = route[i].pos
            if p then
                local dx, dy, dz = p.x - pos.x, p.y - pos.y, p.z - pos.z
                local d = dx * dx + dy * dy + dz * dz
                if d < bestD then bestD, bestI = d, i end
            end
        end
        if bestI then
            local a = route[math.max(1, bestI - 1)].pos
            local b = route[math.min(#route, bestI + 1)].pos
            if a and b then
                local dir = vec3(b.x - a.x, b.y - a.y, b.z - a.z)
                if dir:length() > 0.5 then return dir:normalized() end
            end
        end
    end
    local veh = be and be:getPlayerVehicle(0)
    if veh then
        local d = veh:getDirectionVector()
        if d then
            local flat = vec3(d.x, d.y, 0)
            if flat:length() > 0.01 then return flat:normalized() end
        end
    end
    return nil
end

M._markerDrop = function(key)
    local st = M._markerState
    local marker = st[key]
    if marker then
        pcall(function() marker:clearMarkers() end)
    end
    st[key] = nil
    st[key .. "Key"] = nil
end

M._markerClear = function(keepMission)
    M._markerDrop("cp")
    M._markerDrop("finish")
    if not keepMission then
        M._markerDrop("mission")
        M._markerDrop("bus")
    end
    local st = M._markerState
    st.lastCpIdx = nil
    st.lastActive = nil
    st.lastFinishPos = nil
    st.lastRadius = nil
end

M._markerWanted = function()
    local st = M._markerState
    if M.ui.markers == false or st.failed then return false end
    if M._race.localFinished then return false end
    return M._race.raceActive or M._race.finishPos ~= nil
end

-- The finish gate/beam is visible only when no checkpoints remain in a
-- point-to-point race (including countdown/prepare, not just racing). Ring
-- shares start/finish; checkpoint-less formats show the finish immediately.
M._finishMarkerVisible = function()
    if not M._race.finishPos then return false end
    if M._race.localFinished then return false end
    if M._ringActive or not M._race.checkpointsEnabled then return true end
    return M._race.currentCpIdx > #M._race.checkpoints
end

M._markerSync = function(force)
    local st = M._markerState
    local raceWanted = M._markerWanted()
    local mission = M._mission
    local missionWanted = mission and mission.active and mission.target
        and M.ui.markers ~= false and not st.failed
    local bus = M._bus
    local busWanted = bus and bus.active and bus.target
        and M.ui.markers ~= false and not st.failed
    if not raceWanted and not missionWanted and not busWanted then
        if st.cp or st.finish or st.mission or st.bus then M._markerClear() end
        return
    end
    if not M._markerModule() then
        M._markerClear()
        return
    end
    if missionWanted then
        local t = mission.target
        local key = string.format("%.1f|%.1f|%.1f", t.x, t.y, t.z)
        if key ~= st.missionKey then
            st.mission = st.mission or M._markerCreate("ringMarker")
            if st.mission then
                local isDelivery = mission.format == "delivery"
                local rgb = isDelivery and { 0.23, 0.51, 0.97 } or { 0.96, 0.77, 0.09 }
                M._markerApply(st.mission, t, 8, "final", M._markerDir(t), rgb)
                st.missionKey = key
            end
        end
    elseif st.mission then
        M._markerDrop("mission")
    end
    if busWanted and not missionWanted then
        local t = bus.target
        local key = string.format("%.1f|%.1f|%.1f", t.x, t.y, t.z)
        if key ~= st.busKey then
            st.bus = st.bus or M._markerCreate("sideColumnMarker")
            if st.bus then
                M._markerApply(st.bus, t, 15, "default", M._busMarkerDir(bus, t), { 0.95, 0.62, 0.13 })
                st.busKey = key
            end
        end
    elseif st.bus then
        M._markerDrop("bus")
    end
    if not raceWanted then
        if st.cp then M._markerDrop("cp") end
        if st.finish then M._markerDrop("finish") end
        st.lastCpIdx, st.lastActive = nil, nil
        st.lastFinishPos, st.lastRadius = nil, nil
        return
    end
    -- Called every frame, so the real work only runs when the target changes.
    if not force and st.lastCpIdx == M._race.currentCpIdx and st.lastActive == M._race.raceActive
        and st.lastFinishPos == M._race.finishPos and st.lastRadius == M._race.finishRadius then
        return
    end
    st.lastCpIdx, st.lastActive = M._race.currentCpIdx, M._race.raceActive
    st.lastFinishPos, st.lastRadius = M._race.finishPos, M._race.finishRadius

    local cp = nil
    if M._race.raceActive and M._race.checkpointsEnabled and M._race.currentCpIdx <= #M._race.checkpoints then
        cp = M._race.checkpoints[M._race.currentCpIdx]
    end
    local cpKey = cp and string.format("%d|%.1f|%.1f|%.1f", M._race.currentCpIdx, cp.x, cp.y, cp.z) or nil
    if cpKey then
        if cpKey ~= st.cpKey then
            st.cp = st.cp or M._markerCreate("sideColumnMarker")
            if not st.cp then return end
            -- 15 m half-width: a 30 m gate, close to the 30 m checkpoint
            -- trigger without drawing a wall across the road.
            M._markerApply(st.cp, cp, 15, "default", M._markerDir(cp), { 0.15, 0.75, 1.0 })
            st.cpKey = cpKey
        end
    elseif st.cp then
        M._markerDrop("cp")
    end

    local showFinish = M._finishMarkerVisible()
    local finishKey = showFinish and string.format("%.1f|%.1f|%.1f|%.1f",
        M._race.finishPos.x, M._race.finishPos.y, M._race.finishPos.z, M._race.finishRadius or 0) or nil
    if finishKey then
        if finishKey ~= st.finishKey then
            st.finish = st.finish or M._markerCreate("ringMarker")
            if not st.finish then return end
            M._markerApply(st.finish, M._race.finishPos, M._race.finishRadius, "final", M._markerDir(M._race.finishPos), { 0.1, 0.95, 0.35 })
            st.finishKey = finishKey
        end
    elseif st.finish then
        M._markerDrop("finish")
    end
end

M._markerUpdate = function(dt)
    local st = M._markerState
    if not st.cp and not st.finish and not st.mission and not st.bus then return end
    pcall(function()
        if st.cp then st.cp:update(dt, 0) end
        if st.finish then st.finish:update(dt, 0) end
        if st.mission then st.mission:update(dt, 0) end
        if st.bus then st.bus:update(dt, 0) end
    end)
end

-- HUD setting: 1 keeps the native markers, 0 forces the debug beams.
function ke_uiSetMarkers(value)
    local text = tostring(value or "")
    M.ui.markers = not (text == "0" or text == "false" or text == "")
    M._markerClear()
    M._markerSync()
    return M.ui.markers
end
M.ke_uiSetMarkers = ke_uiSetMarkers

-- Ring format HUD state: { show, lap, total, lap_time, last_lap, best_lap,
-- finished, running }. `running` tells the HUD whether the local lap clock
-- ticks (false during the countdown), `lap_time` is frozen on the final lap.
M._emitRingHud = function(payload)
    if not M.modulesHud then return end
    local data = payload or { show = false }
    if data.show == nil then data.show = true end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaRing", data)
        end
    end)
end

M._ringHudPayload = function(lap, total, lapTime, lastLap, bestLap, finished, running)
    return {
        show = true,
        lap = lap,
        total = total,
        lap_time = lapTime or 0,
        last_lap = lastLap,
        best_lap = bestLap,
        finished = finished == true,
        running = running == true,
    }
end


-- Explicitly hide the pre-race roulette on stop/prepare: a leftover reel must
-- never cover the car pick/vote overlay of the next race attempt.
M._hideRouletteHud = function()
    local had = M._rouletteHud ~= nil
    M._rouletteHud = nil
    M._rouletteHudSentAt = nil
    M._rouletteHudResent = nil
    if not had or not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaRaceRoulette", { show = false })
        end
    end)
end

M._clearMarkers = function()
    -- Race teardown keeps the active solo-mission ring/GPS alive.
    if M._markerClear then M._markerClear(true) end
    M._race.preStartFreeze = false
    M._race.finishFreeze = false
    M._race.finishPos = nil
    M._race.raceActive = false
    M._race.derbyMode = false
    M._ringActive = false
    M._ringLap = 1
    M._ringCooldown = 0
    M._ringLapStart = nil
    M._ringLastLap = nil
    M._ringBestLap = nil
    if M._emitRingHud then M._emitRingHud({ show = false }) end
    M._racePath.route = nil
    M._racePath.len = 0
    M._racePath.startPos = nil
    M._racePath.finishLockedAt = 0
    M._racePath.lastAt = nil
    M._racePath.lastPos = nil
    M._cpPrevPos = nil
    M._rt.pendingTeleport = nil
    M._rt.tempFreezeTimer = 0
    M._setVehicleFreeze(false)
    M._audio.stopNightTrack()
    clearPowerups()
    clearCheckpoints()
    M._rt.lastVel = nil
    M._rt.hitCooldown = 0
    -- Catch-up boost charges only live for the duration of a race.
    M._balance = nil
    M._resetBoost(true)
    M._dynastyTrackEventId = nil
    M._repairDebounceAt = nil
    M._finishLockToastAt = nil
    -- Stop/DNF/end-mission ends the finish attempt: the next finish sends
    -- ke_arrived again.
    M._arrivedSent = nil
    M._recoverReadyAt = nil
    M._recoverReqAt = nil
    M._recoverUntil = nil
    -- Drop any pending roulette HUD resend and hide a live reel too.
    if M._hideRouletteHud then M._hideRouletteHud() end
    M._pendingSpawn = nil
    M._rouletteDone = nil
    M._rouletteSpawnDeadline = nil
    M._mysteryAt = nil
    M._mysteryEffect = nil
    M._mysteryToken = nil
    M._mysteryBag = nil
    M._mysteryBagSeed = nil
    M._mysteryPenalty = {}
    M._repairStartChances = 0
    M._repairChancesSeed = nil
    M._fieldRepairAt = nil
    M._fieldRepairVel = nil
    if M._resetMechState then M._resetMechState() end
    -- Always tear the mystery wheel down: the sound may still be looping and
    -- the HUD overlay may still be visible after a stop/DNF.
    if M._stopMysterySound then M._stopMysterySound() end
    if M._clearGhost then M._clearGhost() end
    if M._trackReset then M._trackReset() end
    if M._emitMapVote then M._emitMapVote(false) end
    if M.hideAbilities then M.hideAbilities() end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMystery", { show = false })
        end
    end)
    pcall(function()
        if core_groundMarkers and core_groundMarkers.setPath then
            core_groundMarkers.setPath(nil)
        end
    end)
end

-- Local finish hides markers/ring panel without throwing away the race state:
-- a server ke_finish_rejected can then clear localFinished and let the player
-- cross the finish again with route/checkpoints/timers still intact.
M._finishLocalView = function()
    if M._markerClear then M._markerClear() end
    if M._emitRingHud then M._emitRingHud({ show = false }) end
    M._ringActive = false
    pcall(function()
        if core_groundMarkers and core_groundMarkers.setPath then
            core_groundMarkers.setPath(nil)
        end
    end)
end

M._configDisplayName = function(model, cfgKey)
    local key = tostring(cfgKey or "")
    if key == "" then return "" end
    if key == "__random__" then return L("случайный", "random") end
    local ok, modelData = pcall(function()
        return core_vehicles and core_vehicles.getModel and core_vehicles.getModel(model)
    end)
    if ok and modelData and modelData.configs then
        local cfgData = modelData.configs[key]
        if type(cfgData) == "table" and type(cfgData.Name) == "string" and cfgData.Name ~= "" then
            return cfgData.Name
        end
    end
    return key
end

local function isBadConfigName(name)
    local low = tostring(name or ""):lower()
    for _, kw in ipairs(M._const.BAD_CFG_KEYWORDS) do
        if low:find(kw, 1, true) then
            return true
        end
    end
    return false
end

pickDeterministicConfig = function(model, requestedCfg, seed, bomzhFilter)
    if requestedCfg and requestedCfg ~= "" and requestedCfg ~= "__random__" then
        return requestedCfg
    end
    local ok, modelData = pcall(function()
        return core_vehicles and core_vehicles.getModel and core_vehicles.getModel(model)
    end)
    if ok and modelData and modelData.configs then
        local allKeys = {}
        local cleanKeys = {}
        local lowPowerKeys = {}
        for k, cfgData in pairs(modelData.configs) do
            if type(k) == "string" and k ~= "" then
                allKeys[#allKeys + 1] = k
                local cfgName = (type(cfgData) == "table" and cfgData.Name) or ""
                local cfgType = (type(cfgData) == "table" and cfgData["Config Type"]) or ""
                local pwr = (type(cfgData) == "table" and tonumber(cfgData.Power)) or nil
                local badByText = isBadConfigName(k) or isBadConfigName(cfgName) or isBadConfigName(cfgType)
                if not badByText then
                    cleanKeys[#cleanKeys + 1] = k
                    if not pwr or pwr <= 220 then
                        lowPowerKeys[#lowPowerKeys + 1] = k
                    end
                end
            end
        end
        local pool = allKeys
        if bomzhFilter then
            if #lowPowerKeys > 0 then
                pool = lowPowerKeys
            elseif #cleanKeys > 0 then
                pool = cleanKeys
            end
        end
        if #pool > 0 then
            table.sort(pool)
            local idx = ((tonumber(seed) or 1) % #pool) + 1
            return pool[idx]
        end
    end
    return nil
end

M._spawnOrReplaceCar = function(model, cfg, paint)
    if not core_vehicles then return end
    local veh = be and be:getPlayerVehicle(0)
    local opts = {}
    if cfg and cfg ~= "" then
        opts.config = cfg
    end

    -- Random paint color per player, unless a fixed colour was supplied
    -- (e.g. the colour the roulette finally landed on for this player).
    local r, g, b
    if paint and paint.x and paint.y and paint.z then
        r, g, b = paint.x, paint.y, paint.z
    else
        math.randomseed(os.time() + math.floor((os.clock() or 0) * 1000))
        r = math.random(5, 95) / 100
        g = math.random(5, 95) / 100
        b = math.random(5, 95) / 100
    end
    pcall(function()
        if createVehiclePaint then
            local met = math.random(0, 70) / 100
            local rgh = math.random(10, 60) / 100
            opts.paint = createVehiclePaint({ x = r, y = g, z = b, w = 1 }, { met, rgh, 0.6, 0.15 })
        end
    end)

    if veh then
        pcall(core_vehicles.replaceVehicle, model, opts)
    else
        pcall(core_vehicles.spawnNewVehicle, model, opts)
    end
    -- The new car has its own gearbox; re-query it on the next frame.
    M._gearboxType = ""
    M._gearboxQueryAt = 0
end

local function getOriginPos()
    local veh = be and be:getPlayerVehicle(0)
    if veh then
        local p = veh:getPosition()
        if p then
            M._originSource = "vehicle"
            return p
        end
    end
    -- On foot / free camera there is no player vehicle; use the camera so a
    -- random finish/start can still be picked around the player's view.
    local ok, tr = pcall(function()
        return getCameraTransform and getCameraTransform()
    end)
    if ok and tr then
        local p = tr.pos or tr.position
        if p and p.x then
            M._originSource = "camera"
            return vec3(p.x, p.y, p.z)
        end
    end
    local okCam, camPos = pcall(function()
        local cam = core_camera
        if not cam and extensions then cam = extensions.core_camera end
        return cam and cam.getPosition and cam.getPosition() or nil
    end)
    if okCam and camPos and camPos.x then
        M._originSource = "camera"
        return vec3(camPos.x, camPos.y, camPos.z)
    end
    -- Loading screen / no camera: still answer with a valid road node instead
    -- of NONE so the server does not fall back to a stale finish point.
    local mapData = map and map.getMap and map.getMap() or nil
    if mapData and mapData.nodes then
        local cg = M._blockedGraph and M._blockedGraph() or nil
        local fallback = nil
        for id, node in pairs(mapData.nodes) do
            if node.pos and M._nodeAllowed(cg, id, node) then
                fallback = vec3(node.pos.x, node.pos.y, node.pos.z)
                break
            end
        end
        if fallback then
            M._originSource = "map"
            return fallback
        end
    end
    M._originSource = "none"
    return vec3(0, 0, 0)
end

local function collectPoiCandidates(origin, minDist, maxDist, strictOnly, requireRoad)
    local candidates = {}
    local fallback = {}
    local roadGrid, roadCell
    if requireRoad then
        roadGrid, roadCell = M._buildRoadGrid(64)
    end
    pcall(function()
        if scenetree and scenetree.findClassObjects then
            local names = scenetree.findClassObjects("SpawnSphere")
            if names then
                for _, objName in ipairs(names) do
                    local obj = scenetree.findObject(objName)
                    if obj and obj.getPosition then
                        local pos = obj:getPosition()
                        if pos and (not requireRoad or M._nearRoad(roadGrid, roadCell, pos, 100, 15)) then
                            local d = pos:distance(origin)
                            local label = obj.uiName or obj.internalName or obj.name or objName
                            if type(label) ~= "string" or label == "" then label = objName end
                            local item = { pos = pos, dist = d, label = label }
                            fallback[#fallback + 1] = item
                            if d >= minDist and d <= maxDist then
                                candidates[#candidates + 1] = item
                            end
                        end
                    end
                end
            end
        end
    end)
    if #candidates > 0 then return candidates end
    if strictOnly then return {} end
    local farFallback = {}
    for _, item in ipairs(fallback) do
        if item.dist >= 250 then farFallback[#farFallback + 1] = item end
    end
    if #farFallback > 0 then return farFallback end
    return fallback
end

local function collectRoadCandidates(origin, minDist, maxDist, strictOnly, preferDirt, preferAsphalt, strictSurface, ignoreComponents)
    local candidates = {}
    local relaxed = {}
    local anyRoad = {}
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        local cg = M._blockedGraph and M._blockedGraph() or nil
        local nodeCg = cg
        if ignoreComponents and cg then nodeCg = M._noComponentCg(cg) end
        local rg = M._roadGraph and M._roadGraph(mapData) or nil
        if not rg then return end
        local minDriv = preferDirt and 0.05 or 0.35
        for nodeId, node in pairs(mapData.nodes) do
            if node.pos and rg.adj[nodeId] and M._nodeAllowed(nodeCg, nodeId, node) then
                local hasDrivable = false
                local hasDirt = false
                local hasAsphalt = false
                local rawDirt = false
                local rawAsphalt = false
                local maxDriv = 0
                local pureDirt = true
                local pureAsphalt = true
                local hasOpen = false
                local neighborPos = nil
                for _, edge in ipairs(rg.adj[nodeId]) do
                    local linkId, link = edge.id, edge.link
                    local driv = (link and link.drivability) or 0
                    if driv >= 0.05 and M._isOpenRoadLink(link, nodeId, linkId, cg) then
                        hasOpen = true
                        if driv <= 0.75 then pureAsphalt = false else pureDirt = false end
                    end
                    if driv >= minDriv and M._isOpenRoadLink(link, nodeId, linkId, cg) then
                        hasDrivable = true
                        if driv > maxDriv then maxDriv = driv end
                        -- Actual surface is kept separately for rally replies
                        -- (fallback roads may not be filtered by choice), while
                        -- dirt/asphalt below stay preference-filtered so normal
                        -- picker labels do not change.
                        if driv <= 0.75 then rawDirt = true else rawAsphalt = true end
                        local isDirt = preferDirt and driv <= 0.75
                        local isAsphalt = preferAsphalt and driv > 0.75
                        if isDirt then hasDirt = true end
                        if isAsphalt then hasAsphalt = true end
                        local nb = mapData.nodes[linkId]
                        if nb and nb.pos and (not neighborPos or isDirt or isAsphalt) then
                            neighborPos = vec3(nb.pos.x, nb.pos.y, nb.pos.z)
                        end
                    end
                end
                local pureDirtOk = hasOpen and pureDirt
                local pureAsphaltOk = hasOpen and pureAsphalt
                local usable = hasDrivable
                if strictSurface and (preferDirt or preferAsphalt) then
                    if preferDirt then usable = pureDirtOk
                    elseif preferAsphalt then usable = pureAsphaltOk end
                elseif preferDirt then
                    usable = hasDirt
                elseif preferAsphalt then
                    usable = hasAsphalt
                end
                if usable then
                    local pos = vec3(node.pos.x, node.pos.y, node.pos.z)
                    local d = pos:distance(origin)
                    local item = { id = nodeId, pos = pos, dist = d, neighbor = neighborPos,
                        maxDriv = maxDriv, dirt = hasDirt, asphalt = hasAsphalt,
                        rawDirt = rawDirt, rawAsphalt = rawAsphalt,
                        pureDirt = pureDirtOk, pureAsphalt = pureAsphaltOk }
                    anyRoad[#anyRoad + 1] = item
                    if d >= minDist and d <= maxDist then
                        candidates[#candidates + 1] = item
                    elseif d >= 250 then
                        relaxed[#relaxed + 1] = item
                    end
                end
            end
        end
    end)
    if #candidates > 0 then return candidates end
    if strictOnly then return {} end
    if #relaxed > 0 then return relaxed end
    return anyRoad
end

-- Rally surface selection: only pure dirt/asphalt nodes (all open drivable
-- edges on one surface) are accepted. Prefer the requested surface in the
-- distance window, then the opposite pure surface (caller reports the actual
-- surface mismatch), then relaxed pure roads. Mixed junctions are never
-- presented as gravel/asphalt; if the map has no pure road the picker answers
-- NONE so the server can retry.
M._collectRallyRoadCandidates = function(origin, minDist, maxDist, wantDirt, wantAsphalt)
    local roads = collectRoadCandidates(origin, minDist, maxDist, true, wantDirt, wantAsphalt, true, true)
    if #roads > 0 then return roads, "window" end
    local otherDirt, otherAsphalt = false, false
    if wantDirt then otherDirt, otherAsphalt = false, true
    elseif wantAsphalt then otherDirt, otherAsphalt = true, false end
    if wantDirt or wantAsphalt then
        roads = collectRoadCandidates(origin, minDist, maxDist, true, otherDirt, otherAsphalt, true, true)
        if #roads > 0 then return roads, "window-other" end
    end
    roads = collectRoadCandidates(origin, minDist, maxDist, false, wantDirt, wantAsphalt, true, true)
    if #roads > 0 then return roads, "relaxed" end
    if wantDirt or wantAsphalt then
        roads = collectRoadCandidates(origin, minDist, maxDist, false, otherDirt, otherAsphalt, true, true)
        if #roads > 0 then return roads, "relaxed-other" end
    end
    return {}, "none"
end

-- Shared random-finish/start picker helpers. They live on M so the client file
-- does not spend top-level locals (LuaJIT limit is 200).
M._pickState = { seq = 0, reqSeq = nil, diagAt = 0, diagKey = "" }

-- Extracts the optional request token `seq=N` from a picker payload and keeps
-- it on M._pickState for the reply echo. Accepts `seq=N` as the whole payload
-- (drag/duel), a trailing `|seq=N` field, or a trailing `;seq=N` token in the
-- avoid tail. The cleaned payload is returned unchanged otherwise so legacy
-- servers and pickers see the exact old fields.
M._pickParseSeq = function(rawData)
    local st = M._pickState
    st.seq = (st.seq or 0) + 1
    st.reqSeq = nil
    if type(rawData) ~= "string" then rawData = "" end
    local text = rawData
    local seq = nil
    while true do
        local head, num = text:match("^(.-)[|;]seq=(%d+)%s*$")
        if not head then break end
        text = head
        if not seq then seq = tonumber(num) end
    end
    local tail = text:match("^%s*seq=(%d+)%s*$")
    if tail then
        if not seq then seq = tonumber(tail) end
        text = ""
    end
    st.reqSeq = seq
    return text, seq
end

-- One short line per pick (a pick happens on request, not every tick). Identical
-- reasons within 3 seconds are collapsed so a retry cannot spam the log.
function M._pickDiag(kind, reason, count, detail)
    local st = M._pickState
    local now = os.clock()
    local key = tostring(kind) .. "|" .. tostring(reason)
    if st.diagKey == key and now - (st.diagAt or 0) < 3 then return end
    st.diagKey, st.diagAt = key, now
    local msg = string.format("[KunetskaEvents] pick %s: %s (candidates=%d%s)",
        tostring(kind), tostring(reason), tonumber(count) or 0,
        detail and ("; " .. tostring(detail)) or "")
    print(msg)
    if log then pcall(log, "I", msg) end
end

-- Drop points that sit right next to the player when a farther alternative
-- exists, then prefer points in front of the car instead of behind it. Both
-- filters degrade gracefully: if nothing survives, the wider list is kept.
function M._pickRefine(items, origin, minAccept, skipHeading)
    local usable = {}
    for _, item in ipairs(items or {}) do
        if item and item.pos then usable[#usable + 1] = item end
    end
    if #usable == 0 then return usable end
    local floorDist = minAccept or 150
    local far = {}
    for _, item in ipairs(usable) do
        local d = item.dist or item.pos:distance(origin)
        if d >= floorDist then far[#far + 1] = item end
    end
    if #far > 0 then usable = far end
    local veh = be and be:getPlayerVehicle(0)
    local fwd = nil
    if veh and not skipHeading then
        local ok, dir = pcall(function() return veh:getDirectionVector() end)
        if ok and dir and dir.x then
            fwd = vec3(dir.x, dir.y, 0)
            if fwd:length() < 0.01 then fwd = nil else fwd:normalize() end
        end
    end
    if fwd then
        local ahead = {}
        for _, item in ipairs(usable) do
            local d = item.pos - origin
            d.z = 0
            local keep = false
            if d:length() < 0.1 then
                keep = true
            else
                d:normalize()
                keep = d:dot(fwd) > -0.2
            end
            if keep then ahead[#ahead + 1] = item end
        end
        if #ahead > 0 then usable = ahead end
    end
    return usable
end

-- Avoid points sent by the server (library finish/start spots already raced):
-- payload field `avoid=x1:y1;x2:y2;...`, horizontal coordinates only.
function M._pickParseAvoid(raw)
    local list = {}
    if type(raw) ~= "string" or raw == "" then return list end
    raw = raw:match("^%s*avoid=(.*)$") or raw
    for token in raw:gmatch("[^;]+") do
        local sx, sy = token:match("^%s*([%-%+]?[%d%.]+)%s*:%s*([%-%+]?[%d%.]+)%s*$")
        local x, y = tonumber(sx), tonumber(sy)
        if x and y and x == x and y == y then
            list[#list + 1] = { x = x, y = y }
        end
    end
    return list
end

-- Nearest horizontal distance from a picker candidate to any avoid point.
function M._pickAvoidDist(item, avoid)
    local pos = item and item.pos
    if not pos then return math.huge end
    local best = math.huge
    for i = 1, #avoid do
        local dx = (pos.x or 0) - avoid[i].x
        local dy = (pos.y or 0) - avoid[i].y
        local d = math.sqrt(dx * dx + dy * dy)
        if d < best then best = d end
    end
    return best
end

-- Drop candidates close to avoid points. The filter degrades gracefully:
-- first a smaller radius, then only the farthest candidates, so a non-empty
-- pool always survives and the picker still answers.
function M._pickAvoidFilter(items, avoid, radius)
    if type(items) ~= "table" or #items == 0 then return items or {} end
    if type(avoid) ~= "table" or #avoid == 0 then return items end
    radius = tonumber(radius) or 180
    if radius <= 0 then radius = 180 end
    local annotated, maxDist = {}, -1
    for i = 1, #items do
        local item = items[i]
        if item and item.pos then
            local d = M._pickAvoidDist(item, avoid)
            annotated[#annotated + 1] = { item = item, d = d }
            if d > maxDist then maxDist = d end
        end
    end
    if #annotated == 0 then return items end
    local function above(minDist)
        local out = {}
        for i = 1, #annotated do
            if annotated[i].d >= minDist then out[#out + 1] = annotated[i].item end
        end
        return out
    end
    local out = above(radius)
    if #out > 0 then return out end
    out = above(radius * 0.5)
    if #out > 0 then return out end
    out = above(radius * 0.25)
    if #out > 0 then return out end
    local margin = maxDist - math.max(5, radius * 0.05)
    out = above(margin)
    if #out == 0 then out = above(maxDist - 1e-6) end
    if #out == 0 then return items end
    return out
end

-- Local straightness of a road node: turn at the node plus how far the road
-- continues straight in both directions (up to 90 m each). A dead end or a
-- junction is marked so a finish/start never lands in a yard or on a fork.
M._roadStraightMetrics = function(nodeId, mapData, cg)
    local nodes = mapData and mapData.nodes
    local node = nodes and nodes[nodeId]
    if not node or not node.pos then return nil end
    local rg = M._roadGraph and M._roadGraph(mapData) or nil
    if not rg then return nil end
    local function posOf(id)
        local n = nodes[id]
        if n and n.pos then return n.pos.x, n.pos.y, n.pos.z end
        return nil
    end
    local x0, y0 = posOf(nodeId)
    if not x0 then return nil end
    local neighbors = {}
    local maxDriv = 0
    for _, edge in ipairs(rg.adj[nodeId] or {}) do
        local nbId, link = edge.id, edge.link
        local driv = tonumber(link and link.drivability) or 0
        if driv >= 0.05 and M._isOpenRoadLink(link, nodeId, nbId, cg) then
            local nb = nodes[nbId]
            if nb and nb.pos and M._nodeAllowed(cg, nbId, nb) then
                local dx, dy = nb.pos.x - x0, nb.pos.y - y0
                local l = math.sqrt(dx * dx + dy * dy)
                if l > 0.5 then
                    neighbors[#neighbors + 1] = { id = nbId, dx = dx / l, dy = dy / l, len = l }
                    if driv > maxDriv then maxDriv = driv end
                end
            end
        end
    end
    if #neighbors < 2 then
        return { degree = #neighbors, turn = 180, before = 0, after = 0,
            total = 0, minSide = 0, maxDriv = maxDriv }
    end
    local cosLimit = math.cos(math.rad(12))
    local function walk(first, ux, uy)
        local total = first.len
        local prevId, curId = nodeId, first.id
        local steps = 0
        while total < 90 and steps < 14 do
            steps = steps + 1
            local curNode = nodes[curId]
            if not curNode or not curNode.pos then break end
            local cx, cy = posOf(curId)
            local deg, bestNext, bestDot = 0, nil, nil
            for _, edge in ipairs(rg.adj[curId] or {}) do
                local nbId, link = edge.id, edge.link
                local driv = tonumber(link and link.drivability) or 0
                if driv >= 0.05 and M._isOpenRoadLink(link, curId, nbId, cg) then
                    local nb = nodes[nbId]
                    if nb and nb.pos and M._nodeAllowed(cg, nbId, nb) then
                        deg = deg + 1
                        if nbId ~= prevId then
                            local vx, vy = nb.pos.x - cx, nb.pos.y - cy
                            local vl = math.sqrt(vx * vx + vy * vy)
                            if vl > 0.5 then
                                local dot = (vx * ux + vy * uy) / vl
                                if not bestDot or dot > bestDot then
                                    bestDot, bestNext = dot, { id = nbId, len = vl }
                                end
                            end
                        end
                    end
                end
            end
            if not bestNext or deg > 2 or bestDot < cosLimit then break end
            total = total + bestNext.len
            prevId, curId = curId, bestNext.id
        end
        return total
    end
    local best = nil
    for i = 1, #neighbors do
        for j = i + 1, #neighbors do
            local a, b = neighbors[i], neighbors[j]
            local dot = math.max(-1, math.min(1, a.dx * b.dx + a.dy * b.dy))
            local turn = math.deg(math.acos(-dot))
            local sideA = walk(a, a.dx, a.dy)
            local sideB = walk(b, b.dx, b.dy)
            local cand = { degree = #neighbors, turn = turn, before = sideA, after = sideB,
                total = sideA + sideB, minSide = math.min(sideA, sideB), maxDriv = maxDriv }
            if not best or (cand.turn * 10 - cand.total) < (best.turn * 10 - best.total) then
                best = cand
            end
        end
    end
    return best
end

-- Lower is better. Straight main-road sections with long straight runs on both
-- sides win; dead ends, junctions and short driveway links lose. A finish
-- approach must stay straight for ~80 m, so shorter runs are penalised hard.
M._finishRoadScore = function(item, mapData, cg)
    if not item or item.id == nil then return nil end
    local m = M._roadStraightMetrics(item.id, mapData, cg)
    if not m then return nil end
    local score = 0
    if m.turn > 8 then score = score + (m.turn - 8) * 12 end
    if m.minSide < 80 then score = score + (80 - m.minSide) * 10 end
    if m.total < 90 then score = score + (90 - m.total) * 1.5 end
    if m.degree == 1 then score = score + 450
    elseif m.degree > 2 then score = score + 250 + (m.degree - 2) * 80 end
    local driv = tonumber(item.maxDriv or m.maxDriv) or 0
    if driv >= 0.75 and not item.dirt then score = score - 12 end
    return score
end

-- Shared finish/start pool ranking: keep the distance/heading pre-filter and
-- prefer the straight cluster, falling back to the whole pool when the map
-- exposes no usable geometry (sparse or synthetic graphs).
M._pickStraightRoad = function(items, origin, skipHeading, mapData, cg)
    local pool = M._pickRefine(items, origin, 150, skipHeading)
    if #pool <= 1 then return pool end
    mapData = mapData or (map and map.getMap and map.getMap() or nil)
    cg = cg or (M._blockedGraph and M._blockedGraph() or nil)
    local scored, known = {}, false
    for i = 1, #pool do
        local item = pool[i]
        local score = M._finishRoadScore(item, mapData, cg)
        if score ~= nil then known = true end
        scored[#scored + 1] = { item = item, score = score }
    end
    if not known then return pool end
    for i = 1, #scored do
        if scored[i].score == nil then scored[i].score = 1e6 end
    end
    table.sort(scored, function(a, b)
        if math.abs(a.score - b.score) > 1e-6 then return a.score < b.score end
        local ad, bd = a.item.dist or 0, b.item.dist or 0
        if ad ~= bd then return ad < bd end
        return tostring(a.item.id or "") < tostring(b.item.id or "")
    end)
    local best = scored[1].score
    local out = {}
    for i = 1, #scored do
        if scored[i].score <= best + 25 then out[#out + 1] = scored[i].item end
    end
    if #out == 0 then return pool end
    return out
end

-- Rally finish candidate order: straight-cluster candidates first (shuffled
-- so retries diversify), then the rest by _finishRoadScore. Unlike
-- _pickStraightRoad this never drops the rest of the pool: the finish picker
-- validates each candidate before replying and moves to the next invalid one.
M._rallyFinishPool = function(items, origin, avoid, mapData, cg)
    local filtered = M._pickAvoidFilter(items, avoid, 180)
    -- Rally finish retries keep the same origin/heading; do not drop valid
    -- finishes just because they are behind the car after the previous race.
    filtered = M._pickRefine(filtered, origin, 150, true)
    local scored, known = {}, false
    for _, item in ipairs(filtered) do
        if item and item.pos then
            local score = M._finishRoadScore(item, mapData, cg)
            if score ~= nil then known = true end
            scored[#scored + 1] = { item = item, score = score }
        end
    end
    if #scored == 0 then return {} end
    if not known then
        for i = #scored, 2, -1 do
            local j = math.random(1, i)
            scored[i], scored[j] = scored[j], scored[i]
        end
        local plain = {}
        for i = 1, #scored do plain[i] = scored[i].item end
        return plain
    end
    for _, entry in ipairs(scored) do
        if entry.score == nil then entry.score = 1e9 end
    end
    table.sort(scored, function(a, b)
        if math.abs(a.score - b.score) > 1e-6 then return a.score < b.score end
        local ad, bd = a.item.dist or 0, b.item.dist or 0
        if ad ~= bd then return ad < bd end
        return tostring(a.item.id or "") < tostring(b.item.id or "")
    end)
    local best = scored[1].score
    local head, rest = {}, {}
    for _, entry in ipairs(scored) do
        if entry.score <= best + 25 then head[#head + 1] = entry.item
        else rest[#rest + 1] = entry.item end
    end
    for i = #head, 2, -1 do
        local j = math.random(1, i)
        head[i], head[j] = head[j], head[i]
    end
    local pool = {}
    for _, item in ipairs(head) do pool[#pool + 1] = item end
    for _, item in ipairs(rest) do pool[#pool + 1] = item end
    return pool
end

-- Rally start candidate pool: never collapse to the best+25 straight cluster.
-- Score-sort for useful preference, keep a broad top slice and shuffle it so
-- the 12 validation attempts really test different road spots.
M._rallyStartPool = function(items, origin, mapData, cg)
    local seen, scored = {}, {}
    for _, item in ipairs(items or {}) do
        if item and item.pos then
            local key = item.id ~= nil and tostring(item.id)
                or string.format("%.2f|%.2f", item.pos.x or 0, item.pos.y or 0)
            if not seen[key] then
                seen[key] = true
                scored[#scored + 1] = {
                    item = item,
                    score = M._finishRoadScore(item, mapData, cg) or 1e9,
                }
            end
        end
    end
    table.sort(scored, function(a, b)
        if math.abs(a.score - b.score) > 1e-6 then return a.score < b.score end
        local ad, bd = a.item.dist or 0, b.item.dist or 0
        if ad ~= bd then return ad < bd end
        return tostring(a.item.id or "") < tostring(b.item.id or "")
    end)
    local pool = {}
    local limit = math.min(#scored, 128)
    for i = 1, limit do pool[i] = scored[i].item end
    for i = #pool, 2, -1 do
        local j = math.random(1, i)
        pool[i], pool[j] = pool[j], pool[i]
    end
    return pool
end

-- Last-resort road search: nearest map nodes, ignoring the distance window and
-- drivability. Maps with sparse or broken road metadata still get an answer.
-- Nodes with links win; if none have links, any node is used.
function M._pickNearestRoad(origin, limit)
    local keep = limit or 16
    local linked, anyNode = {}, {}
    local function remember(list, item)
        if #list < keep then
            list[#list + 1] = item
            return
        end
        local worst, wi = -1, 0
        for i = 1, #list do
            if list[i].dist > worst then worst, wi = list[i].dist, i end
        end
        if item.dist < worst then list[wi] = item end
    end
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        local cg = M._blockedGraph and M._blockedGraph() or nil
        local rg = M._roadGraph and M._roadGraph(mapData) or nil
        if not rg then return end
        for nodeId, node in pairs(mapData.nodes) do
            if node.pos and M._nodeAllowed(cg, nodeId, node) then
                local pos = vec3(node.pos.x, node.pos.y, node.pos.z)
                local item = { pos = pos, dist = pos:distance(origin), fallback = true }
                remember(anyNode, item)
                if rg.adj[nodeId] then
                    for _, edge in ipairs(rg.adj[nodeId]) do
                        if M._isOpenRoadLink(edge.link, nodeId, edge.id, cg) then
                            remember(linked, item)
                            break
                        end
                    end
                end
            end
        end
    end)
    local pool = anyNode
    if #linked > 0 then pool = linked end
    table.sort(pool, function(a, b) return a.dist < b.dist end)
    return pool
end

-- Finish/start POIs must be reachable by car. SpawnSphere objects can sit high
-- above the map (plane spawns, camera points), so a POI is only accepted when
-- a drivable road node is close horizontally and at a sane height.
function M._buildRoadGrid(cellSize)
    local grid, cs = {}, cellSize or 64
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        local cg = M._blockedGraph and M._blockedGraph() or nil
        local rg = M._roadGraph and M._roadGraph(mapData) or nil
        for nodeId, node in pairs(mapData.nodes) do
            if node.pos and M._nodeAllowed(cg, nodeId, node)
                and countDrivableLinks(nodeId, cg, rg) > 0 then
                local key = string.format("%d|%d",
                    math.floor(node.pos.x / cs), math.floor(node.pos.y / cs))
                local list = grid[key]
                if not list then list = {}; grid[key] = list end
                list[#list + 1] = vec3(node.pos.x, node.pos.y, node.pos.z)
            end
        end
    end)
    return grid, cs
end

function M._nearRoad(grid, cs, pos, maxDist, maxDz)
    if not grid or not next(grid) then return true end
    local radius = maxDist or 100
    local dz = maxDz or 15
    local cx, cy = math.floor(pos.x / cs), math.floor(pos.y / cs)
    local cellR = math.ceil(radius / cs)
    for gx = cx - cellR, cx + cellR do
        for gy = cy - cellR, cy + cellR do
            local list = grid[string.format("%d|%d", gx, gy)]
            if list then
                for _, np in ipairs(list) do
                    if math.abs(np.z - pos.z) <= dz then
                        local dx, dy = np.x - pos.x, np.y - pos.y
                        if dx * dx + dy * dy <= radius * radius then return true end
                    end
                end
            end
        end
    end
    return false
end

-- Segment spatial hash for grid slot checks: a slot must lie on a road edge
-- (not merely near a graph node, because road nodes can be 50 m apart).
M._buildRoadSegGrid = function(cellSize)
    local grid, cs = {}, cellSize or 64
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        local cg = M._blockedGraph and M._blockedGraph() or nil
        local rg = M._roadGraph and M._roadGraph(mapData) or nil
        if not rg then return end
        local nodes = mapData.nodes
        for id, node in pairs(nodes) do
            if node and node.pos and rg.adj[id] and M._nodeAllowed(cg, id, node) then
                for _, edge in ipairs(rg.adj[id]) do
                    local linkId, link = edge.id, edge.link
                    if tostring(id) < tostring(linkId)
                        and (tonumber(link and link.drivability) or 0) >= 0.05
                        and M._isOpenRoadLink(link, id, linkId, cg) then
                        local nb = nodes[linkId]
                        if nb and nb.pos then
                            local seg = { ax = node.pos.x, ay = node.pos.y, az = node.pos.z,
                                bx = nb.pos.x, by = nb.pos.y, bz = nb.pos.z }
                            local gx0 = math.floor(math.min(seg.ax, seg.bx) / cs)
                            local gx1 = math.floor(math.max(seg.ax, seg.bx) / cs)
                            local gy0 = math.floor(math.min(seg.ay, seg.by) / cs)
                            local gy1 = math.floor(math.max(seg.ay, seg.by) / cs)
                            for gx = gx0, gx1 do
                                for gy = gy0, gy1 do
                                    local key = string.format("%d|%d", gx, gy)
                                    local list = grid[key]
                                    if not list then list = {}; grid[key] = list end
                                    list[#list + 1] = seg
                                end
                            end
                        end
                    end
                end
            end
        end
    end)
    return grid, cs
end

M._roadProbe = function(grid, cs, pos, maxDist, maxDz)
    if not grid or not next(grid) or not pos then return nil end
    local radius = maxDist or 12
    local dzLimit = maxDz or 6
    local cx, cy = math.floor(pos.x / cs), math.floor(pos.y / cs)
    local cellR = math.ceil(radius / cs)
    local best, bestD = nil, math.huge
    local seen = {}
    for gx = cx - cellR, cx + cellR do
        for gy = cy - cellR, cy + cellR do
            local list = grid[string.format("%d|%d", gx, gy)]
            if list then
                for _, seg in ipairs(list) do
                    if not seen[seg] then
                        seen[seg] = true
                        local vx, vy = seg.bx - seg.ax, seg.by - seg.ay
                        local l2 = vx * vx + vy * vy
                        local t = 0
                        if l2 > 1e-6 then
                            t = ((pos.x - seg.ax) * vx + (pos.y - seg.ay) * vy) / l2
                            if t < 0 then t = 0 elseif t > 1 then t = 1 end
                        end
                        local qx = seg.ax + vx * t
                        local qy = seg.ay + vy * t
                        local qz = seg.az + (seg.bz - seg.az) * t
                        local d = math.sqrt((pos.x - qx) ^ 2 + (pos.y - qy) ^ 2)
                        if d <= radius and math.abs(qz - pos.z) <= dzLimit and d < bestD then
                            bestD = d
                            best = { x = qx, y = qy, z = qz, dist = d }
                        end
                    end
                end
            end
        end
    end
    return best
end

-- Closest drivable road node to `pos`, or nil when the map exposes no roads.
function M._nearestRoad(grid, cs, pos, maxDist)
    if not grid or not next(grid) or not pos then return nil end
    local radius = maxDist or 100
    local cx, cy = math.floor(pos.x / cs), math.floor(pos.y / cs)
    local cellR = math.ceil(radius / cs)
    local best, bestD = nil, math.huge
    for gx = cx - cellR, cx + cellR do
        for gy = cy - cellR, cy + cellR do
            local list = grid[string.format("%d|%d", gx, gy)]
            if list then
                for _, np in ipairs(list) do
                    local dx, dy, dz = np.x - pos.x, np.y - pos.y, np.z - pos.z
                    local d2 = dx * dx + dy * dy + dz * dz
                    if d2 < bestD then best, bestD = np, d2 end
                end
            end
        end
    end
    return best
end

-- Race points must be drivable. The finish trigger is a plain 3D distance
-- check, so a point 100 m in the air can never be reached: that is what a
-- finish saved on another map (or a SpawnSphere floating above the terrain)
-- turns into after a map change. Such a point is moved onto the nearest road
-- node instead of leaving the race unfinishable.
-- A point that already has a road node at its own height within maxDist is
-- valid: on multi-level maps another road may be closer in 3D but lies below
-- or above, and snapping to it moves checkpoints/finish onto the wrong road.
function M._snapToRoad(grid, cs, pos, maxDist, maxDz)
    if not pos then return pos, false end
    if not grid or not next(grid) then return pos, false end
    local radius = maxDist or 100
    local dzLimit = maxDz or 15
    local cx, cy = math.floor(pos.x / cs), math.floor(pos.y / cs)
    local cellR = math.ceil(radius / cs)
    local best, bestD = nil, math.huge
    local sameLevel = false
    for gx = cx - cellR, cx + cellR do
        for gy = cy - cellR, cy + cellR do
            local list = grid[string.format("%d|%d", gx, gy)]
            if list then
                for _, np in ipairs(list) do
                    local dx, dy, dz = np.x - pos.x, np.y - pos.y, np.z - pos.z
                    local horiz2 = dx * dx + dy * dy
                    if horiz2 <= radius * radius then
                        if math.abs(dz) <= dzLimit then
                            sameLevel = true
                        else
                            local d2 = horiz2 + dz * dz
                            if d2 < bestD then best, bestD = np, d2 end
                        end
                    end
                end
            end
        end
    end
    if sameLevel or not best then return pos, false end
    return vec3(best.x, best.y, best.z), true
end

local function onPickRandomFinish(rawData)
    -- Every picker request must produce exactly one reply. The server waits 10
    -- seconds and then falls back to the current finish, so silence makes the
    -- whole lobby sit still. One invocation == one answer.
    rawData = M._pickParseSeq(rawData)
    local answered = false
    local function reply(base, why, count, detail)
        if answered then return end
        answered = true
        local reqSeq = M._pickState.reqSeq
        local suffix = reqSeq and ("|seq=" .. tostring(reqSeq)) or ""
        local payload = base .. suffix
        local sent = pcall(function()
            if TriggerServerEvent then TriggerServerEvent("ke_send_pos", payload) end
        end)
        M._pickDiag("finish", why, count or 0,
            (detail and (detail .. "; ") or "")
            .. "seq=" .. tostring(M._pickState.seq)
            .. (reqSeq and (", req=" .. tostring(reqSeq)) or "")
            .. ", reply=" .. (base == "NONE" and "NONE" or "coords")
            .. (sent and "" or " send-error"))
    end

    local ok, err = pcall(function()
        -- On foot we can still use the camera as the origin; only report NONE if
        -- there is no usable position at all.
        local origin = getOriginPos()
        local src = M._originSource or "unknown"
        if not origin or src == "none" then
            reply("NONE", "no origin", 0, "origin=" .. src)
            M._showMsg(L("Не удалось определить позицию для случайного финиша.", "Could not determine a position for the random finish."), 4)
            return
        end
        local mode, minDist, maxDist = "auto", 700, 3200
        local avoidRaw = nil
        if type(rawData) == "string" and rawData ~= "" then
            local m, mn, mx = rawData:match("([^|]+)|([^|]+)|([^|]+)")
            if m then mode = m end
            if tonumber(mn) then minDist = tonumber(mn) end
            if tonumber(mx) then maxDist = tonumber(mx) end
            avoidRaw = rawData:match("^[^|]*|[^|]*|[^|]*|(.*)$")
        end
        local avoid = M._pickParseAvoid(avoidRaw)
        local wantAsphalt = (mode == "rally_asphalt" or mode == "asphalt")
        local wantDirt = (not wantAsphalt) and ((M._raceFormatKey == "rally")
            or mode == "dirt" or mode == "rally" or mode == "rally_gravel")
        if M._raceFormatKey == "rally" and M._rallySurface == "asphalt"
            and mode ~= "rally_gravel" and mode ~= "dirt" then
            wantAsphalt = true
            wantDirt = false
        end
        if mode == "dirt" or mode == "rally" or mode == "rally_gravel" or mode == "rally_asphalt" then
            mode = "road"
        end

        math.randomseed(os.time() + math.floor((origin.x or 0) * 13))

        -- Ask for the strict distance window first, then relax. The relaxed
        -- collectors keep their old behaviour (>=250 m ring, then anything).
        -- POIs are kept only for the explicit legacy "poi" mode: in a normal
        -- race a SpawnSphere label (house, yard, farm) must never win over a
        -- straight road section.
        local poiNote, roadNote = "window", "window"
        local pois = {}
        if mode == "poi" then
            pois = collectPoiCandidates(origin, minDist, maxDist, true, true)
            if #pois == 0 then
                pois = collectPoiCandidates(origin, minDist, maxDist, false, true)
                poiNote = "relaxed"
            end
            if #pois == 0 then poiNote = "none" end
        else
            poiNote = "off"
        end
        local surfaceWanted = wantDirt or wantAsphalt
        local rallyFinish = surfaceWanted and mode ~= "poi"
        local roads
        if rallyFinish then
            roads, roadNote = M._collectRallyRoadCandidates(origin, minDist, maxDist, wantDirt, wantAsphalt)
            if #roads == 0 then
                local detail = string.format("mode=%s, origin=%s, wanted=%s, roads=0 (%s), avoid=%d",
                    tostring(mode), src, wantDirt and "gravel" or "asphalt", tostring(roadNote), #avoid)
                M._pickDiag("rally", "no pure surface road", 0, detail)
                reply("NONE", "no pure surface road", 0, detail)
                M._showMsg(L("На карте нет чистых дорог для ралли.", "No pure rally road on the map."), 4)
                return
            end
        else
            roads = collectRoadCandidates(origin, minDist, maxDist, true, wantDirt, wantAsphalt)
            if #roads == 0 and surfaceWanted then
                roads = collectRoadCandidates(origin, minDist, maxDist, true)
                roadNote = "window-any"
            end
            if #roads == 0 then
                roads = collectRoadCandidates(origin, minDist, maxDist, false, wantDirt, wantAsphalt)
                roadNote = "relaxed"
            end
            if #roads == 0 and surfaceWanted then
                roads = collectRoadCandidates(origin, minDist, maxDist)
                roadNote = "relaxed-any"
            end
            if #roads == 0 then
                roads = M._pickNearestRoad(origin, 24)
                roadNote = "nearest"
            end
            if #roads == 0 then roadNote = "none" end
        end

        local mapData = map and map.getMap and map.getMap() or nil
        local cg = M._blockedGraph and M._blockedGraph() or nil
        local function takeFrom(list, straight)
            list = M._pickAvoidFilter(list, avoid, 180)
            local pool = straight and M._pickStraightRoad(list, origin, false, mapData, cg)
                or M._pickRefine(list, origin, 150)
            if #pool == 0 then return nil end
            return pool[math.random(1, #pool)]
        end

        local ringWanted = (M._raceFormatKey == "ring" or mode == "ring") and mode ~= "poi"
        local pick, kind = nil, nil
        local finishRejected, finishLastWhy = 0, nil
        if ringWanted then
            -- Rings are often compact infield/circuit loops near the player
            -- (closer than the usual 700 m finish window), while the only
            -- 700-3200 m candidates may be distant drag strips or highways.
            -- For a ring, search every drivable road node on the map.
            local ringRoads = collectRoadCandidates(origin, 0, 1e9, true)
            if #ringRoads == 0 then ringRoads = roads end
            local checked = M._pickAvoidFilter(ringRoads, avoid, 180)
            local found = M._ringPickFromCandidates(checked, 256)
            if not found then
                -- A ring must be a real closed loop. Never fall through to a
                -- normal road/POI: that finish would be rejected later in
                -- ke_prepare after ready-check/teleport.
                local ringDetail = string.format("mode=%s, origin=%s, ring candidates=%d, avoid=%d",
                    tostring(mode), src, #checked, #avoid)
                M._pickDiag("ring", "no simple loop", #checked, ringDetail)
                reply("NONE", "no ring loop", #checked, ringDetail)
                M._showMsg(L("На карте нет простой замкнутой петли 600–2000 м.",
                    "The map has no simple 600–2000 m closed loop."), 4)
                return
            end
            local item = found.item
            pick = {
                id = item.id,
                pos = found.route.finishPos or item.pos,
                dist = item.dist,
                neighbor = item.neighbor,
                maxDriv = item.maxDriv,
                dirt = item.dirt, asphalt = item.asphalt,
                rawDirt = item.rawDirt, rawAsphalt = item.rawAsphalt,
            }
            kind = "road"
        end
        if not pick then
            if rallyFinish then
                local pool = M._rallyFinishPool(roads, origin, avoid, mapData, cg)
                local deadline = os.clock() + 1.5
                local attempts = 0
                for i = 1, #pool do
                    if attempts >= 512 or os.clock() > deadline then break end
                    local cand = pool[i]
                    attempts = attempts + 1
                    local why = M._rallyFinishIssue(cand.pos, cand)
                    if not why then
                        pick, kind = cand, "road"
                        break
                    end
                    finishRejected = finishRejected + 1
                    finishLastWhy = why
                end
                if not pick then
                    local detail = string.format(
                        "mode=%s, origin=%s, roads=%d (%s), avoid=%d, rally finish attempts=%d, last=%s",
                        tostring(mode), src, #roads, tostring(roadNote), #avoid,
                        attempts, tostring(finishLastWhy or "no_route"))
                    M._pickDiag("rally", "no valid finish", #roads, detail)
                    reply("NONE", "no valid finish", #roads, detail)
                    M._showMsg(L("Не найден валидный финиш ралли.", "No valid rally finish found."), 4)
                    return
                end
            elseif mode == "poi" then
                pick = takeFrom(pois); kind = "poi"
                if not pick then pick = takeFrom(roads, true); kind = "road" end
            else
                pick = takeFrom(roads, true); kind = "road"
                if not pick then
                    local fallbackPoi = collectPoiCandidates(origin, minDist, maxDist, false, true)
                    if #fallbackPoi > 0 then
                        pick = takeFrom(fallbackPoi); kind = "poi"
                    end
                end
            end
        end

        local detail = string.format("mode=%s, origin=%s, pois=%d (%s), roads=%d (%s), avoid=%d",
            tostring(mode), src, #pois, poiNote, #roads, roadNote, #avoid)
        if finishRejected > 0 then
            detail = detail .. string.format(", finish rejected=%d, last=%s",
                finishRejected, tostring(finishLastWhy or ""))
        end

        if pick then
            local actualSurface = nil
            local gotDirt = pick.rawDirt or pick.dirt
            local gotAsphalt = pick.rawAsphalt or pick.asphalt
            if kind == "road" and surfaceWanted then
                if wantDirt and gotDirt then actualSurface = "gravel"
                elseif wantAsphalt and gotAsphalt then actualSurface = "asphalt"
                elseif gotAsphalt and not gotDirt then actualSurface = "asphalt"
                elseif gotDirt and not gotAsphalt then actualSurface = "gravel"
                elseif gotAsphalt then actualSurface = "asphalt"
                elseif gotDirt then actualSurface = "gravel"
                end
            end
            local desiredSurface = wantDirt and "gravel" or (wantAsphalt and "asphalt" or nil)
            if surfaceWanted and actualSurface and actualSurface ~= desiredSurface then
                -- The requested surface is missing: tell the server the actual
                -- surface (it re-syncs rally_surface and car configs) instead of
                -- silently leaving a gravel config on asphalt or vice versa.
                detail = detail .. string.format(", surface wanted=%s got=%s",
                    tostring(desiredSurface), actualSurface)
                M._pickDiag("rally", "surface mismatch", #pois + #roads, detail)
                M._showToast(L("Покрытие не совпало", "Surface mismatch"),
                    string.format(L("Нужно %s, найдено %s — конфиг подстроен под дорогу.",
                        "Wanted %s, found %s — car config follows the road."),
                        tostring(desiredSurface), actualSurface), "warning", 4)
            elseif surfaceWanted and kind == "road" and not actualSurface then
                detail = detail .. ", surface wanted=" .. tostring(desiredSurface) .. " got=unknown"
                M._pickDiag("rally", "surface unknown", #pois + #roads, detail)
            end
            local label
            if kind == "poi" then
                label = "место: " .. tostring(pick.label) .. " (~" .. math.floor(pick.dist or 0) .. "м)"
            elseif pick.fallback then
                label = "ближайший узел (~" .. math.floor(pick.dist or 0) .. "м)"
            elseif actualSurface == "gravel" then
                label = "проселочная дорога (~" .. math.floor(pick.dist or 0) .. "м)"
            elseif actualSurface == "asphalt" then
                label = "асфальтовая дорога (~" .. math.floor(pick.dist or 0) .. "м)"
            else
                label = "случайная дорога (~" .. math.floor(pick.dist or 0) .. "м)"
            end
            local payload = string.format("%.2f|%.2f|%.2f|%s",
                pick.pos.x, pick.pos.y, pick.pos.z, label)
            if kind == "road" and actualSurface then
                payload = payload .. "|" .. actualSurface
            elseif M._pickState.reqSeq then
                -- With a seq suffix the 5th field stays the surface slot.
                payload = payload .. "|"
            end
            reply(payload, "picked " .. tostring(kind), #pois + #roads, detail)
            return
        end

        -- Nothing at all: the current position/camera is still a usable point,
        -- and it matches what the server would fall back to anyway.
        local fallbackPayload = string.format("%.2f|%.2f|%.2f|%s",
            origin.x, origin.y, origin.z, "текущая позиция (нет дорог)")
        if M._pickState.reqSeq then fallbackPayload = fallbackPayload .. "|" end
        reply(fallbackPayload, "origin fallback", 0, detail)
        M._showMsg(L("Рядом нет дорог — финиш поставлен на текущую позицию.", "No roads nearby — the finish is placed at the current position."), 4)
    end)

    if not ok then
        reply("NONE", "error", 0, tostring(err))
        M._showMsg(L("Ошибка выбора финиша — сервер стартует с текущей точкой.", "Finish pick failed — the server starts from the current point."), 4)
    elseif not answered then
        reply("NONE", "no decision", 0, "picker ended without a point")
    end
end

local function onPickRandomStart(rawData)
    -- Same contract as the finish picker: always answer, once.
    rawData = M._pickParseSeq(rawData)
    local answered = false
    local function reply(base, why, count, detail)
        if answered then return end
        answered = true
        local reqSeq = M._pickState.reqSeq
        local suffix = reqSeq and ("|seq=" .. tostring(reqSeq)) or ""
        local payload = base .. suffix
        local sent = pcall(function()
            if TriggerServerEvent then TriggerServerEvent("ke_send_start", payload) end
        end)
        M._pickDiag("start", why, count or 0,
            (detail and (detail .. "; ") or "")
            .. "seq=" .. tostring(M._pickState.seq)
            .. (reqSeq and (", req=" .. tostring(reqSeq)) or "")
            .. ", reply=" .. (base == "NONE" and "NONE" or "coords")
            .. (sent and "" or " send-error"))
    end

    local ok, err = pcall(function()
        local fx, fy, fz, mn, mx = 0, 0, 0, 1000, 4000
        local avoidRaw = nil
        if type(rawData) == "string" and rawData ~= "" then
            local a, b, c, d, e = rawData:match("([^|]+)|([^|]+)|([^|]+)|([^|]+)|([^|]+)")
            fx, fy, fz = tonumber(a) or 0, tonumber(b) or 0, tonumber(c) or 0
            mn, mx = tonumber(d) or 1000, tonumber(e) or 4000
            avoidRaw = rawData:match("^[^|]*|[^|]*|[^|]*|[^|]*|[^|]*|(.*)$")
        end
        local avoid = M._pickParseAvoid(avoidRaw)

        local origin = getOriginPos()
        local src = M._originSource or "unknown"
        local hasOrigin = origin ~= nil and src ~= "none"
        local fPos = vec3(fx, fy, fz)
        local hasFinish = fPos:length() >= 1
        local anchor = "finish"
        if not hasFinish then
            -- No usable finish coordinates: anchor around the player instead.
            fPos = origin
            hasFinish = hasOrigin
            anchor = "actor"
        end
        if not hasFinish and not hasOrigin then
            reply("NONE", "no origin or finish", 0, "origin=" .. src)
            return
        end

        math.randomseed(os.time() + math.floor((fPos.x or 0) * 17))
        local rallyStart = (M._raceFormatKey == "rally")
        local wantAsphalt = rallyStart and M._rallySurface == "asphalt"
        local wantDirt = rallyStart and not wantAsphalt
        local surfaceWanted = wantDirt or wantAsphalt
        local note = "window"
        local roads
        if rallyStart then
            roads, note = M._collectRallyRoadCandidates(fPos, mn, mx, wantDirt, wantAsphalt)
            if #roads == 0 then
                local detail = string.format(
                    "origin=%s, anchor=%s, wanted=%s, roads=0 (%s), avoid=%d, no pure road",
                    src, anchor, wantDirt and "gravel" or "asphalt", tostring(note), #avoid)
                M._pickDiag("rally", "no pure surface road", 0, detail)
                reply("NONE", "no pure surface road", 0, detail)
                return
            end
        else
            roads = collectRoadCandidates(fPos, mn, mx, true, wantDirt, wantAsphalt)
            if #roads == 0 and surfaceWanted then
                roads = collectRoadCandidates(fPos, mn, mx, true)
                note = "window-any"
            end
            if #roads == 0 then
                roads = collectRoadCandidates(fPos, mn, mx, false, wantDirt, wantAsphalt)
                note = "relaxed"
            end
            if #roads == 0 and surfaceWanted then
                roads = collectRoadCandidates(fPos, mn, mx)
                note = "relaxed-any"
            end
            if #roads == 0 then
                roads = M._pickNearestRoad(fPos, 24)
                note = "nearest"
            end
            if #roads == 0 then note = "none" end
        end

        local pick, kind = nil, nil
        local startMap = map and map.getMap and map.getMap() or nil
        local startCg = M._blockedGraph and M._blockedGraph() or nil
        roads = M._pickAvoidFilter(roads, avoid, 250)
        local roadPool
        if rallyStart then
            roadPool = M._rallyStartPool(roads, fPos, startMap, startCg)
        else
            roadPool = M._pickStraightRoad(roads, fPos, true, startMap, startCg)
        end
        local rallyAttempts = 0
        local rallyLastWhy = nil
        if rallyStart then
            -- Rally: probe candidate starts in random order and keep only one
            -- whose full route to the chosen finish passes the stage rules.
            -- Never fall back to a POI/current position: an invalid stage is
            -- reported as NONE so the server can retry or use the library.
            local attempts = math.min(#roadPool, 12)
            local order = {}
            for i = 1, #roadPool do order[i] = i end
            for i = 1, attempts do
                local j = math.random(i, #order)
                order[i], order[j] = order[j], order[i]
            end
            local deadline = os.clock() + 2.5
            for i = 1, attempts do
                if os.clock() > deadline then
                    rallyLastWhy = rallyLastWhy and (rallyLastWhy .. " (deadline)") or "deadline"
                    break
                end
                local cand = roadPool[order[i]]
                rallyAttempts = rallyAttempts + 1
                local route, routeLen = buildRoutePath(cand.pos, fPos)
                local why = M._rallyStageIssue(cand.pos, fPos, route, routeLen)
                if not why then
                    pick, kind = cand, "road"
                    break
                end
                rallyLastWhy = why
            end
            if not pick then
                local detail = string.format(
                    "origin=%s, anchor=%s, roads=%d (%s), avoid=%d, rally attempts=%d, last=%s",
                    src, anchor, #roads, note, #avoid, rallyAttempts,
                    tostring(rallyLastWhy or "no_route"))
                M._pickDiag("rally", "no valid start", #roads, detail)
                reply("NONE", "no valid start", #roads, detail)
                return
            end
        else
            local fmtKey = M._raceFormatKey or ""
            local minStart = 0
            if fmtKey == "sprint" or fmtKey == "heatfinal" then
                minStart = 400
            elseif fmtKey == "derby" then
                minStart = 250
            end
            local function farEnough(pos)
                if not pos then return false end
                if minStart <= 0 then return true end
                local dx, dy, dz = pos.x - fPos.x, pos.y - fPos.y, pos.z - fPos.z
                return math.sqrt(dx * dx + dy * dy + dz * dz) >= minStart
            end
            if #roadPool > 0 then
                local valid = {}
                for i = 1, #roadPool do
                    if farEnough(roadPool[i].pos) then valid[#valid + 1] = roadPool[i] end
                end
                if #valid > 0 then
                    pick, kind = valid[math.random(1, #valid)], "road"
                end
            end
            if not pick and kind == nil then
                local pois = M._pickAvoidFilter(
                    collectPoiCandidates(fPos, 0, 1e9, false, true), avoid, 250)
                local poiPool = M._pickRefine(pois, fPos, 150, true)
                local validPoi = {}
                for i = 1, #poiPool do
                    if farEnough(poiPool[i].pos) then validPoi[#validPoi + 1] = poiPool[i] end
                end
                if #validPoi > 0 then
                    pick, kind = validPoi[math.random(1, #validPoi)], "poi"
                end
            end
            if not pick and minStart <= 0 and origin and hasOrigin then
                -- Last resort: start where the player/camera is. Better than an
                -- empty reply; the server would only use its default start anyway.
                pick, kind = { pos = origin, dist = fPos:distance(origin) }, "current"
            end
            if not pick and minStart > 0 and origin and hasOrigin and farEnough(origin) then
                pick, kind = { pos = origin, dist = fPos:distance(origin) }, "current"
            end
            if not pick and minStart > 0 then
                local msg = string.format(
                    "origin=%s, anchor=%s, roads=%d (%s), avoid=%d, minStart=%d, no valid start",
                    src, anchor, #roads, note, #avoid, minStart)
                M._pickDiag("start", "no valid start distance", #roads, msg)
                reply("NONE", "no valid start distance", #roads, msg)
                return
            end
        end

        local detail = string.format("origin=%s, anchor=%s, roads=%d (%s), avoid=%d",
            src, anchor, #roads, note, #avoid)
        if surfaceWanted and pick and kind == "road" then
            local okSurface = (wantDirt and pick.dirt) or (wantAsphalt and pick.asphalt)
            if not okSurface then
                detail = detail .. ", rally surface mismatch (wanted "
                    .. (wantDirt and "gravel" or "asphalt") .. ")"
                M._pickDiag("start", "rally surface mismatch", #roads, detail)
            end
        end

        if pick then
            local dir = fPos - pick.pos
            if pick.neighbor then
                local nDir = pick.neighbor - pick.pos
                if nDir:length() > 0.1 then
                    if nDir:dot(dir) < 0 then nDir = -nDir end
                    dir = nDir
                end
            end
            dir.z = 0
            if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
            reply(string.format("%.2f|%.2f|%.2f|%.3f|%.3f|%.3f|%.0f",
                pick.pos.x, pick.pos.y, pick.pos.z, dir.x, dir.y, dir.z,
                pick.dist or 0), "picked " .. tostring(kind), #roads, detail)
        else
            reply("NONE", "no start point", 0, detail)
        end
    end)

    if not ok then
        reply("NONE", "error", 0, tostring(err))
    elseif not answered then
        reply("NONE", "no decision", 0, "picker ended without a point")
    end
end

-- Shared straight-road search for the drag and duel pickers. The format
-- passes its own deadline, tier thresholds, diagnostic strings and reply
-- handler (seq echo / event name / diagnostics stay in the wrappers).
-- Drag: A lat<=3/dev<=3/slope<=1%/runoff>=150/driv>=0.75,
--       B lat<=6/dev<=5/slope<=2%/runoff>=100/driv>=0.35.
-- Duel: A lat<=4/dev<=4/slope<=1.5%/runoff>=60/driv>=0.75,
--       B lat<=8/dev<=7/slope<=3%/runoff>=40/driv>=0.35.
-- Both require ~35 m straight before the start (grid, one-way aware) and
-- runoff in the travel direction (course <=7 deg, lateral <=6 m). Targets:
-- 1/4 mile (402.336 m) first, then 1/8 mile (201.168 m); otherwise NONE.
M._pickDragDuelRoute = function(opts)
    local reply = opts and opts.reply
    if type(reply) ~= "function" then return end
    local answered = false
    local function send(base, why, count, detail)
        if answered then return end
        answered = true
        reply(base, why, count, detail)
    end
    local ok, err = pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then
            send("NONE", "no map", 0)
            return
        end
        local nodes = mapData.nodes
        local cg = M._blockedGraph and M._blockedGraph() or nil
        local rg = M._roadGraph and M._roadGraph(mapData) or nil
        if not rg then
            send("NONE", "no road graph", 0)
            return
        end
        local deadlineSec = tonumber(opts.deadlineSec) or 1.8
        local scanDeadline = opts.scanDeadline == true
        local pickDeadline = nil
        if scanDeadline then pickDeadline = (os.clock() or 0) + deadlineSec end
        local nodeIds = {}
        local scanned = 0
        for id, node in pairs(nodes) do
            if scanDeadline then
                scanned = scanned + 1
                if scanned % 256 == 0 and os.clock() > pickDeadline then
                    send("NONE", "deadline", 0)
                    return
                end
            end
            if node and node.pos and rg.adj[id] and M._nodeAllowed(cg, id, node) then
                nodeIds[#nodeIds + 1] = id
            end
        end
        if #nodeIds < 2 then
            send("NONE", "no road graph", 0)
            return
        end
        if scanDeadline then
            if os.clock() > pickDeadline then
                send("NONE", "deadline", 0)
                return
            end
        end
        table.sort(nodeIds, function(a, b) return tostring(a) < tostring(b) end)
        if scanDeadline then
            if os.clock() > pickDeadline then
                send("NONE", "deadline", 0)
                return
            end
        else
            pickDeadline = (os.clock() or 0) + deadlineSec
        end

        local function posOf(id)
            local n = nodes[id]
            if not n or not n.pos then return nil end
            return vec3(n.pos.x, n.pos.y, n.pos.z)
        end
        local function flatLen(x, y) return math.sqrt(x * x + y * y) end
        local COS8 = math.cos(math.rad(8))
        local COS12 = math.cos(math.rad(12))
        local adjCache = {}

        local function buildAdj(minDriv)
            local cached = adjCache[minDriv]
            if cached then return cached end
            if os.clock() > pickDeadline then return nil end
            local adj = {}
            for _, id in ipairs(nodeIds) do
                if os.clock() > pickDeadline then return nil end
                local list = {}
                local edgeCount = 0
                for _, edge in ipairs(rg.adj[id] or {}) do
                    edgeCount = edgeCount + 1
                    if edgeCount % 128 == 0 and os.clock() > pickDeadline then return nil end
                    local nbId, link = edge.id, edge.link
                    local driv = (link and link.drivability) or 0
                    if driv >= minDriv and M._isOpenRoadLink(link, id, nbId, cg)
                        and M._linkAllowsTravel(link, id, nbId)
                        and M._nodeAllowed(cg, nbId, nodes[nbId]) then
                        local nbPos = posOf(nbId)
                        if nbPos then
                            list[#list + 1] = { id = nbId, pos = nbPos, driv = driv, link = link }
                        end
                    end
                end
                if os.clock() > pickDeadline then return nil end
                table.sort(list, function(a, b) return tostring(a.id) < tostring(b.id) end)
                adj[id] = list
            end
            adjCache[minDriv] = adj
            return adj
        end

        -- Straight road extension behind the start node in the -direction of
        -- the first edge: at least 35 m so the grid fits behind the line.
        local function preStartStraight(adj, sid, firstId, ux, uy)
            local curId, prevId = sid, firstId
            local curPos = posOf(sid)
            local total, steps = 0, 0
            while total < 35 and steps < 12 do
                if os.clock() > pickDeadline then return 0 end
                steps = steps + 1
                local best, bestDot = nil, COS8
                local checkedWays = 0
                for _, nb in ipairs(adj[curId] or {}) do
                    checkedWays = checkedWays + 1
                    if checkedWays % 128 == 0 and os.clock() > pickDeadline then return 0 end
                    if nb.id ~= prevId and M._linkAllowsTravel(nb.link, curId, nb.id) then
                        local vx, vy = nb.pos.x - curPos.x, nb.pos.y - curPos.y
                        local l = flatLen(vx, vy)
                        if l > 0.5 then
                            local dot = -(vx * ux + vy * uy) / l
                            if dot >= bestDot then bestDot, best = dot, nb end
                        end
                    end
                end
                if not best then break end
                local vx, vy = best.pos.x - curPos.x, best.pos.y - curPos.y
                local l = flatLen(vx, vy)
                local px, py = best.pos.x - posOf(sid).x, best.pos.y - posOf(sid).y
                local lateral = math.abs(px * uy - py * ux)
                if lateral > 6 then break end
                total = total + l
                prevId, curId, curPos = curId, best.id, best.pos
            end
            return total
        end

        local function evaluate(startPos, pathPts, target, tier, minRunoff)
            local acc, finishPos = 0, nil
            local checked = { startPos }
            local after = {}
            for i = 2, #pathPts do
                local a, b = pathPts[i - 1], pathPts[i]
                local seg = a:distance(b)
                if not finishPos then
                    if seg > 0.001 and acc + seg >= target then
                        local t = (target - acc) / seg
                        finishPos = vec3(a.x + (b.x - a.x) * t,
                            a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t)
                        checked[#checked + 1] = finishPos
                        after[1] = finishPos
                        after[2] = b
                    else
                        checked[#checked + 1] = b
                    end
                else
                    after[#after + 1] = b
                end
                acc = acc + seg
            end
            if not finishPos then return nil end
            local hx, hy = finishPos.x - startPos.x, finishPos.y - startPos.y
            local hl = flatLen(hx, hy)
            if hl < 50 then return nil end
            local ux, uy = hx / hl, hy / hl
            local maxLat, maxDev = 0, 0
            for i = 2, #checked do
                local a, b = checked[i - 1], checked[i]
                local px, py = b.x - startPos.x, b.y - startPos.y
                local lat = math.abs(px * uy - py * ux)
                if lat > maxLat then maxLat = lat end
                local sx, sy = b.x - a.x, b.y - a.y
                local sl = flatLen(sx, sy)
                if sl > 0.5 then
                    local dot = math.max(-1, math.min(1, (sx * ux + sy * uy) / sl))
                    local dev = math.deg(math.acos(dot))
                    if dev > maxDev then maxDev = dev end
                end
            end
            if maxLat > tier.lat + 0.05 or maxDev > tier.dev + 0.05 then return nil end
            local dz = math.abs(finishPos.z - startPos.z)
            if dz > target * tier.slope + 0.05 then return nil end
            -- Runoff after the finish: while the road stays within 7 deg of
            -- the straight direction and 6 m laterally.
            local runoff = 0
            for i = 2, #after do
                local p = after[i]
                local sx, sy = p.x - after[i - 1].x, p.y - after[i - 1].y
                local sl = flatLen(sx, sy)
                if sl > 0.01 then
                    local dot = (sx * ux + sy * uy) / sl
                    local dev = math.deg(math.acos(math.max(-1, math.min(1, dot))))
                    local px, py = p.x - finishPos.x, p.y - finishPos.y
                    local along = px * ux + py * uy
                    local lat = math.abs(px * uy - py * ux)
                    if dev > 7 or lat > 6 or along < 0 then break end
                    if along > runoff then runoff = along end
                end
            end
            if runoff < minRunoff then return nil end
            local score = maxLat * 2 + maxDev * 4 + dz * 2 - math.min(runoff, 220) * 0.02
            return {
                startPos = startPos, finishPos = finishPos, ux = ux, uy = uy,
                lat = maxLat, dev = maxDev, dz = dz, runoff = runoff,
                score = score, target = target, tier = tier.name,
            }
        end

        local function search(minDriv, tier, target, minRunoff)
            if os.clock() > pickDeadline then return nil end
            local adj = buildAdj(minDriv)
            if not adj then return nil end
            local seed = math.floor((os.time() or 0) + (os.clock() or 0) * 100000)
            seed = math.abs(seed) % 2147483647
            if seed < 1 then seed = 1 end
            local order = {}
            for i = 1, #nodeIds do order[i] = nodeIds[i] end
            for i = #order, 2, -1 do
                if i % 1024 == 0 and os.clock() > pickDeadline then return nil end
                seed = (seed * 48271) % 2147483647
                local j = (seed % i) + 1
                order[i], order[j] = order[j], order[i]
            end
            if os.clock() > pickDeadline then return nil end
            local best, examined = nil, 0
            for oi = 1, #order do
                if os.clock() > pickDeadline then return best end
                local sid = order[oi]
                local startPos = posOf(sid)
                local startAdj = adj[sid]
                if startPos and startAdj then
                    for ai = 1, #startAdj do
                        if os.clock() > pickDeadline then return best end
                        local first = startAdj[ai]
                        local fdx, fdy = first.pos.x - startPos.x, first.pos.y - startPos.y
                        local fl = flatLen(fdx, fdy)
                        if fl > 0.5 and M._linkAllowsTravel(first.link, sid, first.id) then
                            local ux, uy = fdx / fl, fdy / fl
                            if preStartStraight(adj, sid, first.id, ux, uy) >= 35 then
                                local pathPts = { startPos, first.pos }
                                local prevId, curId = sid, first.id
                                local total = startPos:distance(first.pos)
                                local limit = target + 170
                                local steps = 0
                                while total < limit and steps < 260 do
                                    steps = steps + 1
                                    if os.clock() > pickDeadline then
                                        return best
                                    end
                                    local curAdj = adj[curId]
                                    if not curAdj then break end
                                    local curPos = pathPts[#pathPts]
                                    local prevPos = pathPts[#pathPts - 1]
                                    local hx, hy = curPos.x - prevPos.x, curPos.y - prevPos.y
                                    local hl = flatLen(hx, hy)
                                    if hl < 0.01 then break end
                                    hx, hy = hx / hl, hy / hl
                                    local bestNb, bestDot = nil, COS12
                                    for bi = 1, #curAdj do
                                        if bi % 128 == 0 and os.clock() > pickDeadline then
                                            return best
                                        end
                                        local nb = curAdj[bi]
                                        if nb.id ~= prevId
                                            and M._linkAllowsTravel(nb.link, curId, nb.id) then
                                            local vx, vy = nb.pos.x - curPos.x, nb.pos.y - curPos.y
                                            local vl = flatLen(vx, vy)
                                            if vl > 0.5 then
                                                local dot = (vx * hx + vy * hy) / vl
                                                if dot >= bestDot then bestDot, bestNb = dot, nb end
                                            end
                                        end
                                    end
                                    if not bestNb then break end
                                    local rx, ry = bestNb.pos.x - startPos.x, bestNb.pos.y - startPos.y
                                    if math.abs(rx * uy - ry * ux) > 25 then break end
                                    total = total + curPos:distance(bestNb.pos)
                                    prevId, curId = curId, bestNb.id
                                    pathPts[#pathPts + 1] = bestNb.pos
                                end
                                if total >= target then
                                    local cand = evaluate(startPos, pathPts, target, tier, minRunoff)
                                    if cand and (not best or cand.score < best.score) then
                                        best = cand
                                    end
                                    if best and best.lat <= 1.0 and best.dev <= 1.0
                                        and best.runoff >= minRunoff + 40 then
                                        return best
                                    end
                                end
                                examined = examined + 1
                                if examined > 5000 and best then return best end
                                if examined > 20000 then return best end
                            end
                        end
                    end
                end
            end
            return best
        end

        local tiers = opts.tiers or {
            { name = "A", minDriv = 0.75, lat = 3.0, dev = 3.0, slope = 0.01, runoff = 150 },
            { name = "B", minDriv = 0.35, lat = 6.0, dev = 5.0, slope = 0.02, runoff = 100 },
        }
        local targets = opts.targets or { 402.336, 201.168 }
        local best = nil
        for _, target in ipairs(targets) do
            for _, tier in ipairs(tiers) do
                if opts.deadlineReason and os.clock() > pickDeadline then break end
                local cand = search(tier.minDriv, tier, target, tier.runoff)
                if cand then best = cand; break end
            end
            if best then break end
            if opts.deadlineReason and os.clock() > pickDeadline then break end
        end
        if not best then
            local why = opts.noneReason or "no straight road"
            if opts.deadlineReason and os.clock() > pickDeadline then
                why = opts.deadlineReason
            end
            send("NONE", why, #nodeIds)
            return
        end
        local detail = string.format(
            "tier=%s target=%.1f lat=%.1f dev=%.1f dz=%.1f runoff=%.0f start=%.0f,%.0f,%.0f finish=%.0f,%.0f,%.0f",
            best.tier, best.target, best.lat, best.dev, best.dz, best.runoff,
            best.startPos.x, best.startPos.y, best.startPos.z,
            best.finishPos.x, best.finishPos.y, best.finishPos.z)
        send(string.format("%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.3f|%.3f|%.1f|%s",
            best.startPos.x, best.startPos.y, best.startPos.z,
            best.finishPos.x, best.finishPos.y, best.finishPos.z,
            best.ux, best.uy, best.target, best.tier), "picked straight road", #nodeIds, detail)
    end)
    if not ok then
        send("NONE", "error", 0, tostring(err))
    elseif not answered then
        send("NONE", "no decision", 0, opts.endDetail or "picker ended without a point")
    end
end

M.ke_pick_drag = function(rawData)
    M._pickParseSeq(rawData)
    local function reply(base, why, count, detail)
        local reqSeq = M._pickState.reqSeq
        local suffix = reqSeq and ("|seq=" .. tostring(reqSeq)) or ""
        local payload = base .. suffix
        local sent = pcall(function()
            if TriggerServerEvent then TriggerServerEvent("ke_send_drag", payload) end
        end)
        M._pickDiag("drag", why, count or 0,
            (detail and (detail .. "; ") or "")
            .. "seq=" .. tostring(M._pickState.seq)
            .. (reqSeq and (", req=" .. tostring(reqSeq)) or "")
            .. ", reply=" .. (base == "NONE" and "NONE" or "coords")
            .. (sent and "" or " send-error"))
    end
    M._pickDragDuelRoute({
        reply = reply,
        deadlineSec = 1.8,
        scanDeadline = false,
        deadlineReason = nil,
        noneReason = "no straight road",
        endDetail = "drag picker ended without a point",
        targets = { 402.336, 201.168 },
        tiers = {
            { name = "A", minDriv = 0.75, lat = 3.0, dev = 3.0, slope = 0.01, runoff = 150 },
            { name = "B", minDriv = 0.35, lat = 6.0, dev = 5.0, slope = 0.02, runoff = 100 },
        },
    })
end

-- Grid slots: two columns behind the start line, first row 5.5 m back,
-- 8 m row gap (11.5 m for long vehicles >5.5 m), lateral 2.2 m (2.5 m drag),
-- one column on narrow roads.
M._vehicleLength = function(veh)
    local len = nil
    pcall(function()
        if veh and veh.getLength then len = tonumber(veh:getLength()) end
        if not len and veh and veh.getDims then
            local dims = veh:getDims()
            if type(dims) == "table" then
                len = tonumber(dims.y or dims[2] or dims.x or dims[1])
            end
        end
    end)
    return len
end

M._gridOptions = function(model, cfg, isDrag, veh, halfWidth)
    local length = M._vehicleLength(veh)
    local mc = (tostring(model or "") .. " " .. tostring(cfg or "")):lower()
    local long = (length and length > 5.5) or (not length and (
        mc:find("bus", 1, true) or mc:find("truck", 1, true) or mc:find("semi", 1, true)
        or mc:find("dump", 1, true) or mc:find("box", 1, true) or mc:find("van", 1, true)
        or mc:find("tanker", 1, true) or mc:find("trailer", 1, true)))
    local lateral = isDrag and 2.5 or 2.2
    local hw = tonumber(halfWidth) or 4.0
    return {
        gap = long and 11.5 or 8.0,
        lateral = lateral,
        firstRow = 5.5,
        twoColumns = hw >= lateral + 1.4,
        long = long and true or false,
    }
end

M._gridSlot = function(slot, opts)
    opts = opts or {}
    local gap = opts.gap or 8.0
    local lateral = opts.lateral or 2.2
    local first = opts.firstRow or 5.5
    local s = math.max(0, math.floor(tonumber(slot) or 0))
    if opts.twoColumns == false then
        return 0, first + s * gap
    end
    local row = math.floor(s / 2)
    local side = ((s % 2) == 0) and -lateral or lateral
    return side, first + row * gap
end

-- Grid point for a slot distance behind the start line. For a ring the rows
-- follow the loop tail before the finish line; for sprint/drag they extend
-- straight back from the start line.
M._gridPoint = function(basePos, dir, lateral, back)
    local p = vec3(basePos.x - dir.x * back, basePos.y - dir.y * back, basePos.z)
    local tangent = dir
    local route = M._racePath and M._racePath.route
    if M._ringActive and route and #route >= 3 and (M._racePath.len or 0) > 0 then
        local total = M._racePath.len
        local at = math.max(0, total - back)
        local q = pointAtDistance(route, at)
        local q2 = pointAtDistance(route, math.max(0, at - 6))
        if q then
            p = vec3(q.x, q.y, q.z)
            local t = q - q2
            t.z = 0
            if t:length() > 0.5 then tangent = t:normalized() end
        end
    end
    local right = vec3(tangent.y, -tangent.x, 0)
    return vec3(p.x + right.x * lateral, p.y + right.y * lateral, p.z), tangent
end

local function doTeleportToGrid(tp)
    local veh = be and be:getPlayerVehicle(0)
    if not veh then return false end

    -- Prefer the route heading computed at prepare time: server dx/dy can be
    -- ambiguous and sometimes points opposite the actual race direction.
    local dir = nil
    if tp.routeDir then
        dir = vec3(tp.routeDir.x, tp.routeDir.y, 0)
    else
        dir = vec3(tp.dx, tp.dy, 0)
    end
    if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
    local opts = tp.gridOpts or M._racePath.grid
        or M._gridOptions(nil, nil, M._raceFormatKey == "drag", veh,
            nearestRoadHalfWidth(tp.pos))
    local lateral, back = M._gridSlot(tp.slot or 0, opts)
    -- Road surface check: try the nominal slot, then the centre line, then
    -- closer to the start line in 2 m steps down to the line and centre.
    -- targetPos/targetDir are accepted only from an on-road candidate: a naive
    -- last-try assignment used to leave an off-road slot as the final pose.
    local roadGrid, roadCell = M._racePath.roadGrid, M._racePath.roadCell
    local segGrid, segCell = M._racePath.roadSegGrid, M._racePath.roadSegCell
    local hasSeg = type(segGrid) == "table" and next(segGrid) ~= nil
    local hasRoad = type(roadGrid) == "table" and next(roadGrid) ~= nil
    local nominalPos, nominalDir = M._gridPoint(tp.pos, dir, lateral, back)
    nominalDir = nominalDir or dir
    local targetPos, targetDir = nil, dir
    if not (hasSeg or hasRoad) then
        -- No road graph on the map: keep the plain slot placement.
        targetPos, targetDir = nominalPos, nominalDir
    else
        local tries = {}
        local seen = {}
        local function addTry(lat, bk)
            local key = string.format("%.2f|%.2f", lat, bk)
            if not seen[key] then
                seen[key] = true
                tries[#tries + 1] = { lat, bk }
            end
        end
        addTry(lateral, back)
        if lateral ~= 0 then addTry(0, back) end
        local b = back - 2
        while b >= 0 do
            if lateral ~= 0 then addTry(lateral, b) end
            addTry(0, b)
            b = b - 2
        end
        addTry(0, 0)
        for _, cand in ipairs(tries) do
            local pos, tangent = M._gridPoint(tp.pos, dir, cand[1], cand[2])
            local tdir = tangent or dir
            local onRoad = true
            if not (M._ringActive and M._racePath.route) then
                if hasSeg then
                    local probe = M._roadProbe(segGrid, segCell, pos, 12, 6)
                    if probe then
                        pos = vec3(pos.x, pos.y, probe.z)
                    else
                        onRoad = false
                    end
                elseif hasRoad then
                    local np = M._nearestRoad(roadGrid, roadCell, pos, 18)
                    if np then pos = vec3(pos.x, pos.y, np.z) end
                    onRoad = M._nearRoad(roadGrid, roadCell, pos, 18, 10)
                end
            end
            if onRoad then
                targetPos, targetDir = pos, tdir
                break
            end
        end
        if not targetPos then
            -- Every grid attempt missed: snap the nominal slot to the nearest
            -- road (projection on a segment first, then a road node), keeping
            -- the grid heading. Last resort is the start/finish point itself.
            if hasSeg then
                local probe = M._roadProbe(segGrid, segCell, nominalPos, 25, 15)
                if probe then
                    targetPos = vec3(probe.x, probe.y, probe.z)
                    targetDir = nominalDir
                end
            end
            if not targetPos and hasRoad then
                local np = M._nearestRoad(roadGrid, roadCell, nominalPos, 30)
                if np then
                    targetPos = vec3(np.x, np.y, np.z)
                    targetDir = nominalDir
                end
            end
            if targetPos then
                M._pickDiag("grid", "snapped to road", 0,
                    string.format("slot=%s back=%.1f", tostring(tp.slot or 0), back))
            else
                targetPos = tp.pos
                targetDir = dir
                M._pickDiag("grid", "fallback to line", 0,
                    string.format("slot=%s back=%.1f", tostring(tp.slot or 0), back))
            end
        end
    end
    targetPos = targetPos or tp.pos

    local ok = false
    if spawn and spawn.safeTeleport then
        local rot = quatFromDir(targetDir, vec3(0, 0, 1))
        local called = pcall(spawn.safeTeleport, veh, targetPos, rot, nil, nil, nil, nil, false)
        local pose = (called and spawn.takeLastSafeTeleportPose) and spawn.takeLastSafeTeleportPose(veh:getID()) or nil
        ok = pose ~= nil
    end
    if not ok then
        pcall(function()
            local rot = quatFromDir(targetDir, vec3(0, 0, 1))
            veh:setPositionRotation(targetPos.x, targetPos.y, targetPos.z + 0.8, rot.x, rot.y, rot.z, rot.w)
        end)
    end
    M._resetCrashSampler(3.0)
    return true
end

-- Temporary pass-through windows: 12 s at GO and 12 s after recovery or a
-- checkpoint return. Ghosting is local (each client ghosts the same objects)
-- and the server mirrors the windows for contact checks. All state lives on M
-- to stay within the LuaJIT top-level local limit.
M._ghostSeconds = 12
M._ghostAllUntil = 0
M._ghostOwnUntil = 0
M._ghostTargets = {}
M._ghostApplied = {}
M._ghostTick = 0

M._setGhost = function(vid, enabled)
    if not vid then return false end
    local lua = enabled and "obj:setGhostEnabled(true)" or "obj:setGhostEnabled(false)"
    local ok = false
    if be and be.queueObjectFastLua then
        ok = pcall(function() be:queueObjectFastLua(vid, lua) end)
    end
    if not ok then
        pcall(function()
            if be and be.getObjectByID then
                local obj = be:getObjectByID(vid)
                if obj and obj.queueLuaCommand then
                    obj:queueLuaCommand(lua)
                end
            end
        end)
    end
    return ok
end

M._ghostOwnerPid = function(vid)
    if not vid or not (MPVehicleGE and MPVehicleGE.getServerVehicleID) then return nil end
    local ok, svid = pcall(MPVehicleGE.getServerVehicleID, vid)
    if not ok or not svid then return nil end
    return tonumber(tostring(svid):match("^(%d+)"))
end

M._syncGhost = function()
    local now = os.clock()
    local allUntil = tonumber(M._ghostAllUntil) or 0
    local ownUntil = tonumber(M._ghostOwnUntil) or 0
    local targets = M._ghostTargets or {}
    M._ghostTargets = targets
    local anyTarget = false
    for pid, untilAt in pairs(targets) do
        if not untilAt or untilAt <= now then
            targets[pid] = nil
        else
            anyTarget = true
        end
    end
    local anyAll = allUntil > now
    local anyOwn = ownUntil > now
    local applied = M._ghostApplied or {}
    M._ghostApplied = applied
    if not anyAll and not anyOwn and not anyTarget then
        M._ghostAllUntil = 0
        M._ghostOwnUntil = 0
        if next(applied) == nil then return end
        for vid in pairs(applied) do
            M._setGhost(vid, false)
        end
        M._ghostApplied = {}
        return
    end

    local own = be and be.getPlayerVehicle and be:getPlayerVehicle(0)
    local ownId = own and own.getID and own:getID() or nil
    local seen = {}

    local function wantFor(vid, isOwn)
        if anyAll then return true end
        if isOwn and anyOwn then return true end
        if anyTarget then
            local ownerPid = M._ghostOwnerPid(vid)
            if ownerPid and (targets[ownerPid] or 0) > now then return true end
        end
        return false
    end

    local function syncObj(vid, isOwn)
        if not vid or seen[vid] then return end
        seen[vid] = true
        local want = wantFor(vid, isOwn)
        local was = applied[vid]
        if want and was ~= true then
            applied[vid] = true
            M._setGhost(vid, true)
        elseif not want and was == true then
            applied[vid] = nil
            M._setGhost(vid, false)
        end
    end

    if ownId then syncObj(ownId, true) end
    pcall(function()
        if not (be and be.getObjectCount and be.getObject) then return end
        local cnt = be:getObjectCount()
        for i = 0, cnt - 1 do
            local obj = be:getObject(i)
            if obj and obj.getClassName and obj:getClassName() == "BeamNGVehicle" then
                local vid = obj:getID()
                syncObj(vid, vid == ownId)
            end
        end
    end)
    for vid in pairs(applied) do
        if not seen[vid] then applied[vid] = nil end
    end
end

M._ghostOwn = function(sec)
    local untilAt = os.clock() + (tonumber(sec) or M._ghostSeconds or 12)
    if untilAt > (M._ghostOwnUntil or 0) then M._ghostOwnUntil = untilAt end
    M._ghostTick = 0
    M._syncGhost()
end

M._ghostAll = function(sec)
    local untilAt = os.clock() + (tonumber(sec) or M._ghostSeconds or 12)
    if untilAt > (M._ghostAllUntil or 0) then M._ghostAllUntil = untilAt end
    M._ghostTick = 0
    M._syncGhost()
end

M._clearGhost = function()
    M._ghostAllUntil = 0
    M._ghostOwnUntil = 0
    M._ghostTargets = {}
    M._ghostTick = 0
    local applied = M._ghostApplied or {}
    M._ghostApplied = {}
    local cleared = {}
    for vid, state in pairs(applied) do
        if state and not cleared[vid] then
            cleared[vid] = true
            M._setGhost(vid, false)
        end
    end
    pcall(function()
        if not (be and be.getPlayerVehicle) then return end
        local own = be:getPlayerVehicle(0)
        local ownId = own and own.getID and own:getID() or nil
        if ownId and not cleared[ownId] then
            cleared[ownId] = true
            M._setGhost(ownId, false)
        end
    end)
    pcall(function()
        if not (be and be.getObjectCount and be.getObject) then return end
        local cnt = be:getObjectCount()
        for i = 0, cnt - 1 do
            local obj = be:getObject(i)
            if obj and obj.getClassName and obj:getClassName() == "BeamNGVehicle" then
                local vid = obj:getID()
                if vid and not cleared[vid] then
                    cleared[vid] = true
                    M._setGhost(vid, false)
                end
            end
        end
    end)
end

function M.ke_ghost(raw)
    local pidStr, durStr = tostring(raw or ""):match("^([^|]+)|(.*)$")
    if not pidStr then pidStr = tostring(raw or ""):match("^(%d+)") end
    local pid = tonumber(pidStr)
    if not pid then return end
    local dur = tonumber(durStr)
    if not dur or dur <= 0 then dur = M._ghostSeconds or 12 end
    if dur > 30 then dur = 30 end
    M._ghostTargets = M._ghostTargets or {}
    local untilAt = os.clock() + dur
    if untilAt > (M._ghostTargets[pid] or 0) then M._ghostTargets[pid] = untilAt end
    M._ghostTick = 0
    M._syncGhost()
end

M._rt.colSampleTimer = 0

local function checkPlayerCollision(veh, dt)
    if M._race.collisionMode == "off" and not M._race.derbyMode then return end
    if M._rt.hitCooldown > 0 then
        M._rt.hitCooldown = M._rt.hitCooldown - dt
        return
    end
    if M._race.raceGoTime < 12.0 then return end
    local ghostNow = os.clock()
    if ghostNow < (M._ghostAllUntil or 0) or ghostNow < (M._ghostOwnUntil or 0) then return end
    if M._ghostApplied and M._ghostApplied[veh:getID()] then return end

    M._rt.colSampleTimer = M._rt.colSampleTimer + dt
    if M._rt.colSampleTimer < 0.15 then return end
    M._rt.colSampleTimer = 0

    local vel = veh:getVelocity()
    if not vel then return end
    if not M._rt.lastVel then
        M._rt.lastVel = vec3(vel.x, vel.y, vel.z)
        return
    end

    local dv = (vel - M._rt.lastVel):length()
    M._rt.lastVel = vec3(vel.x, vel.y, vel.z)

    local myId = veh:getID()
    local myPos = veh:getPosition()
    if not myPos then return end

    local hitId = nil
    local hitRelSpeed = 0
    pcall(function()
        local hasObb = overlapsOBB_OBB and veh.getSpawnWorldOOBB
        local cnt = be:getObjectCount()
        for i = 0, cnt - 1 do
            local obj = be:getObject(i)
            if obj and obj:getID() ~= myId and obj:getClassName() == "BeamNGVehicle" then
                local isRemotePlayer = true
                if MPVehicleGE and MPVehicleGE.isOwn then
                    isRemotePlayer = not MPVehicleGE.isOwn(obj:getID())
                end
                if isRemotePlayer then
                    local relSpeed = 0
                    local ov = obj:getVelocity()
                    if ov then relSpeed = (vel - ov):length() end

                    local contact = false
                    if hasObb then
                        local A = veh:getSpawnWorldOOBB()
                        local B = obj:getSpawnWorldOOBB()
                        if A and B then
                            contact = overlapsOBB_OBB(
                                A:getCenter(),
                                A:getAxis(0) * A:getHalfExtents().x,
                                A:getAxis(1) * A:getHalfExtents().y,
                                A:getAxis(2) * A:getHalfExtents().z,
                                B:getCenter(),
                                B:getAxis(0) * B:getHalfExtents().x,
                                B:getAxis(1) * B:getHalfExtents().y,
                                B:getAxis(2) * B:getHalfExtents().z)
                        end
                    else
                        local op = obj:getPosition()
                        contact = op and op:distance(myPos) < 3.2 or false
                    end

                    if contact and relSpeed > 2.5 then
                        hitId = obj:getID()
                        hitRelSpeed = relSpeed
                        break
                    end
                end
            end
        end
    end)

    if hitId then
        M._rt.hitCooldown = 4.0
        -- Send the owner player id, not the local game object id: the server
        -- needs to know whose shield (if any) was hit.
        local ownerPid = nil
        pcall(function()
            if MPVehicleGE and MPVehicleGE.getServerVehicleID then
                local svid = MPVehicleGE.getServerVehicleID(hitId)
                ownerPid = svid and tonumber(tostring(svid):match("^(%d+)")) or nil
            end
        end)
        if TriggerServerEvent then
            -- Report relative closing speed, not the reporter's own speed:
            -- shoving a standing rival at 10 km/h is not a 100 km/h ram.
            TriggerServerEvent("ke_player_hit", string.format("%.0f|%s", hitRelSpeed * 3.6,
                ownerPid and tostring(ownerPid) or "-1"))
        end
    end
end

local pushRaceIntro -- forward declaration, defined with the race-intro block below

-- ================= HUD APP AUTO-ADD =================
-- Adds the KunetskaLeaderboard HUD app to the player's current layout when a
-- race starts. Uses the official ui_appLayouts API, which preserves the
-- layout file's version/removedApps bookkeeping, so it can never trigger the
-- "user layout replaced by original" path. Idempotent and best effort.
local hudAuto = {
    appName = "kunetskaLeaderboard",
    placement = {
        position = "absolute",
        right = "20px",
        top = "120px",
        width = "340px",
        height = "420px",
    },
    pending = false,
    tries = 0,
    timer = 0,
    done = false,
    failed = false,
    failedAt = 0,
}

-- With hud=0 the app is only pulled into the layout while one of the three
-- required server-owned windows is active. No lobby/race auto-add outside them.
M._hudWindowActive = function()
    return (M._readyCheck.show and M._readyCheck.deadline > os.time())
        or (M._carPick.show and M._carPick.deadline > os.time())
        or (M._carVote.show and M._carVote.localDeadline > os.clock())
end

local function ensureLeaderboardHud()
    if hudAuto.done then return true end
    local api = extensions and extensions.ui_appLayouts
    if not (api and api.getAvailableLayouts and api.addApp) then return false end

    local current = api.getCurrentLayout and api.getCurrentLayout() or nil
    local filename = (type(current) == "table") and current.filename or nil
    -- never write outside the per-user layouts folder
    if type(filename) ~= "string"
        or filename:sub(1, #"/settings/ui_apps/layouts/") ~= "/settings/ui_apps/layouts/" then
        return false
    end

    -- Re-read from disk: getCurrentLayout().apps may be stale because the Vue
    -- store edits fresh layout tables without pushing them back to Lua.
    local layout
    for _, l in ipairs(api.getAvailableLayouts() or {}) do
        if l.filename == filename then layout = l; break end
    end
    if not layout or type(layout.apps) ~= "table" then return false end

    for _, app in ipairs(layout.apps) do
        if app and app.appName == hudAuto.appName then
            hudAuto.done = true
            return true
        end
    end

    if api.addApp(filename, hudAuto.appName, hudAuto.placement) then
        -- addApp writes silently by design; tell the Vue store to re-read.
        pcall(function()
            if extensions.ui_apps and extensions.ui_apps.notifyLayoutsChanged then
                extensions.ui_apps.notifyLayoutsChanged()
            end
        end)
        hudAuto.done = true
        return true
    end
    return false
end

-- Repeated updates must not postpone an already scheduled layout check.
local function queueLeaderboardHud(isNewRace)
    if not M.modulesHud and not M._hudWindowActive() then return end
    if hudAuto.done or hudAuto.pending then return end
    if isNewRace then
        hudAuto.failed = false
        hudAuto.tries = 0
    elseif hudAuto.failed then
        -- The layout API may not be ready at extension load (or the player
        -- joins a server while already in a map). Retry slowly instead of
        -- giving up for the rest of the session.
        if os.clock() - (hudAuto.failedAt or 0) < 30 then return end
        hudAuto.failed = false
        hudAuto.tries = 0
    end
    hudAuto.pending = true
    hudAuto.timer = 0
end

local function updateLeaderboardHud(dt)
    if not hudAuto.pending then return end
    if not M.modulesHud and not M._hudWindowActive() then
        hudAuto.pending = false
        hudAuto.timer = 0
        return
    end
    hudAuto.timer = hudAuto.timer + dt
    if hudAuto.timer < 0.5 then return end
    hudAuto.timer = 0
    hudAuto.tries = hudAuto.tries + 1
    local ok, done = pcall(ensureLeaderboardHud)
    if ok and done then
        hudAuto.pending = false
        -- The app may have mounted after ke_prepare; re-send the intro now.
        if M._race.raceIntroVisible and pushRaceIntro then pushRaceIntro() end
        if M._emitRaceTrack then M._emitRaceTrack() end
    elseif hudAuto.tries >= 12 then
        hudAuto.pending = false
        hudAuto.failed = true -- ~6 s max, then retry at the next event/cooldown
        hudAuto.failedAt = os.clock()
        print("[KunetskaEvents] HUD auto-add gave up after 12 tries")
    end
end

-- ================= /ke SETTINGS BRIDGE =================
-- `/ke` typed in BeamMP chat toggles the HUD settings popover on this client.
-- BeamMP fires ChatMessageSent locally for our own message, so no server round
-- trip is needed. A server relay may also call "ke_ui_command".
function M.ke_ui_command(raw)
    local text = tostring(raw or ""):lower():match("^%s*(.-)%s*$")
    if text ~= "/ke" and not text:match("^/ke%s") then return end
    local sub = text:match("^/ke%s+(%a+)")
    local action = "toggle"
    if sub == "compact" then action = "compact"
    elseif sub == "reset" then action = "reset"
    elseif sub == "en" or sub == "ru" then
        action = "lang"
        -- Keep the choice until the HUD confirms it: a HUD that mounts later
        -- would otherwise restore its localStorage language over this one.
        M.ui.pendingLang = sub
        ke_uiSetLanguage(sub, "command")
    elseif sub and sub ~= "" then
        return
    end
    if not M.modulesHud and action ~= "lang" then return end
    if action == "toggle" then
        M.ui.settingsOpen = not M.ui.settingsOpen
        action = M.ui.settingsOpen and "open" or "close"
    elseif action == "reset" then
        M.ui.settingsOpen = false
    end
    -- The HUD is auto-added during a race; /ke in the lobby should still work
    -- once the app mounts. Nothing is written into an event nobody listens to:
    -- compact/reset wait in the queue, the language stays in pendingLang and
    -- the popover state lives in M.ui.settingsOpen. ke_uiHudReady replays all
    -- three exactly once.
    queueLeaderboardHud(true)
    if not M.ui.hudReady then
        if action == "compact" or action == "reset" then
            M._queueUiCommand(action)
        end
        return
    end
    M._emitUiCommand(action)
end
M.ke_ui_command = M.ke_ui_command

function ke_uiCommand(raw)
    return M.ke_ui_command(raw)
end
M.ke_uiCommand = ke_uiCommand

-- Local chat hook: "/ke", "/ke compact", "/ke reset", "/ke en|ru".
local function onChatSent(raw)
    local text = tostring(raw or "")
    local msg = text:match("^C:[^:]*:%s*(.-)%s*$")
    if not msg then return end
    if msg == "/ke" or msg:match("^/ke%s") then
        M.ke_ui_command(msg)
    end
end

-- A HUD that mounts late restores the language, an open settings popover and
-- the /ke subcommands typed before it existed. Everything is applied exactly
-- once: the queue is drained here and never replayed by KunetskaUiSync.
function ke_uiHudReady()
    M.ui.hudReady = true
    M._emitModules()
    M._emitLanguage()
    M._emitRaceTrack()
    if M._trackVote and M._trackVote.show and M._emitTrackVote then
        M._emitTrackVote(M._trackVote)
    end
    if M._carPick and M._carPick.show and M._emitCarPick then
        M._emitCarPick(M._carPick)
    end
    if M._carVote and M._carVote.show and M._emitCarVote then
        M._emitCarVote(M._carVote)
    end
    if M.ui.pendingLang then
        -- The app pushed its localStorage language a moment ago; the /ke
        -- choice wins and also becomes the app's saved preference.
        local v = M.ui.pendingLang
        M.ui.lang = v
        M._emitUiCommand("lang", v)
    end
    if M.ui.settingsOpen then
        M._emitUiCommand("open")
    end
    if M.ke_mission_hud_ready then M.ke_mission_hud_ready() end
    M._flushUiCommands()
end
M.ke_uiHudReady = ke_uiHudReady

-- The app was removed: /ke subcommands have to wait again instead of being
-- written into an empty event. A remount calls ke_uiHudReady.
function ke_uiHudGone()
    M.ui.hudReady = false
    -- Let the next HUD event re-check the layout: the app may have been
    -- removed during the session, and ready-check/car pick must still show.
    hudAuto.done = false
    hudAuto.failed = false
    hudAuto.tries = 0
end
M.ke_uiHudGone = ke_uiHudGone

-- ================= POWER CLASS / RACE INTRO =================
-- Forza-style power classes used by the centre HUD intro. Keep these
-- thresholds in sync with the dashboard (D<=100, C<=200, B<=300, A<=500,
-- S1<=700, S2<=900, X>900 hp).
M._const.POWER_CLASSES = {
    { maxHp = 100, key = "d",  label = "D"  },
    { maxHp = 200, key = "c",  label = "C"  },
    { maxHp = 300, key = "b",  label = "B"  },
    { maxHp = 500, key = "a",  label = "A"  },
    { maxHp = 700, key = "s1", label = "S1" },
    { maxHp = 900, key = "s2", label = "S2" },
}

local function powerClassForHp(hp)
    if not hp or hp <= 0 then
        return { key = "unknown", label = "?" }
    end
    for _, cls in ipairs(M._const.POWER_CLASSES) do
        if hp <= cls.maxHp then return cls end
    end
    return { key = "x", label = "X" }
end

local function configPowerHp(model, cfg)
    local key = tostring(model or "") .. "|" .. tostring(cfg or "")
    local cached = M._carStats and M._carStats[key]
    if not (cached and cached > 0) and M._carStats then
        cached = M._carStats[tostring(model or "") .. "|*"]
    end
    if cached and cached > 0 then return cached end
    local ok, modelData = pcall(function()
        return core_vehicles and core_vehicles.getModel and core_vehicles.getModel(model)
    end)
    if ok and modelData and modelData.configs then
        local cfgData = modelData.configs[cfg]
        local ps = type(cfgData) == "table" and tonumber(cfgData.Power) or nil
        if ps and ps > 0 then
            -- BeamNG's info files store metric hp (PS); the garage shows hp.
            return math.floor(ps * 0.98632 + 0.5)
        end
    end
    local m = tostring(cfg or ""):match("(%d%d%d?)%s*[Hh][Pp]")
    if m then return tonumber(m) end
    return nil
end


pushRaceIntro = function()
    if not M.modulesHud then return end
    pcall(function()
        if not (guihooks and guihooks.trigger) then return end
        if M._race.raceIntroVisible and M._race.raceIntro then
            guihooks.trigger("KunetskaRaceIntro", {
                show = true,
                name = M._race.raceIntro.name,
                hp = M._race.raceIntro.hp,
                classKey = M._race.raceIntro.classKey,
                classLabel = M._race.raceIntro.classLabel,
                modeLabel = M._race.raceIntro.modeLabel,
                track = M._raceTrackLabel or "",
            })
        else
            guihooks.trigger("KunetskaRaceIntro", { show = false })
        end
    end)
end

local function hideRaceIntro()
    if not M._race.raceIntroVisible then return end
    M._race.raceIntroVisible = false
    pushRaceIntro()
end

-- Big centre countdown for the final seconds before GO.
M._pushRaceCountdown = function(value, show)
    if not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaRaceCountdown", {
                show = show ~= false,
                value = value,
            })
        end
    end)
end

-- Full-screen standings shown after the local player crosses the finish.
M._pushRaceResult = function(show)
    if not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaRaceResult", { show = show and true or false })
        end
    end)
end

local function resetRaceTransientState()
    brokenStrikes = 0
    brokenCheckTimer = 0
    if M._resetMechState then M._resetMechState() end
    M._rt.colSampleTimer = 0
    M._rt.lastVel = nil
    M._rt.hitCooldown = 0
    M._rt.crashCooldown = 0
    M._rt.crashSampleTimer = 0
    M._rt.prevSampleVel = nil
    M._rt.prevSampleSpeed = 0
    M._rt.tempFreezeTimer = 0
    debuffTimer = 0
    activeDebuffs = {}
    M._rt.shieldTimer = 0
    if M.hideAbilities then M.hideAbilities() end
    M._arrivedSent = nil
    M._rt.pendingRepairVel = nil
    M._rt.pendingRepairTimer = 0
    -- A new prepare/recovery must not leave the wheel looping or its corner
    -- widget visible after the pending effect was cleared.
    if M._cancelMysteryWheel then M._cancelMysteryWheel() end
end

-- ================= TRACK CACHE (CLIENT) =================
-- ke_track carries a .trk v1 file in H/C chunks (`~`-joined lines, IEEE
-- CRC-32). The server sends it before ke_prepare; a header with parts=0 only
-- announces race_id/format/surface so a locally built track can be submitted.
M._trackSplit = function(text, sep)
    local parts, start = {}, 1
    sep = sep or "|"
    while true do
        local at = text:find(sep, start, true)
        if not at then
            parts[#parts + 1] = text:sub(start)
            break
        end
        parts[#parts + 1] = text:sub(start, at - 1)
        start = at + #sep
    end
    return parts
end

M._trackClean = function(value, limit)
    local s = tostring(value or "")
    s = s:gsub("[%c|~]+", " ")
    s = s:gsub("%s+", " ")
    s = s:gsub("^%s+", ""):gsub("%s+$", "")
    limit = limit or 80
    if #s > limit then s = s:sub(1, limit) end
    return s
end

M._trackNum = function(value, maxAbs)
    if type(value) ~= "string" then return nil end
    if not value:match("^[%-%+]?%d+%.?%d*$") and not value:match("^[%-%+]?%.%d+$") then
        return nil
    end
    local n = tonumber(value)
    if not n or n ~= n or n == math.huge or n == -math.huge then return nil end
    if math.abs(n) > (maxAbs or 1000000) then return nil end
    return n
end

M._crc32 = function(text)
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
    local tbl = M._track.crcTable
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
        M._track.crcTable = tbl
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

M._trackMapPath = function()
    local raw = nil
    pcall(function()
        if getMissionFilename then raw = getMissionFilename() end
    end)
    if (not raw or raw == "") and map and map.getMap then
        pcall(function()
            local md = map.getMap()
            if md then raw = md.path or md.name or md.levelName end
        end)
    end
    local s = tostring(raw or ""):lower():gsub("\\", "/")
    s = s:gsub("^%s+", ""):gsub("%s+$", "")
    if s == "" then return nil end
    local level = s:match("^/?levels/([%w_%.%-]+)") or s:match("^([%w_%.%-]+)$")
    if not level then return nil end
    return "/levels/" .. level .. "/info.json"
end

M._trackParse = function(text)
    if type(text) ~= "string" or #text == 0 or #text > 524288 then return nil end
    local d = {
        id = 0, race_id = "", map_path = "", map_fp = "", map_sig = "", algo = "",
        format = "", surface = "asphalt", name = "", client_build = "",
        radius = 15, length = nil, finish = nil, start = nil,
        route = {}, checkpoints = {},
    }
    local seenHeader, seenEnd = false, false
    local bad = false
    local body = text:gsub("\r\n", "\n"):gsub("\r", "\n")
    if body:sub(-1) == "\n" then body = body:sub(1, -2) end
    for raw in (body .. "\n"):gmatch("(.-)\n") do
        local line = raw:gsub("^%s+", ""):gsub("%s+$", "")
        if not bad and line ~= "" and line:sub(1, 1) ~= "#" then
            if not seenHeader then
                if line ~= "KETRK|1" then bad = true else seenHeader = true end
            elseif seenEnd then
                bad = true
            elseif line == "END" then
                seenEnd = true
            elseif line:sub(1, 2) == "P|" then
                local p = M._trackSplit(line, "|")
                if #p ~= 4 then bad = true else
                    local x = M._trackNum(p[2], 1000000)
                    local y = M._trackNum(p[3], 1000000)
                    local z = M._trackNum(p[4], 1000000)
                    if not x or not y or not z then bad = true
                    else d.route[#d.route + 1] = { x = x, y = y, z = z } end
                end
            elseif line:sub(1, 3) == "CP|" then
                local p = M._trackSplit(line, "|")
                if #p ~= 5 then bad = true else
                    local idx = tonumber(p[2])
                    local x = M._trackNum(p[3], 1000000)
                    local y = M._trackNum(p[4], 1000000)
                    local z = M._trackNum(p[5], 1000000)
                    if not idx or idx < 0 or idx > 1000000 or idx ~= math.floor(idx)
                        or not x or not y or not z then bad = true
                    else d.checkpoints[#d.checkpoints + 1] = { index = idx, x = x, y = y, z = z } end
                end
            elseif line:sub(1, 7) == "FINISH|" then
                local p = M._trackSplit(line, "|")
                if #p ~= 4 then bad = true else
                    local x = M._trackNum(p[2], 1000000)
                    local y = M._trackNum(p[3], 1000000)
                    local z = M._trackNum(p[4], 1000000)
                    if not x or not y or not z then bad = true
                    else d.finish = { x = x, y = y, z = z } end
                end
            elseif line:sub(1, 6) == "START|" then
                local p = M._trackSplit(line, "|")
                if #p ~= 4 then bad = true else
                    local x = M._trackNum(p[2], 1000000)
                    local y = M._trackNum(p[3], 1000000)
                    local z = M._trackNum(p[4], 1000000)
                    if not x or not y or not z then bad = true
                    else d.start = { x = x, y = y, z = z } end
                end
            elseif line:find("|", 1, true) then
                local key, value = line:match("^([^|]*)|(.*)$")
                value = value or ""
                if key == "ID" then
                    local n = tonumber(value:match("^%s*(.-)%s*$"))
                    if not n or n < 0 or n ~= math.floor(n) then bad = true else d.id = n end
                elseif key == "RACE_ID" then d.race_id = value:gsub("^%s+", ""):gsub("%s+$", "")
                elseif key == "MAP_PATH" then d.map_path = value:gsub("^%s+", ""):gsub("%s+$", "")
                elseif key == "MAP_FP" then d.map_fp = value:lower():gsub("%s+", "")
                elseif key == "MAP_SIG" then d.map_sig = value:lower():gsub("%s+", "")
                elseif key == "ALGO" then d.algo = value:gsub("^%s+", ""):gsub("%s+$", "")
                elseif key == "FORMAT" then d.format = value:lower():gsub("%s+", "")
                elseif key == "SURFACE" then d.surface = value:lower():gsub("%s+", "")
                elseif key == "NAME" then d.name = M._trackClean(value, 80)
                elseif key == "RADIUS" then
                    local n = M._trackNum(value:gsub("^%s+", ""):gsub("%s+$", ""), 150)
                    if not n then bad = true else d.radius = n end
                elseif key == "LENGTH" then
                    local n = M._trackNum(value:gsub("^%s+", ""):gsub("%s+$", ""), 1000000)
                    if not n then bad = true else d.length = n end
                elseif key == "CLIENT_BUILD" then d.client_build = M._trackClean(value, 80)
                end
            else
                bad = true
            end
        end
    end
    if bad or not seenHeader or not seenEnd then return nil end
    if #d.route < 2 or #d.route > 2000 or #d.checkpoints > 64 then return nil end
    if not d.finish or not d.start or not d.length then return nil end
    if d.map_path == "" or not d.map_path:match("^/levels/[%w_%.%-]+/info%.json$") then return nil end
    if d.algo ~= "ke-route-v1" then return nil end
    if not d.map_fp:match("^%x+$") or #d.map_fp < 8 or #d.map_fp > 64 then return nil end
    if not d.map_sig:match("^%x+$") or #d.map_sig < 8 or #d.map_sig > 64 then return nil end
    if d.race_id ~= "" and not d.race_id:match("^[%w_%.%-]+$") then return nil end
    local bounds = ({
        sprint = { 50, 30000 }, heat_final = { 50, 30000 },
        rally = { 100, 50000 }, ring = { 600, 2000 }, drag = { 150, 500 },
    })[d.format]
    if not bounds then return nil end
    local surfaces = { asphalt = true, gravel = true, mixed = true, dirt = true, snow = true }
    if not surfaces[d.surface] then return nil end
    if d.radius < 2 or d.radius > 150 then return nil end
    if d.length <= 0 then return nil end
    local closed = d.format == "ring"
    local total = 0
    for i = 2, #d.route do
        local a, b = d.route[i - 1], d.route[i]
        local dx, dy, dz = b.x - a.x, b.y - a.y, b.z - a.z
        total = total + math.sqrt(dx * dx + dy * dy + dz * dz)
    end
    if closed then
        local a, b = d.route[#d.route], d.route[1]
        local dx, dy, dz = b.x - a.x, b.y - a.y, b.z - a.z
        total = total + math.sqrt(dx * dx + dy * dy + dz * dz)
    end
    if total <= 0 or total < bounds[1] - 0.01 or total > bounds[2] + 0.01 then return nil end
    if math.abs(d.length - total) > math.max(50, 0.15 * total) then return nil end
    if closed then
        local dx = d.start.x - d.finish.x
        local dy = d.start.y - d.finish.y
        local dz = d.start.z - d.finish.z
        if math.sqrt(dx * dx + dy * dy + dz * dz) > 2.0 then return nil end
        local f0 = d.route[1]
        local fx, fy, fz = f0.x - d.finish.x, f0.y - d.finish.y, f0.z - d.finish.z
        if math.sqrt(fx * fx + fy * fy + fz * fz) > 30 then return nil end
        local pts = {}
        for i = 1, #d.route do
            local p = d.route[i]
            pts[#pts + 1] = vec3(p.x, p.y, p.z)
        end
        local a, b = pts[1], pts[#pts]
        if a:distance(b) > 0.5 then pts[#pts + 1] = vec3(a.x, a.y, a.z) end
        if not M._ringGeometryValid(pts) then return nil end
    elseif d.format == "drag" then
        local route = {}
        for i = 1, #d.route do
            local p = d.route[i]
            route[i] = { pos = vec3(p.x, p.y, p.z) }
        end
        local sp = vec3(d.start.x, d.start.y, d.start.z)
        local fp = vec3(d.finish.x, d.finish.y, d.finish.z)
        if M._dragRouteIssue(route, total, sp, fp, nil, nil) then return nil end
    end
    d.total_length = total
    return d
end

M._trackReset = function()
    if not M._track then return end
    M._track.race_id = nil
    M._track.incoming = nil
    M._track.ready = nil
    M._track.active = nil
    M._track.announced = false
    M._track.submitDoneRaceId = nil
end

function M.ke_track(raw)
    if type(raw) ~= "string" or raw == "" then return end
    local head = raw:sub(1, 2)
    if head == "H|" then
        local p = M._trackSplit(raw, "|")
        local raceId = p[2] or ""
        if not raceId:match("^[%w_%.%-]+$") or #raceId > 64 then return end
        -- A header for a new race invalidates the old cache even if the rest
        -- of this header is malformed; never apply the previous race track.
        local newRace = (M._track.race_id ~= raceId)
        if newRace then
            M._track.race_id = raceId
            M._track.ready = nil
            M._track.active = nil
            M._track.incoming = nil
            M._track.announced = false
            M._track.submitDoneRaceId = nil
        end
        if #p ~= 9 then return end
        local trackId = tonumber(p[3])
        local fmt = (p[4] or ""):lower()
        local surface = (p[5] or ""):lower()
        local algo = p[6] or ""
        local nParts = tonumber(p[7])
        local crc = (p[8] or ""):lower()
        local bytes = tonumber(p[9])
        if not trackId or trackId < 0 or trackId ~= math.floor(trackId) then return end
        local fmts = { sprint = true, rally = true, drag = true, ring = true, heat_final = true }
        local surfs = { asphalt = true, gravel = true, mixed = true, dirt = true, snow = true }
        if not fmts[fmt] or not surfs[surface] then return end
        if not nParts or nParts < 0 or nParts > 64 or nParts ~= math.floor(nParts) then return end
        if algo ~= "ke-route-v1" then return end
        if nParts == 0 then
            if trackId ~= 0 or bytes ~= 0 then return end
        else
            if not crc:match("^%x%x%x%x%x%x%x%x$") then return end
            if not bytes or bytes < 1 or bytes > 524288 or bytes ~= math.floor(bytes) then return end
        end
        if not newRace then
            M._track.ready = nil
            M._track.incoming = nil
        end
        -- A valid server header is a fresh submit context for this prepare.
        -- In `generate` the server never sends ke_track, so no context exists.
        M._track.announced = true
        if nParts == 0 then return end
        M._track.incoming = {
            race_id = raceId, parts = nParts, crc = crc, bytes = bytes,
            chunks = {}, received = 0, fmt = fmt, surface = surface,
            track_id = trackId, started = os.clock(),
        }
        return
    end
    if head == "C|" then
        local rid, rawIdx, lines = raw:match("^C|([^|]*)|([^|]*)|(.*)$")
        if not rid or type(lines) ~= "string" then return end
        local incoming = M._track.incoming
        if not incoming or incoming.race_id ~= rid or M._track.race_id ~= rid then return end
        local idx = tonumber(rawIdx)
        if not idx or idx < 0 or idx >= incoming.parts or idx ~= math.floor(idx) then return end
        if incoming.chunks[idx + 1] ~= nil then return end
        if #lines > 16384 then return end
        incoming.chunks[idx + 1] = lines
        incoming.received = incoming.received + 1
        if incoming.received < incoming.parts then return end
        M._track.incoming = nil
        local joined = table.concat(incoming.chunks, "~")
        local tokens = M._trackSplit(joined, "~")
        local canonical = table.concat(tokens, "\n") .. "\n"
        if #canonical ~= incoming.bytes then return end
        if string.format("%08x", M._crc32(canonical)) ~= incoming.crc then return end
        local parsed = M._trackParse(canonical)
        if not parsed then return end
        if parsed.format ~= incoming.fmt or parsed.surface ~= incoming.surface then return end
        parsed.race_id = rid
        parsed.track_id = incoming.track_id
        parsed.canonical = canonical
        M._track.ready = parsed
        if parsed.format == "ring" and not M._race.raceActive
            and M._preparedRaceId == rid and M._applyLiveRingTrack
            and M._applyLiveRingTrack(parsed) then
            M._track.ready = nil
            M._track.active = parsed
            M._track.submitDoneRaceId = rid
        end
        return
    end
end

M._trackValidateForPrepare = function(track, fmtKey, fx, fy, fz, sx, sy, sz, hasStart, radius, posTol)
    local function fail(reason)
        M._trackValidateReason = reason
        return false
    end
    M._trackValidateReason = nil
    if not track then return fail("no_track") end
    if track.algo ~= "ke-route-v1" then return fail("algo") end
    local mapped = (track.format == "heat_final") and "heatfinal" or track.format
    if fmtKey == "" or fmtKey ~= mapped then return fail("format") end
    if track.format == "rally" and (M._rallySurface == nil or track.surface ~= M._rallySurface) then
        return fail("surface")
    end
    local curMap = M._trackMapPath()
    if not curMap or curMap ~= track.map_path then return fail("map") end
    local tol = tonumber(posTol) or 2.0
    local dx, dy, dz = track.finish.x - fx, track.finish.y - fy, track.finish.z - fz
    if math.sqrt(dx * dx + dy * dy + dz * dz) > tol then return fail("finish") end
    -- The finish radius comes from ke_prepare (the applied config); the .trk
    -- RADIUS is validated by the parser (2..150) but must not reject a library
    -- track when the applied config changed finish_radius.
    if not hasStart then return fail("has_start") end
    local ex, ey, ez = track.start.x - sx, track.start.y - sy, track.start.z - sz
    if math.sqrt(ex * ex + ey * ey + ez * ez) > tol then return fail("start") end
    if track.format == "ring" then
        local total = tonumber(track.total_length) or tonumber(track.length) or 0
        if total < 600 - 0.01 or total > 2000 + 0.01 then return fail("ring_length") end
        if #(track.route or {}) < 4 then return fail("ring_route") end
        if M._ringOverlapIssue and M._ringOverlapIssue(track.route) then
            return fail("ring_overlap")
        end
    elseif track.format == "drag" then
        local hx, hy = track.finish.x - track.start.x, track.finish.y - track.start.y
        local hdist = math.sqrt(hx * hx + hy * hy)
        if hdist < 1 then return fail("drag_length") end
        if not M._dragRouteIssue(track.route, tonumber(track.total_length) or tonumber(track.length),
            vec3(track.start.x, track.start.y, track.start.z),
            vec3(track.finish.x, track.finish.y, track.finish.z), hx / hdist, hy / hdist) then
            return fail("drag_geometry")
        end
    elseif track.format == "sprint" or track.format == "heat_final" then
        if (tonumber(track.length) or 0) < 400 - 0.01 then return fail("length") end
    end
    return true
end

M._trackTakeForPrepare = function(fmtKey, fx, fy, fz, sx, sy, sz, hasStart, radius)
    if not M._track or not M._track.race_id then return nil end
    if not M._track.ready and M._track.incoming then
        -- Chunks still incomplete at prepare time are a timeout: drop them.
        M._track.incoming = nil
    end
    local ready = M._track.ready
    if ready then
        M._track.ready = nil
        if ready.race_id == M._track.race_id
            and M._trackValidateForPrepare(ready, fmtKey, fx, fy, fz, sx, sy, sz, hasStart, radius) then
            M._track.active = ready
            return ready
        end
        M._pickDiag("track_cache", tostring(M._trackValidateReason or "race_id"), tonumber(ready.race_id ~= M._track.race_id and 1 or 0),
            string.format("race=%s fmt=%s cached=%s expected=%s reason=%s",
                tostring(M._track.race_id), tostring(fmtKey), tostring(ready.format),
                tostring(fmtKey), tostring(M._trackValidateReason)))
        M._track.active = nil
        return nil
    end
    local active = M._track.active
    if active and active.race_id == M._track.race_id then
        if M._trackValidateForPrepare(active, fmtKey, fx, fy, fz, sx, sy, sz, hasStart, radius) then
            return active
        end
        M._pickDiag("track_cache", tostring(M._trackValidateReason or "rejected"), 0,
            string.format("race=%s fmt=%s active=%s reason=%s",
                tostring(M._track.race_id), tostring(fmtKey), tostring(active.format),
                tostring(M._trackValidateReason)))
        M._track.active = nil
    end
    return nil
end

M._trackApply = function(track)
    if not track or not track.route or #track.route < 2 then return nil end
    local closed = track.format == "ring"
    local points, route = {}, {}
    local total = 0
    for i = 1, #track.route do
        local p = track.route[i]
        local v = vec3(p.x, p.y, p.z)
        points[i] = v
        if i > 1 then total = total + v:distance(points[i - 1]) end
        route[i] = { pos = v, dist = total }
    end
    if closed then
        local closeD = points[#points]:distance(points[1])
        if closeD > 0.000001 then
            total = total + closeD
            local p1 = points[1]
            route[#route + 1] = { pos = vec3(p1.x, p1.y, p1.z), dist = total }
        end
    end
    if total <= 0 then return nil end
    clearCheckpoints()
    local cpRadius = (track.format == "rally") and 20 or 18
    for i = 1, math.min(#track.checkpoints, 64) do
        local cp = track.checkpoints[i]
        local pos = vec3(cp.x, cp.y, cp.z)
        local idx = math.max(1, math.min(#route, (tonumber(cp.index) or 0) + 1))
        local d = route[idx].dist or 0
        local a = pointAtDistance(route, math.max(0, d - 8)) or pos
        local b = pointAtDistance(route, math.min(total, d + 8)) or pos
        local vx, vy = b.x - a.x, b.y - a.y
        local l = math.sqrt(vx * vx + vy * vy)
        local dir = vec3(0, 1, 0)
        if l >= 0.01 then dir = vec3(vx / l, vy / l, 0) end
        M._race.checkpoints[#M._race.checkpoints + 1] = pos
        M._cpMeta[#M._race.checkpoints] = { pos = pos, dir = dir, routeDist = d, radius = cpRadius }
    end
    M._race.currentCpIdx = 1
    return route, total
end

-- Apply the server-authoritative ring route while the countdown is running.
-- Fresh ring races may build different local loops around the same finish;
-- the first submitted track is broadcast to everyone and replaces the local
-- geometry/checkpoints before GO.
M._applyLiveRingTrack = function(track)
    if not track or track.format ~= "ring" then return false end
    if M._race.raceActive or not M._race.finishPos then return false end
    if type(track.finish) ~= "table" or type(track.start) ~= "table" then return false end
    local expected = M._preparedFinish
    local ex = expected and expected.x or M._race.finishPos.x
    local ey = expected and expected.y or M._race.finishPos.y
    local ez = expected and expected.z or M._race.finishPos.z
    local er = expected and expected.radius or M._race.finishRadius
    if not M._trackValidateForPrepare(track, "ring", ex, ey, ez,
        track.start.x, track.start.y, track.start.z, true, er, 120) then
        return false
    end
    local route, total = M._trackApply(track)
    if not route or not total or total <= 0 then return false end
    M._race.finishPos = vec3(track.finish.x, track.finish.y, track.finish.z)
    -- The applied config owns finish_radius (ke_prepare); never replace it with
    -- the track file's RADIUS metadata.
    M._race.finishRadius = tonumber(er) or M._race.finishRadius
    local sp = vec3(track.start.x, track.start.y, track.start.z)
    M._racePath.route = route
    M._racePath.len = total
    M._racePath.startPos = sp
    M._racePath.finishLockedAt = 0
    M._racePath.lastAt = 0
    M._racePath.lastPos = vec3(sp.x, sp.y, sp.z)
    M._racePath.startAt = nil
    M._routeIdx = 2
    M._routeOffset = nil
    M._race.checkpointsEnabled = true
    if #M._race.checkpoints == 0 then M._generateRingCheckpoints(route, total) end
    if TriggerServerEvent then
        TriggerServerEvent("ke_cp_total", tostring(#M._race.checkpoints))
    end
    M._setFinishNormal(route, M._race.finishPos)
    local startDir = routeForwardDirection(sp, M._race.finishPos, route, 0, 1)
    if M._rt.pendingTeleport then
        M._rt.pendingTeleport.pos = vec3(M._race.finishPos.x, M._race.finishPos.y, M._race.finishPos.z)
        M._rt.pendingTeleport.routeDir = startDir
        M._rt.pendingTeleport.gridOpts = M._racePath.grid
        M._rt.pendingTeleport.force = true
        M._rt.teleportTimer = 0.4
        M._rt.teleportElapsed = 0
    elseif not M._race.raceActive then
        -- The first prepare's teleport already expired while the shared route
        -- arrived late: place the car on the updated grid slot before GO.
        M._rt.pendingTeleport = {
            pos = vec3(M._race.finishPos.x, M._race.finishPos.y, M._race.finishPos.z),
            dx = startDir.x, dy = startDir.y,
            slot = M._preparedSlot or 0,
            routeDir = startDir,
            gridOpts = M._racePath.grid,
            force = true,
        }
        M._rt.teleportTimer = 0.4
        M._rt.teleportElapsed = 0
    end
    M._updateActiveGpsTarget()
    return true
end

M._trackMakeSubmit = function(raceId, fmtKey, route, routeLen, sp, finishPos, finishRadius)
    if type(raceId) ~= "string" or not raceId:match("^[%w_%.%-]+$") or #raceId > 64 then return nil end
    local fmt = (fmtKey == "heatfinal") and "heat_final" or fmtKey
    local fmts = { sprint = true, rally = true, drag = true, ring = true, heat_final = true }
    if not fmts[fmt] then return nil end
    if not route or #route < 2 or not routeLen or routeLen <= 0 then return nil end
    if not sp or not finishPos then return nil end
    local closed = fmt == "ring"
    local surface = "asphalt"
    if fmt == "rally" then surface = (M._rallySurface == "asphalt") and "asphalt" or "gravel" end
    local function r2(v)
        if v >= 0 then return math.floor(v * 100 + 0.5) / 100 end
        return -math.floor(-v * 100 + 0.5) / 100
    end
    local pts = {}
    local function addPt(x, y, z)
        if x ~= x or y ~= y or z ~= z then return false end
        if math.abs(x) > 1000000 or math.abs(y) > 1000000 or math.abs(z) > 1000000 then return false end
        local last = pts[#pts]
        if last and math.abs(last.x - x) < 0.000001 and math.abs(last.y - y) < 0.000001
            and math.abs(last.z - z) < 0.000001 then return true end
        pts[#pts + 1] = { x = x, y = y, z = z }
        return true
    end
    for i = 1, #route do
        local p = route[i].pos
        if not p or not addPt(p.x, p.y, p.z) then return nil end
    end
    if closed and #pts > 1 then
        local a, b = pts[1], pts[#pts]
        if math.abs(a.x - b.x) < 0.000001 and math.abs(a.y - b.y) < 0.000001
            and math.abs(a.z - b.z) < 0.000001 then
            pts[#pts] = nil
        end
    end
    if #pts < 2 then return nil end
    local segs = {}
    local total = 0
    local function addSeg(a, b)
        local dx, dy, dz = b.x - a.x, b.y - a.y, b.z - a.z
        local l = math.sqrt(dx * dx + dy * dy + dz * dz)
        if l > 0 then
            segs[#segs + 1] = { a = a, b = b, len = l }
            total = total + l
        end
    end
    for i = 2, #pts do addSeg(pts[i - 1], pts[i]) end
    if closed then addSeg(pts[#pts], pts[1]) end
    if total <= 0 or #segs == 0 then return nil end
    local step, maxPoints = 8.0, 2000
    local intervals = math.max(1, math.ceil(total / step))
    local count
    if closed then
        intervals = math.max(3, math.min(intervals, maxPoints))
        count = intervals
    else
        count = math.min(intervals + 1, maxPoints)
    end
    if count < 2 then return nil end
    local samples = {}
    local segIndex, walked = 1, 0
    for k = 0, count - 1 do
        local target
        if closed then target = total * k / count else target = total * k / (count - 1) end
        while segIndex < #segs do
            local nextEnd = walked + segs[segIndex].len
            if target <= nextEnd + 1e-9 then break end
            walked = nextEnd
            segIndex = segIndex + 1
        end
        local seg = segs[segIndex]
        local localD = math.min(math.max(target - walked, 0), seg.len)
        local ratio = (seg.len > 0) and (localD / seg.len) or 0
        local x = seg.a.x + (seg.b.x - seg.a.x) * ratio
        local y = seg.a.y + (seg.b.y - seg.a.y) * ratio
        local z = seg.a.z + (seg.b.z - seg.a.z) * ratio
        if not closed and k == 0 then x, y, z = pts[1].x, pts[1].y, pts[1].z end
        if not closed and k == count - 1 then x, y, z = pts[#pts].x, pts[#pts].y, pts[#pts].z end
        samples[#samples + 1] = { x = r2(x), y = r2(y), z = r2(z) }
    end
    local sampledLen = 0
    for i = 2, #samples do
        local a, b = samples[i - 1], samples[i]
        local dx, dy, dz = b.x - a.x, b.y - a.y, b.z - a.z
        sampledLen = sampledLen + math.sqrt(dx * dx + dy * dy + dz * dz)
    end
    if closed and #samples > 1 then
        local a, b = samples[#samples], samples[1]
        local dx, dy, dz = b.x - a.x, b.y - a.y, b.z - a.z
        sampledLen = sampledLen + math.sqrt(dx * dx + dy * dy + dz * dz)
    end
    if sampledLen <= 0 then return nil end
    local bounds = ({
        sprint = { 50, 30000 }, heat_final = { 50, 30000 },
        rally = { 100, 50000 }, ring = { 600, 2000 }, drag = { 150, 500 },
    })[fmt]
    if not bounds or sampledLen < bounds[1] or sampledLen > bounds[2] then return nil end
    local lines = {
        "KETRK|1",
        "ID|0",
        "RACE_ID|" .. raceId,
        "MAP_PATH|" .. (M._trackMapPath() or ""),
        "MAP_FP|00000000",
        "MAP_SIG|00000000",
        "ALGO|ke-route-v1",
        "FORMAT|" .. fmt,
        "SURFACE|" .. surface,
        "NAME|",
        string.format("FINISH|%.2f|%.2f|%.2f", finishPos.x, finishPos.y, finishPos.z),
        string.format("START|%.2f|%.2f|%.2f", sp.x, sp.y, sp.z),
        string.format("RADIUS|%.2f", tonumber(finishRadius) or 15),
        string.format("LENGTH|%.2f", sampledLen),
        "CLIENT_BUILD|",
    }
    for _, p in ipairs(samples) do
        lines[#lines + 1] = string.format("P|%.2f|%.2f|%.2f", p.x, p.y, p.z)
    end
    for i = 1, math.min(#M._race.checkpoints, 64) do
        local cp = M._race.checkpoints[i]
        if cp then
            local bestIdx, bestD2 = 1, nil
            for k = 1, #samples do
                local s = samples[k]
                local dx, dy, dz = s.x - cp.x, s.y - cp.y, s.z - cp.z
                local d2 = dx * dx + dy * dy + dz * dz
                if not bestD2 or d2 < bestD2 then bestD2, bestIdx = d2, k end
            end
            lines[#lines + 1] = string.format("CP|%d|%.2f|%.2f|%.2f",
                bestIdx - 1, cp.x, cp.y, cp.z)
        end
    end
    lines[#lines + 1] = "END"
    return table.concat(lines, "\n") .. "\n", lines
end

M._trackSendSubmit = function(raceId, text, lines)
    if not TriggerServerEvent or type(text) ~= "string" or type(lines) ~= "table" then return false end
    if #text == 0 or #text > 524288 then return false end
    local chunks, cur = {}, ""
    for _, line in ipairs(lines) do
        if #line > 16384 or line:find("~", 1, true) then return false end
        local candidate = (cur == "") and line or (cur .. "~" .. line)
        if #candidate > 16384 then
            if cur == "" then return false end
            chunks[#chunks + 1] = cur
            if #chunks >= 64 then return false end
            cur = line
        else
            cur = candidate
        end
    end
    if cur ~= "" then chunks[#chunks + 1] = cur end
    if #chunks == 0 or #chunks > 64 then return false end
    local crc = string.format("%08x", M._crc32(text))
    local ok = pcall(function()
        TriggerServerEvent("ke_track_submit",
            string.format("H|%s|%d|%s|%d", raceId, #chunks, crc, #text))
        for i = 1, #chunks do
            TriggerServerEvent("ke_track_submit",
                "C|" .. raceId .. "|" .. tostring(i - 1) .. "|" .. chunks[i])
        end
    end)
    return ok
end

M._trackMaybeSubmit = function(fmtKey, route, routeLen, sp, finishPos, finishRadius)
    if not M._track then return end
    local raceId = M._track.race_id
    if type(raceId) ~= "string" or not raceId:match("^[%w_%.%-]+$") then return end
    if M._track.submitDoneRaceId == raceId then return end
    if not fmtKey or fmtKey == "" or fmtKey == "derby" then return end
    local text, lines = M._trackMakeSubmit(raceId, fmtKey, route, routeLen, sp, finishPos, finishRadius)
    if not text then return end
    if M._trackSendSubmit(raceId, text, lines) then
        M._track.submitDoneRaceId = raceId
    end
end

-- Drag route validation shared by ke_prepare and cached straight tracks.
M._dragRouteIssue = function(route, routeLen, sp, fPos, dx, dy)
    if not route or #route < 2 or not routeLen or routeLen <= 0 or not sp or not fPos then
        return "no_route"
    end
    local hx, hy = fPos.x - sp.x, fPos.y - sp.y
    local hdist = math.sqrt(hx * hx + hy * hy)
    local quarter = math.abs(hdist - 402.336) <= 15
    local eighth = math.abs(hdist - 201.168) <= 15
    if hdist < 50 then return "too_short" end
    if not quarter and not eighth then return "bad_length" end
    if math.abs((tonumber(routeLen) or 0) - hdist) > math.max(22, hdist * 0.12) then
        return "bad_route_length"
    end
    local ux, uy = hx / hdist, hy / hdist
    if dx and dy then
        local dl = math.sqrt(dx * dx + dy * dy)
        if dl > 0.01 then
            if (dx * ux + dy * uy) / dl < 0.7 then return "direction" end
        end
    end
    local p0 = route[1] and route[1].pos or nil
    local pn = route[#route] and route[#route].pos or nil
    if not p0 or not pn then return "no_route" end
    if p0:distance(sp) > 25 then return "start_endpoint" end
    if pn:distance(fPos) > 25 then return "finish_endpoint" end
    local maxLat = 0
    for i = 1, #route do
        local p = route[i].pos
        if p then
            local px, py = p.x - sp.x, p.y - sp.y
            local lat = math.abs(px * uy - py * ux)
            if lat > maxLat then maxLat = lat end
        end
    end
    if maxLat > 15 then return "not_straight" end
    local a, b = route[1].pos, route[2].pos
    local sx, sy = b.x - a.x, b.y - a.y
    local sl = math.sqrt(sx * sx + sy * sy)
    if sl < 0.01 or (sx * ux + sy * uy) / sl < 0.7 then return "direction" end
    return nil
end

local function onPrepare(rawData)
    if type(rawData) ~= "string" then return end
    local parts = {}
    for token in (rawData .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    local model = parts[1]
    if not model or model == "" or #parts < 26 then return end
    -- A fresh prepare (or recovery re-send) belongs to a new race: the
    -- previous race's track rating window is over.
    if M._hideTrackVote then M._hideTrackVote() end
    -- The picker belongs to the phase before the start: a fresh prepare
    -- closes the choice window instead of leaving it on screen.
    if M._hideCarPick then M._hideCarPick() end
    if M._hideCarVote then M._hideCarVote() end
    -- Duels never use the cached track library: drop any previous race context
    -- and build the short straight route locally from the prepare payload.
    if M._raceFormatKey == "duel" then
        if M._trackReset then M._trackReset() end
        M._duelInviteHud = { show = false }
        if M._duelEmit then M._duelEmit("KunetskaDuelInvite", { show = false }) end
    end
    -- Without a fresh server ke_track header for this prepare there is no
    -- submit context: drop the previous race's track (generate / no cache).
    if M._track then
        if not M._track.announced then M._trackReset() end
        M._track.announced = false
    end
    -- New prepare or recovery re-send: never carry a temporary ghost window
    -- from the previous race attempt into the grid.
    if M._clearGhost then M._clearGhost() end
    -- A recovery ke_prepare can arrive while the race is already running.
    local wasRacing = M._race.raceActive
    local cfg = parts[2]
    local seed = tonumber(parts[3]) or 1
    local carName = parts[4] or model
    local fx = tonumber(parts[5]) or 0
    local fy = tonumber(parts[6]) or 0
    local fz = tonumber(parts[7]) or 0
    local radius = tonumber(parts[8]) or 15
    M._preparedFinish = { x = fx, y = fy, z = fz, radius = radius }
    local mode = parts[10] or "race"

    local hasStart = (parts[11] == "1")
    local sx = tonumber(parts[12]) or 0
    local sy = tonumber(parts[13]) or 0
    local sz = tonumber(parts[14]) or 0
    local dx = tonumber(parts[15]) or 0
    local dy = tonumber(parts[16]) or 1
    local slot = tonumber(parts[17]) or 0
    M._preparedSlot = slot
    local bomzhFilter = (parts[18] ~= "0")
    -- A recovery ke_prepare can arrive after the roulette already picked the
    -- paint. Keep that paint for the same race instead of rolling a new colour.
    local samePreparedRace = (M._prepareSeed == seed and M._carPaint ~= nil)
    M._prepareSeed = seed
    M._race.collisionMode = (parts[19] ~= nil and parts[19] ~= "") and parts[19] or "off"
    local rawPu = parts[20] or "arcade"
    dnfOnBroken = (parts[21] ~= "0")
    local isDerbyPrepare = (mode == "derby" or M._raceFormatKey == "derby")
    M._race.checkpointsEnabled = (parts[22] == "1") and not isDerbyPrepare
    -- Required parts[24]/[25] carry the auto-DNF delay and whether a complete
    -- mechanical breakdown makes the next repair free.
    local rawAutoDnf = tostring(parts[24]):lower()
    if rawAutoDnf ~= "0" and rawAutoDnf ~= "5" and rawAutoDnf ~= "10"
        and rawAutoDnf ~= "15" and rawAutoDnf ~= "off" then
        rawAutoDnf = "10"
    end
    M._autoDnfDelay = rawAutoDnf
    M._freeMechRepair = (parts[25] ~= "0")
    -- Required part 26: total laps for the ring format (2..5).
    local ringLapsRaw = tonumber(parts[26])
    local ringLaps = ringLapsRaw and math.max(2, math.min(5, math.floor(ringLapsRaw))) or 3
    local ringMode = (M._raceFormatKey == "ring")
    M._ringActive = ringMode
    M._ringLaps = ringLaps
    M._ringLap = 1
    M._ringCooldown = 0
    M._ringLapStart = nil
    M._ringLastLap = nil
    M._ringBestLap = nil
    -- A re-sent ke_prepare during an active race/recovery must not hand out a
    -- fresh reset: only the initial prepare clears transient race state
    -- (repair start chances, debuffs, shield, crash counters).
    if not wasRacing then
        resetRaceTransientState()
    else
        -- Recovery while a mystery wheel is still spinning: stop the sound and
        -- hide the widget, otherwise it keeps playing into the restarted race.
        if M._cancelMysteryWheel then M._cancelMysteryWheel() end
    end
    if rawPu == "0" or rawPu == "off" then M._race.powerupMode = "off"
    elseif rawPu == "hardcore" then M._race.powerupMode = "hardcore"
    elseif rawPu == "mixed" then M._race.powerupMode = "mixed"
    elseif rawPu == "mystery" then M._race.powerupMode = "mystery"
    elseif rawPu == "abilities" then M._race.powerupMode = "abilities"
    else M._race.powerupMode = "arcade" end

    M._race.lastPreparedMode = mode
    M._race.derbyMode = (mode == "derby")
    M._race.localFinished = false
    M._race.finishFreeze = false
    M._cpPrevPos = nil
    M._cpDiagLogged = nil
    local prepareSeed = tonumber(parts[3])
    -- A playlist added while the game is running is picked up on the next race.
    M._audio.getRaceMusicFiles(true)
    -- Same seed during recovery: keep the soundtrack running instead of
    -- stopping it with no later GO to restart it.
    if not (wasRacing and raceMusic.active and prepareSeed ~= nil
        and prepareSeed == raceMusic.seed) then
        M._audio.stopRaceMusic()
    end
    raceMusic.seed = prepareSeed or raceMusic.seed
    M._pushRaceResult(false)
    M._pushRaceCountdown(nil, false)
    -- Ready-check belongs to the phase before the start: a fresh prepare (or a
    -- recovery re-send) closes the vote window instead of leaving it on screen.
    if M._hideReadyCheck then M._hideReadyCheck() end
    if M._emitFairnessReset then M._emitFairnessReset(0, 0, "") end
    if M._clearFairnessViolationHud then M._clearFairnessViolationHud() end
    if M._clearOffRoute then M._clearOffRoute() end
    M._recoverReadyAt = nil
    M._recoverReqAt = nil
    M._recoverUntil = nil
    if M._requestFairnessConfig then M._requestFairnessConfig() end
    local chosenCfg = pickDeterministicConfig(model, cfg, seed, bomzhFilter)
    -- Fresh race: reset accumulated boost charges and drop stale balance state.
    M._balance = nil
    M._resetBoost(true)
    M._dynastyTrackEventId = nil
    if M._hideRouletteHud then M._hideRouletteHud() end
    M._pendingSpawn = nil
    M._rouletteDone = nil
    M._rouletteSpawnDeadline = nil
    M._repairDebounceAt = nil
    M._finishLockToastAt = nil
    -- New race: allow one cut report and one ke_arrived again.
    M._cutReported = nil
    M._arrivedSent = nil
    M._localDisq = nil
    if not M._mysteryBag or M._mysteryBagSeed ~= seed then
        -- Per-player random order: a shared race seed made every player's
        -- first mystery orb give the same effect. Cross-player penalties below
        -- keep one player's effect from landing on everyone else at once.
        local localSeed = math.floor((os.time() or 0) * 1000 + (os.clock() or 0) * 100000)
            + (tonumber(seed) or 0)
        M._mysteryBag = M._mysteryBagForSeed(localSeed)
        M._mysteryBagSeed = seed
        M._mysteryRecent = {}
        M._mysteryPenalty = {}
    end
    if M._repairChancesSeed ~= seed then
        -- A duplicate/recovery prepare with the same seed must not hand back
        -- reset chances that were already used at the start line.
        M._repairChancesSeed = seed
        M._repairStartChances = 0
    end
    if not wasRacing then
        M._fieldRepairAt = nil
        M._fieldRepairVel = nil
    end
    if (mode == "race" or mode == "derby") and M._roulette and #(M._roulette.models or {}) > 0 then
        -- Roulette race: repaint the car to the colour this player landed on
        -- and hand the full spin list to the HUD so it can animate it.
        local pr, pg, pb
        if samePreparedRace then
            pr, pg, pb = M._carPaint.x, M._carPaint.y, M._carPaint.z
        else
            pr = math.random(5, 95) / 100
            pg = math.random(5, 95) / 100
            pb = math.random(5, 95) / 100
            M._carPaint = { x = pr, y = pg, z = pb }
        end
        -- Spawn only after the HUD roulette finishes (or after the timeout
        -- below if the HUD app is missing).
        M._pendingSpawn = { model = model, cfg = chosenCfg, paint = M._carPaint }
        M._rouletteDone = nil
        local cd = tonumber(M._roulette.cd) or 10
        local anim = math.max(1.0, math.min(4.8, cd - 4))
        M._rouletteSpawnDeadline = os.clock() + anim + 1.2
        local displayCfg = M._configDisplayName(model, chosenCfg)
        local hudConfigs = {}
        for i, cfgKey in ipairs(M._roulette.configs or {}) do
            hudConfigs[i] = M._configDisplayName(model, cfgKey)
        end
        if M.modulesHud then
            M._rouletteHud = {
                models = M._roulette.models,
                configs = hudConfigs,
                model = tostring(carName or model),
                config = displayCfg,
                color = string.format("#%02X%02X%02X", math.floor(pr * 255), math.floor(pg * 255), math.floor(pb * 255)),
                countdown = M._roulette.cd or 0,
            }
            M._rouletteHudSentAt = os.clock()
            M._rouletteHudResent = nil
            pcall(function()
                if not (guihooks and guihooks.trigger) then return end
                guihooks.trigger("KunetskaRaceRoulette", M._rouletteHud)
            end)
        else
            M._rouletteHud = nil
        end
        M._roulette = nil
    else
        -- Roll mode or no roulette data: never let stale spin data leak on.
        M._roulette = nil
        -- Keep the roulette colour on a duplicate/recovery prepare for the
        -- same race; a genuinely new race falls back to a fresh random paint.
        M._spawnOrReplaceCar(model, chosenCfg, samePreparedRace and M._carPaint or nil)
    end

    if mode == "race" or mode == "derby" then
        local hp = configPowerHp(model, chosenCfg)
        local cls = powerClassForHp(hp)
        M._race.raceIntro = {
            name = tostring(carName or model),
            hp = hp,
            classKey = cls.key,
            classLabel = cls.label,
            modeLabel = (mode == "derby") and L("ДЕРБИ", "DERBY")
                or ((M._raceFormatKey == "duel") and L("ДУЭЛЬ", "DUEL") or L("ЗАЕЗД", "RACE")),
        }
        M._race.raceIntroVisible = true
        pushRaceIntro()
    else
        hideRaceIntro()
    end

    if mode == "race" or mode == "derby" then
        local cachedTrack = nil
        if mode == "race" and M._raceFormatKey ~= "duel" then
            cachedTrack = M._trackTakeForPrepare(M._raceFormatKey, fx, fy, fz, sx, sy, sz, hasStart, radius)
        end
        local cachedOk = false
        local cachedRoute, cachedLen = nil, 0
        if cachedTrack then
            local okApply, r, l = pcall(M._trackApply, cachedTrack)
            if okApply and r and l and #r >= 2 and l > 0 then
                cachedRoute, cachedLen = r, l
                cachedOk = true
            else
                M._track.active = nil
            end
        end
        M._race.finishPos = cachedOk and vec3(cachedTrack.finish.x, cachedTrack.finish.y, cachedTrack.finish.z)
            or vec3(fx, fy, fz)
        -- The applied config owns finish_radius: ke_prepare carries the radius
        -- to use, while the cached track's RADIUS is only metadata.
        M._race.finishRadius = radius
        local roadGrid, roadCell = M._buildRoadGrid(64)
        if not cachedOk then
            -- Repair a finish left over from another map (or a floating spawn POI)
            -- before the route and the checkpoints are derived from it. Drag and
            -- duel pick the finish for an exact road edge/straight: a horizontal
            -- snap would move it to another level/road.
            local snapOk = M._raceFormatKey ~= "drag" and M._raceFormatKey ~= "duel"
            if snapOk then
                local snappedFinish, finishMoved = M._snapToRoad(roadGrid, roadCell, M._race.finishPos, 100, 15)
                if finishMoved then
                    M._race.finishPos = snappedFinish
                    M._pickDiag("finish", "snapped to road", 0, string.format(
                        "old=%.1f,%.1f,%.1f new=%.1f,%.1f,%.1f",
                        fx, fy, fz, M._race.finishPos.x, M._race.finishPos.y, M._race.finishPos.z))
                    M._showToast(L("Финиш был в воздухе — перенёс на ближайшую дорогу.",
                        "The finish was airborne — moved it to the nearest road."),
                        L("Похоже, точка осталась от другой карты.", "The point was probably left over from another map."),
                        "warning", 6)
                end
            end
        end
        M._race.raceActive = false
        M._race.raceGoTime = 0
        local sp
        if cachedOk then
            if ringMode then
                sp = M._race.finishPos
                M._race.checkpointsEnabled = true
            else
                sp = vec3(cachedTrack.start.x, cachedTrack.start.y, cachedTrack.start.z)
            end
        else
            sp = hasStart and vec3(sx, sy, sz) or getOriginPos()
            if ringMode then
                -- Ring: start and finish share one point; the route is a closed
                -- loop built from the road graph around the finish.
                sp = M._race.finishPos
                M._race.checkpointsEnabled = true
            end
        end
        M._racePath.startPos = sp
        M._racePath.finishLockedAt = 0
        M._racePath.roadGrid = roadGrid
        M._racePath.roadCell = roadCell
        M._racePath.roadSegGrid, M._racePath.roadSegCell = M._buildRoadSegGrid(64)
        -- Resolve the road route when the start grid or CP/powerup layout
        -- needs it: the first segment is the authoritative start heading.
        local needRoute = hasStart or M._race.checkpointsEnabled or M._race.powerupMode ~= "off" or mode == "race"
        local route, routeLen = nil, 0
        if cachedOk then
            route, routeLen = cachedRoute, cachedLen
            if ringMode then
                route.finishPos = M._race.finishPos
                route.shifted = false
            end
        elseif ringMode then
            local ringRoute, ringLen = M._buildRingRoute(M._race.finishPos)
            if not ringRoute then
                -- No simple closed loop: never fake a ring with an out-and-back
                -- or an off-road square. Tell the server and stop cleanly.
                M._ringActive = false
                M._race.checkpointsEnabled = false
                if TriggerServerEvent then TriggerServerEvent("ke_ring_unavailable", "") end
                M._showToast(L("Кольцо недоступно", "Ring unavailable"),
                    L("На карте нет простой замкнутой петли 600–2000 м. Заезд отменяется.",
                        "The map has no simple 600–2000 m closed loop. The race is cancelled."),
                    "warning", 6)
                M._pickDiag("ring", "no simple loop", 0)
                hideRaceIntro()
                M._clearMarkers()
                return
            end
            route, routeLen = ringRoute, ringLen
            if ringRoute.finishPos then
                M._race.finishPos = ringRoute.finishPos
                sp = M._race.finishPos
                M._racePath.startPos = sp
            end
            if ringRoute.shifted then
                M._showToast(L("Старт сдвинут на прямую", "Start moved to a straight"),
                    L("Линия старта/финиша перенесена на 50–100 м вдоль петли.",
                        "The start/finish line moved 50–100 m along the loop."), "info", 5)
            end
        elseif needRoute then
            route, routeLen = buildRoutePath(sp, M._race.finishPos)
        end
        local fmtKey = M._raceFormatKey
        if fmtKey == "derby" then M._race.checkpointsEnabled = false end
        if fmtKey == "sprint" or fmtKey == "heatfinal" then
            local straight = sp:distance(M._race.finishPos)
            local hasRoute = route ~= nil and #route >= 2 and (tonumber(routeLen) or 0) > 0
            local minLen = ((configPowerHp(model, chosenCfg) or 0) >= 500) and 500 or 400
            local rp = core_groundMarkers and core_groundMarkers.routePlanner
            local plannerAvailable = rp ~= nil and rp.setupPathMulti ~= nil
            local effective = hasRoute and routeLen or straight
            local overlap = (not cachedOk and hasRoute)
                and M._routeSelfOverlapIssue(route, routeLen) or nil
            if overlap or (not hasRoute and plannerAvailable) or effective < minLen then
                if TriggerServerEvent then
                    TriggerServerEvent("ke_sprint_unavailable",
                        string.format("%.0f|%d", hasRoute and effective or 0, minLen))
                end
                local detail
                if overlap then
                    detail = L("Трасса идёт туда-обратно по одной дороге — нужен другой маршрут.",
                        "The route doubles back along the same road — need another one.")
                elseif not hasRoute and plannerAvailable then
                    detail = L("Не удалось построить маршрут до финиша.",
                        "The route to the finish could not be built.")
                else
                    detail = string.format(L("Трасса короче минимальной длины: %.0f м (нужно %d м).",
                        "Track is too short: %.0f m (need %d m)."), effective, minLen)
                end
                M._showToast(L("Спринт отменён", "Sprint cancelled"), detail, "warning", 6)
                M._pickDiag("sprint",
                    overlap and "self overlap"
                        or ((not hasRoute and plannerAvailable) and "no route" or "track too short"),
                    0, overlap or string.format("%.0f<%d", hasRoute and effective or 0, minLen))
                hideRaceIntro()
                M._clearMarkers()
                return
            end
        elseif fmtKey == "drag" then
            local dragIssue = M._dragRouteIssue(route, routeLen, sp, M._race.finishPos, dx, dy)
            if dragIssue then
                if TriggerServerEvent then TriggerServerEvent("ke_drag_unavailable", tostring(dragIssue)) end
                M._showToast(L("Драг отменён", "Drag cancelled"),
                    L("Прямая не прошла проверку маршрута: ", "The straight failed route validation: ")
                        .. tostring(dragIssue), "warning", 6)
                M._pickDiag("drag", "route rejected", 0, tostring(dragIssue))
                hideRaceIntro()
                M._clearMarkers()
                return
            end
        elseif not cachedOk and fmtKey == "rally" then
            local why = M._rallyStageIssue(sp, M._race.finishPos, route, routeLen)
            if why then
                if TriggerServerEvent then TriggerServerEvent("ke_rally_unavailable", tostring(why)) end
                M._showToast(L("Ралли отменено", "Rally cancelled"),
                    L("Этап не прошёл проверку длины/финиша/покрытия: ",
                        "Stage failed length/finish/surface check: ") .. tostring(why),
                    "warning", 6)
                M._pickDiag("rally", "stage rejected", 0, tostring(why))
                hideRaceIntro()
                M._clearMarkers()
                return
            end
            local targetLo = (M._rallySurface == "asphalt") and 2000 or 1500
            local targetHi = (M._rallySurface == "asphalt") and 5000 or 4000
            if routeLen < targetLo or routeLen > targetHi then
                M._showToast(L("Длина ралли вне цели", "Rally length outside target"),
                    string.format(L("%.0f м: цель %d–%d м.", "%.0f m: target %d–%d m."),
                        routeLen, targetLo, targetHi), "warning", 5)
            end
        end
        M._racePath.route = route
        M._racePath.len = routeLen or 0
        M._racePath.lastAt = nil
        M._racePath.lastPos = nil
        M._racePath.startAt = nil
        M._setFinishNormal(route, M._race.finishPos)
        if M._raceFormatKey == "duel" or M._raceFormatKey == "drag"
            or (M._raceFormatKey == "derby" and (hasStart or (route and #route >= 2))) then
            -- The route planner may snap a mid-edge duel/drag finish past a
            -- long edge and return a reversed final tail. The explicit
            -- start->finish direction from the server is authoritative: it
            -- keeps the start behind the finish plane instead of triggering
            -- an instant finish right after GO.
            local dn = vec3(dx, dy, 0)
            if dn:length() < 0.01 then
                dn = M._race.finishPos - sp
                dn.z = 0
            end
            if dn:length() >= 0.01 then
                dn:normalize()
                M._racePath.finishNormal = dn
                M._racePath.finishHalfWidth = 13
                M._racePath.finishDz = 4.5
            end
        end
        M._routeIdx = 2
        if ringMode then
            -- The grid sits behind the start line on the closing segment of
            -- the loop. Anchor route matching at the start (distance 0) so the
            -- first update cannot latch onto the end of the route and skip the
            -- first checkpoints on a compact loop.
            M._racePath.lastAt = 0
            M._racePath.lastPos = vec3(sp.x, sp.y, sp.z)
        end
        M._racePath.grid = M._gridOptions(model, chosenCfg, M._raceFormatKey == "drag",
            be and be:getPlayerVehicle(0), nearestRoadHalfWidth(sp))
        local startDir = routeForwardDirection(sp, M._race.finishPos, route, dx, dy)
        if M._raceFormatKey == "duel" or M._raceFormatKey == "drag" then
            local sd = vec3(dx, dy, 0)
            if sd:length() < 0.01 then
                sd = M._race.finishPos - sp
                sd.z = 0
            end
            if sd:length() >= 0.01 then
                sd:normalize()
                startDir = sd
            end
        end
        if hasStart then
            M._rt.pendingTeleport = {
                pos = ringMode and M._race.finishPos or vec3(sx, sy, sz),
                dx = dx,
                dy = dy,
                slot = slot,
                routeDir = startDir,
                gridOpts = M._racePath.grid,
                -- Duel/drag/ring always place every car on its computed slot:
                -- a car within 35 m of the finish/start line must not stay in
                -- front of it or hold a random old heading.
                force = (M._raceFormatKey == "duel") or (M._raceFormatKey == "drag") or ringMode,
            }
            M._rt.teleportTimer = 1.2
            M._rt.teleportElapsed = 0
        else
            M._rt.pendingTeleport = nil
        end
        if cachedOk and ringMode and #M._race.checkpoints == 0 then
            -- Library ring tracks saved without CP entries must not run with
            -- an empty checkpoint list: generate the lap checkpoints locally.
            M._generateRingCheckpoints(route, routeLen)
        end
        if M._race.checkpointsEnabled then
            if cachedOk then
                -- M._trackApply already restored checkpoints and M._cpMeta.
            elseif ringMode then
                M._generateRingCheckpoints(route, routeLen)
            else
                -- Checkpoints come from the route polyline or road nodes, so they
                -- are already on the road. Re-snapping them to a nearby map node
                -- could jump a checkpoint onto another road level/road behind.
                local finishPos = M._race.finishPos
                generateCheckpoints(sp, finishPos, seed, route, routeLen)
            end
        else
            clearCheckpoints()
        end
        do
            local source = "none"
            if cachedOk then source = "cached"
            elseif route and #route >= 2 and routeLen > 0 then source = "local_route"
            elseif sp and M._race.finishPos then source = "straight" end
            M._routeSource = source
            M._pickDiag("prepare", source, #M._race.checkpoints,
                string.format("len=%.1f cpFlag=%s fmt=%s cached=%s route=%s",
                    tonumber(routeLen) or 0, tostring(M._race.checkpointsEnabled), tostring(fmtKey),
                    tostring(cachedOk), tostring(route ~= nil)))
        end
        -- The server needs the checkpoint count to reject a finish that skips
        -- the checkpoints; 0 also tells it that this race has none. Duels have
        -- no checkpoints at all, so they skip the packet.
        if TriggerServerEvent and M._raceFormatKey ~= "duel" then
            TriggerServerEvent("ke_cp_total", tostring(M._race.checkpointsEnabled and #M._race.checkpoints or 0))
        end
        if not cachedOk and fmtKey ~= "duel" then
            M._trackMaybeSubmit(fmtKey, route, routeLen, sp, M._race.finishPos, M._race.finishRadius)
        end
        M._preparedRaceId = (M._track and M._track.race_id) or nil
        M._updateActiveGpsTarget()
        M._race.preStartFreeze = true
        M._setVehicleFreeze(true)
        -- Drop leftover state from the lobby (fire, jokes, shield, night track).
        clearPowerups()
        M._audio.stopNightTrack()
        M._race.pendingSwap = nil
        -- Dashboard "Track mode": sphere modes keep the classic pickups,
        -- "abilities" gives class abilities in the HUD with no spheres, and
        -- "off" disables both.
        if M._race.powerupMode ~= "off" and M._race.powerupMode ~= "abilities" then
            M._race.powerupSeed = ringMode and seed or nil
            generatePowerupsAlongRoute(sp, M._race.finishPos, seed, M._race.powerupMode, route, routeLen, M._race.derbyMode, ringMode and 1 or nil)
        else
            M._race.powerupSeed = nil
            clearPowerups()
        end
        M._audio.playEventSound("prepare")
        -- Required part 23: exact repair mode (allow|penalty|freeze5|
        -- checkpoint|disq).
        local repairMode = parts[23]
        local repTxt
        if repairMode == "allow" then
            repTxt = L("Ремонт разрешён", "Repairs allowed")
        elseif repairMode == "penalty" then
            repTxt = L("Ремонт разрешён, но со штрафом", "Repairs allowed, but with a penalty")
        elseif repairMode == "freeze5" then
            repTxt = L("Ремонт разрешён, но заморозит на 5 сек", "Repairs allowed, but will freeze you for 5 sec")
        elseif repairMode == "checkpoint" then
            repTxt = L("Ремонт вернёт на последний чекпоинт", "Repairs will return you to the last checkpoint")
        else
            repTxt = L("Ремонт ЗАПРЕЩЁН!", "Repairs FORBIDDEN!")
        end
        if ringMode then
            M._showMsg(L("Кольцо! Кругов: ", "Ring! Laps: ") .. tostring(ringLaps) .. " | " .. repTxt, 5)
            M._emitRingHud(M._ringHudPayload(1, ringLaps, 0, nil, nil, false, false))
        else
            M._showMsg(L("Заезд! Тачка: ", "Race! Car: ") .. tostring(carName) .. " | " .. repTxt, 5)
            M._emitRingHud({ show = false })
        end
        queueLeaderboardHud(true)
    else
        M._clearMarkers()
        M._audio.playEventSound("prepare")
        M._showMsg(L("Рулетка! Всем выпало: ", "Roulette! Everyone got: ") .. tostring(carName), 5)
    end
end

local function onCountdown(val)
    if not M._race.finishPos then return end
    if val == "GO" then
        M._rt.pendingTeleport = nil
        M._cpPrevPos = nil
        if not M._race.finishPos then
            -- Joined during the countdown without ke_prepare: there is no
            -- route to drive, so do not enter race mode.
            hideRaceIntro()
            M._pushRaceCountdown(nil, false)
            return
        end
        M._race.preStartFreeze = false
        M._setVehicleFreeze(false)
        -- GO unfreezes the grid: a new race attempt may report its finish.
        M._arrivedSent = nil
        M._audio.playEventSound("go")
        M._race.raceActive = true
        M._race.raceGoTime = 0
        if M._ghostAll then M._ghostAll(M._ghostSeconds or 12) end
        if M.requestAbilities then M.requestAbilities() end
        -- Roulette HUD has done its job once the race is live.
        M._rouletteHud = nil
        M._rouletteHudSentAt = nil
        M._rouletteHudResent = nil
        M._rt.lastVel = nil
        M._rt.raceDistance = 0
        M._rt.lastDistancePos = nil
        nextDebuffDistance = 1000 + math.random(0, 400)
        M._updateActiveGpsTarget()
        if M._ringActive then
            -- Re-anchor ring progress at the start line on GO. The grid is
            -- behind the line on the closing segment, and the next segment
            -- must be the outgoing first leg of the lap.
            M._racePath.lastAt = 0
            local startP = M._racePath.startPos
                or (M._racePath.route and M._racePath.route[1] and M._racePath.route[1].pos)
            M._racePath.lastPos = startP and vec3(startP.x, startP.y, startP.z) or nil
            M._routeIdx = 2
            local ringTotal = math.max(2, math.min(5, math.floor(tonumber(M._ringLaps) or 3)))
            local ringLapNow = math.max(1, math.min(ringTotal, math.floor(tonumber(M._ringLap) or 1)))
            M._ringLapStart = os.clock()
            M._ringLastLap = nil
            M._ringBestLap = nil
            M._emitRingHud(M._ringHudPayload(ringLapNow, ringTotal, 0, nil, nil, false, true))
            M._showMsg(L("ПОГНАЛИ! Кольцо: " .. tostring(M._ringLaps or 3) .. " кр., чекпоинты по кругу!",
                "GO! Ring: " .. tostring(M._ringLaps or 3) .. " laps, checkpoints around the loop!"), 4)
        elseif M._race.checkpointsEnabled then
            M._showMsg(L("ПОГНАЛИ! Следующий чекпоинт на синем луче!", "GO! The next checkpoint is on the blue beam!"), 4)
        else
            M._showMsg(L("ПОГНАЛИ! Едем к зелёному лучу!", "GO! Head for the green beam!"), 4)
        end
        hideRaceIntro()
        M._pushRaceCountdown("GO")
        if M._race.lastPreparedMode == "race" or M._race.lastPreparedMode == "derby" then
            M._audio.startRaceMusic(raceMusic.seed)
        end
    else
        local remaining = tonumber(val)
        M._audio.playEventSound("countdown")
        if remaining and remaining <= 3 then
            -- Last three seconds: replace the intro card with a big countdown.
            hideRaceIntro()
            M._pushRaceCountdown(tostring(remaining))
        else
            -- Re-send every tick: the HUD app may have mounted after ke_prepare.
            if M._race.raceIntroVisible then pushRaceIntro() end
            M._showMsg(L("Старт через ", "Start in ") .. tostring(val) .. "...", 1.2)
        end
    end
end

local function onStop(reason)
    -- A solo mission outlives the race: ke_stop only tears down the race.
    if M._hideRouletteHud then M._hideRouletteHud() end
    M._clearMarkers()
    M._rouletteHud = nil
    M._rouletteHudSentAt = nil
    M._rouletteHudResent = nil
    if M._hideCarPick then M._hideCarPick() end
    if M._hideCarVote then M._hideCarVote() end
    -- Race over: the once-per-race cut report and finish guards start fresh.
    M._cutReported = nil
    M._arrivedSent = nil
    M._localDisq = nil
    M._audio.stopRaceMusic()
    hideRaceIntro()
    M._pushRaceCountdown(nil, false)
    if M._emitFairnessReset then M._emitFairnessReset(0, 0, "") end
    if M._clearFairnessViolationHud then M._clearFairnessViolationHud() end
    if M._clearOffRoute then M._clearOffRoute() end
    M._recoverReadyAt = nil
    M._recoverReqAt = nil
    M._recoverUntil = nil
    -- A proposal belongs to the idle lobby; drop it when a race stops.
    if M._emitRaceProposal then M._emitRaceProposal(false) end
    if M._emitMapVote then M._emitMapVote(false) end
    M._duelInviteHud = { show = false }
    if M._duelEmit then M._duelEmit("KunetskaDuelInvite", { show = false }) end
    if M.hideAbilities then M.hideAbilities() end
    -- ke_stop ends any phase that could still own a ready-check panel.
    if M._hideReadyCheck then M._hideReadyCheck() end
    -- Keep the final standings on screen if the local player had finished;
    -- only clear them when the race stops before that. The track name stays
    -- for the finished-results overlay and is replaced by the next race.
    if M._raceFormatKey == "duel" or not M._race.localFinished then
        if M._setRaceTrackLabel then M._setRaceTrackLabel("") end
        M._pushRaceResult(false)
    end
    if ((M._mission and M._mission.active) or (M._bus and M._bus.active))
        and M._updateActiveGpsTarget then
        pcall(M._updateActiveGpsTarget)
    end
    if reason and reason ~= "" then
        M._showMsg(tostring(reason), 5)
    end
end

local function onDisq(reason)
    M._clearMarkers()
    M._localDisq = true
    M._arrivedSent = nil
    M._audio.stopRaceMusic()
    hideRaceIntro()
    M._pushRaceCountdown(nil, false)
    if M._clearFairnessViolationHud then M._clearFairnessViolationHud() end
    if M._clearOffRoute then M._clearOffRoute() end
    if not M._race.localFinished then
        M._pushRaceResult(false)
    end
    M._audio.playEventSound("disq")
    M._showToast(L("ДИСКВАЛИФИКАЦИЯ", "DISQUALIFIED"), tostring(reason or L("Вы сняты с заезда!", "You were removed from the race!")), "error", 6)
end

local function onPenalty(reason)
    M._audio.playEventSound("penalty")
    M._showToast(L("ШТРАФ!", "PENALTY!"), tostring(reason or L("Столкновение с игроком!", "Collision with a player!")), "warning", 5)
end

-- The server rejected the local finish (too early, checkpoints/cut, etc.):
-- clear the premature finish state, unfreeze and hide the result overlay so
-- the player can cross the line again. The race itself, timer, route and HUD
-- stay live; raceActive/raceGoTime are not touched.
M.ke_finish_rejected = function(raw)
    local reason = tostring(raw or ""):lower()
    reason = reason:match("^%s*([%w_%-]*)") or ""
    local hadFinishFreeze = M._race.finishFreeze == true
    M._race.localFinished = false
    M._race.finishFreeze = false
    M._finishFreezeUntil = nil
    M._arrivedSent = nil
    if hadFinishFreeze then M._setVehicleFreeze(false) end
    M._pushRaceResult(false)
    M._pushRaceCountdown(nil, false)
    M._ringCooldown = 0
    if M._raceFormatKey == "ring" and M._race.raceActive and M._racePath.route
        and #M._racePath.route >= 3 then
        M._ringActive = true
        local lapsTotal = math.max(2, math.min(5, math.floor(tonumber(M._ringLaps) or 3)))
        local lapNow = math.max(1, math.min(lapsTotal, math.floor(tonumber(M._ringLap) or 1)))
        local lapTime = 0
        if M._ringLapStart then lapTime = math.max(0, os.clock() - M._ringLapStart) end
        M._emitRingHud(M._ringHudPayload(lapNow, lapsTotal, lapTime,
            M._ringLastLap, M._ringBestLap, false, true))
    end
    if M._race.raceActive then
        if M._markerSync then M._markerSync(true) end
        pcall(function() M._updateActiveGpsTarget() end)
    end
    local msg
    if reason == "too_fast" then
        msg = L("Слишком рано для финиша — пересеките линию ещё раз.",
            "Finish is too early — cross the line again.")
    elseif reason == "checkpoints" then
        msg = L("Сначала пройдите все чекпоинты.", "Pass all checkpoints first.")
    elseif reason == "cut" then
        msg = L("Финиш отклонён: срез трассы.", "Finish rejected: cut course.")
    else
        msg = L("Финиш не засчитан — пересеките линию ещё раз.",
            "Finish not counted — cross the line again.")
    end
    M._showToast(L("ФИНИШ НЕ ЗАСЧИТАН", "FINISH NOT COUNTED"), msg, "warning", 4)
end

-- ================= TELEMETRY & CRASH KILL-FEED =================
M._rt.telTimer = 0
M._rt.lastTelPos = nil
M._rt.accDistMeters = 0
M._rt.maxSpeedPeriod = 0

-- ================= LIVE STANDINGS HUD =================
local function onStandings(rawData)
    local data = { mode = "race", phase = "idle", elapsed = 0, players = {} }
    if type(rawData) == "string" and rawData ~= "" then
        -- Header: mode|phase|elapsed|seed|row|row|...
        local tokens = {}
        for token in (rawData .. "|"):gmatch("([^|]*)|") do
            tokens[#tokens + 1] = token
        end
        if tokens[1] and tokens[1] ~= "" then data.mode = tokens[1] end
        if tokens[2] and tokens[2] ~= "" then data.phase = tokens[2] end
        data.elapsed = math.max(0, math.floor(tonumber(tokens[3]) or 0))
        data.seed = tonumber(tokens[4]) or nil

        for i = 5, #tokens do
            local entry = tokens[i]
            if entry ~= "" then
                local f = {}
                for token in (entry .. ";"):gmatch("([^;]*);") do
                    f[#f + 1] = token
                end
                if f[1] and f[1] ~= "" then
                    data.players[#data.players + 1] = {
                        place = tonumber(f[1]) or 0,
                        name = tostring(f[2] or ""),
                        score = tonumber(f[3]) or 0,
                        dist = tonumber(f[4]),
                        finished = (f[5] == "1"),
                        disq = (f[6] == "1"),
                        damage = tonumber(f[7]) or 0,
                        time_points = tonumber(f[8]) or 0,
                        repair = tonumber(f[9]) or 0,
                        penalty = tonumber(f[10]) or 0,
                        finish_time = tonumber(f[11]) or 0,
                        resets = tonumber(f[12]) or 0,
                    }
                end
            end
        end
    end

    -- The HUD carries lobby actions (propose/map/duel) and /ke, so it must be
    -- present between races too. Safety net for late joiners and for sessions
    -- where the layout API was not ready at extension load.
    queueLeaderboardHud()
    data.track = M._raceTrackLabel or ""
    if data.phase == "racing" or data.phase == "finished" then
        hideRaceIntro()
    end
    if data.phase == "racing" and not M._race.localFinished
        and (data.mode == "race" or data.mode == "derby") then
        -- Covers players who joined after the GO countdown. The seed makes
        -- every client use the same shuffled track order.
        if data.seed and raceMusic.active and raceMusic.seed ~= data.seed then
            M._audio.stopRaceMusic()
        end
        M._audio.startRaceMusic(data.seed)
    end

    pcall(function()
        if M.modulesHud and guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaLeaderboard", data)
        end
    end)
end

local function updateTelemetry(dt)
    local veh = be and be:getPlayerVehicle(0)
    if not veh then
        M._rt.lastTelPos = nil
        M._rt.prevSampleVel = nil
        M._telVehId = nil
        return
    end
    local pos = veh:getPosition()
    local vel = veh:getVelocity()
    if not pos or not vel then return end

    -- A car that was just spawned/replaced (roulette, repair, manual swap) can
    -- return an uninitialised velocity for a frame. Drop that sample and the
    -- previous car's accumulators instead of letting a garbage "max speed"
    -- survive for the whole session.
    local vehId = veh:getID()
    if vehId ~= M._telVehId then
        M._telVehId = vehId
        M._rt.lastTelPos = vec3(pos.x, pos.y, pos.z)
        M._rt.prevSampleVel = vec3(vel.x, vel.y, vel.z)
        M._rt.prevSampleSpeed = 0
        M._rt.maxSpeedPeriod = 0
        M._rt.accDistMeters = 0
        return
    end

    local speedKmh = vel:length() * 3.6

    -- During freeze/teleport a vehicle can report absurd velocities. The same
    -- happens on some spawn/reset frames without the flags above, so also
    -- reject non-finite and physically impossible values here. Otherwise
    -- "%.0f" writes values like 1714155709985075712 into the live stats JSON.
    local speedOk = speedKmh == speedKmh and speedKmh >= 0 and speedKmh <= 1000
    if not speedOk or M._rt.freezeActive or M._rt.pendingTeleport or M._rt.pendingRepairVel
        or (M._recoverUntil ~= nil and os.clock() < M._recoverUntil) then
        M._rt.lastTelPos = vec3(pos.x, pos.y, pos.z)
        M._rt.prevSampleVel = vec3(vel.x, vel.y, vel.z)
        M._rt.prevSampleSpeed = 0
        M._rt.maxSpeedPeriod = 0
        return
    end

    if speedKmh > M._rt.maxSpeedPeriod then
        M._rt.maxSpeedPeriod = speedKmh
    end

    if M._rt.lastTelPos then
        local stepD = pos:distance(M._rt.lastTelPos)
        if stepD < 150 and speedKmh > 3 then
            M._rt.accDistMeters = M._rt.accDistMeters + stepD
        end
    end
    M._rt.lastTelPos = vec3(pos.x, pos.y, pos.z)

    -- Hard crash detection (outside teleport / freeze / cooldown)
    if M._rt.crashCooldown > 0 then
        M._rt.crashCooldown = M._rt.crashCooldown - dt
    else
        M._rt.crashSampleTimer = M._rt.crashSampleTimer + dt
        if M._rt.crashSampleTimer >= 0.15 then
            M._rt.crashSampleTimer = 0
            if M._rt.prevSampleVel then
                local dvKmh = (vel - M._rt.prevSampleVel):length() * 3.6
                if M._rt.prevSampleSpeed >= 60 and M._rt.prevSampleSpeed <= 450 and dvKmh >= 52 and dvKmh <= 450 then
                    M._rt.crashCooldown = 5.0
                    local myId = veh:getID()
                    local otherHit = ""
                    pcall(function()
                        local cnt = be:getObjectCount()
                        for i = 0, cnt - 1 do
                            local obj = be:getObject(i)
                            if obj and obj:getID() ~= myId and obj:getClassName() == "BeamNGVehicle" then
                                local isRemote = true
                                if MPVehicleGE and MPVehicleGE.isOwn then
                                    isRemote = not MPVehicleGE.isOwn(obj:getID())
                                end
                                if isRemote then
                                    local op = obj:getPosition()
                                    if op and op:distance(pos) < 7.0 then
                                        otherHit = tostring(obj:getID())
                                        break
                                    end
                                end
                            end
                        end
                    end)
                    if TriggerServerEvent then
                        TriggerServerEvent("ke_crash", string.format("%.0f|%s", M._rt.prevSampleSpeed, otherHit))
                    end
                end
            end
            M._rt.prevSampleVel = vec3(vel.x, vel.y, vel.z)
            M._rt.prevSampleSpeed = speedKmh
        end
    end

    -- Periodic telemetry every 5s
    M._rt.telTimer = M._rt.telTimer + dt
    if M._rt.telTimer >= 5.0 then
        M._rt.telTimer = 0
        if (M._rt.accDistMeters >= 5 or M._rt.maxSpeedPeriod >= 20) and TriggerServerEvent then
            TriggerServerEvent("ke_telemetry", string.format("%.1f|%.0f", M._rt.accDistMeters, M._rt.maxSpeedPeriod))
        end
        M._rt.accDistMeters = 0
        M._rt.maxSpeedPeriod = 0
    end
end


-- ================= 1v1 DUEL =================
-- Server -> client: ke_duel_players, ke_duel_invite, ke_duel_status,
-- ke_duel_pick_route. Client -> server: ke_duel_request, ke_duel_challenge,
-- ke_duel_respond, ke_duel_cancel, ke_duel_finish (route payload).
M._duelEmit = function(name, payload)
    if not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then guihooks.trigger(name, payload) end
    end)
end

M.ke_duel_players = function(raw)
    local list = {}
    local seen = {}
    for item in tostring(raw or ""):gmatch("([^~]+)") do
        local pidStr, name = item:match("^([^|]+)|(.*)$")
        local pid = tonumber(pidStr)
        if pid and pid >= 0 and pid == math.floor(pid) and not seen[pid] then
            seen[pid] = true
            local clean = tostring(name or ""):gsub("[|;]", " ")
            clean = clean:gsub("[%z\1-\31\127]", " ")
            clean = clean:gsub("[ \t\r\n]+", " ")
            clean = clean:gsub("^[ \t\r\n]+", ""):gsub("[ \t\r\n]+$", "")
            if #clean > 64 then
                clean = clean:sub(1, 64)
                while #clean > 0 do
                    local b = clean:byte(#clean)
                    if b < 0x80 then break end
                    clean = clean:sub(1, #clean - 1)
                    if b >= 0xC0 then break end
                end
            end
            if clean == "" then clean = "ID " .. tostring(pid) end
            list[#list + 1] = { pid = pid, name = clean }
            if #list >= 64 then break end
        end
    end
    M._duelEmit("KunetskaDuelPlayers", { players = list })
end

M.ke_duel_invite = function(raw)
    local text = tostring(raw or "")
    if text == "hide" or text == "" then
        M._duelInviteHud = { show = false }
        M._duelEmit("KunetskaDuelInvite", { show = false })
        return
    end
    local fromStr, fromName, secs = text:match("^show|([^|]+)|([^|]*)|([^|]*)$")
    local fromPid = tonumber(fromStr)
    if not fromPid then
        M._duelEmit("KunetskaDuelInvite", { show = false })
        return
    end
    local payload = {
        show = true,
        fromPid = fromPid,
        fromName = tostring(fromName or ""):gsub("[|;]", " "):gsub("[%z\1-\31\127]", " "):gsub("[ \t\r\n]+", " "),
        seconds = math.max(0, math.floor(tonumber(secs) or 30)),
    }
    M._duelInviteHud = payload
    M._duelEmit("KunetskaDuelInvite", payload)
end

M.ke_duel_status = function(raw)
    local text = tostring(raw or "")
    local bar = text:find("|", 1, true)
    local kind = (bar and text:sub(1, bar - 1) or text):lower()
    local rest = bar and text:sub(bar + 1) or ""
    local payload = { status = kind }
    if kind == "sent" or kind == "accepted" then
        local p1 = rest:match("^([^|]*)") or ""
        local tail = rest:match("^[^|]*|(.*)$") or ""
        local p2 = tail:match("^([^|]*)") or ""
        local p3 = tail:match("^[^|]*|(.*)$") or ""
        payload.pid = tonumber(p1)
        payload.name = p2
        payload.seconds = math.max(0, math.floor(tonumber(p3) or (kind == "sent" and 30 or 0)))
    elseif kind == "declined" or kind == "cancelled" then
        payload.name = rest
    elseif kind == "error" then
        payload.message = rest
    end
    M._duelStatusHud = payload
    M._duelEmit("KunetskaDuelStatus", payload)
    local msg, level
    if kind == "declined" then
        msg = tostring(payload.name or "") ~= ""
            and (L("Игрок ", "Player ") .. tostring(payload.name) .. L(" отклонил вызов на дуэль.", " declined the duel."))
            or L("Игрок отклонил вызов на дуэль.", "The player declined the duel.")
        level = "info"
    elseif kind == "expired" then
        msg = L("Вызов на дуэль истёк (30 сек).", "The duel invite expired (30 sec).")
        level = "info"
    elseif kind == "cancelled" then
        msg = tostring(payload.name or "") ~= ""
            and (L("Вызов на дуэль отменён: ", "Duel invite cancelled: ") .. tostring(payload.name))
            or L("Вызов на дуэль отменён.", "The duel invite was cancelled.")
        level = "info"
    elseif kind == "accepted" then
        msg = L("Дуэль принята: ", "Duel accepted: ") .. tostring(payload.name or "")
        level = "info"
    elseif kind == "error" then
        msg = tostring(payload.message or L("Дуэль недоступна.", "Duel is unavailable."))
        level = "warning"
    end
    if msg and M._showToast then M._showToast(L("Дуэль", "Duel"), msg, level or "info", 4) end
end

function ke_duel_request()
    if TriggerServerEvent then TriggerServerEvent("ke_duel_request", "") end
    return true
end
M.ke_duel_request = ke_duel_request

function ke_duel_challenge(targetPid)
    local pid = tonumber(targetPid)
    if not pid or pid < 0 or pid ~= math.floor(pid) then return false end
    if TriggerServerEvent then TriggerServerEvent("ke_duel_challenge", tostring(pid)) end
    return true
end
M.ke_duel_challenge = ke_duel_challenge

function ke_duel_respond(fromPid, accept)
    local pid = tonumber(fromPid)
    if not pid or pid < 0 or pid ~= math.floor(pid) then return false end
    local yes = accept == true or accept == 1 or accept == "1" or accept == "true"
    if TriggerServerEvent then
        TriggerServerEvent("ke_duel_respond", tostring(pid) .. "|" .. (yes and "1" or "0"))
    end
    return true
end
M.ke_duel_respond = ke_duel_respond

function ke_duel_cancel(targetPid)
    local pid = tonumber(targetPid)
    local data = (pid and pid >= 0) and tostring(math.floor(pid)) or ""
    if TriggerServerEvent then TriggerServerEvent("ke_duel_cancel", data) end
    return true
end
M.ke_duel_cancel = ke_duel_cancel

function ke_duelHudReady()
    if M._duelInviteHud then M._duelEmit("KunetskaDuelInvite", M._duelInviteHud) end
end
M.ke_duelHudReady = ke_duelHudReady

-- Duel route picker: a small flat straight road, no checkpoints. Uses the
-- shared drag/duel straight search with softer lateral drift/runoff criteria:
-- target 1/4 mile (402.336 m), fallback 1/8 mile (201.168 m).
-- Reply: sx|sy|sz|fx|fy|fz|dx|dy|length|tier, or NONE.
M.ke_duel_pick_route = function(rawData)
    M._pickParseSeq(rawData)
    local function reply(base, why, count, detail)
        local reqSeq = M._pickState.reqSeq
        local suffix = reqSeq and ("|seq=" .. tostring(reqSeq)) or ""
        local payload = base .. suffix
        local sent = pcall(function()
            if TriggerServerEvent then TriggerServerEvent("ke_duel_finish", payload) end
        end)
        M._pickDiag("duel", why, count or 0,
            (detail and (detail .. "; ") or "")
            .. "seq=" .. tostring(M._pickState.seq)
            .. (reqSeq and (", req=" .. tostring(reqSeq)) or "")
            .. ", reply=" .. (base == "NONE" and "NONE" or "coords")
            .. (sent and "" or " send-error"))
    end
    M._pickDragDuelRoute({
        reply = reply,
        deadlineSec = 3.5,
        scanDeadline = true,
        deadlineReason = "deadline",
        noneReason = "no straight flat road",
        endDetail = "duel route picker ended without a point",
        targets = { 402.336, 201.168 },
        tiers = {
            { name = "A", minDriv = 0.75, lat = 4.0, dev = 4.0, slope = 0.015, runoff = 60 },
            { name = "B", minDriv = 0.35, lat = 8.0, dev = 7.0, slope = 0.03, runoff = 40 },
        },
    })
end

function M.onPreRender(dt)
    local ms = M._markerState
    if M._markerSync then M._markerSync() end
    if ms.cp or ms.finish or ms.mission or ms.bus then M._markerUpdate(dt) end
    if not debugDrawer then return end
    pcall(function()
        M._drawColors = M._drawColors or {
            textBackground = ColorI(0, 0, 0, 190),
            powerupText = ColorF(1, 1, 1, 1),
            powerupBackground = ColorI(0, 0, 0, 180),
            pickupPlaque = ColorF(0.03, 0.05, 0.08, 0.78),
        }
        local colors = M._drawColors
        local veh = be and be:getPlayerVehicle(0)
        local vp = veh and veh:getPosition()

        if M._race.raceActive and not M._race.localFinished then
            for _, pu in ipairs(powerups) do
                if pu.active and (not vp or vp:distance(pu.pos) <= 600) then
                    local meta = M._const.POWERUP_META[pu.type] or M._const.POWERUP_META.boost
                    M._drawPickupGlyph(pu, meta, vp, colors)
                    -- Show the name only when the driver is approaching it;
                    -- otherwise labels are readable across the whole map.
                    if not vp or vp:distance(pu.pos) <= M._const.POWERUP_LABEL_RADIUS then
                        debugDrawer:drawTextAdvanced(vec3(pu.pos.x, pu.pos.y, pu.pos.z + 2.0), L(meta.label, meta.labelEn or meta.label), colors.powerupText, true, false, colors.powerupBackground)
                    end
                end
            end
        end

        -- Native BeamNG markers replace the debug beams one by one: a failed
        -- marker (or the HUD toggle) falls back to the beam for that point.
        if M._race.raceActive and not M._race.localFinished and M._race.checkpointsEnabled and M._race.currentCpIdx <= #M._race.checkpoints and not ms.cp then
            local cp = M._race.checkpoints[M._race.currentCpIdx]
            debugDrawer:drawCylinder(cp, vec3(cp.x, cp.y, cp.z + 75), 1.5, ColorF(0.15, 0.75, 1.0, 0.45))
            debugDrawer:drawCylinder(cp, vec3(cp.x, cp.y, cp.z + 0.5), 22, ColorF(0.15, 0.75, 1.0, 0.25))
            debugDrawer:drawTextAdvanced(vec3(cp.x, cp.y, cp.z + 3.5), L(string.format("ЧЕКПОИНТ %d/%d", M._race.currentCpIdx, #M._race.checkpoints), string.format("CHECKPOINT %d/%d", M._race.currentCpIdx, #M._race.checkpoints)), ColorF(0.4, 0.9, 1, 1), true, false, ColorI(0,0,0,180))
        end

        if M._finishMarkerVisible() and not ms.finish then
            local top = vec3(M._race.finishPos.x, M._race.finishPos.y, M._race.finishPos.z + 90)
            debugDrawer:drawCylinder(M._race.finishPos, top, 1.5, ColorF(0.1, 0.95, 0.35, 0.4))
            debugDrawer:drawCylinder(M._race.finishPos, vec3(M._race.finishPos.x, M._race.finishPos.y, M._race.finishPos.z + 0.5), M._race.finishRadius, ColorF(0.1, 0.95, 0.35, 0.2))
        end

        -- Solo mission target beam (yellow taxi / blue delivery). Drawn as
        -- the fallback only when the native ring marker is unavailable/off.
        local mission = M._mission
        if mission and mission.active and mission.target and not ms.mission then
            pcall(function()
                local t = mission.target
                local isDelivery = mission.format == "delivery"
                local color = isDelivery
                    and ColorF(0.23, 0.51, 0.97, 0.45)
                    or ColorF(0.96, 0.77, 0.09, 0.45)
                local base = vec3(t.x, t.y, t.z)
                debugDrawer:drawCylinder(base, vec3(t.x, t.y, t.z + 75), 1.5, color)
                debugDrawer:drawCylinder(base, vec3(t.x, t.y, t.z + 0.5), 8, color)
            end)
        end
        local bus = M._bus
        if bus and bus.active and bus.target and not ms.mission and not ms.bus then
            pcall(function()
                local t = bus.target
                local color = ColorF(0.95, 0.62, 0.13, 0.45)
                local base = vec3(t.x, t.y, t.z)
                debugDrawer:drawCylinder(base, vec3(t.x, t.y, t.z + 75), 1.5, color)
                debugDrawer:drawCylinder(base, vec3(t.x, t.y, t.z + 0.5), 8, color)
            end)
        end

        if M._race.raceActive and not M._race.localFinished then
            if vp then
                if M._rt.shieldTimer > 0 then
                    -- Ground ring instead of a sphere: a 2.4 m translucent bubble
                    -- around the car filled the cockpit view.
                    debugDrawer:drawCylinder(vec3(vp.x, vp.y, vp.z + 0.1), vec3(vp.x, vp.y, vp.z + 0.35), 2.6, ColorF(0.2, 0.95, 0.6, 0.22))
                    debugDrawer:drawTextAdvanced(vec3(vp.x, vp.y, vp.z + 4.2),
                        L("ЩИТ ", "SHIELD ") .. math.ceil(M._rt.shieldTimer) .. L("с", "s"), ColorF(0.35, 1, 0.65, 1),
                        true, false, ColorI(0, 0, 0, 190))
                end
                local active = {}
                if fireTimeLeft > 0 then
                    active[#active + 1] = L("ПОДЖОГ ", "FIRE ") .. math.ceil(fireTimeLeft) .. L("с", "s")
                end
                for name, left in pairs(activeDebuffs) do
                    if left and left > 0 then
                        local meta = M._const.POWERUP_META[name]
                        active[#active + 1] = L(meta and meta.label or name, (meta and meta.labelEn) or name) .. " " .. math.ceil(left) .. L("с", "s")
                    end
                end
                if #active > 0 then
                    debugDrawer:drawTextAdvanced(vec3(vp.x, vp.y, vp.z + 3.2), L("ДЕБАФФ: ", "DEBUFF: ") .. table.concat(active, ", "), ColorF(1, 0.35, 0.25, 1), true, false, ColorI(0, 0, 0, 190))
                end

                local dir = veh:getDirectionVector()
                if dir then
                    dir:normalize()
                    local right = vec3(dir.y, -dir.x, 0)
                    if jokeEffects.cigarette > 0 then
                        for i = 1, 8 do
                            local phase = os.clock() * 1.2 + i * 0.9
                            local back = 1.0 + i * 1.0
                            local side = math.sin(phase) * 0.9
                            local p = vp - dir * back + right * side
                            debugDrawer:drawSphere(vec3(p.x, p.y, p.z + 1.0), 0.65 + i * 0.06, ColorF(0.55, 0.55, 0.55, 0.14))
                        end
                    end
                    if jokeEffects.disco > 0 then
                        local colors = {
                            ColorF(1.0, 0.2, 0.2, 0.35), ColorF(0.2, 1.0, 0.3, 0.35),
                            ColorF(0.2, 0.4, 1.0, 0.35), ColorF(1.0, 0.3, 1.0, 0.35),
                            ColorF(1.0, 0.9, 0.2, 0.35), ColorF(0.2, 1.0, 1.0, 0.35),
                        }
                        for i = 1, 8 do
                            local a = os.clock() * 2.5 + i * math.pi / 4
                            local p = vp + vec3(math.cos(a) * 2.6, math.sin(a) * 2.6, 1.6)
                            debugDrawer:drawSphere(p, 0.32, colors[((i - 1) % #colors) + 1])
                        end
                    end
                    if jokeEffects.confetti > 0 then
                        local colors = {
                            ColorF(1.0, 0.2, 0.2, 0.8), ColorF(0.2, 1.0, 0.3, 0.8),
                            ColorF(0.2, 0.4, 1.0, 0.8), ColorF(1.0, 0.9, 0.2, 0.8),
                            ColorF(1.0, 0.3, 1.0, 0.8),
                        }
                        for i = 1, 12 do
                            local a = i * 2.1 + os.clock() * 0.7
                            local up = 1.5 + math.abs(math.sin(os.clock() * 2 + i)) * 2.0
                            local p = vp + vec3(math.cos(a) * 1.8, math.sin(a) * 1.8, up)
                            debugDrawer:drawSphere(p, 0.16, colors[((i - 1) % #colors) + 1])
                        end
                    end
                end
            end
        end
    end)
end

local function logClientError(tag, err)
    local now = os.clock()
    M._errTimes = M._errTimes or {}
    if now - (M._errTimes[tag] or 0) < 10 then return end
    M._errTimes[tag] = now
    local msg = "[KunetskaEvents] " .. tostring(tag) .. " error: " .. tostring(err)
    print(msg)
    if log then pcall(log, "E", msg) end
end

local function addSafeHandler(name, handler)
    if not AddEventHandler then return end
    local wrapper = function(...)
        local ok, err = pcall(handler, ...)
        if not ok then logClientError(name, err) end
    end
    M._handlers = M._handlers or {}
    -- BeamMP keys its handlers by a source string, not by the function:
    -- AddEventHandler(event, func, name) stores `name or debug.getinfo(2).source`
    -- and RemoveEventHandler(event, name) removes by that same string. Passing
    -- the wrapper to RemoveEventHandler made removal a silent no-op, so each
    -- event gets a stable source here. Re-adding with the same source patches
    -- the previous entry, which keeps load -> unload -> load single-registered.
    local source = M._handlers[name] or ("kunetskaEvents." .. name)
    M._handlers[name] = source
    AddEventHandler(name, wrapper, source)
end

-- ================= SOLO MISSIONS: Beam.Taxi / Beam.Delivery =================
-- Server wire protocol (ke_mission, pipe-delimited):
--   request_route|<min_dist>|<max_dist>|<ox>|<oy>|<oz>|<search_id>
--   offers|<taxi|delivery>|<tariff>|<offer...>
--     each offer: id|passenger|pickup_label|destination|px|py|pz|dx|dy|dz|distance_m|eta_sec|fare|urgent|weight_kg
--     old 14-field offers (without weight_kg) are still parsed with weight 0
--   start|<taxi|delivery>|<tariff>|<passenger_or_cargo>|<px>|<py>|<pz>|<dx>|<dy>|<dz>|<destination>|<distance_m>|<eta_sec>|<fare>|<urgent>|<wait_sec>|<trip_sec>|<loading_timeout>|<wait_soft_sec>|<weight_kg>
--   loaded|<dx>|<dy>|<dz>|<destination>|<trip_sec>
--   retarget|<dx>|<dy>|<dz>|<destination>|<fare>|<trip_sec>
--   leg|<dx>|<dy>|<dz>|<destination>
--   prompt|wait_loading
--   state|<stars>|<score>|<damage_pct>|<penalties>|<fare_base>|<wait_bonus>
--   end|<score>|<stars>|<distance_m>|<time_sec>|<reason>|<penalties>
--   abandoned|<reason>
--   profile|<total>|<score>|<avg_stars>|<best_streak>|<failures>|<tariff>|<window>|<recent>|<acceptance_rate>|<cancellation_rate>|<priority>
--     recent: up to 10 entries separated by ';', each reason,stars,score,ts
--   request_point (legacy) and the old 5-field offers / 7-field start are
--   still parsed for old servers, but new traffic uses the formats above.
-- client replies: ke_mission_route <px>|<py>|<pz>|<pickup_label>|<dx>|<dy>|<dz>|<dest_label>|<distance_m>|<eta_sec>[|<search_id>]
--                 ke_mission_accept <order_id>
M._missionVehId = function(veh)
    if not veh then return nil end
    local id = nil
    pcall(function()
        if veh.getId then id = veh:getId() end
        if id == nil and veh.getID then id = veh:getID() end
        if id == nil and be and be.getPlayerVehicleID then id = be:getPlayerVehicleID(0) end
    end)
    return id
end

M._missionSeatApi = function()
    local so = gameplay_seatOccupants
    if not so and extensions then so = extensions.gameplay_seatOccupants end
    if not so then
        local ok, mod = pcall(require, "gameplay/seatOccupants")
        if ok and type(mod) == "table" then so = mod end
    end
    return so
end

-- Passenger dummy for taxi missions (BeamNG 0.40 seat occupants). Missing API
-- or full seats are a silent fallback: the mission still works without it.
M._missionDummySet = function()
    local m = M._mission
    if not m or not m.active or m.format ~= "taxi" or m.passengerDummy then return end
    pcall(function()
        local so = M._missionSeatApi and M._missionSeatApi()
        if not (so and so.getSeats and so.setDummyOccupant) then return end
        local veh = be and be:getPlayerVehicle(0)
        local vehId = M._missionVehId and M._missionVehId(veh)
        if vehId == nil then return end
        local seats = so.getSeats(vehId)
        if type(seats) ~= "table" then return end
        for _, s in ipairs(seats) do
            if s and not s.isDriver and not s.occupied and s.seatId ~= nil then
                local ok, res = pcall(so.setDummyOccupant, vehId, s.seatId, 80)
                if ok and res then
                    m.passengerDummy = { vehId = vehId, seatId = s.seatId }
                    return
                end
            end
        end
    end)
end

M._missionDummyClear = function()
    local m = M._mission
    local d = m and m.passengerDummy
    if not d then return end
    m.passengerDummy = nil
    pcall(function()
        local so = M._missionSeatApi and M._missionSeatApi()
        if not so then return end
        if so.clearDummyOccupant then
            so.clearDummyOccupant(d.vehId, d.seatId)
        elseif so.clearDummyOccupants then
            so.clearDummyOccupants(d.vehId)
        end
    end)
end

M._resetMission = function(emit)
    if M._missionDummyClear then M._missionDummyClear() end
    if M._markerDrop then M._markerDrop("mission") end
    M._mission = {
        active = false, format = nil, tariff = nil,
        stage = nil, pickup = nil, dropoff = nil,
        passenger = nil, destination = nil, offers = nil,
        pickupLabel = nil, routeDistance = 0, eta = 0, fare = nil,
        urgent = false, waitDeadline = nil, waitSoftDeadline = nil,
        tripDeadline = nil, loadDeadline = nil,
        waitLimit = 0, waitSoftLimit = 0, tripLimit = 0, loadLimit = 0,
        weightKg = 0, waitBonus = 0, timerKind = "", timeLeft = 0,
        stars = 5, score = 0, target = nil, distance_to_target = 0,
        routeDistTarget = nil, routeDistAt = nil, routeSearchId = "",
        targetRouteX = nil, targetRouteY = nil, targetRouteZ = nil,
        doorOpenAt = nil, damage = 0, sharp = 0, penalties = "",
        lastVel = nil, arriveSent = false, arriveSentAt = nil, lastCheckAt = 0,
        prompt = nil, passengerDummy = nil, lastPos = nil,
        -- internal timers/telemetry
        sharpCalmAt = nil, lastDmgCheckAt = nil, dmgPrev = nil,
        doorStartedAt = nil, doorOpenSent = false, doorCloseSent = false,
        doorRetries = 0,
    }
    if emit and M._emitMissionHud then M._emitMissionHud() end
end
M._resetMission()

-- Server asks the client to submit three road route pairs (pickup -> dropoff)
-- in the rings 200-500, 500-1200 and 1200-3000 m; each pair is shared with
-- the server route library. Legacy request_point remains for older servers.
M._missionPoiName = function(px, py, pz)
    local name = ""
    pcall(function()
        local list = M._busCollectPois and M._busCollectPois() or {}
        local bestD = 150 * 150
        local qx, qy = tonumber(px) or 0, tonumber(py) or 0
        for _, p in ipairs(list) do
            local label = p.label
            if type(label) == "string" and label ~= "" and p.inherited ~= true then
                local dx = (tonumber(p.x) or 0) - qx
                local dy = (tonumber(p.y) or 0) - qy
                local d = dx * dx + dy * dy
                if d < bestD then
                    bestD = d
                    name = label
                end
            end
        end
    end)
    name = name:gsub("[|\r\n]", " ")
    if #name > 60 then
        local cut = 60
        pcall(function()
            if utf8 and utf8.offset then
                cut = (utf8.offset(name, 61) or (#name + 1)) - 1
            end
        end)
        name = name:sub(1, cut)
    end
    return name
end

M._missionPickRoadPoint = function(pointType, minDist, maxDist, ox, oy, oz)
    local kind = tostring(pointType or "pickup"):lower()
    local x0, y0, z0 = tonumber(ox) or 0, tonumber(oy) or 0, tonumber(oz) or 0
    local origin = vec3(x0, y0, z0)
    local function send(px, py, pz)
        local label = M._missionPoiName and M._missionPoiName(px, py, pz) or ""
        pcall(TriggerServerEvent, "ke_mission_point",
            string.format("%.2f|%.2f|%.2f|%s", px, py, pz, label))
    end
    local function pick(mn, mx)
        local sentOk = false
        local ok, err = pcall(function()
            local roads = collectRoadCandidates(origin, mn, mx, true)
            if #roads > 0 then
                local pick = roads[math.random(1, #roads)]
                if pick and pick.pos then
                    send(pick.pos.x, pick.pos.y, pick.pos.z)
                    sentOk = true
                end
            end
        end)
        if not ok and logClientError then
            logClientError("mission_pick_road_point", err)
        end
        if sentOk then return end
        local angle = math.random() * math.pi * 2
        local radius = mn + math.random() * math.max(0, mx - mn)
        send(x0 + math.cos(angle) * radius, y0 + math.sin(angle) * radius, z0)
    end
    if kind == "pickup" then
        pick(200, 500)
        pick(500, 1200)
        pick(1200, 3000)
        return
    end
    local mn = tonumber(minDist) or 500
    local mx = tonumber(maxDist) or 3000
    if mn ~= mn or mx ~= mx then mn, mx = 500, 3000 end
    if mn < 0 then mn = 0 end
    if mx < mn then mn, mx = mx, mn end
    pick(mn, mx)
end

-- Route diversity: memory of recently offered pickup/dropoff cells. Pairs use
-- a symmetric 400 m grid (A->B and B->A share one key), single points a 150 m
-- grid. Reset whenever the loaded map changes.
M._missionRouteKey = function(ax, ay, bx, by)
    local function cell(x, y)
        return math.floor((tonumber(x) or 0) / 400) .. ":" .. math.floor((tonumber(y) or 0) / 400)
    end
    local a, b = cell(ax, ay), cell(bx, by)
    if b < a then a, b = b, a end
    return a .. "|" .. b
end

M._missionRoutePointKey = function(x, y)
    return math.floor((tonumber(x) or 0) / 150) .. ":" .. math.floor((tonumber(y) or 0) / 150)
end

M._missionMapKey = function()
    local id = ""
    pcall(function()
        if getCurrentLevelIdentifier then id = tostring(getCurrentLevelIdentifier() or "") end
    end)
    local md = nil
    pcall(function()
        md = map and map.getMap and map.getMap() or nil
    end)
    local cache = M._missionMapKeyCache
    if cache and cache.md == md and cache.id == id then
        return cache.key
    end
    local name, count = "", 0
    if type(md) == "table" then
        name = tostring(md.mapName or md.name or md.path or md.levelName or "")
        if type(md.nodes) == "table" then
            for _ in pairs(md.nodes) do count = count + 1 end
        end
    end
    local key = id .. "|" .. name .. "|" .. tostring(count)
    M._missionMapKeyCache = { md = md, id = id, key = key }
    return key
end

M._missionRouteEnsureMemory = function()
    local key = M._missionMapKey and M._missionMapKey() or ""
    local mem = M._missionRouteMemory
    if type(mem) ~= "table" then
        mem = { map = key, pairs = {}, points = {} }
        M._missionRouteMemory = mem
    elseif mem.map ~= key then
        mem.map = key
        mem.pairs = {}
        mem.points = {}
    end
    if type(mem.pairs) ~= "table" then mem.pairs = {} end
    if type(mem.points) ~= "table" then mem.points = {} end
    return mem
end

M._missionRouteContains = function(list, key)
    if type(list) ~= "table" then return false end
    for i = 1, #list do
        if list[i] == key then return true end
    end
    return false
end

M._missionRouteRemember = function(pickup, dropoff)
    if not (pickup and dropoff) then return end
    local mem = M._missionRouteEnsureMemory()
    local function push(list, key, limit)
        for i = #list, 1, -1 do
            if list[i] == key then table.remove(list, i) end
        end
        list[#list + 1] = key
        while #list > limit do table.remove(list, 1) end
    end
    push(mem.pairs, M._missionRouteKey(pickup.x, pickup.y, dropoff.x, dropoff.y), 20)
    push(mem.points, M._missionRoutePointKey(pickup.x, pickup.y), 48)
    push(mem.points, M._missionRoutePointKey(dropoff.x, dropoff.y), 48)
    return mem
end

-- Pick a candidate from a list: during the first attempts skip recent
-- cells/pairs and prefer points with a non-empty POI name; when avoid=false
-- (after 3 misses) any valid candidate is accepted.
M._missionRoutePickCandidate = function(candidates, mem, opts)
    if type(candidates) ~= "table" or #candidates == 0 then return nil end
    opts = opts or {}
    local avoid = opts.avoid ~= false
    local pickup = opts.pickup
    local poiFn = opts.poi or M._missionPoiName
    local points = mem and mem.points or {}
    local pairsList = mem and mem.pairs or {}
    local skip = opts.skip
    local maxScan = tonumber(opts.max_scan) or 24
    local total = #candidates
    if maxScan < total then total = maxScan end
    local start = math.random(1, #candidates)
    local backup = nil
    for off = 0, total - 1 do
        local c = candidates[((start + off - 1) % #candidates) + 1]
        if c and tonumber(c.x) and tonumber(c.y) then
            local valid = true
            if skip and skip[tostring(c.x) .. ":" .. tostring(c.y)] then valid = false end
            if valid and avoid then
                local pk = M._missionRoutePointKey(c.x, c.y)
                if M._missionRouteContains(points, pk) then valid = false end
                if valid and pickup then
                    local pair = M._missionRouteKey(pickup.x, pickup.y, c.x, c.y)
                    if M._missionRouteContains(pairsList, pair) then valid = false end
                end
            end
            if valid and pickup then
                local dx, dy = c.x - pickup.x, c.y - pickup.y
                if dx * dx + dy * dy < 50 * 50 then valid = false end
            end
            if valid then
                local label = ""
                if type(poiFn) == "function" then
                    local ok, res = pcall(poiFn, c.x, c.y, c.z or 0)
                    if ok then label = tostring(res or "") end
                end
                if label ~= "" then return c end
                if not backup then backup = c end
            end
        end
    end
    return backup
end

-- Private route planner instance for mission distance estimates. The global
-- core_groundMarkers.routePlanner belongs to the player's active GPS route:
-- mission calculations must never reset its params or path.
M._missionNewPlanner = function()
    local function tryCtor(getter)
        local ok, ctor = pcall(getter)
        if not (ok and type(ctor) == "function") then return nil end
        local made, planner = pcall(ctor, {})
        if made and type(planner) == "table"
            and type(planner.setupPathMulti) == "function" then
            return planner
        end
        return nil
    end
    local planner = tryCtor(function()
        if type(require) ~= "function" then return nil end
        return require("gameplay_route_route")
    end)
    if planner then return planner end
    planner = tryCtor(function()
        if type(require) ~= "function" then return nil end
        return require("gameplay/route/route")
    end)
    if planner then return planner end
    planner = tryCtor(function()
        return extensions and extensions.gameplay_route_route
    end)
    return planner
end

M._missionRoutePlanner = function()
    local rp = M._missionRoutePlannerInstance
    if type(rp) == "table" and type(rp.setupPathMulti) == "function" then return rp end
    rp = M._missionNewPlanner()
    if rp then M._missionRoutePlannerInstance = rp end
    return rp
end

-- Mission road distances may legally go around a river/lake far beyond the
-- direct line, but still must reject bogus and absurd paths.
M._missionRouteMaxRatio = 20.0
M._missionRouteMaxDist = 15000

-- Road distance between two points through a private route planner instance.
-- Returns dist, planned; falls back to 1.3x straight when the planner is
-- unavailable or returns a bogus path. No 50..15000 clamp here; callers decide.
M._missionRouteBetween = function(a, b, maxRatio, maxDistOverride)
    if type(a) ~= "table" or type(b) ~= "table" then return 0, false end
    local ax, ay, az = tonumber(a.x) or 0, tonumber(a.y) or 0, tonumber(a.z) or 0
    local bx, by, bz = tonumber(b.x) or 0, tonumber(b.y) or 0, tonumber(b.z) or 0
    local dx, dy, dz = bx - ax, by - ay, bz - az
    local straight = math.sqrt(dx * dx + dy * dy + dz * dz)
    if straight <= 0 then return 0, false end
    local dist = straight * 1.3
    local planned = false
    local ratio = tonumber(maxRatio) or M._missionRouteMaxRatio or 20.0
    local maxDist = tonumber(maxDistOverride) or M._missionRouteMaxDist or 15000
    pcall(function()
        local rp = M._missionRoutePlanner()
        if not (rp and rp.setupPathMulti) then return end
        if rp.setRouteParams then rp:setRouteParams(nil, nil, nil, nil, nil, nil) end
        rp:setupPathMulti({ vec3(ax, ay, az), vec3(bx, by, bz) })
        local path = rp.path
        if type(path) ~= "table" or #path < 2 then return end
        local pts = {}
        for _, entry in ipairs(path) do
            local p = entry and (entry.pos or entry) or nil
            if p and tonumber(p.x) and tonumber(p.y) and tonumber(p.z) then
                pts[#pts + 1] = vec3(p.x, p.y, p.z)
            end
        end
        if #pts < 2 then return end
        local a3, b3 = vec3(ax, ay, az), vec3(bx, by, bz)
        local directOk = pts[1]:distance(a3) <= 25 and pts[#pts]:distance(b3) <= 25
        local revOk = pts[1]:distance(b3) <= 25 and pts[#pts]:distance(a3) <= 25
        if not directOk then
            if revOk then
                local rev = {}
                for k = #pts, 1, -1 do rev[#rev + 1] = pts[k] end
                pts = rev
            else
                return
            end
        end
        local total = 0
        for k = 2, #pts do total = total + pts[k]:distance(pts[k - 1]) end
        if total >= straight * 0.9 and total <= straight * ratio and total <= maxDist then
            dist = total
            planned = true
        end
    end)
    return dist, planned
end

M._missionApproachDistance = function(offer)
    if type(offer) ~= "table" then return nil end
    local tx, ty, tz = tonumber(offer.x), tonumber(offer.y), tonumber(offer.z)
    if not (tx and ty and tz) then return nil end
    local pos = nil
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        local p = veh and veh.getPosition and veh:getPosition()
        if p and tonumber(p.x) and tonumber(p.y) and tonumber(p.z) then
            pos = { x = tonumber(p.x), y = tonumber(p.y), z = tonumber(p.z) }
        end
    end)
    if not pos then return nil end
    local dist = M._missionRouteBetween(pos, { x = tx, y = ty, z = tz }, M._missionRouteMaxRatio)
    if type(dist) ~= "number" or dist ~= dist or dist < 0 then return nil end
    return math.min(15000, math.floor(dist + 0.5))
end

M._missionRouteQuery = function(p)
    local qid = tostring((p and p[2]) or ""):gsub("[|%c]", "")
    local kind = tostring((p and p[3]) or ""):lower()
    local function reply(d1, d2, planned)
        local n1, n2 = tonumber(d1) or 0, tonumber(d2) or 0
        if n1 ~= n1 or n1 < 0 or n1 == math.huge then n1 = 0 end
        if n2 ~= n2 or n2 < 0 or n2 == math.huge then n2 = 0 end
        local payload = string.format("%s|%d|%d|%d", qid,
            math.floor(n1 + 0.5), math.floor(n2 + 0.5), planned and 1 or 0)
        if TriggerServerEvent then
            pcall(TriggerServerEvent, "ke_mission_route_query", payload)
        end
    end
    local function num(value)
        local n = tonumber(value)
        if not n or n ~= n or n == math.huge or n == -math.huge then return nil end
        return n
    end
    local function point(base)
        local x = num(p and p[base])
        local y = num(p and p[base + 1])
        local z = num(p and p[base + 2])
        if not (x and y and z) then return nil end
        return { x = x, y = y, z = z }
    end
    local A, B = point(4), point(7)
    if not (A and B) or (kind ~= "retarget" and kind ~= "multi") then
        reply(0, 0, false)
        return
    end
    local function segment(from, to)
        local d, planned = M._missionRouteBetween(from, to, M._missionRouteMaxRatio)
        if not planned then
            local dx, dy, dz = to.x - from.x, to.y - from.y, to.z - from.z
            d = math.sqrt(dx * dx + dy * dy + dz * dz) * 1.3
        end
        if type(d) ~= "number" or d ~= d or d < 0 or d == math.huge then d = 0 end
        return d, planned == true
    end
    if kind == "retarget" then
        local d1, plan1 = segment(A, B)
        reply(d1, 0, plan1)
        return
    end
    local C = point(10)
    if not C then
        reply(0, 0, false)
        return
    end
    local d1, plan1 = segment(A, B)
    local d2, plan2 = segment(B, C)
    reply(d1, d2, plan1 and plan2)
end

M._missionPickRoutes = function(minDist, maxDist, ox, oy, oz)
    local x0 = tonumber(ox) or 0
    local y0 = tonumber(oy) or 0
    local z0 = tonumber(oz) or 0
    -- Prefer the actual driven car; the server may see a stale vehicle id.
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        local p = veh and veh.getPosition and veh:getPosition()
        if p and tonumber(p.x) and tonumber(p.y) and tonumber(p.z) then
            x0, y0, z0 = tonumber(p.x), tonumber(p.y), tonumber(p.z)
        end
    end)
    local graphAvailable = false
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        graphAvailable = mapData and type(mapData.nodes) == "table" and next(mapData.nodes) ~= nil
    end)
    local function fallbackPoint(cx, cy, cz, mn, mx)
        local angle = math.random() * math.pi * 2
        local radius = mn + math.random() * math.max(0, mx - mn)
        return { x = cx + math.cos(angle) * radius, y = cy + math.sin(angle) * radius, z = cz }
    end
    local function roadList(cx, cy, cz, mn, mx)
        local out = {}
        pcall(function()
            local roads = collectRoadCandidates(vec3(cx, cy, cz), mn, mx, true)
            if type(roads) ~= "table" or #roads == 0 then
                roads = collectRoadCandidates(vec3(cx, cy, cz), mn, mx, false)
            end
            if type(roads) == "table" then
                for _, item in ipairs(roads) do
                    if item and item.pos then
                        out[#out + 1] = { x = item.pos.x, y = item.pos.y, z = item.pos.z }
                    end
                end
            end
        end)
        return out
    end
    local function estimateRoute(a, b)
        local dist = M._missionRouteBetween(a, b, M._missionRouteMaxRatio)
        dist = math.max(50, math.min(15000, dist))
        local eta = math.max(10, math.min(1800, math.floor(dist / 12 + 0.5)))
        return dist, eta
    end
    local mem = M._missionRouteEnsureMemory and M._missionRouteEnsureMemory() or { pairs = {}, points = {} }
    local rings = { { 200, 500 }, { 500, 1200 }, { 1200, 3000 } }
    for _, ring in ipairs(rings) do
        local pickupRoads = roadList(x0, y0, z0, ring[1], ring[2])
        local sent = false
        local triedPickup = {}
        for attempt = 1, 3 do
            local avoid = attempt <= 2
            local pickupList = pickupRoads
            if #pickupList == 0 and not graphAvailable then
                pickupList = { fallbackPoint(x0, y0, z0, ring[1], ring[2]) }
            end
            local pickupOpts = { avoid = avoid }
            if attempt == 2 then pickupOpts.skip = triedPickup end
            local pickup = M._missionRoutePickCandidate(pickupList, mem, pickupOpts)
            if pickup then
                triedPickup[tostring(pickup.x) .. ":" .. tostring(pickup.y)] = true
                local dropRoads = roadList(pickup.x, pickup.y, pickup.z, 700, 2800)
                local dropList = dropRoads
                if #dropList == 0 and not graphAvailable then
                    dropList = { fallbackPoint(pickup.x, pickup.y, pickup.z, 700, 2800) }
                end
                local dropoff = M._missionRoutePickCandidate(dropList, mem,
                    { avoid = avoid, pickup = pickup })
                if dropoff then
                    local dx, dy, dz = dropoff.x - pickup.x, dropoff.y - pickup.y, dropoff.z - pickup.z
                    local straight = math.sqrt(dx * dx + dy * dy + dz * dz)
                    if straight >= 50 then
                        local dist, eta = estimateRoute(pickup, dropoff)
                        local plabel = M._missionPoiName and M._missionPoiName(pickup.x, pickup.y, pickup.z) or ""
                        local dlabel = M._missionPoiName and M._missionPoiName(dropoff.x, dropoff.y, dropoff.z) or ""
                        local payload = string.format(
                            "%.2f|%.2f|%.2f|%s|%.2f|%.2f|%.2f|%s|%.0f|%d",
                            pickup.x, pickup.y, pickup.z, plabel,
                            dropoff.x, dropoff.y, dropoff.z, dlabel, dist, eta)
                        local sid = M._mission and tostring(M._mission.routeSearchId or "") or ""
                        if sid ~= "" then payload = payload .. "|" .. sid end
                        pcall(TriggerServerEvent, "ke_mission_route", payload)
                        if M._missionRouteRemember then M._missionRouteRemember(pickup, dropoff) end
                        sent = true
                    end
                end
            end
            if sent then break end
        end
    end
end

M._emitMissionHud = function()
    local m = M._mission
    if not m then return end
    local now = os.clock()
    local timerKind, timeLeft = "", 0
    if m.waitDeadline and m.stage == "to_pickup" then
        if m.waitSoftDeadline and now > m.waitSoftDeadline then
            timerKind = "grace"
            timeLeft = math.max(0, m.waitDeadline - now)
        else
            timerKind = "wait"
            timeLeft = math.max(0, (m.waitSoftDeadline or m.waitDeadline) - now)
        end
    elseif m.loadDeadline and (m.stage == "loading" or m.stage == "unloading") then
        timerKind = "load"
        timeLeft = math.max(0, m.loadDeadline - now)
    elseif m.tripDeadline and m.stage == "to_dropoff" then
        timerKind = "trip"
        timeLeft = math.max(0, m.tripDeadline - now)
    end
    m.timerKind = timerKind
    m.timeLeft = timeLeft
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMission", {
                active = m.active, format = m.format,
                tariff = m.tariff, stage = m.stage,
                passenger = m.passenger, destination = m.destination,
                pickup_label = m.pickupLabel,
                stars = m.stars, score = m.score,
                prompt = m.prompt,
                distance_to_target = m.distance_to_target or 0,
                fare_estimate = m.fare,
                route_distance = m.routeDistance or 0,
                eta = m.eta or 0,
                urgent = m.urgent == true,
                timer_kind = timerKind,
                timer_left = timeLeft,
                penalties = m.penalties or "",
                weight_kg = m.weightKg or 0,
                wait_bonus = m.waitBonus or 0,
            })
        end
    end)
end

M._emitMissionOffers = function()
    local m = M._mission
    if not m or type(m.offers) ~= "table" then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMissionOffers", {
                offers = m.offers, format = m.format, tariff = m.tariff,
            })
        end
    end)
end

M._emitMissionError = function(code, format)
    local m = M._mission
    local hasOffers = m and type(m.offers) == "table" and #m.offers > 0
    if m and (m.active == true or hasOffers) then
        if m.active == true and M._emitMissionHud then M._emitMissionHud() end
        if hasOffers and M._emitMissionOffers then M._emitMissionOffers() end
        return
    end
    local hadMission = m and m.active == true
    M._resetMission()
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMission", {
                active = false, failed = true,
                error_code = tostring(code or ""),
                format = tostring(format or ""),
            })
        end
    end)
    if hadMission and M._updateActiveGpsTarget then M._updateActiveGpsTarget() end
end

function M.onMission(raw)
    if M.modulesMissions == false then return end
    if type(raw) ~= "string" or raw == "" then return end
    local p = {}
    for token in (raw .. "|"):gmatch("([^|]*)|") do
        p[#p + 1] = token
    end
    local kind = p[1] or ""
    if kind:sub(1, 4) == "bus_" then
        if M._onBusMessage then M._onBusMessage(kind, p) end
        return
    end
    if kind == "offers" then
        M._resetMission()
        local m = M._mission
        m.format = p[2] or ""
        m.tariff = p[3] or ""
        local offers = {}
        local total = #p
        if total >= 18 and tonumber(p[4]) ~= nil and (total - 3) % 15 == 0 then
            local base = 4
            while base + 14 <= total do
                offers[#offers + 1] = {
                    index = #offers + 1,
                    order_id = tostring(p[base] or ""),
                    passenger = tostring(p[base + 1] or ""),
                    pickup_label = tostring(p[base + 2] or ""),
                    destination = tostring(p[base + 3] or ""),
                    x = tonumber(p[base + 4]) or 0,
                    y = tonumber(p[base + 5]) or 0,
                    z = tonumber(p[base + 6]) or 0,
                    dx = tonumber(p[base + 7]) or 0,
                    dy = tonumber(p[base + 8]) or 0,
                    dz = tonumber(p[base + 9]) or 0,
                    distance = tonumber(p[base + 10]) or 0,
                    eta = tonumber(p[base + 11]) or 0,
                    fare = tonumber(p[base + 12]) or 0,
                    urgent = p[base + 13] == "1",
                    weight_kg = math.max(0, math.floor(tonumber(p[base + 14]) or 0)),
                }
                base = base + 15
            end
        elseif total >= 17 and tonumber(p[4]) ~= nil and (total - 3) % 14 == 0 then
            local base = 4
            while base + 13 <= total do
                offers[#offers + 1] = {
                    index = #offers + 1,
                    order_id = tostring(p[base] or ""),
                    passenger = tostring(p[base + 1] or ""),
                    pickup_label = tostring(p[base + 2] or ""),
                    destination = tostring(p[base + 3] or ""),
                    x = tonumber(p[base + 4]) or 0,
                    y = tonumber(p[base + 5]) or 0,
                    z = tonumber(p[base + 6]) or 0,
                    dx = tonumber(p[base + 7]) or 0,
                    dy = tonumber(p[base + 8]) or 0,
                    dz = tonumber(p[base + 9]) or 0,
                    distance = tonumber(p[base + 10]) or 0,
                    eta = tonumber(p[base + 11]) or 0,
                    fare = tonumber(p[base + 12]) or 0,
                    urgent = p[base + 13] == "1",
                    weight_kg = 0,
                }
                base = base + 14
            end
        elseif total == 18 then
            for n = 1, 3 do
                local base = 4 + (n - 1) * 5
                if base + 4 <= total and p[base] ~= nil and p[base + 4] ~= nil then
                    offers[#offers + 1] = {
                        index = n,
                        passenger = tostring(p[base] or ""),
                        distance = tonumber(p[base + 1]) or 0,
                        x = tonumber(p[base + 2]) or 0,
                        y = tonumber(p[base + 3]) or 0,
                        z = tonumber(p[base + 4]) or 0,
                        weight_kg = 0,
                    }
                end
            end
        end
        m.offers = offers
        M._emitMissionOffers()
    elseif kind == "state" then
        local m = M._mission
        if m and m.active then
            m.stars = math.max(0, math.min(5, math.floor(tonumber(p[2]) or m.stars or 5)))
            m.score = math.max(0, math.floor(tonumber(p[3]) or m.score or 0))
            if p[5] ~= nil then m.penalties = tostring(p[5]) end
            local fareBase = tonumber(p[6])
            if fareBase and fareBase > 0 then m.fare = fareBase end
            local waitBonus = tonumber(p[7]) or 0
            if waitBonus ~= waitBonus or waitBonus < 0 or waitBonus == math.huge then waitBonus = 0 end
            m.waitBonus = waitBonus
            if M._emitMissionHud then M._emitMissionHud() end
        end
    elseif kind == "start" then
        M._resetMission()
        local m = M._mission
        m.active = true
        m.format = p[2] or ""
        m.tariff = p[3] or ""
        m.passenger = p[4] or ""
        local px, py, pz = tonumber(p[5]) or 0, tonumber(p[6]) or 0, tonumber(p[7]) or 0
        m.pickup = { x = px, y = py, z = pz }
        if p[8] and p[9] and p[10] then
            m.dropoff = { x = tonumber(p[8]) or 0, y = tonumber(p[9]) or 0, z = tonumber(p[10]) or 0 }
        end
        m.destination = p[11] or ""
        m.routeDistance = tonumber(p[12]) or 0
        m.eta = tonumber(p[13]) or 0
        if tonumber(p[14]) then m.fare = tonumber(p[14]) end
        m.urgent = p[15] == "1"
        m.waitLimit = tonumber(p[16]) or 0
        m.tripLimit = tonumber(p[17]) or 0
        m.loadLimit = tonumber(p[18]) or 0
        m.waitSoftLimit = tonumber(p[19]) or 0
        m.weightKg = math.max(0, math.floor(tonumber(p[20]) or 0))
        if m.waitLimit > 0 then m.waitDeadline = os.clock() + m.waitLimit end
        if m.waitSoftLimit > 0 and m.waitLimit > 0 then
            m.waitSoftDeadline = os.clock() + m.waitSoftLimit
        end
        m.stage = "to_pickup"
        m.target = m.pickup
        m.arriveSent = false
        m.prompt = nil
        if M._updateActiveGpsTarget then M._updateActiveGpsTarget() end
        M._emitMissionHud()
    elseif kind == "loaded" then
        local m = M._mission
        if not m then return end
        local dx, dy, dz = tonumber(p[2]) or 0, tonumber(p[3]) or 0, tonumber(p[4]) or 0
        m.dropoff = { x = dx, y = dy, z = dz }
        m.destination = p[5] or m.destination
        m.target = m.dropoff
        m.stage = "to_dropoff"
        m.prompt = nil
        m.waitDeadline = nil
        m.waitSoftDeadline = nil
        m.loadDeadline = nil
        local tripSec = tonumber(p[6])
        if tripSec and tripSec > 0 then m.tripLimit = tripSec end
        if m.tripLimit and m.tripLimit > 0 then
            m.tripDeadline = os.clock() + m.tripLimit
        end
        m.arriveSent = false
        m.arriveSentAt = nil
        m.doorStartedAt = nil
        m.doorOpenSent = false
        m.doorCloseSent = false
        m.doorRetries = 0
        if m.format == "taxi" and M._missionDummySet then M._missionDummySet() end
        if M._updateActiveGpsTarget then M._updateActiveGpsTarget() end
        M._emitMissionHud()
    elseif kind == "retarget" then
        local m = M._mission
        if m and m.active then
            local dx, dy, dz = tonumber(p[2]) or 0, tonumber(p[3]) or 0, tonumber(p[4]) or 0
            m.dropoff = { x = dx, y = dy, z = dz }
            m.destination = p[5] or m.destination
            local fare = tonumber(p[6])
            if fare then m.fare = fare end
            local tripSec = tonumber(p[7])
            if tripSec and tripSec > 0 then
                m.tripLimit = tripSec
                if m.tripDeadline then m.tripDeadline = os.clock() + m.tripLimit end
            end
            m.arriveSent = false
            m.arriveSentAt = nil
            if m.target and (m.stage == "to_dropoff" or m.stage == "unloading") then
                m.target = m.dropoff
            end
            if M._updateActiveGpsTarget then M._updateActiveGpsTarget() end
            if M._emitMissionHud then M._emitMissionHud() end
        end
    elseif kind == "leg" then
        local m = M._mission
        if m then
            local dx, dy, dz = tonumber(p[2]) or 0, tonumber(p[3]) or 0, tonumber(p[4]) or 0
            m.dropoff = { x = dx, y = dy, z = dz }
            m.destination = p[5] or m.destination
            m.target = m.dropoff
            m.stage = "to_dropoff"
            m.prompt = nil
            m.arriveSent = false
            m.arriveSentAt = nil
            m.doorStartedAt = nil
            m.doorOpenSent = false
            m.doorCloseSent = false
            m.doorRetries = 0
            m.doorRetryAt = nil
            m.loadDeadline = nil
            if M._updateActiveGpsTarget then M._updateActiveGpsTarget() end
            if M._emitMissionHud then M._emitMissionHud() end
        end
    elseif kind == "prompt" then
        local m = M._mission
        if not m then return end
        m.prompt = p[2] or ""
        -- The server flipped its stage when it sent the loading prompt;
        -- mirror that here so the door timer and HUD pick up the new state.
        if m.prompt == "wait_loading" then
            if m.stage == "to_pickup" then
                m.stage = "loading"
                m.waitDeadline = nil
                m.waitSoftDeadline = nil
                local veh = be and be:getPlayerVehicle(0)
                m.dmgPrev = M._missionCurrentDamage(veh) or 0
                m.damage = m.dmgPrev
                m.lastVel = nil
                m.sharpCalmAt = nil
                m.sharp = 0
                m.lastSharpReportAt = nil
                if m.loadLimit > 0 then m.loadDeadline = os.clock() + m.loadLimit end
            elseif m.stage == "to_dropoff" then
                m.stage = "unloading"
                if m.loadLimit > 0 then m.loadDeadline = os.clock() + m.loadLimit end
                if M._missionDummyClear then M._missionDummyClear() end
            elseif (m.stage == "loading" or m.stage == "unloading") and m.doorCloseSent then
                -- The server rejected the close (too far, early or rate-limited).
                -- Retry immediately only when already at the target; the periodic
                -- retry in _missionTick picks it up after returning to the zone.
                local target = m.stage == "loading" and m.pickup or m.dropoff
                local veh = be and be:getPlayerVehicle(0)
                local p = veh and veh.getPosition and veh:getPosition()
                local near = true
                if target and p then
                    local dx, dy = p.x - target.x, p.y - target.y
                    near = (dx * dx + dy * dy) <= 25 * 25
                end
                if near then
                    m.doorRetries = (m.doorRetries or 0) + 1
                    if m.doorRetries <= 5 then
                        m.doorCloseSent = false
                        m.doorStartedAt = os.clock() - 1.6
                        m.doorRetryAt = nil
                    end
                end
            end
        end
        M._emitMissionHud()
    elseif kind == "end" then
        local m = M._mission
        local payload = {
            active = false, ended = true,
            format = m and m.format or nil,
            tariff = m and m.tariff or nil,
            score = tonumber(p[2]) or (m and m.score) or 0,
            stars = tonumber(p[3]) or (m and m.stars) or 0,
            distance = tonumber(p[4]) or 0,
            time = tonumber(p[5]) or 0,
            reason = p[6] or "",
            penalties = p[7] or "",
        }
        pcall(function()
            if guihooks and guihooks.trigger then
                guihooks.trigger("KunetskaMission", payload)
            end
        end)
        M._resetMission()
        if m and m.active == true and M._updateActiveGpsTarget then M._updateActiveGpsTarget() end
    elseif kind == "abandoned" then
        local m = M._mission
        local reason = p[2] or ""
        if reason == "idle" then
            local wasActive = m and m.active == true
            M._resetMission()
            pcall(function()
                if guihooks and guihooks.trigger then
                    guihooks.trigger("KunetskaMission", { active = false, cleared = true })
                end
            end)
            if wasActive and M._updateActiveGpsTarget then M._updateActiveGpsTarget() end
        else
            local payload = {
                active = false, abandoned = true,
                format = m and m.format or nil,
                reason = reason,
                browsing = (reason == "abandoned" and (m == nil or m.active ~= true)),
            }
            pcall(function()
                if guihooks and guihooks.trigger then
                    guihooks.trigger("KunetskaMission", payload)
                end
            end)
            M._resetMission()
            if m and m.active == true and M._updateActiveGpsTarget then M._updateActiveGpsTarget() end
        end
    elseif kind == "error" then
        M._emitMissionError(p[2] or "start_failed", p[3] or "")
    elseif kind == "profile" then
        local history = {}
        local recent = p[9] or ""
        for token in recent:gmatch("[^;]+") do
            local fields = {}
            for piece in (token .. ","):gmatch("([^,]*),") do
                fields[#fields + 1] = piece
            end
            if #fields == 4 and fields[1] ~= "" then
                local stars = tonumber(fields[2])
                local score = tonumber(fields[3])
                local ts = tonumber(fields[4])
                if stars and score and ts and stars == stars and score == score and ts == ts
                    and stars ~= math.huge and score ~= math.huge and ts ~= math.huge
                    and stars ~= -math.huge and score ~= -math.huge and ts ~= -math.huge then
                    if #history < 10 then
                        history[#history + 1] = {
                            reason = fields[1],
                            stars = math.max(0, math.min(5, math.floor(stars))),
                            score = score,
                            ts = ts,
                        }
                    end
                end
            end
        end
        local window = tonumber(p[8])
        local function rate(value, default)
            local n = tonumber(value)
            if not n or n ~= n or n == math.huge or n == -math.huge then return default end
            return math.max(0, math.min(100, n))
        end
        local prof = {
            total = tonumber(p[2]) or 0,
            score = tonumber(p[3]) or 0,
            avg_stars = tonumber(p[4]) or 0,
            best_streak = tonumber(p[5]) or 0,
            failures = tonumber(p[6]) or 0,
            tariff = p[7] or "",
            window = (window and window == window and window ~= math.huge and window ~= -math.huge)
                and math.max(0, math.floor(window)) or 0,
            acceptance_rate = rate(p[10], 0),
            cancellation_rate = rate(p[11], 0),
            priority = rate(p[12], 50),
            history = history,
        }
        pcall(function()
            if guihooks and guihooks.trigger then
                guihooks.trigger("KunetskaMissionProfile", prof)
            end
        end)
    elseif kind == "request_route" then
        local m = M._mission
        if m then m.routeSearchId = tostring(p[7] or "") end
        if not (m and m.active) then
            local fmt = m and m.format or ""
            pcall(function()
                if guihooks and guihooks.trigger then
                    guihooks.trigger("KunetskaMission", {
                        active = false, browsing = true, format = fmt,
                    })
                end
            end)
        end
        M._missionPickRoutes(tonumber(p[2]) or 200, tonumber(p[3]) or 3000,
            tonumber(p[4]) or 0, tonumber(p[5]) or 0, tonumber(p[6]) or 0)
    elseif kind == "request_point" then
        M._missionPickRoadPoint(p[2] or "pickup", p[3], p[4], p[5], p[6], p[7])
    elseif kind == "route_query" then
        if M._missionRouteQuery then M._missionRouteQuery(p) end
    end
end
M._missionDoorLua = function(mode, action)
    local delivery = mode == "delivery"
    local bus = mode == "bus"
    local fn = action == "open" and "detachGroup" or "tryAttachGroupImpulse"
    return string.format([[
local function missionDoorPick(delivery, bus)
  local groups = {}
  if controller and controller.getControllersByType then
    for _, c in pairs(controller.getControllersByType("advancedCouplerControl") or {}) do
      if type(c) == "table" and type(c.name) == "string" then groups[#groups + 1] = c end
    end
  end
  local function lowName(c) return tostring(c.name or ""):lower() end
  local function pick(patterns)
    local out = {}
    for _, pattern in ipairs(patterns) do
      for _, c in ipairs(groups) do
        if lowName(c):find(pattern, 1, true) then out[#out + 1] = c end
      end
      if #out > 0 then return out end
    end
    return out
  end
  if delivery then
    local out = pick({ "trunk", "tailgate", "barndoor", "reardoor", "liftgate", "boot", "cargo", "sidedoor_f", "sidedoor" })
    if #out > 0 then return out end
  end
  if bus then
    local out = {}
    for _, c in ipairs(groups) do
      local name = lowName(c)
      local isDoor = name:find("door", 1, true) or name:find("passenger", 1, true)
      local bad = name:find("driver", 1, true) or name:find("left", 1, true)
        or name:find("door_fl", 1, true) or name:find("door_rl", 1, true)
        or name:find("hood", 1, true) or name:find("trunk", 1, true)
        or name:find("tailgate", 1, true) or name:find("barndoor", 1, true)
        or name:find("cargo", 1, true) or name:find("boot", 1, true)
        or name:find("liftgate", 1, true)
      local right = name:find("door_fr", 1, true) or name:find("door_rr", 1, true)
        or name:find("door_r", 1, true) or name:find("passenger", 1, true)
        or name:find("sidedoor_r", 1, true) or name:find("door_right", 1, true)
      if isDoor and right and not bad then out[#out + 1] = c end
    end
    if #out > 0 then return out end
  end
  local passenger = pick({ "door_fr", "passenger", "door_r_coupler", "door_right", "door_rr" })
  if #passenger > 0 then return passenger end
  local out = {}
  for _, c in ipairs(groups) do
    local name = lowName(c)
    if name:find("door", 1, true) and not name:find("hood", 1, true)
        and not name:find("fl", 1, true) and not name:find("rl", 1, true)
        and not name:find("left", 1, true) and not name:find("driver", 1, true) then
      out[#out + 1] = c
      break
    end
  end
  return out
end
for _, c in ipairs(missionDoorPick(%s, %s)) do
  if c.%s then c.%s() end
end
]], tostring(delivery), tostring(bus), fn, fn)
end

M._missionDoorsAction = function(veh, mode, action)
    if not veh or not veh.queueLuaCommand then return false end
    local ok = pcall(function()
        veh:queueLuaCommand(M._missionDoorLua(mode, action))
    end)
    return ok
end

M._missionCurrentDamage = function(veh)
    if not veh then return nil end
    local dmg = nil
    pcall(function()
        if veh.getSectionDamageSum then
            dmg = tonumber(veh:getSectionDamageSum())
        end
        if dmg == nil and veh.getDeformation then
            dmg = tonumber(veh:getDeformation())
        end
    end)
    return dmg
end

-- Flush a final 1%+ damage delta before the unloading door closes so the
-- delivery/taxi total includes damage taken since the last 2 s check.
-- Sub-1% deltas are dropped without accumulating.
M._missionFlushDamage = function(m, veh, now)
    if not m then return end
    local dmg = M._missionCurrentDamage(veh) or 0
    local delta = dmg - (m.dmgPrev or dmg)
    if delta >= 1 - 1e-9 then
        pcall(TriggerServerEvent, "ke_mission_damage",
            tostring(math.max(1, delta)) .. "|final")
    end
    m.dmgPrev = dmg
    m.damage = dmg
end

M._missionTick = function(dt)
    if M.modulesMissions == false then return end
    local m = M._mission
    if not m or not m.active then return end
    local veh = be and be:getPlayerVehicle(0)
    if not veh then return end
    local now = os.clock()
    local step = tonumber(dt) or 0
    local pos = veh:getPosition()
    local vel = veh:getVelocity()

    -- Road distance to the current target for the HUD readout. Recomputed
    -- immediately when the target moves, otherwise throttled to every 2 s;
    -- fallback is the 2D straight line times 1.3 when the planner is absent.
    if pos and m.target then
        local tx, ty, tz = m.target.x, m.target.y, m.target.z or 0
        local targetChanged = m.routeDistTarget == nil
            or m.targetRouteX ~= tx or m.targetRouteY ~= ty or m.targetRouteZ ~= tz
        if targetChanged or (now - (m.routeDistAt or 0)) >= 2.0 then
            local ddx, ddy = pos.x - tx, pos.y - ty
            local straight2d = math.sqrt(ddx * ddx + ddy * ddy)
            local dist, planned = 0, false
            if M._missionRouteBetween then
                dist, planned = M._missionRouteBetween(
                    { x = pos.x, y = pos.y, z = pos.z or 0 },
                    { x = tx, y = ty, z = tz }, M._missionRouteMaxRatio)
            end
            if type(dist) ~= "number" or dist ~= dist then dist = 0 end
            if not planned then dist = straight2d * 1.3 end
            m.distance_to_target = dist
            m.routeDistTarget = dist
            m.routeDistAt = now
            m.targetRouteX, m.targetRouteY, m.targetRouteZ = tx, ty, tz
        else
            m.distance_to_target = m.routeDistTarget or m.distance_to_target or 0
        end
    end
    -- Push the updated distance to the HUD twice a second; the HUD only
    -- receives KunetskaMission on state changes, so without this the
    -- distance readout stays at its initial 0.
    if now - (m.lastHudEmitAt or 0) >= 0.5 then
        m.lastHudEmitAt = now
        if M._emitMissionHud then M._emitMissionHud() end
    end

    -- 1. Arrival check every 0.5 s. If the server did not answer the arrive
    -- (dropped packet, moving car, coordinate check), retry after 2.5 s until
    -- prompt|wait_loading confirms it.
    if (m.stage == "to_pickup" or m.stage == "to_dropoff") and m.arriveSent
        and m.arriveSentAt and m.prompt ~= "wait_loading"
        and (now - m.arriveSentAt) >= 2.5 then
        m.arriveSent = false
        m.arriveSentAt = nil
    end
    if (m.stage == "to_pickup" or m.stage == "to_dropoff") and m.target and not m.arriveSent
        and pos and (now - (m.lastCheckAt or 0)) >= 0.5 then
        m.lastCheckAt = now
        local dx, dy = pos.x - m.target.x, pos.y - m.target.y
        local dist2d = math.sqrt(dx * dx + dy * dy)
        local speed = 1000
        if vel then
            speed = math.sqrt(vel.x * vel.x + vel.y * vel.y + vel.z * vel.z)
        end
        if dist2d <= 10 and speed < 1.0 then
            m.arriveSent = true
            m.arriveSentAt = now
            pcall(TriggerServerEvent, "ke_mission_arrive",
                string.format("%.2f|%.2f|%.2f", pos.x, pos.y, pos.z))
        end
    end

    -- 2. Harsh driving detection. Only truly violent manoeuvres count:
    -- normal cornering peaks at 6-10 m/s^2 lateral, emergency braking at
    -- 15-20. The threshold is 18 (well above any legitimate driving) and
    -- damage reports are rate-limited to once per 1 s so the server's
    -- harsh_cooldown minimum (1) works while a single slide cannot spam.
    -- A long hitch or a teleport jump
    -- skips the acceleration calculation and only resets the velocity base.
    local moved = 0
    if pos and m.lastPos then
        local tx, ty, tz = pos.x - m.lastPos.x, pos.y - m.lastPos.y, pos.z - m.lastPos.z
        moved = math.sqrt(tx * tx + ty * ty + tz * tz)
    end
    local skipSharp = step > 0.2 or moved > 30
    if pos then m.lastPos = { x = pos.x, y = pos.y, z = pos.z } end
    if vel then
        if m.lastVel and not skipSharp then
            if step <= 0 then step = 1 / 60 end
            local dvx = vel.x - m.lastVel.x
            local dvy = vel.y - m.lastVel.y
            local dv = math.sqrt(dvx * dvx + dvy * dvy)
            local ax = dvx / step
            local ay = dvy / step
            local accel = math.sqrt(ax * ax + ay * ay)
            -- A velocity snap of several m/s in one frame is a teleport,
            -- reset, recover or collision impulse, not harsh driving.
            if dv > 6.0 then
                m.sharpCalmAt = nil
            elseif accel > 18.0 then
                m.sharp = (m.sharp or 0) + 1
                m.sharpCalmAt = nil
                if (m.stage == "loading" or m.stage == "to_dropoff" or m.stage == "unloading")
                    and m.format ~= "delivery"
                    and now - (m.lastSharpReportAt or 0) >= 1 then
                    m.lastSharpReportAt = now
                    pcall(TriggerServerEvent, "ke_mission_damage", "0.5|harsh")
                end
            elseif accel < 5.0 then
                if not m.sharpCalmAt then m.sharpCalmAt = now end
                if now - m.sharpCalmAt >= 3 then
                    m.sharp = 0
                    m.sharpCalmAt = nil
                end
            else
                m.sharpCalmAt = nil
            end
        end
        m.lastVel = { x = vel.x, y = vel.y, z = vel.z }
    end

    -- 3. Vehicle deformation check every 2 s. Section damage sum is the
    -- modern 0.40 metric; getDeformation is the older fallback. Each delta
    -- below 1% is dropped as noise and never accumulates.
    if now - (m.lastDmgCheckAt or 0) >= 2 then
        m.lastDmgCheckAt = now
        local dmg = M._missionCurrentDamage(veh) or 0
        local stageOk = m.stage == "loading"
            or m.stage == "to_dropoff" or m.stage == "unloading"
        if m.dmgPrev == nil then
            m.dmgPrev = dmg
        else
            local delta = dmg - m.dmgPrev
            if stageOk and delta >= 1 - 1e-9 then
                pcall(TriggerServerEvent, "ke_mission_damage",
                    tostring(math.max(1, delta)))
            end
            m.dmgPrev = dmg
        end
        m.damage = dmg
    end

    -- 4. Door cycle while loading/unloading: open only the passenger door for
    -- taxi or the trunk/cargo door for delivery via targeted
    -- advancedCouplerControl groups, then tell the server.
    if m.stage == "loading" or m.stage == "unloading" then
        if not m.doorStartedAt then
            m.doorStartedAt = now
            m.doorOpenSent = false
            m.doorCloseSent = false
            m.doorRetryAt = nil
            M._missionDoorsAction(veh, m.format, "open")
            pcall(TriggerServerEvent, "ke_mission_door", "open")
        end
        local elapsed = now - m.doorStartedAt
        if not m.doorCloseSent and elapsed >= 1.8 then
            m.doorCloseSent = true
            m.doorRetryAt = now + 2.5
            if m.stage == "unloading" then M._missionFlushDamage(m, veh, now) end
            M._missionDoorsAction(veh, m.format, "close")
            pcall(TriggerServerEvent, "ke_mission_door", "close")
        elseif m.doorCloseSent and m.doorRetryAt and now >= m.doorRetryAt then
            local target = m.stage == "loading" and m.pickup or m.dropoff
            local near = true
            if target and pos then
                local dx, dy = pos.x - target.x, pos.y - target.y
                near = (dx * dx + dy * dy) <= 25 * 25
            end
            if near then
                m.doorRetryAt = now + 2.5
                if m.stage == "unloading" then M._missionFlushDamage(m, veh, now) end
                M._missionDoorsAction(veh, m.format, "close")
                pcall(TriggerServerEvent, "ke_mission_door", "close")
            end
        end
    end
end

-- Global HUD bridges for solo missions (stubs in scripts/KunetskaEvents/modScript.lua).
function ke_mission_start(format)
    if M.modulesMissions == false then return false end
    local veh = be and be:getPlayerVehicle(0)
    if not veh then
        M._emitMissionError("no_vehicle", format)
        return false
    end
    local hp = nil
    pcall(function()
        local cv = core_vehicles
        if not cv then
            local ok, mod = pcall(require, "core/vehicles")
            if ok and type(mod) == "table" then cv = mod end
        end
        if cv and cv.getVehicleDetails then
            local vid = M._missionVehId and M._missionVehId(veh)
            local d = cv.getVehicleDetails(vid)
            local p = d and d.configs and tonumber(d.configs.Power)
            if p and p > 0 then hp = math.floor(p + 0.5) end
        end
    end)
    if not hp then hp = 150 end
    local model = ""
    pcall(function()
        if veh.getJBeamFilename then
            model = tostring(veh:getJBeamFilename() or "")
        elseif veh.getModelName then
            model = tostring(veh:getModelName() or "")
        end
    end)
    model = model:gsub("[%s|%c]", "")
    if #model > 64 then model = model:sub(1, 64) end
    if TriggerServerEvent then
        -- Starting a mission cancels any bus browsing session on the server;
        -- drop a stale bus error locally too, since bus_idle may never arrive.
        local b = M._bus
        if type(b) == "table" and b.active ~= true and b.error ~= nil then
            b.error = nil
            if M._emitBusHud then M._emitBusHud() end
        end
        pcall(TriggerServerEvent, "ke_mission_start",
            tostring(format or "") .. "|" .. tostring(hp) .. "|" .. model)
        return true
    end
    return false
end
M.ke_mission_start = ke_mission_start

function ke_mission_profile()
    if M.modulesMissions == false then return false end
    pcall(function()
        if TriggerServerEvent then
            TriggerServerEvent("ke_mission_profile_request", "")
        end
    end)
    return TriggerServerEvent ~= nil
end
M.ke_mission_profile = ke_mission_profile

function ke_mission_accept(index)
    if M.modulesMissions == false then return false end
    if TriggerServerEvent then
        local payload = tostring(index)
        local m = M._mission
        local offers = m and m.offers
        local offer = nil
        if type(offers) == "table" then
            local key = tostring(index)
            -- Exact order_id match wins across the whole list, so a later
            -- card can never be shadowed by an earlier card's position.
            for _, item in ipairs(offers) do
                if type(item) == "table" and item.order_id ~= nil
                    and tostring(item.order_id) ~= ""
                    and tostring(item.order_id) == key then
                    offer = item
                    break
                end
            end
            if not offer then
                for i, item in ipairs(offers) do
                    if type(item) == "table" then
                        local hasId = item.order_id ~= nil and tostring(item.order_id) ~= ""
                        if hasId then
                            if item.index ~= nil and tostring(item.index) == key then
                                offer = item
                                break
                            end
                        elseif tostring(item.index or i) == key then
                            offer = item
                            break
                        end
                    end
                end
            end
        end
        if offer and M._missionApproachDistance then
            local approach = M._missionApproachDistance(offer)
            if type(approach) == "number" and approach == approach and approach > 0 then
                payload = payload .. "|" .. tostring(math.floor(approach + 0.5))
            end
        end
        pcall(TriggerServerEvent, "ke_mission_accept", payload)
        return true
    end
    return false
end
M.ke_mission_accept = ke_mission_accept

function ke_mission_cancel()
    if M.modulesMissions == false then return false end
    if TriggerServerEvent then
        TriggerServerEvent("ke_mission_abandon", "")
        return true
    end
    return false
end
M.ke_mission_cancel = ke_mission_cancel

function ke_mission_hud_ready()
    -- HUD смонтировался поздно: переотправь состояние
    if M._mission and M._mission.active then
        M._emitMissionHud()
    end
    if M._mission and type(M._mission.offers) == "table" and #M._mission.offers > 0 then
        M._emitMissionOffers()
    end
    if M.modulesMissions ~= false then
        if M._emitBusHud and M._bus then M._emitBusHud() end
        pcall(function()
            if TriggerServerEvent then TriggerServerEvent("ke_bus_hello", "1") end
        end)
    end
end
M.ke_mission_hud_ready = ke_mission_hud_ready

-- ===========================================================================
-- BUS SHIFT CLIENT (ke_mission bus_* messages)
-- State lives in M._bus; no top-level locals (LuaJIT limits).
-- ===========================================================================
M._busNum = function(value, default)
    local n = tonumber(value)
    if not n or n ~= n or n == math.huge or n == -math.huge then return default end
    return n
end

M._busInt = function(value, default)
    local n = M._busNum(value, nil)
    if not n then return default end
    return math.floor(n)
end

M._busBool = function(value)
    if value == true or value == 1 then return true end
    if type(value) == "string" then
        local s = value:lower()
        return s == "1" or s == "true" or s == "yes"
    end
    return false
end

M._busCleanText = function(raw)
    local s = tostring(raw or "")
    s = s:gsub("[|,;\r\n\t]", " ")
    s = s:gsub("%s+", " ")
    s = s:gsub("^%s+", "")
    s = s:gsub("%s+$", "")
    return s
end

M._busTruncateLabel = function(s)
    if #s > 60 then
        local cut = 60
        pcall(function()
            if utf8 and utf8.offset then
                cut = (utf8.offset(s, 61) or (#s + 1)) - 1
            end
        end)
        s = s:sub(1, cut)
    end
    return s
end

M._busSanitizeLabel = function(raw, fallbackIndex)
    local s = M._busTruncateLabel(M._busCleanText(raw))
    if s == "" then
        s = "Остановка " .. tostring(math.max(1, tonumber(fallbackIndex) or 1))
    end
    return s
end

M._busPenaltyTokens = function(raw)
    local tokens = {}
    if type(raw) ~= "string" then return tokens end
    for token in raw:gmatch("[^;]+") do
        local t = token:gsub("^%s+", ""):gsub("%s+$", "")
        if t ~= "" then tokens[#tokens + 1] = t end
    end
    return tokens
end

M._busRouteNo = function(lineNo, kind)
    local out = tostring(lineNo or "")
    if kind == "ring" then out = out .. "К" end
    return out
end

M._busStraight = function(a, b)
    local dx = (a.x or 0) - (b.x or 0)
    local dy = (a.y or 0) - (b.y or 0)
    local dz = (a.z or 0) - (b.z or 0)
    return math.sqrt(dx * dx + dy * dy + dz * dz)
end

M._busStraight2D = function(a, b)
    local dx = (a.x or 0) - (b.x or 0)
    local dy = (a.y or 0) - (b.y or 0)
    return math.sqrt(dx * dx + dy * dy)
end

M._busNewState = function(shiftTrips, shiftTotal, capacity)
    return {
        available = true, active = false,
        tripId = nil, lineId = nil, lineNo = nil, kind = nil, dir = 0, reverse = false,
        direction = "", terminal = "", approx = false,
        stops = {}, stopIndex = 0, stopsTotal = 0, phase = "", doors = "closed",
        stopStates = "", onboard = 0, capacity = capacity or 20, distEnd = 0,
        timerKind = "", timerSec = 0, timerLimit = 0, timerDeadline = nil,
        stars = 5, score = 0, penalties = "", missedStops = 0,
        shiftTrips = M._busNum(shiftTrips, 0), shiftTotal = M._busNum(shiftTotal, 0),
        offers = {}, result = nil, continuation = nil, error = nil, seq = -1,
        distanceNext = 0, routeDistKey = nil, routeDistAt = 0,
        lastCheckAt = 0, arriveSent = false, arriveSentAt = nil, skipSent = nil,
        doorCmdState = "closed", doorOpenedStop = nil, doorLastPhase = nil,
        dummySeats = {}, dummySeatSet = {}, dummyVehId = nil, dummyTarget = nil, dummyNextAt = 0,
        serviceStarted = false, serviceBaseline = false, lastDmgCheckAt = 0, dmgPrev = nil,
        lastVel = nil, lastPos = nil, sharp = 0, sharpCalmAt = nil, lastSharpReportAt = nil,
        lastHudEmitAt = 0, routeRequests = 0, routeAttempts = 0,
        continuationDeadline = nil,
        browsing = false, searchId = "", target = nil, damageSeq = 0,
        teleportTrip = nil, teleportVehId = nil, teleportGraceUntil = 0, teleportRetryAt = 0,
        teleportPending = false, teleportPendingTrip = nil, teleportPendingPrevTrip = nil,
    }
end

M._busEnsure = function()
    if type(M._bus) ~= "table" then M._bus = M._busNewState(0, 0, 20) end
    return M._bus
end

M._busSyncTarget = function(b)
    if type(b) ~= "table" then return nil end
    if b.active and type(b.stops) == "table" then
        local idx = tonumber(b.stopIndex) or 0
        local stop = b.stops[idx]
        if type(stop) == "table" and tonumber(stop.x) and tonumber(stop.y) then
            b.target = {
                x = tonumber(stop.x), y = tonumber(stop.y), z = tonumber(stop.z) or 0,
                label = stop.label,
            }
            return b.target
        end
    end
    b.target = nil
    return nil
end

M._busSyncNav = function(b)
    if type(b) == "table" then M._busSyncTarget(b) end
    if M._updateActiveGpsTarget then pcall(M._updateActiveGpsTarget) end
end

M._busTeleportBlocked = function()
    local r = M._race
    if type(r) == "table" then
        if r.raceActive == true or r.finishPos ~= nil or r.localFinished == true then
            return true
        end
    end
    if M._raceFormatKey == "duel" and M._racePath and M._racePath.route ~= nil then
        return true
    end
    return false
end

M._busTeleportToStart = function(b)
    if type(b) ~= "table" or type(b.stops) ~= "table" then return false end
    local stop = b.stops[1]
    if type(stop) ~= "table" then return false end
    local x, y, z = tonumber(stop.x), tonumber(stop.y), tonumber(stop.z or 0)
    if not (x and y and z) then return false end
    if M._busTeleportBlocked() then return false end
    local veh = nil
    pcall(function()
        if be and be.getPlayerVehicle then veh = be:getPlayerVehicle(0) end
    end)
    if not veh then return false end
    local vehId = nil
    if M._missionVehId then
        pcall(function() vehId = M._missionVehId(veh) end)
    end
    if b.teleportVehId == nil then
        b.teleportVehId = vehId
    elseif vehId ~= nil and b.teleportVehId ~= vehId then
        b.teleportTrip = b.tripId
        return true
    end
    local function distToStop()
        local pos = nil
        if veh.getPosition then
            pcall(function() pos = veh:getPosition() end)
        end
        if pos == nil then return nil end
        local px, py, pz = tonumber(pos.x), tonumber(pos.y), tonumber(pos.z)
        if not (px and py and pz) then return nil end
        local dx, dy, dz = px - x, py - y, pz - z
        return math.sqrt(dx * dx + dy * dy + dz * dz)
    end
    local before = distToStop()
    if before and before <= 6 then
        b.teleportTrip = b.tripId
        return true
    end
    local dir = nil
    local nextStop = b.stops[2]
    if type(nextStop) == "table" then
        local dx = (tonumber(nextStop.x) or x) - x
        local dy = (tonumber(nextStop.y) or y) - y
        local len = math.sqrt(dx * dx + dy * dy)
        if len > 0.01 then dir = vec3(dx / len, dy / len, 0) end
    end
    if not dir and veh.getDirectionVector then
        pcall(function()
            local d = veh:getDirectionVector()
            if d then
                local len = math.sqrt((tonumber(d.x) or 0) ^ 2 + (tonumber(d.y) or 0) ^ 2)
                if len > 0.01 then
                    dir = vec3((tonumber(d.x) or 0) / len, (tonumber(d.y) or 0) / len, 0)
                end
            end
        end)
    end
    if not dir then dir = vec3(0, 1, 0) end
    local rot = quatFromDir(dir, vec3(0, 0, 1))
    local attempted = false
    local hardFail = false
    if spawn and spawn.safeTeleport then
        local okCall, res = pcall(spawn.safeTeleport, veh, vec3(x, y, z), rot, nil, nil, nil, nil, false)
        if okCall and res == false then
            hardFail = true
        elseif okCall then
            attempted = true
        end
    end
    if not attempted and not hardFail then
        pcall(function()
            veh:setPositionRotation(x, y, z + 0.8, rot.x, rot.y, rot.z, rot.w or 1)
        end)
        attempted = true
    end
    if not attempted then return false end
    local after = distToStop()
    if not after or after > 10 then return false end
    pcall(function()
        if veh.queueLuaCommand then
            veh:queueLuaCommand("if v and v.setVelocity then v:setVelocity(vec3(0,0,0)) end")
        end
    end)
    pcall(function()
        if veh.applyClusterVelocityScaleAdd then
            local refNode = (veh.getRefNodeId and veh:getRefNodeId()) or 0
            veh:applyClusterVelocityScaleAdd(refNode, 0, 0, 0, 0)
        end
    end)
    local now = os.clock()
    b.teleportGraceUntil = now + 2.0
    b.dmgPrev = nil
    b.serviceBaseline = false
    b.lastDmgCheckAt = 0
    b.lastVel = nil
    b.lastPos = nil
    b.sharp = 0
    b.sharpCalmAt = nil
    b.lastSharpReportAt = now
    b.distanceNext = 0
    b.routeDistKey = nil
    b.routeDistAt = 0
    b.arriveSent = false
    b.arriveSentAt = nil
    b.skipSent = nil
    b.lastCheckAt = 0
    b.teleportTrip = b.tripId
    M._busSyncNav(b)
    return true
end

M._busConsumeTeleportPending = function(b, tripId)
    if type(b) ~= "table" then return end
    local id = tostring(tripId or "")
    if id == "" then return end
    if b.teleportPending == true and id ~= tostring(b.teleportPendingPrevTrip or "") then
        b.teleportPendingTrip = id
        b.teleportPending = false
        b.teleportPendingPrevTrip = nil
    end
end

M._busMaybeTeleportStart = function(b, fromTick)
    if type(b) ~= "table" or not b.active then return end
    local tripId = tostring(b.tripId or "")
    if tripId == "" or b.teleportTrip == tripId then return end
    if b.teleportPendingTrip ~= tripId then return end
    if tonumber(b.stopIndex) ~= 1 or b.phase ~= "to_stop" or b.serviceStarted then return end
    local now = os.clock()
    if fromTick and (b.teleportRetryAt or 0) <= 0 then return end
    if now < (b.teleportRetryAt or 0) then return end
    if M._busTeleportToStart(b) then
        b.teleportTrip = tripId
        b.teleportPendingTrip = nil
        b.teleportRetryAt = 0
    else
        b.teleportRetryAt = now + 1.0
    end
end

M._busDummyClear = function(b)
    if type(b) ~= "table" then return end
    local seats = b.dummySeats
    local vehId = b.dummyVehId
    if type(seats) == "table" and #seats > 0 then
        pcall(function()
            local so = M._missionSeatApi and M._missionSeatApi()
            if not so then return end
            for i = #seats, 1, -1 do
                local seatId = seats[i]
                if seatId ~= nil then
                    if so.clearDummyOccupant then
                        pcall(so.clearDummyOccupant, vehId, seatId)
                    elseif so.clearDummyOccupants then
                        pcall(so.clearDummyOccupants, vehId)
                        break
                    end
                end
            end
        end)
    end
    b.dummySeats = {}
    b.dummySeatSet = {}
    b.dummyVehId = nil
    b.dummyTarget = nil
end

M._busCloseDoorCmd = function(b, veh)
    if type(b) ~= "table" or b.doorCmdState ~= "open" then return end
    local v = veh
    if not v then
        pcall(function()
            if be and be.getPlayerVehicle then v = be:getPlayerVehicle(0) end
        end)
    end
    if v and M._missionDoorsAction then M._missionDoorsAction(v, "bus", "close") end
    b.doorCmdState = "closed"
    b.doorOpenedStop = nil
end

M._busCleanupVisual = function(b)
    if type(b) ~= "table" then return end
    M._busDummyClear(b)
    M._busCloseDoorCmd(b)
end

M._resetBus = function(emit, keepShift, newTrips, newTotal)
    local old = M._bus
    if old then M._busCleanupVisual(old) end
    local st, sf, cap = 0, 0, 20
    if old then
        st = old.shiftTrips or 0
        sf = old.shiftTotal or 0
        cap = old.capacity or 20
    end
    if keepShift == false then st, sf = 0, 0 end
    if newTrips ~= nil then st = M._busNum(newTrips, 0) end
    if newTotal ~= nil then sf = M._busNum(newTotal, 0) end
    M._bus = M._busNewState(st, sf, cap)
    if M._busSyncNav then M._busSyncNav(M._bus) end
    if emit and M._emitBusHud then M._emitBusHud() end
    return M._bus
end

M._busSetError = function(code, detail, emit)
    local b = M._busEnsure()
    b.error = { code = tostring(code or ""), detail = tostring(detail or "") }
    b.browsing = false
    if emit ~= false and M._emitBusHud then M._emitBusHud() end
end

M._busFailRoute = function(code, detail)
    local b = M._busEnsure()
    local c = tostring(code or "")
    local d = tostring(detail or ""):gsub("|", " ")
    b.error = { code = c, detail = d }
    b.offers = {}
    b.browsing = false
    local sid = tostring(b.searchId or "")
    local payload = c .. "|" .. d
    if sid ~= "" then payload = payload .. "|" .. sid end
    pcall(function()
        if TriggerServerEvent then
            TriggerServerEvent("ke_bus_route_failed", payload)
        end
    end)
    if M._emitBusHud then M._emitBusHud() end
    return false
end

M._busReportDamage = function(b, amount, harsh)
    if type(b) ~= "table" then return false end
    local tripId = tostring(b.tripId or "")
    if tripId == "" then return false end
    b.damageSeq = (tonumber(b.damageSeq) or 0) + 1
    local payload = tripId .. "|" .. tostring(b.damageSeq) .. "|" .. tostring(amount or 0)
    if harsh then payload = payload .. "|harsh" end
    pcall(function()
        if TriggerServerEvent then TriggerServerEvent("ke_bus_damage", payload) end
    end)
    return true
end

M._busCapacityFor = function(vehId)
    local count, okApi = nil, false
    pcall(function()
        local so = M._missionSeatApi and M._missionSeatApi()
        if not (so and so.getSeats) then return end
        local seats = so.getSeats(vehId)
        if type(seats) ~= "table" then return end
        okApi = true
        local n = 0
        for _, s in ipairs(seats) do
            if type(s) == "table" and not s.isDriver and tostring(s.seatId or "") ~= "driver" then
                n = n + 1
            end
        end
        count = n
    end)
    if not okApi then return 20 end
    if not count or count < 1 then return 1 end
    return count
end

M._busDummySync = function(b, veh, now, force)
    if type(b) ~= "table" then return end
    if not force and now < (b.dummyNextAt or 0) then return end
    b.dummyNextAt = now + 0.5
    local vehId = M._missionVehId and M._missionVehId(veh) or nil
    if b.dummyVehId ~= nil and vehId ~= nil and b.dummyVehId ~= vehId then
        M._busDummyClear(b)
    end
    local cap = M._busNum(b.capacity, 20)
    if cap <= 0 then cap = 20 end
    local onboard = M._busNum(b.onboard, 0)
    local target = 0
    if b.active and onboard > 0 then
        target = math.min(4, math.ceil(onboard / cap * 4))
    end
    if target < 0 then target = 0 end
    if target == 0 then
        if b.dummyVehId ~= nil or (type(b.dummySeats) == "table" and #b.dummySeats > 0) then
            M._busDummyClear(b)
        end
        b.dummyTarget = 0
        return
    end
    if vehId == nil then return end
    local so = M._missionSeatApi and M._missionSeatApi()
    if not (so and so.getSeats and so.setDummyOccupant) then
        b.dummyTarget = target
        return
    end
    if b.dummyVehId == nil then b.dummyVehId = vehId end
    if b.dummyVehId ~= vehId then return end
    local okSeats, seats = pcall(so.getSeats, vehId)
    if not okSeats or type(seats) ~= "table" then
        b.dummyTarget = target
        return
    end
    if type(b.dummySeats) ~= "table" then b.dummySeats = {} end
    if type(b.dummySeatSet) ~= "table" then b.dummySeatSet = {} end
    local function hasSeat(list, id)
        for _, s in ipairs(list) do if s == id then return true end end
        return false
    end
    while #b.dummySeats > target do
        local seatId = table.remove(b.dummySeats)
        if b.dummySeatSet then b.dummySeatSet[seatId] = nil end
        pcall(function()
            if so.clearDummyOccupant then
                so.clearDummyOccupant(vehId, seatId)
            elseif so.clearDummyOccupants then
                so.clearDummyOccupants(vehId)
            end
        end)
    end
    if #b.dummySeats < target then
        for _, s in ipairs(seats) do
            if #b.dummySeats >= target then break end
            if type(s) == "table" and not s.isDriver and not s.occupied and s.seatId ~= nil then
                local sid = s.seatId
                local sidStr = tostring(sid)
                local already = hasSeat(b.dummySeats, sid) or hasSeat(b.dummySeats, sidStr)
                if not already and sidStr ~= "driver" and not (b.dummySeatSet and b.dummySeatSet[sid]) then
                    local okSet, res = pcall(so.setDummyOccupant, vehId, sid, 80)
                    if okSet and res then
                        b.dummySeats[#b.dummySeats + 1] = sid
                        b.dummySeatSet[sid] = true
                    end
                end
            end
        end
    end
    b.dummyTarget = target
end

M._busStopStateWord = function(ch, index, stopIndex, active)
    if ch == "p" then return "passed" end
    if ch == "a" then return "active" end
    if ch == "m" then return "missed" end
    if ch == "f" then return "future" end
    if not active then return "future" end
    if index < stopIndex then return "passed" end
    if index == stopIndex then return "active" end
    return "future"
end

M._emitBusHud = function()
    local b = M._busEnsure()
    local now = os.clock()
    local active = b.active == true
    local route = nil
    local stopCount = 0
    if active then
        local stopsOut = {}
        local stops = b.stops or {}
        stopCount = #stops
        local stopIndex = tonumber(b.stopIndex) or 0
        local statesStr = tostring(b.stopStates or "")
        for i, stop in ipairs(stops) do
            local ch = statesStr:sub(i, i)
            if ch == "" then ch = nil end
            stopsOut[#stopsOut + 1] = {
                id = tostring(i),
                index = i,
                label = tostring(stop.label or ""),
                flags = tostring(stop.flags or ""),
                state = M._busStopStateWord(ch, i, stopIndex, true),
            }
        end
        local lineNo = b.lineNo or ""
        local viaStop = stops[2] or stops[1]
        local viaLabel = viaStop and tostring(viaStop.label or "") or ""
        route = {
            id = b.lineId,
            line_no = lineNo,
            route_no = M._busRouteNo(lineNo, b.kind),
            direction = b.direction or "",
            terminal = b.terminal or "",
            kind = b.kind or "linear",
            reverse = b.reverse == true,
            approx = b.approx == true,
            via_label = viaLabel,
            stops_total = stopCount,
            stops = stopsOut,
        }
    end
    local offersOut = {}
    for _, offer in ipairs(b.offers or {}) do
        offersOut[#offersOut + 1] = {
            offer_id = offer.offer_id,
            line_id = offer.line_id,
            line_no = offer.line_no,
            route_no = M._busRouteNo(offer.line_no, offer.kind),
            kind = offer.kind,
            reverse = offer.reverse == true,
            direction = offer.direction or "",
            terminal = offer.terminal or "",
            stops_total = offer.stops_total or 0,
            distance = offer.distance or 0,
            eta = offer.eta or 0,
            fare = offer.fare or 0,
            approx = offer.approx == true,
            first_label = offer.first_label or "",
            via_label = offer.via_label or "",
        }
    end
    local resultOut = nil
    if type(b.result) == "table" then
        local r = b.result
        resultOut = {
            trip_id = r.trip_id,
            line_id = r.line_id,
            line_no = r.line_no,
            route_no = M._busRouteNo(r.line_no, r.kind),
            kind = r.kind,
            reverse = r.reverse == true,
            direction = r.direction or "",
            terminal = r.terminal or "",
            reason = r.reason or "",
            score = r.score or 0,
            stars = r.stars or 0,
            stops_done = r.stops_done or 0,
            stops_total = r.stops_total or 0,
            passengers = r.passengers or 0,
            missed_stops = r.missed_stops or 0,
            penalties = M._busPenaltyTokens(r.penalties or ""),
            shift_trips = r.shift_trips or 0,
            shift_total = r.shift_total or 0,
        }
    end
    local continuationOut = nil
    if type(b.continuation) == "table" then
        local c = b.continuation
        local left = 0
        if c.deadline then left = math.max(0, math.ceil(c.deadline - now)) end
        continuationOut = {
            offer_id = c.offer_id,
            line_id = c.line_id,
            line_no = c.line_no,
            route_no = M._busRouteNo(c.line_no, c.kind),
            kind = c.kind,
            reverse = c.reverse == true,
            direction = c.direction or "",
            terminal = c.terminal or "",
            stops_total = c.stops_total or 0,
            distance = c.distance or 0,
            eta = c.eta or 0,
            fare = c.fare or 0,
            approx = c.approx == true,
            seconds_left = left,
            shift_trips = c.shift_trips or 0,
            shift_total = c.shift_total or 0,
            via_label = c.via_label or "",
        }
    end
    local timerLeft = 0
    local timerKind = ""
    if active and b.timerKind and b.timerKind ~= "" and b.timerDeadline then
        timerKind = b.timerKind
        timerLeft = math.max(0, b.timerDeadline - now)
    end
    local snap = {
        available = true,
        active = active,
        trip_id = active and b.tripId or nil,
        route = route,
        stop_index = active and (tonumber(b.stopIndex) or 0) or 0,
        stops_total = active and stopCount or 0,
        phase = active and (b.phase or "") or "",
        doors = active and (b.doors or "closed") or "closed",
        timer = {
            kind = timerKind,
            left = timerLeft,
            limit = active and (tonumber(b.timerLimit) or 0) or 0,
        },
        onboard = active and (tonumber(b.onboard) or 0) or 0,
        capacity = tonumber(b.capacity) or 20,
        distance_next_m = active and (tonumber(b.distanceNext) or 0) or 0,
        distance_end_m = active and (tonumber(b.distEnd) or 0) or 0,
        stars = tonumber(b.stars) or 5,
        score = tonumber(b.score) or 0,
        penalties = M._busPenaltyTokens(b.penalties or ""),
        missed_stops = tonumber(b.missedStops) or 0,
        offers = offersOut,
        result = resultOut,
        continuation = continuationOut,
        shift = { trips = tonumber(b.shiftTrips) or 0, total = tonumber(b.shiftTotal) or 0 },
        browsing = b.browsing == true,
        error = (type(b.error) == "table")
            and { code = tostring(b.error.code or ""), detail = tostring(b.error.detail or "") }
            or nil,
    }
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMissionBus", snap)
        end
    end)
    b.lastHudEmitAt = now
    return snap
end

M._busParseOffer = function(token)
    local f = {}
    for piece in (tostring(token) .. ","):gmatch("([^,]*),") do
        f[#f + 1] = piece
    end
    if #f < 16 then return nil end
    local dir = M._busInt(f[5], 0)
    local sx, sy, sz = M._busNum(f[13], nil), M._busNum(f[14], nil), M._busNum(f[15], nil)
    local viaLabel = ""
    if #f >= 17 then viaLabel = tostring(f[17] or "") end
    return {
        offer_id = tostring(f[1] or ""),
        line_id = tostring(f[2] or ""),
        line_no = tostring(f[3] or ""),
        kind = tostring(f[4] or "linear"),
        dir = dir,
        reverse = dir == 1,
        direction = tostring(f[6] or ""),
        terminal = tostring(f[7] or ""),
        stops_total = M._busInt(f[8], 0),
        distance = M._busNum(f[9], 0),
        eta = M._busNum(f[10], 0),
        fare = M._busNum(f[11], 0),
        approx = M._busBool(f[12]),
        x = sx or 0,
        y = sy or 0,
        z = sz or 0,
        sx = sx,
        sy = sy,
        sz = sz,
        first_label = tostring(f[16] or ""),
        via_label = viaLabel,
        hasCoords = (sx ~= nil and sy ~= nil and sz ~= nil),
    }
end

M._busParseStops = function(raw)
    local stops = {}
    for token in tostring(raw or ""):gmatch("[^;]+") do
        local f = {}
        local rest = token
        for _ = 1, 5 do
            local val, tail = rest:match("^([^,]*),(.*)$")
            if not val then break end
            f[#f + 1] = val
            rest = tail
        end
        f[#f + 1] = rest
        if #f >= 6 then
            local x, y, z = M._busNum(f[1], nil), M._busNum(f[2], nil), M._busNum(f[3], nil)
            if x and y and z then
                local legM = M._busNum(f[5], 0)
                stops[#stops + 1] = {
                    x = x, y = y, z = z,
                    flags = tostring(f[4] or "m"),
                    leg = legM, leg_m = legM,
                    label = tostring(f[6] or ""),
                }
            end
        end
    end
    return stops
end

M._busDefaultStates = function(n)
    local out = {}
    for i = 1, n do
        out[#out + 1] = (i == 1) and "a" or "f"
    end
    return table.concat(out)
end

M._busHandleOffers = function(p)
    local b = M._busEnsure()
    local offers = {}
    local raw = p[2] or ""
    if raw ~= "" and raw ~= "none" then
        for token in raw:gmatch("[^;]+") do
            local offer = M._busParseOffer(token)
            if offer then offers[#offers + 1] = offer end
        end
    end
    if #offers == 0 then
        b.offers = {}
        b.browsing = false
        b.teleportPending = false
        b.teleportPendingTrip = nil
        b.teleportPendingPrevTrip = nil
        return true
    end
    b.offers = offers
    b.error = nil
    b.browsing = false
    return true
end

M._busHandleStart = function(p)
    local old = M._busEnsure()
    local tripId = tostring(p[2] or "")
    local sameTrip = old.active == true and tripId ~= "" and old.tripId == tripId
    local b
    if sameTrip then
        b = old
    else
        local pending = old.teleportPending == true
        local pendingPrev = old.teleportPendingPrevTrip
        M._busCleanupVisual(old)
        b = M._busNewState(old.shiftTrips, old.shiftTotal, old.capacity)
        b.teleportPending = pending
        b.teleportPendingPrevTrip = pendingPrev
        M._bus = b
    end
    b.active = true
    b.tripId = tripId
    if M._busConsumeTeleportPending then M._busConsumeTeleportPending(b, tripId) end
    b.lineId = tostring(p[3] or "")
    b.lineNo = tostring(p[4] or "")
    b.kind = tostring(p[5] or "linear")
    b.dir = M._busInt(p[6], 0)
    b.reverse = b.dir == 1
    b.direction = tostring(p[7] or "")
    b.terminal = tostring(p[8] or "")
    b.stopsTotal = M._busInt(p[9], 0)
    b.distance = M._busNum(p[10], 0)
    b.eta = M._busNum(p[11], 0)
    b.fare = M._busNum(p[12], 0)
    b.approx = M._busBool(p[13])
    b.stops = M._busParseStops(p[14] or "")
    if b.stopsTotal <= 0 then b.stopsTotal = #b.stops end
    b.browsing = false
    b.error = nil
    if sameTrip then
        if (tonumber(b.stopIndex) or 0) < 1 then
            b.stopIndex = #b.stops > 0 and 1 or 0
        end
        if #b.stops > 0 and b.stopIndex > #b.stops then b.stopIndex = #b.stops end
        if type(b.stopStates) ~= "string" or #b.stopStates ~= #b.stops then
            b.stopStates = M._busDefaultStates(#b.stops)
        end
        if b.phase == nil or b.phase == "" then b.phase = "to_stop" end
        b.routeDistKey = nil
        b.routeDistAt = 0
    else
        b.stopIndex = #b.stops > 0 and 1 or 0
        b.phase = "to_stop"
        b.doors = "closed"
        b.stopStates = M._busDefaultStates(#b.stops)
        b.seq = -1
        b.damageSeq = 0
        b.serviceStarted = false
    end
    M._busSyncNav(b)
    return true
end

M._busHandleState = function(p)
    local b = M._busEnsure()
    if not b.active then return false end
    local tripId = tostring(p[2] or "")
    if b.tripId ~= nil and tripId ~= "" and tripId ~= b.tripId then return false end
    local seq = M._busInt(p[3], nil)
    if seq ~= nil then
        if seq <= (tonumber(b.seq) or -1) then return false end
        b.seq = seq
    end
    local phase = tostring(p[4] or b.phase or "to_stop")
    local prevPhase = b.phase
    local stopIndex = M._busInt(p[5], b.stopIndex or 1)
    if stopIndex < 1 then stopIndex = 1 end
    local prevStop = b.stopIndex
    b.phase = phase
    b.stopIndex = stopIndex
    b.stopsTotal = M._busInt(p[6], b.stopsTotal or #(b.stops or {}))
    b.stopStates = tostring(p[7] or "")
    b.onboard = math.max(0, M._busInt(p[8], b.onboard or 0))
    local cap = M._busInt(p[9], nil)
    if cap and cap > 0 then b.capacity = cap end
    b.distEnd = math.max(0, M._busNum(p[10], 0))
    b.timerKind = tostring(p[11] or "")
    b.timerSec = math.max(0, M._busNum(p[12], 0))
    b.timerLimit = math.max(0, M._busNum(p[13], 0))
    b.timerDeadline = os.clock() + b.timerSec
    b.stars = math.max(0, math.min(5, M._busInt(p[14], b.stars or 5)))
    b.score = math.max(0, M._busInt(p[15], b.score or 0))
    b.penalties = tostring(p[16] or "")
    b.missedStops = math.max(0, M._busInt(p[17], 0))
    b.doors = tostring(p[18] or "closed")
    if b.doors ~= "open" then b.doors = "closed" end
    b.shiftTrips = math.max(0, M._busInt(p[19], b.shiftTrips or 0))
    b.shiftTotal = math.max(0, M._busInt(p[20], b.shiftTotal or 0))
    if prevStop ~= stopIndex or prevPhase ~= phase then
        b.routeDistKey = nil
        b.routeDistAt = 0
    end
    if prevStop ~= stopIndex then
        b.arriveSent = false
        b.arriveSentAt = nil
        b.skipSent = nil
        b.lastCheckAt = 0
    end
    if phase == "to_stop" and prevPhase ~= "to_stop" then
        b.arriveSent = false
        b.arriveSentAt = nil
    end
    b.damageSeq = math.max(tonumber(b.damageSeq) or 0, tonumber(p[21]) or 0)
    if tostring(p[22] or "") == "1" or phase == "service" or stopIndex > 1 then
        b.serviceStarted = true
    end
    if M._busConsumeTeleportPending then M._busConsumeTeleportPending(b, b.tripId) end
    if M._busMaybeTeleportStart then M._busMaybeTeleportStart(b) end
    b.browsing = false
    M._busSyncNav(b)
    return true
end

M._busHandleResult = function(p)
    local b = M._busEnsure()
    local tripId = tostring(p[2] or "")
    if b.active and b.tripId ~= nil and tripId ~= "" and tripId ~= b.tripId then return false end
    M._busCleanupVisual(b)
    local dir = M._busInt(p[6], 0)
    local result = {
        trip_id = tripId,
        line_id = tostring(p[3] or ""),
        line_no = tostring(p[4] or ""),
        kind = tostring(p[5] or ""),
        dir = dir,
        reverse = dir == 1,
        direction = tostring(p[7] or ""),
        terminal = tostring(p[8] or ""),
        reason = tostring(p[9] or ""),
        score = M._busNum(p[10], 0),
        stars = math.max(0, math.min(5, M._busInt(p[11], 0))),
        stops_done = M._busInt(p[12], 0),
        stops_total = M._busInt(p[13], 0),
        passengers = M._busInt(p[14], 0),
        missed_stops = M._busInt(p[15], 0),
        penalties = tostring(p[16] or ""),
        shift_trips = M._busInt(p[17], 0),
        shift_total = M._busInt(p[18], 0),
    }
    b.result = result
    b.active = false
    b.tripId = nil
    b.offers = {}
    b.continuation = nil
    b.continuationDeadline = nil
    b.phase = ""
    b.stops = {}
    b.stopIndex = 0
    b.stopsTotal = 0
    b.stopStates = ""
    b.doors = "closed"
    b.distEnd = 0
    b.timerKind = ""
    b.timerSec = 0
    b.timerLimit = 0
    b.timerDeadline = nil
    b.onboard = 0
    b.stars = result.stars
    b.score = result.score
    b.penalties = result.penalties
    b.missedStops = result.missed_stops
    b.shiftTrips = math.max(0, result.shift_trips or 0)
    b.shiftTotal = math.max(0, result.shift_total or 0)
    b.error = nil
    b.browsing = false
    b.target = nil
    b.damageSeq = 0
    b.serviceStarted = false
    b.serviceBaseline = false
    b.dmgPrev = nil
    b.lastDmgCheckAt = 0
    b.lastVel = nil
    b.lastPos = nil
    b.sharp = 0
    b.sharpCalmAt = nil
    b.lastSharpReportAt = nil
    b.arriveSent = false
    b.arriveSentAt = nil
    b.skipSent = nil
    b.routeDistKey = nil
    b.routeDistAt = 0
    b.distanceNext = 0
    b.doorLastPhase = nil
    b.teleportTrip = nil
    b.teleportVehId = nil
    b.teleportGraceUntil = 0
    b.teleportRetryAt = 0
    b.teleportPending = false
    b.teleportPendingTrip = nil
    b.teleportPendingPrevTrip = nil
    M._busSyncNav(b)
    return true
end

M._busHandleContinuation = function(p)
    local b = M._busEnsure()
    local id = tostring(p[2] or "")
    if id == "" or id == "none" then
        b.continuation = nil
        b.continuationDeadline = nil
        return true
    end
    local dir = M._busInt(p[6], 0)
    local secs = math.max(0, M._busNum(p[14], 0))
    local now = os.clock()
    local c = {
        offer_id = id,
        line_id = tostring(p[3] or ""),
        line_no = tostring(p[4] or ""),
        kind = tostring(p[5] or "linear"),
        dir = dir,
        reverse = dir == 1,
        direction = tostring(p[7] or ""),
        terminal = tostring(p[8] or ""),
        stops_total = M._busInt(p[9], 0),
        distance = M._busNum(p[10], 0),
        eta = M._busNum(p[11], 0),
        fare = M._busNum(p[12], 0),
        approx = M._busBool(p[13]),
        seconds_left = secs,
        deadline = now + secs,
        shift_trips = M._busInt(p[15], b.shiftTrips or 0),
        shift_total = M._busInt(p[16], b.shiftTotal or 0),
        via_label = tostring(p[17] or ""),
    }
    b.continuation = c
    b.continuationDeadline = c.deadline
    b.shiftTrips = math.max(0, c.shift_trips)
    b.shiftTotal = math.max(0, c.shift_total)
    return true
end

M._busHandleIdle = function(p)
    local st = M._busInt(p[2], 0)
    local sf = M._busInt(p[3], 0)
    M._resetBus(false, true, st, sf)
    return true
end

M._busHandleCancel = function(p)
    local b = M._busEnsure()
    local tripId = tostring(p[3] or "")
    if b.active and b.tripId ~= nil and tripId ~= "" and tripId ~= b.tripId then return false end
    M._busCleanupVisual(b)
    b.active = false
    b.tripId = nil
    b.lineId = nil
    b.lineNo = nil
    b.kind = nil
    b.dir = 0
    b.reverse = false
    b.direction = ""
    b.terminal = ""
    b.approx = false
    b.stops = {}
    b.stopIndex = 0
    b.stopsTotal = 0
    b.phase = ""
    b.doors = "closed"
    b.stopStates = ""
    b.onboard = 0
    b.distEnd = 0
    b.timerKind = ""
    b.timerSec = 0
    b.timerLimit = 0
    b.timerDeadline = nil
    b.stars = 5
    b.score = 0
    b.penalties = ""
    b.missedStops = 0
    b.offers = {}
    b.continuation = nil
    b.continuationDeadline = nil
    b.result = nil
    local reason = tostring(p[2] or "")
    if reason ~= "" then
        b.error = { code = reason, detail = "" }
    else
        b.error = nil
    end
    b.browsing = false
    b.target = nil
    b.damageSeq = 0
    b.serviceStarted = false
    b.serviceBaseline = false
    b.dmgPrev = nil
    b.lastDmgCheckAt = 0
    b.lastVel = nil
    b.lastPos = nil
    b.sharp = 0
    b.sharpCalmAt = nil
    b.lastSharpReportAt = nil
    b.arriveSent = false
    b.arriveSentAt = nil
    b.skipSent = nil
    b.lastCheckAt = 0
    b.routeDistKey = nil
    b.routeDistAt = 0
    b.distanceNext = 0
    b.seq = -1
    b.doorLastPhase = nil
    b.teleportTrip = nil
    b.teleportVehId = nil
    b.teleportGraceUntil = 0
    b.teleportRetryAt = 0
    b.teleportPending = false
    b.teleportPendingTrip = nil
    b.teleportPendingPrevTrip = nil
    M._busSyncNav(b)
    return true
end

M._busHandleError = function(p)
    local b = M._busEnsure()
    b.error = { code = tostring(p[2] or ""), detail = tostring(p[3] or "") }
    b.browsing = false
    b.teleportPending = false
    b.teleportPendingTrip = nil
    b.teleportPendingPrevTrip = nil
    return true
end

M._busTranslate = function(raw)
    local s = tostring(raw or "")
    if s == "" then return "" end
    if s:find("%.") and type(_tr) == "function" then
        pcall(function()
            local t = _tr(s)
            if type(t) == "string" and t ~= "" and t ~= s then s = t end
        end)
    end
    return s
end

M._busNameIndex = function(list, radius)
    local cell = tonumber(radius) or 250
    if cell <= 0 then cell = 250 end
    local buckets = {}
    for _, p in ipairs(list or {}) do
        local label = p.label
        if type(label) == "string" and label ~= "" and p.inherited ~= true then
            local x, y = tonumber(p.x), tonumber(p.y)
            if x and y then
                local key = math.floor(x / cell) .. ":" .. math.floor(y / cell)
                local b = buckets[key]
                if not b then b = {}; buckets[key] = b end
                b[#b + 1] = { x = x, y = y, z = tonumber(p.z), label = label }
            end
        end
    end
    return { cell = cell, buckets = buckets }
end

M._busNearestName = function(index, x, y, z)
    if type(index) ~= "table" or type(index.buckets) ~= "table" then return "" end
    local cell = tonumber(index.cell) or 250
    local radius2 = cell * cell
    local cx, cy = math.floor(x / cell), math.floor(y / cell)
    local qz = tonumber(z)
    local best, bestD = nil, nil
    for dx = -1, 1 do
        for dy = -1, 1 do
            local b = index.buckets[(cx + dx) .. ":" .. (cy + dy)]
            if b then
                for _, e in ipairs(b) do
                    if qz ~= nil and e.z ~= nil and math.abs(e.z - qz) > 30 then
                        -- height mismatch: not the same place
                    else
                        local ex, ey = e.x - x, e.y - y
                        local d = ex * ex + ey * ey
                        if d <= radius2 and (not best
                            or d < bestD - 1e-6
                            or (math.abs(d - bestD) <= 1e-6 and e.label < best)) then
                            bestD = d
                            best = e.label
                        end
                    end
                end
            end
        end
    end
    return best or ""
end

M._busCollectPois = function()
    local out = {}
    pcall(function()
        if not (gameplay_rawPois and gameplay_rawPois.getRawPoiListByLevel
                and getCurrentLevelIdentifier) then return end
        local list = gameplay_rawPois.getRawPoiListByLevel(getCurrentLevelIdentifier()) or {}
        for _, poi in ipairs(list) do
            local poiType = type(poi)
            if poi ~= nil and (poiType == "table" or poiType == "userdata" or poiType == "cdata") then
                local okMi, mi0 = pcall(function() return poi.markerInfo end)
                local mi = (okMi and type(mi0) == "table") and mi0 or {}
                local okD, d0 = pcall(function() return poi.data end)
                local data = (okD and type(d0) == "table") and d0 or nil
                if not data then
                    local okMD, md = pcall(function() return mi.data end)
                    data = (okMD and type(md) == "table") and md or nil
                end
                local mt = type(mi.missionMarker) == "table" and mi.missionMarker or nil
                if not data and mt then
                    local okMT, mtData = pcall(function() return mt.data end)
                    data = (okMT and type(mtData) == "table") and mtData or nil
                end
                data = data or {}
                local missionId = data.missionId
                if missionId == nil and mt then missionId = mt.missionId end
                if missionId == nil and mt and type(mt.data) == "table" then
                    missionId = mt.data.missionId
                end
                if missionId == nil then
                    local okPI, pid = pcall(function() return poi.missionId end)
                    if okPI then missionId = pid end
                end
                local dataType = data.type
                if dataType == nil and missionId ~= nil then dataType = "mission" end
                local posX, posY, posZ = nil, nil, nil
                local rawName = nil
                local priority = 0
                local function take(marker, weight)
                    if marker == nil then return end
                    local mk = type(marker)
                    if mk ~= "table" and mk ~= "userdata" and mk ~= "cdata" then return end
                    pcall(function()
                        local p = marker.pos
                        if posX == nil and p ~= nil then
                            local x, y, z = M._busNum(p.x, nil), M._busNum(p.y, nil),
                                M._busNum(p.z, nil)
                            if x and y and z then posX, posY, posZ = x, y, z end
                        end
                        local nm = marker.name
                        if (rawName == nil or rawName == "")
                            and nm ~= nil and tostring(nm) ~= "" then
                            rawName = tostring(nm)
                        end
                    end)
                    if weight and weight > priority then priority = weight end
                end
                take(mi.gasStationMarker, 4)
                take(mi.vehicleTrigger, 3)
                take(mi.missionMarker, 3)
                take(mi.poi, 2)
                take(mi.crawlMarker, 2)
                take(mi.bigmapMarker, 1)
                take(mi.walkingMarker, 1)
                if posX == nil then
                    pcall(function()
                        local p = poi.pos
                        if p ~= nil then
                            local x, y, z = M._busNum(p.x, nil), M._busNum(p.y, nil),
                                M._busNum(p.z, nil)
                            if x and y and z then posX, posY, posZ = x, y, z end
                        end
                    end)
                end
                if posX ~= nil then
                    local name = ""
                    if rawName ~= nil and tostring(rawName) ~= "" then
                        name = M._busTruncateLabel(M._busCleanText(M._busTranslate(rawName)))
                    end
                    if dataType == "mission" and missionId ~= nil then
                        pcall(function()
                            local mod = gameplay_missions_missions
                                or (extensions and extensions.gameplay_missions_missions)
                            if mod and mod.getMissionById then
                                local mission = mod.getMissionById(missionId)
                                if mission and mission.name ~= nil then
                                    local mn = M._busTruncateLabel(
                                        M._busCleanText(M._busTranslate(mission.name)))
                                    if mn ~= "" then name = mn end
                                end
                            end
                        end)
                    end
                    out[#out + 1] = {
                        x = posX, y = posY, z = posZ,
                        label = name, emptyLabel = (name == ""),
                        priority = priority, source = "poi",
                        inherited = false,
                    }
                end
            end
        end
    end)
    local sourceIndex = M._busNameIndex(out, 250)
    for _, c in ipairs(out) do
        if c.label == nil or c.label == "" then
            local best = M._busNearestName(sourceIndex,
                tonumber(c.x) or 0, tonumber(c.y) or 0, tonumber(c.z))
            if best ~= "" then
                c.label = best
                c.emptyLabel = false
                c.inherited = true
            end
        end
    end
    return out
end

M._busDedupStops = function(list, radius)
    local sorted = {}
    for i, c in ipairs(list or {}) do
        if type(c) == "table" and type(c.x) == "number" and type(c.y) == "number" then
            c._order = i
            sorted[#sorted + 1] = c
        end
    end
    table.sort(sorted, function(a, b)
        local ea = (a.label == nil or a.label == "") and 1 or 0
        local eb = (b.label == nil or b.label == "") and 1 or 0
        if ea ~= eb then return ea < eb end
        local pa, pb = tonumber(a.priority) or 0, tonumber(b.priority) or 0
        if pa ~= pb then return pa > pb end
        return (a._order or 0) < (b._order or 0)
    end)
    local out = {}
    local r = tonumber(radius) or 100
    local r2 = r * r
    for _, c in ipairs(sorted) do
        local keep = true
        for _, e in ipairs(out) do
            local dx, dy = (c.x or 0) - (e.x or 0), (c.y or 0) - (e.y or 0)
            if dx * dx + dy * dy < r2 then keep = false; break end
        end
        if keep then out[#out + 1] = c end
    end
    return out
end

M._busHeightOk = function(c)
    local x, y, z = tonumber(c.x), tonumber(c.y), tonumber(c.z)
    if not (x and y and z) then return false end
    local h = nil
    pcall(function()
        local terrain = core_terrain
        if not terrain and extensions then terrain = extensions.core_terrain end
        if terrain and terrain.getTerrainHeight then
            h = terrain.getTerrainHeight(vec3(x, y, 0))
        end
    end)
    if type(h) ~= "number" and type(getTerrainHeight) == "function" then
        pcall(function() h = getTerrainHeight(vec3(x, y, 0)) end)
        if type(h) ~= "number" then
            pcall(function() h = getTerrainHeight(x, y) end)
        end
    end
    if type(h) ~= "number" then
        pcall(function()
            if be and be.getSurfaceHeightBelow then
                h = be:getSurfaceHeightBelow(vec3(x, y, 10000))
            end
        end)
    end
    if type(h) == "number" and math.abs(z - h) > 30 then return false end
    return true
end

M._busBindToRoad = function(c)
    local origin = vec3(c.x, c.y, c.z)
    local function pick(roads, maxD)
        local bestAsphalt, bestAny = nil, nil
        for _, r in ipairs(roads or {}) do
            if r and r.pos then
                local x, y, z = tonumber(r.pos.x), tonumber(r.pos.y), tonumber(r.pos.z)
                if x and y and z then
                    local d = M._busNum(r.dist, nil)
                    if not d then
                        local dx, dy, dz = x - c.x, y - c.y, z - c.z
                        d = math.sqrt(dx * dx + dy * dy + dz * dz)
                    end
                    if d <= maxD then
                        local item = { x = x, y = y, z = z, dist = d, asphalt = r.asphalt == true }
                        if not bestAny or d < bestAny.dist then bestAny = item end
                        if item.asphalt and (not bestAsphalt or d < bestAsphalt.dist) then
                            bestAsphalt = item
                        end
                    end
                end
            end
        end
        return bestAsphalt or bestAny
    end
    local best = nil
    pcall(function()
        best = pick(collectRoadCandidates(origin, 0, 35, true, false, true, false, true), 35)
    end)
    if not best then
        pcall(function()
            best = pick(collectRoadCandidates(origin, 0, 60, true, false, false, false, false), 60)
        end)
    end
    if not best then
        pcall(function()
            best = pick(collectRoadCandidates(origin, 0, 60, false, false, false, false, false), 60)
        end)
    end
    if not best then return nil end
    local label = c.label or ""
    if label ~= "" then label = M._busSanitizeLabel(label, 1) end
    return {
        x = best.x, y = best.y, z = best.z,
        label = label, emptyLabel = (label == ""),
        priority = c.priority or 0, road = true,
    }
end

M._busRoadFallback = function(origin, pois)
    local out = {}
    local seen = {}
    local names = pois
    if type(names) ~= "table" then names = nil end
    if names == nil and M._busCollectPois then
        local ok, list = pcall(M._busCollectPois)
        if ok and type(list) == "table" then names = list end
    end
    local nameIndex = M._busNameIndex(names or {}, 250)
    local function nearbyLabel(x, y, z)
        local best = M._busNearestName(nameIndex, x, y, z)
        if best ~= "" then return M._busTruncateLabel(M._busCleanText(best)) end
        return ""
    end
    local function collect(minD, maxD, strict, preferAsphalt, ignoreComp)
        local roads = {}
        pcall(function()
            roads = collectRoadCandidates(vec3(origin.x, origin.y, origin.z),
                minD, maxD, strict, false, preferAsphalt, false, ignoreComp) or {}
        end)
        for _, r in ipairs(roads) do
            if r and r.pos then
                local x, y, z = tonumber(r.pos.x), tonumber(r.pos.y), tonumber(r.pos.z)
                if x and y and z then
                    local key = string.format("%.0f:%.0f", x, y)
                    if not seen[key] then
                        seen[key] = true
                        local label = nearbyLabel(x, y, z)
                        out[#out + 1] = {
                            x = x, y = y, z = z,
                            label = label, emptyLabel = (label == ""),
                            priority = 0, road = true,
                        }
                    end
                end
            end
        end
    end
    collect(0, 4500, true, true, true)
    if #out < 2 then collect(0, 4500, true, false, false) end
    if #out < 2 then collect(0, 4500, false, false, false) end
    table.sort(out, function(a, b)
        local da, db = M._busStraight(origin, a), M._busStraight(origin, b)
        if math.abs(da - db) > 1e-6 then return da < db end
        if a.x ~= b.x then return a.x < b.x end
        return a.y < b.y
    end)
    while #out > 48 do table.remove(out) end
    return out
end

M._busInsertionOrders = function(start, pool, maxCount, sep, maxRadius)
    local orders = { [1] = { start } }
    local seq = { start }
    local used = { [start] = true }
    local count = 1
    local function named(c)
        return type(c.label) == "string" and c.label ~= ""
    end
    local function sepOk(c)
        for i = 1, #seq do
            if M._busStraight2D(c, seq[i]) < sep then return false end
        end
        return true
    end
    while count < maxCount do
        local bestC, bestPos, bestCost = nil, nil, nil
        for _, c in ipairs(pool or {}) do
            if c ~= start and not used[c] then
                local dStart = M._busStraight2D(c, start)
                if (not maxRadius or dStart <= maxRadius) and sepOk(c) then
                    for pos = 2, #seq + 1 do
                        local prev, nxt = seq[pos - 1], seq[pos]
                        local cost
                        if not nxt then
                            cost = M._busStraight2D(prev, c)
                        else
                            cost = M._busStraight2D(prev, c) + M._busStraight2D(c, nxt)
                                - M._busStraight2D(prev, nxt)
                        end
                        if not bestCost or cost < bestCost - 1e-6 then
                            bestC, bestPos, bestCost = c, pos, cost
                        elseif math.abs(cost - bestCost) <= 1e-6 and named(c)
                            and not named(bestC) then
                            bestC, bestPos, bestCost = c, pos, cost
                        end
                    end
                end
            end
        end
        if not bestC then break end
        table.insert(seq, bestPos, bestC)
        used[bestC] = true
        count = count + 1
        local snap = {}
        for i = 1, #seq do snap[i] = seq[i] end
        orders[count] = snap
    end
    return orders
end

M._busSelectStops = function(list, start, minStops, maxStops, sep, maxRadius)
    local ranked = {}
    for i, c in ipairs(list or {}) do
        if c ~= start then
            local d0 = M._busStraight(start, c)
            if d0 > 1 then
                ranked[#ranked + 1] = {
                    c = c, d = d0, idx = i,
                    named = (type(c.label) == "string" and c.label ~= "") and 0 or 1,
                }
            end
        end
    end
    table.sort(ranked, function(a, b)
        if math.abs(a.d - b.d) > 1e-6 then return a.d < b.d end
        if a.named ~= b.named then return a.named < b.named end
        return a.idx < b.idx
    end)
    local pool = { start }
    for i = 1, math.min(#ranked, 20) do pool[#pool + 1] = ranked[i].c end
    local orders = M._busInsertionOrders(start, pool, maxStops, sep, maxRadius)
    local best = { start }
    for k = 2, maxStops do
        if orders[k] then best = orders[k] else break end
    end
    return best
end

M._busRouteMaxM = 100000

M._busPairDist = function(mode, a, b)
    if mode == "poi" then
        return M._busStraight(a, b) * 1.3, true
    end
    local dist, planned = 0, false
    if M._missionRouteBetween then
        dist, planned = M._missionRouteBetween(
            { x = a.x, y = a.y, z = a.z or 0 },
            { x = b.x, y = b.y, z = b.z or 0 }, 4.0, M._busRouteMaxM)
    end
    if type(dist) ~= "number" or dist ~= dist or dist < 0 then dist = 0 end
    if not planned then return dist, false end
    return dist, true
end

M._busOrderStops = function(selected, mode)
    local n = #selected
    if n < 2 then return nil end
    local mat, valid = {}, {}
    for i = 1, n do
        mat[i] = {}
        valid[i] = {}
    end
    for i = 1, n do
        for j = 1, n do
            if i == j then
                mat[i][j] = 0
                valid[i][j] = true
            elseif i < j then
                local d1, ok1 = M._busPairDist(mode, selected[i], selected[j])
                local d2, ok2 = M._busPairDist(mode, selected[j], selected[i])
                mat[i][j], valid[i][j] = d1, ok1
                mat[j][i], valid[j][i] = d2, ok2
            end
        end
    end
    local order = { 1 }
    local used = { [1] = true }
    local cur = 1
    for _ = 2, n do
        local best, bestD = nil, nil
        for j = 1, n do
            if not used[j] and valid[cur][j] then
                local d = mat[cur][j]
                if not bestD or d < bestD then
                    best = j
                    bestD = d
                end
            end
        end
        if not best then return nil end
        order[#order + 1] = best
        used[best] = true
        cur = best
    end
    local function pathCost(ord)
        local total = 0
        for k = 1, #ord - 1 do
            local a, b = ord[k], ord[k + 1]
            if not valid[a][b] then return nil end
            total = total + mat[a][b]
        end
        return total
    end
    local improved, guard = true, 0
    while improved and guard < 64 do
        improved = false
        guard = guard + 1
        for i = 2, n - 1 do
            for j = i + 1, n do
                local cand = {}
                for k = 1, #order do cand[k] = order[k] end
                local a, b = i, j
                while a < b do
                    cand[a], cand[b] = cand[b], cand[a]
                    a = a + 1
                    b = b - 1
                end
                local oldC, newC = pathCost(order), pathCost(cand)
                if newC and oldC and newC < oldC - 1e-6 then
                    order = cand
                    improved = true
                end
            end
        end
    end
    local out = {}
    for k, idx in ipairs(order) do out[k] = selected[idx] end
    return out
end

M._busSegmentsIntersect = function(a, b, c, d)
    local function orient(p, q, r)
        return (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x)
    end
    local function onSeg(p, q, r)
        return math.min(p.x, q.x) - 1e-6 <= r.x and r.x <= math.max(p.x, q.x) + 1e-6
            and math.min(p.y, q.y) - 1e-6 <= r.y and r.y <= math.max(p.y, q.y) + 1e-6
    end
    local o1, o2 = orient(a, b, c), orient(a, b, d)
    local o3, o4 = orient(c, d, a), orient(c, d, b)
    local eps = 1e-6
    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps))
        and ((o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)) then
        return true
    end
    if math.abs(o1) <= eps and onSeg(a, b, c) then return true end
    if math.abs(o2) <= eps and onSeg(a, b, d) then return true end
    if math.abs(o3) <= eps and onSeg(c, d, a) then return true end
    if math.abs(o4) <= eps and onSeg(c, d, b) then return true end
    return false
end

M._busSamePoint = function(a, b)
    return math.abs((a.x or 0) - (b.x or 0)) <= 1e-4
        and math.abs((a.y or 0) - (b.y or 0)) <= 1e-4
end

M._busSelfIntersects = function(points, closed)
    local n = #points
    if n < 3 then return false end
    local segs = {}
    for i = 1, n - 1 do segs[#segs + 1] = { points[i], points[i + 1] } end
    if closed then segs[#segs + 1] = { points[n], points[1] } end
    local m = #segs
    for i = 1, m do
        for j = i + 1, m do
            local adjacent = (j == i + 1) or (closed and i == 1 and j == m)
            if not adjacent then
                local si, sj = segs[i], segs[j]
                local shared = M._busSamePoint(si[1], sj[1]) or M._busSamePoint(si[1], sj[2])
                    or M._busSamePoint(si[2], sj[1]) or M._busSamePoint(si[2], sj[2])
                if not shared and M._busSegmentsIntersect(si[1], si[2], sj[1], sj[2]) then
                    return true
                end
            end
        end
    end
    return false
end

M._busRound1 = function(v)
    local n = tonumber(v)
    if not n or n ~= n or n == math.huge or n == -math.huge then return 0 end
    return tonumber(string.format("%.1f", n)) or 0
end

M._busBuildDirection = function(kind, order, reverse, mode, maxDist)
    local seq = {}
    local totalLimit = tonumber(maxDist) or 50000
    if totalLimit <= 0 then totalLimit = 50000 end
    if totalLimit > 100000 then totalLimit = 100000 end
    local function normStop(st)
        return {
            x = M._busRound1(st.x or 0),
            y = M._busRound1(st.y or 0),
            z = M._busRound1(st.z or 0),
            label = st.label,
        }
    end
    if reverse then
        if kind == "ring" then
            seq[#seq + 1] = normStop(order[1])
            for i = #order, 2, -1 do seq[#seq + 1] = normStop(order[i]) end
        else
            for i = #order, 1, -1 do seq[#seq + 1] = normStop(order[i]) end
        end
    else
        for i = 1, #order do seq[#seq + 1] = normStop(order[i]) end
    end
    local records = {}
    local total = 0
    local function addLeg(from, to)
        local dist, ok = M._busPairDist(mode, from, to)
        if mode == "graph" and not ok then return nil, "unplanned" end
        dist = math.max(0, dist)
        local leg = math.floor(dist + 0.5)
        total = total + leg
        if total > totalLimit then return nil, "total_long" end
        return leg
    end
    if kind == "ring" then
        for i = 1, #seq do
            local stop = seq[i]
            local leg = 0
            if i > 1 then
                local l, why = addLeg(seq[i - 1], stop)
                if not l then return nil, nil, nil, false, why end
                leg = l
            end
            records[#records + 1] = {
                x = stop.x, y = stop.y, z = stop.z,
                flags = (i == 1) and "s" or "m", leg = leg, label = stop.label,
            }
        end
        local closeLeg, why = addLeg(seq[#seq], seq[1])
        if not closeLeg then return nil, nil, nil, false, why end
        records[#records + 1] = {
            x = seq[1].x, y = seq[1].y, z = seq[1].z,
            flags = "f", leg = closeLeg, label = seq[1].label,
        }
    else
        for i = 1, #seq do
            local stop = seq[i]
            local leg = 0
            if i > 1 then
                local l, why = addLeg(seq[i - 1], stop)
                if not l then return nil, nil, nil, false, why end
                leg = l
            end
            local flags = "m"
            if i == 1 then flags = "s" elseif i == #seq then flags = "f" end
            records[#records + 1] = {
                x = stop.x, y = stop.y, z = stop.z,
                flags = flags, leg = leg, label = stop.label,
            }
        end
    end
    local eta = math.floor(total / ((mode == "poi") and 10 or 12) + 0.5)
    if eta < 30 then eta = 30 end
    if eta > 14400 then eta = 14400 end
    return records, total, eta, true, ""
end

M._busStopsString = function(records)
    local parts = {}
    for _, r in ipairs(records or {}) do
        parts[#parts + 1] = string.format("%.2f,%.2f,%.2f,%s,%d,%s",
            tonumber(r.x) or 0, tonumber(r.y) or 0, tonumber(r.z) or 0,
            tostring(r.flags or "m"), math.floor((tonumber(r.leg) or 0) + 0.5),
            tostring(r.label or ""))
    end
    return table.concat(parts, ";")
end

M._busDirLabels = function(kind, order)
    local first = tostring(order[1].label or "")
    local last = tostring(order[#order].label or "")
    if kind == "ring" then
        local viaA = order[2] and tostring(order[2].label or "") or first
        local viaB = order[#order] and tostring(order[#order].label or "") or first
        return "Кольцевой через " .. viaA,
            "Обратное кольцо через " .. viaB,
            first, first
    end
    return first .. " → " .. last, last .. " → " .. first, last, first
end

M._busValidateDirection = function(kind, stopsRaw, distRaw, etaRaw, approx, maxDist)
    local limit = tonumber(maxDist) or 50000
    if limit <= 0 then limit = 50000 end
    if limit > 100000 then limit = 100000 end
    local dist = tonumber(distRaw)
    if not dist or dist ~= dist then return false, "distance_limit" end
    dist = M._busRound1(dist)
    if dist < 100 or dist > limit then return false, "distance_limit" end
    local eta = tonumber(etaRaw)
    if not eta or eta ~= eta then return false, "eta" end
    local recs = {}
    for raw in tostring(stopsRaw or ""):gmatch("[^;]+") do
        local sx, sy, sz, flags, sleg = raw:match("^([^,]*),([^,]*),([^,]*),([^,]*),([^,]*),")
        local nx, ny, nz, nleg = tonumber(sx), tonumber(sy), tonumber(sz), tonumber(sleg)
        if not (sx and sy and sz and flags and sleg and nx and ny and nz and nleg) then
            return false, "stop_fields"
        end
        recs[#recs + 1] = {
            x = M._busRound1(nx), y = M._busRound1(ny), z = M._busRound1(nz),
            flags = tostring(flags):lower(), leg = nleg,
        }
    end
    if #recs < 2 then return false, "stops_count" end
    if kind == "ring" then
        if (#recs - 1) < 3 then return false, "stops_count" end
    end
    local sumLegs = 0
    for i = 1, #recs do
        local r = recs[i]
        if i == 1 then
            if math.abs(r.leg) > 0.01 then return false, "legs" end
            r.leg = 0
        else
            r.leg = M._busRound1(r.leg)
            if r.leg <= 0 or r.leg > limit then return false, "legs" end
        end
        local expected = "m"
        if i == 1 then expected = "s" elseif i == #recs then expected = "f" end
        if r.flags ~= expected then return false, "stop_flags" end
        sumLegs = sumLegs + r.leg
    end
    if sumLegs <= 0 or sumLegs ~= dist then return false, "distance_sum" end
    local etaLo = math.max(30, math.ceil(dist / 40))
    local etaHi = math.min(14400, math.ceil(dist / 3) + 30)
    if eta < etaLo or eta > etaHi then return false, "eta" end
    local uniqueCount = #recs
    if kind == "ring" then
        uniqueCount = #recs - 1
        local first, last = recs[1], recs[#recs]
        if math.abs(first.x - last.x) > 2 or math.abs(first.y - last.y) > 2
            or math.abs(first.z - last.z) > 2 then
            return false, "ring_closed"
        end
    end
    for i = 2, #recs do
        local r = recs[i]
        local p = recs[i - 1]
        local dx, dy, dz = r.x - p.x, r.y - p.y, r.z - p.z
        local straight = math.sqrt(dx * dx + dy * dy + dz * dz)
        if straight <= 0 then return false, "leg_geometry" end
        local minLeg = straight * 0.9 - 5
        local maxLeg = math.max(straight * 4.0, straight + 500)
        if r.leg < minLeg or r.leg > maxLeg then return false, "leg_geometry" end
        if approx == 1 then
            if math.abs(r.leg - straight * 1.3) > math.max(20, straight * 0.35) then
                return false, "approx_mismatch"
            end
        end
    end
    for i = 1, uniqueCount do
        for j = i + 1, uniqueCount do
            local dx, dy = recs[i].x - recs[j].x, recs[i].y - recs[j].y
            if math.sqrt(dx * dx + dy * dy) < 60 then
                return false, "dup_stops"
            end
        end
    end
    return true, ""
end

M._busTryBuildRoute = function(kind, order, mode, maxDist)
    if #order < 2 then return nil, "short" end
    if kind == "ring" and #order < 3 then return nil, "short" end
    if mode == "poi" and M._busSelfIntersects(order, kind == "ring") then
        return nil, "self_intersect"
    end
    local recA, distA, etaA, okA, whyA = M._busBuildDirection(kind, order, false, mode, maxDist)
    if not okA then return nil, whyA end
    local recB, distB, etaB, okB, whyB = M._busBuildDirection(kind, order, true, mode, maxDist)
    if not okB then return nil, whyB end
    local stopsA, stopsB = M._busStopsString(recA), M._busStopsString(recB)
    local approx = (mode == "poi") and 1 or 0
    local validA, whyVA = M._busValidateDirection(kind, stopsA, distA, etaA, approx, maxDist)
    if not validA then return nil, whyVA end
    local validB, whyVB = M._busValidateDirection(kind, stopsB, distB, etaB, approx, maxDist)
    if not validB then return nil, whyVB end
    local dirA, dirB, termA, termB = M._busDirLabels(kind, order)
    return {
        kind = kind,
        mode = mode,
        approx = approx,
        stopsA = stopsA,
        stopsB = stopsB,
        distA = distA, etaA = etaA,
        distB = distB, etaB = etaB,
        dirA = dirA, dirB = dirB,
        terminalA = termA, terminalB = termB,
    }
end

M._busSendLine = function(line)
    if type(line) ~= "table" then return false end
    local b = M._busEnsure()
    local sid = tostring(b.searchId or "")
    local payload = table.concat({
        tostring(line.kind or "linear"),
        tostring(line.approx or 0),
        tostring(line.dirA or ""),
        tostring(math.floor((tonumber(line.distA) or 0) + 0.5)),
        tostring(math.floor((tonumber(line.etaA) or 0) + 0.5)),
        tostring(line.stopsA or ""),
        tostring(line.dirB or ""),
        tostring(math.floor((tonumber(line.distB) or 0) + 0.5)),
        tostring(math.floor((tonumber(line.etaB) or 0) + 0.5)),
        tostring(line.stopsB or ""),
    }, "|")
    if sid ~= "" then payload = payload .. "|" .. sid end
    local ok = false
    pcall(function()
        if TriggerServerEvent then
            TriggerServerEvent("ke_bus_route", payload)
            ok = true
        end
    end)
    return ok
end

M._busLabelOrder = function(order)
    local out = {}
    for i, st in ipairs(order or {}) do
        local empty = (st.label == nil or st.label == "")
        local label = empty and M._busSanitizeLabel("", i)
            or M._busSanitizeLabel(st.label, i)
        out[#out + 1] = {
            x = st.x, y = st.y, z = st.z,
            label = label, emptyLabel = empty,
        }
    end
    return out
end

M._busPlanCompact = function(pool, start, minStops, maxStops, sep, maxRadius, mode, maxDist)
    local orders = M._busInsertionOrders(start, pool, maxStops, sep, maxRadius)
    local validEntries = {}
    local lastWhy = "no_route"
    for k = 2, maxStops do
        local raw = orders[k]
        if raw and #raw == k then
            local ordered = M._busOrderStops(raw, mode)
            if ordered then
                local labeled = M._busLabelOrder(ordered)
                local line, why = M._busTryBuildRoute("linear", labeled, mode, maxDist)
                if line then
                    local total = math.max(tonumber(line.distA) or 0, tonumber(line.distB) or 0)
                    local chain = 0
                    for i = 1, #labeled - 1 do
                        chain = chain + M._busStraight(labeled[i], labeled[i + 1])
                    end
                    local ratio = total / math.max(chain, 1)
                    local entry = {
                        k = k, order = labeled, line = line,
                        total = total, ratio = ratio,
                    }
                    local old = validEntries[k]
                    if not old or entry.total < old.total - 1e-6
                        or (math.abs(entry.total - old.total) <= 1e-6 and entry.ratio < old.ratio) then
                        validEntries[k] = entry
                    end
                else
                    lastWhy = why or lastWhy
                end
            end
        end
    end
    local chosen = nil
    for k = maxStops, minStops, -1 do
        if validEntries[k] then chosen = validEntries[k]; break end
    end
    if not chosen then
        for k = minStops - 1, 2, -1 do
            if validEntries[k] then chosen = validEntries[k]; break end
        end
    end
    if not chosen then return nil, nil, nil, lastWhy end
    local ringLine = nil
    if chosen.k >= 3 then
        local rl = M._busTryBuildRoute("ring", chosen.order, mode, maxDist)
        if rl then ringLine = rl end
    end
    return chosen.line, ringLine, chosen, ""
end

M._pickBusRoutes = function(minStops, maxStops, maxDistM)
    local b = M._busEnsure()
    b.routeRequests = (b.routeRequests or 0) + 1
    minStops = M._busInt(minStops, 3)
    maxStops = M._busInt(maxStops, 6)
    if minStops < 2 then minStops = 2 end
    if minStops > 6 then minStops = 6 end
    if maxStops < minStops then maxStops = minStops end
    if maxStops > 6 then maxStops = 6 end
    local maxDist = M._busNum(maxDistM, 50000)
    if not maxDist or maxDist <= 0 then maxDist = 50000 end
    if maxDist > 100000 then maxDist = 100000 end
    local ox, oy, oz = 0, 0, 0
    local hasPos = false
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        local p = veh and veh.getPosition and veh:getPosition()
        if p and M._busNum(p.x, nil) and M._busNum(p.y, nil) and M._busNum(p.z, nil) then
            ox, oy, oz = p.x, p.y, p.z
            hasPos = true
        end
    end)
    if not hasPos then
        return M._busFailRoute("no_position", "no_vehicle")
    end
    local origin = { x = ox, y = oy, z = oz }
    local graphAvailable = false
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        graphAvailable = mapData ~= nil and type(mapData.nodes) == "table"
            and next(mapData.nodes) ~= nil
    end)
    local planner = nil
    if graphAvailable and M._missionRoutePlanner then
        planner = M._missionRoutePlanner()
    end
    local useGraph = graphAvailable and planner ~= nil
    local mode = useGraph and "graph" or "poi"
    local pois = M._busCollectPois()
    local candidates = {}
    if useGraph then
        local bound = {}
        for _, c in ipairs(pois) do
            local r = M._busBindToRoad(c)
            if r then bound[#bound + 1] = r end
        end
        bound = M._busDedupStops(bound, 100)
        if #bound < minStops then
            local roads = M._busRoadFallback(origin, pois)
            local merged = {}
            for _, c in ipairs(bound) do merged[#merged + 1] = c end
            for _, c in ipairs(roads) do merged[#merged + 1] = c end
            bound = M._busDedupStops(merged, 100)
        end
        if #bound < 2 then
            return M._busFailRoute("not_enough_pois", tostring(#bound))
        end
        candidates = bound
    else
        local filtered = {}
        for _, c in ipairs(pois) do
            if M._busHeightOk(c) then
                if c.label ~= nil and c.label ~= "" then
                    c.label = M._busSanitizeLabel(c.label, 1)
                    c.emptyLabel = false
                else
                    c.label = ""
                    c.emptyLabel = true
                end
                filtered[#filtered + 1] = c
            end
        end
        filtered = M._busDedupStops(filtered, 150)
        if #filtered < 2 then
            return M._busFailRoute("no_graph_no_pois", tostring(#filtered))
        end
        candidates = filtered
    end
    local sortedOrigin = {}
    for i, c in ipairs(candidates) do
        sortedOrigin[#sortedOrigin + 1] = {
            c = c, d = M._busStraight(origin, c), idx = i,
        }
    end
    table.sort(sortedOrigin, function(a, b)
        if math.abs(a.d - b.d) > 1e-6 then return a.d < b.d end
        return a.idx < b.idx
    end)
    local start = nil
    local startOrigD = nil
    for _, item in ipairs(sortedOrigin) do
        if start and item.d > startOrigD + 250 then break end
        local reachable = false
        if mode == "poi" then
            reachable = true
        else
            local nearOrigin = M._busStraight(origin, item.c) <= 1
            if nearOrigin then
                reachable = true
            else
                local _, okPlan = M._busPairDist("graph", origin, item.c)
                reachable = okPlan
            end
        end
        if reachable then
            if not start then
                start = item.c
                startOrigD = item.d
            end
            if type(item.c.label) == "string" and item.c.label ~= "" then
                start = item.c
                break
            end
        end
    end
    if not start then
        return M._busFailRoute("route_failed", "no_start")
    end
    local withinDist = {}
    local ranked = {}
    for i, c in ipairs(candidates) do
        local d, ok = 0, true
        if c ~= start then d, ok = M._busPairDist(mode, start, c) end
        if ok and d <= maxDist then
            withinDist[#withinDist + 1] = c
            ranked[#ranked + 1] = {
                c = c, d = d, idx = i,
                named = (type(c.label) == "string" and c.label ~= "") and 0 or 1,
            }
        end
    end
    candidates = withinDist
    if #candidates < 2 then
        return M._busFailRoute("route_failed", "max_dist")
    end
    table.sort(ranked, function(a, b)
        if math.abs(a.d - b.d) > 1e-6 then return a.d < b.d end
        if a.named ~= b.named then return a.named < b.named end
        return a.idx < b.idx
    end)
    local pool = { start }
    local poolSeen = { [start] = true }
    local rankedCount = #ranked
    local function addPool(c)
        if c and not poolSeen[c] then
            pool[#pool + 1] = c
            poolSeen[c] = true
        end
    end
    if rankedCount <= 48 then
        for _, it in ipairs(ranked) do addPool(it.c) end
    else
        -- Keep the nearest stops so the tight sep fallback can reach them,
        -- then stratify the remaining slots across the rest of the ranking.
        local nearCount = math.min(6, rankedCount)
        for i = 1, nearCount do addPool(ranked[i] and ranked[i].c) end
        local slots = 48 - #pool
        if slots > 0 then
            local firstIdx = nearCount + 1
            for i = 0, slots - 1 do
                local idx = firstIdx
                if slots > 1 then
                    idx = firstIdx
                        + math.floor(i * (rankedCount - firstIdx) / (slots - 1) + 0.5)
                end
                addPool(ranked[idx] and ranked[idx].c)
            end
        end
    end
    local farD = 0
    for _, it in ipairs(ranked) do
        if it.d > farD then farD = it.d end
    end
    local availableCount = #candidates
    local minStopsEff = math.min(minStops, availableCount)
    if minStopsEff < 2 then minStopsEff = 2 end
    local maxStopsEff = math.min(maxStops, availableCount)
    if maxStopsEff < minStopsEff then maxStopsEff = minStopsEff end
    if maxStopsEff > #pool then maxStopsEff = #pool end
    if maxStopsEff < minStopsEff then maxStopsEff = minStopsEff end
    local baseSep = (mode == "poi") and 250 or 180
    local sepTarget = math.min(
        maxDist / math.max(2, (maxStopsEff - 1) * 2),
        farD / math.max(2, maxStopsEff))
    local sep = math.max(baseSep, sepTarget)
    local maxAttempts = 4
    local attempts = 0
    local linearLine, ringLine = nil, nil
    local fallbackLine, fallbackRing, fallbackCount = nil, nil, 0
    local lastWhy = "route_failed"
    while attempts < maxAttempts do
        attempts = attempts + 1
        -- Last attempt falls back to the tightest spacing so nearby stops
        -- are still reachable when a far stop stretched the initial sep.
        if attempts == maxAttempts then sep = math.min(sep, 40) end
        b.routeAttempts = (b.routeAttempts or 0) + 1
        local line, ring, chosen, why = M._busPlanCompact(pool, start,
            minStopsEff, maxStopsEff, sep, nil, mode, maxDist)
        if line and chosen then
            local count = #(chosen.order or {})
            if count >= minStopsEff then
                linearLine, ringLine = line, ring
                break
            elseif count > fallbackCount then
                fallbackLine, fallbackRing, fallbackCount = line, ring, count
            end
        else
            lastWhy = why or lastWhy
        end
        sep = sep * 0.6
        if sep < 40 then sep = 40 end
    end
    if not linearLine then
        if fallbackLine then
            linearLine, ringLine = fallbackLine, fallbackRing
        else
            return M._busFailRoute("route_failed", lastWhy)
        end
    end
    M._busSendLine(linearLine)
    if ringLine then M._busSendLine(ringLine) end
    return true
end

M._onBusMessage = function(kind, p)
    p = p or {}
    local handled = true
    if kind == "bus_offers" then
        M._busHandleOffers(p)
    elseif kind == "bus_start" then
        M._busHandleStart(p)
    elseif kind == "bus_state" then
        M._busHandleState(p)
    elseif kind == "bus_result" then
        M._busHandleResult(p)
    elseif kind == "bus_continuation" then
        M._busHandleContinuation(p)
    elseif kind == "bus_idle" then
        M._busHandleIdle(p)
    elseif kind == "bus_cancel" then
        M._busHandleCancel(p)
    elseif kind == "bus_error" then
        M._busHandleError(p)
    elseif kind == "bus_request" then
        local b = M._busEnsure()
        b.error = nil
        b.offers = {}
        b.browsing = true
        b.searchId = tostring(p[5] or "")
        M._pickBusRoutes(M._busInt(p[2], 3), M._busInt(p[3], 6), p[4])
    else
        handled = false
    end
    if handled and M._emitBusHud then M._emitBusHud() end
end

M._busTick = function(dt)
    local b = M._bus
    if M.modulesMissions == false then
        if b and (b.active
                or (type(b.dummySeats) == "table" and #b.dummySeats > 0)
                or b.doorCmdState == "open"
                or (type(b.offers) == "table" and #b.offers > 0)
                or b.result ~= nil or b.continuation ~= nil or b.error ~= nil
                or b.browsing == true or b.target ~= nil) then
            M._resetBus(false)
        end
        return
    end
    if type(b) ~= "table" then b = M._busEnsure() end
    if M._busMaybeTeleportStart then M._busMaybeTeleportStart(b, true) end
    local now = os.clock()
    local step = tonumber(dt) or 0
    local veh = be and be:getPlayerVehicle(0)
    local pos = veh and veh.getPosition and veh:getPosition() or nil
    local vel = veh and veh.getVelocity and veh:getVelocity() or nil

    if not b.active then
        b.target = nil
        if type(b.dummySeats) == "table" and #b.dummySeats > 0 then
            M._busDummyClear(b)
        end
        if b.doorCmdState == "open" then
            if veh and M._missionDoorsAction then M._missionDoorsAction(veh, "bus", "close") end
            b.doorCmdState = "closed"
            b.doorOpenedStop = nil
        end
        if b.continuation ~= nil then
            if now - (b.lastHudEmitAt or 0) >= 0.5 then
                M._emitBusHud()
            end
        end
        return
    end

    local stops = b.stops or {}
    local stopIndex = tonumber(b.stopIndex) or 0
    local stop = stops[stopIndex]

    local tripId = tostring(b.tripId or "")

    if stop then
        local key = tripId .. "|" .. tostring(stopIndex) .. "|"
            .. tostring(stop.x) .. "|" .. tostring(stop.y) .. "|" .. tostring(stop.z)
        if b.routeDistKey ~= key or (now - (b.routeDistAt or 0)) >= 2.0 then
            local dist = 0
            if pos then
                local straight2d = M._busStraight2D(pos, stop)
                local d, planned = 0, false
                if not b.approx and M._missionRouteBetween then
                    d, planned = M._missionRouteBetween(
                        { x = pos.x, y = pos.y, z = pos.z or 0 },
                        { x = stop.x, y = stop.y, z = stop.z or 0 }, 4.0, M._busRouteMaxM)
                end
                if type(d) ~= "number" or d ~= d or not planned then
                    d = straight2d * 1.3
                end
                dist = math.max(0, d)
            end
            b.distanceNext = dist
            b.routeDistKey = key
            b.routeDistAt = now
        end
    else
        b.distanceNext = 0
        b.routeDistKey = nil
    end

    if b.phase == "to_stop" then
        if b.arriveSent and b.arriveSentAt and (now - b.arriveSentAt) >= 2.5 then
            b.arriveSent = false
            b.arriveSentAt = nil
        end
        if stop and pos and (now - (b.lastCheckAt or 0)) >= 0.5 then
            b.lastCheckAt = now
            local dist2d = M._busStraight2D(pos, stop)
            local speed = 1000
            if vel then
                local vx, vy, vz = tonumber(vel.x) or 0, tonumber(vel.y) or 0, tonumber(vel.z) or 0
                speed = math.sqrt(vx * vx + vy * vy + vz * vz)
            end
            if tripId ~= "" and not b.arriveSent and dist2d <= 15 and speed <= 1.0 then
                b.arriveSent = true
                b.arriveSentAt = now
                pcall(TriggerServerEvent, "ke_bus_arrive",
                    tripId .. "|" .. string.format("%d|%.2f|%.2f|%.2f",
                        stopIndex, pos.x, pos.y, pos.z))
            end
            if not b.approx and tripId ~= "" and stopIndex > 1 and stopIndex < #stops
                and b.skipSent ~= stopIndex and speed > 3 then
                local prevStop = stops[stopIndex - 1]
                local nextStop = stops[stopIndex + 1]
                if prevStop and nextStop then
                    local dx, dy = (stop.x or 0) - (prevStop.x or 0),
                        (stop.y or 0) - (prevStop.y or 0)
                    local len = math.sqrt(dx * dx + dy * dy)
                    if len > 0.1 then
                        local px = pos.x - (prevStop.x or 0)
                        local py = pos.y - (prevStop.y or 0)
                        local proj = (px * dx + py * dy) / len
                        local distCur = M._busStraight2D(pos, stop)
                        local distNext = M._busStraight2D(pos, nextStop)
                        local nextCloser = distNext < distCur
                        local towardNext = false
                        if not nextCloser and vel then
                            local vx = tonumber(vel.x) or 0
                            local vy = tonumber(vel.y) or 0
                            local nx = (nextStop.x or 0) - pos.x
                            local ny = (nextStop.y or 0) - pos.y
                            towardNext = (vx * vx + vy * vy) > 9 and (vx * nx + vy * ny) > 0
                        end
                        if proj > len + 60 and distCur > 100
                            and (nextCloser or towardNext) then
                            b.skipSent = stopIndex
                            pcall(TriggerServerEvent, "ke_bus_skip",
                                tripId .. "|" .. tostring(stopIndex))
                        end
                    end
                end
            end
        end
    end

    if veh then
        local phaseNow = b.phase or ""
        local prevTickPhase = b.doorLastPhase
        if phaseNow == "service" then
            if prevTickPhase ~= "service" then
                if b.doorCmdState ~= "open" then
                    if M._missionDoorsAction then M._missionDoorsAction(veh, "bus", "open") end
                    b.doorCmdState = "open"
                    b.doorOpenedStop = b.stopIndex
                end
            elseif b.doorCmdState == "open" and b.doorOpenedStop ~= b.stopIndex then
                if M._missionDoorsAction then M._missionDoorsAction(veh, "bus", "close") end
                b.doorCmdState = "closed"
                b.doorOpenedStop = nil
            end
        elseif b.doorCmdState == "open" then
            if M._missionDoorsAction then M._missionDoorsAction(veh, "bus", "close") end
            b.doorCmdState = "closed"
            b.doorOpenedStop = nil
        end
        b.doorLastPhase = phaseNow
    end

    local cap = tonumber(b.capacity) or 20
    if cap <= 0 then cap = 20 end
    local onboard = tonumber(b.onboard) or 0
    local target = 0
    if onboard > 0 then target = math.min(4, math.ceil(onboard / cap * 4)) end
    local vehId = M._missionVehId and M._missionVehId(veh) or nil
    local forceDummy = (b.dummyTarget ~= target)
        or (b.dummyVehId ~= nil and vehId ~= nil and b.dummyVehId ~= vehId)
    M._busDummySync(b, veh, now, forceDummy)

    if b.serviceStarted then
        if now < (b.teleportGraceUntil or 0) then
            b.serviceBaseline = false
            b.dmgPrev = nil
            b.lastDmgCheckAt = now
            b.lastVel = nil
            b.lastPos = pos and { x = pos.x, y = pos.y, z = pos.z } or nil
            b.sharp = 0
            b.sharpCalmAt = nil
        elseif not b.serviceBaseline then
            b.serviceBaseline = true
            b.dmgPrev = M._missionCurrentDamage(veh) or 0
            b.lastDmgCheckAt = now
            b.lastPos = pos and { x = pos.x, y = pos.y, z = pos.z } or nil
            b.lastVel = vel and { x = vel.x, y = vel.y, z = vel.z } or nil
            b.sharp = 0
            b.sharpCalmAt = nil
            b.lastSharpReportAt = nil
        else
            local moved = 0
            if pos and b.lastPos then
                local tx = pos.x - b.lastPos.x
                local ty = pos.y - b.lastPos.y
                local tz = pos.z - b.lastPos.z
                moved = math.sqrt(tx * tx + ty * ty + tz * tz)
            end
            local skipSharp = step > 0.2 or moved > 30
            if pos then b.lastPos = { x = pos.x, y = pos.y, z = pos.z } end
            if vel then
                if b.lastVel and not skipSharp then
                    local useStep = step
                    if useStep <= 0 then useStep = 1 / 60 end
                    local dvx = vel.x - b.lastVel.x
                    local dvy = vel.y - b.lastVel.y
                    local dv = math.sqrt(dvx * dvx + dvy * dvy)
                    local ax, ay = dvx / useStep, dvy / useStep
                    local accel = math.sqrt(ax * ax + ay * ay)
                    if dv > 6.0 then
                        b.sharpCalmAt = nil
                    elseif accel > 18.0 then
                        b.sharp = (b.sharp or 0) + 1
                        b.sharpCalmAt = nil
                        if now - (b.lastSharpReportAt or 0) >= 1 then
                            b.lastSharpReportAt = now
                            M._busReportDamage(b, 0.5, true)
                        end
                    elseif accel < 5.0 then
                        if not b.sharpCalmAt then b.sharpCalmAt = now end
                        if now - b.sharpCalmAt >= 3 then
                            b.sharp = 0
                            b.sharpCalmAt = nil
                        end
                    else
                        b.sharpCalmAt = nil
                    end
                end
                b.lastVel = { x = vel.x, y = vel.y, z = vel.z }
            end
            if now - (b.lastDmgCheckAt or 0) >= 2 then
                b.lastDmgCheckAt = now
                local dmg = M._missionCurrentDamage(veh) or 0
                if b.dmgPrev == nil then
                    b.dmgPrev = dmg
                else
                    local delta = dmg - b.dmgPrev
                    if delta >= 1 - 1e-9 then
                        M._busReportDamage(b, math.max(1, delta), false)
                    end
                    b.dmgPrev = dmg
                end
            end
        end
    end

    if b.active or b.continuation ~= nil then
        if now - (b.lastHudEmitAt or 0) >= 0.5 then
            M._emitBusHud()
        end
    end
end

function ke_bus_start()
    if M.modulesMissions == false then return false end
    local veh = be and be:getPlayerVehicle(0)
    if not veh then
        M._busSetError("no_vehicle", "")
        return false
    end
    local hp = nil
    pcall(function()
        local cv = core_vehicles
        if not cv then
            local ok, mod = pcall(require, "core/vehicles")
            if ok and type(mod) == "table" then cv = mod end
        end
        if cv and cv.getVehicleDetails then
            local vid = M._missionVehId and M._missionVehId(veh)
            local d = cv.getVehicleDetails(vid)
            local p = d and d.configs and tonumber(d.configs.Power)
            if p and p > 0 then hp = math.floor(p + 0.5) end
        end
    end)
    if not hp then hp = 150 end
    local model = ""
    pcall(function()
        if veh.getJBeamFilename then
            model = tostring(veh:getJBeamFilename() or "")
        elseif veh.getModelName then
            model = tostring(veh:getModelName() or "")
        end
    end)
    model = model:gsub("[%s|%c]", "")
    if #model > 64 then model = model:sub(1, 64) end
    local vehId = M._missionVehId and M._missionVehId(veh) or nil
    local capacity = M._busCapacityFor(vehId)
    local b = M._busEnsure()
    b.capacity = capacity
    b.error = nil
    if TriggerServerEvent then
        pcall(TriggerServerEvent, "ke_bus_start",
            tostring(hp) .. "|" .. model .. "|" .. tostring(capacity))
        b.browsing = true
        return true
    end
    return false
end
M.ke_bus_start = ke_bus_start

function ke_bus_accept(offerId)
    if M.modulesMissions == false then return false end
    local b = M._busEnsure()
    local key = tostring(offerId or "")
    if key == "" then return false end
    local payload = key
    local offer = nil
    for _, item in ipairs(b.offers or {}) do
        if type(item) == "table" and item.offer_id ~= nil
            and tostring(item.offer_id) == key then
            offer = item
            break
        end
    end
    if offer and offer.hasCoords and M._missionApproachDistance then
        local approach = M._missionApproachDistance(offer)
        if type(approach) == "number" and approach == approach and approach >= 0 then
            payload = payload .. "|" .. tostring(math.floor(approach + 0.5))
        end
    end
    if TriggerServerEvent then
        b.teleportPending = true
        b.teleportPendingTrip = nil
        b.teleportPendingPrevTrip = tostring(b.tripId or "")
        b.teleportRetryAt = 0
        pcall(TriggerServerEvent, "ke_bus_accept", payload)
        return true
    end
    return false
end
M.ke_bus_accept = ke_bus_accept

function ke_bus_continue(offerId)
    if M.modulesMissions == false then return false end
    local b = M._busEnsure()
    if TriggerServerEvent then
        b.teleportPending = true
        b.teleportPendingTrip = nil
        b.teleportPendingPrevTrip = tostring(b.tripId or "")
        b.teleportRetryAt = 0
        pcall(TriggerServerEvent, "ke_bus_continue", tostring(offerId or ""))
        return true
    end
    return false
end
M.ke_bus_continue = ke_bus_continue

function ke_bus_decline(offerId)
    if M.modulesMissions == false then return false end
    if TriggerServerEvent then
        pcall(TriggerServerEvent, "ke_bus_decline", tostring(offerId or ""))
        return true
    end
    return false
end
M.ke_bus_decline = ke_bus_decline

function ke_bus_cancel()
    if M.modulesMissions == false then return false end
    local b = M._busEnsure()
    local payload = ""
    if b.active and b.tripId and tostring(b.tripId) ~= "" then
        payload = tostring(b.tripId)
    end
    if TriggerServerEvent then
        pcall(TriggerServerEvent, "ke_bus_cancel", payload)
        return true
    end
    return false
end
M.ke_bus_cancel = ke_bus_cancel

function ke_bus_end_shift()
    if M.modulesMissions == false then return false end
    if TriggerServerEvent then
        pcall(TriggerServerEvent, "ke_bus_end_shift", "")
        return true
    end
    return false
end
M.ke_bus_end_shift = ke_bus_end_shift

M._resetBus(false)

-- Ctrl nodegrabber guard: during an active race, grabbing a node and holding
-- or pulling the car is reported once per grab and the node is released.
M._nodegrabTick = function(dt)
    if M._fairnessCfg and M._fairnessCfg.drag_mode == "off" then
        M._nodegrabActive = nil
        M._nodegrabOrigin = nil
        M._nodegrabReported = nil
        M._nodegrabHeld = nil
        return
    end
    local eligible = M._race.raceActive and M._race.raceGoTime > 0 and not M._race.localFinished and not M._localDisq
        and not (M._recoverUntil ~= nil and os.clock() < M._recoverUntil)
    if not eligible then
        M._nodegrabActive = nil
        M._nodegrabOrigin = nil
        M._nodegrabReported = nil
        M._nodegrabHeld = nil
        return
    end
    local grabbing = false
    pcall(function()
        local ng = extensions and extensions.core_nodegrabberGamepad
        local st = ng and ng.state
        grabbing = st and (st.grabbing == true or st.grabbing == 1) or false
        if grabbing and st.vehId ~= nil then
            local veh = be and be:getPlayerVehicle(0)
            local myId = nil
            if veh then
                if veh.getID then myId = veh:getID() end
                if myId == nil and veh.getId then myId = veh:getId() end
            end
            if myId == nil and be and be.getPlayerVehicleID then
                myId = be:getPlayerVehicleID(0)
            end
            if myId ~= nil and tostring(st.vehId) ~= tostring(myId) then
                grabbing = false
            end
        end
    end)
    if not grabbing then
        M._nodegrabActive = nil
        M._nodegrabOrigin = nil
        M._nodegrabReported = nil
        M._nodegrabHeld = nil
        return
    end
    local veh = be and be:getPlayerVehicle(0)
    local pos = veh and veh:getPosition()
    if not M._nodegrabActive then
        M._nodegrabActive = true
        M._nodegrabReported = false
        M._nodegrabHeld = 0
        M._nodegrabOrigin = pos and { x = pos.x, y = pos.y, z = pos.z } or nil
    end
    M._nodegrabHeld = (M._nodegrabHeld or 0) + (tonumber(dt) or 0)
    if M._nodegrabReported then return end
    local dist = 0
    if pos and M._nodegrabOrigin then
        local o = M._nodegrabOrigin
        local dx, dy, dz = pos.x - o.x, pos.y - o.y, pos.z - o.z
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    end
    if M._nodegrabHeld >= 0.25 or dist >= 1.5 then
        M._nodegrabReported = true
        if TriggerServerEvent then
            TriggerServerEvent("ke_nodegrab", string.format("%.1f", dist))
        end
        pcall(function()
            if be and be.nodeGrabber and be.nodeGrabber.onMouseButton then
                be.nodeGrabber:onMouseButton(false)
            end
        end)
        M._showToast(L("ПЕРЕТЯГИВАНИЕ МАШИНЫ", "CAR PULLING"), L("Ctrl-драг машины запрещён во время заезда!", "Using Ctrl to pull the car is forbidden during a race!"), "warning", 4)
    end
end

function M.onUpdate(dt)
    local ok, err = pcall(function()
    M._lastFrameDt = tonumber(dt) or 0
    M._trackVoteTick()
    M._carPickTick()
    M._carVoteTick()
    M._nodegrabTick(dt)
    if M._missionTick then M._missionTick(dt) end
    if M._busTick then M._busTick(dt) end
    M._fairnessRequestTick(dt)
    M._ghostTick = (M._ghostTick or 0) - (tonumber(dt) or 0)
    if M._ghostTick <= 0 then
        M._ghostTick = 0.1
        if M._syncGhost then M._syncGhost() end
    end
    local recovering = M._recoverUntil ~= nil and os.clock() < M._recoverUntil
    -- Resolve the mystery sphere only after its wheel sound finishes.
    if M._mysteryAt and os.clock() >= M._mysteryAt then
        local eff = M._mysteryEffect
        local mysteryToken = M._mysteryToken
        M._mysteryAt = nil
        M._mysteryEffect = nil
        M._mysteryToken = nil
        M._stopMysterySound()
        pcall(function() guihooks.trigger("KunetskaMystery", { show = false }) end)
        if eff then applyPowerup({ type = eff, token = mysteryToken }) end
    end
    -- Keep the field-repair gearbox type fresh, and restore the saved speed
    -- after the repair reset has settled.
    if os.clock() >= (M._gearboxQueryAt or 0) then
        M._gearboxQueryAt = os.clock() + 10
        M._queryGearboxType()
    end
    if M._fieldRepairAt and os.clock() >= M._fieldRepairAt then
        local rv = M._fieldRepairVel
        M._fieldRepairAt = nil
        M._fieldRepairVel = nil
        if rv then
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local refNode = (veh.getRefNodeId and veh:getRefNodeId()) or 0
                pcall(function()
                    veh:applyClusterVelocityScaleAdd(refNode, 0, rv.x, rv.y, rv.z)
                end)
                if veh.queueLuaCommand then
                    pcall(function()
                        veh:queueLuaCommand(string.format(
                            "if v and v.setVelocity then v:setVelocity(vec3(%.3f, %.3f, %.3f)) end",
                            rv.x, rv.y, rv.z))
                    end)
                end
                M._resetCrashSampler()
            end
        end
    end
    -- With hud=0 there is no spin to acknowledge. Otherwise wait for the
    -- animation, with a timeout in case the app hasn't loaded.
    if M._pendingSpawn and (not M.modulesHud or M._rouletteDone
            or os.clock() >= (M._rouletteSpawnDeadline or 0)) then
        local spawn = M._pendingSpawn
        M._pendingSpawn = nil
        M._rouletteDone = nil
        M._rouletteSpawnDeadline = nil
        M._spawnOrReplaceCar(spawn.model, spawn.cfg, spawn.paint)
        if M._race.preStartFreeze then M._setVehicleFreeze(true) end
        M._rt.teleportTimer = 0
    end
    updateTelemetry(dt)
    M._audio.updateNightTrack(dt)
    M._tickEventMapLights()
    M._timeSyncTick()
    updateLeaderboardHud(dt)
    M._audio.updateRaceMusic(dt)
    M._updateBoost(dt)
    -- Tick timed debuffs once per frame during a race.
    updateActiveDebuffs(dt)
    updateFireDebuff(dt)
    if M._race.pendingSwap then
        local sw = M._race.pendingSwap
        M._race.pendingSwap = nil
        pcall(function()
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local v = veh:getVelocity()
                if v then
                    M._rt.pendingRepairVel = vec3(v.x, v.y, v.z)
                    M._rt.pendingRepairTimer = 1.2
                end
            end
        end)
        M._spawnOrReplaceCar(sw.model, sw.cfg)
        M._audio.playEventSound("prepare")
        M._showToast(L("НОВАЯ ТАЧКА!", "NEW CAR!"), L("Тебе выпало: ", "You got: ") .. tostring(sw.carName or sw.model), "info", 4)
    end
    if M._rt.pendingRepairVel then
        M._rt.pendingRepairTimer = M._rt.pendingRepairTimer - dt
        if M._rt.pendingRepairTimer <= 0 then
            local rv = M._rt.pendingRepairVel
            M._rt.pendingRepairVel = nil
            pcall(function()
                local vObj = be and be:getPlayerVehicle(0)
                if vObj then
                    local refNode = (vObj.getRefNodeId and vObj:getRefNodeId()) or 0
                    vObj:applyClusterVelocityScaleAdd(refNode, 0, rv.x, rv.y, rv.z)
                    if vObj.queueLuaCommand then
                        vObj:queueLuaCommand("if electrics and electrics.values and (electrics.values.gearIndex or 0) == 0 and controller and controller.mainController and controller.mainController.shiftToGearIndex then controller.mainController.shiftToGearIndex(1) end")
                    end
                end
            end)
            M._resetCrashSampler()
        end
    end
    for kind, left in pairs(jokeEffects) do
        if left > 0 then jokeEffects[kind] = math.max(0, left - dt) end
    end
    if M._rt.tempFreezeTimer > 0 then
        M._rt.tempFreezeTimer = M._rt.tempFreezeTimer - dt
        if M._rt.tempFreezeTimer <= 0 then
            M._rt.tempFreezeTimer = 0
            -- Do not cancel the race-start or finish freeze with a temp freeze.
            if not M._race.preStartFreeze and not M._race.finishFreeze then
                M._setVehicleFreeze(false)
            end
        end
    end
    if M._rt.freezeActive then
        M._rt.freezeReapplyTimer = M._rt.freezeReapplyTimer + dt
        if M._rt.freezeReapplyTimer >= 0.5 then
            M._rt.freezeReapplyTimer = 0
            M._setVehicleFreeze(true)
        end
    end
    if M._race.finishFreeze and M._finishFreezeUntil and os.clock() > M._finishFreezeUntil then
        -- Never leave a solo/offline player frozen forever if ke_stop is lost.
        M._race.finishFreeze = false
        M._finishFreezeUntil = nil
        M._arrivedSent = nil
        M._setVehicleFreeze(false)
    end
    if M._rt.pendingTeleport then
        M._rt.teleportElapsed = M._rt.teleportElapsed + dt
        M._rt.teleportTimer = M._rt.teleportTimer - dt
        if M._rt.teleportTimer <= 0 then
            M._rt.teleportTimer = 1.2
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local vp = veh:getPosition()
                if M._rt.pendingTeleport.force or not vp or vp:distance(M._rt.pendingTeleport.pos) > 35 then
                    if doTeleportToGrid(M._rt.pendingTeleport) then M._rt.pendingTeleport.force = false end
                elseif M._rt.teleportElapsed > 3.5 then
                    M._rt.pendingTeleport = nil
                end
            end
        end
        if M._rt.teleportElapsed > 18 then
            M._rt.pendingTeleport = nil
        end
    end

    -- The HUD app may mount after ke_prepare (queueLeaderboardHud adds it late),
    -- so re-send the roulette payload once before the countdown reaches GO.
    if M.modulesHud and M._rouletteHud and not M._race.raceActive and not M._rouletteHudResent
        and (os.clock() - (M._rouletteHudSentAt or 0)) >= 0.8 then
        pcall(function()
            if guihooks and guihooks.trigger then
                guihooks.trigger("KunetskaRaceRoulette", M._rouletteHud)
            end
        end)
        M._rouletteHudResent = true
    end

    if not M._race.raceActive or not M._race.finishPos then return end
    M._race.raceGoTime = M._race.raceGoTime + dt

    local veh = be and be:getPlayerVehicle(0)
    if not veh then return end

    local pos = veh:getPosition()
    if not pos then return end
    local cpPrev = M._cpPrevPos
    if M._rt.pendingTeleport or M._rt.pendingRepairVel or recovering or M._rt.freezeActive then cpPrev = nil end
    M._cpPrevPos = vec3(pos.x, pos.y, pos.z)

    -- Track real driven distance for hardcore distance-based debuffs. Skip
    -- frozen/teleport/repair frames so a teleport cannot add hundreds of meters.
    if M._rt.freezeActive or M._rt.pendingTeleport or M._rt.pendingRepairVel or recovering then
        M._rt.lastDistancePos = vec3(pos.x, pos.y, pos.z)
    else
        if M._rt.lastDistancePos then
            local step = pos:distance(M._rt.lastDistancePos)
            if step > 0.05 and step < 80 then
                M._rt.raceDistance = M._rt.raceDistance + step
            end
        end
        M._rt.lastDistancePos = vec3(pos.x, pos.y, pos.z)
        maybeApplyDistanceDebuff()
    end

    checkPowertrainBroken(veh, dt)
    M._checkMechBroken(veh, dt)
    updatePowerups(dt)
    if M._rt.shieldTimer > 0 then
        M._rt.shieldTimer = math.max(0, M._rt.shieldTimer - dt)
    end
    -- Derby: a shielded driver may still ram; the victim's shield is enforced
    -- server-side. Race: keep suppressing the reporter's own collision penalty.
    if (M._race.derbyMode or M._rt.shieldTimer <= 0) and not recovering then
        checkPlayerCollision(veh, dt)
    end

    -- Trigger checks run every frame: their radii are 15-30 m, so a 0.5 s
    -- sample can jump straight over them at race speed.
    if M._ringActive and (M._ringCooldown or 0) > 0 then
        M._ringCooldown = math.max(0, M._ringCooldown - dt)
    end
    if M._race.checkpointsEnabled and M._race.currentCpIdx <= #M._race.checkpoints then
        local checkIdx = M._race.currentCpIdx
        local cpHit = M._checkpointHit(checkIdx, pos)
        if not cpHit and cpPrev then
            cpHit = M._checkpointSweptHit(checkIdx, cpPrev, pos, dt)
        end
        if cpHit then
            M._audio.playEventSound("powerup")
            M._showToast(L("ЧЕКПОИНТ!", "CHECKPOINT!"), L(string.format("Пройдено %d из %d", checkIdx, #M._race.checkpoints), string.format("Passed %d of %d", checkIdx, #M._race.checkpoints)), "info", 3)
            local passedCpIdx = checkIdx
            M._race.currentCpIdx = checkIdx + 1
            -- A physical pass on a self-overlapping route may have happened
            -- while the matcher was still on the parallel leg. Re-anchor it to
            -- the passed checkpoint so the remaining distance and the next
            -- checkpoints continue on the right leg.
            local passedMeta = M._cpMeta and M._cpMeta[checkIdx]
            local oldAt = M._racePath and M._racePath.lastAt
            local realignRemain = nil
            if passedMeta and tonumber(passedMeta.routeDist) and M._racePath
                and M._racePath.route and #M._racePath.route >= 2 then
                local atDist = tonumber(passedMeta.routeDist)
                if not M._ringActive and oldAt ~= nil
                    and math.abs(oldAt - atDist) > 120 then
                    realignRemain = math.max(0, (tonumber(M._racePath.len) or 0) - atDist)
                end
                M._racePath.lastAt = atDist
                M._racePath.lastPos = vec3(pos.x, pos.y, pos.z)
                local bestI, bestDiff = M._routeIdx or 2, math.huge
                for i = 2, #M._racePath.route do
                    local diff = math.abs((tonumber(M._racePath.route[i].dist) or 0) - atDist)
                    if diff < bestDiff then bestDiff, bestI = diff, i end
                end
                M._routeIdx = bestI
            end
            -- Checkpoint evidence: send the passed index once per checkpoint.
            -- The server keeps its own progress and writes a cut incident on a
            -- gap; it never gates the finish on this event.
            M._cutReported = nil
            if TriggerServerEvent then
                TriggerServerEvent("ke_cp", passedCpIdx .. "|" .. #M._race.checkpoints)
                if realignRemain then
                    TriggerServerEvent("ke_cp_realign", string.format("%.1f", realignRemain))
                end
            end
            M._updateActiveGpsTarget()
        end
    end
    if M._ringActive then
        -- Ring: start and finish are the same point. A lap counts only after
        -- every checkpoint of the current lap; while checkpoints remain the
        -- start/finish zone is simply ignored (no locked toast or cut report).
        if M._race.currentCpIdx > #M._race.checkpoints and M._finishCrossed(pos, true)
            and not M._race.localFinished and (M._ringCooldown or 0) <= 0 then
            local lapsTotal = math.max(2, math.min(5, math.floor(tonumber(M._ringLaps) or 3)))
            local lapNow = math.max(1, math.min(lapsTotal, math.floor(tonumber(M._ringLap) or 1)))
            local lapClock = os.clock()
            local lapTime = math.max(0, lapClock - (M._ringLapStart or lapClock))
            local bestLap = lapTime
            if M._ringBestLap and M._ringBestLap > 0 then
                bestLap = math.min(M._ringBestLap, lapTime)
            end
            M._ringLastLap = lapTime
            M._ringBestLap = bestLap
            M._ringCooldown = 3
            local ringPayload = tostring(lapNow) .. "|" .. tostring(lapsTotal)
            if lapNow < lapsTotal then
                M._ringLap = lapNow + 1
                M._ringLapStart = lapClock
                M._emitRingHud(M._ringHudPayload(lapNow + 1, lapsTotal, 0, lapTime, bestLap, false, true))
                M._race.currentCpIdx = 1
                M._cutReported = nil
                M._finishLockToastAt = nil
                M._racePath.finishLockedAt = 0
                -- Restart route matching at the loop start so the remaining
                -- distance stays continuous across the lap boundary.
                M._routeIdx = 2
                M._racePath.lastAt = 0
                M._racePath.lastPos = vec3(pos.x, pos.y, pos.z)
                -- Fresh sphere layout for the new lap before telling the
                -- server, so its taken-id reply arrives after the layout exists.
                if M._ringRefreshPowerups then M._ringRefreshPowerups(M._ringLap) end
                if TriggerServerEvent then
                    TriggerServerEvent("ke_lap", ringPayload)
                end
                M._updateActiveGpsTarget()
                M._audio.playEventSound("powerup")
                M._showToast(L("КРУГ " .. tostring(lapNow) .. "/" .. tostring(lapsTotal),
                    "LAP " .. tostring(lapNow) .. "/" .. tostring(lapsTotal)),
                    L("Следующий круг!", "Next lap!"), "info", 3)
                M._showMsg(L("Круг " .. tostring(lapNow) .. " из " .. tostring(lapsTotal) .. " пройден!",
                    "Lap " .. tostring(lapNow) .. " of " .. tostring(lapsTotal) .. " done!"), 3)
            else
                if TriggerServerEvent then
                    TriggerServerEvent("ke_lap", ringPayload)
                end
                M._race.localFinished = true
                M._finishLocalView()
                if M._clearOffRoute then M._clearOffRoute() end
                M._race.finishFreeze = true
                M._finishFreezeUntil = os.clock() + 20
                M._setVehicleFreeze(true)
                -- finish view hid the ring panel; show the frozen final lap.
                M._emitRingHud(M._ringHudPayload(lapsTotal, lapsTotal, lapTime, lapTime, bestLap, true, false))
                M._audio.playEventSound("finish")
                M._showMsg(L("ФИНИШ!", "FINISH!"), 5)
                if M._raceFormatKey ~= "duel" then M._pushRaceResult(true) end
                M._pushRaceCountdown(nil, false)
                return
            end
        end
    elseif (not M._race.checkpointsEnabled or M._race.currentCpIdx > #M._race.checkpoints)
        and M._finishCrossed(pos, false) then
        -- One finish attempt = one ke_arrived and one freeze/result hand-off.
        local localFinished = M._race.localFinished
        if localFinished then return end
        M._finishLocalView()
        M._race.localFinished = true
        if M._clearOffRoute then M._clearOffRoute() end
        M._race.finishFreeze = true
        M._finishFreezeUntil = os.clock() + 20
        M._setVehicleFreeze(true)
        M._audio.playEventSound("finish")
        M._showMsg(L("ФИНИШ!", "FINISH!"), 5)
        if M._raceFormatKey ~= "duel" then M._pushRaceResult(true) end
        M._pushRaceCountdown(nil, false)
        -- Keep the soundtrack until the whole race ends (ke_stop).
        if not M._arrivedSent then
            M._arrivedSent = true
            if TriggerServerEvent then
                TriggerServerEvent("ke_arrived", "")
            end
        end
        return
    end
    if M._racePath.finishLockedAt > 0 then
        M._racePath.finishLockedAt = math.max(0, M._racePath.finishLockedAt - dt)
    end

    M._rt.updateTimer = M._rt.updateTimer + dt
    if M._rt.updateTimer < 0.5 then return end
    M._rt.updateTimer = 0

    -- Report distance along the planned route, not straight-line. The server
    -- uses this for standings/leader order, so cutting corners no longer wins.
    local routeDist = nil
    M._routeOffset = nil
    if M._racePath.route and #M._racePath.route >= 2 and M._racePath.len > 0 then
        local route = M._racePath.route
        local prevIdx = M._routeIdx or 2
        local lastAt = M._racePath.lastAt
        local lastPos = M._racePath.lastPos
        local moved = lastPos and pos:distance(lastPos) or nil
        local maxAdvance = nil
        if lastAt and moved then maxAdvance = moved * 1.5 + 50 end
        local bestD, bestAt, bestIdx, bestScore = 1e9, 0, prevIdx, 1e9
        local function scanRange(i0, i1)
            for i = i0, i1 do
                local a, b = route[i - 1], route[i]
                local ab = b.pos - a.pos
                local ap = pos - a.pos
                local len2 = ab:dot(ab)
                local t = 0
                if len2 > 1e-6 then
                    t = math.max(0, math.min(1, ap:dot(ab) / len2))
                end
                local closest = a.pos + ab * t
                local d = pos:distance(closest)
                local candAt = a.dist + (b.dist - a.dist) * t
                -- A route can loop back onto a nearby road. Without a
                -- penalty a future overlapping segment looks closer and the
                -- remaining distance drops by hundreds of meters in one tick,
                -- which the server rightly treats as a route jump. Prefer the
                -- current part of the route unless the car is actually far off it.
                local score = d
                if not lastAt then
                    -- With no anchor yet (start / free scan) a route can cross
                    -- itself: prefer the earlier leg at nearly the same spot
                    -- so a sprint/rally start never latches onto a later leg
                    -- and blocks real checkpoints by the 120 m window.
                    score = d + (tonumber(candAt) or 0) * 0.02
                end
                if maxAdvance and candAt > lastAt + maxAdvance then
                    score = d + 60
                end
                if maxAdvance and candAt < lastAt - maxAdvance then
                    -- A large backward jump is also a teleport (recovery,
                    -- repair, smoke): keep the current leg preferred when an
                    -- overlapping earlier leg happens to be physically near.
                    score = d + 60
                end
                if score < bestScore then
                    bestScore = score
                    bestD = d
                    bestAt = candAt
                    bestIdx = i
                end
            end
        end
        -- Search around the previous segment first: on hairpins the globally
        -- nearest segment can belong to a later part of the route and fake a
        -- near-finish position. Fall back to a full scan only if far off-route.
        -- With no previous segment (start or post-teleport reset), scan once
        -- across the whole route so the new position lands on its real leg.
        if not lastAt then
            scanRange(2, #route)
        else
            scanRange(math.max(2, prevIdx - 8), math.min(#route, prevIdx + 60))
            if bestD > 120 then
                bestD, bestAt, bestIdx, bestScore = 1e9, 0, prevIdx, 1e9
                scanRange(2, #route)
            end
        end
        M._routeIdx = bestIdx
        M._racePath.lastAt = bestAt
        M._racePath.lastPos = vec3(pos.x, pos.y, pos.z)
        if M._ringActive then
            -- Monotonic remaining distance across all laps:
            -- (laps_total - lap) * loopLen + local remaining.
            local lapsTotal = math.max(2, math.min(5, math.floor(tonumber(M._ringLaps) or 3)))
            local lapNow = math.max(1, math.min(lapsTotal, math.floor(tonumber(M._ringLap) or 1)))
            routeDist = (lapsTotal - lapNow) * M._racePath.len + math.max(0, M._racePath.len - bestAt)
        else
            routeDist = math.max(0, M._racePath.len - bestAt)
        end
        M._routeOffset = bestD
        local cutMode = (M._fairnessCfg and M._fairnessCfg.cut_mode) or "penalty"
        local offLimits = M._offRouteLimits or { enter = 35, exit = 25, advance = 100, warnSec = 3 }
        local offAllowed = cutMode ~= "off" and not M._race.derbyMode
            and M._raceFormatKey ~= "derby" and M._raceFormatKey ~= "drag"
        if M._rt.freezeActive or M._rt.pendingTeleport or M._race.localFinished or M._localDisq or recovering or not offAllowed then
            if M._clearOffRoute then M._clearOffRoute() end
        elseif bestD > offLimits.enter then
            if not M._offRouteSince then
                M._offRouteSince = os.clock()
                M._offRouteStartDist = routeDist
                M._offRouteWarned = false
                M._offRouteReported = false
                M._offRoutePrevD = nil
            end
            local returning = M._offRoutePrevD ~= nil and bestD < M._offRoutePrevD - 2
            if not M._offRouteWarned and os.clock() - M._offRouteSince >= offLimits.warnSec then
                M._offRouteWarned = true
                M._showToast(L("ВНЕ МАРШРУТА! Вернись на трассу.", "OFF ROUTE! Get back on the track."), L("Ты срезал или ушёл с трассы.", "You left the route."), "warning", 3)
            end
            local advanced = (M._offRouteStartDist or routeDist) - routeDist
            if not returning and not M._offRouteReported and advanced > offLimits.advance then
                M._offRouteReported = true
                if TriggerServerEvent then
                    TriggerServerEvent("ke_offroute", string.format("%.0f|%.0f", advanced, bestD))
                end
            end
            M._offRoutePrevD = bestD
        elseif bestD <= offLimits.exit then
            if M._clearOffRoute then M._clearOffRoute() end
        else
            M._offRoutePrevD = bestD
        end
    else
        if M._clearOffRoute then M._clearOffRoute() end
    end
    if routeDist == nil then routeDist = pos:distance(M._race.finishPos) end

    if TriggerServerEvent then
        TriggerServerEvent("ke_pos_update", string.format("%.1f", routeDist))
    end
    end)
    if not ok then logClientError("onUpdate", err) end
end

-- Roulette spin data pushed right before ke_prepare for race/derby events:
-- "modelsCsv|configsCsv|countdownSeconds" (CSV fields split on ';').
function ke_rouletteDone()
    M._rouletteDone = true
end
M.ke_rouletteDone = ke_rouletteDone

function M.ke_roulette(raw)
    if type(raw) ~= "string" then return end
    local parts = {}
    for token in (raw .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    local models, configs = {}, {}
    for item in tostring(parts[1] or ""):gmatch("([^;]+)") do
        local trimmed = item:match("^%s*(.-)%s*$")
        if trimmed and trimmed ~= "" then models[#models + 1] = trimmed end
    end
    for item in tostring(parts[2] or ""):gmatch("([^;]+)") do
        local trimmed = item:match("^%s*(.-)%s*$")
        if trimmed and trimmed ~= "" then configs[#configs + 1] = trimmed end
    end
    M._roulette = {
        models = models,
        configs = configs,
        cd = tonumber(parts[3]) or 0,
    }
end

-- Catch-up / balance tick from the server during a race:
-- "mode|level|gapMeters|place". Every mode is stored regardless of whether
-- checkpoints are enabled: boost accumulation is driven by the balance mode.
function M.ke_balance(raw)
    if type(raw) ~= "string" then return end
    local parts = {}
    for token in (raw .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    local mode = parts[1] or ""
    if mode == "off" or mode == "0" or mode == "" then
        -- Balance disabled: drop chase state but keep charges already earned.
        M._balance = nil
        M._boostLevel = 0
        M._emitBoost()
        return
    end
    local level = tonumber(parts[2]) or 0
    M._balance = {
        mode = mode,
        level = level,
        gap = tonumber(parts[3]) or 0,
        place = tonumber(parts[4]) or 0,
    }
    M._boostLevel = level
    M._emitBoost()
end

-- ================= ACCUMULATED CATCH-UP BOOST =================
-- Emits the HUD payload {charges, max, progress, level, active}. Called on
-- state changes plus the throttled tick in M._updateBoost, never per frame.
M._emitBoost = function()
    local charges = M._boostCharges or 0
    local level = M._boostLevel or 0
    local active = M._race.raceActive and not M._race.derbyMode and not M._race.localFinished
        and (charges > 0 or (M._balance and M._balance.mode == "chase" and level > 0))
    local progress = M._boostProgress or 0
    if progress < 0 then progress = 0 elseif progress > 1 then progress = 1 end
    if M.modulesHud then
        pcall(function()
            if guihooks and guihooks.trigger then
                guihooks.trigger("KunetskaBoost", {
                    charges = charges,
                    max = M._boostMax or 3,
                    progress = progress,
                    level = level,
                    active = active and true or false,
                })
            end
        end)
    end
    M._boostEmitAt = os.clock()
    M._boostSig = tostring(charges) .. "|" .. tostring(level) .. "|" .. tostring(active)
    return active
end

-- Reset charges/progress/level. A new race and stop/clearMarkers pass emit so
-- the HUD hides the panel at once instead of waiting for the next tick.
M._resetBoost = function(emit)
    M._boostCharges = 0
    M._boostProgress = 0
    M._boostLevel = 0
    M._boostSig = nil
    if emit then M._emitBoost() end
end

-- Per-frame accumulator. Rate is one charge per (12 - level*2) seconds:
-- level 1 = 10 s, level 2 = 8 s, level 3 = 6 s. Only chases accumulate;
-- existing charges stay put when the player stops chasing.
M._updateBoost = function(dt)
    local level = tonumber(M._boostLevel) or 0
    if level < 0 then level = 0 elseif level > 3 then level = 3 end
    local charges = M._boostCharges or 0
    local maxCharges = M._boostMax or 3
    local chasing = M._race.raceActive and not M._race.derbyMode and not M._race.localFinished and M._balance
        and M._balance.mode == "chase" and level > 0
    if chasing and dt and dt > 0 and charges < maxCharges then
        local progress = (M._boostProgress or 0) + dt / (12 - level * 2)
        while progress >= 1 and charges < maxCharges do
            charges = charges + 1
            progress = progress - 1
        end
        if charges >= maxCharges then progress = 0 end
        M._boostCharges = charges
        M._boostProgress = progress
    end
    local active = M._race.raceActive and not M._race.derbyMode and not M._race.localFinished and (charges > 0 or chasing)
    local sig = tostring(charges) .. "|" .. tostring(level) .. "|" .. tostring(active)
    local now = os.clock()
    if sig ~= M._boostSig then
        M._emitBoost()
    elseif active and (now - (M._boostEmitAt or 0)) >= 0.25 then
        M._emitBoost()
    end
end

-- Spend one charge for a manual forward impulse. Not available in derby or
-- free roam, while frozen, or during a pending grid teleport.
function M.useBoost()
    local charges = M._boostCharges or 0
    if charges <= 0 then
        M._showToast(L("БУСТ", "BOOST"), L("Нет зарядов буста", "No boost charges"), "info", 2.5)
        return false
    end
    if not M._race.raceActive or M._race.derbyMode or M._race.localFinished or M._rt.pendingTeleport or M._rt.freezeActive then
        M._showToast(L("БУСТ", "BOOST"), L("Буст доступен только в заезде", "Boost is available only during a race"), "info", 2.0)
        return false
    end
    M._boostCharges = charges - 1
    local level = tonumber(M._boostLevel) or 0
    if level < 0 then level = 0 elseif level > 3 then level = 3 end
    local impulse = 8 + level * 2
    if impulse < 8 then impulse = 8 elseif impulse > 14 then impulse = 14 end
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        if not veh then return end
        local dir = veh.getDirectionVector and veh:getDirectionVector()
        if not dir then return end
        dir:normalize()
        local refNode = (veh.getRefNodeId and veh:getRefNodeId()) or 0
        veh:applyClusterVelocityScaleAdd(refNode, 1.0,
            dir.x * impulse, dir.y * impulse, dir.z * 1.5)
    end)
    M._resetCrashSampler()
    M._audio.playEventSound("powerup")
    M._showToast(L("БУСТ!", "BOOST!"), L("БУСТ! Осталось ", "BOOST! Charges left: ") .. tostring(M._boostCharges), "success", 2.5)
    M._emitBoost()
    return true
end

-- Global bridge for the HUD button and the Controls action.
function ke_use_boost()
    return M.useBoost()
end
M.ke_use_boost = ke_use_boost

-- ================= PLAYER-PROPOSED RACE =================
-- Protocol: client -> ke_proposal_configs_req (empty),
-- ke_propose_race|<config_id or random>, ke_vote_race|1 / ke_vote_race|0.
-- Inbound ke_proposal_configs: records "~", fields "|":
--   id|name|name_en|format|builtin(1/0)|summary|summary_en
-- Inbound ke_race_proposal (11 fields) or "hide"/"0":
--   show|proposer|seconds|yes|no|format|config_id|name|name_en|summary|summary_en
-- Shorter show payloads are rejected and hidden.
M._PROPOSAL_FORMATS = {
    sprint = true,
    derby = true,
    rally = true,
    ring = true,
    heat_final = true,
    drag = true,
}
M._PROPOSAL_MAX_CONFIGS = 100

M._splitProposalFields = function(line)
    local out = {}
    local text = tostring(line or "")
    local start = 1
    while true do
        local pos = text:find("|", start, true)
        if not pos then
            out[#out + 1] = text:sub(start)
            break
        end
        out[#out + 1] = text:sub(start, pos - 1)
        start = pos + 1
    end
    return out
end

M._emitProposalConfigs = function(configs)
    if not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaProposalConfigs", { configs = configs or {} })
        end
    end)
end

function M.onProposalConfigs(raw)
    local text = tostring(raw or "")
    local configs = {}
    local ok = pcall(function()
        if text == "" then return end
        local start = 1
        while true do
            local pos = text:find("~", start, true)
            local record = pos and text:sub(start, pos - 1) or text:sub(start)
            if pos == nil then
                -- Last record without a trailing separator.
                if record == "" then break end
            end
            if record ~= "" and #configs < M._PROPOSAL_MAX_CONFIGS then
                local fields = M._splitProposalFields(record)
                local id = tostring(fields[1] or ""):sub(1, 80)
                if id ~= "" then
                    local format = tostring(fields[4] or ""):lower()
                    format = format:gsub("[^%w_]", ""):sub(1, 40)
                    configs[#configs + 1] = {
                        id = id,
                        name = tostring(fields[2] or ""):sub(1, 80),
                        nameEn = tostring(fields[3] or ""):sub(1, 80),
                        format = format,
                        builtin = tostring(fields[5] or "") == "1",
                        summary = tostring(fields[6] or ""):sub(1, 240),
                        summaryEn = tostring(fields[7] or ""):sub(1, 240),
                    }
                end
            end
            if pos == nil or #configs >= M._PROPOSAL_MAX_CONFIGS then break end
            start = pos + 1
        end
    end)
    if not ok then configs = {} end
    if M._emitProposalConfigs then M._emitProposalConfigs(configs) end
end

function M.requestProposalConfigs()
    if TriggerServerEvent then TriggerServerEvent("ke_proposal_configs_req", "") end
    return true
end

function M._emitRaceProposal(show, proposer, seconds, yes, no, format,
    configId, configName, configNameEn, summary, summaryEn)
    if not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaRaceProposal", {
                show = show and true or false,
                proposer = tostring(proposer or ""),
                seconds = tonumber(seconds) or 0,
                yes = tonumber(yes) or 0,
                no = tonumber(no) or 0,
                format = M._PROPOSAL_FORMATS[format or ""] and format or "",
                configId = tostring(configId or ""),
                configName = tostring(configName or ""),
                configNameEn = tostring(configNameEn or ""),
                summary = tostring(summary or ""),
                summaryEn = tostring(summaryEn or ""),
            })
        end
    end)
end

function M.onRaceProposal(raw)
    local text = tostring(raw or "")
    local show, proposer, seconds, yes, no, format = false, "", 0, 0, 0, ""
    local configId, configName, configNameEn, summary, summaryEn = "", "", "", "", ""
    local ok = pcall(function()
        local parts = M._splitProposalFields(text)
        if (parts[1] or "") == "show" and #parts >= 11 then
            local parsedFormat = tostring(parts[6] or ""):lower()
            if M._PROPOSAL_FORMATS[parsedFormat] then
                show = true
                proposer = tostring(parts[2] or "")
                seconds = tonumber(parts[3]) or 0
                yes = tonumber(parts[4]) or 0
                no = tonumber(parts[5]) or 0
                format = parsedFormat
                configId = tostring(parts[7] or "")
                configName = tostring(parts[8] or "")
                configNameEn = tostring(parts[9] or "")
                summary = tostring(parts[10] or "")
                summaryEn = tostring(parts[11] or "")
            end
        end
    end)
    if not ok then
        show, proposer, seconds, yes, no, format = false, "", 0, 0, 0, ""
        configId, configName, configNameEn, summary, summaryEn = "", "", "", "", ""
    end
    if M._emitRaceProposal then
        M._emitRaceProposal(show, proposer, seconds, yes, no, format,
            configId, configName, configNameEn, summary, summaryEn)
    end
end

function M.proposeRace(configId)
    local id
    if configId == nil or configId == "" then
        id = "random"
    elseif type(configId) == "string" then
        id = configId:gsub("^%s+", ""):gsub("%s+$", "")
        if id == "" then id = "random" end
    else
        return false
    end
    if #id > 80 then return false end
    if not id:match("^[%w_:%.%-]+$") then return false end
    if TriggerServerEvent then TriggerServerEvent("ke_propose_race", id) end
    return true
end

function M.voteRace(vote)
    local isYes = (vote == 1 or vote == "1" or vote == true)
    if TriggerServerEvent then
        TriggerServerEvent("ke_vote_race", isYes and "1" or "0")
    end
    return true
end

-- Global bridges for engineLua. modScript owns no-op stubs for early clicks.
function ke_proposal_configs_request()
    return M.requestProposalConfigs()
end
M.ke_proposal_configs_request = ke_proposal_configs_request

function ke_propose_race(configId)
    return M.proposeRace(configId)
end
M.ke_propose_race = ke_propose_race

function ke_vote_race(vote)
    return M.voteRace(vote)
end
M.ke_vote_race = ke_vote_race

-- ================= PLAYER-PROPOSED MAP VOTE =================
-- Protocol: client -> ke_map_options_req (empty), ke_map_vote_state_req
-- (empty), ke_propose_map|<path>, ke_vote_map|1 / ke_vote_map|0.
-- Inbound ke_map_options:
--   "current|<path>|<name>~<path>|<name>|<type>~..."
-- Inbound ke_map_proposal:
--   "show|<proposer>|<seconds>|<yes>|<no>|<online>|<target_path>|<target_name>"
--   or "hide".
M._MAP_VOTE_MAX_OPTIONS = 200

function M._mapVoteNum(value, limit)
    local n = tonumber(value) or 0
    if n ~= n or n == math.huge or n == -math.huge then n = 0 end
    n = math.floor(n)
    if n < 0 then n = 0 elseif n > limit then n = limit end
    return n
end

M._emitMapOptions = function(maps, currentPath, currentName)
    local out = {}
    if type(maps) == "table" then
        for i = 1, #maps do
            if #out >= M._MAP_VOTE_MAX_OPTIONS then break end
            local item = maps[i]
            if type(item) == "table" then
                local path = tostring(item.path or "")
                if path ~= "" then
                    out[#out + 1] = {
                        path = path:sub(1, 160),
                        name = tostring(item.name or ""):sub(1, 80),
                        type = tostring(item.type or ""):sub(1, 40),
                    }
                end
            end
        end
    end
    local payload = {
        current = tostring(currentPath or ""):sub(1, 160),
        currentName = tostring(currentName or ""):sub(1, 80),
        maps = out,
    }
    if not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMapOptions", payload)
        end
    end)
end

function M.onMapOptions(raw)
    local text = tostring(raw or "")
    local currentPath, currentName = "", ""
    local maps = {}
    local first = true
    local ok = pcall(function()
        if text == "" then return end
        for record in (text .. "~"):gmatch("([^~]*)~") do
            if first then
                first = false
                local fields = {}
                for token in (record .. "|"):gmatch("([^|]*)|") do
                    fields[#fields + 1] = token
                end
                if fields[1] == "current" then
                    currentPath = tostring(fields[2] or "")
                    currentName = tostring(fields[3] or "")
                end
            else
                if #maps >= M._MAP_VOTE_MAX_OPTIONS then break end
                if record ~= "" then
                    local fields = {}
                    for token in (record .. "|"):gmatch("([^|]*)|") do
                        fields[#fields + 1] = token
                    end
                    local path = tostring(fields[1] or "")
                    if path ~= "" then
                        local name = tostring(fields[2] or "")
                        maps[#maps + 1] = {
                            path = path,
                            name = name ~= "" and name or path,
                            type = tostring(fields[3] or ""),
                        }
                    end
                end
            end
        end
    end)
    if not ok then
        currentPath, currentName = "", ""
        maps = {}
    end
    if M._emitMapOptions then
        M._emitMapOptions(maps, currentPath, currentName)
    end
end

M._emitMapVote = function(show, proposer, seconds, yes, no, online, targetPath, targetName)
    if not M.modulesHud then return end
    local payload = {
        show = show and true or false,
        proposer = tostring(proposer or ""):sub(1, 80),
        seconds = M._mapVoteNum(seconds, 600),
        yes = M._mapVoteNum(yes, 10000),
        no = M._mapVoteNum(no, 10000),
        online = M._mapVoteNum(online, 10000),
        targetPath = tostring(targetPath or ""):sub(1, 160),
        targetName = tostring(targetName or ""):sub(1, 80),
    }
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaMapVote", payload)
        end
    end)
end

function M.onMapVote(raw)
    local text = tostring(raw or "")
    local show, proposer, seconds, yes, no, online, targetPath, targetName =
        false, "", 0, 0, 0, 0, "", ""
    local ok = pcall(function()
        local parts = {}
        for token in (text .. "|"):gmatch("([^|]*)|") do
            parts[#parts + 1] = token
        end
        if (parts[1] or "") == "show" and parts[2] ~= nil then
            local path = tostring(parts[7] or "")
            if path ~= "" then
                show = true
                proposer = tostring(parts[2] or "")
                seconds = tonumber(parts[3]) or 0
                yes = tonumber(parts[4]) or 0
                no = tonumber(parts[5]) or 0
                online = tonumber(parts[6]) or 0
                targetPath = path
                targetName = tostring(parts[8] or "")
            end
        end
    end)
    if not ok then
        show, proposer, seconds, yes, no, online, targetPath, targetName =
            false, "", 0, 0, 0, 0, "", ""
    end
    if M._emitMapVote then
        M._emitMapVote(show, proposer, seconds, yes, no, online, targetPath, targetName)
    end
end

function M.requestMapVote()
    if TriggerServerEvent then
        TriggerServerEvent("ke_map_options_req", "")
        TriggerServerEvent("ke_map_vote_state_req", "")
    end
    return true
end

function M.proposeMapVote(mapPath)
    if type(mapPath) ~= "string" then return false end
    local path = mapPath
    if #path == 0 or #path >= 120 then return false end
    if path:sub(1, 8) ~= "/levels/" then return false end
    if not path:match("^[%w_%.%-/]+$") then return false end
    if path:find("..", 1, true) then return false end
    if TriggerServerEvent then TriggerServerEvent("ke_propose_map", path) end
    return true
end

function M.voteMapVote(vote)
    local isYes = (vote == 1 or vote == "1" or vote == true)
    if TriggerServerEvent then
        TriggerServerEvent("ke_vote_map", isYes and "1" or "0")
    end
    return true
end

-- Global bridges for engineLua.
function ke_map_vote_request()
    return M.requestMapVote()
end
M.ke_map_vote_request = ke_map_vote_request

function ke_map_vote_propose(path)
    return M.proposeMapVote(path)
end
M.ke_map_vote_propose = ke_map_vote_propose

function ke_map_vote_vote(vote)
    return M.voteMapVote(vote)
end
M.ke_map_vote_vote = ke_map_vote_vote

-- External velocity changes (boost/nitro, ramp, jump, repair, swap, teleport)
-- must not be mistaken for a hard crash by the telemetry sampler.
M._resetCrashSampler = function(cooldown)
    M._rt.prevSampleVel = nil
    M._rt.prevSampleSpeed = 0
    M._rt.crashSampleTimer = 0
    local cd = tonumber(cooldown) or 1.5
    if cd > (M._rt.crashCooldown or 0) then M._rt.crashCooldown = cd end
end

-- Shared cleanup after a server-driven repair/recovery teleport. Without it
-- the route matcher keeps the pre-teleport segment and the crash sampler sees
-- the teleport as an instant speed drop.
M._resetAfterTeleport = function(protectSec)
    -- A teleport (recovery, repair, smoke) drops the car onto the route.
    -- Anchor the matcher to the current objective (the next checkpoint, or
    -- the finish after the last one) instead of a free scan: on a
    -- self-overlapping route a free scan can latch onto an earlier leg near
    -- the car and then refuse a real checkpoint by the 120 m progress window.
    local route = M._racePath and M._racePath.route or nil
    local atDist = nil
    if route and #route >= 2 and M._race and M._race.checkpointsEnabled then
        local cpIdx = tonumber(M._race.currentCpIdx) or 1
        local meta = M._cpMeta and M._cpMeta[cpIdx] or nil
        if meta and tonumber(meta.routeDist) then
            atDist = tonumber(meta.routeDist)
        elseif tonumber(M._racePath.len) then
            atDist = tonumber(M._racePath.len)
        end
    end
    if atDist ~= nil then
        M._racePath.lastAt = atDist
        local bestI, bestDiff = 2, math.huge
        for i = 2, #route do
            local diff = math.abs((tonumber(route[i].dist) or 0) - atDist)
            if diff < bestDiff then bestDiff, bestI = diff, i end
        end
        M._routeIdx = bestI
    else
        M._racePath.lastAt = 0
        M._routeIdx = 2
    end
    local vehNow = be and be.getPlayerVehicle and be:getPlayerVehicle(0) or nil
    local pNow = vehNow and vehNow.getPosition and vehNow:getPosition() or nil
    M._racePath.lastPos = pNow and vec3(pNow.x, pNow.y, pNow.z) or nil
    M._cpPrevPos = nil
    M._rt.pendingTeleport = nil
    M._rt.updateTimer = 0
    M._rt.lastVel = nil
    M._rt.hitCooldown = 0
    M._resetCrashSampler(5.0)
    M._rt.lastDistancePos = nil
    if M._clearOffRoute then M._clearOffRoute() end
    M._recoverUntil = os.clock() + (tonumber(protectSec) or 4)
    if M._ghostOwn then M._ghostOwn(M._ghostSeconds or 12) end
end

-- Forward route tangent at (or nearest to) a point. `hintDist` selects the
-- segment around that route distance, which resolves the ring start/finish
-- ambiguity (route[1] and route[#] share coordinates: the start faces the
-- outgoing first segment, not the incoming last one).
M._routeTangentAt = function(pos, hintDist, fallbackDir)
    local route = M._racePath and M._racePath.route or nil
    local function flatDir(dx, dy)
        local l = math.sqrt(dx * dx + dy * dy)
        if l > 0.01 then return vec3(dx / l, dy / l, 0) end
        return nil
    end
    if pos and route and #route >= 2 then
        local bestI, bestScore = nil, math.huge
        for i = 2, #route do
            local a, b = route[i - 1], route[i]
            if a and b and a.pos and b.pos then
                local abx, aby = b.pos.x - a.pos.x, b.pos.y - a.pos.y
                local l2 = abx * abx + aby * aby
                local t = 0
                if l2 > 1e-6 then
                    t = ((pos.x - a.pos.x) * abx + (pos.y - a.pos.y) * aby) / l2
                    if t < 0 then t = 0 elseif t > 1 then t = 1 end
                end
                local qx, qy = a.pos.x + abx * t, a.pos.y + aby * t
                local d = math.sqrt((pos.x - qx) ^ 2 + (pos.y - qy) ^ 2)
                if hintDist then
                    local segA, segB = a.dist or 0, b.dist or 0
                    if hintDist < segA - 0.5 then
                        d = d + 200 + (segA - hintDist)
                    elseif hintDist > segB + 0.5 then
                        d = d + 200 + (hintDist - segB)
                    end
                end
                if d < bestScore then bestScore, bestI = d, i end
            end
        end
        if bestI then
            local a, b = route[bestI - 1], route[bestI]
            local dir = flatDir(b.pos.x - a.pos.x, b.pos.y - a.pos.y)
            if not dir and route[bestI + 1] then
                dir = flatDir(route[bestI + 1].pos.x - b.pos.x, route[bestI + 1].pos.y - b.pos.y)
            end
            if not dir and bestI > 2 then
                dir = flatDir(b.pos.x - route[bestI - 2].pos.x, b.pos.y - route[bestI - 2].pos.y)
            end
            if dir then return dir end
        end
    end
    if fallbackDir then
        local dir = flatDir(fallbackDir.x, fallbackDir.y)
        if dir then return dir end
    end
    local veh = be and be:getPlayerVehicle(0)
    if veh and veh.getDirectionVector then
        local ok, vd = pcall(function() return veh:getDirectionVector() end)
        if ok and vd then
            local dir = flatDir(vd.x or 0, vd.y or 0)
            if dir then return dir end
        end
    end
    return vec3(0, 1, 0)
end

function M.ke_repair_checkpoint()
    -- onVehicleEdited + onVehicleReset can both report the same repair. Ignore
    -- a duplicate within ~2 s so one repair never burns both start chances.
    local now = os.clock()
    if M._repairDebounceAt and (now - M._repairDebounceAt) < 2.0 then
        return
    end
    M._repairDebounceAt = now
    -- Never burn a start chance while the player has no vehicle to put back.
    local veh = be and be:getPlayerVehicle(0)
    if not veh then return end
    if not M._race.checkpointsEnabled or M._race.currentCpIdx <= 1 or not M._race.checkpoints[M._race.currentCpIdx - 1] then
        -- Nobody has passed a checkpoint yet, so this is the start line, not a
        -- DNF. Give the driver two chances to be put back on the grid.
        M._repairStartChances = M._repairStartChances or 0
        if M._repairStartChances < 2 then
            M._repairStartChances = M._repairStartChances + 1
            local startPos = M._racePath.startPos
                or (M._racePath.route and M._racePath.route[1] and M._racePath.route[1].pos)
                or getOriginPos()
            local aim = M._race.checkpoints[1] or M._race.finishPos
            -- Course along the route's outgoing tangent at the start line, not
            -- a chord from the start to the first checkpoint/finish.
            local dir = M._routeTangentAt(startPos, 0, aim and (aim - startPos) or nil)
            dir.z = 0
            if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
            if startPos then
                local rot = quatFromDir(dir, vec3(0, 0, 1))
                local called = false
                if spawn and spawn.safeTeleport then
                    called = pcall(spawn.safeTeleport, veh, startPos, rot, nil, nil, nil, nil, false)
                end
                if not called then
                    pcall(function()
                        veh:setPositionRotation(startPos.x, startPos.y, startPos.z + 0.8, rot.x, rot.y, rot.z, rot.w)
                    end)
                end
                M._resetAfterTeleport(5)
            end
            M._audio.playEventSound("penalty")
            M._showToast(L("ШТРАФ ЗА РЕМОНТ", "REPAIR PENALTY"), L("Возврат на старт (" .. M._repairStartChances .. "/2).", "Back to the start (" .. M._repairStartChances .. "/2)."), "warning", 4)
            return
        end
        M._audio.playEventSound("penalty")
        M._showToast(L("ШТРАФ ЗА РЕМОНТ", "REPAIR PENALTY"), L("Шансы на старт закончились — дисквалификация.", "No start chances left — disqualified."), "warning", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_repair_no_checkpoint", "") end
        return
    end
    local cp = M._race.checkpoints[M._race.currentCpIdx - 1]
    local nextCp = M._race.checkpoints[M._race.currentCpIdx] or M._race.finishPos
    -- The checkpoint stores the route tangent in its metadata; convert the
    -- fallback direction only when the metadata/route is unavailable.
    local meta = M._cpMeta and M._cpMeta[M._race.currentCpIdx - 1]
    local dir = nil
    if meta and meta.dir then
        dir = vec3(meta.dir.x, meta.dir.y, 0)
        if dir:length() < 0.01 then dir = nil else dir = dir:normalized() end
    end
    if not dir then
        dir = M._routeTangentAt(cp, meta and meta.routeDist or nil,
            nextCp and (nextCp - cp) or nil)
    end
    dir.z = 0
    if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
    if veh then
        local rot = quatFromDir(dir, vec3(0, 0, 1))
        local called = false
        if spawn and spawn.safeTeleport then
            called = pcall(spawn.safeTeleport, veh, cp, rot, nil, nil, nil, nil, false)
        end
        if not called then
            pcall(function()
                veh:setPositionRotation(cp.x, cp.y, cp.z + 0.8, rot.x, rot.y, rot.z, rot.w)
            end)
        end
        M._resetAfterTeleport(5)
    end
    M._audio.playEventSound("penalty")
    M._showToast(L("ШТРАФ ЗА РЕМОНТ", "REPAIR PENALTY"), L("Возврат на последний чекпоинт.", "Back to the last checkpoint."), "warning", 4)
end

-- ================= STUCK RECOVERY =================
-- Server-mediated, free recovery to the nearest point on the already-driven
-- part of the route or the last passed checkpoint. Never moves ahead of the
-- current route segment, so it cannot be used to cut the course. Damage,
-- penalties and reset counters are left untouched.

-- A recovery point is safe when the route is locally straight (direction
-- change over +-12 m <= 15 degrees) and it is not within 10 m of a junction.
M._recoverPointSafe = function(route, dist, junctionGrid, gridCell)
    if not route or not dist or dist < 0 then return false, nil end
    local total = route[#route].dist or 0
    if dist > total then return false, nil end
    local p = pointAtDistance(route, dist)
    if not p then return false, nil end
    -- Local direction change over +-12 m without the boundary clamp artefact
    -- (a curved route must not look "straight" just because it starts there).
    local s = 12
    local a, b, c
    if dist < s then
        a = pointAtDistance(route, dist)
        b = pointAtDistance(route, math.min(total, dist + s))
        c = pointAtDistance(route, math.min(total, dist + 2 * s))
    elseif dist > total - s then
        a = pointAtDistance(route, math.max(0, dist - 2 * s))
        b = pointAtDistance(route, math.max(0, dist - s))
        c = pointAtDistance(route, dist)
    else
        a = pointAtDistance(route, dist - s)
        b = pointAtDistance(route, dist)
        c = pointAtDistance(route, dist + s)
    end
    if a and b and c then
        local ux, uy = b.x - a.x, b.y - a.y
        local vx, vy = c.x - b.x, c.y - b.y
        local ul = math.sqrt(ux * ux + uy * uy)
        local vl = math.sqrt(vx * vx + vy * vy)
        if ul > 0.01 and vl > 0.01 then
            local dot = math.max(-1, math.min(1, (ux * vx + uy * vy) / (ul * vl)))
            if math.deg(math.acos(dot)) > 15 then return false, nil end
        end
    end
    if junctionGrid and next(junctionGrid) and isNearJunction(p, junctionGrid, gridCell or 32, 10) then
        return false, nil
    end
    return true, p
end

-- Find the closest safe straight point on the driven part of the route
-- (segments 2..cur, never ahead of cur). If the closest projection is inside
-- a turn/junction, roll back along the route in 5 m steps (up to 120 m) to
-- the first safe straight point before it.
M._findSafeRecoverPoint = function(route, cur, pos)
    if not route or #route < 2 or not pos then return nil end
    cur = math.max(2, math.min(#route, tonumber(cur) or 2))
    local grid, cs = buildJunctionGrid(32)
    local nearestD, nearestOff = nil, math.huge
    local best = nil
    for i = 2, cur do
        local a, b = route[i - 1], route[i]
        local pa, pb = a and a.pos, b and b.pos
        if pa and pb then
            local ab = pb - pa
            local ap = pos - pa
            local len2 = ab:dot(ab)
            local t = 0
            if len2 > 1e-6 then
                t = math.max(0, math.min(1, ap:dot(ab) / len2))
            end
            local d = (a.dist or 0) + ((b.dist or 0) - (a.dist or 0)) * t
            local closest = pa + ab * t
            local off = pos:distance(closest)
            if off < nearestOff then
                nearestOff, nearestD = off, d
            end
            local safe, sp = M._recoverPointSafe(route, d, grid, cs)
            if safe and sp then
                local safeOff = pos:distance(sp)
                if not best or safeOff < best.off then
                    best = { d = d, off = safeOff }
                end
            end
        end
    end
    if nearestD then
        local safeAtNearest = M._recoverPointSafe(route, nearestD, grid, cs)
        if not safeAtNearest then
            for k = 1, 24 do
                local d = nearestD - k * 5
                if d < 0 then break end
                local safe, sp = M._recoverPointSafe(route, d, grid, cs)
                if safe and sp then
                    local off = pos:distance(sp)
                    if not best or off < best.off then
                        best = { d = d, off = off }
                    end
                    break
                end
            end
        end
    end
    if not best then return nil end
    local p = pointAtDistance(route, best.d)
    if not p then return nil end
    local dir = M._routeTangentAt(p, best.d)
    return { pos = p, dir = dir, routeDist = best.d, offset = best.off }
end

M._performRecover = function()
    local veh = be and be:getPlayerVehicle(0)
    if not veh then return false end
    local pos = veh:getPosition()
    if not pos then return false end

    local route = M._racePath and M._racePath.route or nil
    local cps = M._race.checkpoints
    local anchor = nil
    local anchorCpIdx, anchorIsStart = nil, false
    if M._race.checkpointsEnabled and M._race.currentCpIdx > 1 and cps and cps[M._race.currentCpIdx - 1] then
        anchor = cps[M._race.currentCpIdx - 1]
        anchorCpIdx = M._race.currentCpIdx - 1
    elseif M._racePath and M._racePath.startPos then
        anchor = M._racePath.startPos
        anchorIsStart = true
    elseif route and route[1] and route[1].pos then
        anchor = route[1].pos
        anchorIsStart = true
    else
        anchor = getOriginPos()
    end

    local aim = nil
    if M._race.checkpointsEnabled and cps and cps[M._race.currentCpIdx] then
        aim = cps[M._race.currentCpIdx]
    elseif M._race.finishPos then
        aim = M._race.finishPos
    end

    local routeTarget = nil
    if route and #route >= 2 then
        local cur = math.max(2, math.min(#route, M._routeIdx or 2))
        routeTarget = M._findSafeRecoverPoint(route, cur, pos)
    end

    local targetPos, targetDir = nil, nil
    if routeTarget then
        -- Prefer a safe straight point on the already-driven route over the
        -- last checkpoint/start.
        targetPos = routeTarget.pos
        targetDir = routeTarget.dir
    elseif anchor then
        targetPos = anchor
        local fallback = aim and (aim - anchor) or nil
        local dir = nil
        if anchorCpIdx and M._cpMeta and M._cpMeta[anchorCpIdx] and M._cpMeta[anchorCpIdx].dir then
            dir = vec3(M._cpMeta[anchorCpIdx].dir.x, M._cpMeta[anchorCpIdx].dir.y, 0)
            if dir:length() < 0.01 then dir = nil else dir = dir:normalized() end
        end
        if not dir then
            local hint = nil
            if anchorCpIdx and M._cpMeta and M._cpMeta[anchorCpIdx] then
                hint = M._cpMeta[anchorCpIdx].routeDist
            elseif anchorIsStart then
                hint = 0
            end
            dir = M._routeTangentAt(anchor, hint, fallback)
        end
        if not dir or dir:length() < 0.01 then
            dir = vec3(0, 1, 0)
        else
            dir = vec3(dir.x, dir.y, 0)
            if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
        end
        targetDir = dir
    end
    if not targetPos then
        M._showToast(L("ВОССТАНОВЛЕНИЕ", "RECOVERY"), L("Восстановление сейчас недоступно.", "Recovery is not available right now."), "info", 3)
        return false
    end
    if not targetDir then targetDir = vec3(0, 1, 0) end

    local rot = quatFromDir(targetDir, vec3(0, 0, 1))
    local called = false
    if spawn and spawn.safeTeleport then
        called = pcall(spawn.safeTeleport, veh, targetPos, rot, nil, nil, nil, nil, false)
    end
    if not called then
        pcall(function()
            veh:setPositionRotation(targetPos.x, targetPos.y, targetPos.z + 0.8,
                rot.x, rot.y, rot.z, rot.w or 1)
        end)
    end
    -- Stop any residual motion without resetting the vehicle: recovery must
    -- not repair damage or change the tuning.
    pcall(function()
        if veh.queueLuaCommand then
            veh:queueLuaCommand("if v and v.setVelocity then v:setVelocity(vec3(0,0,0)) end")
        end
    end)
    pcall(function()
        if veh.applyClusterVelocityScaleAdd then
            local refNode = (veh.getRefNodeId and veh:getRefNodeId()) or 0
            veh:applyClusterVelocityScaleAdd(refNode, 0, 0, 0, 0)
        end
    end)
    M._resetAfterTeleport(3)
    M._audio.playEventSound("prepare")
    M._showToast(L("ВОССТАНОВЛЕНИЕ", "RECOVERED"), L("Машина возвращена на маршрут.", "Car returned to the route."), "info", 3)
    return true
end

M.recoverVehicle = function()
    local veh = be and be:getPlayerVehicle(0)
    if not (M._race.raceActive and M._race.raceGoTime > 0 and not M._race.localFinished and not M._localDisq) or not veh then
        M._showToast(L("ВОССТАНОВЛЕНИЕ", "RECOVERY"), L("Восстановление доступно только во время заезда.", "Recovery is available only during a race."), "info", 3)
        return false
    end
    local now = os.clock()
    if now < (M._recoverReadyAt or 0) then
        local left = math.ceil((M._recoverReadyAt or 0) - now)
        M._showToast(L("ВОССТАНОВЛЕНИЕ", "RECOVERY"), L("Восстановление доступно через " .. tostring(left) .. " с.", "Recovery is available in " .. tostring(left) .. " s."), "info", 2)
        return false
    end
    if M._recoverReqAt and (now - M._recoverReqAt) < 0.5 then return false end
    if not TriggerServerEvent then return false end
    M._recoverReqAt = now
    TriggerServerEvent("ke_recover_req", "")
    return true
end

function ke_recover_car()
    return M.recoverVehicle()
end
M.ke_recover_car = ke_recover_car

M.ke_recover_ok = function()
    if not (M._race.raceActive and M._race.raceGoTime > 0 and not M._race.localFinished and not M._localDisq) then return end
    if M._performRecover and M._performRecover() then
        M._recoverReadyAt = os.clock() + 5
    end
end

M.ke_recover_denied = function(raw)
    local reason = tostring(raw or ""):lower():match("^%s*([%w_]*)") or ""
    local msg
    if reason == "cooldown" then
        msg = L("Восстановление будет доступно чуть позже.", "Recovery is on cooldown.")
    else
        msg = L("Восстановление сейчас недоступно.", "Recovery is not available right now.")
    end
    M._showToast(L("ВОССТАНОВЛЕНИЕ", "RECOVERY"), msg, "info", 3)
end

-- ================= TIME SYNC =================
-- The server is authoritative. Clients request and apply snapshots only.
M._timeState = M._timeState or {
    synced = false,
    retryAt = 0,
    retries = 0,
}

M._parseTimeOfDay = function(raw)
    local hh, mm = tostring(raw or ""):match("^%s*(%d%d?)%s*[:%.,]%s*(%d%d?)%s*$")
    local h, m = tonumber(hh), tonumber(mm)
    if not h or not m or h > 23 or m > 59 then return nil end
    return h, m
end

function M.ke_time_sync(raw)
    local ok, applied = pcall(function()
        local hhmm, length, frozen = tostring(raw or ""):match("^(%d%d:%d%d)|(%d+)|([01])$")
        local h, m = M._parseTimeOfDay(hhmm)
        length = tonumber(length)
        if not h or not length or (length ~= 900 and length ~= 1800 and length ~= 7200 and length ~= 86400) then return false end
        hhmm = string.format("%02d:%02d", h, m)
        local normalized = ((h * 60 + m) / 1440 + 0.5) % 1
        local geoApplied = false
        if ge_utils and type(ge_utils.setTimeOfDay) == "function" then
            local callOk, result = pcall(ge_utils.setTimeOfDay, hhmm)
            geoApplied = callOk and result ~= false
        end
        local envApplied = false
        if core_environment and type(core_environment.setTimeOfDay) == "function" then
            local callOk, result = pcall(core_environment.setTimeOfDay, {
                time = normalized, play = frozen ~= "1", dayLength = length
            })
            envApplied = callOk and result ~= false
        end
        if not (core_environment and type(core_environment.setTimeOfDay) == "function") then
            pcall(function()
                if TimeOfDay then
                    TimeOfDay.time = normalized
                    TimeOfDay.play = frozen ~= "1"
                    geoApplied = true
                end
            end)
        end
        local wasApplied = geoApplied
        if core_environment and type(core_environment.setTimeOfDay) == "function" then
            wasApplied = envApplied
        end
        if not wasApplied then
            M._timeState.synced = false
            return false
        end
        M._timeState.synced, M._timeState.retryAt, M._timeState.retries = true, 0, 0
        return true
    end)
    if not ok then logClientError("ke_time_sync", applied) end
    return ok and applied == true
end

M._requestTimeSync = function()
    if not TriggerServerEvent then return false end
    local sent = pcall(TriggerServerEvent, "ke_time_request", "")
    if sent then M._timeState.retryAt = os.clock() + 3 end
    return sent
end

M._timeSyncTick = function(force)
    if not M.modulesTime then return end
    local st = M._timeState
    if st.synced and not force then return end
    local now = os.clock()
    if not force and now < (st.retryAt or 0) then return end
    st.retries = (st.retries or 0) + 1
    M._requestTimeSync()
    st.retryAt = now + 3
end

function M.onClientStartMission()
    local ok, err = pcall(function()
        M._barrierPtsCache = nil
        M._blockedGraphCache = nil
        M._zCache = nil
        M._recoverReadyAt = nil
        M._recoverReqAt = nil
        M._recoverUntil = nil
        if M._requestFairnessConfig then M._requestFairnessConfig() end
        queueLeaderboardHud(true)
        local st = M._timeState
        if not st then return end
        st.synced, st.retries, st.retryAt = false, 0, 0
        M._timeSyncTick(true)
    end)
    if not ok then logClientError("onClientStartMission", err) end
end

-- Leaving the level during ke_prepare or the countdown used to keep the start
-- freeze (reapplied every 0.5 s), race telemetry, markers and music
-- alive into the next mission. Tear everything down here.
function M.onClientEndMission()
    local ok, err = pcall(function()
        M._barrierPtsCache = nil
        M._blockedGraphCache = nil
        M._zCache = nil
        if M._resetMission then M._resetMission() end
        if M._hideTrackVote then M._hideTrackVote() end
        if M._hideCarPick then M._hideCarPick() end
        if M._hideCarVote then M._hideCarVote() end
        -- clearMarkers drops the race flags, path, teleport, powerups, boost
        -- state and the mystery wheel, so most of the teardown is already there.
        M._clearMarkers()
        M._race.preStartFreeze = false
        M._race.finishFreeze = false
        M._finishFreezeUntil = nil
        M._rt.tempFreezeTimer = 0
        M._rt.freezeReapplyTimer = 0
        M._setVehicleFreeze(false)
        M._race.localFinished = false
        M._arrivedSent = nil
        hideRaceIntro()
        M._pushRaceCountdown(nil, false)
        M._pushRaceResult(false)
        if M._hideReadyCheck then M._hideReadyCheck() end
        if M._emitFairnessReset then M._emitFairnessReset(0, 0, "") end
        if M._clearFairnessViolationHud then M._clearFairnessViolationHud() end
        if M._clearOffRoute then M._clearOffRoute() end
        M._recoverReadyAt = nil
        M._recoverReqAt = nil
        M._recoverUntil = nil
        if M._emitRaceProposal then M._emitRaceProposal(false) end
        if M._emitMapVote then M._emitMapVote(false) end
        if M.hideAbilities then M.hideAbilities() end
        M._audio.stopRaceMusic()
        if M._stopMysterySound then M._stopMysterySound() end
        -- Next mission asks the server for its own time of day.
        local st = M._timeState
        if st then st.synced, st.retries, st.retryAt = false, 0, 0 end
    end)
    if not ok then logClientError("onClientEndMission", err) end
end

-- ================= RACE FORMAT HUD =================
-- ke_race_format payload is one of sprint|heat_final|drag|rally|ring|derby.
-- Unknown payloads clear the label instead of showing garbage.
M.RACE_FORMAT_LABELS = {
    sprint = "СПРИНТ",
    heatfinal = "ХИТ+ФИНАЛ",
    drag = "ДРАГ",
    rally = "РАЛЛИ",
    ring = "КОЛЬЦО",
    derby = "ДЕРБИ",
}
M.RACE_FORMAT_LABELS_EN = {
    sprint = "SPRINT",
    heatfinal = "HEAT+FINAL",
    drag = "DRAG",
    rally = "RALLY",
    ring = "RING",
    derby = "DERBY",
}
M._raceFormatKey = ""
M._rallySurface = nil
-- Track name shown in the HUD intro, header and results; ke_race_track
-- overwrites it per race (empty in duels/roll).
M._raceTrackLabel = ""

M._emitRaceTrack = function()
    if not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaRaceTrack", { name = M._raceTrackLabel or "" })
        end
    end)
end

M._setRaceTrackLabel = function(raw)
    local label = tostring(raw or "")
    label = label:gsub("[|%c]+", " "):gsub("%s+", " "):gsub("^%s+", ""):gsub("%s+$", "")
    if #label > 80 then label = label:sub(1, 80) end
    M._raceTrackLabel = label
    M._emitRaceTrack()
end

function M.ke_race_track(raw)
    M._setRaceTrackLabel(raw)
end

-- Optional server-derived car stats for the HUD intro: model|config|hp.
-- Covers mods whose info_*.json has no Power: the panel computes hp from
-- .pc/jbeam and the server reads it from active_pool.txt before ke_prepare.
function M.ke_car_stats(raw)
    if type(raw) ~= "string" then return end
    local model, cfg, hpRaw = raw:match("^([^|]*)|([^|]*)|([^|]*)$")
    if not model or model == "" or #model > 64 or #cfg > 120 then return end
    if model:find("[%c|~;\"'\\]") or cfg:find("[%c|]") then return end
    local hp = tonumber(hpRaw)
    if not hp or hp ~= hp or hp <= 0 or hp > 20000 then return end
    if not M._carStats then M._carStats = {} end
    local n = 0
    for _ in pairs(M._carStats) do n = n + 1 end
    if n > 256 then M._carStats = {} end
    M._carStats[model .. "|" .. cfg] = hp
    if cfg == "" or cfg == "__random__" then
        M._carStats[model .. "|*"] = hp
    end
end

M._emitRaceFormat = function(raw)
    local text = tostring(raw or ""):lower():match("^([^|%s]*)") or ""
    -- heat_final -> heatfinal, sprint -> sprint
    local key = text:gsub("[^%w]", "")
    local label = M.RACE_FORMAT_LABELS[key]
    local labelEn = M.RACE_FORMAT_LABELS_EN[key]
    if key == "duel" then
        -- Internal key for the duel prepare/route branches; the HUD has no
        -- duel chip and hides it (unknown format in FORMAT_LABELS).
        M._raceFormatKey = "duel"
        M._rallySurface = nil
        if M.modulesHud then
            pcall(function()
                if guihooks and guihooks.trigger then
                    guihooks.trigger("KunetskaRaceFormat", { format = "duel", label = "", label_en = "" })
                end
            end)
        end
        return
    end
    if not label then key = "" end
    M._raceFormatKey = key
    if key ~= "rally" then M._rallySurface = nil end
    if M.modulesHud then
        pcall(function()
            if guihooks and guihooks.trigger then
                guihooks.trigger("KunetskaRaceFormat", { format = key, label = label or "", label_en = labelEn or "" })
            end
        end)
    end
end

function M.ke_race_format(raw)
    M._emitRaceFormat(raw)
end

-- Server broadcast of a completed lap: pid|laps_done|laps_total|lap_time|best_lap.
-- The local player already shows its own lap toast; other laps update the HUD.
function M.ke_lap(raw)
    local pid, done, total, lapTime, bestLap = tostring(raw or ""):match(
        "^(%d+)|(%d+)|(%d+)|([%d%.]+)|([%d%.]+)$")
    if not pid then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaRingLap", {
                pid = tonumber(pid) or 0,
                laps_done = tonumber(done) or 0,
                laps_total = tonumber(total) or 0,
                lap_time = tonumber(lapTime) or 0,
                best_lap = tonumber(bestLap) or 0,
            })
        end
    end)
end

-- Rally surface from the server: gravel or asphalt. It picks the matching
-- rally car configs and biases the route planner and start picker.
function M.ke_rally_surface(raw)
    local surface = tostring(raw or ""):lower()
    if surface == "asphalt" or surface == "gravel" then
        M._rallySurface = surface
    else
        M._rallySurface = nil
    end
end

-- Late-mounting HUD asks for the current label instead of waiting for the next
-- race start. modScript keeps a no-op stub for the early call.
function ke_raceFormatHudReady()
    M._emitRaceFormat(M._raceFormatKey)
end
M.ke_raceFormatHudReady = ke_raceFormatHudReady

-- ================= FAIRNESS RESET LIMIT HUD =================
-- ke_fairness_reset payload is resets|limit|action, action = warn or dq.
-- limit 0 means the rule is off: the HUD hides the counter and the notice.
M._fairnessResetHud = { resets = 0, limit = 0, action = "" }

M._emitFairnessReset = function(resets, limit, action)
    local data = {
        resets = resets or 0,
        limit = limit or 0,
        action = action or "",
    }
    M._fairnessResetHud = data
    if not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaFairnessReset", data)
        end
    end)
end

function M.ke_fairness_reset(raw)
    local resets, limit, action = tostring(raw or ""):match(
        "^%s*(%d+)%s*|%s*(%d+)%s*|%s*([%a_]+)%s*$")
    if not resets or not limit then return end
    M._emitFairnessReset(tonumber(resets) or 0, tonumber(limit) or 0,
        tostring(action or ""):lower())
end

-- Late-mounting HUD asks for the last counter/notice instead of waiting for
-- the next accepted reset. modScript keeps a no-op stub for the early call.
function ke_fairnessResetHudReady()
    local state = M._fairnessResetHud
    M._emitFairnessReset(state.resets, state.limit, state.action)
end
M.ke_fairnessResetHudReady = ke_fairnessResetHudReady

-- ================= FAIRNESS CUT / DRAG SETTINGS =================
-- ke_fairness_config payload is cut_mode|cut_penalty_sec|cut_limit|drag_mode|drag_penalty_sec|drag_limit.
-- Defaults match the server when the event has not arrived yet.
M._fairnessCfg = {
    cut_mode = "penalty",
    cut_penalty_sec = 10,
    cut_limit = 3,
    drag_mode = "penalty",
    drag_penalty_sec = 20,
    drag_limit = 3,
}

M._fairnessCfgReceived = false
M._fairnessReqAt = 0

M._requestFairnessConfig = function()
    M._fairnessReqAt = os.clock()
    if TriggerServerEvent then TriggerServerEvent("ke_fairness_req", "") end
end

M._fairnessRequestTick = function(dt)
    if M._fairnessCfgReceived then return end
    if os.clock() - (M._fairnessReqAt or 0) >= 3 then
        M._requestFairnessConfig()
    end
end

M.ke_fairness_config = function(raw)
    local cfg = {
        cut_mode = "penalty",
        cut_penalty_sec = 10,
        cut_limit = 3,
        drag_mode = "penalty",
        drag_penalty_sec = 20,
        drag_limit = 3,
    }
    if type(raw) == "string" and raw ~= "" then
        local parts = {}
        for token in (raw .. "|"):gmatch("([^|]*)|") do
            parts[#parts + 1] = token:gsub("^%s+", ""):gsub("%s+$", "")
        end
        local cm = tostring(parts[1] or ""):lower()
        if cm == "off" or cm == "penalty" or cm == "disq" then cfg.cut_mode = cm end
        local n = tonumber(parts[2])
        if n then cfg.cut_penalty_sec = math.max(5, math.min(60, math.floor(n))) end
        n = tonumber(parts[3])
        if n then cfg.cut_limit = math.max(0, math.min(10, math.floor(n))) end
        local dm = tostring(parts[4] or ""):lower()
        if dm == "off" or dm == "penalty" or dm == "disq" then cfg.drag_mode = dm end
        n = tonumber(parts[5])
        if n then cfg.drag_penalty_sec = math.max(5, math.min(120, math.floor(n))) end
        n = tonumber(parts[6])
        if n then cfg.drag_limit = math.max(0, math.min(10, math.floor(n))) end
    end
    M._fairnessCfg = cfg
    M._fairnessCfgReceived = true
end

-- ================= FAIRNESS VIOLATION HUD =================
-- ke_fairness_violation payload is kind|count|limit|penalty_sec|mode.
M._fairnessViolationHud = { kind = "", count = 0, limit = 0, penalty_sec = 0, mode = "" }

M._emitFairnessViolation = function(kind, count, limit, penaltySec, mode)
    local data = {
        kind = tostring(kind or ""),
        count = tonumber(count) or 0,
        limit = tonumber(limit) or 0,
        penalty_sec = tonumber(penaltySec) or 0,
        mode = tostring(mode or ""),
    }
    M._fairnessViolationHud = data
    if not M.modulesHud then return end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaFairnessViolation", data)
        end
    end)
end

M._clearFairnessViolationHud = function()
    M._emitFairnessViolation("", 0, 0, 0, "")
end

M.ke_fairness_violation = function(raw)
    if type(raw) ~= "string" then return end
    local parts = {}
    for token in (raw .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token:gsub("^%s+", ""):gsub("%s+$", "")
    end
    local kind = tostring(parts[1] or ""):lower()
    if kind ~= "cut" and kind ~= "drag" then return end
    local count = math.max(0, math.floor(tonumber(parts[2]) or 0))
    local limit = math.max(0, math.min(10, math.floor(tonumber(parts[3]) or 0)))
    local penalty = math.max(0, math.floor(tonumber(parts[4]) or 0))
    local mode = tostring(parts[5] or "penalty"):lower()
    if mode ~= "disq" then mode = "penalty" end
    M._emitFairnessViolation(kind, count, limit, penalty, mode)
end

function ke_fairnessViolationHudReady()
    local state = M._fairnessViolationHud
    M._emitFairnessViolation(state.kind, state.count, state.limit, state.penalty_sec, state.mode)
end
M.ke_fairnessViolationHudReady = ke_fairnessViolationHudReady

-- Off-route limits: leave the route by >35 m, warn after 3 s, report after
-- 100 m of forward progress while off route, reset on return within 25 m.
M._offRouteLimits = { enter = 35, exit = 25, advance = 100, warnSec = 3 }

M._clearOffRoute = function()
    M._offRouteSince = nil
    M._offRouteStartDist = nil
    M._offRouteWarned = nil
    M._offRouteReported = nil
    M._offRoutePrevD = nil
end

-- ================= READY-CHECK HUD =================
-- ke_ready_check payload is race_id|deadline_epoch|ready_count|total|required.
-- The server owns the actual result: the client only mirrors the countdown and
-- the counters, and sends the local vote back through ke_ready. Ready is a
-- separate phase before ke_prepare, so it never touches intro/result state.
M._readyCheck = {
    show = false,
    race_id = "",
    deadline = 0,
    ready = 0,
    total = 0,
    required = 0,
}

-- seconds is recomputed on every emit, so a late-mounting HUD gets the time
-- left instead of the original timeout. Deadline 0/past or a cancel payload
-- (race_id -1, total 0, required 0) is emitted as show=false.
M._emitReadyCheck = function(state)
    local data = state or M._readyCheck
    local seconds = math.max(0, math.floor((tonumber(data.deadline) or 0) - os.time()))
    local show = (data.show and true or false) and seconds > 0
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaReadyCheck", {
                show = show,
                race_id = tostring(data.race_id or ""),
                seconds = seconds,
                ready = tonumber(data.ready) or 0,
                total = tonumber(data.total) or 0,
                required = tonumber(data.required) or 0,
            })
        end
    end)
end

M._hideReadyCheck = function()
    local state = M._readyCheck
    state.show = false
    state.deadline = 0
    M._emitReadyCheck(state)
end

function M.ke_ready_check(raw)
    local parts = {}
    for token in (tostring(raw or "") .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    -- race_id is "<epoch>-<counter>" (see newRaceId on the server), so the id is
    -- not a plain number: matching only digits used to hide every ready check.
    local raceId = tostring(parts[1] or ""):match("^%s*([%w%.%-_]+)%s*$")
    if not raceId then
        M._hideReadyCheck()
        return
    end
    local state = M._readyCheck
    state.race_id = raceId
    state.deadline = tonumber(parts[2]) or 0
    state.ready = tonumber(parts[3]) or 0
    state.total = tonumber(parts[4]) or 0
    state.required = tonumber(parts[5]) or 0
    state.show = raceId ~= "-1" and state.deadline > 0
        and state.total > 0 and state.required > 0
    -- Ready-check runs before ke_prepare, so on the very first race the HUD
    -- app may not be in the player's layout yet. Queue the auto-add now; a
    -- late-mounting HUD asks for the stored state via ke_readyCheckHudReady.
    if state.show then queueLeaderboardHud(true) end
    M._emitReadyCheck(state)
end

-- HUD vote. engineLua can only run a plain call, so the bridge takes the
-- already-joined payload "race_id|1" / "race_id|0" and forwards it to the
-- server in the same shape. -1 and malformed ids are stale clicks: drop them.
function ke_ready_vote(raw)
    local payload = tostring(raw or "")
    local raceId = payload:match("^([%w%.%-_]+)|")
    local vote = payload:match("|([01])$")
    if not raceId or not vote or raceId == "-1" then return false end
    if not TriggerServerEvent then return false end
    TriggerServerEvent("ke_ready", raceId .. "|" .. vote)
    return true
end
M.ke_ready_vote = ke_ready_vote

-- Late-mounting HUD asks for the last ready-check state instead of waiting for
-- the next counter packet. modScript keeps a no-op stub for the early call.
function ke_readyCheckHudReady()
    M._emitReadyCheck(M._readyCheck)
end
M.ke_readyCheckHudReady = ke_readyCheckHudReady

-- ================= TRACK RATING VOTE =================
-- ke_track_vote payload is show|<race_id>|<seconds> or hide. The server owns
-- the vote window and sends hide when it closes; the client mirrors the active
-- state in the HUD and sends the local vote back through ke_vote_track.
M._trackVote = {
    show = false,
    race_id = "",
    seconds = 0,
    deadline = 0,
    vote = nil,
    sent = false,
    nextCheck = 0,
}

M._emitTrackVote = function(state)
    if not M.modulesHud then return end
    local data = state or M._trackVote
    local remaining = math.max(0, math.floor(tonumber(data.seconds) or 0))
    if data.show and (tonumber(data.deadline) or 0) > 0 then
        remaining = math.max(0, math.floor(data.deadline - os.time()))
    end
    local payload = {
        show = (data.show and true or false) and remaining > 0,
        race_id = tostring(data.race_id or ""),
        seconds = remaining,
    }
    if data.vote == 1 or data.vote == -1 or data.vote == 0 then
        payload.vote = data.vote
    end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaTrackVote", payload)
        end
    end)
end

M._hideTrackVote = function()
    local st = M._trackVote
    st.show = false
    st.race_id = ""
    st.seconds = 0
    st.deadline = 0
    st.vote = nil
    st.sent = false
    st.nextCheck = 0
    M._emitTrackVote(st)
end

function M.ke_track_vote(raw)
    local text = tostring(raw or "")
    local parts = {}
    for token in (text .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    local kind = tostring(parts[1] or ""):lower():match("^%s*(.-)%s*$") or ""
    if kind ~= "show" then
        M._hideTrackVote()
        return
    end
    local raceId = tostring(parts[2] or ""):match("^%s*([%w%.%-_]+)%s*$")
    local seconds = tonumber(parts[3])
    if not raceId or raceId == "-1" or not seconds or seconds <= 0 then
        M._hideTrackVote()
        return
    end
    seconds = math.max(1, math.min(600, math.floor(seconds)))
    local st = M._trackVote
    if st.race_id ~= raceId then
        st.vote = nil
        st.sent = false
    end
    st.show = true
    st.race_id = raceId
    st.seconds = seconds
    st.deadline = os.time() + seconds
    st.nextCheck = 0
    queueLeaderboardHud(true)
    M._emitTrackVote(st)
end

M._trackVoteTick = function()
    local st = M._trackVote
    if not st or not st.show then return end
    local now = os.clock()
    if now < (st.nextCheck or 0) then return end
    st.nextCheck = now + 1
    if (tonumber(st.deadline) or 0) > 0 and os.time() >= st.deadline then
        M._hideTrackVote()
    end
end

-- HUD vote. engineLua calls ke_vote_track(1), ke_vote_track(-1) or
-- ke_vote_track(0); strings "1"/"-1"/"0" are accepted too. Returns false
-- outside an active, unexpired window.
function ke_vote_track(vote)
    local st = M._trackVote
    if not st.show or st.race_id == "" then return false end
    if (tonumber(st.deadline) or 0) > 0 and os.time() >= st.deadline then
        M._hideTrackVote()
        return false
    end
    local normalized
    if vote == 1 or vote == "1" then normalized = 1
    elseif vote == -1 or vote == "-1" then normalized = -1
    elseif vote == 0 or vote == "0" then normalized = 0
    else return false end
    if not TriggerServerEvent then return false end
    TriggerServerEvent("ke_vote_track", st.race_id .. "|" .. tostring(normalized))
    st.vote = normalized
    st.sent = true
    return true
end
M.ke_vote_track = ke_vote_track

-- ================= CAR PICK (player car choice) =================
-- ke_car_pick payload (v2):
--   show|2|<seq>|<seconds>|<acting>|<turnName>|<baseHp>|<windowPct>|<items>
-- or hide. items are "~"-separated; each item has 12 "|" fields:
--   model|name|config|hp|weight|drive|trans|top|accel|torque|induction|preview
-- The legacy v1 show|<seq>|<seconds>|<model>|<name>~... form is still parsed
-- as a fallback with acting=true and empty stats. The server owns the pick
-- window and sends hide when it closes; the client mirrors the active pick in
-- the HUD and sends the chosen model back through ke_send_car as
-- <seq>|<model>. The pick runs before ke_prepare, so a fresh
-- prepare/stop/end-mission clears it. No top-level locals here.
M._carPick = {
    show = false,
    seq = "",
    seconds = 0,
    deadline = 0,
    acting = false,
    turnName = "",
    baseHp = 0,
    windowPct = 0,
    models = {},
    sent = false,
    model = "",
    nextCheck = 0,
}

M._carPickText = function(raw, maxLen, pathMode)
    local s = tostring(raw or "")
    s = s:gsub("[%c]+", " ")
    if pathMode then
        s = s:match("^%s*(.-)%s*$") or ""
        if #s > maxLen then s = s:sub(1, maxLen) end
        if s == "" or s:find("[|~;\"'\\]") or s:find("%.%.") then return "" end
        return s
    end
    s = s:gsub("[|~;]+", " ")
    s = s:match("^%s*(.-)%s*$") or ""
    if #s > maxLen then s = s:sub(1, maxLen) end
    return s
end

M._carPickNumber = function(raw, lo, hi)
    local s = tostring(raw or ""):match("^%s*(.-)%s*$") or ""
    if s == "" then return 0 end
    local n = tonumber(s)
    if not n or n ~= n or n == math.huge or n == -math.huge then return 0 end
    if n < lo then n = lo elseif n > hi then n = hi end
    return math.floor(n * 100 + 0.5) / 100
end

M._emitCarPick = function(state)
    local st = state or M._carPick
    local payload = { show = false }
    local models = st.models or {}
    if st.show and #models > 0 then
        local remaining = math.floor(tonumber(st.seconds) or 0)
        local deadline = tonumber(st.deadline) or 0
        if deadline > 0 then
            remaining = math.floor(deadline - os.time())
        end
        if remaining > 0 then
            payload = {
                show = true,
                seq = tostring(st.seq or ""),
                seconds = remaining,
                acting = st.acting == true,
                turnName = tostring(st.turnName or ""),
                baseHp = tonumber(st.baseHp) or 0,
                windowPct = tonumber(st.windowPct) or 0,
                models = models,
            }
            if st.sent and st.model and st.model ~= "" then
                payload.sent = true
                payload.model = tostring(st.model)
            end
        end
    end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaCarPick", payload)
        end
    end)
end

M._hideCarPick = function()
    local st = M._carPick
    st.show = false
    st.seq = ""
    st.seconds = 0
    st.deadline = 0
    st.acting = false
    st.turnName = ""
    st.baseHp = 0
    st.windowPct = 0
    st.models = {}
    st.sent = false
    st.model = ""
    st.nextCheck = 0
    M._emitCarPick(st)
end

function M.ke_car_pick(raw)
    if type(raw) ~= "string" then
        M._hideCarPick()
        return
    end
    local text = raw:match("^%s*(.-)%s*$") or ""
    if text == "" or text:lower() == "hide" then
        M._hideCarPick()
        return
    end
    local function take(rest)
        if rest == nil then return nil, nil end
        local head, tail = rest:match("^([^|]*)|(.*)$")
        if head == nil then return rest, nil end
        return head, tail
    end
    local function splitFields(value)
        local out = {}
        local start = 1
        while true do
            local pos = value:find("|", start, true)
            if not pos then
                out[#out + 1] = value:sub(start)
                break
            end
            out[#out + 1] = value:sub(start, pos - 1)
            start = pos + 1
        end
        return out
    end
    local kind, rest = take(text)
    kind = tostring(kind or ""):match("^%s*(.-)%s*$"):lower()
    if kind ~= "show" or rest == nil then
        M._hideCarPick()
        return
    end
    local version, after = take(rest)
    version = tostring(version or ""):match("^%s*(.-)%s*$")
    local seqRaw, secRaw, actingRaw, turnRaw, hpRaw, pctRaw, itemsRaw
    local function parseHeaderV2()
        local rest2 = after
        if rest2 == nil then return false end
        seqRaw, rest2 = take(rest2)
        if rest2 == nil then return false end
        secRaw, rest2 = take(rest2)
        if rest2 == nil then return false end
        actingRaw, rest2 = take(rest2)
        if rest2 == nil then return false end
        turnRaw, rest2 = take(rest2)
        if rest2 == nil then return false end
        hpRaw, rest2 = take(rest2)
        if rest2 == nil then return false end
        pctRaw, rest2 = take(rest2)
        if rest2 == nil then return false end
        itemsRaw = rest2
        return true
    end
    local function parseHeaderV1()
        local rest2 = rest
        seqRaw, rest2 = take(rest2)
        if rest2 == nil then return false end
        secRaw, rest2 = take(rest2)
        if rest2 == nil then return false end
        itemsRaw = rest2
        return true
    end
    local v2 = false
    if version == "2" then
        v2 = parseHeaderV2()
        if v2 and itemsRaw == nil then v2 = false end
    end
    if not v2 then
        if not parseHeaderV1() then
            M._hideCarPick()
            return
        end
    end
    local seq = tostring(seqRaw or ""):match("^%s*([%w_%.%-]+)%s*$")
    local sec = tonumber(tostring(secRaw or ""):match("^%s*(.-)%s*$") or "")
    if not seq or seq == "-1" or not sec or sec ~= sec or sec == math.huge or sec == -math.huge or sec <= 0 then
        M._hideCarPick()
        return
    end
    sec = math.max(1, math.min(120, math.floor(sec)))
    local acting = true
    if v2 then
        local token = tostring(actingRaw or ""):match("^%s*(.-)%s*$") or ""
        acting = token == "1"
    end
    local entries = {}
    local seen = {}
    for chunk in tostring(itemsRaw or ""):gmatch("([^~]+)") do
        local f = splitFields(chunk)
        local model
        if v2 then
            if #f == 12 then
                model = tostring(f[1] or ""):match("^%s*(.-)%s*$") or ""
                if model == "" or #model > 64 or model:find("[%c|~;\"'\\]") then model = nil end
            end
        elseif #f == 2 then
            model = tostring(f[1] or ""):match("^%s*(.-)%s*$") or ""
            if model == "" or #model > 64 or model:find("[%c|~;\"'\\]") then model = nil end
        end
        if model and not seen[model] then
            seen[model] = true
            local name = M._carPickText(f[2], 80)
            if name == "" then name = model end
            local entry = { model = model, name = name }
            if v2 then
                entry.config = M._carPickText(f[3], 120)
                entry.hp = M._carPickNumber(f[4], 0, 20000)
                entry.weight = M._carPickNumber(f[5], 0, 100000)
                entry.drive = M._carPickText(f[6], 24)
                entry.trans = M._carPickText(f[7], 24)
                entry.top = M._carPickNumber(f[8], 0, 1000)
                entry.accel = M._carPickNumber(f[9], 0, 120)
                entry.torque = M._carPickNumber(f[10], 0, 50000)
                entry.induction = M._carPickText(f[11], 32)
                entry.preview = M._carPickText(f[12], 160, true)
            else
                entry.config = ""
                entry.hp = 0
                entry.weight = 0
                entry.drive = ""
                entry.trans = ""
                entry.top = 0
                entry.accel = 0
                entry.torque = 0
                entry.induction = ""
                entry.preview = ""
            end
            entries[#entries + 1] = entry
        end
    end
    if #entries == 0 then
        M._hideCarPick()
        return
    end
    local st = M._carPick
    if not (st.show and st.seq == seq) then
        st.sent = false
        st.model = ""
    end
    st.show = true
    st.seq = seq
    st.seconds = sec
    st.deadline = os.time() + sec
    st.acting = acting
    if v2 then
        st.turnName = M._carPickText(turnRaw, 80)
        st.baseHp = M._carPickNumber(hpRaw, 0, 20000)
        st.windowPct = M._carPickNumber(pctRaw, 0, 100)
    else
        st.turnName = ""
        st.baseHp = 0
        st.windowPct = 0
    end
    st.models = entries
    st.nextCheck = 0
    -- Car pick happens before ke_prepare; make sure the HUD exists even on
    -- the first race of the session.
    queueLeaderboardHud(true)
    M._emitCarPick(st)
end

M._carPickTick = function()
    local st = M._carPick
    if not st or not st.show then return end
    local now = os.clock()
    if now < (st.nextCheck or 0) then return end
    st.nextCheck = now + 1
    if (tonumber(st.deadline) or 0) > 0 and os.time() >= st.deadline then
        M._hideCarPick()
    end
end

-- HUD choice. engineLua calls ke_send_car('<model>'); only a model from the
-- active picker is accepted, once, before the deadline. Returns false outside
-- an active, unexpired picker or for an unknown/duplicate choice.
function ke_send_car(model)
    local st = M._carPick
    if not st or not st.show then return false end
    if (tonumber(st.deadline) or 0) > 0 and os.time() >= st.deadline then
        M._hideCarPick()
        return false
    end
    if st.acting ~= true then return false end
    if st.sent then return false end
    local chosen = tostring(model or ""):match("^%s*(.-)%s*$")
    if not chosen or chosen == "" then return false end
    local allowed = false
    for _, entry in ipairs(st.models or {}) do
        if entry.model == chosen then
            allowed = true
            break
        end
    end
    if not allowed then return false end
    if not TriggerServerEvent then return false end
    TriggerServerEvent("ke_send_car", tostring(st.seq) .. "|" .. chosen)
    st.sent = true
    st.model = chosen
    return true
end
M.ke_send_car = ke_send_car

-- ================= CAR VOTE (car_pick_mode=vote) =================
-- ke_car_vote payload:
--   show|1|<seq>|<round>|<maxRounds>|<seconds>|<blind>|<voted>|<total>|<myVote>|<counts>|<items>
-- or hide. items are "~"-separated; each item has the same 12 "|" fields as
-- car pick v2:
--   model|name|config|hp|weight|drive|trans|top|accel|torque|induction|preview
-- counts is "index=count" comma-separated with 1-based indices into items
-- (voter names are never sent). The server owns the round and sends hide when
-- it ends; the client mirrors the active vote in the HUD (KunetskaCarVote)
-- and sends the chosen model back through ke_vote_car as <seq>|<model>.
-- Votes may change until the deadline. The vote runs before ke_prepare, so a
-- fresh prepare/stop/end-mission/hide/TTL clears it. No top-level locals here.
M._carVote = {
    show = false,
    seq = "",
    round = 0,
    maxRounds = 0,
    seconds = 0,
    localDeadline = 0,
    blind = false,
    voted = 0,
    total = 0,
    myVote = "",
    counts = {},
    models = {},
    nextCheck = 0,
}

M._resetCarVote = function(st)
    st = st or M._carVote
    st.show = false
    st.seq = ""
    st.round = 0
    st.maxRounds = 0
    st.seconds = 0
    st.localDeadline = 0
    st.blind = false
    st.voted = 0
    st.total = 0
    st.myVote = ""
    st.counts = {}
    st.models = {}
    st.nextCheck = 0
end

M._emitCarVote = function(state)
    local st = state or M._carVote
    local payload = { show = false }
    local models = st.models or {}
    if st.show and #models > 0 then
        local remaining = math.floor(tonumber(st.seconds) or 0)
        local localDeadline = tonumber(st.localDeadline) or 0
        if localDeadline > 0 then
            remaining = math.ceil(localDeadline - os.clock())
        end
        if remaining > 120 then remaining = 120 end
        if remaining > 0 then
            payload = {
                show = true,
                seq = tostring(st.seq or ""),
                round = tonumber(st.round) or 1,
                maxRounds = tonumber(st.maxRounds) or 1,
                seconds = remaining,
                blind = st.blind == true,
                voted = tonumber(st.voted) or 0,
                total = tonumber(st.total) or 0,
                myVote = tostring(st.myVote or ""),
                counts = st.counts or {},
                models = models,
            }
        else
            -- The HUD's local deadline is the monotonic clock too: if the TTL
            -- already ran out before a re-emit, drop the state so a later
            -- re-emit does not resurrect a stale window.
            M._resetCarVote(st)
        end
    end
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("KunetskaCarVote", payload)
        end
    end)
end

M._hideCarVote = function()
    local st = M._carVote
    M._resetCarVote(st)
    M._emitCarVote(st)
end

function M.ke_car_vote(raw)
    if type(raw) ~= "string" then
        M._hideCarVote()
        return
    end
    local text = raw:match("^%s*(.-)%s*$") or ""
    if text == "" or text:lower() == "hide" then
        M._hideCarVote()
        return
    end
    local function take(rest)
        if rest == nil then return nil, nil end
        local head, tail = rest:match("^([^|]*)|(.*)$")
        if head == nil then return rest, nil end
        return head, tail
    end
    local function splitFields(value)
        local out = {}
        local start = 1
        while true do
            local pos = value:find("|", start, true)
            if not pos then
                out[#out + 1] = value:sub(start)
                break
            end
            out[#out + 1] = value:sub(start, pos - 1)
            start = pos + 1
        end
        return out
    end
    local kind, rest = take(text)
    kind = tostring(kind or ""):match("^%s*(.-)%s*$"):lower()
    if kind ~= "show" or rest == nil then
        M._hideCarVote()
        return
    end
    local version, after = take(rest)
    version = tostring(version or ""):match("^%s*(.-)%s*$")
    if version ~= "1" or after == nil then
        M._hideCarVote()
        return
    end
    local seqRaw, roundRaw, maxRaw, secRaw, blindRaw, votedRaw, totalRaw, myVoteRaw, countsRaw, itemsRaw
    local cursor = after
    seqRaw, cursor = take(cursor)
    if cursor == nil then M._hideCarVote() return end
    roundRaw, cursor = take(cursor)
    if cursor == nil then M._hideCarVote() return end
    maxRaw, cursor = take(cursor)
    if cursor == nil then M._hideCarVote() return end
    secRaw, cursor = take(cursor)
    if cursor == nil then M._hideCarVote() return end
    blindRaw, cursor = take(cursor)
    if cursor == nil then M._hideCarVote() return end
    votedRaw, cursor = take(cursor)
    if cursor == nil then M._hideCarVote() return end
    totalRaw, cursor = take(cursor)
    if cursor == nil then M._hideCarVote() return end
    myVoteRaw, cursor = take(cursor)
    if cursor == nil then M._hideCarVote() return end
    countsRaw, cursor = take(cursor)
    if cursor == nil then M._hideCarVote() return end
    itemsRaw = cursor

    local function finiteNumber(value)
        local s = tostring(value or ""):match("^%s*(.-)%s*$") or ""
        if s == "" then return nil end
        local n = tonumber(s)
        if not n or n ~= n or n == math.huge or n == -math.huge then return nil end
        return n
    end
    local seq = tostring(seqRaw or ""):match("^%s*([%w_%.%-]+)%s*$")
    if not seq or seq == "-1" then
        M._hideCarVote()
        return
    end
    local roundN = finiteNumber(roundRaw)
    local maxN = finiteNumber(maxRaw)
    if not roundN or not maxN then
        M._hideCarVote()
        return
    end
    roundN = math.floor(roundN)
    maxN = math.floor(maxN)
    if roundN < 1 or roundN > 99 or maxN < 1 or maxN > 99 or roundN > maxN then
        M._hideCarVote()
        return
    end
    local sec = finiteNumber(secRaw)
    if not sec or sec <= 0 then
        M._hideCarVote()
        return
    end
    sec = math.max(1, math.min(120, math.floor(sec)))
    local votedN = finiteNumber(votedRaw)
    local totalN = finiteNumber(totalRaw)
    if not votedN or not totalN then
        M._hideCarVote()
        return
    end
    votedN = math.max(0, math.min(255, math.floor(votedN)))
    totalN = math.max(0, math.min(255, math.floor(totalN)))
    if votedN > totalN then votedN = totalN end

    local entries = {}
    local seen = {}
    for chunk in tostring(itemsRaw or ""):gmatch("([^~]+)") do
        local f = splitFields(chunk)
        local model = nil
        if #f == 12 then
            local m = tostring(f[1] or ""):match("^%s*(.-)%s*$") or ""
            if m ~= "" and #m <= 64 and not m:find("[%c|~;\"'\\]") then model = m end
        end
        if model and not seen[model] then
            seen[model] = true
            local name = M._carPickText(f[2], 80)
            if name == "" then name = model end
            entries[#entries + 1] = {
                model = model,
                name = name,
                config = M._carPickText(f[3], 120),
                hp = M._carPickNumber(f[4], 0, 20000),
                weight = M._carPickNumber(f[5], 0, 100000),
                drive = M._carPickText(f[6], 24),
                trans = M._carPickText(f[7], 24),
                top = M._carPickNumber(f[8], 0, 1000),
                accel = M._carPickNumber(f[9], 0, 120),
                torque = M._carPickNumber(f[10], 0, 50000),
                induction = M._carPickText(f[11], 32),
                preview = M._carPickText(f[12], 160, true),
            }
        end
    end
    if #entries == 0 then
        M._hideCarVote()
        return
    end

    local myVote = ""
    local myRaw = tostring(myVoteRaw or ""):match("^%s*(.-)%s*$") or ""
    if myRaw ~= "" and myRaw ~= "-" and seen[myRaw] then
        myVote = myRaw
    end

    local blind = tostring(blindRaw or ""):match("^%s*(.-)%s*$") == "1"
    local counts = {}
    if not blind then
        local ctext = tostring(countsRaw or ""):match("^%s*(.-)%s*$") or ""
        if ctext ~= "" and ctext ~= "-" then
            for pair in ctext:gmatch("[^,]+") do
                local idxS, cntS = pair:match("^%s*(%d+)%s*=%s*(%d+)%s*$")
                local idx = tonumber(idxS or "")
                local cnt = tonumber(cntS or "")
                if idx and cnt and idx >= 1 and idx <= #entries then
                    cnt = math.max(0, math.min(255, math.floor(cnt)))
                    counts[idx] = cnt
                end
            end
        end
    end

    local st = M._carVote
    if not (st.show and st.seq == seq) then
        st.counts = {}
        st.models = {}
        st.myVote = ""
    end
    st.show = true
    st.seq = seq
    st.round = roundN
    st.maxRounds = maxN
    st.seconds = sec
    st.localDeadline = os.clock() + sec
    st.blind = blind
    st.voted = votedN
    st.total = totalN
    st.myVote = myVote
    st.counts = counts
    st.models = entries
    st.nextCheck = 0
    queueLeaderboardHud(true)
    M._emitCarVote(st)
end

M._carVoteTick = function()
    local st = M._carVote
    if not st or not st.show then return end
    local clockNow = os.clock()
    if clockNow < (st.nextCheck or 0) then return end
    st.nextCheck = clockNow + 1
    if (tonumber(st.localDeadline) or 0) > 0 and clockNow >= st.localDeadline then
        M._hideCarVote()
    end
end

-- HUD vote. engineLua calls ke_vote_car('<model>'); only a model from the
-- active round is accepted before the deadline. Repeating the current vote
-- is a no-op; changing it to another offered model is allowed. Returns false
-- outside an active, unexpired vote or for an unknown/duplicate choice.
function ke_vote_car(model)
    local st = M._carVote
    if not st or not st.show then return false end
    if (tonumber(st.localDeadline) or 0) > 0 and os.clock() >= st.localDeadline then
        M._hideCarVote()
        return false
    end
    local chosen = tostring(model or ""):match("^%s*(.-)%s*$")
    if not chosen or chosen == "" then return false end
    local allowed = false
    for _, entry in ipairs(st.models or {}) do
        if entry.model == chosen then
            allowed = true
            break
        end
    end
    if not allowed then return false end
    if st.myVote == chosen then return false end
    if not TriggerServerEvent then return false end
    TriggerServerEvent("ke_vote_car", tostring(st.seq) .. "|" .. chosen)
    st.myVote = chosen
    return true
end
M.ke_vote_car = ke_vote_car

function M.ke_modules(raw)
    if type(raw) ~= "string" then return end
    for key, value in raw:gmatch("([%w_]+)=([^;]*)") do
        if key == "hud" then
            M.modulesHud = value ~= "0"
            if not M.modulesHud then
                M.ui.settingsOpen = false
                M.ui.pending = {}
                -- A repeated handshake can arrive between ready-check and mount.
                if not M._hudWindowActive() then hudAuto.pending = false end
            end
        elseif key == "time" then
            M.modulesTime = value ~= "0"
        elseif key == "missions" then
            M.modulesMissions = value ~= "0"
            if not M.modulesMissions then
                M._resetMission(true)
                if M._updateActiveGpsTarget then M._updateActiveGpsTarget() end
                if M._resetBus then M._resetBus(true) end
            end
        end
    end
    -- The handshake can change the mode mid-session: update an already mounted
    -- HUD before queueing anything for a late/first mount.
    M._emitModules()
    queueLeaderboardHud(true)
end

function M.onExtensionLoaded()
    -- Idempotent: a second load must not register every handler twice.
    if M._loaded then return end
    M._loaded = true
    print("[KunetskaEvents] Client extension loaded")
    M._audio.loadRaceMusicVolume()
    M._audio.loadSphereVolume()
    M._audio.getRaceMusicFiles(true)
    if AddEventHandler then
        addSafeHandler("ke_modules", M.ke_modules)
        addSafeHandler("ke_prepare", onPrepare)
        addSafeHandler("ke_countdown", onCountdown)
        addSafeHandler("ke_stop", onStop)
        addSafeHandler("ke_disq", onDisq)
        addSafeHandler("ke_penalty", onPenalty)
        addSafeHandler("ke_finish_rejected", M.ke_finish_rejected)
        addSafeHandler("ke_pick_random_finish", onPickRandomFinish)
        addSafeHandler("ke_pick_random_start", onPickRandomStart)
        addSafeHandler("ke_pick_drag", M.ke_pick_drag)
        addSafeHandler("ke_mystery_penalty", M.ke_mystery_penalty)
        addSafeHandler("ke_standings", onStandings)
        addSafeHandler("ke_sound", onSound)
        addSafeHandler("ke_freeze_temp", onFreezeTemp)
        addSafeHandler("ke_target_debuff", onTargetDebuff)
        addSafeHandler("ke_shield_break", onShieldBreak)
        addSafeHandler("ke_shield_blocked", onShieldBlocked)
        addSafeHandler("ke_swap_car", onSwapCar)
        addSafeHandler("ke_powerup_granted", onPowerupGranted)
        addSafeHandler("ke_powerup_taken", onPowerupTaken)
        addSafeHandler("ke_powerup_denied", onPowerupDenied)
        addSafeHandler("ke_duel_pick_route", M.ke_duel_pick_route)
        addSafeHandler("ke_duel_players", M.ke_duel_players)
        addSafeHandler("ke_duel_invite", M.ke_duel_invite)
        addSafeHandler("ke_duel_status", M.ke_duel_status)
        addSafeHandler("ke_music_seed", M._audio.onMusicSeed)
        addSafeHandler("ke_night_track", M._audio.onNightTrack)
        addSafeHandler("ke_dynasty_track", M.onDynastyTrack)
        addSafeHandler("ke_repair_checkpoint", M.ke_repair_checkpoint)
        addSafeHandler("ke_recover_ok", M.ke_recover_ok)
        addSafeHandler("ke_recover_denied", M.ke_recover_denied)
        addSafeHandler("ke_ghost", M.ke_ghost)
        addSafeHandler("ke_roulette", M.ke_roulette)
        addSafeHandler("ke_balance", M.ke_balance)
        addSafeHandler("ke_race_proposal", M.onRaceProposal)
        addSafeHandler("ke_proposal_configs", M.onProposalConfigs)
        addSafeHandler("ke_map_options", M.onMapOptions)
        addSafeHandler("ke_map_proposal", M.onMapVote)
        addSafeHandler("ke_ability_roster", M.onAbilityRoster)
        addSafeHandler("ke_ability_effect", M.onAbilityEffect)
        addSafeHandler("ke_ability_denied", M.onAbilityDenied)
        addSafeHandler("ke_time_sync", M.ke_time_sync)
        addSafeHandler("ke_race_format", M.ke_race_format)
        addSafeHandler("ke_race_track", M.ke_race_track)
        addSafeHandler("ke_car_stats", M.ke_car_stats)
        addSafeHandler("ke_rally_surface", M.ke_rally_surface)
        addSafeHandler("ke_track", M.ke_track)
        addSafeHandler("ke_lap", M.ke_lap)
        addSafeHandler("ke_fairness_reset", M.ke_fairness_reset)
        addSafeHandler("ke_fairness_config", M.ke_fairness_config)
        addSafeHandler("ke_fairness_violation", M.ke_fairness_violation)
        addSafeHandler("ke_ready_check", M.ke_ready_check)
        addSafeHandler("ke_track_vote", M.ke_track_vote)
        addSafeHandler("ke_car_pick", M.ke_car_pick)
        addSafeHandler("ke_car_vote", M.ke_car_vote)
        addSafeHandler("ke_language", M.ke_language)
        addSafeHandler("ke_mission", M.onMission)
        -- BeamMP fires this locally for the local player's own chat message,
        -- which is what makes /ke work without a server round trip.
        addSafeHandler("ChatMessageSent", onChatSent)
    end
    -- Request immediately; onUpdate retries until the server sync arrives.
    M._timeSyncTick(true)
    M._requestFairnessConfig()
    -- A HUD mounted before this extension finished loading may still hold the
    -- no-op stubs; let it re-send the local language now.
    M._emitUiSync()
    -- Add the HUD app as soon as the mod loads, not only when the first race
    -- starts: ready-check, car pick/vote and the lobby actions all live in it.
    queueLeaderboardHud(true)
end

M.ke_prepare = onPrepare
M.ke_countdown = onCountdown
M.ke_stop = onStop
M.ke_disq = onDisq
M.ke_penalty = onPenalty
M.ke_pick_random_finish = onPickRandomFinish
M.ke_pick_random_start = onPickRandomStart
M.ke_standings = onStandings
M.ke_sound = onSound
M.ke_freeze_temp = onFreezeTemp
M.ke_target_debuff = onTargetDebuff
M.ke_shield_break = onShieldBreak
M.ke_shield_blocked = onShieldBlocked
M.ke_swap_car = onSwapCar
M.ke_powerup_granted = onPowerupGranted
M.ke_powerup_taken = onPowerupTaken
M.ke_powerup_denied = onPowerupDenied
M.ke_music_seed = M._audio.onMusicSeed
M.ke_night_track = M._audio.onNightTrack
M.ke_dynasty_track = M.onDynastyTrack
M.ke_race_proposal = M.onRaceProposal
M.ke_proposal_configs = M.onProposalConfigs
M.ke_map_options = M.onMapOptions
M.ke_map_proposal = M.onMapVote
M.ke_ability_roster = M.onAbilityRoster
M.ke_ability_effect = M.onAbilityEffect
M.ke_ability_denied = M.onAbilityDenied
M.ke_mission = M.onMission

function M.onExtensionUnloaded()
    -- Remove every wrapper addSafeHandler installed so reloading the extension
    -- cannot double-fire ke_* events. BeamMP removes by source string, which is
    -- what M._handlers stores.
    if RemoveEventHandler and M._handlers then
        for name, source in pairs(M._handlers) do
            pcall(RemoveEventHandler, name, source)
        end
    end
    M._handlers = nil
    M._loaded = false
    if M._resetMission then M._resetMission() end
    if M._resetBus then M._resetBus(false) end
    hudAuto.pending = false
    hudAuto.done = false
    hudAuto.failed = false
    hudAuto.tries = 0
    pcall(function() M._clearMarkers() end)
    pcall(M._audio.stopRaceMusic)
end

return M
