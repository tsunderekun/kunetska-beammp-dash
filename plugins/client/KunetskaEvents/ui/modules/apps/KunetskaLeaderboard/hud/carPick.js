import { computed, ref } from 'vue'

export function createCarPick(core) {
  const { engineLua, toNumber } = core

// Player car pick before the start, pushed by Lua through KunetskaCarPick as
// { show, seq, seconds, models: [{ model, name }] }. The server owns the
// window and sends hide when it closes; the HUD sends one choice through
// ke_send_car and waits for hide (a local timer is the fallback).
const carPickOpen = ref(false)
const carPickSeq = ref('')
const carPickSeconds = ref(0)
const carPickDuration = ref(0)
const carPickModels = ref([])
const carPickSent = ref(false)
const carPickChosen = ref('')
let carPickTimer = null

const carPickBarPct = computed(() => {
  const duration = carPickDuration.value
  if (!duration || duration <= 0) return 0
  return Math.max(0, Math.min(1, carPickSeconds.value / duration))
})
const carPickBarPercent = computed(() => Math.round(carPickBarPct.value * 100))

function clearCarPickTimer() {
  if (!carPickTimer) return
  clearInterval(carPickTimer)
  carPickTimer = null
}

function hideCarPick() {
  clearCarPickTimer()
  carPickOpen.value = false
  carPickSeq.value = ''
  carPickSeconds.value = 0
  carPickDuration.value = 0
  carPickModels.value = []
  carPickSent.value = false
  carPickChosen.value = ''
}

// The server already strips |~; and newlines; stay defensive anyway. Models
// with control characters or separators are dropped, names are plain text.
function normalizeCarPickModels(raw) {
  if (!Array.isArray(raw)) return []
  const out = []
  const seen = {}
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue
    const model = String(entry.model ?? '').trim().slice(0, 64)
    if (!model || /[|~;'"\\\u0000-\u001f]/.test(model) || seen[model]) continue
    seen[model] = true
    let name = String(entry.name ?? '')
      .replace(/[|\r\n]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 80)
    if (!name) name = model
    out.push({ model, name })
  }
  return out
}

function applyCarPick(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideCarPick()
    return
  }
  const seq = String(payload.seq ?? '').trim()
  const seconds = Math.max(0, Math.min(120, Math.round(toNumber(payload.seconds, 0))))
  const models = normalizeCarPickModels(payload.models)
  if (!/^[A-Za-z0-9_.-]+$/.test(seq) || seq === '-1' || seconds <= 0 || !models.length) {
    hideCarPick()
    return
  }
  if (carPickSeq.value !== seq) {
    carPickSeq.value = seq
    carPickSent.value = false
    carPickChosen.value = ''
    carPickDuration.value = seconds
  } else if (seconds > carPickDuration.value) {
    carPickDuration.value = seconds
  }
  if (payload.sent === true && typeof payload.model === 'string') {
    const chosen = payload.model.trim()
    if (models.some((item) => item.model === chosen)) {
      carPickSent.value = true
      carPickChosen.value = chosen
    }
  }
  carPickModels.value = models
  carPickSeconds.value = seconds
  carPickOpen.value = true
  // Re-arm on every server packet so the countdown follows the deadline.
  clearCarPickTimer()
  carPickTimer = setInterval(() => {
    if (carPickSeconds.value <= 1) {
      hideCarPick()
      return
    }
    carPickSeconds.value -= 1
  }, 1000)
}

function pickCar(model) {
  if (!carPickOpen.value || carPickSent.value) return
  const chosen = String(model ?? '').trim()
  if (!carPickModels.value.some((item) => item.model === chosen)) return
  // Escape quotes/backslashes so engineLua stays one parseable Lua statement.
  const escaped = chosen.replace(/\\/g, '\\\\').replace(/'/g, "\\'")
  carPickChosen.value = chosen
  carPickSent.value = true
  // modScript defines a no-op stub while the extension is still loading.
  engineLua(`ke_send_car('${escaped}')`)
}

function carPickKeydown(event, index) {
  const list = carPickModels.value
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

  return { carPickOpen, carPickSeq, carPickSeconds, carPickDuration, carPickModels,
    carPickSent, carPickChosen, carPickBarPct, carPickBarPercent, carPickTimer,
    clearCarPickTimer, hideCarPick, normalizeCarPickModels, applyCarPick, pickCar,
    carPickKeydown }
}
