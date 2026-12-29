import { computed, ref } from 'vue'

export function createMissions(core) {
  const { engineLua, toNumber, t } = core

  const missionActive = ref(false)
  const missionFormat = ref('')
  const missionTariff = ref('')
  const missionStage = ref('')
  const missionPassenger = ref('')
  const missionDestination = ref('')
  const missionStars = ref(5)
  const missionScore = ref(0)
  const missionPrompt = ref('')
  const missionDistance = ref(0)
  const offersOpen = ref(false)
  const offersList = ref([])
  const profileOpen = ref(false)
  const profileData = ref(null)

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
    const kind = missionFormat.value === 'taxi' ? t('ТАКСИ', 'TAXI') : t('ДОСТАВКА', 'DELIVERY')
    return missionTariffLabel.value ? `${kind} · ${missionTariffLabel.value}` : kind
  })

  function formatOfferDistance(distance) {
    const d = Math.round(Number(distance) || 0)
    return d >= 1000 ? (d / 1000).toFixed(1) + ' ' + t('км', 'km') : d + ' ' + t('м', 'm')
  }

  const TARIFF_RATES = {
    econom: { base: 50, perKm: 25 },
    comfort: { base: 80, perKm: 40 },
    comfortPlus: { base: 120, perKm: 60 },
    business: { base: 200, perKm: 100 },
    cargo: { base: 80, perKm: 40 },
  }

  const estimatedFare = computed(() => {
    if (!missionActive.value) return 0
    const rates = TARIFF_RATES[missionTariff.value]
    if (!rates) return 0
    const km = missionDistance.value / 1000
    return Math.round(rates.base + km * rates.perKm)
  })

  const distanceLabel = computed(() => {
    const d = missionDistance.value
    if (d >= 1000) return (d / 1000).toFixed(1) + ' км'
    return Math.round(d) + ' м'
  })

  const stageLabel = computed(() => {
    if (missionFormat.value === 'taxi') {
      if (missionStage.value === 'to_pickup') return t('К пассажиру', 'To passenger')
      if (missionStage.value === 'to_dropoff') return t('К месту высадки', 'To dropoff')
    } else {
      if (missionStage.value === 'to_pickup') return t('К грузу', 'To cargo')
      if (missionStage.value === 'to_dropoff') return t('К месту доставки', 'To delivery')
    }
    if (missionStage.value === 'loading') return t('Погрузка', 'Loading')
    if (missionStage.value === 'unloading') return t('Выгрузка', 'Unloading')
    return ''
  })

  const starsDisplay = computed(() => '★'.repeat(missionStars.value) + '☆'.repeat(Math.max(0, 5 - missionStars.value)))

  // The mod handles the door cycle automatically; the driver just waits.
  const promptLabel = computed(() => {
    if (missionPrompt.value !== 'wait_loading') return ''
    if (missionFormat.value === 'taxi') {
      return missionStage.value === 'unloading'
        ? t('Пассажир выходит…', 'Passenger exiting…')
        : t('Пассажир садится…', 'Passenger boarding…')
    }
    return missionStage.value === 'unloading'
      ? t('Груз выгружается…', 'Cargo unloading…')
      : t('Груз загружается…', 'Cargo loading…')
  })

  function applyMission(payload) {
    if (!payload || typeof payload !== 'object') return
    missionActive.value = payload.active === true
    missionFormat.value = String(payload.format || '')
    missionTariff.value = String(payload.tariff || '')
    missionStage.value = String(payload.stage || '')
    missionPassenger.value = String(payload.passenger || '')
    missionDestination.value = String(payload.destination || '')
    missionStars.value = Math.max(0, Math.min(5, Math.round(toNumber(payload.stars, 5))))
    missionScore.value = Math.max(0, Math.round(toNumber(payload.score, 0)))
    missionPrompt.value = String(payload.prompt || '')
    missionDistance.value = Math.max(0, toNumber(payload.distance_to_target, 0))
    if (!missionActive.value) missionPrompt.value = ''
    if (missionActive.value) {
      offersOpen.value = false
      offersList.value = []
    }
  }

  function applyMissionOffers(payload) {
    if (!payload || !Array.isArray(payload.offers)) return
    offersList.value = payload.offers.map((o, i) => ({
      index: i + 1,
      passenger: String(o.passenger || ''),
      distance: Math.round(Number(o.distance) || 0),
      x: Number(o.x) || 0, y: Number(o.y) || 0, z: Number(o.z) || 0,
    }))
    offersOpen.value = offersList.value.length > 0
    if (offersOpen.value) missionActive.value = false
  }

  function acceptOffer(index) {
    offersOpen.value = false
    engineLua(`ke_mission_accept('${index}')`)
  }

  function declineOffers() {
    offersOpen.value = false
    offersList.value = []
    cancelMission()
  }

  function applyMissionProfile(payload) {
    if (!payload || typeof payload !== 'object') return
    profileData.value = {
      total: Math.max(0, Math.round(toNumber(payload.total, 0))),
      score: Math.max(0, Math.round(toNumber(payload.score, 0))),
      avgStars: Math.round(toNumber(payload.avgStars, 0) * 10) / 10,
      bestStreak: Math.max(0, Math.round(toNumber(payload.bestStreak, 0))),
      failures: Math.max(0, Math.round(toNumber(payload.failures, 0))),
      tariff: String(payload.tariff || ''),
    }
    profileOpen.value = true
  }

  function startMission(format) {
    engineLua(`ke_mission_start('${format}')`)
  }

  function requestProfile() {
    engineLua('ke_mission_profile()')
  }

  function cancelMission() {
    engineLua('ke_mission_cancel()')
  }

  function closeProfile() {
    profileOpen.value = false
  }

  return {
    missionActive, missionFormat, missionTariff, missionStage,
    missionPassenger, missionDestination, missionStars, missionScore,
    missionPrompt, missionDistance, offersOpen, offersList, profileOpen, profileData,
    missionTariffLabel, missionHeading, stageLabel, starsDisplay, promptLabel,
    estimatedFare, distanceLabel, formatOfferDistance,
    applyMission, applyMissionOffers, applyMissionProfile,
    startMission, acceptOffer, declineOffers, requestProfile, closeProfile, cancelMission,
  }
}
