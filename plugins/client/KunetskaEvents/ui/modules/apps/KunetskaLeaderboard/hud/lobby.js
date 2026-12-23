import { computed, ref } from 'vue'

export function createLobby(core, state) {
  const { engineLua, t, toNumber } = core
  const { phase } = state

// Player-proposed race config. Lua pushes the config list via
// KunetskaProposalConfigs (built-in presets + user configs from the
// dashboard) and the vote state via KunetskaRaceProposal. The picker always
// keeps "random" first: the server picks a random built-in config.
const PROPOSAL_FORMAT_LABELS = {
  random: ['Случайный заезд', 'Random race'],
  sprint: ['Спринт', 'Sprint'],
  derby: ['Дерби', 'Derby'],
  rally: ['Ралли', 'Rally'],
  ring: ['Кольцо', 'Ring'],
  heat_final: ['Хит + финал', 'Heat + final'],
  drag: ['Драг', 'Drag'],
}
const proposalConfigs = ref([])
const proposalOpen = ref(false)
const proposalProposer = ref('')
const proposalFormat = ref('random')
const proposalConfigId = ref('')
const proposalConfigName = ref('')
const proposalConfigNameEn = ref('')
const proposalSummary = ref('')
const proposalSummaryEn = ref('')
const proposalSeconds = ref(0)
const proposalDuration = ref(0)
const proposalYes = ref(0)
const proposalNo = ref(0)
const proposalVoted = ref(false)
const proposalChoice = ref(null)
const proposalPickerOpen = ref(false)
const proposalPickerSelection = ref('random')
const proposalFilter = ref('all')
const proposalConfigsLoaded = ref(false)
const proposalConfigsError = ref(false)
let proposalKey = ''
let proposalConfigsTimer = null
// Time bar: the local countdown shrinks it between server packets, and the
// packet re-arms it to the server deadline.
const proposalBarPct = computed(() => {
  const duration = proposalDuration.value
  if (!duration || duration <= 0) return 0
  return Math.max(0, Math.min(1, proposalSeconds.value / duration))
})
const proposalBarPercent = computed(() => Math.round(proposalBarPct.value * 100))
const proposalFormatOptions = computed(() => {
  const options = [{
    key: 'random',
    format: 'random',
    name: t('Случайный заезд', 'Random race'),
    desc: t('Случайный встроенный конфиг', 'Random built-in preset'),
  }]
  for (const config of proposalConfigs.value) {
    const nameRu = String(config.name || '')
    const nameEn = String(config.nameEn || '')
    const summaryRu = String(config.summary || '')
    const summaryEn = String(config.summaryEn || '')
    const formatKey = Object.prototype.hasOwnProperty.call(PROPOSAL_FORMAT_LABELS, config.format)
      ? config.format : 'other'
    const fallback = t(
      (PROPOSAL_FORMAT_LABELS[config.format] || PROPOSAL_FORMAT_LABELS.random)[0],
      (PROPOSAL_FORMAT_LABELS[config.format] || PROPOSAL_FORMAT_LABELS.random)[1])
    const name = (nameRu || nameEn) ? t(nameRu || nameEn, nameEn || nameRu) : fallback
    const desc = (summaryRu || summaryEn) ? t(summaryRu || summaryEn, summaryEn || summaryRu) : fallback
    options.push({ key: config.id, format: formatKey, name, desc })
  }
  return options
})
const PROPOSAL_FILTER_ORDER = ['random', 'sprint', 'rally', 'ring', 'drag', 'derby', 'heat_final', 'other']
const proposalFilterOptions = computed(() => {
  const present = {}
  for (const item of proposalFormatOptions.value) present[item.format] = true
  const filters = [{ key: 'all', label: t('Все', 'All') }]
  for (const key of PROPOSAL_FILTER_ORDER) {
    if (!present[key]) continue
    const label = key === 'other'
      ? t('Другое', 'Other')
      : t(PROPOSAL_FORMAT_LABELS[key][0], PROPOSAL_FORMAT_LABELS[key][1])
    filters.push({ key, label })
  }
  return filters
})
const proposalVisibleOptions = computed(() => {
  const filter = proposalFilter.value
  if (filter === 'all') return proposalFormatOptions.value
  return proposalFormatOptions.value.filter(item => item.format === filter)
})
const proposalFormatLabel = computed(() => {
  const ru = String(proposalConfigName.value || '').trim()
  const en = String(proposalConfigNameEn.value || '').trim()
  if (ru || en) return t(ru || en, en || ru)
  const item = PROPOSAL_FORMAT_LABELS[proposalFormat.value] || PROPOSAL_FORMAT_LABELS.random
  return t(item[0], item[1])
})
const proposalSummaryLabel = computed(() => {
  const ru = String(proposalSummary.value || '').trim()
  const en = String(proposalSummaryEn.value || '').trim()
  if (!ru && !en) return ''
  return t(ru || en, en || ru)
})

// Player-proposed map change. Lua pushes the map list via KunetskaMapOptions
// and the vote state { show, proposer, seconds, yes, no, online, targetPath,
// targetName } via KunetskaMapVote. The server owns the 100% agreement check.
const mapOptions = ref([])
const mapCurrentPath = ref('')
const mapCurrentName = ref('')
const mapPickerOpen = ref(false)
const mapPickerSelection = ref('')
const mapFilter = ref('all')
const mapOptionsLoaded = ref(false)
const mapOptionsError = ref(false)
let mapOptionsTimer = null
const mapTypeOptions = computed(() => {
  const types = []
  for (const item of mapOptions.value) {
    const type = String(item.type || '').trim()
    if (type && types.indexOf(type) < 0) types.push(type)
  }
  if (types.length <= 1) return []
  return [{ key: 'all', label: t('Все', 'All') }]
    .concat(types.map(type => ({ key: type, label: type })))
})
const mapVisibleOptions = computed(() => {
  const filter = mapFilter.value
  if (filter === 'all') return mapOptions.value
  return mapOptions.value.filter(item => String(item.type || '').trim() === filter)
})
const mapVoteOpen = ref(false)
const mapVoteProposer = ref('')
const mapVoteSeconds = ref(0)
const mapVoteDuration = ref(0)
const mapVoteYes = ref(0)
const mapVoteNo = ref(0)
const mapVoteOnline = ref(0)
const mapVoteTargetPath = ref('')
const mapVoteTargetName = ref('')
const mapVoteChoice = ref(null)
const mapVoteBarPct = computed(() => {
  const duration = mapVoteDuration.value
  if (!duration || duration <= 0) return 0
  return Math.max(0, Math.min(1, mapVoteSeconds.value / duration))
})
const mapVoteBarPercent = computed(() => Math.round(mapVoteBarPct.value * 100))

// 1x1 duel in the HUD. Lua pushes KunetskaDuelPlayers / KunetskaDuelInvite /
// KunetskaDuelStatus from the ke_duel_* server events; the server owns invite
// expiry, the route pick, teleport and the race itself.
const duelPlayers = ref([])
const duelPickerOpen = ref(false)
const duelPickerSelection = ref(null)
const duelPlayersLoaded = ref(false)
const duelPlayersLoading = ref(false)
const duelPlayersError = ref(false)
let duelLoadTimer = null
const duelWaitingOpen = ref(false)
const duelTargetPid = ref(0)
const duelTargetName = ref('')
const duelWaitSeconds = ref(0)
const duelInviteOpen = ref(false)
const duelInviteFromPid = ref(0)
const duelInviteFromName = ref('')
const duelInviteSeconds = ref(0)
// Both duel countdowns are 30 s server-side; the bars show the share left.
const duelWaitPct = computed(() => Math.max(0, Math.min(1, duelWaitSeconds.value / 30)))
const duelInvitePct = computed(() => Math.max(0, Math.min(1, duelInviteSeconds.value / 30)))

let proposalTimer = null
let mapVoteTimer = null
let mapVoteKey = ''
let duelWaitTimer = null
let duelInviteTimer = null
let duelPlayersTimer = null

const proposalConfigsLoading = computed(() => proposalPickerOpen.value && !proposalConfigsLoaded.value)
const mapOptionsLoading = computed(() => mapPickerOpen.value && !mapOptionsLoaded.value)

function clearProposalConfigsTimer() {
  if (!proposalConfigsTimer) return
  clearTimeout(proposalConfigsTimer)
  proposalConfigsTimer = null
}

function startProposalConfigsTimer() {
  clearProposalConfigsTimer()
  proposalConfigsTimer = setTimeout(() => {
    proposalConfigsTimer = null
    if (!proposalPickerOpen.value || proposalConfigsLoaded.value) return
    // No answer from the engine: stop the spinner and show the error state.
    proposalConfigsLoaded.value = true
    proposalConfigsError.value = true
  }, 3000)
}

function clearMapOptionsTimer() {
  if (!mapOptionsTimer) return
  clearTimeout(mapOptionsTimer)
  mapOptionsTimer = null
}

function startMapOptionsTimer() {
  clearMapOptionsTimer()
  mapOptionsTimer = setTimeout(() => {
    mapOptionsTimer = null
    if (!mapPickerOpen.value || mapOptionsLoaded.value) return
    mapOptionsLoaded.value = true
    mapOptionsError.value = true
  }, 3000)
}

function clearDuelLoadTimer() {
  if (!duelLoadTimer) return
  clearTimeout(duelLoadTimer)
  duelLoadTimer = null
}

function startDuelLoadTimer() {
  clearDuelLoadTimer()
  duelLoadTimer = setTimeout(() => {
    duelLoadTimer = null
    if (!duelPickerOpen.value || duelPlayersLoaded.value) return
    duelPlayersLoading.value = false
    duelPlayersError.value = true
  }, 5000)
}

/* ===== Player-proposed race ===== */
// Payload from Lua: { configs: [{ id, name, nameEn, format, builtin,
// summary, summaryEn }] }. The list is capped and sanitized locally too.
function applyProposalConfigs(payload) {
  const list = payload && Array.isArray(payload.configs) ? payload.configs : []
  const cleaned = []
  for (const item of list) {
    if (!item || typeof item !== 'object') continue
    const id = String(item.id || '').trim().slice(0, 80)
    if (!id) continue
    const format = String(item.format || '').toLowerCase().replace(/[^a-z0-9_]/g, '').slice(0, 40)
    cleaned.push({
      id,
      name: String(item.name || '').trim().slice(0, 80),
      nameEn: String(item.nameEn || '').trim().slice(0, 80),
      format,
      builtin: item.builtin === true,
      summary: String(item.summary || '').trim().slice(0, 240),
      summaryEn: String(item.summaryEn || '').trim().slice(0, 240),
    })
    if (cleaned.length >= 100) break
  }
  proposalConfigs.value = cleaned
  proposalConfigsLoaded.value = true
  proposalConfigsError.value = false
  clearProposalConfigsTimer()
  if (proposalPickerSelection.value !== 'random'
      && !cleaned.some(item => item.id === proposalPickerSelection.value)) {
    proposalPickerSelection.value = 'random'
  }
  if (proposalFilter.value !== 'all'
      && !proposalFilterOptions.value.some(item => item.key === proposalFilter.value)) {
    proposalFilter.value = 'all'
  }
}

function normalizeProposalFormat(value) {
  const key = String(value || '').toLowerCase().replace(/[^a-z0-9_]/g, '')
  return Object.prototype.hasOwnProperty.call(PROPOSAL_FORMAT_LABELS, key) ? key : 'random'
}

function clearProposalTimer() {
  if (!proposalTimer) return
  clearInterval(proposalTimer)
  proposalTimer = null
}

function hideProposal() {
  clearProposalTimer()
  proposalOpen.value = false
  proposalVoted.value = false
  proposalChoice.value = null
  proposalKey = ''
  proposalDuration.value = 0
  proposalConfigId.value = ''
  proposalConfigName.value = ''
  proposalConfigNameEn.value = ''
  proposalSummary.value = ''
  proposalSummaryEn.value = ''
  proposalFormat.value = 'random'
}

function startProposalTimer() {
  clearProposalTimer()
  // Local countdown only; the server owns the result and sends "hide".
  proposalTimer = setInterval(() => {
    if (proposalSeconds.value > 0) proposalSeconds.value -= 1
  }, 1000)
}

function openProposalPicker() {
  if (proposalOpen.value || mapVoteOpen.value) return
  mapPickerOpen.value = false
  proposalPickerSelection.value = 'random'
  proposalFilter.value = 'all'
  closeDuelPicker()
  proposalPickerOpen.value = true
  proposalConfigsLoaded.value = false
  proposalConfigsError.value = false
  startProposalConfigsTimer()
  engineLua('ke_proposal_configs_request()')
}

function closeProposalPicker() {
  proposalPickerOpen.value = false
  clearProposalConfigsTimer()
}

function retryProposalConfigs() {
  if (!proposalPickerOpen.value) return
  proposalConfigsLoaded.value = false
  proposalConfigsError.value = false
  startProposalConfigsTimer()
  engineLua('ke_proposal_configs_request()')
}

function selectProposalConfig(key) {
  const id = String(key || '')
  if (id === 'random' || proposalConfigs.value.some(item => item.id === id)) {
    proposalPickerSelection.value = id
  }
}

function setProposalFilter(key) {
  const next = String(key || 'all')
  proposalFilter.value = proposalFilterOptions.value.some(item => item.key === next) ? next : 'all'
  // Keep the roving tabindex on a visible option after the list shrinks.
  const visible = proposalVisibleOptions.value
  if (visible.length && !visible.some(item => item.key === proposalPickerSelection.value)) {
    proposalPickerSelection.value = visible[0].key
  }
}

function applyProposal(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideProposal()
    return
  }
  // Never show a vote while the start sequence / race is live.
  if (phase.value === 'countdown' || phase.value === 'racing') {
    hideProposal()
    return
  }
  // A vote overlay owns the screen; close any open picker.
  mapPickerOpen.value = false
  proposalPickerOpen.value = false
  clearProposalConfigsTimer()
  closeDuelPicker()
  const proposer = String(payload.proposer || '')
  const format = normalizeProposalFormat(payload.format)
  // A genuinely new proposal drops the previous local choice; counter
  // updates keep it so the player can still change their vote.
  const key = `${proposer}|${String(payload.configId || '')}|${format}`
  const newProposal = key !== proposalKey
  if (key !== proposalKey) {
    proposalKey = key
    proposalChoice.value = null
    proposalVoted.value = false
  }
  proposalProposer.value = proposer
  proposalFormat.value = format
  proposalConfigId.value = String(payload.configId || '')
  proposalConfigName.value = String(payload.configName || '')
  proposalConfigNameEn.value = String(payload.configNameEn || '')
  proposalSummary.value = String(payload.summary || '')
  proposalSummaryEn.value = String(payload.summaryEn || '')
  const seconds = Math.max(0, Math.round(toNumber(payload.seconds, 0)))
  if (newProposal || seconds > proposalDuration.value) {
    proposalDuration.value = seconds
  }
  proposalSeconds.value = seconds
  proposalYes.value = Math.max(0, Math.round(toNumber(payload.yes, 0)))
  proposalNo.value = Math.max(0, Math.round(toNumber(payload.no, 0)))
  proposalOpen.value = true
  startProposalTimer()
}

function proposeRace(key) {
  const raw = typeof key === 'string' ? key : proposalPickerSelection.value
  const safe = String(raw || '').trim().replace(/[^A-Za-z0-9_:.-]/g, '').slice(0, 80) || 'random'
  proposalPickerOpen.value = false
  // modScript defines a no-op stub, so early clicks cannot fatal.
  engineLua(`ke_propose_race('${safe}')`)
}

function voteRace(vote) {
  const value = vote === 1 ? 1 : 0
  proposalChoice.value = value
  proposalVoted.value = true
  // The player may change their vote; the server replaces the previous one.
  engineLua(value === 1 ? 'ke_vote_race(1)' : 'ke_vote_race(0)')
}

/* ===== Player-proposed map change ===== */
function mapOptionMeta(item) {
  const type = String((item && item.type) || '')
  const path = String((item && item.path) || '')
  const parts = []
  if (type) parts.push(type)
  if (path && path === mapCurrentPath.value) parts.push(t('текущая', 'current'))
  return parts.join(' · ')
}

function selectMapOption(path) {
  mapPickerSelection.value = String(path || '')
}

function setMapFilter(key) {
  const next = String(key || 'all')
  mapFilter.value = mapTypeOptions.value.some(item => item.key === next) ? next : 'all'
  const visible = mapVisibleOptions.value
  if (visible.length && !visible.some(item => item.path === mapPickerSelection.value)) {
    mapPickerSelection.value = visible[0].path
  }
}

function ensureMapSelection() {
  const list = mapOptions.value
  if (!list.length) {
    mapPickerSelection.value = ''
    return
  }
  if (mapPickerSelection.value && list.some(item => item.path === mapPickerSelection.value)) return
  const other = list.find(item => item.path !== mapCurrentPath.value)
  mapPickerSelection.value = other ? other.path : list[0].path
}

function applyMapOptions(payload) {
  if (!payload || typeof payload !== 'object') return
  const list = Array.isArray(payload.maps) ? payload.maps : []
  const cleaned = []
  for (const item of list) {
    if (!item || typeof item !== 'object') continue
    const path = String(item.path || '').trim()
    if (!path) continue
    cleaned.push({
      path,
      name: String(item.name || '') || path,
      type: String(item.type || ''),
    })
    if (cleaned.length >= 200) break
  }
  mapOptions.value = cleaned
  mapCurrentPath.value = String(payload.current || '')
  mapCurrentName.value = String(payload.currentName || '')
  mapOptionsLoaded.value = true
  mapOptionsError.value = false
  clearMapOptionsTimer()
  if (mapFilter.value !== 'all' && !mapTypeOptions.value.some(item => item.key === mapFilter.value)) {
    mapFilter.value = 'all'
  }
  ensureMapSelection()
}

function openMapPicker() {
  if (mapVoteOpen.value) return
  closeDuelPicker()
  proposalPickerOpen.value = false
  mapPickerOpen.value = true
  mapFilter.value = 'all'
  mapOptionsLoaded.value = false
  mapOptionsError.value = false
  startMapOptionsTimer()
  ensureMapSelection()
  // Ask Lua for a fresh map list every time the panel opens.
  engineLua('ke_map_vote_request()')
}

function closeMapPicker() {
  mapPickerOpen.value = false
  clearMapOptionsTimer()
}

function retryMapOptions() {
  if (!mapPickerOpen.value) return
  mapOptionsLoaded.value = false
  mapOptionsError.value = false
  startMapOptionsTimer()
  engineLua('ke_map_vote_request()')
}

function proposeMapChange() {
  const path = String(mapPickerSelection.value || '')
  if (!/^\/levels\/[A-Za-z0-9_.\-\/]{1,110}$/.test(path) || path.includes('..')) return
  // The charset is already safe; escape quotes/backslashes defensively so the
  // engineLua call stays a single parseable Lua statement.
  const escaped = path.replace(/\\/g, '\\\\').replace(/'/g, "\\'")
  engineLua(`ke_map_vote_propose('${escaped}')`)
  mapPickerOpen.value = false
}

function clearMapVoteTimer() {
  if (!mapVoteTimer) return
  clearInterval(mapVoteTimer)
  mapVoteTimer = null
}

function hideMapVote() {
  clearMapVoteTimer()
  mapVoteOpen.value = false
  mapVoteChoice.value = null
  mapVoteKey = ''
  mapVoteDuration.value = 0
}

function startMapVoteTimer() {
  clearMapVoteTimer()
  // Local countdown only; the server owns the deadline and sends "hide".
  mapVoteTimer = setInterval(() => {
    if (mapVoteSeconds.value > 0) mapVoteSeconds.value -= 1
  }, 1000)
}

function applyMapVote(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideMapVote()
    return
  }
  // Never show a map vote while the start sequence / race is live.
  if (phase.value === 'countdown' || phase.value === 'racing') {
    hideMapVote()
    return
  }
  const proposer = String(payload.proposer || '')
  const targetPath = String(payload.targetPath || '')
  const targetName = String(payload.targetName || '')
  const key = `${proposer}|${targetPath}`
  const newProposal = key !== mapVoteKey
  if (key !== mapVoteKey) {
    // A genuinely new proposal: drop the previous local choice.
    mapVoteKey = key
    mapVoteChoice.value = null
  }
  mapVoteProposer.value = proposer
  mapVoteTargetPath.value = targetPath
  mapVoteTargetName.value = targetName || targetPath
  const seconds = Math.max(0, Math.round(toNumber(payload.seconds, 0)))
  if (newProposal || seconds > mapVoteDuration.value) {
    mapVoteDuration.value = seconds
  }
  mapVoteSeconds.value = seconds
  mapVoteYes.value = Math.max(0, Math.round(toNumber(payload.yes, 0)))
  mapVoteNo.value = Math.max(0, Math.round(toNumber(payload.no, 0)))
  mapVoteOnline.value = Math.max(0, Math.round(toNumber(payload.online, 0)))
  mapVoteOpen.value = true
  // A live vote owns the screen: hide the pickers.
  mapPickerOpen.value = false
  proposalPickerOpen.value = false
  clearMapOptionsTimer()
  clearProposalConfigsTimer()
  closeDuelPicker()
  startMapVoteTimer()
}

function voteMap(vote) {
  const value = vote === 1 ? 1 : 0
  mapVoteChoice.value = value
  // The player may change their vote; the server replaces the previous one.
  engineLua(value === 1 ? 'ke_map_vote_vote(1)' : 'ke_map_vote_vote(0)')
}

/* ===== 1x1 duel HUD ===== */
function clearDuelWaitTimer() {
  if (!duelWaitTimer) return
  clearInterval(duelWaitTimer)
  duelWaitTimer = null
}

function clearDuelInviteTimer() {
  if (!duelInviteTimer) return
  clearInterval(duelInviteTimer)
  duelInviteTimer = null
}

function clearDuelPlayersTimer() {
  if (!duelPlayersTimer) return
  clearInterval(duelPlayersTimer)
  duelPlayersTimer = null
}

function closeDuelWait() {
  clearDuelWaitTimer()
  duelWaitingOpen.value = false
  duelTargetPid.value = 0
  duelTargetName.value = ''
  duelWaitSeconds.value = 0
}

function hideDuelInvite() {
  clearDuelInviteTimer()
  duelInviteOpen.value = false
  duelInviteFromPid.value = 0
  duelInviteFromName.value = ''
  duelInviteSeconds.value = 0
}

function closeDuelPicker() {
  clearDuelPlayersTimer()
  clearDuelLoadTimer()
  duelPickerOpen.value = false
  duelPlayersLoading.value = false
}

function closeDuelOverlays() {
  closeDuelPicker()
  closeDuelWait()
  hideDuelInvite()
  duelPlayers.value = []
  duelPickerSelection.value = null
}

function startDuelWaitTimer() {
  clearDuelWaitTimer()
  duelWaitTimer = setInterval(() => {
    if (!duelWaitingOpen.value) {
      clearDuelWaitTimer()
      return
    }
    if (duelWaitSeconds.value > 0) duelWaitSeconds.value -= 1
    if (duelWaitSeconds.value <= 0) closeDuelWait()
  }, 1000)
}

function startDuelInviteTimer() {
  clearDuelInviteTimer()
  duelInviteTimer = setInterval(() => {
    if (!duelInviteOpen.value) {
      clearDuelInviteTimer()
      return
    }
    if (duelInviteSeconds.value > 0) duelInviteSeconds.value -= 1
    if (duelInviteSeconds.value <= 0) hideDuelInvite()
  }, 1000)
}

function applyDuelPlayers(payload) {
  const raw = payload && Array.isArray(payload.players)
    ? payload.players
    : (Array.isArray(payload) ? payload : [])
  const list = []
  const seen = new Set()
  for (const item of raw) {
    if (!item || typeof item !== 'object') continue
    const pid = Math.trunc(toNumber(item.pid, -1))
    if (pid < 0 || seen.has(pid)) continue
    seen.add(pid)
    const name = String(item.name || '').trim() || `ID ${pid}`
    list.push({ pid, name })
    if (list.length >= 64) break
  }
  duelPlayers.value = list
  duelPlayersLoaded.value = true
  duelPlayersLoading.value = false
  duelPlayersError.value = false
  clearDuelLoadTimer()
  if (duelPickerSelection.value !== null
      && !list.some(item => item.pid === duelPickerSelection.value)) {
    duelPickerSelection.value = null
  }
}

function openDuelPicker() {
  if (proposalOpen.value || mapVoteOpen.value || duelWaitingOpen.value || duelInviteOpen.value) return
  proposalPickerOpen.value = false
  mapPickerOpen.value = false
  clearProposalConfigsTimer()
  clearMapOptionsTimer()
  duelPickerSelection.value = null
  duelPlayers.value = []
  duelPlayersLoaded.value = false
  duelPlayersLoading.value = true
  duelPlayersError.value = false
  duelPickerOpen.value = true
  startDuelLoadTimer()
  // Fresh online list on every open; poll while the picker stays open.
  engineLua('ke_duel_request()')
  clearDuelPlayersTimer()
  duelPlayersTimer = setInterval(() => {
    if (!duelPickerOpen.value) {
      clearDuelPlayersTimer()
      return
    }
    engineLua('ke_duel_request()')
  }, 3000)
}

function selectDuelPlayer(pid) {
  const value = Math.trunc(toNumber(pid, -1))
  if (value < 0) return
  if (duelPlayers.value.some(item => item.pid === value)) {
    duelPickerSelection.value = value
  }
}

function retryDuelPlayers() {
  if (!duelPickerOpen.value) return
  duelPlayersLoading.value = true
  duelPlayersError.value = false
  startDuelLoadTimer()
  engineLua('ke_duel_request()')
}

function challengeDuelPlayer() {
  const pid = duelPickerSelection.value
  if (pid === null || pid === undefined) return
  const chosen = duelPlayers.value.find(item => item.pid === pid)
  closeDuelPicker()
  duelTargetPid.value = pid
  duelTargetName.value = chosen ? chosen.name : ''
  duelWaitSeconds.value = 30
  duelWaitingOpen.value = true
  startDuelWaitTimer()
  engineLua(`ke_duel_challenge(${Number(pid)})`)
}

function cancelDuelWait() {
  const pid = Number(duelTargetPid.value) || 0
  closeDuelWait()
  engineLua('ke_duel_cancel(' + pid + ')')
}

function applyDuelInvite(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideDuelInvite()
    return
  }
  // Never show an invite over a live start/race.
  if (phase.value === 'countdown' || phase.value === 'racing') {
    hideDuelInvite()
    return
  }
  const fromPid = Math.trunc(toNumber(payload.fromPid, -1))
  if (fromPid < 0) {
    hideDuelInvite()
    return
  }
  duelInviteFromPid.value = fromPid
  duelInviteFromName.value = String(payload.fromName || '').trim() || `ID ${fromPid}`
  duelInviteSeconds.value = Math.max(0, Math.round(toNumber(payload.seconds, 30)))
  duelInviteOpen.value = true
  closeDuelPicker()
  startDuelInviteTimer()
}

function respondDuelInvite(accept) {
  const fromPid = Number(duelInviteFromPid.value) || 0
  const flag = accept === 1 ? 1 : 0
  hideDuelInvite()
  engineLua(`ke_duel_respond(${fromPid}, ${flag})`)
}

function applyDuelStatus(payload) {
  if (!payload || typeof payload !== 'object') return
  const status = String(payload.status || '').toLowerCase()
  if (status === 'sent') {
    const pid = Math.trunc(toNumber(payload.pid, duelTargetPid.value || 0))
    duelTargetPid.value = pid
    if (payload.name) duelTargetName.value = String(payload.name)
    duelWaitSeconds.value = Math.max(1, Math.round(toNumber(payload.seconds, 30)))
    duelWaitingOpen.value = true
    closeDuelPicker()
    startDuelWaitTimer()
  } else if (status === 'accepted') {
    closeDuelWait()
    hideDuelInvite()
    closeDuelPicker()
  } else if (status === 'declined' || status === 'expired' || status === 'cancelled') {
    closeDuelWait()
    if (status === 'expired' || status === 'cancelled') hideDuelInvite()
  } else if (status === 'error') {
    closeDuelWait()
  }
}

  return { proposalConfigs, proposalOpen, proposalProposer,
    proposalFormat, proposalConfigId, proposalConfigName, proposalConfigNameEn,
    proposalSummary, proposalSummaryEn, proposalSeconds, proposalDuration, proposalYes, proposalNo,
    proposalVoted, proposalChoice, proposalBarPct, proposalBarPercent, proposalConfigsLoading,
    proposalConfigsError, proposalPickerOpen, proposalPickerSelection, proposalFilter,
    proposalFilterOptions, proposalVisibleOptions, proposalFormatOptions,
    proposalFormatLabel, proposalSummaryLabel, mapOptions, mapOptionsLoading, mapOptionsError,
    duelPlayersLoaded, duelPlayersLoading, duelPlayersError,
    mapCurrentPath, mapCurrentName, mapPickerOpen, mapPickerSelection, mapFilter, mapTypeOptions,
    mapVisibleOptions, mapVoteOpen, mapVoteProposer, mapVoteSeconds, mapVoteDuration,
    mapVoteBarPct, mapVoteBarPercent, mapVoteYes, mapVoteNo, mapVoteOnline, mapVoteTargetPath,
    mapVoteTargetName, mapVoteChoice, duelPlayers, duelPickerOpen, duelPickerSelection,
    duelWaitingOpen, duelTargetPid, duelTargetName, duelWaitSeconds, duelWaitPct, duelInviteOpen,
    duelInviteFromPid, duelInviteFromName, duelInviteSeconds, duelInvitePct, proposalTimer,
    mapVoteTimer, mapVoteKey, duelWaitTimer, duelInviteTimer, duelPlayersTimer,
    normalizeProposalFormat, clearProposalTimer, hideProposal, startProposalTimer,
    openProposalPicker, closeProposalPicker, retryProposalConfigs, selectProposalConfig,
    setProposalFilter, applyProposalConfigs, applyProposal, proposeRace, voteRace,
    mapOptionMeta, selectMapOption, setMapFilter, ensureMapSelection, applyMapOptions,
    openMapPicker, closeMapPicker, retryMapOptions, proposeMapChange, clearMapVoteTimer,
    hideMapVote, startMapVoteTimer, applyMapVote, voteMap, clearDuelWaitTimer,
    clearDuelInviteTimer, clearDuelPlayersTimer, clearProposalConfigsTimer,
    clearMapOptionsTimer, clearDuelLoadTimer, closeDuelWait, hideDuelInvite, closeDuelPicker,
    closeDuelOverlays, startDuelWaitTimer, startDuelInviteTimer, applyDuelPlayers,
    openDuelPicker, selectDuelPlayer, retryDuelPlayers, challengeDuelPlayer, cancelDuelWait,
    applyDuelInvite, respondDuelInvite, applyDuelStatus }
}
