    // State
    let currentInGameTime = '12:00';
    let timeSliderDirty = false;
    let currentTimeFrozen = false;
    let currentTimeDayLength = 1800;
    let currentTimeAvailable = true;
    // Kept briefly after a successful command so a poll that still carries
    // the previous snapshot cannot flip the toggle back under the user.
    let timeFreezePendingUntil = 0;
    let timeDayLengthPendingUntil = 0;
    let currentServerOnline = false;
    let currentServerPlayers = 0;
    let currentServerStale = true;
    let currentServerPhase = null;
    let telemetryUpdated = '';
    let telemetryStale = true;
    let activeTab = 'status';

    // Event phase vocabulary is shared by the Events screen and the status rail.
    const EVENT_PHASE_LABELS = {
      idle: 'Ожидание',
      ready: 'Проверка готовности',
      countdown: 'Отсчёт перед стартом',
      racing: 'Идёт заезд',
      intermission: 'Пауза перед финалом',
      finished: 'Финиш'
    };
    const EVENT_PHASE_BADGES = {
      idle: 'Ожидание',
      ready: 'Готовность',
      countdown: 'Отсчёт',
      racing: 'Заезд',
      intermission: 'Пауза',
      finished: 'Финиш'
    };
    const EVENT_PHASE_HINTS = {
      idle: 'Заезд не запущен',
      ready: 'Подтвердите готовность в игре — отсчёт до старта',
      countdown: 'Приготовьтесь — старт скоро',
      racing: 'Гонка идёт',
      intermission: 'Отбор завершён, финал начнётся через несколько секунд',
      finished: 'Заезд завершён'
    };

    // Chat feed state: parsed [CHAT] entries plus panel sends not yet seen in the log.
    let chatIncoming = [];
    let chatSent = [];
    let chatFeedInFlight = false;
    let chatFeedError = false;
    let chatFeedErrorAt = '';
    let chatForceScroll = false;
    let chatWidgetOpen = false;
    const LOG_SEARCH_LINES = 150;

    // Mods State
    let rawActiveMods = [];
    let rawDisabledMods = [];
    let rawBackupMods = [];
    let currentFilter = 'all'; // 'all', 'active', 'disabled', 'backup'
    let selectedMods = new Set();
    let sortCol = 'name';
    let sortDir = 'asc';
    let modsLoaded = false;
    let modsLoadError = '';
    let modsStale = false;
    let modsUpdatedAt = '';

    // Server Plugins State
    let serverPlugins = [];
    let serverPluginsLoaded = false;
    let serverPluginsLoadError = '';
    let serverPluginsStale = false;
    let serverPluginsUpdatedAt = '';
    let currentEditingPlugin = null;
    let pluginModalReturnFocus = null;

    // Folder Sync State
    let syncSelectedFiles = [];
    let syncFilesToUpload = [];

    // Events pool state
    let eventsPoolLoaded = false;
    const evControlState = {
      poolLoaded: false,
      online: false,
      poolCount: 0,
      phase: 'idle',
      mode: 'race',
      finish: null
    };
    let evPlayers = [];
    let evSelectionInitialized = false;
    let evUnselectedIds = new Set();
    let evPlayersFetchAt = 0;
    let evPlayersUpdated = 0;
    let evPlayersFresh = false;
    let evPlayersFetchPromise = null;
    let evSaveInFlight = 0;
    let evSavePromise = null;

    // Modal open/close primitive shared by every inline dialog. UI state lives
    // in classes/ARIA so CSS can animate; focus and promises never wait for a
    // transition. `inert`/`aria-hidden` are applied to closing dialogs at once.
    function p0ModalIsOpen(overlay) {
      return !!(overlay && overlay.classList && overlay.classList.contains('is-open'));
    }

    function p0SetModalOpen(overlay, open) {
      if (!overlay) return;
      if (open) {
        overlay.classList.add('is-open');
        overlay.removeAttribute('inert');
        overlay.setAttribute('aria-hidden', 'false');
      } else {
        overlay.classList.remove('is-open');
        overlay.setAttribute('aria-hidden', 'true');
        overlay.setAttribute('inert', '');
      }
    }
    window.p0ModalIsOpen = p0ModalIsOpen;
    window.p0SetModalOpen = p0SetModalOpen;

    // Persistent inline error next to a control (power/time/config/backup).
    // Unlike a toast it stays until the next successful action clears it.
    function panelInlineError(key, anchor, message) {
      if (!key) return null;
      const id = 'inline-error-' + key;
      let el = document.getElementById(id);
      if (!el) {
        if (!message) return null;
        el = document.createElement('div');
        el.id = id;
        el.className = 'p0-note is-error inline-error';
        el.setAttribute('role', 'alert');
        el.setAttribute('aria-live', 'assertive');
        el.setAttribute('aria-atomic', 'true');
        el.hidden = true;
        if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(el, anchor.nextSibling);
        else if (document.body) document.body.appendChild(el);
        else return null;
      }
      if (!message) {
        el.textContent = '';
        el.hidden = true;
        return el;
      }
      el.textContent = String(message);
      el.hidden = false;
      return el;
    }

    function clearInlineError(key) {
      return panelInlineError(key, null, '');
    }

    function inlineErrorAnchor(selector, fallbackId) {
      return (selector && document.querySelector(selector))
        || (fallbackId && document.getElementById(fallbackId))
        || null;
    }

    const TOAST_LIMIT = 4;
    function toast(msg, type = 'info') {
      const container = document.getElementById('toast-container');
      if (!container) return;
      // One live mechanism per toast: each toast carries role=alert/status,
      // the container itself must not be an aria-live region.
      container.removeAttribute('aria-live');
      container.removeAttribute('aria-atomic');
      const textValue = String(msg === null || msg === undefined ? '' : msg);
      // Collapse identical toasts fired by a re-rendering poll or double click.
      const duplicate = Array.from(container.querySelectorAll('.toast:not(.is-leaving)'))
        .find(el => el.dataset.message === textValue);
      if (duplicate) return;
      const isError = type === 'error';
      while (container.children.length >= TOAST_LIMIT) {
        container.firstElementChild.remove();
      }
      const t = document.createElement('div');
      t.className = `toast toast-${type}`;
      t.dataset.message = textValue;
      t.setAttribute('role', isError ? 'alert' : 'status');
      const text = document.createElement('span');
      text.className = 'toast-text';
      text.innerText = textValue;
      t.appendChild(text);

      const close = document.createElement('button');
      close.type = 'button';
      close.className = 'toast-close';
      close.setAttribute('aria-label', window.ki18n ? window.ki18n.t('Закрыть уведомление') : 'Закрыть уведомление');
      close.textContent = '×';
      t.appendChild(close);

      // Errors must stay readable: 8 s plus a manual close button. Hover and
      // keyboard focus pause the countdown so it never vanishes mid-read.
      const ttl = isError ? 8000 : type === 'warning' ? 5000 : 3500;
      let remaining = ttl;
      let started = 0;
      let timer = null;
      let paused = false;
      const remove = () => {
        if (t.classList.contains('is-leaving')) return;
        if (timer !== null) clearTimeout(timer);
        t.classList.add('is-leaving');
        setTimeout(() => t.remove(), 130);
      };
      const schedule = () => {
        started = Date.now();
        timer = setTimeout(remove, Math.max(250, remaining));
      };
      const pause = () => {
        if (paused || timer === null) return;
        paused = true;
        clearTimeout(timer);
        timer = null;
        remaining -= Date.now() - started;
      };
      const resume = () => {
        if (!paused) return;
        paused = false;
        schedule();
      };
      close.addEventListener('click', remove);
      t.addEventListener('mouseenter', pause);
      t.addEventListener('mouseleave', resume);
      t.addEventListener('focusin', pause);
      t.addEventListener('focusout', (event) => {
        if (!t.contains(event.relatedTarget)) resume();
      });

      container.appendChild(t);
      requestAnimationFrame(() => t.classList.add('is-visible'));
      schedule();
    }

    // One confirmation primitive for legacy modules: uses the modal dialog
    // once p0.js is loaded and falls back to the native prompt otherwise.
    function uiConfirm(message, options = {}) {
      const tr = (value) => (window.ki18n ? window.ki18n.t(value) : value);
      if (window.P0 && typeof window.P0.confirm === 'function') {
        return window.P0.confirm({
          title: tr(options.title || 'Подтверждение'),
          text: tr(message),
          okLabel: tr(options.okLabel || 'Подтвердить'),
          tone: options.tone || 'primary'
        });
      }
      return Promise.resolve(confirm(message));
    }

    // One pluralisation helper for simple counted nouns (mods, players, ...).
    // The caller passes translated forms keyed by Intl.PluralRules categories.
    function pluralForm(count, forms) {
      var n = Math.abs(Number(count) || 0);
      var lang = document.documentElement.lang || 'en';
      var category = 'other';
      try { category = new Intl.PluralRules(lang).select(n); } catch (e) {}
      return forms[category] || forms.other || forms.many || forms.one || '';
    }

    // Shared API helper: checks res.ok, parses JSON safely, throws on {error}.
    const API_TIMEOUT_MS = 8000;

    async function api(path, options = {}) {
      const opts = Object.assign({}, options);
      const timeoutMs = Number(opts.timeout) > 0 ? Number(opts.timeout) : API_TIMEOUT_MS;
      delete opts.timeout;
      const ctrl = new AbortController();
      opts.signal = ctrl.signal;
      const timer = setTimeout(() => ctrl.abort(), timeoutMs);
      try {
        const res = await fetch(path, opts);
        const text = await res.text();
        let data = {};
        if (text) {
          try {
            data = JSON.parse(text);
          } catch (e) {
            data = { raw: text };
          }
        }
        if (!res.ok || (data && data.error)) {
          const msg = (data && (data.error || data.message)) || `HTTP ${res.status}`;
          const err = new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
          err.status = res.status;
          err.data = data;
          throw err;
        }
        return data;
      } catch (e) {
        if (e && e.name === 'AbortError') {
          throw new Error('Таймаут запроса (сервер не ответил)');
        }
        throw e;
      } finally {
        clearTimeout(timer);
      }
    }

    // Disable a button for the duration of an async action and restore it afterwards.
    async function withBusy(target, fn) {
      const el = typeof target === 'string'
        ? (document.getElementById(target) || document.querySelector(target))
        : target;
      if (!el) return fn();
      if (el.dataset.busy === '1') return null;
      const wasDisabled = el.disabled;
      el.dataset.busy = '1';
      el.setAttribute('aria-busy', 'true');
      el.disabled = true;
      try {
        return await fn();
      } finally {
        delete el.dataset.busy;
        el.removeAttribute('aria-busy');
        el.disabled = wasDisabled;
        // Power buttons get their real state from /api/status; re-apply it
        // so a completed action cannot leave an impossible button enabled.
        if (typeof el.id === 'string' && (el.id.indexOf('btn-power-') === 0 || el.id === 'status-primary-action' || el.id === 'status-stop-action')) {
          setPowerControlsState(currentServerOnline);
        }
        if (el.closest('#pane-time') && typeof renderTimeAvailability === 'function') renderTimeAvailability();
        if (el.closest('#pane-telemetry') && typeof renderTelemetryAvailability === 'function') renderTelemetryAvailability();
      }
    }

    window.uiConfirm = uiConfirm;
    window.addEventListener('unhandledrejection', (event) => {
      console.error('Unhandled promise rejection:', event.reason);
    });

    // Only real, visible tabs take part in roving tabindex and arrow navigation.
    function isVisibleNavTab(el) {
      return !!(el && !el.hidden && !el.disabled && el.getAttribute('aria-hidden') !== 'true');
    }

    function getVisibleNavTabs(tablist) {
      if (!tablist) return [];
      return Array.from(tablist.querySelectorAll('.nav-item[role="tab"]')).filter(isVisibleNavTab);
    }

    // Keep the active sidebar row inside the scrollable nav without smooth
    // scrolling (instant, so it never fights prefers-reduced-motion).
    function scrollActiveNavIntoView(tabId) {
      const nav = document.querySelector('.sidebar-nav');
      if (!nav) return;
      const active = (tabId && nav.querySelector(`.nav-item[data-tab="${tabId}"]`))
        || nav.querySelector('.nav-item.active');
      if (!active) return;
      if (typeof active.scrollIntoView === 'function' && nav.clientHeight > 0) {
        try {
          active.scrollIntoView({ block: 'nearest', inline: 'nearest', behavior: 'auto' });
          return;
        } catch (e) { /* fall through to manual scroll */ }
      }
      const top = active.offsetTop;
      const bottom = top + (active.offsetHeight || 0);
      if (top < nav.scrollTop) nav.scrollTop = Math.max(0, top);
      else if (bottom > nav.scrollTop + nav.clientHeight) nav.scrollTop = Math.max(0, bottom - nav.clientHeight);
    }

    // Navigation Switcher
    function switchNavTab(tabId) {
      if (tabId === 'server-mods') tabId = 'modules';
      if (tabId === 'chat') {
        tabId = 'status';
        if (typeof openChatWidget === 'function') openChatWidget();
      }
      const targetNav = document.querySelector(`.nav-item[data-tab="${tabId}"]`);
      if (targetNav && !isVisibleNavTab(targetNav)) tabId = 'status';
      activeTab = tabId;
      document.body.dataset.tab = tabId;
      const navEls = document.querySelectorAll('.nav-item[data-tab]');
      navEls.forEach(el => {
        const isActive = el.dataset.tab === tabId;
        el.classList.toggle('active', isActive);
        el.setAttribute('aria-selected', isActive ? 'true' : 'false');
        el.tabIndex = isActive ? 0 : -1;
      });
      scrollActiveNavIntoView(tabId);

      document.querySelectorAll('.tab-pane').forEach(el => {
        const isActive = el.id === `pane-${tabId}`;
        el.classList.toggle('active', isActive);
        el.setAttribute('aria-hidden', isActive ? 'false' : 'true');
      });

      if (tabId === 'status') { fetchStatusLogs(); }
      if (tabId === 'maps') { fetchMaps(); }
      if (tabId === 'mods') { fetchMods(); }
      if (tabId === 'logs') { fetchLogs(); }
      if (tabId === 'config') { fetchConfig(); }
      if (tabId === 'events') { fetchEventsPool(); fetchEventsStatus(); fetchEventsPlayers(); fetchEventsTracks(); }
      if (tabId === 'race-settings') { fetchEventsPool(); fetchEventsStatus(); fetchEventsTracks(); }
      if (tabId === 'telemetry') { fetchTelemetryStats(); }
        if (tabId === 'events' && window.P0) { window.P0.onShowEvents(); }
        if (tabId === 'calendar' && window.P0) { window.P0.onShowCalendar(); }
        if (tabId === 'history' && window.P0) { window.P0.onShowHistory(); }
       if (tabId === 'system' && window.P0) { window.P0.onShowSystem(); }
       if (tabId === 'modules') {
         if (window.P0) { window.P0.onShowModules(); }
         if (typeof hasRole === 'function' && hasRole('admin')) { fetchServerPlugins(); }
       }

      updateMobileTopbarTitle(tabId);
      updateMobileQuickNav(tabId);

      // On a phone the drawer should get out of the way after choosing a tab.
      closeMobileSidebar();
    }

    // The phone top bar shows the current section; the server name lives in
    // the drawer brand instead.
    function updateMobileTopbarTitle(tabId) {
      const el = document.getElementById('mobile-topbar-name');
      if (!el) return;
      const nav = document.querySelector(`.nav-item[data-tab="${tabId}"]`);
      const label = nav ? nav.querySelector('span[data-i18n]') : null;
      el.textContent = label ? label.textContent.trim() : 'BeamMP Control';
    }

    // Keep the bottom quick nav in step with the active tab, whichever tab was
    // chosen (quick nav, drawer or a button inside a screen). "More" is marked
    // when the current screen lives only in the drawer.
    function updateMobileQuickNav(tabId) {
      const nav = document.getElementById('mobileQuickNav');
      if (!nav) return;
      const quickTabs = Array.from(nav.querySelectorAll('.mobile-quicknav-btn[data-quick-tab]'));
      quickTabs.forEach(el => {
        const isActive = el.dataset.quickTab === tabId;
        el.classList.toggle('active', isActive);
        if (isActive) el.setAttribute('aria-current', 'page');
        else el.removeAttribute('aria-current');
      });
      const more = document.getElementById('mobileQuicknavMore');
      if (more) {
        const isOther = !quickTabs.some(el => el.dataset.quickTab === tabId);
        more.classList.toggle('active', isOther);
        if (isOther) more.setAttribute('aria-current', 'true');
        else more.removeAttribute('aria-current');
      }
    }

    // Roving tabindex + arrow-key navigation for the sidebar tablist.
    // Arrows only move focus; Enter/Space activates through the button's
    // native click, so keyboard navigation does not close the drawer.
    // Hidden/disabled tabs (Config for operator, disabled features) are
    // skipped and never become a focus stop.
    function initNavTabKeyboard() {
      const tablist = document.querySelector('.sidebar-nav[role="tablist"]');
      if (!tablist) return;
      tablist.addEventListener('keydown', (event) => {
        const navKeys = ['ArrowDown', 'ArrowUp', 'ArrowLeft', 'ArrowRight', 'Home', 'End'];
        if (!navKeys.includes(event.key)) return;
        const tabs = getVisibleNavTabs(tablist);
        const current = tabs.indexOf(document.activeElement);
        if (current === -1) return;
        event.preventDefault();
        let next = current;
        if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
          next = current + 1;
          if (next >= tabs.length) return;
        } else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') {
          next = current - 1;
          if (next < 0) return;
        } else if (event.key === 'Home') {
          next = 0;
        } else if (event.key === 'End') {
          next = tabs.length - 1;
        }
        const target = tabs[next];
        if (!target || target === document.activeElement) return;
        tabs.forEach(tab => { tab.tabIndex = -1; });
        target.tabIndex = 0;
        target.focus();
        scrollActiveNavIntoView(target.dataset.tab);
      });
    }

    function formatMapName(path) {
      if (!path) return 'Не выбрана';
      const m = path.match(/\/levels\/([^/]+)\//);
      if (m && m[1]) {
        return m[1].replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase());
      }
      return path;
    }

    // Status Polling
    let statusInFlight = false;

    // Hidden tabs do not poll; returning to the page refreshes immediately.
    function pageVisible() {
      return !document.hidden;
    }

    function refreshAfterVisible() {
      if (!pageVisible()) return;
      updateStatus();
      restartCountdownSync();
      if (chatWidgetOpen) fetchChatFeed();
      if (activeTab === 'status') fetchStatusLogs();
      else if (activeTab === 'logs') fetchLogs();
      else if (activeTab === 'events' || activeTab === 'race-settings') { fetchEventsStatus(); fetchEventsTracks(true); }
      else if (activeTab === 'telemetry') fetchTelemetryStats();
    }
    document.addEventListener('visibilitychange', refreshAfterVisible);

    function setPowerControlsState(online) {
      const start = document.getElementById('btn-power-start');
      const stop = document.getElementById('btn-power-stop');
      const restart = document.getElementById('btn-power-restart');
      const apply = (el, disabled, title) => {
        if (!el || el.dataset.busy === '1') return;
        el.disabled = disabled;
        el.title = title;
      };
      apply(start, currentServerStale || online, online ? 'Сервер уже запущен' : 'Запустить сервер');
      apply(stop, currentServerStale || !online, online ? 'Остановить сервер' : 'Сервер уже остановлен');
      apply(restart, currentServerStale || !online, online ? 'Перезапустить сервер' : 'Сервер остановлен — сначала запустите его');
      apply(document.getElementById('status-stop-action'), currentServerStale || !online, 'Остановить сервер');

      const primary = document.getElementById('status-primary-action');
      if (primary && primary.dataset.busy !== '1') {
        primary.disabled = currentServerStale;
        primary.textContent = online ? 'Перезапустить' : 'Запустить сервер';
        primary.className = 'btn btn-primary status-primary-btn';
        primary.title = currentServerStale ? 'Данные устарели' : primary.textContent;
      }
    }

    function statusPrimaryAction(btn) {
      return serverAction(currentServerOnline ? 'restart' : 'start', btn);
    }

    function updateStatusRace(race, serverNow) {
      const row = document.getElementById('status-race-row');
      const phaseEl = document.getElementById('status-race-phase');
      const timerEl = document.getElementById('status-race-timer');
      if (!row || !phaseEl || !timerEl) return;

      const st = race || {};
      const phase = st.phase || 'idle';
      row.dataset.phase = phase;
      phaseEl.textContent = EVENT_PHASE_LABELS[phase] || 'Ожидание';

      if (phase === 'ready') {
        const deadline = Number(st.ready_deadline) || 0;
        if (deadline > 0) {
          const nowSec = Number(serverNow) > 0 ? Number(serverNow) : Date.now() / 1000;
          timerEl.textContent = formatRaceClock(Math.max(0, Math.ceil(deadline - nowSec)));
          timerEl.title = 'До старта';
        } else {
          const total = Number(st.ready_total) || 0;
          timerEl.textContent = total > 0
            ? `${Number(st.ready_count) || 0}/${total}` : '—';
          timerEl.title = 'Проверка готовности';
        }
      } else if (phase === 'countdown') {
        timerEl.textContent = formatRaceClock(Math.ceil((Number(st.countdown) || 0) / 2));
        timerEl.title = 'До старта';
      } else if (phase === 'racing') {
        timerEl.textContent = formatRaceClock(st.elapsed);
        timerEl.title = 'Время заезда';
      } else if (phase === 'finished') {
        timerEl.textContent = st.elapsed ? formatRaceClock(st.elapsed) : '—';
        timerEl.title = 'Заезд завершён';
      } else {
        timerEl.textContent = '—';
        timerEl.title = '';
      }
    }

    function applyFeatureAvailability(features) {
      const availability = {
        events: !features || features.events !== false,
        'race-settings': !features || features.events !== false,
        time: !features || features.time !== false,
      };

      Object.entries(availability).forEach(([tab, available]) => {
        const nav = document.querySelector(`.nav-item[data-tab="${tab}"]`);
        if (!nav) return;
        nav.hidden = !available;
        nav.disabled = !available;
        nav.setAttribute('aria-hidden', available ? 'false' : 'true');
      });

      if (((activeTab === 'events' || activeTab === 'race-settings') && !availability.events)
          || (activeTab === 'time' && !availability.time)) {
        switchNavTab('status');
      }
    }

    async function updateStatus() {
      if (statusInFlight) return;
      statusInFlight = true;
      try {
        const d = await api('/api/status');
        applyFeatureAvailability(d.features);

        currentServerOnline = !!d.online;
        currentServerPlayers = Number(d.players) || 0;
        currentServerStale = false;
        document.getElementById('status-players-note').textContent = d.online ? 'онлайн · состав скрыт' : 'сервер остановлен';
        currentServerPhase = (d.race && d.race.phase) || 'idle';
        if (typeof renderTelemetryAvailability === 'function') renderTelemetryAvailability();

        // One canonical state readout lives in the status rail. The mobile
        // topbar keeps a compact duplicate because the rail is off-screen there.
        const rail = document.getElementById('status-rail');
        const stateEl = document.getElementById('status-state-text');
        if (rail) rail.dataset.state = d.online ? 'online' : 'offline';
        if (stateEl) stateEl.textContent = d.online ? 'В сети' : 'Остановлен';

        const mobBadge = document.getElementById('mobile-status-badge');
        const mobText = document.getElementById('mobile-status-text');
        if (mobBadge) mobBadge.className = `badge-status ${d.online ? 'badge-online' : 'badge-offline'} mobile-topbar-status`;
        if (mobText) mobText.innerText = d.online ? 'В сети' : 'Не в сети';

        // Power controls: only actions that make sense for the real state.
        setPowerControlsState(currentServerOnline);

        // Server name & players
        document.getElementById('header-server-name').innerText = d.server_name;
        document.getElementById('overview-players').innerText = `${d.players} / ${d.max_players}`;

        const addrEl = document.getElementById('status-hero-addr');
        if (addrEl) addrEl.innerText = `порт ${d.port}`;
        const upEl = document.getElementById('status-hero-uptime');
        if (upEl) {
          const up = String(d.uptime || '0m').replace('h', ' ч').replace('m', ' мин');
          upEl.innerText = d.online ? (window.ki18n ? window.ki18n.t('работает {value}') : 'работает {value}').replace('{value}', window.ki18n && document.documentElement.lang !== 'ru' ? String(d.uptime || '0m').replace('h', ' h ').replace('m', ' min') : up) : 'сервер не запущен';
        }

        // Map
        const mapName = formatMapName(d.map);
        document.getElementById('overview-map').innerText = mapName;
        document.getElementById('overview-map-sub').innerText = d.map;

        // Time of day is owned by the sidebar badge and the Time screen.
        // A missing/stale time value from the mod is shown as unknown, not 12:00.
        const timeAvailable = d.time_available !== false;
        document.getElementById('time-unavailable').hidden = timeAvailable;
        const displayTime = timeAvailable ? (d.time || '--:--') : '--:--';
        const timeSource = d.time_source || '';
        currentInGameTime = timeAvailable ? d.time : '';
        const navTime = document.getElementById('nav-time-badge');
        if (navTime) navTime.innerText = displayTime;
        const timeHero = document.getElementById('time-hero-clock');
        if (timeHero) timeHero.innerText = displayTime;

        // Freeze and day length are owned by the mod but shown here.  A
        // freshly sent command wins over the previous snapshot for a moment.
        currentTimeAvailable = timeAvailable;
        if (Date.now() >= timeFreezePendingUntil) {
          currentTimeFrozen = d.time_frozen === true;
        }
        const polledDayLength = Number(d.time_day_length);
        if (Date.now() >= timeDayLengthPendingUntil && polledDayLength > 0) {
          currentTimeDayLength = polledDayLength;
        }

        const runState = document.getElementById('time-run-state');
        if (runState) {
          runState.innerText = !timeAvailable ? 'Время недоступно'
            : (currentTimeFrozen ? 'Время заморожено' : 'Время идёт');
          runState.title = timeSource ? `Источник времени: ${timeSource}` : '';
          runState.dataset.source = timeSource || 'unknown';
          runState.dataset.frozen = currentTimeFrozen ? '1' : '0';
        }

        if (timeAvailable) updatePhaseBadge(d.time);
        else document.getElementById('time-phase-badge').innerText = 'Нет данных';
        if (typeof renderTimeAvailability === 'function') renderTimeAvailability();

        if (typeof renderTimeControls === 'function') renderTimeControls();

        // Keep the canonical Time slider and preview honest while the user is
        // not holding an unapplied selection.
        const timeSlider = document.getElementById('timeSlider');
        if (timeSlider && !timeSliderDirty) {
          const mins = timeToMinutes(timeAvailable ? d.time : '');
          if (mins >= 0) {
            timeSlider.value = String(mins);
            timeSlider.setAttribute('aria-valuetext', d.time);
            const preview = document.getElementById('slider-preview-time');
            if (preview) preview.innerText = `${panelT('Выбрано:')} ${d.time}`;
          }
        }

        updateStatusRace(d.race, d.updated_at_ts);

        // Nav badges come from the global status poll, so they stay current
        // even when the Events tab is not open.
        const eventBadge = document.getElementById('nav-events-badge');
        if (eventBadge) {
          const phase = (d.race && d.race.phase) || 'idle';
          eventBadge.textContent = EVENT_PHASE_BADGES[phase] || 'Ожидание';
        }

        // Mod count lives in the sidebar badge only.
        document.getElementById('nav-mods-count').innerText = d.active_mods_count || 0;

        // Hardware vitals are owned by the compact sidebar bars.
        const sbCpuText = document.getElementById('sb-cpu-text');
        const sbCpuBar = document.getElementById('sb-cpu-bar');
        if (sbCpuText) sbCpuText.innerText = `${d.cpu}%`;
        if (sbCpuBar) sbCpuBar.style.transform = `scaleX(${Math.min(Math.max(d.cpu, 0), 100) / 100})`;

        const sbRamText = document.getElementById('sb-ram-text');
        const sbRamBar = document.getElementById('sb-ram-bar');
        if (sbRamText) sbRamText.innerText = `${d.memory_mb} MB`;
        if (sbRamBar) sbRamBar.style.transform = `scaleX(${Math.min(Math.max((d.memory_mb / 2048) * 100, 0), 100) / 100})`;

        if (d.disk) {
          const sbDiskText = document.getElementById('sb-disk-text');
          const sbDiskBar = document.getElementById('sb-disk-bar');
          if (sbDiskText) sbDiskText.innerText = `${d.disk.free_str} свободно`;
          if (sbDiskBar) {
            sbDiskBar.style.transform = `scaleX(${Math.min(Math.max(d.disk.percent, 0), 100) / 100})`;
            sbDiskBar.className = 'vital-fill'
              + (d.disk.percent > 85 ? ' danger' : d.disk.percent > 70 ? ' warning' : '');
          }
        }

      } catch (e) {
        console.error(e);
        currentServerStale = true;
        currentServerPhase = null;
        if (typeof renderTelemetryAvailability === 'function') renderTelemetryAvailability();
        currentTimeAvailable = false;
        if (typeof renderTimeAvailability === 'function') renderTimeAvailability();
        document.getElementById('time-hero-clock').textContent = '--:--';
        document.getElementById('time-phase-badge').textContent = 'Нет данных';
        document.getElementById('time-run-state').textContent = 'Время недоступно';
        const rail = document.getElementById('status-rail');
        const stateEl = document.getElementById('status-state-text');
        if (rail) rail.dataset.state = 'stale';
        if (stateEl) stateEl.textContent = 'Нет связи';
        const mobBadge = document.getElementById('mobile-status-badge');
        const mobText = document.getElementById('mobile-status-text');
        if (mobBadge) mobBadge.className = 'badge-status badge-stale mobile-topbar-status';
        if (mobText) mobText.innerText = 'Нет связи';
        const upEl = document.getElementById('status-hero-uptime');
        if (upEl) upEl.innerText = 'данные устарели';
        setPowerControlsState(currentServerOnline);
        document.getElementById('status-players-note').textContent = 'данные устарели';
        ['overview-players', 'overview-map', 'overview-map-sub', 'status-race-phase', 'status-race-timer'].forEach(id => { document.getElementById(id).textContent = '—'; });
      } finally {
        statusInFlight = false;
      }
    }

    function timeToMinutes(timeStr) {
      const parts = String(timeStr || '').split(':');
      const h = parseInt(parts[0], 10);
      const m = parseInt(parts[1], 10);
      if (Number.isNaN(h) || Number.isNaN(m)) return -1;
      return ((h * 60 + m) % 1440 + 1440) % 1440;
    }

    // Dynamic time labels need the active language at the moment they render.
    function panelT(text) {
      return window.ki18n ? window.ki18n.t(text) : text;
    }

    function timeUnit(ru, other) {
      return document.documentElement.lang && document.documentElement.lang !== 'ru' ? other : ru;
    }

    function timeGapMinutes(fromStr, toStr) {
      const from = timeToMinutes(fromStr);
      const to = timeToMinutes(toStr);
      if (from < 0 || to < 0) return 0;
      const raw = Math.abs(to - from);
      return Math.min(raw, 1440 - raw);
    }

    function updatePhaseBadge(timeStr) {
      if (!timeStr) return;
      const h = parseInt(String(timeStr).split(':')[0], 10);
      let phase = 'День';
      if (h >= 0 && h < 5) phase = 'Полночь';
      else if (h >= 5 && h < 8) phase = 'Рассвет';
      else if (h >= 8 && h < 17) phase = 'День';
      else if (h >= 17 && h < 20) phase = 'Закат';
      else if (h >= 20) phase = 'Сумерки';

      const badge = document.getElementById('time-phase-badge');
      if (badge) badge.innerText = phase;
    }

    setInterval(() => { if (pageVisible()) updateStatus(); }, 2000);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', updateStatus);
    else updateStatus();

    // Server Actions
    function powerErrorAnchor() {
      return inlineErrorAnchor('.status-power-actions', 'status-rail');
    }

    async function serverAction(action, btn) {
      if (restartCountdownActive()) {
        toast('Идёт отсчёт перезапуска. Дождитесь его или нажмите «Отменить» в баннере.', 'warning');
        return;
      }
      if (currentServerStale) {
        const msg = 'Нет связи с панелью — действие отменено';
        toast(msg, 'error');
        panelInlineError('power', powerErrorAnchor(), panelT(msg));
        return;
      }
      if (action === 'start' && currentServerOnline) {
        toast('Сервер уже запущен', 'info');
        return;
      }
      if ((action === 'stop' || action === 'restart') && !currentServerOnline) {
        toast('Сервер остановлен — сначала запустите его', 'info');
        return;
      }

      const playersNote = currentServerOnline
        ? `Сейчас на сервере игроков: ${currentServerPlayers}.`
        : 'Сервер сейчас остановлен.';
      const confirmations = {
        start: 'Запустить сервер BeamMP?',
        stop: `Остановить сервер BeamMP?\n\n${playersNote}\nВсе игроки будут отключены.`,
        restart: `Перезапустить сервер BeamMP?\n\n${playersNote}\nЗапустится отсчёт 30 секунд — перезапуск можно отменить в панели.`
      };
      const okServerAction = await uiConfirm(confirmations[action] || 'Выполнить действие с сервером?', {
        title: action === 'restart' ? 'Перезапуск сервера' : 'Управление сервером',
        okLabel: action === 'stop' ? 'Остановить' : action === 'restart' ? 'Перезапустить' : 'Запустить',
        tone: action === 'stop' ? 'danger' : 'primary'
      });
      if (!okServerAction) return;

      const labels = { start: 'запуск', stop: 'остановка', restart: 'перезапуск' };
      const label = labels[action] || action;
      return withBusy(btn, async () => {
        toast(`Отправка команды: ${label}...`, 'info');
        try {
          const d = await api('/api/server/action', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({action}),
            timeout: 30000
          });
          if (action === 'restart') {
            restartCountdownApply(d && d.restart ? d.restart : {active: true, seconds_left: 30, reason: 'restart'});
            toast('Отсчёт перезапуска: 30 секунд. Отмена — в баннере.', 'info');
          } else {
            toast(`Сервер: ${label} выполнен${action === 'stop' ? 'а' : ''}`, 'success');
          }
          clearInlineError('power');
          setTimeout(updateStatus, 1500);
        } catch (e) {
          if (e && e.data && e.data.code === 'restart_scheduled') {
            restartCountdownSync();
            toast('Перезапуск уже запланирован.', 'warning');
            return;
          }
          const msg = `Ошибка ${label === 'запуск' ? 'запуска' : label === 'остановка' ? 'остановки' : 'перезапуска'}: ${e.message}`;
          toast(msg, 'error');
          panelInlineError('power', powerErrorAnchor(), panelT(msg));
        }
      });
    }

