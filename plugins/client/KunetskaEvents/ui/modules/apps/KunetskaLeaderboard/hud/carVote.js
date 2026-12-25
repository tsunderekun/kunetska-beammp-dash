import { computed, ref } from 'vue'
import { normalizeCarPickModels, cleanCarPickModel, carPickPreviewCandidates, carPickModelsSignature } from './carPick.js'

export function createCarVote(core) {
  const { engineLua, toNumber } = core

// Race car vote, pushed by Lua through KunetskaCarVote as
// { show, seq, round, maxRounds, seconds, blind, voted, total, myVote,
//   counts: { [index]: count }, models: [{ model, name, config, hp, weight,
//   drive, trans, top, accel, torque, induction, preview }] }.
// Everyone sees the same cards; the vote can be changed until the deadline.
// The server owns the round, the live counts and sends hide when it closes;
// a local timer is the fallback.
const carVoteOpen = ref(false)
const carVoteSeq = ref('')
const carVoteRound = ref(1)
const carVoteMaxRounds = ref(1)
const carVoteSeconds = ref(0)
const carVoteDuration = ref(0)
const carVoteModels = ref([])
const carVoteBlind = ref(false)
const carVoteVoted = ref(0)
const carVoteTotal = ref(0)
const carVoteMyVote = ref('')
const carVoteCounts = ref([])
const carVoteImageAttempts = ref({})
let carVoteTimer = null

const carVoteBarPct = computed(() => {
  const duration = carVoteDuration.value
  if (!duration || duration <= 0) return 0
  return Math.max(0, Math.min(1, carVoteSeconds.value / duration))
})
const carVoteBarPercent = computed(() => Math.round(carVoteBarPct.value * 100))
// Desktop grid: up to 3 columns (3x3 = 9 visible cards, the rest scroll).
const carVoteGridCols = computed(() => Math.max(1, Math.min(3, carVoteModels.value.length || 1)))
const carVoteLeaderCount = computed(() => {
  if (carVoteBlind.value) return 0
  let top = 0
  for (const value of carVoteCounts.value) {
    if (value > top) top = value
  }
  return top
})

function clearCarVoteTimer() {
  if (!carVoteTimer) return
  clearInterval(carVoteTimer)
  carVoteTimer = null
}

function hideCarVote() {
  clearCarVoteTimer()
  carVoteOpen.value = false
  carVoteSeq.value = ''
  carVoteRound.value = 1
  carVoteMaxRounds.value = 1
  carVoteSeconds.value = 0
  carVoteDuration.value = 0
  carVoteModels.value = []
  carVoteBlind.value = false
  carVoteVoted.value = 0
  carVoteTotal.value = 0
  carVoteMyVote.value = ''
  carVoteCounts.value = []
  carVoteImageAttempts.value = {}
}

function clampCarVoteInt(value, min, max) {
  const n = Math.round(toNumber(value, min))
  return Math.max(min, Math.min(max, n))
}

// Counts arrive keyed by 1-based card index; JSON may turn a contiguous Lua
// table into a 0-based JS array, so support both shapes.
function normalizeCarVoteCounts(raw, length) {
  const out = new Array(length).fill(0)
  if (!raw || typeof raw !== 'object') return out
  const isArray = Array.isArray(raw)
  for (let i = 0; i < length; i++) {
    const value = isArray
      ? raw[i]
      : (raw[i + 1] !== undefined ? raw[i + 1] : raw[String(i + 1)])
    out[i] = Math.max(0, Math.min(999, Math.round(toNumber(value, 0))))
  }
  return out
}

function carVoteImageKey(item) {
  return `${carVoteSeq.value}|${item.model}|${item.config}|${item.preview}`
}

function carVoteImageSrc(item) {
  if (!item) return ''
  const list = carPickPreviewCandidates(item)
  if (!list.length) return ''
  const attempt = carVoteImageAttempts.value[carVoteImageKey(item)] || 0
  return list[attempt] || ''
}

function carVoteImageError(item) {
  if (!item) return
  const list = carPickPreviewCandidates(item)
  const key = carVoteImageKey(item)
  const attempt = carVoteImageAttempts.value[key] || 0
  if (attempt >= list.length) return
  carVoteImageAttempts.value = { ...carVoteImageAttempts.value, [key]: attempt + 1 }
}

function carVoteCount(index) {
  const counts = carVoteCounts.value
  const value = Array.isArray(counts) ? counts[index] : 0
  return Number.isFinite(value) ? value : 0
}

function carVoteIsLeader(index) {
  if (carVoteBlind.value) return false
  const top = carVoteLeaderCount.value
  return top > 0 && carVoteCount(index) === top
}

function applyCarVote(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideCarVote()
    return
  }
  const seq = String(payload.seq ?? '').trim()
  const seconds = Math.max(0, Math.min(120, Math.round(toNumber(payload.seconds, 0))))
  const models = normalizeCarPickModels(payload.models)
  if (!/^[A-Za-z0-9_.-]+$/.test(seq) || seq === '-1' || seconds <= 0 || !models.length) {
    hideCarVote()
    return
  }
  const round = clampCarVoteInt(payload.round, 1, 99)
  const maxRounds = Math.max(round, clampCarVoteInt(payload.maxRounds, 1, 99))
  const blind = payload.blind === true || payload.blind === 1 || payload.blind === '1'
  const total = clampCarVoteInt(payload.total, 0, 999)
  const voted = Math.max(0, Math.min(total, clampCarVoteInt(payload.voted, 0, 999)))
  const rawMyVote = cleanCarPickModel(payload.myVote)
  const myVote = rawMyVote && models.some((item) => item.model === rawMyVote) ? rawMyVote : ''
  const sameSeq = carVoteSeq.value === seq
  if (!sameSeq) {
    carVoteSeq.value = seq
    carVoteDuration.value = seconds
    carVoteImageAttempts.value = {}
    carVoteMyVote.value = ''
  } else if (seconds > carVoteDuration.value) {
    carVoteDuration.value = seconds
  }
  // Same seq/round/models: keep the rendered card array and only refresh the
  // live counters, vote state and countdown. A new round or model list
  // rebuilds the cards as before.
  const reuseModels = sameSeq && carVoteRound.value === round
    && carVoteModels.value.length === models.length
    && carPickModelsSignature(carVoteModels.value) === carPickModelsSignature(models)
  carVoteRound.value = round
  carVoteMaxRounds.value = maxRounds
  carVoteBlind.value = blind
  carVoteVoted.value = voted
  carVoteTotal.value = total
  carVoteMyVote.value = myVote
  carVoteCounts.value = normalizeCarVoteCounts(payload.counts, models.length)
  if (!reuseModels) carVoteModels.value = models
  carVoteSeconds.value = seconds
  carVoteOpen.value = true
  // Keep the running 1 s tick: a new packet only refreshes the remaining
  // seconds, so we do not restart the interval with the same cadence.
  if (!carVoteTimer) {
    carVoteTimer = setInterval(() => {
      if (carVoteSeconds.value <= 1) {
        hideCarVote()
        return
      }
      carVoteSeconds.value -= 1
    }, 1000)
  }
}

function applyVoteAck(seq, chosen, ok) {
  if (!carVoteOpen.value || carVoteSeq.value !== seq) return
  if (!(ok === true || ok === 1 || ok === 'true' || ok === '1')) return
  if (!carVoteModels.value.some((item) => item.model === chosen)) return
  carVoteMyVote.value = chosen
}

function voteCar(model) {
  if (!carVoteOpen.value) return
  const seq = carVoteSeq.value
  const chosen = cleanCarPickModel(model)
  if (!chosen) return
  if (!carVoteModels.value.some((item) => item.model === chosen)) return
  // Escape quotes/backslashes so engineLua stays one parseable Lua statement.
  const escaped = chosen.replace(/\\/g, '\\\\').replace(/'/g, "\\'")
  // Do not highlight optimistically: ke_vote_car returns true only when Lua
  // actually sent the vote. A rejected/stale click returns false and the next
  // server show carries the authoritative myVote.
  engineLua(`ke_vote_car('${escaped}')`, (ok) => {
    applyVoteAck(seq, chosen, ok)
  })
}

function carVoteKeydown(event, index) {
  if (!carVoteOpen.value) return
  const list = carVoteModels.value
  if (!list.length) return
  let next = null
  if (event.key === 'ArrowDown' || event.key === 'ArrowRight') next = (index + 1) % list.length
  else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') next = (index - 1 + list.length) % list.length
  else if (event.key === 'Home') next = 0
  else if (event.key === 'End') next = list.length - 1
  if (next === null) return
  event.preventDefault()
  const parent = event.currentTarget ? event.currentTarget.parentElement : null
  const options = parent ? parent.querySelectorAll('[role="option"]') : []
  if (options[next]) {
    try { options[next].focus() } catch (err) {}
  }
}

  return { carVoteOpen, carVoteSeq, carVoteRound, carVoteMaxRounds, carVoteSeconds,
    carVoteDuration, carVoteModels, carVoteBlind, carVoteVoted, carVoteTotal,
    carVoteMyVote, carVoteCounts, carVoteImageAttempts, carVoteBarPct,
    carVoteBarPercent, carVoteGridCols, carVoteLeaderCount, carVoteTimer,
    clearCarVoteTimer, hideCarVote, normalizeCarVoteCounts, carVoteImageSrc,
    carVoteImageError, carVoteCount, carVoteIsLeader,
    applyCarVote, voteCar, carVoteKeydown }
}
