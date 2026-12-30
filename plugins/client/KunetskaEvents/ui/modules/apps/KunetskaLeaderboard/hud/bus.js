import { computed, ref } from 'vue'

const BUS_TIMEOUT_MS = 4000, DEFAULT_CAPACITY = 40
const STOP_STATES = ['passed', 'active', 'future', 'missed']
const STOP_LABELS = { passed: ['Пройдена', 'Passed'], active: ['Текущая', 'Current'], future: ['Впереди', 'Ahead'], missed: ['Пропущена', 'Missed'] }
const PENALTY_LABELS = { damage: ['Урон', 'Damage'], harsh: ['Резкое вождение', 'Harsh driving'], late: ['Опоздание', 'Late'], late_pickup: ['Поздняя подача', 'Late pickup'], wait: ['Ожидание', 'Waiting'] }
const RESULT_REASONS = {
  completed: ['Рейс завершён', 'Trip completed'],
  cancelled: ['Рейс отменён', 'Trip cancelled'],
  canceled: ['Рейс отменён', 'Trip cancelled'],
  abandoned: ['Рейс отменён', 'Trip cancelled'],
  failed: ['Рейс не выполнен', 'Trip failed'],
  timeout: ['Время вышло', 'Time is up'],
  wait_timeout: ['Клиент не дождался', 'Client waited too long'],
  bus_disabled: ['Автобус повреждён', 'Bus damaged'],
  load_timeout: ['Погрузка/выгрузка затянулась', 'Loading/unloading timed out'],
  no_show: ['Пассажир не пришёл', 'Passenger no-show'],
  passenger_left: ['Пассажир ушёл', 'Passenger left'],
}
const RESULT_NEUTRAL = ['Рейс завершён', 'Trip finished']
const RESULT_FAIL = new Set(['failed', 'abandoned', 'cancelled', 'canceled', 'timeout', 'wait_timeout', 'bus_disabled', 'load_timeout', 'no_show', 'passenger_left'])
const ERROR_LABELS = {
  no_vehicle: ['Сядьте в автобус', 'Get into a bus'],
  wrong_class: ['Нужен автобус или фургон', 'A bus or van is required'],
  no_model: ['Нужен автобус или фургон', 'A bus or van is required'],
  class_unknown: ['Нужен автобус или фургон', 'A bus or van is required'],
  not_enough_pois: ['На карте недостаточно остановок для маршрута', 'Not enough stops on the map for a route'],
  no_graph_no_pois: ['На карте нет дорожной сети и подходящих остановок', 'No road network or suitable stops on the map'],
  route_failed: ['Не удалось построить маршрут. Попробуйте ещё раз', 'Could not build the route. Try again'],
  route_limit: ['Слишком много маршрутов за поиск. Попробуйте ещё раз', 'Too many routes in one search. Try again'],
  offer_expired: ['Предложение истекло. Найдите новый рейс', 'The offer has expired. Find a new trip'],
  already_active: ['Рейс уже активен', 'A trip is already active'],
  duel_active: ['Автобус недоступен во время дуэли', 'Bus work is unavailable during a duel'],
  race_active: ['Автобус недоступен во время заезда', 'Bus work is unavailable during a race'],
  invalid_power: ['Неподходящая мощность двигателя для автобуса', 'Invalid engine power for the bus'],
  no_position: ['Не удалось определить позицию автомобиля', 'Could not determine the vehicle position'],
  invalid_format: ['Неизвестный тип рейса', 'Unknown trip type'],
  start_failed: ['Не удалось начать рейс', 'Could not start the trip'],
  route_invalid: ['Не удалось построить маршрут', 'Could not build the route'],
  offer_invalid: ['Предложение недоступно', 'The offer is no longer available'],
  not_browsing: ['Поиск маршрута не активен', 'Route search is not active'],
  skip_invalid: ['Нельзя пропустить эту остановку', 'This stop cannot be skipped'],
  no_continuation: ['Продолжение смены недоступно', 'No shift continuation is available'],
  continuation_invalid: ['Продолжение смены недоступно', 'The shift continuation is invalid'],
  continuation_expired: ['Время на продолжение смены истекло', 'The continuation offer has expired'],
  shift_limit: ['Достигнут лимит рейсов за смену', 'Shift trip limit reached'],
  map_changed: ['Карта изменилась — маршрут недоступен', 'The map changed — the route is no longer available'],
  not_found: ['Маршрут или рейс не найден', 'Route or trip not found'],
  stage: ['Действие недоступно на этом этапе', 'Action is unavailable at this stage'],
  trips: ['Недопустимое число рейсов смены', 'Invalid shift trip count'],
  timeout: ['Время вышло', 'Time is up'],
  server_timeout: ['Сервер не ответил — повторите действие', 'Server did not respond — try again'],
}

const num = (value, fallback = 0) => { const n = Number(value); return Number.isFinite(n) ? n : fallback }
const clampInt = (value, min, max, fallback = 0) => Math.max(min, Math.min(max, Math.round(num(value, fallback))))
const clean = value => String(value == null ? '' : value).trim()
const hasOwn = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key)
function formatTimer(seconds) {
  const s = Math.max(0, Math.ceil(num(seconds, 0))), mins = Math.floor(s / 60), secs = s % 60
  return `${mins}:${secs < 10 ? '0' : ''}${secs}`
}
const formatMoney = value => String(Math.max(0, Math.round(num(value, 0)))).replace(/\B(?=(\d{3})+(?!\d))/g, ' ')
function parsePenaltyTokens(value) {
  if (value == null || typeof value === 'boolean') return []
  if (Array.isArray(value)) return value.flatMap(item => parsePenaltyTokens(item))
  if (typeof value === 'object') return Object.entries(value).flatMap(([key, item]) => {
    if (/^\d+$/.test(key)) return parsePenaltyTokens(item)
    const amount = typeof item === 'number' ? (Number.isFinite(item) ? String(item) : '') : (typeof item === 'string' ? item.trim() : '')
    return key && amount ? parsePenaltyTokens(`${key}:${amount}`) : []
  })
  const text = String(value).trim()
  if (!text || text === '[object Object]' || text === '[object Array]') return []
  return text.split(';').map(token => token.trim()).filter(Boolean)
}
const parseStopState = value => { const state = String(value == null ? '' : value); return STOP_STATES.includes(state) ? state : '' }
function normalizeStop(raw, i) {
  const src = raw && typeof raw === 'object' ? raw : {}
  const flags = Array.isArray(src.flags) ? src.flags.join(' ') : String(src.flags == null ? '' : src.flags)
  return { id: String(src.id == null ? '' : src.id), index: num(src.index, i + 1), label: String(src.label == null ? (src.name == null ? '' : src.name) : src.label), flags, state: parseStopState(src.state) }
}
function normalizeRoute(raw) {
  if (!raw || typeof raw !== 'object') return null
  const stops = Array.isArray(raw.stops) ? raw.stops.map(normalizeStop) : []
  return {
    id: String(raw.id == null ? '' : raw.id), line_no: String(raw.line_no == null ? '' : raw.line_no),
    route_no: String(raw.route_no == null ? '' : raw.route_no), direction: String(raw.direction == null ? '' : raw.direction),
    terminal: String(raw.terminal == null ? '' : raw.terminal), kind: String(raw.kind || 'linear'),
    reverse: raw.reverse === true, approx: raw.approx === true, via_label: String(raw.via_label == null ? '' : raw.via_label),
    stops_total: Math.max(0, Math.round(num(raw.stops_total, stops.length))), stops,
  }
}
function normalizeOffer(raw) {
  const src = raw && typeof raw === 'object' ? raw : {}
  return {
    offer_id: String(src.offer_id == null ? '' : src.offer_id), line_id: String(src.line_id == null ? '' : src.line_id),
    line_no: String(src.line_no == null ? '' : src.line_no), route_no: String(src.route_no == null ? '' : src.route_no),
    kind: String(src.kind || 'linear'), reverse: src.reverse === true, direction: String(src.direction == null ? '' : src.direction),
    terminal: String(src.terminal == null ? '' : src.terminal), stops_total: Math.max(0, Math.round(num(src.stops_total, 0))),
    distance: Math.max(0, num(src.distance, 0)), eta: Math.max(0, num(src.eta, 0)), fare: Math.max(0, num(src.fare, 0)),
    approx: src.approx === true, first_label: String(src.first_label == null ? '' : src.first_label),
    via_label: String(src.via_label == null ? '' : src.via_label),
  }
}
function normalizeResult(raw) {
  if (!raw || typeof raw !== 'object') return null
  const out = {
    trip_id: String(raw.trip_id == null ? '' : raw.trip_id), line_id: String(raw.line_id == null ? '' : raw.line_id),
    line_no: String(raw.line_no == null ? '' : raw.line_no), route_no: String(raw.route_no == null ? '' : raw.route_no),
    kind: String(raw.kind || 'linear'), reverse: raw.reverse === true, direction: String(raw.direction == null ? '' : raw.direction),
    terminal: String(raw.terminal == null ? '' : raw.terminal), reason: clean(raw.reason),
    score: Math.max(0, Math.round(num(raw.score, 0))), stars: clampInt(raw.stars, 0, 5, 0),
    stops_done: Math.max(0, Math.round(num(raw.stops_done, 0))), stops_total: Math.max(0, Math.round(num(raw.stops_total, 0))),
    passengers: Math.max(0, Math.round(num(raw.passengers, 0))), missed_stops: Math.max(0, Math.round(num(raw.missed_stops, 0))),
    penalties: parsePenaltyTokens(raw.penalties), shift_trips: Math.max(0, Math.round(num(raw.shift_trips, 0))),
    shift_total: Math.max(0, Math.round(num(raw.shift_total, 0))),
  }
  if (raw.time != null) out.time = String(raw.time)
  if (raw.duration != null) out.duration = raw.duration
  if (raw.duration_s != null) out.duration_s = num(raw.duration_s, 0)
  if (raw.elapsed_s != null) out.elapsed_s = num(raw.elapsed_s, 0)
  if (raw.trip_time != null) out.trip_time = raw.trip_time
  return out
}
function normalizeContinuation(raw) {
  if (!raw || typeof raw !== 'object') return null
  return {
    ...normalizeOffer(raw), seconds_left: Math.max(0, Math.ceil(num(raw.seconds_left, 0))),
    shift_trips: Math.max(0, Math.round(num(raw.shift_trips, 0))), shift_total: Math.max(0, Math.round(num(raw.shift_total, 0))),
  }
}
function normalizeShift(raw, result) {
  const src = raw && typeof raw === 'object' ? raw : {}
  let trips = Math.max(0, Math.round(num(src.trips, 0))), total = Math.max(0, Math.round(num(src.total, 0)))
  if (result && (result.shift_trips > 0 || result.shift_total > 0)) { trips = result.shift_trips; total = result.shift_total }
  return { trips, total }
}
function normalizeError(raw) {
  if (raw === null || raw === undefined || raw === false) return null
  if (typeof raw === 'string') { const code = raw.trim(); return code ? { code, detail: '' } : null }
  if (typeof raw !== 'object') return null
  const code = String(raw.code == null ? '' : raw.code).trim(), detail = String(raw.detail == null ? '' : raw.detail)
  return (code || detail) ? { code, detail } : null
}
export function createBus(core) {
  const { engineLua, toNumber, t, modulesMissions } = core
  const moduleDisabled = () => modulesMissions && modulesMissions.value === false
  const n = (value, fallback = 0) => (toNumber ? toNumber(value, fallback) : num(value, fallback))
  const busAvailable = ref(false), busActive = ref(false), busRoute = ref(null)
  const busStopIndex = ref(0), busStopsTotal = ref(0), busPhase = ref('to_stop'), busDoors = ref('closed')
  const busTimer = ref({ kind: 'none', left: 0, limit: 0 })
  const busOnboard = ref(0), busCapacity = ref(0), busDistanceNext = ref(0), busDistanceEnd = ref(0)
  const busStars = ref(0), busScore = ref(0), busPenalties = ref([]), busMissed = ref(0)
  const busOffers = ref([]), busResult = ref(null), busContinuation = ref(null)
  const busShift = ref({ trips: 0, total: 0 }), busError = ref(null), busBrowsing = ref(false)
  const pendingOfferId = ref(''), busBusy = ref(false), busAcceptBusy = ref(false), busCancelBusy = ref(false)
  const pendingOps = {}
  let timeoutGuard = null
  const flagRefs = { start: busBusy, accept: busAcceptBusy, cancel: busCancelBusy }
  const OP_FLAGS = { start: 'start', accept: 'accept', continue: 'accept', cancel: 'cancel', decline: 'cancel', endShift: 'cancel' }
  const busyOn = flag => Object.keys(pendingOps).some(action => OP_FLAGS[action] === flag)
  function finishOp(action) {
    const op = pendingOps[action]
    if (!op) return false
    if (op.timer != null) clearTimeout(op.timer)
    delete pendingOps[action]
    const flag = OP_FLAGS[action]
    if (!busyOn(flag)) flagRefs[flag].value = false
    if (action === 'accept' || action === 'continue' || action === 'decline') pendingOfferId.value = ''
    return true
  }
  function releaseAllOps() {
    for (const action of Object.keys(pendingOps)) {
      const op = pendingOps[action]
      if (op && op.timer != null) clearTimeout(op.timer)
      delete pendingOps[action]
    }
    for (const flag of Object.keys(flagRefs)) flagRefs[flag].value = false
    pendingOfferId.value = ''
  }
  function busSnapshot() {
    const route = busRoute.value, result = busResult.value, cont = busContinuation.value
    return {
      active: busActive.value,
      trip: route ? (route.id || route.route_no || route.line_no || '') : '',
      offers: (busOffers.value || []).map(o => (o && o.offer_id) || '').join(','),
      result: result ? `${result.trip_id || ''}:${result.reason || ''}` : '',
      cont: cont ? (cont.offer_id || '') : '',
    }
  }
  function timeoutConfirmed(guard, payload) {
    const cur = busSnapshot(), base = guard.base
    const idle = !cur.active && cur.offers === '' && cur.result === '' && cur.cont === ''
    if (guard.action === 'start') return cur.offers !== '' || cur.active || cur.result !== '' || payload.browsing === false || payload.browsing === true || payload.searching === true
    if (guard.action === 'accept') return cur.active || cur.result !== '' || idle
    if (guard.action === 'continue') return cur.active !== base.active || (cur.active && cur.trip !== base.trip) || cur.result !== base.result || cur.cont !== base.cont
    if (guard.action === 'decline') return cur.cont !== base.cont
    if (guard.action === 'cancel') return cur.active !== base.active || (base.active && cur.trip !== base.trip) || cur.result !== base.result || (!base.active && !cur.active && cur.result === '' && cur.offers === '' && cur.cont === '')
    if (guard.action === 'endShift') return !cur.active && cur.result === '' && cur.offers === ''
    return false
  }
  function armBusy(action, extra = {}) {
    if (pendingOps[action]) { if (pendingOps[action].timer != null) clearTimeout(pendingOps[action].timer); delete pendingOps[action] }
    busError.value = null
    timeoutGuard = null
    const op = { ...extra, timer: null }
    op.timer = setTimeout(() => {
      if (pendingOps[action] !== op) return
      delete pendingOps[action]
      const flag = OP_FLAGS[action]
      if (!busyOn(flag)) flagRefs[flag].value = false
      if (action === 'start') busBrowsing.value = false
      if (action === 'accept' || action === 'continue' || action === 'decline') pendingOfferId.value = ''
      timeoutGuard = { action, base: busSnapshot() }
      busError.value = { code: 'server_timeout', detail: '' }
    }, BUS_TIMEOUT_MS)
    pendingOps[action] = op
    flagRefs[OP_FLAGS[action]].value = true
  }
  const lineLabel = no => { const value = clean(no); return value ? `№ ${value}` : '' }
  function kindLabel(kind, reverse) {
    if (kind === 'ring') return reverse ? t('Обратное кольцо', 'Reverse ring') : t('Кольцевой', 'Ring')
    if (reverse) return t('Обратный', 'Reverse')
    return t('Линейный', 'Linear')
  }
  function ringTitle(via, reverse) {
    const base = reverse ? t('Обратное кольцо', 'Reverse ring') : t('Кольцевой', 'Ring')
    const value = clean(via)
    return value ? `${base} ${t('через', 'via')} ${value}` : base
  }
  function linearPath(direction, terminal, firstLabel) {
    const dir = clean(direction), term = clean(terminal), first = clean(firstLabel)
    if (dir) {
      if (dir.includes('→')) return dir
      return term && term !== dir ? `${dir} → ${term}` : dir
    }
    if (first && term && first !== term) return `${first} → ${term}`
    return first || term
  }
  function viaFromText(text) {
    const m = clean(text).match(/(?:^|\s)(?:через|via)\s+(.+)$/i)
    return m ? clean(m[1]) : ''
  }
  function offerRouteLabel(offer) {
    if (offer.kind === 'ring') return ringTitle(clean(offer.via_label) || viaFromText(offer.direction), offer.reverse)
    return linearPath(offer.direction, offer.terminal, offer.first_label)
  }
  function formatDistance(value) {
    const d = Math.max(0, Math.round(n(value, 0)))
    return d < 1000 ? `${d} ${t('м', 'm')}` : `${(d / 1000).toFixed(1)} ${t('км', 'km')}`
  }
  function formatApproxDistance(value) {
    const d = Math.max(0, Math.round(n(value, 0)))
    return d < 1000 ? `≈ ${d} ${t('м', 'm')}` : `≈ ${(d / 1000).toFixed(1)} ${t('км', 'km')}`
  }
  function formatOfferEta(seconds) {
    const raw = Math.max(0, n(seconds, 0))
    if (raw <= 0) return ''
    const mins = Math.max(1, Math.round(raw / 60))
    return `≈ ${mins} ${t('мин', 'min')}`
  }
  const formatApproxFare = value => `≈ ${formatMoney(value)} ₽`
  function formatPenaltyToken(token) {
    const raw = String(token == null ? '' : token).trim()
    if (!raw || raw === '[object Object]' || raw === '[object Array]') return ''
    const idx = raw.indexOf(':'), kind = (idx >= 0 ? raw.slice(0, idx) : raw).trim()
    const value = idx >= 0 ? raw.slice(idx + 1).trim() : ''
    if (kind === 'missed_stop' || kind === 'missed_stops') {
      const count = value ? Math.max(1, Math.round(n(value, 1))) : 1
      return t(`Пропущено остановок: ${count}`, `Missed stops: ${count}`)
    }
    if (kind === 'damage' && value && Number.isFinite(Number(value))) {
      const v = Number(value)
      if (v < 1 - 1e-9) return ''
      return `${t('Урон', 'Damage')}: ${Math.round((v + 1e-9) * 100) / 100}`
    }
    const entry = hasOwn(PENALTY_LABELS, kind) ? PENALTY_LABELS[kind] : null
    if (!entry) return raw
    const label = t(entry[0], entry[1])
    return value ? `${label}: ${value}` : label
  }

  const busHeading = computed(() => {
    const r = busRoute.value
    if (!r) return ''
    const line = lineLabel(r.route_no || r.line_no)
    if (r.kind === 'ring') {
      const first = r.stops.length > 2 ? r.stops[1] : null
      const via = clean(r.via_label) || clean(first && (first.label || first.id)) || viaFromText(r.direction)
      const title = ringTitle(via, r.reverse)
      return line ? `${line} ↻ ${title}` : `↻ ${title}`
    }
    const dir = clean(r.direction), target = dir.includes('→') ? dir : (clean(r.terminal) || dir)
    if (!line && !target) return ''
    if (!target) return line
    const arrow = r.reverse ? '←' : '→'
    if (target.includes('→') || target.includes('←')) return line ? `${line} · ${target}` : target
    return line ? `${line} ${arrow} ${target}` : `${arrow} ${target}`
  })
  const busTypeLabel = computed(() => (busRoute.value ? kindLabel(busRoute.value.kind, busRoute.value.reverse) : ''))
  const busPhaseLabel = computed(() => {
    if (!busActive.value) return ''
    if (busPhase.value !== 'service') return t('Остановитесь у маркера', 'Stop at the marker')
    const terminal = busStopsTotal.value > 0 && busStopIndex.value >= busStopsTotal.value - 1
    if (terminal) return t('Высадка', 'Alighting')
    return t('Обслуживание остановки', 'Stop service')
  })

  const busStopsLayout = computed(() => {
    const stops = busRoute.value && Array.isArray(busRoute.value.stops) ? busRoute.value.stops : [], total = stops.length
    if (!total) return { view: [], window: [], start: 0, offset: 1, above: false, below: false, mode: false }
    const explicit = stops.findIndex(stop => stop.state === 'active')
    const activePos = explicit >= 0 ? explicit : Math.max(0, Math.min(total - 1, Math.round(n(busStopIndex.value, 0))))
    const makeRow = (stop, pos, opts = {}) => {
      const state = stop.state || (pos < activePos ? 'passed' : (pos === activePos ? 'active' : 'future'))
      const isActive = pos === activePos || state === 'active'
      const entry = STOP_LABELS[state] || STOP_LABELS.future, statusLabel = t(entry[0], entry[1])
      const label = stop.label || stop.id || `#${pos + 1}`
      return {
        key: `${stop.id || 'stop'}-${pos}`, id: stop.id, index: stop.index, pos, label, flags: stop.flags, state,
        statusLabel, ariaLabel: `${label}: ${statusLabel}`, ariaCurrent: isActive ? 'step' : null,
        pinnedStart: opts.pinnedStart === true, pinnedFinish: opts.pinnedFinish === true, inWindow: opts.inWindow === true,
        hiddenAbove: opts.hiddenAbove === true, hiddenBelow: opts.hiddenBelow === true, isActive,
        isNext: !isActive && state === 'future' && pos === activePos + 1,
        isPassed: state === 'passed', isDone: state === 'passed' || state === 'missed', isMissed: state === 'missed',
      }
    }
    const startRow = makeRow(stops[0], 0, { pinnedStart: true, pinnedFinish: total === 1 })
    if (total === 1) return { view: [startRow], window: [], start: 0, offset: 1, above: false, below: false, mode: false }
    const finishRow = makeRow(stops[total - 1], total - 1, { pinnedFinish: true })
    const intermediateCount = total - 2
    const activeIndex = activePos <= 0 ? 0 : activePos >= total - 1 ? Math.max(0, intermediateCount - 1) : Math.min(Math.max(0, intermediateCount - 1), activePos - 1)
    const start = Math.max(0, Math.min(Math.max(0, intermediateCount - 3), activeIndex - 1))
    const mode = intermediateCount > 3
    const above = mode && start > 0, below = mode && start + 3 < intermediateCount
    const intermediate = stops.slice(1, total - 1).map((stop, i) => makeRow(stop, i + 1))
    const visible = intermediate.slice(start, start + 3).map((row, i, arr) => ({
      ...row, inWindow: mode,
      hiddenAbove: mode && i === 0 && above, hiddenBelow: mode && i === arr.length - 1 && below,
    }))
    startRow.hiddenBelow = above
    finishRow.hiddenAbove = below
    const idx = visible.findIndex(row => row.isActive)
    return { view: [startRow, ...visible, finishRow], window: visible, start, offset: idx >= 0 ? idx : 1, above, below, mode }
  })
  const busStopsView = computed(() => busStopsLayout.value.view)
  const busStopsWindowMode = computed(() => busStopsLayout.value.mode)
  const busStopsWindowRows = computed(() => busStopsLayout.value.window)
  const busStopsWindowStart = computed(() => busStopsLayout.value.start)
  const busStopsHiddenAbove = computed(() => busStopsLayout.value.above)
  const busStopsHiddenBelow = computed(() => busStopsLayout.value.below)
  const busStopsPinnedStart = computed(() => busStopsView.value.find(row => row.pinnedStart) || null)
  const busStopsPinnedFinish = computed(() => (busStopsView.value.length <= 1 ? null : (busStopsView.value.find(row => row.pinnedFinish) || null)))
  const busStopsActiveRow = computed(() => {
    const idx = busStopsView.value.findIndex(row => row.isActive)
    return idx >= 0 ? idx : 0
  })
  const busStopsWindowCenter = computed(() => busStopsLayout.value.offset)
  const busNextStopLabel = computed(() => {
    const route = busRoute.value, stops = route && Array.isArray(route.stops) ? route.stops : []
    if (!stops.length) return ''
    const active = stops.find(stop => stop.state === 'active')
    if (active) return active.label || active.id || ''
    const idx = Math.max(0, Math.min(stops.length - 1, Math.round(n(busStopIndex.value, 0))))
    const stop = stops[idx] || stops[0]
    return stop ? (stop.label || stop.id || '') : ''
  })
  const busStarsDisplay = computed(() => {
    const stars = clampInt(busStars.value, 0, 5, 0)
    return '★'.repeat(stars) + '☆'.repeat(Math.max(0, 5 - stars))
  })
  const busTimerTitle = computed(() => {
    const kind = busTimer.value.kind
    if (kind === 'wait') return t('Ожидание', 'Waiting')
    if (kind === 'grace') return t('Льготное время', 'Grace period')
    if (kind === 'dwell') return t('Стоянка', 'Dwell')
    if (kind === 'trip') return t('До конца рейса', 'Until trip end')
    return ''
  })
  const busTimerLabel = computed(() => formatTimer(busTimer.value.left))
  const busTimerLow = computed(() => busTimer.value.kind !== 'none' && busTimer.value.left <= 10)
  const busDistanceNextLabel = computed(() => formatDistance(busDistanceNext.value))
  const busDistanceEndLabel = computed(() => (busDistanceEnd.value > 0 ? formatDistance(busDistanceEnd.value) : ''))
  const busOccupancyLabel = computed(() => {
    const cap = busCapacity.value > 0 ? busCapacity.value : DEFAULT_CAPACITY
    return `${busOnboard.value}/${cap}`
  })
  const busPenaltyItems = computed(() => parsePenaltyTokens(busPenalties.value).map(formatPenaltyToken).filter(Boolean))
  const busResultPenaltyItems = computed(() => {
    const result = busResult.value
    return result ? parsePenaltyTokens(result.penalties).map(formatPenaltyToken).filter(Boolean) : []
  })

  const busOfferItems = computed(() => (busOffers.value || []).map(offer => {
    const line = lineLabel(offer.route_no || offer.line_no), typeLabel = kindLabel(offer.kind, offer.reverse)
    const routeLabel = offerRouteLabel(offer)
    const stopsLabel = t(`Остановок: ${offer.stops_total}`, `Stops: ${offer.stops_total}`)
    const distanceLabel = formatApproxDistance(offer.distance), etaLabel = formatOfferEta(offer.eta)
    const fareLabel = formatApproxFare(offer.fare), approxLabel = offer.approx ? t('≈ оценка', '≈ estimate') : ''
    return {
      offerId: offer.offer_id, offer_id: offer.offer_id, heading: line || typeLabel, typeLabel,
      direction: offer.direction, terminal: offer.terminal, routeLabel, stopsLabel,
      distanceLabel, etaLabel, fareLabel, approx: offer.approx,
      approxLabel, firstLabel: offer.first_label,
      ariaLabel: [line, typeLabel, routeLabel, stopsLabel, distanceLabel, etaLabel, fareLabel, approxLabel].filter(Boolean).join(' · '),
    }
  }))

  const busResultFailed = computed(() => !!busResult.value && RESULT_FAIL.has(clean(busResult.value.reason)))
  const busResultCompleted = computed(() => !!busResult.value && clean(busResult.value.reason) === 'completed')
  const busResultReasonLabel = computed(() => {
    const res = busResult.value
    if (!res) return ''
    const reasonKey = clean(res.reason)
    const entry = hasOwn(RESULT_REASONS, reasonKey) ? RESULT_REASONS[reasonKey] : RESULT_NEUTRAL
    return t(entry[0], entry[1])
  })
  const busResultLabel = computed(() => {
    const res = busResult.value
    if (!res) return ''
    const line = lineLabel(res.route_no || res.line_no)
    return line ? `${line} · ${busResultReasonLabel.value}` : busResultReasonLabel.value
  })
  const busResultScoreLine = computed(() => {
    const res = busResult.value
    if (!res) return ''
    const stars = clampInt(res.stars, 0, 5, 0)
    const parts = [`+${formatMoney(res.score)} ₽`, '★'.repeat(stars) + '☆'.repeat(5 - stars)]
    if (res.time) parts.push(res.time)
    else if (res.duration && typeof res.duration === 'string') parts.push(res.duration)
    else if (res.trip_time && typeof res.trip_time === 'string') parts.push(res.trip_time)
    else if (res.duration_s > 0) parts.push(formatTimer(res.duration_s))
    else if (res.elapsed_s > 0) parts.push(formatTimer(res.elapsed_s))
    return parts.join(' · ')
  })
  const busResultTripLine = computed(() => {
    const res = busResult.value
    if (!res) return ''
    return t(`Остановки: ${res.stops_done}/${res.stops_total} · Пассажиры: ${res.passengers}`,
      `Stops: ${res.stops_done}/${res.stops_total} · Passengers: ${res.passengers}`)
  })
  const busShiftLabel = computed(() => {
    const res = busResult.value, cur = busShift.value || { trips: 0, total: 0 }
    const useRes = !!(res && (res.shift_trips || res.shift_total))
    const trips = useRes ? res.shift_trips : cur.trips, total = useRes ? res.shift_total : cur.total
    if (!res && !trips && !total) return ''
    const mod10 = trips % 10, mod100 = trips % 100
    const ruWord = (mod10 === 1 && mod100 !== 11) ? 'рейс' : (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) ? 'рейса' : 'рейсов'
    return t(`Смена: ${trips} ${ruWord} · ${formatMoney(total)} ₽`,
      `Shift: ${trips} ${trips === 1 ? 'trip' : 'trips'} · ${formatMoney(total)} ₽`)
  })
  const busResultSummary = computed(() => {
    if (!busResult.value) return ''
    return [busResultScoreLine.value, busResultTripLine.value, busShiftLabel.value].filter(Boolean).join(' · ')
  })

  const busContinueTitle = computed(() => {
    const c = busContinuation.value
    if (!c) return ''
    const tail = [lineLabel(c.route_no || c.line_no), kindLabel(c.kind, c.reverse)].filter(Boolean).join(' · ')
    return t(`Далее: ${tail}`, `Next: ${tail}`)
  })
  const busContinueRoute = computed(() => {
    const c = busContinuation.value
    if (!c) return ''
    const path = offerRouteLabel(c)
    return [path, formatApproxFare(c.fare)].filter(Boolean).join(' · ')
  })
  const busContinueTimerLabel = computed(() => {
    const c = busContinuation.value
    if (!c) return ''
    const sec = Math.max(0, Math.round(n(c.seconds_left, 0)))
    return t(`осталось ${sec} с`, `${sec} s left`)
  })
  const busContinueTimerLow = computed(() => {
    const c = busContinuation.value
    return c ? Math.max(0, Math.round(n(c.seconds_left, 0))) <= 15 : false
  })
  const busContinueLabel = computed(() => (busContinuation.value
    ? [busContinueTitle.value, busContinueRoute.value, busContinueTimerLabel.value].filter(Boolean).join(' · ') : ''))

  const busErrorLabel = computed(() => {
    const err = busError.value
    if (!err) return ''
    const code = clean(err.code)
    const entry = hasOwn(ERROR_LABELS, code) ? ERROR_LABELS[code] : null
    if (entry) return t(entry[0], entry[1])
    return t('Не удалось выполнить действие', 'Action failed')
  })

  function applyBusMission(payload) {
    if (!payload || typeof payload !== 'object') return
    const route = normalizeRoute(payload.route)
    const offers = Array.isArray(payload.offers) ? payload.offers.map(normalizeOffer) : []
    const result = normalizeResult(payload.result), continuation = normalizeContinuation(payload.continuation)
    const error = normalizeError(payload.error), shift = normalizeShift(payload.shift, result)
    const timerSrc = payload.timer && typeof payload.timer === 'object' ? payload.timer : {}
    const timerKind = ['wait', 'grace', 'dwell', 'trip', 'none'].includes(timerSrc.kind) ? timerSrc.kind : (timerSrc.kind ? String(timerSrc.kind) : 'none')
    const rawTotal = n(payload.stops_total, NaN)
    const fallbackTotal = route ? (route.stops_total || route.stops.length) : 0
    const total = Number.isFinite(rawTotal) && rawTotal > 0 ? Math.round(rawTotal) : fallbackTotal
    const active = payload.active === true
    const stopRaw = Math.round(n(payload.stop_index, 1))
    const stopNumber = total > 0 ? Math.max(1, Math.min(total, Number.isFinite(stopRaw) ? stopRaw : 1)) : 1
    const hasContent = offers.length > 0 || active || !!result || !!continuation
    const prevTimeout = !!(busError.value && busError.value.code === 'server_timeout')

    busAvailable.value = payload.available === true
    busActive.value = active
    busRoute.value = route
    busStopsTotal.value = Math.max(0, total)
    busStopIndex.value = total > 0 ? stopNumber - 1 : 0
    busPhase.value = payload.phase === 'service' ? 'service' : 'to_stop'
    busDoors.value = payload.doors === 'open' ? 'open' : 'closed'
    busTimer.value = { kind: timerKind, left: Math.max(0, n(timerSrc.left, 0)), limit: Math.max(0, n(timerSrc.limit, 0)) }
    busOnboard.value = Math.max(0, Math.round(n(payload.onboard, 0)))
    busCapacity.value = Math.max(0, Math.round(n(payload.capacity, 0)))
    busDistanceNext.value = Math.max(0, n(payload.distance_next_m, 0))
    busDistanceEnd.value = Math.max(0, n(payload.distance_end_m, 0))
    busStars.value = clampInt(payload.stars, 0, 5, 0)
    busScore.value = Math.max(0, Math.round(n(payload.score, 0)))
    busPenalties.value = parsePenaltyTokens(payload.penalties)
    busMissed.value = Math.max(0, Math.round(n(payload.missed_stops, 0)))
    busOffers.value = offers
    busResult.value = result
    busContinuation.value = continuation
    busShift.value = shift
    if (error) {
      busError.value = error
      timeoutGuard = null
    } else if (prevTimeout && timeoutGuard) {
      if (timeoutConfirmed(timeoutGuard, payload)) { busError.value = null; timeoutGuard = null }
    } else if (!(prevTimeout && !hasContent)) {
      busError.value = null; timeoutGuard = null
    }

    const idle = !result && !active && !offers.length
    for (const action of Object.keys(pendingOps)) {
      const op = pendingOps[action]
      let confirm = !!error
      if (!confirm) {
        if (action === 'start') {
          confirm = offers.length > 0 || active || !!result || payload.browsing === false
        } else if (action === 'accept') {
          confirm = active || !!result
        } else if (action === 'continue') {
          const cid = continuation ? continuation.offer_id : ''
          confirm = active || cid !== (op.contId || '')
        } else if (action === 'cancel') {
          confirm = (op.wasActive ? !active : idle) || !!result
        } else if (action === 'decline') {
          const cid = continuation ? continuation.offer_id : ''
          confirm = cid !== (op.contId || '')
        } else if (action === 'endShift') {
          confirm = !result && !active && offers.length === 0
        }
      }
      if (confirm) finishOp(action)
    }
    const explicitFalse = payload.browsing === false
    const explicitTrue = payload.browsing === true || payload.searching === true
    busBrowsing.value = !error && !busError.value && !hasContent && !explicitFalse && (!!pendingOps.start || explicitTrue)
  }

  function clearBusUi() {
    releaseAllOps()
    timeoutGuard = null
    busAvailable.value = false; busActive.value = false; busRoute.value = null
    busStopIndex.value = 0; busStopsTotal.value = 0; busPhase.value = 'to_stop'; busDoors.value = 'closed'
    busTimer.value = { kind: 'none', left: 0, limit: 0 }
    busOnboard.value = 0; busCapacity.value = 0; busDistanceNext.value = 0; busDistanceEnd.value = 0
    busStars.value = 0; busScore.value = 0; busPenalties.value = []; busMissed.value = 0
    busOffers.value = []; busResult.value = null; busContinuation.value = null
    busShift.value = { trips: 0, total: 0 }; busError.value = null; busBrowsing.value = false
  }

  const offerIdOf = offer => (offer && typeof offer === 'object' ? String(offer.offer_id ?? offer.offerId ?? '') : String(offer == null ? '' : offer))

  function startBus() {
    if (moduleDisabled() || busBusy.value) return
    busError.value = null; busResult.value = null; busContinuation.value = null; busOffers.value = []
    busBrowsing.value = true
    armBusy('start')
    engineLua('ke_bus_start()')
  }
  function acceptBusOffer(offer) {
    if (moduleDisabled() || busAcceptBusy.value || busCancelBusy.value) return
    const id = offerIdOf(offer)
    if (!id) return
    pendingOfferId.value = id
    armBusy('accept')
    engineLua(`ke_bus_accept('${id}')`)
  }
  function cancelBus() {
    if (moduleDisabled() || busCancelBusy.value || busAcceptBusy.value) return
    armBusy('cancel', { wasActive: busActive.value })
    engineLua('ke_bus_cancel()')
  }
  function declineBusOffer(offer) {
    if (moduleDisabled() || busAcceptBusy.value || busCancelBusy.value) return
    if (busContinuation.value) { declineShift(); return }
    const id = offerIdOf(offer)
    if (id && busActive.value && !busOffers.value.length && !busBrowsing.value) {
      pendingOfferId.value = id
      armBusy('decline', { contId: busContinuation.value ? busContinuation.value.offer_id : '' })
      engineLua(`ke_bus_decline('${id}')`)
      return
    }
    cancelBus()
  }
  function continueShift() {
    if (moduleDisabled() || busAcceptBusy.value || busCancelBusy.value) return
    const id = busContinuation.value ? String(busContinuation.value.offer_id || '') : ''
    if (!id) return
    pendingOfferId.value = id
    armBusy('continue', { contId: id })
    engineLua(`ke_bus_continue('${id}')`)
  }
  function declineShift() {
    if (moduleDisabled() || busAcceptBusy.value || busCancelBusy.value) return
    const id = busContinuation.value ? String(busContinuation.value.offer_id || '') : ''
    if (!id) return
    armBusy('decline', { contId: id })
    engineLua(`ke_bus_decline('${id}')`)
  }
  function endShift() {
    if (moduleDisabled() || busCancelBusy.value || busAcceptBusy.value) return
    armBusy('endShift')
    engineLua('ke_bus_end_shift()')
  }

  return {
    busAvailable, busActive, busRoute, busStopIndex, busStopsTotal, busPhase, busDoors,
    busTimer, busOnboard, busCapacity, busDistanceNext, busDistanceEnd, busStars, busScore,
    busPenalties, busMissed, busOffers, busResult, busContinuation, busShift, busError,
    busBusy, busAcceptBusy, busCancelBusy, busBrowsing, pendingOfferId,
    busHeading, busTypeLabel, busPhaseLabel, busStopsView, busStopsPinnedStart, busStopsPinnedFinish,
    busStopsWindowRows, busStopsWindowMode, busStopsWindowStart, busStopsHiddenAbove, busStopsHiddenBelow,
    busStopsActiveRow, busStopsWindowCenter, busNextStopLabel, busStarsDisplay,
    busTimerTitle, busTimerLabel, busTimerLow, busDistanceNextLabel, busDistanceEndLabel,
    busOccupancyLabel, busPenaltyItems, busResultPenaltyItems, busOfferItems, busResultLabel,
    busResultFailed, busResultCompleted, busResultSummary, busResultScoreLine, busResultTripLine,
    busShiftLabel, busContinueLabel, busContinueTitle, busContinueRoute, busContinueTimerLabel,
    busContinueTimerLow, busErrorLabel, applyBusMission, clearBusUi, startBus, acceptBusOffer,
    declineBusOffer, continueShift, declineShift, cancelBus, endShift, formatPenaltyToken,
    parsePenaltyTokens,
  }
}
