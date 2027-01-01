import { computed, ref } from 'vue'

export function createMissions(core) {
  const { engineLua, toNumber, t, modulesMissions } = core
  const moduleDisabled = () => modulesMissions && modulesMissions.value === false
  const clampRate = (value, fallback) => Math.max(0, Math.min(100, Math.round(toNumber(value, fallback))))

  const missionActive = ref(false), missionFormat = ref(''), missionTariff = ref('')
  const missionStage = ref(''), missionPassenger = ref(''), missionDestination = ref('')
  const missionStars = ref(5), missionScore = ref(0), missionPenalties = ref([])
  const missionPrompt = ref(''), missionResult = ref(''), missionDistance = ref(0)
  const missionFare = ref(null), missionRouteDistance = ref(0), missionEta = ref(0)
  const missionUrgent = ref(false), missionTimerKind = ref(''), missionTimeLeft = ref(0)
  const missionWeightKg = ref(0), missionWaitBonus = ref(0)
  const offersOpen = ref(false), offersList = ref([])
  const profileOpen = ref(false), profileData = ref(null)
  const missionBusy = ref(false), acceptBusy = ref(false)
  const cancelBusy = ref(false), profileBusy = ref(false), profileError = ref(false)
  const pendingFormat = ref(''), pendingAcceptId = ref('')
  const missionErrorCode = ref(''), missionErrorFormat = ref(''), missionActionMessage = ref('')
  const missionBrowsing = ref(false), missionResultScore = ref(0), missionResultStars = ref(0)
  const missionResultPenalties = ref([]), missionResultRecorded = ref(false)

  const busyFlags = { start: missionBusy, accept: acceptBusy, cancel: cancelBusy, profile: profileBusy }
  const busyTimers = {}

  function clearMissionError() {
    missionErrorCode.value = ''
    missionErrorFormat.value = ''
    missionActionMessage.value = ''
  }

  function setMissionError(code, format, message = '') {
    missionErrorCode.value = code
    missionErrorFormat.value = format
    missionActionMessage.value = message
  }

  function armBusy(key) {
    if (key !== 'profile') clearMissionError()
    busyFlags[key].value = true
    clearTimeout(busyTimers[key])
    busyTimers[key] = setTimeout(() => {
      busyTimers[key] = null
      busyFlags[key].value = false
      if (key === 'profile') {
        profileError.value = true
      } else {
        setMissionError('', '', t('Сервер не ответил — повторите действие', 'Server did not respond — try again'))
      }
      if (key === 'start') pendingFormat.value = ''
      if (key === 'accept') pendingAcceptId.value = ''
    }, 4000)
  }

  function releaseBusy(...keys) {
    const list = keys.length ? keys : Object.keys(busyFlags)
    for (const key of list) {
      clearTimeout(busyTimers[key])
      busyTimers[key] = null
      if (busyFlags[key]) busyFlags[key].value = false
    }
    if (!keys.length || list.includes('start')) pendingFormat.value = ''
  }

  const TARIFF_LABELS = {
    econom: ['Эконом', 'Economy'],
    comfort: ['Комфорт', 'Comfort'],
    comfortPlus: ['Комфорт+', 'Comfort+'],
    business: ['Бизнес', 'Business'],
    cargo: ['Груз', 'Cargo'],
  }

  const missionTariffLabel = computed(() => {
    const e = TARIFF_LABELS[missionTariff.value]
    return e ? t(e[0], e[1]) : ''
  })

  const missionHeading = computed(() => {
    const kind = missionFormat.value === 'taxi' ? t('Такси', 'Taxi')
      : missionFormat.value === 'delivery' ? t('Доставка', 'Delivery') : ''
    if (!kind) return missionTariffLabel.value
    return missionTariffLabel.value ? `${kind} · ${missionTariffLabel.value}` : kind
  })

  const passengerLabel = computed(() => (
    missionFormat.value === 'delivery' ? t('Груз', 'Cargo') : t('Пассажир', 'Passenger')
  ))

  function formatDistance(value) {
    const d = Math.max(0, Math.round(Number(value) || 0))
    if (d < 1000) return d + ' ' + t('м', 'm')
    return (Math.round(d / 100) / 10) + ' ' + t('км', 'km')
  }

  function formatOfferDistance(distance) {
    return formatDistance(distance)
  }

  function formatOfferEta(seconds) {
    const s = Math.max(0, Math.round(Number(seconds) || 0))
    if (s <= 0) return ''
    if (s < 60) return s + ' ' + t('с', 's')
    return Math.max(1, Math.round(s / 60)) + ' ' + t('мин', 'min')
  }

  function formatTimer(seconds) {
    const s = Math.max(0, Math.ceil(Number(seconds) || 0))
    const mins = Math.floor(s / 60)
    const secs = s % 60
    return mins + ':' + (secs < 10 ? '0' : '') + secs
  }

  const TARIFF_RATES = {
    econom: { base: 50, perKm: 25 },
    comfort: { base: 80, perKm: 40 },
    comfortPlus: { base: 120, perKm: 60 },
    business: { base: 200, perKm: 100 },
    cargo: { base: 80, perKm: 40 },
  }

  // The fare is fixed when the order is accepted (tariff + full route +
  // urgency multiplier); it only changes when the order ends. The fallback
  // below uses the full route length, never the remaining distance.
  const estimatedFare = computed(() => {
    if (!missionActive.value) return 0
    if (missionFare.value !== null) return missionFare.value
    const rates = TARIFF_RATES[missionTariff.value]
    if (!rates) return 0
    const km = missionRouteDistance.value / 1000
    return Math.round(rates.base + km * rates.perKm)
  })

  const fareAvailable = computed(() => {
    if (!missionActive.value) return false
    if (missionFare.value !== null) return true
    return !!TARIFF_RATES[missionTariff.value] && missionRouteDistance.value > 0
  })

  const timerTitle = computed(() => {
    const kind = missionTimerKind.value
    if (!kind) return ''
    if (kind === 'wait') return t('Время на прибытие', 'Arrival time')
    if (kind === 'grace') return t('Льготное время', 'Grace period')
    if (kind === 'load') return t('Погрузка/выгрузка', 'Loading')
    return t('Время на перевозку', 'Transport time')
  })

  const timerLabel = computed(() => formatTimer(missionTimeLeft.value))

  const distanceLabel = computed(() => formatDistance(missionDistance.value))

  const stageLabel = computed(() => {
    const stage = missionStage.value
    if (stage === 'to_pickup') {
      if (missionFormat.value === 'taxi') return t('К пассажиру', 'To passenger')
      if (missionFormat.value === 'delivery') return t('К грузу', 'To cargo')
      return ''
    }
    if (stage === 'to_dropoff') {
      if (missionFormat.value === 'taxi') return t('К месту высадки', 'To dropoff')
      if (missionFormat.value === 'delivery') return t('К месту доставки', 'To delivery')
      return ''
    }
    if (stage === 'loading') return t('Погрузка', 'Loading')
    if (stage === 'unloading') return t('Выгрузка', 'Unloading')
    return ''
  })

  const starsDisplay = computed(() => '★'.repeat(missionStars.value) + '☆'.repeat(Math.max(0, 5 - missionStars.value)))

  // The mod handles the door cycle automatically; the driver just waits.
  const promptLabel = computed(() => {
    if (missionPrompt.value !== 'wait_loading') return ''
    const unloading = missionStage.value === 'unloading'
    if (missionFormat.value === 'taxi') {
      return unloading
        ? t('Пассажир выходит…', 'Passenger exiting…')
        : t('Пассажир садится…', 'Passenger boarding…')
    }
    if (missionFormat.value === 'delivery') {
      return unloading
        ? t('Груз выгружается…', 'Cargo unloading…')
        : t('Груз загружается…', 'Cargo loading…')
    }
    return ''
  })

  const MISSION_RESULT_LABELS = {
    passenger_left: ['Пассажир ушёл: машина слишком повреждена', 'Passenger left: the car is too damaged'],
    wait_timeout: ['Клиент не дождался — заказ отменён', 'Client gave up waiting — order cancelled'],
    browse_timeout: ['Время поиска истекло — заказ не выбран', 'Search timed out — no order chosen'],
    cargo_destroyed: ['Груз повреждён', 'Cargo was damaged'],
    timeout: ['Время вышло — заказ отменён', 'Time is up — order cancelled'],
    load_timeout: ['Время на погрузку/выгрузку истекло', 'Loading time expired'],
    no_show: ['Пассажир не явился', 'Passenger no-show'],
    client_cancel: ['Клиент отменил заказ', 'Client cancelled the order'],
    abandoned: ['Заказ отменён', 'Order cancelled'],
    failed: ['Заказ завершён неудачно', 'Order failed'],
  }
  const CLIENT_CANCEL_LABELS = { taxi: ['Пассажир отменил заказ', 'Passenger cancelled the order'], delivery: ['Клиент отменил заказ', 'Client cancelled the order'] }
  const missionResultLabel = computed(() => {
    const code = missionResult.value
    if (!code) return ''
    if (code === 'client_cancel') { const c = CLIENT_CANCEL_LABELS[missionFormat.value] || CLIENT_CANCEL_LABELS.delivery; return t(c[0], c[1]) }
    const e = MISSION_RESULT_LABELS[code] || MISSION_RESULT_LABELS.failed
    return t(e[0], e[1])
  })

  const MISSION_ERROR_LABELS = {
    no_vehicle: ['Сядьте в автомобиль, чтобы начать работу', 'Get into a vehicle to start work'],
    no_model: ['Не удалось определить модель автомобиля', 'Could not determine the vehicle model'],
    class_unknown: ['Модель автомобиля не найдена в списке классов для миссий', 'The vehicle model is not listed in the mission class list'],
    duel_active: ['Соло-миссии недоступны во время дуэли', 'Solo missions are unavailable during a duel'],
    race_active: ['Соло-миссии недоступны во время заезда', 'Solo missions are unavailable during a race'],
    invalid_power: ['Некорректная мощность двигателя для миссии', 'Invalid engine power for the mission'],
    already_active: ['Миссия уже активна', 'A mission is already active'],
    no_position: ['Не удалось определить позицию автомобиля', 'Could not determine the vehicle position'],
    invalid_format: ['Неизвестный тип заказа', 'Unknown order type'],
    start_failed: ['Не удалось начать работу', 'Could not start work'],
  }

  function missionErrorLabel(code, format) {
    const key = String(code || '').trim()
    if (key === 'wrong_class') {
      if (format === 'taxi') {
        return t('Этот автомобиль не подходит для такси', 'This vehicle is not allowed for taxi')
      }
      if (format === 'delivery') {
        return t('Этот автомобиль не подходит для доставки', 'This vehicle is not allowed for delivery')
      }
      return t('Этот автомобиль не подходит для выбранного заказа', 'This vehicle is not allowed for this order')
    }
    const entry = Object.prototype.hasOwnProperty.call(MISSION_ERROR_LABELS, key)
      ? MISSION_ERROR_LABELS[key]
      : MISSION_ERROR_LABELS.start_failed
    return t(entry[0], entry[1])
  }

  const missionActionError = computed(() => (missionErrorCode.value ? missionErrorLabel(missionErrorCode.value, missionErrorFormat.value) : missionActionMessage.value))

  function clearMissionResult() {
    missionResultRecorded.value = false
    missionResultScore.value = 0
    missionResultStars.value = 0
    missionResultPenalties.value = []
  }

  const missionResultSummary = computed(() => {
    if (!missionResultRecorded.value) return ''
    const base = `${missionResultScore.value} ₽ · ${missionResultStars.value}★`
    const penalties = aggregatePenaltyTokens(missionResultPenalties.value).map(formatPenaltyToken).filter(Boolean)
    if (!penalties.length) return base
    return `${base} · ${t('штрафы', 'penalties')}: ${penalties.join(', ')}`
  })

  const PROFILE_REASON_LABELS = Object.assign({
    completed: ['Выполнено', 'Completed'],
    legacy: ['Старые данные', 'Older data'],
    other: ['Другое', 'Other'],
  }, MISSION_RESULT_LABELS)

  const PENALTY_LABELS = {
    damage: ['Урон', 'Damage'],
    harsh: ['Резкое вождение', 'Harsh driving'],
    late: ['Опоздание', 'Late'],
    late_pickup: ['Опоздание к подаче', 'Late pickup'],
    wait: ['Ожидание', 'Waiting'],
  }

  function parsePenaltyTokens(value) {
    if (Array.isArray(value)) return value.flatMap(item => parsePenaltyTokens(item))
    return String(value == null ? '' : value).split(';').map(token => token.trim()).filter(token => {
      const idx = token.indexOf(':'), val = idx < 0 ? '' : token.slice(idx + 1).trim()
      return !!token && !(idx >= 0 && token.slice(0, idx).trim() === 'damage' && val && Number.isFinite(Number(val)) && Number(val) <= 0)
    })
  }

  function formatPenaltyToken(token) {
    const raw = String(token == null ? '' : token).trim()
    if (!raw) return ''
    const idx = raw.indexOf(':')
    const kind = (idx >= 0 ? raw.slice(0, idx) : raw).trim()
    const value = idx >= 0 ? raw.slice(idx + 1).trim() : ''
    if (kind === 'damage' && value && Number.isFinite(Number(value))) { const v = Number(value); if (v < 1 - 1e-9) return ''; const n = Math.round((v + 1e-9) * 100) / 100; return `${t(PENALTY_LABELS.damage[0], PENALTY_LABELS.damage[1])}: ${n}` }
    const entry = PENALTY_LABELS[kind]
    if (!entry) return raw
    const label = t(entry[0], entry[1])
    return value ? `${label}: ${value}` : label
  }

  function aggregatePenaltyTokens(tokens) {
    const list = Array.isArray(tokens) ? tokens : [], entries = []
    let dmg = 0, dmgAt = -1, harsh = 0, harshAt = -1
    for (let i = 0; i < list.length; i += 1) {
      const raw = String(list[i] == null ? '' : list[i]).trim()
      if (!raw) continue
      const idx = raw.indexOf(':'), kind = (idx < 0 ? raw : raw.slice(0, idx)).trim()
      const value = idx < 0 ? '' : raw.slice(idx + 1).trim(), num = Number(value)
      if (kind === 'damage' && value && Number.isFinite(num)) {
        if (num <= 0) continue
        if (dmgAt < 0) dmgAt = i
        dmg += num
      } else if (kind === 'harsh' && (!value || (Number.isFinite(num) && num >= 1 && Math.floor(num) === num))) {
        if (harshAt < 0) harshAt = i
        harsh += value ? num : 1
      } else entries.push({ at: i, token: raw })
    }
    if (dmgAt >= 0 && dmg >= 1 - 1e-9) { const r = Math.round((dmg + 1e-9) * 100) / 100; entries.push({ at: dmgAt, token: 'damage:' + r }) }
    if (harshAt >= 0) entries.push({ at: harshAt, token: harsh === 1 ? 'harsh' : 'harsh:' + harsh })
    return entries.sort((a, b) => a.at - b.at).map(entry => entry.token)
  }

  const missionPenaltyItems = computed(() => (
    aggregatePenaltyTokens(missionPenalties.value).map(formatPenaltyToken).filter(Boolean)
  ))

  const profileHistory = computed(() => {
    const list = profileData.value && Array.isArray(profileData.value.history)
      ? profileData.value.history
      : []
    const out = []
    for (const item of list) {
      if (!item || typeof item !== 'object') continue
      const reason = String(item.reason || '').trim()
      if (!reason) continue
      const stars = Math.max(0, Math.min(5, Math.round(toNumber(item.stars, 0)))); if (stars < 1) continue
      const entry = PROFILE_REASON_LABELS[reason]
      out.push({
        reason,
        label: entry ? t(entry[0], entry[1]) : reason,
        stars,
        score: Math.max(0, Math.round(toNumber(item.score, 0))),
      })
      if (out.length >= 5) break
    }
    return out
  })

  function applyMission(payload) {
    if (!payload || typeof payload !== 'object') return
    const browsingOnly = payload.browsing === true && payload.active !== true && !payload.abandoned && !payload.ended && !payload.failed && !payload.error_code && !payload.error; if (browsingOnly && missionActive.value) return
    missionBrowsing.value = false
    clearMissionError()
    const rawError = payload.error_code != null ? payload.error_code : payload.error
    const errorCode = String(rawError == null ? '' : rawError).trim()
    const hasError = errorCode !== '' || payload.failed === true
    if (hasError) {
      const code = errorCode || 'start_failed'
      missionActive.value = false
      missionFormat.value = String(payload.format || '')
      missionTariff.value = ''
      missionStage.value = ''
      missionPassenger.value = ''
      missionDestination.value = ''
      missionStars.value = 5
      missionScore.value = 0
      missionPrompt.value = ''
      missionDistance.value = 0
      missionRouteDistance.value = 0
      missionFare.value = null
      missionEta.value = 0
      missionUrgent.value = false
      missionTimerKind.value = ''
      missionTimeLeft.value = 0
      missionWeightKg.value = 0
      missionWaitBonus.value = 0
      missionPenalties.value = []
      offersOpen.value = false
      offersList.value = []
      missionResult.value = ''
      clearMissionResult()
      releaseBusy('start', 'accept', 'cancel')
      pendingAcceptId.value = ''
      setMissionError(code, payload.format)
      return
    }
    missionBrowsing.value = browsingOnly
    missionActive.value = payload.active === true && !payload.abandoned && !payload.ended
    if (missionActive.value || browsingOnly) {
      missionResult.value = ''
      clearMissionResult()
    } else if (payload.ended || payload.abandoned) {
      const reason = String(payload.reason || '')
      missionResult.value = reason === 'completed'
        ? ''
        : (MISSION_RESULT_LABELS[reason] ? reason : 'failed')
      missionResultRecorded.value = !(payload.abandoned && (payload.browsing === true || reason === 'client_cancel'))
      missionResultScore.value = Math.max(0, Math.round(toNumber(payload.score, 0)))
      missionResultStars.value = Math.max(0, Math.min(5, Math.round(toNumber(payload.stars, 0))))
      missionResultPenalties.value = parsePenaltyTokens(payload.penalties ?? payload.penalties_list)
    }
    const incomingFormat = String(payload.format || ''), hasResult = !!(missionResult.value || missionResultLabel.value || missionResultSummary.value); if (!(payload.cleared === true && incomingFormat === '' && hasResult)) missionFormat.value = incomingFormat
    missionTariff.value = String(payload.tariff || '')
    missionStage.value = String(payload.stage || '')
    missionPassenger.value = String(payload.passenger || '')
    missionDestination.value = String(payload.destination || '')
    missionStars.value = Math.max(0, Math.min(5, Math.round(toNumber(payload.stars, 5))))
    missionScore.value = Math.max(0, Math.round(toNumber(payload.score, 0)))
    missionPrompt.value = String(payload.prompt || '')
    missionDistance.value = Math.max(0, toNumber(payload.distance_to_target, 0))
    missionRouteDistance.value = Math.max(0, toNumber(payload.route_distance, 0))
    missionEta.value = Math.max(0, Math.round(toNumber(payload.eta, 0)))
    missionUrgent.value = payload.urgent === true
    missionTimerKind.value = String(payload.timer_kind || '')
    missionTimeLeft.value = Math.max(0, toNumber(payload.timer_left, 0))
    missionWeightKg.value = missionActive.value
      ? Math.max(0, Math.round(toNumber(payload.weight_kg, 0))) : 0
    missionWaitBonus.value = missionActive.value
      ? Math.max(0, Math.round(toNumber(payload.wait_bonus, 0))) : 0
    missionPenalties.value = missionActive.value
      ? parsePenaltyTokens(payload.penalties ?? payload.penalties_list)
      : []
    const fare = payload.fare_estimate
    missionFare.value = fare === undefined || fare === null
      ? null
      : Math.max(0, Math.round(toNumber(fare, 0)))
    releaseBusy('start', 'accept', 'cancel')
    pendingAcceptId.value = ''
    // Offers/timers die with the mission: after a timeout or cancel the stale
    // cards must not stay clickable.
    offersOpen.value = false
    offersList.value = []
    if (missionActive.value) profileOpen.value = false
    if (!missionActive.value) {
      missionPrompt.value = ''
      missionFare.value = null
      missionTimerKind.value = ''
      missionTimeLeft.value = 0
    }
  }

  function applyMissionOffers(payload) {
    if (moduleDisabled()) return
    if (!payload || !Array.isArray(payload.offers)) return
    missionBrowsing.value = true
    clearMissionError()
    missionResult.value = ''
    clearMissionResult()
    missionPenalties.value = []
    missionWeightKg.value = 0
    missionWaitBonus.value = 0
    missionFormat.value = String(payload.format || missionFormat.value)
    missionTariff.value = String(payload.tariff || missionTariff.value)
    const pendingId = pendingAcceptId.value
    offersList.value = payload.offers.map((o, i) => ({
      index: i + 1,
      orderId: String(o.order_id || o.id || ''),
      passenger: String(o.passenger || ''),
      pickupLabel: String(o.pickup_label || ''),
      destination: String(o.destination || ''),
      distance: Math.round(Number(o.distance) || 0),
      eta: Math.round(Number(o.eta) || 0),
      fare: Math.round(Number(o.fare) || 0),
      urgent: o.urgent === true,
      weightKg: Math.max(0, Math.round(Number(o.weight_kg) || 0)),
      x: Number(o.x) || 0, y: Number(o.y) || 0, z: Number(o.z) || 0,
      dx: Number(o.dx) || 0, dy: Number(o.dy) || 0, dz: Number(o.dz) || 0,
    }))
    releaseBusy('start')
    // Keep the accept lock while a refreshed list still contains the order we
    // are accepting; a stale/expired order disappears and unlocks the cards.
    if (!(acceptBusy.value && pendingId && offersList.value.some(o => o.orderId === pendingId))) {
      pendingAcceptId.value = ''
      releaseBusy('accept')
    }
    offersOpen.value = offersList.value.length > 0
    if (offersOpen.value) {
      missionActive.value = false
      profileOpen.value = false
    }
  }

  function acceptOffer(orderId) {
    if (moduleDisabled() || acceptBusy.value || cancelBusy.value) return
    pendingAcceptId.value = String(orderId == null ? '' : orderId)
    armBusy('accept')
    engineLua(`ke_mission_accept('${orderId}')`)
  }

  function declineOffers() {
    if (moduleDisabled() || acceptBusy.value || cancelBusy.value) return
    // Keep the cards and browsing state until the server confirms the cancel.
    cancelMission()
  }

  function parseProfileHistory(value) {
    if (!Array.isArray(value)) return []
    const out = []
    for (const item of value) {
      if (!item || typeof item !== 'object') continue
      const reason = String(item.reason || '').trim()
      if (!reason) continue
      const stars = Number(item.stars), score = Number(item.score), ts = Number(item.ts)
      if (!Number.isFinite(stars) || !Number.isFinite(score) || stars < 1) continue
      out.push({
        reason,
        stars: Math.max(0, Math.min(5, Math.round(stars))),
        score: Math.max(0, Math.round(score)),
        ts: Number.isFinite(ts) ? Math.max(0, Math.round(ts)) : 0,
      })
      if (out.length >= 10) break
    }
    return out
  }

  function applyMissionProfile(payload) {
    if (moduleDisabled()) return
    if (!payload || typeof payload !== 'object') return
    profileData.value = {
      total: Math.max(0, Math.round(toNumber(payload.total, 0))),
      score: Math.max(0, Math.round(toNumber(payload.score, 0))),
      avgStars: Math.round(Math.min(5, Math.max(0, toNumber(payload.avgStars ?? payload.avg_stars, 0))) * 10) / 10,
      bestStreak: Math.max(0, Math.round(toNumber(payload.bestStreak ?? payload.best_streak, 0))),
      failures: Math.max(0, Math.round(toNumber(payload.failures, 0))),
      tariff: String(payload.tariff || ''),
      window: Math.max(0, Math.round(toNumber(payload.window, 0))),
      acceptance_rate: clampRate(payload.acceptance_rate ?? payload.acceptanceRate, 0),
      cancellation_rate: clampRate(payload.cancellation_rate ?? payload.cancellationRate, 0),
      priority: clampRate(payload.priority, 50),
      history: parseProfileHistory(payload.history),
    }
    profileError.value = false
    releaseBusy('profile')
  }

  const profileRatesLabel = computed(() => {
    const p = profileData.value || {}
    const acc = clampRate(p.acceptance_rate, 0)
    const canc = clampRate(p.cancellation_rate, 0)
    const prio = clampRate(p.priority, 50)
    return t(`Принятие ${acc}% · Отмены ${canc}% · Приоритет ${prio}`,
      `Accepted ${acc}% · Cancelled ${canc}% · Priority ${prio}`)
  })

  function startMission(format) {
    if (moduleDisabled() || missionBusy.value) return
    profileOpen.value = false
    missionBrowsing.value = true
    missionResult.value = ''
    clearMissionResult()
    missionPenalties.value = []
    missionWeightKg.value = 0
    missionWaitBonus.value = 0
    pendingFormat.value = String(format || '')
    armBusy('start')
    engineLua(`ke_mission_start('${format}')`)
  }

  function requestProfile() {
    if (moduleDisabled() || profileBusy.value) return
    profileOpen.value = true
    profileError.value = false
    armBusy('profile')
    engineLua('ke_mission_profile()')
  }

  function cancelMission() {
    if (moduleDisabled() || cancelBusy.value || acceptBusy.value) return
    armBusy('cancel')
    engineLua('ke_mission_cancel()')
  }

  function closeProfile() {
    profileOpen.value = false
  }

  function clearMissionUi() {
    releaseBusy()
    pendingAcceptId.value = ''
    missionActive.value = false
    missionBrowsing.value = false; missionFormat.value = ''
    clearMissionError()
    missionPrompt.value = ''
    missionFare.value = null
    missionResult.value = ''
    clearMissionResult()
    missionPenalties.value = []
    missionWeightKg.value = 0
    missionWaitBonus.value = 0
    offersOpen.value = false
    offersList.value = []
    profileOpen.value = false
    profileError.value = false
  }

  return {
    missionActive, missionFormat, missionTariff, missionStage,
    missionPassenger, missionDestination, missionStars, missionScore,
    missionPrompt, missionDistance, offersOpen, offersList, profileOpen, profileData,
    missionBusy, acceptBusy, cancelBusy, profileBusy, profileError, pendingFormat, pendingAcceptId,
    missionActionError, missionBrowsing, missionResultScore, missionResultStars, missionResultPenalties, missionResultRecorded,
    missionUrgent, missionTimerKind, missionTimeLeft, missionWeightKg, missionWaitBonus, missionPenalties,
    missionTariffLabel, missionHeading, passengerLabel, stageLabel, starsDisplay, promptLabel,
    missionResultLabel, missionResultSummary, missionPenaltyItems, profileHistory, profileRatesLabel, formatPenaltyToken, aggregatePenaltyTokens,
    estimatedFare, fareAvailable, distanceLabel, formatOfferDistance,
    formatOfferEta, timerTitle, timerLabel,
    applyMission, applyMissionOffers, applyMissionProfile,
    startMission, acceptOffer, declineOffers, requestProfile, closeProfile, cancelMission,
    clearMissionUi,
  }
}
