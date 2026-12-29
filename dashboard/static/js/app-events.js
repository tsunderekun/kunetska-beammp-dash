    // ================= KUNETSKA RACE / EVENTS =================
    let evPoolData = { vanilla: [], mods: [], classes: [] };
    let eventsTracksData = { tracks: [], stats: {}, groups: [] };
    let eventsTracksLoaded = false;
    let eventsTracksInFlight = false;
    let eventsTracksRefreshQueued = false;
    let eventsTracksSig = '';
    let eventsTracksCollapsed = new Set();
    const EV_FALLBACK_CLASSES = [
      {id: 'passenger', label: 'Легковые'},
      {id: 'pickup_van', label: 'Пикапы/фургоны'},
      {id: 'truck', label: 'Грузовики'},
      {id: 'bus', label: 'Автобусы'},
      {id: 'offroad', label: 'Внедорожники'},
      {id: 'other', label: 'Прочее'}
    ];
    const EV_FALLBACK_TRANSMISSIONS = [
      {id: 'automatic', label: 'Автомат'},
      {id: 'manual', label: 'Механика'},
      {id: 'cvt', label: 'Вариатор (CVT)'},
      {id: 'dct', label: 'DCT'},
      {id: 'sequential', label: 'Секвентальная'},
      {id: 'other', label: 'Другая'}
    ];
    let evFilterSaveTimer = null;
    let evPlayersRenderedSig = '';
    let evParticipantsRenderedSig = '';
    // Countdown is a global settings.txt value, not part of race configs.
    // Keep a draft across in-flight saves and external config refreshes.
    let evCountdownLastServer = null;
    let evCountdownDraftSent = null;
    let eventsStatusConfigSig = '';
    const EVENTS_CONFIG_SIG_KEYS = [
      'enabled_mods', 'enabled_vanilla', 'vehicle_classes', 'transmissions',
      'min_power_hp', 'max_power_hp', 'repair_mode', 'race_format', 'reset_limit',
      'powerup_mode', 'powerups_enabled', 'sabotage_target', 'bomzh_filter',
      'balance_enabled', 'dnf_broken', 'free_mech_repair', 'auto_dnf_delay',
      'checkpoints_enabled', 'ready_check_enabled', 'collision_mode', 'collision_both',
      'cut_mode', 'cut_penalty_sec', 'cut_limit', 'drag_mode', 'drag_penalty_sec',
      'drag_limit', 'ring_laps', 'countdown_sec', 'finish_timeout_sec', 'finish_radius',
      'language', 'winter_tires_mode', 'winter_maps', 'tracks_mode', 'tracks_max',
      'tracks_dedupe', 'car_pick_mode', 'missions_enabled'
    ];

    function eventsConfigSignature(cfg) {
      if (!cfg || typeof cfg !== 'object') return '';
      return JSON.stringify(EVENTS_CONFIG_SIG_KEYS.map(key => [key, cfg[key] === undefined ? null : cfg[key]]));
    }

    function setEventsActionsEnabled(enabled) {
      evControlState.poolLoaded = !!enabled;
      applyEventsControlState();
    }

    function updateEventStartLabel() {
      const btn = document.getElementById('ev-start-btn');
      if (!btn) return;
      const format = (document.getElementById('ev-race-format') || {}).value || 'sprint';
      const label = format === 'derby' ? 'Старт дерби' : 'Старт заезда';
      const text = window.ki18n ? window.ki18n.t(label) : label;
      btn.textContent = text;
      btn.title = text;
      applyEventsControlState();
    }

    function startSelectedEventMode(btn) {
      // Derby is a race format now: every launch uses start_race and the
      // server starts the selected format with automatic finish and start.
      return triggerEventAction('start_race', btn);
    }

    function eventsRoleCanOperate() {
      return typeof hasRole === 'function' ? hasRole('operator') : true;
    }

    function setDisabledIfChanged(el, disabled) {
      if (!el) return;
      if (el.dataset && el.dataset.busy === '1') return;
      if (el.disabled !== !!disabled) el.disabled = !!disabled;
    }

    function applyEventsRoleLock() {
      const canOperate = eventsRoleCanOperate();
      ['ev-readonly-banner', 'ev-settings-readonly-banner'].forEach(id => {
        const banner = document.getElementById(id);
        if (banner) banner.hidden = canOperate;
      });
      if (canOperate) return;
      const selector = [
        '#pane-events .ev-action-bar button',
        '#pane-events #ev-save-pool-btn',
        '#pane-events .ev-custom-rules select',
        '#pane-events .ev-custom-rules input',
        '#pane-events .ev-custom-rules textarea',
        '#pane-events .ev-mods-language select',
        '#pane-events .ev-pool-filters select',
        '#pane-events .ev-class-chips input',
        '#pane-events .ev-pool-card input',
        '#pane-events .ev-pool-actions input',
        '#pane-events .ev-pool-actions button',
        '#pane-race-settings .ev-global-settings-card input',
        '#pane-race-settings .ev-global-settings-card select',
        '#pane-race-settings .ev-mods-language select',
        '#pane-race-settings .ev-winter-settings-card input',
        '#pane-race-settings .ev-winter-settings-card select',
        '#pane-race-settings .ev-winter-settings-card textarea',
        '#pane-race-settings .ev-tracks-controls select',
        '#pane-race-settings .ev-tracks-card .ev-track-fav',
        '#pane-race-settings .ev-tracks-card .ev-track-enabled input',
        '#pane-race-settings .ev-tracks-card .ev-track-actions button',
        '#pane-race-settings .ev-tracks-purge button'
      ].join(',');
      document.querySelectorAll(selector).forEach(el => setDisabledIfChanged(el, true));
    }

    function applyEventsControlState() {
      const poolLoaded = evControlState.poolLoaded;
      const online = evControlState.online;
      const poolCount = Number(evControlState.poolCount) || 0;
      const phase = evControlState.phase || 'idle';
      const mode = evControlState.mode || 'race';
      const phaseBusy = phase === 'ready' || phase === 'countdown'
        || phase === 'racing' || phase === 'intermission';
      const saving = evSaveInFlight > 0 || evFilterSaveTimer !== null;
      const canOperate = eventsRoleCanOperate();
      // `null` selection (roster not loaded yet) means "all players" for the
      // plugin, so it must not block the start. An explicit empty selection is
      // different: the server would reject it, so the button is disabled.
      const participantsKnown = evSelectionInitialized;
      const noParticipants = participantsKnown && evPlayers.length > 0
        && evPlayers.every(p => evUnselectedIds.has(String(p.id)));

      const startReady = canOperate && poolLoaded && online && poolCount > 0 && !phaseBusy && !saving && !noParticipants;
      const autoReady = canOperate && poolLoaded && online && poolCount > 0 && !phaseBusy && !saving && !noParticipants;
      const rollReady = canOperate && poolLoaded && online && poolCount > 0 && !phaseBusy && !saving;
      const stopReady = canOperate && online && (phase === 'ready' || phase === 'countdown'
        || phase === 'racing' || phase === 'intermission')
        && (mode === 'race' || mode === 'derby');

      const setControl = (el, disabled, title) => {
        if (!el) return;
        if (el.dataset.busy === '1') {
          if (title !== undefined) el.title = title;
          return;
        }
        const next = !!disabled || !canOperate;
        if (el.disabled !== next) el.disabled = next;
        if (title !== undefined) el.title = title;
      };

      const roleTitle = window.ki18n ? window.ki18n.t('Только просмотр: роль viewer') : 'Только просмотр: роль viewer';
      const startBtn = document.getElementById('ev-start-btn');
      setControl(startBtn, !startReady, canOperate ? (startReady ? 'Запустить выбранный режим' : 'Запуск недоступен') : roleTitle);

      const autoBtn = document.getElementById('ev-auto-btn');
      setControl(autoBtn, !autoReady, canOperate ? (autoReady ? 'Авто-режим: сервер выберет заезд или дерби и рандом-финиш' : 'Авто-режим недоступен') : roleTitle);

      const rollBtn = document.getElementById('ev-roll-car-btn');
      setControl(rollBtn, !rollReady, canOperate ? (rollReady ? 'Выдать случайную машину без запуска заезда' : 'Сначала дождитесь загрузки пула и доступного сервера') : roleTitle);

      const stopBtn = document.getElementById('ev-stop-btn');
      setControl(stopBtn, !stopReady, canOperate ? (stopReady ? 'Остановить текущий заезд или дерби' : 'Нет активного заезда или дерби') : roleTitle);
      if (stopBtn) stopBtn.classList.toggle('is-danger', stopReady);

      const savePool = document.getElementById('ev-save-pool-btn');
      setControl(savePool, !poolLoaded || saving || !canOperate, canOperate ? undefined : roleTitle);

      const hintEl = document.getElementById('ev-start-hint');
      if (hintEl) {
        let hint = '';
        if (!canOperate) hint = window.ki18n ? window.ki18n.t('Только просмотр: роль viewer не может запускать заезды.') : 'Только просмотр: роль viewer не может запускать заезды.';
        else if (!poolLoaded) hint = 'Пул машин загружается.';
        else if (saving) hint = 'Сохранение настроек пула…';
        else if (!online) hint = 'Сервер не в сети — запуск недоступен.';
        else if (poolCount <= 0) hint = allowEmptyPool()
          ? 'Пул пуст — старт без машин потребует подтверждения.'
          : 'В пуле нет машин — отметьте и сохраните хотя бы одну.';
        else if (noParticipants) hint = 'Никто из игроков не выбран — отметьте хотя бы одного или нажмите «Все».';
        else if (participantsKnown && !evPlayersFresh) hint = 'Список игроков устарел — он обновится автоматически перед стартом.';
        else if (phaseBusy) {
          hint = phase === 'ready' ? 'Идёт проверка готовности перед стартом.'
            : phase === 'countdown' ? 'Идёт отсчёт перед стартом.' : 'Заезд уже идёт.';
        }
        if (hintEl.textContent !== hint) hintEl.textContent = hint;
      }
      applyEventsRoleLock();
    }

    function applyRepairModeDependentControls() {
      const modeEl = document.getElementById('ev-repair-mode');
      const cp = document.getElementById('ev-checkpoints');
      if (!modeEl || !cp) return;
      const formatEl = document.getElementById('ev-race-format');
      const ringForced = !!(formatEl && formatEl.value === 'ring');
      const forced = modeEl.value === 'checkpoint' || ringForced;
      if (forced) cp.checked = true;
      cp.disabled = forced;
      const note = document.getElementById('ev-checkpoints-note');
      if (note) {
        if (forced) {
          note.style.display = 'block';
          note.textContent = ringForced
            ? 'Чекпоинты включены автоматически: формат «Кольцо» считает круги по чекпоинтам.'
            : 'Чекпоинты включены автоматически: режим «откинуть до чекпоинта» без них невозможен.';
        } else {
          note.style.display = 'none';
          note.textContent = '';
        }
      }
    }

    function raceFormatNoteText(format) {
      switch (format) {
        case 'drag': return 'Драг: 1/4 мили по прямой дороге, без сфер и бустов. Старт и финиш подбираются автоматически.';
        case 'rally': return 'Ралли: покрытие этапа (гравий или асфальт) и конфигурация машины подбираются друг под друга, чекпоинты включены.';
        case 'ring': return 'Кольцо: замкнутый маршрут по дорожному графу, старт и финиш в одной точке (финиш выбирается автоматически), 2–5 кругов по чекпоинтам. Рандом-старт не используется.';
        case 'derby': return 'Дерби: очки за урон и время, ремонт их снимает. Дерби-сферы включаются автоматически.';
        case 'heat_final': return 'Два этапа: отбор, пауза 10 сек, затем финал для лучших N (не больше 8). Меньше трёх участников — один заезд без финала.';
        default: return 'Обычный заезд по текущим правилам.';
      }
    }

    function updateRaceFormatNote() {
      const select = document.getElementById('ev-race-format');
      const note = document.getElementById('ev-race-format-note');
      const format = select ? select.value : 'sprint';
      if (note) note.textContent = raceFormatNoteText(format);
      updateEventStartLabel();
    }

    function onRaceFormatChange() {
      updateRaceFormatNote();
      applyRepairModeDependentControls();
      saveEventsPool(true);
    }

    function onRepairModeChange() {
      applyRepairModeDependentControls();
      saveEventsPool(true);
    }

    function onFairnessModeChange() {
      const cutModeEl = document.getElementById('ev-cut-mode');
      if (cutModeEl) {
        const cutMode = cutModeEl.value;
        const cutPenalty = document.getElementById('ev-cut-penalty');
        const cutLimit = document.getElementById('ev-cut-limit');
        if (cutPenalty) {
          cutPenalty.disabled = cutMode === 'off';
          cutPenalty.style.opacity = cutMode === 'off' ? '0.55' : '';
        }
        if (cutLimit) {
          const limitOff = cutMode === 'off' || cutMode === 'disq';
          cutLimit.disabled = limitOff;
          cutLimit.style.opacity = limitOff ? '0.55' : '';
        }
      }
      const dragModeEl = document.getElementById('ev-drag-mode');
      if (dragModeEl) {
        const dragMode = dragModeEl.value;
        const dragPenalty = document.getElementById('ev-drag-penalty');
        const dragLimit = document.getElementById('ev-drag-limit');
        if (dragPenalty) {
          dragPenalty.disabled = dragMode === 'off';
          dragPenalty.style.opacity = dragMode === 'off' ? '0.55' : '';
        }
        if (dragLimit) {
          const limitOff = dragMode === 'off' || dragMode === 'disq';
          dragLimit.disabled = limitOff;
          dragLimit.style.opacity = limitOff ? '0.55' : '';
        }
      }
    }

    function renderWinterTiresNote() {
      const note = document.getElementById('ev-winter-tires-note');
      if (!note) return;
      const t = (window.ki18n && typeof window.ki18n.t === 'function')
        ? (text) => window.ki18n.t(text)
        : (text) => text;
      const mapPath = (evPoolData && evPoolData.current_map) ? String(evPoolData.current_map) : '';
      const active = !!(evPoolData && evPoolData.winter_tires_active);
      const mapLabel = mapPath || t('карта не выбрана');
      note.textContent = `${t('Работает в режиме «Авто». Сейчас:')} ${mapLabel} — ${t(active ? 'шины вкл' : 'шины выкл')}.`;
    }
    document.addEventListener('ki18n:change', renderWinterTiresNote);

    function onWinterModeChange() {
      const modeEl = document.getElementById('ev-winter-tires-mode');
      const mapsEl = document.getElementById('ev-winter-maps');
      const field = document.getElementById('ev-winter-maps-field');
      const auto = !modeEl || modeEl.value === 'auto';
      if (mapsEl) {
        mapsEl.disabled = !auto;
        mapsEl.style.opacity = auto ? '' : '0.55';
      }
      if (field) field.style.opacity = auto ? '' : '0.7';
      renderWinterTiresNote();
    }

    // Apply the authoritative config (from GET or the POST response) to the
    // controls, including the sanitised values the server actually saved.
    function applyEventsPoolControls(d) {
      if (!d) return;
      if (Array.isArray(d.vehicle_classes)) evPoolData.vehicle_classes = d.vehicle_classes;
      if (Array.isArray(d.transmissions)) evPoolData.transmissions = d.transmissions;
      const setValue = (id, value) => {
        const el = document.getElementById(id);
        if (el) el.value = String(value);
      };
      const setChecked = (id, value) => {
        const el = document.getElementById(id);
        if (el) el.checked = !!value;
      };
      const setFairnessMode = (id, value) => {
        const el = document.getElementById(id);
        if (!el || value === undefined || value === null) return;
        el.value = ['off', 'penalty', 'disq'].includes(String(value)) ? String(value) : 'penalty';
      };
      const setFairnessInt = (id, value, choices, fallback, range, unit) => {
        const el = document.getElementById(id);
        if (!el || value === undefined || value === null) return;
        let text = String(value).trim();
        if (!choices.includes(text)) {
          const number = Number(text);
          if (Number.isInteger(number) && number >= range[0] && number <= range[1]) {
            text = String(number);
            if (!Array.from(el.options).some(opt => opt.value === text)) {
              const option = document.createElement('option');
              option.value = text;
              option.textContent = unit ? `${text} ${unit}` : text;
              el.appendChild(option);
            }
          } else {
            text = String(fallback);
          }
        }
        el.value = text;
      };
      const repairMode = d.repair_mode || (d.allow_repair ? 'allow' : 'disq');
      const raceFormats = ['sprint', 'drag', 'rally', 'ring', 'derby', 'heat_final'];
      // Unknown persisted values fall back to sprint in the form.
      setValue('ev-race-format', raceFormats.includes(d.race_format) ? d.race_format : 'sprint');
      const ringLapsRaw = Number(d.ring_laps);
      const ringLaps = Number.isInteger(ringLapsRaw) && ringLapsRaw >= 2 && ringLapsRaw <= 5 ? ringLapsRaw : 3;
      setValue('ev-ring-laps', ringLaps);
      updateRaceFormatNote();
      const resetLimit = [0, 1, 2, 3, 5].includes(Number(d.reset_limit)) ? Number(d.reset_limit) : 2;
      setValue('ev-reset-limit', resetLimit);
      setValue('ev-repair-mode', repairMode);
      const powerupRaw = d.powerup_mode || (d.powerups_enabled === false ? 'off' : 'arcade');
      setValue('ev-powerup-mode', ['off', 'arcade', 'hardcore', 'mixed', 'mystery', 'abilities'].includes(powerupRaw) ? powerupRaw : 'arcade');
      const sabotageEl = document.getElementById('ev-sabotage-target');
      if (sabotageEl) sabotageEl.value = (d.sabotage_target === 'random') ? 'random' : 'top_self';
      setChecked('ev-bomzh-filter', d.bomzh_filter !== false);
      setChecked('ev-balance', d.balance_enabled !== false);
      setChecked('ev-dnf-broken', d.dnf_broken !== false);
      setChecked('ev-free-mech-repair', d.free_mech_repair !== false);
      const autoDnfDelay = ['0', '5', '10', '15', 'off'].includes(String(d.auto_dnf_delay))
        ? String(d.auto_dnf_delay) : '10';
      setValue('ev-auto-dnf-delay', autoDnfDelay);
      setChecked('ev-checkpoints', !!d.checkpoints_enabled);
      // Ready-check is global too: a partial config without the field must
      // not reset the checkbox.
      if ('ready_check_enabled' in d && d.ready_check_enabled !== undefined
          && d.ready_check_enabled !== null) {
        setChecked('ev-ready-check', !!d.ready_check_enabled);
      }
      setValue('ev-collision-mode', d.collision_mode || 'off');
      setChecked('ev-collision-both', d.collision_both !== false);
      // Never reset the global countdown when a partial preset config omits it.
      const countdownEl = document.getElementById('ev-countdown-sec');
      if (countdownEl && d.countdown_sec !== undefined && d.countdown_sec !== null) {
        const nextCountdown = String(d.countdown_sec || 10);
        const sent = evCountdownDraftSent;
        if (sent !== null) evCountdownDraftSent = null;
        const hasDraft = evCountdownLastServer !== null
          && countdownEl.value !== evCountdownLastServer
          && !(sent !== null && countdownEl.value === sent);
        if (!hasDraft) {
          if (countdownEl.value !== nextCountdown) countdownEl.value = nextCountdown;
          evCountdownLastServer = nextCountdown;
        } else if (countdownEl.value === nextCountdown) {
          evCountdownLastServer = nextCountdown;
        }
      }
      setValue('ev-finish-timeout', d.finish_timeout_sec || 45);
      setValue('ev-finish-radius', d.finish_radius || 15);
      if (d.language !== undefined && d.language !== null) {
        setValue('ev-language', d.language === 'ru' ? 'ru' : 'en');
      }
      setValue('ev-min-power', d.min_power_hp || 0);
      setValue('ev-max-power', d.max_power_hp || 0);
      if (d.winter_tires_mode !== undefined) {
        const winterMode = ['auto', 'on', 'off'].includes(d.winter_tires_mode) ? d.winter_tires_mode : 'auto';
        setValue('ev-winter-tires-mode', winterMode);
      }
      if (d.winter_maps !== undefined) {
        const winterMapsEl = document.getElementById('ev-winter-maps');
        if (winterMapsEl) {
          winterMapsEl.value = Array.isArray(d.winter_maps)
            ? d.winter_maps.join('\n')
            : String(d.winter_maps || '');
        }
      }
      if (d.current_map !== undefined) evPoolData.current_map = d.current_map;
      if (d.winter_tires_active !== undefined) evPoolData.winter_tires_active = !!d.winter_tires_active;
      if (d.tracks_mode !== undefined) {
        const trackMode = ['library', 'generate'].includes(d.tracks_mode)
          ? d.tracks_mode
          : 'library';
        setValue('ev-tracks-mode', trackMode);
      }
      if (d.tracks_max !== undefined) {
        setFairnessInt('ev-tracks-max', d.tracks_max, ['10', '25', '50', '75', '100'], 25, [10, 100], '');
      }
      // Car choice is global too: a partial config without the field must not
      // reset the selector, and unknown values fall back to random.
      if (d.car_pick_mode !== undefined && d.car_pick_mode !== null) {
        const carPickEl = document.getElementById('ev-car-pick-mode');
        if (carPickEl) {
          carPickEl.value = ['random', 'player', 'vote'].includes(d.car_pick_mode)
            ? d.car_pick_mode : 'random';
        }
      }
      if (d.missions_enabled !== undefined && d.missions_enabled !== null) {
        setChecked('ev-missions-enabled', d.missions_enabled !== false);
      }
      setFairnessMode('ev-cut-mode', d.cut_mode);
      setFairnessInt('ev-cut-penalty', d.cut_penalty_sec, ['5', '10', '15', '20'], 10, [5, 60], 'сек');
      setFairnessInt('ev-cut-limit', d.cut_limit, ['0', '1', '2', '3', '5'], 3, [0, 10], '');
      setFairnessMode('ev-drag-mode', d.drag_mode);
      setFairnessInt('ev-drag-penalty', d.drag_penalty_sec, ['10', '20', '30', '45'], 20, [5, 120], 'сек');
      setFairnessInt('ev-drag-limit', d.drag_limit, ['0', '1', '2', '3', '5'], 3, [0, 10], '');
      onFairnessModeChange();
      onWinterModeChange();
      applyRepairModeDependentControls();
    }

    function applyRacePresetFormConfig(cfg) {
      if (!cfg) return;
      applyEventsPoolControls(cfg);
      if (Array.isArray(cfg.vehicle_classes)) renderPoolClassChips();
      if (Array.isArray(cfg.transmissions)) renderPoolTransmissionChips();
      applyPoolClassFilter();
      if (cfg.min_power_hp !== undefined) document.getElementById('ev-min-power').value = String(cfg.min_power_hp);
      if (cfg.max_power_hp !== undefined) document.getElementById('ev-max-power').value = String(cfg.max_power_hp);
      updatePoolCounter();
      // The preset was already persisted by the server; mirror its config in
      // the form and reload the server projection instead of saving twice.
      if (evPoolData) evPoolData.revision = undefined;
      fetchEventsPool();
    }
    window.applyRacePresetFormConfig = applyRacePresetFormConfig;

    // Keep the form in step with a config applied outside this tab (proposal
    // watcher or calendar). Never replace what the user is editing right now.
    function applyExternalEventsConfig(cfg) {
      if (!cfg || typeof cfg !== 'object') return;
      const active = document.activeElement;
      const activePane = active && active.closest
        ? (active.closest('#pane-events') || active.closest('#pane-race-settings'))
        : null;
      let preserve = null;
      if (active && active.id && activePane
          && (active.tagName === 'INPUT' || active.tagName === 'SELECT' || active.tagName === 'TEXTAREA')) {
        preserve = {
          id: active.id,
          value: active.value,
          checked: active.checked,
          start: active.selectionStart,
          end: active.selectionEnd
        };
      }
      applyEventsPoolControls(cfg);
      if (Array.isArray(cfg.vehicle_classes)) {
        const classes = new Set(cfg.vehicle_classes.map(String));
        document.querySelectorAll('.ev-class-chk').forEach(chk => {
          const on = classes.has(String(chk.getAttribute('data-class')));
          chk.checked = on;
          const chip = chk.closest('.ev-class-chip');
          if (chip) chip.classList.toggle('is-on', on);
        });
      }
      if (Array.isArray(cfg.transmissions)) {
        const transmissions = new Set(cfg.transmissions.map(String));
        document.querySelectorAll('.ev-trans-chk').forEach(chk => {
          const on = transmissions.has(String(chk.getAttribute('data-transmission')));
          chk.checked = on;
          const chip = chk.closest('.ev-class-chip');
          if (chip) chip.classList.toggle('is-on', on);
        });
      }
      if (Array.isArray(cfg.enabled_mods)) {
        const enabled = new Set(cfg.enabled_mods.map(String));
        if (Array.isArray(evPoolData.mods)) {
          evPoolData.mods.forEach(m => { m.enabled = enabled.has(String(m.id)); });
        }
        document.querySelectorAll('.ev-mod-chk').forEach(chk => {
          chk.checked = enabled.has(String(chk.getAttribute('data-id')));
        });
      }
      if (Array.isArray(cfg.enabled_vanilla)) {
        const enabled = new Set(cfg.enabled_vanilla.map(String));
        if (Array.isArray(evPoolData.vanilla)) {
          evPoolData.vanilla.forEach(v => { v.enabled = enabled.has(String(v.model)); });
        }
        document.querySelectorAll('.ev-van-chk').forEach(chk => {
          chk.checked = enabled.has(String(chk.getAttribute('data-model')));
        });
      }
      applyPoolClassFilter();
      updatePoolCounter();
      if (preserve) {
        const el = document.getElementById(preserve.id);
        if (el) {
          if (el.type === 'checkbox' || el.type === 'radio') el.checked = preserve.checked;
          else el.value = preserve.value;
          try {
            if (typeof preserve.start === 'number' && el.type !== 'checkbox'
                && typeof el.setSelectionRange === 'function') {
              el.setSelectionRange(preserve.start, preserve.end);
            }
          } catch (e) { /* some input types do not support selection ranges */ }
        }
      }
    }

    function renderPoolDataWarnings(d) {
      const el = document.getElementById('ev-data-warning');
      if (!el) return;
      const warnings = []
        .concat(Array.isArray(d && d.warnings) ? d.warnings : [])
        .concat(Array.isArray(d && d.data_warnings) ? d.data_warnings : []);
      if (warnings.length) {
        el.style.display = 'block';
        el.textContent = warnings.join(' ');
      } else {
        el.style.display = 'none';
        el.textContent = '';
      }
    }

    async function fetchEventsPool() {
      try {
        const d = await api('/api/events/pool');
        evPoolData = d;
        applyEventsPoolControls(d);
        renderPoolClassChips();
        renderPoolTransmissionChips();
        renderEventsPool();
        renderPoolPowerNote(d.pool_stats);
        renderPoolTransmissionNote(d.pool_stats);
        renderPoolDataWarnings(d);
        eventsPoolLoaded = true;
        const poolStats = d.pool_stats || {};
        evControlState.poolCount = Number(poolStats.active_count);
        if (!Number.isFinite(evControlState.poolCount)) {
          evControlState.poolCount = (d.mods || []).filter(m => m.enabled).length
            + (d.vanilla || []).filter(v => v.enabled).length;
        }
        setEventsActionsEnabled(true);
      } catch (e) {
        if (!eventsPoolLoaded) setEventsActionsEnabled(false);
        console.error(e);
        toast(`Не удалось загрузить пул машин: ${e.message}`, 'error');
      }
    }

    const EV_TRACK_FORMAT_LABELS = {
      sprint: 'Спринт', rally: 'Ралли', drag: 'Драг', ring: 'Кольцо', heat_final: 'Хит + финал'
    };
    const EV_TRACK_SURFACE_LABELS = {
      asphalt: 'Асфальт', gravel: 'Гравий', mixed: 'Смешанное', dirt: 'Грунт', snow: 'Снег'
    };
    function evTrackTr(text) {
      return window.ki18n ? window.ki18n.t(text) : text;
    }
    function evTrackCanOperate() {
      return typeof hasRole === 'function' && hasRole('operator');
    }
    function trackBucketKey(t) {
      const fmt = String((t && t.format) || '').toLowerCase();
      if (fmt === 'rally') {
        const surface = String((t && t.surface) || 'asphalt').toLowerCase() || 'asphalt';
        return 'rally:' + surface;
      }
      return fmt;
    }
    function eventsTracksSignature(d) {
      const data = d || {};
      const tracks = Array.isArray(data.tracks) ? data.tracks : [];
      const stats = data.stats || {};
      const groups = Array.isArray(data.groups) ? data.groups : [];
      return JSON.stringify({
        map_path: data.map_path || '',
        pending: data.pending !== undefined ? data.pending : (stats.pending || 0),
        stats: stats,
        groups: groups,
        tracks: tracks
      });
    }
    async function fetchEventsTracks(silent) {
      if (eventsTracksInFlight) {
        eventsTracksRefreshQueued = true;
        return;
      }
      eventsTracksInFlight = true;
      try {
        const d = await api('/api/events/tracks');
        const next = d || { tracks: [], stats: {} };
        eventsTracksLoaded = true;
        const sig = eventsTracksSignature(next);
        if (sig !== eventsTracksSig) {
          eventsTracksData = next;
          eventsTracksSig = sig;
          renderEventsTracks();
        }
      } catch (e) {
        if (!silent) toast(`Не удалось загрузить трассы: ${e.message}`, 'error');
        if (!eventsTracksLoaded) renderEventsTracks();
      } finally {
        eventsTracksInFlight = false;
        if (eventsTracksRefreshQueued) {
          eventsTracksRefreshQueued = false;
          fetchEventsTracks(true);
        }
      }
    }
    function toggleEventTrackGroup(key) {
      if (!key) return;
      const collapsed = !eventsTracksCollapsed.has(key);
      if (collapsed) eventsTracksCollapsed.add(key); else eventsTracksCollapsed.delete(key);
      const box = document.getElementById('ev-tracks-list');
      if (!box) return;
      box.querySelectorAll('[data-group-key]').forEach(el => {
        if (el.getAttribute('data-group-key') !== key) return;
        el.classList.toggle('is-collapsed', collapsed);
        const btn = el.querySelector('.ev-track-group-head');
        const arrow = el.querySelector('.ev-track-group-arrow');
        if (btn) {
          btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
          btn.title = evTrackTr(collapsed ? 'Развернуть группу' : 'Свернуть группу');
        }
        if (arrow) arrow.textContent = collapsed ? '▸' : '▾';
      });
    }
    function renderEventsTracks() {
      const d = eventsTracksData || {};
      const tracks = Array.isArray(d.tracks) ? d.tracks : [];
      const stats = d.stats || {};
      const mapEl = document.getElementById('ev-tracks-map');
      if (mapEl) {
        const mapPath = d.map_path || '';
        let mapLabel = '—';
        if (mapPath) {
          const parts = mapPath.split('/').filter(Boolean);
          mapLabel = parts.length >= 2 ? parts[parts.length - 2] : mapPath;
        }
        mapEl.textContent = mapLabel;
        mapEl.title = mapPath;
      }
      const countEl = document.getElementById('ev-tracks-count');
      if (countEl) countEl.textContent = String(stats.total !== undefined ? stats.total : tracks.length);
      const hiddenEl = document.getElementById('ev-tracks-hidden');
      const hiddenWrap = document.getElementById('ev-tracks-hidden-wrap');
      const hiddenCount = stats.hidden !== undefined
        ? Number(stats.hidden) || 0
        : tracks.filter(t => t.active === false || t.hidden_by_limit).length;
      if (hiddenEl) hiddenEl.textContent = String(hiddenCount);
      if (hiddenWrap) hiddenWrap.hidden = hiddenCount <= 0;
      const pendingEl = document.getElementById('ev-tracks-pending');
      if (pendingEl) pendingEl.textContent = String(d.pending !== undefined ? d.pending : (stats.pending || 0));
      const foldMeta = document.getElementById('ev-tracks-fold-meta');
      if (foldMeta) {
        const totalLabel = evTrackTr('Трасс:') + ' ' + (stats.total !== undefined ? stats.total : tracks.length);
        const groupBits = (Array.isArray(d.groups) ? d.groups : []).slice(0, 4).map(g => {
          const label = evTrackTr(EV_TRACK_FORMAT_LABELS[g.format] || g.format || '');
          return (label ? label + ' ' : '') + (Number(g.active) || 0) + '/' + (Number(g.limit) || 0);
        });
        foldMeta.textContent = [totalLabel].concat(groupBits).join(' · ');
      }
      const box = document.getElementById('ev-tracks-list');
      if (!box) return;
      if (!eventsTracksLoaded) {
        box.innerHTML = '<div class="ev-tracks-error" role="alert">' +
          '<span>' + escapeHtml(evTrackTr('Не удалось загрузить трассы')) + '</span>' +
          '<button type="button" class="btn btn-sm" onclick="fetchEventsTracks(false)">' +
          escapeHtml(evTrackTr('Повторить')) + '</button></div>';
        return;
      }
      if (!tracks.length) {
        box.innerHTML = '<div class="ev-tracks-empty">' + escapeHtml(evTrackTr('Трасс пока нет — новая трасса появится после первого заезда.')) + '</div>';
        return;
      }
      const canOp = evTrackCanOperate();
      const favTitle = evTrackTr('Избранное');
      const manualTitle = evTrackTr('Ручная');
      const runTitle = evTrackTr('Запустить эту трассу');
      const runDisabledTitle = evTrackTr('Трасса выключена');
      const runHiddenTitle = evTrackTr('Трасса скрыта лимитом');
      const delTitle = evTrackTr('Удалить трассу');
      const hiddenLabel = evTrackTr('Скрыто лимитом:');
      const hiddenHint = evTrackTr('Вернутся при увеличении лимита; из базы не удаляются.');
      const collapseTitle = evTrackTr('Свернуть группу');
      const expandTitle = evTrackTr('Развернуть группу');
      const playIcon = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true" focusable="false"><path d="M4.5 2.5v11l9-5.5z" fill="currentColor"/></svg>';
      const deleteIcon = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true" focusable="false"><path d="M4 4l8 8M12 4l-8 8" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>';
      const surfaceFor = t => String((t && t.surface) || 'asphalt').toLowerCase() || 'asphalt';
      const trackRowHtml = t => {
        const trackId = Number(t.id);
        const fmtKey = EV_TRACK_FORMAT_LABELS[t.format] || t.format || '';
        const fmt = evTrackTr(fmtKey);
        const surfKey = EV_TRACK_SURFACE_LABELS[surfaceFor(t)] || surfaceFor(t);
        const surf = evTrackTr(surfKey);
        const length = Math.round((Number(t.length) || 0) * 10) / 10;
        const name = t.name || (fmt + ' · ' + Math.round(length) + ' м');
        const isManual = String(t.source || '') === 'manual';
        const pinned = !!t.favorite || isManual;
        const playDisabled = !t.enabled || t.active === false || !!t.hidden_by_limit;
        const playTitle = !t.enabled ? runDisabledTitle
          : (t.active === false || t.hidden_by_limit) ? runHiddenTitle : runTitle;
        const ratingVotes = Math.max(0, Number(t.rating_votes) || 0);
        const ratingPercent = (t.rating_percent === null || t.rating_percent === undefined)
          ? null : Number(t.rating_percent);
        const ratingNew = !!t.rating_new;
        const ratingText = ratingVotes > 0 && ratingPercent !== null && Number.isFinite(ratingPercent)
          ? evTrackTr('{percent}% · {count} голосов').replace('{percent}', String(ratingPercent)).replace('{count}', String(ratingVotes))
          : evTrackTr('Оценок пока нет');
        const ratingNewTitle = evTrackTr('Обкатка');
        const favButton = canOp
          ? `<button class="ev-track-fav ${t.favorite ? 'is-on' : ''}" type="button" aria-pressed="${t.favorite ? 'true' : 'false'}" title="${escapeHtml(favTitle)}" onclick="setEventTrackFavorite(${trackId}, ${t.favorite ? 'false' : 'true'})">${t.favorite ? '★' : '☆'}</button>`
          : `<span class="ev-track-fav ${t.favorite ? 'is-on' : ''}" title="${escapeHtml(favTitle)}">${t.favorite ? '★' : '☆'}</span>`;
        const actions = canOp
          ? `<label class="ev-check ev-track-enabled" title="${escapeHtml(evTrackTr('Вкл'))}"><input type="checkbox" class="custom-check" ${t.enabled ? 'checked' : ''} onchange="setEventTrackEnabled(${trackId}, this.checked)"><span>${escapeHtml(evTrackTr('Вкл'))}</span></label><button class="ev-track-icon-btn ev-track-play" type="button" data-track-action="run" aria-label="${escapeHtml(playTitle)}" title="${escapeHtml(playTitle)}" ${playDisabled ? 'disabled ' : ''}onclick="runEventTrack(${trackId}, this)">${playIcon}</button><button class="ev-track-icon-btn ev-track-delete" type="button" data-track-action="delete" aria-label="${escapeHtml(delTitle)}" title="${escapeHtml(delTitle)}" onclick="deleteEventTrack(${trackId}, this)">${deleteIcon}</button>`
          : '';
        return `<div class="ev-track-row ${t.enabled ? '' : 'is-disabled'} ${pinned ? 'is-pinned' : ''}" data-track-id="${Number(t.id)}">
          ${favButton}
          <div class="ev-track-main">
            <div class="ev-track-title"><strong>${escapeHtml(name)}</strong><span class="ev-track-badge">${escapeHtml(fmt)}</span>${t.favorite ? `<span class="ev-track-badge ev-track-badge--fav">${escapeHtml(favTitle)}</span>` : ''}${isManual ? `<span class="ev-track-badge ev-track-badge--manual">${escapeHtml(manualTitle)}</span>` : ''}${ratingNew ? `<span class="ev-track-badge ev-track-badge--new">${escapeHtml(ratingNewTitle)}</span>` : ''}</div>
            <div class="ev-track-meta">
              <span>${escapeHtml(evTrackTr('Формат:'))} ${escapeHtml(fmt)}</span>
              <span>${escapeHtml(evTrackTr('Покрытие:'))} ${escapeHtml(surf)}</span>
              <span>${escapeHtml(evTrackTr('Длина:'))} ${escapeHtml(String(length))} м</span>
              <span>${escapeHtml(evTrackTr('Использовано:'))} ${Number(t.times_used) || 0}</span>
              <span>${escapeHtml(evTrackTr('Копий:'))} ${Number(t.seen_count) || 0}</span>
              <span class="ev-track-rating">${escapeHtml(ratingText)}</span>
            </div>
          </div>
          <div class="ev-track-actions">${actions}</div>
        </div>`;
      };
      const hiddenNoteHtml = g => {
        const hidden = Number(g && g.hidden) || 0;
        if (hidden <= 0) return '';
        return `<div class="ev-track-hidden-note">${escapeHtml(hiddenLabel)} <strong>${hidden}</strong>. ${escapeHtml(hiddenHint)}</div>`;
      };
      const sortTracks = (a, b) => {
        const pa = (a.favorite || String(a.source || '') === 'manual') ? 0 : 1;
        const pb = (b.favorite || String(b.source || '') === 'manual') ? 0 : 1;
        if (pa !== pb) return pa - pb;
        const ea = a.enabled ? 0 : 1;
        const eb = b.enabled ? 0 : 1;
        if (ea !== eb) return ea - eb;
        const la = Number(a.last_used_at) || 0;
        const lb = Number(b.last_used_at) || 0;
        if (la !== lb) return lb - la;
        const ua = Number(a.times_used) || 0;
        const ub = Number(b.times_used) || 0;
        if (ua !== ub) return ub - ua;
        return Number(a.id) - Number(b.id);
      };
      let groups = Array.isArray(d.groups) && d.groups.length ? d.groups.slice() : [];
      if (!groups.length) {
        const byKey = {};
        tracks.forEach(t => {
          const key = trackBucketKey(t);
          if (!byKey[key]) {
            byKey[key] = {
              key: key,
              format: String(t.format || '').toLowerCase(),
              surface: String(t.format || '').toLowerCase() === 'rally' ? surfaceFor(t) : '',
              active: 0, count: 0, limit: Number(d.max) || 25, hidden: 0
            };
          }
          byKey[key].count += 1;
          if (t.active !== false && !t.hidden_by_limit) byKey[key].active += 1;
        });
        groups = Object.keys(byKey).map(k => {
          const g = byKey[k];
          g.hidden = Math.max(0, g.count - g.active);
          return g;
        });
      }
      const groupHtml = (g, isSubgroup) => {
        const key = g.key || trackBucketKey({format: g.format, surface: g.surface});
        const collapsed = eventsTracksCollapsed.has(key);
        const activeRows = tracks
          .filter(t => trackBucketKey(t) === key && t.active !== false && !t.hidden_by_limit)
          .sort(sortTracks)
          .map(trackRowHtml)
          .join('');
        const activeCount = g.active !== undefined ? Number(g.active) || 0 : 0;
        const limit = Number(g.limit) || Number(d.max) || 25;
        const fmtLabel = evTrackTr(EV_TRACK_FORMAT_LABELS[g.format] || g.format || '');
        const title = isSubgroup
          ? evTrackTr(EV_TRACK_SURFACE_LABELS[g.surface] || g.surface || '')
          : fmtLabel;
        return `<section class="ev-track-group ${isSubgroup ? 'ev-track-subgroup' : ''} ${collapsed ? 'is-collapsed' : ''}" data-group-key="${escapeHtml(key)}">
          <button class="ev-track-group-head" type="button" aria-expanded="${collapsed ? 'false' : 'true'}" title="${escapeHtml(collapsed ? expandTitle : collapseTitle)}" onclick="toggleEventTrackGroup(this.closest('[data-group-key]').getAttribute('data-group-key'))">
            <span class="ev-track-group-arrow" aria-hidden="true">${collapsed ? '▸' : '▾'}</span>
            <span class="ev-track-group-name">${escapeHtml(title)}</span>
            <span class="ev-track-group-count">${activeCount}/${limit}</span>
          </button>
          <div class="ev-track-group-body">
            <div class="ev-track-group-rows">${activeRows}</div>
            ${hiddenNoteHtml(g)}
          </div>
        </section>`;
      };
      const html = [];
      let rallyDone = false;
      groups.forEach(g => {
        if (g.format === 'rally') {
          if (rallyDone) return;
          rallyDone = true;
          const subgroups = groups.filter(x => x.format === 'rally');
          const collapsed = eventsTracksCollapsed.has('rally');
          const totalActive = subgroups.reduce((sum, x) => sum + (Number(x.active) || 0), 0);
          html.push(`<section class="ev-track-group ev-track-group--rally ${collapsed ? 'is-collapsed' : ''}" data-group-key="rally">
            <button class="ev-track-group-head" type="button" aria-expanded="${collapsed ? 'false' : 'true'}" title="${escapeHtml(collapsed ? expandTitle : collapseTitle)}" onclick="toggleEventTrackGroup('rally')">
              <span class="ev-track-group-arrow" aria-hidden="true">${collapsed ? '▸' : '▾'}</span>
              <span class="ev-track-group-name">${escapeHtml(evTrackTr(EV_TRACK_FORMAT_LABELS.rally))}</span>
              <span class="ev-track-group-count">${totalActive}</span>
            </button>
            <div class="ev-track-group-body">
              <div class="ev-track-subgroups">${subgroups.map(x => groupHtml(x, true)).join('')}</div>
            </div>
          </section>`);
          return;
        }
        html.push(groupHtml(g, false));
      });
      const scrollTop = box.scrollTop;
      box.innerHTML = html.join('');
      box.scrollTop = scrollTop;
    }
    async function onTrackSettingsChange() {
      const saved = await saveEventsPool(true);
      if (saved) fetchEventsTracks(true);
    }
    async function setEventTrackFavorite(id, favorite) {
      try {
        const d = await api(`/api/events/tracks/${id}/favorite`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({favorite: !!favorite})
        });
        if (d && d.track && Array.isArray(eventsTracksData.tracks)) {
          const index = eventsTracksData.tracks.findIndex(t => Number(t.id) === Number(id));
          if (index >= 0) eventsTracksData.tracks[index] = d.track;
        }
        await fetchEventsTracks(true);
      } catch (e) {
        toast(`Не удалось изменить трассу: ${e.message}`, 'error');
      }
    }
    async function setEventTrackEnabled(id, enabled) {
      try {
        const d = await api(`/api/events/tracks/${id}/enabled`, {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({enabled: !!enabled})
        });
        if (d && d.track && Array.isArray(eventsTracksData.tracks)) {
          const index = eventsTracksData.tracks.findIndex(t => Number(t.id) === Number(id));
          if (index >= 0) eventsTracksData.tracks[index] = d.track;
        }
        await fetchEventsTracks(true);
      } catch (e) {
        toast(`Не удалось изменить трассу: ${e.message}`, 'error');
        fetchEventsTracks(true);
      }
    }
    async function runEventTrack(id, btn) {
      try {
        await withBusy(btn, async () => {
          await api(`/api/events/tracks/${id}/run`, {method: 'POST'});
          toast(evTrackTr('Команда запуска трассы отправлена'), 'success');
          await fetchEventsTracks(true);
          if (typeof fetchEventsStatus === 'function') setTimeout(fetchEventsStatus, 600);
        });
      } catch (e) {
        toast(`${evTrackTr('Не удалось запустить трассу')}: ${e.message}`, 'error');
      }
    }
    window.runEventTrack = runEventTrack;
    async function deleteEventTrack(id, btn) {
      if (!(await uiConfirm(evTrackTr('Удалить трассу?'), { title: evTrackTr('Удалить трассу'), okLabel: evTrackTr('Удалить'), tone: 'danger' }))) return;
      try {
        await withBusy(btn, async () => {
          await api(`/api/events/tracks/${id}`, {method: 'DELETE'});
          await fetchEventsTracks(true);
        });
      } catch (e) {
        toast(`Не удалось удалить трассу: ${e.message}`, 'error');
      }
    }
    window.deleteEventTrack = deleteEventTrack;
    async function purgeEventTracks(scope, btn) {
      const message = scope === 'all'
        ? 'Очистить все трассы? Это действие нельзя отменить.'
        : 'Очистить трассы этой карты?';
      if (!(await uiConfirm(evTrackTr(message), { title: evTrackTr('Очистить трассы'), okLabel: evTrackTr('Очистить'), tone: 'danger' }))) return;
      try {
        await withBusy(btn, async () => {
          await api('/api/events/tracks/purge', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({scope})
          });
          await fetchEventsTracks(true);
        });
      } catch (e) {
        toast(`Не удалось очистить трассы: ${e.message}`, 'error');
      }
    }

    function renderPoolClassChips() {
      const box = document.getElementById('ev-class-chips');
      if (!box) return;
      const classes = (evPoolData.classes && evPoolData.classes.length)
        ? evPoolData.classes
        : EV_FALLBACK_CLASSES;
      const selected = new Set(
        Array.isArray(evPoolData.vehicle_classes)
          ? evPoolData.vehicle_classes
          : classes.map(c => c.id)
      );
      box.innerHTML = classes.map(c => `
        <label class="ev-class-chip ${selected.has(c.id) ? 'is-on' : ''}">
          <input type="checkbox" class="ev-class-chk" data-class="${escapeHtml(c.id)}"
                 ${selected.has(c.id) ? 'checked' : ''} onchange="onPoolClassFilterChange(this)">
          <span>${escapeHtml(c.label)}</span>
        </label>
      `).join('');
    }

    function selectedPoolClasses() {
      const chips = document.querySelectorAll('.ev-class-chk');
      if (!chips.length) return null; // not rendered yet -> no mask
      return new Set(Array.from(chips)
        .filter(chk => chk.checked)
        .map(chk => chk.getAttribute('data-class')));
    }

    function poolCardClass(card) {
      return (card && card.getAttribute('data-vehicle-class')) || 'other';
    }

    function applyPoolClassFilter() {
      const selected = selectedPoolClasses();
      document.querySelectorAll('.ev-pool-card').forEach(card => {
        const off = !!selected && !selected.has(poolCardClass(card));
        card.classList.toggle('is-class-off', off);
        const chk = card.querySelector('input[type="checkbox"]');
        if (chk) chk.disabled = off;
      });
    }

    function onPoolClassFilterChange(el) {
      if (el && el.closest) {
        const chip = el.closest('.ev-class-chip');
        if (chip) chip.classList.toggle('is-on', el.checked);
      }
      applyPoolClassFilter();
      updatePoolCounter();
      clearTimeout(evFilterSaveTimer);
      evFilterSaveTimer = setTimeout(() => { evFilterSaveTimer = null; saveEventsPool(true); }, 300);
    }

    function renderPoolTransmissionChips() {
      const box = document.getElementById('ev-trans-chips');
      if (!box) return;
      const options = (evPoolData.transmission_options && evPoolData.transmission_options.length)
        ? evPoolData.transmission_options
        : EV_FALLBACK_TRANSMISSIONS;
      const selected = new Set(
        Array.isArray(evPoolData.transmissions)
          ? evPoolData.transmissions
          : options.map(t => t.id)
      );
      box.innerHTML = options.map(t => `
        <label class="ev-class-chip ${selected.has(t.id) ? 'is-on' : ''}">
          <input type="checkbox" class="ev-trans-chk" data-transmission="${escapeHtml(t.id)}"
                 ${selected.has(t.id) ? 'checked' : ''} onchange="onPoolTransmissionFilterChange(this)">
          <span>${escapeHtml(t.label)}</span>
        </label>
      `).join('');
    }

    function selectedPoolTransmissions() {
      const chips = document.querySelectorAll('.ev-trans-chk');
      if (!chips.length) return null; // not rendered yet -> no mask
      return new Set(Array.from(chips)
        .filter(chk => chk.checked)
        .map(chk => chk.getAttribute('data-transmission')));
    }

    function onPoolTransmissionFilterChange(el) {
      if (el && el.closest) {
        const chip = el.closest('.ev-class-chip');
        if (chip) chip.classList.toggle('is-on', el.checked);
      }
      clearTimeout(evFilterSaveTimer);
      evFilterSaveTimer = setTimeout(() => { evFilterSaveTimer = null; saveEventsPool(true); }, 300);
    }

    function renderPoolTransmissionNote(stats) {
      const el = document.getElementById('ev-transmission-note');
      if (!el) return;
      const options = (evPoolData.transmission_options && evPoolData.transmission_options.length)
        ? evPoolData.transmission_options
        : EV_FALLBACK_TRANSMISSIONS;
      const selected = selectedPoolTransmissions();
      const allIds = options.map(t => t.id);
      const active = !!selected && allIds.some(id => !selected.has(id));
      if (!active) {
        el.textContent = 'Фильтр по коробке передач выключен. Моды без данных о коробке передач не фильтруются.';
        return;
      }
      const tr = text => window.ki18n ? window.ki18n.t(text) : text;
      const labels = options.filter(t => selected.has(t.id)).map(t => tr(t.label));
      const s = stats || evPoolData.pool_stats || {};
      const parts = [
        tr('Коробка передач: {value}.').replace('{value}', labels.length ? labels.join(', ') : tr('ничего не выбрано'))
      ];
      if (s.skipped_transmission_configs !== undefined) {
        parts.push(tr('Отфильтровано конфигов: {value}.').replace('{value}', Number(s.skipped_transmission_configs) || 0));
      }
      if (s.unknown_transmission_configs !== undefined) {
        parts.push(tr('Без данных о коробке передач сохранено: {value}.').replace('{value}', Number(s.unknown_transmission_configs) || 0));
      }
      parts.push(tr('Моды без данных о коробке передач не фильтруются.'));
      el.textContent = parts.join(' ');
    }

    function renderPoolPowerNote(stats) {
      const el = document.getElementById('ev-power-note');
      if (!el) return;
      const limit = parseInt((document.getElementById('ev-max-power') || {}).value || '0', 10) || 0;
      const minLimit = parseInt((document.getElementById('ev-min-power') || {}).value || '0', 10) || 0;
      if (!limit && !minLimit) {
        el.textContent = 'Фильтр мощности выключен — в пул попадают все выбранные машины.';
        return;
      }
      const window = (minLimit && limit)
        ? `от ${minLimit} до ${limit}`
        : (minLimit ? `от ${minLimit}` : `до ${limit}`);
      const s = stats || evPoolData.pool_stats || {};
      const parts = [
        `Фильтр мощности ${window} л.с. Используются данные BeamNG из info_<config>.json (Power в PS → л.с.) для стоковых машин и модов, где эти файлы есть.`
      ];
      if (s.filtered_configs !== undefined) {
        parts.push(`Отфильтровано конфигов: ${Number(s.filtered_configs) || 0}.`);
      }
      if (minLimit) {
        if (s.unknown_power_skipped !== undefined) {
          parts.push(`Без данных о мощности исключено: ${Number(s.unknown_power_skipped) || 0}.`);
        }
        parts.push('Для минимума мощность должна быть известна.');
      } else {
        if (s.unknown_power_configs !== undefined) {
          parts.push(`Без данных о мощности сохранено: ${Number(s.unknown_power_configs) || 0}.`);
        }
        parts.push('Моды без info-файлов не фильтруются — для них мощность неизвестна.');
      }
      el.textContent = parts.join(' ');
    }

    // Power classes follow the Forza-style D/C/B/A/S1/S2/X ladder, mapped to
    // horsepower. Keep these thresholds in sync with the client Lua intro.
    function powerClassOf(maxHp) {
      const max = Number(maxHp);
      if (!Number.isFinite(max) || max <= 0) return { key: 'unknown', label: '?' };
      if (max <= 100) return { key: 'd', label: 'D' };
      if (max <= 200) return { key: 'c', label: 'C' };
      if (max <= 300) return { key: 'b', label: 'B' };
      if (max <= 500) return { key: 'a', label: 'A' };
      if (max <= 700) return { key: 's1', label: 'S1' };
      if (max <= 900) return { key: 's2', label: 'S2' };
      return { key: 'x', label: 'X' };
    }

    function powerRangeText(minHp, maxHp) {
      const max = Number(maxHp);
      if (!Number.isFinite(max) || max <= 0) return '';
      const min = Number(minHp);
      if (Number.isFinite(min) && min > 0 && Math.round(min) !== Math.round(max)) {
        return (window.ki18n ? window.ki18n.t('{value} л.с.') : '{value} л.с.').replace('{value}', `${Math.round(min)}–${Math.round(max)}`);
      }
      return (window.ki18n ? window.ki18n.t('до {value} л.с.') : 'до {value} л.с.').replace('{value}', Math.round(max));
    }

    function powerBadgeHtml(obj) {
      const max = obj.power_max_hp ?? obj.power_hp;
      const min = obj.power_min_hp;
      const hi = powerClassOf(max);
      const lo = powerClassOf(min ?? max);
      const tip = 'Класс мощности (D≤100, C≤200, B≤300, A≤500, S1≤700, S2≤900, X>900)';
      if (lo.key !== hi.key) {
        return `<span class="ev-power-class" data-class="${lo.key}" title="${tip}: от ${lo.label}">${lo.label}</span>`
          + '<span class="ev-power-class-sep">–</span>'
          + `<span class="ev-power-class" data-class="${hi.key}" title="${tip}: до ${hi.label}">${hi.label}</span>`;
      }
      return `<span class="ev-power-class" data-class="${hi.key}" title="${tip}">${hi.label}</span>`;
    }

    function powerTextHtml(obj) {
      if (obj && obj.has_power_data === false) {
        return '<span style="color:var(--warning);" title="В данных панели нет мощности для этой машины — фильтр по л.с. её не учитывает.">нет данных</span>';
      }
      const max = obj.power_max_hp ?? obj.power_hp;
      if (!max) {
        return '<span style="color:var(--slate-text);" title="Нет info-файлов мощности — конфиги не фильтруются по л.с.">мощность ?</span>';
      }
      const exact = obj.power_source === 'info_config';
      const text = powerRangeText(obj.power_min_hp, max);
      const title = exact
        ? 'Диапазон/максимум по info-файлам BeamNG (PS → л.с.)'
        : 'Оценка по метаданным, не точные л.с.';
      return `<span style="color:${exact ? 'var(--success)' : 'var(--warning)'};" title="${title}">${text}</span>`;
    }

    function renderEventsPool() {
      const modsGrid = document.getElementById('ev-mods-grid');
      const vanGrid = document.getElementById('ev-vanilla-grid');

      if (!evPoolData.mods || evPoolData.mods.length === 0) {
        modsGrid.innerHTML = '<div style="color:var(--text-muted); font-size:12px;">Отдельных модовых машин не найдено</div>';
      } else {
        modsGrid.innerHTML = evPoolData.mods.map(m => `
          <label class="ev-pool-card" data-vehicle-class="${escapeHtml(m.vehicle_class || 'other')}" style="display:flex; align-items:flex-start; gap:8px; padding:8px 10px; background:var(--tint); border:1px solid ${m.enabled ? 'var(--success-border-40)' : 'var(--card-border)'}; cursor:pointer;">
            <img class="ev-mod-thumb" src="${escapeHtml(buildModPreviewUrl(m, 'thumb'))}" alt="" width="56" height="32" loading="lazy" decoding="async"
                 style="width: 56px; height: 32px; object-fit: cover; flex: 0 0 auto; border-radius: var(--radius-tiny); background: var(--thumb-bg); border: 1px solid var(--card-border); margin-top: 2px;"
                 onerror="this.onerror=null; this.src='/static/img/placeholder-mod.svg';">
            <input type="checkbox" class="ev-mod-chk" data-id="${escapeHtml(m.id)}" ${m.enabled ? 'checked' : ''} onchange="updatePoolCounter()" style="margin-top:3px;">
            <div style="min-width:0; flex:1;">
              <div data-i18n-skip style="font-size:13px; font-weight:500; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="${escapeHtml(m.name)}">${escapeHtml(m.name)}</div>
              <div data-i18n-skip style="font-size:11px; color:var(--text-muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis;" title="${escapeHtml(m.zip)}">${escapeHtml(m.zip)}</div>
              <div style="font-size:11px; color:var(--text-muted); display:flex; flex-wrap:wrap; gap:2px 8px; margin-top:2px; align-items:center;">
                <span>${escapeHtml((window.ki18n ? window.ki18n.t('{value} конф.') : '{value} конф.').replace('{value}', m.config_count))}</span>
                <span>${escapeHtml(m.class_label || 'Прочее')}</span>
                ${powerBadgeHtml(m)}
                ${powerTextHtml(m)}
                ${m.is_heavy ? '<span style="color:var(--warning);">тяжёлая</span>' : ''}
              </div>
            </div>
          </label>
        `).join('');
      }

      vanGrid.innerHTML = (evPoolData.vanilla || []).map(v => `
        <label class="ev-pool-card" data-vehicle-class="${escapeHtml(v.vehicle_class || 'other')}" style="display:flex; align-items:center; gap:8px; padding:7px 10px; background:var(--tint); border:1px solid ${v.enabled ? 'var(--accent-border-40)' : 'var(--card-border)'}; cursor:pointer;">
          <input type="checkbox" class="ev-van-chk" data-model="${escapeHtml(v.model)}" ${v.enabled ? 'checked' : ''} onchange="updatePoolCounter()">
          <img class="ev-mod-thumb" src="/static/stock-previews/${encodeURIComponent(v.model)}.jpg" alt="" width="56" height="32" loading="lazy" decoding="async" onerror="this.onerror=null;this.src='/static/img/placeholder-mod.svg'">
          <div style="min-width:0; flex:1;">
            <div data-i18n-skip style="font-size:13px;">${escapeHtml(v.name)}</div>
            <div style="font-size:11px; color:var(--text-muted); display:flex; flex-wrap:wrap; gap:2px 8px; align-items:center;">
              <span>${escapeHtml(v.category)}</span>
              <span>${escapeHtml(v.class_label || 'Прочее')}</span>
              ${powerBadgeHtml(v)}
              ${powerTextHtml(v)}
              ${v.has_transmission_data === false ? '<span style="color:var(--warning);" title="Нет данных о коробке передач — фильтр по КПП для этой машины не применяется.">КПП ?</span>' : ''}
            </div>
          </div>
        </label>
      `).join('');

      applyPoolClassFilter();
      updatePoolCounter();
    }

    function updatePoolCounter() {
      const selected = selectedPoolClasses();
      const inSelectedClass = chk => !selected || selected.has(poolCardClass(chk.closest('.ev-pool-card')));
      const allChecked = Array.from(document.querySelectorAll('.ev-mod-chk:checked, .ev-van-chk:checked'));
      const mCnt = Array.from(document.querySelectorAll('.ev-mod-chk:checked')).filter(inSelectedClass).length;
      const vCnt = Array.from(document.querySelectorAll('.ev-van-chk:checked')).filter(inSelectedClass).length;
      const selectedCount = mCnt + vCnt;
      document.getElementById('ev-pool-count').textContent = selectedCount;
      const stats = evPoolData.pool_stats || {};
      const inPool = Number(stats.active_count);
      const inPoolEl = document.getElementById('ev-pool-in-pool');
      if (inPoolEl) inPoolEl.textContent = Number.isFinite(inPool) ? String(inPool) : '—';
      const noteEl = document.getElementById('ev-pool-filter-note');
      if (noteEl) {
        const hidden = allChecked.length - selectedCount;
        if (hidden > 0) {
          noteEl.textContent = (window.ki18n ? window.ki18n.t('Класс-фильтр скрывает {value} отмеченных машин — они не попадут в пул, пока класс выключен.') : 'Класс-фильтр скрывает {value} отмеченных машин — они не попадут в пул, пока класс выключен.').replace('{value}', hidden);
        } else if (evPoolData.pool_stale) {
          noteEl.textContent = 'Файл пула на диске устарел или отсутствует — сохраните пул, чтобы применить настройки.';
        } else {
          noteEl.textContent = '';
        }
      }
    }

    function toggleAllModsPool(checked, skipHeavy) {
      document.querySelectorAll('.ev-mod-chk').forEach(chk => {
        const id = chk.getAttribute('data-id');
        const item = (evPoolData.mods || []).find(x => x.id === id);
        if (skipHeavy && item && item.is_heavy) {
          chk.checked = false;
        } else {
          chk.checked = checked;
        }
      });
      updatePoolCounter();
    }

    function toggleAllVanillaPool(checked) {
      document.querySelectorAll('.ev-van-chk').forEach(chk => { chk.checked = checked; });
      updatePoolCounter();
    }

    let evSaveQueued = false;
    let evLanguageSeq = 0;

    function onEventsLanguageChange() {
      // Bump the version so an older pool save cannot restore its stale language.
      evLanguageSeq++;
      saveEventsPool(true);
    }

    function allowEmptyPool() {
      const el = document.getElementById('ev-allow-empty');
      return !!(el && el.checked);
    }

    function onAllowEmptyChange(el) {
      if (!el || !el.checked) return;
      uiConfirm(
        'Сохранить пул без машин?\n\n'
        + 'Рулетка не сможет выдать машину, а заезд без машин запускается '
        + 'только отдельным подтверждением.',
        { title: 'Пустой пул', okLabel: 'Сохранить', tone: 'primary' }
      ).then(ok => { if (!ok) el.checked = false; });
    }

    async function saveEventsPool(silent, btn) {
      const modGridEmpty = document.querySelectorAll('.ev-mod-chk').length === 0;
      const vanGridEmpty = document.querySelectorAll('.ev-van-chk').length === 0;
      if (!eventsPoolLoaded && modGridEmpty && vanGridEmpty) {
        if (!silent) toast('Пул машин ещё не загружен — сохранение отменено', 'warning');
        return null;
      }

      // Keep dependent controls (repair mode -> checkpoints) in sync before
      // reading the form.
      applyRepairModeDependentControls();

      // A queued debounce must not fire a second save on top of this one.
      if (evFilterSaveTimer) {
        clearTimeout(evFilterSaveTimer);
        evFilterSaveTimer = null;
      }
      if (evSaveInFlight > 0) {
        evSaveQueued = true;
        return evSavePromise;
      }

      const run = async () => {
        const enabled_mods = Array.from(document.querySelectorAll('.ev-mod-chk:checked')).map(c => c.getAttribute('data-id'));
        const enabled_vanilla = Array.from(document.querySelectorAll('.ev-van-chk:checked')).map(c => c.getAttribute('data-model'));
        if (enabled_mods.length === 0 && enabled_vanilla.length === 0 && !allowEmptyPool()) {
          // Keep the UI in sync with the pool the server actually has instead
          // of silently leaving the disk one empty.
          toast('Пул пуст — отметьте хотя бы одну машину или включите «Разрешить пустой пул».', 'warning');
          try { await fetchEventsPool(); } catch (_) { /* already toasted */ }
          return null;
        }
        const repair_mode = document.getElementById('ev-repair-mode').value;
        const allow_repair = (repair_mode === 'allow');
        const race_format = (document.getElementById('ev-race-format') || {}).value || 'sprint';
        const powerupRaw = document.getElementById('ev-powerup-mode').value;
        const powerup_mode = ['off', 'arcade', 'hardcore', 'mixed', 'mystery', 'abilities'].includes(powerupRaw) ? powerupRaw : 'arcade';
        const sabotage_target = (document.getElementById('ev-sabotage-target') || {}).value || 'top_self';
        const powerups_enabled = (powerup_mode !== 'off');
        // Kept in the pool config for compatibility; the random start is
        // always on now that the dashboard has no manual start control.
        const random_start = true;
        const bomzh_filter = document.getElementById('ev-bomzh-filter').checked;
        const balance_enabled = document.getElementById('ev-balance').checked;
        const dnf_broken = document.getElementById('ev-dnf-broken').checked;
        const free_mech_repair = document.getElementById('ev-free-mech-repair').checked;
        const autoDnfEl = document.getElementById('ev-auto-dnf-delay');
        const auto_dnf_delay = (autoDnfEl && ['0', '5', '10', '15', 'off'].includes(autoDnfEl.value))
          ? autoDnfEl.value : '10';
        const checkpoints_enabled = document.getElementById('ev-checkpoints').checked;
        const ready_check_enabled = document.getElementById('ev-ready-check').checked;
        const collision_mode = document.getElementById('ev-collision-mode').value;
        const collision_both = document.getElementById('ev-collision-both').checked;
        const parseSelectInt = (id, fallback) => {
          const raw = parseInt((document.getElementById(id) || {}).value, 10);
          return Number.isFinite(raw) ? raw : fallback;
        };
        const cutModeEl = document.getElementById('ev-cut-mode');
        const cut_mode = (cutModeEl && ['off', 'penalty', 'disq'].includes(cutModeEl.value)) ? cutModeEl.value : 'penalty';
        const cut_penalty_sec = parseSelectInt('ev-cut-penalty', 10);
        const cut_limit = parseSelectInt('ev-cut-limit', 3);
        const dragModeEl = document.getElementById('ev-drag-mode');
        const drag_mode = (dragModeEl && ['off', 'penalty', 'disq'].includes(dragModeEl.value)) ? dragModeEl.value : 'penalty';
        const drag_penalty_sec = parseSelectInt('ev-drag-penalty', 20);
        const drag_limit = parseSelectInt('ev-drag-limit', 3);
        const ring_laps = parseSelectInt('ev-ring-laps', 3);
        const reset_limit = parseInt(document.getElementById('ev-reset-limit').value || '2', 10);
        const countdown_sec = parseInt(document.getElementById('ev-countdown-sec').value || '10', 10);
        const finish_timeout_sec = parseInt(document.getElementById('ev-finish-timeout').value || '45', 10);
        const finish_radius = parseInt(document.getElementById('ev-finish-radius').value || '15', 10);
        const language = (document.getElementById('ev-language') || {}).value === 'ru' ? 'ru' : 'en';
        const languageSeq = evLanguageSeq;
        const winterModeEl = document.getElementById('ev-winter-tires-mode');
        const winter_tires_mode = (winterModeEl && ['auto', 'on', 'off'].includes(winterModeEl.value))
          ? winterModeEl.value : 'auto';
        const winterMapsEl = document.getElementById('ev-winter-maps');
        const winter_maps = String((winterMapsEl && winterMapsEl.value) || '')
          .split(/[\n,;]+/)
          .map(s => s.trim())
          .filter(Boolean);
        const tracksModeEl = document.getElementById('ev-tracks-mode');
        const tracks_mode = (tracksModeEl && ['library', 'generate'].includes(tracksModeEl.value))
          ? tracksModeEl.value : 'library';
        const tracksMaxRaw = parseInt((document.getElementById('ev-tracks-max') || {}).value, 10);
        const tracks_max = Number.isFinite(tracksMaxRaw) ? Math.max(10, Math.min(100, tracksMaxRaw)) : 25;
        const tracks_dedupe = true;
        const carPickEl = document.getElementById('ev-car-pick-mode');
        const car_pick_mode = (carPickEl && ['random', 'player', 'vote'].includes(carPickEl.value))
          ? carPickEl.value : 'random';
        const missionsEl = document.getElementById('ev-missions-enabled');
        const missions_enabled = missionsEl ? !!missionsEl.checked : true;
        const selectedClasses = selectedPoolClasses();
        const vehicle_classes = selectedClasses ? Array.from(selectedClasses) : undefined;
        const selectedTransmissions = selectedPoolTransmissions();
        const transmissions = selectedTransmissions ? Array.from(selectedTransmissions) : undefined;
        const min_power_hp = parseInt((document.getElementById('ev-min-power') || {}).value || '0', 10) || 0;
        const max_power_hp = parseInt((document.getElementById('ev-max-power') || {}).value || '0', 10) || 0;
        if (max_power_hp > 0 && min_power_hp > max_power_hp) {
          toast('Минимум больше максимума — сохранение отменено', 'error');
          return null;
        }
        if (!vehicle_classes || vehicle_classes.length === 0) {
          toast('Выберите хотя бы один класс машин — сохранение отменено', 'error');
          return null;
        }
        if (!transmissions || transmissions.length === 0) {
          toast('Выберите хотя бы один тип коробки передач — сохранение отменено', 'error');
          return null;
        }

        const countdownEl = document.getElementById('ev-countdown-sec');
        if (countdownEl) evCountdownDraftSent = String(countdownEl.value);
        const d = await api('/api/events/pool', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({ enabled_mods, enabled_vanilla, vehicle_classes, transmissions, min_power_hp, max_power_hp, repair_mode, race_format, reset_limit, powerup_mode, powerups_enabled, sabotage_target, random_start, bomzh_filter, balance_enabled, dnf_broken, free_mech_repair, auto_dnf_delay, checkpoints_enabled, ready_check_enabled, collision_mode, collision_both, cut_mode, cut_penalty_sec, cut_limit, drag_mode, drag_penalty_sec, drag_limit, ring_laps, countdown_sec, finish_timeout_sec, finish_radius, language, winter_tires_mode, winter_maps, tracks_mode, tracks_max, tracks_dedupe, car_pick_mode, missions_enabled, allow_empty: allowEmptyPool(), revision: evPoolData.revision || undefined })
        });
        if (d.revision !== undefined) evPoolData.revision = d.revision;
        evPoolData.pool_stats = d.pool_stats;
        evPoolData.pool_stale = false;
        const currentLanguage = (document.getElementById('ev-language') || {}).value;
        if (d.current_map !== undefined) evPoolData.current_map = d.current_map;
        if (d.winter_tires_active !== undefined) evPoolData.winter_tires_active = !!d.winter_tires_active;
        if (d.config) {
          evPoolData.vehicle_classes = d.config.vehicle_classes || evPoolData.vehicle_classes;
          evPoolData.transmissions = d.config.transmissions || evPoolData.transmissions;
          // A newer edit is queued while this save is in flight: keep the
          // form values the user just changed (including the ready-check
          // checkbox) and let the queued save read them.
          if (!evSaveQueued) applyEventsPoolControls(d.config);
          eventsStatusConfigSig = eventsConfigSignature(d.config);
        }
        if (languageSeq !== evLanguageSeq) {
          // A newer language choice landed while this save was in flight.
          const languageEl = document.getElementById('ev-language');
          if (languageEl) languageEl.value = currentLanguage === 'ru' ? 'ru' : 'en';
        }
        renderPoolPowerNote(d.pool_stats);
        renderPoolTransmissionNote(d.pool_stats);
        updatePoolCounter();
        evControlState.poolCount = Number(d.active_count) || 0;
        if (Array.isArray(d.warnings) && d.warnings.length) {
          toast(d.warnings.join(' '), 'warning');
        }
        if (!silent) toast(`Пул сохранён. Активно машин: ${d.active_count}`, 'success');
        applyEventsControlState();
        return d;
      };

      evSaveInFlight++;
      applyEventsControlState();
      evSavePromise = (async () => {
        try {
          return await withBusy(btn, run);
        } catch (e) {
          // Never swallow a failed save, even for a background/debounced save.
          if (e && e.status === 409) {
            toast('Настройки пула уже изменились в другой вкладке — данные перезагружены.', 'warning');
          } else {
            toast(`Ошибка сохранения пула: ${e.message}`, 'error');
          }
          // Put the controls back on the values the server actually has.
          try { await fetchEventsPool(); } catch (_) { /* already toasted */ }
          return null;
        } finally {
          evSaveInFlight--;
          evSavePromise = null;
          applyEventsControlState();
          if (evSaveQueued) {
            evSaveQueued = false;
            saveEventsPool(true);
          }
        }
      })();
      return evSavePromise;
    }

    // Wait for any debounced/in-flight pool save so a start never uses stale
    // filter/rule settings.  Returns false when the save failed.
    async function ensureEventsPoolSaved() {
      if (evFilterSaveTimer) {
        const saved = await saveEventsPool(true);
        if (!saved) return false;
      }
      while (evSaveInFlight > 0) {
        const pending = evSavePromise;
        if (!pending) break;
        const saved = await pending;
        if (!saved) return false;
      }
      return true;
    }

    async function triggerEventAction(action, btn) {
      const phase = evControlState.phase || 'idle';
      const phaseBusy = phase === 'ready' || phase === 'countdown'
        || phase === 'racing' || phase === 'intermission';
      const poolActions = ['start_race', 'start_auto', 'roll_car'];
      const startActions = ['start_race', 'start_auto'];

      if (!evControlState.online) {
        toast('Сервер не в сети — команда не отправлена', 'warning');
        return;
      }
      if (poolActions.includes(action)) {
        if (!eventsPoolLoaded) {
          toast('Пул машин ещё загружается — подождите', 'warning');
          return;
        }
        if (Number(evControlState.poolCount) <= 0) {
          if (!allowEmptyPool()) {
            toast('В пуле нет машин — отметьте и сохраните хотя бы одну', 'warning');
            return;
          }
          if (!(await uiConfirm('В пуле нет машин. Запустить заезд без машин?', { title: 'Запуск заезда', okLabel: 'Запустить', tone: 'primary' }))) return;
        }
        if (phaseBusy) {
          toast('Заезд уже идёт — сначала остановите текущий', 'warning');
          return;
        }
      }
      if (action === 'stop_race') {
        const stopReady = (phase === 'ready' || phase === 'countdown'
          || phase === 'racing' || phase === 'intermission')
          && (evControlState.mode === 'race' || evControlState.mode === 'derby');
        if (!stopReady) {
          toast('Нет активного заезда или дерби', 'info');
          return;
        }
        if (!(await uiConfirm('Остановить текущий заезд или дерби?', { title: 'Остановить заезд', okLabel: 'Остановить', tone: 'primary' }))) return;
      }
      if (startActions.includes(action)) {
        const onlinePlayers = evPlayers.length || Number(typeof currentServerPlayers !== 'undefined' ? currentServerPlayers : 0) || 0;
        if (onlinePlayers > 0) {
          const ask = window.ki18n
            ? window.ki18n.t('Запустить заезд? Сейчас на сервере игроков: {n}.').replace('{n}', onlinePlayers)
            : `Запустить заезд? Сейчас на сервере игроков: ${onlinePlayers}.`;
          if (!(await uiConfirm(ask, { title: 'Запуск заезда', okLabel: 'Запустить', tone: 'primary' }))) return;
        }
      }

      // A pending debounced save must land before the server rebuilds the pool.
      if (poolActions.includes(action)) {
        const saved = await ensureEventsPoolSaved();
        if (!saved) {
          toast('Настройки пула не сохранены — действие отменено', 'error');
          return;
        }
      }

      return withBusy(btn, async () => {
        let player_ids = null;
        if (startActions.includes(action)) {
          // Refresh right before start so a stale roster cannot send an empty
          // selection (which the plugin would silently turn into "everyone").
          await fetchEventsPlayers(true);
          player_ids = selectedRacePlayers();
          if (evSelectionInitialized && Array.isArray(player_ids) && player_ids.length > 0) {
            if (!evPlayersFresh) {
              toast('Список игроков устарел — обновите страницу и попробуйте снова', 'warning');
              return;
            }
            if (player_ids.length === evPlayers.length) {
              // Explicit "all players" marker instead of a hard-coded id list.
              player_ids = '*';
            }
          } else if (evSelectionInitialized) {
            toast('Выбери хотя бы одного участника заезда', 'warning');
            return;
          } else {
            // No roster yet: let the plugin apply its own "everyone" default.
            player_ids = null;
          }
        }
        const repair_mode = document.getElementById('ev-repair-mode').value;
        const radius = parseInt(document.getElementById('ev-finish-radius').value || '15', 10);
        try {
          await api('/api/events/action', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ action, repair_mode, random_start: true, radius, mode: 'auto', player_ids })
          });
          toast('Команда отправлена на сервер', 'success');
          setTimeout(() => { fetchEventsStatus(); fetchEventsTracks(true); }, 400);
        } catch (e) {
          toast(`Ошибка команды: ${e.message}`, 'error');
        }
      });
    }

    async function dnfParticipant(pid, btn) {
      return withBusy(btn, async () => {
        try {
          await api('/api/events/action', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ action: 'dnf_player', pid })
          });
          toast('Участник снят с дистанции', 'info');
          setTimeout(fetchEventsStatus, 400);
        } catch (e) {
          toast(`Ошибка снятия участника: ${e.message}`, 'error');
        }
      });
    }

    let eventsStatusInFlight = false;

    function formatRaceClock(totalSeconds) {
      const total = Math.max(0, Math.round(Number(totalSeconds) || 0));
      const mins = Math.floor(total / 60);
      const secs = total % 60;
      return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
    }

    function selectedRacePlayers() {
      if (!evSelectionInitialized) return null;
      const ids = evPlayers.map(p => String(p.id));
      return ids.filter(id => !evUnselectedIds.has(id));
    }

    function syncRacePlayerSelection() {
      evUnselectedIds = new Set();
      document.querySelectorAll('.ev-player-check').forEach(el => {
        if (!el.checked) evUnselectedIds.add(String(el.value));
      });
      updateRacePlayerSummary();
      applyEventsControlState();
    }

    function selectAllRacePlayers(on) {
      if (!eventsRoleCanOperate()) return;
      document.querySelectorAll('.ev-player-check').forEach(el => { el.checked = !!on; });
      if (on) {
        evUnselectedIds = new Set();
      } else {
        evUnselectedIds = new Set(evPlayers.map(p => String(p.id)));
      }
      updateRacePlayerSummary();
      applyEventsControlState();
    }

    function updateRacePlayerSummary() {
      const hint = document.getElementById('ev-player-hint');
      if (!hint) return;
      const total = evPlayers.length;
      if (!total) {
        hint.textContent = window.ki18n ? window.ki18n.t('Нет игроков онлайн — список появится, когда кто-то подключится.') : 'Нет игроков онлайн — список появится, когда кто-то подключится.';
        return;
      }
      if (!evSelectionInitialized) {
        hint.textContent = `Список игроков загружается — старт применится ко всем игрокам (${total}).`;
        return;
      }
      const selected = evPlayers.filter(p => !evUnselectedIds.has(String(p.id))).length;
      if (selected === 0) {
        hint.textContent = 'Никто не выбран — старт заблокирован. Отметьте игроков или нажмите «Все».';
      } else if (selected === total) {
        hint.textContent = `Выбраны все игроки (${total}).`;
      } else {
        hint.textContent = `Выбрано ${selected} из ${total}.`;
      }
    }

    function renderRacePlayers() {
      const box = document.getElementById('ev-player-list');
      if (!box) return;
      if (!evPlayers.length) {
        if (evPlayersRenderedSig !== 'empty') {
          box.innerHTML = '<span class="ev-subtle">Нет игроков онлайн</span>';
          evPlayersRenderedSig = 'empty';
        }
        evSelectionInitialized = false;
        evUnselectedIds = new Set();
        updateRacePlayerSummary();
        applyEventsControlState();
        return;
      }
      if (!evSelectionInitialized) {
        // First non-empty list: everyone is selected by default.
        evUnselectedIds = new Set();
        evSelectionInitialized = true;
      }
      // New players default to checked; only explicit unchecks are remembered.
      const ids = new Set(evPlayers.map(p => String(p.id)));
      Array.from(evUnselectedIds).forEach(id => { if (!ids.has(id)) evUnselectedIds.delete(id); });
      const sig = evPlayers.map(p => String(p.id) + ':' + String(p.name || '')).join('|');
      if (sig === evPlayersRenderedSig && box.querySelector('.ev-player-check')) {
        updateRacePlayerSummary();
        applyEventsControlState();
        return;
      }
      const active = document.activeElement;
      const focusedId = active && box.contains(active) && active.classList.contains('ev-player-check')
        ? String(active.value) : '';
      evPlayersRenderedSig = sig;
      box.innerHTML = evPlayers.map(p => {
        const id = String(p.id);
        const checked = evUnselectedIds.has(id) ? '' : ' checked';
        return '<label class="ev-check" style="display:inline-flex;align-items:center;gap:6px;margin:0;">'
          + `<input type="checkbox" class="custom-check ev-player-check" value="${id}"${checked} onchange="syncRacePlayerSelection()">`
          + `<span data-i18n-skip>${escapeHtml(p.name)}</span></label>`;
      }).join('');
      if (focusedId) {
        const restored = Array.from(box.querySelectorAll('.ev-player-check'))
          .find(el => String(el.value) === focusedId);
        if (restored) restored.focus();
      }
      updateRacePlayerSummary();
      applyEventsControlState();
    }

    async function fetchEventsPlayers(force) {
      if (evPlayersFetchPromise) return evPlayersFetchPromise;
      evPlayersFetchPromise = (async () => {
        try {
          const d = await api('/api/events/players');
          evPlayers = Array.isArray(d.players) ? d.players : [];
          evPlayersUpdated = Number(d.updated) || 0;
          // `fresh` comes from the server's staleness check; a clock-skewed
          // browser must not second-guess it with Date.now().
          evPlayersFresh = d.fresh !== false;
          evPlayersFetchAt = Date.now();
          renderRacePlayers();
        } catch (e) {
          // Keep the last known list if the endpoint is temporarily unavailable.
        } finally {
          evPlayersFetchPromise = null;
        }
      })();
      return evPlayersFetchPromise;
    }

    async function fetchEventsStatus() {
      if (eventsStatusInFlight) return;
      eventsStatusInFlight = true;
      try {
        const d = await api('/api/events/status');
        const st = d.state || {};
        const phase = st.phase || 'idle';

        const statusCfg = d.config && typeof d.config === 'object' ? d.config : null;
        if (statusCfg) {
          const cfgSig = eventsConfigSignature(statusCfg);
          if (cfgSig && cfgSig !== eventsStatusConfigSig
              && evSaveInFlight <= 0 && !evSaveQueued && !evFilterSaveTimer) {
            eventsStatusConfigSig = cfgSig;
            applyExternalEventsConfig(statusCfg);
          }
        }

        evControlState.online = !!d.online;
        evControlState.poolCount = Number(d.pool_count) || 0;
        evControlState.phase = phase;
        evControlState.mode = st.mode || 'race';
        evControlState.finish = st.finish || null;
        applyEventsControlState();

        const nowMs = Date.now();
        if (!evPlayersFresh || nowMs - evPlayersFetchAt > 5000) {
          fetchEventsPlayers();
        }

        const blockEl = document.getElementById('ev-phase-block');
        if (blockEl) blockEl.dataset.phase = phase;
        const phaseEl = document.getElementById('ev-phase-text');
        if (phaseEl) phaseEl.textContent = EVENT_PHASE_LABELS[phase] || phase;
        const subEl = document.getElementById('ev-phase-sub');
        if (subEl) subEl.textContent = EVENT_PHASE_HINTS[phase] || '';
        const navBadge = document.getElementById('nav-events-badge');
        if (navBadge) navBadge.textContent = EVENT_PHASE_BADGES[phase] || 'Ожидание';

        const timerEl = document.getElementById('ev-phase-timer');
        const timerLabelEl = document.getElementById('ev-phase-timer-label');
        if (timerEl && timerLabelEl) {
          if (phase === 'ready') {
            const deadline = Number(st.ready_deadline) || 0;
            const readyCount = Number(st.ready_count) || 0;
            const readyTotal = Number(st.ready_total) || 0;
            const serverNowMs = Date.parse(d.server_time || '');
            const nowSec = isFinite(serverNowMs) ? serverNowMs / 1000 : Date.now() / 1000;
            timerLabelEl.textContent = readyTotal > 0
              ? (window.ki18n ? window.ki18n.t('Готовы: {count}/{total}') : 'Готовы: {count}/{total}')
                .replace('{count}', readyCount).replace('{total}', readyTotal)
              : (window.ki18n ? window.ki18n.t('Проверка готовности') : 'Проверка готовности');
            timerEl.textContent = deadline > 0
              ? formatRaceClock(Math.max(0, Math.ceil(deadline - nowSec))) : '—';
            timerEl.title = window.ki18n ? window.ki18n.t('До старта') : 'До старта';
          } else if (phase === 'countdown') {
            const remaining = Math.max(0, Math.ceil((Number(st.countdown) || 0) / 2));
            timerLabelEl.textContent = 'До старта';
            timerEl.textContent = formatRaceClock(remaining);
            timerEl.title = timerLabelEl.textContent;
          } else if (phase === 'racing') {
            timerLabelEl.textContent = 'Время заезда';
            timerEl.textContent = formatRaceClock(st.elapsed);
            timerEl.title = timerLabelEl.textContent;
          } else if (phase === 'finished') {
            timerLabelEl.textContent = 'Заезд завершён';
            timerEl.textContent = st.elapsed ? formatRaceClock(st.elapsed) : '—';
            timerEl.title = timerLabelEl.textContent;
          } else {
            timerLabelEl.textContent = 'Время';
            timerEl.textContent = '—';
            timerEl.title = '';
          }
        }

        const modeEl = document.getElementById('ev-mode-text');
        if (modeEl) {
          const modeMap = { race: 'Заезд', derby: 'Дерби', duel: 'Дуэль' };
          modeEl.textContent = modeMap[st.mode] || (st.mode ? String(st.mode) : '—');
        }

        document.getElementById('ev-car-text').textContent = st.car_name ? `${st.car_name}${st.car_config && st.car_config !== '__random__' ? ' (' + st.car_config + ')' : ''}` : '—';

        if (st.finish) {
          const labelText = st.finish.label ? (window.ki18n ? window.ki18n.t(st.finish.label) : st.finish.label) : '';
          const lbl = labelText ? ` · ${labelText}` : '';
          const unit = document.documentElement.lang === 'ru' ? 'м' : ' m';
          document.getElementById('ev-finish-text').textContent = `${st.finish.x}, ${st.finish.y}, ${st.finish.z} (r=${st.finish.radius}${unit})${lbl}`;
        } else {
          const autoFinish = 'Выбирается автоматически';
          document.getElementById('ev-finish-text').textContent = window.ki18n ? window.ki18n.t(autoFinish) : autoFinish;
        }

        const box = document.getElementById('ev-participants-box');
        const listEl = document.getElementById('ev-participants-list');
        const parts = st.participants || [];
        if (parts.length > 0) {
          if (box && box.style.display !== 'block') box.style.display = 'block';
          parts.sort((a, b) => (a.place || 999) - (b.place || 999) || (a.dist ?? 99999) - (b.dist ?? 99999));
          const sig = JSON.stringify([st.mode, parts.map(p => [
            p.pid, p.name, p.place, p.dist, p.penalty_sec, p.score, p.damage_points,
            p.time_points, p.repair_points, p.finished, p.disq, p.finish_time
          ])]);
          if (sig !== evParticipantsRenderedSig) {
            evParticipantsRenderedSig = sig;
            const active = document.activeElement;
            const focusPid = active && listEl && listEl.contains(active) && active.hasAttribute('data-dnf-pid')
              ? active.getAttribute('data-dnf-pid') : '';
            listEl.innerHTML = parts.map(p => {
              const tr = text => escapeHtml(window.ki18n.t(text));
              const penStr = (p.penalty_sec && p.penalty_sec > 0) ? ` (+${p.penalty_sec}${tr('с штраф')})` : ((p.penalty_sec && p.penalty_sec < 0) ? ` (${p.penalty_sec}${tr('с бонус')})` : '');
              let statusStr = (p.dist !== null && p.dist !== undefined ? `${Math.round(p.dist)} ${tr('м до финиша')}` : tr('в пути')) + penStr;
              if (st.mode === 'derby') {
                statusStr = `${p.score || 0} ${tr('очк.')} (${tr('урон')} ${p.damage_points || 0} + ${tr('время')} ${p.time_points || 0} − ${tr('ремонт')} ${p.repair_points || 0})`;
                if (p.finished) statusStr = `#${p.place} · ${statusStr}`;
                else if (p.disq) statusStr = `DQ · ${statusStr}`;
              } else if (p.finished) statusStr = `#${p.place} (${p.finish_time} ${tr('с')})${penStr}`;
              else if (p.disq) statusStr = tr('Дисквалифицирован (ремонт)');
              const dnfBtn = (!p.finished && !p.disq) ? `<button class="btn btn-sm btn-danger" data-dnf-pid="${escapeHtml(p.pid)}" style="padding:1px 6px; font-size:11px; margin-left:8px;" title="${tr('Снять с заезда')}" aria-label="${tr('Снять с заезда')}: ${escapeHtml(p.name)}" onclick="dnfParticipant(${p.pid}, this)">${tr('Снять')}</button>` : '';
              return `<div style="display:flex; justify-content:space-between; align-items:center; padding:6px 10px; background:var(--tint); border-radius:var(--radius-card);">
                <span>${escapeHtml(p.name)}</span>
                <span style="display:flex; align-items:center; font-family:var(--mono); color:${p.finished ? 'var(--success-text)' : (p.disq ? 'var(--danger-text)' : 'var(--text-muted)')};">${statusStr}${dnfBtn}</span>
              </div>`;
            }).join('');
            if (focusPid) {
              const restored = Array.from(listEl.querySelectorAll('[data-dnf-pid]'))
                .find(el => el.getAttribute('data-dnf-pid') === focusPid);
              if (restored) restored.focus();
            }
          }
        } else {
          if (box && box.style.display !== 'none') box.style.display = 'none';
          if (evParticipantsRenderedSig !== '') {
            evParticipantsRenderedSig = '';
            if (listEl) listEl.innerHTML = '';
          }
        }
      } catch (e) {
        // Poll failures are expected while the server is offline.
      } finally {
        eventsStatusInFlight = false;
      }
    }

    setInterval(() => {
      if (!pageVisible()) return;
      const pane = document.getElementById('pane-events');
      const settingsPane = document.getElementById('pane-race-settings');
      if ((pane && pane.classList.contains('active'))
          || (settingsPane && settingsPane.classList.contains('active'))) {
        fetchEventsStatus();
      }
    }, 2000);

    const EVENTS_TRACKS_POLL_MS = 4000;
    setInterval(() => {
      if (!pageVisible() || (activeTab !== 'events' && activeTab !== 'race-settings')) return;
      if (eventsTracksInFlight) return;
      fetchEventsTracks(true);
    }, EVENTS_TRACKS_POLL_MS);

    applyEventsControlState();

