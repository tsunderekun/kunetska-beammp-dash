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
    if (!missionActive.value) missionPrompt.value = ''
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

  function closeProfile() {
    profileOpen.value = false
  }

  return {
    missionActive, missionFormat, missionTariff, missionStage,
    missionPassenger, missionDestination, missionStars, missionScore,
    missionPrompt, profileOpen, profileData,
    missionTariffLabel, stageLabel, starsDisplay, promptLabel,
    applyMission, applyMissionProfile,
    startMission, requestProfile, closeProfile,
  }
}
