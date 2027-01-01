<template>
  <div v-if="modulesHud" class="kl-root" :class="[`kl-mode-${mode}`, `kl-phase-${phase}`, `kl-format-${raceFormat || 'none'}`, `kl-zoom-${hudPrefs.scale}`, { 'kl-compact': isCompact, 'kl-settings-open': settingsOpen, 'kl-work': hudScreen === 'work' }]" :style="hudStyleVars">
    <header class="kl-header">
      <div class="kl-head-main">
        <div v-if="hudScreen === 'races'" class="kl-head-left">
          <span class="kl-mode">{{ headerTitle }}</span>
          <span class="kl-phase">{{ phaseLabel }}</span>
        </div>
        <button v-if="hudScreen === 'work' && modulesMissions" type="button" class="kl-profile-btn" :class="{ 'kl-profile-btn-on': profileOpen }" :aria-expanded="profileOpen" aria-controls="km-profile-panel" :aria-label="t('Профиль водителя', 'Driver profile')" :title="profileOpen ? t('Скрыть профиль', 'Hide profile') : t('Профиль водителя', 'Driver profile')" :aria-busy="profileBusy && !profileData" :disabled="missionActive || (offersOpen && offersList.length > 0) || busViewKey !== 'idle' || busBusy" @click="profileOpen ? closeProfile() : requestProfile()"
        ><svg viewBox="0 0 24 24" class="kl-icon" aria-hidden="true"><path d="M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zm-7 8a7 7 0 0 1 14 0" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg><span class="kl-profile-label">{{ t('Профиль', 'Profile') }}</span></button>
        <div class="kl-head-right">
          <ElapsedClock v-if="hudScreen === 'races'" :source="elapsedSource" />
          <template v-if="hudScreen === 'races'"><button v-if="resultReopenVisible" type="button" class="kl-reopen" :title="t('Показать итоги заезда', 'Show race results')" @click="reopenResult">{{ t('Итоги', 'Results') }}</button></template>
          <button type="button" class="kl-gear" :class="{ 'kl-gear-on': settingsOpen }" :title="t('Настройки HUD', 'HUD settings') + ' (/ke)'" :aria-label="t('Настройки HUD', 'HUD settings')" :aria-expanded="settingsOpen" @click="toggleSettings"
          ><svg viewBox="0 0 24 24" class="kl-icon" aria-hidden="true"><path d="M12 8.4a3.6 3.6 0 1 0 0 7.2 3.6 3.6 0 0 0 0-7.2zm7.6 4.7v-2.2l-2-.5a5.8 5.8 0 0 0-.7-1.6l1.1-1.8-1.6-1.6-1.8 1.1a5.8 5.8 0 0 0-1.6-.7l-.5-2H9.3l-.5 2a5.8 5.8 0 0 0-1.6.7L5.4 7 3.8 8.6 4.9 10.4a5.8 5.8 0 0 0-.7 1.6l-2 .5v2.2l2 .5c.2.6.4 1.1.7 1.6l-1.1 1.8 1.6 1.6 1.8-1.1c.5.3 1 .5 1.6.7l.5 2h2.2l.5-2c.6-.2 1.1-.4 1.6-.7l1.8 1.1 1.6-1.6-1.1-1.8c.3-.5.5-1 .7-1.6l2-.5z" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg></button>
          <div class="kl-screen-switch" role="group" :aria-label="t('Экран HUD', 'HUD screen')">
            <button type="button" class="kl-screen-btn" @click="prevScreen" :aria-label="t('Предыдущий экран', 'Previous screen')">‹</button>
            <span class="kl-screen-label" aria-live="polite">{{ hudScreenLabel }}</span>
            <button type="button" class="kl-screen-btn" @click="nextScreen" :aria-label="t('Следующий экран', 'Next screen')">›</button>
          </div>
        </div>
      </div>
      <div v-if="hudScreen === 'races' && (phase === 'racing' || (!isCompact && (trackName || fairnessLimit > 0 || fairnessViolationText)))" class="kl-head-extra">
        <div class="kl-chips">
          <span v-if="trackName" v-show="!isCompact && phase !== 'racing' && phase !== 'countdown'" class="kl-track" :title="t(`Трасса: ${trackName}`, `Track: ${trackName}`)">{{ trackName }}</span>
          <span v-if="fairnessLimit > 0" class="kl-resets" :class="{ 'kl-resets-hot': fairnessResets >= fairnessLimit }" :title="t(`Fairness: ресетов ${fairnessResets} из ${fairnessLimit}`, `Fairness: resets ${fairnessResets} of ${fairnessLimit}`)">{{ t('ресеты', 'resets') }} {{ fairnessResets }}/{{ fairnessLimit }}</span>
          <span v-if="fairnessViolationText" class="kl-resets" :class="{ 'kl-resets-hot': fairnessViolation && fairnessViolation.mode === 'disq' }" :title="fairnessViolationTitle">{{ fairnessViolationText }}</span>
        </div>
        <button v-if="phase === 'racing'" type="button" class="kl-recover" :disabled="recoverCooldown > 0" :title="t('Восстановить машину на ближайшем чекпоинте или дороге', 'Recover the car to the nearest checkpoint or road') + ' · ' + t('клавиша Y (меняется в управлении)', 'key Y (remappable in controls)')" :aria-label="t('Восстановить машину', 'Recover car')" @click="useRecover">{{ recoverCooldown > 0 ? t('Восстановление ' + recoverCooldown + 'с', 'Recover ' + recoverCooldown + 's') : t('Восстановить', 'Recover') }}</button>
      </div>
    </header>

    <!-- Screen: Races (leaderboard, lobby actions, race soundtrack). -->
    <div v-if="hudScreen === 'races'" class="kl-screen kl-screen--races">
    <!-- Ring format: lap counter, current lap clock and best lap. In-flow under
         the header, so it never covers the table, abilities or speedometer.
         Lua pushes KunetskaRing on prepare/GO/laps/finish/stop. -->
    <div v-if="ringPanelVisible" class="kl-ring" :class="{ 'kl-ring-done': ringFinished }" role="group" :aria-label="ringAriaLabel">
      <div class="kl-ring-main">
        <span class="kl-ring-lap">{{ t(`КРУГ ${ringLap}/${ringTotal}`, `LAP ${ringLap}/${ringTotal}`) }}</span>
        <span v-if="ringFinished" class="kl-ring-fin">{{ t('ФИНИШ', 'FINISH') }}</span>
        <RingClock :source="ringClockSource" />
      </div>
      <div class="kl-ring-best">
        <span>{{ t('ЛУЧШИЙ КРУГ', 'BEST LAP') }}</span>
        <span class="kl-ring-best-val">{{ ringBestLap !== null ? fmtLapTime(ringBestLap) : '—' }}</span>
      </div>
      <div v-if="ringLastLap !== null" class="kl-ring-best kl-ring-last" :class="{ 'kl-ring-last-best': ringLastLap === ringBestLap }">
        <span>{{ t('ПОСЛЕДНИЙ КРУГ', 'LAST LAP') }}</span>
        <span class="kl-ring-last-val">{{ fmtLapTime(ringLastLap) }}</span>
      </div>
    </div>

    <!-- Fairness reset notice. In-flow and pointer-transparent, so it never
         covers the boost/music/mystery/proposal panels or the intro/result
         overlays, and never blocks game input. -->
    <Transition name="klf-fade">
      <div
        v-if="fairnessNotice && !isCompact"
        class="kl-fairness-toast"
        :class="`kl-fairness-${fairnessNotice.kind}`"
        role="status"
        aria-live="polite"
      >{{ fairnessNotice.text }}</div>
    </Transition>

    <div v-if="proposeVisible" class="kl-lobby-actions">
      <button type="button" class="kl-propose" :disabled="proposalOpen || mapVoteOpen || proposalPickerOpen || mapPickerOpen || duelPickerOpen" :title="proposalOpen || mapVoteOpen ? t('Голосование уже идёт', 'A vote is already running') : t('Выбрать конфиг заезда и предложить его игрокам', 'Pick a race config and propose it to players')" @click="openProposalPicker">{{ t('Предложить заезд', 'Propose race') }}</button>
      <button type="button" class="kl-propose kl-propose-duel" :disabled="proposalOpen || mapVoteOpen || mapPickerOpen || proposalPickerOpen || duelPickerOpen || duelWaitingOpen || duelInviteOpen" :aria-label="t('Дуэль 1×1', 'Duel 1×1')" :title="duelWaitingOpen ? t('Вызов на дуэль уже отправлен', 'A duel challenge is already pending') : t('Вызвать игрока на дуэль 1×1 в HUD', 'Challenge a player to a 1×1 duel in the HUD')" @click="openDuelPicker">{{ t('Дуэль', 'Duel') }}</button>
      <button type="button" class="kl-propose kl-propose-map" :aria-label="t('Карта', 'Map')" :disabled="proposalOpen || mapVoteOpen || mapPickerOpen || proposalPickerOpen || duelPickerOpen" :title="mapVoteOpen ? t('Голосование за карту уже идёт', 'A map vote is already running') : (proposalOpen ? t('Голосование уже идёт', 'A vote is already running') : t('Сменить карту голосованием', 'Vote to change the map'))" @click="openMapPicker"><svg viewBox="0 0 24 24" class="kl-icon" aria-hidden="true"><path d="M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2V6zM9 4v14M15 6v14" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/></svg></button>
    </div>

    <div v-if="hudPrefs.showLeaderboard && players.length" class="kl-table" role="table" :aria-label="t('Таблица лидеров', 'Leaderboard')">
      <div class="kl-row kl-head" :class="rowModeClass" role="row">
        <span class="kl-cell kl-place" role="columnheader">#</span>
        <span class="kl-cell kl-name" role="columnheader">{{ t('Пилот', 'Driver') }}</span>
        <template v-if="isDerby">
          <span class="kl-cell kl-score" role="columnheader">{{ t('Очки', 'Score') }}</span>
        </template>
        <template v-else>
          <span v-if="!isCompact" class="kl-cell kl-dist" role="columnheader">{{ t('Дист.', 'Dist.') }}</span>
          <span class="kl-cell kl-time" role="columnheader">{{ t('Время', 'Time') }}</span>
          <span v-if="!isCompact" class="kl-cell kl-pen" role="columnheader">{{ t('Штр.', 'Pen.') }}</span>
        </template>
      </div>

      <div
        v-for="p in players"
        :key="p.key"
        class="kl-row kl-data"
        :class="[rowModeClass, rowClass(p)]"
        role="row"
      >
        <span class="kl-cell kl-place" role="cell">{{ p.disq ? '—' : p.place }}</span>
        <span class="kl-cell kl-name" :title="p.name" role="cell">
          <span class="kl-name-text">{{ p.name || '—' }}</span>
          <span v-if="p.finished" class="kl-flag kl-finish-mark">✓</span>
          <span v-else-if="p.disq" class="kl-flag kl-disq-mark">✕</span>
        </span>

        <template v-if="isDerby">
          <span class="kl-cell kl-score" role="cell">{{ fmtScore(p.score) }}</span>
          <span v-if="!isCompact" class="kl-detail" role="cell">
            {{ t('урон', 'damage') }} {{ fmtScore(p.damage) }} · {{ t('время', 'time') }} {{ fmtScore(p.timePoints) }} · {{ t('ремонт', 'repair') }} {{ fmtScore(p.repair) }}
          </span>
        </template>

        <template v-else>
          <span v-if="!isCompact" class="kl-cell kl-dist" role="cell">{{ fmtDist(p.dist) }}</span>
          <span class="kl-cell kl-time" role="cell">{{ p.finished ? fmtTime(p.finishTime) : '—' }}</span>
          <span v-if="!isCompact" class="kl-cell kl-pen" :class="{ 'kl-pen-active': p.penalty > 0 }" role="cell">{{ fmtPenalty(p.penalty) }}</span>
        </template>
      </div>
    </div>

    <div v-else-if="hudPrefs.showLeaderboard" class="kl-empty">{{ emptyLabel }}</div>

    <div v-if="isDerby && players.length && !isCompact" class="kl-footnote">
      {{ t('Очки = урон + время − ремонт', 'Score = damage + time − repair') }}
    </div>
    </div>

    <!-- Screen: Work (solo taxi/delivery missions). -->
    <div v-if="hudScreen === 'work'" class="kl-screen kl-screen--work">
      <div v-if="modulesMissions && radioAvailable && hudPrefs.showMusic" class="km-radio" role="group" :aria-label="t('Радио водителя', 'Driver radio')">
        <button type="button" class="km-radio-btn" :aria-label="t('Предыдущий трек', 'Previous track')" :title="t('Предыдущий трек', 'Previous track')" @click="radioStep(-1)">‹</button>
        <button type="button" class="km-radio-btn" :aria-label="radioPlaying ? t('Пауза', 'Pause') : t('Играть', 'Play')" :title="radioPlaying ? t('Пауза', 'Pause') : t('Играть', 'Play')" @click="toggleRadio">{{ radioPlaying ? '⏸' : '▶' }}</button>
        <button type="button" class="km-radio-btn" :aria-label="t('Следующий трек', 'Next track')" :title="t('Следующий трек', 'Next track')" @click="radioStep(1)">›</button>
        <span class="km-radio-label">{{ radioPlaying ? t('Радио', 'Radio') : t('Радио выкл', 'Radio off') }}</span>
      </div>
      <p v-if="missionActionError" class="km-action-error" role="status">{{ missionActionError }}</p>
      <p v-if="busError && !missionActive && !missionBrowsing && !missionResultLabel && !missionResultSummary" class="km-action-error" role="status">{{ busErrorLabel }}</p>
      <div class="kl-work-content">
        <template v-if="modulesMissions && offersOpen && offersList.length > 0">
          <section class="km-active km-offers-wrap" role="region" :aria-label="t('Выберите заказ', 'Choose an order')">
            <header class="km-head">
              <span class="km-dot" :class="{ 'km-dot--delivery': missionFormat === 'delivery' }"></span>
              <span class="km-title">{{ t('Выберите заказ', 'Choose an order') }}</span>
            </header>
            <div class="km-offers-list">
              <button v-for="offer in offersList" :key="offer.orderId || offer.index" type="button"
                class="km-offer-card" :class="{ 'km-offer-card--urgent': offer.urgent }" :disabled="acceptBusy || cancelBusy" :aria-busy="acceptBusy"
                @click="acceptOffer(offer.orderId || offer.index)">
                <span class="km-offer-top">
                  <span class="km-offer-name" :title="offer.passenger">{{ offer.passenger }}</span>
                  <span v-if="offer.urgent" class="km-urgent"><span aria-hidden="true">⚡</span> {{ t('Срочно', 'Urgent') }}</span>
                  <span class="km-offer-dist">{{ formatOfferDistance(offer.distance) }}</span>
                </span>
                <span class="km-offer-route" :title="`${offer.pickupLabel || t('Точка на карте', 'Map point')} → ${offer.destination || t('Точка на карте', 'Map point')}`">{{ offer.pickupLabel || t('Точка на карте', 'Map point') }} → {{ offer.destination || t('Точка на карте', 'Map point') }}</span>
                <span class="km-offer-bottom"><span>ETA {{ formatOfferEta(offer.eta) }}</span><span v-if="missionFormat === 'delivery' && offer.weightKg > 0" class="km-offer-weight">{{ offer.weightKg }} {{ t('кг', 'kg') }}</span><span class="km-offer-fare">{{ offer.fare }} ₽</span></span>
              </button>
            </div>
            <button type="button" class="km-cancel" :disabled="cancelBusy || acceptBusy" :aria-busy="cancelBusy" @click="declineOffers">{{ t('Отказаться', 'Decline') }}</button>
          </section>
        </template>
        <template v-else-if="modulesMissions && missionActive">
          <section class="km-active" role="region" aria-labelledby="km-mission-title">
            <header class="km-head">
              <span class="km-dot" :class="{ 'km-dot--delivery': missionFormat === 'delivery' }"></span>
              <span id="km-mission-title" class="km-title">{{ missionHeading }}</span>
              <span v-if="missionUrgent" class="km-urgent"><span aria-hidden="true">⚡</span> {{ t('Срочно', 'Urgent') }}</span>
              <span class="km-sat"><span class="km-sat-label">{{ t('Довольность', 'Satisfaction') }}</span><span class="km-stars" role="img" :aria-label="t(`Оценка ${missionStars} из 5`, `${missionStars} of 5 stars`)">{{ starsDisplay }}</span></span>
            </header>
            <div class="km-body">
              <div class="km-row"><span class="km-label">{{ passengerLabel }}</span><span class="km-value">{{ missionPassenger }}</span></div>
              <div v-if="missionDestination" class="km-row"><span class="km-label">{{ t('До', 'To') }}</span><span class="km-value">{{ missionDestination }}</span></div>
              <div v-if="missionFormat === 'delivery' && missionWeightKg > 0" class="km-row"><span class="km-label">{{ t('Вес груза', 'Cargo weight') }}</span><span class="km-value">{{ missionWeightKg }} {{ t('кг', 'kg') }}</span></div>
              <div v-if="missionWaitBonus > 0" class="km-row km-wait-bonus"><span class="km-value">{{ t('Ожидание', 'Waiting') }}: +{{ missionWaitBonus }} ₽</span></div>
              <div class="km-row"><span class="km-label">{{ t('Стадия', 'Stage') }}</span><span class="km-value">{{ stageLabel }}</span></div>
            </div>
            <div v-if="timerTitle" class="km-timer" :class="{ 'km-timer-low': missionTimeLeft <= 10 }" role="timer"><span>{{ timerTitle }}</span><span class="km-timer-val">{{ timerLabel }}</span></div>
            <div class="km-stats">
              <div class="km-stat"><span class="km-stat-num">{{ distanceLabel }}</span><span class="km-stat-cap">{{ t('до цели', 'to target') }}</span></div>
              <div v-if="fareAvailable" class="km-stat"><span class="km-stat-num">{{ estimatedFare }} ₽</span><span class="km-stat-cap">{{ t('фикс. оплата', 'fixed fare') }}</span></div>
            </div>
            <ul v-if="missionPenaltyItems.length" class="km-penalties" :aria-label="t('Штрафы', 'Penalties')"><li v-for="(p, i) in missionPenaltyItems" :key="i" class="km-penalty">{{ p }}</li></ul>
            <div class="km-prompt" role="status" aria-live="polite">{{ promptLabel }}</div>
            <button type="button" class="km-cancel" :disabled="cancelBusy || acceptBusy" :aria-busy="cancelBusy" @click="cancelMission">{{ t('Отменить заказ', 'Cancel order') }}</button>
          </section>
        </template>
        <template v-else-if="modulesMissions && busActive && busRoute && !missionActive && !(offersOpen && offersList.length > 0)">
          <section class="km-active km-bus" role="region" aria-labelledby="km-bus-title">
            <header class="km-head">
              <span class="km-dot"></span>
              <span id="km-bus-title" class="km-title km-bus-title">{{ busHeading }}</span>
              <span class="km-bus-badges">
                <span v-if="busRoute.kind === 'ring' || busRoute.reverse" class="km-bus-badge">{{ busTypeLabel }}</span>
                <span v-if="busRoute.approx" class="km-bus-badge km-bus-badge--approx">{{ t('≈ оценка', '≈ estimate') }}</span>
              </span>
              <span class="km-sat"><span class="km-sat-label">{{ t('Оценка', 'Rating') }}</span><span class="km-stars" role="img" :aria-label="t(`Оценка ${busStars} из 5`, `${busStars} of 5 stars`)">{{ busStarsDisplay }}</span></span>
            </header>
            <div class="km-body">
              <div class="km-row"><span class="km-label">{{ t('Следующая', 'Next stop') }}</span><span class="km-value">{{ busNextStopLabel }} · {{ busStopIndex + 1 }}/{{ busStopsTotal }}</span></div>
              <div class="km-row"><span class="km-label">{{ t('В салоне', 'Onboard') }}</span><span class="km-value">{{ busOccupancyLabel }} <span class="km-bus-dist">{{ busDistanceNextLabel }}</span></span></div>
              <div v-if="busDistanceEndLabel" class="km-row km-bus-end-row"><span class="km-label">{{ t('До конца', 'To end') }}</span><span class="km-value">{{ busDistanceEndLabel }}</span></div>
            </div>
            <div v-if="busTimerTitle" class="km-timer" :class="{ 'km-timer-low': busTimerLow }" role="timer"><span>{{ busTimerTitle }}</span><span class="km-timer-val">{{ busTimerLabel }}</span></div>
            <div class="km-stops" role="list" :aria-label="t('Остановки маршрута', 'Route stops')">
              <div v-if="busStopsPinnedStart" class="km-stop km-stop--start" :class="[`km-stop--${busStopsPinnedStart.state}`, { 'km-stop--active': busStopsPinnedStart.isActive, 'km-stop--next': busStopsPinnedStart.isNext, 'km-stop--done': busStopsPinnedStart.isDone, 'km-stop--passed': busStopsPinnedStart.isPassed, 'km-stop--missed': busStopsPinnedStart.isMissed }]" role="listitem" :aria-current="busStopsPinnedStart.ariaCurrent || undefined" :aria-label="busStopsPinnedStart.ariaLabel">
                <span class="km-stop-node" aria-hidden="true"></span><span class="km-stop-name">{{ busStopsPinnedStart.label }}</span><span class="km-stop-meta">{{ busStopsPinnedStart.statusLabel }}</span>
              </div>
              <div class="km-stops-window" :class="{ 'km-stops-window--above': busStopsHiddenAbove, 'km-stops-window--below': busStopsHiddenBelow }" :style="{ '--km-active': String(busStopsWindowCenter) }">
                <div class="km-stops-track">
                  <div v-for="s in busStopsWindowRows" :key="s.key" class="km-stop" :class="[`km-stop--${s.state}`, { 'km-stop--active': s.isActive, 'km-stop--next': s.isNext, 'km-stop--done': s.isDone, 'km-stop--passed': s.isPassed, 'km-stop--missed': s.isMissed }]" role="listitem" :aria-current="s.ariaCurrent || undefined" :aria-label="s.ariaLabel">
                    <span class="km-stop-node" aria-hidden="true"></span><span class="km-stop-name">{{ s.label }}</span><span class="km-stop-meta">{{ s.statusLabel }}</span>
                  </div>
                </div>
              </div>
              <div v-if="busStopsPinnedFinish" class="km-stop km-stop--finish" :class="[`km-stop--${busStopsPinnedFinish.state}`, { 'km-stop--active': busStopsPinnedFinish.isActive, 'km-stop--next': busStopsPinnedFinish.isNext, 'km-stop--done': busStopsPinnedFinish.isDone, 'km-stop--passed': busStopsPinnedFinish.isPassed, 'km-stop--missed': busStopsPinnedFinish.isMissed }]" role="listitem" :aria-current="busStopsPinnedFinish.ariaCurrent || undefined" :aria-label="busStopsPinnedFinish.ariaLabel">
                <span class="km-stop-node" aria-hidden="true"></span><span class="km-stop-name">{{ busStopsPinnedFinish.label }}</span><span class="km-stop-meta">{{ busStopsPinnedFinish.statusLabel }}</span>
              </div>
            </div>
            <ul v-if="busPenaltyItems.length" class="km-penalties" :aria-label="t('Штрафы', 'Penalties')"><li v-for="(p, i) in busPenaltyItems" :key="i" class="km-penalty">{{ p }}</li></ul>
            <div class="km-prompt" role="status" aria-live="polite">{{ busPhaseLabel }}</div>
            <button type="button" class="km-cancel" :disabled="busCancelBusy || busAcceptBusy" :aria-busy="busCancelBusy" @click="cancelBus">{{ t('Отменить рейс', 'Cancel trip') }}</button>
          </section>
        </template>
        <template v-else-if="modulesMissions && (busResult || busContinuation || busOffers.length > 0 || busBrowsing || (busBusy && !busActive)) && !missionActive && !missionBrowsing && !(offersOpen && offersList.length > 0)">
          <section v-if="busResult || busContinuation" class="km-active km-bus km-bus-result" :class="{ 'km-bus-result--fail': busResultFailed }" role="region" aria-labelledby="km-bus-result-title">
            <header class="km-head"><span class="km-dot" :class="{ 'km-dot--fail': busResultFailed, 'km-dot--ok': busResultCompleted }"></span><span id="km-bus-result-title" class="km-title">{{ busResult ? busResultLabel : t('Смена', 'Shift') }}</span></header>
            <div v-if="busResult" class="km-body" role="status" aria-live="polite">
              <p class="km-bus-res-line">{{ busResultScoreLine }}</p>
              <p class="km-bus-res-line">{{ busResultTripLine }}</p>
              <p class="km-bus-res-shift">{{ busShiftLabel }}</p>
              <ul v-if="busResultPenaltyItems.length" class="km-penalties" :aria-label="t('Штрафы', 'Penalties')"><li v-for="(p, i) in busResultPenaltyItems" :key="i" class="km-penalty">{{ p }}</li></ul>
            </div>
            <div v-if="busContinuation" class="km-continue">
              <p class="km-continue-title">{{ busContinueTitle }}</p>
              <p class="km-continue-route">{{ busContinueRoute }}</p>
              <p v-if="busContinueTimerLabel" class="km-continue-timer" :class="{ 'km-timer-low': busContinueTimerLow }" role="timer">{{ busContinueTimerLabel }}</p>
              <div class="km-continue-actions">
                <button type="button" class="km-btn km-btn--primary" :disabled="busAcceptBusy || busCancelBusy" :aria-busy="busAcceptBusy" @click="continueShift">{{ t('Продолжить смену', 'Continue shift') }}</button>
                <button type="button" class="km-btn" :disabled="busAcceptBusy || busCancelBusy" :aria-busy="busCancelBusy" @click="endShift">{{ t('Завершить смену', 'End shift') }}</button>
              </div>
            </div>
            <button v-else type="button" class="km-cancel" :disabled="busCancelBusy || busAcceptBusy" :aria-busy="busCancelBusy" @click="endShift">{{ t('Завершить смену', 'End shift') }}</button>
          </section>
          <section v-else-if="busOffers.length > 0" class="km-active km-offers-wrap km-bus-offers" role="region" :aria-label="t('Выберите рейс', 'Choose a trip')">
            <header class="km-head"><span class="km-dot"></span><span class="km-title">{{ t('Выберите рейс', 'Choose a trip') }}</span></header>
            <div class="km-offers-list">
              <button v-for="offer in busOfferItems" :key="offer.offerId" type="button" class="km-offer-card km-bus-offer" :disabled="busAcceptBusy || busCancelBusy" :aria-busy="busAcceptBusy" :aria-label="offer.ariaLabel" @click="acceptBusOffer(offer)">
                <span class="km-offer-top"><span class="km-offer-name">{{ offer.heading }} · {{ offer.typeLabel }}</span><span v-if="offer.approx" class="km-bus-badge km-bus-badge--approx">{{ offer.approxLabel }}</span><span class="km-offer-dist">{{ offer.distanceLabel }}</span></span>
                <span class="km-offer-route">{{ offer.routeLabel }}</span>
                <span class="km-offer-bottom"><span>{{ offer.stopsLabel }}</span><span>{{ offer.etaLabel }}</span><span class="km-offer-fare">{{ offer.fareLabel }}</span></span>
              </button>
            </div>
            <button type="button" class="km-cancel" :disabled="busCancelBusy || busAcceptBusy" :aria-busy="busCancelBusy" @click="declineBusOffer()">{{ t('Отменить', 'Cancel') }}</button>
          </section>
          <section v-else class="km-active km-bus km-bus-search" role="region" :aria-label="t('Поиск маршрута', 'Searching for a route')">
            <header class="km-head"><span class="km-dot"></span><span class="km-title">{{ t('Автобус', 'Bus') }}</span></header>
            <p class="km-browse-status" role="status">{{ t('Поиск маршрута…', 'Searching for a route…') }}</p>
            <button type="button" class="km-cancel" :disabled="busCancelBusy || busAcceptBusy" :aria-busy="busCancelBusy" @click="cancelBus">{{ t('Отменить', 'Cancel') }}</button>
          </section>
        </template>
        <template v-else>
          <section v-show="modulesMissions && profileOpen" id="km-profile-panel" class="km-active km-profile" role="region" aria-labelledby="km-profile-title" :aria-busy="profileBusy && !profileData">
            <header class="km-head">
              <span class="km-dot"></span>
              <span id="km-profile-title" class="km-title">{{ t('Профиль водителя', 'Driver profile') }}</span>
            </header>
            <div v-if="!profileData && profileError" class="km-profile-msg km-profile-err" role="alert">
              <span>{{ t('Не удалось загрузить профиль', 'Could not load profile') }}</span>
              <button type="button" class="krm-retry" @click="requestProfile()">{{ t('Повторить', 'Retry') }}</button>
            </div>
            <div v-else-if="!profileData" class="km-profile-msg" role="status">{{ t('Загрузка профиля…', 'Loading profile…') }}</div>
            <template v-else>
              <dl class="km-profile-list">
                <div class="km-profile-row"><dt>{{ t('Рейтинг', 'Rating') }}</dt><dd class="km-profile-value">{{ profileData.total > 0 ? profileData.avgStars.toFixed(1) : '—' }} / 5 ★</dd></div>
                <div class="km-profile-row"><dt>{{ t('Окно рейтинга', 'Rating window') }}</dt><dd class="km-profile-value">{{ profileData.window }}</dd></div>
                <div class="km-profile-row"><dt>{{ t('Миссий', 'Missions') }}</dt><dd class="km-profile-value">{{ profileData.total }}</dd></div>
                <div class="km-profile-row"><dt>{{ t('Заработано', 'Earned') }}</dt><dd class="km-profile-value">{{ profileData.score }}</dd></div>
                <div class="km-profile-row"><dt>{{ t('Лучшая серия', 'Best streak') }}</dt><dd class="km-profile-value">{{ profileData.bestStreak }}</dd></div>
                <div class="km-profile-row"><dt>{{ t('Провалов', 'Failures') }}</dt><dd class="km-profile-value">{{ profileData.failures }}</dd></div>
              </dl>
              <p v-if="profileRatesLabel" class="km-profile-rates" role="status">{{ profileRatesLabel }}</p>
              <div v-if="profileHistory.length" class="km-history" role="group" :aria-label="t('Последние оценки', 'Recent ratings')">
                <p class="km-history-title">{{ t('Последние оценки', 'Recent ratings') }}</p>
                <ul class="km-history-list">
                  <li v-for="(h, i) in profileHistory" :key="i" class="km-history-row"><span class="km-history-reason">{{ h.label }}</span><span class="km-history-stars" role="img" :aria-label="t(`${h.stars} из 5 звёзд`, `${h.stars} of 5 stars`)"><span aria-hidden="true">{{ h.stars }}/5 ★</span></span><span class="km-history-score">{{ h.score }}</span></li>
                </ul>
              </div>
              <p v-if="profileError" class="km-profile-msg km-profile-err" role="status">{{ t('Не удалось обновить профиль', 'Could not refresh profile') }}</p>
            </template>
          </section>
          <div v-if="!(modulesMissions && profileOpen)" class="kl-work-idle">
            <template v-if="!busPriority">
              <p v-if="missionResultLabel || missionResultSummary" class="km-result" role="status">{{ missionResultLabel }}<span v-if="missionResultSummary" class="km-result-sum">{{ missionResultLabel ? ' · ' : '' }}{{ missionResultSummary }}</span></p>
              <p v-if="modulesMissions && missionBrowsing" class="km-browse-status" role="status">{{ t('Поиск заказа…', 'Searching for an order…') }}</p>
              <p v-else class="kl-work-hint">{{ modulesMissions ? t('Выберите тип заказа', 'Choose an order type') : t('Соло-миссии отключены', 'Solo missions are disabled') }}</p>
            </template>
            <button v-if="modulesMissions && missionBrowsing" type="button" class="km-cancel" :disabled="cancelBusy || acceptBusy" :aria-busy="cancelBusy" @click="cancelMission">{{ t('Отменить заказ', 'Cancel order') }}</button>
          </div>
        </template>
        <div v-if="modulesMissions && workActionsVisible" class="kl-work-actions">
          <button type="button" class="kl-work-tile kl-work-tile--taxi" :disabled="missionBusy" :aria-busy="pendingFormat === 'taxi'" @click="startMission('taxi')">
            <span class="kl-work-tile-box"><svg viewBox="0 0 24 24" class="kl-work-tile-icon" aria-hidden="true"><path d="M5 16v-3l1.8-4.2A2 2 0 0 1 8.6 7.5h6.8a2 2 0 0 1 1.8 1.3L19 13v3M5 16h14v2h-2v-1.2H7V18H5v-2zM7.5 13h9" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"/><path d="M9.5 4.8h5M10 4.8v1.6M14 4.8v1.6M8.6 10.2h1.2v1.2H8.6zM10.8 10.2H12v1.2h-1.2zM13 10.2h1.2v1.2H13zM15.2 10.2h1.2v1.2h-1.2z" fill="currentColor" stroke="none"/></svg></span>
            <span class="kl-work-tile-label">{{ t('Такси', 'Taxi') }}</span>
          </button>
          <button type="button" class="kl-work-tile kl-work-tile--delivery" :disabled="missionBusy" :aria-busy="pendingFormat === 'delivery'" @click="startMission('delivery')">
            <span class="kl-work-tile-box"><svg viewBox="0 0 24 24" class="kl-work-tile-icon" aria-hidden="true"><path d="M3 7h11v9H3zM14 10h4l3 3v3h-7zM3 16h14M7 16a2 2 0 1 0 4 0 2 2 0 0 0-4 0zM15 16a2 2 0 1 0 4 0 2 2 0 0 0-4 0z" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"/><path d="M6 9.5h4M6 12h3" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/></svg></span>
            <span class="kl-work-tile-label">{{ t('Доставка', 'Delivery') }}</span>
          </button>
          <button type="button" class="kl-work-tile kl-work-tile--bus" :disabled="busBusy" :aria-busy="busBusy" @click="startBusWork">
            <span class="kl-work-tile-box"><svg viewBox="0 0 24 24" class="kl-work-tile-icon" aria-hidden="true"><rect x="4" y="4" width="16" height="14" rx="2.5" fill="none" stroke="currentColor" stroke-width="1.7"/><path d="M4 11h16M8 18v2M16 18v2M7.5 14.5h2M14.5 14.5h2" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg></span>
            <span class="kl-work-tile-label">{{ t('Автобус', 'Bus') }}</span>
          </button>
        </div>
      </div>
    </div>
  </div>
  <!-- Everything outside the server-required windows is hidden at hud=0. -->
  <template v-if="modulesHud">
  <!-- Full-screen race intro: car name + Forza-style power class card. -->
  <Teleport to="body">
    <Transition name="ki-fade">
      <div v-if="hudPrefs.showOverlays && introVisible && intro && !rouletteVisible" class="ki-overlay">
        <div class="ki-panel" :class="`kl-zoom-${hudPrefs.scale}`">
          <div class="ki-mode">{{ localizeModeLabel(intro.modeLabel) }}</div>
          <div class="ki-name">{{ intro.name }}</div>
          <div v-if="trackName" class="ki-track" :title="trackName">{{ trackName }}</div>
          <div class="ki-class" :class="`ki-class-${intro.classKey}`">
            <span class="ki-class-letter">{{ intro.classLabel }}</span>
            <span class="ki-class-power">{{ intro.hp != null ? t(`${intro.hp} л.с.`, `${intro.hp} hp`) : t('мощность ?', 'power ?') }}</span>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
  <!-- Pre-race roulette: spins the model, config and colour the race will use. -->
  <Teleport to="body">
    <Transition name="kru-fade">
      <div v-if="hudPrefs.showOverlays && rouletteVisible" class="kru-overlay">
        <div class="kru-panel" :class="`kl-zoom-${hudPrefs.scale}`">
          <header class="kru-head">
            <div class="kru-title">{{ t('ЖЕРЕБЬЁВКА', 'DRAW') }}</div>
            <div class="kru-sub">{{ t('Случайный автомобиль заезда', 'Random car for this race') }}</div>
          </header>

          <div class="kru-stages">
            <div class="kru-stage" :class="{ 'kru-active': rouletteStage === 0, 'kru-done': rouletteStage > 0 }">
              <span class="kru-label">{{ t('МОДЕЛЬ', 'MODEL') }}</span>
              <span class="kru-value">{{ rouletteModel || '—' }}</span>
            </div>
            <div class="kru-stage" :class="{ 'kru-active': rouletteStage === 1, 'kru-done': rouletteStage > 1 }">
              <span class="kru-label">{{ t('КОНФИГ', 'CONFIG') }}</span>
              <span class="kru-value">{{ rouletteConfig || '—' }}</span>
            </div>
            <div class="kru-stage" :class="{ 'kru-active': rouletteStage === 2, 'kru-done': rouletteStage > 2 }">
              <span class="kru-label">{{ t('ЦВЕТ', 'COLOUR') }}</span>
              <span class="kru-value kru-color-value">
                <span class="kru-swatch" :style="{ backgroundColor: rouletteColor }"></span>
                <span>{{ rouletteColorLabel }}</span>
              </span>
            </div>
          </div>

          <div v-if="rouletteDone" class="kru-ready">{{ t('ГОТОВО', 'READY') }}</div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Big centre countdown for the final seconds before GO. -->
  <Teleport to="body">
    <Transition name="kc-fade">
      <div v-if="countdownVisible" class="kc-overlay">
        <div :key="countdown" class="kc-number" :class="[{ 'kc-go': isCountdownGo }, `kl-zoom-${hudPrefs.scale}`]">
          {{ countdown }}
        </div>
        <!-- Drag hint for the last seconds. It rides on the existing
             KunetskaRaceFormat state, so no extra server event is needed. -->
        <div v-if="dragCountdown" class="kc-drag" :class="`kl-zoom-${hudPrefs.scale}`">{{ t('ДРАГ', 'DRAG') }}</div>
      </div>
    </Transition>
  </Teleport>

  <!-- Full-screen standings after the local player crosses the finish. -->
  <Teleport to="body">
    <Transition name="ki-fade">
      <div v-if="hudPrefs.showOverlays && resultVisible" class="kr-overlay">
        <div
          class="kr-panel"
          :class="`kl-zoom-${hudPrefs.scale}`"
          @mouseenter="pauseResultAutoHide"
          @mouseleave="resumeResultAutoHide"
          @focusin="pauseResultAutoHide"
          @focusout="resumeResultAutoHide"
        >
          <header class="kr-head">
            <div>
              <div class="kr-title">{{ isDerby ? t('ИТОГИ ДЕРБИ', 'DERBY RESULTS') : t('ИТОГИ ЗАЕЗДА', 'RACE RESULTS') }}</div>
              <div class="kr-sub">{{ t('Место · Пилот · Результат', 'Place · Driver · Result') }}</div>
            </div>
            <div class="kr-head-right">
              <span class="kr-count">{{ players.length }} {{ t('пил.', 'drv.') }}</span>
              <button type="button" class="kr-close" :title="t('Закрыть', 'Close')" :aria-label="t('Закрыть результаты', 'Close results')" @click="dismissResult"
              ><svg viewBox="0 0 24 24" class="kl-icon" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button>
            </div>
          </header>
          <div v-if="trackName" class="kr-track" :title="trackName">{{ trackName }}</div>

          <div v-if="players.length" class="kr-table" role="table" :aria-label="t('Итоги заезда', 'Race results')" :aria-rowcount="players.length + 1" :aria-colcount="isDerby ? 3 : 5">
            <div class="kr-row kr-th" :class="rowModeClass" role="row">
              <span role="columnheader">#</span>
              <span role="columnheader">{{ t('Пилот', 'Driver') }}</span>
              <template v-if="isDerby">
                <span role="columnheader">{{ t('Очки', 'Score') }}</span>
              </template>
              <template v-else>
                <span role="columnheader">{{ t('Дист.', 'Dist.') }}</span>
                <span role="columnheader">{{ t('Время', 'Time') }}</span>
                <span role="columnheader">{{ t('Штр.', 'Pen.') }}</span>
              </template>
            </div>
            <div v-for="p in players" :key="p.key" class="kr-row" :class="[rowModeClass, rowClass(p)]" role="row">
              <span class="kr-place" role="cell">{{ p.disq ? '—' : p.place }}</span>
              <span class="kr-name" :title="p.name" role="cell">
                {{ p.name || '—' }}
                <span v-if="p.finished" class="kr-mark kr-ok" aria-hidden="true">✓</span>
                <span v-else-if="p.disq" class="kr-mark kr-bad" aria-hidden="true">✕</span>
              </span>
              <template v-if="isDerby">
                <span class="kr-score" role="cell">{{ fmtScore(p.score) }}</span>
              </template>
              <template v-else>
                <span role="cell">{{ p.finished ? '—' : fmtDist(p.dist) }}</span>
                <span role="cell">{{ p.finished ? fmtTime(p.finishTime) : '—' }}</span>
                <span :class="{ 'kr-pen': p.penalty > 0 }" role="cell">{{ fmtPenalty(p.penalty) }}</span>
              </template>
            </div>
          </div>
          <div v-else class="kr-empty">{{ t('Нет данных о пилотах', 'No driver data') }}</div>

          <div class="kr-foot">
            <div>{{ resultFooter }}</div>
            <div v-if="trackVoteActive" class="kr-rate" role="group" :aria-label="t('Оценка трассы', 'Track rating')">
              <span class="kr-rate-label">{{ t('Оцените трассу', 'Rate this track') }}</span>
              <div class="krp-actions">
                <button type="button" class="krp-btn krp-btn-yes" :class="{ 'krp-btn-on': trackVoteChoice === 1 }" :aria-pressed="trackVoteChoice === 1" @click="voteTrack(1)">{{ t('Нравится', 'Like') }}</button>
                <button type="button" class="krp-btn krp-btn-no" :class="{ 'krp-btn-on': trackVoteChoice === -1 }" :aria-pressed="trackVoteChoice === -1" @click="voteTrack(-1)">{{ t('Не нравится', 'Dislike') }}</button>
                <button type="button" class="krp-btn krp-btn-skip" :class="{ 'krp-btn-on': trackVoteChoice === 0 }" :aria-pressed="trackVoteChoice === 0" @click="voteTrack(0)">{{ t('Пропустить', 'Skip') }}</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Mystery ("???") sphere: compact corner reel, never reveals the effect. -->
  <Teleport to="body">
    <Transition name="kmz-fade">
      <div v-if="mysteryVisible" class="kmz-panel" :class="`kl-zoom-${hudPrefs.scale}`">
        <div class="kmz-head">
          <span class="kmz-dot"></span>
          <span class="kmz-title">{{ t('ЗАГАДОЧНАЯ СФЕРА', 'MYSTERY SPHERE') }}</span>
        </div>
        <div class="kmz-reel">
          <span :key="`${mysteryRunId}-${mysteryLabel}`" class="kmz-value">{{ mysteryLabel }}</span>
        </div>
        <div class="kmz-bar" role="progressbar" :aria-label="t('Таймер загадочной сферы', 'Mystery sphere timer')">
          <span
            :key="`bar-${mysteryRunId}`"
            class="kmz-bar-fill"
            :style="{ animationDuration: `${mysteryDurationMs}ms` }"
          ></span>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Accumulated catch-up boost: compact bottom-left panel/button. -->
  <Teleport to="body">
    <Transition name="kb-fade">
      <div v-if="hudPrefs.showBoost && boostVisible" class="kb-panel" :class="[{ 'kb-ready': boostCharges > 0 }, `kl-zoom-${hudPrefs.scale}`]">
        <button type="button" class="kb-btn" :disabled="boostCharges < 1" :title="(boostCharges > 0 ? t(`Потратить заряд буста (${boostCharges}/${boostMax})`, `Spend a boost charge (${boostCharges}/${boostMax})`) : t('Нет зарядов буста', 'No boost charges')) + ' · ' + t('клавиша T (меняется в управлении)', 'key T (remappable in controls)')" @click="useBoost">
          <span class="kb-label">{{ t('БУСТ', 'BOOST') }}</span>
          <span class="kb-key" aria-hidden="true">T</span>
        </button>
        <div class="kb-pips" :aria-label="t(`Заряды буста: ${boostCharges} из ${boostMax}`, `Boost charges: ${boostCharges} of ${boostMax}`)">
          <span v-for="i in boostMax" :key="i" class="kb-pip" :class="{ 'kb-pip-on': i <= boostCharges }"></span>
        </div>
        <div class="kb-bar" role="progressbar" :aria-label="t('Заряд буста', 'Boost charge')" :aria-valuenow="Math.round(boostBarPct * 100)">
          <span class="kb-bar-fill" :style="{ transform: 'scaleX(' + boostBarPct + ')' }"></span>
        </div>
        <span v-if="boostLevel > 0" class="kb-meta">{{ t('уровень', 'level') }} {{ boostLevel }}</span>
      </div>
    </Transition>
  </Teleport>

  <!-- Class abilities: 3-5 square slots during a race, between chat and the
       speedometer. The overlay stays pointer-transparent; only the slot
       buttons take clicks. Alt+1..Alt+5 are bound through input actions. -->
  <Teleport to="body">
    <Transition name="kab-fade">
      <div
        v-if="abilitiesVisible"
        class="kab-panel"
        :class="[`kl-zoom-${hudPrefs.scale}`, abilitiesPosClass]"
        role="group"
        :aria-label="t('Способности машины', 'Car abilities')"
      >
        <button v-for="item in abilityList" :key="`${item.slot}-${item.id}`" type="button" class="kl-ability" :class="[`kl-ability-${abilityTone(item.id)}`, { 'kl-ability-cooling': item.remaining > 0 }]" :style="{ '--kl-cool': abilityCoolPct(item) }" :disabled="item.remaining > 0" :title="abilityTitle(item)" :aria-label="abilityTitle(item)" @click="useAbility(item)">
          <span class="kl-ability-icon" aria-hidden="true">
            <svg v-if="item.id === 'nitro'" viewBox="0 0 24 24" class="kl-ability-svg">
              <path d="M13 2 4.5 13.5H10l-1 8.5 9.5-13H13l0-7z" fill="currentColor" />
            </svg>
            <svg v-else-if="item.id === 'shield'" viewBox="0 0 24 24" class="kl-ability-svg">
              <path d="M12 2.5 4.5 5.4v5.8c0 4.8 3.1 8.6 7.5 10.3 4.4-1.7 7.5-5.5 7.5-10.3V5.4L12 2.5z" fill="currentColor" />
            </svg>
            <svg v-else-if="item.id === 'freeze_rival'" viewBox="0 0 24 24" class="kl-ability-svg">
              <g fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round">
                <path d="M12 2v20M3.3 7l17.4 10M20.7 7 3.3 17" />
                <path d="M9.5 3.5 12 6l2.5-2.5M9.5 20.5 12 18l2.5 2.5" />
              </g>
            </svg>
            <svg v-else-if="item.id === 'misfire'" viewBox="0 0 24 24" class="kl-ability-svg">
              <g fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
                <circle cx="12" cy="12" r="3.2" />
                <path d="M12 2.8v2.6M12 18.6v2.6M2.8 12h2.6M18.6 12h2.6M5.5 5.5l1.8 1.8M16.7 16.7l1.8 1.8M18.5 5.5l-1.8 1.8M7.3 16.7l-1.8 1.8" />
              </g>
            </svg>
            <svg v-else-if="item.id === 'fuel_leak'" viewBox="0 0 24 24" class="kl-ability-svg">
              <path d="M12 2.5s6.5 7.4 6.5 12.2a6.5 6.5 0 0 1-13 0C5.5 9.9 12 2.5 12 2.5z" fill="currentColor" />
            </svg>
            <svg v-else-if="item.id === 'trampoline'" viewBox="0 0 24 24" class="kl-ability-svg">
              <g fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
                <path d="M3 19h13L3 8v11z" />
                <path d="M16 16l3-7m0 0h-3m3 0v3" />
              </g>
            </svg>
            <svg v-else viewBox="0 0 24 24" class="kl-ability-svg">
              <g fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round">
                <circle cx="12" cy="12" r="7.5" />
                <circle cx="12" cy="12" r="2.2" />
                <path d="M4.5 19.5 19.5 4.5" stroke-width="2.4" />
              </g>
            </svg>
          </span>
          <span class="kl-ability-key">Alt+{{ item.slot }}</span>
          <span v-if="item.remaining > 0" class="kl-ability-cool" aria-hidden="true">
            <span class="kl-ability-secs">{{ item.remaining }}</span>
          </span>
        </button>
      </div>
    </Transition>
  </Teleport>

  <!-- Player-proposed random race: Yes/No vote dialog. Only the panel takes
       pointer events, so the rest of the screen never blocks game input. -->
  <Teleport to="body">
    <Transition name="krp-fade">
      <div v-if="proposalOpen" class="krp-overlay">
        <div class="krp-panel" :class="`kl-zoom-${hudPrefs.scale}`">
          <div class="krp-head">
            <span class="krp-dot"></span>
            <span class="krp-title">{{ t('ПРЕДЛОЖЕНИЕ ЗАЕЗДА', 'RACE PROPOSAL') }}</span>
          </div>
          <div class="krp-from">
            <span class="krp-name">{{ proposalProposer || t('Пилот', 'Driver') }}</span>
            {{ t('предлагает заезд', 'proposes a race') }}
          </div>
          <div class="krp-format">{{ proposalFormatLabel }}</div>
          <div v-if="proposalSummaryLabel" class="krp-summary">{{ proposalSummaryLabel }}</div>
          <div class="krp-timer">
            <span class="krp-secs">{{ proposalSeconds }}</span>
            <span class="krp-unit">{{ t('сек', 'sec') }}</span>
          </div>
          <div class="krp-bar" role="progressbar" :aria-label="t('Осталось времени', 'Time left')" :aria-valuenow="proposalBarPercent">
            <span class="krp-bar-fill" :style="{ transform: 'scaleX(' + proposalBarPct + ')' }"></span>
          </div>
          <div class="krp-counts">
            <span class="krp-yes-count">{{ t('Да', 'Yes') }} {{ proposalYes }}</span>
            <span class="krp-no-count">{{ t('Нет', 'No') }} {{ proposalNo }}</span>
          </div>
          <div class="krp-actions">
            <button type="button" class="krp-btn krp-btn-yes" :class="{ 'krp-btn-on': proposalChoice === 1 }" :aria-pressed="proposalChoice === 1" @click="voteRace(1)">{{ t('Да', 'Yes') }}</button>
            <button type="button" class="krp-btn krp-btn-no" :class="{ 'krp-btn-on': proposalChoice === 0 }" :aria-pressed="proposalChoice === 0" @click="voteRace(0)">{{ t('Нет', 'No') }}</button>
          </div>
          <div class="krmv-hint">{{ t('Можно передумать до конца голосования', 'You can change your vote until it closes') }}</div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Player-proposed race config picker: choose the random built-in preset
       or a saved config, then the server opens the Yes/No vote. -->
  <Teleport to="body">
    <Transition name="krp-fade">
      <div v-if="proposalPickerOpen" class="krp-overlay krmf-overlay">
        <div
          class="krp-panel krmf-panel"
          :class="`kl-zoom-${hudPrefs.scale}`"
          role="dialog"
          :aria-label="t('Конфиг заезда', 'Race config')"
        >
          <div class="krp-head">
            <span class="krp-dot"></span>
            <span class="krp-title">{{ t('КОНФИГ ЗАЕЗДА', 'RACE CONFIG') }}</span>
          </div>
          <div v-if="proposalConfigsLoading" class="krm-loading" role="status">
            {{ t('Загрузка конфигов…', 'Loading configs…') }}
          </div>
          <div v-else-if="proposalConfigsError" class="krm-empty" role="status">
            {{ t('Список конфигов не загрузился', 'Config list did not load') }}
            <button type="button" class="krm-retry" @click="retryProposalConfigs">{{ t('Повторить', 'Retry') }}</button>
          </div>
          <template v-else>
            <div v-if="proposalFilterOptions.length > 2" class="krm-chips" role="group" :aria-label="t('Фильтр по формату', 'Filter by format')">
              <button v-for="f in proposalFilterOptions" :key="f.key" type="button" class="krm-chip" :class="{ 'krm-chip-on': proposalFilter === f.key }" :aria-pressed="proposalFilter === f.key" @click="setProposalFilter(f.key)">{{ f.label }}</button>
            </div>
            <div class="krmf-list" role="listbox" :aria-label="t('Выбор конфига заезда', 'Race config selection')">
              <button v-for="(item, index) in proposalVisibleOptions" :key="item.key" type="button" class="krmf-option" :class="{ 'krmf-option-active': item.key === proposalPickerSelection }" role="option" :aria-selected="item.key === proposalPickerSelection" :tabindex="item.key === proposalPickerSelection ? 0 : -1" @keydown="proposalPickerKeydown($event, index)" @click="selectProposalConfig(item.key)">
                <span class="krmf-option-name">{{ item.name }}</span>
                <span class="krmf-option-desc">{{ item.desc }}</span>
              </button>
            </div>
          </template>
          <div class="krp-actions krmf-actions">
            <button type="button" class="krp-btn krm-btn-cancel" @click="closeProposalPicker">{{ t('Отмена', 'Cancel') }}</button>
            <button type="button" class="krp-btn krm-btn-go" :disabled="!proposalPickerSelection" @click="proposeRace(proposalPickerSelection)">{{ t('Предложить', 'Propose') }}</button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Player-proposed map change: pick a map, then the server opens a 100%
       vote. Only the panel takes pointer events, so game input stays free. -->
  <Teleport to="body">
    <Transition name="krp-fade">
      <div v-if="mapPickerOpen" class="krp-overlay">
        <div
          class="krp-panel krm-panel"
          :class="`kl-zoom-${hudPrefs.scale}`"
          role="dialog"
          :aria-label="t('Смена карты', 'Change map')"
        >
          <div class="krp-head">
            <span class="krp-dot"></span>
            <span class="krp-title">{{ t('СМЕНА КАРТЫ', 'CHANGE MAP') }}</span>
          </div>
          <div v-if="mapCurrentPath || mapCurrentName" class="krm-current">
            {{ t('Сейчас', 'Now') }}: {{ mapCurrentName || mapCurrentPath }}
          </div>
          <div v-if="mapOptionsLoading" class="krm-loading" role="status">
            {{ t('Загрузка карт…', 'Loading maps…') }}
          </div>
          <div v-else-if="mapOptionsError" class="krm-empty" role="status">
            {{ t('Список карт недоступен', 'Map list is unavailable') }}
            <button type="button" class="krm-retry" @click="retryMapOptions">{{ t('Повторить', 'Retry') }}</button>
          </div>
          <template v-else-if="mapOptions.length">
            <div v-if="mapTypeOptions.length" class="krm-chips" role="group" :aria-label="t('Фильтр по типу карты', 'Filter by map type')">
              <button v-for="f in mapTypeOptions" :key="f.key" type="button" class="krm-chip" :class="{ 'krm-chip-on': mapFilter === f.key }" :aria-pressed="mapFilter === f.key" @click="setMapFilter(f.key)">{{ f.label }}</button>
            </div>
            <div class="krm-list" role="listbox" :aria-label="t('Выбор карты', 'Map selection')">
              <button v-for="(item, index) in mapVisibleOptions" :key="item.path" type="button" class="krm-option" :class="{ 'krm-option-active': item.path === mapPickerSelection, 'krm-option-current': item.path === mapCurrentPath }" role="option" :aria-selected="item.path === mapPickerSelection" :tabindex="item.path === mapPickerSelection ? 0 : -1" @keydown="mapPickerKeydown($event, index)" @click="selectMapOption(item.path)">
                <span class="krm-option-name">{{ item.name || item.path }}</span>
                <span class="krm-option-meta">{{ mapOptionMeta(item) }}</span>
              </button>
            </div>
          </template>
          <div v-else class="krm-empty">{{ t('Список карт недоступен', 'Map list is unavailable') }}</div>
          <div class="krp-actions krm-actions">
            <button type="button" class="krp-btn krm-btn-cancel" @click="closeMapPicker">{{ t('Отмена', 'Cancel') }}</button>
            <button type="button" class="krp-btn krm-btn-go" :disabled="!mapPickerSelection" @click="proposeMapChange">{{ t('Предложить смену карты', 'Propose map change') }}</button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Map vote: 100% agreement of all online players. Reuses the krp panel
       look; the overlay stays pointer-transparent outside the panel. -->
  <Teleport to="body">
    <Transition name="krp-fade">
      <div v-if="mapVoteOpen" class="krp-overlay krmv-overlay">
        <div
          class="krp-panel krmv-panel"
          :class="`kl-zoom-${hudPrefs.scale}`"
          role="dialog"
          :aria-label="t('Голосование за карту', 'Map vote')"
        >
          <div class="krp-head">
            <span class="krp-dot"></span>
            <span class="krp-title">{{ t('ГОЛОСОВАНИЕ ЗА КАРТУ', 'MAP VOTE') }}</span>
          </div>
          <div class="krp-from">
            <span class="krp-name">{{ mapVoteProposer || t('Пилот', 'Driver') }}</span>
            {{ t('предлагает сменить карту на', 'proposes changing the map to') }}
          </div>
          <div class="krmv-target">{{ mapVoteTargetName || mapVoteTargetPath || '—' }}</div>
          <div class="krp-timer">
            <span class="krp-secs">{{ mapVoteSeconds }}</span>
            <span class="krp-unit">{{ t('сек', 'sec') }}</span>
          </div>
          <div class="krp-bar" role="progressbar" :aria-label="t('Осталось времени', 'Time left')" :aria-valuenow="mapVoteBarPercent">
            <span class="krp-bar-fill" :style="{ transform: 'scaleX(' + mapVoteBarPct + ')' }"></span>
          </div>
          <div class="krp-counts krmv-counts">
            <span class="krp-yes-count">{{ t('Да', 'Yes') }} {{ mapVoteYes }}</span>
            <span class="krp-no-count">{{ t('Нет', 'No') }} {{ mapVoteNo }}</span>
            <span class="krmv-online">{{ t('Онлайн', 'Online') }} {{ mapVoteOnline }}</span>
          </div>
          <div class="krmv-rule">
            {{ t(`Нужно 100% (согласие всех): ${mapVoteYes} из ${mapVoteOnline}`, `All players: ${mapVoteYes}/${mapVoteOnline} must agree`) }}
          </div>
          <div class="krp-actions">
            <button type="button" class="krp-btn krp-btn-yes" :class="{ 'krp-btn-on': mapVoteChoice === 1 }" :aria-pressed="mapVoteChoice === 1" @click="voteMap(1)">{{ t('Да', 'Yes') }}</button>
            <button type="button" class="krp-btn krp-btn-no" :class="{ 'krp-btn-on': mapVoteChoice === 0 }" :aria-pressed="mapVoteChoice === 0" @click="voteMap(0)">{{ t('Нет', 'No') }}</button>
          </div>
          <div class="krmv-hint">{{ t('Можно передумать до конца голосования', 'You can change your vote until it closes') }}</div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- 1x1 duel: player picker. Only the panel takes pointer events; the
       overlay itself stays click-through like the proposal/map dialogs. -->
  <Teleport to="body">
    <Transition name="krp-fade">
      <div v-if="duelPickerOpen" class="krp-overlay kduel-overlay">
        <div
          class="krp-panel krm-panel kduel-panel"
          :class="`kl-zoom-${hudPrefs.scale}`"
          role="dialog"
          :aria-label="t('Вызов на дуэль', 'Duel challenge')"
        >
          <div class="krp-head">
            <span class="krp-dot"></span>
            <span class="krp-title">{{ t('ДУЭЛЬ 1×1', 'DUEL 1×1') }}</span>
          </div>
          <div class="kduel-sub">
            {{ t('Короткая прямая трасса, одинаковые машины и старт с отсчётом. Выбери соперника:', 'A short straight track, same cars and a countdown start. Pick a rival:') }}
          </div>
          <div v-if="duelPlayersLoading" class="krm-loading" role="status">
            {{ t('Ищем игроков…', 'Looking for players…') }}
          </div>
          <div v-else-if="duelPlayersError" class="krm-empty" role="status">
            {{ t('Не удалось получить список игроков', 'Could not load the player list') }}
            <button type="button" class="krm-retry" @click="retryDuelPlayers">{{ t('Повторить', 'Retry') }}</button>
          </div>
          <div v-else-if="duelPlayers.length" class="kduel-list" role="listbox" :aria-label="t('Онлайн-игроки', 'Online players')">
            <button v-for="(item, index) in duelPlayers" :key="item.pid" type="button" class="krm-option kduel-option" :class="{ 'krm-option-active': item.pid === duelPickerSelection }" role="option" :aria-selected="item.pid === duelPickerSelection" :tabindex="(duelPickerSelection === item.pid || (duelPickerSelection === null && index === 0)) ? 0 : -1" @keydown="duelPickerKeydown($event, index)" @click="selectDuelPlayer(item.pid)">
              <span class="krm-option-name">{{ item.name }}</span>
            </button>
          </div>
          <div v-else class="krm-empty">{{ t('Других игроков онлайн нет', 'No other players online') }}</div>
          <div class="krp-actions kduel-actions">
            <button type="button" class="krp-btn krm-btn-cancel" @click="closeDuelPicker">{{ t('Отмена', 'Cancel') }}</button>
            <button type="button" class="krp-btn krm-btn-go" :disabled="duelPickerSelection === null" @click="challengeDuelPlayer">{{ t('Вызвать на дуэль', 'Challenge') }}</button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- 1x1 duel: outgoing challenge waiting for the target's answer. -->
  <Teleport to="body">
    <Transition name="krp-fade">
      <div v-if="duelWaitingOpen" class="krp-overlay kduel-overlay">
        <div
          class="krp-panel kduel-panel"
          :class="`kl-zoom-${hudPrefs.scale}`"
          role="dialog"
          :aria-label="t('Ожидание ответа на дуэль', 'Waiting for duel response')"
        >
          <div class="krp-head">
            <span class="krp-dot"></span>
            <span class="krp-title">{{ t('ДУЭЛЬ 1×1', 'DUEL 1×1') }}</span>
          </div>
          <div class="krp-from">
            {{ t('Вызов отправлен:', 'Challenge sent to') }}
            <span class="krp-name">{{ duelTargetName || t('Пилот', 'Driver') }}</span>
          </div>
          <div class="krp-timer">
            <span class="krp-secs">{{ duelWaitSeconds }}</span>
            <span class="krp-unit">{{ t('сек', 'sec') }}</span>
          </div>
          <div class="krp-bar" role="progressbar" :aria-label="t('Осталось времени', 'Time left')" :aria-valuenow="Math.round(duelWaitPct * 100)">
            <span class="krp-bar-fill" :style="{ transform: 'scaleX(' + duelWaitPct + ')' }"></span>
          </div>
          <div class="krp-actions">
            <button type="button" class="krp-btn krm-btn-cancel" @click="cancelDuelWait">{{ t('Отменить вызов', 'Cancel challenge') }}</button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- 1x1 duel: incoming invite (server-owned, re-sent until answer/expiry). -->
  <Teleport to="body">
    <Transition name="krp-fade">
      <div v-if="duelInviteOpen" class="krp-overlay kduel-overlay">
        <div
          class="krp-panel kduel-panel kduel-invite"
          :class="`kl-zoom-${hudPrefs.scale}`"
          role="dialog"
          :aria-label="t('Приглашение на дуэль', 'Duel invite')"
        >
          <div class="krp-head">
            <span class="krp-dot"></span>
            <span class="krp-title">{{ t('ВЫЗОВ НА ДУЭЛЬ', 'DUEL CHALLENGE') }}</span>
          </div>
          <div class="krp-from">
            <span class="krp-name">{{ duelInviteFromName || t('Пилот', 'Driver') }}</span>
            {{ t('вызывает тебя на дуэль 1×1', 'challenges you to a 1×1 duel') }}
          </div>
          <div class="krp-timer">
            <span class="krp-secs">{{ duelInviteSeconds }}</span>
            <span class="krp-unit">{{ t('сек', 'sec') }}</span>
          </div>
          <div class="krp-bar" role="progressbar" :aria-label="t('Осталось времени', 'Time left')" :aria-valuenow="Math.round(duelInvitePct * 100)">
            <span class="krp-bar-fill" :style="{ transform: 'scaleX(' + duelInvitePct + ')' }"></span>
          </div>
          <div class="krp-actions">
            <button type="button" class="krp-btn krp-btn-yes" @click="respondDuelInvite(1)">{{ t('Принять', 'Accept') }}</button>
            <button type="button" class="krp-btn krp-btn-no" @click="respondDuelInvite(0)">{{ t('Отклонить', 'Decline') }}</button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
  </template>

  <!-- Player car pick / car vote: shared overlay on the .kcp-* card grid. -->
  <Teleport to="body">
    <Transition name="krp-fade">
      <div v-if="(carPickOpen || carVoteOpen) && !rouletteVisible" class="krp-overlay kcp-overlay">
        <div v-if="carVoteOpen" class="krp-panel kcp-panel" :class="[`kl-zoom-${hudPrefs.scale}`, 'kcp-cols-' + carVoteGridCols]" role="dialog" :aria-label="t('Голосование за машину', 'Vote for the car')">
          <div class="krp-head"><span class="krp-dot"></span><span class="krp-title">{{ t('Голосование за машину', 'Vote for the car') }}</span></div>
          <div class="kcp-top">
            <div class="krp-from">{{ t('Выберите машину для заезда', 'Choose a car for this race') }}</div>
            <div class="kcp-timerbar">
              <div class="krp-timer"><span class="krp-secs">{{ carVoteSeconds }}</span><span class="krp-unit">{{ t('сек', 'sec') }}</span></div>
              <div class="krp-bar" role="progressbar" :aria-label="t('Осталось времени', 'Time left')" :aria-valuenow="carVoteBarPercent">
                <span class="krp-bar-fill" :style="{ transform: 'scaleX(' + carVoteBarPct + ')' }"></span>
              </div>
            </div>
          </div>
          <div class="kcp-status">
            <span v-if="carVoteRound > 1" class="kcp-turn" role="status">{{ t('Раунд ' + carVoteRound + '/' + carVoteMaxRounds, 'Round ' + carVoteRound + '/' + carVoteMaxRounds) }}</span>
            <span class="kcp-turn kcp-turn-mine" role="status">{{ t('Проголосовало ' + carVoteVoted + ' из ' + carVoteTotal, 'Voted ' + carVoteVoted + ' of ' + carVoteTotal) }}</span>
          </div>
          <div class="kcp-status"><span class="kcp-turn">{{ t('Можно передумать до конца голосования', 'You can change your vote until it closes') }}</span></div>
          <div class="krm-list kcp-list" role="listbox" :aria-label="t('Список машин', 'Car list')">
            <button v-for="(item, index) in carVoteModels" :key="item.model" type="button" class="krm-option kcp-option" :class="{ 'krm-option-active': item.model === carVoteMyVote, 'kcp-option-mine': true }" role="option" :aria-selected="item.model === carVoteMyVote" :aria-label="carPickCardLabel(item)" @keydown="carVoteKeydown($event, index)" @click="voteCar(item.model)">
              <span class="kcp-thumb">
                <img v-if="carVoteImageSrc(item)" class="kcp-thumb-img" :src="carVoteImageSrc(item)" alt="" @error="carVoteImageError(item)">
                <span v-else class="kcp-thumb-empty" aria-hidden="true">{{ item.name.slice(0, 1) }}</span>
              </span>
              <span class="kcp-card">
                <span class="kcp-name">{{ item.name }}</span>
                <span v-if="item.config" class="kcp-config">{{ item.config }}</span>
                <span v-if="carPickPowerClass(item.hp)" class="kcp-class" :class="'ki-class-' + carPickPowerClass(item.hp).key">{{ carPickPowerClass(item.hp).label }}</span>
                <span class="kcp-stats kcp-stats-primary">
                  <span v-if="item.hp" class="kcp-stat"><b>{{ item.hp }}</b> {{ t('л.с.', 'hp') }}</span>
                  <span v-if="item.accel" class="kcp-stat">0–100: <b>{{ item.accel }}</b> {{ t('с', 's') }}</span>
                  <span v-if="item.top" class="kcp-stat"><b>{{ item.top }}</b> {{ t('км/ч', 'km/h') }}</span>
                </span>
                <span class="kcp-stats kcp-stats-secondary">
                  <span v-if="item.weight" class="kcp-stat"><b>{{ item.weight }}</b> {{ t('кг', 'kg') }}</span>
                  <span v-if="item.drive" class="kcp-stat">{{ t('привод', 'drive') }} <b>{{ item.drive }}</b></span>
                  <span v-if="item.trans" class="kcp-stat">{{ t('КПП', 'trans') }} <b>{{ item.trans }}</b></span>
                  <span v-if="item.torque" class="kcp-stat"><b>{{ item.torque }}</b> {{ t('Нм', 'Nm') }}</span>
                  <span v-if="item.induction" class="kcp-stat">{{ t('впуск', 'induction') }} <b>{{ item.induction }}</b></span>
                </span>
                <span class="kcp-stats">
                  <template v-if="!carVoteBlind">
                    <span v-if="carVoteCount(index) > 0" class="kcp-stat">{{ t('Голосов: ', 'Votes: ') }}<b>{{ carVoteCount(index) }}</b></span>
                  </template>
                  <span v-if="carVoteIsLeader(index)" class="kcp-window">{{ t('Лидер', 'Leading') }}</span>
                  <span v-if="item.model === carVoteMyVote" class="kcp-window">{{ t('Ваш голос', 'Your vote') }}</span>
                </span>
              </span>
            </button>
          </div>
        </div>
        <div v-else class="krp-panel kcp-panel" :class="[`kl-zoom-${hudPrefs.scale}`, 'kcp-cols-' + carPickGridCols]" role="dialog" :aria-label="t('Выбери машину', 'Choose car')">
          <div class="krp-head"><span class="krp-dot"></span><span class="krp-title">{{ t('Выбери машину', 'Choose car') }}</span></div>
          <div class="kcp-top">
            <div class="krp-from">{{ t('Выбери машину для заезда', 'Choose a car for this race') }}</div>
            <div class="kcp-timerbar">
              <div class="krp-timer"><span class="krp-secs">{{ carPickSeconds }}</span><span class="krp-unit">{{ t('сек', 'sec') }}</span></div>
              <div class="krp-bar" role="progressbar" :aria-label="t('Осталось времени', 'Time left')" :aria-valuenow="carPickBarPercent">
                <span class="krp-bar-fill" :style="{ transform: 'scaleX(' + carPickBarPct + ')' }"></span>
              </div>
            </div>
          </div>
          <div class="kcp-status">
            <span v-if="carPickActing && !carPickSent" class="kcp-turn kcp-turn-mine" role="status">{{ t('Ваш ход', 'Your turn') }}</span>
            <span v-else-if="!carPickActing" class="kcp-turn" role="status">{{ t('Ход: ', 'Turn: ') }}{{ carPickTurnName || t('Другой игрок', 'Other player') }}</span>
            <span v-if="carPickSent" class="kcp-sent" role="status">{{ t('Выбор отправлен', 'Choice sent') }}</span>
            <span v-if="carPickHpWindow" class="kcp-window">{{ t('Окно мощности', 'Power window') }}: {{ carPickHpMin }}–{{ carPickHpMax }} {{ t('л.с.', 'hp') }} (±{{ carPickWindowPct }}%)</span>
          </div>
          <div class="krm-list kcp-list" :class="{ 'kcp-locked': !carPickActing }" role="listbox" :aria-label="t('Список машин', 'Car list')" :aria-disabled="!carPickActing">
            <button
              v-for="(item, index) in carPickModels" :key="item.model" type="button"
              class="krm-option kcp-option" :class="{ 'krm-option-active': item.model === carPickChosen, 'kcp-option-mine': carPickActing }"
              role="option" :aria-selected="item.model === carPickChosen" :aria-label="carPickCardLabel(item)"
              :disabled="!carPickCanPick" @keydown="carPickKeydown($event, index)" @click="pickCar(item.model)"
            >
              <span class="kcp-thumb">
                <img v-if="carPickImageSrc(item)" class="kcp-thumb-img" :src="carPickImageSrc(item)" alt="" @error="carPickImageError(item)">
                <span v-else class="kcp-thumb-empty" aria-hidden="true">{{ item.name.slice(0, 1) }}</span>
              </span>
              <span class="kcp-card">
                <span class="kcp-name">{{ item.name }}</span>
                <span v-if="item.config" class="kcp-config">{{ item.config }}</span>
                <span v-if="carPickPowerClass(item.hp)" class="kcp-class" :class="'ki-class-' + carPickPowerClass(item.hp).key">{{ carPickPowerClass(item.hp).label }}</span>
                <span class="kcp-stats kcp-stats-primary">
                  <span v-if="item.hp" class="kcp-stat"><b>{{ item.hp }}</b> {{ t('л.с.', 'hp') }}</span>
                  <span v-if="item.accel" class="kcp-stat">0–100: <b>{{ item.accel }}</b> {{ t('с', 's') }}</span>
                  <span v-if="item.top" class="kcp-stat"><b>{{ item.top }}</b> {{ t('км/ч', 'km/h') }}</span>
                </span>
                <span class="kcp-stats kcp-stats-secondary">
                  <span v-if="item.weight" class="kcp-stat"><b>{{ item.weight }}</b> {{ t('кг', 'kg') }}</span>
                  <span v-if="item.drive" class="kcp-stat">{{ t('привод', 'drive') }} <b>{{ item.drive }}</b></span>
                  <span v-if="item.trans" class="kcp-stat">{{ t('КПП', 'trans') }} <b>{{ item.trans }}</b></span>
                  <span v-if="item.torque" class="kcp-stat"><b>{{ item.torque }}</b> {{ t('Нм', 'Nm') }}</span>
                  <span v-if="item.induction" class="kcp-stat">{{ t('впуск', 'induction') }} <b>{{ item.induction }}</b></span>
                </span>
              </span>
            </button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Ready-check before the start: countdown, "Готовы N/M" and the local vote.
       The overlay is pointer-transparent; only the panel takes clicks, so the
       prompt never blocks driving input. The server owns the actual result. -->
  <Teleport to="body">
    <Transition name="krc-fade">
      <div v-if="readyOpen" class="krc-overlay">
        <div class="krc-panel" :class="`kl-zoom-${hudPrefs.scale}`" role="dialog" :aria-label="t('Проверка готовности к заезду', 'Race ready check')">
          <header class="krc-head">
            <span class="krc-dot"></span>
            <span class="krc-title">{{ t('ГОТОВНОСТЬ К ЗАЕЗДУ', 'RACE READY CHECK') }}</span>
          </header>
          <div class="krc-score">
            <span class="krc-count-big">{{ readyCount }}/{{ readyTotal }}</span>
            <span class="krc-count-label">{{ t('Готовы', 'Ready') }}</span>
          </div>
          <div class="krc-status" :class="{ 'krc-status-ok': readyReached }">
            {{ readyReached ? t('Можно стартовать', 'Ready to start') : t('Нужно ещё ' + readyRemaining, 'Need ' + readyRemaining + ' more') }}
          </div>
          <div class="krc-bar" role="progressbar" :aria-label="t('Осталось времени', 'Time left')" :aria-valuenow="readyBarPercent">
            <span class="krc-bar-fill" :style="{ transform: 'scaleX(' + readyBarPct + ')' }"></span>
          </div>
          <div class="krc-timer">
            <span class="krc-secs">{{ readySeconds }}</span>
            <span class="krc-unit">{{ t('сек', 'sec') }}</span>
          </div>
          <div class="krc-actions">
            <button type="button" class="krc-btn krc-btn-yes" :class="{ 'krc-btn-on': readyVote === 1 }" :aria-pressed="readyVote === 1" @click="voteReady(1)">{{ t('Готов', 'Ready') }}</button>
            <button type="button" class="krc-btn krc-btn-no" :class="{ 'krc-btn-on': readyVote === 0 }" :aria-pressed="readyVote === 0" @click="voteReady(0)">{{ t('Не готов', 'Not ready') }}</button>
          </div>
          <div class="krc-meta">{{ t('нужно', 'need') }} {{ readyRequired }} · {{ t('можно передумать', 'you can change your vote') }}</div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Settings popover: opened by the header gear or /ke. It is teleported so
       the small HUD app never clips it. Panel-only pointer events, like the
       ready/proposal dialogs, so it never blocks game input. -->
  <template v-if="modulesHud">
  <Teleport to="body">
    <Transition name="kst-fade">
      <div v-if="settingsOpen" class="kst-overlay">
        <div
          class="kst-panel"
          :class="`kl-zoom-${hudPrefs.scale}`"
          role="dialog"
          :aria-label="t('Настройки HUD', 'HUD settings')"
        >
          <header class="kst-head">
            <span class="kst-dot"></span>
            <span class="kst-title">{{ t('НАСТРОЙКИ KE', 'KE SETTINGS') }}</span>
            <button type="button" class="kst-close" :title="t('Закрыть', 'Close')" :aria-label="t('Закрыть настройки', 'Close settings')" @click="closeSettings"
            ><svg viewBox="0 0 24 24" class="kl-icon" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg></button>
          </header>

          <template v-for="group in toggleGroups" :key="group.key">
            <div class="kst-group-title">{{ group.title }}</div>
            <div v-for="row in group.rows" :key="row.key" class="kst-row">
              <span class="kst-label">{{ row.label }}</span>
              <button type="button" class="kst-toggle" :class="{ 'kst-toggle-on': hudPrefs[row.key] }" :aria-pressed="hudPrefs[row.key]" @click="setToggle(row.key)">{{ hudPrefs[row.key] ? t('ВКЛ', 'ON') : t('ВЫКЛ', 'OFF') }}</button>
            </div>
          </template>

          <div class="kst-group">
            <span class="kst-group-title">{{ t('Масштаб', 'Scale') }}</span>
            <div class="kst-seg">
              <button v-for="value in [100, 120]" :key="value" type="button" class="kst-seg-btn" :class="{ 'kst-seg-on': hudPrefs.scale === value }" :aria-pressed="hudPrefs.scale === value" @click="setScale(value)">{{ value }}%</button>
            </div>
          </div>

          <div class="kst-group">
            <span class="kst-group-title">{{ t('Прозрачность', 'Opacity') }}</span>
            <div class="kst-slider">
              <input class="kst-range" type="range" min="85" max="100" step="5" :value="opacityPercent" :aria-label="t('Прозрачность панелей HUD', 'HUD panel opacity')" :aria-valuetext="`${opacityPercent}%`" @input="onOpacityInput" />
              <span class="kst-slider-val">{{ opacityPercent }}%</span>
            </div>
            <div class="kst-note">{{ t('Ниже 85% нельзя: текст должен читаться на светлом небе', 'Floor 85%: text must stay readable over a bright sky') }}</div>
          </div>

          <div class="kst-group">
            <span class="kst-group-title">{{ t('Громкость звуков сфер', 'Sphere sounds volume') }}</span>
            <div class="kst-slider">
              <input class="kst-range" type="range" min="0" max="100" step="5" :value="sphereVolume" :aria-label="t('Звуки сфер', 'Sphere sounds')" :aria-valuetext="`${sphereVolume}%`" @input="onSphereVolumeInput" />
              <span class="kst-slider-val">{{ sphereVolume }}%</span>
            </div>
          </div>

          <div class="kst-group">
            <span class="kst-group-title">{{ t('Громкость музыки', 'Music volume') }}</span>
            <div class="kst-slider">
              <button type="button" class="kst-music-mute" :class="{ 'kst-music-mute-off': musicMuted }" :title="musicMuted ? t('Включить музыку', 'Unmute music') : t('Выключить музыку', 'Mute music')" :aria-label="t('Выключить музыку', 'Mute music')" :aria-pressed="musicMuted" @click="toggleMusicMute"><svg viewBox="0 0 24 24" class="kl-icon" aria-hidden="true"><path d="M4 9v6h4l5 4V5L8 9H4z" fill="currentColor"/><path v-if="!musicMuted" d="M16 8.5a5 5 0 0 1 0 7M18.5 6a8.5 8.5 0 0 1 0 12" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/><path v-else d="M16 9l5 6M21 9l-5 6" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"/></svg></button>
              <input class="kst-range" type="range" min="0" max="100" step="1" :value="musicVolume" :aria-label="t('Громкость музыки', 'Music volume')" :aria-valuetext="`${musicVolume}%`" @input="onMusicVolume" />
              <span class="kst-slider-val">{{ musicVolume }}%</span>
            </div>
            <div v-if="musicNoTracks" class="kst-note">{{ t('Локальный плейлист не найден: добавь треки в art/sound/race', 'No local playlist: add tracks to art/sound/race') }}</div>
            <button v-if="musicHintVisible" type="button" class="kst-music-hint" @click="onMusicHintClick">{{ t('нажми, чтобы включить музыку', 'click to start the music') }}</button>
          </div>

          <div class="kst-group">
            <span class="kst-group-title">{{ t('Панель способностей', 'Abilities panel') }}</span>
            <div class="kst-seg" role="group" :aria-label="t('Положение панели способностей', 'Abilities panel position')">
              <button type="button" class="kst-seg-btn" :class="{ 'kst-seg-on': hudPrefs.abilitiesPos === 'left' }" :aria-pressed="hudPrefs.abilitiesPos === 'left'" @click="setAbilitiesPos('left')">{{ t('Слева', 'Left') }}</button>
              <button type="button" class="kst-seg-btn" :class="{ 'kst-seg-on': hudPrefs.abilitiesPos === 'center' }" :aria-pressed="hudPrefs.abilitiesPos === 'center'" @click="setAbilitiesPos('center')">{{ t('По центру', 'Center') }}</button>
              <button type="button" class="kst-seg-btn" :class="{ 'kst-seg-on': hudPrefs.abilitiesPos === 'right' }" :aria-pressed="hudPrefs.abilitiesPos === 'right'" @click="setAbilitiesPos('right')">{{ t('Справа', 'Right') }}</button>
            </div>
          </div>

          <div class="kst-group">
            <span class="kst-group-title">{{ t('Язык', 'Language') }}</span>
            <div class="kst-seg">
              <button type="button" class="kst-seg-btn" :class="{ 'kst-seg-on': !hudPrefs.lang }" :aria-pressed="!hudPrefs.lang" @click="setLang('')">{{ t('АВТО', 'AUTO') }}</button>
              <button type="button" class="kst-seg-btn" :class="{ 'kst-seg-on': hudPrefs.lang === 'en' }" :aria-pressed="hudPrefs.lang === 'en'" @click="setLang('en')">EN</button>
              <button type="button" class="kst-seg-btn" :class="{ 'kst-seg-on': hudPrefs.lang === 'ru' }" :aria-pressed="hudPrefs.lang === 'ru'" @click="setLang('ru')">RU</button>
            </div>
            <div class="kst-note">{{ t('Язык и маркеры BeamNG меняют только твой HUD, не панель', 'Language and BeamNG markers only change your HUD, not the dashboard') }}</div>
          </div>

          <div class="kst-foot">
            <div class="kst-reset-row">
              <button type="button" class="kst-reset" :class="{ 'kst-reset-armed': resetArmed }" @click="resetArmed ? resetHudPrefs() : askResetHudPrefs()">{{ resetArmed ? t('Подтвердить сброс?', 'Confirm reset?') : t('Сбросить настройки', 'Reset settings') }}</button>
              <button v-if="resetArmed" type="button" class="kst-reset kst-reset-cancel" @click="cancelResetHudPrefs">{{ t('Отмена', 'Cancel') }}</button>
            </div>
            <span class="kst-hint">/ke</span>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
  </template>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, watch } from 'vue'
import { useEvents } from '@/services/events'
import { useBridge } from '@/bridge'
import { createCore } from './hud/core.js'
import { createState } from './hud/state.js'
import { createMusic } from './hud/music.js'
import { createSounds } from './hud/sounds.js'
import { createEffects } from './hud/effects.js'
import { createBoost } from './hud/boost.js'
import { createAbilities } from './hud/abilities.js'
import { createFairness } from './hud/fairness.js'
import { createReady } from './hud/ready.js'
import { createRing } from './hud/ring.js'
import { createLobby } from './hud/lobby.js'
import { createResult } from './hud/result.js'
import { createCarPick } from './hud/carPick.js'
import { createCarVote } from './hud/carVote.js'
import { createRace } from './hud/race.js'
import { createClocks } from './hud/clock.js'
import { createMissions } from './hud/missions.js'
import { createBus } from './hud/bus.js'
const events = useEvents()
const { api: bridgeApi } = useBridge()
const core = createCore(bridgeApi)
const state = createState(core)
const music = createMusic(core)
const sounds = createSounds(core)
const effects = createEffects(core)
const boost = createBoost(core, state)
const abilities = createAbilities(core, state)
const fairness = createFairness(core)
const ready = createReady(core)
const ring = createRing(core, state)
const lobby = createLobby(core, state)
const result = createResult(core, state, effects, lobby)
const carPick = createCarPick(core)
const carVote = createCarVote(core)
const race = createRace(core, state, { effects, result, boost, abilities, ring, ready, lobby })
const missions = createMissions(core)
const bus = createBus(core)
const { hudScreen, hudScreenLabel, prevScreen, nextScreen, setScreen,
  hudPrefs, modulesHud, modulesMissions, settingsOpen, resetArmed, isCompact, t, hudStyleVars, opacityPercent, abilitiesPosClass,
  applyHudOpacity, loadHudPrefs, pushLanguageToLua, pushMarkersToLua, setToggle, setScale, setLang,
  onOpacityInput, setAbilitiesPos, askResetHudPrefs, cancelResetHudPrefs, resetHudPrefs,
  toggleSettings, closeSettings, applyLanguage, applyModuleState,
  applyUiCommand, applyUiSync, localizeModeLabel, engineLua } = core
const { mode, phase, raceFormat, elapsed, players, recoverCooldown, intro, introVisible, countdown,
  countdownVisible, resultVisible, isDerby, rowModeClass, modeLabel, formatLabel, headerTitle, trackName, phaseLabel,
  emptyLabel, proposeVisible, isCountdownGo, dragCountdown, resultFooter, applyRaceFormat,
  applyRaceTrack, fmtTime, fmtDist, fmtScore, fmtPenalty, rowClass } = state
const { musicVolume, musicMuted, musicAvailable, musicNoTracks, musicHintVisible, radioAvailable, radioPlaying, resetMusicRetries,
  loadMusicState, onMusicHintClick, onMusicVolume, toggleMusicMute, applyMusicEvent, initRaceMusic,
  disposeRaceMusic, toggleRadio, radioStep } = music
const { sphereVolume, loadSphereVolume, reloadSphereVolume, onSphereVolumeInput,
  clearSphereRetry } = sounds
const { rouletteVisible, rouletteStage, rouletteDone, rouletteModel, rouletteConfig, rouletteColor,
  mysteryVisible, mysteryLabel, mysteryDurationMs, mysteryRunId, rouletteColorLabel,
  clearRouletteTimers, hideRoulette, applyRoulette, clearMysteryTimers, hideMystery, applyMystery } = effects
const { boostVisible, boostCharges, boostMax, boostLevel, boostBarPct, applyBoost, useBoost,
  clearRecoverTimer, resetBoostPanel, clearRecoverCooldown, useRecover } = boost
const { abilityList, abilitiesVisible, abilityTone, abilityCoolPct, abilityTitle, hideAbilities,
  applyAbilities, useAbility } = abilities
const { fairnessResets, fairnessLimit, fairnessNotice, fairnessViolation, fairnessViolationText,
  fairnessViolationTitle, resetFairnessHud, resetFairnessViolation, applyFairnessViolation,
  applyFairnessReset } = fairness
const { readyOpen, readySeconds, readyCount, readyTotal, readyRequired, readyVote, readyBarPct,
  readyBarPercent, readyRemaining, readyReached, hideReadyCheck, voteReady, applyReadyCheck } = ready
const { ringLap, ringTotal, ringLastLap, ringBestLap, ringFinished, ringPanelVisible, ringTimeValue,
  ringAriaLabel, fmtLapTime, hideRing, applyRing } = ring
const { proposalConfigs, proposalOpen, proposalProposer, proposalSeconds, proposalYes, proposalNo,
  proposalVoted, proposalChoice, proposalBarPct, proposalBarPercent, proposalConfigsLoading,
  proposalConfigsError, proposalPickerOpen, proposalPickerSelection, proposalFilter,
  proposalFilterOptions, proposalVisibleOptions, proposalFormatOptions,
  proposalFormatLabel, proposalSummaryLabel, mapOptions, mapOptionsLoading, mapOptionsError,
  mapCurrentPath, mapCurrentName, mapPickerOpen, mapPickerSelection, mapFilter, mapTypeOptions,
  mapVisibleOptions, mapVoteOpen, mapVoteProposer, mapVoteSeconds, mapVoteBarPct, mapVoteBarPercent,
  mapVoteYes, mapVoteNo, mapVoteOnline, mapVoteTargetPath, mapVoteTargetName,
  mapVoteChoice, duelPlayers, duelPickerOpen, duelPickerSelection, duelWaitingOpen, duelTargetName,
  duelWaitSeconds, duelWaitPct, duelInviteOpen, duelInviteFromName, duelInviteSeconds, duelInvitePct,
  clearProposalTimer, clearProposalConfigsTimer, clearMapOptionsTimer, clearDuelLoadTimer,
  duelPlayersLoading, duelPlayersError, hideProposal,
  openProposalPicker, closeProposalPicker, retryProposalConfigs, selectProposalConfig,
  setProposalFilter, applyProposalConfigs, applyProposal, proposeRace, voteRace,
  mapOptionMeta, selectMapOption, setMapFilter, applyMapOptions, openMapPicker, closeMapPicker,
  retryMapOptions, proposeMapChange, hideMapVote, applyMapVote, voteMap, closeDuelPicker,
  closeDuelOverlays, applyDuelPlayers, openDuelPicker, selectDuelPlayer, retryDuelPlayers,
  challengeDuelPlayer, cancelDuelWait, applyDuelInvite, respondDuelInvite, applyDuelStatus } = lobby
const { clearResultTimer, dismissResult, applyResult, resultReopenVisible,
  pauseResultAutoHide, resumeResultAutoHide, reopenResult,
  trackVoteActive, trackVoteChoice, applyTrackVote, voteTrack, hideTrackVote } = result
const { carPickOpen, carPickSeconds, carPickBarPct, carPickBarPercent, carPickModels,
  carPickActing, carPickTurnName, carPickWindowPct, carPickHpWindow, carPickHpMin, carPickHpMax, carPickGridCols,
  carPickSent, carPickChosen, carPickCanPick, carPickImageSrc, carPickImageError,
  carPickCardLabel, carPickPowerClass, hideCarPick, applyCarPick, pickCar, carPickKeydown } = carPick
const { carVoteOpen, carVoteRound, carVoteMaxRounds, carVoteSeconds, carVoteBarPct, carVoteBarPercent,
  carVoteModels, carVoteBlind, carVoteVoted, carVoteTotal, carVoteMyVote, carVoteGridCols,
  carVoteImageSrc, carVoteImageError, carVoteCount, carVoteIsLeader,
  hideCarVote, applyCarVote, voteCar, carVoteKeydown } = carVote
// Isolated clock widgets: updates to the 10 Hz ring clock and 1 Hz elapsed
// timer stay inside the tiny child components instead of re-rendering the root.
const { RingClock, ElapsedClock } = createClocks()
const ringClockSource = { time: ringTimeValue, fmt: fmtLapTime }
const elapsedSource = { time: elapsed, fmt: fmtTime }
const { applyStandings, applyIntro, applyCountdown, clearCountdownTimer } = race
const { missionActive, missionFormat, missionTariff, missionStage, missionPassenger, missionDestination,
  missionStars, missionScore, missionPrompt, missionDistance, offersOpen, offersList, profileOpen, profileData, missionBrowsing, missionActionError,
  missionBusy, acceptBusy, cancelBusy, profileBusy, profileError, pendingFormat, missionUrgent, missionTimerKind, missionTimeLeft, missionWeightKg, missionWaitBonus, missionPenalties,
  missionTariffLabel, missionHeading, passengerLabel, stageLabel, starsDisplay, promptLabel, missionResultLabel, missionResultSummary, missionPenaltyItems, profileHistory, profileRatesLabel,
  estimatedFare, fareAvailable, distanceLabel, formatOfferDistance, formatOfferEta, timerTitle, timerLabel, applyMission, applyMissionOffers, applyMissionProfile,
  startMission, acceptOffer, declineOffers, requestProfile, closeProfile, cancelMission, clearMissionUi } = missions
const { busAvailable, busActive, busRoute, busStopIndex, busStopsTotal, busPhase, busDoors, busTimer,
  busOnboard, busCapacity, busDistanceNext, busDistanceEnd, busStars, busScore, busPenalties, busMissed,
  busOffers, busResult, busContinuation, busShift, busError, busBusy, busAcceptBusy, busCancelBusy,
  busBrowsing, busHeading, busTypeLabel, busPhaseLabel, busStopsView, busStopsPinnedStart, busStopsPinnedFinish,
  busStopsWindowRows, busStopsWindowMode, busStopsHiddenAbove, busStopsHiddenBelow, busStopsWindowCenter,
  busNextStopLabel, busStarsDisplay, busTimerTitle, busTimerLabel, busTimerLow, busDistanceNextLabel,
  busDistanceEndLabel, busOccupancyLabel, busPenaltyItems, busResultPenaltyItems, busOfferItems,
  busResultLabel, busResultFailed, busResultCompleted, busResultSummary, busResultScoreLine, busResultTripLine,
  busShiftLabel, busContinueLabel, busContinueTitle, busContinueRoute, busContinueTimerLabel, busContinueTimerLow,
  busErrorLabel, applyBusMission, clearBusUi, startBus, acceptBusOffer, declineBusOffer, continueShift, declineShift,
  cancelBus, endShift } = bus
// Auto-switch screens: joining a race flips to the leaderboard, starting a
// solo mission flips to the work panel, so the relevant content is always
// in view without a manual toggle.
watch(phase, (val, old) => {
  if ((val === 'countdown' || val === 'racing') && val !== old && !missionActive.value) {
    setScreen('races')
  }
})
watch(missionActive, (val) => {
  if (val) setScreen('work')
})
watch(offersOpen, (val) => {
  if (val) setScreen('work')
})
const busPriority = computed(() => busActive.value || busOffers.value.length > 0 || !!busResult.value || !!busContinuation.value || (!!busError.value && !missionActive.value && !missionBrowsing.value && !missionResultLabel.value && !missionResultSummary.value) || busBrowsing.value || (busBusy.value && !busActive.value))
// Taxi/delivery results keep the format tiles visible so a new order can start;
// active missions/trips, bus results and the profile panel hide them.
const workActionsVisible = computed(() => {
  if (!modulesMissions.value || profileOpen.value) return false
  if (missionActive.value || busActive.value) return false
  if (busResult.value || busContinuation.value) return false
  return true
})
function startBusWork() {
  if (!missionActive.value && !missionBrowsing.value && !(offersOpen.value && offersList.value.length > 0)) clearMissionUi()
  startBus()
}
const busViewKey = computed(() => {
  if (busActive.value && busRoute.value) return 'active'
  if (busResult.value || busContinuation.value) return 'result'
  if (busOffers.value.length > 0) return 'offers'
  if (busBrowsing.value) return 'search'
  return 'idle'
})
function focusIfLost(selectors) {
  if (typeof document === 'undefined' || typeof document.querySelector !== 'function') return
  nextTick(() => {
    const active = document.activeElement
    const lost = !active || active === document.body || active === document.documentElement || !active.isConnected || (active.getClientRects && active.getClientRects().length === 0)
    if (!lost) return
    for (const selector of selectors) {
      const target = document.querySelector(selector)
      if (target && !target.disabled) { try { target.focus() } catch (err) {}; return }
    }
  })
}
const busFocusTargets = {
  active: ['.km-bus .km-cancel', '.kl-work-tile--bus'],
  result: ['.km-continue .km-btn--primary', '.km-bus-result .km-btn--primary', '.km-bus-result .km-cancel', '.kl-work-tile--bus'],
  offers: ['.km-bus-offer', '.km-bus-offers .km-cancel', '.kl-work-tile--bus'],
  search: ['.km-bus-search .km-cancel', '.kl-work-tile--bus'],
  idle: ['.kl-work-tile--bus'],
}
watch(busActive, (val) => {
  if (val) setScreen('work')
})
watch(() => busResult.value?.trip_id || '', (val) => {
  if (val) setScreen('work')
})
watch(busViewKey, (val, old) => {
  if (val !== old) focusIfLost(busFocusTargets[val] || busFocusTargets.idle)
})
watch(hudScreen, (val) => {
  if (val !== 'work' && profileOpen.value) closeProfile()
  if (val === 'work') focusIfLost(busFocusTargets[busViewKey.value] || busFocusTargets.idle)
  else focusIfLost(['.kl-screen-btn', '.kl-gear', '.kl-propose', '.kb-btn'])
})
// hud=0 hides the leaderboard and every extra panel but keeps ready-check,
// car pick and car vote. Drop the hidden UI and its timers on disable so a
// later hud=1 starts clean instead of reviving stale overlays.
function applyModules(payload) {
  const next = applyModuleState(payload)
  if (!modulesMissions.value) clearMissionUi()
  if (!modulesMissions.value) clearBusUi()
  if (next) return
  applyIntro({ show: false })
  applyCountdown({ show: false })
  if (rouletteVisible.value) hideRoulette()
  else clearRouletteTimers()
  hideMystery()
  resetBoostPanel()
  clearRecoverCooldown()
  hideAbilities()
  hideRing()
  resetFairnessHud()
  resetFairnessViolation()
  hideProposal()
  closeProposalPicker()
  clearProposalConfigsTimer()
  closeMapPicker()
  clearMapOptionsTimer()
  hideMapVote()
  closeDuelOverlays()
  clearDuelLoadTimer()
  dismissResult()
  hideTrackVote()
  clearMissionUi()
  clearBusUi()
  players.value = []
  phase.value = 'idle'
  elapsed.value = 0
  raceFormat.value = ''
  trackName.value = ''
  intro.value = null
}
// Settings toggles are grouped and data-driven so the template stays inside
// its budget and `/ke` reads as one short list of labelled sections.
const toggleGroups = computed(() => [
  {
    key: 'show',
    title: t('Показывать', 'Show'),
    rows: [
      { key: 'showLeaderboard', label: t('Лидерборд', 'Leaderboard') },
      { key: 'showBoost', label: t('Буст', 'Boost') },
      { key: 'showMusic', label: t('Музыка', 'Music') },
      { key: 'showOverlays', label: t('Интро и результаты', 'Intro & results') },
      { key: 'nativeMarkers', label: t('Маркеры BeamNG', 'BeamNG markers') },
    ],
  },
  {
    key: 'layout',
    title: t('Вид', 'Layout'),
    rows: [
      { key: 'compact', label: t('Компактный режим', 'Compact mode') },
    ],
  },
])

/* ===== Picker keyboard navigation (roving tabindex) ===== */
function pickerNextIndex(event, index, count) {
  if (!count) return null
  if (event.key === 'ArrowDown') return (index + 1) % count
  if (event.key === 'ArrowUp') return (index - 1 + count) % count
  if (event.key === 'Home') return 0
  if (event.key === 'End') return count - 1
  return null
}

function focusPickerOption(parent, index) {
  const options = parent ? parent.querySelectorAll('[role="option"]') : []
  if (options[index]) {
    try { options[index].focus() } catch (err) {}
  }
}

function proposalPickerKeydown(event, index) {
  const list = proposalVisibleOptions.value
  const next = pickerNextIndex(event, index, list.length)
  if (next === null) return
  event.preventDefault()
  const parent = event.currentTarget ? event.currentTarget.parentElement : null
  selectProposalConfig(list[next].key)
  nextTick(() => focusPickerOption(parent, next))
}

function mapPickerKeydown(event, index) {
  const list = mapVisibleOptions.value
  const next = pickerNextIndex(event, index, list.length)
  if (next === null) return
  event.preventDefault()
  const parent = event.currentTarget ? event.currentTarget.parentElement : null
  selectMapOption(list[next].path)
  nextTick(() => focusPickerOption(parent, next))
}

function duelPickerKeydown(event, index) {
  const list = duelPlayers.value
  const next = pickerNextIndex(event, index, list.length)
  if (next === null) return
  event.preventDefault()
  const parent = event.currentTarget ? event.currentTarget.parentElement : null
  selectDuelPlayer(list[next].pid)
  nextTick(() => focusPickerOption(parent, next))
}

/* ===== Focus management for user-opened dialogs only ===== */
// Server-owned prompts (ready check, proposal/map vote, duel invite) and the
// results shown while still racing never take focus away from the car.
const DIALOG_SELECTORS = {
  settings: '.kst-panel',
  proposal: '.krmf-panel',
  map: '.krm-panel:not(.krmf-panel)',
  duel: '.kduel-panel:not(.kduel-invite)',
  duelWait: '.kduel-panel:not(.kduel-invite)',
  result: '.kr-panel',
}
const localDialogKey = computed(() => {
  if (settingsOpen.value) return 'settings'
  if (proposalPickerOpen.value) return 'proposal'
  if (mapPickerOpen.value) return 'map'
  if (duelPickerOpen.value) return 'duel'
  if (duelWaitingOpen.value) return 'duelWait'
  if (resultVisible.value && (phase.value === 'finished' || phase.value === 'idle')) return 'result'
  return ''
})

let focusReturnEl = null
let focusDialog = null

function dialogFocusables(root) {
  if (!root) return []
  const nodes = root.querySelectorAll('button:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex="-1"])')
  return Array.prototype.slice.call(nodes).filter((el) => {
    if (el.getAttribute('tabindex') === '-1') return false
    try { return el.getClientRects().length > 0 } catch (err) { return true }
  })
}

function leaveFocusDialog() {
  if (!focusDialog) return
  focusDialog = null
  const target = focusReturnEl
  focusReturnEl = null
  if (target && target.isConnected && typeof target.focus === 'function') {
    try { target.focus() } catch (err) {}
  }
}

function enterFocusDialog(key) {
  focusReturnEl = document.activeElement
  nextTick(() => {
    if (localDialogKey.value !== key) return
    const root = document.querySelector(DIALOG_SELECTORS[key])
    if (!root) return
    focusDialog = root
    const items = dialogFocusables(root)
    const target = items[0] || root
    if (target && typeof target.focus === 'function') {
      try { target.focus() } catch (err) {}
    }
  })
}

watch(localDialogKey, (next, prev) => {
  if (prev) leaveFocusDialog()
  if (next) enterFocusDialog(next)
})

// The profile is an inline disclosure, not a dialog: closing it from the
// keyboard returns focus to its header trigger only when focus was inside it.
function closeProfileFromUi() {
  const active = document.activeElement
  const restore = !!(active && active.closest && (active.closest('.km-profile') || active.closest('.kl-profile-btn')))
  closeProfile()
  if (!restore) return
  const btn = document.querySelector('.kl-profile-btn')
  if (btn) { try { btn.focus() } catch (err) {} }
}

let tickTimer = null
let hudKeydownHandler = null

onMounted(() => {
  loadHudPrefs()
  // The restored transparency has to reach the CSS variable of the teleported
  // panels before the first race paints them.
  applyHudOpacity()
  events.on('KunetskaLeaderboard', applyStandings)
  events.on('KunetskaRaceIntro', applyIntro)
  events.on('KunetskaRaceRoulette', applyRoulette)
  events.on('KunetskaRaceCountdown', applyCountdown)
  events.on('KunetskaRaceResult', applyResult)
  events.on('KunetskaMystery', applyMystery)
  events.on('KunetskaMusic', applyMusicEvent)
  events.on('KunetskaBoost', applyBoost)
  events.on('KunetskaRaceProposal', applyProposal)
  events.on('KunetskaProposalConfigs', applyProposalConfigs)
  events.on('KunetskaMapOptions', applyMapOptions)
  events.on('KunetskaMapVote', applyMapVote)
  events.on('KunetskaDuelPlayers', applyDuelPlayers)
  events.on('KunetskaDuelInvite', applyDuelInvite)
  events.on('KunetskaDuelStatus', applyDuelStatus)
  events.on('KunetskaAbilities', applyAbilities)
  events.on('KunetskaRaceFormat', applyRaceFormat)
  events.on('KunetskaRaceTrack', applyRaceTrack)
  events.on('KunetskaRing', applyRing)
  events.on('KunetskaFairnessReset', applyFairnessReset)
  events.on('KunetskaFairnessViolation', applyFairnessViolation)
  events.on('KunetskaReadyCheck', applyReadyCheck)
  events.on('KunetskaTrackVote', applyTrackVote)
  events.on('KunetskaCarPick', applyCarPick)
  events.on('KunetskaCarVote', applyCarVote)
  events.on('KunetskaMission', applyMission)
  events.on('KunetskaMissionOffers', applyMissionOffers)
  events.on('KunetskaMissionProfile', applyMissionProfile)
  events.on('KunetskaMissionBus', applyBusMission)
  events.on('KunetskaLanguage', applyLanguage)
  events.on('KunetskaModules', applyModules)
  events.on('KunetskaUiCommand', applyUiCommand)
  events.on('KunetskaUiSync', applyUiSync)
  // Smooth the on-screen timer between the 1 Hz server packets.
  tickTimer = setInterval(() => {
    if (phase.value === 'racing') elapsed.value += 1
  }, 1000)

  initRaceMusic()
  // Fresh mount: forget any retry budget left over from a previous instance
  // (HMR/reload) so the state probe starts clean.
  resetMusicRetries()
  loadMusicState()
  loadSphereVolume()
  // The Lua client re-sends the active playlist if the HUD mounts late or is
  // reloaded mid-race. modScript defines a no-op stub, so a direct call is
  // safe (and parseable by engineLua) while the extension is still loading.
  engineLua('ke_musicHudReady()', () => {
    // The reply proves the music API answered; if the first probe gave up
    // before the extension loaded, retry the volume/mute state now.
    resetMusicRetries()
    if (!musicAvailable.value) loadMusicState()
    reloadSphereVolume()
  })
  // Ask Lua for a format pushed before this app mounted (the HUD can be added
  // automatically after ke_prepare). modScript defines a no-op stub.
  engineLua('ke_raceFormatHudReady()')
  // Same for the fairness counter: a mounted-mid-race HUD gets the last
  // resets/limit pair instead of waiting for the next accepted reset.
  engineLua('ke_fairnessResetHudReady()')
  engineLua('ke_fairnessViolationHudReady()')
  // A HUD mounted during the ready phase must show the active vote window
  // without waiting for the next counter packet.
  engineLua('ke_readyCheckHudReady()')
  // Ask Lua for the race config list (built-in + user presets) on mount.
  engineLua('ke_proposal_configs_request()')
  // A HUD mounted into an active lobby map vote gets the list and current
  // proposal without waiting for the next click.
  engineLua('ke_map_vote_request()')
  // A late-mounted HUD restores a pending duel invite (if any).
  engineLua('ke_duelHudReady()')
  // A HUD mounted mid-race asks Lua for the current class ability roster.
  engineLua('ke_ability_request()')
  // A late-mounted HUD restores the active solo mission and its profile prompt.
  engineLua('ke_mission_hud_ready()')
  // Restore the local language override and announce this HUD to Lua. The
  // language event is the default (server) language until a local choice wins.
  pushLanguageToLua('init')
  // Chat/HUD language is separate from the world visuals: restore the marker
  // preference the same way, before the first race can start.
  pushMarkersToLua()
  engineLua('ke_uiHudReady()')
  reloadSphereVolume()
  // Esc closes local dismissible overlays; it never touches game input
  // otherwise. The server-owned vote/ready dialogs (proposalOpen, mapVoteOpen,
  // readyOpen) are deliberately not closed here: they stay pointer-transparent
  // outside the panel, the server re-broadcasts them every second, and hiding
  // them locally would remove the vote buttons while the vote keeps running.
  hudKeydownHandler = (event) => {
    // Keep Tab inside a user-opened dialog; other overlays never trap it.
    if (event.key === 'Tab' && focusDialog && focusDialog.isConnected) {
      const items = dialogFocusables(focusDialog)
      if (items.length) {
        const first = items[0]
        const last = items[items.length - 1]
        const active = document.activeElement
        if (!focusDialog.contains(active)) {
          event.preventDefault()
          try { (event.shiftKey ? last : first).focus() } catch (err) {}
        } else if (event.shiftKey && active === first) {
          event.preventDefault()
          try { last.focus() } catch (err) {}
        } else if (!event.shiftKey && active === last) {
          event.preventDefault()
          try { first.focus() } catch (err) {}
        }
      }
      return
    }
    if (event.key !== 'Escape') return
    if (settingsOpen.value) closeSettings()
    else if (proposalPickerOpen.value) closeProposalPicker()
    else if (mapPickerOpen.value) closeMapPicker()
    else if (duelPickerOpen.value) closeDuelPicker()
    else if (duelWaitingOpen.value) cancelDuelWait()
    else if (profileOpen.value) closeProfileFromUi()
    else if (resultVisible.value) dismissResult()
  }
  document.addEventListener('keydown', hudKeydownHandler, true)
})

onUnmounted(() => {
  events.off('KunetskaLeaderboard', applyStandings)
  events.off('KunetskaRaceIntro', applyIntro)
  events.off('KunetskaRaceRoulette', applyRoulette)
  events.off('KunetskaRaceCountdown', applyCountdown)
  events.off('KunetskaRaceResult', applyResult)
  events.off('KunetskaMystery', applyMystery)
  events.off('KunetskaMusic', applyMusicEvent)
  events.off('KunetskaBoost', applyBoost)
  events.off('KunetskaRaceProposal', applyProposal)
  events.off('KunetskaProposalConfigs', applyProposalConfigs)
  events.off('KunetskaMapOptions', applyMapOptions)
  events.off('KunetskaMapVote', applyMapVote)
  events.off('KunetskaDuelPlayers', applyDuelPlayers)
  events.off('KunetskaDuelInvite', applyDuelInvite)
  events.off('KunetskaDuelStatus', applyDuelStatus)
  events.off('KunetskaAbilities', applyAbilities)
  events.off('KunetskaRaceFormat', applyRaceFormat)
  events.off('KunetskaRaceTrack', applyRaceTrack)
  events.off('KunetskaRing', applyRing)
  events.off('KunetskaFairnessReset', applyFairnessReset)
  events.off('KunetskaFairnessViolation', applyFairnessViolation)
  events.off('KunetskaReadyCheck', applyReadyCheck)
  events.off('KunetskaTrackVote', applyTrackVote)
  events.off('KunetskaCarPick', applyCarPick)
  events.off('KunetskaCarVote', applyCarVote)
  events.off('KunetskaMission', applyMission)
  events.off('KunetskaMissionOffers', applyMissionOffers)
  events.off('KunetskaMissionProfile', applyMissionProfile)
  events.off('KunetskaMissionBus', applyBusMission)
  events.off('KunetskaLanguage', applyLanguage)
  events.off('KunetskaModules', applyModules)
  events.off('KunetskaUiCommand', applyUiCommand)
  events.off('KunetskaUiSync', applyUiSync)
  if (hudKeydownHandler) {
    document.removeEventListener('keydown', hudKeydownHandler, true)
    hudKeydownHandler = null
  }
  leaveFocusDialog()
  // The popover does not outlive the HUD instance; keep /ke in sync.
  if (settingsOpen.value) engineLua('ke_uiSettingsState(false)')
  // Lua must queue /ke subcommands again instead of writing them into an
  // event no app is listening to.
  engineLua('ke_uiHudGone()')
  // Drop the counter/notice and its timer so a remount starts clean.
  resetFairnessHud()
  resetFairnessViolation()
  // The vote window goes with the HUD instance; the next mount re-asks Lua.
  hideReadyCheck()
  // Stop the audio, revoke the blob URL and drop the gesture listeners.
  disposeRaceMusic()
  resetMusicRetries()
  clearSphereRetry()
  clearRouletteTimers()
  // Invalidates and clears the mystery reel interval/hide/schedule timers.
  clearMysteryTimers()
  clearProposalTimer()
  clearProposalConfigsTimer()
  clearMapOptionsTimer()
  clearDuelLoadTimer()
  // The map vote overlay and picker go with the HUD instance.
  hideMapVote()
  mapPickerOpen.value = false
  // Duel overlays and their timers go with the HUD instance too.
  closeDuelOverlays()
  clearRecoverTimer()
  // Ability slots and their cooldown interval go with the HUD instance.
  hideAbilities()
  // Ring lap clock interval and panel state go with the HUD instance.
  hideRing()
  if (tickTimer) {
    clearInterval(tickTimer)
    tickTimer = null
  }
  clearCountdownTimer()
  clearResultTimer()
  hideTrackVote()
  hideCarPick()
  hideCarVote()
})
</script>

<style scoped lang="scss" src="./styles/app.scss"></style>
