-- KunetskaEvents Client Extension
local M = {}

local finishPos = nil
local finishRadius = 15
local raceActive = false
local updateTimer = 0
local lastPreparedMode = "roll"

local pendingTeleport = nil
local teleportAttempts = 0
local teleportTimer = 0
local teleportElapsed = 0

local collisionMode = "off" -- off | penalty | disq
local raceGoTime = 0
local lastVel = nil
local hitCooldown = 0

local BAD_CFG_KEYWORDS = {
    "drag", "race", "track", "drift", "rally", "hillclimb", "timeattack", "time_attack",
    "gt3", "gt4", "jato", "jet", "rocket", "81v8", "496", "turbine", "prostock",
    "supercar", "hyper", "tuned", "stage3", "stage_3", "biturbo", "twinturbo",
    "brabus", "mansory", "rs6", "rs7", "ttrs", "tt_rs", "m_competition", "competition"
}


local freezeActive = false
local freezeReapplyTimer = 0

local SOUND_FILES = {
    prepare   = "art/sound/ke_prepare.wav",
    countdown = "art/sound/ke_beep.wav",
    go        = "art/sound/ke_go.wav",
    finish    = "art/sound/ke_finish.wav",
    radar     = "art/sound/ke_radar.wav",
    penalty   = "art/sound/ke_alert.wav",
    disq      = "art/sound/ke_alert.wav",
    crash     = "art/sound/ke_alert.wav",
    powerup   = "art/sound/ke_powerup.wav",
}

local function playEventSound(kind)
    local path = SOUND_FILES[kind] or SOUND_FILES.prepare
    pcall(function()
        if Engine and Engine.Audio and Engine.Audio.playOnce then
            Engine.Audio.playOnce("AudioGui", path)
        end
    end)
end

local function showToast(title, msg, toastType, ttl)
    pcall(function()
        if guihooks and guihooks.trigger then
            guihooks.trigger("toastrMsg", {
                type = toastType or "info",
                title = title or "Бомж-Заезд",
                msg = tostring(msg or ""),
                config = { timeOut = (ttl or 4) * 1000 }
            })
        end
    end)
end

local function setVehicleFreeze(state)
    freezeActive = state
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
    playEventSound(tostring(kind or "prepare"))
end

local function showMsg(txt, ttl)
    pcall(function()
        if ui_message then
            ui_message(txt, ttl or 4, "kunetskaEvents", "info")
        elseif guihooks then
            guihooks.trigger("Message", { msg = txt, ttl = ttl or 4, category = "kunetskaEvents" })
        end
    end)
end


-- ================= ARCADE POWERUPS =================
local powerups = {}
local shieldUntil = 0

local tempFreezeTimer = 0

local activeDebuffs = {}
local pendingRepairVel = nil
local pendingRepairTimer = 0
local debuffTimer = 0
local powerupMode = "arcade" -- off | arcade | hardcore

local POWERUP_META = {
    -- Arcade buffs
    boost           = { label = "НИТРО БУСТ",     color = ColorF(0.2, 0.6, 1.0, 0.55) },
    shield          = { label = "ЩИТ (10с)",       color = ColorF(0.2, 0.95, 0.6, 0.55) },
    time_bonus      = { label = "-5 СЕК",          color = ColorF(1.0, 0.85, 0.1, 0.55) },
    freeze_leader   = { label = "СТОПОР ЛИДЕРА",   color = ColorF(0.55, 0.85, 1.0, 0.55) },
    field_repair    = { label = "ПОЛЕВОЙ РЕМОНТ",  color = ColorF(0.3, 1.0, 0.3, 0.55) },
    swap_car        = { label = "СВАП-РУЛЕТКА",    color = ColorF(0.85, 0.3, 1.0, 0.55) },
    clear_penalties = { label = "СНЯТЬ ШТРАФЫ",    color = ColorF(0.95, 0.95, 0.95, 0.55) },
    -- Hardcore debuffs
    fuel_leak       = { label = "ПРОТЕЧКА БАКА",   color = ColorF(0.95, 0.2, 0.15, 0.6) },
    oil_burn        = { label = "МАСЛОЖОР",        color = ColorF(0.85, 0.35, 0.05, 0.6) },
    overheat        = { label = "ПЕРЕГРЕВ",        color = ColorF(1.0, 0.15, 0.05, 0.6) },
    high_fuel       = { label = "ЖОР БЕНЗИНА",     color = ColorF(0.9, 0.45, 0.1, 0.6) },
    misfire         = { label = "ТРОИТ ДВИЖОК",    color = ColorF(0.75, 0.15, 0.45, 0.6) },
    flat_tire       = { label = "ПРОКОЛ КОЛЕСА",   color = ColorF(0.6, 0.1, 0.1, 0.6) },
}

local function clearPowerups()
    powerups = {}
    shieldUntil = 0
    activeDebuffs = {}
    debuffTimer = 0
    pendingRepairVel = nil
    pendingRepairTimer = 0
end

local function generatePowerupsAlongRoute(startPos, fPos, seed, mode)
    powerups = {}
    if not startPos or not fPos then return end
    local nodesList = {}
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        local totalDist = startPos:distance(fPos)
        local mid = (startPos + fPos) * 0.5
        local maxR = math.max(400, totalDist * 0.65)
        for _, node in pairs(mapData.nodes) do
            if node.pos and node.links then
                local okDr = false
                for _, lk in pairs(node.links) do
                    if (lk.drivability or 0) >= 0.35 then okDr = true break end
                end
                if okDr then
                    local p = vec3(node.pos.x, node.pos.y, node.pos.z)
                    if p:distance(mid) <= maxR and p:distance(startPos) > 120 and p:distance(fPos) > 120 then
                        nodesList[#nodesList + 1] = p
                    end
                end
            end
        end
    end)
    if #nodesList == 0 then return end
    math.randomseed(tonumber(seed) or os.time())
    local types = (mode == "hardcore") and { "fuel_leak", "oil_burn", "overheat", "high_fuel", "misfire", "flat_tire" } or { "boost", "shield", "time_bonus", "freeze_leader", "clear_penalties" }
    local count = math.min(14, #nodesList)
    for i = 1, count do
        local p = nodesList[math.random(1, #nodesList)]
        local t = types[((i - 1) % #types) + 1]
        powerups[#powerups + 1] = { id = i, type = t, pos = vec3(p.x, p.y, p.z + 1.0), active = true }
    end
end

local function notifyDebuff(title, desc)
    playEventSound("penalty")
    showToast(title, desc, "error", 5)
    pcall(function()
        if ui_message then
            ui_message("⚠ " .. title .. ": " .. desc, 5, "ke_deb_" .. tostring(math.floor((os.clock() or 0)*10)), "error")
        end
    end)
    if TriggerServerEvent then
        TriggerServerEvent("ke_debuff_hit", title)
    end
end

local function applyPowerup(pu)
    if pu.type == "fuel_leak" then
        activeDebuffs.fuel_leak = true
        notifyDebuff("ПРОТЕЧКА БАКА", "Топливо вытекает на дорогу!")
        return
    elseif pu.type == "oil_burn" then
        activeDebuffs.oil_burn = true
        notifyDebuff("МАСЛОЖОР", "Масло горит, температура быстро растёт!")
        return
    elseif pu.type == "overheat" then
        activeDebuffs.overheat = true
        notifyDebuff("ПЕРЕГРЕВ", "Движок закипает!")
        return
    elseif pu.type == "high_fuel" then
        activeDebuffs.high_fuel = true
        notifyDebuff("ЖОР БЕНЗИНА", "При газе топливо улетает в 3 раза быстрее!")
        return
    elseif pu.type == "misfire" then
        activeDebuffs.misfire = true
        notifyDebuff("ТРОИТ ДВИЖОК", "Пропуски зажигания, мотор дёргается!")
        return
    elseif pu.type == "flat_tire" then
        notifyDebuff("ПРОКОЛ КОЛЕСА", "Минус одно колесо!")
        pcall(function()
            local veh = be and be:getPlayerVehicle(0)
            if veh and veh.queueLuaCommand then
                local wIdx = math.random(0, 3)
                veh:queueLuaCommand(string.format("if beamstate and beamstate.deflateTire then beamstate.deflateTire(%d) end", wIdx))
            end
        end)
        return
    end
    playEventSound("powerup")
    if pu.type == "boost" then
        showToast("НИТРО БУСТ!", "Ускорение +55 км/ч!", "success", 3)
        pcall(function()
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local dir = veh:getDirectionVector()
                if dir then
                    dir:normalize()
                    veh:applyClusterVelocityScaleAdd(0, 1.0, dir.x * 16, dir.y * 16, dir.z * 2)
                end
            end
        end)
    elseif pu.type == "shield" then
        shieldUntil = os.clock() + 10.0
        showToast("ЩИТ АКТИВИРОВАН!", "Неуязвимость к штрафам на 10 сек", "info", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", "shield") end
    elseif pu.type == "time_bonus" then
        showToast("БОНУС ВРЕМЕНИ!", "-5 секунд к итогу заезда!", "success", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", "time_bonus") end
    elseif pu.type == "freeze_leader" then
        showToast("СТОПОР ЛИДЕРА!", "Лидер гонки заморожен на 2 сек!", "info", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", "freeze_leader") end
    elseif pu.type == "field_repair" then
        showToast("ПОЛЕВОЙ РЕМОНТ!", "Машина починена на ходу без штрафа!", "success", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", "field_repair") end
        pcall(function()
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local v = veh:getVelocity()
                if v then
                    pendingRepairVel = vec3(v.x, v.y, v.z)
                    pendingRepairTimer = 0.15
                end
                if veh.queueLuaCommand then
                    veh:queueLuaCommand("if recovery and recovery.recoverInPlace then recovery.recoverInPlace() end")
                end
            end
        end)
    elseif pu.type == "swap_car" then
        showToast("СВАП-РУЛЕТКА!", "Меняем твою тачку на случайную!", "warning", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", "swap_car") end
    elseif pu.type == "clear_penalties" then
        showToast("СНЯТИЕ ШТРАФОВ!", "Все накопленные штрафы обнулены!", "success", 4)
        if TriggerServerEvent then TriggerServerEvent("ke_powerup", "clear_penalties") end
    end
end

local function onFreezeTemp(secStr)
    local sec = tonumber(secStr) or 2.0
    tempFreezeTimer = sec
    setVehicleFreeze(true)
    playEventSound("penalty")
    showToast("СТОПОР!", "Соперник заморозил тебя на " .. tostring(sec) .. " сек!", "warning", sec + 1)
end

local pendingSwap = nil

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
    pendingSwap = { model = model, cfg = chosenCfg, carName = carName }
    print("[KunetskaEvents] Queued swap_car -> " .. tostring(model) .. " (" .. tostring(chosenCfg) .. ")")
end

local function updateActiveDebuffs(dt)
    if not raceActive or next(activeDebuffs) == nil then return end
    debuffTimer = debuffTimer + dt
    if debuffTimer < 0.6 then return end
    debuffTimer = 0
    local veh = be and be:getPlayerVehicle(0)
    if not veh or not veh.queueLuaCommand then return end

    if activeDebuffs.fuel_leak then
        veh:queueLuaCommand("if energyStorage then for _, s in pairs(energyStorage.getStorages()) do if (s.type == 'fuelTank' or s.energyType == 'gasoline' or s.energyType == 'diesel') and (s.remainingVolume or 0) > 0 then local nv = math.max(0, s.remainingVolume - 1.1); if s.setRemainingVolume then s:setRemainingVolume(nv) else s.remainingVolume = nv end end end end")
    end
    if activeDebuffs.high_fuel then
        veh:queueLuaCommand("if energyStorage and electrics and (electrics.values.throttle or 0) > 0.2 then for _, s in pairs(energyStorage.getStorages()) do if (s.type == 'fuelTank' or s.energyType == 'gasoline' or s.energyType == 'diesel') and (s.remainingVolume or 0) > 0 then local nv = math.max(0, s.remainingVolume - 1.2 * (electrics.values.throttle or 0.5)); if s.setRemainingVolume then s:setRemainingVolume(nv) else s.remainingVolume = nv end end end end")
    end
    if activeDebuffs.overheat then
        veh:queueLuaCommand("if powertrain then for _, d in pairs(powertrain.getDevicesByCategory('engine')) do if d.thermals then d.thermals.coolantTemperature = math.min(140, (d.thermals.coolantTemperature or 95) + 6.5) end end end")
    end
    if activeDebuffs.oil_burn then
        veh:queueLuaCommand("if powertrain then for _, d in pairs(powertrain.getDevicesByCategory('engine')) do if d.thermals then d.thermals.oilTemperature = math.min(165, (d.thermals.oilTemperature or 95) + 7.0) end end end")
    end
    if activeDebuffs.misfire and math.random(1, 2) == 1 then
        veh:queueLuaCommand("if powertrain then for _, d in pairs(powertrain.getDevicesByCategory('engine')) do if d.cutIgnition then d:cutIgnition(0.25) end end end")
    end
end

local function updatePowerups(dt)
    updateActiveDebuffs(dt)
    if not raceActive or #powerups == 0 then return end
    local veh = be and be:getPlayerVehicle(0)
    if not veh then return end
    local vp = veh:getPosition()
    if not vp then return end
    for _, pu in ipairs(powerups) do
        if pu.active and vp:distance(pu.pos) <= 7.0 then
            pu.active = false
            applyPowerup(pu)
        end
    end
end


local dnfOnBroken = true
local brokenCheckTimer = 0
local brokenStrikes = 0

function M.onTotalled(reason)
    if not raceActive then return end
    clearMarkers()
    playEventSound("disq")
    local msg = tostring(reason or "Поломан двигатель / кардан / полуоси!")
    showToast("ВЫБЫТИЕ (DNF)", msg, "error", 6)
    pcall(function()
        if ui_message then
            ui_message("💥 ВЫБЫТИЕ: " .. msg, 6, "ke_dnf_" .. tostring(math.floor((os.clock() or 0)*10)), "error")
        end
    end)
    if TriggerServerEvent then
        TriggerServerEvent("ke_dnf", msg)
    end
end

local function checkPowertrainBroken(veh, dt)
    if not dnfOnBroken or not raceActive or raceGoTime < 6.0 or pendingSwap or pendingRepairVel then
        brokenStrikes = 0
        return
    end
    brokenCheckTimer = brokenCheckTimer + dt
    if brokenCheckTimer < 0.8 then return end
    brokenCheckTimer = 0
    if not veh or not veh.queueLuaCommand then return end

    veh:queueLuaCommand([[
        if powertrain then
            local engines = powertrain.getDevicesByCategory('engine') or {}
            if #engines > 0 then
                local hasDrive = false
                local function walk(dev)
                    if not dev or dev.isBroken then return false end
                    if dev.type == 'wheel' or (dev.name and tostring(dev.name):find('wheel')) then return true end
                    if dev.children then
                        for _, ch in pairs(dev.children) do
                            if walk(ch) then return true end
                        end
                    end
                    return false
                end
                for _, eng in pairs(engines) do
                    if walk(eng) then hasDrive = true break end
                end
                if not hasDrive then
                    obj:queueGameEngineLua("if kunetskaEvents and kunetskaEvents.reportBrokenTick then kunetskaEvents.reportBrokenTick(true) end")
                else
                    obj:queueGameEngineLua("if kunetskaEvents and kunetskaEvents.reportBrokenTick then kunetskaEvents.reportBrokenTick(false) end")
                end
            end
        end
    ]])
end

function M.reportBrokenTick(isBroken)
    if not raceActive then return end
    if isBroken then
        brokenStrikes = brokenStrikes + 1
        if brokenStrikes >= 2 then
            brokenStrikes = 0
            M.onTotalled("Сломан двигатель или привод (кардан/полуоси)!")
        end
    else
        brokenStrikes = 0
    end
end


-- ================= CHECKPOINTS =================
local checkpointsEnabled = false
local checkpoints = {}
local currentCpIdx = 1

local function clearCheckpoints()
    checkpoints = {}
    currentCpIdx = 1
end

local function generateCheckpoints(startPos, fPos, seed)
    clearCheckpoints()
    if not startPos or not fPos then return end
    local ab = fPos - startPos
    local totalLen = ab:length()
    if totalLen < 250 then return end

    local roadNodes = {}
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        for _, node in pairs(mapData.nodes) do
            if node.pos and node.links then
                for _, lk in pairs(node.links) do
                    if (lk.drivability or 0) >= 0.35 then
                        roadNodes[#roadNodes + 1] = vec3(node.pos.x, node.pos.y, node.pos.z)
                        break
                    end
                end
            end
        end
    end)

    math.randomseed((tonumber(seed) or os.time()) + 77)
    for i = 1, 3 do
        local frac = i * 0.25 -- 25%, 50%, 75% along route
        local targetApprox = startPos + ab * frac
        local bestPos = targetApprox
        local bestDist = 999999
        for _, rn in ipairs(roadNodes) do
            local d = rn:distance(targetApprox)
            if d < bestDist then
                bestDist = d
                bestPos = rn
            end
        end
        checkpoints[#checkpoints + 1] = bestPos
    end
    currentCpIdx = 1
end

local function updateActiveGpsTarget()
    pcall(function()
        if not (core_groundMarkers and core_groundMarkers.setPath) then return end
        if checkpointsEnabled and currentCpIdx <= #checkpoints then
            core_groundMarkers.setPath(checkpoints[currentCpIdx])
        elseif finishPos then
            core_groundMarkers.setPath(finishPos)
        end
    end)
end

local function clearMarkers()
    finishPos = nil
    raceActive = false
    pendingTeleport = nil
    tempFreezeTimer = 0
    setVehicleFreeze(false)
    clearPowerups()
    clearCheckpoints()
    lastVel = nil
    hitCooldown = 0
    pcall(function()
        if core_groundMarkers then
            if core_groundMarkers.resetAll then core_groundMarkers.resetAll() end
            if core_groundMarkers.setPath then core_groundMarkers.setPath(nil) end
        end
    end)
end

local function isBadConfigName(name)
    local low = tostring(name or ""):lower()
    for _, kw in ipairs(BAD_CFG_KEYWORDS) do
        if low:find(kw, 1, true) then
            return true
        end
    end
    return false
end

local function pickDeterministicConfig(model, requestedCfg, seed, bomzhFilter)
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

local function spawnOrReplaceCar(model, cfg)
    if not core_vehicles then return end
    local veh = be and be:getPlayerVehicle(0)
    local opts = {}
    if cfg and cfg ~= "" then
        opts.config = cfg
    end

    -- Random paint color per player
    math.randomseed(os.time() + math.floor((os.clock() or 0) * 1000))
    local r = math.random(5, 95) / 100
    local g = math.random(5, 95) / 100
    local b = math.random(5, 95) / 100
    opts.color = string.format("%.3f %.3f %.3f 1", r, g, b)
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
end

local function getOriginPos()
    local veh = be and be:getPlayerVehicle(0)
    if veh then
        local p = veh:getPosition()
        if p then return p end
    end
    return vec3(0, 0, 0)
end

local function collectPoiCandidates(origin, minDist, maxDist)
    local candidates = {}
    local fallback = {}
    pcall(function()
        if scenetree and scenetree.findClassObjects then
            local names = scenetree.findClassObjects("SpawnPoint")
            if names then
                for _, objName in ipairs(names) do
                    local obj = scenetree.findObject(objName)
                    if obj and obj.getPosition then
                        local pos = obj:getPosition()
                        if pos then
                            local d = pos:distance(origin)
                            local label = obj.uiName or obj.internalName or objName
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
    local farFallback = {}
    for _, item in ipairs(fallback) do
        if item.dist >= 250 then farFallback[#farFallback + 1] = item end
    end
    if #farFallback > 0 then return farFallback end
    return fallback
end

local function collectRoadCandidates(origin, minDist, maxDist)
    local candidates = {}
    local relaxed = {}
    local anyRoad = {}
    pcall(function()
        local mapData = map and map.getMap and map.getMap()
        if not mapData or not mapData.nodes then return end
        for _, node in pairs(mapData.nodes) do
            if node.pos and node.links then
                local hasDrivable = false
                local neighborPos = nil
                for linkId, link in pairs(node.links) do
                    if (link.drivability or 0) >= 0.35 then
                        hasDrivable = true
                        local nb = mapData.nodes[linkId]
                        if nb and nb.pos then
                            neighborPos = vec3(nb.pos.x, nb.pos.y, nb.pos.z)
                        end
                        break
                    end
                end
                if hasDrivable then
                    local pos = vec3(node.pos.x, node.pos.y, node.pos.z)
                    local d = pos:distance(origin)
                    local item = { pos = pos, dist = d, neighbor = neighborPos }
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
    if #relaxed > 0 then return relaxed end
    return anyRoad
end

local function onPickRandomFinish(rawData)
    local mode, minDist, maxDist = "auto", 700, 3200
    if type(rawData) == "string" and rawData ~= "" then
        local m, mn, mx = rawData:match("([^|]+)|([^|]+)|([^|]+)")
        if m then mode = m end
        if tonumber(mn) then minDist = tonumber(mn) end
        if tonumber(mx) then maxDist = tonumber(mx) end
    end

    local origin = getOriginPos()
    math.randomseed(os.time() + math.floor((origin.x or 0) * 13))

    local chosen = nil
    local chosenLabel = ""

    if mode == "poi" then
        local pois = collectPoiCandidates(origin, minDist, maxDist)
        if #pois > 0 then
            local pick = pois[math.random(1, #pois)]
            chosen = pick.pos
            chosenLabel = "место: " .. tostring(pick.label) .. " (~" .. math.floor(pick.dist) .. "м)"
        end
    elseif mode == "road" then
        local roads = collectRoadCandidates(origin, minDist, maxDist)
        if #roads > 0 then
            local pick = roads[math.random(1, #roads)]
            chosen = pick.pos
            chosenLabel = "случайная дорога (~" .. math.floor(pick.dist) .. "м)"
        end
    else
        local pois = collectPoiCandidates(origin, minDist, maxDist)
        local roads = collectRoadCandidates(origin, minDist, maxDist)
        if #pois >= 2 and (#roads == 0 or math.random(1, 2) == 1) then
            local pick = pois[math.random(1, #pois)]
            chosen = pick.pos
            chosenLabel = "место: " .. tostring(pick.label) .. " (~" .. math.floor(pick.dist) .. "м)"
        elseif #roads > 0 then
            local pick = roads[math.random(1, #roads)]
            chosen = pick.pos
            chosenLabel = "случайная дорога (~" .. math.floor(pick.dist) .. "м)"
        elseif #pois > 0 then
            local pick = pois[math.random(1, #pois)]
            chosen = pick.pos
            chosenLabel = "место: " .. tostring(pick.label) .. " (~" .. math.floor(pick.dist) .. "м)"
        end
    end

    if chosen and TriggerServerEvent then
        TriggerServerEvent("ke_send_pos", string.format("%.2f|%.2f|%.2f|%s", chosen.x, chosen.y, chosen.z, chosenLabel))
    else
        showMsg("Не удалось найти точку финиша на этой карте!", 4)
    end
end

local function onPickRandomStart(rawData)
    local fx, fy, fz, mn, mx = 0, 0, 0, 1000, 4000
    if type(rawData) == "string" and rawData ~= "" then
        local a, b, c, d, e = rawData:match("([^|]+)|([^|]+)|([^|]+)|([^|]+)|([^|]+)")
        fx, fy, fz = tonumber(a) or 0, tonumber(b) or 0, tonumber(c) or 0
        mn, mx = tonumber(d) or 1000, tonumber(e) or 4000
    end

    local fPos = vec3(fx, fy, fz)
    math.randomseed(os.time() + math.floor((fx or 0) * 17))
    local roads = collectRoadCandidates(fPos, mn, mx)
    if #roads == 0 then
        roads = collectPoiCandidates(fPos, mn, mx)
    end

    if #roads > 0 then
        local pick = roads[math.random(1, #roads)]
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
        if TriggerServerEvent then
            TriggerServerEvent("ke_send_start", string.format("%.2f|%.2f|%.2f|%.3f|%.3f|%.3f|%.0f",
                pick.pos.x, pick.pos.y, pick.pos.z, dir.x, dir.y, dir.z, pick.dist))
        end
    else
        if TriggerServerEvent then
            TriggerServerEvent("ke_send_start", "NONE")
        end
    end
end

local function doTeleportToGrid(tp)
    local veh = be and be:getPlayerVehicle(0)
    if not veh then return false end

    local dir = vec3(tp.dx, tp.dy, 0)
    if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
    local right = vec3(dir.y, -dir.x, 0)

    local row = math.floor(tp.slot / 2)
    local side = ((tp.slot % 2) == 0) and -2.2 or 2.2
    local targetPos = tp.pos + right * side - dir * (row * 6.5)

    local ok = false
    pcall(function()
        if spawn and spawn.safeTeleport then
            local rot = quatFromDir(dir, vec3(0, 0, 1))
            spawn.safeTeleport(veh, targetPos, rot, nil, nil, nil, nil, false)
            ok = true
        end
    end)
    if not ok then
        pcall(function()
            local rot = quatFromDir(dir, vec3(0, 0, 1))
            veh:setPositionRotation(targetPos.x, targetPos.y, targetPos.z + 0.8, rot.x, rot.y, rot.z, rot.w)
        end)
    end
    return true
end

local colSampleTimer = 0

local function checkPlayerCollision(veh, dt)
    if collisionMode == "off" then return end
    if hitCooldown > 0 then
        hitCooldown = hitCooldown - dt
        return
    end
    if raceGoTime < 5.0 then return end

    colSampleTimer = colSampleTimer + dt
    if colSampleTimer < 0.15 then return end
    colSampleTimer = 0

    local vel = veh:getVelocity()
    if not vel then return end
    if not lastVel then
        lastVel = vec3(vel.x, vel.y, vel.z)
        return
    end

    local dv = (vel - lastVel):length()
    lastVel = vec3(vel.x, vel.y, vel.z)
    local spd = vel:length()

    local myId = veh:getID()
    local myPos = veh:getPosition()
    if not myPos then return end

    local minOtherDist = 999
    pcall(function()
        local cnt = be:getObjectCount()
        for i = 0, cnt - 1 do
            local obj = be:getObject(i)
            if obj and obj:getID() ~= myId and obj:getClassName() == "BeamNGVehicle" then
                local isRemotePlayer = true
                if MPVehicleGE and MPVehicleGE.isOwn then
                    isRemotePlayer = not MPVehicleGE.isOwn(obj:getID())
                end
                if isRemotePlayer then
                    local op = obj:getPosition()
                    if op then
                        local d = op:distance(myPos)
                        if d < minOtherDist then minOtherDist = d end
                    end
                end
            end
        end
    end)

    -- Trigger on bump (dv >= 2.2 m/s within 6m) OR direct body contact (< 2.9m while moving)
    if (dv >= 2.2 and minOtherDist < 6.0) or (minOtherDist < 2.9 and spd > 4.0) then
        hitCooldown = 4.0
        if TriggerServerEvent then
            TriggerServerEvent("ke_player_hit", "")
        end
    end
end

local function onPrepare(rawData)
    if type(rawData) ~= "string" then return end
    local parts = {}
    for token in (rawData .. "|"):gmatch("([^|]*)|") do
        parts[#parts + 1] = token
    end
    local model = parts[1]
    local cfg = parts[2]
    local seed = tonumber(parts[3]) or 1
    local carName = parts[4] or model
    local fx = tonumber(parts[5]) or 0
    local fy = tonumber(parts[6]) or 0
    local fz = tonumber(parts[7]) or 0
    local radius = tonumber(parts[8]) or 15
    local allowRepair = (parts[9] == "1")
    local mode = parts[10] or "race"

    local hasStart = (parts[11] == "1")
    local sx = tonumber(parts[12]) or 0
    local sy = tonumber(parts[13]) or 0
    local sz = tonumber(parts[14]) or 0
    local dx = tonumber(parts[15]) or 0
    local dy = tonumber(parts[16]) or 1
    local slot = tonumber(parts[17]) or 0
    local bomzhFilter = (parts[18] ~= "0")
    collisionMode = parts[19] or "off"
    local rawPu = parts[20] or "arcade"
    dnfOnBroken = (parts[21] ~= "0")
    checkpointsEnabled = (parts[22] == "1")
    brokenStrikes = 0
    if rawPu == "0" or rawPu == "off" then powerupMode = "off"
    elseif rawPu == "hardcore" then powerupMode = "hardcore"
    else powerupMode = "arcade" end

    lastPreparedMode = mode
    local chosenCfg = pickDeterministicConfig(model, cfg, seed, bomzhFilter)
    spawnOrReplaceCar(model, chosenCfg)

    if mode == "race" then
        finishPos = vec3(fx, fy, fz)
        finishRadius = radius
        raceActive = false
        raceGoTime = 0
        lastVel = nil
        hitCooldown = 0
        if hasStart then
            pendingTeleport = { pos = vec3(sx, sy, sz), dx = dx, dy = dy, slot = slot }
            teleportAttempts = 0
            teleportTimer = 1.2
            teleportElapsed = 0
        else
            pendingTeleport = nil
        end
        if checkpointsEnabled then
            local spCp = hasStart and vec3(sx, sy, sz) or getOriginPos()
            generateCheckpoints(spCp, finishPos, seed)
        else
            clearCheckpoints()
        end
        updateActiveGpsTarget()
        setVehicleFreeze(true)
        if powerupMode ~= "off" then
            local sp = hasStart and vec3(sx, sy, sz) or getOriginPos()
            generatePowerupsAlongRoute(sp, finishPos, seed, powerupMode)
        else
            clearPowerups()
        end
        playEventSound("prepare")
        local repTxt = allowRepair and "Ремонт разрешён" or "Ремонт ЗАПРЕЩЁН!"
        showMsg("Бомж-Заезд! Тачка: " .. tostring(carName) .. " | " .. repTxt, 5)
    else
        clearMarkers()
        playEventSound("prepare")
        showMsg("Рулетка! Всем выпало: " .. tostring(carName), 5)
    end
end

local function onCountdown(val)
    if val == "GO" then
        if pendingTeleport then
            local veh = be and be:getPlayerVehicle(0)
            local vp = veh and veh:getPosition()
            if vp and vp:distance(pendingTeleport.pos) <= 45 then
                pendingTeleport = nil
            end
        end
        setVehicleFreeze(false)
        playEventSound("go")
        if powerupMode == "hardcore" then
            local debList = { "fuel_leak", "oil_burn", "overheat", "high_fuel", "misfire" }
            local pickD = debList[math.random(1, #debList)]
            applyPowerup({ type = pickD })
        end
        raceActive = true
        raceGoTime = 0
        lastVel = nil
        updateActiveGpsTarget()
        showMsg("ПОГНАЛИ! Едем к зелёному лучу!", 4)
    else
        playEventSound("countdown")
        showMsg("Старт через " .. tostring(val) .. "...", 1.2)
    end
end

local function onStop(reason)
    clearMarkers()
    if reason and reason ~= "" then
        showMsg(tostring(reason), 5)
    end
end

local function onDisq(reason)
    clearMarkers()
    playEventSound("disq")
    showToast("ДИСКВАЛИФИКАЦИЯ", tostring(reason or "Вы сняты с заезда!"), "error", 6)
    pcall(function() if ui_message then ui_message("❌ " .. tostring(reason or "Дисквалификация!"), 6, "ke_disq_" .. tostring(math.floor((os.clock() or 0)*10)), "error") end end)
end

local function onPenalty(reason)
    playEventSound("penalty")
    showToast("ШТРАФ +10 СЕК!", tostring(reason or "Столкновение с игроком!"), "warning", 5)
    pcall(function() if ui_message then ui_message("⚠ " .. tostring(reason or "Штраф +10 сек!"), 5, "ke_pen_" .. tostring(math.floor((os.clock() or 0)*10)), "warning") end end)
end

local function onReqPos()
    local veh = be and be:getPlayerVehicle(0)
    if not veh then
        showMsg("Сядь в машину, чтобы поставить финиш!", 4)
        return
    end
    local pos = veh:getPosition()
    if pos and TriggerServerEvent then
        TriggerServerEvent("ke_send_pos", string.format("%.2f|%.2f|%.2f|вручную", pos.x, pos.y, pos.z))
    end
end


-- ================= RADARS, TELEMETRY & CRASH KILL-FEED =================
local radars = {}
local radarCooldowns = {}
local telTimer = 0
local lastTelPos = nil
local accDistMeters = 0
local maxSpeedPeriod = 0

local crashSampleTimer = 0
local prevSampleVel = nil
local prevSampleSpeed = 0
local crashCooldown = 0

local function onRadarsSync(rawData)
    radars = {}
    if type(rawData) ~= "string" or rawData == "" then return end
    for entry in rawData:gmatch("([^|]+)") do
        local id, name, x, y, z, rad = entry:match("([^;]+);([^;]*);([^;]+);([^;]+);([^;]+);([^;]+)")
        x, y, z, rad = tonumber(x), tonumber(y), tonumber(z), tonumber(rad)
        if id and x and y and z then
            radars[#radars + 1] = {
                id = id,
                name = (name ~= "" and name or ("Камера #" .. id)),
                pos = vec3(x, y, z),
                radius = rad or 18
            }
        end
    end
end

local function onReqRadarPos(radarName)
    local veh = be and be:getPlayerVehicle(0)
    if not veh then
        showMsg("Сядь в машину, чтобы поставить радар!", 4)
        return
    end
    local pos = veh:getPosition()
    if pos and TriggerServerEvent then
        TriggerServerEvent("ke_add_radar_pos", string.format("%s|%.2f|%.2f|%.2f", tostring(radarName or "Камера"), pos.x, pos.y, pos.z))
    end
end

local function updateRadarsAndTelemetry(dt)
    local veh = be and be:getPlayerVehicle(0)
    if not veh then
        lastTelPos = nil
        prevSampleVel = nil
        return
    end
    local pos = veh:getPosition()
    local vel = veh:getVelocity()
    if not pos or not vel then return end

    local speedKmh = vel:length() * 3.6
    if speedKmh > maxSpeedPeriod then
        maxSpeedPeriod = speedKmh
    end

    if lastTelPos then
        local stepD = pos:distance(lastTelPos)
        if stepD < 150 and speedKmh > 3 then
            accDistMeters = accDistMeters + stepD
        end
    end
    lastTelPos = vec3(pos.x, pos.y, pos.z)

    -- Radars check
    for _, r in ipairs(radars) do
        local cd = radarCooldowns[r.id] or 0
        if cd > 0 then
            radarCooldowns[r.id] = cd - dt
        elseif speedKmh >= 60 and pos:distance(r.pos) <= r.radius then
            radarCooldowns[r.id] = 10.0
            playEventSound("radar")
            if TriggerServerEvent then
                TriggerServerEvent("ke_radar_hit", string.format("%s|%.0f", r.id, speedKmh))
            end
        end
    end

    -- Hard crash detection (outside teleport / freeze / cooldown)
    if freezeActive or pendingTeleport or pendingRepairVel then
        prevSampleVel = vec3(vel.x, vel.y, vel.z)
        prevSampleSpeed = speedKmh
        return
    end
    if crashCooldown > 0 then
        crashCooldown = crashCooldown - dt
    else
        crashSampleTimer = crashSampleTimer + dt
        if crashSampleTimer >= 0.15 then
            crashSampleTimer = 0
            if prevSampleVel then
                local dvKmh = (vel - prevSampleVel):length() * 3.6
                if prevSampleSpeed >= 60 and prevSampleSpeed <= 450 and dvKmh >= 52 and dvKmh <= 450 then
                    crashCooldown = 5.0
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
                        TriggerServerEvent("ke_crash", string.format("%.0f|%s", prevSampleSpeed, otherHit))
                    end
                end
            end
            prevSampleVel = vec3(vel.x, vel.y, vel.z)
            prevSampleSpeed = speedKmh
        end
    end

    -- Periodic telemetry every 5s
    telTimer = telTimer + dt
    if telTimer >= 5.0 then
        telTimer = 0
        if (accDistMeters >= 5 or maxSpeedPeriod >= 20) and TriggerServerEvent then
            TriggerServerEvent("ke_telemetry", string.format("%.1f|%.0f", accDistMeters, maxSpeedPeriod))
        end
        accDistMeters = 0
        maxSpeedPeriod = 0
    end
end


-- ================= HOT POTATO & 1v1 DUEL =================
local potatoState = nil -- { isMe=bool, name=str, pos=vec3, timeLeft=num }
local potatoSendTimer = 0
local potatoTagCooldown = 0

local function onPotatoSync(rawData)
    local isMeStr, tName, x, y, z, tLeft, announced = tostring(rawData or ""):match("([^|]+)|([^|]*)|([^|]+)|([^|]+)|([^|]+)|([^|]+)|?([^|]*)")
    x, y, z = tonumber(x), tonumber(y), tonumber(z)
    if not x or not y or not z then return end
    local isMe = (isMeStr == "1")
    local prevMe = potatoState and potatoState.isMe
    potatoState = {
        isMe = isMe,
        name = tName or "Игрок",
        pos = vec3(x, y, z),
        timeLeft = tonumber(tLeft) or 0
    }
    if announced == "1" then
        playEventSound(isMe and "penalty" or "prepare")
        if isMe then
            showToast("У ТЕБЯ КАРТОШКА!", "Догони и коснись любого игрока за " .. tostring(math.floor(potatoState.timeLeft)) .. "с!", "error", 5)
        else
            showToast("ГОРЯЧАЯ КАРТОШКА!", "Цель: " .. tostring(potatoState.name) .. " (" .. tostring(math.floor(potatoState.timeLeft)) .. "с)", "info", 4)
        end
    elseif isMe and not prevMe then
        playEventSound("penalty")
        showToast("ТЕБЕ ПЕРЕДАЛИ КАРТОШКУ!", "Избавься от неё!", "error", 4)
    end
end

local function onPotatoStop(msg)
    potatoState = nil
    if msg and msg ~= "" then
        showToast("Горячая картошка", tostring(msg), "info", 4)
    end
end

local function onPotatoBoom(msg)
    potatoState = nil
    playEventSound("disq")
    showToast("БУМ! КАРТОШКА ВЗОРВАЛАСЬ!", tostring(msg or "Ты не успел передать картошку!"), "error", 6)
    pcall(function()
        local veh = be and be:getPlayerVehicle(0)
        if veh then
            if veh.queueLuaCommand then
                veh:queueLuaCommand("if fire and fire.igniteVehicle then fire.igniteVehicle() end")
            end
            veh:applyClusterVelocityScaleAdd(0, 1.0, 0, 0, 9.0)
        end
    end)
end

local function updatePotato(dt)
    if not potatoState then return end
    if potatoTagCooldown > 0 then potatoTagCooldown = potatoTagCooldown - dt end

    local veh = be and be:getPlayerVehicle(0)
    if not veh then return end
    local vp = veh:getPosition()
    if not vp then return end

    if potatoState.isMe then
        potatoState.pos = vec3(vp.x, vp.y, vp.z)
        potatoSendTimer = potatoSendTimer + dt
        if potatoSendTimer >= 0.35 then
            potatoSendTimer = 0
            if TriggerServerEvent then
                TriggerServerEvent("ke_potato_pos", string.format("%.2f|%.2f|%.2f", vp.x, vp.y, vp.z))
            end
        end
    else
        if potatoTagCooldown <= 0 and vp:distance(potatoState.pos) <= 5.2 then
            potatoTagCooldown = 3.5
            if TriggerServerEvent then
                TriggerServerEvent("ke_potato_tag", "")
            end
        end
    end
end


local function onPotatoReqArena()
    local pos = getOriginPos()
    if TriggerServerEvent then
        TriggerServerEvent("ke_potato_arena", string.format("%.2f|%.2f|%.2f", pos.x, pos.y, pos.z))
    end
end

local function onPotatoTpNear(rawData)
    local ax, ay, az, slotStr = tostring(rawData or ""):match("([^|]+)|([^|]+)|([^|]+)|?([^|]*)")
    ax, ay, az = tonumber(ax), tonumber(ay), tonumber(az)
    if not ax or not ay or not az then return end
    local aPos = vec3(ax, ay, az)
    local slot = tonumber(slotStr) or 0
    local roads = collectRoadCandidates(aPos, 180, 320)
    if #roads == 0 then roads = collectRoadCandidates(aPos, 80, 500) end
    if #roads > 0 then
        math.randomseed(os.time() + slot * 53)
        local pick = roads[math.random(1, #roads)]
        local dir = aPos - pick.pos
        dir.z = 0
        if dir:length() < 0.01 then dir = vec3(0, 1, 0) else dir:normalize() end
        doTeleportToGrid({ pos = pick.pos, dx = dir.x, dy = dir.y, slot = 0 })
    end
end

local function onDuelPickFinish()
    local origin = getOriginPos()
    math.randomseed(os.time() + math.floor((origin.x or 0) * 19))
    local roads = collectRoadCandidates(origin, 1100, 2600)
    if #roads == 0 then roads = collectPoiCandidates(origin, 500, 4000) end
    if #roads > 0 then
        local pick = roads[math.random(1, #roads)]
        if TriggerServerEvent then
            TriggerServerEvent("ke_duel_finish", string.format("%.2f|%.2f|%.2f|%.0f", pick.pos.x, pick.pos.y, pick.pos.z, pick.dist))
        end
    else
        if TriggerServerEvent then TriggerServerEvent("ke_duel_finish", "NONE") end
    end
end

function M.onPreRender(dt)
    if debugDrawer then
        for _, r in ipairs(radars) do
            debugDrawer:drawCylinder(r.pos, vec3(r.pos.x, r.pos.y, r.pos.z + 8), 0.35, ColorF(0.96, 0.62, 0.04, 0.35))
        end
    end
    if potatoState and debugDrawer then
        local pp = potatoState.pos
        debugDrawer:drawCylinder(pp, vec3(pp.x, pp.y, pp.z + 75), 1.2, ColorF(0.95, 0.15, 0.1, 0.45))
        debugDrawer:drawTextAdvanced(vec3(pp.x, pp.y, pp.z + 3.2), "КАРТОШКА: " .. tostring(potatoState.name) .. " (" .. math.ceil(potatoState.timeLeft) .. "с)", ColorF(1,0.3,0.3,1), true, false, ColorI(0,0,0,190))
    end
    if raceActive and debugDrawer then
        for _, pu in ipairs(powerups) do
            if pu.active then
                local meta = POWERUP_META[pu.type] or POWERUP_META.boost
                debugDrawer:drawSphere(pu.pos, 1.4, meta.color)
                debugDrawer:drawTextAdvanced(vec3(pu.pos.x, pu.pos.y, pu.pos.z + 2.0), meta.label, ColorF(1,1,1,1), true, false, ColorI(0,0,0,180))
            end
        end
    end
    if raceActive and checkpointsEnabled and currentCpIdx <= #checkpoints and debugDrawer then
        local cp = checkpoints[currentCpIdx]
        debugDrawer:drawCylinder(cp, vec3(cp.x, cp.y, cp.z + 75), 1.5, ColorF(0.15, 0.75, 1.0, 0.45))
        debugDrawer:drawCylinder(cp, vec3(cp.x, cp.y, cp.z + 0.5), 22, ColorF(0.15, 0.75, 1.0, 0.25))
        debugDrawer:drawTextAdvanced(vec3(cp.x, cp.y, cp.z + 3.5), string.format("ЧЕКПОИНТ %d/%d", currentCpIdx, #checkpoints), ColorF(0.4, 0.9, 1, 1), true, false, ColorI(0,0,0,180))
    end
    if finishPos and debugDrawer then
        local top = vec3(finishPos.x, finishPos.y, finishPos.z + 90)
        debugDrawer:drawCylinder(finishPos, top, 1.5, ColorF(0.1, 0.95, 0.35, 0.4))
        debugDrawer:drawCylinder(finishPos, vec3(finishPos.x, finishPos.y, finishPos.z + 0.5), finishRadius, ColorF(0.1, 0.95, 0.35, 0.2))
    end
end

function M.onUpdate(dt)
    updateRadarsAndTelemetry(dt)
    if pendingSwap then
        local sw = pendingSwap
        pendingSwap = nil
        pcall(function()
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local v = veh:getVelocity()
                if v then
                    pendingRepairVel = vec3(v.x, v.y, v.z)
                    pendingRepairTimer = 1.2
                end
            end
        end)
        spawnOrReplaceCar(sw.model, sw.cfg)
        playEventSound("prepare")
        showToast("НОВАЯ ТАЧКА!", "Тебе выпало: " .. tostring(sw.carName or sw.model), "info", 4)
    end
    if pendingRepairVel then
        pendingRepairTimer = pendingRepairTimer - dt
        if pendingRepairTimer <= 0 then
            local rv = pendingRepairVel
            pendingRepairVel = nil
            pcall(function()
                local vObj = be and be:getPlayerVehicle(0)
                if vObj then
                    vObj:applyClusterVelocityScaleAdd(0, 0, rv.x, rv.y, rv.z)
                    if vObj.queueLuaCommand then
                        vObj:queueLuaCommand("if electrics and electrics.values and (electrics.values.gearIndex or 0) == 0 and controller and controller.mainController and controller.mainController.shiftToGearIndex then controller.mainController.shiftToGearIndex(1) end")
                    end
                end
            end)
        end
    end
    updatePotato(dt)
    if tempFreezeTimer > 0 then
        tempFreezeTimer = tempFreezeTimer - dt
        if tempFreezeTimer <= 0 then
            tempFreezeTimer = 0
            setVehicleFreeze(false)
        end
    end
    if freezeActive then
        freezeReapplyTimer = freezeReapplyTimer + dt
        if freezeReapplyTimer >= 0.5 then
            freezeReapplyTimer = 0
            setVehicleFreeze(true)
        end
    end
    if pendingTeleport then
        teleportElapsed = teleportElapsed + dt
        teleportTimer = teleportTimer - dt
        if teleportTimer <= 0 then
            teleportTimer = 1.2
            local veh = be and be:getPlayerVehicle(0)
            if veh then
                local vp = veh:getPosition()
                if not vp or vp:distance(pendingTeleport.pos) > 35 then
                    doTeleportToGrid(pendingTeleport)
                    teleportAttempts = teleportAttempts + 1
                elseif teleportElapsed > 3.5 then
                    pendingTeleport = nil
                end
            end
        end
        if teleportElapsed > 18 then
            pendingTeleport = nil
        end
    end

    if not raceActive or not finishPos then return end
    raceGoTime = raceGoTime + dt

    local veh = be and be:getPlayerVehicle(0)
    if not veh then return end

    checkPowertrainBroken(veh, dt)
    updatePowerups(dt)
    if os.clock() > shieldUntil then checkPlayerCollision(veh, dt) end

    updateTimer = updateTimer + dt
    if updateTimer < 0.5 then return end
    updateTimer = 0

    local pos = veh:getPosition()
    if not pos then return end

    if checkpointsEnabled and currentCpIdx <= #checkpoints then
        local cpPos = checkpoints[currentCpIdx]
        if pos:distance(cpPos) <= 22 then
            playEventSound("powerup")
            showToast("ЧЕКПОИНТ!", string.format("Пройдено %d из %d", currentCpIdx, #checkpoints), "info", 3)
            currentCpIdx = currentCpIdx + 1
            updateActiveGpsTarget()
        end
        if TriggerServerEvent then
            TriggerServerEvent("ke_pos_update", string.format("%.1f", pos:distance(finishPos)))
        end
        return
    end

    local dist = pos:distance(finishPos)
    if dist <= finishRadius then
        clearMarkers()
        playEventSound("finish")
        showMsg("ФИНИШ!", 5)
        if TriggerServerEvent then
            TriggerServerEvent("ke_arrived", "")
        end
    else
        if TriggerServerEvent then
            TriggerServerEvent("ke_pos_update", string.format("%.1f", dist))
        end
    end
end

function M.onExtensionLoaded()
    if AddEventHandler then
        AddEventHandler("ke_prepare", onPrepare)
        AddEventHandler("ke_countdown", onCountdown)
        AddEventHandler("ke_stop", onStop)
        AddEventHandler("ke_disq", onDisq)
        AddEventHandler("ke_penalty", onPenalty)
        AddEventHandler("ke_req_pos", onReqPos)
        AddEventHandler("ke_pick_random_finish", onPickRandomFinish)
        AddEventHandler("ke_pick_random_start", onPickRandomStart)
        AddEventHandler("ke_radars_sync", onRadarsSync)
        AddEventHandler("ke_req_radar_pos", onReqRadarPos)
        AddEventHandler("ke_sound", onSound)
        AddEventHandler("ke_freeze_temp", onFreezeTemp)
        AddEventHandler("ke_swap_car", onSwapCar)
        AddEventHandler("ke_potato_sync", onPotatoSync)
        AddEventHandler("ke_potato_stop", onPotatoStop)
        AddEventHandler("ke_potato_boom", onPotatoBoom)
        AddEventHandler("ke_duel_pick_finish", onDuelPickFinish)
        AddEventHandler("ke_potato_req_arena", onPotatoReqArena)
        AddEventHandler("ke_potato_tp_near", onPotatoTpNear)
    end
end

M.ke_prepare = onPrepare
M.ke_countdown = onCountdown
M.ke_stop = onStop
M.ke_disq = onDisq
M.ke_penalty = onPenalty
M.ke_req_pos = onReqPos
M.ke_pick_random_finish = onPickRandomFinish
M.ke_pick_random_start = onPickRandomStart
M.ke_radars_sync = onRadarsSync
M.ke_req_radar_pos = onReqRadarPos
M.ke_sound = onSound
M.ke_freeze_temp = onFreezeTemp
M.ke_swap_car = onSwapCar
M.ke_potato_sync = onPotatoSync
M.ke_potato_stop = onPotatoStop
M.ke_potato_boom = onPotatoBoom
M.ke_duel_pick_finish = onDuelPickFinish
M.ke_potato_req_arena = onPotatoReqArena
M.ke_potato_tp_near = onPotatoTpNear

return M
