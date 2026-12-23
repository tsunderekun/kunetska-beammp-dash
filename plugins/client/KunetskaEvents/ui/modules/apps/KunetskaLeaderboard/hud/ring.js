import { computed, ref } from 'vue'

export function createRing(core, state) {
  const { t, toNumber } = core
  const { phase } = state

// Ring format HUD, pushed by Lua through KunetskaRing as
// { show, lap, total, lap_time, last_lap, best_lap, finished, running }.
// The HUD owns only the local lap clock; Lua/server own lap and best times.
const ringVisible = ref(false)
const ringLap = ref(1)
const ringTotal = ref(3)
const ringLastLap = ref(null)
const ringBestLap = ref(null)
const ringFinished = ref(false)
const ringRunning = ref(false)
const ringNow = ref(0)
const ringPanelVisible = computed(() => ringVisible.value
  && (phase.value === 'racing' || phase.value === 'finished'))
const ringTimeValue = computed(() => ringNow.value)
// Static label: the running lap clock is intentionally left out, otherwise the
// root HUD would re-render 10 times a second just to refresh the aria-label.
const ringAriaLabel = computed(() => {
  const best = ringBestLap.value !== null ? fmtLapTime(ringBestLap.value) : '—'
  const last = ringLastLap.value !== null ? `, последний круг ${fmtLapTime(ringLastLap.value)}` : ''
  const lastEn = ringLastLap.value !== null ? `, last lap ${fmtLapTime(ringLastLap.value)}` : ''
  return t(
    `Круг ${ringLap.value}/${ringTotal.value}, лучший круг ${best}${last}`,
    `Lap ${ringLap.value}/${ringTotal.value}, best lap ${best}${lastEn}`)
})

let ringTimer = null
let ringStartedAt = 0

/* ===== Ring format HUD ===== */
function ringNowSec() {
  if (typeof performance !== 'undefined' && typeof performance.now === 'function') {
    return performance.now() / 1000
  }
  return Date.now() / 1000
}

// Lap clock format: m:ss.s (one decimal, like a stopwatch).
function fmtLapTime(sec) {
  if (sec === null || sec === undefined || sec === '') return '—'
  const value = Number(sec)
  if (!Number.isFinite(value)) return '—'
  const clamped = Math.max(0, value)
  const m = Math.floor(clamped / 60)
  const s = Math.floor(clamped % 60)
  const tenth = Math.floor((clamped * 10) % 10)
  return `${m}:${String(s).padStart(2, '0')}.${tenth}`
}

function clearRingTimer() {
  if (!ringTimer) return
  clearInterval(ringTimer)
  ringTimer = null
}

function hideRing() {
  clearRingTimer()
  ringVisible.value = false
  ringLap.value = 1
  ringTotal.value = 3
  ringLastLap.value = null
  ringBestLap.value = null
  ringFinished.value = false
  ringRunning.value = false
  ringNow.value = 0
  ringStartedAt = 0
}

function startRingTimer() {
  if (ringTimer) return
  ringTimer = setInterval(() => {
    if (!ringVisible.value || !ringRunning.value || ringFinished.value) return
    ringNow.value = Math.max(0, ringNowSec() - ringStartedAt)
  }, 100)
}

function ringLapValue(value) {
  if (value === null || value === undefined || value === '') return null
  const n = Number(value)
  if (!Number.isFinite(n) || n <= 0) return null
  return n
}

function applyRing(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideRing()
    return
  }
  const total = Math.max(2, Math.min(5, Math.round(toNumber(payload.total, 3))))
  const lap = Math.max(1, Math.min(total, Math.round(toNumber(payload.lap, 1))))
  const finished = payload.finished === true
  const running = payload.running === undefined ? !finished : payload.running === true
  ringVisible.value = true
  ringTotal.value = total
  ringLap.value = lap
  ringFinished.value = finished
  ringLastLap.value = ringLapValue(payload.last_lap)
  ringBestLap.value = ringLapValue(payload.best_lap)
  ringRunning.value = running && !finished
  if (finished) {
    // Final lap: freeze the clock on the lap time Lua submitted.
    const finalTime = Math.max(0, toNumber(payload.lap_time, ringLastLap.value ?? 0))
    ringNow.value = finalTime
    ringStartedAt = 0
    clearRingTimer()
    return
  }
  if (ringRunning.value) {
    // New lap or GO: restart the local stopwatch; last_lap/best_lap stay.
    ringStartedAt = ringNowSec()
    ringNow.value = Math.max(0, toNumber(payload.lap_time, 0))
    startRingTimer()
  } else {
    // Prepare/countdown: panel hidden by ringPanelVisible, clock at zero.
    clearRingTimer()
    ringStartedAt = 0
    ringNow.value = 0
  }
}

function hideRingIfActive() {
  if (ringVisible.value || ringTimer) hideRing()
}

  return { ringVisible, ringLap, ringTotal, ringLastLap, ringBestLap, ringFinished, ringRunning,
    ringNow, ringPanelVisible, ringTimeValue, ringAriaLabel, ringTimer, ringStartedAt,
    ringNowSec, fmtLapTime, clearRingTimer, hideRing, startRingTimer, ringLapValue, applyRing,
    hideRingIfActive }
}
