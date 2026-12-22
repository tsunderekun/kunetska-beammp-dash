export function createRace(core, state, deps) {
  const { toNumber, engineLua } = core
  const {
    mode, phase, elapsed, players, intro, introVisible,
    countdown, countdownVisible, resultVisible, isCountdownGo, normalizePlayer,
    applyRaceTrack,
  } = state
  const { rouletteVisible, hideRoulette, mysteryVisible, hideMystery, resetRouletteReplayState } = deps.effects
  const { armResultAutoHide, isResultActive, RESULT_AUTOHIDE_MS, RESULT_FINISH_MS } = deps.result
  const { boostVisible, boostCharges, resetBoostPanel, clearRecoverCooldown } = deps.boost
  const { hideAbilitiesIfActive } = deps.abilities
  const { hideRingIfActive } = deps.ring
  const { readyOpen, hideReadyCheck } = deps.ready
  const {
    proposalOpen, hideProposal, mapPickerOpen, closeMapPicker,
    proposalPickerOpen, closeProposalPicker, mapVoteOpen, hideMapVote,
    duelPickerOpen, duelWaitingOpen, duelInviteOpen, closeDuelOverlays,
  } = deps.lobby

let countdownTimer = null

function applyStandings(data) {
  if (!data || typeof data !== 'object') return
  const previousPhase = phase.value
  mode.value = typeof data.mode === 'string' && data.mode !== '' ? data.mode : 'race'
  phase.value = typeof data.phase === 'string' && data.phase !== '' ? data.phase : 'idle'
  elapsed.value = Math.max(0, Math.trunc(toNumber(data.elapsed, 0)))
  if (Object.prototype.hasOwnProperty.call(data, 'track')) applyRaceTrack(data.track)
  const list = Array.isArray(data.players) ? data.players : []
  players.value = list.map(normalizePlayer)

  // A proposal vote is lobby-only; drop it the moment start/race begins.
  if ((phase.value === 'countdown' || phase.value === 'racing') && proposalOpen.value) {
    hideProposal()
  }
  if (phase.value === 'countdown' || phase.value === 'racing') {
    if (mapPickerOpen.value) closeMapPicker()
    if (proposalPickerOpen.value) closeProposalPicker()
    if (mapVoteOpen.value) hideMapVote()
    if (duelPickerOpen.value || duelWaitingOpen.value || duelInviteOpen.value) closeDuelOverlays()
  }

  // Ready-check lives in its own pre-start phase: a countdown/racing packet
  // means the window is over. Idle is ambiguous (the HUD may mount before the
  // ready phase is announced), so ke_prepare/ke_stop close that case instead.
  if (readyOpen.value && (phase.value === 'countdown' || phase.value === 'racing')) {
    hideReadyCheck()
  }

  if (!rouletteVisible.value
      && (previousPhase === 'racing' || previousPhase === 'finished')
      && (phase.value === 'idle' || phase.value === 'countdown')) {
    // A new prepare: allow the same roulette payload to play again. Do not
    // clear the keys while a reel is visible — a late standings packet must
    // not let the safety re-send restart the current animation.
    resetRouletteReplayState()
  }

  if (phase.value === 'racing' || phase.value === 'finished' || phase.value === 'idle') {
    introVisible.value = false
  }
  if (phase.value === 'racing' && !isCountdownGo.value) {
    countdownVisible.value = false
  }
  if ((phase.value === 'racing' || phase.value === 'finished') && rouletteVisible.value) {
    // Never leave the pre-race roulette on screen once the race has started.
    hideRoulette()
  }
  if (phase.value === 'idle' || phase.value === 'countdown' || phase.value === 'finished') {
    // ke_prepare (idle/countdown) and ke_stop/race end cancel the mystery
    // reel: the corner panel and every one of its timers go with the race.
    if (mysteryVisible.value) hideMystery()
  }
  if (phase.value === 'idle' || phase.value === 'finished') {
    // The boost panel belongs to a live race; reset it on stop/new prepare
    // even if the last Lua packet was missed.
    if (boostVisible.value || boostCharges.value > 0) resetBoostPanel()
  }
  if (phase.value === 'idle') {
    // The ring panel is tied to a race; Lua also sends show=false on stop,
    // this is the fallback if that packet is missed.
    hideRingIfActive()
  }
  if (phase.value !== 'racing') clearRecoverCooldown()
  if (phase.value !== 'racing') {
    // Ability slots belong to a live race only.
    hideAbilitiesIfActive()
  } else if (previousPhase !== 'racing') {
    // A roster packet can race ahead of the standings phase flip; ask again now
    // that the HUD is really in the racing phase.
    engineLua('ke_ability_request()')
  }
  if (phase.value === 'finished') {
    // Let the player read the final table, then give the screen back. If the
    // local player finished earlier, the table was held during "racing"; make
    // sure it is up as the phase flips and keep the usual 8 s reading window.
    if (previousPhase !== 'finished' && isResultActive()) {
      resultVisible.value = true
    }
    if (resultVisible.value) {
      armResultAutoHide(RESULT_FINISH_MS, false)
    }
  } else if ((phase.value === 'idle' || phase.value === 'countdown')
      && previousPhase === 'racing'
      && resultVisible.value) {
    // Race stopped/reset before it reached "finished": keep the old short
    // auto-hide instead of holding the table forever.
    armResultAutoHide(RESULT_AUTOHIDE_MS, false)
  }
}

function applyIntro(payload) {
  if (!payload || typeof payload !== 'object') return
  if (Object.prototype.hasOwnProperty.call(payload, 'track')) applyRaceTrack(payload.track)
  if (payload.show === false) {
    introVisible.value = false
    return
  }
  const hp = payload.hp === null || payload.hp === undefined ? null : Math.round(toNumber(payload.hp, 0))
  intro.value = {
    name: String(payload.name || ''),
    hp: hp && hp > 0 ? hp : null,
    classKey: String(payload.classKey || 'unknown').toLowerCase(),
    classLabel: String(payload.classLabel || '?'),
    modeLabel: String(payload.modeLabel || ''),
  }
  introVisible.value = true
}

function applyCountdown(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    countdownVisible.value = false
    if (countdownTimer) {
      clearTimeout(countdownTimer)
      countdownTimer = null
    }
    return
  }
  countdown.value = String(payload.value ?? '')
  countdownVisible.value = true
  // Duel overlays belong to the lobby; the 3-2-1 countdown owns the screen.
  if (duelPickerOpen.value || duelWaitingOpen.value || duelInviteOpen.value) closeDuelOverlays()
  if (countdownTimer) {
    clearTimeout(countdownTimer)
    countdownTimer = null
  }
  if (isCountdownGo.value) {
    if (rouletteVisible.value) hideRoulette()
    countdownTimer = setTimeout(() => {
      countdownVisible.value = false
      countdownTimer = null
    }, 900)
  }
}

function clearCountdownTimer() {
  if (countdownTimer) {
    clearTimeout(countdownTimer)
    countdownTimer = null
  }
}

  return { countdownTimer, applyStandings, applyIntro, applyCountdown, clearCountdownTimer }
}
