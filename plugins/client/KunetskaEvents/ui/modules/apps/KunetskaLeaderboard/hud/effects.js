import { computed, ref } from 'vue'

export function createEffects(core) {
  const { engineLua } = core

const rouletteVisible = ref(false)
const rouletteStage = ref(0)
const rouletteDone = ref(false)
const rouletteModel = ref('')
const rouletteConfig = ref('')
const rouletteColor = ref('#ff6600')

const mysteryVisible = ref(false)
const mysteryLabel = ref('???')
const mysteryDurationMs = ref(5000)
const mysteryRunId = ref(0)

let rouletteInterval = null
let rouletteHideTimer = null
let rouletteTimeouts = []
let rouletteGen = 0
let rouletteActiveKey = ''
let rouletteLastKey = ''
let rouletteLastAt = 0
let mysteryCycleTimer = null
let mysteryHideTimer = null
let mysteryTimeouts = []
let mysteryGen = 0

const rouletteColorLabel = computed(() => String(rouletteColor.value || '').toUpperCase())

/* ===== Pre-race roulette: model → config → colour ===== */
// Twelve vivid colours for the colour reel. The final colour is appended when
// it is not already part of this palette so the reel can settle on it.
const ROULETTE_COLORS = [
  '#ff6600', '#ff4d6d', '#ffa64d', '#37d67a',
  '#9b5de5', '#00c2a8', '#ff7a00', '#e63946',
  '#4cc9f0', '#f72585', '#b5e61d', '#ff8533',
]

// The Lua client re-sends the same roulette payload ~0.8 s after the first
// send as a safety net. A matching key is ignored for this long.
const ROULETTE_REPLAY_MS = 10000

function normalizeRouletteColor(value) {
  const text = typeof value === 'string' ? value.trim() : ''
  const withHash = /^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(text)
  const withoutHash = /^([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(text)
  if (withHash) return text.toLowerCase()
  if (withoutHash) return `#${text}`.toLowerCase()
  return '#ff6600'
}

function rouletteItems(list, finalValue) {
  const finalText = finalValue === null || finalValue === undefined ? '' : String(finalValue)
  const items = []
  if (Array.isArray(list)) {
    for (const entry of list) {
      if (entry === null || entry === undefined) continue
      const text = String(entry)
      if (text === '') continue
      items.push(text)
    }
  }
  if (!items.length) {
    items.push(finalText)
  } else if (finalText !== '' && !items.includes(finalText)) {
    items.push(finalText)
  }
  return items
}

function rouletteTimings(countdownValue) {
  // Default spin is ~4.7 s (2.0 / 1.5 / 1.2). A short countdown compresses it
  // so the reel always lands well before GO.
  const raw = Number(countdownValue)
  let total
  if (!Number.isFinite(raw) || raw <= 0) {
    total = 4.7
  } else if (raw <= 5) {
    total = 1.0
  } else {
    total = Math.max(1.2, Math.min(4.8, raw - 4))
  }

  const weights = [2.0, 1.5, 1.2]
  const sum = weights.reduce((acc, weight) => acc + weight, 0)
  const millis = total * 1000
  const durations = weights.map(weight => Math.max(160, Math.round(millis * (weight / sum))))
  const gap = total <= 1.05 ? 30 : 60
  return { durations, gap }
}

function clearRouletteTimers() {
  // Bumping the generation invalidates any callback that is still queued.
  rouletteGen += 1
  if (rouletteInterval) {
    clearInterval(rouletteInterval)
    rouletteInterval = null
  }
  if (rouletteHideTimer) {
    clearTimeout(rouletteHideTimer)
    rouletteHideTimer = null
  }
  for (const id of rouletteTimeouts) clearTimeout(id)
  rouletteTimeouts = []
}

function hideRoulette() {
  clearRouletteTimers()
  rouletteVisible.value = false
  rouletteDone.value = false
  notifyRouletteDone()
}

function notifyRouletteDone() {
  // The Lua client spawns the car only after the roulette finishes; this is
  // the acknowledgement. modScript defines a no-op stub if the extension is
  // not loaded, so a direct call is safe and parseable by engineLua.
  engineLua('ke_rouletteDone()')
}

function setRouletteValue(key, value) {
  if (key === 'model') rouletteModel.value = value
  else if (key === 'config') rouletteConfig.value = value
  else if (key === 'color') rouletteColor.value = value
}

function scheduleRoulette(gen, fn, delay) {
  const id = setTimeout(() => {
    const index = rouletteTimeouts.indexOf(id)
    if (index >= 0) rouletteTimeouts.splice(index, 1)
    if (gen !== rouletteGen) return
    fn()
  }, Math.max(0, delay))
  rouletteTimeouts.push(id)
  return id
}

function spinRouletteStage(gen, key, list, finalValue, duration, onSettle) {
  const items = rouletteItems(list, finalValue)
  const finalText = finalValue === null || finalValue === undefined ? '' : String(finalValue)
  const totalDuration = Math.max(160, Math.round(duration))
  let index = 1
  let settled = false

  setRouletteValue(key, items[0])

  // The interval is re-armed with a slower delay near the end, producing a
  // visible slot-machine deceleration before the exact final value lands.
  const armInterval = (delay) => {
    if (settled || gen !== rouletteGen) return
    if (rouletteInterval) clearInterval(rouletteInterval)
    rouletteInterval = setInterval(() => {
      if (settled || gen !== rouletteGen) return
      setRouletteValue(key, items[index % items.length])
      index += 1
    }, delay)
  }

  armInterval(65)

  if (totalDuration > 320) {
    scheduleRoulette(gen, () => armInterval(120), totalDuration * 0.72)
    scheduleRoulette(gen, () => armInterval(190), totalDuration * 0.9)
  } else {
    scheduleRoulette(gen, () => armInterval(140), totalDuration * 0.7)
  }

  scheduleRoulette(gen, () => {
    if (settled || gen !== rouletteGen) return
    settled = true
    if (rouletteInterval) {
      clearInterval(rouletteInterval)
      rouletteInterval = null
    }
    setRouletteValue(key, finalText)
    if (onSettle) onSettle()
  }, totalDuration)
}

function applyRoulette(payload) {
  if (payload === 'hide') {
    hideRoulette()
    resetRouletteReplayState()
    return
  }
  if (!payload || typeof payload !== 'object') return
  if (payload.show === false) {
    hideRoulette()
    resetRouletteReplayState()
    return
  }

  const modelFinal = payload.model === null || payload.model === undefined ? '' : String(payload.model)
  const configFinal = payload.config === null || payload.config === undefined ? '' : String(payload.config)
  const colorFinal = normalizeRouletteColor(payload.color)
  const countdownKey = payload.countdown === null || payload.countdown === undefined ? '' : String(payload.countdown)
  const key = `${modelFinal}|${configFinal}|${colorFinal}|${countdownKey}`

  // The Lua client re-sends the same payload once (~0.8 s later). Ignore it
  // while the reel is on screen or shortly after it already played. A new
  // prepare clears rouletteLastKey in applyStandings, so a genuinely new race
  // plays again even when its values happen to be identical.
  const now = Date.now()
  if (rouletteVisible.value && rouletteActiveKey === key) return
  if (rouletteLastKey === key && now - rouletteLastAt < ROULETTE_REPLAY_MS) return

  // A new roulette always cancels the previous one and every pending timer.
  clearRouletteTimers()
  const gen = rouletteGen
  rouletteActiveKey = key
  rouletteLastKey = key
  rouletteLastAt = now

  const models = Array.isArray(payload.models) ? payload.models : []
  const configs = Array.isArray(payload.configs) ? payload.configs : []
  const colors = ROULETTE_COLORS.slice()
  if (!colors.includes(colorFinal)) colors.push(colorFinal)

  rouletteModel.value = rouletteItems(models, modelFinal)[0] || '—'
  rouletteConfig.value = rouletteItems(configs, configFinal)[0] || '—'
  rouletteColor.value = colors[0]
  rouletteStage.value = 0
  rouletteDone.value = false
  rouletteVisible.value = true

  const { durations, gap } = rouletteTimings(payload.countdown)
  const [modelDuration, configDuration, colorDuration] = durations

  spinRouletteStage(gen, 'model', models, modelFinal, modelDuration, () => {
    if (gen !== rouletteGen) return
    rouletteStage.value = 1
    scheduleRoulette(gen, () => {
      if (gen !== rouletteGen) return
      spinRouletteStage(gen, 'config', configs, configFinal, configDuration, () => {
        if (gen !== rouletteGen) return
        rouletteStage.value = 2
        scheduleRoulette(gen, () => {
          if (gen !== rouletteGen) return
          spinRouletteStage(gen, 'color', colors, colorFinal, colorDuration, () => {
            if (gen !== rouletteGen) return
            rouletteStage.value = 3
            rouletteDone.value = true
            notifyRouletteDone()
            rouletteHideTimer = setTimeout(() => {
              rouletteHideTimer = null
              if (gen !== rouletteGen) return
              rouletteVisible.value = false
            }, 400)
          })
        }, gap)
      })
    }, gap)
  })
}

/* ===== Mystery ("???") sphere: corner reel only ===== */
// The reel shows generic labels; the actual effect is revealed afterwards by
// the existing toast, so nothing here may leak the real outcome.
// The reel must never announce the outcome: the actual effect is applied and
// toasted by Lua after the sound finishes.
const MYSTERY_LABELS = ['???']
const MYSTERY_DEFAULT_MS = 5000

function clearMysteryTimers() {
  // Bumping the generation invalidates any callback that is still queued.
  mysteryGen += 1
  if (mysteryCycleTimer) {
    clearInterval(mysteryCycleTimer)
    mysteryCycleTimer = null
  }
  if (mysteryHideTimer) {
    clearTimeout(mysteryHideTimer)
    mysteryHideTimer = null
  }
  for (const id of mysteryTimeouts) clearTimeout(id)
  mysteryTimeouts = []
}

function hideMystery() {
  clearMysteryTimers()
  mysteryVisible.value = false
}

function scheduleMystery(gen, fn, delay) {
  const id = setTimeout(() => {
    const index = mysteryTimeouts.indexOf(id)
    if (index >= 0) mysteryTimeouts.splice(index, 1)
    if (gen !== mysteryGen) return
    fn()
  }, Math.max(0, delay))
  mysteryTimeouts.push(id)
  return id
}

function applyMystery(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideMystery()
    return
  }

  // A fresh show cancels the previous reel, every pending timer and the old
  // progress bar, so repeated payloads never stack.
  clearMysteryTimers()
  const gen = mysteryGen
  const rawDuration = Number(payload.duration)
  const durationMs = Number.isFinite(rawDuration) && rawDuration > 0
    ? Math.max(800, Math.min(60000, Math.round(rawDuration * 1000)))
    : MYSTERY_DEFAULT_MS

  let index = 0
  mysteryLabel.value = MYSTERY_LABELS[0]
  mysteryDurationMs.value = durationMs
  mysteryRunId.value += 1
  mysteryVisible.value = true

  // The reel shows generic labels; the actual outcome is revealed later by
  // Lua. With a single label there is nothing to cycle, so skip the idle
  // interval and its deceleration timers entirely.
  if (MYSTERY_LABELS.length > 1) {
    const armCycle = (delay) => {
      if (gen !== mysteryGen) return
      if (mysteryCycleTimer) clearInterval(mysteryCycleTimer)
      mysteryCycleTimer = setInterval(() => {
        if (gen !== mysteryGen) return
        index += 1
        mysteryLabel.value = MYSTERY_LABELS[index % MYSTERY_LABELS.length]
      }, delay)
    }
    armCycle(85)
    if (durationMs > 1600) {
      scheduleMystery(gen, () => armCycle(140), durationMs * 0.7)
    }
    if (durationMs > 3000) {
      scheduleMystery(gen, () => armCycle(220), durationMs * 0.88)
    }
  }

  mysteryHideTimer = setTimeout(() => {
    mysteryHideTimer = null
    if (gen !== mysteryGen) return
    hideMystery()
  }, durationMs)
}

function resetRouletteReplayState() {
  rouletteLastKey = ''
  rouletteActiveKey = ''
}

  return { rouletteVisible, rouletteStage, rouletteDone, rouletteModel, rouletteConfig,
    rouletteColor, mysteryVisible, mysteryLabel, mysteryDurationMs, mysteryRunId,
    rouletteInterval, rouletteHideTimer, rouletteTimeouts, rouletteGen, rouletteActiveKey,
    rouletteLastKey, rouletteLastAt, mysteryCycleTimer, mysteryHideTimer, mysteryTimeouts,
    mysteryGen, rouletteColorLabel, ROULETTE_COLORS, ROULETTE_REPLAY_MS, normalizeRouletteColor,
    rouletteItems, rouletteTimings, clearRouletteTimers, hideRoulette, notifyRouletteDone,
    setRouletteValue, scheduleRoulette, spinRouletteStage, applyRoulette, MYSTERY_LABELS,
    MYSTERY_DEFAULT_MS, clearMysteryTimers, hideMystery, scheduleMystery, applyMystery,
    resetRouletteReplayState }
}
