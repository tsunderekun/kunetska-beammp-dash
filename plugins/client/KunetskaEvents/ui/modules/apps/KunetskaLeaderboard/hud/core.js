import { ref, computed, reactive, watch } from 'vue'

export function createCore(bridgeApi) {
/* ===== HUD preferences: local only, stored in localStorage ===== */
const HUD_PREFS_KEY = 'kunetskaHud.prefs.v1'
// Panel transparency: the HUD background alpha is scaled by this factor, so
// the text and the buttons stay readable at any value. The floor is 0.85:
// a translucent HUD over a bright sky stays legible.
const HUD_OPACITY_MIN = 0.85
const HUD_OPACITY_MAX = 1
const HUD_OPACITY_DEFAULT = 1
// The slider works in 5 % steps; the stored value is a 0.85..1 fraction.
const HUD_OPACITY_STEPS = 20
// Supported HUD scales: 100 % is the base layout, 120 % is the large layout.
// The old 80 % key is migrated to 100 % on load (it made text unreadable).
const HUD_SCALES = [100, 120]
// Where the class-ability panel sits on the bottom edge of the screen.
const ABILITY_POSITIONS = ['left', 'center', 'right']
const ABILITY_POSITION_DEFAULT = 'center'
const HUD_PREFS_DEFAULTS = {
  showLeaderboard: true,
  showBoost: true,
  showMusic: true,
  showOverlays: true,
  compact: false,
  nativeMarkers: true,
  scale: 100,
  lang: '', // '' follows the server language; 'en' / 'ru' override it
  opacity: HUD_OPACITY_DEFAULT,
  abilitiesPos: ABILITY_POSITION_DEFAULT,
}
// Two manual HUD screens: races (leaderboard/lobby) and work (solo missions).
const SCREENS = ['races', 'work']
const hudScreen = ref('races')

function switchScreen(direction) {
  const idx = SCREENS.indexOf(hudScreen.value)
  hudScreen.value = SCREENS[(idx + direction + SCREENS.length) % SCREENS.length]
}

// Auto-switch when the player joins a race: the standings phase flips to
// countdown/racing and the leaderboard becomes the relevant screen again.
function setScreen(name) {
  if (SCREENS.indexOf(name) !== -1) hudScreen.value = name
}

function prevScreen() {
  switchScreen(-1)
}

function nextScreen() {
  switchScreen(1)
}

const hudScreenLabel = computed(() => (
  hudScreen.value === 'races' ? t('Заезды', 'Races') : t('Работа', 'Work')
))

const hudPrefs = reactive({ ...HUD_PREFS_DEFAULTS })
// Language the server asked for (ke_language). English is the default when no
// payload arrived yet, per the project requirement.
const serverLang = ref('en')
// Server module flag (ke_modules hud=0/1). Off hides the leaderboard and every
// extra panel; ready-check, car pick and car vote stay usable.
const modulesHud = ref(true)
const modulesMissions = ref(true)
const settingsOpen = ref(false)
// Two-step reset: the first click arms the destructive action, the second one
// applies it. Closing the popover or cancelling disarms it.
const resetArmed = ref(false)
const isCompact = computed(() => hudPrefs.compact === true)
const lang = computed(() => {
  if (hudPrefs.lang === 'ru' || hudPrefs.lang === 'en') return hudPrefs.lang
  return serverLang.value === 'ru' ? 'ru' : 'en'
})

function t(ru, en) {
  return lang.value === 'ru' ? ru : en
}

// Panel transparency is a plain fraction in [0.85, 1]. Anything else (a string,
// NaN, an out-of-range number) falls back to the default, and the value is
// snapped to the slider step so the thumb and the stored number agree.
function clampOpacity(value) {
  const n = Number(value)
  if (!Number.isFinite(n)) return HUD_OPACITY_DEFAULT
  const clamped = Math.max(HUD_OPACITY_MIN, Math.min(HUD_OPACITY_MAX, n))
  return Math.round(clamped * HUD_OPACITY_STEPS) / HUD_OPACITY_STEPS
}

function normalizeAbilityPos(value) {
  const text = String(value || '')
  return ABILITY_POSITIONS.indexOf(text) >= 0 ? text : ABILITY_POSITION_DEFAULT
}

// The opacity is a CSS variable: the HUD root carries it inline and the
// document root repeats it, so the teleported panels (boost, abilities,
// mystery, dialogs) inherit the same value as the main panel.
const hudStyleVars = computed(() => ({
  '--kl-hud-opacity': String(clampOpacity(hudPrefs.opacity)),
}))
const opacityPercent = computed(() => Math.round(clampOpacity(hudPrefs.opacity) * 100))
const abilitiesPosClass = computed(() => `kl-abilities-${normalizeAbilityPos(hudPrefs.abilitiesPos)}`)

function applyHudOpacity() {
  const value = clampOpacity(hudPrefs.opacity)
  try {
    if (typeof document !== 'undefined' && document.documentElement) {
      document.documentElement.style.setProperty('--kl-hud-opacity', String(value))
    }
  } catch (err) {
    // The document can be unavailable while the UI reloads.
  }
}

function loadHudPrefs() {
  try {
    const raw = window.localStorage.getItem(HUD_PREFS_KEY)
    if (!raw) return
    const data = JSON.parse(raw)
    if (!data || typeof data !== 'object') return
    for (const key of ['showLeaderboard', 'showBoost', 'showMusic', 'showOverlays', 'compact', 'nativeMarkers']) {
      if (typeof data[key] === 'boolean') hudPrefs[key] = data[key]
    }
    if (data.scale === 100 || data.scale === 120) hudPrefs.scale = data.scale
    else hudPrefs.scale = 100
    if (data.lang === 'en' || data.lang === 'ru') hudPrefs.lang = data.lang
    else hudPrefs.lang = ''
    // A corrupted or hand-edited value must not break the HUD: the opacity is
    // clamped into the supported range and the position falls back to center.
    if (data.opacity !== undefined && data.opacity !== null) hudPrefs.opacity = clampOpacity(data.opacity)
    if (data.abilitiesPos !== undefined && data.abilitiesPos !== null) {
      hudPrefs.abilitiesPos = normalizeAbilityPos(data.abilitiesPos)
    }
  } catch (err) {
    // localStorage may be unavailable; the defaults still work in-session.
  }
}

function saveHudPrefs() {
  try {
    window.localStorage.setItem(HUD_PREFS_KEY, JSON.stringify({
      showLeaderboard: hudPrefs.showLeaderboard,
      showBoost: hudPrefs.showBoost,
      showMusic: hudPrefs.showMusic,
      showOverlays: hudPrefs.showOverlays,
      compact: hudPrefs.compact,
      nativeMarkers: hudPrefs.nativeMarkers,
      scale: hudPrefs.scale,
      lang: hudPrefs.lang,
      opacity: clampOpacity(hudPrefs.opacity),
      abilitiesPos: normalizeAbilityPos(hudPrefs.abilitiesPos),
    }))
  } catch (err) {
    // Non-persistent session; nothing to do.
  }
}

function pushLanguageToLua(origin) {
  // modScript defines a no-op stub, so this is safe while Lua is still loading.
  const value = hudPrefs.lang === 'ru' || hudPrefs.lang === 'en' ? hudPrefs.lang : ''
  // "init" marks the preference restored from localStorage at mount; Lua keeps
  // a newer `/ke ru|en` typed before this app existed instead of overwriting it.
  const suffix = origin === 'init' ? ", 'init'" : ''
  engineLua(`ke_uiSetLanguage('${value}'${suffix})`)
}

function pushMarkersToLua() {
  // Native BeamNG checkpoint/finish visuals. modScript keeps a no-op stub, so
  // this is safe while the Lua extension is still loading.
  engineLua(`ke_uiSetMarkers(${hudPrefs.nativeMarkers ? 1 : 0})`)
}

function setToggle(key) {
  hudPrefs[key] = !hudPrefs[key]
  saveHudPrefs()
  if (key === 'nativeMarkers') pushMarkersToLua()
}

function setScale(value) {
  if (HUD_SCALES.indexOf(value) < 0) return
  hudPrefs.scale = value
  saveHudPrefs()
}

function setLang(value) {
  hudPrefs.lang = (value === 'en' || value === 'ru') ? value : ''
  saveHudPrefs()
  pushLanguageToLua()
}

// The slider hands over a percentage; the preference stores the fraction.
function onOpacityInput(event) {
  const raw = Number(event && event.target ? event.target.value : NaN)
  if (!Number.isFinite(raw)) return
  setOpacity(raw / 100)
}

function setOpacity(value) {
  const next = clampOpacity(value)
  if (next === hudPrefs.opacity) return
  hudPrefs.opacity = next
  saveHudPrefs()
  applyHudOpacity()
}

function setAbilitiesPos(value) {
  const next = normalizeAbilityPos(value)
  if (next === hudPrefs.abilitiesPos) return
  hudPrefs.abilitiesPos = next
  saveHudPrefs()
}

function askResetHudPrefs() {
  resetArmed.value = true
}

function cancelResetHudPrefs() {
  resetArmed.value = false
}

function resetHudPrefs() {
  resetArmed.value = false
  Object.assign(hudPrefs, HUD_PREFS_DEFAULTS)
  saveHudPrefs()
  pushLanguageToLua()
  pushMarkersToLua()
  applyHudOpacity()
}

// Any change of the stored opacity (slider, reset, restored preference) has to
// reach the CSS variable of the teleported panels as well.
watch(() => hudPrefs.opacity, () => {
  applyHudOpacity()
})

function setSettingsOpen(value) {
  settingsOpen.value = value === true
  if (!settingsOpen.value) resetArmed.value = false
  // Keep Lua's /ke toggle in sync when the panel is closed with the X or Esc;
  // otherwise the next /ke would need two presses.
  engineLua(`ke_uiSettingsState(${settingsOpen.value})`)
}

function toggleSettings() {
  setSettingsOpen(!settingsOpen.value)
}

function closeSettings() {
  setSettingsOpen(false)
}

function applyLanguage(payload) {
  if (payload === null || payload === undefined) return
  const data = typeof payload === 'string' ? { lang: payload } : payload
  if (typeof data !== 'object') return
  // `server_lang` is the raw ke_language value. Falling back to the effective
  // `lang` would leak a local override into the server default and break AUTO.
  const source = data.server_lang !== undefined && data.server_lang !== null
    ? data.server_lang
    : data.lang
  const next = String(source || 'en').toLowerCase()
  serverLang.value = next === 'ru' ? 'ru' : 'en'
}

// Server module handshake replayed on mount and pushed on ke_modules. Off
// closes the settings popover and ignores commands for hidden panels.
function applyModuleState(payload) {
  if (!payload || typeof payload !== 'object') return modulesHud.value
  const raw = payload.hud
  if (raw === false || raw === 0 || raw === '0' || raw === 'false') modulesHud.value = false
  else if (raw === true || raw === 1 || raw === '1' || raw === 'true') modulesHud.value = true
  const rawMissions = payload.missions
  if (rawMissions === false || rawMissions === 0 || rawMissions === '0' || rawMissions === 'false') modulesMissions.value = false
  else if (rawMissions === true || rawMissions === 1 || rawMissions === '1' || rawMissions === 'true') modulesMissions.value = true
  if (!modulesHud.value) {
    settingsOpen.value = false
    resetArmed.value = false
  }
  return modulesHud.value
}

// `/ke` and friends arrive from the Lua client as one action.
function applyUiCommand(payload) {
  if (!payload || typeof payload !== 'object') return
  const action = String(payload.action || '')
  if (!modulesHud.value && action !== 'lang') return
  if (action === 'open') setSettingsOpen(true)
  else if (action === 'close') setSettingsOpen(false)
  else if (action === 'toggle') setSettingsOpen(!settingsOpen.value)
  else if (action === 'compact') {
    hudPrefs.compact = !hudPrefs.compact
    saveHudPrefs()
  } else if (action === 'reset') {
    resetHudPrefs()
    setSettingsOpen(false)
  } else if (action === 'lang') {
    setLang(payload.lang)
  }
}

// The extension finished loading after this HUD mounted: the early
// ke_uiSetLanguage/ke_uiHudReady calls hit modScript's no-op stubs. Re-send the
// local choice and ask Lua for the server language. The queued /ke subcommands
// are drained by ke_uiHudReady exactly once; this event never replays them.
function applyUiSync() {
  pushLanguageToLua('init')
  engineLua('ke_uiHudReady()')
}

function localizeModeLabel(value) {
  const text = String(value || '')
  if (text === 'ДЕРБИ' || text === 'DERBY') return t('ДЕРБИ', 'DERBY')
  if (text === 'ЗАЕЗД' || text === 'RACE') return t('ЗАЕЗД', 'RACE')
  return text
}

function luaBool(value) {
  return value === true || value === 1 || value === '1' || value === 'true'
}

function engineLua(command, callback) {
  try {
    bridgeApi.engineLua(command, callback)
  } catch (err) {
    // The interface can be unavailable while the UI is reloading.
  }
}

function toNumber(value, fallback = 0) {
  const n = Number(value)
  return Number.isFinite(n) ? n : fallback
}

  return { HUD_PREFS_KEY, HUD_OPACITY_MIN, HUD_OPACITY_MAX, HUD_OPACITY_DEFAULT,
    HUD_OPACITY_STEPS, HUD_SCALES, ABILITY_POSITIONS, ABILITY_POSITION_DEFAULT, HUD_PREFS_DEFAULTS,
    SCREENS, hudScreen, hudScreenLabel, switchScreen, setScreen, prevScreen, nextScreen,
    hudPrefs, serverLang, modulesHud, modulesMissions, settingsOpen, resetArmed, isCompact, lang, t, clampOpacity, normalizeAbilityPos,
    hudStyleVars, opacityPercent, abilitiesPosClass, applyHudOpacity, loadHudPrefs,
    saveHudPrefs, pushLanguageToLua, pushMarkersToLua, setToggle, setScale, setLang,
    onOpacityInput, setOpacity, setAbilitiesPos, askResetHudPrefs, cancelResetHudPrefs,
    resetHudPrefs, setSettingsOpen, toggleSettings,
    closeSettings, applyLanguage, applyModuleState, applyUiCommand, applyUiSync, localizeModeLabel, luaBool,
    engineLua, toNumber }
}
