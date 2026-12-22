export function createResult(state, effects, lobby) {
  const { phase, resultVisible } = state
  const { hideMystery, mysteryVisible } = effects
  const { closeDuelOverlays, duelPickerOpen, duelWaitingOpen, duelInviteOpen } = lobby

let resultTimer = null
// Whether the local player's finish result is meant to stay available; set by
// KunetskaRaceResult and cleared by keepalive/stop/prepare events.
let resultActive = false

/* ===== Full-screen result overlay lifecycle ===== */
// Normal reading window, final-table window and a long safety net for a race
// that keeps running long after the local player crossed the line.
const RESULT_AUTOHIDE_MS = 12000
const RESULT_FINISH_MS = 8000
const RESULT_SAFETY_MS = 60000

function clearResultTimer() {
  if (!resultTimer) return
  clearTimeout(resultTimer)
  resultTimer = null
}

function armResultAutoHide(ms, holdWhileRacing = false) {
  clearResultTimer()
  resultTimer = setTimeout(() => {
    resultTimer = null
    if (holdWhileRacing && resultActive && resultVisible.value && phase.value === 'racing') {
      // The local player finished but the race goes on: keep the standings
      // up and re-arm the safety net instead of hiding under a live race.
      armResultAutoHide(RESULT_SAFETY_MS, true)
      return
    }
    resultVisible.value = false
  }, ms)
}

function dismissResult() {
  resultActive = false
  resultVisible.value = false
  clearResultTimer()
}

function applyResult(payload) {
  if (!payload || typeof payload !== 'object') return
  const show = payload.show !== false
  resultVisible.value = show
  resultActive = show
  clearResultTimer()
  if (!show) {
    // ke_prepare/ke_stop send show=false; the mystery reel must not outlive
    // the race either.
    if (mysteryVisible.value) hideMystery()
    if (duelPickerOpen.value || duelWaitingOpen.value || duelInviteOpen.value) closeDuelOverlays()
    return
  }
  if (phase.value === 'racing') {
    // Local finish while the race is still running: stay visible (60 s safety
    // net, re-armed while the phase is still "racing").
    armResultAutoHide(RESULT_SAFETY_MS, true)
  } else if (phase.value === 'finished') {
    armResultAutoHide(RESULT_FINISH_MS, false)
  } else {
    // Detached/stopped result keeps the previous 12 s behaviour and is the
    // final backstop if the next event is lost (duel stop, disconnect).
    armResultAutoHide(RESULT_AUTOHIDE_MS, false)
  }
}

function isResultActive() {
  return resultActive
}

  return { resultTimer, resultActive, RESULT_AUTOHIDE_MS, RESULT_FINISH_MS, RESULT_SAFETY_MS,
    clearResultTimer, armResultAutoHide, dismissResult, applyResult, isResultActive }
}
