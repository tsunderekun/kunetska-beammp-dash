import { computed, ref } from 'vue'

export function createMissions(core) {
  const { engineLua, toNumber, t, modulesMissions } = core
  const moduleDisabled = () => modulesMissions && modulesMissions.value === false

  const missionActive = ref(false)
  const missionFormat = ref('')
  const missionTariff = ref('')
  const missionStage = ref('')
  const missionPassenger = ref('')
  const missionDestination = ref('')
  const missionStars = ref(5)
  const missionScore = ref(0)
  const missionPrompt = ref('')
  const missionResult = ref('')
  const missionDistance = ref(0)
  const missionFare = ref(null)
  const missionRouteDistance = ref(0)
  const missionEta = ref(0)
  const missionUrgent = ref(false)
  const missionTimerKind = ref('')
  const missionTimeLeft = ref(0)
  const offersOpen = ref(false)
  const offersList = ref([])
  const profileOpen = ref(false)
  const profileData = ref(null)
  const missionBusy = ref(false)
  const acceptBusy = ref(false)
  const cancelBusy = ref(false)
  const profileBusy = ref(false)
  const profileError = ref(false)
  const pendingFormat = ref('')
  const pendingAcceptId = ref('')

  const busyFlags = { start: missionBusy, accept: acceptBusy, cancel: cancelBusy, profile: profileBusy }
  const busyTimers = {}

  function armBusy(key) {
    busyFlags[key].value = true
    clearTimeout(busyTimers[key])
    busyTimers[key] = setTimeout(() => {
      busyTimers[key] = null
      busyFlags[key].value = false
      if (key === 'profile') profileError.value = true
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
    if (!missionTimerKind.value) return ''
    return missionTimerKind.value === 'wait'
      ? t('Ожидание клиента', 'Client waiting')
      : t('Время маршрута', 'Trip time')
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
    abandoned: ['Заказ отменён', 'Order cancelled'],
    failed: ['Заказ завершён неудачно', 'Order failed'],
  }

  const missionResultLabel = computed(() => {
    const code = missionResult.value
    if (!code) return ''
    const e = MISSION_RESULT_LABELS[code] || MISSION_RESULT_LABELS.failed
    return t(e[0], e[1])
  })

  function applyMission(payload) {
    if (!payload || typeof payload !== 'object') return
    missionActive.value = payload.active === true && !payload.abandoned && !payload.ended
    if (missionActive.value) {
      missionResult.value = ''
    } else if (payload.ended || payload.abandoned) {
      const reason = String(payload.reason || '')
      missionResult.value = reason === 'completed'
        ? ''
        : (MISSION_RESULT_LABELS[reason] ? reason : 'failed')
    }
    missionFormat.value = String(payload.format || '')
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
      missionResult.value = ''
    }
  }

  function acceptOffer(orderId) {
    if (moduleDisabled() || acceptBusy.value) return
    pendingAcceptId.value = String(orderId == null ? '' : orderId)
    armBusy('accept')
    engineLua(`ke_mission_accept('${orderId}')`)
  }

  function declineOffers() {
    if (moduleDisabled()) return
    offersOpen.value = false
    offersList.value = []
    cancelMission()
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
    }
    profileError.value = false
    releaseBusy('profile')
  }

  function startMission(format) {
    if (moduleDisabled() || missionBusy.value) return
    profileOpen.value = false
    missionResult.value = ''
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
    if (moduleDisabled() || cancelBusy.value) return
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
    missionPrompt.value = ''
    missionFare.value = null
    missionResult.value = ''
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
    missionUrgent, missionTimerKind, missionTimeLeft,
    missionTariffLabel, missionHeading, passengerLabel, stageLabel, starsDisplay, promptLabel,
    missionResultLabel, estimatedFare, fareAvailable, distanceLabel, formatOfferDistance,
    formatOfferEta, timerTitle, timerLabel,
    applyMission, applyMissionOffers, applyMissionProfile,
    startMission, acceptOffer, declineOffers, requestProfile, closeProfile, cancelMission,
    clearMissionUi,
  }
}
