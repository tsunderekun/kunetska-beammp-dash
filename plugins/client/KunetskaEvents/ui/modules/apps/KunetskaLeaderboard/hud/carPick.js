import { computed, ref } from 'vue'

const CAR_PICK_PREVIEW_RE = /^[^|~;"'\\\u0000-\u001f]+$/
const CAR_PICK_MODEL_RE = /[|~;'"\\\u0000-\u001f]/

function clampCarPickNumber(value, min, max) {
  const n = Number(value)
  if (!Number.isFinite(n)) return 0
  return Math.max(min, Math.min(max, n))
}

function roundCarPickStat(value, digits) {
  const factor = 10 ** digits
  return Math.round(value * factor) / factor
}

function cleanCarPickText(value, maxLen) {
  const text = String(value ?? '')
    .replace(/[\u0000-\u001f]+/g, ' ')
    .replace(/[|~;]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return text.slice(0, maxLen)
}

export function cleanCarPickModel(value) {
  const model = String(value ?? '').trim().slice(0, 64)
  if (!model || CAR_PICK_MODEL_RE.test(model)) return ''
  return model
}

// Forza-style power class, 1:1 with the dashboard (app-events.js powerClassOf)
// and the client Lua intro (POWER_CLASSES): D<=100, C<=200, B<=300, A<=500,
// S1<=700, S2<=900, X>900 hp. Unknown or zero hp has no class badge.
export function carPickPowerClass(hp) {
  const n = Number(hp)
  if (!Number.isFinite(n) || n <= 0) return null
  if (n <= 100) return { key: 'd', label: 'D' }
  if (n <= 200) return { key: 'c', label: 'C' }
  if (n <= 300) return { key: 'b', label: 'B' }
  if (n <= 500) return { key: 'a', label: 'A' }
  if (n <= 700) return { key: 's1', label: 'S1' }
  if (n <= 900) return { key: 's2', label: 'S2' }
  return { key: 'x', label: 'X' }
}

// Stable card identity for live updates on the same seq: a vote packet with
// the same models only refreshes counters/seconds instead of rebuilding the
// card list.
export function carPickModelsSignature(models) {
  return (Array.isArray(models) ? models : [])
    .map((item) => `${item.model}|${item.config}|${item.preview}`)
    .join('~')
}

// The server already strips |~; and newlines; stay defensive anyway. Models
// with control characters or separators are dropped, texts are clamped and
// numeric stats are parsed with finite/range checks.
export function normalizeCarPickModels(raw) {
  if (!Array.isArray(raw)) return []
  const out = []
  const seen = {}
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue
    const model = cleanCarPickModel(entry.model)
    if (!model || seen[model]) continue
    seen[model] = true
    let name = cleanCarPickText(entry.name, 80)
    if (!name) name = model
    const config = cleanCarPickText(entry.config, 120)
    const previewRaw = String(entry.preview ?? '').trim().slice(0, 160)
    const preview = previewRaw && CAR_PICK_PREVIEW_RE.test(previewRaw)
      && !previewRaw.includes('..') ? previewRaw : ''
    out.push({
      model,
      name,
      config,
      hp: roundCarPickStat(clampCarPickNumber(entry.hp, 0, 20000), 0),
      weight: roundCarPickStat(clampCarPickNumber(entry.weight, 0, 100000), 0),
      drive: cleanCarPickText(entry.drive, 24),
      trans: cleanCarPickText(entry.trans, 24),
      top: roundCarPickStat(clampCarPickNumber(entry.top, 0, 1000), 0),
      accel: roundCarPickStat(clampCarPickNumber(entry.accel, 0, 120), 1),
      torque: roundCarPickStat(clampCarPickNumber(entry.torque, 0, 50000), 0),
      induction: cleanCarPickText(entry.induction, 32),
      preview,
    })
  }
  return out
}

export function carPickPathVariants(raw) {
  const path = String(raw || '').trim()
  if (!path) return []
  // Same approach as music.js: try the VFS path as given, then the
  // leading-slash and local://local forms so a different mount still works.
  const list = [path]
  if (path.charAt(0) !== '/') list.push('/' + path)
  if (!path.startsWith('local://')) {
    list.push(path.charAt(0) === '/' ? `local://local${path}` : `local://local/${path}`)
  }
  return list
}

export function carPickPreviewCandidates(item) {
  const out = []
  const seen = {}
  const add = (raw) => {
    for (const candidate of carPickPathVariants(raw)) {
      if (!candidate || seen[candidate]) continue
      seen[candidate] = true
      out.push(candidate)
    }
  }
  if (item.preview) add(item.preview)
  if (item.config) {
    const model = encodeURIComponent(item.model)
    const config = encodeURIComponent(item.config)
    add(`/vehicles/${model}/${config}.jpg`)
  }
  add(`/vehicles/${encodeURIComponent(item.model)}/default.jpg`)
  return out
}

export function carPickCardLabel(item) {
  if (!item) return ''
  const parts = [item.name]
  if (item.config && item.config !== item.name) parts.push(item.config)
  return parts.join(' — ')
}

export function createCarPick(core) {
  const { engineLua, toNumber } = core

// Player car pick before the start, pushed by Lua through KunetskaCarPick as
// { show, seq, seconds, acting, turnName, baseHp, windowPct,
//   models: [{ model, name, config, hp, weight, drive, trans, top, accel,
//              torque, induction, preview }], sent?, model? }.
// The server owns the pick window and sends hide when it closes; the HUD
// sends one choice through ke_send_car and waits for hide (a local timer is
// the fallback).
const carPickOpen = ref(false)
const carPickSeq = ref('')
const carPickSeconds = ref(0)
const carPickDuration = ref(0)
const carPickModels = ref([])
const carPickActing = ref(false)
const carPickTurnName = ref('')
const carPickBaseHp = ref(0)
const carPickWindowPct = ref(0)
const carPickSent = ref(false)
const carPickChosen = ref('')
const carPickImageAttempts = ref({})
let carPickTimer = null

const carPickBarPct = computed(() => {
  const duration = carPickDuration.value
  if (!duration || duration <= 0) return 0
  return Math.max(0, Math.min(1, carPickSeconds.value / duration))
})
const carPickBarPercent = computed(() => Math.round(carPickBarPct.value * 100))
const carPickCanPick = computed(() => carPickOpen.value && carPickActing.value && !carPickSent.value)
const carPickHpWindow = computed(() => carPickBaseHp.value > 0 && carPickWindowPct.value > 0)
const carPickHpMin = computed(() => (carPickHpWindow.value
  ? Math.max(0, Math.round(carPickBaseHp.value * (1 - carPickWindowPct.value / 100)))
  : 0))
const carPickHpMax = computed(() => (carPickHpWindow.value
  ? Math.max(0, Math.round(carPickBaseHp.value * (1 + carPickWindowPct.value / 100)))
  : 0))
// Desktop grid: up to 3 columns (3x3 = 9 visible cards, the rest scroll);
// fewer cars shrink the panel instead of leaving empty cells.
const carPickGridCols = computed(() => Math.max(1, Math.min(3, carPickModels.value.length || 1)))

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
  carPickActing.value = false
  carPickTurnName.value = ''
  carPickBaseHp.value = 0
  carPickWindowPct.value = 0
  carPickSent.value = false
  carPickChosen.value = ''
  carPickImageAttempts.value = {}
}

function carPickImageKey(item) {
  return `${carPickSeq.value}|${item.model}|${item.config}|${item.preview}`
}

function carPickImageSrc(item) {
  if (!item) return ''
  const list = carPickPreviewCandidates(item)
  if (!list.length) return ''
  const attempt = carPickImageAttempts.value[carPickImageKey(item)] || 0
  return list[attempt] || ''
}

function carPickImageError(item) {
  if (!item) return
  const list = carPickPreviewCandidates(item)
  const key = carPickImageKey(item)
  const attempt = carPickImageAttempts.value[key] || 0
  if (attempt >= list.length) return
  carPickImageAttempts.value = { ...carPickImageAttempts.value, [key]: attempt + 1 }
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
  const acting = payload.acting === true || payload.acting === 1 || payload.acting === '1'
  const turnName = cleanCarPickText(payload.turnName, 80)
  const baseHp = roundCarPickStat(clampCarPickNumber(payload.baseHp, 0, 20000), 1)
  const windowPct = roundCarPickStat(clampCarPickNumber(payload.windowPct, 0, 100), 1)
  const sameSeq = carPickSeq.value === seq
  if (!sameSeq) {
    carPickSeq.value = seq
    carPickSent.value = false
    carPickChosen.value = ''
    carPickDuration.value = seconds
    carPickImageAttempts.value = {}
  } else if (seconds > carPickDuration.value) {
    carPickDuration.value = seconds
  }
  // A same-seq update (turn change / narrowed list) keeps a sent choice;
  // only a new seq resets it.
  if (payload.sent === true && typeof payload.model === 'string') {
    const chosen = cleanCarPickModel(payload.model)
    if (chosen) {
      carPickSent.value = true
      carPickChosen.value = chosen
    }
  }
  carPickActing.value = acting
  carPickTurnName.value = turnName
  carPickBaseHp.value = baseHp
  carPickWindowPct.value = windowPct
  // Reuse the previous card array when seq and the rendered fields match, so
  // the same-seq update does not rebuild every card and preview image.
  const reuseModels = sameSeq
    && carPickModels.value.length === models.length
    && carPickModelsSignature(carPickModels.value) === carPickModelsSignature(models)
  if (!reuseModels) carPickModels.value = models
  carPickSeconds.value = seconds
  carPickOpen.value = true
  // Keep the running 1 s tick: a new packet only refreshes the remaining
  // seconds, so we do not restart the interval with the same cadence.
  if (!carPickTimer) {
    carPickTimer = setInterval(() => {
      if (carPickSeconds.value <= 1) {
        hideCarPick()
        return
      }
      carPickSeconds.value -= 1
    }, 1000)
  }
}

function pickCar(model) {
  if (!carPickOpen.value || !carPickActing.value || carPickSent.value) return
  const chosen = cleanCarPickModel(model)
  if (!chosen) return
  if (!carPickModels.value.some((item) => item.model === chosen)) return
  // Escape quotes/backslashes so engineLua stays one parseable Lua statement.
  const escaped = chosen.replace(/\\/g, '\\\\').replace(/'/g, "\\'")
  carPickChosen.value = chosen
  carPickSent.value = true
  // modScript defines a no-op stub while the extension is still loading.
  engineLua(`ke_send_car('${escaped}')`)
}

function carPickKeydown(event, index) {
  if (!carPickOpen.value || !carPickActing.value || carPickSent.value) return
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
    carPickActing, carPickTurnName, carPickBaseHp, carPickWindowPct,
    carPickSent, carPickChosen, carPickImageAttempts, carPickBarPct, carPickBarPercent,
    carPickCanPick, carPickHpWindow, carPickHpMin, carPickHpMax, carPickGridCols,
    carPickTimer, clearCarPickTimer, hideCarPick, normalizeCarPickModels,
    carPickPathVariants, carPickPreviewCandidates, carPickImageSrc, carPickImageError,
    carPickCardLabel, carPickPowerClass, carPickModelsSignature,
    applyCarPick, pickCar, carPickKeydown }
}
