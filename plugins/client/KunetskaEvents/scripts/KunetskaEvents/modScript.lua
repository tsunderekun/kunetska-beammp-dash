-- Safe no-op bridges: engineLua treats a missing global as a fatal UI error,
-- and the HUD app can mount before the extension finishes loading.
if not ke_uiHasRaceMusic then function ke_uiHasRaceMusic() return false end end
if not ke_uiGetMusicVolume then function ke_uiGetMusicVolume() return 0.65 end end
if not ke_uiIsMusicMuted then function ke_uiIsMusicMuted() return false end end
if not ke_uiSetMusicVolume then function ke_uiSetMusicVolume() end end
if not ke_uiSetMusicMuted then function ke_uiSetMusicMuted() end end
if not ke_rouletteDone then function ke_rouletteDone() end end
if not ke_musicHudReady then function ke_musicHudReady() end end
if not ke_use_boost then function ke_use_boost() end end
if not ke_propose_race then function ke_propose_race() end end
if not ke_vote_race then function ke_vote_race() end end
if not ke_raceFormatHudReady then function ke_raceFormatHudReady() end end
if not ke_fairnessResetHudReady then function ke_fairnessResetHudReady() end end
if not ke_readyCheckHudReady then function ke_readyCheckHudReady() end end
if not ke_ready_vote then function ke_ready_vote() end end

-- registerCoreModule is deprecated in newer builds but still the reliable way
-- to make BeamNG call onExtensionLoaded and keep the client event handlers
-- registered. Dropping it silently broke ke_prepare/ke_pick_random_start.
load("kunetskaEvents")
registerCoreModule("kunetskaEvents")
