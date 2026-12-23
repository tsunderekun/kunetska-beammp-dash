import { ref, computed } from 'vue'

export function createState(core) {
  const { t, toNumber } = core

const mode = ref('race')
const phase = ref('idle')
const elapsed = ref(0)
const players = ref([])
const recoverCooldown = ref(0)

const intro = ref(null)
const introVisible = ref(false)

const countdown = ref('')
const countdownVisible = ref(false)
const resultVisible = ref(false)

// Current race format, pushed by Lua through KunetskaRaceFormat. Empty means
// no format arrived or the payload was unknown: the header chip stays hidden.
const raceFormat = ref('')

// Race track name, pushed by Lua through KunetskaRaceTrack (or carried by the
// intro/standings payloads). Empty means the race has no cached track name.
const trackName = ref('')

const isDerby = computed(() => mode.value === 'derby')
const rowModeClass = computed(() => (isDerby.value ? 'derby' : 'race'))

const modeLabel = computed(() => (isDerby.value ? t('ДЕРБИ', 'DERBY') : t('ЗАЕЗД', 'RACE')))
// Keys are the payload with separators stripped (heat_final -> heatfinal), so
// "heat final", "figure-8" and the canonical forms all resolve to one label.
const FORMAT_LABELS = {
  sprint: ['СПРИНТ', 'SPRINT'],
  heatfinal: ['ХИТ+ФИНАЛ', 'HEAT+FINAL'],
  drag: ['ДРАГ', 'DRAG'],
  rally: ['РАЛЛИ', 'RALLY'],
  ring: ['КОЛЬЦО', 'RING'],
  derby: ['ДЕРБИ', 'DERBY'],
}
const formatLabel = computed(() => {
  const entry = FORMAT_LABELS[raceFormat.value]
  return entry ? t(entry[0], entry[1]) : ''
})
// Header title merges mode and format into one tag (derby format already
// equals the derby mode); the phase sits next to it, so the header never reads
// "RACE RACING".
const headerTitle = computed(() => formatLabel.value || modeLabel.value)
const phaseLabel = computed(() => {
  switch (phase.value) {
    case 'countdown': return t('СТАРТ', 'START')
    case 'racing': return t('В ГОНКЕ', 'LIVE')
    case 'intermission': return t('ПАУЗА', 'PAUSE')
    case 'finished': return t('ФИНИШ', 'FINISH')
    case 'idle': return t('ОЖИДАНИЕ', 'WAITING')
    default: return String(phase.value || '').toUpperCase()
  }
})
const emptyLabel = computed(() => {
  if (phase.value === 'countdown') return t('Старт...', 'Starting...')
  if (phase.value === 'racing') return t('Нет данных о пилотах', 'No driver data')
  if (phase.value === 'intermission') return t('Пауза перед финалом', 'Break before the final')
  if (phase.value === 'finished') return t('Заезд завершён', 'Race finished')
  return t('Ожидание заезда', 'Waiting for a race')
})
// Proposal is a lobby action: only between races, never during start/race.
const proposeVisible = computed(() => phase.value === 'idle' || phase.value === 'finished')

const isCountdownGo = computed(() => String(countdown.value).toUpperCase() === 'GO')
// Drag hint under the big countdown. Only drag gets it: the header chip
// already carries the other formats, and the label stays off the GO frame.
const dragCountdown = computed(() => raceFormat.value === 'drag' && !isCountdownGo.value)
const resultFooter = computed(() => {
  if (phase.value === 'finished') return t('Все финишировали', 'Everyone finished')
  if (!players.value.length) return t('Ожидание результатов…', 'Waiting for results…')
  const done = players.value.filter(p => p.finished || p.disq).length
  return t(`Ожидание остальных пилотов… (${done}/${players.value.length})`,
    `Waiting for other drivers… (${done}/${players.value.length})`)
})

function normalizePlayer(raw, index) {
  const entry = raw && typeof raw === 'object' ? raw : {}
  const name = String(entry.name ?? '')
  const place = Math.trunc(toNumber(entry.place, 0))
  return {
    key: `${place}-${index}-${name}`,
    place,
    name,
    score: toNumber(entry.score, 0),
    dist: entry.dist === null || entry.dist === undefined || entry.dist === '' ? null : toNumber(entry.dist, null),
    finished: entry.finished === true,
    disq: entry.disq === true,
    damage: toNumber(entry.damage, 0),
    timePoints: toNumber(entry.time_points ?? entry.time, 0),
    repair: toNumber(entry.repair, 0),
    penalty: toNumber(entry.penalty, 0),
    finishTime: toNumber(entry.finish_time, 0),
  }
}

/* ===== Race format label ===== */
// Payload from Lua: { format, label }. format is one of sprint|heat_final|drag|
// rally|ring|derby; an unknown value clears the chip instead of showing it.
function applyRaceFormat(payload) {
  const raw = payload && typeof payload === 'object' ? payload.format : payload
  const key = String(raw || '').toLowerCase().replace(/[^a-z0-9]/g, '')
  raceFormat.value = Object.prototype.hasOwnProperty.call(FORMAT_LABELS, key) ? key : ''
}

/* ===== Race track name ===== */
// Payload from Lua: { name } or a plain string. Trim, collapse spaces, cap at
// 80 characters; an empty value hides the name everywhere.
function applyRaceTrack(payload) {
  const raw = payload && typeof payload === 'object' ? payload.name : payload
  const text = String(raw ?? '')
    .replace(/[|\r\n]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 80)
  trackName.value = text
}

function fmtTime(sec) {
  const total = Math.max(0, Math.trunc(toNumber(sec, 0)))
  const m = Math.floor(total / 60)
  const s = total % 60
  return `${m}:${String(s).padStart(2, '0')}`
}

function fmtDist(dist) {
  if (dist === null || !Number.isFinite(dist)) return '—'
  if (dist >= 1000) return `${(dist / 1000).toFixed(1)} ${t('км', 'km')}`
  return `${Math.round(dist)} ${t('м', 'm')}`
}

function fmtScore(value) {
  return String(Math.round(toNumber(value, 0)))
}

function fmtPenalty(value) {
  const pen = Math.round(toNumber(value, 0))
  if (pen > 0) return `+${pen}`
  if (pen < 0) return String(pen)
  return '—'
}

function rowClass(p) {
  const classes = []
  if (p.disq) classes.push('kl-disq')
  else if (p.finished) classes.push('kl-finished')
  if (!p.disq && p.place >= 1 && p.place <= 3) classes.push(`kl-top-${p.place}`)
  return classes
}

  return { mode, phase, elapsed, players, recoverCooldown, intro, introVisible, countdown,
    countdownVisible, resultVisible, raceFormat, trackName, isDerby, rowModeClass, modeLabel,
    FORMAT_LABELS, formatLabel, headerTitle, phaseLabel, emptyLabel, proposeVisible, isCountdownGo,
    dragCountdown, resultFooter, normalizePlayer, applyRaceFormat, applyRaceTrack, fmtTime, fmtDist, fmtScore,
    fmtPenalty, rowClass }
}
