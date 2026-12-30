-- Safe no-op bridges: engineLua treats a missing global as a fatal UI error,
-- and the HUD app can mount before the extension finishes loading.
if not ke_uiHasRaceMusic then function ke_uiHasRaceMusic() return false end end
if not ke_uiGetMusicVolume then function ke_uiGetMusicVolume() return 0.65 end end
if not ke_uiIsMusicMuted then function ke_uiIsMusicMuted() return false end end
if not ke_uiSetMusicVolume then function ke_uiSetMusicVolume() end end
if not ke_uiSetMusicMuted then function ke_uiSetMusicMuted() end end
if not ke_uiGetSphereVolume then function ke_uiGetSphereVolume() return 1.0 end end
if not ke_uiSetSphereVolume then function ke_uiSetSphereVolume(value) end end
if not ke_rouletteDone then function ke_rouletteDone() end end
if not ke_musicHudReady then function ke_musicHudReady() end end
if not ke_radio_request then function ke_radio_request() return false end end
if not ke_use_boost then function ke_use_boost() end end
if not ke_recover_car then function ke_recover_car() end end
if not ke_proposal_configs_request then function ke_proposal_configs_request() return { configs = {} } end end
if not ke_propose_race then function ke_propose_race() return false end end
if not ke_vote_race then function ke_vote_race() end end
if not ke_map_vote_request then function ke_map_vote_request() end end
if not ke_map_vote_propose then function ke_map_vote_propose() end end
if not ke_map_vote_vote then function ke_map_vote_vote() end end
if not ke_use_ability then function ke_use_ability() return false end end
if not ke_ability_request then function ke_ability_request() return false end end
if not ke_raceFormatHudReady then function ke_raceFormatHudReady() end end
if not ke_fairnessResetHudReady then function ke_fairnessResetHudReady() end end
if not ke_fairnessViolationHudReady then function ke_fairnessViolationHudReady() end end
if not ke_readyCheckHudReady then function ke_readyCheckHudReady() end end
if not ke_ready_vote then function ke_ready_vote() end end
if not ke_duel_request then function ke_duel_request() end end
if not ke_duel_challenge then function ke_duel_challenge() end end
if not ke_duel_respond then function ke_duel_respond() end end
if not ke_duel_cancel then function ke_duel_cancel() end end
if not ke_duelHudReady then function ke_duelHudReady() end end
if not ke_uiSetLanguage then function ke_uiSetLanguage() end end
if not ke_uiSetMarkers then function ke_uiSetMarkers() end end
if not ke_languageHudReady then function ke_languageHudReady() end end
if not ke_uiHudReady then function ke_uiHudReady() end end
if not ke_uiHudGone then function ke_uiHudGone() end end
if not ke_uiSettingsState then function ke_uiSettingsState() end end
if not ke_send_car then function ke_send_car(model) return false end end
if not ke_vote_car then function ke_vote_car(model) return false end end

if not ke_mission_start then function ke_mission_start(format) return false end end
if not ke_mission_profile then function ke_mission_profile() return false end end
if not ke_mission_accept then function ke_mission_accept(index) return false end end
if not ke_mission_cancel then function ke_mission_cancel() return false end end
if not ke_mission_hud_ready then function ke_mission_hud_ready() end end

if not ke_bus_start then function ke_bus_start() return false end end
if not ke_bus_accept then function ke_bus_accept(offerId) return false end end
if not ke_bus_continue then function ke_bus_continue(offerId) return false end end
if not ke_bus_decline then function ke_bus_decline(offerId) return false end end
if not ke_bus_cancel then function ke_bus_cancel() return false end end
if not ke_bus_end_shift then function ke_bus_end_shift() return false end end

-- registerCoreModule is deprecated in newer builds but still the reliable way
-- to make BeamNG call onExtensionLoaded and keep the client event handlers
-- registered. Dropping it silently broke ke_prepare/ke_pick_random_start.
load("kunetskaEvents")
registerCoreModule("kunetskaEvents")
