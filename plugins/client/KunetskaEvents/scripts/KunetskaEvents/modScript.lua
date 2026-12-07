-- Safe no-op bridges: engineLua treats a missing global as a fatal UI error,
-- and the HUD app can mount before the extension finishes loading.
if not ke_uiHasRaceMusic then function ke_uiHasRaceMusic() return false end end
if not ke_uiGetMusicVolume then function ke_uiGetMusicVolume() return 0.65 end end
if not ke_uiIsMusicMuted then function ke_uiIsMusicMuted() return false end end
if not ke_uiSetMusicVolume then function ke_uiSetMusicVolume() end end
if not ke_uiSetMusicMuted then function ke_uiSetMusicMuted() end end

local M = load("kunetskaEvents")
if M and setExtensionUnloadMode then
    setExtensionUnloadMode(M, "manual")
else
    registerCoreModule("kunetskaEvents")
end
