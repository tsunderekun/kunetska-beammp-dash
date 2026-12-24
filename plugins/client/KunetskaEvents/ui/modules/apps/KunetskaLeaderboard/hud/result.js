import { computed, ref } from 'vue'

export function createResult(core, state, effects, lobby) {
  const { engineLua, toNumber } = core
  const { phase, resultVisible } = state
  const { hideMystery, mysteryVisible } = effects
  const { closeDuelOverlays, duelPickerOpen, duelWaitingOpen, duelInviteOpen } = lobby

let resultTimer = null
// Whether the local player's finish result is meant to stay available; set by
// KunetskaRaceResult and cleared by keepalive/stop/prepare events.
const resultActive = ref(false)
// Hover/focus on the results panel pauses the auto-hide timer.
let resultPaused = false

/* ===== Track rating vote (KunetskaTrackVote) ===== */
// show|race_id|seconds opens the row in the results footer; hide (or expiry)
// closes it. The server owns the window; until hide the player can change the
// choice, and the active vote also keeps the "Results" reopen button available
// for players who DNF/DQ and never got the finish result event.
const trackVoteActive = ref(false)
const trackVoteRaceId = ref('')
const trackVoteChoice = ref(null)
let trackVoteTimer = null

/* ===== Full-screen result overlay lifecycle ===== */
// Normal reading window, final-table window and a long safety net for a race
// that keeps running long after the local player crossed the line.
const RESULT_AUTOHIDE_MS = 12000
const RESULT_FINISH_MS = 8000
const RESULT_SAFETY_MS = 60000

// The results were auto-hidden but the race result is still active: the
// header can offer a way back to the table. An active track vote keeps that
// door open too (DNF/DQ never receive KunetskaRaceResult(show=true)).
const resultReopenVisible = computed(() => (resultActive.value || trackVoteActive.value) && !resultVisible.value)

function clearResultTimer() {
  if (!resultTimer) return
  clearTimeout(resultTimer)
  resultTimer = null
}

function clearTrackVoteTimer() {
  if (!trackVoteTimer) return
  clearTimeout(trackVoteTimer)
  trackVoteTimer = null
}

function hideTrackVote() {
  clearTrackVoteTimer()
  trackVoteActive.value = false
  trackVoteRaceId.value = ''
  trackVoteChoice.value = null
}

function normalizeTrackVote(value) {
  if (value === 1 || value === '1') return 1
  if (value === -1 || value === '-1') return -1
  if (value === 0 || value === '0') return 0
  return null
}

function applyTrackVote(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideTrackVote()
    return
  }
  const raceId = String(payload.race_id || '').trim().slice(0, 80)
  const seconds = Math.max(0, Math.min(600, Math.round(toNumber(payload.seconds, 0))))
  if (!raceId || raceId === '-1' || seconds <= 0) {
    hideTrackVote()
    return
  }
  if (trackVoteRaceId.value !== raceId) {
    trackVoteChoice.value = null
  }
  const wireVote = normalizeTrackVote(payload.vote)
  if (wireVote !== null) trackVoteChoice.value = wireVote
  trackVoteRaceId.value = raceId
  trackVoteActive.value = true
  clearTrackVoteTimer()
  // Local fallback: the server sends hide, but the row must not outlive the
  // advertised window if that packet is lost.
  trackVoteTimer = setTimeout(() => {
    trackVoteTimer = null
    hideTrackVote()
  }, seconds * 1000)
}

function voteTrack(vote) {
  const value = normalizeTrackVote(vote)
  if (value === null || !trackVoteActive.value || !trackVoteRaceId.value) return
  trackVoteChoice.value = value
  engineLua(`ke_vote_track(${value})`)
}

function armResultAutoHide(ms, holdWhileRacing = false) {
  clearResultTimer()
  if (resultPaused || !resultVisible.value) return
  resultTimer = setTimeout(() => {
    resultTimer = null
    if (holdWhileRacing && resultActive.value && resultVisible.value && phase.value === 'racing') {
      // The local player finished but the race goes on: keep the standings
      // up and re-arm the safety net instead of hiding under a live race.
      armResultAutoHide(RESULT_SAFETY_MS, true)
      return
    }
    resultVisible.value = false
  }, ms)
}

function armResultForPhase() {
  if (phase.value === 'racing') armResultAutoHide(RESULT_SAFETY_MS, true)
  else if (phase.value === 'finished') armResultAutoHide(RESULT_FINISH_MS, false)
  else armResultAutoHide(RESULT_AUTOHIDE_MS, false)
}

function pauseResultAutoHide() {
  if (!resultVisible.value) return
  resultPaused = true
  clearResultTimer()
}

function resumeResultAutoHide() {
  if (!resultPaused) return
  resultPaused = false
  if (!resultVisible.value || !resultActive.value) return
  armResultForPhase()
}

function reopenResult() {
  if (!resultActive.value && !trackVoteActive.value) return
  resultPaused = false
  resultVisible.value = true
  armResultForPhase()
}

function dismissResult() {
  resultActive.value = false
  resultPaused = false
  resultVisible.value = false
  clearResultTimer()
}

function applyResult(payload) {
  if (!payload || typeof payload !== 'object') return
  const show = payload.show !== false
  resultVisible.value = show
  resultActive.value = show
  resultPaused = false
  clearResultTimer()
  if (!show) {
    // ke_prepare/ke_stop send show=false; the mystery reel must not outlive
    // the race either. Track vote is independent: the server may open it right
    // after stop/prepare ordering, so only KunetskaTrackVote(hide) clears it.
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
  return resultActive.value
}

  return { resultTimer, resultActive, resultReopenVisible, RESULT_AUTOHIDE_MS,
    RESULT_FINISH_MS, RESULT_SAFETY_MS, clearResultTimer,
    trackVoteActive, trackVoteRaceId, trackVoteChoice, clearTrackVoteTimer,
    hideTrackVote, applyTrackVote, voteTrack,
    armResultAutoHide, pauseResultAutoHide, resumeResultAutoHide, reopenResult,
    dismissResult, applyResult, isResultActive }
}
