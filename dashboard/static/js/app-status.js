    // ================= DELAYED RESTART COUNTDOWN =================
    const RESTART_REASON_LABELS = {
      restart: 'Перезапуск сервера',
      map: 'Смена карты',
      config: 'Сохранение конфигурации'
    };
    let restartCountdown = null;
    let restartFailure = null;
    let restartLastErrorAt = 0;
    let restartCountdownSyncTimer = null;
    let restartCountdownStatusEl = null;
    let restartScheduleKey = '';
    let restartFailureAnnouncedKey = '';
    let restartCompletionSilent = false;
    let restartLastAnnounce = '';
    let restartAnnounced = { start: false, ten: false, five: false, zero: false };

    function restartTr(text) {
      return window.ki18n && typeof window.ki18n.t === 'function' ? window.ki18n.t(text) : text;
    }

    function restartStatusNode() {
      if (restartCountdownStatusEl && document.contains(restartCountdownStatusEl)) return restartCountdownStatusEl;
      const banner = document.getElementById('restartCountdown');
      let el = document.getElementById('restartCountdownStatus');
      if (!el) {
        el = document.createElement('span');
        el.id = 'restartCountdownStatus';
        el.className = 'sr-only';
        if (banner && banner.parentNode) banner.parentNode.insertBefore(el, banner.nextSibling);
        else if (document.body) document.body.appendChild(el);
      } else if (banner && banner.contains(el) && banner.parentNode) {
        // The live region must stay in the tree when the visual banner hides.
        banner.parentNode.insertBefore(el, banner.nextSibling);
      }
      el.setAttribute('role', 'status');
      el.setAttribute('aria-live', 'polite');
      el.setAttribute('aria-atomic', 'true');
      restartCountdownStatusEl = el;
      return el;
    }

    function restartAnnounce(text) {
      const value = String(text || '');
      if (!value) return;
      const el = restartStatusNode();
      if (!el) return;
      if (restartLastAnnounce === value) {
        el.textContent = '';
        setTimeout(() => { el.textContent = value; }, 30);
      } else {
        el.textContent = value;
      }
      restartLastAnnounce = value;
    }

    function restartCountdownActive() {
      return !!restartCountdown;
    }

    function restartCountdownFailure(error) {
      const banner = document.getElementById('restartCountdown');
      const title = document.getElementById('restartCountdownTitle');
      const text = document.getElementById('restartCountdownText');
      const cancel = document.getElementById('restartCountdownCancel');
      if (!banner) return;
      restartCountdown = null;
      const nextFailure = error || { error: 'Сервер не перезапустился.' };
      const failureKey = String(nextFailure.at || '') + '|' + String(nextFailure.error || '');
      const alreadyShown = restartFailure && restartFailureAnnouncedKey === failureKey;
      restartFailure = nextFailure;
      banner.classList.add('is-error');
      if (title) title.textContent = 'Перезапуск не выполнен';
      if (text) text.textContent = restartFailure.error || 'Сервер не перезапустился.';
      if (cancel) cancel.hidden = true;
      banner.hidden = false;
      if (!alreadyShown) {
        restartFailureAnnouncedKey = failureKey;
        restartAnnounce(restartTr('Перезапуск не выполнен: {value}')
          .replace('{value}', restartFailure.error || restartTr('Сервер не перезапустился.')));
      }
    }

    function restartCountdownApply(data) {
      const banner = document.getElementById('restartCountdown');
      const title = document.getElementById('restartCountdownTitle');
      const text = document.getElementById('restartCountdownText');
      const cancel = document.getElementById('restartCountdownCancel');
      if (!banner) return;
      if (!data || !data.active || (data.deadline === undefined && data.seconds_left === undefined)) {
        const wasActive = !!restartCountdown;
        restartCountdown = null;
        if (restartFailure) {
          // Keep a failed attempt visible until the next schedule replaces it.
          restartCountdownFailure(restartFailure);
        } else {
          banner.classList.remove('is-error');
          banner.hidden = true;
          if (wasActive && !restartCompletionSilent) {
            restartAnnounce(restartTr('Отсчёт перезапуска завершён'));
          }
        }
        restartCompletionSilent = false;
        return;
      }
      restartFailure = null;
      restartFailureAnnouncedKey = '';
      const localDeadline = Date.now() / 1000 + Math.max(0, Number(data.seconds_left) || 0);
      const scheduleKey = data.token
        ? 't' + String(data.token)
        : (data.deadline !== undefined ? 'd' + String(data.deadline) : 's' + String(Math.round(localDeadline)));
      const isNewSchedule = scheduleKey !== restartScheduleKey;
      restartCountdown = data;
      // Local deadline from the server's remaining seconds: keeps a panel clock
      // that is slightly off from showing a negative or an early zero.
      restartCountdown.localDeadline = localDeadline;
      if (isNewSchedule) {
        restartScheduleKey = scheduleKey;
        restartLastAnnounce = '';
        restartAnnounced = { start: false, ten: false, five: false, zero: false };
        const seconds = Math.max(0, Math.round(Number(data.seconds_left) || 0));
        if (seconds <= 0) {
          restartAnnounced.zero = true;
          restartAnnounce(restartTr('Выполняется перезапуск сервера'));
        } else {
          restartAnnounced.start = true;
          if (seconds <= 10) restartAnnounced.ten = true;
          if (seconds <= 5) restartAnnounced.five = true;
          restartAnnounce(restartTr('Отсчёт перезапуска: {value} с').replace('{value}', String(seconds)));
        }
      }
      if (title) title.textContent = RESTART_REASON_LABELS[data.reason] || 'Перезапуск сервера';
      if (cancel) cancel.hidden = false;
      banner.classList.remove('is-error');
      banner.hidden = false;
      restartCountdownTick();
    }

    function restartCountdownTick() {
      if (!restartCountdown) return;
      const text = document.getElementById('restartCountdownText');
      if (!text) return;
      const left = Math.max(0, Math.ceil(Number(restartCountdown.localDeadline || restartCountdown.deadline) - Date.now() / 1000));
      if (left <= 0) {
        text.textContent = 'Перезапуск…';
      } else {
        const players = currentServerStale ? '' : ` · игроков: ${currentServerPlayers}`;
        text.textContent = `Через ${left} с${players}`;
      }
      // Milestone-only announcements; the visual text still ticks every second.
      if (!restartAnnounced.zero) {
        if (left <= 0) {
          restartAnnounced.zero = true;
          restartAnnounce(restartTr('Выполняется перезапуск сервера'));
        } else if (left <= 5 && !restartAnnounced.five) {
          restartAnnounced.five = true;
          restartAnnounced.ten = true;
          restartAnnounce(restartTr('До перезапуска осталось 5 секунд'));
        } else if (left <= 10 && !restartAnnounced.ten) {
          restartAnnounced.ten = true;
          restartAnnounce(restartTr('До перезапуска осталось 10 секунд'));
        }
      }
    }

    async function restartCountdownSync() {
      try {
        const d = await api('/api/server/restart-schedule', {timeout: 5000});
        if (d && d.last_error) {
          if (!restartFailure || restartFailure.at !== d.last_error.at) {
            restartCountdownFailure(d.last_error);
            if (restartLastErrorAt !== d.last_error.at) {
              restartLastErrorAt = d.last_error.at;
              toast(`Перезапуск не выполнен: ${d.last_error.error || 'неизвестная ошибка'}`, 'error');
            }
          }
        }
        if (d && d.restart) {
          restartCountdownApply(d.restart);
        } else if (!d || !d.last_error) {
          restartCountdownApply(null);
        }
      } catch (_) {
        // A transient poll failure must not fake a cancel; the next tick retries.
      }
    }

    async function cancelRestartCountdown(btn) {
      if (!restartCountdown) return;
      const token = restartCountdown.token;
      await withBusy(btn, async () => {
        try {
          const d = await api('/api/server/restart-schedule/cancel', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(token ? {token} : {}),
            timeout: 10000
          });
          restartFailure = null;
          restartFailureAnnouncedKey = '';
          restartCompletionSilent = true;
          restartCountdownApply(null);
          restartCompletionSilent = false;
          if (d && d.cancelled) restartAnnounce(restartTr('Отсчёт перезапуска отменён'));
          toast(d && d.cancelled ? 'Перезапуск отменён.' : 'Отсчёт уже завершился.', d && d.cancelled ? 'success' : 'info');
        } catch (e) {
          // 409 carries the actual task: refresh the banner instead of faking a cancel.
          if (e && e.data && e.data.restart) {
            restartCountdownApply(e.data.restart);
          } else if (e && e.data && e.data.code === 'restart_token_mismatch') {
            restartCountdownSync();
          }
          toast(`Не удалось отменить перезапуск: ${e.message}`, 'error');
        }
      });
    }

    function applyScheduledRestart(data) {
      if (data && data.restart) {
        restartCountdownApply(data.restart);
        return true;
      }
      return false;
    }

    function handleRestartConflict(error) {
      if (error && error.data && (error.data.code === 'restart_scheduled' || error.data.code === 'restart_cancelled')) {
        restartCountdownApply(error.data.restart || null);
        toast(error.data.error || 'Перезапуск уже запланирован.', 'warning');
        return true;
      }
      return false;
    }

    // The visual countdown ticks every second, so it must not be a live
    // region; milestones are announced once through #restartCountdownStatus.
    (function initRestartLiveRegions() {
      const banner = document.getElementById('restartCountdown');
      if (banner) {
        banner.setAttribute('role', 'timer');
        banner.setAttribute('aria-live', 'off');
      }
      restartStatusNode();
    })();


    // ================= TIME LOGIC =================
    function timeErrorAnchor() {
      return inlineErrorAnchor('#pane-time .time-controls-grid', 'pane-time');
    }

    async function setTimeVal(val) {
      val = String(val || '').trim();
      // The backend accepts only a bare HH:MM; reject before hitting the API
      // so a typo/paste cannot reach the server command file.
      if (!/^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(val)) {
        const msg = 'Неверное время. Ожидается HH:MM (00:00–23:59).';
        toast(msg, 'error');
        panelInlineError('time', timeErrorAnchor(), panelT(msg));
        return false;
      }
      const gap = timeGapMinutes(currentInGameTime, val);
      if (gap > 60) {
        const ok = await uiConfirm(`Перевести время с ${currentInGameTime} на ${val}? Скачок ${gap} мин.`, { title: 'Сменить время', okLabel: 'Применить', tone: 'primary' });
        if (!ok) return false;
      }
      toast(`Установка времени: ${val}...`, 'info');
      try {
        const d = await api('/api/time', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({action: 'settime', value: val}),
          timeout: 15000
        });
        if (d.success) {
          timeSliderDirty = false;
          clearInlineError('time');
          toast(`Время установлено: ${val}`, 'success');
          updateStatus();
          return true;
        }
        return false;
      } catch (e) {
        const msg = `Ошибка установки времени: ${e.message}`;
        toast(msg, 'error');
        panelInlineError('time', timeErrorAnchor(), panelT(msg));
        return false;
      }
    }

    function stepTimeMinutes(minsToAdd) {
      if (!currentInGameTime) return;
      const parts = currentInGameTime.split(':');
      let totalMins = parseInt(parts[0], 10) * 60 + parseInt(parts[1], 10) + minsToAdd;
      totalMins = (totalMins % 1440 + 1440) % 1440;
      const h = Math.floor(totalMins / 60).toString().padStart(2, '0');
      const m = (totalMins % 60).toString().padStart(2, '0');
      setTimeVal(`${h}:${m}`);
    }

    function onSliderChange(mins) {
      timeSliderDirty = true;
      const h = Math.floor(mins / 60).toString().padStart(2, '0');
      const m = (mins % 60).toString().padStart(2, '0');
      const slider = document.getElementById('timeSlider');
      if (slider) slider.setAttribute('aria-valuetext', `${h}:${m}`);
      document.getElementById('slider-preview-time').innerText = `${panelT('Выбрано:')} ${h}:${m}`;
    }

    async function applySliderTime() {
      const mins = document.getElementById('timeSlider').value;
      const h = Math.floor(mins / 60).toString().padStart(2, '0');
      const m = (mins % 60).toString().padStart(2, '0');
      const ok = await setTimeVal(`${h}:${m}`);
      if (ok) updateStatus();
    }

    function timeDayLengthLabel(seconds) {
      const labels = {900: 'быстро', 1800: 'обычно', 7200: 'медленно', 86400: 'реальное время'};
      return labels[seconds] ? panelT(labels[seconds]) : `${seconds} ${timeUnit('с', 's')}`;
    }

    function renderTimeControls() {
      const freezeBtn = document.getElementById('time-freeze-btn');
      if (freezeBtn) {
        freezeBtn.innerText = currentTimeFrozen ? 'Разморозить' : 'Заморозить';
        freezeBtn.setAttribute('aria-pressed', currentTimeFrozen ? 'true' : 'false');
        freezeBtn.title = currentTimeFrozen ? 'Возобновить ход времени' : 'Остановить ход времени';
      }
      const freezeState = document.getElementById('time-freeze-state');
      if (freezeState) {
        freezeState.innerText = !currentTimeAvailable ? 'Время недоступно'
          : (currentTimeFrozen ? 'Заморожено' : 'Время идёт');
        freezeState.classList.toggle('is-frozen', currentTimeFrozen && currentTimeAvailable);
      }
      const select = document.getElementById('time-day-length');
      if (select) {
        const value = String(currentTimeDayLength);
        // A value outside the four presets still stays visible instead of
        // silently snapping the select to 1800.
        if (!Array.from(select.options).some(o => o.value === value)) {
          const opt = document.createElement('option');
          opt.value = value;
          opt.textContent = `${currentTimeDayLength} ${timeUnit('с', 's')}`;
          select.appendChild(opt);
        }
        select.value = value;
      }
      const dayLengthState = document.getElementById('time-day-length-state');
      if (dayLengthState) {
        dayLengthState.innerText = `${panelT('Сейчас:')} ${timeDayLengthLabel(currentTimeDayLength)} (${currentTimeDayLength} ${timeUnit('с', 's')})`;
      }
    }

    function renderTimeAvailability() {
      const available = currentTimeAvailable && !currentServerStale;
      document.getElementById('time-unavailable').hidden = available;
      document.querySelectorAll('#pane-time button, #pane-time input, #pane-time select').forEach(el => {
        if (el.dataset.busy !== '1') el.disabled = !available;
      });
    }

    async function toggleTimeFreeze(btn) {
      const action = currentTimeFrozen ? 'unfreeze' : 'freeze';
      return withBusy(btn, async () => {
        try {
          const d = await api('/api/time', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({action}),
            timeout: 15000
          });
          if (!d.success) return;
          clearInlineError('time');
          currentTimeFrozen = action === 'freeze';
          timeFreezePendingUntil = Date.now() + 4000;
          renderTimeControls();
          const runState = document.getElementById('time-run-state');
          if (runState) {
            runState.innerText = !currentTimeAvailable ? 'Время недоступно'
              : (currentTimeFrozen ? 'Время заморожено' : 'Время идёт');
            runState.dataset.frozen = currentTimeFrozen ? '1' : '0';
          }
          toast(currentTimeFrozen ? 'Время заморожено' : 'Время снова идёт', 'success');
          updateStatus();
        } catch (e) {
          const msg = `Ошибка управления временем: ${e.message}`;
          toast(msg, 'error');
          panelInlineError('time', timeErrorAnchor(), panelT(msg));
        }
      });
    }

    async function setTimeDayLength(value, selectEl) {
      const seconds = Number(value);
      const allowed = [900, 1800, 7200, 86400];
      if (!allowed.includes(seconds)) {
        const msg = 'Длина суток: допустимо 900, 1800, 7200 или 86400 секунд.';
        toast(msg, 'error');
        panelInlineError('time', timeErrorAnchor(), panelT(msg));
        renderTimeControls();
        return;
      }
      return withBusy(selectEl, async () => {
        try {
          const d = await api('/api/time', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({action: 'setdaylength', value: seconds}),
            timeout: 15000
          });
          if (!d.success) return;
          clearInlineError('time');
          currentTimeDayLength = seconds;
          timeDayLengthPendingUntil = Date.now() + 4000;
          renderTimeControls();
          toast(`Длина суток: ${timeDayLengthLabel(seconds)}`, 'success');
          updateStatus();
        } catch (e) {
          // The server kept the old length; put the select back.
          renderTimeControls();
          const msg = `Ошибка длины суток: ${e.message}`;
          toast(msg, 'error');
          panelInlineError('time', timeErrorAnchor(), panelT(msg));
        }
      });
    }

    async function syncTimeNow(btn) {
      return withBusy(btn, async () => {
        const stateEl = document.getElementById('time-sync-state');
        try {
          const d = await api('/api/time', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({action: 'sync'}),
            timeout: 15000
          });
          if (!d.success) return;
          clearInlineError('time');
          if (stateEl) {
            const stamp = new Date().toLocaleTimeString(document.documentElement.lang || undefined, {hour: '2-digit', minute: '2-digit'});
            const text = window.ki18n ? window.ki18n.t('Синхронизировано в {value}') : 'Синхронизировано в {value}';
            stateEl.innerText = text.replace('{value}', stamp);
          }
          toast(window.ki18n ? window.ki18n.t('Текущее время отправлено клиентам') : 'Текущее время отправлено клиентам', 'success');
          updateStatus();
        } catch (e) {
          if (stateEl) stateEl.innerText = window.ki18n ? window.ki18n.t('Синхронизация не удалась') : 'Синхронизация не удалась';
          const errPrefix = window.ki18n ? window.ki18n.t('Ошибка синхронизации') : 'Ошибка синхронизации';
          toast(`${errPrefix}: ${e.message}`, 'error');
          panelInlineError('time', timeErrorAnchor(), `${errPrefix}: ${e.message}`);
        }
      });
    }

    // ================= MAPS LOGIC =================
    let mapsCache = {current_map: '', stock_maps: [], mod_maps: []};
    const MAP_PREVIEW_PLACEHOLDER = '/static/img/placeholder-map.svg';
    const MAP_PATH_RE = /^\/levels\/[A-Za-z0-9_.-]+\/info\.json$/;

    function findMapEntry(key) {
      if (!key) return null;
      return [...(mapsCache.mod_maps || []), ...(mapsCache.stock_maps || [])]
        .find(m => m && m.path === key) || null;
    }

    function buildMapPreviewUrl(entry, key) {
      const isCurrent = !!key && key === mapsCache.current_map;
      const pretty = (entry && entry.preview_url) || (isCurrent ? mapsCache.current_preview_url : '');
      if (pretty) return pretty;
      // The server explicitly said there is no preview — show the placeholder instead of a 404 request.
      const has = (entry && entry.has_preview !== undefined)
        ? entry.has_preview
        : (isCurrent ? mapsCache.current_has_preview : undefined);
      if (has === false) return MAP_PREVIEW_PLACEHOLDER;
      if (!key) return MAP_PREVIEW_PLACEHOLDER;
      const stamp = entry && (entry.mtime_ts || entry.mtime);
      const v = stamp ? `&v=${encodeURIComponent(stamp)}` : '';
      return `/api/maps/preview?key=${encodeURIComponent(key)}${v}`;
    }

    function updateMapPreview(key) {
      const img = document.getElementById('map-preview-img');
      if (!img) return;
      const entry = findMapEntry(key);
      const caption = document.getElementById('map-preview-caption');
      const noPreview = !key || (entry ? entry.has_preview === false : key === mapsCache.current_map && mapsCache.current_has_preview === false);
      if (caption) caption.textContent = noPreview ? 'Превью нет' : 'Превью выбранной карты';
      img.hidden = false;
      img.style.display = noPreview ? 'none' : 'block';
      img.onerror = () => { img.style.display = 'none'; caption.textContent = 'Превью нет'; };
      if (!noPreview) img.src = buildMapPreviewUrl(entry, key);
    }

    async function fetchMaps() {
      try {
        const res = await fetch('/api/maps');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const d = await res.json();
        mapsCache = {
          current_map: d.current_map || '',
          current_preview_url: d.current_preview_url || d.preview_url || '',
          current_has_preview: d.has_preview,
          stock_maps: d.stock_maps || [],
          mod_maps: d.mod_maps || []
        };
        document.getElementById('maps-current-display').innerText = formatMapName(d.current_map);
        document.getElementById('customMapInput').value = '';
        updateMapPreview(d.current_map);

        const sel = document.getElementById('mapSelect');
        sel.innerHTML = '';

        if (d.mod_maps && d.mod_maps.length > 0) {
          // Disabled client mods are not loaded by the server; offering their
          // maps would pick a map that does not exist after restart.
          const availableModMaps = d.mod_maps.filter(m => m && m.enabled !== false);
          if (availableModMaps.length > 0) {
            const modGroup = document.createElement('optgroup');
            modGroup.label = 'КАРТЫ ИЗ УСТАНОВЛЕННЫХ МОДОВ';
            availableModMaps.forEach(m => {
              const opt = document.createElement('option');
              opt.value = m.path;
              opt.innerText = `${String(m.name).replace(/\.zip$/i, '')} · ${window.ki18n ? window.ki18n.t('мод') : 'мод'}`;
              if (m.path === d.current_map) opt.selected = true;
              modGroup.appendChild(opt);
            });
            sel.appendChild(modGroup);
          }
        }

        const disabledNote = document.getElementById('map-disabled-note');
        if (disabledNote) {
          const disabledModMaps = (d.mod_maps || [])
            .filter(m => m && m.enabled === false);
          if (disabledModMaps.length > 0) {
            disabledNote.style.display = 'block';
            disabledNote.textContent = `Скрыто карт из отключённых модов: ${disabledModMaps.length}. `
              + 'Включите мод во вкладке «Моды», чтобы его карта появилась в списке.';
          } else {
            disabledNote.style.display = 'none';
            disabledNote.textContent = '';
          }
        }

        const stockGroup = document.createElement('optgroup');
        stockGroup.label = 'СТАНДАРТНЫЕ КАРТЫ BEAMNG';
        (d.stock_maps || []).forEach(m => {
          const opt = document.createElement('option');
          opt.value = m.path;
          opt.innerText = `${String(m.name).replace(/\.zip$/i, '')} · стандартная`;
          if (m.path === d.current_map) opt.selected = true;
          stockGroup.appendChild(opt);
        });
        sel.appendChild(stockGroup);
        if (d.current_map && !Array.from(sel.options).some(o => o.value === d.current_map)) {
          const current = document.createElement('option');
          current.value = d.current_map;
          current.textContent = 'Текущая карта (нет в списке)';
          sel.prepend(current);
          sel.value = d.current_map;
        }
        if (!sel.options.length) sel.innerHTML = '<option value="">Карт нет</option>';
        document.getElementById('map-load-note').textContent = sel.value ? '' : 'Список карт пуст.';
        document.getElementById('map-retry').hidden = !!sel.value;
        updateMapPreview(sel.value);
      } catch (e) {
        console.error(e);
        document.getElementById('mapSelect').innerHTML = '<option value="">Карты недоступны</option>';
        document.getElementById('map-load-note').textContent = 'Не удалось загрузить карты.';
        document.getElementById('map-retry').hidden = false;
      }
    }

    function onMapSelectChange(val) {
      updateMapPreview(val);
    }

    function updateMapApplyLabel() {
      const box = document.getElementById('restartAfterMapChange');
      const btn = document.getElementById('map-apply-btn');
      if (!box || !btn) return;
      btn.textContent = box.checked ? 'Сменить карту и перезапустить' : 'Сохранить карту без перезапуска';
      btn.title = box.checked
        ? 'Записать карту и перезапустить сервер — игроки отключатся'
        : 'Записать карту; она применится при следующем запуске сервера';
    }

    async function applySelectedMap() {
      const mapPath = document.getElementById('custom-map-details').open ? document.getElementById('customMapInput').value.trim() : document.getElementById('mapSelect').value;
      if (!mapPath) return toast('Укажите путь к карте', 'error');
      if (!MAP_PATH_RE.test(mapPath)) {
        return toast('Неверный путь. Ожидается /levels/<имя>/info.json без кавычек и переводов строк.', 'error');
      }
      const restart = document.getElementById('restartAfterMapChange').checked;
      if (restart && restartCountdownActive()) {
        return toast('Идёт отсчёт перезапуска. Дождитесь его или отмените в баннере.', 'warning');
      }
      const players = currentServerStale ? 'Число игроков неизвестно.' : `Игроков на сервере: ${currentServerPlayers}.`;
      if (!(await uiConfirm(`Установить карту "${formatMapName(mapPath)}"?\n${players}${restart ? '\nЗапустится отсчёт 30 секунд; перезапуск можно отменить в панели.' : ''}`, { title: 'Сменить карту', okLabel: 'Применить', tone: 'primary' }))) return;

      toast('Применение новой карты...', 'info');
      try {
        const res = await fetch('/api/maps/set', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({map: mapPath, restart})
        });
        const d = await res.json().catch(() => ({}));
        if (!res.ok || !d.success) {
          if (d && (d.code === 'restart_scheduled' || d.code === 'restart_cancelled')) {
            applyScheduledRestart(d);
            toast(d.error || 'Перезапуск уже запланирован.', 'warning');
            return;
          }
          toast(d.error || `Не удалось установить карту (${res.status})`, 'error');
          return;
        }
        if (d.restart) {
          restartCountdownApply(d.restart);
          toast('Карта установлена. Отсчёт перезапуска: 30 секунд.', 'success');
        } else {
          toast('Карта успешно установлена!', 'success');
        }
        if (d.finish_cleared) {
          toast('Точка финиша сброшена: она была с прежней карты. Сервер выберет новую автоматически.', 'warning');
        }
        fetchMaps();
        setTimeout(updateStatus, 1500);
      } catch (e) {
        toast(`Ошибка применения карты: ${e.message}`, 'error');
      }
    }

