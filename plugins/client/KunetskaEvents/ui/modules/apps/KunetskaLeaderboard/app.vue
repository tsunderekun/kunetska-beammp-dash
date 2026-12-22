<template>
  <div
    class="kl-root"
    :class="[
      `kl-mode-${mode}`,
      `kl-phase-${phase}`,
      `kl-zoom-${hudPrefs.scale}`,
      { 'kl-compact': isCompact, 'kl-settings-open': settingsOpen },
    ]"
    :style="hudStyleVars"
  >
    <header class="kl-header">
      <div class="kl-head-main">
        <div class="kl-head-left">
          <span class="kl-mode">{{ modeLabel }}</span>
          <span class="kl-phase">{{ phaseLabel }}</span>
        </div>
        <div class="kl-head-right">
          <span class="kl-elapsed">{{ fmtTime(elapsed) }}</span>
          <button
            type="button"
            class="kl-gear"
            :class="{ 'kl-gear-on': settingsOpen }"
            :title="t('Настройки HUD', 'HUD settings') + ' (/ke)'"
            :aria-label="t('Настройки HUD', 'HUD settings')"
            :aria-expanded="settingsOpen"
            @click="toggleSettings"
          >⚙</button>
        </div>
      </div>
      <div
        v-if="(!isCompact && ((formatLabel && formatLabel !== modeLabel) || fairnessLimit > 0 || fairnessViolationText)) || phase === 'racing'"
        class="kl-head-extra"
      >
        <div class="kl-chips">
          <span
            v-if="formatLabel && formatLabel !== modeLabel"
            class="kl-format"
            :title="t(`Формат заезда: ${formatLabel}`, `Race format: ${formatLabel}`)"
          >{{ formatLabel }}</span>
          <span
            v-if="fairnessLimit > 0"
            class="kl-resets"
            :class="{ 'kl-resets-hot': fairnessResets >= fairnessLimit }"
            :title="t(`Fairness: ресетов ${fairnessResets} из ${fairnessLimit}`, `Fairness: resets ${fairnessResets} of ${fairnessLimit}`)"
          >{{ t('ресеты', 'resets') }} {{ fairnessResets }}/{{ fairnessLimit }}</span>
          <span
            v-if="fairnessViolationText"
            class="kl-resets"
            :class="{ 'kl-resets-hot': fairnessViolation && fairnessViolation.mode === 'disq' }"
            :title="fairnessViolationTitle"
          >{{ fairnessViolationText }}</span>
        </div>
        <button
          v-if="phase === 'racing'"
          type="button"
          class="kl-recover"
          :disabled="recoverCooldown > 0"
          :title="t('Восстановить машину на ближайшем чекпоинте или дороге', 'Recover the car to the nearest checkpoint or road') + ' · ' + t('клавиша Y (меняется в управлении)', 'key Y (remappable in controls)')"
          :aria-label="t('Восстановить машину', 'Recover car')"
          @click="useRecover"
        >{{ recoverCooldown > 0 ? t('Восстановление ' + recoverCooldown + 'с', 'Recover ' + recoverCooldown + 's') : t('Восстановить', 'Recover') }}</button>
      </div>
    </header>

    <!-- Ring format: lap counter, current lap clock and best lap. In-flow under
         the header, so it never covers the table, abilities or speedometer.
         Lua pushes KunetskaRing on prepare/GO/laps/finish/stop. -->
    <div
      v-if="ringPanelVisible"
      class="kl-ring"
      :class="{ 'kl-ring-done': ringFinished }"
      role="group"
      :aria-label="ringAriaLabel"
    >
      <div class="kl-ring-main">
        <span class="kl-ring-lap">{{ t(`КРУГ ${ringLap}/${ringTotal}`, `LAP ${ringLap}/${ringTotal}`) }}</span>
        <span v-if="ringFinished" class="kl-ring-fin">{{ t('ФИНИШ', 'FINISH') }}</span>
        <span class="kl-ring-time">{{ fmtLapTime(ringTimeValue) }}</span>
      </div>
      <div class="kl-ring-best">
        <span>{{ t('ЛУЧШИЙ КРУГ', 'BEST LAP') }}</span>
        <span class="kl-ring-best-val">{{ ringBestLap !== null ? fmtLapTime(ringBestLap) : '—' }}</span>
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

    <div v-if="hudPrefs.showLeaderboard && players.length" class="kl-table">
      <div class="kl-row kl-head" :class="rowModeClass">
        <span class="kl-cell kl-place">#</span>
        <span class="kl-cell kl-name">{{ t('Пилот', 'Driver') }}</span>
        <template v-if="isDerby">
          <span class="kl-cell kl-score">{{ t('Очки', 'Score') }}</span>
        </template>
        <template v-else>
          <span v-if="!isCompact" class="kl-cell kl-dist">{{ t('Дист.', 'Dist.') }}</span>
          <span class="kl-cell kl-time">{{ t('Время', 'Time') }}</span>
          <span v-if="!isCompact" class="kl-cell kl-pen">{{ t('Штр.', 'Pen.') }}</span>
        </template>
      </div>

      <div
        v-for="p in players"
        :key="p.key"
        class="kl-row kl-data"
        :class="[rowModeClass, rowClass(p)]"
      >
        <span class="kl-cell kl-place">{{ p.disq ? '—' : p.place }}</span>
        <span class="kl-cell kl-name" :title="p.name">
          <span class="kl-name-text">{{ p.name || '—' }}</span>
          <span v-if="p.finished" class="kl-flag kl-finish-mark">✓</span>
          <span v-else-if="p.disq" class="kl-flag kl-disq-mark">✕</span>
        </span>

        <template v-if="isDerby">
          <span class="kl-cell kl-score">{{ fmtScore(p.score) }}</span>
          <span v-if="!isCompact" class="kl-detail">
            {{ t('урон', 'damage') }} {{ fmtScore(p.damage) }} · {{ t('время', 'time') }} {{ fmtScore(p.timePoints) }} · {{ t('ремонт', 'repair') }} {{ fmtScore(p.repair) }}
          </span>
        </template>

        <template v-else>
          <span v-if="!isCompact" class="kl-cell kl-dist">{{ fmtDist(p.dist) }}</span>
          <span class="kl-cell kl-time">{{ p.finished ? fmtTime(p.finishTime) : '—' }}</span>
          <span v-if="!isCompact" class="kl-cell kl-pen" :class="{ 'kl-pen-active': p.penalty > 0 }">{{ fmtPenalty(p.penalty) }}</span>
        </template>
      </div>
    </div>

    <div v-else-if="hudPrefs.showLeaderboard" class="kl-empty">{{ emptyLabel }}</div>

    <div v-if="proposeVisible" class="kl-lobby-actions">
      <button
        type="button"
        class="kl-propose"
        :disabled="proposalOpen || mapVoteOpen || proposalPickerOpen"
        :title="proposalOpen || mapVoteOpen ? t('Голосование уже идёт', 'A vote is already running') : t('Выбрать тип заезда и предложить его игрокам', 'Pick a race type and propose it to players')"
        @click="openProposalPicker"
      >{{ t('Предложить заезд', 'Propose race') }}</button>
      <button
        type="button"
        class="kl-propose kl-propose-map"
        :disabled="proposalOpen || mapVoteOpen || mapPickerOpen"
        :title="mapVoteOpen ? t('Голосование за карту уже идёт', 'A map vote is already running') : (proposalOpen ? t('Голосование уже идёт', 'A vote is already running') : t('Сменить карту голосованием', 'Vote to change the map'))"
        @click="openMapPicker"
      >🗺 {{ t('Карта', 'Map') }}</button>
      <button
        type="button"
        class="kl-propose kl-propose-duel"
        :disabled="proposalOpen || mapVoteOpen || mapPickerOpen || duelWaitingOpen || duelInviteOpen"
        :aria-label="t('Дуэль 1×1', 'Duel 1×1')"
        :title="duelWaitingOpen ? t('Вызов на дуэль уже отправлен', 'A duel challenge is already pending') : t('Вызвать игрока на дуэль 1×1 в HUD', 'Challenge a player to a 1×1 duel in the HUD')"
        @click="openDuelPicker"
      >{{ t('Дуэль', 'Duel') }}</button>
    </div>

    <div v-if="isDerby && players.length && !isCompact" class="kl-footnote">
      {{ t('Очки = урон + время − ремонт', 'Score = damage + time − repair') }}
    </div>

    <div
      v-if="hudPrefs.showMusic && !isCompact && musicAvailable"
      class="kl-music"
      :class="{ 'kl-music-muted': musicMuted }"
      :title="t('Громкость гоночного саундтрека', 'Race soundtrack volume')"
    >
      <div class="kl-music-row">
        <button
          type="button"
          class="kl-mute"
          :class="{ 'kl-mute-off': musicMuted }"
          :title="musicMuted ? t('Включить музыку', 'Unmute music') : t('Выключить музыку', 'Mute music')"
          :aria-label="musicMuted ? t('Включить музыку', 'Unmute music') : t('Выключить музыку', 'Mute music')"
          :aria-pressed="musicMuted"
          @click="toggleMusicMute"
        >♪</button>
        <input
          class="kl-music-range"
          type="range"
          min="0"
          max="100"
          step="1"
          :value="musicVolume"
          :aria-label="t('Громкость гоночного саундтрека', 'Race soundtrack volume')"
          :aria-valuetext="`${musicVolume}%`"
          @input="onMusicVolume"
        />
        <span class="kl-music-val">{{ musicVolume }}%</span>
      </div>
      <button
        v-if="musicHintVisible"
        type="button"
        class="kl-music-hint"
        @click="onMusicHintClick"
      >{{ t('нажми, чтобы включить музыку', 'click to start the music') }}</button>
    </div>
    <div
      v-else-if="hudPrefs.showMusic && !isCompact && musicNoTracks"
      class="kl-music kl-music-empty"
      :title="t('Локальный плейлист не найден: добавь треки в art/sound/race', 'No local playlist: add tracks to art/sound/race')"
    >{{ t('♪ нет треков', '♪ no tracks') }}</div>
  </div>

  <!-- Full-screen race intro: car name + Forza-style power class card. -->
  <Teleport to="body">
    <Transition name="ki-fade">
      <div v-if="hudPrefs.showOverlays && introVisible && intro" class="ki-overlay">
        <div class="ki-panel" :class="`kl-zoom-${hudPrefs.scale}`">
          <div class="ki-mode">{{ localizeModeLabel(intro.modeLabel) }}</div>
          <div class="ki-name">{{ intro.name }}</div>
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
            <div
              class="kru-stage"
              :class="{ 'kru-active': rouletteStage === 0, 'kru-done': rouletteStage > 0 }"
            >
              <span class="kru-label">{{ t('МОДЕЛЬ', 'MODEL') }}</span>
              <span class="kru-value">{{ rouletteModel || '—' }}</span>
            </div>

            <div
              class="kru-stage"
              :class="{ 'kru-active': rouletteStage === 1, 'kru-done': rouletteStage > 1 }"
            >
              <span class="kru-label">{{ t('КОНФИГ', 'CONFIG') }}</span>
              <span class="kru-value">{{ rouletteConfig || '—' }}</span>
            </div>

            <div
              class="kru-stage"
              :class="{ 'kru-active': rouletteStage === 2, 'kru-done': rouletteStage > 2 }"
            >
              <span class="kru-label">{{ t('ЦВЕТ', 'COLOUR') }}</span>
              <span class="kru-value kru-color-value">
                <span
                  class="kru-swatch"
                  :style="{ backgroundColor: rouletteColor, boxShadow: `0 0 16px ${rouletteColor}` }"
                ></span>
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
        <div class="kr-panel" :class="`kl-zoom-${hudPrefs.scale}`">
          <header class="kr-head">
            <div>
              <div class="kr-title">{{ isDerby ? t('ИТОГИ ДЕРБИ', 'DERBY RESULTS') : t('ИТОГИ ЗАЕЗДА', 'RACE RESULTS') }}</div>
              <div class="kr-sub">{{ t('Место · Пилот · Результат', 'Place · Driver · Result') }}</div>
            </div>
            <button
              type="button"
              class="kr-count"
              :title="t('Закрыть', 'Close')"
              :aria-label="t('Закрыть результаты', 'Close results')"
              @click="dismissResult"
            >{{ players.length }} {{ t('пил.', 'drv.') }} · ✕</button>
          </header>

          <div v-if="players.length" class="kr-table">
            <div class="kr-row kr-th" :class="rowModeClass">
              <span>#</span>
              <span>{{ t('Пилот', 'Driver') }}</span>
              <template v-if="isDerby">
                <span>{{ t('Очки', 'Score') }}</span>
              </template>
              <template v-else>
                <span>{{ t('Дист.', 'Dist.') }}</span>
                <span>{{ t('Время', 'Time') }}</span>
                <span>{{ t('Штр.', 'Pen.') }}</span>
              </template>
            </div>

            <div
              v-for="p in players"
              :key="p.key"
              class="kr-row"
              :class="[rowModeClass, rowClass(p)]"
            >
              <span class="kr-place">{{ p.disq ? '—' : p.place }}</span>
              <span class="kr-name" :title="p.name">
                {{ p.name || '—' }}
                <span v-if="p.finished" class="kr-mark kr-ok">✓</span>
                <span v-else-if="p.disq" class="kr-mark kr-bad">✕</span>
              </span>
              <template v-if="isDerby">
                <span class="kr-score">{{ fmtScore(p.score) }}</span>
              </template>
              <template v-else>
                <span>{{ p.finished ? '—' : fmtDist(p.dist) }}</span>
                <span>{{ p.finished ? fmtTime(p.finishTime) : '—' }}</span>
                <span :class="{ 'kr-pen': p.penalty > 0 }">{{ fmtPenalty(p.penalty) }}</span>
              </template>
            </div>
          </div>
          <div v-else class="kr-empty">{{ t('Нет данных о пилотах', 'No driver data') }}</div>

          <div class="kr-foot">{{ resultFooter }}</div>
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
        <div class="kmz-bar">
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
        <button
          type="button"
          class="kb-btn"
          :disabled="boostCharges < 1"
          :title="(boostCharges > 0 ? t(`Потратить заряд буста (${boostCharges}/${boostMax})`, `Spend a boost charge (${boostCharges}/${boostMax})`) : t('Нет зарядов буста', 'No boost charges')) + ' · ' + t('клавиша T (меняется в управлении)', 'key T (remappable in controls)')"
          @click="useBoost"
        >
          <span class="kb-label">{{ t('БУСТ', 'BOOST') }}</span>
          <span class="kb-count">×{{ boostCharges }}</span>
        </button>
        <div class="kb-pips">
          <span
            v-for="i in boostMax"
            :key="i"
            class="kb-pip"
            :class="{ 'kb-pip-on': i <= boostCharges }"
          ></span>
        </div>
        <div class="kb-bar">
          <span class="kb-bar-fill" :style="{ width: boostBarPct }"></span>
        </div>
        <span class="kb-meta">{{ boostCharges }}/{{ boostMax }}<template v-if="boostLevel > 0"> · LV{{ boostLevel }}</template> · T</span>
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
        <button
          v-for="item in abilityList"
          :key="`${item.slot}-${item.id}`"
          type="button"
          class="kl-ability"
          :class="[`kl-ability-${abilityTone(item.id)}`, { 'kl-ability-cooling': item.remaining > 0 }]"
          :disabled="item.remaining > 0"
          :title="abilityTitle(item)"
          :aria-label="abilityTitle(item)"
          @click="useAbility(item)"
        >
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
          <div class="krp-timer">
            <span class="krp-secs">{{ proposalSeconds }}</span>
            <span class="krp-unit">{{ t('сек', 'sec') }}</span>
          </div>
          <div class="krp-counts">
            <span class="krp-yes-count">{{ t('Да', 'Yes') }} {{ proposalYes }}</span>
            <span class="krp-no-count">{{ t('Нет', 'No') }} {{ proposalNo }}</span>
          </div>
          <div class="krp-actions">
            <button
              type="button"
              class="krp-btn krp-btn-yes"
              :disabled="proposalVoted"
              @click="voteRace(1)"
            >{{ t('Да', 'Yes') }}</button>
            <button
              type="button"
              class="krp-btn krp-btn-no"
              :disabled="proposalVoted"
              @click="voteRace(0)"
            >{{ t('Нет', 'No') }}</button>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Player-proposed race type picker: choose random/sprint/derby/rally/
       ring/heat-final/drag, then the server opens the Yes/No vote. -->
  <Teleport to="body">
    <Transition name="krp-fade">
      <div v-if="proposalPickerOpen" class="krp-overlay krmf-overlay">
        <div
          class="krp-panel krmf-panel"
          :class="`kl-zoom-${hudPrefs.scale}`"
          role="dialog"
          :aria-label="t('Тип заезда', 'Race type')"
        >
          <div class="krp-head">
            <span class="krp-dot"></span>
            <span class="krp-title">{{ t('ТИП ЗАЕЗДА', 'RACE TYPE') }}</span>
          </div>
          <div class="krmf-list" role="listbox" :aria-label="t('Выбор типа заезда', 'Race type selection')">
            <button
              v-for="item in proposalFormatOptions"
              :key="item.key"
              type="button"
              class="krmf-option"
              :class="{ 'krmf-option-active': item.key === proposalPickerSelection }"
              role="option"
              :aria-selected="item.key === proposalPickerSelection"
              @click="selectProposalFormat(item.key)"
            >
              <span class="krmf-option-name">{{ item.name }}</span>
              <span class="krmf-option-desc">{{ item.desc }}</span>
            </button>
          </div>
          <div class="krp-actions krmf-actions">
            <button
              type="button"
              class="krp-btn krm-btn-cancel"
              @click="closeProposalPicker"
            >{{ t('Отмена', 'Cancel') }}</button>
            <button
              type="button"
              class="krp-btn krm-btn-go"
              :disabled="!proposalPickerSelection"
              @click="proposeRace(proposalPickerSelection)"
            >{{ t('Предложить', 'Propose') }}</button>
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
          <div
            v-if="mapOptions.length"
            class="krm-list"
            role="listbox"
            :aria-label="t('Выбор карты', 'Map selection')"
          >
            <button
              v-for="item in mapOptions"
              :key="item.path"
              type="button"
              class="krm-option"
              :class="{
                'krm-option-active': item.path === mapPickerSelection,
                'krm-option-current': item.path === mapCurrentPath,
              }"
              role="option"
              :aria-selected="item.path === mapPickerSelection"
              @click="selectMapOption(item.path)"
            >
              <span class="krm-option-name">{{ item.name || item.path }}</span>
              <span class="krm-option-meta">{{ mapOptionMeta(item) }}</span>
            </button>
          </div>
          <div v-if="!mapOptions.length" class="krm-empty">{{ t('Список карт недоступен', 'Map list is unavailable') }}</div>
          <div class="krp-actions krm-actions">
            <button
              type="button"
              class="krp-btn krm-btn-cancel"
              @click="closeMapPicker"
            >{{ t('Отмена', 'Cancel') }}</button>
            <button
              type="button"
              class="krp-btn krm-btn-go"
              :disabled="!mapPickerSelection"
              @click="proposeMapChange"
            >{{ t('Предложить смену карты', 'Propose map change') }}</button>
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
          <div class="krp-counts krmv-counts">
            <span class="krp-yes-count">{{ t('Да', 'Yes') }} {{ mapVoteYes }}</span>
            <span class="krp-no-count">{{ t('Нет', 'No') }} {{ mapVoteNo }}</span>
            <span class="krmv-online">{{ t('Онлайн', 'Online') }} {{ mapVoteOnline }}</span>
          </div>
          <div class="krmv-rule">
            {{ t(`Нужно 100%: ${mapVoteYes} из ${mapVoteOnline}`, `All players: ${mapVoteYes}/${mapVoteOnline}`) }}
          </div>
          <div class="krp-actions">
            <button
              type="button"
              class="krp-btn krp-btn-yes"
              :class="{ 'krp-btn-on': mapVoteChoice === 1 }"
              :aria-pressed="mapVoteChoice === 1"
              @click="voteMap(1)"
            >{{ t('Да', 'Yes') }}</button>
            <button
              type="button"
              class="krp-btn krp-btn-no"
              :class="{ 'krp-btn-on': mapVoteChoice === 0 }"
              :aria-pressed="mapVoteChoice === 0"
              @click="voteMap(0)"
            >{{ t('Нет', 'No') }}</button>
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
          <div
            v-if="duelPlayers.length"
            class="kduel-list"
            role="listbox"
            :aria-label="t('Онлайн-игроки', 'Online players')"
          >
            <button
              v-for="item in duelPlayers"
              :key="item.pid"
              type="button"
              class="krm-option kduel-option"
              :class="{ 'krm-option-active': item.pid === duelPickerSelection }"
              role="option"
              :aria-selected="item.pid === duelPickerSelection"
              @click="selectDuelPlayer(item.pid)"
            >
              <span class="krm-option-name">{{ item.name }}</span>
            </button>
          </div>
          <div v-else class="krm-empty">{{ t('Других игроков онлайн нет', 'No other players online') }}</div>
          <div class="krp-actions kduel-actions">
            <button
              type="button"
              class="krp-btn krm-btn-cancel"
              @click="closeDuelPicker"
            >{{ t('Отмена', 'Cancel') }}</button>
            <button
              type="button"
              class="krp-btn krm-btn-go"
              :disabled="duelPickerSelection === null"
              @click="challengeDuelPlayer"
            >{{ t('Вызвать на дуэль', 'Challenge') }}</button>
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
          <div class="krp-actions">
            <button
              type="button"
              class="krp-btn krm-btn-cancel"
              @click="cancelDuelWait"
            >{{ t('Отменить вызов', 'Cancel challenge') }}</button>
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
          <div class="krp-actions">
            <button
              type="button"
              class="krp-btn krp-btn-yes"
              @click="respondDuelInvite(1)"
            >{{ t('Принять', 'Accept') }}</button>
            <button
              type="button"
              class="krp-btn krp-btn-no"
              @click="respondDuelInvite(0)"
            >{{ t('Отклонить', 'Decline') }}</button>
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
          <div class="krc-timer">
            <span class="krc-secs">{{ readySeconds }}</span>
            <span class="krc-unit">{{ t('сек', 'sec') }}</span>
          </div>
          <div class="krc-count">{{ t('Готовы', 'Ready') }} <strong>{{ readyCount }}/{{ readyTotal }}</strong></div>
          <div class="krc-bar"><span class="krc-bar-fill" :style="{ width: readyBarPct }"></span></div>
          <div class="krc-actions">
            <button
              type="button"
              class="krc-btn krc-btn-yes"
              :class="{ 'krc-btn-on': readyVote === 1 }"
              :aria-pressed="readyVote === 1"
              @click="voteReady(1)"
            >{{ t('Готов', 'Ready') }}</button>
            <button
              type="button"
              class="krc-btn krc-btn-no"
              :class="{ 'krc-btn-on': readyVote === 0 }"
              :aria-pressed="readyVote === 0"
              @click="voteReady(0)"
            >{{ t('Не готов', 'Not ready') }}</button>
          </div>
          <div class="krc-meta">{{ t('нужно', 'need') }} {{ readyRequired }} · {{ t('можно передумать', 'you can change your vote') }}</div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <!-- Settings popover: opened by the header gear or /ke. It is teleported so
       the small HUD app never clips it. Panel-only pointer events, like the
       ready/proposal dialogs, so it never blocks game input. -->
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
            <button
              type="button"
              class="kst-close"
              :title="t('Закрыть', 'Close')"
              :aria-label="t('Закрыть настройки', 'Close settings')"
              @click="closeSettings"
            >✕</button>
          </header>

          <div class="kst-row">
            <span class="kst-label">{{ t('Лидерборд', 'Leaderboard') }}</span>
            <button
              type="button"
              class="kst-toggle"
              :class="{ 'kst-toggle-on': hudPrefs.showLeaderboard }"
              :aria-pressed="hudPrefs.showLeaderboard"
              @click="setToggle('showLeaderboard')"
            >{{ hudPrefs.showLeaderboard ? t('ВКЛ', 'ON') : t('ВЫКЛ', 'OFF') }}</button>
          </div>

          <div class="kst-row">
            <span class="kst-label">{{ t('Буст', 'Boost') }}</span>
            <button
              type="button"
              class="kst-toggle"
              :class="{ 'kst-toggle-on': hudPrefs.showBoost }"
              :aria-pressed="hudPrefs.showBoost"
              @click="setToggle('showBoost')"
            >{{ hudPrefs.showBoost ? t('ВКЛ', 'ON') : t('ВЫКЛ', 'OFF') }}</button>
          </div>

          <div class="kst-row">
            <span class="kst-label">{{ t('Музыка', 'Music') }}</span>
            <button
              type="button"
              class="kst-toggle"
              :class="{ 'kst-toggle-on': hudPrefs.showMusic }"
              :aria-pressed="hudPrefs.showMusic"
              @click="setToggle('showMusic')"
            >{{ hudPrefs.showMusic ? t('ВКЛ', 'ON') : t('ВЫКЛ', 'OFF') }}</button>
          </div>

          <div class="kst-row">
            <span class="kst-label">{{ t('Интро и результаты', 'Intro & results') }}</span>
            <button
              type="button"
              class="kst-toggle"
              :class="{ 'kst-toggle-on': hudPrefs.showOverlays }"
              :aria-pressed="hudPrefs.showOverlays"
              @click="setToggle('showOverlays')"
            >{{ hudPrefs.showOverlays ? t('ВКЛ', 'ON') : t('ВЫКЛ', 'OFF') }}</button>
          </div>

          <div class="kst-row">
            <span class="kst-label">{{ t('Компактный режим', 'Compact mode') }}</span>
            <button
              type="button"
              class="kst-toggle"
              :class="{ 'kst-toggle-on': hudPrefs.compact }"
              :aria-pressed="hudPrefs.compact"
              @click="setToggle('compact')"
            >{{ hudPrefs.compact ? t('ВКЛ', 'ON') : t('ВЫКЛ', 'OFF') }}</button>
          </div>

          <div class="kst-row">
            <span class="kst-label">{{ t('Маркеры BeamNG', 'BeamNG markers') }}</span>
            <button
              type="button"
              class="kst-toggle"
              :class="{ 'kst-toggle-on': hudPrefs.nativeMarkers }"
              :aria-pressed="hudPrefs.nativeMarkers"
              @click="setToggle('nativeMarkers')"
            >{{ hudPrefs.nativeMarkers ? t('ВКЛ', 'ON') : t('ВЫКЛ', 'OFF') }}</button>
          </div>

          <div class="kst-group">
            <span class="kst-label">{{ t('Масштаб', 'Scale') }}</span>
            <div class="kst-seg">
              <button
                v-for="value in [80, 100, 120]"
                :key="value"
                type="button"
                class="kst-seg-btn"
                :class="{ 'kst-seg-on': hudPrefs.scale === value }"
                :aria-pressed="hudPrefs.scale === value"
                @click="setScale(value)"
              >{{ value }}%</button>
            </div>
          </div>

          <div class="kst-group">
            <span class="kst-label">{{ t('Прозрачность', 'Opacity') }}</span>
            <div class="kst-slider">
              <input
                class="kst-range"
                type="range"
                min="50"
                max="100"
                step="5"
                :value="opacityPercent"
                :aria-label="t('Прозрачность панелей HUD', 'HUD panel opacity')"
                :aria-valuetext="`${opacityPercent}%`"
                @input="onOpacityInput"
              />
              <span class="kst-slider-val">{{ opacityPercent }}%</span>
            </div>
          </div>

          <div class="kst-group">
            <span class="kst-label">{{ t('Панель способностей', 'Abilities panel') }}</span>
            <div
              class="kst-seg"
              role="group"
              :aria-label="t('Положение панели способностей', 'Abilities panel position')"
            >
              <button
                type="button"
                class="kst-seg-btn"
                :class="{ 'kst-seg-on': hudPrefs.abilitiesPos === 'left' }"
                :aria-pressed="hudPrefs.abilitiesPos === 'left'"
                @click="setAbilitiesPos('left')"
              >{{ t('Слева', 'Left') }}</button>
              <button
                type="button"
                class="kst-seg-btn"
                :class="{ 'kst-seg-on': hudPrefs.abilitiesPos === 'center' }"
                :aria-pressed="hudPrefs.abilitiesPos === 'center'"
                @click="setAbilitiesPos('center')"
              >{{ t('По центру', 'Center') }}</button>
              <button
                type="button"
                class="kst-seg-btn"
                :class="{ 'kst-seg-on': hudPrefs.abilitiesPos === 'right' }"
                :aria-pressed="hudPrefs.abilitiesPos === 'right'"
                @click="setAbilitiesPos('right')"
              >{{ t('Справа', 'Right') }}</button>
            </div>
          </div>

          <div class="kst-group">
            <span class="kst-label">{{ t('Язык', 'Language') }}</span>
            <div class="kst-seg">
              <button
                type="button"
                class="kst-seg-btn"
                :class="{ 'kst-seg-on': !hudPrefs.lang }"
                :aria-pressed="!hudPrefs.lang"
                @click="setLang('')"
              >{{ t('АВТО', 'AUTO') }}</button>
              <button
                type="button"
                class="kst-seg-btn"
                :class="{ 'kst-seg-on': hudPrefs.lang === 'en' }"
                :aria-pressed="hudPrefs.lang === 'en'"
                @click="setLang('en')"
              >EN</button>
              <button
                type="button"
                class="kst-seg-btn"
                :class="{ 'kst-seg-on': hudPrefs.lang === 'ru' }"
                :aria-pressed="hudPrefs.lang === 'ru'"
                @click="setLang('ru')"
              >RU</button>
            </div>
          </div>

          <div class="kst-foot">
            <button type="button" class="kst-reset" @click="resetHudPrefs">{{ t('Сбросить настройки', 'Reset settings') }}</button>
            <span class="kst-hint">/ke</span>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
import { ref, computed, reactive, watch, onMounted, onUnmounted } from 'vue'
import { useEvents } from '@/services/events'
import { useBridge } from '@/bridge'

const events = useEvents()
const { api: bridgeApi } = useBridge()

/* ===== HUD preferences: local only, stored in localStorage ===== */
const HUD_PREFS_KEY = 'kunetskaHud.prefs.v1'
// Panel transparency: the HUD background alpha is scaled by this factor, so
// the text and the buttons stay fully readable at any value.
const HUD_OPACITY_MIN = 0.5
const HUD_OPACITY_MAX = 1
const HUD_OPACITY_DEFAULT = 1
// The slider works in 5 % steps; the stored value is a 0.5..1 fraction.
const HUD_OPACITY_STEPS = 20
// Where the class-ability panel sits on the bottom edge of the screen.
const ABILITY_POSITIONS = ['left', 'center', 'right']
const ABILITY_POSITION_DEFAULT = 'center'
const HUD_PREFS_DEFAULTS = {
  showLeaderboard: true,
  showBoost: true,
  showMusic: true,
  showOverlays: true,
  compact: false,
  nativeMarkers: true,
  scale: 100,
  lang: '', // '' follows the server language; 'en' / 'ru' override it
  opacity: HUD_OPACITY_DEFAULT,
  abilitiesPos: ABILITY_POSITION_DEFAULT,
}
const hudPrefs = reactive({ ...HUD_PREFS_DEFAULTS })
// Language the server asked for (ke_language). English is the default when no
// payload arrived yet, per the project requirement.
const serverLang = ref('en')
const settingsOpen = ref(false)
const isCompact = computed(() => hudPrefs.compact === true)
const lang = computed(() => {
  if (hudPrefs.lang === 'ru' || hudPrefs.lang === 'en') return hudPrefs.lang
  return serverLang.value === 'ru' ? 'ru' : 'en'
})

function t(ru, en) {
  return lang.value === 'ru' ? ru : en
}

// Panel transparency is a plain fraction in [0.5, 1]. Anything else (a string,
// NaN, an out-of-range number) falls back to the default, and the value is
// snapped to the slider step so the thumb and the stored number agree.
function clampOpacity(value) {
  const n = Number(value)
  if (!Number.isFinite(n)) return HUD_OPACITY_DEFAULT
  const clamped = Math.max(HUD_OPACITY_MIN, Math.min(HUD_OPACITY_MAX, n))
  return Math.round(clamped * HUD_OPACITY_STEPS) / HUD_OPACITY_STEPS
}

function normalizeAbilityPos(value) {
  const text = String(value || '')
  return ABILITY_POSITIONS.indexOf(text) >= 0 ? text : ABILITY_POSITION_DEFAULT
}

// The opacity is a CSS variable: the HUD root carries it inline and the
// document root repeats it, so the teleported panels (boost, abilities,
// mystery, dialogs) inherit the same value as the main panel.
const hudStyleVars = computed(() => ({
  '--kl-hud-opacity': String(clampOpacity(hudPrefs.opacity)),
}))
const opacityPercent = computed(() => Math.round(clampOpacity(hudPrefs.opacity) * 100))
const abilitiesPosClass = computed(() => `kl-abilities-${normalizeAbilityPos(hudPrefs.abilitiesPos)}`)

function applyHudOpacity() {
  const value = clampOpacity(hudPrefs.opacity)
  try {
    if (typeof document !== 'undefined' && document.documentElement) {
      document.documentElement.style.setProperty('--kl-hud-opacity', String(value))
    }
  } catch (err) {
    // The document can be unavailable while the UI reloads.
  }
}

function loadHudPrefs() {
  try {
    const raw = window.localStorage.getItem(HUD_PREFS_KEY)
    if (!raw) return
    const data = JSON.parse(raw)
    if (!data || typeof data !== 'object') return
    for (const key of ['showLeaderboard', 'showBoost', 'showMusic', 'showOverlays', 'compact', 'nativeMarkers']) {
      if (typeof data[key] === 'boolean') hudPrefs[key] = data[key]
    }
    if (data.scale === 80 || data.scale === 100 || data.scale === 120) hudPrefs.scale = data.scale
    if (data.lang === 'en' || data.lang === 'ru') hudPrefs.lang = data.lang
    else hudPrefs.lang = ''
    // A corrupted or hand-edited value must not break the HUD: the opacity is
    // clamped into the supported range and the position falls back to center.
    if (data.opacity !== undefined && data.opacity !== null) hudPrefs.opacity = clampOpacity(data.opacity)
    if (data.abilitiesPos !== undefined && data.abilitiesPos !== null) {
      hudPrefs.abilitiesPos = normalizeAbilityPos(data.abilitiesPos)
    }
  } catch (err) {
    // localStorage may be unavailable; the defaults still work in-session.
  }
}

function saveHudPrefs() {
  try {
    window.localStorage.setItem(HUD_PREFS_KEY, JSON.stringify({
      showLeaderboard: hudPrefs.showLeaderboard,
      showBoost: hudPrefs.showBoost,
      showMusic: hudPrefs.showMusic,
      showOverlays: hudPrefs.showOverlays,
      compact: hudPrefs.compact,
      nativeMarkers: hudPrefs.nativeMarkers,
      scale: hudPrefs.scale,
      lang: hudPrefs.lang,
      opacity: clampOpacity(hudPrefs.opacity),
      abilitiesPos: normalizeAbilityPos(hudPrefs.abilitiesPos),
    }))
  } catch (err) {
    // Non-persistent session; nothing to do.
  }
}

function pushLanguageToLua(origin) {
  // modScript defines a no-op stub, so this is safe while Lua is still loading.
  const value = hudPrefs.lang === 'ru' || hudPrefs.lang === 'en' ? hudPrefs.lang : ''
  // "init" marks the preference restored from localStorage at mount; Lua keeps
  // a newer `/ke ru|en` typed before this app existed instead of overwriting it.
  const suffix = origin === 'init' ? ", 'init'" : ''
  engineLua(`ke_uiSetLanguage('${value}'${suffix})`)
}

function pushMarkersToLua() {
  // Native BeamNG checkpoint/finish visuals. modScript keeps a no-op stub, so
  // this is safe while the Lua extension is still loading.
  engineLua(`ke_uiSetMarkers(${hudPrefs.nativeMarkers ? 1 : 0})`)
}

function setToggle(key) {
  hudPrefs[key] = !hudPrefs[key]
  saveHudPrefs()
  if (key === 'nativeMarkers') pushMarkersToLua()
}

function setScale(value) {
  if (value !== 80 && value !== 100 && value !== 120) return
  hudPrefs.scale = value
  saveHudPrefs()
}

function setLang(value) {
  hudPrefs.lang = (value === 'en' || value === 'ru') ? value : ''
  saveHudPrefs()
  pushLanguageToLua()
}

// The slider hands over a percentage; the preference stores the fraction.
function onOpacityInput(event) {
  const raw = Number(event && event.target ? event.target.value : NaN)
  if (!Number.isFinite(raw)) return
  setOpacity(raw / 100)
}

function setOpacity(value) {
  const next = clampOpacity(value)
  if (next === hudPrefs.opacity) return
  hudPrefs.opacity = next
  saveHudPrefs()
  applyHudOpacity()
}

function setAbilitiesPos(value) {
  const next = normalizeAbilityPos(value)
  if (next === hudPrefs.abilitiesPos) return
  hudPrefs.abilitiesPos = next
  saveHudPrefs()
}

function resetHudPrefs() {
  Object.assign(hudPrefs, HUD_PREFS_DEFAULTS)
  saveHudPrefs()
  pushLanguageToLua()
  pushMarkersToLua()
  applyHudOpacity()
}

// Any change of the stored opacity (slider, reset, restored preference) has to
// reach the CSS variable of the teleported panels as well.
watch(() => hudPrefs.opacity, () => {
  applyHudOpacity()
})

function setSettingsOpen(value) {
  settingsOpen.value = value === true
  // Keep Lua's /ke toggle in sync when the panel is closed with the X or Esc;
  // otherwise the next /ke would need two presses.
  engineLua(`ke_uiSettingsState(${settingsOpen.value})`)
}

function toggleSettings() {
  setSettingsOpen(!settingsOpen.value)
}

function closeSettings() {
  setSettingsOpen(false)
}

function applyLanguage(payload) {
  if (payload === null || payload === undefined) return
  const data = typeof payload === 'string' ? { lang: payload } : payload
  if (typeof data !== 'object') return
  // `server_lang` is the raw ke_language value. Falling back to the effective
  // `lang` would leak a local override into the server default and break AUTO.
  const source = data.server_lang !== undefined && data.server_lang !== null
    ? data.server_lang
    : data.lang
  const next = String(source || 'en').toLowerCase()
  serverLang.value = next === 'ru' ? 'ru' : 'en'
}

// `/ke` and friends arrive from the Lua client as one action.
function applyUiCommand(payload) {
  if (!payload || typeof payload !== 'object') return
  const action = String(payload.action || '')
  if (action === 'open') setSettingsOpen(true)
  else if (action === 'close') setSettingsOpen(false)
  else if (action === 'toggle') setSettingsOpen(!settingsOpen.value)
  else if (action === 'compact') {
    hudPrefs.compact = !hudPrefs.compact
    saveHudPrefs()
  } else if (action === 'reset') {
    resetHudPrefs()
    setSettingsOpen(false)
  } else if (action === 'lang') {
    setLang(payload.lang)
  }
}

// The extension finished loading after this HUD mounted: the early
// ke_uiSetLanguage/ke_uiHudReady calls hit modScript's no-op stubs. Re-send the
// local choice and ask Lua for the server language. The queued /ke subcommands
// are drained by ke_uiHudReady exactly once; this event never replays them.
function applyUiSync() {
  pushLanguageToLua('init')
  engineLua('ke_uiHudReady()')
}

function localizeModeLabel(value) {
  const text = String(value || '')
  if (text === 'ДЕРБИ' || text === 'DERBY') return t('ДЕРБИ', 'DERBY')
  if (text === 'ЗАЕЗД' || text === 'RACE') return t('ЗАЕЗД', 'RACE')
  return text
}

function luaBool(value) {
  return value === true || value === 1 || value === '1' || value === 'true'
}

function engineLua(command, callback) {
  try {
    bridgeApi.engineLua(command, callback)
  } catch (err) {
    // The interface can be unavailable while the UI is reloading.
  }
}

function resetMusicRetries() {
  // A late extension load (or a fresh KunetskaMusic start) proves the music
  // API exists now, so give the state probe a fresh budget instead of
  // leaving the volume/mute controls empty for the rest of the session.
  musicRetry = 0
  if (musicRetryTimer) {
    clearTimeout(musicRetryTimer)
    musicRetryTimer = null
  }
}

function loadMusicState() {
  // modScript defines safe stubs for these globals, so a direct call is safe
  // even while the Lua extension is still loading. engineLua only accepts a
  // simple function-call statement, not an `or` expression.
  engineLua('ke_uiHasRaceMusic()', (result) => {
    musicAvailable.value = luaBool(result)
    if (!musicAvailable.value) {
      if (musicRetry < 10) {
        musicRetry += 1
        musicRetryTimer = setTimeout(() => {
          musicRetryTimer = null
          loadMusicState()
        }, 1000)
      } else {
        // The probe budget is spent and the folder is still empty: this is the
        // settled no-tracks state, not a loading state. A later KunetskaMusic
        // start or remount re-probes and can turn it back off.
        musicNoTracks.value = true
      }
      return
    }
    musicRetry = 0
    musicNoTracks.value = false
    engineLua('ke_uiGetMusicVolume()', (vol) => {
      const volume = Number(vol)
      if (Number.isFinite(volume)) {
        musicGain.volume = clamp01(volume, musicGain.volume)
        musicVolume.value = Math.max(0, Math.min(100, Math.round(musicGain.volume * 100)))
        applyMusicGain()
      }
    })
    engineLua('ke_uiIsMusicMuted()', (muted) => {
      musicGain.muted = luaBool(muted)
      musicMuted.value = musicGain.muted
      applyMusicGain()
    })
  })
}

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
const musicVolume = ref(65)
const musicMuted = ref(false)
const musicAvailable = ref(false)
// Settled "empty playlist" state: the probe budget is spent and Lua confirmed
// there is no local race playlist. The HUD then shows one compact muted line
// instead of dead controls. It stays false during the probe (extension may
// still be loading) so the line never flashes on a normal install.
const musicNoTracks = ref(false)
// Autoplay policy hint: shown only while the browser refuses to start the
// soundtrack before the first gesture. It never blocks game input.
const musicHintVisible = ref(false)

// Local mirror of what the race soundtrack should sound like. Lua is the
// source of truth (it persists the volume) and pushes it through KunetskaMusic,
// but the HUD updates the element immediately so the slider never feels laggy.
const musicGain = { volume: 0.65, muted: false, ducked: false }

const rouletteVisible = ref(false)
const rouletteStage = ref(0)
const rouletteDone = ref(false)
const rouletteModel = ref('')
const rouletteConfig = ref('')
const rouletteColor = ref('#3fa9f5')

const mysteryVisible = ref(false)
const mysteryLabel = ref('???')
const mysteryDurationMs = ref(5000)
const mysteryRunId = ref(0)

// Accumulated catch-up boost panel. Lua owns the numbers and pushes them via
// the KunetskaBoost event; the bar/pips are pure presentation.
const boostVisible = ref(false)
const boostCharges = ref(0)
const boostMax = ref(3)
const boostProgress = ref(0)
const boostLevel = ref(0)
const boostBarPct = computed(() => `${Math.round(Math.max(0, Math.min(1, boostProgress.value)) * 100)}%`)

// Class abilities: roster and cooldowns pushed by Lua through KunetskaAbilities.
// The server roster is the source of truth; the HUD only ticks the displayed
// seconds down between roster packets. Slots are also bound to Alt+1..Alt+5
// input actions in Lua, so the panel only needs clicks.
const ABILITY_INFO = {
  nitro: {
    name: ['Форсаж', 'Nitro'],
    desc: ['Рывок вперёд (+55 км/ч)', 'Forward burst (+55 km/h)'],
  },
  shield: {
    name: ['Щит', 'Shield'],
    desc: ['10 с: блокирует саботаж и первый таран', '10 s: blocks sabotage and the first ram'],
  },
  freeze_rival: {
    name: ['Стоп-соперник', 'Freeze Rival'],
    desc: ['Замораживает лучшего соперника на 2 с', 'Freezes the top rival for 2 s'],
  },
  misfire: {
    name: ['Троит двигатель', 'Engine Misfire'],
    desc: ['Двигатель соперника троит 10 с', 'Rival engine misfires for 10 s'],
  },
  fuel_leak: {
    name: ['Течь топлива', 'Fuel Leak'],
    desc: ['У соперника утекает топливо 15 с', 'Rival leaks fuel for 15 s'],
  },
  flat_tire: {
    name: ['Прокол колеса', 'Flat Tire'],
    desc: ['Пробивает сопернику колесо', 'Flattens a rival tire'],
  },
  trampoline: {
    name: ['Трамплин', 'Trampoline'],
    desc: ['Подбрасывает машину трамплином на 25°', 'Launches the car off a 25° ramp'],
  },
}
const abilityShow = ref(false)
const abilityList = ref([])
const abilitiesVisible = computed(() => abilityShow.value && phase.value === 'racing' && abilityList.value.length > 0)

// Player-proposed race. Lua pushes { show, proposer, seconds, yes, no,
// format } via KunetskaRaceProposal; the HUD only mirrors it and sends votes
// back. The same format allowlist is enforced by the server.
const PROPOSAL_FORMAT_OPTIONS = [
  { key: 'random', name: ['Случайный заезд', 'Random race'], desc: ['Случайные финиш и старт', 'Random finish and start'] },
  { key: 'sprint', name: ['Спринт', 'Sprint'], desc: ['Гонка от старта до финиша', 'Point-to-point race'] },
  { key: 'derby', name: ['Дерби', 'Derby'], desc: ['Таран соперников, очки за урон', 'Ram rivals, score for damage'] },
  { key: 'rally', name: ['Ралли', 'Rally'], desc: ['Гравий или асфальт, длинная трасса', 'Gravel or asphalt stage'] },
  { key: 'ring', name: ['Кольцо', 'Ring'], desc: ['Замкнутая петля, 2–5 кругов', 'Closed loop, 2–5 laps'] },
  { key: 'heat_final', name: ['Хит + финал', 'Heat + final'], desc: ['Отбор, пауза и финал для лучших', 'Qualifying heat, then final'] },
  { key: 'drag', name: ['Драг', 'Drag'], desc: ['Прямая 1/4 или 1/8 мили', '1/4 or 1/8 mile straight'] },
]
const PROPOSAL_FORMAT_MAP = {
  random: PROPOSAL_FORMAT_OPTIONS[0],
  sprint: PROPOSAL_FORMAT_OPTIONS[1],
  derby: PROPOSAL_FORMAT_OPTIONS[2],
  rally: PROPOSAL_FORMAT_OPTIONS[3],
  ring: PROPOSAL_FORMAT_OPTIONS[4],
  heat_final: PROPOSAL_FORMAT_OPTIONS[5],
  drag: PROPOSAL_FORMAT_OPTIONS[6],
}
const proposalOpen = ref(false)
const proposalProposer = ref('')
const proposalFormat = ref('random')
const proposalSeconds = ref(0)
const proposalYes = ref(0)
const proposalNo = ref(0)
const proposalVoted = ref(false)
const proposalPickerOpen = ref(false)
const proposalPickerSelection = ref('random')
const proposalFormatOptions = computed(() => PROPOSAL_FORMAT_OPTIONS.map(item => ({
  key: item.key,
  name: t(item.name[0], item.name[1]),
  desc: t(item.desc[0], item.desc[1]),
})))
const proposalFormatLabel = computed(() => {
  const item = PROPOSAL_FORMAT_MAP[proposalFormat.value] || PROPOSAL_FORMAT_MAP.random
  return t(item.name[0], item.name[1])
})

// Player-proposed map change. Lua pushes the map list via KunetskaMapOptions
// and the vote state { show, proposer, seconds, yes, no, online, targetPath,
// targetName } via KunetskaMapVote. The server owns the 100% agreement check.
const mapOptions = ref([])
const mapCurrentPath = ref('')
const mapCurrentName = ref('')
const mapPickerOpen = ref(false)
const mapPickerSelection = ref('')
const mapVoteOpen = ref(false)
const mapVoteProposer = ref('')
const mapVoteSeconds = ref(0)
const mapVoteYes = ref(0)
const mapVoteNo = ref(0)
const mapVoteOnline = ref(0)
const mapVoteTargetPath = ref('')
const mapVoteTargetName = ref('')
const mapVoteChoice = ref(null)

// 1x1 duel in the HUD. Lua pushes KunetskaDuelPlayers / KunetskaDuelInvite /
// KunetskaDuelStatus from the ke_duel_* server events; the server owns invite
// expiry, the route pick, teleport and the race itself.
const duelPlayers = ref([])
const duelPickerOpen = ref(false)
const duelPickerSelection = ref(null)
const duelWaitingOpen = ref(false)
const duelTargetPid = ref(0)
const duelTargetName = ref('')
const duelWaitSeconds = ref(0)
const duelInviteOpen = ref(false)
const duelInviteFromPid = ref(0)
const duelInviteFromName = ref('')
const duelInviteSeconds = ref(0)

// Current race format, pushed by Lua through KunetskaRaceFormat. Empty means
// no format arrived or the payload was unknown: the header chip stays hidden.
const raceFormat = ref('')

// Ring format HUD, pushed by Lua through KunetskaRing as
// { show, lap, total, lap_time, last_lap, best_lap, finished, running }.
// The HUD owns only the local lap clock; Lua/server own lap and best times.
const ringVisible = ref(false)
const ringLap = ref(1)
const ringTotal = ref(3)
const ringLastLap = ref(null)
const ringBestLap = ref(null)
const ringFinished = ref(false)
const ringRunning = ref(false)
const ringNow = ref(0)
const ringPanelVisible = computed(() => ringVisible.value
  && (phase.value === 'racing' || phase.value === 'finished'))
const ringTimeValue = computed(() => ringNow.value)
const ringAriaLabel = computed(() => t(
  `Круг ${ringLap.value}/${ringTotal.value}, время круга ${fmtLapTime(ringTimeValue.value)}, лучший круг ${ringBestLap.value !== null ? fmtLapTime(ringBestLap.value) : '—'}`,
  `Lap ${ringLap.value}/${ringTotal.value}, lap time ${fmtLapTime(ringTimeValue.value)}, best lap ${ringBestLap.value !== null ? fmtLapTime(ringBestLap.value) : '—'}`))

// Fairness reset limit, pushed by Lua through KunetskaFairnessReset as
// { resets, limit, action }. limit 0 hides the counter; warn/dq also raises a
// compact notice. The values survive a HUD reload via ke_fairnessResetHudReady.
const fairnessResets = ref(0)
const fairnessLimit = ref(0)
const fairnessNotice = ref(null)
// Fairness cut/drag violation counter, pushed by Lua through
// KunetskaFairnessViolation as { kind, count, limit, penalty_sec, mode }.
const fairnessViolation = ref(null)
const fairnessViolationText = computed(() => {
  const v = fairnessViolation.value
  if (!v || !v.kind) return ''
  const label = v.kind === 'cut' ? t('срез', 'cut') : t('ctrl-драг', 'ctrl drag')
  const counter = v.limit > 0 ? `${v.count}/${v.limit}` : `${v.count}`
  return `${label} ${counter}`
})
const fairnessViolationTitle = computed(() => {
  const v = fairnessViolation.value
  if (!v || !v.kind) return ''
  const label = v.kind === 'cut' ? t('Срез трассы', 'Track cut') : t('Ctrl-драг', 'Ctrl drag')
  const counter = v.limit > 0 ? `${v.count}/${v.limit}` : `${v.count}`
  return `${label}: ${counter}`
})

// Ready-check before the start, pushed by Lua through KunetskaReadyCheck as
// { show, race_id, seconds, ready, total, required }. The countdown is local;
// the vote is only a mirror of the latest click, the server owns the result.
const readyOpen = ref(false)
const readyRaceId = ref('')
const readySeconds = ref(0)
const readyDuration = ref(0)
const readyCount = ref(0)
const readyTotal = ref(0)
const readyRequired = ref(0)
const readyVote = ref(null)
const readyBarPct = computed(() => {
  const duration = readyDuration.value
  if (!duration || duration <= 0) return '0%'
  return `${Math.round(Math.max(0, Math.min(1, readySeconds.value / duration)) * 100)}%`
})

let tickTimer = null
let countdownTimer = null
let resultTimer = null
// Whether the local player's finish result is meant to stay available; set by
// KunetskaRaceResult and cleared by keepalive/stop/prepare events.
let resultActive = false
let musicRetry = 0
let musicRetryTimer = null
let proposalTimer = null
let mapVoteTimer = null
let mapVoteKey = ''
let duelWaitTimer = null
let duelInviteTimer = null
let duelPlayersTimer = null
let fairnessTimer = null
let readyTimer = null
let recoverTimer = null
let abilityTimer = null
let ringTimer = null
let ringStartedAt = 0
let hudKeydownHandler = null

// One HTMLAudioElement for the whole race soundtrack, created here and only
// started once a KunetskaMusic { action = "start" } arrives. Playback happens in
// the CEF layer, so the game's cabin audio filter never touches it.
let musicPlayer = null
let musicTracks = []
let musicIndex = -1
let musicSignature = ''
let musicBlobUrl = null
let musicXhr = null
// Bumped whenever a load is superseded (new track, skip, stop, unmount); a
// response that lands afterwards knows it is stale and does nothing.
let musicLoadSeq = 0
// Every track may fail once (bad path, decoder); stop re-requesting after a
// full failed cycle instead of hammering the VFS.
let musicFailStreak = 0
let musicNeedsGesture = false
let musicGestureArmed = false
// The src whose failure was already handled, so a play() rejection and the
// element's own error event cannot skip two tracks for one bad file.
let musicSkippedSrc = ''
let rouletteInterval = null
let rouletteHideTimer = null
let rouletteTimeouts = []
let rouletteGen = 0
let rouletteActiveKey = ''
let rouletteLastKey = ''
let rouletteLastAt = 0
let mysteryCycleTimer = null
let mysteryHideTimer = null
let mysteryTimeouts = []
let mysteryGen = 0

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
  figure8: ['ВОСЬМЁРКА', 'FIGURE 8'],
}
const formatLabel = computed(() => {
  const entry = FORMAT_LABELS[raceFormat.value]
  return entry ? t(entry[0], entry[1]) : ''
})
const phaseLabel = computed(() => {
  switch (phase.value) {
    case 'countdown': return t('СТАРТ', 'START')
    case 'racing': return t('В ГОНКЕ', 'RACING')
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

const rouletteColorLabel = computed(() => String(rouletteColor.value || '').toUpperCase())

function toNumber(value, fallback = 0) {
  const n = Number(value)
  return Number.isFinite(n) ? n : fallback
}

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

function applyStandings(data) {
  if (!data || typeof data !== 'object') return
  const previousPhase = phase.value
  mode.value = typeof data.mode === 'string' && data.mode !== '' ? data.mode : 'race'
  phase.value = typeof data.phase === 'string' && data.phase !== '' ? data.phase : 'idle'
  elapsed.value = Math.max(0, Math.trunc(toNumber(data.elapsed, 0)))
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
    rouletteLastKey = ''
    rouletteActiveKey = ''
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
    if (ringVisible.value || ringTimer) hideRing()
  }
  if (phase.value !== 'racing') clearRecoverCooldown()
  if (phase.value !== 'racing') {
    // Ability slots belong to a live race only.
    if (abilityShow.value || abilityList.value.length || abilityTimer) hideAbilities()
  } else if (previousPhase !== 'racing') {
    // A roster packet can race ahead of the standings phase flip; ask again now
    // that the HUD is really in the racing phase.
    engineLua('ke_ability_request()')
  }
  if (phase.value === 'finished') {
    // Let the player read the final table, then give the screen back. If the
    // local player finished earlier, the table was held during "racing"; make
    // sure it is up as the phase flips and keep the usual 8 s reading window.
    if (previousPhase !== 'finished' && resultActive) {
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

/* ===== Full-screen result overlay lifecycle ===== */
// Normal reading window, final-table window and a long safety net for a race
// that keeps running long after the local player crossed the line.
const RESULT_AUTOHIDE_MS = 12000
const RESULT_FINISH_MS = 8000
const RESULT_SAFETY_MS = 60000

function clearResultTimer() {
  if (!resultTimer) return
  clearTimeout(resultTimer)
  resultTimer = null
}

function armResultAutoHide(ms, holdWhileRacing = false) {
  clearResultTimer()
  resultTimer = setTimeout(() => {
    resultTimer = null
    if (holdWhileRacing && resultActive && resultVisible.value && phase.value === 'racing') {
      // The local player finished but the race goes on: keep the standings
      // up and re-arm the safety net instead of hiding under a live race.
      armResultAutoHide(RESULT_SAFETY_MS, true)
      return
    }
    resultVisible.value = false
  }, ms)
}

function dismissResult() {
  resultActive = false
  resultVisible.value = false
  clearResultTimer()
}

function applyResult(payload) {
  if (!payload || typeof payload !== 'object') return
  const show = payload.show !== false
  resultVisible.value = show
  resultActive = show
  clearResultTimer()
  if (!show) {
    // ke_prepare/ke_stop send show=false; the mystery reel must not outlive
    // the race either.
    if (mysteryVisible.value) hideMystery()
    if (duelPickerOpen.value || duelWaitingOpen.value || duelInviteOpen.value) closeDuelOverlays()
    return
  }
  if (phase.value === 'racing') {
    // Local finish while the race is still running: stay visible (60 s safety
    // net, re-armed while the phase is still "racing").
    armResultAutoHide(RESULT_SAFETY_MS, true)
  } else if (phase.value === 'finished') {
    armResultAutoHide(RESULT_FINISH_MS, false)
  } else {
    // Detached/stopped result keeps the previous 12 s behaviour and is the
    // final backstop if the next event is lost (duel stop, disconnect).
    armResultAutoHide(RESULT_AUTOHIDE_MS, false)
  }
}

/* ===== Pre-race roulette: model → config → colour ===== */
// Twelve vivid colours for the colour reel. The final colour is appended when
// it is not already part of this palette so the reel can settle on it.
const ROULETTE_COLORS = [
  '#3fa9f5', '#ff4d6d', '#ffb020', '#37d67a',
  '#9b5de5', '#00c2a8', '#ff7a00', '#e63946',
  '#4cc9f0', '#f72585', '#b5e61d', '#ffd166',
]

// The Lua client re-sends the same roulette payload ~0.8 s after the first
// send as a safety net. A matching key is ignored for this long.
const ROULETTE_REPLAY_MS = 10000

function normalizeRouletteColor(value) {
  const text = typeof value === 'string' ? value.trim() : ''
  const withHash = /^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(text)
  const withoutHash = /^([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i.test(text)
  if (withHash) return text.toLowerCase()
  if (withoutHash) return `#${text}`.toLowerCase()
  return '#3fa9f5'
}

function rouletteItems(list, finalValue) {
  const finalText = finalValue === null || finalValue === undefined ? '' : String(finalValue)
  const items = []
  if (Array.isArray(list)) {
    for (const entry of list) {
      if (entry === null || entry === undefined) continue
      const text = String(entry)
      if (text === '') continue
      items.push(text)
    }
  }
  if (!items.length) {
    items.push(finalText)
  } else if (finalText !== '' && !items.includes(finalText)) {
    items.push(finalText)
  }
  return items
}

function rouletteTimings(countdownValue) {
  // Default spin is ~4.7 s (2.0 / 1.5 / 1.2). A short countdown compresses it
  // so the reel always lands well before GO.
  const raw = Number(countdownValue)
  let total
  if (!Number.isFinite(raw) || raw <= 0) {
    total = 4.7
  } else if (raw <= 5) {
    total = 1.0
  } else {
    total = Math.max(1.2, Math.min(4.8, raw - 4))
  }

  const weights = [2.0, 1.5, 1.2]
  const sum = weights.reduce((acc, weight) => acc + weight, 0)
  const millis = total * 1000
  const durations = weights.map(weight => Math.max(160, Math.round(millis * (weight / sum))))
  const gap = total <= 1.05 ? 30 : 60
  return { durations, gap }
}

function clearRouletteTimers() {
  // Bumping the generation invalidates any callback that is still queued.
  rouletteGen += 1
  if (rouletteInterval) {
    clearInterval(rouletteInterval)
    rouletteInterval = null
  }
  if (rouletteHideTimer) {
    clearTimeout(rouletteHideTimer)
    rouletteHideTimer = null
  }
  for (const id of rouletteTimeouts) clearTimeout(id)
  rouletteTimeouts = []
}

function hideRoulette() {
  clearRouletteTimers()
  rouletteVisible.value = false
  rouletteDone.value = false
  notifyRouletteDone()
}

function notifyRouletteDone() {
  // The Lua client spawns the car only after the roulette finishes; this is
  // the acknowledgement. modScript defines a no-op stub if the extension is
  // not loaded, so a direct call is safe and parseable by engineLua.
  engineLua('ke_rouletteDone()')
}

function setRouletteValue(key, value) {
  if (key === 'model') rouletteModel.value = value
  else if (key === 'config') rouletteConfig.value = value
  else if (key === 'color') rouletteColor.value = value
}

function scheduleRoulette(gen, fn, delay) {
  const id = setTimeout(() => {
    const index = rouletteTimeouts.indexOf(id)
    if (index >= 0) rouletteTimeouts.splice(index, 1)
    if (gen !== rouletteGen) return
    fn()
  }, Math.max(0, delay))
  rouletteTimeouts.push(id)
  return id
}

function spinRouletteStage(gen, key, list, finalValue, duration, onSettle) {
  const items = rouletteItems(list, finalValue)
  const finalText = finalValue === null || finalValue === undefined ? '' : String(finalValue)
  const totalDuration = Math.max(160, Math.round(duration))
  let index = 1
  let settled = false

  setRouletteValue(key, items[0])

  // The interval is re-armed with a slower delay near the end, producing a
  // visible slot-machine deceleration before the exact final value lands.
  const armInterval = (delay) => {
    if (settled || gen !== rouletteGen) return
    if (rouletteInterval) clearInterval(rouletteInterval)
    rouletteInterval = setInterval(() => {
      if (settled || gen !== rouletteGen) return
      setRouletteValue(key, items[index % items.length])
      index += 1
    }, delay)
  }

  armInterval(65)

  if (totalDuration > 320) {
    scheduleRoulette(gen, () => armInterval(120), totalDuration * 0.72)
    scheduleRoulette(gen, () => armInterval(190), totalDuration * 0.9)
  } else {
    scheduleRoulette(gen, () => armInterval(140), totalDuration * 0.7)
  }

  scheduleRoulette(gen, () => {
    if (settled || gen !== rouletteGen) return
    settled = true
    if (rouletteInterval) {
      clearInterval(rouletteInterval)
      rouletteInterval = null
    }
    setRouletteValue(key, finalText)
    if (onSettle) onSettle()
  }, totalDuration)
}

function applyRoulette(payload) {
  if (!payload || typeof payload !== 'object') return
  if (payload.show === false) {
    hideRoulette()
    return
  }

  const modelFinal = payload.model === null || payload.model === undefined ? '' : String(payload.model)
  const configFinal = payload.config === null || payload.config === undefined ? '' : String(payload.config)
  const colorFinal = normalizeRouletteColor(payload.color)
  const countdownKey = payload.countdown === null || payload.countdown === undefined ? '' : String(payload.countdown)
  const key = `${modelFinal}|${configFinal}|${colorFinal}|${countdownKey}`

  // The Lua client re-sends the same payload once (~0.8 s later). Ignore it
  // while the reel is on screen or shortly after it already played. A new
  // prepare clears rouletteLastKey in applyStandings, so a genuinely new race
  // plays again even when its values happen to be identical.
  const now = Date.now()
  if (rouletteVisible.value && rouletteActiveKey === key) return
  if (rouletteLastKey === key && now - rouletteLastAt < ROULETTE_REPLAY_MS) return

  // A new roulette always cancels the previous one and every pending timer.
  clearRouletteTimers()
  const gen = rouletteGen
  rouletteActiveKey = key
  rouletteLastKey = key
  rouletteLastAt = now

  const models = Array.isArray(payload.models) ? payload.models : []
  const configs = Array.isArray(payload.configs) ? payload.configs : []
  const colors = ROULETTE_COLORS.slice()
  if (!colors.includes(colorFinal)) colors.push(colorFinal)

  rouletteModel.value = rouletteItems(models, modelFinal)[0] || '—'
  rouletteConfig.value = rouletteItems(configs, configFinal)[0] || '—'
  rouletteColor.value = colors[0]
  rouletteStage.value = 0
  rouletteDone.value = false
  rouletteVisible.value = true

  const { durations, gap } = rouletteTimings(payload.countdown)
  const [modelDuration, configDuration, colorDuration] = durations

  spinRouletteStage(gen, 'model', models, modelFinal, modelDuration, () => {
    if (gen !== rouletteGen) return
    rouletteStage.value = 1
    scheduleRoulette(gen, () => {
      if (gen !== rouletteGen) return
      spinRouletteStage(gen, 'config', configs, configFinal, configDuration, () => {
        if (gen !== rouletteGen) return
        rouletteStage.value = 2
        scheduleRoulette(gen, () => {
          if (gen !== rouletteGen) return
          spinRouletteStage(gen, 'color', colors, colorFinal, colorDuration, () => {
            if (gen !== rouletteGen) return
            rouletteStage.value = 3
            rouletteDone.value = true
            notifyRouletteDone()
            rouletteHideTimer = setTimeout(() => {
              rouletteHideTimer = null
              if (gen !== rouletteGen) return
              rouletteVisible.value = false
            }, 400)
          })
        }, gap)
      })
    }, gap)
  })
}

/* ===== Mystery ("???") sphere: corner reel only ===== */
// The reel shows generic labels; the actual effect is revealed afterwards by
// the existing toast, so nothing here may leak the real outcome.
// The reel must never announce the outcome: the actual effect is applied and
// toasted by Lua after the sound finishes.
const MYSTERY_LABELS = ['???']
const MYSTERY_DEFAULT_MS = 5000

function clearMysteryTimers() {
  // Bumping the generation invalidates any callback that is still queued.
  mysteryGen += 1
  if (mysteryCycleTimer) {
    clearInterval(mysteryCycleTimer)
    mysteryCycleTimer = null
  }
  if (mysteryHideTimer) {
    clearTimeout(mysteryHideTimer)
    mysteryHideTimer = null
  }
  for (const id of mysteryTimeouts) clearTimeout(id)
  mysteryTimeouts = []
}

function hideMystery() {
  clearMysteryTimers()
  mysteryVisible.value = false
}

function scheduleMystery(gen, fn, delay) {
  const id = setTimeout(() => {
    const index = mysteryTimeouts.indexOf(id)
    if (index >= 0) mysteryTimeouts.splice(index, 1)
    if (gen !== mysteryGen) return
    fn()
  }, Math.max(0, delay))
  mysteryTimeouts.push(id)
  return id
}

function applyMystery(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideMystery()
    return
  }

  // A fresh show cancels the previous reel, every pending timer and the old
  // progress bar, so repeated payloads never stack.
  clearMysteryTimers()
  const gen = mysteryGen
  const rawDuration = Number(payload.duration)
  const durationMs = Number.isFinite(rawDuration) && rawDuration > 0
    ? Math.max(800, Math.min(60000, Math.round(rawDuration * 1000)))
    : MYSTERY_DEFAULT_MS

  let index = 0
  mysteryLabel.value = MYSTERY_LABELS[0]
  mysteryDurationMs.value = durationMs
  mysteryRunId.value += 1
  mysteryVisible.value = true

  // The label reel starts fast and decelerates, like a slot machine.
  const armCycle = (delay) => {
    if (gen !== mysteryGen) return
    if (mysteryCycleTimer) clearInterval(mysteryCycleTimer)
    mysteryCycleTimer = setInterval(() => {
      if (gen !== mysteryGen) return
      index += 1
      mysteryLabel.value = MYSTERY_LABELS[index % MYSTERY_LABELS.length]
    }, delay)
  }
  armCycle(85)
  if (durationMs > 1600) {
    scheduleMystery(gen, () => armCycle(140), durationMs * 0.7)
  }
  if (durationMs > 3000) {
    scheduleMystery(gen, () => armCycle(220), durationMs * 0.88)
  }

  mysteryHideTimer = setTimeout(() => {
    mysteryHideTimer = null
    if (gen !== mysteryGen) return
    hideMystery()
  }, durationMs)
}

function setMusicHint(show) {
  const next = show === true
  if (musicHintVisible.value === next) return
  musicHintVisible.value = next
}

function onMusicHintClick() {
  // The click itself is the gesture that unlocks playback; the global
  // capture listener may already have handled it, so this is a safe retry.
  if (!musicNeedsGesture) {
    setMusicHint(false)
    return
  }
  onMusicGesture()
}

function onMusicVolume(event) {
  const value = Math.max(0, Math.min(100, Math.round(Number(event?.target?.value ?? musicVolume.value))))
  musicVolume.value = value
  if (value > 0 && musicMuted.value) {
    musicMuted.value = false
    engineLua('ke_uiSetMusicMuted(false)')
  }
  const fraction = value / 100
  // Playback lives here, so the element must follow the slider right away.
  // Lua still persists the value and replies with its own volume event.
  musicGain.volume = fraction
  musicGain.muted = musicMuted.value
  applyMusicGain()
  engineLua(`ke_uiSetMusicVolume(${fraction})`)
}

function toggleMusicMute() {
  musicMuted.value = !musicMuted.value
  const muted = musicMuted.value
  musicGain.muted = muted
  // Unmuting restores the level the slider shows; the mute echo itself never
  // rewrites the slider (see readMusicGain).
  syncMusicHud()
  applyMusicGain()
  engineLua(`ke_uiSetMusicMuted(${muted})`)
}

/* ===== Race soundtrack: HTML5 audio in the CEF layer ===== */
// Roadwave's approach: read the whole file over XHR, play it from a blob URL.
// A blob cannot be re-requested by the media element, so the game's local://
// handler never has to serve a range request mid-track (and the cabin audio
// filter, which only sees engine/cluster sounds, cannot muffle it).

function clamp01(value, fallback) {
  const n = Number(value)
  if (!Number.isFinite(n)) return fallback
  return Math.max(0, Math.min(1, n))
}

function applyMusicGain() {
  if (!musicPlayer) return
  const ducked = musicGain.ducked ? 0.25 : 1
  const level = musicGain.muted ? 0 : musicGain.volume * ducked
  try {
    musicPlayer.volume = Math.max(0, Math.min(1, level))
  } catch (err) {
    // A detached element can reject an out-of-range write in some engines.
  }
}

function readMusicGain(payload) {
  if (!payload || typeof payload !== 'object') return
  const muted = payload.muted === undefined
    ? musicGain.muted
    : (payload.muted === true || payload.muted === 1 || payload.muted === '1')
  if (payload.volume !== undefined && payload.volume !== null && payload.volume !== '') {
    const next = clamp01(payload.volume, musicGain.volume)
    // A mute echo may carry volume 0 while the level the user picked is still
    // meaningful. Keep the level so unmuting is not silent and the slider
    // does not snap to 0 behind the user's back.
    if (!(muted && next === 0 && musicGain.volume > 0)) {
      musicGain.volume = next
    }
  }
  if (payload.muted !== undefined) {
    musicGain.muted = muted
  }
  if (payload.ducked !== undefined) {
    musicGain.ducked = payload.ducked === true || payload.ducked === 1 || payload.ducked === '1'
  }
}

function syncMusicHud() {
  // Lua persists these values and pushes them back, so the HUD follows it.
  musicVolume.value = Math.round(clamp01(musicGain.volume, musicVolume.value / 100) * 100)
  musicMuted.value = musicGain.muted
}

function revokeMusicBlob() {
  if (!musicBlobUrl) return
  try {
    URL.revokeObjectURL(musicBlobUrl)
  } catch (err) {
    // Already gone or the URL API is unavailable; nothing to clean up.
  }
  musicBlobUrl = null
}

function musicPathCandidates(path) {
  const raw = String(path || '').trim()
  if (!raw) return []
  // The VFS path normally arrives as "/art/sound/..."; the game's own UI asks
  // for that exact string. Try it as given first, then the leading-slash and
  // local:// forms so a different mount layout still works.
  const list = [raw]
  if (raw.charAt(0) !== '/') list.push(`/${raw}`)
  if (!raw.startsWith('local://')) {
    list.push(raw.startsWith('/') ? `local://local${raw}` : `local://local/${raw}`)
  }
  return list
}

function musicBlobType(path) {
  const lower = String(path || '').toLowerCase()
  if (lower.endsWith('.mp3')) return 'audio/mpeg'
  if (lower.endsWith('.wav')) return 'audio/wav'
  if (lower.endsWith('.flac')) return 'audio/flac'
  if (lower.endsWith('.m4a') || lower.endsWith('.aac')) return 'audio/mp4'
  // The optional local race playlist is normally ogg vorbis; mp3 also works.
  return 'audio/ogg'
}

function startMusicPlayback() {
  if (!musicPlayer) return
  const src = musicPlayer.getAttribute('src')
  if (!src) return
  // Remember which load asked for playback. A load that was superseded must
  // not skip anything: the element's own error event already advanced the
  // playlist for the failed file, and a second skip would jump two tracks.
  const seq = musicLoadSeq
  let result
  try {
    result = musicPlayer.play()
  } catch (err) {
    result = null
  }
  const onPlayed = () => {
    if (seq !== musicLoadSeq) return
    musicNeedsGesture = false
    setMusicHint(false)
  }
  const onFailed = (err) => {
    const name = err && err.name ? String(err.name) : ''
    // A load that was superseded by the next track aborts the old play().
    if (name === 'AbortError') return
    if (seq !== musicLoadSeq) return
    if (!musicPlayer || musicPlayer.getAttribute('src') !== src) return
    if (name === 'NotAllowedError' || name === 'SecurityError') {
      // Autoplay policy: the game UI has not seen a gesture yet. The track is
      // not lost; the next click or key starts it. Reported once, not looped.
      musicNeedsGesture = true
      setMusicHint(true)
      armMusicGesture()
      return
    }
    // Any other refusal means this file cannot play as attached; move on.
    musicNeedsGesture = false
    skipMusicTrack(seq)
  }
  if (!result) return
  if (typeof result.then === 'function') {
    result.then(onPlayed, onFailed)
  } else if (typeof result.catch === 'function') {
    result.catch(onFailed)
  }
}

function onMusicGesture() {
  disarmMusicGesture()
  if (!musicNeedsGesture) return
  musicNeedsGesture = false
  startMusicPlayback()
}

function onMusicPlaying() {
  // The element confirms audible playback: the gesture hint is obsolete.
  musicNeedsGesture = false
  setMusicHint(false)
}

function armMusicGesture() {
  if (musicGestureArmed) return
  musicGestureArmed = true
  // mousedown alone does not always grant activation; pointerdown and keydown
  // do, and click is a harmless extra net for engines that only count that.
  document.addEventListener('pointerdown', onMusicGesture, true)
  document.addEventListener('keydown', onMusicGesture, true)
  document.addEventListener('click', onMusicGesture, true)
}

function disarmMusicGesture() {
  if (!musicGestureArmed) return
  musicGestureArmed = false
  document.removeEventListener('pointerdown', onMusicGesture, true)
  document.removeEventListener('keydown', onMusicGesture, true)
  document.removeEventListener('click', onMusicGesture, true)
}

function attachMusicBuffer(buffer, path) {
  if (!musicPlayer) return
  musicFailStreak = 0
  musicNeedsGesture = false
  musicSkippedSrc = ''
  const previous = musicBlobUrl
  let nextUrl = null
  try {
    nextUrl = URL.createObjectURL(new Blob([buffer], { type: musicBlobType(path) }))
  } catch (err) {
    nextUrl = null
  }
  musicBlobUrl = nextUrl
  try {
    // A blob is preferred; streaming the path is the fallback when the browser
    // refuses to wrap the bytes (rare) so one bad read cannot mute the race.
    musicPlayer.src = nextUrl || path
  } catch (err) {
    revokeMusicBlob()
    if (previous) {
      try {
        URL.revokeObjectURL(previous)
      } catch (revokeErr) {
        // Nothing left to revoke.
      }
    }
    skipMusicTrack()
    return
  }
  // Attach first, revoke second: revoking the URL the element already holds
  // can fault the load that is running.
  if (previous) {
    try {
      URL.revokeObjectURL(previous)
    } catch (err) {
      // Nothing left to revoke.
    }
  }
  applyMusicGain()
  startMusicPlayback()
}

function skipMusicTrack(seq) {
  if (seq !== undefined && seq !== musicLoadSeq) return
  if (!musicTracks.length) return
  musicSkippedSrc = musicPlayer ? (musicPlayer.getAttribute('src') || '') : ''
  musicFailStreak += 1
  if (musicFailStreak >= musicTracks.length) {
    musicFailStreak = 0
    // Every track failed once. Stay quiet instead of re-requesting forever;
    // a new start event retries the playlist.
    try {
      if (musicPlayer) musicPlayer.pause()
    } catch (err) {
      // Element already detached.
    }
    return
  }
  playMusicTrack(musicIndex + 1)
}

function loadMusicTrack(seq, index, attempt) {
  if (seq !== musicLoadSeq || !musicTracks.length) return
  const paths = musicPathCandidates(musicTracks[index])
  if (!paths.length || attempt >= paths.length) {
    skipMusicTrack(seq)
    return
  }
  const path = paths[attempt]
  let xhr = null
  const fail = () => {
    if (seq !== musicLoadSeq) return
    if (xhr && musicXhr === xhr) musicXhr = null
    try { console.warn('[KunetskaMusic] track load failed:', path) } catch (err) {}
    if (attempt + 1 < paths.length) {
      loadMusicTrack(seq, index, attempt + 1)
    } else {
      skipMusicTrack(seq)
    }
  }

  try {
    xhr = new XMLHttpRequest()
    xhr.open('GET', path, true)
  } catch (err) {
    fail()
    return
  }

  xhr.responseType = 'arraybuffer'
  xhr.timeout = 15000
  xhr.onload = () => {
    if (seq !== musicLoadSeq) return
    if (musicXhr === xhr) musicXhr = null
    const buffer = xhr.response
    // A custom scheme need not report 200; the bytes are the real test.
    if (!buffer || !buffer.byteLength) {
      fail()
      return
    }
    attachMusicBuffer(buffer, path)
  }
  xhr.onerror = fail
  xhr.ontimeout = fail
  xhr.onabort = () => {
    // stop()/the next track already bumped the sequence; just drop the handle.
    if (musicXhr === xhr) musicXhr = null
  }

  musicXhr = xhr
  try {
    xhr.send()
  } catch (err) {
    fail()
  }
}

function playMusicTrack(index) {
  if (!musicPlayer || !musicTracks.length) return
  const total = musicTracks.length
  musicIndex = ((Math.trunc(index) % total) + total) % total
  if (musicXhr) {
    try {
      musicXhr.abort()
    } catch (err) {
      // Request already settled.
    }
    musicXhr = null
  }
  const seq = ++musicLoadSeq
  loadMusicTrack(seq, musicIndex, 0)
}

function stopRaceMusic() {
  // Invalidate every in-flight load before tearing the element down.
  musicLoadSeq += 1
  if (musicXhr) {
    try {
      musicXhr.abort()
    } catch (err) {
      // Request already settled.
    }
    musicXhr = null
  }
  musicTracks = []
  musicIndex = -1
  musicSignature = ''
  musicFailStreak = 0
  musicNeedsGesture = false
  musicSkippedSrc = ''
  setMusicHint(false)
  disarmMusicGesture()
  if (musicPlayer) {
    try {
      musicPlayer.pause()
    } catch (err) {
      // Element already detached.
    }
    try {
      musicPlayer.removeAttribute('src')
    } catch (err) {
      // Nothing attached.
    }
    try {
      // Dropping the source releases the media; rewinding is pointless
      // because every track attaches a fresh src.
      musicPlayer.load()
    } catch (err) {
      // Loading an empty element is allowed to fail quietly.
    }
  }
  revokeMusicBlob()
}

function startRaceMusic(payload) {
  const tracks = Array.isArray(payload?.tracks)
    ? payload.tracks.map(track => String(track ?? '').trim()).filter(Boolean)
    : []
  if (!tracks.length) {
    stopRaceMusic()
    return
  }

  readMusicGain(payload)
  if (musicAvailable.value === false) musicAvailable.value = true
  musicNoTracks.value = false
  syncMusicHud()
  applyMusicGain()

  const signature = tracks.join('|')
  // A repeated start for the list already playing (Lua safety re-sends) must
  // not restart the song that is halfway through.
  if (signature === musicSignature
      && musicPlayer
      && musicPlayer.getAttribute('src')
      && (!musicPlayer.paused || musicNeedsGesture)) {
    return
  }

  musicSignature = signature
  musicTracks = tracks
  musicIndex = 0
  musicFailStreak = 0
  playMusicTrack(0)
}

function onMusicEnded() {
  if (!musicTracks.length) return
  // Wrap at the end of the list, so a single track loops on itself.
  playMusicTrack(musicIndex + 1)
}

function onMusicError() {
  if (!musicPlayer) return
  // stop() deliberately clears the source; the element complaining about an
  // empty src is not a broken track and must not advance the playlist.
  const src = musicPlayer.getAttribute('src')
  if (!src) return
  // One bad file is one skip, whether play() or the media pipeline noticed it.
  if (src === musicSkippedSrc) return
  skipMusicTrack()
}

function applyMusicEvent(payload) {
  if (!payload || typeof payload !== 'object') return
  const action = String(payload.action || '')
  // Any KunetskaMusic event proves the extension is loaded now, even if the
  // initial state probe already exhausted its retries.
  resetMusicRetries()
  switch (action) {
    case 'start': {
      const stateMissing = !musicAvailable.value
      startRaceMusic(payload)
      // Controls may still be empty after a probe that gave up before the
      // extension loaded; fetch the persisted volume/mute once it is here.
      if (stateMissing) loadMusicState()
      break
    }
    case 'stop':
      stopRaceMusic()
      break
    case 'empty':
      // Lua rescanned and the optional playlist is gone: drop the player and
      // swap the controls for the compact no-tracks state instead of leaving
      // a dead slider on screen. A later start brings everything back.
      stopRaceMusic()
      musicAvailable.value = false
      musicNoTracks.value = true
      break
    case 'volume':
      readMusicGain(payload)
      syncMusicHud()
      applyMusicGain()
      break
    case 'duck':
      readMusicGain(payload)
      applyMusicGain()
      break
    default:
      // Unknown actions are ignored so a newer Lua client cannot break the UI.
      break
  }
}

/* ===== Accumulated catch-up boost ===== */
// Payload from Lua: { charges, max, progress, level, active }.
function applyBoost(payload) {
  if (!payload || typeof payload !== 'object') return
  const active = luaBool(payload.active)
  const max = Math.max(1, Math.round(toNumber(payload.max, 3)))
  const charges = Math.max(0, Math.min(max, Math.round(toNumber(payload.charges, 0))))
  boostMax.value = max
  boostCharges.value = charges
  boostProgress.value = Math.max(0, Math.min(1, toNumber(payload.progress, 0)))
  boostLevel.value = Math.max(0, Math.round(toNumber(payload.level, 0)))
  boostVisible.value = active
  if (!active) {
    // A stop/reset sends active=false: clear the counters so the next race
    // starts clean even if the panel was mid-animation.
    boostCharges.value = 0
    boostProgress.value = 0
    boostLevel.value = 0
  }
}

function resetBoostPanel() {
  boostVisible.value = false
  boostCharges.value = 0
  boostProgress.value = 0
  boostLevel.value = 0
}

function useBoost() {
  // modScript defines a no-op stub, so this is safe before the extension
  // finishes loading. engineLua accepts only a plain function-call statement.
  engineLua('ke_use_boost()')
}

/* ===== Stuck recovery (server-mediated) ===== */
function clearRecoverTimer() {
  if (!recoverTimer) return
  clearInterval(recoverTimer)
  recoverTimer = null
}

function clearRecoverCooldown() {
  recoverCooldown.value = 0
  clearRecoverTimer()
}

function startRecoverCooldown() {
  clearRecoverTimer()
  recoverCooldown.value = 5
  recoverTimer = setInterval(() => {
    if (recoverCooldown.value <= 1) {
      recoverCooldown.value = 0
      clearRecoverTimer()
    } else {
      recoverCooldown.value -= 1
    }
  }, 1000)
}

function useRecover() {
  if (recoverCooldown.value > 0) return
  // modScript defines a no-op stub, safe before the extension finishes loading.
  engineLua('ke_recover_car()')
  startRecoverCooldown()
}

/* ===== Class abilities ===== */
function abilityInfo(id) {
  return Object.prototype.hasOwnProperty.call(ABILITY_INFO, id) ? ABILITY_INFO[id] : null
}

function abilityName(id) {
  const info = abilityInfo(id)
  return info ? t(info.name[0], info.name[1]) : String(id || '')
}

function abilityDesc(id) {
  const info = abilityInfo(id)
  return info ? t(info.desc[0], info.desc[1]) : ''
}

function abilityTone(id) {
  return (id === 'nitro' || id === 'shield' || id === 'trampoline') ? 'buff' : 'attack'
}

function abilityTitle(item) {
  if (!item) return ''
  const parts = []
  const name = abilityName(item.id)
  if (name) parts.push(name)
  const desc = abilityDesc(item.id)
  if (desc) parts.push(desc)
  const cooldown = Math.max(0, Math.round(toNumber(item.cooldown, 0)))
  // A zero cooldown means "no recharge": omit it instead of announcing 0 s.
  if (cooldown > 0) parts.push(`${t('Кулдаун', 'Cooldown')} ${cooldown} ${t('с', 's')}`)
  parts.push(`Alt+${item.slot}`)
  if (item.remaining > 0) {
    parts.push(t(`перезарядка ${item.remaining} с`, `cooldown ${item.remaining} s`))
  }
  return parts.join(' · ')
}

function clearAbilityTimer() {
  if (!abilityTimer) return
  clearInterval(abilityTimer)
  abilityTimer = null
}

function hideAbilities() {
  clearAbilityTimer()
  abilityShow.value = false
  abilityList.value = []
}

function startAbilityTimer() {
  if (abilityTimer) return
  abilityTimer = setInterval(() => {
    let any = false
    for (const item of abilityList.value) {
      if (item.remaining > 0) {
        item.remaining = Math.max(0, item.remaining - 1)
        if (item.remaining > 0) any = true
      }
    }
    if (!any) clearAbilityTimer()
  }, 1000)
}

function applyAbilities(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideAbilities()
    return
  }
  const raw = Array.isArray(payload.abilities) ? payload.abilities : []
  const list = []
  for (const entry of raw) {
    if (!entry || typeof entry !== 'object') continue
    const id = String(entry.id || '')
    if (!abilityInfo(id)) continue
    const slot = Math.max(1, Math.min(5, Math.round(toNumber(entry.slot, list.length + 1))))
    const cooldown = Math.max(0, Math.min(3600, Math.round(toNumber(entry.cooldown, 0))))
    // No cooldown means the slot is always ready: drop any stale remaining
    // value instead of clamping it to an hour-long virtual recharge.
    const remaining = cooldown > 0
      ? Math.max(0, Math.min(cooldown, Math.round(toNumber(entry.remaining, 0))))
      : 0
    list.push({ id, slot, cooldown, remaining })
    if (list.length >= 5) break
  }
  if (!list.length) {
    hideAbilities()
    return
  }
  abilityShow.value = true
  abilityList.value = list
  if (list.some(item => item.remaining > 0)) startAbilityTimer()
  else clearAbilityTimer()
}

function useAbility(item) {
  if (!item || item.remaining > 0) return
  if (phase.value !== 'racing') return
  const slot = Math.round(toNumber(item.slot, 0))
  if (slot < 1 || slot > 5) return
  // modScript keeps a no-op stub, so an early click is never fatal.
  engineLua(`ke_use_ability(${slot})`)
}

/* ===== Race format label ===== */
// Payload from Lua: { format, label }. format is one of sprint|heat_final|drag|
// rally|derby|figure8; an unknown value clears the chip instead of showing it.
function applyRaceFormat(payload) {
  const raw = payload && typeof payload === 'object' ? payload.format : payload
  const key = String(raw || '').toLowerCase().replace(/[^a-z0-9]/g, '')
  raceFormat.value = Object.prototype.hasOwnProperty.call(FORMAT_LABELS, key) ? key : ''
}

/* ===== Ring format HUD ===== */
function ringNowSec() {
  if (typeof performance !== 'undefined' && typeof performance.now === 'function') {
    return performance.now() / 1000
  }
  return Date.now() / 1000
}

// Lap clock format: m:ss.s (one decimal, like a stopwatch).
function fmtLapTime(sec) {
  if (sec === null || sec === undefined || sec === '') return '—'
  const value = Number(sec)
  if (!Number.isFinite(value)) return '—'
  const clamped = Math.max(0, value)
  const m = Math.floor(clamped / 60)
  const s = Math.floor(clamped % 60)
  const tenth = Math.floor((clamped * 10) % 10)
  return `${m}:${String(s).padStart(2, '0')}.${tenth}`
}

function clearRingTimer() {
  if (!ringTimer) return
  clearInterval(ringTimer)
  ringTimer = null
}

function hideRing() {
  clearRingTimer()
  ringVisible.value = false
  ringLap.value = 1
  ringTotal.value = 3
  ringLastLap.value = null
  ringBestLap.value = null
  ringFinished.value = false
  ringRunning.value = false
  ringNow.value = 0
  ringStartedAt = 0
}

function startRingTimer() {
  if (ringTimer) return
  ringTimer = setInterval(() => {
    if (!ringVisible.value || !ringRunning.value || ringFinished.value) return
    ringNow.value = Math.max(0, ringNowSec() - ringStartedAt)
  }, 100)
}

function ringLapValue(value) {
  if (value === null || value === undefined || value === '') return null
  const n = Number(value)
  if (!Number.isFinite(n) || n <= 0) return null
  return n
}

function applyRing(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideRing()
    return
  }
  const total = Math.max(2, Math.min(5, Math.round(toNumber(payload.total, 3))))
  const lap = Math.max(1, Math.min(total, Math.round(toNumber(payload.lap, 1))))
  const finished = payload.finished === true
  const running = payload.running === undefined ? !finished : payload.running === true
  ringVisible.value = true
  ringTotal.value = total
  ringLap.value = lap
  ringFinished.value = finished
  ringLastLap.value = ringLapValue(payload.last_lap)
  ringBestLap.value = ringLapValue(payload.best_lap)
  ringRunning.value = running && !finished
  if (finished) {
    // Final lap: freeze the clock on the lap time Lua submitted.
    const finalTime = Math.max(0, toNumber(payload.lap_time, ringLastLap.value ?? 0))
    ringNow.value = finalTime
    ringStartedAt = 0
    clearRingTimer()
    return
  }
  if (ringRunning.value) {
    // New lap or GO: restart the local stopwatch; last_lap/best_lap stay.
    ringStartedAt = ringNowSec()
    ringNow.value = Math.max(0, toNumber(payload.lap_time, 0))
    startRingTimer()
  } else {
    // Prepare/countdown: panel hidden by ringPanelVisible, clock at zero.
    clearRingTimer()
    ringStartedAt = 0
    ringNow.value = 0
  }
}

/* ===== Fairness reset limit ===== */
// Payload from Lua: { resets, limit, action }. action is "warn" (near the
// limit) or "dq" (limit exceeded). limit 0 disables the rule and hides both
// the counter and the notice.
function clearFairnessTimer() {
  if (!fairnessTimer) return
  clearTimeout(fairnessTimer)
  fairnessTimer = null
}

function hideFairnessNotice() {
  clearFairnessTimer()
  fairnessNotice.value = null
}

function showFairnessNotice(text, kind) {
  clearFairnessTimer()
  fairnessNotice.value = { text, kind }
  // A warning is a glance; a DQ must stay readable but never become a banner
  // that blocks the race view.
  fairnessTimer = setTimeout(() => {
    fairnessTimer = null
    fairnessNotice.value = null
  }, kind === 'dq' ? 8000 : 4000)
}

function resetFairnessHud() {
  clearFairnessTimer()
  fairnessResets.value = 0
  fairnessLimit.value = 0
  fairnessNotice.value = null
}

function resetFairnessViolation() {
  fairnessViolation.value = null
}

function applyFairnessViolation(payload) {
  if (!payload || typeof payload !== 'object' || !payload.kind) {
    resetFairnessViolation()
    hideFairnessNotice()
    return
  }
  const kind = String(payload.kind || '').toLowerCase()
  if (kind !== 'cut' && kind !== 'drag') {
    resetFairnessViolation()
    return
  }
  const count = Math.max(0, Math.round(toNumber(payload.count, 0)))
  const limit = Math.max(0, Math.min(10, Math.round(toNumber(payload.limit, 0))))
  const penalty = Math.max(0, Math.round(toNumber(payload.penalty_sec, 0)))
  const mode = String(payload.mode || 'penalty').toLowerCase() === 'disq' ? 'disq' : 'penalty'
  fairnessViolation.value = { kind, count, limit, penalty, mode }
  const label = kind === 'cut' ? t('Срез трассы', 'Track cut') : t('Ctrl-драг', 'Ctrl drag')
  const counter = limit > 0 ? `${count}/${limit}` : `${count}`
  if (mode === 'disq') {
    showFairnessNotice(t(`ДИСКВАЛИФИКАЦИЯ: ${label} (${counter})`,
      `DISQUALIFIED: ${label} (${counter})`), 'dq')
  } else {
    const pen = penalty > 0 ? t(` (+${penalty} с)`, ` (+${penalty} s)`) : ''
    showFairnessNotice(`${label}: ${counter}${pen}`, 'warn')
  }
}

function applyFairnessReset(payload) {
  if (!payload || typeof payload !== 'object') return
  const limit = Math.max(0, Math.min(5, Math.round(toNumber(payload.limit, 0))))
  if (limit <= 0) {
    resetFairnessHud()
    return
  }
  const resets = Math.max(0, Math.round(toNumber(payload.resets, 0)))
  const action = String(payload.action || '').toLowerCase()
  fairnessResets.value = resets
  fairnessLimit.value = limit
  if (action === 'dq') {
    showFairnessNotice(t(`ДИСКВАЛИФИКАЦИЯ: превышен лимит ресетов (${resets}/${limit})`,
      `DISQUALIFIED: reset limit exceeded (${resets}/${limit})`), 'dq')
  } else if (action === 'warn') {
    showFairnessNotice(t(`Лимит ресетов: ${resets}/${limit}`, `Reset limit: ${resets}/${limit}`), 'warn')
  } else if (fairnessNotice.value && fairnessNotice.value.kind === 'warn') {
    // A plain counter update must not leave an old warning hanging.
    hideFairnessNotice()
  }
}

/* ===== Ready-check before the start ===== */
// Payload from Lua: { show, race_id, seconds, ready, total, required }.
// A new race_id resets the local vote; counter updates keep it. The local
// countdown only informs the player — the server excludes late voters and
// starts or cancels the race on its own deadline.
function clearReadyTimer() {
  if (!readyTimer) return
  clearInterval(readyTimer)
  readyTimer = null
}

function hideReadyCheck() {
  clearReadyTimer()
  readyOpen.value = false
  readySeconds.value = 0
}

function voteReady(vote) {
  const id = String(readyRaceId.value || '').trim()
  // A stale click after the window closed must not reach the server. Race ids
  // look like "1797186278-1", so only "-1"/empty/non-token values are dropped.
  if (!/^[A-Za-z0-9_.-]+$/.test(id) || id === '-1') {
    hideReadyCheck()
    return
  }
  const value = vote === 1 ? 1 : 0
  readyVote.value = value
  // modScript defines a no-op stub, so this is safe while Lua is still loading.
  engineLua(`ke_ready_vote('${id}|${value}')`)
}

function applyReadyCheck(payload) {
  if (!payload || typeof payload !== 'object' || payload.show === false) {
    hideReadyCheck()
    return
  }
  const raceId = String(payload.race_id ?? '').trim()
  const total = Math.max(0, Math.round(toNumber(payload.total, 0)))
  const required = Math.max(0, Math.round(toNumber(payload.required, 0)))
  const seconds = Math.max(0, Math.round(toNumber(payload.seconds, 0)))
  // Cancelled payloads, disabled checks and an expired timer all close it.
  // race_id is "<epoch>-<counter>", not a bare number.
  if (!/^[A-Za-z0-9_.-]+$/.test(raceId) || raceId === '-1'
      || total <= 0 || required <= 0 || seconds <= 0) {
    hideReadyCheck()
    return
  }
  if (raceId !== readyRaceId.value) {
    // A genuinely new race: drop the previous vote and bar length.
    readyRaceId.value = raceId
    readyVote.value = null
    readyDuration.value = seconds
  } else if (seconds > readyDuration.value) {
    readyDuration.value = seconds
  }
  readySeconds.value = seconds
  readyCount.value = Math.max(0, Math.min(total, Math.round(toNumber(payload.ready, 0))))
  readyTotal.value = total
  readyRequired.value = required

  // Re-arm on every counter packet so the on-screen timer follows the server
  // deadline instead of drifting with the local clock.
  clearReadyTimer()
  readyTimer = setInterval(() => {
    if (readySeconds.value <= 1) {
      // Server owns the outcome (start with ready players or cancel); the HUD
      // just stops showing the prompt once the window is over.
      hideReadyCheck()
      return
    }
    readySeconds.value -= 1
  }, 1000)
  readyOpen.value = true
}

/* ===== Player-proposed race ===== */
// Payload from Lua: { show, proposer, seconds, yes, no, format }. show=false
// closes the vote.
function normalizeProposalFormat(value) {
  const key = String(value || '').toLowerCase().replace(/[^a-z0-9_]/g, '')
  if (key === 'heat' || key === 'heatfinal') return 'heat_final'
  return Object.prototype.hasOwnProperty.call(PROPOSAL_FORMAT_MAP, key) ? key : 'random'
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
  proposalPickerOpen.value = true
}

function closeProposalPicker() {
  proposalPickerOpen.value = false
}

function selectProposalFormat(key) {
  if (PROPOSAL_FORMAT_MAP[key]) proposalPickerSelection.value = key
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
  if (!proposalOpen.value) proposalVoted.value = false
  proposalProposer.value = String(payload.proposer || '')
  proposalFormat.value = normalizeProposalFormat(payload.format)
  proposalSeconds.value = Math.max(0, Math.round(toNumber(payload.seconds, 0)))
  proposalYes.value = Math.max(0, Math.round(toNumber(payload.yes, 0)))
  proposalNo.value = Math.max(0, Math.round(toNumber(payload.no, 0)))
  proposalOpen.value = true
  startProposalTimer()
}

function proposeRace(format) {
  const raw = typeof format === 'string' ? format : proposalPickerSelection.value
  const key = normalizeProposalFormat(raw)
  proposalPickerOpen.value = false
  // modScript defines a no-op stub, so early clicks cannot fatal.
  engineLua(`ke_propose_race('${key}')`)
}

function voteRace(vote) {
  proposalVoted.value = true
  engineLua(vote === 1 ? 'ke_vote_race(1)' : 'ke_vote_race(0)')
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
  ensureMapSelection()
}

function openMapPicker() {
  if (mapVoteOpen.value) return
  proposalPickerOpen.value = false
  mapPickerOpen.value = true
  ensureMapSelection()
  // Ask Lua for a fresh map list every time the panel opens.
  engineLua('ke_map_vote_request()')
}

function closeMapPicker() {
  mapPickerOpen.value = false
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
  if (key !== mapVoteKey) {
    // A genuinely new proposal: drop the previous local choice.
    mapVoteKey = key
    mapVoteChoice.value = null
  }
  mapVoteProposer.value = proposer
  mapVoteTargetPath.value = targetPath
  mapVoteTargetName.value = targetName || targetPath
  mapVoteSeconds.value = Math.max(0, Math.round(toNumber(payload.seconds, 0)))
  mapVoteYes.value = Math.max(0, Math.round(toNumber(payload.yes, 0)))
  mapVoteNo.value = Math.max(0, Math.round(toNumber(payload.no, 0)))
  mapVoteOnline.value = Math.max(0, Math.round(toNumber(payload.online, 0)))
  mapVoteOpen.value = true
  // A live vote owns the screen: hide the pickers.
  mapPickerOpen.value = false
  proposalPickerOpen.value = false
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
  duelPickerOpen.value = false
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
  if (duelPickerSelection.value !== null
      && !list.some(item => item.pid === duelPickerSelection.value)) {
    duelPickerSelection.value = null
  }
}

function openDuelPicker() {
  if (proposalOpen.value || mapVoteOpen.value || duelWaitingOpen.value || duelInviteOpen.value) return
  proposalPickerOpen.value = false
  mapPickerOpen.value = false
  duelPickerSelection.value = null
  duelPickerOpen.value = true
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

function initRaceMusic() {
  if (musicPlayer) return
  try {
    musicPlayer = new Audio()
  } catch (err) {
    musicPlayer = null
    return
  }
  musicPlayer.preload = 'auto'
  musicPlayer.addEventListener('ended', onMusicEnded)
  musicPlayer.addEventListener('error', onMusicError)
  musicPlayer.addEventListener('playing', onMusicPlaying)
  applyMusicGain()
}

function disposeRaceMusic() {
  stopRaceMusic()
  if (musicPlayer) {
    musicPlayer.removeEventListener('ended', onMusicEnded)
    musicPlayer.removeEventListener('error', onMusicError)
    musicPlayer.removeEventListener('playing', onMusicPlaying)
  }
  musicPlayer = null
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
  events.on('KunetskaMapOptions', applyMapOptions)
  events.on('KunetskaMapVote', applyMapVote)
  events.on('KunetskaDuelPlayers', applyDuelPlayers)
  events.on('KunetskaDuelInvite', applyDuelInvite)
  events.on('KunetskaDuelStatus', applyDuelStatus)
  events.on('KunetskaAbilities', applyAbilities)
  events.on('KunetskaRaceFormat', applyRaceFormat)
  events.on('KunetskaRing', applyRing)
  events.on('KunetskaFairnessReset', applyFairnessReset)
  events.on('KunetskaFairnessViolation', applyFairnessViolation)
  events.on('KunetskaReadyCheck', applyReadyCheck)
  events.on('KunetskaLanguage', applyLanguage)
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
  // The Lua client re-sends the active playlist if the HUD mounts late or is
  // reloaded mid-race. modScript defines a no-op stub, so a direct call is
  // safe (and parseable by engineLua) while the extension is still loading.
  engineLua('ke_musicHudReady()', () => {
    // The reply proves the music API answered; if the first probe gave up
    // before the extension loaded, retry the volume/mute state now.
    resetMusicRetries()
    if (!musicAvailable.value) loadMusicState()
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
  // A HUD mounted into an active lobby map vote gets the list and current
  // proposal without waiting for the next click.
  engineLua('ke_map_vote_request()')
  // A late-mounted HUD restores a pending duel invite (if any).
  engineLua('ke_duelHudReady()')
  // A HUD mounted mid-race asks Lua for the current class ability roster.
  engineLua('ke_ability_request()')
  // Restore the local language override and announce this HUD to Lua. The
  // language event is the default (server) language until a local choice wins.
  pushLanguageToLua('init')
  // Chat/HUD language is separate from the world visuals: restore the marker
  // preference the same way, before the first race can start.
  pushMarkersToLua()
  engineLua('ke_uiHudReady()')
  // Esc closes local dismissible overlays; it never touches game input
  // otherwise. The server-owned vote/ready dialogs (proposalOpen, mapVoteOpen,
  // readyOpen) are deliberately not closed here: they stay pointer-transparent
  // outside the panel, the server re-broadcasts them every second, and hiding
  // them locally would remove the vote buttons while the vote keeps running.
  hudKeydownHandler = (event) => {
    if (event.key !== 'Escape') return
    if (settingsOpen.value) closeSettings()
    else if (proposalPickerOpen.value) closeProposalPicker()
    else if (mapPickerOpen.value) closeMapPicker()
    else if (duelPickerOpen.value) closeDuelPicker()
    else if (duelWaitingOpen.value) cancelDuelWait()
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
  events.off('KunetskaMapOptions', applyMapOptions)
  events.off('KunetskaMapVote', applyMapVote)
  events.off('KunetskaDuelPlayers', applyDuelPlayers)
  events.off('KunetskaDuelInvite', applyDuelInvite)
  events.off('KunetskaDuelStatus', applyDuelStatus)
  events.off('KunetskaAbilities', applyAbilities)
  events.off('KunetskaRaceFormat', applyRaceFormat)
  events.off('KunetskaRing', applyRing)
  events.off('KunetskaFairnessReset', applyFairnessReset)
  events.off('KunetskaFairnessViolation', applyFairnessViolation)
  events.off('KunetskaReadyCheck', applyReadyCheck)
  events.off('KunetskaLanguage', applyLanguage)
  events.off('KunetskaUiCommand', applyUiCommand)
  events.off('KunetskaUiSync', applyUiSync)
  if (hudKeydownHandler) {
    document.removeEventListener('keydown', hudKeydownHandler, true)
    hudKeydownHandler = null
  }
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
  clearRouletteTimers()
  // Invalidates and clears the mystery reel interval/hide/schedule timers.
  clearMysteryTimers()
  clearProposalTimer()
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
  if (countdownTimer) {
    clearTimeout(countdownTimer)
    countdownTimer = null
  }
  clearResultTimer()
})
</script>

<style scoped lang="scss">
.kl-root {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  overflow: hidden;
  padding: 0.45rem;
  border-radius: 6px;
  border: 1px solid rgba(255, 255, 255, 0.09);
  /* --kl-hud-opacity scales the panel background only: the text and the
     buttons keep their full contrast at any transparency. */
  background: rgb(10 12 16 / calc(0.78 * var(--kl-hud-opacity, 1)));
  backdrop-filter: blur(6px);
  color: #e9edf3;
  font-family: "Overpass Mono", var(--fnt-mono), monospace;
  font-size: 0.82rem;
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.75);
  user-select: none;
}

.kl-header {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 0.35rem;
  padding: 0.1rem 0.2rem 0.4rem;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
}

.kl-head-main {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  min-width: 0;
}

.kl-head-left {
  display: flex;
  align-items: baseline;
  gap: 0.4rem;
  min-width: 0;
  overflow: hidden;
}

.kl-mode {
  flex: 0 0 auto;
  font-weight: 700;
  font-size: 0.9rem;
  letter-spacing: 0.06em;
  color: #ff9b3d;
  white-space: nowrap;
}

.kl-mode-derby .kl-mode {
  color: #ff5f5f;
}

.kl-phase {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  font-size: 0.66rem;
  letter-spacing: 0.08em;
  color: rgba(255, 255, 255, 0.55);
  white-space: nowrap;
}

.kl-format {
  flex: 0 0 auto;
  padding: 0.02rem 0.28rem;
  border: 1px solid rgba(255, 155, 61, 0.45);
  border-radius: 3px;
  background: rgba(255, 155, 61, 0.12);
  color: #ffb066;
  font-size: 0.6rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  line-height: 1.35;
  white-space: nowrap;
}

.kl-mode-derby .kl-format {
  border-color: rgba(255, 95, 95, 0.45);
  background: rgba(255, 95, 95, 0.12);
  color: #ff8c8c;
}

/* Fairness reset counter: compact chip in the header chips row. */
.kl-resets {
  flex: 0 0 auto;
  padding: 0.02rem 0.28rem;
  border: 1px solid rgba(255, 210, 90, 0.45);
  border-radius: 3px;
  background: rgba(255, 210, 90, 0.1);
  color: #ffd25a;
  font-size: 0.6rem;
  font-weight: 700;
  letter-spacing: 0.05em;
  line-height: 1.35;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.kl-resets-hot {
  border-color: rgba(255, 95, 95, 0.6);
  background: rgba(255, 95, 95, 0.16);
  color: #ff8c8c;
}

/* Fairness notice: one in-flow line under the header. pointer-events: none
   keeps it non-blocking even if the panel is resized to fit it. */
.kl-fairness-toast {
  flex: 0 0 auto;
  margin-top: 0.2rem;
  padding: 0.18rem 0.3rem;
  border-left: 3px solid #ffd25a;
  border-radius: 3px;
  background: rgba(60, 46, 8, 0.82);
  color: #ffe6a3;
  font-size: 0.66rem;
  font-weight: 700;
  letter-spacing: 0.03em;
  line-height: 1.3;
  pointer-events: none;
  white-space: normal;
}

.kl-fairness-dq {
  border-left-color: #ff5f5f;
  background: rgba(72, 12, 12, 0.88);
  color: #ffb3b3;
}

.klf-fade-enter-active,
.klf-fade-leave-active {
  transition: opacity 0.18s ease;
}

.klf-fade-enter-from,
.klf-fade-leave-to {
  opacity: 0;
}

/* ===== Ring format: lap, current lap clock and best lap ===== */
/* In-flow under the header, pointer-transparent. The root's kl-zoom-* scales
   it together with the panel, and --kl-hud-opacity fades only the background. */
.kl-ring {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  gap: 0.12rem;
  margin-top: 0.25rem;
  padding: 0.24rem 0.38rem;
  border-left: 3px solid #ff9b3d;
  border-radius: 3px;
  background: rgb(40 24 8 / calc(0.62 * var(--kl-hud-opacity, 1)));
  pointer-events: none;
}

.kl-ring-done {
  border-left-color: #4be38a;
  background: rgb(10 34 20 / calc(0.66 * var(--kl-hud-opacity, 1)));
}

.kl-ring-main {
  display: flex;
  align-items: baseline;
  gap: 0.4rem;
  min-width: 0;
}

.kl-ring-lap {
  flex: 0 0 auto;
  font-size: 0.66rem;
  font-weight: 700;
  letter-spacing: 0.07em;
  color: #ffb066;
  white-space: nowrap;
}

.kl-ring-done .kl-ring-lap {
  color: #8ff0b4;
}

.kl-ring-fin {
  flex: 0 0 auto;
  padding: 0 0.22rem;
  border: 1px solid rgba(75, 227, 138, 0.5);
  border-radius: 3px;
  background: rgba(75, 227, 138, 0.14);
  color: #8ff0b4;
  font-size: 0.6rem;
  font-weight: 700;
  letter-spacing: 0.06em;
  white-space: nowrap;
}

.kl-ring-time {
  flex: 0 0 auto;
  margin-left: auto;
  font-size: 1rem;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: #ffffff;
  white-space: nowrap;
}

.kl-ring-best {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 0.4rem;
  font-size: 0.6rem;
  letter-spacing: 0.04em;
  color: rgba(255, 255, 255, 0.62);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.kl-ring-best-val {
  color: #ffd46a;
  font-weight: 700;
}

.kl-elapsed {
  flex: 0 0 auto;
  font-variant-numeric: tabular-nums;
  font-size: 1.05rem;
  font-weight: 700;
  color: #ffffff;
  white-space: nowrap;
}

.kl-table {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  margin-top: 0.3rem;
}

.kl-table::-webkit-scrollbar {
  width: 4px;
}

.kl-table::-webkit-scrollbar-thumb {
  background: rgba(255, 255, 255, 0.18);
  border-radius: 2px;
}

.kl-row {
  display: grid;
  align-items: center;
  column-gap: 0.35rem;
  padding: 0.24rem 0.32rem;
  border-left: 2px solid transparent;
}

.kl-row.race {
  grid-template-columns: 1.5rem minmax(0, 1fr) 3.9rem 3.2rem 2.5rem;
}

.kl-row.derby {
  grid-template-columns: 1.5rem minmax(0, 1fr) auto;
  row-gap: 0.05rem;
  padding-top: 0.22rem;
  padding-bottom: 0.22rem;
}

.kl-head {
  position: sticky;
  top: 0;
  z-index: 1;
  background: rgb(10 12 16 / calc(0.94 * var(--kl-hud-opacity, 1)));
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
  padding-top: 0.15rem;
  padding-bottom: 0.15rem;
  font-size: 0.64rem;
  letter-spacing: 0.05em;
  text-transform: uppercase;
  color: rgba(255, 255, 255, 0.45);
}

.kl-data:nth-child(even) {
  background: rgba(255, 255, 255, 0.035);
}

.kl-cell {
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.kl-place {
  text-align: center;
  font-variant-numeric: tabular-nums;
  color: rgba(255, 255, 255, 0.7);
}

.kl-name {
  display: flex;
  align-items: center;
  gap: 0.25rem;
  min-width: 0;
}

.kl-name-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kl-flag {
  flex: 0 0 auto;
  font-size: 0.72rem;
}

.kl-finish-mark {
  color: #4be38a;
}

.kl-disq-mark {
  color: #ff5f5f;
}

.kl-dist,
.kl-time,
.kl-pen,
.kl-score {
  text-align: right;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
}

.kl-pen {
  color: rgba(255, 255, 255, 0.4);
}

.kl-pen-active {
  color: #ff8a4a;
  font-weight: 700;
}

.kl-score {
  font-weight: 700;
  color: #ffd46a;
}

.kl-detail {
  grid-column: 1 / -1;
  padding-left: 1.85rem;
  font-size: 0.66rem;
  color: rgba(255, 255, 255, 0.45);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.kl-row.kl-top-1 {
  border-left-color: #ffd24a;
  background: linear-gradient(90deg, rgba(255, 210, 74, 0.16), rgba(255, 210, 74, 0.02) 70%);
}

.kl-row.kl-top-1 .kl-place {
  color: #ffd24a;
  font-weight: 700;
}

.kl-row.kl-top-2 {
  border-left-color: #cdd3da;
  background: linear-gradient(90deg, rgba(205, 211, 218, 0.13), rgba(205, 211, 218, 0.02) 70%);
}

.kl-row.kl-top-2 .kl-place {
  color: #dfe5ec;
  font-weight: 700;
}

.kl-row.kl-top-3 {
  border-left-color: #d08a4e;
  background: linear-gradient(90deg, rgba(208, 138, 78, 0.14), rgba(208, 138, 78, 0.02) 70%);
}

.kl-row.kl-top-3 .kl-place {
  color: #e2a06b;
  font-weight: 700;
}

.kl-disq {
  opacity: 0.5;
}

.kl-disq .kl-name-text {
  text-decoration: line-through;
}

.kl-finished .kl-place {
  color: #4be38a;
}

.kl-empty {
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding: 0.75rem;
  color: rgba(255, 255, 255, 0.42);
  font-size: 0.78rem;
  letter-spacing: 0.04em;
}

.kl-lobby-actions {
  flex: 0 0 auto;
  display: flex;
  flex-wrap: wrap;
  align-items: stretch;
  gap: 0.3rem;
  margin: 0 0.15rem 0.35rem;
  min-width: 0;
}

.kl-lobby-actions .kl-propose {
  flex: 1 1 6.5rem;
  min-width: 0;
  margin: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.kl-lobby-actions .kl-propose-map {
  flex: 0 1 auto;
}

.kl-propose {
  flex: 0 0 auto;
  margin: 0 0.15rem 0.35rem;
  padding: 0.45rem 0.5rem;
  border: 1px solid rgba(255, 155, 61, 0.5);
  border-radius: 7px;
  background: linear-gradient(180deg, rgba(255, 155, 61, 0.2), rgba(255, 155, 61, 0.1));
  color: #ffd46a;
  font: inherit;
  font-weight: 800;
  font-size: 0.72rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  cursor: pointer;
  pointer-events: auto;
  transition: background 0.15s ease, box-shadow 0.15s ease;
}

.kl-propose:hover:not(:disabled) {
  background: rgba(255, 155, 61, 0.28);
  box-shadow: 0 0 14px rgba(255, 155, 61, 0.3);
}

.kl-propose:disabled {
  opacity: 0.45;
  cursor: default;
}

.kl-footnote {
  flex: 0 0 auto;
  padding: 0.3rem 0.25rem 0.05rem;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  margin-top: 0.15rem;
  font-size: 0.62rem;
  color: rgba(255, 255, 255, 0.38);
  text-align: center;
}

.kl-music {
  flex: 0 0 auto;
  display: flex;
  flex-direction: column;
  gap: 0.15rem;
  padding: 0.25rem 0.25rem 0.05rem;
  margin-top: 0.1rem;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
  pointer-events: auto;
  user-select: none;
}

.kl-music-row {
  display: flex;
  align-items: center;
  gap: 0.4rem;
}

.kl-mute {
  flex: 0 0 auto;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.35rem;
  height: 1.35rem;
  padding: 0;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.06);
  color: #ff9b3d;
  font-size: 0.9rem;
  line-height: 1;
  cursor: pointer;
  pointer-events: auto;
}

.kl-mute:hover {
  background: rgba(255, 255, 255, 0.14);
}

.kl-mute-off {
  color: rgba(255, 255, 255, 0.35);
  text-decoration: line-through;
}

.kl-music-muted .kl-music-range {
  opacity: 0.5;
}

.kl-music-range {
  flex: 1 1 auto;
  min-width: 0;
  height: 14px;
  margin: 0;
  cursor: pointer;
  accent-color: #ff9b3d;
}

.kl-music-val {
  flex: 0 0 auto;
  width: 2.3rem;
  text-align: right;
  font-size: 0.66rem;
  color: rgba(255, 255, 255, 0.62);
  font-variant-numeric: tabular-nums;
}

.kl-music-hint {
  align-self: flex-start;
  max-width: 100%;
  padding: 0;
  border: none;
  background: none;
  color: #ff9b3d;
  font: inherit;
  font-size: 0.6rem;
  line-height: 1.2;
  letter-spacing: 0.02em;
  text-align: left;
  opacity: 0.8;
  cursor: pointer;
}

.kl-music-hint:hover {
  opacity: 1;
  text-decoration: underline;
}

/* Settled no-playlist state: one compact line, no controls, no pointer trap. */
.kl-music-empty {
  pointer-events: none;
  font-size: 0.6rem;
  letter-spacing: 0.02em;
  color: rgba(255, 255, 255, 0.35);
}

/* ===== Race intro: centred car name + Forza-style class card ===== */
.ki-overlay {
  position: fixed;
  inset: 0;
  z-index: 9000;
  display: flex;
  align-items: center;
  justify-content: center;
  pointer-events: none;
  background: radial-gradient(ellipse at center, rgba(0, 0, 0, 0.16) 0%, rgba(0, 0, 0, 0.55) 72%);
}

.ki-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.55rem;
  min-width: 20rem;
  max-width: 34rem;
  padding: 1.2rem 2.2rem 1.4rem;
  border-radius: 14px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgb(10 12 16 / calc(0.86 * var(--kl-hud-opacity, 1)));
  box-shadow: 0 18px 60px rgba(0, 0, 0, 0.6);
  backdrop-filter: blur(8px);
  text-align: center;
}

.ki-mode {
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.22em;
  color: #ff9b3d;
  text-transform: uppercase;
}

.ki-name {
  font-size: 1.85rem;
  font-weight: 800;
  line-height: 1.15;
  color: #ffffff;
  text-shadow: 0 2px 10px rgba(0, 0, 0, 0.65);
}

.ki-class {
  --ki-color: #7a8797;
  display: inline-flex;
  align-items: stretch;
  overflow: hidden;
  border-radius: 7px;
  margin-top: 0.15rem;
  background: #ffffff;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
}

.ki-class-letter {
  display: flex;
  align-items: center;
  justify-content: center;
  min-width: 4.4rem;
  padding: 0.35rem 0.9rem;
  background: var(--ki-color);
  color: #ffffff;
  font-size: 2rem;
  font-weight: 900;
  letter-spacing: 0.02em;
}

.ki-class-power {
  display: flex;
  align-items: center;
  padding: 0.35rem 1rem;
  background: #ffffff;
  color: #12151a;
  font-size: 1.35rem;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.ki-class-d { --ki-color: #4aa3df; }
.ki-class-c { --ki-color: #d9a916; }
.ki-class-b { --ki-color: #f2994a; }
.ki-class-a { --ki-color: #eb5757; }
.ki-class-s1 { --ki-color: #bb6bd9; }
.ki-class-s2 { --ki-color: #2d9cdb; }
.ki-class-x { --ki-color: #6fcf97; }
.ki-class-unknown { --ki-color: #4b5563; }

.ki-class-c .ki-class-letter { color: #1a1608; }
.ki-class-x .ki-class-letter { color: #0f2417; }

.ki-fade-enter-active,
.ki-fade-leave-active {
  transition: opacity 0.28s ease, transform 0.28s ease;
}

.ki-fade-enter-from,
.ki-fade-leave-to {
  opacity: 0;
  transform: translateY(8px) scale(0.98);
}

/* ===== Centre countdown (final seconds) ===== */
.kc-overlay {
  position: fixed;
  inset: 0;
  z-index: 9001;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 0.6rem;
  pointer-events: none;
  background: radial-gradient(ellipse at center, rgba(0, 0, 0, 0.1) 0%, rgba(0, 0, 0, 0.42) 70%);
}

.kc-number {
  font-size: clamp(7rem, 22vw, 16rem);
  font-weight: 900;
  line-height: 1;
  color: #ffffff;
  text-shadow: 0 0 34px rgba(255, 155, 61, 0.85), 0 8px 30px rgba(0, 0, 0, 0.7);
  animation: kc-pop 0.45s cubic-bezier(0.2, 0.9, 0.3, 1.4);
}

.kc-number.kc-go {
  color: #6fcf97;
  font-size: clamp(5rem, 18vw, 13rem);
  letter-spacing: 0.04em;
  text-shadow: 0 0 44px rgba(111, 207, 151, 0.95), 0 8px 30px rgba(0, 0, 0, 0.7);
}

.kc-drag {
  padding: 0.12rem 0.5rem;
  border: 1px solid rgba(255, 155, 61, 0.5);
  border-radius: 4px;
  background: rgb(10 12 16 / calc(0.6 * var(--kl-hud-opacity, 1)));
  color: #ffb066;
  font-size: 1rem;
  font-weight: 800;
  letter-spacing: 0.18em;
  line-height: 1.4;
  text-transform: uppercase;
  text-shadow: 0 1px 3px rgba(0, 0, 0, 0.8);
}

@keyframes kc-pop {
  0% { transform: scale(1.7); opacity: 0; }
  40% { transform: scale(1); opacity: 1; }
  100% { transform: scale(1); opacity: 1; }
}

.kc-fade-enter-active,
.kc-fade-leave-active { transition: opacity 0.2s ease; }
.kc-fade-enter-from,
.kc-fade-leave-to { opacity: 0; }

/* ===== Full-screen result standings ===== */
.kr-overlay {
  position: fixed;
  inset: 0;
  z-index: 9002;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 3vh 3vw;
  background: radial-gradient(ellipse at center, rgba(0, 0, 0, 0.55) 0%, rgba(0, 0, 0, 0.82) 75%);
  pointer-events: none;
}

.kr-panel {
  display: flex;
  flex-direction: column;
  width: min(92vw, 74rem);
  max-height: 88vh;
  padding: 1.1rem 1.4rem 1rem;
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: rgb(10 12 16 / calc(0.92 * var(--kl-hud-opacity, 1)));
  box-shadow: 0 24px 80px rgba(0, 0, 0, 0.7);
  backdrop-filter: blur(10px);
  pointer-events: auto;
  /* Teleported content does not inherit .kl-root's colour. */
  color: #e9edf3;
}

.kr-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 1rem;
  padding-bottom: 0.7rem;
  border-bottom: 1px solid rgba(255, 255, 255, 0.12);
}

.kr-title {
  font-size: 1.5rem;
  font-weight: 800;
  letter-spacing: 0.06em;
  color: #ff9b3d;
}

.kr-sub {
  margin-top: 0.15rem;
  font-size: 0.72rem;
  letter-spacing: 0.08em;
  color: rgba(233, 237, 243, 0.72);
  text-transform: uppercase;
}

.kr-count {
  padding: 0;
  border: none;
  background: none;
  color: rgba(233, 237, 243, 0.72);
  font: inherit;
  font-size: 0.8rem;
  cursor: pointer;
}

.kr-table {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  margin-top: 0.45rem;
}

.kr-row {
  display: grid;
  align-items: center;
  gap: 0.55rem;
  padding: 0.5rem 0.7rem;
  border-left: 3px solid transparent;
  font-size: 1rem;
}

.kr-row.race { grid-template-columns: 2.6rem minmax(0, 1fr) 6.5rem 5.5rem 4.5rem; }
.kr-row.derby { grid-template-columns: 2.6rem minmax(0, 1fr) 6.5rem; }

.kr-th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: rgba(10, 12, 16, 0.98);
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
  font-size: 0.68rem;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: rgba(233, 237, 243, 0.72);
}

.kr-th > span { text-align: center; }

.kr-row:nth-child(odd) { background: rgba(255, 255, 255, 0.025); }
.kr-row.kr-th { background: rgba(10, 12, 16, 0.98); }

.kr-place {
  text-align: center;
  font-variant-numeric: tabular-nums;
  color: rgba(233, 237, 243, 0.82);
}

.kr-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
}

.kr-mark { margin-left: 0.35rem; font-size: 0.85rem; }
.kr-ok { color: #4be38a; }
.kr-bad { color: #ff5f5f; }

.kr-score {
  text-align: right;
  font-weight: 700;
  color: #ffd46a;
  font-variant-numeric: tabular-nums;
}

.kr-row:not(.kr-th) > span:not(.kr-name):not(.kr-place) {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.kr-pen { color: #ff8a4a; font-weight: 700; }

.kr-row.kl-top-1 {
  border-left-color: #ffd24a;
  background: linear-gradient(90deg, rgba(255, 210, 74, 0.16), rgba(255, 210, 74, 0.02) 70%);
}
.kr-row.kl-top-2 {
  border-left-color: #cdd3da;
  background: linear-gradient(90deg, rgba(205, 211, 218, 0.13), rgba(205, 211, 218, 0.02) 70%);
}
.kr-row.kl-top-3 {
  border-left-color: #d08a4e;
  background: linear-gradient(90deg, rgba(208, 138, 78, 0.14), rgba(208, 138, 78, 0.02) 70%);
}

.kr-empty {
  flex: 1 1 auto;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 2rem;
  color: rgba(255, 255, 255, 0.45);
}

.kr-foot {
  padding-top: 0.6rem;
  margin-top: 0.35rem;
  border-top: 1px solid rgba(255, 255, 255, 0.1);
  text-align: center;
  font-size: 0.82rem;
  color: rgba(233, 237, 243, 0.72);
}

/* ===== Pre-race roulette: model → config → colour ===== */
.kru-overlay {
  position: fixed;
  inset: 0;
  z-index: 9000;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 3vh 3vw;
  pointer-events: none;
  background: radial-gradient(ellipse at center, rgba(8, 10, 14, 0.32) 0%, rgba(4, 6, 9, 0.82) 78%);
}

.kru-panel {
  width: min(88vw, 30rem);
  padding: 1.35rem 1.6rem 1.2rem;
  border-radius: 16px;
  border: 1px solid rgba(255, 255, 255, 0.14);
  background: linear-gradient(180deg,
    rgb(16 20 27 / calc(0.94 * var(--kl-hud-opacity, 1))),
    rgb(9 11 15 / calc(0.94 * var(--kl-hud-opacity, 1))));
  box-shadow: 0 24px 80px rgba(0, 0, 0, 0.72), inset 0 1px 0 rgba(255, 255, 255, 0.05);
  backdrop-filter: blur(10px);
  color: #e9edf3;
  font-family: "Overpass Mono", var(--fnt-mono), monospace;
  user-select: none;
}

.kru-head {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 0.25rem;
  padding-bottom: 0.85rem;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
  text-align: center;
}

.kru-title {
  font-size: 1.25rem;
  font-weight: 800;
  letter-spacing: 0.24em;
  color: #ff9b3d;
  text-shadow: 0 0 18px rgba(255, 155, 61, 0.35);
}

.kru-sub {
  font-size: 0.64rem;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: rgba(233, 237, 243, 0.55);
}

.kru-stages {
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  margin-top: 0.85rem;
}

.kru-stage {
  display: grid;
  grid-template-columns: 5.2rem minmax(0, 1fr);
  align-items: center;
  gap: 0.6rem;
  padding: 0.55rem 0.7rem;
  border-radius: 9px;
  border: 1px solid rgba(255, 255, 255, 0.07);
  background: rgba(255, 255, 255, 0.025);
  opacity: 0.45;
  transition: border-color 0.2s ease, background 0.2s ease, box-shadow 0.2s ease, opacity 0.2s ease;
}

.kru-stage.kru-done {
  opacity: 0.95;
  border-color: rgba(111, 207, 151, 0.35);
  background: rgba(111, 207, 151, 0.06);
}

.kru-stage.kru-active {
  opacity: 1;
  border-color: rgba(255, 155, 61, 0.65);
  background: linear-gradient(90deg, rgba(255, 155, 61, 0.14), rgba(255, 155, 61, 0.03));
  box-shadow: 0 0 0 1px rgba(255, 155, 61, 0.12), 0 8px 28px rgba(255, 155, 61, 0.12);
}

.kru-label {
  font-size: 0.62rem;
  font-weight: 700;
  letter-spacing: 0.14em;
  color: rgba(233, 237, 243, 0.6);
}

.kru-stage.kru-active .kru-label { color: #ff9b3d; }
.kru-stage.kru-done .kru-label { color: #6fcf97; }

.kru-value {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 1.05rem;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: #ffffff;
}

.kru-stage.kru-active .kru-value {
  text-shadow: 0 0 14px rgba(255, 255, 255, 0.25);
}

.kru-color-value {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
}

.kru-swatch {
  flex: 0 0 auto;
  width: 1.1rem;
  height: 1.1rem;
  border-radius: 50%;
  border: 2px solid rgba(255, 255, 255, 0.75);
  box-shadow: 0 0 0 3px rgba(0, 0, 0, 0.35);
  transition: background-color 0.08s linear;
}

.kru-ready {
  margin-top: 0.85rem;
  padding-top: 0.7rem;
  border-top: 1px solid rgba(111, 207, 151, 0.25);
  text-align: center;
  font-size: 0.72rem;
  font-weight: 700;
  letter-spacing: 0.28em;
  color: #6fcf97;
  animation: kru-ready-pulse 0.9s ease-in-out infinite;
}

@keyframes kru-ready-pulse {
  0%, 100% { opacity: 0.45; }
  50% { opacity: 1; }
}

.kru-fade-enter-active,
.kru-fade-leave-active {
  transition: opacity 0.25s ease, transform 0.25s ease;
}

.kru-fade-enter-from,
.kru-fade-leave-to {
  opacity: 0;
  transform: scale(0.985);
}

/* ===== Mystery ("???") sphere: compact corner reel ===== */
.kmz-panel {
  position: fixed;
  right: 1.1rem;
  bottom: 1.1rem;
  z-index: 8500;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
  width: 13rem;
  padding: 0.55rem 0.7rem 0.6rem;
  border-radius: 10px;
  border: 1px solid rgba(255, 155, 61, 0.35);
  background: linear-gradient(180deg,
    rgb(16 20 27 / calc(0.92 * var(--kl-hud-opacity, 1))),
    rgb(9 11 15 / calc(0.92 * var(--kl-hud-opacity, 1))));
  box-shadow: 0 14px 40px rgba(0, 0, 0, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.05);
  backdrop-filter: blur(8px);
  color: #e9edf3;
  font-family: "Overpass Mono", var(--fnt-mono), monospace;
  pointer-events: none;
  user-select: none;
}

.kmz-head {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.6rem;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: rgba(233, 237, 243, 0.62);
  white-space: nowrap;
}

.kmz-dot {
  flex: 0 0 auto;
  width: 0.4rem;
  height: 0.4rem;
  border-radius: 50%;
  background: #ff9b3d;
  box-shadow: 0 0 8px rgba(255, 155, 61, 0.9);
  animation: kmz-pulse 1s ease-in-out infinite;
}

.kmz-reel {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 2.1rem;
  overflow: hidden;
  border-radius: 7px;
  border: 1px solid rgba(255, 155, 61, 0.28);
  background: rgba(255, 155, 61, 0.07);
}

.kmz-value {
  font-size: 1.15rem;
  font-weight: 800;
  letter-spacing: 0.1em;
  white-space: nowrap;
  color: #ffd46a;
  text-shadow: 0 0 14px rgba(255, 155, 61, 0.45);
  animation: kmz-tick 0.16s ease-out;
}

.kmz-bar {
  position: relative;
  height: 3px;
  overflow: hidden;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.1);
}

.kmz-bar-fill {
  display: block;
  width: 100%;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, #ff9b3d, #ffd46a);
  transform-origin: left center;
  animation-name: kmz-progress;
  animation-timing-function: linear;
  animation-fill-mode: forwards;
}

@keyframes kmz-progress {
  from { transform: scaleX(1); }
  to { transform: scaleX(0); }
}

@keyframes kmz-tick {
  0% { transform: translateY(-55%) scale(0.94); opacity: 0; filter: blur(2px); }
  100% { transform: translateY(0) scale(1); opacity: 1; filter: blur(0); }
}

@keyframes kmz-pulse {
  0%, 100% { opacity: 0.4; }
  50% { opacity: 1; }
}

.kmz-fade-enter-active,
.kmz-fade-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}

.kmz-fade-enter-from,
.kmz-fade-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

/* ===== Accumulated catch-up boost: bottom-left panel ===== */
.kb-panel {
  position: fixed;
  left: 1.1rem;
  bottom: 1.1rem;
  z-index: 8500;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 0.28rem;
  width: 9.4rem;
  padding: 0.45rem 0.55rem 0.5rem;
  border-radius: 10px;
  border: 1px solid rgba(255, 155, 61, 0.3);
  background: linear-gradient(180deg,
    rgb(16 20 27 / calc(0.92 * var(--kl-hud-opacity, 1))),
    rgb(9 11 15 / calc(0.92 * var(--kl-hud-opacity, 1))));
  box-shadow: 0 14px 40px rgba(0, 0, 0, 0.55), inset 0 1px 0 rgba(255, 255, 255, 0.05);
  backdrop-filter: blur(8px);
  color: #e9edf3;
  font-family: "Overpass Mono", var(--fnt-mono), monospace;
  pointer-events: none;
  user-select: none;
}

.kb-btn {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 0.4rem;
  padding: 0.3rem 0.45rem;
  border: 1px solid rgba(255, 155, 61, 0.42);
  border-radius: 7px;
  background: rgba(255, 155, 61, 0.1);
  color: #ffd46a;
  font: inherit;
  font-weight: 800;
  font-size: 0.8rem;
  letter-spacing: 0.08em;
  cursor: pointer;
  pointer-events: auto;
}

.kb-btn:hover:not(:disabled) {
  background: rgba(255, 155, 61, 0.2);
}

.kb-btn:disabled {
  opacity: 0.45;
  cursor: default;
}

.kb-ready .kb-btn {
  box-shadow: 0 0 12px rgba(255, 155, 61, 0.35);
}

.kb-count {
  font-variant-numeric: tabular-nums;
  color: #ffffff;
}

.kb-pips {
  display: flex;
  gap: 0.25rem;
}

.kb-pip {
  flex: 1 1 0;
  height: 4px;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.12);
}

.kb-pip-on {
  background: linear-gradient(90deg, #ff9b3d, #ffd46a);
  box-shadow: 0 0 8px rgba(255, 155, 61, 0.55);
}

.kb-bar {
  position: relative;
  height: 3px;
  overflow: hidden;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.1);
}

.kb-bar-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, #3fa9f5, #ff9b3d);
  transition: width 0.18s linear;
}

.kb-meta {
  font-size: 0.6rem;
  letter-spacing: 0.08em;
  color: rgba(233, 237, 243, 0.5);
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.kb-fade-enter-active,
.kb-fade-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}

.kb-fade-enter-from,
.kb-fade-leave-to {
  opacity: 0;
  transform: translateY(8px);
}

/* ===== Player-proposed race vote dialog ===== */
.krp-overlay {
  position: fixed;
  inset: 0;
  z-index: 8600;
  display: flex;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}

.krp-panel {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  width: 17rem;
  padding: 0.7rem 0.85rem 0.8rem;
  border-radius: 10px;
  border: 1px solid rgba(255, 155, 61, 0.45);
  background: linear-gradient(180deg,
    rgb(16 20 27 / calc(0.95 * var(--kl-hud-opacity, 1))),
    rgb(9 11 15 / calc(0.96 * var(--kl-hud-opacity, 1))));
  box-shadow: 0 18px 50px rgba(0, 0, 0, 0.6), inset 0 1px 0 rgba(255, 255, 255, 0.05);
  backdrop-filter: blur(8px);
  color: #e9edf3;
  font-family: "Overpass Mono", var(--fnt-mono), monospace;
  pointer-events: auto;
  user-select: none;
}

.krp-head {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.62rem;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: rgba(233, 237, 243, 0.68);
}

.krp-dot {
  flex: 0 0 auto;
  width: 0.45rem;
  height: 0.45rem;
  border-radius: 50%;
  background: #ff9b3d;
  box-shadow: 0 0 8px rgba(255, 155, 61, 0.9);
}

.krp-from {
  font-size: 0.74rem;
  line-height: 1.35;
  color: rgba(233, 237, 243, 0.8);
}

.krp-name {
  font-weight: 800;
  color: #ffd46a;
}

.krp-format {
  align-self: center;
  padding: 0.24rem 0.45rem;
  border: 1px solid rgba(255, 155, 61, 0.38);
  border-radius: 6px;
  background: rgba(255, 155, 61, 0.1);
  color: #ffd46a;
  font-size: 0.74rem;
  font-weight: 800;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  text-align: center;
}

.krp-timer {
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 0.25rem;
}

.krp-secs {
  font-size: 1.9rem;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  color: #ffffff;
  text-shadow: 0 0 16px rgba(255, 155, 61, 0.45);
}

.krp-unit {
  font-size: 0.62rem;
  letter-spacing: 0.1em;
  color: rgba(233, 237, 243, 0.5);
}

.krp-counts {
  display: flex;
  justify-content: center;
  gap: 1.1rem;
  font-size: 0.66rem;
  font-variant-numeric: tabular-nums;
}

.krp-yes-count {
  color: #57d98a;
}

.krp-no-count {
  color: #ff7a7a;
}

.krp-actions {
  display: flex;
  gap: 0.5rem;
  margin-top: 0.15rem;
}

.krp-btn {
  flex: 1 1 0;
  padding: 0.42rem 0.5rem;
  border-radius: 7px;
  font: inherit;
  font-weight: 800;
  font-size: 0.8rem;
  letter-spacing: 0.06em;
  cursor: pointer;
  transition: background 0.15s ease, box-shadow 0.15s ease;
}

.krp-btn-yes {
  border: 1px solid rgba(87, 217, 138, 0.55);
  background: rgba(87, 217, 138, 0.14);
  color: #8ff0b4;
}

.krp-btn-yes:hover:not(:disabled) {
  background: rgba(87, 217, 138, 0.26);
  box-shadow: 0 0 12px rgba(87, 217, 138, 0.3);
}

.krp-btn-no {
  border: 1px solid rgba(255, 122, 122, 0.5);
  background: rgba(255, 122, 122, 0.12);
  color: #ffa8a8;
}

.krp-btn-no:hover:not(:disabled) {
  background: rgba(255, 122, 122, 0.24);
  box-shadow: 0 0 12px rgba(255, 122, 122, 0.28);
}

.krp-btn:disabled {
  opacity: 0.45;
  cursor: default;
}

.krp-fade-enter-active,
.krp-fade-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}

.krp-fade-enter-from,
.krp-fade-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}

/* ===== Player-proposed map change ===== */
.krm-panel {
  width: min(18rem, 86vw);
  border-color: rgba(255, 155, 61, 0.5);
}

.krm-current {
  font-size: 0.64rem;
  color: rgba(233, 237, 243, 0.58);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.krm-list {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  box-sizing: border-box;
  width: 100%;
  max-height: 11rem;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 0.22rem;
  border: 1px solid rgba(255, 155, 61, 0.45);
  border-radius: 7px;
  background: rgba(9, 11, 15, 0.92);
  pointer-events: auto;
}

.krm-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  width: 100%;
  box-sizing: border-box;
  padding: 0.32rem 0.42rem;
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: #e9edf3;
  font: inherit;
  font-size: 0.7rem;
  text-align: left;
  cursor: pointer;
  pointer-events: auto;
}

.krm-option:hover {
  background: rgba(255, 155, 61, 0.12);
}

.krm-option-active {
  border-color: rgba(255, 155, 61, 0.75);
  background: rgba(255, 155, 61, 0.18);
  color: #ffd46a;
}

.krm-option-current .krm-option-meta {
  color: rgba(255, 212, 106, 0.85);
}

.krm-option-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.krm-option-meta {
  flex: 0 0 auto;
  font-size: 0.6rem;
  color: rgba(233, 237, 243, 0.5);
  white-space: nowrap;
}

.krm-empty {
  padding: 0.2rem 0;
  text-align: center;
  font-size: 0.68rem;
  color: rgba(233, 237, 243, 0.55);
}

.krm-actions {
  flex-wrap: wrap;
}

.krm-actions .krp-btn {
  margin: 0;
  padding: 0.38rem 0.45rem;
  font-size: 0.72rem;
}

.krm-btn-cancel {
  flex: 1 1 4.5rem;
  border: 1px solid rgba(255, 255, 255, 0.22);
  background: rgba(255, 255, 255, 0.06);
  color: rgba(233, 237, 243, 0.82);
}

.krm-btn-cancel:hover:not(:disabled) {
  background: rgba(255, 255, 255, 0.12);
}

.krm-btn-go {
  flex: 2 1 8rem;
  border: 1px solid rgba(255, 155, 61, 0.55);
  background: rgba(255, 155, 61, 0.16);
  color: #ffd46a;
}

.krm-btn-go:hover:not(:disabled) {
  background: rgba(255, 155, 61, 0.28);
  box-shadow: 0 0 12px rgba(255, 155, 61, 0.28);
}

/* ===== Race proposal type picker ===== */
.krmf-panel {
  width: min(20rem, 88vw);
  border-color: rgba(255, 155, 61, 0.5);
}

.krmf-list {
  display: flex;
  flex-direction: column;
  gap: 0.22rem;
  box-sizing: border-box;
  width: 100%;
  max-height: 15rem;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 0.22rem;
  border: 1px solid rgba(255, 155, 61, 0.45);
  border-radius: 7px;
  background: rgba(9, 11, 15, 0.92);
  pointer-events: auto;
}

.krmf-option {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0.12rem;
  width: 100%;
  box-sizing: border-box;
  padding: 0.34rem 0.45rem;
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: #e9edf3;
  font: inherit;
  text-align: left;
  cursor: pointer;
  pointer-events: auto;
  transition: background 0.12s ease, border-color 0.12s ease;
}

.krmf-option:hover {
  background: rgba(255, 155, 61, 0.12);
}

.krmf-option-active {
  border-color: rgba(255, 155, 61, 0.75);
  background: rgba(255, 155, 61, 0.18);
  color: #ffd46a;
}

.krmf-option-name {
  font-size: 0.78rem;
  font-weight: 800;
}

.krmf-option-desc {
  font-size: 0.62rem;
  color: rgba(233, 237, 243, 0.55);
}

.krmf-option-active .krmf-option-desc {
  color: rgba(255, 212, 106, 0.85);
}

.krmf-actions {
  flex-wrap: wrap;
}

.krmf-actions .krp-btn {
  margin: 0;
}

/* ===== 1x1 duel HUD (picker, waiting, invite) ===== */
.kduel-panel {
  width: min(20rem, 88vw);
  border-color: rgba(255, 155, 61, 0.5);
}

.kduel-invite {
  border-color: rgba(255, 122, 122, 0.55);
}

.kduel-sub {
  font-size: 0.66rem;
  line-height: 1.35;
  color: rgba(233, 237, 243, 0.68);
}

.kduel-list {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  box-sizing: border-box;
  width: 100%;
  max-height: 13rem;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 0.22rem;
  border: 1px solid rgba(255, 155, 61, 0.35);
  border-radius: 7px;
  background: rgba(9, 11, 15, 0.92);
  pointer-events: auto;
  user-select: none;
}

.kduel-option {
  width: 100%;
  box-sizing: border-box;
  padding: 0.36rem 0.5rem;
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: #e9edf3;
  font: inherit;
  font-size: 0.78rem;
  font-weight: 700;
  text-align: left;
  cursor: pointer;
  pointer-events: auto;
  transition: background 0.12s ease, border-color 0.12s ease;
}

.kduel-option:hover {
  background: rgba(255, 155, 61, 0.12);
}

.kduel-option.krm-option-active {
  border-color: rgba(255, 155, 61, 0.75);
  background: rgba(255, 155, 61, 0.18);
  color: #ffd46a;
}

.kduel-actions {
  flex-wrap: wrap;
}

.kduel-actions .krp-btn {
  margin: 0;
}

.kl-lobby-actions .kl-propose-duel {
  flex: 0 1 auto;
}

/* ===== Map vote (100% agreement) ===== */
.krmv-panel {
  width: min(19rem, 86vw);
  border-color: rgba(255, 155, 61, 0.55);
}

.krmv-target {
  text-align: center;
  font-size: 0.84rem;
  font-weight: 800;
  color: #ffd46a;
  overflow-wrap: anywhere;
}

.krmv-counts {
  flex-wrap: wrap;
  gap: 0.35rem 0.9rem;
}

.krmv-online {
  color: rgba(233, 237, 243, 0.78);
}

.krmv-rule {
  text-align: center;
  padding: 0.28rem 0.35rem;
  border: 1px solid rgba(255, 155, 61, 0.28);
  border-radius: 6px;
  background: rgba(255, 155, 61, 0.08);
  font-size: 0.68rem;
  font-weight: 700;
  color: #ffd46a;
  font-variant-numeric: tabular-nums;
}

.krmv-hint {
  text-align: center;
  font-size: 0.6rem;
  color: rgba(233, 237, 243, 0.45);
}

.krp-btn-yes.krp-btn-on {
  background: rgba(87, 217, 138, 0.34);
  box-shadow: inset 0 0 0 1px rgba(87, 217, 138, 0.8), 0 0 12px rgba(87, 217, 138, 0.3);
  color: #d9ffe8;
}

.krp-btn-no.krp-btn-on {
  background: rgba(255, 122, 122, 0.32);
  box-shadow: inset 0 0 0 1px rgba(255, 122, 122, 0.8), 0 0 12px rgba(255, 122, 122, 0.28);
  color: #ffe0e0;
}

/* ===== Ready-check before the start ===== */
/* The overlay is click-through; only the panel accepts pointer events. It
   sits below intro/result so a phase change never gets covered. */
.krc-overlay {
  position: fixed;
  inset: 0;
  z-index: 8700;
  display: flex;
  align-items: center;
  justify-content: center;
  pointer-events: none;
}

.krc-panel {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
  width: 17rem;
  padding: 0.7rem 0.85rem 0.8rem;
  border-radius: 10px;
  border: 1px solid rgba(87, 217, 138, 0.45);
  background: linear-gradient(180deg,
    rgb(16 20 27 / calc(0.95 * var(--kl-hud-opacity, 1))),
    rgb(9 11 15 / calc(0.96 * var(--kl-hud-opacity, 1))));
  box-shadow: 0 18px 50px rgba(0, 0, 0, 0.6), inset 0 1px 0 rgba(255, 255, 255, 0.05);
  backdrop-filter: blur(8px);
  color: #e9edf3;
  font-family: "Overpass Mono", var(--fnt-mono), monospace;
  pointer-events: auto;
  user-select: none;
}

.krc-head {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  font-size: 0.62rem;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: rgba(233, 237, 243, 0.68);
}

.krc-dot {
  flex: 0 0 auto;
  width: 0.45rem;
  height: 0.45rem;
  border-radius: 50%;
  background: #57d98a;
  box-shadow: 0 0 8px rgba(87, 217, 138, 0.9);
  animation: krc-pulse 1s ease-in-out infinite;
}

.krc-timer {
  display: flex;
  align-items: baseline;
  justify-content: center;
  gap: 0.25rem;
}

.krc-secs {
  font-size: 1.9rem;
  font-weight: 800;
  font-variant-numeric: tabular-nums;
  color: #ffffff;
  text-shadow: 0 0 16px rgba(87, 217, 138, 0.4);
}

.krc-unit {
  font-size: 0.62rem;
  letter-spacing: 0.1em;
  color: rgba(233, 237, 243, 0.5);
}

.krc-count {
  text-align: center;
  font-size: 0.74rem;
  letter-spacing: 0.04em;
  color: rgba(233, 237, 243, 0.8);
  font-variant-numeric: tabular-nums;
}

.krc-count strong {
  font-weight: 800;
  color: #8ff0b4;
}

.krc-bar {
  position: relative;
  height: 3px;
  overflow: hidden;
  border-radius: 2px;
  background: rgba(255, 255, 255, 0.1);
}

.krc-bar-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, #57d98a, #ffd46a);
  transition: width 0.4s linear;
}

.krc-actions {
  display: flex;
  gap: 0.5rem;
  margin-top: 0.15rem;
}

.krc-btn {
  flex: 1 1 0;
  padding: 0.42rem 0.5rem;
  border-radius: 7px;
  font: inherit;
  font-weight: 800;
  font-size: 0.8rem;
  letter-spacing: 0.06em;
  cursor: pointer;
  transition: background 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease;
}

.krc-btn-yes {
  border: 1px solid rgba(87, 217, 138, 0.55);
  background: rgba(87, 217, 138, 0.14);
  color: #8ff0b4;
}

.krc-btn-yes:hover {
  background: rgba(87, 217, 138, 0.26);
}

.krc-btn-no {
  border: 1px solid rgba(255, 122, 122, 0.5);
  background: rgba(255, 122, 122, 0.12);
  color: #ffa8a8;
}

.krc-btn-no:hover {
  background: rgba(255, 122, 122, 0.24);
}

/* Selected vote: filled, so a player can see their current answer at a glance
   and still switch it until the timer runs out. */
.krc-btn-on.krc-btn-yes {
  background: #57d98a;
  border-color: #8ff0b4;
  color: #0c1a12;
  box-shadow: 0 0 14px rgba(87, 217, 138, 0.4);
}

.krc-btn-on.krc-btn-no {
  background: #ff7a7a;
  border-color: #ffb0b0;
  color: #1c0c0c;
  box-shadow: 0 0 14px rgba(255, 122, 122, 0.35);
}

.krc-meta {
  text-align: center;
  font-size: 0.6rem;
  letter-spacing: 0.08em;
  color: rgba(233, 237, 243, 0.42);
  font-variant-numeric: tabular-nums;
}

@keyframes krc-pulse {
  0%, 100% { opacity: 0.4; }
  50% { opacity: 1; }
}

.krc-fade-enter-active,
.krc-fade-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}

.krc-fade-enter-from,
.krc-fade-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}

/* ===== Header controls ===== */
.kl-head-right {
  display: flex;
  align-items: center;
  gap: 0.45rem;
  flex: 0 0 auto;
}

/* Second header row: format/fairness chips + recovery button. Wraps on
   narrow panels so recover drops below the chips instead of overlapping. */
.kl-head-extra {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  column-gap: 0.3rem;
  row-gap: 0.3rem;
  padding-top: 0.25rem;
  border-top: 1px solid rgba(255, 255, 255, 0.07);
  min-width: 0;
}

.kl-chips {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.3rem;
  min-width: 0;
}

.kl-chips:empty {
  display: none;
}

.kl-gear {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 1.45rem;
  height: 1.45rem;
  padding: 0;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.06);
  color: rgba(255, 255, 255, 0.7);
  font: inherit;
  font-size: 0.85rem;
  line-height: 1;
  cursor: pointer;
  pointer-events: auto;
}

.kl-gear:hover {
  background: rgba(255, 255, 255, 0.14);
  color: #ffd46a;
}

.kl-gear-on {
  border-color: rgba(255, 155, 61, 0.6);
  background: rgba(255, 155, 61, 0.18);
  color: #ffd46a;
}

/* Stuck recovery button in the header: only shown while racing. */
.kl-recover {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  margin-left: auto;
  padding: 0.18rem 0.42rem;
  border: 1px solid rgba(255, 155, 61, 0.55);
  border-radius: 4px;
  background: rgba(255, 155, 61, 0.16);
  color: #ffd46a;
  font: inherit;
  font-size: 0.62rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  line-height: 1.1;
  white-space: nowrap;
  cursor: pointer;
  pointer-events: auto;
}

.kl-recover:hover:not(:disabled) {
  background: rgba(255, 155, 61, 0.28);
  color: #fff0c2;
}

.kl-recover:disabled {
  opacity: 0.6;
  cursor: default;
}

.kl-compact .kl-recover {
  padding: 0.12rem 0.3rem;
  font-size: 0.6rem;
}

/* ===== Compact mode: keeps phase, timer and position ===== */
.kl-compact {
  padding: 0.2rem;
  font-size: 0.72rem;
}

.kl-compact .kl-header {
  gap: 0.2rem;
  padding: 0.05rem 0.15rem 0.2rem;
}

.kl-compact .kl-head-extra {
  row-gap: 0.2rem;
  padding-top: 0.15rem;
}

.kl-compact .kl-mode {
  font-size: 0.78rem;
}

.kl-compact .kl-phase {
  font-size: 0.6rem;
}

.kl-compact .kl-format,
.kl-compact .kl-resets {
  display: none;
}

.kl-compact .kl-elapsed {
  font-size: 0.92rem;
}

.kl-compact .kl-ring {
  margin-top: 0.15rem;
  padding: 0.15rem 0.25rem;
}

.kl-compact .kl-ring-lap {
  font-size: 0.6rem;
}

.kl-compact .kl-ring-time {
  font-size: 0.85rem;
}

.kl-compact .kl-ring-best {
  font-size: 0.6rem;
}

.kl-compact .kl-table {
  margin-top: 0.05rem;
}

.kl-compact .kl-row {
  padding: 0.11rem 0.2rem;
}

.kl-compact .kl-row.race {
  grid-template-columns: 1.15rem minmax(0, 1fr) 2.8rem;
}

.kl-compact .kl-row.derby {
  grid-template-columns: 1.15rem minmax(0, 1fr) auto;
}

.kl-compact .kl-head {
  font-size: 0.6rem;
}

.kl-compact .kl-propose {
  margin: 0 0.1rem 0.2rem;
  padding: 0.3rem 0.35rem;
  font-size: 0.62rem;
}

.kl-compact .kl-lobby-actions {
  margin: 0 0.1rem 0.2rem;
  gap: 0.2rem;
}

.kl-compact .kl-lobby-actions .kl-propose {
  margin: 0;
}

.kl-compact .kl-empty {
  padding: 0.35rem;
  font-size: 0.68rem;
}

/* ===== HUD scale (main panel, corner panels and full-screen overlays) ===== */
.kl-root.kl-zoom-80,
.kb-panel.kl-zoom-80,
.kmz-panel.kl-zoom-80,
.krp-panel.kl-zoom-80,
.krc-panel.kl-zoom-80,
.kst-panel.kl-zoom-80,
.kab-panel.kl-zoom-80,
.ki-panel.kl-zoom-80,
.kru-panel.kl-zoom-80,
.kr-panel.kl-zoom-80,
.kc-number.kl-zoom-80,
.kc-drag.kl-zoom-80 {
  zoom: 0.8;
}

.kl-root.kl-zoom-120,
.kb-panel.kl-zoom-120,
.kmz-panel.kl-zoom-120,
.krp-panel.kl-zoom-120,
.krc-panel.kl-zoom-120,
.kst-panel.kl-zoom-120,
.kab-panel.kl-zoom-120,
.ki-panel.kl-zoom-120,
.kru-panel.kl-zoom-120,
.kr-panel.kl-zoom-120,
.kc-number.kl-zoom-120,
.kc-drag.kl-zoom-120 {
  zoom: 1.2;
}

/* Keep the viewport-relative overlay panels inside the screen at 120%. */
.kru-panel.kl-zoom-120 {
  width: min(73.33vw, 25rem);
}

.kr-panel.kl-zoom-120 {
  width: min(76.67vw, 61.67rem);
  max-height: 73.33vh;
}

/* ===== Class abilities: square slots between chat and the speedometer ===== */
.kab-panel {
  position: fixed;
  bottom: clamp(0.6rem, 2vh, 1.4rem);
  left: 55%;
  z-index: 8600;
  display: flex;
  align-items: flex-end;
  gap: 0.45rem;
  pointer-events: none;
  user-select: none;
}

/* Panel position (HUD preference). The default "center" keeps the historic
   55 % offset; "left" clears the boost panel in the bottom-left corner and
   "right" clears the mystery reel in the bottom-right one. */
.kab-panel.kl-abilities-center {
  left: 55%;
  right: auto;
}

.kab-panel.kl-abilities-left {
  left: 11rem;
  right: auto;
}

.kab-panel.kl-abilities-right {
  left: auto;
  right: 14.5rem;
}

.kl-ability {
  position: relative;
  box-sizing: border-box;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 3.8rem;
  height: 3.8rem;
  padding: 0;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.35);
  background: linear-gradient(180deg, rgba(18, 22, 30, 0.86), rgba(8, 10, 14, 0.9));
  color: #eef2f8;
  font: inherit;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.5), inset 0 1px 0 rgba(255, 255, 255, 0.08);
  cursor: pointer;
  pointer-events: auto;
  transition: transform 0.12s ease, border-color 0.12s ease, box-shadow 0.12s ease, background 0.12s ease;
}

.kl-ability-buff {
  border-color: rgba(92, 196, 255, 0.72);
  background: linear-gradient(180deg, rgba(24, 58, 84, 0.88), rgba(9, 18, 28, 0.92));
}

.kl-ability-attack {
  border-color: rgba(255, 106, 94, 0.72);
  background: linear-gradient(180deg, rgba(84, 30, 28, 0.88), rgba(28, 10, 10, 0.92));
}

.kl-ability:hover:not(:disabled) {
  transform: translateY(-2px);
  border-color: rgba(255, 255, 255, 0.9);
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.6), 0 0 12px rgba(255, 255, 255, 0.16);
}

.kl-ability:active:not(:disabled) {
  transform: translateY(0);
}

.kl-ability:disabled {
  cursor: default;
  opacity: 1;
}

.kl-ability-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 2.1rem;
  height: 2.1rem;
  color: #f2f6fb;
  filter: drop-shadow(0 1px 2px rgba(0, 0, 0, 0.65));
}

.kl-ability-buff .kl-ability-icon {
  color: #9fe0ff;
}

.kl-ability-attack .kl-ability-icon {
  color: #ffb1a6;
}

.kl-ability-svg {
  width: 2.1rem;
  height: 2.1rem;
  display: block;
}

.kl-ability-key {
  position: absolute;
  right: 0.22rem;
  bottom: 0.14rem;
  font-size: 0.6rem;
  font-weight: 700;
  letter-spacing: 0.02em;
  line-height: 1;
  color: rgba(255, 255, 255, 0.72);
  text-shadow: 0 1px 2px rgba(0, 0, 0, 0.8);
  white-space: nowrap;
}

.kl-ability-cool {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: inherit;
  background: rgba(4, 6, 10, 0.72);
}

.kl-ability-secs {
  font-size: 1.35rem;
  font-weight: 700;
  line-height: 1;
  color: #ffffff;
  text-shadow: 0 1px 3px rgba(0, 0, 0, 0.9);
}

.kab-fade-enter-active,
.kab-fade-leave-active {
  transition: opacity 0.16s ease, transform 0.16s ease;
}

.kab-fade-enter-from,
.kab-fade-leave-to {
  opacity: 0;
  transform: translateY(6px);
}

@media (max-width: 1400px) {
  .kab-panel {
    left: 50%;
    gap: 0.35rem;
  }

  /* Narrow screens: the same three spots, pulled a little closer to the
     screen edge so the slots never run into the chat or the speedometer. */
  .kab-panel.kl-abilities-center {
    left: 50%;
  }

  .kab-panel.kl-abilities-left {
    left: 10rem;
  }

  .kab-panel.kl-abilities-right {
    right: 12rem;
  }

  .kl-ability {
    width: 3.3rem;
    height: 3.3rem;
  }

  .kl-ability-icon,
  .kl-ability-svg {
    width: 1.8rem;
    height: 1.8rem;
  }
}

/* ===== Settings popover (/ke) ===== */
.kst-overlay {
  position: fixed;
  inset: 0;
  z-index: 8800;
  pointer-events: none;
}

.kst-panel {
  position: absolute;
  top: 4.2rem;
  right: 1rem;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  gap: 0.32rem;
  width: min(18.5rem, 84vw);
  max-height: 76vh;
  overflow-y: auto;
  padding: 0.7rem 0.8rem 0.75rem;
  border-radius: 10px;
  border: 1px solid rgba(255, 155, 61, 0.42);
  background: linear-gradient(180deg,
    rgb(16 20 27 / calc(0.96 * var(--kl-hud-opacity, 1))),
    rgb(9 11 15 / calc(0.97 * var(--kl-hud-opacity, 1))));
  box-shadow: 0 18px 50px rgba(0, 0, 0, 0.62), inset 0 1px 0 rgba(255, 255, 255, 0.05);
  backdrop-filter: blur(9px);
  color: #e9edf3;
  font-family: "Overpass Mono", var(--fnt-mono), monospace;
  pointer-events: auto;
  user-select: none;
}

.kst-head {
  display: flex;
  align-items: center;
  gap: 0.4rem;
  padding-bottom: 0.4rem;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
  font-size: 0.64rem;
  letter-spacing: 0.13em;
  color: rgba(233, 237, 243, 0.72);
}

.kst-dot {
  flex: 0 0 auto;
  width: 0.45rem;
  height: 0.45rem;
  border-radius: 50%;
  background: #ff9b3d;
  box-shadow: 0 0 8px rgba(255, 155, 61, 0.9);
}

.kst-title {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 700;
}

.kst-close {
  flex: 0 0 auto;
  width: 1.3rem;
  height: 1.3rem;
  padding: 0;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 4px;
  background: rgba(255, 255, 255, 0.06);
  color: rgba(255, 255, 255, 0.72);
  font: inherit;
  font-size: 0.7rem;
  line-height: 1;
  cursor: pointer;
}

.kst-close:hover {
  background: rgba(255, 255, 255, 0.16);
}

.kst-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.45rem;
}

.kst-label {
  font-size: 0.66rem;
  letter-spacing: 0.03em;
  color: rgba(233, 237, 243, 0.78);
}

.kst-toggle {
  flex: 0 0 auto;
  min-width: 3.1rem;
  padding: 0.18rem 0.4rem;
  border: 1px solid rgba(255, 255, 255, 0.18);
  border-radius: 5px;
  background: rgba(255, 255, 255, 0.05);
  color: rgba(233, 237, 243, 0.5);
  font: inherit;
  font-size: 0.6rem;
  font-weight: 700;
  letter-spacing: 0.08em;
  cursor: pointer;
}

.kst-toggle:hover {
  background: rgba(255, 255, 255, 0.12);
}

.kst-toggle-on {
  border-color: rgba(87, 217, 138, 0.55);
  background: rgba(87, 217, 138, 0.16);
  color: #8ff0b4;
}

.kst-group {
  display: flex;
  flex-direction: column;
  gap: 0.2rem;
  margin-top: 0.2rem;
  padding-top: 0.32rem;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.kst-seg {
  display: flex;
  gap: 0.25rem;
}

/* Transparency slider: the panel background alpha follows the value, the
   text and the buttons keep their own contrast. */
.kst-slider {
  display: flex;
  align-items: center;
  gap: 0.4rem;
}

.kst-range {
  flex: 1 1 auto;
  min-width: 0;
  height: 1.1rem;
  margin: 0;
  accent-color: #ff9b3d;
  cursor: pointer;
}

.kst-slider-val {
  flex: 0 0 auto;
  min-width: 2.4rem;
  text-align: right;
  font-size: 0.62rem;
  font-weight: 700;
  letter-spacing: 0.03em;
  color: rgba(233, 237, 243, 0.72);
}

.kst-seg-btn {
  flex: 1 1 0;
  padding: 0.24rem 0.3rem;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-radius: 5px;
  background: rgba(255, 255, 255, 0.05);
  color: rgba(233, 237, 243, 0.6);
  font: inherit;
  font-size: 0.6rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  cursor: pointer;
}

.kst-seg-btn:hover {
  background: rgba(255, 255, 255, 0.12);
}

.kst-seg-on {
  border-color: rgba(255, 155, 61, 0.6);
  background: rgba(255, 155, 61, 0.18);
  color: #ffd46a;
}

.kst-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.4rem;
  margin-top: 0.25rem;
  padding-top: 0.35rem;
  border-top: 1px solid rgba(255, 255, 255, 0.08);
}

.kst-reset {
  padding: 0.24rem 0.4rem;
  border: 1px solid rgba(255, 122, 122, 0.4);
  border-radius: 5px;
  background: rgba(255, 122, 122, 0.08);
  color: #ffa8a8;
  font: inherit;
  font-size: 0.6rem;
  letter-spacing: 0.04em;
  cursor: pointer;
}

.kst-reset:hover {
  background: rgba(255, 122, 122, 0.18);
}

.kst-hint {
  font-size: 0.6rem;
  color: rgba(233, 237, 243, 0.4);
}

.kst-fade-enter-active,
.kst-fade-leave-active {
  transition: opacity 0.18s ease, transform 0.18s ease;
}

.kst-fade-enter-from,
.kst-fade-leave-to {
  opacity: 0;
  transform: translateY(-6px);
}

/* Keyboard focus ring for every interactive HUD control, including the
   teleported panels which do not inherit the root styles. */
.kl-gear:focus-visible,
.kl-recover:focus-visible,
.kl-propose:focus-visible,
.kl-mute:focus-visible,
.kl-music-range:focus-visible,
.kl-music-hint:focus-visible,
.kr-count:focus-visible,
.kb-btn:focus-visible,
.kl-ability:focus-visible,
.krp-btn:focus-visible,
.krm-option:focus-visible,
.krmf-option:focus-visible,
.kduel-option:focus-visible,
.krc-btn:focus-visible,
.kst-close:focus-visible,
.kst-toggle:focus-visible,
.kst-seg-btn:focus-visible,
.kst-range:focus-visible,
.kst-reset:focus-visible {
  outline: 2px solid #ffb066;
  outline-offset: 2px;
}

@media (prefers-reduced-motion: reduce) {
  .kc-number,
  .kru-ready,
  .kmz-dot,
  .kmz-value,
  .kmz-bar-fill,
  .krc-dot {
    animation: none !important;
  }

  .klf-fade-enter-active,
  .klf-fade-leave-active,
  .ki-fade-enter-active,
  .ki-fade-leave-active,
  .kc-fade-enter-active,
  .kc-fade-leave-active,
  .kru-fade-enter-active,
  .kru-fade-leave-active,
  .kmz-fade-enter-active,
  .kmz-fade-leave-active,
  .kb-fade-enter-active,
  .kb-fade-leave-active,
  .krp-fade-enter-active,
  .krp-fade-leave-active,
  .krc-fade-enter-active,
  .krc-fade-leave-active,
  .kab-fade-enter-active,
  .kab-fade-leave-active,
  .kst-fade-enter-active,
  .kst-fade-leave-active,
  .kl-ability,
  .kru-swatch,
  .kb-bar-fill,
  .krc-bar-fill,
  .krc-btn,
  .krp-btn,
  .krmf-option,
  .kduel-option,
  .kl-propose,
  .kl-gear,
  .kl-recover,
  .kl-mute,
  .kl-music-hint,
  .kst-close,
  .kst-toggle,
  .kst-seg-btn,
  .kst-reset,
  .kr-count {
    transition: none !important;
  }
}
</style>
