import { computed, ref } from 'vue'

export function createReady(core) {
  const { engineLua, toNumber } = core

// Ready-check before the start, pushed by Lua through KunetskaReadyCheck as
// { show, race_id, seconds, ready, total, required }. The countdown is local;
// the vote is only a mirror of the latest click, the server owns the result.
const readyOpen = ref(false)
const readyRaceId = ref('')
const readySeconds = ref(0)
const readyDuration = ref(0)
const readyCount = ref(0)
const readyTotal = ref(0)
const readyRequired = ref(0)
const readyVote = ref(null)
// 0..1 scale factor; the bar animates with transform: scaleX() instead of width.
const readyBarPct = computed(() => {
  const duration = readyDuration.value
  if (!duration || duration <= 0) return 0
  return Math.max(0, Math.min(1, readySeconds.value / duration))
})
const readyBarPercent = computed(() => Math.round(readyBarPct.value * 100))
// "Нужно ещё X" vs "Можно стартовать": the server still owns the final start.
const readyRemaining = computed(() => Math.max(0, readyRequired.value - readyCount.value))
const readyReached = computed(() => readyRequired.value > 0 && readyCount.value >= readyRequired.value)

let readyTimer = null

/* ===== Ready-check before the start ===== */
// Payload from Lua: { show, race_id, seconds, ready, total, required }.
// A new race_id resets the local vote; counter updates keep it. The local
// countdown only informs the player — the server excludes late voters and
// starts or cancels the race on its own deadline.
function clearReadyTimer() {
  if (!readyTimer) return
  clearInterval(readyTimer)
  readyTimer = null
}

function hideReadyCheck() {
  clearReadyTimer()
  readyOpen.value = false
  readySeconds.value = 0
}

function voteReady(vote) {
  const id = String(readyRaceId.value || '').trim()
  // A stale click after the window closed must not reach the server. Race ids
  // look like "1797186278-1", so only "-1"/empty/non-token values are dropped.
  if (!/^[A-Za-z0-9_.-]+$/.test(id) || id === '-1') {
    hideReadyCheck()
    return
  }
  const value = vote === 1 ? 1 : 0
  readyVote.value = value
  // modScript defines a no-op stub, so this is safe while Lua is still loading.
  engineLua(`ke_ready_vote('${id}|${value}')`)
}

function applyReadyCheck(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideReadyCheck()
    return
  }
  const raceId = String(payload.race_id ?? '').trim()
  const total = Math.max(0, Math.round(toNumber(payload.total, 0)))
  const required = Math.max(0, Math.round(toNumber(payload.required, 0)))
  const seconds = Math.max(0, Math.round(toNumber(payload.seconds, 0)))
  // Cancelled payloads, disabled checks and an expired timer all close it.
  // race_id is "<epoch>-<counter>", not a bare number.
  if (!/^[A-Za-z0-9_.-]+$/.test(raceId) || raceId === '-1'
      || total <= 0 || required <= 0 || seconds <= 0) {
    hideReadyCheck()
    return
  }
  if (raceId !== readyRaceId.value) {
    // A genuinely new race: drop the previous vote and bar length.
    readyRaceId.value = raceId
    readyVote.value = null
    readyDuration.value = seconds
  } else if (seconds > readyDuration.value) {
    readyDuration.value = seconds
  }
  readySeconds.value = seconds
  readyCount.value = Math.max(0, Math.min(total, Math.round(toNumber(payload.ready, 0))))
  readyTotal.value = total
  readyRequired.value = required

  // Re-arm on every counter packet so the on-screen timer follows the server
  // deadline instead of drifting with the local clock.
  clearReadyTimer()
  readyTimer = setInterval(() => {
    if (readySeconds.value <= 1) {
      // Server owns the outcome (start with ready players or cancel); the HUD
      // just stops showing the prompt once the window is over.
      hideReadyCheck()
      return
    }
    readySeconds.value -= 1
  }, 1000)
  readyOpen.value = true
}

  return { readyOpen, readyRaceId, readySeconds, readyDuration, readyCount, readyTotal,
    readyRequired, readyVote, readyBarPct, readyBarPercent, readyRemaining, readyReached,
    readyTimer, clearReadyTimer, hideReadyCheck, voteReady, applyReadyCheck }
}
