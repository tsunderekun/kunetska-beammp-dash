/* ==========================================================================
   p0.js — dashboard UI for the /api/p0/ contract
   --------------------------------------------------------------------------
   Owns: race history, seasons, player profiles, incidents, mod manifest,
   backups, schedules, RBAC and audit.

   Hooks into the existing panel only through:
     · window.P0.onShowHistory / window.P0.onShowSystem (called by switchNavTab)
     · the existing global api(), toast() and modal/toast classes
   Everything else is self-contained. All HTTP goes through credentials-included
   fetch (window.api already does that) and every render is HTML-escaped.
   ========================================================================== */

(function () {
  'use strict';

  var ACTIVE_ROLES = ['admin', 'operator', 'viewer'];
  var MOD_SIZE_LIMIT = 500 * 1024 * 1024;

  var state = {
    user: '',
    users: [],
    role: 'viewer',
    roleKnown: false,
    seasons: [],
    seasonId: '',
    history: [],
    historyLimit: 50,
    players: [],
    incidents: [],
    timeline: [],
    timelineRaceId: '',
    analyticsDays: 30,
    analyticsSummary: null,
    analyticsPlayers: [],
    analyticsPending: false,
    calendar: [],
    incidentRaceId: '',
    incidentPlayer: '',
    incidentKind: '',
    backups: [],
    schedules: [],
    crashEvents: [],
    crashSnapshots: [],
    crashHealth: null,
    integrity: [],
    integrityLoaded: false,
    manifest: null,
    bundleStatus: null,
    bundleSnapshots: [],
    modules: [],
    moduleRevision: '',
    bundleVersion: '',
    historyModuleEnabled: true,
    missions: [],
    missionsTop: [],
    missionsSummary: null,
    missionsModuleEnabled: true,
    missionsPendingRestart: false,
    missionsError: null,
    missionsLoaded: false,
    busRoutes: [],
    busRoutesLoaded: false,
    busRoutesError: null,
    missionsConfig: null,
    missionsClasses: [],
    missionsModVehicles: [],
    missionsConfigLimits: null,
    missionsConfigDirty: false,
    missionsModOverrides: null,
    missionsModScanError: false,
    missionPresets: [],
    missionPresetsError: false,
    appliedMissionPresetId: '',
    modulePresets: [],
    racePresets: [],
    racePresetsError: false,
    appliedPresetId: '',
    systemTab: 'interface',
    calendarError: false,
    busy: {}
  };

  var confirmResolver = null;
  var confirmReturnFocus = null;
  var confirmInert = [];
  var modalReturnFocus = null;
  var live = { players: null, playersAt: 0, moderation: null, moderationAt: 0, timer: null, pending: null, target: null };
  // One cache per open card window: opening the same player twice does not
  // repeat the profile/moderation requests.
  var playerCard = {
    open: false,
    seq: 0,
    cache: {},
    moderation: null,
    moderationPromise: null,
    players: null,
    playersPromise: null,
    lookup: null,
    lookupAt: 0,
    current: null
  };
  var metrics = { timer: null, pending: null, data: null, error: false };
  var modsUpdate = { state: 'idle', available: false };
  var P0_ICON_TRASH = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>';
  var P0_ICON_RESTORE = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg>';
  var P0_ICON_REFRESH = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>';
  var P0_ICON_CHECK = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><polyline points="20 6 9 17 4 12"/></svg>';
  var P0_ICON_PLAY = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><polygon points="6 3 20 12 6 21 6 3"/></svg>';
  var P0_ICON_COPY = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>';
  var P0_ICON_SAVE = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><polyline points="17 21 17 13 7 13 7 21"/><polyline points="7 3 7 8 15 8"/></svg>';

  /* ------------------------------------------------------------------ util */

  function $(id) {
    return document.getElementById(id);
  }

  function p0T(text) {
    return window.ki18n ? window.ki18n.t(text) : text;
  }

  // Units and plural forms follow the active dashboard language.
  function p0Ru() {
    return (document.documentElement.lang || 'ru') === 'ru';
  }

  function p0Esc(value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function p0Pick(obj, keys, fallback) {
    if (!obj || typeof obj !== 'object') return fallback;
    for (var i = 0; i < keys.length; i++) {
      var v = obj[keys[i]];
      if (v !== undefined && v !== null && v !== '') return v;
    }
    return fallback;
  }

  function p0Array(data, keys) {
    if (Array.isArray(data)) return data;
    if (!data || typeof data !== 'object') return [];
    var allKeys = (keys || []).concat(['items', 'data', 'list', 'rows']);
    for (var i = 0; i < allKeys.length; i++) {
      if (Array.isArray(data[allKeys[i]])) return data[allKeys[i]];
    }
    return [];
  }

  function p0Bool(value) {
    return value === true || value === 1 || value === '1' || value === 'true';
  }

  function p0Num(value, fallback) {
    var n = Number(value);
    return isFinite(n) ? n : (fallback === undefined ? 0 : fallback);
  }

  function p0Pad2(value) {
    return (value < 10 ? '0' : '') + value;
  }

  function p0DateFormat(value) {
    var date = new Date(value);
    if (isNaN(date.getTime())) return String(value);
    return p0Pad2(date.getDate()) + '.' + p0Pad2(date.getMonth() + 1) + '.' + date.getFullYear() +
      ', ' + p0Pad2(date.getHours()) + ':' + p0Pad2(date.getMinutes());
  }

  function p0Date(value) {
    if (value === null || value === undefined || value === '') return '—';
    var ms;
    var n = Number(value);
    if (isFinite(n) && n > 0) {
      ms = n > 1e12 ? n : n * 1000;
    } else {
      var parsed = Date.parse(String(value));
      if (isNaN(parsed)) return String(value);
      ms = parsed;
    }
    return p0DateFormat(ms);
  }

  // Epoch seconds, epoch milliseconds or an ISO string -> milliseconds.
  function p0TsMs(value) {
    if (value === null || value === undefined || value === '') return NaN;
    var n = Number(value);
    if (isFinite(n) && n > 0) return n > 1e12 ? n : n * 1000;
    var parsed = Date.parse(String(value));
    return isNaN(parsed) ? NaN : parsed;
  }

  function p0Time(value) {
    if (value === null || value === undefined || value === '') return '—';
    var n = Number(value);
    if (!isFinite(n) || n <= 0) {
      return typeof value === 'string' ? value : '—';
    }
    var minutes = Math.floor(n / 60);
    var seconds = n - minutes * 60;
    return minutes + ':' + (seconds < 10 ? '0' : '') + seconds.toFixed(3);
  }

  // Long durations read better in hours/minutes; race results keep p0Time.
  function p0Duration(value) {
    if (value === null || value === undefined || value === '') return '—';
    var n = Number(value);
    if (!isFinite(n) || n < 0) return typeof value === 'string' ? value : '—';
    var total = Math.round(n);
    var hours = Math.floor(total / 3600);
    var mins = Math.floor((total % 3600) / 60);
    var secs = total % 60;
    var ru = p0Ru();
    if (hours > 0) return ru ? hours + ' ч ' + mins + ' мин ' + secs + ' с' : hours + ' h ' + mins + ' min ' + secs + ' s';
    if (mins > 0) return ru ? mins + ' мин ' + secs + ' с' : mins + ' min ' + secs + ' s';
    return ru ? secs + ' с' : secs + ' s';
  }

  function p0Size(bytes) {
    var n = Number(bytes);
    if (!isFinite(n) || n < 0) return '—';
    var ru = p0Ru();
    if (n < 1024) return n + (ru ? ' Б' : ' B');
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + (ru ? ' КБ' : ' KB');
    if (n < 1024 * 1024 * 1024) return (n / (1024 * 1024)).toFixed(1) + (ru ? ' МБ' : ' MB');
    return (n / (1024 * 1024 * 1024)).toFixed(2) + (ru ? ' ГБ' : ' GB');
  }

  function p0SetNote(id, text, kind, keepRole) {
    var el = $(id);
    if (!el) return;
    el.textContent = text || '';
    el.className = 'p0-note' + (kind ? ' is-' + kind : '');
    el.hidden = !text;
    // Persistent error notes (backups, bundle, presets, ...) announce as alerts
    // once and keep their role until cleared by the next successful action.
    // `keepRole` keeps the shared note as a polite status (mission form fields
    // are linked to the note explicitly with aria-describedby).
    if (text && kind === 'error' && !keepRole) {
      if (el.dataset.p0PrevRole === undefined) {
        el.dataset.p0PrevRole = el.getAttribute('role') || '';
        el.dataset.p0PrevLive = el.getAttribute('aria-live') || '';
      }
      el.setAttribute('role', 'alert');
      el.setAttribute('aria-live', 'assertive');
      el.setAttribute('aria-atomic', 'true');
    } else if (el.dataset.p0PrevRole !== undefined) {
      if (el.dataset.p0PrevRole) el.setAttribute('role', el.dataset.p0PrevRole);
      else el.removeAttribute('role');
      if (el.dataset.p0PrevLive) el.setAttribute('aria-live', el.dataset.p0PrevLive);
      else el.removeAttribute('aria-live');
      el.removeAttribute('aria-atomic');
      delete el.dataset.p0PrevRole;
      delete el.dataset.p0PrevLive;
    }
  }

  // Link a field to its inline error while the error is visible; undo all of
  // it when the error is cleared.
  function p0LinkFieldError(input, error, active) {
    if (!input || !error) return;
    if (!error.id) error.id = (input.id ? input.id + '-error' : 'p0-field-error');
    var errorId = error.id;
    var ids = (input.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
    if (active) {
      if (ids.indexOf(errorId) === -1) ids.push(errorId);
      input.setAttribute('aria-describedby', ids.join(' '));
      input.setAttribute('aria-errormessage', errorId);
      input.setAttribute('aria-invalid', 'true');
    } else {
      ids = ids.filter(function (id) { return id !== errorId; });
      if (ids.length) input.setAttribute('aria-describedby', ids.join(' '));
      else input.removeAttribute('aria-describedby');
      if (input.getAttribute('aria-errormessage') === errorId) input.removeAttribute('aria-errormessage');
      input.removeAttribute('aria-invalid');
    }
  }

  function p0Toast(message, type) {
    if (typeof window.toast === 'function') {
      window.toast(message, type || 'info');
    } else if (window.console) {
      window.console.log('[p0]', type || 'info', message);
    }
  }

  function p0Error(err) {
    if (!err) return 'Неизвестная ошибка';
    return err.message || String(err);
  }

  function p0Fail(noteId, err, prefix, toastIt) {
    var msg = (prefix ? prefix + ': ' : '') + p0Error(err);
    if (err && err.status === 403) msg = (prefix ? prefix + ': ' : '') + 'недостаточно прав (403)';
    p0SetNote(noteId, msg, 'error');
    if (toastIt) p0Toast(msg, 'error');
    return err;
  }

  function p0Guard(key, fn) {
    if (state.busy[key]) return Promise.resolve(null);
    state.busy[key] = true;
    return Promise.resolve()
      .then(fn)
      .catch(function (err) {
        if (window.console) window.console.warn('[p0]', key, err);
        return null;
      })
      .then(function (result) {
        delete state.busy[key];
        return result;
      });
  }

  function p0Busy(button, fn) {
    if (!button) return Promise.resolve().then(fn);
    if (button.dataset.busy === '1') return Promise.resolve(null);
    var wasDisabled = button.disabled;
    button.dataset.busy = '1';
    button.setAttribute('aria-busy', 'true');
    button.disabled = true;
    return Promise.resolve()
      .then(fn)
      .then(function (result) {
        delete button.dataset.busy;
        button.removeAttribute('aria-busy');
        button.disabled = wasDisabled;
        return result;
      }, function (err) {
        delete button.dataset.busy;
        button.removeAttribute('aria-busy');
        button.disabled = wasDisabled;
        throw err;
      });
  }

  function p0JsonBody(payload) {
    return {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload || {})
    };
  }

  // window.api() from index.html; fallback keeps the module usable if the
  // inline script is ever split again.
  function p0Api(path, options) {
    if (typeof window.api === 'function') return window.api(path, options || {});
    var opts = Object.assign({ credentials: 'same-origin' }, options || {});
    return fetch(path, opts).then(function (res) {
      return res.text().then(function (text) {
        var data = {};
        if (text) {
          try { data = JSON.parse(text); } catch (e) { data = { raw: text }; }
        }
        if (!res.ok || (data && data.error)) {
          var msg = (data && (data.error || data.message)) || ('HTTP ' + res.status);
          var err = new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
          err.status = res.status;
          err.data = data;
          throw err;
        }
        return data;
      });
    });
  }

  /* ------------------------------------------------------------------ roles */

  function p0RoleRank(role) {
    if (role === 'admin') return 3;
    if (role === 'operator') return 2;
    return 1;
  }

  function p0Can(minRole) {
    return p0RoleRank(state.role) >= p0RoleRank(minRole || 'operator');
  }

  function p0ApplyRoleGating() {
    var nodes = document.querySelectorAll('[data-p0-min-role]');
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      var allowed = p0Can(el.getAttribute('data-p0-min-role'));
      if (el.dataset.busy === '1') continue;
      if (allowed) {
        if (el.dataset.p0Locked === '1') {
          el.disabled = false;
          el.classList.remove('p0-locked');
          el.removeAttribute('aria-disabled');
          el.title = '';
          delete el.dataset.p0Locked;
        }
      } else {
        el.disabled = true;
        el.classList.add('p0-locked');
        el.setAttribute('aria-disabled', 'true');
        el.title = 'Недостаточно прав: нужна роль ' + el.getAttribute('data-p0-min-role');
        el.dataset.p0Locked = '1';
      }
    }
    var updateCheck = $('mods-update-check');
    if (updateCheck) updateCheck.hidden = !state.roleKnown || !p0Can('operator');
    p0SyncSeasonActivate();
    p0RenderRoleBadge();
    p0RenderBackups(state.backups);
    p0RenderSchedules(state.schedules);
    p0RenderModules(state.modules);
    p0RenderRacePresets();
    p0RenderMissionPresets();
    p0RenderCalendar(state.calendar);
    p0RenderDiagnosticsControls();
    p0RenderBundle();
    p0LiveRender();
    if (state.roleKnown && p0Can('operator') && !live.moderation && p0LiveVisible()) p0LiveModeration();
    if (state.roleKnown && state.role === 'admin' && $('p0-moderation-details') && $('p0-moderation-details').open && !live.identitiesLoaded) p0IdentitiesLoad();
    p0SyncSystemTabs();
    p0ApplyReadOnlySurfaces();
  }

  function p0UpdateBadgeState(kind) {
    modsUpdate.state = ['idle', 'checking', 'current', 'update', 'error'].indexOf(kind) >= 0 ? kind : 'idle';
    var badge = $('mods-update-badge');
    if (!badge) return;
    var labels = {
      idle: 'Не проверялось',
      checking: 'Проверка…',
      current: 'Актуальная версия',
      update: 'Доступно обновление',
      error: 'Ошибка проверки'
    };
    badge.hidden = false;
    badge.dataset.state = modsUpdate.state;
    badge.textContent = p0T(labels[modsUpdate.state]);
  }

  function p0CheckModUpdates() {
    if (!state.roleKnown || !p0Can('operator')) return Promise.resolve();
    return p0Busy($('mods-update-check'), function () {
      p0SetNote('mods-update-note', '', '');
      p0UpdateBadgeState('checking');
      return p0Api('/api/mods/updates?refresh=1').then(function (data) {
        if (!data || data.success !== true) throw new Error('unavailable');
        $('mods-update-local').textContent = data.local || '—';
        $('mods-update-latest').textContent = data.latest || '—';
        $('mods-update-checked').textContent = p0Date(data.checked_at);
        modsUpdate.available = data.update_available === true;
        p0UpdateBadgeState(modsUpdate.available ? 'update' : 'current');
        var link = $('mods-update-releases');
        var source = typeof data.source === 'string' ? data.source : '';
        var validSource = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(source);
        link.hidden = !validSource;
        if (validSource) link.href = 'https://github.com/' + source + '/releases';
        else link.removeAttribute('href');
      }).catch(function (err) {
        if (window.console) window.console.warn('[p0] mods-updates', err);
        modsUpdate.available = false;
        p0UpdateBadgeState('error');
        p0SetNote('mods-update-note', p0T('Не удалось проверить обновления. Попробуйте ещё раз.'), 'error');
      });
    });
  }

  function p0LiveVisible() {
    var pane = $('pane-status');
    return !!pane && pane.classList.contains('active') && !document.hidden;
  }

  // Monotone cubic Hermite path through [x, y] points: gives the metric
  // sparklines smooth curves without overshooting the real samples.
  function p0MetricCurve(points) {
    var n = points.length;
    if (!n) return '';
    function r(v) { return (Math.round(v * 100) / 100).toFixed(2); }
    if (n === 1) return 'M ' + r(points[0][0]) + ' ' + r(points[0][1]);
    var xs = points.map(function (p) { return p[0]; });
    var ys = points.map(function (p) { return p[1]; });
    var h = [], s = [], m = [];
    var i;
    for (i = 0; i < n - 1; i++) {
      h[i] = Math.max(0.0001, xs[i + 1] - xs[i]);
      s[i] = (ys[i + 1] - ys[i]) / h[i];
    }
    m[0] = s[0];
    m[n - 1] = s[n - 2];
    for (i = 1; i < n - 1; i++) {
      if (s[i - 1] * s[i] <= 0) {
        m[i] = 0;
      } else {
        var w1 = 2 * h[i] + h[i - 1];
        var w2 = h[i] + 2 * h[i - 1];
        m[i] = (w1 + w2) / (w1 / s[i - 1] + w2 / s[i]);
      }
    }
    var d = 'M ' + r(xs[0]) + ' ' + r(ys[0]);
    for (i = 0; i < n - 1; i++) {
      var step = h[i] / 3;
      d += ' C ' + r(xs[i] + step) + ' ' + r(ys[i] + m[i] * step) + ' ' +
        r(xs[i + 1] - step) + ' ' + r(ys[i + 1] - m[i + 1] * step) + ' ' +
        r(xs[i + 1]) + ' ' + r(ys[i + 1]);
    }
    return d;
  }

  function p0MetricsRender() {
    var root = $('p0-metrics-content');
    if (!root) return;
    var data = metrics.data, samples = data && Array.isArray(data.samples) ? data.samples : [];
    if (!data) root.innerHTML = metrics.error ? '' : '<div class="p0-note">' + p0Esc(p0T('Загрузка…')) + '</div>';
    else if (!samples.length) root.innerHTML = '<div class="p0-note">' + p0Esc(p0T('Нет данных за последние 30 минут.')) + '</div>';
    else {
      var charts = [ ['cpu', 'Процессор', '%', 'cpu'], ['mem_mb', 'ОЗУ сервера', 'МБ', 'ram'], ['players', 'Игроки', '', 'players'] ];
      root.innerHTML = '<div class="p0-metrics-grid">' + charts.map(function (chart) {
        var key = chart[0], latest = data.latest || {}, max = data.max || {};
        var cores = Math.max(1, Number(data.cores) || 1);
        var ru = p0Ru();
        var coreWord = ru
          ? (function (n) { var m = n % 100, d = n % 10; return (m > 10 && m < 20) ? 'ядер' : d === 1 ? 'ядро' : (d >= 2 && d <= 4) ? 'ядра' : 'ядер'; })(cores)
          : (cores === 1 ? 'core' : 'cores');
        var caption = p0T(chart[1]) + (key === 'cpu' ? ' (' + cores + ' ' + coreWord + ')' : '');
        var unit = chart[2] === 'МБ' ? p0T('МБ') : chart[2];
        var values = samples.map(function (sample) { return sample[key] === null || sample[key] === undefined ? NaN : Number(sample[key]); });
        var scale = Math.max(1, Number(max[key]) || 0);
        values.forEach(function (v) { if (isFinite(v)) scale = Math.max(scale, v); });
        var end = Number((data.latest || {}).ts) || Number(samples[samples.length - 1].ts);
        var duration = end > 1e12 ? 1800000 : 1800;
        var points = values.map(function (v, i) {
          if (!isFinite(v)) return null;
          var ts = Number(samples[i].ts);
          var x = isFinite(ts) && isFinite(end) ? Math.max(0, Math.min(100, 100 - (end - ts) / duration * 100)) : (samples.length === 1 ? 100 : i * 100 / (samples.length - 1));
          return [x, 46 - Math.max(0, v) / scale * 42];
        }).filter(Boolean);
        if (!points.length) points.push([100, 46]);
        if (points.length === 1) points.unshift([points[0][0], points[0][1]]);
        var linePath = p0MetricCurve(points);
        var first = points[0], last = points[points.length - 1];
        var areaPath = linePath + ' L ' + last[0].toFixed(2) + ' 48 L ' + first[0].toFixed(2) + ' 48 Z';
        function value(v, raw) {
          if (v === null || v === undefined || !isFinite(Number(v))) return '—';
          if (key === 'cpu' && !raw) return Number(v) + ' % · ' + (Number(v) / cores).toFixed(1) + (ru ? ' из ' + cores + ' ' + (cores === 1 ? 'ядра' : 'ядер') : ' of ' + cores + ' ' + coreWord);
          return String(v) + (unit ? ' ' + unit : '');
        }
        var fillId = 'p0-metric-fill-' + chart[3];
        return '<div class="p0-metric p0-metric--' + chart[3] + '"><div class="p0-metric-caption">' + p0Esc(caption) + '</div>' +
          '<div class="p0-metric-head"><span>' + p0Esc(p0T('Сейчас')) + ': <strong class="p0-metric-value" data-i18n-skip>' + p0Esc(value(latest[key])) + '</strong></span>' +
          '<span class="p0-metric-max">' + p0Esc(p0T('Максимум')) + ': <span data-i18n-skip>' + p0Esc(value(max[key], true)) + '</span></span></div>' +
          '<svg viewBox="0 0 100 48" preserveAspectRatio="none" aria-hidden="true">' +
          '<defs><linearGradient id="' + fillId + '" x1="0" y1="0" x2="0" y2="1">' +
          '<stop offset="0%" stop-color="currentColor" stop-opacity="0.3"></stop>' +
          '<stop offset="100%" stop-color="currentColor" stop-opacity="0"></stop></linearGradient></defs>' +
          '<path class="p0-metric-area" d="' + areaPath + '" fill="url(#' + fillId + ')"></path>' +
          '<path class="p0-metric-line" d="' + linePath + '"></path></svg>' +
          '<div class="p0-metric-axis"><span>' + p0Esc(p0T('30 минут назад')) + '</span><span>' + p0Esc(p0T('Сейчас (ось времени)')) + '</span></div></div>';
      }).join('') + '</div>';
    }
    p0SetNote('p0-metrics-note', metrics.error ? p0T('Ошибка загрузки метрик') : '', 'error');
  }

  function p0MetricsLoad() {
    if (!p0LiveVisible() || metrics.pending) return;
    metrics.pending = p0Api('/api/p0/metrics?minutes=30').then(function (data) {
      if (!data || data.success !== true) throw new Error('metrics unavailable');
      metrics.data = data; metrics.error = false; p0MetricsRender();
    }).catch(function () { metrics.error = true; p0MetricsRender(); }).then(function () { metrics.pending = null; });
  }
  function p0MetricsSync() {
    if (!p0LiveVisible()) { clearInterval(metrics.timer); metrics.timer = null; return; }
    if (metrics.timer) return;
    p0MetricsLoad();
    metrics.timer = setInterval(p0MetricsLoad, 30000);
  }

  function p0LiveMask(ip) {
    if (!ip) return '—';
    var value = String(ip);
    return /^\d{1,3}(\.\d{1,3}){3}$/.test(value) ? value.replace(/\.[^.]+$/, '.x') : '—';
  }

  // Replacing innerHTML only when markup changed keeps focus, text selection
  // and clicks alive across the 2-5 s polling ticks. If the focused control is
  // inside the replaced node, focus is restored to the matching control.
  function p0SetHtml(el, html) {
    if (!el) return false;
    if (el.__p0Html === html) return false;
    var active = document.activeElement;
    var focusKey = '';
    if (active && el.contains(active) && active.closest) {
      var focused = active.closest('[data-p0-action],[data-live-action],button,a');
      if (focused) {
        focusKey = [focused.getAttribute('data-p0-action') || '',
          focused.getAttribute('data-live-action') || '',
          focused.getAttribute('data-index') || '',
          focused.getAttribute('data-live-index') || '',
          focused.getAttribute('data-beammp') || '',
          focused.getAttribute('data-id') || ''].join('|');
      }
    }
    el.innerHTML = html;
    el.__p0Html = html;
    if (focusKey) {
      var candidates = el.querySelectorAll('[data-p0-action],[data-live-action],button,a');
      for (var i = 0; i < candidates.length; i++) {
        var node = candidates[i];
        var key = [node.getAttribute('data-p0-action') || '',
          node.getAttribute('data-live-action') || '',
          node.getAttribute('data-index') || '',
          node.getAttribute('data-live-index') || '',
          node.getAttribute('data-beammp') || '',
          node.getAttribute('data-id') || ''].join('|');
        if (key === focusKey) { node.focus(); break; }
      }
    }
    return true;
  }

  function p0LiveRender() {
    var list = $('p0-live-list');
    if (!list) return;
    var admin = state.roleKnown && state.role === 'admin';
    var operator = state.roleKnown && p0Can('operator');
    var playersHtml = live.players === null ? p0Esc(p0T('Нет данных о игроках')) : !live.players.length ? p0Esc(p0T('Игроков нет')) : live.players.map(function (player, i) {
      return '<div class="p0-user-row"><div class="p0-user-meta">' +
        '<button type="button" class="p0-link" data-p0-action="player-card" data-live-index="' + i + '"><strong data-i18n-skip>' + p0Esc(player.name || '—') + '</strong></button>' +
        '<div class="p0-dim">BeamMP ID: <span data-i18n-skip>' + p0Esc(player.beammp || '—') + '</span> · IP: <span data-i18n-skip>' + p0Esc(p0LiveMask(player.ip)) + '</span></div></div>' +
        '<div class="p0-user-actions">' + (operator ? '<button type="button" class="btn btn-sm" data-live-action="kick" data-index="' + i + '" data-p0-min-role="operator">' + p0Esc(p0T('Кик')) + '</button> <button type="button" class="btn btn-sm" data-live-action="mute" data-index="' + i + '" data-p0-min-role="operator">' + p0Esc(p0T('Мут')) + '</button> <button type="button" class="btn btn-sm" data-live-action="ban" data-index="' + i + '" data-p0-min-role="operator">' + p0Esc(p0T('Бан')) + '</button>' : '') +
        (admin ? '<button type="button" class="btn btn-sm" data-live-action="add" data-index="' + i + '" data-p0-min-role="admin">Whitelist</button>' : '') + '</div></div>';
    }).join('');
    p0SetHtml(list, playersHtml);
    var details = $('p0-moderation-details');
    details.hidden = !operator;
    if (!operator) { $('p0-ban-form').hidden = true; live.target = null; p0BanReset(false); }
    if (!operator) return;
    var mod = live.moderation;
    var emptyWhitelist = mod && !mod.whitelist_enabled && (!Array.isArray(mod.whitelist) || !mod.whitelist.length);
    var whitelistToggle = $('p0-whitelist-toggle');
    var whitelistLabel = p0T(mod && mod.whitelist_enabled ? 'Выключить whitelist' : 'Включить whitelist');
    if (whitelistToggle.textContent !== whitelistLabel) whitelistToggle.textContent = whitelistLabel;
    if (whitelistToggle.getAttribute('aria-label') !== whitelistLabel) whitelistToggle.setAttribute('aria-label', whitelistLabel);
    whitelistToggle.disabled = !admin || !mod || !!emptyWhitelist;
    $('p0-whitelist-empty-hint').hidden = !emptyWhitelist;
    ['whitelist', 'bans', 'mutes'].forEach(function (kind) {
      var container = $(kind === 'bans' ? 'p0-ban-list' : kind === 'mutes' ? 'p0-mute-list' : 'p0-whitelist-list');
      var allRows = mod && Array.isArray(mod[kind]) ? mod[kind] : [];
      var query = $('p0-moderation-filter').value.trim().toLowerCase();
      var rows = allRows.map(function (entry, index) { return { entry: entry, index: index }; }).filter(function (row) {
        return ['name', 'beammp', 'ip', 'reason'].some(function (key) { return String(row.entry[key] || '').toLowerCase().indexOf(query) >= 0; });
      });
      var countLabel = p0T('{n} из {m}').replace('{n}', rows.length).replace('{m}', allRows.length);
      var countEl = $(kind === 'bans' ? 'p0-ban-count' : kind === 'mutes' ? 'p0-mute-count' : 'p0-whitelist-count');
      if (countEl.textContent !== countLabel) countEl.textContent = countLabel;
      var rowsHtml = !mod ? '<div class="p0-moderation-empty">' + p0Esc(p0T('Нет данных')) + '</div>' : !rows.length ? '<div class="p0-moderation-empty">' + p0Esc(p0T('Список пуст')) + '</div>' : rows.map(function (entry, i) {
        i = entry.index; entry = entry.entry;
        var expiry = kind === 'bans' ? '<div class="p0-moderation-detail">' + p0Esc(entry.until ? p0Date(entry.until) : p0T('Навсегда')) + '</div>' : '';
        if (kind === 'mutes') expiry = '<div class="p0-moderation-detail">' + p0Esc(p0T('Причина:')) + ' <span data-i18n-skip>' + p0Esc(entry.reason || '—') + '</span></div><div class="p0-moderation-detail">' + p0Esc(p0T('Истекает:')) + ' <span data-i18n-skip>' + p0Esc(entry.until ? p0Date(entry.until) : p0T('Навсегда')) + '</span></div><div class="p0-moderation-detail">' + p0Esc(p0T('Автор:')) + ' <span data-i18n-skip>' + p0Esc(entry.by || '—') + '</span></div>';
        var action = kind === 'bans' ? 'unban' : kind === 'mutes' ? 'unmute' : 'remove';
        var label = kind === 'bans' ? 'Разбанить' : kind === 'mutes' ? 'Снять мут' : 'Удалить';
        var actionDelete = label === 'Удалить';
        var actionLabel = p0Esc(p0T(label));
        var actionButton = '<button type="button" class="btn btn-sm' + (actionDelete ? ' btn-icon' : '') + '" data-p0-min-role="' + (kind === 'whitelist' ? 'admin' : 'operator') + '" data-live-action="' + action + '" data-index="' + i + '"' +
          (actionDelete ? ' aria-label="' + actionLabel + '" title="' + actionLabel + '"' : '') + '>' + (actionDelete ? P0_ICON_TRASH : actionLabel) + '</button>';
        var badge = kind === 'whitelist' ? '' : ' <span class="p0-kind" data-kind="' + (entry.kind === 'beammp' ? 'beammp' : 'ip') + '"' + (entry.kind === 'ip' ? ' title="' + p0Esc(p0T('IP-бан ненадёжен: за NAT один адрес могут разделять разные игроки.')) + '"' : '') + '>' + p0Esc(p0T(entry.kind === 'beammp' ? 'BeamMP ID' : 'IP (ненадёжно)')) + '</span>';
        return '<div class="p0-user-row p0-moderation-row"><div class="p0-user-meta">' +
          '<div class="p0-moderation-row-head"><button type="button" class="p0-link" data-p0-action="player-card" data-beammp="' + p0Esc(entry.beammp || '') + '" data-ip="' + p0Esc(admin ? (entry.ip || '') : '') + '" data-name="' + p0Esc(entry.name || '') + '">' + p0Esc(entry.name || '—') + '</button>' + badge + '</div>' +
          '<div class="p0-dim p0-moderation-ids">BeamMP ID: <span data-i18n-skip>' + p0Esc(entry.beammp || '—') + '</span> · IP: <span data-i18n-skip>' + p0Esc(admin ? (entry.ip || '—') : p0LiveMask(entry.ip)) + '</span></div>' + expiry + '</div>' +
          '<div class="p0-user-actions">' + (kind === 'whitelist' ? (admin ? actionButton : '') : actionButton) + '</div></div>';
      }).join('');
      p0SetHtml(container, rowsHtml);
    });
    var identities = $('p0-identities');
    if (identities) identities.hidden = !admin;
  }

  function p0LiveCheck(data) {
    if (!data || data.success !== true) throw new Error(data && data.error || p0T('Нет данных'));
    return data;
  }
  function p0LivePlayers() {
    if (live.pending) return live.pending;
    live.pending = p0Api('/api/players').then(p0LiveCheck).then(function (data) {
      live.players = Array.isArray(data.players) ? data.players : [];
      live.playersAt = Date.now();
      p0LiveRender();
      if (data.fresh === false) p0SetNote('p0-moderation-note', p0T('Данные игроков устарели'), 'warn');
    }).catch(function (err) {
      live.players = null; p0LiveRender();
      p0SetNote('p0-moderation-note', p0T('Ошибка модерации') + ': ' + p0Error(err), 'error');
    }).then(function () { live.pending = null; });
    return live.pending;
  }
  function p0LiveModeration() {
    if (!state.roleKnown || !p0Can('operator')) return Promise.resolve();
    return p0Api('/api/moderation').then(p0LiveCheck).then(function (data) {
      if (!state.roleKnown || !p0Can('operator')) return;
      live.moderation = data;
      live.moderationAt = Date.now();
      p0LiveRender();
    }).catch(function (err) {
      live.moderation = null; p0LiveRender();
      p0SetNote('p0-moderation-note', p0T('Ошибка модерации') + ': ' + p0Error(err), 'error');
    });
  }
  function p0IdentitiesLoad() {
    if (!state.roleKnown || state.role !== 'admin' || !$('p0-moderation-details').open) return;
    var query = $('p0-identities-search').value;
    return p0Api('/api/moderation/identities?q=' + encodeURIComponent(query)).then(p0LiveCheck).then(function (data) {
      if (state.role !== 'admin' || query !== $('p0-identities-search').value) return;
      live.identitiesLoaded = true;
      $('p0-identities-list').innerHTML = (data.identities || []).map(function (e) {
        return '<div class="p0-user-row p0-moderation-row p0-identity-row" data-i18n-skip>' +
          '<div class="p0-user-meta"><button type="button" class="p0-link" data-p0-action="player-card" data-beammp="' + p0Esc(e.beammp || '') + '" data-ip="' + p0Esc(e.ip || '') + '" data-name="' + p0Esc(e.name || '') + '">' + p0Esc(e.name || '—') + '</button>' +
          '<span class="p0-dim p0-moderation-ids">' + [e.beammp || '—', e.ip || '—', p0Date(e.last_seen)].map(p0Esc).join(' · ') + '</span></div></div>';
      }).join('') || '<div class="p0-moderation-empty">' + p0Esc(p0T('Список пуст')) + '</div>';
      $('p0-identities-shared').innerHTML = (data.shared || []).map(function (group) {
        return '<div class="p0-note is-warn p0-moderation-shared">' + p0Esc(p0T('Общий IP:')) + ' ' + p0Esc(group.ip) + ' — ' + group.identities.map(function (e) { return p0Esc((e.name || '—') + ' (' + e.beammp + ')'); }).join(', ') + '</div>';
      }).join('');
    }).catch(function (err) { p0SetNote('p0-moderation-note', p0T('Ошибка модерации') + ': ' + p0Error(err), 'error'); });
  }
  function p0LiveMutation(path, payload, button, role) {
    if (!state.roleKnown || !p0Can(role)) return Promise.resolve();
    return p0Busy(button, function () {
      return p0Api(path, p0JsonBody(payload)).then(p0LiveCheck).then(function (result) {
        $('p0-ban-form').hidden = true; live.target = null;
        if (path === '/api/moderation/ban') p0BanReset(false);
        var hint = result.evasion ? p0T('Возможные совпадения:') + ' ' + (result.related || []).map(function (e) { return (e.name || '—') + ' (' + (e.beammp || '—') + ')'; }).join(', ') + '. ' + p0T('Проверьте историю идентификаторов.') : p0T('Действие выполнено.');
        p0SetNote('p0-moderation-note', hint, result.evasion ? 'warn' : 'ok');
        return Promise.all([p0LivePlayers(), p0LiveModeration()]);
      }).catch(function (err) {
        var code = err && err.data && err.data.code;
        var message = code === 'whitelist_empty' ? p0T('Добавьте хотя бы одного игрока перед включением whitelist.') : (code === 'rate_limited' || err.status === 429) ? p0T('Слишком много запросов. Попробуйте позже.') : p0Error(err);
        p0SetNote('p0-moderation-note', p0T('Ошибка модерации') + ': ' + message, 'error');
      });
    });
  }
  function p0LiveSync() {
    if (!p0LiveVisible()) { clearInterval(live.timer); live.timer = null; return; }
    if (live.timer) return;
    p0LivePlayers();
    if (state.roleKnown && p0Can('operator')) p0LiveModeration();
    live.timer = setInterval(p0LivePlayers, 5000);
  }
  function p0BanNote(text, kind) {
    var form = $('p0-ban-form');
    if (!form) return;
    var note = $('p0-ban-error');
    if (!note) {
      note = document.createElement('div');
      note.id = 'p0-ban-error';
      note.className = 'p0-note';
      note.setAttribute('role', 'alert');
      var submit = form.querySelector('[type=submit]');
      if (submit && submit.parentNode === form) form.insertBefore(note, submit);
      else form.appendChild(note);
    }
    note.textContent = text || '';
    note.className = 'p0-note' + (text && kind ? ' is-' + kind : '');
    note.hidden = !text;
  }

  function p0BanPresetState() {
    var form = $('p0-ban-form');
    if (!form) return;
    var minutesEl = $('p0-ban-minutes');
    var value = minutesEl ? String(minutesEl.value).trim() : '';
    var forever = form.dataset.duration === 'forever';
    var presets = form.querySelectorAll('[data-ban-minutes]');
    for (var i = 0; i < presets.length; i++) {
      var presetValue = String(presets[i].getAttribute('data-ban-minutes'));
      var active = forever ? presetValue === '0' : (value !== '' && presetValue === value);
      presets[i].setAttribute('aria-pressed', active ? 'true' : 'false');
    }
  }

  // Empty minutes must never silently mean "permanent": that is a preset click.
  function p0BanReset(focus) {
    var form = $('p0-ban-form');
    if (!form) return;
    var minutesEl = $('p0-ban-minutes');
    var reasonEl = $('p0-ban-reason');
    delete form.dataset.duration;
    if (minutesEl) minutesEl.value = '';
    if (reasonEl) reasonEl.value = '';
    p0BanNote('');
    p0BanPresetState();
    if (focus && minutesEl) minutesEl.focus();
  }

  function p0BanInit() {
    var form = $('p0-ban-form');
    var minutesEl = $('p0-ban-minutes');
    if (!form || !minutesEl) return;
    // Keep the native semantics for assistive tech but own the messages.
    form.noValidate = true;
    minutesEl.required = true;
    minutesEl.min = '1';
    minutesEl.step = '1';
    minutesEl.setAttribute('aria-required', 'true');
    minutesEl.value = '';
    minutesEl.placeholder = '1440';
    var field = minutesEl.closest('label');
    var label = field ? field.querySelector('span') : null;
    if (label) label.textContent = p0T('Срок бана, минут');
    minutesEl.addEventListener('input', function () {
      delete form.dataset.duration;
      p0BanPresetState();
      p0BanNote('');
    });
    p0BanPresetState();
  }

  function p0LiveInit() {
    var card = $('p0-live-players');
    $('p0-moderation-filter').addEventListener('input', p0LiveRender);
    $('p0-moderation-details').addEventListener('toggle', function () { if (this.open) p0IdentitiesLoad(); });
    $('p0-identities-search').addEventListener('input', function () { clearTimeout(live.identityTimer); live.identityTimer = setTimeout(p0IdentitiesLoad, 300); });
    p0BanInit();
    $('p0-ban-form').addEventListener('click', function (event) {
      var preset = event.target.closest('[data-ban-minutes]');
      if (!preset) return;
      var value = String(preset.getAttribute('data-ban-minutes'));
      var minutesEl = $('p0-ban-minutes');
      if (value === '0') {
        this.dataset.duration = 'forever';
        if (minutesEl) minutesEl.value = '';
      } else {
        delete this.dataset.duration;
        if (minutesEl) minutesEl.value = value;
      }
      p0BanNote('');
      p0BanPresetState();
    });
    card.addEventListener('click', function (event) {
      var button = event.target.closest('[data-live-action]');
      if (!button || !state.roleKnown) return;
      var action = button.dataset.liveAction, index = Number(button.dataset.index), player;
      if (action === 'kick' || action === 'mute' || action === 'ban' || action === 'add') {
        if (!p0Can(action === 'add' ? 'admin' : 'operator')) return;
        player = live.players && live.players[index]; if (!player) return;
        if (action === 'kick') {
          p0Prompt({
            title: p0T('Кикнуть игрока?'),
            label: p0T('Причина кика (необязательно):'),
            required: false,
            okLabel: p0T('Кикнуть')
          }).then(function (reason) {
            if (reason !== null) p0LiveMutation('/api/moderation/kick', { pid: player.id, reason: reason }, button, 'operator');
          });
        } else if (action === 'mute') {
          p0Prompt({
            title: p0T('Замутить игрока?'),
            label: p0T('Минуты мута (0 — навсегда):'),
            value: '0',
            okLabel: p0T('Далее'),
            errorMessage: p0T('Укажите целое число минут от 0 до 52560000.'),
            validate: function (v) { return /^\d+$/.test(v) && Number(v) <= 52560000 ? '' : p0T('Укажите целое число минут от 0 до 52560000.'); }
          }).then(function (minutes) {
            if (minutes === null) return;
            return p0Prompt({
              title: p0T('Замутить игрока?'),
              label: p0T('Причина мута (необязательно):'),
              required: false,
              okLabel: p0T('Замутить')
            }).then(function (muteReason) {
              if (muteReason !== null) p0LiveMutation('/api/moderation/mute', { pid: player.id, minutes: Number(minutes), reason: muteReason }, button, 'operator');
            });
          });
        } else if (action === 'ban') {
          live.target = Object.assign({}, player);
          $('p0-ban-target').textContent = player.name || String(player.id);
          $('p0-ban-form').hidden = false;
          p0BanReset(true);
        } else {
          p0Confirm({
            title: p0T('Добавить в whitelist?'),
            text: player.name || String(player.id),
            okLabel: p0T('Добавить'),
            tone: 'primary'
          }).then(function (ok) {
            if (ok) p0LiveMutation('/api/moderation/whitelist', { action: 'add', beammp: player.beammp, ip: player.ip, name: player.name }, button, 'admin');
          });
        }
      } else if (live.moderation && (action === 'remove' ? state.role === 'admin' : p0Can('operator')) && ['unmute', 'unban', 'remove'].indexOf(action) >= 0) {
        var entries = action === 'unmute' ? live.moderation.mutes : action === 'unban' ? live.moderation.bans : live.moderation.whitelist;
        var entry = entries && entries[index]; if (!entry) return;
        var question = action === 'unmute' ? 'Снять мут?' : action === 'unban' ? 'Снять бан?' : 'Удалить из whitelist?';
        p0Confirm({
          title: p0T(question),
          text: entry.name || entry.beammp || '',
          okLabel: p0T(action === 'unmute' ? 'Размутить' : action === 'unban' ? 'Разбанить' : 'Удалить'),
          tone: action === 'remove' ? 'danger' : 'primary'
        }).then(function (ok) {
          if (!ok) return;
          var payload = { beammp: entry.beammp, ip: entry.ip };
          if (action === 'remove') payload.action = 'remove';
          p0LiveMutation('/api/moderation/' + (action === 'unmute' ? 'unmute' : action === 'unban' ? 'unban' : 'whitelist'), payload, button, action === 'remove' ? 'admin' : 'operator');
        });
      }
    });
    $('p0-whitelist-toggle').addEventListener('click', function () {
      if (!state.roleKnown || state.role !== 'admin' || !live.moderation) return;
      var toggle = this;
      p0Confirm({
        title: p0T('Изменить режим whitelist?'),
        text: p0T(live.moderation.whitelist_enabled ? 'Выключить whitelist' : 'Включить whitelist'),
        okLabel: p0T('Подтвердить'),
        tone: 'primary'
      }).then(function (ok) {
        if (ok) p0LiveMutation('/api/moderation/whitelist', { action: live.moderation.whitelist_enabled ? 'disable' : 'enable' }, toggle, 'admin');
      });
    });
    $('p0-ban-cancel').addEventListener('click', function () { $('p0-ban-form').hidden = true; live.target = null; p0BanReset(false); });
    $('p0-ban-form').addEventListener('submit', function (event) {
      event.preventDefault();
      if (!state.roleKnown || !p0Can('operator') || !live.target) return;
      var form = this;
      var minutesEl = $('p0-ban-minutes');
      var raw = minutesEl ? String(minutesEl.value).trim() : '';
      var forever = form.dataset.duration === 'forever';
      var minutes = 0;
      if (!forever) {
        if (!/^\d+$/.test(raw) || Number(raw) < 1 || Number(raw) > 52560000) {
          p0BanNote(p0T('Укажите срок в минутах (от 1 до 52560000) или выберите «Навсегда».'), 'error');
          if (minutesEl) { minutesEl.focus(); if (minutesEl.select) minutesEl.select(); }
          return;
        }
        minutes = Number(raw);
      }
      var reason = ($('p0-ban-reason').value || '').trim();
      var target = live.target;
      var targetName = target.name || String(target.id);
      p0BanNote('');
      p0Confirm({
        title: 'Забанить игрока?',
        text: 'Игрок: ' + targetName + ' · Срок: ' + (forever ? 'навсегда' : minutes + ' мин') + (reason ? ' · Причина: ' + reason : ''),
        okLabel: 'Забанить'
      }).then(function (ok) {
        if (!ok) return null;
        return p0LiveMutation('/api/moderation/ban', { pid: target.id, minutes: minutes, reason: reason }, form.querySelector('[type=submit]'), 'admin');
      });
    });
    new MutationObserver(p0LiveSync).observe($('pane-status'), { attributes: true, attributeFilter: ['class'] });
    document.addEventListener('visibilitychange', p0LiveSync);
    new MutationObserver(p0MetricsSync).observe($('pane-status'), { attributes: true, attributeFilter: ['class'] });
    document.addEventListener('visibilitychange', p0MetricsSync);
    p0MetricsSync();
    p0LiveSync();
  }

  function p0HistoryEnabledFrom(data) {
    if (!data || typeof data !== 'object') return true;
    if (data.flags && typeof data.flags === 'object' && typeof data.flags.history === 'boolean') {
      return data.flags.history;
    }
    var modules = data.modules;
    if (Array.isArray(modules)) {
      for (var i = 0; i < modules.length; i++) {
        if (modules[i] && modules[i].id === 'history') return modules[i].enabled !== false;
      }
    }
    return true;
  }

  function p0ApplyHistoryModuleState() {
    var enabled = state.historyModuleEnabled;
    var tab = $('nav-tab-history');
    if (tab) {
      tab.hidden = !enabled;
      if (enabled) tab.removeAttribute('aria-hidden');
      else tab.setAttribute('aria-hidden', 'true');
    }
    var note = $('p0-modules-history-note');
    if (note) {
      note.textContent = enabled ? '' :
        'Модуль «История и статистика» выключен: ingest NDJSON и разделы истории недоступны. NDJSON, база, offset, сезоны и снимки сохранены.';
      note.hidden = enabled;
      note.className = 'p0-note' + (enabled ? '' : ' is-warn');
    }
    if (!enabled) {
      var profile = $('p0ProfileModal');
      if (profile && p0ModalIsOpen(profile)) p0CloseProfile();
      var pane = $('pane-history');
      if (pane && pane.classList.contains('active') && typeof window.switchNavTab === 'function') {
        window.switchNavTab('status');
      }
    }
  }

  function p0SetHistoryEnabled(value) {
    state.historyModuleEnabled = value !== false;
    p0ApplyHistoryModuleState();
  }

  function p0LoadModuleFlags() {
    return p0Api('/api/p0/modules').then(function (data) {
      p0SetHistoryEnabled(p0HistoryEnabledFrom(data));
      if (data && data.flags && typeof data.flags.missions === 'boolean') {
        state.missionsModuleEnabled = data.flags.missions;
        state.missionsPendingRestart = !!(data && data.pending_restart);
        p0RenderMissionsModuleState();
      }
      return data;
    }).catch(function () {
      // Registry unavailable: keep History visible rather than hiding it blindly.
      return null;
    });
  }

  function p0RenderDiagnosticsControls() {
    var baseline = $('p0-integrity-baseline');
    if (baseline) baseline.disabled = !state.roleKnown || state.role !== 'admin';
    var scan = $('p0-crash-scan');
    if (scan) scan.disabled = !state.roleKnown || !p0Can('operator');
  }

  function p0RenderBundle() {
    var status = state.bundleStatus || {};
    var version = $('p0-bundle-current-version');
    if (version) version.textContent = p0T('Версия') + ' ' + (status.version || p0T('не определена'));
    var currentBody = $('p0-bundle-current-body');
    var currentFiles = status.files || {};
    var labels = {
      server_main: 'Server · main.lua', server_modules: 'Server · modules.json',
      server_settings: 'Server · settings.txt', client_zip: 'Client · KunetskaEvents.zip'
    };
    if (currentBody) {
      var keys = Object.keys(labels);
      currentBody.innerHTML = keys.map(function (key) {
        var file = currentFiles[key] || {};
        return '<tr><td>' + p0Esc(labels[key]) + (file.present ? '' : ' <span class="p0-dim">(нет файла)</span>') + '</td>' +
          '<td class="p0-mono">' + p0Esc(file.present ? p0Size(file.size) : '—') + '</td>' +
          '<td class="p0-mono"><span title="' + p0Esc(file.sha256 || '') + '">' + p0Esc(file.sha256 ? file.sha256.slice(0, 12) : '—') + '</span></td></tr>';
      }).join('');
    }
    var count = $('p0-bundle-count');
    if (count) count.textContent = (status.snapshot_count || state.bundleSnapshots.length || 0) + ' / 10';
    var body = $('p0-bundle-snapshots-body');
    if (!body) return;
    p0SystemEmpty(body, !state.bundleSnapshots.length, 'Снимков нет.', 'p0-bundle-snapshot', 'Сделать snapshot');
    if (!state.bundleSnapshots.length) {
      body.innerHTML = p0EmptyRow(5, 'Snapshots пока нет.');
      return;
    }
    var admin = state.roleKnown && state.role === 'admin';
    var rollbackLabel = p0Esc(p0T('Откатить'));
    var deleteLabel = p0Esc(p0T('Удалить'));
    body.innerHTML = state.bundleSnapshots.map(function (snapshot) {
      var id = String(snapshot.id || '');
      return '<tr><td class="p0-mono">' + p0Esc(id) + '</td>' +
        '<td class="p0-mono">' + p0Esc(p0Date(snapshot.created_at)) + '</td>' +
        '<td class="p0-mono">' + p0Esc(snapshot.version || '—') + '</td>' +
        '<td class="p0-mono">' + p0Esc(p0Size(snapshot.size)) + '</td>' +
        '<td class="p0-actions">' +
          '<button type="button" class="btn btn-sm btn-icon" data-p0-action="bundle-rollback" data-id="' + p0Esc(id) + '"' +
            (admin ? '' : ' disabled') + ' aria-label="' + rollbackLabel + '" title="' + (admin ? rollbackLabel : 'Откат доступен только admin') + '">' + P0_ICON_RESTORE + '</button>' +
          '<button type="button" class="btn btn-sm btn-danger-ghost btn-icon" data-p0-action="bundle-delete" data-id="' + p0Esc(id) + '"' +
            (admin ? '' : ' disabled') + ' aria-label="' + deleteLabel + '" title="' + (admin ? deleteLabel : 'Удаление доступно только admin') + '">' + P0_ICON_TRASH + '</button>' +
        '</td></tr>';
    }).join('');
  }

  function p0LoadBundle() {
    if (!p0Can('admin')) return Promise.resolve();
    return p0Guard('bundle', function () {
      return Promise.all([p0Api('/api/p0/bundle/status'), p0Api('/api/p0/bundle/snapshots')]).then(function (values) {
        state.bundleStatus = values[0] || {};
        state.bundleSnapshots = p0Array(values[1], ['snapshots']);
        p0RenderBundle();
        p0SetNote('p0-bundle-note', '', '');
      }).catch(function (err) {
        state.bundleSnapshots = [];
        p0RenderBundle();
        p0Fail('p0-bundle-note', err, 'Bundle');
      });
    });
  }

  function p0BundleAction(action, id, button) {
    if (!state.roleKnown || state.role !== 'admin') {
      p0Toast('Операция доступна только роли admin', 'error');
      return Promise.resolve();
    }
    var deleting = action === 'delete';
    return p0Confirm({
      title: deleting ? 'Удалить snapshot?' : 'Откатить bundle?',
      text: deleting ? 'Snapshot «' + id + '» будет удалён без возможности восстановления.' :
        'Файлы текущего bundle будут заменены snapshot «' + id + '». Автоматического перезапуска не будет; серверу нужен перезапуск, клиентам — переподключение.',
      okLabel: deleting ? 'Удалить' : 'Откатить'
    }).then(function (ok) {
      if (!ok) return null;
      return p0Busy(button, function () {
        var path = deleting ? '/api/p0/bundle/snapshots/' + encodeURIComponent(id) : '/api/p0/bundle/rollback';
        var options = deleting ? { method: 'DELETE' } : p0JsonBody({ id: id });
        return p0Api(path, options).then(function (data) {
          p0SetNote('p0-bundle-note', deleting ? 'Snapshot удалён.' :
            'Bundle восстановлен. Требуются перезапуск сервера и переподключение клиентов.', 'ok');
          if (!deleting && data && data.restart_required && data.reconnect_required) {
            p0Toast('Bundle восстановлен. Перезапуск и переподключение не выполнялись.', 'success');
          }
          return p0LoadBundle();
        }).catch(function (err) { p0Fail('p0-bundle-note', err, deleting ? 'Удаление snapshot' : 'Откат bundle', true); });
      });
    });
  }

  function p0CreateBundleSnapshot(button) {
    if (!state.roleKnown || state.role !== 'admin') return;
    p0Busy(button, function () {
      return p0Api('/api/p0/bundle/snapshot', p0JsonBody({})).then(function () {
        p0SetNote('p0-bundle-note', 'Snapshot создан.', 'ok');
        return p0LoadBundle();
      }).catch(function (err) { p0Fail('p0-bundle-note', err, 'Создание snapshot', true); });
    });
  }

  // The activate button is disabled by role AND by season state, so its
  // disabled flag cannot be owned by the generic [data-p0-min-role] pass.
  function p0SyncSeasonActivate() {
    var activate = $('p0-season-activate');
    if (!activate || activate.dataset.busy === '1') return;
    var current = null;
    for (var i = 0; i < state.seasons.length; i++) {
      if (state.seasons[i].id === state.seasonId) current = state.seasons[i];
    }
    activate.disabled = !current || current.active || !p0Can('operator');
    if (!current) activate.title = 'Сначала создайте сезон';
    else if (current.active) activate.title = 'Сезон уже активен';
    else if (!p0Can('operator')) activate.title = 'Недостаточно прав: нужна роль operator';
    else activate.title = '';
    if (activate.disabled) {
      activate.classList.add('p0-locked');
      activate.setAttribute('aria-disabled', 'true');
    } else {
      activate.classList.remove('p0-locked');
      activate.removeAttribute('aria-disabled');
    }
  }

  function p0RenderRoleBadge() {
    var roleText = state.roleKnown ? state.role : p0T('роль неизвестна');
    ['p0-role-label', 'sidebar-role-badge', 'mobile-role-badge'].forEach(function (id) {
      var badge = $(id);
      if (!badge) return;
      badge.textContent = roleText;
      badge.dataset.role = state.role;
      badge.title = state.roleKnown ? '' : 'GET /api/p0/rbac не ответил — интерфейс работает в режиме чтения';
    });
  }

  function p0ApplyReadOnlySurfaces() {
    var canOperate = state.roleKnown && p0Can('operator');
    var form = $('p0-calendar-form');
    var formCard = $('p0-calendar-form-card');
    var toggle = $('p0-calendar-form-toggle');
    var banner = $('p0-calendar-readonly');
    if (form) form.hidden = !canOperate;
    if (formCard) formCard.hidden = !canOperate;
    if (toggle) {
      toggle.hidden = !canOperate;
      toggle.disabled = !canOperate;
    }
    if (banner) banner.hidden = canOperate;
    var presetName = $('race-preset-name-input');
    if (presetName) presetName.disabled = !canOperate;
    if (state.missionsConfig) p0RenderMissionsConfig();
    p0SyncMissionPresetControls();
    p0SyncBusRoutesControls();
  }

  function p0UserRole(payload) {
    if (!payload) return '';
    if (typeof payload === 'string') return payload.toLowerCase();
    var direct = p0Pick(payload, ['role', 'current_role', 'my_role', 'user_role'], '');
    if (direct) return String(direct).toLowerCase();
    var me = payload.me || payload.current_user || payload.current;
    if (me && typeof me === 'object') {
      var role = p0Pick(me, ['role'], '');
      if (role) return String(role).toLowerCase();
    }
    if (typeof me === 'string') {
      var users = p0UserList(payload);
      for (var i = 0; i < users.length; i++) {
        if (users[i].user === me) return users[i].role;
      }
    }
    // p0_backend GET /api/p0/rbac answers {owner, roles:{user: role}}.
    if (payload.owner && state.user && payload.owner === state.user) return 'admin';
    if (payload.roles && typeof payload.roles === 'object' && !Array.isArray(payload.roles)) {
      var own = payload.roles[state.user];
      if (own) return String(own).toLowerCase();
    }
    return '';
  }

  function p0UserList(payload) {
    var source = null;
    if (Array.isArray(payload)) {
      source = payload;
    } else if (payload && typeof payload === 'object') {
      var keys = ['users', 'roles', 'items', 'list', 'rows'];
      for (var i = 0; i < keys.length; i++) {
        if (Array.isArray(payload[keys[i]])) { source = payload[keys[i]]; break; }
      }
      if (!source && payload.roles && typeof payload.roles === 'object') {
        source = Object.keys(payload.roles).map(function (name) {
          return { user: name, role: payload.roles[name] };
        });
      }
    }
    var out = [];
    (source || []).forEach(function (row) {
      if (typeof row === 'string') {
        out.push({ user: row, role: 'viewer' });
        return;
      }
      var user = p0Pick(row, ['user', 'username', 'name', 'login'], '');
      var role = String(p0Pick(row, ['role', 'user_role'], 'viewer')).toLowerCase();
      if (user) out.push({ user: String(user), role: ACTIVE_ROLES.indexOf(role) >= 0 ? role : 'viewer' });
    });
    if (payload && typeof payload === 'object' && !Array.isArray(payload) && payload.owner) {
      var hasOwner = out.some(function (row) { return row.user === payload.owner; });
      if (!hasOwner) out.unshift({ user: String(payload.owner), role: 'admin' });
    }
    return out;
  }

  /* --------------------------------------------------------- normalization */

  function p0NormRace(raw) {
    var results = p0Array(raw, ['results', 'race_results', 'finishers']);
    var participants = p0Pick(raw, ['participants', 'participant_count', 'participants_count', 'players'], null);
    var participantCount = 0;
    if (Array.isArray(participants)) participantCount = participants.length;
    else if (participants !== null) participantCount = p0Num(participants, 0);
    if (!participantCount) participantCount = results.length;

    var winner = p0Pick(raw, ['winner', 'winner_name', 'first_place', 'first'], '');
    if (winner && typeof winner === 'object') winner = p0Pick(winner, ['name', 'player_name'], '');
    if (!winner) {
      for (var i = 0; i < results.length; i++) {
        if (p0Num(p0Pick(results[i], ['place', 'position'], 0)) === 1) {
          winner = p0Pick(results[i], ['name', 'player_name'], '');
          break;
        }
      }
    }

    return {
      id: String(p0Pick(raw, ['race_id', 'id', 'raceId'], '')),
      mode: String(p0Pick(raw, ['mode', 'race_mode'], '')),
      format: String(p0Pick(raw, ['format', 'race_format'], '')),
      car: String(p0Pick(raw, ['car', 'vehicle'], '')),
      track: String(p0Pick(raw, ['track', 'map'], '')),
      startedAt: p0Pick(raw, ['started_at', 'start_ts', 'started', 'ts'], null),
      endedAt: p0Pick(raw, ['ended_at', 'end_ts', 'ended'], null),
      reason: String(p0Pick(raw, ['reason', 'end_reason'], '')),
      winner: String(winner || ''),
      suspicious: p0Bool(raw.suspicious),
      suspicion: String(raw.suspicion || ''),
      participants: participantCount,
      participantRows: Array.isArray(participants) ? participants.map(function (participant) {
        return {
          pid: p0Pick(participant, ['pid', 'player_id'], ''),
          name: String(p0Pick(participant, ['name', 'player_name'], ''))
        };
      }) : [],
      results: results
    };
  }

  function p0ModeLabel(mode) {
    var label = ({ race: 'Заезд', derby: 'Дерби' })[mode];
    return label ? p0T(label) : (mode || '—');
  }

  function p0FormatLabel(format) {
    var label = ({
      sprint: 'Спринт',
      drag: 'Драг',
      rally: 'Ралли',
      ring: 'Кольцо',
      derby: 'Дерби',
      heat_final: 'Хит+финал'
    })[format];
    return label ? p0T(label) : (format || '—');
  }

  function p0ReasonLabel(reason) {
    var label = ({
      all_finished: 'Все финишировали',
      timeout: 'Таймаут',
      stopped: 'Остановлен'
    })[reason];
    return label ? p0T(label) : (reason || '—');
  }

  function p0KindLabel(kind) {
    var label = ({ contact: 'Контакт', cut: 'Срезка', reset: 'Ресет', drag: 'Ctrl-драг', dq: 'DQ' })[kind];
    return label ? p0T(label) : (kind || '—');
  }

  function p0MissionFormatLabel(format) {
    var label = ({ taxi: 'Такси', delivery: 'Доставка', bus: 'Автобус' })[format];
    return label ? p0T(label) : p0T('Нет данных');
  }

  function p0MissionTariffLabel(tariff) {
    var label = ({ econom: 'Эконом', comfort: 'Комфорт', comfortPlus: 'Комфорт+', business: 'Бизнес', cargo: 'Груз', bus: 'Автобус' })[tariff];
    return label ? p0T(label) : p0T('Нет данных');
  }

  function p0MissionReasonLabel(reason) {
    var label = ({ completed: 'Завершена', timeout: 'Таймаут', abandoned: 'Прервана',
      load_timeout: 'Время на погрузку/выгрузку истекло',
      wait_timeout: 'Клиент не дождался',
      passenger_left: 'Пассажир ушёл', cargo_destroyed: 'Груз уничтожен',
      bus_disabled: 'Автобус повреждён',
      route_failed: 'Маршрут недоступен' })[reason];
    return label ? p0T(label) : p0T('Нет данных');
  }

  function p0MissionPenaltiesText(value) {
    var raw = String(value === null || value === undefined ? '' : value).trim();
    if (!raw) return '—';
    var labels = { damage: 'Урон', harsh: 'Резкое вождение', late_pickup: 'Опоздание к подаче' };
    var parts = raw.split(';').map(function (part) {
      return part.trim();
    }).filter(function (part) {
      if (!part.length) return false;
      var sep = part.indexOf(':');
      if (sep < 0) return true;
      var key = part.slice(0, sep).trim();
      var amount = part.slice(sep + 1).trim();
      if (key === 'damage' && amount && isFinite(Number(amount)) && Number(amount) <= 0) return false;
      return true;
    });
    if (!parts.length) return '—';
    var entries = [];
    var damageEntry = null;
    var damageSum = 0;
    var harshEntry = null;
    var harshCount = 0;
    parts.forEach(function (token) {
      var sep = token.indexOf(':');
      var key = sep >= 0 ? token.slice(0, sep).trim() : token.trim();
      var amount = sep >= 0 ? token.slice(sep + 1).trim() : '';
      var num = amount ? Number(amount) : NaN;
      if (key === 'damage' && amount && isFinite(num)) {
        if (!damageEntry) {
          damageEntry = { kind: 'damage' };
          entries.push(damageEntry);
        }
        damageSum += num;
        return;
      }
      if (key === 'harsh') {
        if (!amount) {
          if (!harshEntry) {
            harshEntry = { kind: 'harsh' };
            entries.push(harshEntry);
          }
          harshCount += 1;
          return;
        }
        if (isFinite(num) && num >= 1 && Math.floor(num) === num) {
          if (!harshEntry) {
            harshEntry = { kind: 'harsh' };
            entries.push(harshEntry);
          }
          harshCount += num;
          return;
        }
      }
      entries.push({ kind: 'token', token: token });
    });
    function formatDamage(sum) {
      if (sum < 1 - 1e-9) return '';
      return String(Math.round((sum + 1e-9) * 100) / 100);
    }
    var rendered = entries.map(function (entry) {
      if (entry.kind === 'damage') {
        var damageText = formatDamage(damageSum);
        return damageText ? p0T('Урон') + ': ' + damageText : null;
      }
      if (entry.kind === 'harsh') {
        var harshLabel = p0T('Резкое вождение');
        return harshCount > 1 ? harshLabel + ': ' + harshCount : harshLabel;
      }
      var token = entry.token;
      var sep = token.indexOf(':');
      var key = sep >= 0 ? token.slice(0, sep) : token;
      var amount = sep >= 0 ? token.slice(sep + 1) : '';
      if (key === 'missed_stop') {
        return amount
          ? p0T('Пропущено остановок') + ': ' + amount
          : p0T('Пропущена остановка');
      }
      var label = Object.prototype.hasOwnProperty.call(labels, key) ? p0T(labels[key]) : '';
      if (!label) return token;
      return amount ? label + ': ' + amount : label;
    }).filter(function (item) {
      return item !== null;
    });
    return rendered.length ? rendered.join('; ') : '—';
  }

  function p0MissionDistance(value) {
    if (value === null || value === undefined || value === '') return '—';
    var n = Number(value);
    if (!isFinite(n) || n < 0) return '—';
    if (n >= 1000) return (n / 1000).toFixed(1) + ' ' + p0T('км');
    return Math.round(n) + ' ' + p0T('м');
  }

  // Locale-independent travel time: m:ss or h:mm:ss.
  function p0MissionTime(value) {
    if (value === null || value === undefined || value === '') return '—';
    var n = Number(value);
    if (!isFinite(n) || n < 0) return '—';
    var total = Math.round(n);
    var hours = Math.floor(total / 3600);
    var mins = Math.floor((total % 3600) / 60);
    var secs = total % 60;
    if (hours > 0) return hours + ':' + p0Pad2(mins) + ':' + p0Pad2(secs);
    return mins + ':' + p0Pad2(secs);
  }

  function p0NormIncident(raw) {
    return {
      id: p0Pick(raw, ['id', 'incident_id'], ''),
      raceId: String(p0Pick(raw, ['race_id', 'raceId'], '')),
      ts: p0Pick(raw, ['ts', 'time', 'created_at'], null),
      pid: p0Pick(raw, ['pid', 'player_id'], ''),
      name: String(p0Pick(raw, ['name', 'player_name'], '')),
      kind: String(p0Pick(raw, ['kind', 'type'], '')).toLowerCase(),
      detail: String(p0Pick(raw, ['detail', 'details', 'reason'], '')),
      otherPid: p0Pick(raw, ['other_pid', 'other_player_id'], ''),
      otherName: String(p0Pick(raw, ['other_name', 'other_player', 'other'], ''))
    };
  }

  function p0NormSeason(raw) {
    return {
      id: String(p0Pick(raw, ['id', 'season_id'], '')),
      name: String(p0Pick(raw, ['name', 'title'], '')),
      startsAt: p0Pick(raw, ['starts_at', 'start'], null),
      endsAt: p0Pick(raw, ['ends_at', 'end'], null),
      active: p0Bool(p0Pick(raw, ['active', 'is_active'], false))
    };
  }

  function p0NormMod(raw) {
    var enabled = p0Pick(raw, ['enabled', 'active', 'is_active'], null);
    var status = String(p0Pick(raw, ['status', 'state'], ''));
    if (!status) status = p0Bool(enabled) ? 'active' : 'disabled';
    if (status === 'enabled' || status === 'on') status = 'active';
    if (status === 'off') status = 'disabled';
    return {
      name: String(p0Pick(raw, ['name', 'filename', 'file'], '')),
      status: status,
      size: p0Num(p0Pick(raw, ['size', 'size_bytes', 'bytes'], 0), 0),
      sha: String(p0Pick(raw, ['sha256', 'sha', 'hash'], '')),
      mtime: p0Pick(raw, ['mtime', 'modified', 'mtime_iso', 'updated_at'], null),
      version: String(p0Pick(raw, ['version', 'ver'], ''))
    };
  }

  function p0NormBackup(raw) {
    return {
      name: String(p0Pick(raw, ['name', 'filename', 'file', 'id'], '')),
      createdAt: p0Pick(raw, ['created_at', 'created', 'mtime', 'ts'], null),
      size: p0Num(p0Pick(raw, ['size', 'size_bytes', 'bytes'], 0), 0),
      kind: String(p0Pick(raw, ['kind', 'type'], ''))
    };
  }

  function p0NormSchedule(raw) {
    var seconds = p0Pick(raw, ['interval_seconds', 'interval_sec', 'every_seconds'], null);
    var minutes = p0Pick(raw, ['interval_minutes', 'every_minutes', 'minutes'], null);
    if (seconds === null && minutes !== null) seconds = p0Num(minutes, 0) * 60;
    if (minutes === null && seconds !== null) minutes = p0Num(seconds, 0) / 60;
    return {
      id: String(p0Pick(raw, ['id', 'schedule_id'], '')),
      name: String(p0Pick(raw, ['name', 'title'], '')),
      action: String(p0Pick(raw, ['action', 'kind', 'type', 'task'], '')).toLowerCase(),
      seconds: seconds === null ? null : p0Num(seconds, 0),
      minutes: minutes === null ? '' : minutes,
      nextRun: p0Pick(raw, ['next_run', 'next_at', 'next', 'next_ts'], null),
      lastRun: p0Pick(raw, ['last_run', 'last_at'], null),
      enabled: p0Bool(p0Pick(raw, ['enabled', 'active'], true))
    };
  }

  /* ------------------------------------------------------------- rendering */

  function p0EmptyRow(colspan, text) {
    return '<tr class="p0-empty"><td colspan="' + colspan + '">' + p0Esc(text) + '</td></tr>';
  }

  function p0SystemEmpty(body, empty, text, actionId, actionLabel) {
    if (!body) return;
    var table = body.closest('.table-container');
    if (!table) return;
    var banner = table.nextElementSibling;
    if (!banner || !banner.classList.contains('p0-empty-banner')) {
      banner = document.createElement('div');
      banner.className = 'p0-empty-banner';
      table.after(banner);
    }
    table.hidden = empty;
    banner.hidden = !empty;
    if (empty) {
      banner.textContent = text;
      if (actionId) {
        var target = $(actionId);
        var button = document.createElement('button');
        button.type = 'button'; button.className = 'btn btn-sm'; button.textContent = actionLabel;
        button.disabled = !target || target.disabled;
        button.addEventListener('click', function () { if (target) { target.click(); target.focus(); } });
        banner.appendChild(button);
      }
    }
  }

  function p0RenderSeasonSelect() {
    var select = $('p0-season-select');
    if (!select) return;
    var html = state.seasons.map(function (season) {
      var label = season.name || ('Сезон ' + season.id);
      if (season.active) label += ' · активный';
      return '<option value="' + p0Esc(season.id) + '">' + p0Esc(label) + '</option>';
    }).join('');
    if (!html) html = '<option value="">' + p0Esc(p0T('Сезонов нет')) + '</option>';
    select.innerHTML = html;
    if (state.seasonId) select.value = state.seasonId;
    var table = $('p0-season-table');
    if (table) table.hidden = !state.seasons.length;
    p0SyncSeasonActivate();
  }

  function p0RenderLeaderboard(data) {
    state.leaderboard = data;
    var body = $('p0-season-body');
    if (!body) return;
    var rows = p0Array(data, ['leaderboard', 'standings', 'points', 'season_points', 'rows']);
    if (!rows.length) {
      body.innerHTML = p0EmptyRow(3, p0T('В этом сезоне очков пока нет.'));
      return;
    }
    body.innerHTML = rows.map(function (row, index) {
      var place = p0Pick(row, ['place', 'position'], index + 1);
      var name = p0Pick(row, ['name', 'player_name', 'username', 'player'], '—');
      var points = p0Pick(row, ['points', 'score', 'total'], 0);
      var pid = p0Pick(row, ['pid', 'player_id'], '');
      var uid = String(p0Pick(row, ['uid', 'driver_uid'], ''));
      var nameCell = uid !== ''
        ? p0PlayerLink(name, pid, '', uid)
        : (pid !== '' ? p0PlayerLink(name, pid) : p0Esc(name));
      return '<tr>' +
        '<td class="p0-mono">' + p0Esc(place) + '</td>' +
        '<td>' + nameCell + '</td>' +
        '<td class="p0-mono">' + p0Esc(points) + '</td>' +
        '</tr>';
    }).join('');
  }

  var P0_MOBILE_LABELS = {
    'p0-history-body': ['Дата:', 'Формат:', 'Победитель:', 'Участников:', 'Причина:', ''],
    'p0-modules-body': ['', 'Модуль:', 'Сторона:', 'Версия:', 'Статус:', 'Состояние:', 'Применение:', ''],
    'p0-mods-body': ['Мод:', 'Размер:', 'SHA-256:', 'Изменён:', 'Целостность:'],
    'p0-integrity-body': ['Мод:', 'Статус:', 'SHA-256:', 'Ожидалось:', 'Размер:'],
    'p0-backups-body': ['Файл:', 'Создан:', 'Размер:', ''],
    'p0-schedules-body': ['ID:', 'Задача:', 'Интервал:', 'Следующий запуск:', 'Статус:', ''],
    'p0-crash-events-body': ['Время:', 'Маркер:', 'Деталь:', 'Снимок:'],
    'p0-crash-history-body': ['Время:', 'Маркер:', 'Деталь:', 'Снимок:'],
    'p0-crash-snapshots-body': ['Время:', 'Маркер:', 'Каталог:'],
    'p0-bundle-current-body': ['Файл:', 'Размер:', 'SHA-256:'],
    'p0-bundle-snapshots-body': ['ID:', 'Создан:', 'Версия:', 'Размер:', ''],
    'p0-rbac-body': ['Пользователь:', 'Роль:', ''],
    'p0-audit-body': ['Время:', 'Пользователь:', 'Действие:', 'Детали:'],
    'p0-players-body': ['Игрок:', 'Заездов:', 'Побед:', 'Подиумов:', 'Лучшее время:', ''],
    'p0-incidents-body': ['Время:', 'Заезд:', 'Игрок:', 'Тип:', 'Деталь:', 'Другой игрок:'],
    'p0-season-body': ['Место:', 'Игрок:', 'Очки:'],
    'p0-missions-body': ['Дата:', 'Водитель:', 'Формат:', 'Тариф:', 'Звёзды:', 'Счёт:', 'Дистанция:', 'Время в пути:', 'Итог:', 'Штрафы:'],
    'p0-missions-top-body': ['Водитель:', 'Миссий:', 'Счёт:', 'Средний рейтинг:'],
    'modsTableBody': ['', '', '', 'Версия:', 'Размер:', 'Изменён:', 'Статус:', ''],
    'serverPluginsTableBody': ['', 'Описание:', 'Размер:', 'Статус:', '']
  };

  var p0MobileObserver = null;

  // Real sr-only labels for screen readers; the CSS ::before copy stays for
  // the mobile card visuals. Runs on render and on any dynamic row insert.
  function p0ApplyCellLabels(body, labels) {
    if (!body || !labels) return;
    Array.prototype.forEach.call(body.querySelectorAll('tr'), function (row) {
      if (row.classList.contains('p0-empty')) return;
      var cells = row.children;
      for (var i = 0; i < cells.length && i < labels.length; i++) {
        var key = labels[i];
        if (!key) continue;
        var cell = cells[i];
        if (cell.tagName !== 'TD') continue;
        var span = null;
        for (var c = 0; c < cell.children.length; c++) {
          if (cell.children[c].classList && cell.children[c].classList.contains('p0-mobile-label')) {
            span = cell.children[c];
            break;
          }
        }
        if (!span) {
          span = document.createElement('span');
          span.className = 'sr-only p0-mobile-label';
          cell.insertBefore(span, cell.firstChild);
        }
        var text = p0T(key);
        if (span.textContent !== text) span.textContent = text;
      }
    });
  }

  // Mobile cards get the same field labels the history table already had.
  function p0MobileLabels() {
    if (!p0MobileObserver && typeof MutationObserver !== 'undefined') {
      p0MobileObserver = new MutationObserver(function (mutations) {
        var touched = {};
        mutations.forEach(function (mutation) {
          var target = mutation.target;
          var body = target && target.closest ? target.closest('tbody') : null;
          if (body && body.id && P0_MOBILE_LABELS[body.id]) touched[body.id] = body;
        });
        Object.keys(touched).forEach(function (id) {
          p0ApplyCellLabels(touched[id], P0_MOBILE_LABELS[id]);
        });
      });
    }
    Object.keys(P0_MOBILE_LABELS).forEach(function (id) {
      var body = $(id);
      if (!body) return;
      body.setAttribute('data-p0-mobile', '1');
      P0_MOBILE_LABELS[id].forEach(function (label, index) {
        body.style.setProperty('--p0-l' + (index + 1), JSON.stringify(p0T(label)));
      });
      p0ApplyCellLabels(body, P0_MOBILE_LABELS[id]);
      if (p0MobileObserver && body.dataset.p0MobileObserved !== '1') {
        body.dataset.p0MobileObserved = '1';
        p0MobileObserver.observe(body, { childList: true, subtree: true });
      }
    });
  }

  function p0RenderHistory() {
    var body = $('p0-history-body');
    if (!body) return;
    var filter = $('p0-history-suspicious');
    var races = filter && filter.checked ? state.history.filter(function (race) { return race.suspicious; }) : state.history;
    if (!races.length) {
      body.innerHTML = p0EmptyRow(6, state.history.length ? p0T('Подозрительных заездов среди загруженных нет.') : p0T('Заездов пока нет — история появится после первого заезда.'));
      return;
    }
    body.innerHTML = races.map(function (race) {
      var date = p0Date(race.startedAt || race.endedAt);
      var id = p0Esc(race.id);
      var labels = { fast_vs_median: p0T('быстрее медианы'), short_finish: p0T('слишком короткий финиш'), many_cuts: p0T('много срезов'), many_resets: p0T('много ресетов') };
      var hint = race.suspicion.split(',').map(function (reason) { return labels[reason] || reason; }).join(', ');
      // A suspicious race is a state, not a call to action: no tab stop, amber.
      var flag = race.suspicious
        ? ' <span class="p0-history-flag" data-state="warn" title="' + p0Esc(hint) + '">' + p0Esc(p0T('Требует проверки')) + '</span>' +
          (hint ? '<span class="p0-dim p0-history-hint">' + p0Esc(hint) + '</span>' : '')
        : '';
      var winnerPid = '';
      (race.results || []).some(function (result) {
        if (p0Num(p0Pick(result, ['place', 'position'], 0)) === 1) {
          winnerPid = p0Pick(result, ['pid', 'player_id'], '');
          return true;
        }
        return false;
      });
      var hasParticipants = (race.results && race.results.length) || (race.participantRows && race.participantRows.length);
      var participants = hasParticipants
        ? '<button type="button" class="p0-link" data-p0-action="race-participants" data-race="' + id + '">' + p0Esc(race.participants) + '</button>'
        : p0Esc(race.participants);
      return '<tr>' +
        '<td class="p0-mono p0-nowrap">' + p0Esc(date) + '</td>' +
        '<td>' + p0Esc(race.format ? p0FormatLabel(race.format) : p0ModeLabel(race.mode)) + '</td>' +
        '<td>' + (race.winner ? p0PlayerLink(race.winner, winnerPid) : '—') + flag + '</td>' +
        '<td class="p0-mono">' + participants + '</td>' +
        '<td>' + p0Esc(p0ReasonLabel(race.reason)) + '</td>' +
        '<td class="p0-actions">' +
          '<button type="button" class="btn btn-sm" data-p0-action="race-incidents" data-race="' + id + '">' + p0Esc(p0T('Инциденты')) + '</button>' +
        '</td>' +
        '</tr>';
    }).join('');
  }

  function p0RenderPlayers() {
    var body = $('p0-players-body');
    if (!body) return;
    if (!state.players.length) {
      body.innerHTML = p0EmptyRow(6, p0T('Игроков пока нет.'));
      return;
    }
    body.innerHTML = state.players.map(function (player) {
      var pid = p0Esc(player.pid);
      return '<tr>' +
        '<td>' + (player.pid !== undefined && player.pid !== null ? p0PlayerLink(player.name || ('PID ' + player.pid), player.pid) : p0Esc(player.name || ('PID ' + player.pid))) + '</td>' +
        '<td class="p0-mono">' + p0Esc(player.races) + '</td>' +
        '<td class="p0-mono">' + p0Esc(player.wins) + '</td>' +
        '<td class="p0-mono">' + p0Esc(player.podiums) + '</td>' +
        '<td class="p0-mono">' + p0Esc(p0Time(player.bestTime)) + '</td>' +
        '<td class="p0-actions">' +
          '<button type="button" class="btn btn-sm" data-p0-action="open-profile" data-pid="' + pid + '">' + p0Esc(p0T('Профиль')) + '</button>' +
        '</td>' +
        '</tr>';
    }).join('');
  }

  function p0RenderRoleOptions(selected) {
    return ACTIVE_ROLES.map(function (role) {
      return '<option value="' + role + '"' + (role === selected ? ' selected' : '') + '>' + role + '</option>';
    }).join('');
  }

  function p0RenderRbac(users) {
    var body = $('p0-rbac-body');
    if (!body) return;
    if (!users.length) {
      body.innerHTML = p0EmptyRow(3, 'Список пользователей пуст.');
      return;
    }
    var admin = p0Can('admin');
    body.innerHTML = users.map(function (row) {
      var isSelf = row.user === state.user;
      return '<tr>' +
        '<td>' + p0Esc(row.user) + (isSelf ? ' <span class="p0-dim">' + p0Esc(p0T('(вы)')) + '</span>' : '') + '</td>' +
        '<td><select class="input-field p0-role-select" data-p0-role-user="' + p0Esc(row.user) + '"' +
          (admin ? '' : ' disabled title="' + p0Esc(p0T('Изменять роли может только admin')) + '"') + '>' +
          p0RenderRoleOptions(row.role) +
        '</select></td>' +
        '<td class="p0-actions">' +
          '<button type="button" class="btn btn-sm" data-p0-action="save-role" data-user="' + p0Esc(row.user) + '"' +
          (admin ? '' : ' disabled title="' + p0Esc(p0T('Изменять роли может только admin')) + '"') +
          '>' + p0Esc(p0T('Сохранить')) + '</button>' +
        '</td>' +
        '</tr>';
    }).join('');
    if (!admin) p0SetNote('p0-rbac-note', 'Изменение ролей доступно только роли admin.', 'warn');
  }

  function p0RenderAudit(entries) {
    state.audit = entries;
    var body = $('p0-audit-body');
    if (!body) return;
    if (!entries.length) {
      body.innerHTML = p0EmptyRow(4, p0T('Записей аудита пока нет.'));
      return;
    }
    body.innerHTML = entries.map(function (entry) {
      var detail = entry.detail;
      if (typeof detail === 'string') {
        try { detail = JSON.parse(detail); } catch (e) { /* Plain text is also valid. */ }
      }
      if (detail && typeof detail === 'object') detail = Object.keys(detail).map(function (key) {
        var value = detail[key];
        return '<div><strong>' + p0Esc(key) + ':</strong> ' + p0Esc(value && typeof value === 'object' ? JSON.stringify(value) : value) + '</div>';
      }).join('');
      else detail = p0Esc(detail || '—');
      return '<tr>' +
        '<td class="p0-mono">' + p0Esc(p0Date(entry.ts)) + '</td>' +
        '<td>' + p0Esc(entry.user || '—') + '</td>' +
        '<td class="p0-mono">' + p0Esc(entry.action || '—') + '</td>' +
        '<td>' + detail + '</td>' +
        '</tr>';
    }).join('');
  }

  function p0RenderMods(data) {
    var body = $('p0-mods-body');
    if (!body) return;
    var mods = p0Array(data, ['mods', 'manifest', 'files']).map(p0NormMod);
    var total = p0Pick(data, ['total_size', 'total_bytes', 'size_total'], null);
    if (total === null) {
      total = mods.reduce(function (sum, mod) { return sum + mod.size; }, 0);
    }
    total = p0Num(total, 0);
    var limit = p0Num(p0Pick(data, ['limit_bytes', 'size_limit', 'limit'], MOD_SIZE_LIMIT), MOD_SIZE_LIMIT);

    var totalEl = $('p0-mods-total');
    if (totalEl) totalEl.textContent = p0T('Всего:') + ' ' + mods.length + ' · ' + p0Size(total);

    var warning = $('p0-mods-warning');
    if (warning) {
      var over = p0Bool(p0Pick(data, ['over_limit', 'limit_exceeded'], false)) || (limit > 0 && total > limit);
      warning.hidden = !over;
      warning.textContent = over
        ? p0T('Модпак больше {limit}: {total}. Клиенты будут дольше входить, стоит почистить старые архивы.').replace('{limit}', p0Size(limit)).replace('{total}', p0Size(total))
        : '';
    }

    var names = mods.map(function (mod) { return mod.name; });
    state.integrity.forEach(function (item) {
      if (names.indexOf(item.name) < 0) {
        var missing = p0NormMod(item);
        if (item.size === null || item.size === undefined) missing.size = null;
        mods.push(missing);
      }
    });
    p0SystemEmpty(body, !mods.length, 'Клиентских модов нет.', 'p0-mods-refresh', 'Пересчитать');
    if (!mods.length) {
      body.innerHTML = '';
      return;
    }
    body.innerHTML = mods.map(function (mod) {
      var sha = mod.sha ? mod.sha.slice(0, 12) : '—';
      var integrity = state.integrity.find(function (item) { return item.name === mod.name; });
      var status = integrity ? integrity.status : (state.integrityLoaded ? 'unknown' : 'loading');
      var labels = { ok: 'В порядке', changed: 'Изменён', missing: 'Отсутствует', unknown: 'Без baseline', loading: 'Проверка…' };
      return '<tr>' +
        '<td><span class="p0-truncate" title="' + p0Esc(mod.name) + '">' + p0Esc(mod.name) + '</span></td>' +
        '<td class="p0-mono">' + p0Esc(mod.size === null ? '—' : p0Size(mod.size)) + '</td>' +
        '<td><span class="p0-sha" title="' + p0Esc(mod.sha) + '">' + p0Esc(sha) + '</span></td>' +
        '<td class="p0-mono">' + p0Esc(p0Date(mod.mtime)) + '</td>' +
        '<td><span class="p0-diag-status" data-status="' + p0Esc(status) + '" title="' + p0Esc(integrity && integrity.expected_sha256 ? p0T('Ожидалось:') + ' ' + integrity.expected_sha256 : '') + '">' + p0Esc(labels[status] ? p0T(labels[status]) : status) + '</span></td>' +
        '</tr>';
    }).join('');
  }

  function p0RenderBackups(backups) {
    var body = $('p0-backups-body');
    if (!body) return;
    backups = Array.isArray(backups) ? backups : [];
    var canRestore = p0Can('admin');
    var canDelete = p0Can('admin');
    p0SystemEmpty(body, !backups.length, 'Бэкапов нет.', 'p0-backups-run', 'Создать первый');
    if (!backups.length) {
      body.innerHTML = p0EmptyRow(4, 'Бэкапов пока нет. Создайте первый.');
      return;
    }
    body.innerHTML = backups.map(function (backup) {
      var name = p0Esc(backup.name);
      var restoreLabel = p0Esc(p0T('Восстановить'));
      var deleteLabel = p0Esc(p0T('Удалить'));
      var badge = backup.kind === 'auto'
        ? '<span class="p0-auto-badge" title="' + p0Esc(p0T('Автобэкап перед перезапуском')) + '">' +
          p0Esc(p0T('авто')) + '</span>'
        : '';
      return '<tr>' +
        '<td class="p0-mono"><span class="p0-truncate" title="' + name + '">' + name + '</span>' + badge + '</td>' +
        '<td class="p0-mono">' + p0Esc(p0Date(backup.createdAt)) + '</td>' +
        '<td class="p0-mono">' + p0Esc(p0Size(backup.size)) + '</td>' +
        '<td class="p0-actions">' +
          '<button type="button" class="btn btn-sm btn-icon" data-p0-action="restore-backup" data-name="' + name + '"' +
            (canRestore ? '' : ' disabled') + ' aria-label="' + restoreLabel + '" title="' + (canRestore ? restoreLabel : 'Восстановление доступно только admin') + '">' + P0_ICON_RESTORE + '</button>' +
          '<button type="button" class="btn btn-sm btn-danger-ghost btn-icon" data-p0-action="delete-backup" data-name="' + name + '"' +
            (canDelete ? '' : ' disabled') + ' aria-label="' + deleteLabel + '" title="' + (canDelete ? deleteLabel : 'Удаление доступно ролям operator и admin') + '">' + P0_ICON_TRASH + '</button>' +
        '</td>' +
        '</tr>';
    }).join('');
  }

  function p0RenderSchedules(schedules) {
    var body = $('p0-schedules-body');
    if (!body) return;
    schedules = Array.isArray(schedules) ? schedules : [];
    var canDelete = p0Can('admin');
    p0SystemEmpty(body, !schedules.length, 'Расписаний нет.', 'p0-schedule-action', 'Добавить');
    if (!schedules.length) {
      body.innerHTML = p0EmptyRow(6, 'Расписаний нет.');
      return;
    }
    body.innerHTML = schedules.map(function (task) {
      var id = p0Esc(task.id);
      var interval = '—';
      if (task.seconds !== null && task.seconds > 0) {
        interval = task.seconds % 60 === 0
          ? p0Esc(p0PresetT('каждые {v} мин', { v: task.seconds / 60 }))
          : p0Esc(p0PresetT('каждые {v} сек', { v: task.seconds }));
      }
      var next = task.nextRun ? p0Date(task.nextRun) : '—';
      var actionLabel = task.action === 'restart' ? p0T('Перезапуск') : task.action === 'backup' ? p0T('Бэкап') : (task.action || '—');
      var taskLabel = task.name || actionLabel;
      return '<tr>' +
        '<td class="p0-mono">' + p0Esc(task.id) + '</td>' +
        '<td><span class="p0-truncate" title="' + p0Esc(taskLabel) + '">' + p0Esc(taskLabel) + '</span>' +
          (task.name ? ' <span class="p0-dim">(' + p0Esc(actionLabel) + ')</span>' : '') + '</td>' +
        '<td>' + interval + '</td>' +
        '<td class="p0-mono">' + p0Esc(next) + '</td>' +
        '<td>' + p0Esc(p0T(task.enabled ? 'Активно' : 'Выключено')) + '</td>' +
        '<td class="p0-actions">' +
          '<button type="button" class="btn btn-sm btn-danger-ghost btn-icon" data-p0-action="delete-schedule" data-id="' + id + '"' +
            (canDelete ? '' : ' disabled') + ' aria-label="' + p0Esc(p0T('Удалить')) + '" title="' + (canDelete ? p0Esc(p0T('Удалить')) : 'Удаление доступно ролям operator и admin') + '">' + P0_ICON_TRASH + '</button>' +
        '</td>' +
        '</tr>';
    }).join('');
  }

  var P0_MODULE_LABELS = {
    core: 'Ядро',
    race: 'Заезды',
    time: 'Время суток',
    powerups: 'Бонусы и свободная езда',
    hud: 'HUD и интерфейс клиента',
    history: 'История и статистика',
    missions: 'Соло-миссии',
    admin: 'Управление и доступ'
  };

  function p0ModuleLabel(module) {
    var id = module && module.id;
    var label = P0_MODULE_LABELS[id];
    if (label) return p0T(label);
    return (module && (module.name || module.id)) || '';
  }

  function p0ModuleSide(module) {
    var sides = [];
    if (module.server) sides.push(p0T('сервер'));
    if (module.client) sides.push(p0T('клиент'));
    return sides.length ? sides.join(' + ') : p0T('панель');
  }

  function p0RenderModules(modules) {
    var body = $('p0-modules-body');
    if (!body) return;
    modules = Array.isArray(modules) ? modules : [];
    state.modules = modules;
    var admin = state.roleKnown && state.role === 'admin';
    var bulk = $('p0-modules-bulk');
    if (bulk) bulk.hidden = !admin || !modules.some(function (module) { return module.optional === true; });
    if (!modules.length) {
      body.innerHTML = p0EmptyRow(7, p0T('Список модулей недоступен.'));
      return;
    }
    body.innerHTML = modules.map(function (module) {
      var requires = (module.requires || []).map(function (item) {
        return item.id + (item.range || item.version ? ' ' + (item.range || item.version) : '') +
          (item.state === 'missing' ? ' (не выполнено)' : '');
      }).join(', ') || '—';
      var dependents = (module.dependents || []).filter(function (id) {
        return modules.some(function (candidate) { return candidate.id === id && candidate.enabled; });
      });
      if (dependents.length) requires += ' · используют: ' + dependents.join(', ');
      var healthKey = String(module.health || (module.enabled ? 'enabled' : 'disabled'));
      var healthLabel = p0T(({ enabled: 'Работает', disabled: 'Выключен', pending_restart: 'Ждёт перезапуска', degraded: 'Нарушена работа', version_mismatch: 'Несовпадение версий', manifest_error: 'Ошибка манифеста', recovery_required: 'Требуется восстановление' })[healthKey] || healthKey);
      var alwaysOn = module.optional === false;
      var stateLabel = alwaysOn ? 'Всегда включён' : (module.enabled ? 'Включён' : 'Выключен');
      var healthExtra = (healthKey !== 'enabled' && healthKey !== 'disabled')
        ? ' <span class="p0-module-health" data-health="' + p0Esc(healthKey) + '">' + p0Esc(healthLabel) + '</span>'
        : '';
      var action = module.enabled ? 'disable' : 'enable';
      var canToggle = module.optional === true;
      var actionCell;
      if (canToggle) {
        actionCell = admin
          ? '<button type="button" class="btn btn-sm" data-p0-action="module-toggle" data-id="' + p0Esc(module.id) + '" data-action="' + action + '">' + p0Esc(p0T(module.enabled ? 'Выключить' : 'Включить')) + '</button>'
          : '<span class="p0-dim">' + p0Esc(p0T('Только чтение')) + '</span>';
      } else if (alwaysOn) {
        actionCell = '<span class="p0-dim" aria-hidden="true">—</span>';
      } else {
        actionCell = '<span class="p0-dim">' + p0Esc(p0T('Нет переключателя')) + '</span>';
      }
      return '<tr>' +
        '<td>' + (admin && canToggle ? '<input type="checkbox" data-module-select="' + p0Esc(module.id) + '" aria-label="' + p0Esc(p0T('Выбрать модули')) + ': ' + p0Esc(p0ModuleLabel(module)) + '">' : '') + '</td>' +
        '<td><strong>' + p0Esc(p0ModuleLabel(module)) + '</strong><span class="p0-module-id" data-i18n-skip>' + p0Esc(module.id) + '</span></td>' +
        '<td>' + p0Esc(p0ModuleSide(module)) + '</td>' +
        '<td class="p0-mono">' + p0Esc(module.version === '1.0.0' || module.version === '1.1.0' ? p0T('в составе') + ' ' + (state.bundleVersion || module.version) : (module.version || '—')) + '</td>' +
        '<td><span class="status-badge' + (module.enabled ? ' is-ok' : '') + '">' + p0Esc(p0T(stateLabel)) + '</span>' + healthExtra + '</td>' +
        '<td class="p0-module-deps" title="' + p0Esc(p0T('Зависимости:') + ' ' + requires) + '">' + p0Esc(({dashboard_reload: p0T('Сразу в панели'), server_restart: p0T('Перезапуск сервера'), server_restart_and_client_reconnect: p0T('Перезапуск сервера и переподключение клиентов')})[module.restart_policy] || module.restart_policy || '—') + '</td>' +
        '<td class="p0-actions">' + actionCell + '</td>' +
        '</tr>';
    }).join('');
    p0UpdateModuleSelection();
  }

  function p0UpdateModuleSelection() {
    var selected = document.querySelectorAll('[data-module-select]:checked');
    var label = $('p0-modules-selected');
    if (label) label.textContent = p0T('Выбрано:') + ' ' + selected.length;
    var bulk = $('p0-modules-bulk');
    if (bulk) bulk.dataset.selected = selected.length ? '1' : '0';
    ['p0-modules-enable-selected', 'p0-modules-disable-selected'].forEach(function (id) {
      var button = $(id);
      if (button && button.dataset.busy !== '1') button.disabled = !selected.length || !state.roleKnown || state.role !== 'admin';
    });
    var all = $('p0-modules-select-all');
    if (all) {
      var boxes = document.querySelectorAll('[data-module-select]');
      all.checked = boxes.length > 0 && selected.length === boxes.length;
      all.indeterminate = selected.length > 0 && selected.length < boxes.length;
    }
  }

  function p0LoadModulePresets() {
    return p0Api('/api/p0/modules/presets').then(function (data) {
      state.modulePresets = p0Array(data, ['presets']);
      var select = $('p0-modules-preset-select');
      if (select) {
        select.innerHTML = state.modulePresets.length ? state.modulePresets.map(function (preset) {
          return '<option data-i18n-skip value="' + p0Esc(preset.name) + '">' + p0Esc(preset.name) + '</option>';
        }).join('') : '<option value="">Нет пресетов</option>';
      }
      var admin = state.roleKnown && state.role === 'admin';
      ['p0-modules-preset-apply', 'p0-modules-preset-save'].forEach(function (id) {
        var button = $(id);
        if (button) button.disabled = !admin || (id.indexOf('apply') >= 0 && !state.modulePresets.length);
      });
    }).catch(function (err) {
      p0Fail('p0-modules-presets-note', err, 'Пресеты');
    });
  }

  var P0_CALENDAR_STATUS_LABELS = {
    pending: 'Запланировано',
    started: 'Запущено',
    ended: 'Завершено',
    cancelled: 'Отменено',
    missed: 'Пропущено',
    error: 'Ошибка'
  };

  function p0PresetT(template, values) {
    var text = p0T(template);
    Object.keys(values || {}).forEach(function (key) {
      text = text.split('{' + key + '}').join(String(values[key]));
    });
    return text;
  }

﻿  function p0PresetIsBuiltin(preset) {
    return !!(preset && (preset.builtin === true || String(preset.id).indexOf('builtin:') === 0));
  }

  function p0PresetText(preset, field) {
    if (!preset) return '';
    var ru = preset[field];
    var en = preset[field + '_en'];
    return p0Ru() ? (ru || en || '') : (en || ru || '');
  }

  function p0SyncPresetRegionLabels() {
    var race = $('race-preset-cards');
    if (race && typeof race.setAttribute === 'function') {
      race.setAttribute('aria-label', p0T('Конфиги заезда'));
    }
    var mission = $('mission-preset-cards');
    if (mission && typeof mission.setAttribute === 'function') {
      mission.setAttribute('aria-label', p0T('Конфиги работы'));
    }
  }

  function p0PresetPoolParts(cfg) {
    cfg = cfg || {};
    var parts = [];
    if (Array.isArray(cfg.vehicle_classes) && cfg.vehicle_classes.length) {
      parts.push(p0PresetT('Классы: {n}', { n: cfg.vehicle_classes.length }));
    }
    if (Array.isArray(cfg.transmissions) && cfg.transmissions.length) {
      parts.push(p0PresetT('Коробки: {n}', { n: cfg.transmissions.length }));
    }
    var minP = p0Num(cfg.min_power_hp, 0);
    var maxP = p0Num(cfg.max_power_hp, 0);
    if (minP > 0 || maxP > 0) {
      var range = minP > 0 && maxP > 0
        ? p0PresetT('{min}–{max} л.с.', { min: minP, max: maxP })
        : (minP > 0
          ? p0PresetT('от {min} л.с.', { min: minP })
          : p0PresetT('до {max} л.с.', { max: maxP }));
      parts.push(p0PresetT('Мощность: {v}', { v: range }));
    }
    if (typeof cfg.bomzh_filter === 'boolean') {
      parts.push(p0PresetT('Бомж-фильтр: {v}', { v: p0T(cfg.bomzh_filter ? 'вкл' : 'выкл') }));
    }
    return parts;
  }

  function p0PresetPoolSummary(cfg) {
    cfg = cfg || {};
    var parts = p0PresetPoolParts(cfg);
    if (parts.length) return parts.join(' · ');
    return Object.keys(cfg).length ? '' : p0T('Пул не сохранён');
  }

  function p0PresetFairnessValue(mode, penalty, limit) {
    if (mode === undefined || mode === null || mode === '') return p0T('как в текущих правилах');
    mode = String(mode);
    if (mode === 'off') return p0T('выкл');
    if (mode === 'disq') return p0T('DQ');
    if (mode !== 'penalty') return p0T('как в текущих правилах');
    if (penalty === undefined || penalty === null || penalty === ''
        || limit === undefined || limit === null || limit === '') {
      return p0T('как в текущих правилах');
    }
    var base = p0PresetT('штраф +{n} с', { n: p0Num(penalty, 10) });
    var count = p0Num(limit, 0);
    return base + ' · ' + (count > 0 ? p0PresetT('DQ на {n}', { n: count }) : p0T('без DQ'));
  }

  function p0PresetRuleChips(cfg) {
    var chips = [p0PresetT('Формат: {v}', { v: p0FormatLabel(cfg.race_format) })];
    var repair = ({
      disq: 'дисквалификация',
      penalty: 'штраф +15с',
      freeze5: 'заморозка 5 с',
      checkpoint: 'к чекпоинту',
      allow: 'разрешён'
    })[cfg.repair_mode];
    if (repair) chips.push(p0PresetT('Ремонт: {v}', { v: p0T(repair) }));
    var reset = cfg.reset_limit === 0 || cfg.reset_limit === '0' ? p0T('выкл') : String(p0Num(cfg.reset_limit, 2));
    chips.push(p0PresetT('Ресеты: {v}', { v: reset }));
    chips.push(p0PresetT('Чекпоинты: {v}', { v: p0Bool(cfg.checkpoints_enabled) ? p0T('вкл') : p0T('выкл') }));
    chips.push(p0PresetT('Срезы: {v}', { v: p0PresetFairnessValue(cfg.cut_mode, cfg.cut_penalty_sec, cfg.cut_limit) }));
    chips.push(p0PresetT('Ctrl-драг: {v}', { v: p0PresetFairnessValue(cfg.drag_mode, cfg.drag_penalty_sec, cfg.drag_limit) }));
    var collision = ({
      off: 'выкл',
      penalty: 'штраф +10 с',
      freeze: 'заморозка 2.5 с',
      disq: 'DQ'
    })[cfg.collision_mode];
    if (collision) chips.push(p0PresetT('Столкновения: {v}', { v: p0T(collision) }));
    return chips;
  }

  function p0RenderRacePresetCard(preset) {
    var cfg = preset && preset.config && typeof preset.config === 'object' ? preset.config : {};
    var rawId = String(preset.id);
    var id = p0Esc(rawId);
    var builtin = p0PresetIsBuiltin(preset);
    var displayName = p0PresetText(preset, 'name') || '—';
    var owner = preset.created_by ? String(preset.created_by) : '';
    var mine = !builtin && (!owner || owner === state.user);
    var badgeLabel = builtin ? p0T('Встроенный') : (mine ? p0T('Мой') : owner);
    var badgeTitle = preset.updated_by ? p0PresetT('Обновил: {name}', { name: preset.updated_by }) : '';
    var badge = '<span class="race-preset-badge" data-kind="' + (builtin ? 'builtin' : 'user') + '"' +
      (badgeTitle ? ' title="' + p0Esc(badgeTitle) + '"' : '') + '>' + p0Esc(badgeLabel) + '</span>';
    var applied = state.appliedPresetId && String(state.appliedPresetId) === rawId;
    var appliedBadge = applied
      ? '<span class="race-preset-badge race-preset-applied">' + p0Esc(p0T('Применён')) + '</span>'
      : '';
    var poolSummary = p0PresetPoolSummary(cfg);
    var meta = poolSummary ? '<span class="race-preset-pool">' + p0Esc(poolSummary) + '</span>' : '';
    var allChips = p0PresetRuleChips(cfg);
    var chips = allChips.slice(0, 3).map(function (chip) {
      return '<span class="race-preset-chip">' + p0Esc(chip) + '</span>';
    }).join('');
    var operator = p0Can('operator');
    var opTitle = p0T('Нужна роль operator');
    var startTitle = p0T('Применить настройки и запустить выбранный режим');
    var copyTitle = p0T('Создать свою копию конфига');
    var applyTitle = operator ? p0T('Применить') : opTitle;
    var canDelete = !builtin && preset.can_delete === true;
    var actions = '' +
      '<button type="button" class="btn btn-sm" data-p0-action="preset-apply" data-id="' + id + '"' +
        ' aria-label="' + p0Esc(p0T('Применить')) + '" title="' + p0Esc(applyTitle) + '"' +
        (operator ? '' : ' disabled') + '>' + P0_ICON_CHECK +
        '<span class="btn-label">' + p0Esc(p0T('Применить')) + '</span></button>' +
      '<button type="button" class="btn btn-sm' + (applied ? ' btn-primary' : '') + '" data-p0-action="preset-apply-start" data-id="' + id + '"' +
        ' aria-label="' + p0Esc(p0T('Запустить')) + '" title="' + p0Esc(operator ? startTitle : opTitle) + '"' +
        (operator ? '' : ' disabled') + '>' + P0_ICON_PLAY +
        '<span class="btn-label">' + p0Esc(p0T('Запустить')) + '</span></button>' +
      '<button type="button" class="btn btn-sm btn-icon" data-p0-action="preset-copy" data-id="' + id + '"' +
        ' aria-label="' + p0Esc(p0T('Сохранить копию')) + '" title="' + p0Esc(operator ? copyTitle : opTitle) + '"' +
        (operator ? '' : ' disabled') + '>' + P0_ICON_COPY + '</button>';
    if (!builtin && preset.can_edit) {
      actions += '<button type="button" class="btn btn-sm btn-icon" data-p0-action="preset-overwrite" data-id="' + id + '"' +
        ' aria-label="' + p0Esc(p0T('Перезаписать')) + '" title="' +
        p0Esc(operator ? p0T('Перезаписать конфиг текущими настройками из формы') : opTitle) + '"' +
        (operator ? '' : ' disabled') + '>' + P0_ICON_SAVE + '</button>';
    }
    if (canDelete) {
      actions += '<button type="button" class="btn btn-sm btn-danger-ghost btn-icon" data-p0-action="preset-delete" data-id="' + id + '"' +
        ' aria-label="' + p0Esc(p0T('Удалить')) + '" title="' + p0Esc(p0T('Удалить')) + '">' + P0_ICON_TRASH + '</button>';
    }
    return '<article class="race-preset-card" data-preset-id="' + id + '" data-preset-kind="' + (builtin ? 'builtin' : 'user') + '"' + (applied ? ' data-applied="1"' : '') + '>' +
      '<div class="race-preset-card-head"><h3 class="race-preset-card-title">' + p0Esc(displayName) + '</h3>' +
        '<span class="race-preset-badges">' + appliedBadge + badge + '</span></div>' +
      (meta ? '<div class="race-preset-meta">' + meta + '</div>' : '') +
      (chips ? '<div class="race-preset-chips">' + chips + '</div>' : '') +
      '<div class="race-preset-actions">' + actions + '</div>' +
    '</article>';
  }

  function p0RenderRacePresets() {
    var root = $('race-preset-cards');
    p0SyncPresetRegionLabels();
    if (root) {
      var active = document.activeElement;
      var focusAction = '';
      var focusId = '';
      if (active && root.contains(active) && active.closest) {
        var focused = active.closest('[data-p0-action]');
        if (focused) {
          focusAction = focused.getAttribute('data-p0-action') || '';
          focusId = focused.getAttribute('data-id') || '';
        }
      }
      var errorHtml = state.racePresetsError
        ? '<div class="race-preset-empty state-error" role="alert"><span>' + p0Esc(p0T('Не удалось загрузить конфиги')) + '</span> ' +
          '<button type="button" class="btn btn-sm" data-p0-action="presets-retry">' + p0Esc(p0T('Повторить')) + '</button></div>'
        : '';
      var listHtml = state.racePresets.length
        ? state.racePresets.map(p0RenderRacePresetCard).join('')
        : (state.racePresetsError ? '' : '<div class="race-preset-empty">' + p0Esc(p0T('Конфигов пока нет. Выберите машины и правила, затем нажмите „Сохранить текущий конфиг“.')) + '</div>');
      p0SetHtml(root, errorHtml + listHtml);
      if (focusAction) {
        var restored = null;
        var nodes = root.querySelectorAll('[data-p0-action="' + focusAction + '"]');
        for (var i = 0; i < nodes.length; i++) {
          if (nodes[i].getAttribute('data-id') === focusId) { restored = nodes[i]; break; }
        }
        if (restored) restored.focus();
        else {
          var heading = document.querySelector('.race-preset-heading');
          if (heading) { heading.setAttribute('tabindex', '-1'); heading.focus(); }
        }
      }
    }
    var control = $('p0-calendar-preset');
    if (control && (!state.racePresetsError || state.racePresets.length)) {
      var currentValue = control.value;
      control.innerHTML = '<option value="">' + p0Esc(p0T('Выберите конфиг')) + '</option>' + state.racePresets.map(function (preset) {
        return '<option data-i18n-skip value="' + p0Esc(String(preset.id)) + '">' + p0Esc(p0PresetText(preset, 'name') || '—') + '</option>';
      }).join('');
      var found = !!(currentValue && state.racePresets.some(function (preset) { return String(preset.id) === String(currentValue); }));
      control.value = found ? currentValue : '';
    }
    p0CalendarPresetChanged();
  }

  function p0LoadRacePresets() {
    return p0Api('/api/p0/presets').then(function (data) {
      state.racePresets = p0Array(data, ['presets']);
      state.racePresetsError = false;
      p0RenderRacePresets();
      p0SetNote('race-presets-note', '', '');
    }).catch(function (err) {
      // Keep the last good list on a refresh failure; an error is not an
      // empty list, so show a retry action instead of "no configs yet".
      state.racePresetsError = true;
      p0RenderRacePresets();
      p0Fail('race-presets-note', err, 'Конфиги');
    });
  }

  function p0PresetNameError(message) {
    var input = $('race-preset-name-input');
    var error = $('race-preset-name-error');
    if (input && error) p0LinkFieldError(input, error, !!message);
    if (error) {
      error.textContent = message || '';
      error.hidden = !message;
    }
    if (message && input) input.focus();
  }

  function p0SaveRacePreset(button) {
    if (!p0Can('operator')) { p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error'); return; }
    var input = $('race-preset-name-input');
    var name = input ? (input.value || '').trim() : '';
    if (!name) {
      p0PresetNameError(p0T('Укажите название конфига'));
      return;
    }
    p0PresetNameError('');
    p0Busy(button, function () {
      return p0Api('/api/p0/presets', p0JsonBody({ name: name, config: p0RacePresetFormConfig() }))
        .then(function (data) {
          var savedName = (data.preset && data.preset.name) || name;
          if (input) input.value = '';
          var msg = p0PresetT('Конфиг «{name}» сохранён', { name: savedName });
          p0SetNote('race-presets-note', msg, 'ok');
          p0Toast(msg, 'success');
          return p0LoadRacePresets();
        }).catch(function (err) { p0Fail('race-presets-note', err, 'Сохранение конфига', true); });
    });
  }

  function p0CopyRacePresetById(id, button) {
    if (!p0Can('operator')) { p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error'); return; }
    var preset = state.racePresets.find(function (item) { return String(item.id) === String(id); });
    if (!preset) { p0Toast(p0T('Выберите конфиг'), 'warning'); return; }
    var baseName = p0PresetText(preset, 'name') || '—';
    var suggested = p0PresetT('{name} (копия)', { name: baseName });
    var srcConfig = preset.config && typeof preset.config === 'object' ? preset.config : {};
    var config = {};
    Object.keys(srcConfig).forEach(function (key) {
      if (key !== 'enabled_mods' && key !== 'enabled_vanilla') config[key] = srcConfig[key];
    });
    p0Prompt({
      title: p0T('Сохранить копию'),
      label: p0T('Название конфига'),
      value: suggested,
      okLabel: p0T('Сохранить копию'),
      maxLength: 80,
      errorMessage: p0T('Укажите название конфига')
    }).then(function (prompted) {
      if (prompted === null) return null;
      var name = String(prompted || '').trim();
      if (!name) { p0Toast(p0T('Укажите название конфига'), 'warning'); return null; }
      return p0Busy(button, function () {
        return p0Api('/api/p0/presets', p0JsonBody({ name: name, config: config }))
          .then(function (data) {
            var savedName = (data.preset && data.preset.name) || name;
            var msg = p0PresetT('Копия конфига «{name}» создана', { name: savedName });
            p0SetNote('race-presets-note', msg, 'ok');
            p0Toast(msg, 'success');
            return p0LoadRacePresets();
          }).catch(function (err) { p0Fail('race-presets-note', err, 'Создание копии конфига', true); });
      });
    });
  }

  function p0OverwriteRacePresetById(id, button) {
    if (!p0Can('operator')) { p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error'); return; }
    var preset = state.racePresets.find(function (item) { return String(item.id) === String(id); });
    if (!preset) { p0Toast(p0T('Выберите конфиг'), 'warning'); return; }
    if (p0PresetIsBuiltin(preset) || !preset.can_edit) {
      p0Toast(p0T('Встроенный конфиг нельзя изменить'), 'error');
      return;
    }
    var displayName = p0PresetText(preset, 'name') || String(preset.id);
    p0Confirm({
      title: p0T('Перезаписать конфиг?'),
      text: p0PresetT('Конфиг «{name}» будет перезаписан текущими настройками из формы.', { name: displayName }),
      okLabel: p0T('Перезаписать'),
      tone: 'danger'
    }).then(function (ok) {
      if (!ok) return;
      return p0Busy(button, function () {
        return p0Api('/api/p0/presets', p0JsonBody({ name: preset.name, config: p0RacePresetFormConfig() }))
          .then(function (data) {
            var savedName = (data.preset && data.preset.name) || preset.name;
            var msg = p0PresetT('Конфиг «{name}» обновлён', { name: savedName });
            p0SetNote('race-presets-note', msg, 'ok');
            p0Toast(msg, 'success');
            return p0LoadRacePresets();
          }).catch(function (err) { p0Fail('race-presets-note', err, 'Обновление конфига', true); });
      });
    });
  }

  function p0StartNeedsConfirm() {
    var online = false;
    var players = 0;
    var phase = 'idle';
    try {
      if (typeof evControlState !== 'undefined') {
        online = !!evControlState.online;
        phase = evControlState.phase || 'idle';
      }
      if (typeof evPlayers !== 'undefined' && Array.isArray(evPlayers)) players = evPlayers.length;
      if (typeof currentServerOnline !== 'undefined') online = online || !!currentServerOnline;
      if (!players && typeof currentServerPlayers !== 'undefined') players = Number(currentServerPlayers) || 0;
    } catch (e) {}
    var phaseActive = phase === 'ready' || phase === 'countdown' || phase === 'racing' || phase === 'intermission';
    return { needed: online && (players > 0 || phaseActive), players: players, phase: phase, active: phaseActive };
  }

  function p0ApplyRacePresetById(id, start, button) {
    if (!p0Can('operator')) { p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error'); return; }
    if (!id) { p0Toast(p0T('Выберите конфиг'), 'warning'); return; }
    var preset = state.racePresets.find(function (item) { return String(item.id) === String(id); });
    // Start applies the config and queues the race in one backend call; the
    // form then mirrors the returned config without saving it a second time.
    var path = '/api/p0/presets/' + encodeURIComponent(String(id)) + (start ? '/start' : '/apply');
    var run = function () {
      return p0Busy(button, function () {
        return p0Api(path, p0JsonBody({})).then(function (data) {
          if (data.config && typeof window.applyRacePresetFormConfig === 'function') {
            window.applyRacePresetFormConfig(data.config);
          } else if (data.preset && data.preset.config && typeof window.applyRacePresetFormConfig === 'function') {
            window.applyRacePresetFormConfig(data.preset.config);
          }
          state.appliedPresetId = String(id);
          var name = (data.preset && data.preset.name) || (preset ? p0PresetText(preset, 'name') : '');
          var applied = name ? p0PresetT('Конфиг «{name}» применён', { name: name }) : p0T('Конфиг применён');
          if (start) {
            p0SetNote('race-presets-note', p0T('Команда старта поставлена в очередь.'), 'ok');
          } else {
            p0SetNote('race-presets-note', applied, 'ok');
          }
          p0Toast(applied, 'success');
          p0RenderRacePresets();
        }).catch(function (err) { p0Fail('race-presets-note', err, 'Применение конфига', true); });
      });
    };
    if (start) {
      var ctx = p0StartNeedsConfirm();
      if (ctx.needed) {
        var text = ctx.players > 0
          ? p0PresetT('Запустить заезд? Сейчас на сервере игроков: {n}.', { n: ctx.players })
          : p0T('Запустить заезд при активной фазе?');
        p0Confirm({
          title: p0T('Запустить заезд?'),
          text: text,
          okLabel: p0T('Запустить'),
          tone: 'primary'
        }).then(function (ok) { if (ok) run(); });
        return;
      }
    }
    run();
  }

  function p0DeleteRacePresetById(id, button) {
    var preset = state.racePresets.find(function (item) { return String(item.id) === String(id); });
    if (!preset) { p0Toast(p0T('Выберите конфиг'), 'warning'); return; }
    if (p0PresetIsBuiltin(preset)) {
      p0Toast(p0T('Встроенный конфиг нельзя удалить'), 'error');
      return;
    }
    if (preset.can_delete !== true) {
      p0Toast(p0T('Удаление доступно владельцу или admin'), 'error');
      return;
    }
    var displayName = p0PresetText(preset, 'name') || String(preset.id);
    p0Confirm({
      title: p0T('Удалить конфиг?'),
      text: p0PresetT('Конфиг «{name}» будет удалён.', { name: displayName }),
      okLabel: p0T('Удалить'),
      tone: 'danger'
    }).then(function (ok) {
      if (!ok) return;
      return p0Busy(button, function () {
        return p0Api('/api/p0/presets/' + encodeURIComponent(String(id)), { method: 'DELETE' }).then(function () {
          p0Toast(p0T('Конфиг удалён'), 'success');
          if (state.appliedPresetId && String(state.appliedPresetId) === String(id)) state.appliedPresetId = '';
          return p0LoadRacePresets();
        }).catch(function (err) { p0Fail('race-presets-note', err, 'Удаление конфига', true); });
      });
    });
  }

  function p0CalendarKindValue() {
    var kindEl = $('p0-calendar-kind');
    var kind = kindEl ? kindEl.value : 'race';
    return kind === 'free_roam' || kind === 'custom' ? kind : 'race';
  }

  function p0CalendarPresetChanged() {
    var kind = p0CalendarKindValue();
    var preset = $('p0-calendar-preset');
    var format = $('p0-calendar-format');
    var field = $('p0-calendar-format-field');
    var readonly = $('p0-calendar-format-readonly');
    var chipsEl = $('p0-calendar-preset-chips');
    var selected = null;
    if (preset && preset.value) {
      selected = state.racePresets.find(function (item) { return String(item.id) === String(preset.value); });
    }
    if (preset) {
      preset.disabled = kind !== 'race';
      preset.required = kind === 'race';
    }
    var selectedFormat = selected && selected.config && selected.config.race_format
      ? String(selected.config.race_format) : '';
    if (format) {
      if (selectedFormat) format.value = selectedFormat;
      format.disabled = true;
      format.title = p0T('Формат берётся из выбранного конфига');
    }
    if (field) {
      field.hidden = kind !== 'race';
      field.classList.toggle('p0-calendar-field-disabled', kind === 'race');
    }
    if (readonly) {
      if (kind === 'race' && selected) {
        var cfg = selected.config || {};
        var presetName = p0PresetText(selected, 'name') || '—';
        var fmt = p0FormatLabel(selectedFormat || 'sprint');
        readonly.textContent = fmt + ' · ' + p0PresetT('Конфиг: {v}', { v: presetName });
      } else {
        readonly.textContent = p0T('Формат берётся из выбранного конфига');
      }
    }
    if (chipsEl) {
      if (kind === 'race' && selected) {
        var cfgChips = p0PresetRuleChips(selected.config || {}).slice(0, 4);
        var pool = p0PresetPoolSummary(selected.config || {});
        chipsEl.innerHTML = cfgChips.concat(pool ? [pool] : []).map(function (chip) {
          return '<span class="race-preset-chip">' + p0Esc(chip) + '</span>';
        }).join('');
        chipsEl.hidden = !chipsEl.innerHTML;
      } else {
        chipsEl.innerHTML = '';
        chipsEl.hidden = true;
      }
    }
  }

  function p0CalendarIsMobile() {
    if (window.matchMedia) return window.matchMedia('(max-width: 1000px)').matches;
    return (window.innerWidth || 0) <= 1000;
  }

  function p0CalendarApplyResponsive() {
    var card = $('p0-calendar-form-card');
    var toggle = $('p0-calendar-form-toggle');
    if (!card) return;
    var mobile = p0CalendarIsMobile();
    if (!mobile) {
      delete card.dataset.collapsed;
      if (toggle) toggle.setAttribute('aria-expanded', 'true');
      return;
    }
    if (!card.dataset.collapsed) card.dataset.collapsed = '1';
    if (toggle) toggle.setAttribute('aria-expanded', card.dataset.collapsed === '1' ? 'false' : 'true');
  }

  function p0CalendarFormToggle() {
    var card = $('p0-calendar-form-card');
    var toggle = $('p0-calendar-form-toggle');
    if (!card) return;
    var collapsed = card.dataset.collapsed === '1';
    card.dataset.collapsed = collapsed ? '0' : '1';
    if (toggle) toggle.setAttribute('aria-expanded', collapsed ? 'true' : 'false');
    if (collapsed) {
      var first = card.querySelector('select, input, textarea, button');
      if (first) first.focus();
    }
  }
  window.p0CalendarFormToggle = p0CalendarFormToggle;

  function p0CalendarFieldError(input, message) {
    if (!input) return;
    var field = input.closest('.p0-field') || input.parentNode;
    if (!field) return;
    var err = field.querySelector('.p0-field-error');
    if (!err) {
      err = document.createElement('div');
      err.className = 'p0-field-error';
      err.setAttribute('role', 'alert');
      err.id = (input.id ? input.id : 'p0-calendar-field') + '-error';
      field.appendChild(err);
    } else if (!err.id) {
      err.id = (input.id ? input.id : 'p0-calendar-field') + '-error';
    }
    if (message) {
      err.textContent = message;
      err.hidden = false;
      p0LinkFieldError(input, err, true);
      input.focus();
    } else {
      err.textContent = '';
      err.hidden = true;
      p0LinkFieldError(input, err, false);
    }
  }

  function p0CalendarClearErrors() {
    ['p0-calendar-title', 'p0-calendar-starts', 'p0-calendar-ends', 'p0-calendar-preset'].forEach(function (id) {
      var el = $(id);
      if (el) {
        p0CalendarFieldError(el, '');
        el.removeAttribute('aria-invalid');
      }
    });
  }

  function p0CalendarKindChanged() {
    var kind = p0CalendarKindValue();
    var raceFields = $('p0-calendar-race-fields');
    if (raceFields) raceFields.hidden = kind !== 'race';
    var autoStart = $('p0-calendar-auto-start');
    if (autoStart) {
      autoStart.disabled = kind !== 'race';
      if (kind !== 'race') autoStart.checked = false;
    }
    var title = $('p0-calendar-title');
    if (title) {
      title.placeholder = kind === 'free_roam' ? p0T('Свободная езда')
        : kind === 'custom' ? p0T('Название события') : p0T('Вечерний спринт');
    }
    p0CalendarPresetChanged();
    p0CalendarApplyResponsive();
  }

  window.p0CalendarKindChanged = p0CalendarKindChanged;
  window.p0CalendarPresetChanged = p0CalendarPresetChanged;

  function p0CalendarEventKind(item) {
    var kind = item && item.kind ? String(item.kind) : 'race';
    return kind === 'free_roam' || kind === 'custom' ? kind : 'race';
  }

  function p0CalendarKindLabel(item) {
    var kind = p0CalendarEventKind(item);
    if (kind === 'free_roam') return p0T('Свободная езда');
    if (kind === 'custom') return p0T('Своё событие');
    var format = item && item.format ? String(item.format) : '';
    return format ? p0FormatLabel(format) : p0T('Заезд');
  }

  function p0CalendarStatusLabel(status) {
    var label = P0_CALENDAR_STATUS_LABELS[status];
    return label ? p0T(label) : String(status || '—');
  }

  function p0CalendarDateParts(value) {
    var ms = p0TsMs(value);
    if (isNaN(ms)) return null;
    var date = new Date(ms);
    var lang = (document.documentElement.lang || 'ru').toLowerCase();
    var locale = lang.indexOf('ru') === 0 ? 'ru-RU' : (lang || 'en');
    var month;
    try {
      month = date.toLocaleDateString(locale, { month: 'short' }).replace(/\.$/, '');
    } catch (e) {
      month = p0Pad2(date.getMonth() + 1);
    }
    return {
      day: p0Pad2(date.getDate()),
      month: month,
      time: p0Pad2(date.getHours()) + ':' + p0Pad2(date.getMinutes()),
      full: p0DateFormat(ms)
    };
  }

  function p0CalendarEndParts(item) {
    var startMs = p0TsMs(item && item.starts_at);
    var endMs = p0TsMs(item && item.ends_at);
    if (isNaN(endMs)) return null;
    var startDate = isNaN(startMs) ? null : new Date(startMs);
    var endDate = new Date(endMs);
    var sameDay = !!(startDate &&
      startDate.getFullYear() === endDate.getFullYear() &&
      startDate.getMonth() === endDate.getMonth() &&
      startDate.getDate() === endDate.getDate());
    return {
      ms: endMs,
      time: p0Pad2(endDate.getHours()) + ':' + p0Pad2(endDate.getMinutes()),
      full: p0DateFormat(endMs),
      sameDay: sameDay
    };
  }

  function p0RenderCalendarCard(item) {
    item = item || {};
    var status = String(item.status || 'pending');
    var kind = p0CalendarEventKind(item);
    var id = p0Esc(item.id);
    var parts = p0CalendarDateParts(item.starts_at);
    var endParts = p0CalendarEndParts(item);
    var endTimeHtml = '';
    if (parts && endParts && endParts.sameDay) {
      endTimeHtml = '<span class="p0-calendar-end-time" title="' + p0Esc(p0PresetT('До: {v}', { v: endParts.full })) + '">' +
        p0Esc(p0PresetT('до {v}', { v: endParts.time })) + '</span>';
    }
    var dateHtml = parts
      ? '<div class="p0-calendar-date" title="' + p0Esc(parts.full) + '">' +
          '<span class="p0-calendar-day">' + p0Esc(parts.day) + '</span>' +
          '<span class="p0-calendar-month">' + p0Esc(parts.month) + '</span>' +
          '<span class="p0-calendar-time">' + p0Esc(parts.time) + '</span>' +
          endTimeHtml +
        '</div>'
      : '<div class="p0-calendar-date p0-calendar-date--text">' + p0Esc(p0Date(item.starts_at)) + '</div>';
    var configName = item.config_name ? String(item.config_name) : '';
    if (!configName && item.config_id) {
      var configPreset = state.racePresets.find(function (row) { return String(row.id) === String(item.config_id); });
      if (configPreset) configName = p0PresetText(configPreset, 'name');
    }
    var metaParts = [];
    if (endParts && (!parts || !endParts.sameDay)) {
      metaParts.push(p0PresetT('До: {v}', { v: endParts.full }));
    }
    if (kind === 'race' && configName) {
      metaParts.push(p0PresetT('Конфиг: {v}', { v: configName }));
    } else if (kind === 'race' && item.config_id) {
      metaParts.push(p0T('Конфиг удалён'));
    } else if (kind === 'race') {
      metaParts.push(p0PresetT('Формат: {v}', { v: p0CalendarKindLabel(item) }));
    }
    var operator = p0Can('operator');
    var admin = state.roleKnown && state.role === 'admin';
    var actions = '';
    if (status === 'pending') {
      var runLabel = kind === 'race' ? p0T('Запустить') : p0T('Начать');
      actions += '<button type="button" class="btn btn-sm btn-primary" data-p0-action="calendar-run" data-id="' + id + '"' +
        (operator ? '' : ' disabled aria-disabled="true"') + '>' + p0Esc(runLabel) + '</button>';
      actions += '<button type="button" class="btn btn-sm" data-p0-action="calendar-cancel" data-id="' + id + '"' +
        (operator ? '' : ' disabled aria-disabled="true"') + '>' + p0Esc(p0T('Отменить')) + '</button>';
      if (kind === 'race') {
        var autoStartTitle = item.auto_start
          ? p0T('Запускать автоматически при ≥2 игроках')
          : p0T('Заезд запускается только вручную');
        actions += '<button type="button" class="btn btn-sm" data-p0-action="calendar-auto-start" data-id="' + id + '" aria-pressed="' + (item.auto_start ? 'true' : 'false') + '" title="' + p0Esc(autoStartTitle) + '"' +
          (operator ? '' : ' disabled aria-disabled="true"') + '>' +
          p0Esc(p0T(item.auto_start ? 'Авто-старт: вкл' : 'Авто-старт: выкл')) + '</button>';
      }
    } else if (status === 'started') {
      var endedByTime = !!(endParts && Date.now() >= endParts.ms);
      if (kind === 'race' && !endedByTime) {
        actions += '<button type="button" class="btn btn-sm btn-primary" data-p0-action="calendar-run" data-id="' + id + '"' +
          (operator ? '' : ' disabled aria-disabled="true"') + '>' + p0Esc(p0T('Запустить ещё заезд')) + '</button>';
      }
      actions += '<button type="button" class="btn btn-sm" data-p0-action="calendar-finish" data-id="' + id + '"' +
        (operator ? '' : ' disabled aria-disabled="true"') + '>' + p0Esc(p0T('Завершить')) + '</button>';
    }
    if (admin) {
      actions += '<button type="button" class="btn btn-sm btn-danger-ghost" data-p0-action="calendar-delete" data-id="' + id + '" aria-label="' + p0Esc(p0T('Удалить')) + '" title="' + p0Esc(p0T('Удалить')) + '">' + P0_ICON_TRASH + '<span class="btn-label">' + p0Esc(p0T('Удалить')) + '</span></button>';
    }
    var description = item.description ? '<p class="p0-calendar-desc">' + p0Esc(item.description) + '</p>' : '';
    var errorHtml = item.error ? '<div class="p0-calendar-error">' + p0Esc(item.error) + '</div>' : '';
    return '<article class="p0-calendar-card" data-event-id="' + id + '" data-status="' + p0Esc(status) + '" data-kind="' + p0Esc(kind) + '">' +
      dateHtml +
      '<div class="p0-calendar-card-main">' +
        '<div class="p0-calendar-card-top">' +
          '<h3 class="p0-calendar-card-title" tabindex="-1">' + p0Esc(item.title || ('#' + item.id)) + '</h3>' +
          '<span class="p0-calendar-kind-badge" data-kind="' + p0Esc(kind) + '">' + p0Esc(p0CalendarKindLabel(item)) + '</span>' +
        '</div>' +
        '<div class="p0-calendar-meta">' +
          '<span class="p0-calendar-status" data-status="' + p0Esc(status) + '">' + p0Esc(p0CalendarStatusLabel(status)) + '</span>' +
          metaParts.map(function (part) { return '<span class="p0-calendar-meta-item">' + p0Esc(part) + '</span>'; }).join('') +
        '</div>' +
        description + errorHtml +
        (actions ? '<div class="p0-calendar-actions">' + actions + '</div>' : '') +
      '</div>' +
    '</article>';
  }

  function p0CalendarSortMs(item) {
    var ms = p0TsMs(item && item.starts_at);
    return isNaN(ms) ? 0 : ms;
  }

  function p0RenderCalendar(events) {
    var root = $('p0-calendar-list');
    if (!root) return;
    events = Array.isArray(events) ? events.slice() : [];
    var pending = events.filter(function (item) {
      return String((item && item.status) || 'pending') === 'pending';
    }).sort(function (a, b) { return p0CalendarSortMs(a) - p0CalendarSortMs(b); });
    var past = events.filter(function (item) {
      return String((item && item.status) || 'pending') !== 'pending';
    }).sort(function (a, b) { return p0CalendarSortMs(b) - p0CalendarSortMs(a); });
    var active = document.activeElement;
    var focusAction = '';
    var focusId = '';
    if (active && root.contains(active) && active.closest) {
      var focused = active.closest('[data-p0-action]');
      if (focused) {
        focusAction = focused.getAttribute('data-p0-action') || '';
        focusId = focused.getAttribute('data-id') || '';
      }
    }
    var html = '';
    if (state.calendarError) {
      html += '<div class="p0-calendar-error p0-calendar-error-state" role="alert">' +
        '<span>' + p0Esc(p0T('Не удалось загрузить календарь')) + '</span> ' +
        '<button type="button" class="btn btn-sm" data-p0-action="calendar-retry">' + p0Esc(p0T('Повторить')) + '</button></div>';
    }
    if (!state.calendarError || pending.length || past.length) {
      html += '<div class="p0-calendar-section">' +
        '<h3 class="p0-calendar-section-title">' + p0Esc(p0T('Ближайшие')) + '</h3>';
      if (pending.length) {
        html += '<div class="p0-calendar-cards">' + pending.map(p0RenderCalendarCard).join('') + '</div>';
      } else if (!state.calendarError) {
        html += '<div class="p0-calendar-empty">' +
          '<svg class="icon p0-calendar-empty-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>' +
          '<p>' + p0Esc(p0T('Пока ничего не запланировано. Создайте заезд, свободную езду или своё событие.')) + '</p></div>';
      }
      html += '</div>';
      if (past.length) {
        html += '<div class="p0-calendar-section p0-calendar-section--past">' +
          '<h3 class="p0-calendar-section-title">' + p0Esc(p0T('Прошедшие')) + '</h3>' +
          '<div class="p0-calendar-cards">' + past.map(p0RenderCalendarCard).join('') + '</div></div>';
      }
    }
    root.innerHTML = html;
    var newId = calendarFocusId;
    calendarFocusId = '';
    if (newId) {
      var newCard = Array.from(root.querySelectorAll('.p0-calendar-card'))
        .find(function (card) { return card.getAttribute('data-event-id') === newId; });
      if (newCard) {
        var newTitle = newCard.querySelector('.p0-calendar-card-title');
        if (newTitle) { newTitle.focus(); return; }
      }
    }
    if (focusAction) {
      var restored = Array.from(root.querySelectorAll('[data-p0-action="' + focusAction + '"]'))
        .find(function (btn) { return btn.getAttribute('data-id') === focusId; });
      if (restored) { restored.focus(); return; }
      var fallback = root.querySelector('.p0-calendar-card-title') || $('p0-calendar-refresh') || root;
      if (fallback && fallback.focus) fallback.focus();
    }
  }

  function p0LoadCalendar() {
    return p0Api('/api/p0/calendar').then(function (data) {
      state.calendar = p0Array(data, ['events']);
      state.calendarError = false;
      p0RenderCalendar(state.calendar);
      p0SetNote('p0-calendar-note', '', '');
    }).catch(function (err) {
      state.calendarError = true;
      p0RenderCalendar(state.calendar);
      p0Fail('p0-calendar-note', err, 'Календарь');
    });
  }

  var calendarFocusId = '';

  function p0CreateCalendarEvent(form) {
    if (!p0Can('operator')) return;
    var kind = p0CalendarKindValue();
    var starts = $('p0-calendar-starts');
    var ends = $('p0-calendar-ends');
    var preset = $('p0-calendar-preset');
    var titleEl = $('p0-calendar-title');
    var descriptionEl = $('p0-calendar-description');
    var announceEl = $('p0-calendar-announce');
    var autoStartEl = $('p0-calendar-auto-start');
    var configId = kind === 'race' && preset && preset.value ? String(preset.value) : null;
    var startsDate = starts && starts.value ? new Date(starts.value) : null;
    var endsDate = ends && ends.value ? new Date(ends.value) : null;
    var startsValid = !!(startsDate && !isNaN(startsDate.getTime()));
    var endsValid = !!(endsDate && !isNaN(endsDate.getTime()));
    var endsIso = endsValid ? endsDate.toISOString() : null;
    var payload = {
      kind: kind,
      title: (titleEl && titleEl.value ? titleEl.value : '').trim(),
      starts_at: startsValid ? startsDate.toISOString() : '',
      ends_at: endsIso,
      description: (descriptionEl && descriptionEl.value ? descriptionEl.value : '').trim(),
      announce_min: p0Num(announceEl && announceEl.value, 0),
      auto_start: !!(kind === 'race' && autoStartEl && autoStartEl.checked),
      config_id: kind === 'race' ? configId : null
    };
    p0CalendarClearErrors();
    p0SetNote('p0-calendar-note', '', '');
    if (!payload.title) { p0CalendarFieldError(titleEl, p0T('Укажите название события')); return; }
    if (kind === 'race' && !configId) { p0CalendarFieldError(preset, p0T('Выберите конфиг заезда')); return; }
    if (!payload.starts_at) { p0CalendarFieldError(starts, p0T('Укажите дату и время события')); return; }
    if (endsValid && startsValid && endsDate.getTime() <= startsDate.getTime()) {
      p0CalendarFieldError(ends, p0T('Окончание должно быть позже начала'));
      return;
    }
    var submit = form ? form.querySelector('button[type="submit"]') : null;
    p0Busy(submit, function () {
      return p0Api('/api/p0/calendar', p0JsonBody(payload)).then(function (data) {
        if (form) form.reset();
        if (ends) ends.value = '';
        if (autoStartEl) autoStartEl.checked = false;
        var announce = $('p0-calendar-announce');
        if (announce) announce.value = '10';
        p0CalendarKindChanged();
        p0CalendarClearErrors();
        calendarFocusId = data && data.event && data.event.id !== undefined ? String(data.event.id) : '';
        p0SetNote('p0-calendar-note', p0T('Событие добавлено в календарь.'), 'ok');
        p0Toast(p0T('Событие добавлено в календарь.'), 'success');
        if (p0CalendarIsMobile()) {
          var formCard = $('p0-calendar-form-card');
          var toggle = $('p0-calendar-form-toggle');
          if (formCard) formCard.dataset.collapsed = '1';
          if (toggle) toggle.setAttribute('aria-expanded', 'false');
          var list = $('p0-calendar-list');
          if (list && list.scrollIntoView) list.scrollIntoView({ block: 'nearest' });
        }
        return p0LoadCalendar();
      }).catch(function (err) { p0Fail('p0-calendar-note', err, 'Создание события', true); });
    });
  }

  function p0CalendarAction(action, id, button) {
    if (action === 'delete' && (!state.roleKnown || state.role !== 'admin')) return;
    if (action !== 'delete' && !p0Can('operator')) return;
    var labels = { run: 'запустить сейчас', cancel: 'отменить', delete: 'удалить', finish: 'завершить' };
    var item = state.calendar.find(function (row) { return String(row.id) === String(id); });
    var kind = p0CalendarEventKind(item);
    var name = item && item.title ? item.title : ('#' + id);
    var path = '/api/p0/calendar/' + encodeURIComponent(id);
    var options;
    if (action === 'delete') options = { method: 'DELETE' };
    else { path += '/' + action; options = p0JsonBody({}); }
    var execute = function () {
      return p0Busy(button, function () {
        return p0Api(path, options).then(function () {
          var note = action === 'delete' ? 'Событие удалено.'
            : action === 'cancel' ? 'Событие отменено.'
            : action === 'finish' ? 'Событие завершено.'
            : kind === 'race' ? 'Команда старта поставлена в очередь.' : 'Событие отмечено запущенным.';
          p0Toast(p0T(note), 'success');
          p0SetNote('p0-calendar-note', p0T(note), 'ok');
          return p0LoadCalendar();
        }).catch(function (err) { p0Fail('p0-calendar-note', err, 'Календарь', true); });
      });
    };
    if (action === 'cancel') {
      p0Confirm({
        title: p0T('Отменить событие?'),
        text: p0PresetT('Отменить событие «{name}»?', { name: name }),
        okLabel: p0T('Отменить'),
        tone: 'primary'
      }).then(function (ok) { if (ok) execute(); });
      return;
    }
    if (action === 'delete') {
      p0Confirm({
        title: p0T('Удалить событие?'),
        text: p0PresetT('Событие «{name}» будет удалено.', { name: name }),
        okLabel: p0T('Удалить'),
        tone: 'danger'
      }).then(function (ok) { if (ok) execute(); });
      return;
    }
    var confirmOptions = action === 'finish'
      ? {
          title: p0T('Завершить событие?'),
          text: p0PresetT('Событие «{name}» будет отмечено завершённым.', { name: name }),
          okLabel: p0T('Завершить'),
          tone: 'primary'
        }
      : {
          title: p0T('Запустить событие?'),
          text: p0PresetT('Запустить событие «{name}» сейчас?', { name: name }),
          okLabel: p0T('Запустить'),
          tone: 'primary'
        };
    p0Confirm(confirmOptions).then(function (ok) {
      if (ok) execute();
    });
  }

  function p0CalendarToggleAutoStart(id, button) {
    if (!p0Can('operator')) return;
    var item = state.calendar.find(function (row) { return String(row.id) === String(id); });
    if (!item || p0CalendarEventKind(item) !== 'race' || String(item.status || 'pending') !== 'pending') return;
    var next = !item.auto_start;
    return p0Busy(button, function () {
      return p0Api('/api/p0/calendar/' + encodeURIComponent(id) + '/auto-start',
        p0JsonBody({ auto_start: next })).then(function () {
        var note = p0T(next ? 'Авто-старт включён.' : 'Авто-старт выключен.');
        p0Toast(note, 'success');
        p0SetNote('p0-calendar-note', note, 'ok');
        return p0LoadCalendar();
      }).catch(function (err) { p0Fail('p0-calendar-note', err, 'Календарь', true); });
    });
  }

  function p0FillTimelineRaceFilter() {
    var select = $('p0-timeline-race');
    if (!select) return;
    var current = state.timelineRaceId;
    select.innerHTML = '<option value="">Все заезды</option>' + state.history.map(function (race) {
      return '<option value="' + p0Esc(race.id) + '">' + p0Esc(race.id + ' · ' + p0Date(race.startedAt)) + '</option>';
    }).join('');
    select.value = current;
    if (select.value !== current) state.timelineRaceId = '';
  }

  function p0LoadTimeline() {
    var raceId = state.timelineRaceId;
    var query = '/api/p0/incidents/timeline?limit=20';
    if (raceId) query += '&race_id=' + encodeURIComponent(raceId);
    return p0Api(query).then(function (data) {
      if (raceId !== state.timelineRaceId) return;
      state.timeline = p0Array(data, ['timeline']);
      p0RenderTimeline();
      p0SetNote('p0-timeline-note', '', '');
    }).catch(function (err) {
      if (raceId !== state.timelineRaceId) return;
      state.timeline = [];
      p0RenderTimeline();
      p0Fail('p0-timeline-note', err, 'Таймлайн');
    });
  }

  function p0RenderTimeline() {
    var list = $('p0-timeline-list');
    if (!list) return;
    if (!state.timeline.length) {
      list.innerHTML = '<div class="p0-empty-cell">' + p0Esc(p0T('Инцидентов нет.')) + '</div>';
      return;
    }
    list.innerHTML = state.timeline.map(function (row) {
      var other = row.other_player || (row.other_pid ? 'PID ' + row.other_pid : '—');
      var metadata = [row.race_id ? p0T('Заезд') + ' ' + row.race_id : '', row.mode ? p0ModeLabel(row.mode) : '', row.format ? p0FormatLabel(row.format) : '']
        .filter(Boolean).join(' · ');
      return '<article class="p0-timeline-item">' +
        '<time class="p0-mono p0-timeline-time">' + p0Esc(p0Date(row.ts)) + '</time>' +
        '<strong class="p0-timeline-player">' + p0Esc(row.player || (row.pid ? 'PID ' + row.pid : '—')) + '</strong>' +
        '<span class="p0-kind" data-kind="' + p0Esc(row.kind) + '">' + p0Esc(p0KindLabel(row.kind)) + '</span>' +
        '<span class="p0-timeline-detail">' + p0Esc(row.detail || '—') + '</span>' +
        '<span class="p0-timeline-other">' + p0Esc(other) + '</span>' +
        (metadata ? '<span class="p0-timeline-meta">' + p0Esc(metadata) + '</span>' : '') +
        '</article>';
    }).join('');
  }

  function p0IncidentMode(table) {
    $('p0-incident-feed-view').hidden = table;
    $('p0-incident-table-view').hidden = !table;
    $('p0-incident-feed').setAttribute('aria-pressed', String(!table));
    $('p0-incident-table-mode').setAttribute('aria-pressed', String(table));
  }

  function p0AnalyticsTime(value) {
    if (value === null || value === undefined || value === '') return '—';
    return p0Duration(value);
  }

  function p0AnalyticsPercent(value) {
    if (value === null || value === undefined || value === '') return '—';
    var n = Number(value);
    return isFinite(n) ? Math.round(n * 100) + '%' : '—';
  }

  function p0RenderAnalytics(summary, playerData) {
    var races = summary.races || {};
    var incidents = summary.incidents || {};
    var results = summary.results || {};
    var sessions = summary.sessions || {};
    var retention = summary.retention || {};
    var retention7 = retention['7'];
    var retention30 = retention['30'];
    var kpis = [
      ['Заездов', races.total || 0, p0T('Финиш:') + ' ' + (races.finished || 0) + ' · ' + p0T('Остановлено:') + ' ' + (races.stopped || 0) + ' · ' + p0T('Таймаут:') + ' ' + (races.timeout || 0)],
      ['Средняя длительность', p0AnalyticsTime(races.average_duration_seconds), 'От старта до завершения заезда'],
      ['Игроков / сессий', (summary.players && summary.players.unique || 0) + ' / ' + (sessions.count || 0), p0T('Средняя сессия:') + ' ' + p0AnalyticsTime(sessions.average_length_seconds)],
      ['DNF / DQ', p0AnalyticsPercent(results.dnf_rate) + ' / ' + p0AnalyticsPercent(results.dq_rate), p0T('Объединённая доля:') + ' ' + p0AnalyticsPercent(results.dnf_dq_rate)]
    ];
    document.querySelectorAll('.p0-analytics-period').forEach(function (el) { el.textContent = state.analyticsDays + ' дней'; });
    var kpiRoot = $('p0-analytics-kpis');
    if (kpiRoot) kpiRoot.innerHTML = kpis.map(function (item) {
      return '<div class="p0-kpi"><div class="p0-kpi-label">' + p0Esc(item[0]) + '</div><div class="p0-kpi-value">' + p0Esc(item[1]) + '</div><div class="p0-dim p0-kpi-note">' + p0Esc(item[2]) + '</div></div>';
    }).join('');

    var formatBody = $('p0-analytics-formats');
    if (formatBody) {
      var formats = summary.formats || [];
      formatBody.innerHTML = formats.length ? formats.map(function (row) {
        return '<tr><td>' + p0Esc(p0FormatLabel(row.format)) + '</td><td class="p0-mono">' + p0Esc(row.races) + '</td><td class="p0-mono">' + p0Esc(p0AnalyticsTime(row.average_finish_time)) + '</td></tr>';
      }).join('') : p0EmptyRow(3, 'Заездов за период нет.');
    }

    var leaders = playerData && playerData.leaders || summary.leaders || {};
    var leaderBody = $('p0-analytics-leaders');
    if (leaderBody) {
      var top = (leaders.wins || []).slice(0, 10);
      leaderBody.innerHTML = top.length ? top.map(function (player) {
        return '<tr><td>' + p0Esc(player.name || ('PID ' + player.pid)) + '</td><td class="p0-mono">' + p0Esc(player.wins) + '</td><td class="p0-mono">' + p0Esc(p0AnalyticsPercent(player.win_rate)) + '</td><td class="p0-mono">' + p0Esc(player.races) + '</td></tr>';
      }).join('') : p0EmptyRow(4, p0T('Результатов за период нет.'));
    }

    var podiumBody = $('p0-analytics-podiums');
    if (podiumBody) {
      var podiumTop = (leaders.podiums || []).slice(0, 10);
      podiumBody.innerHTML = podiumTop.length ? podiumTop.map(function (player) {
        return '<tr><td>' + p0Esc(player.name || ('PID ' + player.pid)) + '</td><td class="p0-mono">' + p0Esc(player.podiums) + '</td><td class="p0-mono">' + p0Esc(player.races) + '</td></tr>';
      }).join('') : p0EmptyRow(3, p0T('Результатов за период нет.'));
    }

    var incidentBody = $('p0-analytics-incidents');
    if (incidentBody) {
      var incidentPlayers = (leaders.incidents || []).slice(0, 10);
      incidentBody.innerHTML = incidentPlayers.length ? incidentPlayers.map(function (player) {
        return '<tr><td>' + p0Esc(player.name || ('PID ' + player.pid)) + '</td><td class="p0-mono">' + p0Esc(player.incidents) + '</td><td>' + p0Esc(player.incident_context || '—') + '</td></tr>';
      }).join('') : p0EmptyRow(3, p0T('Записей инцидентов нет.'));
    }

    var kindBody = $('p0-analytics-kinds');
    if (kindBody) {
      var kinds = incidents.by_kind || [];
      kindBody.innerHTML = kinds.length ? kinds.map(function (item) {
        return '<tr><td><span class="p0-kind" data-kind="' + p0Esc(item.kind) + '">' + p0Esc(p0KindLabel(item.kind)) + '</span></td><td class="p0-mono">' + p0Esc(item.count) + '</td></tr>';
      }).join('') : p0EmptyRow(2, 'Инцидентов за период нет.');
    }
    var limits = $('p0-analytics-limitations');
    if (limits) limits.innerHTML = [p0T('Retention 7 / 30 дней:') + ' ' + p0AnalyticsPercent(retention7 && retention7.rate) + ' / ' + p0AnalyticsPercent(retention30 && retention30.rate), p0T('Инцидентов на заезд:') + ' ' + (incidents.per_race === null || incidents.per_race === undefined ? '—' : incidents.per_race) + ' · ' + p0T('чистых заездов:') + ' ' + (incidents.clean_races || 0)].concat(summary.limitations || []).map(function (text) { return '<li>' + p0Esc(text) + '</li>'; }).join('');
  }

  function p0LoadAnalytics() {
    var days = Number(state.analyticsDays) || 30;
    return p0Guard('analytics', function () {
      return Promise.all([
        p0Api('/api/p0/analytics/summary?days=' + days),
        p0Api('/api/p0/analytics/players?days=' + days + '&limit=50')
      ]).then(function (data) {
        state.analyticsSummary = data[0] || {};
        state.analyticsPlayers = data[1];
        p0RenderAnalytics(state.analyticsSummary, data[1]);
        p0SetNote('p0-analytics-note', '', '');
      }).catch(function (err) {
        var root = $('p0-analytics-kpis');
        if (root) root.innerHTML = '<div class="p0-empty-cell">Не удалось загрузить аналитику.</div>';
        p0Fail('p0-analytics-note', err, 'Аналитика');
      });
    }).then(function (result) {
      // A period change during an in-flight request must win over the old data.
      if (state.analyticsPending) {
        state.analyticsPending = false;
        return p0LoadAnalytics();
      }
      return result;
    });
  }

  function p0RequestAnalytics() {
    if (state.busy.analytics) {
      state.analyticsPending = true;
      return null;
    }
    return p0LoadAnalytics();
  }

  function p0RacePresetFormConfig() {
    function value(id) { var el = $(id); return el ? el.value : ''; }
    function checked(id) { var el = $(id); return !!(el && el.checked); }
    function selected(selector, attribute) {
      return Array.prototype.map.call(document.querySelectorAll(selector), function (el) {
        return el.getAttribute(attribute);
      }).filter(Boolean);
    }
    return {
      race_format: value('ev-race-format'),
      checkpoints_enabled: checked('ev-checkpoints'),
      repair_mode: value('ev-repair-mode'),
      collision_mode: value('ev-collision-mode'),
      collision_both: checked('ev-collision-both'),
      cut_mode: value('ev-cut-mode'),
      cut_penalty_sec: Number(value('ev-cut-penalty')),
      cut_limit: Number(value('ev-cut-limit')),
      drag_mode: value('ev-drag-mode'),
      drag_penalty_sec: Number(value('ev-drag-penalty')),
      drag_limit: Number(value('ev-drag-limit')),
      ring_laps: Number(value('ev-ring-laps')),
      reset_limit: Number(value('ev-reset-limit')),
      dnf_broken: checked('ev-dnf-broken'),
      free_mech_repair: checked('ev-free-mech-repair'),
      auto_dnf_delay: value('ev-auto-dnf-delay') || '10',
      balance_enabled: checked('ev-balance'),
      powerup_mode: value('ev-powerup-mode'),
      finish_timeout_sec: Number(value('ev-finish-timeout')),
      finish_radius: Number(value('ev-finish-radius')),
      random_start: true,
      bomzh_filter: checked('ev-bomzh-filter'),
      sabotage_target: value('ev-sabotage-target'),
      vehicle_classes: selected('.ev-class-chk:checked', 'data-class'),
      transmissions: selected('.ev-trans-chk:checked', 'data-transmission'),
      min_power_hp: Number(value('ev-min-power')) || 0,
      max_power_hp: Number(value('ev-max-power')) || 0
    };
  }

  function p0LoadModules() {
    return p0Guard('modules', function () {
      return Promise.all([p0Api('/api/p0/modules'), p0Api('/api/p0/modules/health')]).then(function (values) {
        var data = values[0];
        var health = values[1];
        p0SetHistoryEnabled(p0HistoryEnabledFrom(data));
        if (data.flags && typeof data.flags.missions === 'boolean') {
          state.missionsModuleEnabled = data.flags.missions;
          state.missionsPendingRestart = !!(data && data.pending_restart);
          p0RenderMissionsModuleState();
        }
        state.moduleRevision = data.revision || '';
        state.bundleVersion = (data.registry && data.registry.bundle_version) || '';
        var revision = $('p0-modules-revision');
        if (revision) { var bundleVersion = data.registry && data.registry.bundle_version; revision.textContent = bundleVersion ? 'Bundle ' + bundleVersion : 'Bundle неизвестен'; revision.title = data.revision || 'Revision недоступна'; }
        var pending = $('p0-modules-pending');
        if (pending) pending.hidden = !data.pending_restart;
        var healthNote = $('p0-modules-health');
        if (healthNote) {
          healthNote.textContent = health.status === 'ok' ? p0T('Реестр и зависимости в порядке.') :
            (health.errors && health.errors.length ? health.errors.map(function (item) { return item.error; }).join('; ') : 'Состояние: ' + health.status);
          healthNote.className = 'p0-note' + (health.status === 'ok' ? ' is-ok' : ' is-warn');
        }
        p0RenderModules(data.modules || []);
        p0SetNote('p0-modules-note', '', '');
        return p0LoadModulePresets();
      }).catch(function (err) {
        var body = $('p0-modules-body');
        if (body) body.innerHTML = '<tr class="p0-empty"><td colspan="7"><span>' + p0Esc(p0T('Не удалось прочитать реестр модулей.')) + '</span> <button type="button" class="btn btn-sm" data-p0-action="modules-retry">' + p0Esc(p0T('Повторить')) + '</button></td></tr>';
        p0Fail('p0-modules-note', err, 'Модули');
      });
    });
  }

  function p0ModuleChange(ids, action, button) {
    if (!state.roleKnown || state.role !== 'admin') {
      p0Toast('Переключение модулей доступно только роли admin', 'error');
      return Promise.resolve();
    }
    var unsupported = ids.filter(function (id) {
      return !state.modules.some(function (module) {
        return module.id === id && module.optional === true;
      });
    });
    if (unsupported.length) {
      p0Toast('У выбранных модулей нет runtime-переключателя.', 'error');
      return Promise.resolve();
    }
    var selected = state.modules.filter(function (module) { return ids.indexOf(module.id) >= 0; });
    var affected = [];
    var prerequisites = [];
    selected.forEach(function (module) {
      if (action === 'enable') (module.requires || []).forEach(function (item) {
        if (prerequisites.indexOf(item.id) < 0) prerequisites.push(item.id);
      });
      if (action === 'disable') (module.dependents || []).forEach(function (id) {
        if (state.modules.some(function (candidate) { return candidate.id === id && candidate.enabled; }) && affected.indexOf(id) < 0) affected.push(id);
      });
    });
    var client = selected.some(function (module) { return module.client; });
    var serverRestart = selected.some(function (module) {
      return String(module.restart_policy || '') !== 'dashboard_reload';
    });
    var reconnect = selected.some(function (module) {
      return String(module.restart_policy || '') === 'server_restart_and_client_reconnect';
    });
    var none = p0T('нет');
    var restartLine = reconnect
      ? p0T('Требуется перезапуск сервера и переподключение клиентов; автоматического перезапуска не будет.')
      : (serverRestart
        ? p0T('Требуется перезапуск сервера; автоматического перезапуска не будет.')
        : p0T('Изменение применяется сразу в панели, перезапуск сервера не нужен.'));
    var lines = [
      p0PresetT('Изменить: {list}.', { list: selected.map(p0ModuleLabel).join(', ') }),
      p0PresetT('Обязательные зависимости: {list}.', { list: prerequisites.length ? prerequisites.join(', ') : none }),
      p0PresetT('Активные зависимые модули: {list}.', { list: affected.length ? affected.join(', ') : none }),
      restartLine,
      p0T('Общий клиентский архив изменится: нет. Архив не перемещается и не пересобирается.') +
        (client ? ' ' + p0T('Меняется client capability в manifest.') : '')
    ];
    return p0Confirm({ title: p0T(action === 'enable' ? 'Включить модули?' : 'Выключить модули?'),
      text: lines.join('\n'), okLabel: p0T(action === 'enable' ? 'Включить' : 'Выключить') }).then(function (ok) {
      if (!ok) return null;
      var path, payload;
      if (ids.length === 1) {
        path = '/api/p0/modules/' + encodeURIComponent(ids[0]) + '/' + action;
        payload = {};
      } else {
        path = '/api/p0/modules/bulk';
        payload = { action: action, ids: ids };
      }
      return p0Busy(button, function () {
        return p0Api(path, p0JsonBody(payload)).then(function (data) {
          return p0LoadModules().then(function () {
            if (data.pending_restart) {
              p0SetNote('p0-modules-note', 'Сохранено. Ожидает перезапуска.', 'warn');
              p0Toast('Флаги модулей сохранены. Ожидает перезапуска.', 'success');
            } else {
              p0SetNote('p0-modules-note', 'Сохранено. Применяется в панели.', 'ok');
              p0Toast('Флаги модулей сохранены.', 'success');
            }
          });
        }).catch(function (err) { p0Fail('p0-modules-note', err, 'Изменение модулей', true); });
      });
    });
  }

  /* --------------------------------------------------------------- loading */

  function p0UsersError(err) {
    var messages = {
      last_admin: 'Должен остаться хотя бы один активный администратор.',
      self_delete: 'Нельзя удалить собственную учётную запись.',
      invalid_username: 'Имя: от 3 до 32 латинских букв, цифр или символов _ . -.',
      invalid_password: 'Пароль должен содержать не менее 8 символов.',
      duplicate_user: 'Пользователь уже существует.',
      not_found: 'Пользователь не найден. Обновите список.',
      admin_required: 'Управление пользователями доступно только администратору.'
    };
    return messages[err.code] ? p0T(messages[err.code]) : p0Error(err);
  }

  function p0UsersRequest(path, options) {
    return fetch(path, Object.assign({ credentials: 'same-origin' }, options || {})).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok || data.success === false || data.error) {
          var err = new Error(data.error || ('HTTP ' + res.status));
          err.code = data.code;
          throw err;
        }
        return data;
      });
    });
  }

  function p0RenderUsers() {
    var list = $('p0-users-list'), form = $('p0-users-form');
    if (!list || !form) return;
    var admin = state.roleKnown && p0Can('admin');
    form.hidden = !admin;
    if (!admin) {
      list.innerHTML = '<p>' + p0Esc(p0T('Список пользователей доступен только администратору.')) + '</p>';
      return;
    }
    list.innerHTML = state.users.map(function (user, index) {
      var local = user.type === 'local';
      var options = ACTIVE_ROLES.map(function (role) { return '<option value="' + role + '"' + (user.role === role ? ' selected' : '') + '>' + role + '</option>'; }).join('');
      return '<div class="p0-user-row" data-user-index="' + index + '"><div class="p0-user-meta"><strong data-i18n-skip>' + p0Esc(user.username) + '</strong> · ' + p0Esc(user.type) + ' · ' + p0Esc(p0T(user.enabled ? 'Активен' : 'Отключён')) + '<br><small>' + p0Esc(p0T('Создан')) + ': ' + p0Esc(p0Date(user.created_at)) + ' · ' + p0Esc(p0T('Обновлён')) + ': ' + p0Esc(p0Date(user.updated_at)) + '</small></div><div class="p0-user-actions">' +
        (local ? '<label>' + p0Esc(p0T('Роль')) + ' <select class="input-field" data-user-action="role">' + options + '</select></label>' +
        '<button type="button" class="btn" data-user-action="password">' + p0Esc(p0T('Сменить пароль')) + '</button><button type="button" class="btn" data-user-action="enabled">' + p0Esc(p0T(user.enabled ? 'Отключить' : 'Включить')) + '</button><button type="button" class="btn btn-icon" data-user-action="delete" aria-label="' + p0Esc(p0T('Удалить')) + '" title="' + p0Esc(p0T('Удалить')) + '">' + P0_ICON_TRASH + '</button>' : p0Esc(user.role)) + '</div></div>';
    }).join('') || '<p>' + p0Esc(p0T('Нет пользователей')) + '</p>';
  }

  function p0LoadUsers() {
    if (!state.roleKnown || !p0Can('admin')) { state.users = []; p0RenderUsers(); return Promise.resolve(); }
    return p0UsersRequest('/api/p0/users').then(function (data) {
      state.users = data.users || [];
      p0RenderUsers();
    }).catch(function (err) { state.users = []; p0RenderUsers(); p0SetNote('p0-users-note', p0UsersError(err), 'error'); });
  }

  function p0LoadGameAdmins() {
    var card = $('p0-game-admins');
    if (!card) return Promise.resolve();
    card.hidden = !state.roleKnown || !p0Can('admin');
    if (card.hidden) return Promise.resolve();
    return Promise.all([p0Api('/api/p0/game-admins'), p0Api('/api/players')]).then(function (values) {
      $('p0-game-admins-list').innerHTML = (values[0].admins || []).map(function (admin) {
        return '<div class="p0-user-row"><div class="p0-user-meta">' + p0Esc(admin.id) + (admin.name ? ' · ' + p0Esc(admin.name) : '') + '</div><button type="button" class="btn btn-icon" data-game-admin-id="' + p0Esc(admin.id) + '" aria-label="' + p0Esc(p0T('Удалить')) + '" title="' + p0Esc(p0T('Удалить')) + '">' + P0_ICON_TRASH + '</button></div>';
      }).join('') || '<p>Список пуст</p>';
      var players = (values[1].players || []).filter(function (player) { return /^[0-9]{5,20}$/.test(String(player.beammp || '')); });
      $('p0-game-admins-online').innerHTML = '<option value="">' + (players.length ? 'Выберите игрока' : 'Нет игроков с BeamMP ID') + '</option>' + players.map(function (player) {
        return '<option value="' + p0Esc(player.beammp) + '">' + p0Esc(player.name) + ' · ' + p0Esc(player.beammp) + '</option>';
      }).join('');
    }).catch(function (err) { p0SetNote('p0-game-admins-note', p0Error(err), 'error'); });
  }

  function p0ChangeGameAdmin(id, button, remove) {
    if (!id || !state.roleKnown || !p0Can('admin')) return;
    p0SetNote('p0-game-admins-note', '', '');
    return p0Busy(button, function () {
      return p0Api('/api/p0/game-admins' + (remove ? '/' + encodeURIComponent(id) : ''), remove ? { method: 'DELETE' } : p0JsonBody({ id: id }))
        .then(p0LoadGameAdmins)
        .catch(function (err) { p0SetNote('p0-game-admins-note', p0Error(err), 'error'); });
    });
  }

  function p0MutateUser(path, options, onSuccess) {
    p0SetNote('p0-users-note', '', '');
    return p0UsersRequest(path, options).then(function () {
      if (onSuccess) onSuccess();
      return p0LoadUsers();
    }).catch(function (err) { p0RenderUsers(); p0SetNote('p0-users-note', p0UsersError(err), 'error'); });
  }

  function p0LoadRbac() {
    return p0Guard('rbac', function () {
      return p0Api('/api/p0/rbac').then(function (data) {
        var role = p0UserRole(data);
        if (role && ACTIVE_ROLES.indexOf(role) >= 0) {
          state.role = role;
          state.roleKnown = true;
        } else {
          state.role = 'viewer';
          state.roleKnown = false;
        }
        p0ApplyRoleGating();
        p0RenderRbac(p0UserList(data));
        p0LoadUsers();
        p0LoadGameAdmins();
        if (!state.roleKnown) {
          p0SetNote('p0-rbac-note', 'Роль не определена — интерфейс работает в режиме чтения.', 'warn');
        } else if (!p0Can('admin')) {
          p0SetNote('p0-rbac-note', 'Изменение ролей доступно только роли admin. Текущая роль: ' + state.role + '.', 'warn');
        } else {
          p0SetNote('p0-rbac-note', '', '');
        }
        return data;
      }).catch(function (err) {
        state.role = 'viewer';
        state.roleKnown = false;
        p0ApplyRoleGating();
        state.users = [];
        p0RenderUsers();
        $('p0-game-admins').hidden = true;
        if (err && err.status === 403) {
          p0SetNote('p0-rbac-note', 'Роли скрыты: GET /api/p0/rbac отвечает только роли admin. Интерфейс в режиме чтения.', 'warn');
        } else {
          p0SetNote('p0-rbac-note', 'Не удалось получить роли: ' + p0Error(err) + '. Интерфейс в режиме чтения.', 'error');
        }
        throw err;
      });
    });
  }

  function p0LoadSeasons() {
    return p0Guard('seasons', function () {
      return p0Api('/api/p0/seasons').then(function (data) {
        state.seasons = p0Array(data, ['seasons', 'items', 'list']).map(p0NormSeason);
        var known = state.seasons.some(function (season) { return season.id === state.seasonId; });
        if (!known) {
          var active = null;
          state.seasons.forEach(function (season) { if (season.active && !active) active = season; });
          state.seasonId = active ? active.id : (state.seasons[0] ? state.seasons[0].id : '');
        }
        p0RenderSeasonSelect();
        if (!state.seasons.length) {
          p0SetNote('p0-season-note', 'Сезонов пока нет — создайте первый.', '');
        } else {
          p0SetNote('p0-season-note', '', '');
        }
        return p0LoadLeaderboard();
      }).catch(function (err) {
        p0Fail('p0-season-note', err, 'Сезоны');
      });
    });
  }

  function p0LoadLeaderboard() {
    var query = state.seasonId ? '?season_id=' + encodeURIComponent(state.seasonId) : '';
    return p0Guard('leaderboard', function () {
      return p0Api('/api/p0/leaderboard' + query).then(function (data) {
        p0RenderLeaderboard(data);
      }).catch(function (err) {
        var body = $('p0-season-body');
        if (body) body.innerHTML = p0EmptyRow(3, 'Не удалось загрузить таблицу очков.');
        p0Fail('p0-season-note', err, 'Таблица очков');
      });
    });
  }

  function p0LoadHistory() {
    return p0Guard('history', function () {
      var limit = p0Num(state.historyLimit, 50);
      return p0Api('/api/p0/history?limit=' + limit).then(function (data) {
        state.history = p0Array(data, ['history', 'races', 'items', 'rows']).map(p0NormRace);
        p0RenderHistory();
        p0FillRaceFilter();
        p0FillTimelineRaceFilter();
        p0SetNote('p0-history-note', '', '');
      }).catch(function (err) {
        var body = $('p0-history-body');
        if (body) body.innerHTML = p0EmptyRow(6, 'История недоступна.');
        p0Fail('p0-history-note', err, 'История');
      });
    });
  }

  function p0RenderMissionsModuleState() {
    var disabled = state.missionsModuleEnabled === false;
    var banner = $('p0-missions-module-off');
    if (banner) banner.hidden = !disabled;
    var text = $('p0-missions-module-off-text');
    if (text) text.textContent = p0T('Модуль «Соло-миссии» выключен. Включите его во вкладке «Модули», затем перезапустите сервер и переподключите клиентов.');
    var pending = $('p0-missions-module-off-pending');
    if (pending) {
      pending.hidden = !(disabled && state.missionsPendingRestart === true);
      pending.textContent = p0T('Изменения модуля вступят в силу после перезапуска сервера и переподключения клиентов.');
    }
    var saved = $('p0-missions-module-off-saved');
    var hasData = !!(state.missionsSummary && p0Num(state.missionsSummary.total, 0) > 0);
    if (saved) {
      saved.hidden = !(disabled && hasData);
      saved.textContent = p0T('Показана сохранённая статистика.');
    }
  }

  function p0SetMissionsKpisEmpty(empty) {
    var kpis = $('p0-missions-kpis');
    if (!kpis) return;
    if (kpis.classList && typeof kpis.classList.toggle === 'function') {
      kpis.classList.toggle('is-empty', !!empty);
    } else {
      kpis.className = 'hero-stats-grid' + (empty ? ' is-empty' : '');
    }
  }

  function p0RenderMissions() {
    var setText = function (id, value) {
      var el = $(id);
      if (el) el.textContent = String(value);
    };
    var body = $('p0-missions-body');
    var topBody = $('p0-missions-top-body');
    var retry = '<button type="button" class="btn btn-sm" data-p0-action="missions-retry">' + p0Esc(p0T('Повторить')) + '</button>';
    if (state.missionsError) {
      ['p0-missions-total', 'p0-missions-completed', 'p0-missions-failed', 'p0-missions-earned',
        'p0-missions-avg-stars', 'p0-missions-drivers', 'p0-missions-avg-distance'].forEach(function (id) {
        setText(id, '—');
      });
      p0SetMissionsKpisEmpty(false);
      if (body) body.innerHTML = '<tr class="p0-empty"><td colspan="10"><span>' + p0Esc(p0T('Не удалось загрузить миссии.')) + '</span> ' + retry + '</td></tr>';
      if (topBody) topBody.innerHTML = '<tr class="p0-empty"><td colspan="4"><span>' + p0Esc(p0T('Не удалось загрузить миссии.')) + '</span> ' + retry + '</td></tr>';
      p0RenderMissionsModuleState();
      return;
    }
    var summary = state.missionsSummary || {};
    var total = p0Num(summary.total, 0);
    var empty = total === 0;
    p0SetMissionsKpisEmpty(empty);
    setText('p0-missions-total', total);
    setText('p0-missions-completed', p0Num(summary.completed, 0));
    setText('p0-missions-failed', p0Num(summary.failed, 0));
    setText('p0-missions-earned', p0Num(summary.earned, 0));
    setText('p0-missions-avg-stars', empty ? '—' : p0Num(summary.avg_stars, 0).toFixed(1));
    setText('p0-missions-drivers', p0Num(summary.drivers, 0));
    setText('p0-missions-avg-distance', empty ? '—' : p0MissionDistance(summary.avg_distance));
    p0RenderMissionsModuleState();

    if (body) {
      var rows = Array.isArray(state.missions) ? state.missions : [];
      body.innerHTML = rows.length ? rows.map(function (mission) {
        var pid = p0Pick(mission, ['pid'], '');
        var uid = String(p0Pick(mission, ['uid', 'driver_uid'], ''));
        var name = mission.name || ('PID ' + (pid !== '' ? pid : '—'));
        var nameCell = uid !== ''
          ? p0PlayerLink(name, pid, '', uid)
          : (pid !== '' ? p0PlayerLink(name, pid) : p0Esc(name));
        var penalties = p0MissionPenaltiesText(mission.penalties);
        var penaltiesCell = '<td' +
          (penalties === '—' ? ' title="' + p0Esc(p0T('Нет штрафов')) + '"' : '') +
          '>' + p0Esc(penalties) + '</td>';
        return '<tr>' +
          '<td class="p0-mono p0-nowrap">' + p0Esc(p0Date(mission.ts)) + '</td>' +
          '<td><span class="p0-truncate" title="' + p0Esc(name) + '">' + nameCell + '</span></td>' +
          '<td>' + p0Esc(p0MissionFormatLabel(mission.format)) + '</td>' +
          '<td>' + p0Esc(p0MissionTariffLabel(mission.tariff)) + '</td>' +
          '<td class="p0-mono">' + p0Esc(p0Num(mission.stars, 0)) + '</td>' +
          '<td class="p0-mono">' + p0Esc(p0Num(mission.score, 0)) + '</td>' +
          '<td class="p0-mono">' + p0Esc(p0MissionDistance(mission.distance)) + '</td>' +
          '<td class="p0-mono p0-nowrap">' + p0Esc(p0MissionTime(mission.time)) + '</td>' +
          '<td>' + p0Esc(p0MissionReasonLabel(mission.reason)) + '</td>' +
          penaltiesCell +
          '</tr>';
      }).join('') : p0EmptyRow(10, p0T('Миссий пока нет'));
    }

    if (topBody) {
      var top = Array.isArray(state.missionsTop) ? state.missionsTop : [];
      topBody.innerHTML = top.length ? top.map(function (driver) {
        var pid = p0Pick(driver, ['pid'], '');
        var uid = String(p0Pick(driver, ['uid', 'driver_uid'], ''));
        var name = driver.name || ('PID ' + (pid !== '' ? pid : '—'));
        var nameCell = uid !== ''
          ? p0PlayerLink(name, pid, '', uid)
          : (pid !== '' ? p0PlayerLink(name, pid) : p0Esc(name));
        return '<tr>' +
          '<td><span class="p0-truncate" title="' + p0Esc(name) + '">' + nameCell + '</span></td>' +
          '<td class="p0-mono">' + p0Esc(p0Num(driver.missions, 0)) + '</td>' +
          '<td class="p0-mono">' + p0Esc(p0Num(driver.score, 0)) + '</td>' +
          '<td class="p0-mono">' + p0Esc(p0Num(driver.avg_stars, 0).toFixed(1)) + '</td>' +
          '</tr>';
      }).join('') : p0EmptyRow(4, p0T('Водителей пока нет'));
    }
  }

  var P0_MISSIONS_CONFIG_NOTE = 'p0-missions-config-note';
  var P0_MISSIONS_GEAR_ICON = '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>';
  var P0_MISSIONS_NUMBER_FIELDS = [
    ['p0-missions-tariff-scale', 'tariff_scale', 1],
    ['p0-missions-taxi-damage-limit', 'taxi_damage_limit', 50],
    ['p0-missions-harsh-cooldown', 'harsh_cooldown', 2],
    ['p0-missions-loading-timeout', 'loading_timeout', 45],
    ['p0-missions-trip-extra-time', 'trip_extra_time', 0],
    ['p0-missions-rating-window', 'rating_window', 100],
    ['p0-missions-pickup-grace', 'pickup_grace', 30],
    ['p0-missions-pickup-late-fee', 'pickup_late_fee', 15],
    ['p0-missions-waiting-free-seconds', 'waiting_free_seconds', 10],
    ['p0-missions-waiting-pay-per-sec', 'waiting_pay_per_sec', 2],
    ['p0-missions-rating-bonus-max', 'rating_bonus_max', 10],
    ['p0-missions-cargo-weight-bonus-max', 'cargo_weight_bonus_max', 10],
    ['p0-missions-no-show-chance', 'no_show_chance', 10],
    ['p0-missions-address-change-chance', 'address_change_chance', 15],
    ['p0-missions-multi-stop-chance', 'multi_stop_chance', 25]
  ];
  var P0_MISSIONS_FLAG_FIELDS = [
    ['p0-missions-events-enabled', 'events_enabled'],
    ['p0-missions-multi-stop-enabled', 'multi_stop_enabled'],
    ['p0-missions-chaining-enabled', 'chaining_enabled']
  ];

  function p0MissionsEditable() {
    return !!(state.roleKnown && p0Can('operator'));
  }

  function p0MissionsConfigNote(text, kind) {
    p0SetNote(P0_MISSIONS_CONFIG_NOTE, text, kind, true);
  }

  function p0MissionsClearFieldError(el) {
    if (!el) return;
    el.removeAttribute('aria-invalid');
    var ids = (el.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean)
      .filter(function (id) { return id !== P0_MISSIONS_CONFIG_NOTE; });
    if (ids.length) el.setAttribute('aria-describedby', ids.join(' '));
    else el.removeAttribute('aria-describedby');
  }

  function p0MissionsMarkFieldError(el) {
    if (!el) return;
    el.setAttribute('aria-invalid', 'true');
    var ids = (el.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean);
    if (ids.indexOf(P0_MISSIONS_CONFIG_NOTE) === -1) ids.push(P0_MISSIONS_CONFIG_NOTE);
    el.setAttribute('aria-describedby', ids.join(' '));
  }

  function p0MissionsChanceOff(field, flags) {
    if (field === 'no_show_chance' || field === 'address_change_chance') {
      return !(flags && flags.eventsOn);
    }
    if (field === 'multi_stop_chance') return !(flags && flags.multiOn);
    return false;
  }

  function p0MissionsChanceFlagsFromDom() {
    var events = $('p0-missions-events-enabled');
    var multi = $('p0-missions-multi-stop-enabled');
    return { eventsOn: !!(events && events.checked), multiOn: !!(multi && multi.checked) };
  }

  // Draft class overrides: null means "no local edits yet, use config".
  // Entries with an empty value mark a persisted override as removed so the
  // next save deletes it while untouched hidden overrides survive.
  function p0MissionsOverrideMap() {
    var source = (state.missionsModOverrides && typeof state.missionsModOverrides === 'object')
      ? state.missionsModOverrides
      : ((state.missionsConfig && state.missionsConfig.class_overrides) || {});
    var map = {};
    Object.keys(source).forEach(function (key) {
      var value = source[key];
      if (value) map[String(key).toLowerCase()] = String(value);
    });
    return map;
  }

  function p0MissionsOverrideFor(mv, map) {
    if (!mv) return '';
    var key = String(mv.model || '').toLowerCase();
    if (state.missionsModOverrides && typeof state.missionsModOverrides === 'object') {
      return map && map[key] ? String(map[key]) : '';
    }
    if (mv.override) return String(mv.override);
    return map && map[key] ? String(map[key]) : '';
  }

  function p0MissionsClassLabel(classes, key, fallback) {
    if (key) {
      for (var i = 0; i < classes.length; i++) {
        if (classes[i] && String(classes[i].id) === String(key)) {
          return p0T(classes[i].label || classes[i].id);
        }
      }
    }
    return fallback ? p0T(fallback) : p0T('Прочее');
  }

  function p0MissionsPowerText(mv) {
    if (!mv || typeof mv !== 'object') return '';
    var rawMax = (mv.power_max_hp !== undefined && mv.power_max_hp !== null) ? mv.power_max_hp : mv.power_hp;
    var max = Number(rawMax);
    if (!isFinite(max) || max <= 0) return '';
    var min = Number(mv.power_min_hp);
    if (isFinite(min) && min > 0 && Math.round(min) !== Math.round(max)) {
      return p0T('{value} л.с.').replace('{value}', Math.round(min) + '–' + Math.round(max));
    }
    return p0T('до {value} л.с.').replace('{value}', String(Math.round(max)));
  }

  function p0MissionsCardHtml(mv, classes, overrideMap, disabled) {
    if (!mv || typeof mv !== 'object') return '';
    var model = String(mv.model || '');
    var openKey = String(mv.id || mv.model || '');
    var name = String(mv.name || model);
    var zip = String(mv.zip || '');
    var override = p0MissionsOverrideFor(mv, overrideMap);
    var detectedLabel = p0MissionsClassLabel(classes, mv.detected_class, mv.detected_label || 'Прочее');
    var classLabel = override
      ? p0MissionsClassLabel(classes, override, mv.effective_label)
      : p0T(mv.class_label || mv.detected_label || 'Прочее');
    var count = p0Num(mv.config_count, Array.isArray(mv.configs) ? mv.configs.length : 0);
    var previewSrc = zip
      ? '/api/mods/preview?file=' + encodeURIComponent(zip) + '&variant=thumb'
      : '/static/img/placeholder-mod.svg';
    var power = p0MissionsPowerText(mv);
    var badge = override
      ? '<span class="p0-missions-mod-badge is-manual">' +
        p0Esc(p0T('Вручную: {value}').replace('{value}', classLabel)) + '</span>'
      : '<span class="p0-missions-mod-badge">' +
        p0Esc(p0T('Авто: {value}').replace('{value}', detectedLabel)) + '</span>';
    return '<div class="p0-missions-mod-card" role="listitem" data-p0-mission-mod-card="' + p0Esc(model) + '">' +
      '<img class="p0-missions-mod-thumb" src="' + p0Esc(previewSrc) + '" alt="" width="56" height="32" loading="lazy" decoding="async" onerror="this.onerror=null; this.src=\'/static/img/placeholder-mod.svg\';">' +
      '<div class="p0-missions-mod-body">' +
        '<div class="p0-missions-mod-head">' +
          '<span class="p0-missions-mod-name" title="' + p0Esc(name) + '">' + p0Esc(name) + '</span>' +
          '<button type="button" class="btn btn-sm p0-missions-mod-open" data-p0-mission-mod-open="' + p0Esc(openKey) +
          '" aria-label="' + p0Esc(p0T('Настроить класс для работы') + ': ' + name) +
          '" title="' + p0Esc(p0T('Настроить класс для работы')) + '"' + (disabled ? ' disabled' : '') + '>' +
          P0_MISSIONS_GEAR_ICON + '<span>' + p0Esc(p0T('Настройка')) + '</span></button>' +
        '</div>' +
        '<span class="p0-missions-mod-zip">' + p0Esc(zip || '—') + '</span>' +
        '<div class="p0-missions-mod-meta">' +
          '<span>' + p0Esc(p0T('{value} конф.').replace('{value}', String(count))) + '</span>' +
          '<span class="p0-missions-mod-badge">' + p0Esc(classLabel) + '</span>' +
          (power ? '<span class="p0-missions-mod-badge">' + p0Esc(power) + '</span>' : '') +
        '</div>' +
        '<div class="p0-missions-mod-meta">' + badge + '</div>' +
      '</div>' +
    '</div>';
  }

  function p0MissionsRenderModCards(modBox, mods, classes, disabled) {
    if (!modBox) return;
    if (!mods.length) {
      var emptyText = state.missionsModScanError
        ? p0T('Не удалось прочитать список модов — ручные классы сохранены.')
        : p0T('Отдельных модовых машин не найдено');
      modBox.innerHTML = '<p class="p0-hint">' + p0Esc(emptyText) + '</p>';
      return;
    }
    var map = p0MissionsOverrideMap();
    modBox.innerHTML = mods.map(function (mv) {
      return p0MissionsCardHtml(mv, classes, map, disabled);
    }).join('');
  }

  function p0RefreshMissionsModCards() {
    var modBox = $('p0-missions-mod-classes');
    if (!modBox || !state.missionsConfig) return;
    var configBusy = state.busy['missions-config'] === true;
    var disabled = !state.roleKnown || !p0MissionsEditable() || configBusy;
    var classes = Array.isArray(state.missionsClasses) ? state.missionsClasses : [];
    var mods = Array.isArray(state.missionsModVehicles) ? state.missionsModVehicles : [];
    var focusKind = '';
    var focusKey = '';
    var active = document.activeElement;
    if (active && typeof modBox.contains === 'function' && modBox.contains(active) &&
        active.closest) {
      var focusButton = active.closest('[data-p0-mission-mod-open]');
      if (focusButton) {
        focusKind = 'open';
        focusKey = focusButton.getAttribute('data-p0-mission-mod-open') || '';
      } else {
        var focusCard = active.closest('[data-p0-mission-mod-card]');
        if (focusCard) {
          focusKind = 'card';
          focusKey = focusCard.getAttribute('data-p0-mission-mod-card') || '';
        }
      }
    }
    p0MissionsRenderModCards(modBox, mods, classes, disabled);
    if (focusKey && typeof document.querySelectorAll === 'function') {
      var attr = focusKind === 'open' ? 'data-p0-mission-mod-open' : 'data-p0-mission-mod-card';
      var candidates = Array.prototype.slice.call(document.querySelectorAll('[' + attr + ']'));
      for (var i = 0; i < candidates.length; i++) {
        var node = candidates[i];
        if (node && typeof node.getAttribute === 'function' &&
            node.getAttribute(attr) === focusKey) {
          if (typeof node.focus === 'function') node.focus();
          break;
        }
      }
    }
  }

  function p0MissionsSetOverride(model, value) {
    var cleanModel = String(model || '').trim();
    if (!cleanModel || !state.missionsConfig) return;
    var key = String(cleanModel).toLowerCase();
    if (!state.missionsModOverrides || typeof state.missionsModOverrides !== 'object') {
      var existing = (state.missionsConfig && state.missionsConfig.class_overrides) || {};
      var copy = {};
      Object.keys(existing).forEach(function (name) {
        if (existing[name]) copy[String(name).toLowerCase()] = String(existing[name]);
      });
      state.missionsModOverrides = copy;
    }
    state.missionsModOverrides[key] = value ? String(value) : '';
    state.missionsConfigDirty = true;
    if (state.appliedMissionPresetId) {
      state.appliedMissionPresetId = '';
      p0RenderMissionPresets();
    }
  }

  function p0MissionsFindMod(key) {
    var wanted = String(key || '');
    var list = Array.isArray(state.missionsModVehicles) ? state.missionsModVehicles : [];
    var i;
    for (i = 0; i < list.length; i++) {
      if (list[i] && list[i].id !== undefined && list[i].id !== null &&
          String(list[i].id) === wanted) return list[i];
    }
    for (i = 0; i < list.length; i++) {
      if (list[i] && String(list[i].model || '') === wanted) return list[i];
    }
    var lower = wanted.toLowerCase();
    for (i = 0; i < list.length; i++) {
      if (list[i] && (String(list[i].model || '').toLowerCase() === lower ||
          (list[i].id !== undefined && list[i].id !== null &&
            String(list[i].id).toLowerCase() === lower))) return list[i];
    }
    return null;
  }

  function p0MissionsBuildModOptions(select, mv, classes, currentOverride) {
    if (!select) return;
    var detected = p0T((mv && (mv.detected_label || mv.class_label)) || 'Прочее');
    var options = '<option value="">' + p0Esc(p0T('Авто (определённый класс)') + ': ' + detected) + '</option>';
    (classes || []).forEach(function (item) {
      if (!item || item.id === undefined || item.id === null) return;
      var id = String(item.id);
      var label = p0T(item.label || id);
      options += '<option value="' + p0Esc(id) + '"' + (currentOverride === id ? ' selected' : '') + '>' +
        p0Esc(label) + '</option>';
    });
    select.innerHTML = options;
    select.value = currentOverride || '';
    if (select.value !== (currentOverride || '')) select.value = '';
  }

  function p0OpenMissionsModModal(key) {
    var mv = p0MissionsFindMod(key);
    var modal = $('p0MissionsModModal');
    if (!mv || !modal) return;
    if (!state.missionsConfig || !state.roleKnown || !p0MissionsEditable() ||
        state.busy['missions-config'] === true) return;
    var classes = Array.isArray(state.missionsClasses) ? state.missionsClasses : [];
    var map = p0MissionsOverrideMap();
    var current = p0MissionsOverrideFor(mv, map);
    var name = String(mv.name || mv.model || '');
    var zip = String(mv.zip || '');
    missionsModModal.model = String(mv.model || '');
    missionsModModal.key = String(mv.id || mv.model || '');
    missionsModModal.returnFocus = document.activeElement || null;
    var nameEl = $('p0-missions-mod-name');
    if (nameEl) nameEl.textContent = name;
    var zipEl = $('p0-missions-mod-zip');
    if (zipEl) zipEl.textContent = zip || '—';
    var detectedEl = $('p0-missions-mod-detected');
    if (detectedEl) detectedEl.textContent = p0T(mv.detected_label || mv.class_label || 'Прочее');
    var preview = $('p0-missions-mod-preview');
    if (preview) {
      preview.onerror = function () { this.onerror = null; this.src = '/static/img/placeholder-mod.svg'; };
      preview.src = zip
        ? '/api/mods/preview?file=' + encodeURIComponent(zip) + '&variant=thumb'
        : '/static/img/placeholder-mod.svg';
    }
    var select = $('p0-missions-mod-select');
    if (select) {
      p0MissionsBuildModOptions(select, mv, classes, current);
      select.disabled = false;
    }
    var applyBtn = $('p0-missions-mod-apply');
    if (applyBtn) applyBtn.disabled = false;
    var resetBtn = $('p0-missions-mod-reset');
    if (resetBtn) resetBtn.disabled = false;
    if (typeof p0SetModalOpen === 'function') p0SetModalOpen(modal, true);
    p0InertBackground(modal);
    if (select && typeof select.focus === 'function') select.focus();
    else {
      var closeBtn = $('p0-missions-mod-close');
      if (closeBtn && typeof closeBtn.focus === 'function') closeBtn.focus();
    }
  }

  function p0CloseMissionsModModal() {
    var modal = $('p0MissionsModModal');
    var wasOpen = !!(modal && typeof p0ModalIsOpen === 'function' && p0ModalIsOpen(modal));
    var model = missionsModModal.model;
    var key = missionsModModal.key;
    var returnTo = missionsModModal.returnFocus;
    missionsModModal.model = '';
    missionsModModal.key = '';
    missionsModModal.returnFocus = null;
    if (!wasOpen) return;
    if (typeof p0SetModalOpen === 'function') p0SetModalOpen(modal, false);
    p0RestoreBackground();
    if (returnTo && document.contains && document.contains(returnTo) &&
        typeof returnTo.focus === 'function') {
      returnTo.focus();
      return;
    }
    if ((key || model) && typeof document.querySelectorAll === 'function') {
      var buttons = Array.prototype.slice.call(document.querySelectorAll('[data-p0-mission-mod-open]'));
      for (var i = 0; i < buttons.length; i++) {
        var buttonKey = buttons[i].getAttribute &&
          buttons[i].getAttribute('data-p0-mission-mod-open');
        if ((key && buttonKey === key) || (model && buttonKey === model)) {
          if (typeof buttons[i].focus === 'function') buttons[i].focus();
          break;
        }
      }
    }
  }

  function p0RefreshMissionsModModalLocale() {
    var modal = $('p0MissionsModModal');
    if (!modal || typeof p0ModalIsOpen !== 'function' || !p0ModalIsOpen(modal)) return;
    var key = missionsModModal.key || missionsModModal.model;
    var mv = p0MissionsFindMod(key);
    if (!mv) return;
    var detectedEl = $('p0-missions-mod-detected');
    if (detectedEl) {
      detectedEl.textContent = p0T(mv.detected_label || mv.class_label || 'Прочее');
    }
    var select = $('p0-missions-mod-select');
    if (select) {
      var selected = select.value || '';
      var classes = Array.isArray(state.missionsClasses) ? state.missionsClasses : [];
      p0MissionsBuildModOptions(select, mv, classes, selected);
    }
  }

  function p0RefreshMissionsForLanguage() {
    p0RefreshMissionsModCards();
    p0RefreshMissionsModModalLocale();
    p0SyncPresetRegionLabels();
  }

  function p0ApplyMissionsModModal(reset) {
    var model = missionsModModal.model;
    if (!model) return;
    if (!state.missionsConfig || !state.roleKnown || !p0MissionsEditable() ||
        state.busy['missions-config'] === true) return;
    var select = $('p0-missions-mod-select');
    var value = reset ? '' : (select && select.value ? String(select.value) : '');
    p0MissionsSetOverride(model, value);
    p0RefreshMissionsModCards();
    p0CloseMissionsModModal();
    p0SyncMissionsConfigDisabled();
  }

  // Update disabled/readonly state without touching field values or checks.
  // Used while the save POST is in flight, after a failed save, and while a
  // dirty draft is preserved on a role/refresh change.
  function p0SyncMissionsConfigDisabled(extraBlocked) {
    var cfg = state.missionsConfig;
    var busy = extraBlocked === true || state.busy['missions-config'] === true;
    var editable = p0MissionsEditable();
    var roleKnown = state.roleKnown === true;
    var flags = p0MissionsChanceFlagsFromDom();
    var saveBtn = $('p0-missions-config-save');
    if (saveBtn) {
      saveBtn.disabled = !cfg || !editable || busy;
      if (busy) saveBtn.setAttribute('aria-busy', 'true');
      else saveBtn.removeAttribute('aria-busy');
    }
    var retryBtn = $('p0-missions-config-retry');
    if (retryBtn) retryBtn.hidden = !!cfg || busy;
    var readonly = $('p0-missions-config-readonly');
    if (readonly) readonly.hidden = editable;
    var settingsCard = $('p0-missions-settings');
    if (settingsCard) {
      if (busy) settingsCard.setAttribute('aria-busy', 'true');
      else settingsCard.removeAttribute('aria-busy');
    }
    P0_MISSIONS_NUMBER_FIELDS.forEach(function (spec) {
      var input = $(spec[0]);
      if (!input) return;
      input.readOnly = !editable;
      input.disabled = !cfg || busy || !roleKnown || p0MissionsChanceOff(spec[1], flags);
    });
    P0_MISSIONS_FLAG_FIELDS.forEach(function (spec) {
      var input = $(spec[0]);
      if (input) input.disabled = !cfg || busy || !editable;
    });
    var offer = $('p0-missions-offer-timeout');
    if (offer) offer.disabled = !cfg || !editable || busy;
    var active = $('p0-missions-active-timeout');
    if (active) active.disabled = !cfg || !editable || busy;
    if (typeof document.querySelectorAll === 'function') {
      Array.prototype.slice.call(document.querySelectorAll('.p0-missions-class-chk')).forEach(function (chk) {
        chk.disabled = !cfg || busy || !editable;
        var chip = chk.parentElement;
        if (chip && chip.classList) chip.classList.toggle('is-on', !!chk.checked);
      });
      Array.prototype.slice.call(document.querySelectorAll('.p0-missions-mod-open')).forEach(function (btn) {
        btn.disabled = !cfg || busy || !roleKnown || !editable;
      });
    }
    var modSelect = $('p0-missions-mod-select');
    if (modSelect) modSelect.disabled = !cfg || busy || !roleKnown || !editable;
    var modApply = $('p0-missions-mod-apply');
    if (modApply) modApply.disabled = !cfg || busy || !roleKnown || !editable;
    var modReset = $('p0-missions-mod-reset');
    if (modReset) modReset.disabled = !cfg || busy || !roleKnown || !editable;
    var modClose = $('p0-missions-mod-close');
    if (modClose) modClose.disabled = busy;
    var modCancel = $('p0-missions-mod-cancel');
    if (modCancel) modCancel.disabled = busy;
    p0SyncMissionPresetControls();
  }

  // One shared UI sync for every operation that holds the missions-config
  // lock: fields, class chips, mod cards, modal buttons and preset actions.
  function p0SyncMissionsControls() {
    p0SyncMissionsConfigDisabled();
    p0RefreshMissionsModCards();
    p0RenderMissionPresets();
  }

  // Input/change handler for the Work settings form. Marks a dirty draft,
  // clears stale field-error links and keeps chance inputs locked to their
  // toggle switches without overwriting typed values.
  function p0OnMissionsConfigInput(ev) {
    var target = ev && ev.target;
    if (!target) return;
    if (target.closest && !target.closest('.p0-missions-config')) return;
    if (String(target.tagName || '').toUpperCase() === 'BUTTON') return;
    if (state.missionsConfig) {
      state.missionsConfigDirty = true;
      if (state.appliedMissionPresetId) {
        state.appliedMissionPresetId = '';
        p0RenderMissionPresets();
      }
    }
    p0MissionsClearFieldError(target);
    var chip = target.closest ? target.closest('.p0-missions-chip') : null;
    if (chip && chip.classList && ev && ev.type === 'change') {
      chip.classList.toggle('is-on', !!target.checked);
    }
    if (target.classList && typeof target.classList.contains === 'function' &&
        target.classList.contains('p0-missions-class-chk')) {
      var group = target.closest ? target.closest('.p0-missions-chips') : null;
      if (group) {
        p0MissionsClearFieldError(group);
        if (typeof group.querySelectorAll === 'function') {
          Array.prototype.slice.call(group.querySelectorAll('input')).forEach(p0MissionsClearFieldError);
        }
      }
    }
    if (ev && ev.type === 'change' && (target.id === 'p0-missions-events-enabled' ||
        target.id === 'p0-missions-multi-stop-enabled')) {
      p0SyncMissionsConfigDisabled();
    }
  }

  function p0RenderMissionsConfig() {
    var cfg = state.missionsConfig;
    var editable = p0MissionsEditable();
    if (state.missionsConfigDirty && cfg) {
      p0SyncMissionsConfigDisabled();
      return;
    }
    var configBusy = state.busy['missions-config'] === true;
    var flags = {
      eventsOn: !!cfg && p0Num(cfg.events_enabled, 0) === 1,
      multiOn: !!cfg && p0Num(cfg.multi_stop_enabled, 0) === 1
    };
    var saveBtn = $('p0-missions-config-save');
    if (saveBtn) {
      saveBtn.disabled = !cfg || !editable || configBusy;
      if (configBusy) saveBtn.setAttribute('aria-busy', 'true');
      else saveBtn.removeAttribute('aria-busy');
    }
    var retryBtn = $('p0-missions-config-retry');
    if (retryBtn) retryBtn.hidden = !!cfg || configBusy;
    var readonly = $('p0-missions-config-readonly');
    if (readonly) readonly.hidden = editable;
    var settingsCard = $('p0-missions-settings');
    if (settingsCard) {
      if (configBusy) settingsCard.setAttribute('aria-busy', 'true');
      else settingsCard.removeAttribute('aria-busy');
    }
    var taxi = $('p0-missions-taxi-classes');
    var delivery = $('p0-missions-delivery-classes');
    var modBox = $('p0-missions-mod-classes');
    var offer = $('p0-missions-offer-timeout');
    var active = $('p0-missions-active-timeout');
    P0_MISSIONS_NUMBER_FIELDS.forEach(function (spec) {
      var input = $(spec[0]);
      if (!input) return;
      var limits = (state.missionsConfigLimits && state.missionsConfigLimits[spec[1]]) || {};
      if (limits.min !== undefined && limits.min !== null) input.min = String(limits.min);
      if (limits.max !== undefined && limits.max !== null) input.max = String(limits.max);
      if (limits.step !== undefined && limits.step !== null) input.step = String(limits.step);
      input.readOnly = !editable;
      input.disabled = !cfg || configBusy || !state.roleKnown ||
        p0MissionsChanceOff(spec[1], flags);
      p0MissionsClearFieldError(input);
      if (!cfg) return;
      var raw = cfg[spec[1]];
      input.value = String(raw === undefined || raw === null || raw === '' ? spec[2] : p0Num(raw, spec[2]));
    });
    P0_MISSIONS_FLAG_FIELDS.forEach(function (spec) {
      var input = $(spec[0]);
      if (!input) return;
      input.disabled = !cfg || configBusy || !editable;
      p0MissionsClearFieldError(input);
      var chip = input.parentElement;
      if (!cfg) {
        input.checked = false;
        if (chip && chip.classList) chip.classList.remove('is-on');
        return;
      }
      var on = p0Num(cfg[spec[1]], 0) === 1;
      input.checked = on;
      if (chip && chip.classList) chip.classList.toggle('is-on', on);
    });
    if (!cfg) {
      if (taxi) { taxi.innerHTML = ''; p0MissionsClearFieldError(taxi); }
      if (delivery) { delivery.innerHTML = ''; p0MissionsClearFieldError(delivery); }
      if (modBox) modBox.innerHTML = '';
      if (offer) { offer.disabled = true; p0MissionsClearFieldError(offer); }
      if (active) { active.disabled = true; p0MissionsClearFieldError(active); }
      p0SyncMissionsConfigDisabled();
      return;
    }
    if (taxi) p0MissionsClearFieldError(taxi);
    if (delivery) p0MissionsClearFieldError(delivery);
    var classes = Array.isArray(state.missionsClasses) ? state.missionsClasses : [];
    var taxiSet = {};
    (cfg.taxi_classes || []).forEach(function (key) { taxiSet[key] = true; });
    var deliverySet = {};
    (cfg.delivery_classes || []).forEach(function (key) { deliverySet[key] = true; });
    var chipHtml = function (item, group, checked) {
      return '<label class="p0-missions-chip' + (checked ? ' is-on' : '') + '">' +
        '<input type="checkbox" class="p0-missions-class-chk" data-group="' + p0Esc(group) +
        '" data-class="' + p0Esc(item.id) + '"' + (checked ? ' checked' : '') +
        (editable && !configBusy ? '' : ' disabled') + '>' +
        '<span>' + p0Esc(p0T(item.label)) + '</span></label>';
    };
    if (taxi) taxi.innerHTML = classes.map(function (item) { return chipHtml(item, 'taxi', !!taxiSet[item.id]); }).join('');
    if (delivery) delivery.innerHTML = classes.map(function (item) { return chipHtml(item, 'delivery', !!deliverySet[item.id]); }).join('');
    if (offer) {
      offer.value = String(p0Num(cfg.offer_timeout, 90));
      offer.disabled = !editable || configBusy;
      p0MissionsClearFieldError(offer);
    }
    if (active) {
      active.value = String(p0Num(cfg.active_timeout, 1200));
      active.disabled = !editable || configBusy;
      p0MissionsClearFieldError(active);
    }
    var mods = Array.isArray(state.missionsModVehicles) ? state.missionsModVehicles : [];
    if (modBox) {
      p0MissionsRenderModCards(modBox, mods, classes, !editable || !state.roleKnown || configBusy);
    }
    p0SyncMissionsConfigDisabled();
  }

  function p0LoadMissionsConfig() {
    if (state.missionsConfigDirty) {
      p0MissionsConfigNote(
        p0T('Есть несохранённые изменения — сначала сохраните настройки.'), 'warn');
      return Promise.resolve(null);
    }
    if (state.busy['missions-config'] === true) return Promise.resolve(null);
    var pending = p0Guard('missions-config', function () {
      p0RenderMissionsConfig();
      return p0Api('/api/p0/missions/config').then(function (data) {
        state.missionsConfig = (data && data.config) || null;
        state.missionsClasses = p0Array(data, ['classes']);
        state.missionsModVehicles = p0Array(data, ['mod_vehicles']);
        state.missionsConfigLimits = (data && data.limits) || null;
        state.missionsModScanError = !!(data && data.mod_scan_error);
        state.missionsConfigDirty = false;
        state.missionsModOverrides = null;
        state.appliedMissionPresetId = '';
        p0MissionsConfigNote('', '');
      }).catch(function (err) {
        state.missionsConfig = null;
        state.missionsConfigDirty = false;
        state.missionsModOverrides = null;
        state.missionsModScanError = false;
        state.appliedMissionPresetId = '';
        p0MissionsConfigNote(
          p0T('Не удалось загрузить настройки работы.') + ' ' + p0Error(err), 'error');
      });
    });
    p0SyncMissionsControls();
    return pending.then(function (result) {
      // Render after the guard clears state.busy['missions-config'] so the
      // Save / Retry buttons reflect the settled loading state.
      p0RenderMissionsConfig();
      p0RefreshMissionsModCards();
      p0RenderMissionPresets();
      return result;
    });
  }

  function p0SaveMissionsConfig(btn) {
    if (!state.missionsConfig) return Promise.resolve(null);
    if (state.busy['missions-config'] === true) return Promise.resolve(null);
    if (!p0MissionsEditable()) {
      p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error');
      return Promise.resolve(null);
    }
    var payload = p0MissionsCollectPayload();
    if (!payload) return Promise.resolve(null);
    var saved = false;
    var pending = p0Guard('missions-config', function () {
      return p0Api('/api/p0/missions/config', p0JsonBody(payload)).then(function (data) {
        state.missionsConfig = (data && data.config) || state.missionsConfig;
        state.missionsClasses = p0Array(data, ['classes']);
        state.missionsModVehicles = p0Array(data, ['mod_vehicles']);
        state.missionsConfigLimits = (data && data.limits) || state.missionsConfigLimits;
        state.missionsModScanError = !!(data && data.mod_scan_error);
        state.missionsConfigDirty = false;
        state.missionsModOverrides = null;
        state.appliedMissionPresetId = '';
        saved = true;
        p0MissionsConfigNote(p0T('Настройки сохранены.'), 'ok');
      }).catch(function (err) {
        state.missionsConfigDirty = true;
        p0MissionsConfigNote(
          p0T('Не удалось сохранить настройки работы.') + ' ' + p0Error(err), 'error');
      });
    });
    // Block controls during the POST without touching the current values.
    p0SyncMissionsConfigDisabled(true);
    p0RefreshMissionsModCards();
    p0RenderMissionPresets();
    return pending.then(function (result) {
      if (saved) p0RenderMissionsConfig();
      else p0SyncMissionsConfigDisabled(false);
      p0RefreshMissionsModCards();
      p0RenderMissionPresets();
      return result;
    });
  }

  // Shared by Work settings save and work-config preset save: validates the
  // form and returns the mission config payload without sending it.
  function p0MissionsCollectPayload() {
    var selected = function (group) {
      return Array.prototype.slice.call(document.querySelectorAll(
        '.p0-missions-class-chk[data-group="' + group + '"]:checked')).map(function (el) {
        return el.getAttribute('data-class');
      });
    };
    var taxiClasses = selected('taxi');
    var deliveryClasses = selected('delivery');
    var taxiBoxEl = $('p0-missions-taxi-classes');
    var deliveryBoxEl = $('p0-missions-delivery-classes');
    p0MissionsClearFieldError(taxiBoxEl);
    p0MissionsClearFieldError(deliveryBoxEl);
    if (!taxiClasses.length) {
      var taxiMsg = p0T('Выберите хотя бы один класс для такси.');
      p0MissionsConfigNote(taxiMsg, 'error');
      p0Toast(taxiMsg, 'error');
      if (taxiBoxEl) {
        p0MissionsMarkFieldError(taxiBoxEl);
        var firstChip = taxiBoxEl.querySelector('input');
        if (firstChip) {
          p0MissionsMarkFieldError(firstChip);
          if (firstChip.focus) firstChip.focus();
        }
      }
      return null;
    }
    if (!deliveryClasses.length) {
      var deliveryMsg = p0T('Выберите хотя бы один класс для доставки.');
      p0MissionsConfigNote(deliveryMsg, 'error');
      p0Toast(deliveryMsg, 'error');
      if (deliveryBoxEl) {
        p0MissionsMarkFieldError(deliveryBoxEl);
        var firstDeliveryChip = deliveryBoxEl.querySelector('input');
        if (firstDeliveryChip) {
          p0MissionsMarkFieldError(firstDeliveryChip);
          if (firstDeliveryChip.focus) firstDeliveryChip.focus();
        }
      }
      return null;
    }
    var offerEl = $('p0-missions-offer-timeout');
    var activeEl = $('p0-missions-active-timeout');
    if (!offerEl || !activeEl) return null;
    var numericSpecs = [
      [$('p0-missions-tariff-scale'), 'tariff_scale', false],
      [$('p0-missions-taxi-damage-limit'), 'taxi_damage_limit', true],
      [$('p0-missions-harsh-cooldown'), 'harsh_cooldown', true],
      [$('p0-missions-loading-timeout'), 'loading_timeout', true],
      [$('p0-missions-trip-extra-time'), 'trip_extra_time', true],
      [$('p0-missions-rating-window'), 'rating_window', true],
      [$('p0-missions-pickup-grace'), 'pickup_grace', true],
      [$('p0-missions-pickup-late-fee'), 'pickup_late_fee', true],
      [$('p0-missions-waiting-free-seconds'), 'waiting_free_seconds', true],
      [$('p0-missions-waiting-pay-per-sec'), 'waiting_pay_per_sec', true],
      [$('p0-missions-rating-bonus-max'), 'rating_bonus_max', true],
      [$('p0-missions-cargo-weight-bonus-max'), 'cargo_weight_bonus_max', true],
      [$('p0-missions-no-show-chance'), 'no_show_chance', true],
      [$('p0-missions-address-change-chance'), 'address_change_chance', true],
      [$('p0-missions-multi-stop-chance'), 'multi_stop_chance', true]
    ];
    p0MissionsClearFieldError(offerEl);
    p0MissionsClearFieldError(activeEl);
    numericSpecs.forEach(function (spec) {
      p0MissionsClearFieldError(spec[0]);
    });
    P0_MISSIONS_FLAG_FIELDS.forEach(function (spec) {
      p0MissionsClearFieldError($(spec[0]));
    });
    var timeoutError = function (field) {
      var message = p0T('Проверьте таймауты: целое число в допустимых пределах.');
      p0MissionsConfigNote(message, 'error');
      p0Toast(message, 'error');
      if (field) {
        p0MissionsMarkFieldError(field);
        if (field.focus) field.focus();
      }
    };
    var numericError = function (field) {
      var message = p0T('Проверьте числовые настройки: значения в допустимых пределах.');
      p0MissionsConfigNote(message, 'error');
      p0Toast(message, 'error');
      if (field) {
        p0MissionsMarkFieldError(field);
        if (field.focus) field.focus();
      }
    };
    var isWhole = function (el) {
      if (!String(el.value).trim() || !el.checkValidity()) return false;
      var value = Number(el.value);
      return Number.isFinite(value) && Math.floor(value) === value;
    };
    var isFiniteNumber = function (el) {
      if (!String(el.value).trim() || !el.checkValidity()) return false;
      var value = Number(el.value);
      return Number.isFinite(value);
    };
    if (!isWhole(offerEl)) { timeoutError(offerEl); return null; }
    if (!isWhole(activeEl)) { timeoutError(activeEl); return null; }
    var numericValues = {};
    for (var i = 0; i < numericSpecs.length; i++) {
      var spec = numericSpecs[i];
      var field = spec[0];
      if (!field) return null;
      var valid = spec[2] ? isWhole(field) : isFiniteNumber(field);
      if (!valid) { numericError(field); return null; }
      numericValues[spec[1]] = Number(field.value);
    }
    var flagSpecs = [
      [$('p0-missions-events-enabled'), 'events_enabled'],
      [$('p0-missions-multi-stop-enabled'), 'multi_stop_enabled'],
      [$('p0-missions-chaining-enabled'), 'chaining_enabled']
    ];
    var flagValues = {};
    for (var j = 0; j < flagSpecs.length; j++) {
      var flagField = flagSpecs[j][0];
      if (!flagField) return null;
      flagValues[flagSpecs[j][1]] = flagField.checked ? 1 : 0;
    }
    var offer = Number(offerEl.value);
    var active = Number(activeEl.value);
    // Preserve overrides for models that are not currently listed (mod removed
    // or scan failed); draft edits in state.missionsModOverrides are merged on
    // top. The server stores keys in lower case, so normalise existing keys.
    var existing = (state.missionsConfig && state.missionsConfig.class_overrides) || {};
    var overrides = {};
    Object.keys(existing).forEach(function (key) {
      if (existing[key]) overrides[String(key).toLowerCase()] = existing[key];
    });
    if (state.missionsModOverrides && typeof state.missionsModOverrides === 'object') {
      Object.keys(state.missionsModOverrides).forEach(function (model) {
        var key = String(model).toLowerCase();
        var value = state.missionsModOverrides[model];
        if (value) overrides[key] = String(value);
        else delete overrides[key];
      });
    }
    return {
      taxi_classes: taxiClasses,
      delivery_classes: deliveryClasses,
      offer_timeout: offer,
      active_timeout: active,
      tariff_scale: numericValues.tariff_scale,
      taxi_damage_limit: numericValues.taxi_damage_limit,
      harsh_cooldown: numericValues.harsh_cooldown,
      loading_timeout: numericValues.loading_timeout,
      trip_extra_time: numericValues.trip_extra_time,
      rating_window: numericValues.rating_window,
      pickup_grace: numericValues.pickup_grace,
      pickup_late_fee: numericValues.pickup_late_fee,
      waiting_free_seconds: numericValues.waiting_free_seconds,
      waiting_pay_per_sec: numericValues.waiting_pay_per_sec,
      rating_bonus_max: numericValues.rating_bonus_max,
      cargo_weight_bonus_max: numericValues.cargo_weight_bonus_max,
      events_enabled: flagValues.events_enabled,
      no_show_chance: numericValues.no_show_chance,
      address_change_chance: numericValues.address_change_chance,
      multi_stop_enabled: flagValues.multi_stop_enabled,
      multi_stop_chance: numericValues.multi_stop_chance,
      chaining_enabled: flagValues.chaining_enabled,
      class_overrides: overrides
    };
  }

  function p0LoadMissions() {
    var missionsPending = p0Guard('missions', function () {
      var pane = $('pane-missions');
      var refresh = $('p0-missions-refresh');
      if (pane) pane.setAttribute('aria-busy', 'true');
      if (refresh) {
        refresh.setAttribute('aria-busy', 'true');
        refresh.disabled = true;
      }
      var finish = function () {
        if (pane) pane.removeAttribute('aria-busy');
        if (refresh) {
          refresh.removeAttribute('aria-busy');
          refresh.disabled = false;
        }
      };
      return Promise.resolve().then(function () {
        return p0Api('/api/p0/missions?limit=50');
      }).then(function (data) {
        state.missionsSummary = (data && data.summary) || {};
        state.missionsTop = p0Array(data, ['top_drivers']);
        state.missions = p0Array(data, ['missions']);
        state.missionsModuleEnabled = !(data && data.module_enabled === false);
        state.missionsPendingRestart = !!(data && data.pending_restart);
        state.missionsError = null;
        state.missionsLoaded = true;
        p0RenderMissions();
        p0SetNote('p0-missions-note', '', '');
      }).catch(function (err) {
        state.missionsSummary = null;
        state.missionsTop = [];
        state.missions = [];
        state.missionsError = err;
        state.missionsLoaded = false;
        p0RenderMissions();
        p0Fail('p0-missions-note', err, p0T('Работа'));
      }).then(finish, finish);
    });
    var routesPending = p0LoadBusRoutes();
    return Promise.all([missionsPending, routesPending]).then(function (results) {
      return results[0];
    });
  }

  function p0InitMissionsTab() {
    var pane = $('pane-missions');
    if (pane && pane.classList.contains('active')) {
      p0LoadMissions();
      p0LoadBusRoutes();
    }
    var settingsPane = $('pane-mission-settings');
    if (settingsPane && settingsPane.classList.contains('active')) {
      p0LoadMissionsConfig();
      p0LoadMissionPresets();
    }
  }

  /* ----------------------------------------------------------- bus routes */

  var busRoutesRequestSeq = 0;
  var busRoutesCollapsed = {};

  function p0BusStopLabels(route, side) {
    var list = side === 'b' ? route.stops_b : route.stops_a;
    var labels = [];
    if (Array.isArray(list)) {
      labels = list.map(function (stop) {
        if (typeof stop === 'string') return stop;
        return stop && stop.label !== undefined && stop.label !== null ? String(stop.label) : '';
      });
    } else {
      var fallback = side === 'b' ? route.labels_b : route.labels_a;
      if (Array.isArray(fallback)) labels = fallback.map(String);
    }
    return labels.map(function (label) { return String(label || '').trim(); })
      .filter(function (label) { return !!label; });
  }

  function p0BusStopsText(route, side) {
    var labels = p0BusStopLabels(route, side);
    return labels.length ? labels.join(' → ') : '—';
  }

  function p0BusRouteBusy() {
    return state.busy['bus-routes'] === true ||
      state.busy['bus-route-delete'] === true ||
      state.busy['bus-routes-clear'] === true;
  }

  function p0BusRoutesErrorMessage(err) {
    var status = err && err.status;
    var code = err && err.data && err.data.code;
    if (code === 'bus_routes_cmd_failed') return p0T('Не удалось отправить команду серверу');
    if (code === 'bus_routes_sync_timeout') return p0T('Сервер не подтвердил изменение маршрутов');
    if (code === 'bus_routes_read_failed') return p0T('Не удалось прочитать маршруты автобуса');
    if (code === 'bus_routes_apply_failed') return p0T('Сервер не смог выполнить изменение маршрутов');
    if (status === 404) return p0T('Маршрут не найден');
    if (status === 403) return p0T('Недостаточно прав');
    if (status === 503) return p0T('Сервер временно недоступен');
    return p0T('Не удалось выполнить действие с маршрутами');
  }

  function p0BusRoutesFail(err, toastIt) {
    var msg = p0BusRoutesErrorMessage(err);
    p0BusRoutesNote(msg, 'error');
    if (toastIt) p0Toast(msg, 'error');
    return err;
  }

  function p0ToggleBusRouteGroup(key) {
    if (!key) return;
    var collapsed = !busRoutesCollapsed[key];
    if (collapsed) busRoutesCollapsed[key] = true;
    else delete busRoutesCollapsed[key];
    if (typeof document.querySelectorAll === 'function') {
      Array.prototype.slice.call(document.querySelectorAll(
        '#p0-bus-routes-body section.ev-track-group[data-group-key]')).forEach(function (group) {
        if (!group || group.getAttribute('data-group-key') !== key) return;
        if (group.classList && typeof group.classList.toggle === 'function') {
          group.classList.toggle('is-collapsed', collapsed);
        }
        var btn = typeof group.querySelector === 'function'
          ? group.querySelector('.ev-track-group-head') : null;
        var arrow = typeof group.querySelector === 'function'
          ? group.querySelector('.ev-track-group-arrow') : null;
        if (btn) {
          btn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
          btn.title = p0T(collapsed ? 'Развернуть группу' : 'Свернуть группу');
        }
        if (arrow) arrow.textContent = collapsed ? '▸' : '▾';
      });
    }
  }

  function p0BusRouteRowHtml(route, canOperate, busy) {
    var id = route.id !== undefined && route.id !== null ? route.id : '';
    var kind = route.kind === 'ring' ? p0T('Кольцевой') : p0T('Линейный');
    var routeNo = route.route_no !== undefined && route.route_no !== null && route.route_no !== ''
      ? String(route.route_no)
      : String(route.line_no !== undefined && route.line_no !== null ? route.line_no : id);
    if (route.kind === 'ring' && routeNo && routeNo.slice(-1) !== 'К') routeNo += 'К';
    var approx = route.approx === true || route.approx === 1 || route.approx === '1';
    var mapKey = route.map_key ? String(route.map_key) : '—';
    var distance = route.distance_a !== undefined ? route.distance_a : route.distance;
    var created = route.created_at ? p0Date(route.created_at) : '—';
    var stopsA = p0BusStopsText(route, 'a');
    var stopsB = p0BusStopsText(route, 'b');
    var countA = route.stops_a_count !== undefined
      ? p0Num(route.stops_a_count, 0) : p0BusStopLabels(route, 'a').length;
    var countB = route.stops_b_count !== undefined
      ? p0Num(route.stops_b_count, 0) : p0BusStopLabels(route, 'b').length;
    var deleteAction = p0T('Удалить маршрут {name}').replace('{name}', routeNo + ' · ' + mapKey);
    var badges = '<span class="ev-track-badge">' + p0Esc(kind) + '</span>' +
      (approx ? '<span class="ev-track-badge">' + p0Esc(p0T('≈ оценка')) + '</span>' : '');
    var stopsHtml = '';
    if (stopsA !== '—' || stopsB !== '—') {
      stopsHtml = '<div class="p0-bus-route-stops">' +
        '<div class="p0-bus-route-stop-line" title="' + p0Esc(stopsA) + '">' +
        '<span class="p0-bus-route-dir">A</span> ' +
        '<span class="p0-bus-route-stop-text">' + p0Esc(stopsA) + '</span></div>' +
        '<div class="p0-bus-route-stop-line" title="' + p0Esc(stopsB) + '">' +
        '<span class="p0-bus-route-dir">B</span> ' +
        '<span class="p0-bus-route-stop-text">' + p0Esc(stopsB) + '</span></div>' +
        '</div>';
    }
    var metaHtml = '<div class="ev-track-meta">' +
      '<span>' + p0Esc(p0T('Дистанция:')) + ' ' + p0Esc(p0MissionDistance(distance)) + '</span>' +
      '<span>' + p0Esc(p0T('Использований:')) + ' ' + p0Esc(p0Num(route.uses, 0)) + '</span>' +
      '<span>' + p0Esc(p0T('Создан:')) + ' ' + p0Esc(created) + '</span>' +
      '<span>' + p0Esc(p0T('Остановок:')) + ' ' + p0Esc(String(countA)) + ' / ' +
      p0Esc(String(countB)) + '</span>' +
      '</div>';
    var deleteBtn = '<button type="button" class="ev-track-icon-btn ev-track-delete" ' +
      'data-p0-action="bus-route-delete" data-id="' + p0Esc(id) + '" ' +
      'aria-label="' + p0Esc(deleteAction) + '" title="' + p0Esc(deleteAction) + '"' +
      (canOperate && !busy ? '' : ' disabled') + '>' + P0_ICON_TRASH + '</button>';
    return '<div class="ev-track-row p0-bus-route-row" data-bus-route-id="' + p0Esc(id) + '">' +
      '<div class="ev-track-main">' +
      '<div class="ev-track-title"><strong>' + p0Esc('№ ' + routeNo) + '</strong>' + badges + '</div>' +
      stopsHtml + metaHtml +
      '</div>' +
      '<div class="ev-track-actions">' + deleteBtn + '</div>' +
      '</div>';
  }

  function p0SyncBusRoutesControls() {
    var canOperate = state.roleKnown && p0Can('operator');
    var busy = p0BusRouteBusy();
    var loading = state.busy['bus-routes'] === true;
    var clearBtn = $('p0-bus-routes-clear');
    if (clearBtn) {
      clearBtn.disabled = !canOperate || busy || !state.busRoutes.length;
      if (busy) clearBtn.setAttribute('aria-busy', 'true');
      else clearBtn.removeAttribute('aria-busy');
    }
    var refresh = $('p0-bus-routes-refresh');
    if (refresh) {
      refresh.disabled = busy;
      if (loading) refresh.setAttribute('aria-busy', 'true');
      else refresh.removeAttribute('aria-busy');
    }
    var banner = $('p0-bus-routes-readonly');
    if (banner) banner.hidden = canOperate;
    if (typeof document.querySelectorAll === 'function') {
      Array.prototype.slice.call(document.querySelectorAll(
        '#p0-bus-routes-body [data-p0-action="bus-route-delete"]')).forEach(function (btn) {
        if (!btn || typeof btn.setAttribute !== 'function') return;
        if (typeof btn.getAttribute === 'function' && btn.getAttribute('data-busy')) return;
        btn.disabled = !canOperate || busy;
      });
      Array.prototype.slice.call(document.querySelectorAll(
        '#p0-bus-routes-body [data-p0-action="bus-routes-retry"]')).forEach(function (btn) {
        if (!btn || typeof btn.setAttribute !== 'function') return;
        btn.disabled = busy;
      });
    }
  }

  function p0FocusBusRoutesControl(nextRouteId) {
    if (nextRouteId !== null && nextRouteId !== undefined &&
        typeof document.querySelectorAll === 'function') {
      var buttons = document.querySelectorAll(
        '#p0-bus-routes-body [data-p0-action="bus-route-delete"]');
      for (var i = 0; i < buttons.length; i++) {
        var btn = buttons[i];
        if (!btn || typeof btn.getAttribute !== 'function') continue;
        if (btn.getAttribute('data-id') === String(nextRouteId) && !btn.disabled &&
            typeof btn.focus === 'function') {
          btn.focus();
          return;
        }
      }
    }
    var refresh = $('p0-bus-routes-refresh');
    if (refresh && !refresh.disabled && typeof refresh.focus === 'function') {
      refresh.focus();
      return;
    }
    var heading = typeof document.querySelector === 'function'
      ? document.querySelector('#p0-bus-routes-card > .ev-tracks-fold-head') : null;
    if (heading && typeof heading.focus === 'function') {
      if (typeof heading.setAttribute === 'function') heading.setAttribute('tabindex', '-1');
      heading.focus();
    }
  }

  function p0RenderBusRoutes() {
    var body = $('p0-bus-routes-body');
    var canOperate = state.roleKnown && p0Can('operator');
    var busy = p0BusRouteBusy();
    var routes = Array.isArray(state.busRoutes) ? state.busRoutes : [];
    var maps = {};
    var ringCount = 0;
    var linearCount = 0;
    routes.forEach(function (route) {
      var key = route && route.map_key ? String(route.map_key) : '—';
      if (!maps[key]) maps[key] = [];
      maps[key].push(route);
      if (route && route.kind === 'ring') ringCount += 1;
      else linearCount += 1;
    });
    var mapKeys = Object.keys(maps).sort();
    var foldMeta = $('p0-bus-routes-fold-meta');
    if (foldMeta) {
      foldMeta.textContent = String(routes.length) + ' ' + p0T('маршрутов') +
        ' · ' + String(mapKeys.length) + ' ' + p0T('карт');
    }
    var setText = function (id, value) {
      var el = $(id);
      if (el) el.textContent = String(value);
    };
    setText('p0-bus-routes-maps-count', mapKeys.length);
    setText('p0-bus-routes-count', routes.length);
    setText('p0-bus-routes-ring-count', ringCount);
    setText('p0-bus-routes-linear-count', linearCount);
    if (body) {
      var retry = '<button type="button" class="btn btn-sm" data-p0-action="bus-routes-retry"' +
        (busy ? ' disabled' : '') + '>' + p0Esc(p0T('Повторить')) + '</button>';
      if (state.busRoutesError) {
        body.innerHTML = '<div class="ev-tracks-error" role="alert"><span>' +
          p0Esc(p0T('Не удалось загрузить маршруты автобуса')) + '</span> ' + retry + '</div>';
      } else if (!state.busRoutesLoaded) {
        body.innerHTML = '<div class="ev-tracks-empty">' + p0Esc(p0T('Загрузка…')) + '</div>';
      } else if (!routes.length) {
        body.innerHTML = '<div class="ev-tracks-empty">' +
          p0Esc(p0T('Сгенерированных маршрутов пока нет')) + '</div>';
      } else {
        body.innerHTML = mapKeys.map(function (key) {
          var groupRoutes = maps[key];
          var collapsed = busRoutesCollapsed[key] === true;
          var groupTitle = collapsed ? 'Развернуть группу' : 'Свернуть группу';
          var countLabel = String(groupRoutes.length) + ' ' + p0T('маршрутов');
          var rows = groupRoutes.map(function (route) {
            return p0BusRouteRowHtml(route, canOperate, busy);
          }).join('');
          return '<section class="ev-track-group' + (collapsed ? ' is-collapsed' : '') +
            '" data-group-key="' + p0Esc(key) + '">' +
            '<button class="ev-track-group-head" type="button" ' +
            'data-p0-action="bus-route-group-toggle" data-group-key="' + p0Esc(key) + '" ' +
            'aria-expanded="' + (collapsed ? 'false' : 'true') + '" title="' +
            p0Esc(p0T(groupTitle)) + '">' +
            '<span class="ev-track-group-arrow" aria-hidden="true">' +
            (collapsed ? '▸' : '▾') + '</span>' +
            '<span class="ev-track-group-name">' + p0Esc(key) + '</span>' +
            '<span class="ev-track-group-count">' + p0Esc(countLabel) + '</span>' +
            '</button>' +
            '<div class="ev-track-group-body"><div class="ev-track-group-rows">' +
            rows + '</div></div>' +
            '</section>';
        }).join('');
      }
    }
    p0SyncBusRoutesControls();
  }

  function p0LoadBusRoutes() {
    if (p0BusRouteBusy()) return Promise.resolve(null);
    var requestToken = ++busRoutesRequestSeq;
    var pending = p0Guard('bus-routes', function () {
      var card = $('p0-bus-routes-card');
      if (card) card.setAttribute('aria-busy', 'true');
      state.busRoutesError = null;
      p0BusRoutesNote('', '');
      p0RenderBusRoutes();
      var finish = function () {
        if (card) card.removeAttribute('aria-busy');
      };
      return Promise.resolve().then(function () {
        return p0Api('/api/p0/missions/bus-routes');
      }).then(function (data) {
        if (requestToken !== busRoutesRequestSeq) return;
        state.busRoutes = p0Array(data, ['routes']);
        state.busRoutesLoaded = true;
        state.busRoutesError = null;
        p0RenderBusRoutes();
      }).catch(function (err) {
        if (requestToken !== busRoutesRequestSeq) return;
        state.busRoutes = [];
        state.busRoutesLoaded = false;
        state.busRoutesError = err;
        p0RenderBusRoutes();
        p0BusRoutesFail(err, false);
      }).then(finish, finish);
    });
    return pending.then(function (result) {
      p0SyncBusRoutesControls();
      return result;
    });
  }

  function p0BusRoutesNote(text, kind) {
    p0SetNote('p0-bus-routes-note', text, kind);
  }

  function p0BusRouteConfirm(options) {
    var modal = $('p0ConfirmModal');
    if (!modal || typeof modal.querySelector !== 'function') {
      if (typeof window.confirm === 'function') {
        return Promise.resolve(window.confirm((options.title || '') + '\n' + (options.text || '')));
      }
      return Promise.resolve(false);
    }
    return p0Confirm(options);
  }

  function p0DeleteBusRoute(id, button) {
    if (!state.roleKnown || !p0Can('operator')) {
      p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error');
      return Promise.resolve(null);
    }
    if (p0BusRouteBusy()) return Promise.resolve(null);
    var route = null;
    (state.busRoutes || []).forEach(function (item) {
      if (String(item.id) === String(id)) route = item;
    });
    if (!route) return Promise.resolve(null);
    var routeNo = route.route_no ? String(route.route_no) : String(route.id);
    var mapKey = route.map_key ? String(route.map_key) : '—';
    var routeName = routeNo + ' · ' + mapKey;
    return p0BusRouteConfirm({
      title: p0T('Удалить маршрут?'),
      text: p0T('Маршрут {name} будет удалён с сервера.').replace('{name}', routeName),
      okLabel: p0T('Удалить'),
      tone: 'danger'
    }).then(function (ok) {
      if (!ok || p0BusRouteBusy()) return null;
      var focusNextId = null;
      var deleted = false;
      var token = ++busRoutesRequestSeq;
      var pending = p0Guard('bus-route-delete', function () {
        p0SyncBusRoutesControls();
        return p0Api('/api/p0/missions/bus-routes/' + encodeURIComponent(String(id)),
          { method: 'DELETE' }).then(function (data) {
          if (token !== busRoutesRequestSeq) return;
          var oldRoutes = state.busRoutes || [];
          var oldIndex = -1;
          for (var i = 0; i < oldRoutes.length; i++) {
            if (String(oldRoutes[i].id) === String(id)) { oldIndex = i; break; }
          }
          deleted = true;
          if (data && data.refresh_failed) {
            focusNextId = null;
            var warnMsg = p0T('Операция выполнена, но список не обновился — нажмите «Обновить».');
            p0RenderBusRoutes();
            p0BusRoutesNote(warnMsg, 'warn');
            p0Toast(warnMsg, 'warning');
            return;
          }
          var fresh = p0Array(data, ['routes']);
          state.busRoutes = fresh;
          state.busRoutesLoaded = true;
          state.busRoutesError = null;
          if (oldIndex >= 0 && oldIndex < fresh.length) {
            var next = fresh[oldIndex];
            if (next && next.id !== undefined && String(next.id) !== String(id)) {
              focusNextId = next.id;
            }
          }
          var msg = p0T('Маршрут удалён');
          p0RenderBusRoutes();
          p0BusRoutesNote(msg, 'ok');
          p0Toast(msg, 'success');
        }).catch(function (err) {
          if (token !== busRoutesRequestSeq) return;
          p0BusRoutesFail(err, true);
        });
      });
      p0SyncBusRoutesControls();
      return pending.then(function (result) {
        p0SyncBusRoutesControls();
        if (deleted) p0FocusBusRoutesControl(focusNextId);
        return result;
      });
    });
  }

  function p0ClearBusRoutes(button) {
    if (!state.roleKnown || !p0Can('operator')) {
      p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error');
      return Promise.resolve(null);
    }
    if (p0BusRouteBusy()) return Promise.resolve(null);
    if (!state.busRoutes.length) return Promise.resolve(null);
    var count = state.busRoutes.length;
    var snapshotMaxId = 0;
    (state.busRoutes || []).forEach(function (route) {
      var routeId = Number(route && route.id);
      if (isFinite(routeId) && routeId > snapshotMaxId) snapshotMaxId = routeId;
    });
    return p0BusRouteConfirm({
      title: p0T('Очистить все маршруты?'),
      text: p0T('Будет удалено маршрутов: {count}. Номера линий сохранятся.')
        .replace('{count}', String(count)),
      okLabel: p0T('Очистить все'),
      tone: 'danger'
    }).then(function (ok) {
      if (!ok || p0BusRouteBusy()) return null;
      var cleared = false;
      var token = ++busRoutesRequestSeq;
      var pending = p0Guard('bus-routes-clear', function () {
        p0SyncBusRoutesControls();
        var clearPath = '/api/p0/missions/bus-routes';
        if (snapshotMaxId >= 1) {
          clearPath += '?snapshot_max_id=' + encodeURIComponent(String(snapshotMaxId));
        }
        return p0Api(clearPath, { method: 'DELETE' }).then(function (data) {
          if (token !== busRoutesRequestSeq) return;
          cleared = true;
          if (data && data.refresh_failed) {
            var warnMsg = p0T('Операция выполнена, но список не обновился — нажмите «Обновить».');
            p0BusRoutesNote(warnMsg, 'warn');
            p0Toast(warnMsg, 'warning');
            return;
          }
          state.busRoutes = p0Array(data, ['routes']);
          state.busRoutesLoaded = true;
          state.busRoutesError = null;
          var removed = Math.max(0, p0Num(data && data.removed, 0));
          var msg = p0T('Удалено маршрутов: {count}.').replace('{count}', String(removed));
          p0RenderBusRoutes();
          p0BusRoutesNote(msg, 'ok');
          p0Toast(msg, 'success');
        }).catch(function (err) {
          if (token !== busRoutesRequestSeq) return;
          p0BusRoutesFail(err, true);
        });
      });
      p0SyncBusRoutesControls();
      return pending.then(function (result) {
        p0SyncBusRoutesControls();
        if (cleared) p0FocusBusRoutesControl(null);
        return result;
      });
    });
  }

  /* ------------------------------------------------------ work config presets */

  var P0_MISSION_BUILTIN_NAME_KEYS = {
    'builtin:standard': 'Стандарт',
    'builtin:quick': 'Быстрая смена',
    'builtin:relaxed': 'Спокойная работа',
    'builtin:events': 'События и цепочки',
    'builtin:hardcore': 'Хардкор'
  };

  function p0MissionPresetName(preset) {
    if (!preset) return '';
    if (p0PresetIsBuiltin(preset)) {
      var builtinId = String(preset.id !== undefined && preset.id !== null ? preset.id : '');
      if (P0_MISSION_BUILTIN_NAME_KEYS[builtinId]) {
        return p0T(P0_MISSION_BUILTIN_NAME_KEYS[builtinId]);
      }
      return p0Ru()
        ? (preset.name || preset.name_en || '')
        : (preset.name_en || preset.name || '');
    }
    return preset.name || preset.name_en || '';
  }

  function p0FailMissionPreset(err, prefix, toastIt) {
    var status = err && err.status;
    var message;
    if (status === 403) message = p0T('Недостаточно прав');
    else if (status === 422) message = p0T('Конфиг повреждён или несовместим');
    else message = (prefix ? prefix + ': ' : '') + p0Error(err);
    p0SetNote('mission-presets-note', message, 'error');
    if (toastIt) p0Toast(message, 'error');
    return err;
  }

  function p0MissionPresetChips(cfg) {
    cfg = cfg && typeof cfg === 'object' ? cfg : {};
    var onOff = function (value) { return p0T(p0Bool(value) ? 'вкл' : 'выкл'); };
    return [
      p0PresetT('Оффер {n} с', { n: p0Num(cfg.offer_timeout, 90) }),
      p0PresetT('Активная {n} с', { n: p0Num(cfg.active_timeout, 1200) }),
      p0PresetT('Погрузка {n} с', { n: p0Num(cfg.loading_timeout, 45) }),
      p0PresetT('Тариф ×{n}', { n: p0Num(cfg.tariff_scale, 1) }),
      p0PresetT('Урон {n}%', { n: p0Num(cfg.taxi_damage_limit, 50) }),
      p0PresetT('Резкие манёвры {n} с', { n: p0Num(cfg.harsh_cooldown, 2) }),
      p0PresetT('Grace {n} с', { n: p0Num(cfg.pickup_grace, 30) }),
      p0PresetT('Удержание {n}%', { n: p0Num(cfg.pickup_late_fee, 15) }),
      p0PresetT('События: {v}', { v: onOff(cfg.events_enabled) }),
      p0PresetT('Мульти-стопы: {v}', { v: onOff(cfg.multi_stop_enabled) }),
      p0PresetT('Цепочка: {v}', { v: onOff(cfg.chaining_enabled) })
    ];
  }

  function p0RenderMissionPresetCard(preset) {
    var cfg = preset && preset.config && typeof preset.config === 'object' ? preset.config : {};
    var rawId = String(preset && preset.id !== undefined && preset.id !== null ? preset.id : '');
    var id = p0Esc(rawId);
    var builtin = p0PresetIsBuiltin(preset);
    var invalid = !!(preset && preset.invalid === true);
    var displayName = p0MissionPresetName(preset) || '—';
    var owner = preset && preset.created_by ? String(preset.created_by) : '';
    var mine = !builtin && (!owner || owner === state.user);
    var badgeLabel = builtin ? p0T('Встроенный') : (mine ? p0T('Мой') : owner);
    var badgeTitle = preset && preset.updated_by
      ? p0PresetT('Обновил: {name}', { name: preset.updated_by }) : '';
    var badge = '<span class="race-preset-badge" data-kind="' + (builtin ? 'builtin' : 'user') + '"' +
      (badgeTitle ? ' title="' + p0Esc(badgeTitle) + '"' : '') + '>' + p0Esc(badgeLabel) + '</span>';
    var applied = !!(state.appliedMissionPresetId &&
      String(state.appliedMissionPresetId) === rawId);
    var appliedBadge = applied
      ? '<span class="race-preset-badge race-preset-applied">' + p0Esc(p0T('Применён')) + '</span>'
      : '';
    var invalidBadge = invalid
      ? '<span class="race-preset-badge race-preset-invalid">' + p0Esc(p0T('Повреждённый конфиг')) + '</span>'
      : '';
    var chips = p0MissionPresetChips(cfg).map(function (chip) {
      return '<span class="race-preset-chip">' + p0Esc(chip) + '</span>';
    }).join('');
    var operator = p0MissionsEditable();
    var busy = state.busy['missions-config'] === true ||
      state.busy['mission-presets'] === true ||
      state.busy['mission-preset-save'] === true;
    var opTitle = p0T('Нужна роль operator');
    var applyLabel = p0T('Применить');
    var invalidTitle = p0T('Конфиг повреждён или несовместим');
    var applyTitle = invalid ? invalidTitle : (operator ? applyLabel : opTitle);
    var actions = '<button type="button" class="btn btn-sm' + (applied ? ' btn-primary' : '') + '" data-p0-action="mission-preset-apply" data-id="' + id + '" data-invalid="' + (invalid ? '1' : '0') + '"' +
      ' aria-label="' + p0Esc(applyLabel) + '" title="' + p0Esc(applyTitle) + '"' +
      (operator && !busy && !invalid ? '' : ' disabled') + '>' + P0_ICON_CHECK +
      '<span class="btn-label">' + p0Esc(applyLabel) + '</span></button>';
    if (!builtin && preset && preset.can_delete === true) {
      actions += '<button type="button" class="btn btn-sm btn-danger-ghost btn-icon" data-p0-action="mission-preset-delete" data-id="' + id + '"' +
        ' aria-label="' + p0Esc(p0T('Удалить')) + '" title="' + p0Esc(p0T('Удалить')) + '"' +
        (operator && !busy ? '' : ' disabled') + '>' + P0_ICON_TRASH + '</button>';
    }
    return '<article class="race-preset-card" data-preset-id="' + id + '" data-preset-kind="' + (builtin ? 'builtin' : 'user') + '"' +
      (invalid ? ' data-invalid="1"' : '') +
      (applied ? ' data-applied="1"' : '') + '>' +
      '<div class="race-preset-card-head"><h3 class="race-preset-card-title">' + p0Esc(displayName) + '</h3>' +
        '<span class="race-preset-badges">' + appliedBadge + invalidBadge + badge + '</span></div>' +
      (chips ? '<div class="race-preset-chips">' + chips + '</div>' : '') +
      '<div class="race-preset-actions">' + actions + '</div>' +
    '</article>';
  }

  function p0SyncMissionPresetControls() {
    var editable = p0MissionsEditable();
    var busy = state.busy['missions-config'] === true ||
      state.busy['mission-presets'] === true ||
      state.busy['mission-preset-save'] === true;
    var input = $('mission-preset-name-input');
    if (input) input.disabled = !editable || busy;
    var save = $('mission-preset-save');
    if (save) {
      save.disabled = !editable || busy || !state.missionsConfig;
      if (busy) save.setAttribute('aria-busy', 'true');
      else save.removeAttribute('aria-busy');
    }
    if (typeof document.querySelectorAll === 'function') {
      Array.prototype.slice.call(document.querySelectorAll(
        '#mission-preset-cards [data-p0-action="mission-preset-apply"]')).forEach(function (btn) {
        var invalid = btn.getAttribute && btn.getAttribute('data-invalid') === '1';
        btn.disabled = !editable || busy || invalid;
      });
      Array.prototype.slice.call(document.querySelectorAll(
        '#mission-preset-cards [data-p0-action="mission-preset-delete"]')).forEach(function (btn) {
        btn.disabled = !editable || busy;
      });
    }
  }

  function p0RenderMissionPresets() {
    var root = $('mission-preset-cards');
    p0SyncPresetRegionLabels();
    if (root) {
      var active = document.activeElement;
      var focusAction = '';
      var focusId = '';
      if (active && root.contains && root.contains(active) && active.closest) {
        var focused = active.closest('[data-p0-action]');
        if (focused) {
          focusAction = focused.getAttribute('data-p0-action') || '';
          focusId = focused.getAttribute('data-id') || '';
        }
      }
      var errorHtml = state.missionPresetsError
        ? '<div class="race-preset-empty state-error" role="alert"><span>' + p0Esc(p0T('Не удалось загрузить конфиги работы')) + '</span> ' +
          '<button type="button" class="btn btn-sm" data-p0-action="mission-presets-retry">' + p0Esc(p0T('Повторить')) + '</button></div>'
        : '';
      var listHtml = state.missionPresets.length
        ? state.missionPresets.map(p0RenderMissionPresetCard).join('')
        : (state.missionPresetsError ? '' : '<div class="race-preset-empty">' + p0Esc(p0T('Конфигов работы пока нет. Настройте параметры и нажмите „Сохранить текущий конфиг“.')) + '</div>');
      p0SetHtml(root, errorHtml + listHtml);
      if (focusAction) {
        var restored = null;
        var nodes = root.querySelectorAll('[data-p0-action="' + focusAction + '"]');
        for (var i = 0; i < nodes.length; i++) {
          if (nodes[i].getAttribute('data-id') === focusId) { restored = nodes[i]; break; }
        }
        if (restored) restored.focus();
        else {
          var heading = typeof document.querySelector === 'function'
            ? document.querySelector('#mission-preset-panel .race-preset-heading') : null;
          if (heading) { heading.setAttribute('tabindex', '-1'); heading.focus(); }
        }
      }
    }
    p0SyncMissionPresetControls();
  }

  function p0LoadMissionPresets() {
    return p0Guard('mission-presets', function () {
      p0RenderMissionPresets();
      return p0Api('/api/p0/missions/presets').then(function (data) {
        var hadError = state.missionPresetsError;
        state.missionPresets = p0Array(data, ['presets']);
        state.missionPresetsError = false;
        if (hadError) p0SetNote('mission-presets-note', '', '');
        p0RenderMissionPresets();
      }).catch(function (err) {
        state.missionPresetsError = true;
        p0RenderMissionPresets();
        p0FailMissionPreset(err, p0T('Не удалось загрузить конфиги работы'), false);
      });
    }).then(function (result) {
      p0RenderMissionPresets();
      return result;
    });
  }

  function p0MissionPresetNameError(message) {
    var input = $('mission-preset-name-input');
    var error = $('mission-preset-name-error');
    if (input && error) p0LinkFieldError(input, error, !!message);
    if (error) {
      error.textContent = message || '';
      error.hidden = !message;
    }
    if (message && input) input.focus();
  }

  function p0SaveMissionPreset(btn) {
    if (!p0MissionsEditable()) {
      p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error');
      return Promise.resolve(null);
    }
    if (!state.missionsConfig) return Promise.resolve(null);
    if (state.busy['missions-config'] === true) {
      return Promise.resolve(null);
    }
    var input = $('mission-preset-name-input');
    var name = input ? String(input.value || '').trim() : '';
    if (!name) {
      p0MissionPresetNameError(p0T('Укажите название конфига'));
      return Promise.resolve(null);
    }
    p0MissionPresetNameError('');
    var config = p0MissionsCollectPayload();
    if (!config) return Promise.resolve(null);
    var pending = p0Guard('missions-config', function () {
      p0SyncMissionsControls();
      return p0Api('/api/p0/missions/presets', p0JsonBody({ name: name, config: config }))
        .then(function (data) {
          var savedName = (data && data.preset && data.preset.name) || name;
          if (input) input.value = '';
          state.missionPresetsError = false;
          var msg = p0PresetT('Конфиг «{name}» сохранён.', { name: savedName });
          return p0LoadMissionPresets().then(function () {
            if (!state.missionPresetsError) p0SetNote('mission-presets-note', msg, 'ok');
            p0Toast(msg, 'success');
          });
        }).catch(function (err) {
          var status = err && err.status;
          if (status === 409) {
            var conflict = p0T('Конфиг с таким названием уже существует');
            p0MissionPresetNameError(conflict);
            p0SetNote('mission-presets-note', conflict, 'error');
            p0Toast(conflict, 'error');
          } else if (status === 400) {
            var bad = p0Error(err);
            p0MissionPresetNameError('');
            p0SetNote('mission-presets-note', bad, 'error');
            p0Toast(bad, 'error');
          } else if (status === 403) {
            var denied = p0T('Недостаточно прав');
            p0SetNote('mission-presets-note', denied, 'error');
            p0Toast(denied, 'error');
          } else if (status === 422) {
            var broken = p0T('Конфиг повреждён или несовместим');
            p0SetNote('mission-presets-note', broken, 'error');
            p0Toast(broken, 'error');
          } else {
            p0Fail('mission-presets-note', err, p0T('Сохранение конфига'), true);
          }
        });
    });
    p0SyncMissionsControls();
    return pending.then(function (result) {
      p0SyncMissionsControls();
      return result;
    });
  }

  function p0ApplyMissionPreset(id, btn) {
    if (!p0MissionsEditable()) {
      p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error');
      return Promise.resolve(null);
    }
    if (state.busy['missions-config'] === true) return Promise.resolve(null);
    if (!id) {
      p0Toast(p0T('Выберите конфиг'), 'warning');
      return Promise.resolve(null);
    }
    var preset = state.missionPresets.find(function (item) { return String(item.id) === String(id); });
    if (preset && preset.invalid === true) {
      var broken = p0T('Конфиг повреждён или несовместим');
      p0SetNote('mission-presets-note', broken, 'error');
      p0Toast(broken, 'error');
      return Promise.resolve(null);
    }
    var path = '/api/p0/missions/presets/' + encodeURIComponent(String(id)) + '/apply';
    var pending = p0Guard('missions-config', function () {
      p0SyncMissionsControls();
      var confirmed = state.missionsConfigDirty
        ? p0Confirm({
            title: p0T('Применить конфиг?'),
            text: p0T('Несохранённые изменения будут потеряны.'),
            okLabel: p0T('Применить'),
            tone: 'primary'
          })
        : Promise.resolve(true);
      return confirmed.then(function (ok) {
        if (!ok) return null;
        return p0Api(path, p0JsonBody({})).then(function (data) {
          state.missionsConfig = (data && data.config) || null;
          state.missionsClasses = p0Array(data, ['classes']);
          state.missionsModVehicles = p0Array(data, ['mod_vehicles']);
          state.missionsConfigLimits = (data && data.limits) || null;
          state.missionsModScanError = !!(data && data.mod_scan_error);
          state.missionsConfigDirty = false;
          state.missionsModOverrides = null;
          state.appliedMissionPresetId = String(id);
          p0MissionsConfigNote('', '');
          p0RenderMissionsConfig();
          p0RenderMissionPresets();
          var appliedPreset = (data && data.preset) || preset;
          var name = p0MissionPresetName(appliedPreset) || p0MissionPresetName(preset);
          var msg = name
            ? p0PresetT('Конфиг «{name}» применён.', { name: name })
            : p0T('Конфиг применён');
          return p0LoadMissionPresets().then(function () {
            if (!state.missionPresetsError) p0SetNote('mission-presets-note', msg, 'ok');
            p0Toast(msg, 'success');
          });
        }).catch(function (err) {
          p0FailMissionPreset(err, p0T('Применение конфига'), true);
        });
      });
    });
    p0SyncMissionsControls();
    return pending.then(function (result) {
      p0SyncMissionsControls();
      return result;
    });
  }

  function p0DeleteMissionPreset(id) {
    var button = arguments.length > 1 ? arguments[1] : null;
    if (!p0MissionsEditable()) {
      p0Toast(p0T('Недостаточно прав: нужна роль operator'), 'error');
      return Promise.resolve(null);
    }
    if (state.busy['missions-config'] === true) return Promise.resolve(null);
    var preset = state.missionPresets.find(function (item) { return String(item.id) === String(id); });
    if (!preset) {
      p0Toast(p0T('Выберите конфиг'), 'warning');
      return Promise.resolve(null);
    }
    if (p0PresetIsBuiltin(preset)) {
      p0Toast(p0T('Встроенный конфиг нельзя удалить'), 'error');
      return Promise.resolve(null);
    }
    if (preset.can_delete !== true) {
      p0Toast(p0T('Удаление доступно владельцу или admin'), 'error');
      return Promise.resolve(null);
    }
    var displayName = p0MissionPresetName(preset) || String(preset.id);
    return p0Confirm({
      title: p0PresetT('Удалить конфиг «{name}»?', { name: displayName }),
      text: p0PresetT('Конфиг «{name}» будет удалён.', { name: displayName }),
      okLabel: p0T('Удалить'),
      tone: 'danger'
    }).then(function (ok) {
      if (!ok) return null;
      if (state.busy['missions-config'] === true) return null;
      var pending = p0Guard('missions-config', function () {
        p0SyncMissionsControls();
        return p0Api('/api/p0/missions/presets/' + encodeURIComponent(String(id)), { method: 'DELETE' })
          .then(function () {
            if (state.appliedMissionPresetId &&
                String(state.appliedMissionPresetId) === String(id)) {
              state.appliedMissionPresetId = '';
            }
            var msg = p0T('Конфиг удалён');
            return p0LoadMissionPresets().then(function () {
              if (!state.missionPresetsError) p0SetNote('mission-presets-note', msg, 'ok');
              p0Toast(msg, 'success');
            });
          }).catch(function (err) {
            p0FailMissionPreset(err, p0T('Удаление конфига'), true);
          });
      });
      p0SyncMissionsControls();
      return pending.then(function (result) {
        p0SyncMissionsControls();
        return result;
      });
    });
  }

  function p0LoadPlayers() {
    return p0Guard('players', function () {
      return p0Api('/api/p0/players?limit=100').then(function (data) {
        state.players = p0Array(data, ['players', 'items', 'rows']).map(function (raw) {
          return {
            pid: p0Pick(raw, ['pid', 'id', 'player_id'], ''),
            name: String(p0Pick(raw, ['name', 'player_name', 'username'], '')),
            races: p0Num(p0Pick(raw, ['races', 'race_count', 'starts'], 0)),
            wins: p0Num(p0Pick(raw, ['wins', 'victories'], 0)),
            podiums: p0Num(p0Pick(raw, ['podiums', 'top3'], 0)),
            bestTime: p0Pick(raw, ['best_time', 'best_lap', 'pb'], null)
          };
        });
        p0RenderPlayers();
        p0SetNote('p0-players-note', '', '');
      }).catch(function (err) {
        var body = $('p0-players-body');
        if (body) body.innerHTML = p0EmptyRow(6, 'Игроки недоступны.');
        p0Fail('p0-players-note', err, 'Игроки');
      });
    });
  }

  function p0FillRaceFilter() {
    var select = $('p0-incident-race');
    if (!select) return;
    var current = state.incidentRaceId;
    var options = '<option value="">Все заезды</option>' + state.history.map(function (race) {
      var label = (race.id || '—') + ' · ' + p0Date(race.startedAt) + ' · ' + p0ModeLabel(race.mode);
      return '<option value="' + p0Esc(race.id) + '">' + p0Esc(label) + '</option>';
    }).join('');
    select.innerHTML = options;
    select.value = current;
    if (select.value !== current) {
      select.value = '';
      state.incidentRaceId = '';
    }
  }

  function p0LoadIncidents() {
    if (state.busy.incidents) return Promise.resolve();
    var raceId = state.incidentRaceId;
    return p0Guard('incidents', function () {
      var query = '/api/p0/incidents?limit=100';
      if (raceId) query += '&race_id=' + encodeURIComponent(raceId);
      return p0Api(query).then(function (data) {
        if (raceId !== state.incidentRaceId) return;
        state.incidents = p0Array(data, ['incidents', 'items', 'rows']).map(p0NormIncident);
        p0RenderIncidents();
        p0SetNote('p0-incidents-note', '', '');
      }).catch(function (err) {
        if (raceId !== state.incidentRaceId) return;
        state.incidents = [];
        p0RenderIncidents();
        p0Fail('p0-incidents-note', err, 'Инциденты');
      });
    }).then(function () { if (raceId !== state.incidentRaceId) return p0LoadIncidents(); });
  }

  function p0RenderIncidents() {
    var body = $('p0-incidents-body');
    if (!body) return;
    var player = state.incidentPlayer.trim().toLowerCase();
    var kind = state.incidentKind;
    var rows = state.incidents.filter(function (row) {
      if (kind && row.kind !== kind) return false;
      if (!player) return true;
      return String(row.name).toLowerCase().indexOf(player) >= 0 ||
        String(row.pid).toLowerCase() === player ||
        String(row.otherName).toLowerCase().indexOf(player) >= 0;
    });
    if (!rows.length) {
      body.innerHTML = p0EmptyRow(6, p0T(state.incidents.length ? 'Под фильтр ничего не подходит.' : 'Инцидентов нет.'));
      return;
    }
    body.innerHTML = rows.map(function (row) {
      return '<tr>' +
        '<td class="p0-mono">' + p0Esc(p0Date(row.ts)) + '</td>' +
        '<td class="p0-mono"><span class="p0-truncate">' + p0Esc(row.raceId || '—') + '</span></td>' +
        '<td>' + p0Esc(row.name || ('PID ' + row.pid)) + '</td>' +
        '<td><span class="p0-kind" data-kind="' + p0Esc(row.kind) + '">' + p0Esc(p0KindLabel(row.kind)) + '</span></td>' +
        '<td><span class="p0-truncate" title="' + p0Esc(row.detail) + '">' + p0Esc(row.detail || '—') + '</span></td>' +
        '<td>' + p0Esc(row.otherName || (row.otherPid !== '' && row.otherPid !== null ? 'PID ' + row.otherPid : '—')) + '</td>' +
        '</tr>';
    }).join('');
  }

  function p0ModsErrorRow(text) {
    return '<tr class="p0-empty"><td colspan="5"><div>' + p0Esc(text) + '</div>' +
      '<button type="button" class="btn btn-sm btn-icon" data-p0-action="mods-retry" aria-label="' + p0Esc(p0T('Повторить')) + '" title="' + p0Esc(p0T('Повторить')) + '">' + P0_ICON_REFRESH + '</button></td></tr>';
  }

  function p0ModsRevealTable() {
    var body = $('p0-mods-body');
    if (!body) return null;
    var container = body.closest('.table-container');
    if (container && container.hidden) {
      container.hidden = false;
      if (container.nextElementSibling && container.nextElementSibling.classList.contains('p0-empty-banner')) {
        container.nextElementSibling.hidden = true;
      }
    }
    return body;
  }

  function p0LoadMods() {
    return p0Guard('mods', function () {
      var body = p0ModsRevealTable();
      if (body && !state.manifest) body.innerHTML = p0EmptyRow(5, p0T('Загрузка…'));
      return p0Api('/api/p0/mods', { timeout: 60000 }).then(function (data) {
        state.manifest = data;
        p0RenderMods(data);
        p0SetNote('p0-mods-note', '', '');
      }).catch(function (err) {
        if (state.manifest) {
          p0RenderMods(state.manifest);
          p0SetNote('p0-mods-note', p0T('Не удалось обновить список модов. Показаны прежние данные.') + ' ' + p0Error(err), 'error');
        } else {
          body = p0ModsRevealTable();
          if (body) body.innerHTML = p0ModsErrorRow(p0T('Не удалось загрузить список модов.'));
          p0SetNote('p0-mods-note', p0Error(err), 'error');
        }
        if (window.console) window.console.warn('[p0] mods', err);
      });
    });
  }

  function p0MarkerLabel(level) {
    var labels = {
      process_restart: 'Перезапуск процесса',
      process_stop: 'Процесс остановлен',
      segfault: 'Segfault',
      aborted: 'Аварийное завершение',
      terminate: 'Terminate',
      lua_error: 'Ошибка Lua',
      exception: 'Исключение',
      fatal: 'Fatal',
      crash: 'Сбой',
      restart: 'Перезапуск'
    };
    var label = labels[String(level || '').toLowerCase()];
    return label ? p0T(label) : (level || '—');
  }

  function p0CrashRow(row) {
    return '<tr><td class="p0-mono">' + p0Esc(p0Date(row.ts)) + '</td>' +
      '<td><span class="p0-diag-status" data-status="' + p0Esc(row.level) + '" title="' + p0Esc(row.level) + '">' + p0Esc(p0MarkerLabel(row.level)) + '</span></td>' +
      '<td><span class="p0-truncate" title="' + p0Esc(row.detail) + '">' + p0Esc(row.detail || '—') + '</span></td>' +
      '<td class="p0-mono">' + p0Esc(row.snapshot_dir || '—') + '</td></tr>';
  }

  function p0CrashWindowTitle() {
    var title = $('p0-crash-window-title');
    if (title) return title;
    var body = $('p0-crash-events-body');
    var container = body ? body.closest('.table-container') : null;
    if (!container) return null;
    title = document.createElement('div');
    title.id = 'p0-crash-window-title';
    title.className = 'p0-subhead';
    container.before(title);
    return title;
  }

  // Older markers are kept, but folded away so the 10-minute state stays first.
  function p0CrashHistory() {
    var details = $('p0-crash-history');
    if (details) return details;
    var body = $('p0-crash-events-body');
    var container = body ? body.closest('.table-container') : null;
    if (!container) return null;
    details = document.createElement('details');
    details.id = 'p0-crash-history';
    details.className = 'p0-crash-history';
    var summary = document.createElement('summary');
    summary.id = 'p0-crash-history-summary';
    details.appendChild(summary);
    var wrap = document.createElement('div');
    wrap.className = 'table-container p0-diagnostics-table';
    wrap.setAttribute('role', 'region');
    wrap.setAttribute('tabindex', '0');
    wrap.setAttribute('aria-label', p0T('История сбоев за всё время'));
    wrap.innerHTML = '<table data-i18n-skip><thead><tr><th scope="col" style="width: 150px;">' + p0Esc(p0T('Время')) + '</th>' +
      '<th scope="col" style="width: 160px;">' + p0Esc(p0T('Маркер')) + '</th>' +
      '<th scope="col">' + p0Esc(p0T('Деталь')) + '</th>' +
      '<th scope="col" style="width: 150px;">' + p0Esc(p0T('Снимок')) + '</th></tr></thead>' +
      '<tbody id="p0-crash-history-body" data-i18n-skip></tbody></table>';
    details.appendChild(wrap);
    var anchor = container;
    while (anchor.nextElementSibling && anchor.nextElementSibling.classList.contains('p0-empty-banner')) {
      anchor = anchor.nextElementSibling;
    }
    anchor.after(details);
    // The history table is created after init, so label it now.
    p0MobileLabels();
    return details;
  }

  function p0RenderCrashDiagnostics(health, events, snapshots) {
    state.crashEvents = events;
    state.crashSnapshots = snapshots;
    state.crashHealth = health;
    var badge = $('p0-crash-health');
    if (badge) {
      var active = health && health.status === 'crash_loop';
      badge.textContent = active ? 'Crash loop · ' + p0Num(health.recent_count, 0) : 'Норма';
      badge.dataset.health = active ? 'error' : 'ok';
      badge.className = 'status-badge' + (active ? ' is-danger' : ' is-ok');
    }
    var title = p0CrashWindowTitle();
    if (title) title.textContent = p0T('Состояние за 10 минут');
    var cutoff = Date.now() - 10 * 60 * 1000;
    var recent = [], older = [];
    events.forEach(function (row) {
      var ts = p0TsMs(row.ts);
      if (isFinite(ts) && ts >= cutoff) recent.push(row);
      else older.push(row);
    });
    var body = $('p0-crash-events-body');
    p0SystemEmpty(body, !events.length, 'Сбоев не зафиксировано.', 'p0-crash-scan', 'Сканировать');
    if (body) body.innerHTML = recent.length ? recent.map(p0CrashRow).join('') : p0EmptyRow(4, p0T('За 10 минут сбоев не было.'));
    var history = p0CrashHistory();
    if (history) {
      history.hidden = !older.length;
      var summary = $('p0-crash-history-summary');
      if (summary) summary.textContent = p0T('История сбоев за всё время') + ': ' + older.length;
      var historyBody = $('p0-crash-history-body');
      if (historyBody) historyBody.innerHTML = older.length ? older.map(p0CrashRow).join('') : p0EmptyRow(4, p0T('Событий зафиксировано не было.'));
    }
    var snapshotsBody = $('p0-crash-snapshots-body');
    p0SystemEmpty(snapshotsBody, !snapshots.length, 'Снимков сбоев нет.', 'p0-crash-scan', 'Сканировать');
    if (snapshotsBody) snapshotsBody.innerHTML = snapshots.length ? snapshots.map(function (row) {
      return '<tr><td class="p0-mono">' + p0Esc(p0Date(row.ts)) + '</td>' +
        '<td><span class="p0-diag-status" data-status="' + p0Esc(row.level) + '" title="' + p0Esc(row.level) + '">' + p0Esc(p0MarkerLabel(row.level)) + '</span></td>' +
        '<td class="p0-mono">' + p0Esc(row.snapshot_dir || '—') + '</td></tr>';
    }).join('') : p0EmptyRow(3, 'Снимков пока нет.');
  }

  function p0LoadCrashDiagnostics() {
    return p0Guard('crash-diagnostics', function () {
      return Promise.all([
        p0Api('/api/p0/crash/health'),
        p0Api('/api/p0/crash/events?limit=50'),
        p0Api('/api/p0/crash/snapshots')
      ]).then(function (values) {
        p0RenderCrashDiagnostics(values[0], p0Array(values[1], ['events']), p0Array(values[2], ['snapshots']));
        p0SetNote('p0-crash-note', '', '');
      }).catch(function (err) { p0Fail('p0-crash-note', err, 'Диагностика сбоев'); });
    });
  }

  function p0ScanCrashDiagnostics(button) {
    if (!p0Can('operator')) return;
    p0Busy(button, function () {
      return p0Api('/api/p0/crash/scan', Object.assign(p0JsonBody({}), { timeout: 60000 })).then(function (data) {
        p0SetNote('p0-crash-note', data.snapshot ? 'Снимок создан: ' + data.snapshot : 'Сканирование завершено.', 'ok');
        return p0LoadCrashDiagnostics();
      }).catch(function (err) { p0Fail('p0-crash-note', err, 'Сканирование', true); });
    });
  }

  function p0RenderIntegrity(data) {
    state.integritySummary = data;
    var mods = p0Array(data, ['mods']);
    state.integrity = mods;
    state.integrityLoaded = true;
    if (state.manifest) p0RenderMods(state.manifest);
    var total = $('p0-integrity-total');
    if (total) total.textContent = p0T('Всего:') + ' ' + p0Num(data.total, mods.length) + ' · OK ' + p0Num(data.ok, 0) +
      ' · ' + p0T('изменено') + ' ' + p0Num(data.changed, 0) + ' · ' + p0T('нет') + ' ' + p0Num(data.missing, 0) + ' · ' + p0T('без baseline') + ' ' + p0Num(data.unknown, 0);
    var body = $('p0-integrity-body');
    if (!body) return;
    if (!mods.length) { body.innerHTML = p0EmptyRow(5, 'Клиентские моды не найдены.'); return; }
    var labels = { ok: 'OK', changed: 'Изменён', missing: 'Отсутствует', unknown: 'Без baseline' };
    body.innerHTML = mods.map(function (mod) {
      return '<tr><td><span class="p0-truncate" title="' + p0Esc(mod.name) + '">' + p0Esc(mod.name) + '</span></td>' +
        '<td><span class="p0-diag-status" data-status="' + p0Esc(mod.status) + '">' + p0Esc(labels[mod.status] ? p0T(labels[mod.status]) : mod.status) + '</span></td>' +
        '<td class="p0-mono"><span title="' + p0Esc(mod.sha256 || '') + '">' + p0Esc(mod.sha256 ? mod.sha256.slice(0, 12) : '—') + '</span></td>' +
        '<td class="p0-mono"><span title="' + p0Esc(mod.expected_sha256 || '') + '">' + p0Esc(mod.expected_sha256 ? mod.expected_sha256.slice(0, 12) : '—') + '</span></td>' +
        '<td class="p0-mono">' + p0Esc(mod.size === null ? '—' : p0Size(mod.size)) + '</td></tr>';
    }).join('');
  }

  function p0LoadIntegrity() {
    return p0Guard('mod-integrity', function () {
      return p0Api('/api/p0/mods/integrity', { timeout: 60000 }).then(function (data) {
        p0RenderIntegrity(data);
        p0SetNote('p0-integrity-note', '', '');
      }).catch(function (err) {
        state.integrity = [];
        state.integrityLoaded = false;
        if (state.manifest) p0RenderMods(state.manifest);
        p0Fail('p0-integrity-note', err, 'Целостность модов');
      });
    });
  }

  function p0SetIntegrityBaseline(button) {
    if (!state.roleKnown || state.role !== 'admin') return;
    p0Busy(button, function () {
      return p0Api('/api/p0/mods/integrity/baseline', Object.assign(p0JsonBody({}), { timeout: 60000 })).then(function (data) {
        p0RenderIntegrity(data);
        p0SetNote('p0-integrity-note', 'Baseline обновлён для ' + p0Num(data.total, 0) + ' архивов.', 'ok');
      }).catch(function (err) { p0Fail('p0-integrity-note', err, 'Обновление baseline', true); });
    });
  }

  function p0LoadBackups() {
    if (!p0Can('admin')) return Promise.resolve();
    return p0Guard('backups', function () {
      return p0Api('/api/p0/backups').then(function (data) {
        state.backups = p0Array(data, ['backups', 'items', 'files']).map(p0NormBackup);
        p0RenderBackups(state.backups);
        p0SetNote('p0-backups-note', '', '');
      }).catch(function (err) {
        state.backups = [];
        var body = $('p0-backups-body');
        if (body) body.innerHTML = p0EmptyRow(4, 'Бэкапы недоступны.');
        p0Fail('p0-backups-note', err, 'Бэкапы');
      });
    });
  }

  function p0LoadSchedules() {
    if (!p0Can('admin')) return Promise.resolve();
    return p0Guard('schedules', function () {
      return p0Api('/api/p0/schedules').then(function (data) {
        state.schedules = p0Array(data, ['schedules', 'items', 'tasks']).map(p0NormSchedule);
        p0RenderSchedules(state.schedules);
        p0SetNote('p0-schedules-note', '', '');
      }).catch(function (err) {
        state.schedules = [];
        var body = $('p0-schedules-body');
        if (body) body.innerHTML = p0EmptyRow(6, 'Расписания недоступны.');
        p0Fail('p0-schedules-note', err, 'Расписания');
      });
    });
  }

  function p0LoadAudit() {
    if (!p0Can('admin')) return Promise.resolve();
    return p0Guard('audit', function () {
      return p0Api('/api/p0/audit?limit=100').then(function (data) {
        p0RenderAudit(p0Array(data, ['audit', 'entries', 'items', 'rows']).map(function (raw) {
          return {
            ts: p0Pick(raw, ['ts', 'time', 'created_at'], null),
            user: String(p0Pick(raw, ['user', 'username', 'actor'], '')),
            action: String(p0Pick(raw, ['action', 'event'], '')),
            detail: p0Pick(raw, ['detail', 'details', 'payload'], '')
          };
        }));
        p0SetNote('p0-audit-note', '', '');
      }).catch(function (err) {
        var body = $('p0-audit-body');
        if (body) body.innerHTML = p0EmptyRow(4, 'Аудит недоступен.');
        p0Fail('p0-audit-note', err, 'Аудит');
      });
    });
  }

  /* ------------------------------------------------------------ player card */

  function p0PlayerLink(name, pid, extraAttrs, uid) {
    if (state.historyModuleEnabled === false) return p0Esc(name || '—');
    var attrs = extraAttrs || '';
    var uidText = uid === undefined || uid === null ? '' : String(uid);
    if (uidText) attrs += ' data-uid="' + p0Esc(uidText) + '"';
    if (pid !== undefined && pid !== null && pid !== '') {
      attrs += ' data-pid="' + p0Esc(pid) + '"';
    }
    if (name) attrs += ' data-name="' + p0Esc(name) + '"';
    return '<button type="button" class="p0-link" data-p0-action="player-card"' + attrs + '>' +
      p0Esc(name || '—') + '</button>';
  }

  function p0CardNameEq(a, b) {
    return String(a || '').trim().toLowerCase() === String(b || '').trim().toLowerCase();
  }

  function p0CardPlayers() {
    if (Array.isArray(live.players) && (Date.now() - live.playersAt) < 15000) {
      playerCard.players = live.players;
      return Promise.resolve(live.players);
    }
    if (playerCard.players) return Promise.resolve(playerCard.players);
    if (!playerCard.playersPromise) {
      playerCard.playersPromise = p0Api('/api/players').then(function (data) {
        playerCard.players = Array.isArray(data.players) ? data.players : [];
        return playerCard.players;
      }).catch(function () {
        playerCard.players = [];
        return [];
      }).then(function (players) {
        playerCard.playersPromise = null;
        return players;
      });
    }
    return playerCard.playersPromise;
  }

  // A moderation action must check who holds the slot right now, not the
  // snapshot taken when the card was opened.
  function p0CardFreshPlayers() {
    return p0Api('/api/players', { timeout: 8000 }).then(function (data) {
      var players = data && Array.isArray(data.players) ? data.players : [];
      playerCard.players = players;
      live.players = players;
      live.playersAt = Date.now();
      return players;
    }).catch(function () {
      return [];
    });
  }

  function p0CardInvalidatePlayers() {
    live.players = null;
    live.playersAt = 0;
    playerCard.players = null;
    playerCard.playersPromise = null;
  }

  function p0CardModeration() {
    if (live.moderation && (Date.now() - live.moderationAt) < 15000) playerCard.moderation = live.moderation;
    if (playerCard.moderation) return Promise.resolve(playerCard.moderation);
    if (!playerCard.moderationPromise) {
      playerCard.moderationPromise = p0Api('/api/moderation').then(function (data) {
        if (data && data.success) playerCard.moderation = data;
        return playerCard.moderation;
      }).catch(function () {
        return null;
      }).then(function (mod) {
        playerCard.moderationPromise = null;
        return mod;
      });
    }
    return playerCard.moderationPromise;
  }

  function p0CardProfile(pid) {
    if (pid === undefined || pid === null || pid === '') return Promise.resolve(null);
    var key = 'profile:' + pid;
    if (Object.prototype.hasOwnProperty.call(playerCard.cache, key)) {
      return Promise.resolve(playerCard.cache[key]);
    }
    return p0Api('/api/p0/players/' + encodeURIComponent(pid)).then(function (data) {
      var profile = {
        player: (data && (data.player || data.profile)) || {},
        results: p0Array(data, ['results', 'recent', 'recent_results', 'races']),
        incidents: p0Array(data, ['incidents', 'player_incidents'])
      };
      playerCard.cache[key] = profile;
      return profile;
    }).catch(function (err) {
      if (err && err.status === 401) throw err;
      playerCard.cache[key] = null;
      return null;
    });
  }

  function p0CardUidProfile(uid) {
    if (!uid) return Promise.resolve(null);
    var key = 'uid:' + String(uid);
    if (Object.prototype.hasOwnProperty.call(playerCard.cache, key)) {
      return Promise.resolve(playerCard.cache[key]);
    }
    if (state.historyModuleEnabled === false) {
      var disabled = new Error('History module is disabled');
      disabled.status = 409;
      disabled.data = { code: 'module_disabled' };
      return Promise.reject(disabled);
    }
    return p0Api('/api/p0/players/uid/' + encodeURIComponent(uid)).then(function (data) {
      var profile = {
        uid: (data && data.uid) || String(uid),
        player: (data && data.player) || {},
        missions: p0Array(data, ['missions'])
      };
      playerCard.cache[key] = profile;
      return profile;
    }).catch(function (err) {
      if (err && err.status === 401) throw err;
      // Only a confirmed 404 is a missing driver. Other failures (403/409,
      // 5xx, network) must stay retryable and never be cached as "not found".
      if (err && err.status === 404) {
        playerCard.cache[key] = null;
        return null;
      }
      throw err;
    });
  }

  function p0CardUidErrorInfo(err) {
    var code = err && err.data && err.data.code;
    if (err && (err.status === 403 || err.status === 409 || code === 'module_disabled')) {
      return {
        kind: 'unavailable', role: 'status',
        message: p0T('История водителей недоступна: модуль истории выключен или нет доступа.')
      };
    }
    if (!err || !err.status) {
      return {
        kind: 'network', role: 'alert',
        message: p0T('Нет связи с сервером. Проверьте подключение и повторите.')
      };
    }
    return {
      kind: 'error', role: 'alert',
      message: p0T('Не удалось загрузить карточку водителя.') + ' ' + p0Error(err)
    };
  }

  function p0CardUidErrorRender(ref, err) {
    var body = $('p0-profile-body');
    var title = $('p0-profile-title');
    if (!body) return;
    var uid = ref && ref.uid ? String(ref.uid) : '';
    var refName = String(ref && ref.name || '') || uid || '—';
    var info = p0CardUidErrorInfo(err);
    playerCard.current = {
      ref: { uid: uid, name: refName },
      profile: null, moderation: null, name: refName,
      beammp: '', trustedBeammp: '', ip: '',
      online: null, ambiguous: false, onlineId: undefined,
      bans: [], mutes: [], whitelist: []
    };
    if (title) title.textContent = p0T('Карточка водителя по UID');
    body.innerHTML =
      '<div class="p0-note ' + (info.role === 'alert' ? 'is-error' : 'is-warn') +
      '" role="' + info.role + '" data-uid-error="' + p0Esc(info.kind) + '">' +
      p0Esc(info.message) + '</div>' +
      '<div class="p0-card-actions"><button type="button" class="btn btn-sm"' +
      ' data-card-action="uid-retry">' + p0Esc(p0T('Повторить')) + '</button></div>';
  }

  function p0CardUidMissionsHtml(profile) {
    var missions = profile && profile.missions ? profile.missions : [];
    var html = '<div class="p0-subhead">' + p0Esc(p0T('История миссий')) + '</div>';
    if (!missions.length) {
      return html + '<div class="p0-dim">' + p0Esc(p0T('Миссий пока нет')) + '</div>';
    }
    html += '<div class="table-container p0-uid-missions" role="region" tabindex="0" aria-label="' +
      p0Esc(p0T('История миссий')) + '"><table><thead><tr>' +
      '<th scope="col">' + p0Esc(p0T('Дата')) + '</th>' +
      '<th scope="col">' + p0Esc(p0T('Формат')) + '</th>' +
      '<th scope="col">' + p0Esc(p0T('Тариф')) + '</th>' +
      '<th scope="col">' + p0Esc(p0T('Звёзды')) + '</th>' +
      '<th scope="col">' + p0Esc(p0T('Счёт')) + '</th>' +
      '<th scope="col">' + p0Esc(p0T('Итог')) + '</th>' +
      '<th scope="col">' + p0Esc(p0T('Штрафы')) + '</th>' +
      '</tr></thead><tbody>' + missions.slice(0, 50).map(function (mission) {
        var penalties = p0MissionPenaltiesText(mission.penalties);
        var penaltiesCell = '<td' +
          (penalties === '—' ? ' title="' + p0Esc(p0T('Нет штрафов')) + '"' : '') +
          '>' + p0Esc(penalties) + '</td>';
        return '<tr>' +
          '<td class="p0-mono p0-nowrap">' + p0Esc(p0Date(mission.ts)) + '</td>' +
          '<td>' + p0Esc(p0MissionFormatLabel(mission.format)) + '</td>' +
          '<td>' + p0Esc(p0MissionTariffLabel(mission.tariff)) + '</td>' +
          '<td class="p0-mono">' + p0Esc(p0Num(mission.stars, 0)) + '</td>' +
          '<td class="p0-mono">' + p0Esc(p0Num(mission.score, 0)) + '</td>' +
          '<td>' + p0Esc(p0MissionReasonLabel(mission.reason)) + '</td>' +
          penaltiesCell +
          '</tr>';
      }).join('') + '</tbody></table></div>';
    return html;
  }

  function p0CardUidRender(ref, profile) {
    var body = $('p0-profile-body');
    var title = $('p0-profile-title');
    if (!body) return;
    var uid = (profile && profile.uid) || (ref && ref.uid) || '';
    var player = profile && profile.player ? profile.player : null;
    var name = player
      ? (String(p0Pick(player, ['name'], '')) || uid || '—')
      : (String(ref && ref.name || '') || uid || '—');
    playerCard.current = {
      ref: { uid: uid, name: name },
      profile: profile, moderation: null, name: name,
      beammp: '', trustedBeammp: '', ip: '',
      online: null, ambiguous: false, onlineId: undefined,
      bans: [], mutes: [], whitelist: []
    };
    if (title) title.textContent = p0T('Карточка водителя по UID');
    if (!player) {
      body.innerHTML = '<div class="p0-note">' + p0Esc(p0T('Водитель не найден')) + '</div>' +
        '<div class="p0-note" id="p0-card-note" role="status" aria-live="polite" hidden></div>';
      return;
    }
    var lastSeen = player.last_seen ? p0Date(player.last_seen) : '—';
    var kpis = [
      [p0T('Миссий'), p0Num(player.missions, 0)],
      [p0T('Счёт'), p0Num(player.score, 0)],
      [p0T('Средний рейтинг'), p0Num(player.avg_stars, 0).toFixed(1)],
      [p0T('Провалов'), p0Num(player.failures, 0)]
    ];
    if (p0Num(player.races, 0) > 0) {
      kpis.push([p0T('Заездов'), p0Num(player.races, 0)]);
      kpis.push([p0T('Очки гонок'), p0Num(player.race_score, 0)]);
    }
    var html = '<div class="p0-card-head">' +
      '<h3 class="p0-card-name" data-i18n-skip>' + p0Esc(name) + '</h3>' +
      '</div>' +
      '<dl class="p0-card-facts">' +
        p0CardFact(p0T('UID водителя'),
          '<span class="p0-mono p0-card-uid">' + p0Esc(uid) + '</span>') +
        p0CardFact(p0T('Последний вход'), p0Esc(lastSeen)) +
      '</dl>' +
      '<div class="p0-kpis">' + kpis.map(function (kpi) {
        return '<div class="p0-kpi">' +
          '<div class="p0-kpi-label">' + p0Esc(kpi[0]) + '</div>' +
          '<div class="p0-kpi-value">' + p0Esc(kpi[1]) + '</div>' +
          '</div>';
      }).join('') + '</div>' +
      '<div class="p0-card-actions">' +
        p0CardActionButton('reset-stats', 'Сбросить статистику', 'operator', '') +
      '</div>' +
      '<div class="p0-note" id="p0-card-note" role="status" aria-live="polite" hidden></div>' +
      p0CardUidMissionsHtml(profile);
    body.innerHTML = html;
  }

  // History stores the short-lived BeamMP runtime pid, not the account id.
  // Exact name is the only honest bridge from an online player to history.
  function p0CardLookup(name) {
    if (!name) return Promise.resolve(null);
    var key = 'lookup:' + String(name).toLowerCase();
    if (Object.prototype.hasOwnProperty.call(playerCard.cache, key)) {
      return Promise.resolve(playerCard.cache[key]);
    }
    var fresh = playerCard.lookup && (Date.now() - playerCard.lookupAt) < 60000;
    var list = fresh ? Promise.resolve(playerCard.lookup) : p0Api('/api/p0/players?limit=500').then(function (data) {
      playerCard.lookup = p0Array(data, ['players']).slice();
      playerCard.lookupAt = Date.now();
      return playerCard.lookup;
    }).catch(function () {
      playerCard.lookup = [];
      playerCard.lookupAt = Date.now();
      return [];
    });
    return list.then(function (players) {
      var found = (players || []).filter(function (p) { return p0CardNameEq(p.name, name); })[0] || null;
      playerCard.cache[key] = found;
      return found;
    });
  }

  // Admin-only bridge for history-only cards: moderation identities carry the
  // account id that the race database does not store. One query per open.
  function p0CardIdentity(ref, name) {
    var beammp = String(ref && ref.beammp || '');
    var ip = String(ref && ref.ip || '');
    if (beammp || ip || !name || !state.roleKnown || state.role !== 'admin') return Promise.resolve(null);
    var key = 'identity:' + String(name).toLowerCase();
    if (Object.prototype.hasOwnProperty.call(playerCard.cache, key)) {
      return Promise.resolve(playerCard.cache[key]);
    }
    return p0Api('/api/moderation/identities?q=' + encodeURIComponent(name)).then(function (data) {
      var entries = data && Array.isArray(data.identities) ? data.identities : [];
      var found = entries.filter(function (entry) { return p0CardNameEq(entry.name, name); })[0] || null;
      playerCard.cache[key] = found;
      return found;
    }).catch(function () {
      playerCard.cache[key] = null;
      return null;
    });
  }

  function p0CardEntryMatches(entry, beammp, ip, name) {
    if (!entry) return false;
    if (beammp && entry.beammp) return String(entry.beammp) === String(beammp);
    if (ip && entry.ip) return String(entry.ip) === String(ip);
    if (!entry.beammp && !entry.ip && name) return p0CardNameEq(entry.name, name);
    return false;
  }

  function p0CardOnlineMatches(players, beammp, name) {
    var wanted = String(beammp || '');
    return (players || []).filter(function (p) {
      if (wanted) return String(p.beammp || '') === wanted;
      if (name) return p0CardNameEq(p.name, name);
      return false;
    });
  }

  // Re-checks who holds the slot right before a kick/mute/ban. A stale card
  // must never moderate the player who inherited an old pid.
  function p0CardActionTarget(current, players, action) {
    var trusted = String(current && current.trustedBeammp || '');
    var name = String(current && current.name || '');
    var matches = p0CardOnlineMatches(players, trusted, name);
    if (matches.length > 1) {
      return { ok: false, reason: 'Сейчас несколько игроков с таким именем — действие отменено.' };
    }
    if (matches.length === 1) {
      var online = matches[0];
      return {
        ok: true,
        online: online,
        payload: {
          name: online.name,
          beammp: String(online.beammp || ''),
          pid: online.id
        }
      };
    }
    if (action === 'kick') {
      return { ok: false, reason: 'Игрок не в сети — кик недоступен.' };
    }
    if (!trusted) {
      return { ok: false, reason: 'Нет надёжного BeamMP ID — действие недоступно.' };
    }
    return { ok: true, payload: { name: name, beammp: trusted } };
  }

  function p0CardFlag(label, kind) {
    return '<span class="p0-kind"' + (kind ? ' data-kind="' + p0Esc(kind) + '"' : '') + '>' + p0Esc(label) + '</span>';
  }

  function p0CardFact(label, value) {
    return '<div class="p0-card-fact"><dt>' + p0Esc(label) + '</dt><dd data-i18n-skip>' + value + '</dd></div>';
  }

  function p0CardActionButton(action, label, minRole, disabledReason) {
    var allowed = state.roleKnown && p0Can(minRole);
    var disabled = !allowed || !!disabledReason;
    var reason = !allowed ? ('Недостаточно прав: нужна роль ' + minRole) : (disabledReason || '');
    var danger = action === 'ban' || action === 'reset-stats' ? ' btn-danger-ghost' : '';
    var title = disabled ? reason : p0T(label);
    return '<button type="button" class="btn btn-sm' + danger + '" data-card-action="' + action + '"' +
      ' title="' + p0Esc(title) + '" aria-label="' + p0Esc(p0T(label)) + '"' +
      (disabled ? ' disabled' : '') + '>' +
      p0Esc(p0T(label)) + '</button>';
  }

  function p0CardProfileHtml(profile, online, bans, mutes, whitelist) {
    var html = '';
    var player = profile && profile.player ? profile.player : null;
    if (player) {
      var kpis = [
        ['Заездов', p0Num(p0Pick(player, ['races', 'race_count', 'starts'], 0))],
        ['Побед', p0Num(p0Pick(player, ['wins', 'victories'], 0))],
        ['Подиумов', p0Num(p0Pick(player, ['podiums', 'top3'], 0))],
        ['Лучшее время', p0Time(p0Pick(player, ['best_time', 'best_lap', 'pb'], null)), true],
        ['Инцидентов', p0Num(p0Pick(player, ['incidents', 'incident_count'], 0))]
      ];
      html += '<div class="p0-kpis">' + kpis.map(function (kpi) {
        return '<div class="p0-kpi">' +
          '<div class="p0-kpi-label">' + p0Esc(kpi[0]) + '</div>' +
          '<div class="p0-kpi-value' + (kpi[2] ? ' is-muted' : '') + '">' + p0Esc(kpi[1]) + '</div>' +
          '</div>';
      }).join('') + '</div>';
    } else {
      html += '<div class="p0-note">История игрока пока недоступна: нет заездов в базе или модуль истории выключен.</div>';
    }
    return html;
  }

  function p0CardResultsHtml(profile) {
    var results = profile && profile.results ? profile.results : [];
    var incidents = profile && profile.incidents ? profile.incidents : [];
    var html = '<div class="p0-subhead">Последние результаты</div>';
    if (!results.length) {
      html += '<div class="p0-dim">Результатов пока нет.</div>';
    } else {
      html += '<div class="table-container" role="region" tabindex="0" aria-label="' + p0Esc(p0T('Последние результаты')) + '"><table><thead><tr>' +
        '<th scope="col">Дата</th><th scope="col">Заезд</th><th scope="col">Место</th><th scope="col">Время</th><th scope="col">Штраф</th><th scope="col">Очки</th><th scope="col">Статус</th>' +
        '</tr></thead><tbody>' + results.slice(0, 20).map(function (row) {
          var disq = p0Bool(p0Pick(row, ['disq', 'dq'], false));
          var dnf = p0Bool(p0Pick(row, ['dnf'], false));
          // Older/mixed rows can carry both flags; a DNF stays a DNF.
          var status = dnf ? 'DNF' : disq ? 'DQ' : 'Финиш';
          return '<tr>' +
            '<td class="p0-mono">' + p0Esc(p0Date(p0Pick(row, ['started_at', 'ts', 'ended_at'], null))) + '</td>' +
            '<td class="p0-mono"><span class="p0-truncate">' + p0Esc(p0Pick(row, ['race_id', 'id'], '—')) + '</span></td>' +
            '<td class="p0-mono">' + p0Esc(p0Pick(row, ['place', 'position'], '—')) + '</td>' +
            '<td class="p0-mono">' + p0Esc(p0Time(p0Pick(row, ['finish_time', 'time'], null))) + '</td>' +
            '<td class="p0-mono">' + p0Esc(p0Pick(row, ['penalty_sec', 'penalty'], 0)) + '</td>' +
            '<td class="p0-mono">' + p0Esc(p0Pick(row, ['score', 'points'], 0)) + '</td>' +
            '<td>' + p0Esc(status) + '</td>' +
            '</tr>';
        }).join('') + '</tbody></table></div>';
    }
    html += '<div class="p0-subhead">Инциденты</div>';
    if (!incidents.length) {
      html += '<div class="p0-dim">Инцидентов нет.</div>';
    } else {
      html += '<div class="table-container" role="region" tabindex="0" aria-label="' + p0Esc(p0T('Инциденты')) + '"><table><thead><tr>' +
        '<th scope="col">Время</th><th scope="col">Заезд</th><th scope="col">Тип</th><th scope="col">Деталь</th><th scope="col">Другой игрок</th>' +
        '</tr></thead><tbody data-i18n-skip>' + incidents.slice(0, 20).map(function (row) {
          var inc = p0NormIncident(row);
          return '<tr>' +
            '<td class="p0-mono">' + p0Esc(p0Date(inc.ts)) + '</td>' +
            '<td class="p0-mono"><span class="p0-truncate">' + p0Esc(inc.raceId || '—') + '</span></td>' +
            '<td><span class="p0-kind" data-kind="' + p0Esc(inc.kind) + '">' + p0Esc(p0KindLabel(inc.kind)) + '</span></td>' +
            '<td><span class="p0-truncate" title="' + p0Esc(inc.detail) + '">' + p0Esc(inc.detail || '—') + '</span></td>' +
            '<td>' + p0Esc(inc.otherName || (inc.otherPid !== '' ? 'PID ' + inc.otherPid : '—')) + '</td>' +
            '</tr>';
        }).join('') + '</tbody></table></div>';
    }
    return html;
  }

  function p0CardRender(ref, profile, moderation, players, identity, mismatchName) {
    var body = $('p0-profile-body');
    var title = $('p0-profile-title');
    if (!body) return;
    var ambiguous = !!mismatchName;
    var profilePlayer = profile && profile.player ? profile.player : null;
    var profileName = profilePlayer
      ? String(p0Pick(profilePlayer, ['name', 'player_name', 'username'], ''))
      : '';
    var historyName = String(ref.name || '');
    var name = ambiguous
      ? (historyName || 'PID ' + (ref.pid !== undefined ? ref.pid : '—'))
      : (profileName || historyName || 'PID ' + (ref.pid !== undefined ? ref.pid : '—'));
    var refBeammp = String(ref.beammp || '');
    var online = null;
    if (!ambiguous) {
      (players || []).some(function (p) {
        if (refBeammp && String(p.beammp || '') === refBeammp) { online = p; return true; }
        if (!refBeammp && ref.id !== undefined && p.id === ref.id) { online = p; return true; }
        if (!refBeammp && ref.id === undefined && profileName && p0CardNameEq(p.name, profileName)) { online = p; return true; }
        return false;
      });
    }
    var ip = String(ref.ip || (online && online.ip) || (identity && identity.ip) || '');
    var trustedBeammp = ambiguous ? '' : (refBeammp || String(online && online.beammp || ''));
    var displayBeammp = ambiguous
      ? refBeammp
      : (trustedBeammp || String(identity && identity.beammp || '') ||
         String(profilePlayer && profilePlayer.beammp || ''));
    // Ambiguous cards may only show a ban that is pinned to the explicit
    // BeamMP ID/IP they were opened with; no name-based matching.
    var matchBeammp = ambiguous ? refBeammp : displayBeammp;
    var matchName = ambiguous ? '' : name;

    var bans = moderation && Array.isArray(moderation.bans) ? moderation.bans.filter(function (e) {
      return p0CardEntryMatches(e, matchBeammp, ip, matchName);
    }) : [];
    var mutes = moderation && Array.isArray(moderation.mutes) ? moderation.mutes.filter(function (e) {
      return p0CardEntryMatches(e, matchBeammp, ip, matchName);
    }) : [];
    var whitelist = moderation && Array.isArray(moderation.whitelist) ? moderation.whitelist.filter(function (e) {
      return p0CardEntryMatches(e, matchBeammp, ip, matchName);
    }) : [];
    var note = whitelist.map(function (e) { return String(e.note || '').trim(); }).filter(Boolean)[0] || '';

    var cardPid = ref.pid !== undefined ? ref.pid
      : (profilePlayer ? p0Pick(profilePlayer, ['pid'], undefined) : undefined);
    playerCard.current = {
      ref: {
        pid: cardPid,
        name: name,
        beammp: displayBeammp,
        ip: ip,
        id: ref.id
      },
      profile: ambiguous ? null : profile, moderation: moderation, name: name,
      beammp: displayBeammp, trustedBeammp: trustedBeammp, ip: ip,
      online: ambiguous ? null : online, ambiguous: ambiguous,
      onlineId: online ? online.id : (ref.id !== undefined ? ref.id : undefined),
      bans: bans, mutes: mutes, whitelist: whitelist
    };

    if (title) title.textContent = 'Игрок: ' + name;

    var lastSeen = online ? 'Сейчас' : (profilePlayer && profilePlayer.last_seen ? p0Date(profilePlayer.last_seen) : '—');
    var flags = '';
    if (bans.length) flags += p0CardFlag('Бан', 'beammp');
    if (mutes.length) flags += p0CardFlag('Мут', 'beammp');
    if (whitelist.length) flags += p0CardFlag('Whitelist', 'beammp');
    if (!flags) flags = '<span class="p0-dim">Активных банов и мутов нет.</span>';

    var actionLock = ambiguous ? 'PID из истории относится к другому игроку'
      : (trustedBeammp ? '' : (displayBeammp
        ? 'BeamMP ID не подтверждён записью заезда'
        : 'Нет надёжного BeamMP ID'));
    var actions = [];
    actions.push(p0CardActionButton('kick', 'Кик',
      'operator', ambiguous ? actionLock : (online ? '' : 'Игрок не в сети')));
    actions.push(p0CardActionButton(mutes.length ? 'unmute' : 'mute', mutes.length ? 'Снять мут' : 'Мут',
      'operator', actionLock));
    actions.push(p0CardActionButton(bans.length ? 'unban' : 'ban', bans.length ? 'Разбанить' : 'Бан',
      'admin', actionLock));
    actions.push(p0CardActionButton(whitelist.length ? 'whitelist-remove' : 'whitelist-add',
      whitelist.length ? 'Убрать из whitelist' : 'Whitelist',
      'admin', actionLock));


    var html = '<div class="p0-card-head">' +
      '<h3 class="p0-card-name" data-i18n-skip>' + p0Esc(name) + '</h3>' +
      '<span class="p0-card-state" data-online="' + (online ? '1' : '0') + '">' +
        p0Esc(p0T(online ? 'В сети' : 'Не в сети')) + '</span>' +
      '</div>' +
      '<dl class="p0-card-facts">' +
        p0CardFact('BeamMP ID', p0Esc(displayBeammp || '—') +
          (displayBeammp && !trustedBeammp ? ' <span class="p0-dim">(по имени, не подтверждён)</span>' : '')) +
        p0CardFact('Последний вход', p0Esc(lastSeen)) +
        p0CardFact('Заметка', p0Esc(note || '—')) +
      '</dl>' +
      '<div class="p0-card-flags">' + flags + '</div>';
    if (ambiguous) {
      html += '<div class="p0-note is-warn">' +
        'PID ' + p0Esc(ref.pid !== undefined ? ref.pid : '—') + ' в истории принадлежал «' +
        p0Esc(historyName || '—') + '», но сейчас в базе это «' + p0Esc(mismatchName) +
        '». Временный PID мог достаться другому игроку: статистика не подставлена, ' +
        'быстрые действия отключены.</div>' +
        '<div class="p0-note" id="p0-card-note" role="status" aria-live="polite" hidden></div>';
    } else {
      html += p0CardProfileHtml(profile, online, bans, mutes, whitelist) +
        '<div class="p0-card-actions">' + actions.join(' ') + '</div>' +
        (trustedBeammp ? '' : '<div class="p0-note is-warn">' +
          (displayBeammp
            ? 'BeamMP ID найден по имени, но не подтверждён записью заезда: модерация отключена.'
            : 'У записи нет надёжного BeamMP ID: статистика доступна, но модерация отключена.') +
          '</div>') +
        '<div class="p0-note" id="p0-card-note" role="status" aria-live="polite" hidden></div>' +
        p0CardResultsHtml(profile);
    }
    body.innerHTML = html;
  }

  function p0CardLoad(ref, seq) {
    if (ref.uid) {
      return p0CardUidProfile(String(ref.uid)).then(function (profileData) {
        if (seq !== playerCard.seq || !playerCard.open) return;
        p0CardUidRender(ref, profileData);
      }).catch(function (err) {
        if (seq !== playerCard.seq || !playerCard.open) return;
        if (err && err.status === 401) {
          var body = $('p0-profile-body');
          if (body) body.innerHTML = '<div class="p0-note is-error">Не удалось загрузить карточку: ' + p0Esc(p0Error(err)) + '</div>';
          return;
        }
        p0CardUidErrorRender(ref, err);
      });
    }
    var pid = ref.pid;
    var profile;
    if (pid !== undefined && pid !== null && pid !== '') {
      profile = p0CardProfile(pid);
    } else {
      profile = p0CardLookup(ref.name).then(function (found) {
        return found ? p0CardProfile(found.pid) : null;
      });
    }
    return Promise.all([profile, p0CardModeration(), p0CardPlayers()]).then(function (values) {
      if (seq !== playerCard.seq || !playerCard.open) return;
      var profileData = values[0];
      var profileName = profileData && profileData.player &&
        p0Pick(profileData.player, ['name', 'player_name', 'username'], '');
      var displayName = profileName || ref.name || '';
      // History stores a temporary PID. If the profile behind that PID now
      // has another name, the pid was reused and the profile is not this player.
      var mismatchName = ref.name && profileName && !p0CardNameEq(profileName, ref.name)
        ? String(profileName) : '';
      var identity = mismatchName ? Promise.resolve(null) : p0CardIdentity(ref, displayName);
      return identity.then(function (found) {
        if (seq !== playerCard.seq || !playerCard.open) return;
        p0CardRender(ref, mismatchName ? null : profileData, values[1], values[2],
          found, mismatchName);
      });
    }).catch(function (err) {
      if (seq !== playerCard.seq) return;
      var body = $('p0-profile-body');
      if (body) body.innerHTML = '<div class="p0-note is-error">Не удалось загрузить карточку: ' + p0Esc(p0Error(err)) + '</div>';
    });
  }

  function p0OpenPlayerCard(ref, keepCache) {
    ref = ref || {};
    var modal = $('p0ProfileModal');
    var body = $('p0-profile-body');
    var title = $('p0-profile-title');
    if (!modal || !body) return null;
    if (!keepCache) playerCard.cache = {};
    if (!playerCard.open) {
      modalReturnFocus = document.activeElement;
      playerCard.moderation = live.moderation && (Date.now() - live.moderationAt) < 15000 ? live.moderation : null;
      playerCard.players = Array.isArray(live.players) && (Date.now() - live.playersAt) < 15000 ? live.players : null;
    }
    playerCard.open = true;
    if (title) {
      if (ref.uid) title.textContent = p0T('Карточка водителя по UID');
      else title.textContent = p0T('Карточка игрока');
    }
    body.innerHTML = '<div class="p0-dim">' + p0Esc(p0T('Загрузка профиля…')) + '</div>';
    p0SetModalOpen(modal, true);
    var closeBtn = $('p0-profile-close');
    if (closeBtn) closeBtn.focus();
    var seq = ++playerCard.seq;
    return p0CardLoad(ref, seq);
  }

  function p0OpenProfile(pid) {
    if (pid === '' || pid === null || pid === undefined) return null;
    return p0OpenPlayerCard({ pid: pid });
  }

  function p0OpenRaceParticipants(raceId) {
    var race = (state.history || []).filter(function (item) { return String(item.id) === String(raceId); })[0];
    if (!race) return;
    var modal = $('p0ProfileModal');
    var body = $('p0-profile-body');
    var title = $('p0-profile-title');
    if (!modal || !body) return;
    if (!playerCard.open) {
      modalReturnFocus = document.activeElement;
      playerCard.cache = {};
    }
    playerCard.open = true;
    playerCard.seq++;
    playerCard.current = { ref: { race: raceId } };
    var rows = [];
    var seen = {};
    (race.results || []).forEach(function (result) {
      var pid = p0Pick(result, ['pid', 'player_id'], '');
      var name = String(p0Pick(result, ['name', 'player_name'], ''));
      var key = pid !== '' ? 'p' + pid : 'n' + name.toLowerCase();
      if (!name || seen[key]) return;
      seen[key] = true;
      rows.push({ pid: pid, name: name, place: p0Pick(result, ['place', 'position'], null), time: p0Pick(result, ['finish_time', 'time'], null) });
    });
    (race.participantRows || []).forEach(function (participant) {
      var key = participant.pid !== '' && participant.pid !== null ? 'p' + participant.pid : 'n' + String(participant.name || '').toLowerCase();
      if (!participant.name || seen[key]) return;
      seen[key] = true;
      rows.push({ pid: participant.pid, name: participant.name, place: null, time: null });
    });
    rows.sort(function (a, b) {
      var pa = a.place === null || a.place === undefined ? 999 : Number(a.place);
      var pb = b.place === null || b.place === undefined ? 999 : Number(b.place);
      return pa - pb || a.name.localeCompare(b.name);
    });
    if (title) title.textContent = p0T('Участники заезда');
    body.innerHTML = '<div class="p0-card-head">' +
      '<h3 class="p0-card-name">' + p0Esc(p0T('Участники заезда')) + '</h3>' +
      '<span class="p0-card-state">' + p0Esc(p0Date(race.startedAt || race.endedAt)) + '</span></div>' +
      '<div class="p0-participant-list">' + (rows.length ? rows.map(function (row) {
        var place = row.place === null || row.place === undefined ? '—' : p0Esc(row.place) + '.';
        return '<div class="p0-participant-row"><span><span class="p0-dim">' + place + '</span> ' +
          p0PlayerLink(row.name, row.pid) + '</span><span class="p0-mono p0-dim">' +
          p0Esc(p0Time(row.time)) + '</span></div>';
      }).join('') : '<div class="p0-dim">' + p0Esc(p0T('Список участников пуст.')) + '</div>') + '</div>';
    p0SetModalOpen(modal, true);
    var closeBtn = $('p0-profile-close');
    if (closeBtn) closeBtn.focus();
  }

  function p0CardIdentifiers(current) {
    var payload = { name: current.name };
    if (current.trustedBeammp) payload.beammp = current.trustedBeammp;
    if (current.ip) payload.ip = current.ip;
    if (current.online && current.onlineId !== undefined && current.onlineId !== null) {
      payload.pid = current.onlineId;
    }
    return payload;
  }

  function p0CardRefreshAfterAction() {
    // Capture both the open window and the exact card so a closed card or a
    // newly opened player is never reopened/overwritten by this refresh.
    var token = playerCard.current;
    if (!token || !token.ref) return Promise.resolve();
    var seq = playerCard.seq;
    playerCard.moderation = null;
    playerCard.moderationPromise = null;
    var refresh = state.roleKnown && p0Can('operator') ? p0LiveModeration() : Promise.resolve();
    return Promise.resolve(refresh).then(function () {
      if (!playerCard.open || playerCard.seq !== seq) return;
      if (playerCard.current !== token) return;
      playerCard.moderation = live.moderation || null;
      return p0OpenPlayerCard(token.ref, true);
    });
  }

  function p0CardResetErrorMessage(err) {
    var code = err && err.data && err.data.code;
    if (code === 'player_reset_cmd_failed') return p0T('Не удалось отправить команду сброса статистики');
    if (code === 'player_reset_sync_timeout') return p0T('Сервер не подтвердил сброс статистики');
    if (code === 'player_reset_apply_failed' && err && err.data && err.data.server_partial === true) {
      return p0T('Статистика на сервере сброшена частично — повторите сброс или обновите.');
    }
    if (code === 'player_reset_apply_failed') return p0T('Сервер не смог выполнить сброс статистики');
    if (code === 'player_reset_audit_failed') {
      return p0T('Не удалось зафиксировать аудит сброса статистики');
    }
    if (code === 'player_reset_db_failed' || (err && err.data && err.data.server_reset === true)) {
      return p0T('Статистика на сервере сброшена, но панель не обновилась — повторите или обновите.');
    }
    if (err && err.status === 409) return p0T('Сброс статистики недоступен для этого игрока');
    if (err && err.status === 403) return p0T('Недостаточно прав');
    if (err && err.status === 404) return p0T('Игрок не найден');
    if (err && err.status === 400) return p0T('Некорректный UID водителя');
    if (err && err.status === 503) return p0T('Сервер временно недоступен');
    if (!err || !err.status) {
      return p0T('Нет связи с сервером. Проверьте подключение и повторите.');
    }
    return p0T('Не удалось сбросить статистику игрока');
  }

  function p0CardConfirm(options) {
    var modal = $('p0ConfirmModal');
    if (!modal || typeof modal.querySelector !== 'function') {
      if (typeof window.confirm === 'function') {
        return Promise.resolve(window.confirm((options.title || '') + '\n' + (options.text || '')));
      }
      return Promise.resolve(false);
    }
    return p0Confirm(options);
  }

  function p0CardResetStats(current, button) {
    if (!state.roleKnown || !p0Can('operator')) return Promise.resolve(null);
    if (!current || !current.ref) return Promise.resolve(null);
    if (current.ambiguous) {
      p0SetNote('p0-card-note', p0T('PID из истории относится к другому игроку — действие отменено.'), 'warn');
      return Promise.resolve(null);
    }
    var uid = String(current.ref.uid || '');
    if (!uid) return Promise.resolve(null);
    var path = '/api/p0/players/uid/' + encodeURIComponent(uid) + '/reset-stats';
    var name = String(current.name || '');
    var warning = p0T('Будут удалены миссии, заезды, рейтинг, инциденты и сезонные очки. Действие необратимо.');
    var text = name ? name + '\n' + warning : warning;
    return p0CardConfirm({
      title: p0T('Сбросить статистику?'),
      text: text,
      okLabel: p0T('Сбросить'),
      tone: 'danger'
    }).then(function (ok) {
      if (!ok) return null;
      return p0Busy(button, function () {
        if (playerCard.current !== current) {
          p0Toast(p0T('Карточка уже закрыта или открыт другой игрок.'), 'warning');
          return null;
        }
        return p0Api(path, { method: 'POST' }).then(function (result) {
          if (!result || result.success !== true || result.server_reset === false) {
            var invalid = new Error('player_reset_unconfirmed');
            invalid.data = {
              code: result && result.server_reset === false
                ? 'player_reset_sync_timeout' : 'player_reset_apply_failed'
            };
            throw invalid;
          }
          var msg = p0T('Статистика игрока сброшена');
          p0Toast(msg, 'success');
          playerCard.cache = {};
          playerCard.lookup = null;
          playerCard.lookupAt = 0;
          var token = current;
          if (!playerCard.open || playerCard.current !== token) return null;
          var reload = p0OpenPlayerCard(token.ref, true);
          return Promise.resolve(reload).then(function () {
            if (playerCard.open) {
              p0SetNote('p0-card-note', msg, 'ok');
            }
            return result;
          });
        }).catch(function (err) {
          var msg = p0CardResetErrorMessage(err);
          var partial = !!(err && err.data &&
            (err.data.server_reset === true || err.data.server_partial === true));
          p0SetNote('p0-card-note', msg, partial ? 'warn' : 'error');
          p0Toast(msg, partial ? 'warning' : 'error');
        });
      });
    });
  }

  function p0CardAction(action, button) {
    var current = playerCard.current;
    if (!current || !current.ref) return;
    var operator = state.roleKnown && p0Can('operator');
    var admin = state.roleKnown && state.role === 'admin';
    if ((action === 'kick' || action === 'mute' || action === 'unmute') && !operator) return;
    if (current.ambiguous) {
      p0SetNote('p0-card-note', p0T('PID из истории относится к другому игроку — действие отменено.'), 'warn');
      return;
    }
    if (action === 'reset-stats') {
      if (!operator) return;
      return p0CardResetStats(current, button);
    }
    if (action === 'kick' && !current.online) {
      p0SetNote('p0-card-note', p0T('Игрок не в сети — кик недоступен.'), 'warn');
      return;
    }
    if (action !== 'kick' && !current.trustedBeammp) {
      p0SetNote('p0-card-note', p0T('Нет надёжного BeamMP ID — действие недоступно.'), 'warn');
      return;
    }
    if ((action === 'ban' || action === 'unban' || action.indexOf('whitelist') === 0) && !admin) return;
    var payload = p0CardIdentifiers(current);
    var path = '/api/moderation/' + action;
    var summary = '';

    function send(nextPayload, pathOverride) {
      return p0Busy(button, function () {
        if (playerCard.current !== current) {
          p0Toast(p0T('Карточка уже закрыта или открыт другой игрок.'), 'warning');
          return;
        }
        return p0CardFreshPlayers().then(function (players) {
          if (playerCard.current !== current) {
            p0Toast(p0T('Карточка уже закрыта или открыт другой игрок.'), 'warning');
            return;
          }
          var target = p0CardActionTarget(current, players, action);
          if (!target.ok) {
            p0SetNote('p0-card-note', p0T(target.reason), 'warn');
            p0Toast(target.reason, 'warning');
            return;
          }
          var body = Object.assign({}, nextPayload, target.payload);
          if (!Object.prototype.hasOwnProperty.call(target.payload, 'pid')) {
            // Never carry a stale runtime pid into an offline moderation call.
            delete body.pid;
          }
          return p0Api(pathOverride || path, p0JsonBody(body)).then(function (result) {
            var hint = result && result.evasion
              ? p0T('Возможные совпадения:') + ' ' + (result.related || []).map(function (e) { return e.name || e.beammp || '—'; }).join(', ')
              : p0T('Действие выполнено.');
            p0Toast(hint, result && result.evasion ? 'warning' : 'success');
            if (action === 'kick') p0CardInvalidatePlayers();
            return p0CardRefreshAfterAction();
          }).catch(function (err) {
            var code = err && err.data && err.data.code;
            var message = code === 'rate_limited' || err.status === 429
              ? p0T('Слишком много запросов. Попробуйте позже.')
              : p0Error(err);
            p0SetNote('p0-card-note', p0T('Ошибка модерации') + ': ' + message, 'error');
            p0Toast(message, 'error');
          });
        });
      });
    }

    var minutesError = p0T('Укажите целое число минут от 0 до 52560000.');
    function validMinutes(value) {
      if (!/^\d+$/.test(String(value || '')) || Number(value) > 52560000) return minutesError;
      return '';
    }

    if (action === 'kick') {
      p0Prompt({
        title: p0T('Кикнуть игрока?'),
        text: current.name + ' ' + p0T('будет отключён от сервера.'),
        label: p0T('Причина кика (необязательно):'),
        required: false,
        okLabel: p0T('Кикнуть'),
        tone: 'danger'
      }).then(function (reason) {
        if (reason === null) return;
        payload.reason = String(reason || '');
        return send(payload);
      });
      return;
    }
    if (action === 'mute') {
      p0Prompt({
        title: p0T('Замутить игрока?'),
        text: current.name,
        label: p0T('Минуты мута (0 — навсегда):'),
        value: '60',
        inputMode: 'numeric',
        extraLabel: p0T('Причина мута (необязательно):'),
        okLabel: p0T('Замутить'),
        tone: 'primary',
        validate: validMinutes
      }).then(function (values) {
        if (!values) return;
        payload.minutes = Number(values.value);
        payload.reason = values.extra || '';
        return send(payload);
      });
      return;
    }
    if (action === 'ban') {
      p0Prompt({
        title: p0T('Забанить игрока?'),
        text: current.name,
        label: p0T('Срок бана в минутах (0 — навсегда):'),
        value: '1440',
        inputMode: 'numeric',
        extraLabel: p0T('Причина бана (необязательно):'),
        okLabel: p0T('Забанить'),
        tone: 'danger',
        validate: validMinutes
      }).then(function (values) {
        if (!values) return;
        payload.minutes = Number(values.value);
        payload.reason = values.extra || '';
        return send(payload);
      });
      return;
    }
    if (action === 'unmute' || action === 'unban') {
      summary = action === 'unmute' ? p0T('Снять мут?') : p0T('Снять бан?');
    } else if (action === 'whitelist-add' || action === 'whitelist-remove') {
      payload.action = action === 'whitelist-add' ? 'add' : 'remove';
      path = '/api/moderation/whitelist';
      summary = action === 'whitelist-add' ? p0T('Добавить в whitelist?') : p0T('Убрать из whitelist?');
    }

    var confirmText = summary +
      (action === 'unban' && current.bans.length ? ' · ' + p0T('Записей:') + ' ' + current.bans.length : '') +
      (action === 'unmute' && current.mutes.length ? ' · ' + p0T('Записей:') + ' ' + current.mutes.length : '');
    p0Confirm({
      title: p0T('Подтверждение'),
      text: confirmText,
      okLabel: p0T('Подтвердить'),
      tone: action === 'whitelist-remove' ? 'danger' : 'primary'
    }).then(function (ok) {
      if (ok) send(payload, path);
    });
  }

  function p0CloseProfile() {
    playerCard.open = false;
    playerCard.seq++;
    playerCard.cache = {};
    playerCard.moderation = null;
    playerCard.moderationPromise = null;
    playerCard.players = null;
    playerCard.playersPromise = null;
    playerCard.current = null;
    var modal = $('p0ProfileModal');
    if (modal) p0SetModalOpen(modal, false);
    if (modalReturnFocus && document.contains(modalReturnFocus)) {
      modalReturnFocus.focus();
      modalReturnFocus = null;
    }
  }

  /* --------------------------------------------------------------- confirm */

  function p0Focusable(root) {
    if (!root) return [];
    var nodes = root.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])');
    return Array.prototype.filter.call(nodes, function (el) {
      return !el.hidden && (el.offsetWidth > 0 || el.offsetHeight > 0 || el === document.activeElement);
    });
  }

  // Everything behind the dialog stops taking pointer and keyboard input.
  function p0InertBackground(modal) {
    p0RestoreBackground();
    var node = modal;
    while (node && node !== document.body && node.parentElement) {
      var siblings = node.parentElement.children;
      for (var i = 0; i < siblings.length; i++) {
        var el = siblings[i];
        if (el === node || el.nodeType !== 1) continue;
        if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE' || el.tagName === 'LINK') continue;
        if (el.inert) continue;
        el.inert = true;
        confirmInert.push(el);
      }
      node = node.parentElement;
    }
  }

  function p0RestoreBackground() {
    for (var i = 0; i < confirmInert.length; i++) confirmInert[i].inert = false;
    confirmInert = [];
  }

  function p0Confirm(options) {
    return new Promise(function (resolve) {
      var modal = $('p0ConfirmModal');
      if (!modal) { resolve(false); return; }
      var title = $('p0-confirm-title');
      var text = $('p0-confirm-text');
      var ok = $('p0-confirm-ok');
      var cancel = $('p0-confirm-cancel');
      if (confirmResolver) { var previous = confirmResolver; confirmResolver = null; previous(false); }
      options = options || {};
      if (title) title.textContent = options.title || p0T('Подтверждение');
      if (text) text.textContent = options.text || '';
      var danger = options.tone === 'danger';
      if (ok) {
        ok.textContent = options.okLabel || p0T('Подтвердить');
        ok.className = 'btn btn-sm ' + (danger ? 'btn-danger-ghost' : 'btn-primary');
      }
      var card = modal.querySelector('.modal-card');
      if (card) {
        card.setAttribute('role', danger ? 'alertdialog' : 'dialog');
      }
      if (!p0ModalIsOpen(modal)) confirmReturnFocus = document.activeElement;
      p0SetModalOpen(modal, true);
      p0InertBackground(modal);
      // Safe default: the destructive action never receives focus on open.
      if (cancel) cancel.focus();
      else if (ok) ok.focus();
      confirmResolver = resolve;
    });
  }

  var promptResolver = null;
  var promptReturnFocus = null;
  var promptOptions = null;
  var missionsModModal = { model: '', key: '', returnFocus: null };
  function p0Prompt(options) {
    return new Promise(function (resolve) {
      var modal = $('p0PromptModal');
      if (!modal) {
        var fallback = window.prompt((options && options.title) || '', (options && options.value) || '');
        resolve(fallback === null ? null : fallback);
        return;
      }
      if (promptResolver) { var previous = promptResolver; promptResolver = null; previous(null); }
      options = options || {};
      promptOptions = options;
      var title = $('p0-prompt-title');
      var text = $('p0-prompt-text');
      var label = $('p0-prompt-label');
      var input = $('p0-prompt-input');
      var extraWrap = $('p0-prompt-extra-wrap');
      var extraLabel = $('p0-prompt-extra-label');
      var extraInput = $('p0-prompt-extra');
      var error = $('p0-prompt-error');
      var ok = $('p0-prompt-ok');
      var cancel = $('p0-prompt-cancel');
      var tools = $('p0-prompt-password-tools');
      var reveal = $('p0-prompt-reveal');
      var isPassword = options.inputType === 'password';
      var hasExtra = !!options.extraLabel;
      if (title) title.textContent = options.title || p0T('Ввод');
      if (text) {
        text.textContent = options.text || '';
        text.hidden = !options.text;
      }
      if (label) label.textContent = options.label || p0T('Значение');
      if (input) {
        input.type = isPassword ? 'password' : 'text';
        input.value = options.value !== undefined && options.value !== null ? String(options.value) : '';
        input.placeholder = options.placeholder || '';
        input.setAttribute('aria-label', options.label || p0T('Значение'));
        input.removeAttribute('aria-invalid');
        if (options.inputMode) input.setAttribute('inputmode', options.inputMode);
        else input.removeAttribute('inputmode');
        if (options.maxLength > 0) input.maxLength = options.maxLength; else input.removeAttribute('maxlength');
      }
      if (extraWrap) extraWrap.hidden = !hasExtra;
      if (extraLabel) extraLabel.textContent = hasExtra ? options.extraLabel : '';
      if (extraInput) {
        extraInput.value = hasExtra && options.extraValue !== undefined && options.extraValue !== null
          ? String(options.extraValue) : '';
        extraInput.placeholder = hasExtra ? (options.extraPlaceholder || '') : '';
        extraInput.setAttribute('aria-label', hasExtra ? options.extraLabel : '');
        if (options.extraMaxLength > 0) extraInput.maxLength = options.extraMaxLength;
        else extraInput.removeAttribute('maxlength');
      }
      if (error) { error.textContent = ''; error.hidden = true; }
      if (input && error) p0LinkFieldError(input, error, false);
      if (ok) {
        ok.textContent = options.okLabel || p0T('Подтвердить');
        ok.className = 'btn btn-sm ' + (options.tone === 'danger' ? 'btn-danger-ghost' : 'btn-primary');
      }
      if (tools) tools.hidden = !isPassword;
      if (reveal) {
        reveal.textContent = p0T('Показать пароль');
        reveal.setAttribute('aria-pressed', 'false');
      }
      promptReturnFocus = document.activeElement;
      p0SetModalOpen(modal, true);
      p0InertBackground(modal);
      promptResolver = resolve;
      if (input) {
        input.focus();
        if (input.select) input.select();
      } else if (cancel) cancel.focus();
    });
  }

  function p0ClosePrompt(result) {
    var modal = $('p0PromptModal');
    var input = $('p0-prompt-input');
    var extraInput = $('p0-prompt-extra');
    var error = $('p0-prompt-error');
    if (result === true) {
      var value = input ? input.value : '';
      var options = promptOptions || {};
      if (options.trim !== false) value = value.trim();
      var message = '';
      if (options.required !== false && !value && !(options.allowEmptyZero && value === '0')) {
        message = options.errorMessage || p0T('Укажите значение');
      } else if (options.minLength && value.length < options.minLength) {
        message = options.minLengthMessage || p0T('Слишком короткое значение');
      } else if (typeof options.validate === 'function') {
        message = options.validate(value) || '';
      }
      if (message) {
        if (error) { error.textContent = message; error.hidden = false; }
        if (input && error) p0LinkFieldError(input, error, true);
        else if (input) input.setAttribute('aria-invalid', 'true');
        if (input) input.focus();
        return;
      }
      result = options.extraLabel
        ? { value: value, extra: extraInput ? String(extraInput.value || '').trim() : '' }
        : value;
    } else {
      result = null;
    }
    if (modal) p0SetModalOpen(modal, false);
    if (input) {
      input.type = 'text';
      if (error) p0LinkFieldError(input, error, false);
      else input.removeAttribute('aria-invalid');
    }
    if (error) { error.textContent = ''; error.hidden = true; }
    if (extraInput) extraInput.removeAttribute('aria-invalid');
    p0RestoreBackground();
    var returnTo = promptReturnFocus;
    promptReturnFocus = null;
    promptOptions = null;
    if (returnTo && document.contains(returnTo) && typeof returnTo.focus === 'function') returnTo.focus();
    var resolver = promptResolver;
    promptResolver = null;
    if (resolver) resolver(result);
  }

  function p0CloseConfirm(result) {
    var modal = $('p0ConfirmModal');
    if (modal) p0SetModalOpen(modal, false);
    p0RestoreBackground();
    var returnTo = confirmReturnFocus;
    confirmReturnFocus = null;
    if (returnTo && document.contains(returnTo) && typeof returnTo.focus === 'function') returnTo.focus();
    var resolver = confirmResolver;
    confirmResolver = null;
    if (resolver) resolver(!!result);
  }

  /* --------------------------------------------------------------- actions */

  function p0CreateSeason(form) {
    if (!p0Can('operator')) { p0Toast('Недостаточно прав: нужна роль operator', 'error'); return Promise.resolve(); }
    var nameEl = $('p0-season-name');
    var startEl = $('p0-season-start');
    var endEl = $('p0-season-end');
    var name = (nameEl && nameEl.value || '').trim();
    if (!name) { p0Toast('Укажите название сезона', 'warning'); return Promise.resolve(); }
    var payload = { name: name };
    if (startEl && startEl.value) {
      var startMs = Date.parse(startEl.value + 'T00:00:00');
      if (!isNaN(startMs)) payload.starts_at = Math.floor(startMs / 1000);
    }
    if (endEl && endEl.value) {
      var endMs = Date.parse(endEl.value + 'T23:59:59');
      if (!isNaN(endMs)) payload.ends_at = Math.floor(endMs / 1000);
    }
    var submit = form ? form.querySelector('button[type="submit"]') : null;
    return p0Busy(submit, function () {
      return p0Api('/api/p0/seasons', p0JsonBody(payload)).then(function () {
        p0Toast('Сезон создан', 'success');
        if (form) {
          form.reset();
          form.hidden = true;
        }
        return p0LoadSeasons();
      }).catch(function (err) {
        p0Fail('p0-season-note', err, 'Создание сезона', true);
      });
    });
  }

  function p0ActivateSeason(button) {
    if (!state.seasonId) { p0Toast('Сначала выберите сезон', 'warning'); return Promise.resolve(); }
    if (!p0Can('operator')) { p0Toast('Недостаточно прав: нужна роль operator', 'error'); return Promise.resolve(); }
    return p0Busy(button, function () {
      return p0Api('/api/p0/seasons/' + encodeURIComponent(state.seasonId) + '/activate', p0JsonBody({}))
        .then(function () {
          p0Toast('Сезон активирован', 'success');
          return p0LoadSeasons();
        }).catch(function (err) {
          p0Fail('p0-season-note', err, 'Активация сезона', true);
        });
    }).then(function () {
      // p0Busy restores the previous disabled flag; the season state owns it.
      p0SyncSeasonActivate();
    });
  }

  function p0CreateBackup(button) {
    if (!p0Can('operator')) { p0Toast('Недостаточно прав: нужна роль operator', 'error'); return Promise.resolve(); }
    return p0Busy(button, function () {
      return p0Api('/api/p0/backups/run', Object.assign(p0JsonBody({}), { timeout: 60000 }))
        .then(function (data) {
          var created = data && data.backup && typeof data.backup === 'object' ? data.backup : (data || {});
          var name = p0Pick(created, ['name', 'filename'], '');
          p0Toast('Бэкап создан' + (name ? ': ' + name : ''), 'success');
          return p0LoadBackups();
        }).catch(function (err) {
          p0Fail('p0-backups-note', err, 'Создание бэкапа', true);
        });
    });
  }

  function p0RestoreBackup(name, button) {
    if (!p0Can('admin')) { p0Toast('Восстановление доступно только admin', 'error'); return Promise.resolve(); }
    return p0Confirm({
      title: 'Восстановить бэкап?',
      text: 'Файлы из «' + name + '» будут записаны поверх текущих. Сервер может потребовать перезапуска.',
      okLabel: 'Восстановить'
    }).then(function (ok) {
      if (!ok) return null;
      return p0Busy(button, function () {
        return p0Api('/api/p0/backups/restore', Object.assign(p0JsonBody({ name: name }), { timeout: 60000 }))
          .then(function (data) {
            p0Toast((data && data.message) || 'Бэкап восстановлен', 'success');
            return p0LoadBackups();
          }).catch(function (err) {
            p0Fail('p0-backups-note', err, 'Восстановление', true);
          });
      });
    });
  }

  function p0DeleteBackup(name, button) {
    if (!p0Can('operator')) { p0Toast('Недостаточно прав: нужна роль operator', 'error'); return Promise.resolve(); }
    return p0Confirm({
      title: 'Удалить бэкап?',
      text: 'Файл «' + name + '» будет удалён без возможности отката.',
      okLabel: 'Удалить'
    }).then(function (ok) {
      if (!ok) return null;
      return p0Busy(button, function () {
        return p0Api('/api/p0/backups/' + encodeURIComponent(name), { method: 'DELETE' })
          .then(function () {
            p0Toast('Бэкап удалён', 'success');
            return p0LoadBackups();
          }).catch(function (err) {
            p0Fail('p0-backups-note', err, 'Удаление бэкапа', true);
          });
      });
    });
  }

  function p0CreateSchedule(form) {
    if (!p0Can('operator')) { p0Toast('Недостаточно прав: нужна роль operator', 'error'); return Promise.resolve(); }
    var actionEl = $('p0-schedule-action');
    var minutesEl = $('p0-schedule-minutes');
    var action = actionEl ? actionEl.value : 'backup';
    var minutes = p0Num(minutesEl ? minutesEl.value : 0, 0);
    if (action !== 'restart' && action !== 'backup') {
      p0Toast('Поддерживаются только restart и backup', 'warning');
      return Promise.resolve();
    }
    if (!isFinite(minutes) || minutes < 1 || minutes > 525600) {
      p0Toast('Интервал: от 1 до 525600 минут', 'warning');
      return Promise.resolve();
    }
    var minutesInt = Math.round(minutes);
    var submit = form ? form.querySelector('button[type="submit"]') : null;
    return p0Busy(submit, function () {
      // p0_backend expects {name, action, interval_seconds}.
      return p0Api('/api/p0/schedules', p0JsonBody({
        name: (action === 'backup' ? 'Бэкап' : 'Перезапуск') + ' каждые ' + minutesInt + ' мин',
        action: action,
        interval_seconds: minutesInt * 60
      }))
        .then(function () {
          p0Toast('Расписание создано', 'success');
          if (form) form.reset();
          return p0LoadSchedules();
        }).catch(function (err) {
          p0Fail('p0-schedules-note', err, 'Создание расписания', true);
        });
    });
  }

  function p0DeleteSchedule(id, button) {
    if (!p0Can('operator')) { p0Toast('Недостаточно прав: нужна роль operator', 'error'); return Promise.resolve(); }
    return p0Confirm({
      title: 'Удалить расписание?',
      text: 'Задача #' + id + ' больше не будет запускаться.',
      okLabel: 'Удалить'
    }).then(function (ok) {
      if (!ok) return null;
      return p0Busy(button, function () {
        return p0Api('/api/p0/schedules/' + encodeURIComponent(id), { method: 'DELETE' })
          .then(function () {
            p0Toast('Расписание удалено', 'success');
            return p0LoadSchedules();
          }).catch(function (err) {
            p0Fail('p0-schedules-note', err, 'Удаление расписания', true);
          });
      });
    });
  }

  function p0SaveRole(user, button) {
    if (!p0Can('admin')) { p0Toast('Изменять роли может только admin', 'error'); return Promise.resolve(); }
    var row = button ? button.closest('tr') : null;
    var select = row ? row.querySelector('[data-p0-role-user]') : null;
    var role = select ? select.value : '';
    if (!user || ACTIVE_ROLES.indexOf(role) < 0) {
      p0Toast('Выберите роль из списка', 'warning');
      return Promise.resolve();
    }
    return p0Busy(button, function () {
      return p0Api('/api/p0/rbac', p0JsonBody({ user: user, role: role }))
        .then(function () {
          p0Toast('Роль обновлена: ' + user + ' → ' + role, 'success');
          return p0LoadRbac();
        }).catch(function (err) {
          p0Fail('p0-rbac-note', err, 'Смена роли', true);
        });
    });
  }

  function p0RefreshMods(button) {
    if (!p0Can('operator')) { p0Toast('Недостаточно прав: нужна роль operator', 'error'); return Promise.resolve(); }
    return p0Busy(button, function () {
      return p0Api('/api/p0/mods/refresh', Object.assign(p0JsonBody({}), { timeout: 60000 }))
        .then(function (data) {
          var count = p0Array(data, ['mods', 'manifest', 'files']).length;
          p0Toast('Манифест пересчитан' + (count ? ': ' + count + ' модов' : ''), 'success');
          return p0LoadMods();
        }).catch(function (err) {
          p0Fail('p0-mods-note', err, 'Пересчёт манифеста', true);
        });
    });
  }

  /* ---------------------------------------------------------------- events */

  function p0SyncBrandLogoFilename() {
    var input = $('p0-brand-logo-file');
    var label = $('p0-brand-logo-filename');
    if (!input || !label) return;
    var file = input.files && input.files[0];
    label.textContent = file ? file.name : p0T('Файл не выбран');
  }

  function p0BindEvents() {
    var brandLogoFile = $('p0-brand-logo-file');
    if (brandLogoFile) brandLogoFile.addEventListener('change', p0SyncBrandLogoFilename);
    var brandLogoStatus = $('p0-brand-logo-status');
    if (brandLogoStatus && window.MutationObserver) {
      new MutationObserver(p0SyncBrandLogoFilename).observe(brandLogoStatus, {
        attributes: true, characterData: true, childList: true, subtree: true
      });
    }
    p0SyncBrandLogoFilename();
    var gameAdminsForm = $('p0-game-admins-form');
    if (gameAdminsForm) gameAdminsForm.addEventListener('submit', function (event) {
      event.preventDefault();
      p0ChangeGameAdmin(gameAdminsForm.elements.id.value, gameAdminsForm.querySelector('button'), false);
    });
    var gameAdminsList = $('p0-game-admins-list');
    if (gameAdminsList) gameAdminsList.addEventListener('click', function (event) {
      var button = event.target.closest('[data-game-admin-id]');
      if (!button) return;
      var gameAdminId = button.dataset.gameAdminId;
      p0Confirm({
        title: p0T('Удалить BeamMP ID из списка?'),
        text: p0T('Удалить BeamMP ID из списка?'),
        okLabel: p0T('Удалить'),
        tone: 'danger'
      }).then(function (ok) {
        if (ok) p0ChangeGameAdmin(gameAdminId, button, true);
      });
    });
    var gameAdminsOnline = $('p0-game-admins-add-online');
    if (gameAdminsOnline) gameAdminsOnline.addEventListener('click', function () {
      p0ChangeGameAdmin($('p0-game-admins-online').value, gameAdminsOnline, false);
    });
    var usersForm = $('p0-users-form');
    if (usersForm) usersForm.addEventListener('submit', function (event) {
      event.preventDefault();
      if (!state.roleKnown || !p0Can('admin')) return;
      var button = usersForm.querySelector('button');
      p0Busy(button, function () { return p0MutateUser('/api/p0/users', p0JsonBody({ username: usersForm.elements.username.value, password: usersForm.elements.password.value, role: usersForm.elements.role.value }), function () { usersForm.reset(); }); });
    });
    var usersList = $('p0-users-list');
    function userAction(event) {
      var control = event.target.closest('[data-user-action]');
      if (!control || !state.roleKnown || !p0Can('admin')) return;
      var action = control.dataset.userAction;
      if ((event.type === 'change') !== (action === 'role')) return;
      var row = control.closest('[data-user-index]'), user = row && state.users[Number(row.dataset.userIndex)];
      if (!user || user.type !== 'local') return;
      var body = {}, options;
      if (action === 'role') body.role = control.value;
      if (action === 'enabled') body.enabled = !user.enabled;
      if (action === 'password') {
        p0Prompt({
          title: p0T('Сменить пароль'),
          label: p0T('Новый пароль (не менее 8 символов):'),
          inputType: 'password',
          minLength: 8,
          okLabel: p0T('Сохранить'),
          minLengthMessage: p0T('Пароль должен содержать не менее 8 символов.')
        }).then(function (password) {
          if (password === null) return;
          p0Busy(control, function () {
            return p0MutateUser('/api/p0/users/' + encodeURIComponent(user.username), p0JsonBody({ password: password }));
          });
        });
        return;
      }
      if (action === 'delete') {
        p0Confirm({
          title: p0T('Удалить пользователя?'),
          text: p0T('Удалить пользователя?') + ' ' + user.username,
          okLabel: p0T('Удалить'),
          tone: 'danger'
        }).then(function (ok) {
          if (!ok) return;
          p0Busy(control, function () {
            return p0MutateUser('/api/p0/users/' + encodeURIComponent(user.username), { method: 'DELETE' });
          });
        });
        return;
      }
      options = p0JsonBody(body); options.method = 'PATCH';
      p0Busy(control, function () { return p0MutateUser('/api/p0/users/' + encodeURIComponent(user.username), options); });
    }
    if (usersList) { usersList.addEventListener('click', userAction); usersList.addEventListener('change', userAction); }
    var systemRefresh = $('p0-system-refresh');
    if (systemRefresh) systemRefresh.addEventListener('click', p0OnShowSystem);
    var season = $('p0-season-select');
    if (season) {
      season.addEventListener('change', function () {
        state.seasonId = season.value;
        p0RenderSeasonSelect();
        p0LoadLeaderboard();
      });
    }

    var seasonNew = $('p0-season-new');
    if (seasonNew) {
      seasonNew.addEventListener('click', function () {
        var form = $('p0-season-form');
        if (!form) return;
        form.hidden = !form.hidden;
        if (!form.hidden) {
          var nameEl = $('p0-season-name');
          if (nameEl) nameEl.focus();
        }
      });
    }

    var seasonForm = $('p0-season-form');
    if (seasonForm) {
      seasonForm.addEventListener('submit', function (event) {
        event.preventDefault();
        p0CreateSeason(seasonForm);
      });
    }

    var seasonCancel = $('p0-season-cancel');
    if (seasonCancel) {
      seasonCancel.addEventListener('click', function () {
        var form = $('p0-season-form');
        if (form) {
          form.reset();
          form.hidden = true;
        }
      });
    }

    var seasonActivate = $('p0-season-activate');
    if (seasonActivate) {
      seasonActivate.addEventListener('click', function () { p0ActivateSeason(seasonActivate); });
    }

    var historySuspicious = $('p0-history-suspicious');
    if (historySuspicious) historySuspicious.addEventListener('change', p0RenderHistory);
    var historyLimit = $('p0-history-limit');
    if (historyLimit) {
      historyLimit.addEventListener('change', function () {
        state.historyLimit = p0Num(historyLimit.value, 50);
        p0LoadHistory();
      });
    }

    var historyRefresh = $('p0-history-refresh');
    if (historyRefresh) {
      historyRefresh.addEventListener('click', function () { p0LoadHistory(); });
    }

    var missionsRefresh = $('p0-missions-refresh');
    if (missionsRefresh) {
      missionsRefresh.addEventListener('click', function () { p0LoadMissions(); });
    }
    var missionsConfigRefresh = $('p0-missions-config-refresh');
    if (missionsConfigRefresh) {
      missionsConfigRefresh.addEventListener('click', function () { p0LoadMissionsConfig(); });
      missionsConfigRefresh.addEventListener('click', function () { p0LoadMissionPresets(); });
    }
    var busRoutesRefresh = $('p0-bus-routes-refresh');
    if (busRoutesRefresh) {
      busRoutesRefresh.addEventListener('click', function () { p0LoadBusRoutes(); });
    }
    var busRoutesClear = $('p0-bus-routes-clear');
    if (busRoutesClear) {
      busRoutesClear.addEventListener('click', function () { p0ClearBusRoutes(busRoutesClear); });
    }
    var missionsSettingsPane = $('pane-mission-settings');
    if (missionsSettingsPane) {
      missionsSettingsPane.addEventListener('input', p0OnMissionsConfigInput);
      missionsSettingsPane.addEventListener('change', p0OnMissionsConfigInput);
    }
    window.addEventListener('beforeunload', function (event) {
      if (!state.missionsConfigDirty) return;
      event.preventDefault();
      event.returnValue = '';
      return '';
    });

    var analyticsDays = $('p0-analytics-days');
    if (analyticsDays) {
      analyticsDays.addEventListener('change', function () {
        state.analyticsDays = Number(analyticsDays.value) || 30;
        p0RequestAnalytics();
      });
    }
    var analyticsRefresh = $('p0-analytics-refresh');
    if (analyticsRefresh) analyticsRefresh.addEventListener('click', p0RequestAnalytics);

    var playersRefresh = $('p0-players-refresh');
    if (playersRefresh) {
      playersRefresh.addEventListener('click', function () { p0LoadPlayers(); });
    }

    var incidentRace = $('p0-incident-race');
    if (incidentRace) {
      incidentRace.addEventListener('change', function () {
        state.incidentRaceId = incidentRace.value;
        state.timelineRaceId = incidentRace.value;
        p0LoadIncidents();
        p0LoadTimeline();
      });
    }

    var incidentPlayer = $('p0-incident-player');
    if (incidentPlayer) {
      incidentPlayer.addEventListener('input', function () {
        state.incidentPlayer = incidentPlayer.value;
        p0RenderIncidents();
      });
    }

    var incidentKind = $('p0-incident-kind');
    if (incidentKind) {
      incidentKind.addEventListener('change', function () {
        state.incidentKind = incidentKind.value;
        p0RenderIncidents();
      });
    }

    var incidentRefresh = $('p0-incident-refresh');
    if (incidentRefresh) {
      incidentRefresh.addEventListener('click', function () { p0LoadIncidents(); p0LoadTimeline(); });
    }
    $('p0-incident-feed').addEventListener('click', function () { p0IncidentMode(false); });
    $('p0-incident-table-mode').addEventListener('click', function () { p0IncidentMode(true); });

    var timelineRace = $('p0-timeline-race');
    if (timelineRace) timelineRace.addEventListener('change', function () {
      state.timelineRaceId = timelineRace.value;
      p0LoadTimeline();
    });
    var timelineRefresh = $('p0-timeline-refresh');
    if (timelineRefresh) timelineRefresh.addEventListener('click', p0LoadTimeline);

    var calendarForm = $('p0-calendar-form');
    if (calendarForm) calendarForm.addEventListener('submit', function (event) {
      event.preventDefault();
      p0CreateCalendarEvent(calendarForm);
    });
    var calendarRefresh = $('p0-calendar-refresh');
    if (calendarRefresh) calendarRefresh.addEventListener('click', p0LoadCalendar);

    var modsRefresh = $('p0-mods-refresh');
    if (modsRefresh) {
      modsRefresh.addEventListener('click', function () { p0RefreshMods(modsRefresh); });
    }

    var crashRefresh = $('p0-crash-refresh');
    if (crashRefresh) crashRefresh.addEventListener('click', p0LoadCrashDiagnostics);
    var crashScan = $('p0-crash-scan');
    if (crashScan) crashScan.addEventListener('click', function () { p0ScanCrashDiagnostics(crashScan); });
    var bundleRefresh = $('p0-bundle-refresh');
    if (bundleRefresh) bundleRefresh.addEventListener('click', p0LoadBundle);
    var bundleSnapshot = $('p0-bundle-snapshot');
    if (bundleSnapshot) bundleSnapshot.addEventListener('click', function () { p0CreateBundleSnapshot(bundleSnapshot); });
    var integrityRefresh = $('p0-integrity-refresh');
    if (integrityRefresh) integrityRefresh.addEventListener('click', p0LoadIntegrity);
    var integrityBaseline = $('p0-integrity-baseline');
    if (integrityBaseline) integrityBaseline.addEventListener('click', function () { p0SetIntegrityBaseline(integrityBaseline); });

    var backupsRefresh = $('p0-backups-refresh');
    if (backupsRefresh) {
      backupsRefresh.addEventListener('click', function () { p0LoadBackups(); });
    }

    var backupsRun = $('p0-backups-run');
    if (backupsRun) {
      backupsRun.addEventListener('click', function () { p0CreateBackup(backupsRun); });
    }

    var scheduleForm = $('p0-schedule-form');
    if (scheduleForm) {
      scheduleForm.addEventListener('submit', function (event) {
        event.preventDefault();
        p0CreateSchedule(scheduleForm);
      });
    }

    var schedulesRefresh = $('p0-schedules-refresh');
    if (schedulesRefresh) {
      schedulesRefresh.addEventListener('click', function () { p0LoadSchedules(); });
    }

    var rbacRefresh = $('p0-rbac-refresh');
    if (rbacRefresh) {
      rbacRefresh.addEventListener('click', function () { p0LoadRbac(); });
    }

    var auditRefresh = $('p0-audit-refresh');
    if (auditRefresh) {
      auditRefresh.addEventListener('click', function () { p0LoadAudit(); });
    }

    var modulesRefresh = $('p0-modules-refresh');
    if (modulesRefresh) modulesRefresh.addEventListener('click', p0LoadModules);
    var moduleBulkAll = $('p0-modules-select-all');
    if (moduleBulkAll) moduleBulkAll.addEventListener('change', function () {
      document.querySelectorAll('[data-module-select]').forEach(function (checkbox) { checkbox.checked = moduleBulkAll.checked; });
      p0UpdateModuleSelection();
    });
    var modulesBody = $('p0-modules-body');
    if (modulesBody) modulesBody.addEventListener('change', function (event) {
      if (event.target && event.target.matches('[data-module-select]')) p0UpdateModuleSelection();
    });
    var enableSelected = $('p0-modules-enable-selected');
    if (enableSelected) enableSelected.addEventListener('click', function () {
      var ids = Array.from(document.querySelectorAll('[data-module-select]:checked')).map(function (item) { return item.getAttribute('data-module-select'); });
      if (ids.length) p0ModuleChange(ids, 'enable', enableSelected);
    });
    var disableSelected = $('p0-modules-disable-selected');
    if (disableSelected) disableSelected.addEventListener('click', function () {
      var ids = Array.from(document.querySelectorAll('[data-module-select]:checked')).map(function (item) { return item.getAttribute('data-module-select'); });
      if (ids.length) p0ModuleChange(ids, 'disable', disableSelected);
    });
    var presetSave = $('p0-modules-preset-save');
    if (presetSave) presetSave.addEventListener('click', function () {
      if (!state.roleKnown || state.role !== 'admin') return;
      var name = ($('p0-modules-preset-name').value || '').trim();
      if (!name) { p0SetNote('p0-modules-presets-note', 'Укажите имя пресета.', 'warn'); return; }
      var flags = {};
      state.modules.forEach(function (module) {
        if (module.optional === true && module.id === 'powerups') flags[module.id] = !!module.enabled;
      });
      p0Busy(presetSave, function () {
        return p0Api('/api/p0/modules/presets', p0JsonBody({ name: name, flags: flags })).then(function () {
          p0SetNote('p0-modules-presets-note', 'Пресет сохранён.', 'ok');
          return p0LoadModulePresets();
        }).catch(function (err) { p0Fail('p0-modules-presets-note', err, 'Сохранение пресета', true); });
      });
    });
    var presetApply = $('p0-modules-preset-apply');
    if (presetApply) presetApply.addEventListener('click', function () {
      var select = $('p0-modules-preset-select');
      var name = select && select.value;
      if (!name || !state.roleKnown || state.role !== 'admin') return;
      var preset = state.modulePresets.find(function (item) { return item.name === name; });
      var ids = preset && preset.flags ? Object.keys(preset.flags).filter(function (id) {
        return state.modules.some(function (module) { return module.id === id && module.id === 'powerups' && module.optional === true; });
      }) : [];
      p0Confirm({ title: 'Применить пресет?', text: 'Изменятся флаги: ' + ids.join(', ') + '. Требуется перезапуск сервера. Клиентский архив не изменяется.', okLabel: 'Применить' }).then(function (ok) {
        if (!ok) return;
        p0Busy(presetApply, function () {
          return p0Api('/api/p0/modules/presets/' + encodeURIComponent(name) + '/apply', p0JsonBody({})).then(function (data) {
            p0SetNote('p0-modules-note', data.pending_restart ? 'Пресет применён. Ожидает перезапуска.' : 'Флаги не изменились.', 'warn');
            return p0LoadModules();
          }).catch(function (err) { p0Fail('p0-modules-note', err, 'Применение пресета', true); });
        });
      });
    });

    var profileClose = $('p0-profile-close');
    if (profileClose) {
      profileClose.addEventListener('click', p0CloseProfile);
    }

    var profileModal = $('p0ProfileModal');
    if (profileModal) {
      profileModal.addEventListener('click', function (event) {
        if (event.target === profileModal) p0CloseProfile();
      });
      profileModal.addEventListener('keydown', function (event) {
        if (event.key !== 'Tab') return;
        var focusables = p0Focusable(profileModal);
        if (!focusables.length) return;
        var first = focusables[0];
        var last = focusables[focusables.length - 1];
        if (!profileModal.contains(document.activeElement)) {
          event.preventDefault();
          first.focus();
        } else if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      });
    }

    var profileBody = $('p0-profile-body');
    if (profileBody) {
      profileBody.addEventListener('click', function (event) {
        var button = event.target.closest('[data-card-action]');
        if (!button || button.disabled) return;
        var cardAction = button.getAttribute('data-card-action');
        if (cardAction === 'uid-retry') {
          var current = playerCard.current;
          if (current && current.ref && current.ref.uid) {
            p0OpenPlayerCard({
              uid: current.ref.uid,
              name: current.ref.name || ''
            }, true);
          }
          return;
        }
        p0CardAction(cardAction, button);
      });
    }

    var confirmCancel = $('p0-confirm-cancel');
    if (confirmCancel) {
      confirmCancel.addEventListener('click', function () { p0CloseConfirm(false); });
    }

    var confirmOk = $('p0-confirm-ok');
    if (confirmOk) {
      confirmOk.addEventListener('click', function () { p0CloseConfirm(true); });
    }

    var confirmModal = $('p0ConfirmModal');
    if (confirmModal) {
      confirmModal.addEventListener('click', function (event) {
        if (event.target === confirmModal) p0CloseConfirm(false);
      });
      confirmModal.addEventListener('keydown', function (event) {
        if (event.key !== 'Tab') return;
        var focusables = p0Focusable(confirmModal);
        if (!focusables.length) return;
        var first = focusables[0];
        var last = focusables[focusables.length - 1];
        if (!confirmModal.contains(document.activeElement)) {
          event.preventDefault();
          first.focus();
        } else if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      });
    }

    var promptModal = $('p0PromptModal');
    if (promptModal) {
      var promptCancel = $('p0-prompt-cancel');
      var promptOk = $('p0-prompt-ok');
      var promptInput = $('p0-prompt-input');
      var promptReveal = $('p0-prompt-reveal');
      if (promptCancel) promptCancel.addEventListener('click', function () { p0ClosePrompt(false); });
      if (promptOk) promptOk.addEventListener('click', function () { p0ClosePrompt(true); });
      if (promptInput) promptInput.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') { event.preventDefault(); p0ClosePrompt(true); }
      });
      var promptExtra = $('p0-prompt-extra');
      if (promptExtra) promptExtra.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') { event.preventDefault(); p0ClosePrompt(true); }
      });
      if (promptReveal) promptReveal.addEventListener('click', function () {
        var input = $('p0-prompt-input');
        if (!input) return;
        var show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        this.textContent = show ? p0T('Скрыть пароль') : p0T('Показать пароль');
        this.setAttribute('aria-pressed', show ? 'true' : 'false');
        input.focus();
      });
      promptModal.addEventListener('click', function (event) {
        if (event.target === promptModal) p0ClosePrompt(false);
      });
      promptModal.addEventListener('keydown', function (event) {
        if (event.key !== 'Tab') return;
        var focusables = p0Focusable(promptModal);
        if (!focusables.length) return;
        var first = focusables[0], last = focusables[focusables.length - 1];
        if (!promptModal.contains(document.activeElement)) { event.preventDefault(); first.focus(); }
        else if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      });
    }

    var missionsModModalEl = $('p0MissionsModModal');
    if (missionsModModalEl) {
      var missionsModClose = $('p0-missions-mod-close');
      var missionsModCancel = $('p0-missions-mod-cancel');
      var missionsModApply = $('p0-missions-mod-apply');
      var missionsModReset = $('p0-missions-mod-reset');
      if (missionsModClose) missionsModClose.addEventListener('click', function () { p0CloseMissionsModModal(); });
      if (missionsModCancel) missionsModCancel.addEventListener('click', function () { p0CloseMissionsModModal(); });
      if (missionsModApply) missionsModApply.addEventListener('click', function () { p0ApplyMissionsModModal(false); });
      if (missionsModReset) missionsModReset.addEventListener('click', function () { p0ApplyMissionsModModal(true); });
      missionsModModalEl.addEventListener('click', function (event) {
        if (event.target === missionsModModalEl) p0CloseMissionsModModal();
      });
      missionsModModalEl.addEventListener('keydown', function (event) {
        if (event.key !== 'Tab') return;
        var focusables = p0Focusable(missionsModModalEl);
        if (!focusables.length) return;
        var first = focusables[0];
        var last = focusables[focusables.length - 1];
        if (!missionsModModalEl.contains(document.activeElement)) {
          event.preventDefault();
          first.focus();
        } else if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      });
    }
    document.addEventListener('click', function (event) {
      var target = event.target;
      if (!target || !target.closest) return;
      var opener = target.closest('[data-p0-mission-mod-open]');
      if (!opener || opener.disabled) return;
      event.preventDefault();
      p0OpenMissionsModModal(opener.getAttribute('data-p0-mission-mod-open'));
    });

    var presetSave = $('race-preset-save');
    if (presetSave) presetSave.addEventListener('click', function () { p0SaveRacePreset(presetSave); });
    var presetNameInput = $('race-preset-name-input');
    if (presetNameInput) {
      presetNameInput.addEventListener('keydown', function (event) {
        if (event.key !== 'Enter') return;
        event.preventDefault();
        p0SaveRacePreset(presetSave);
      });
      presetNameInput.addEventListener('input', function () {
        p0PresetNameError('');
      });
    }

    var missionPresetSave = $('mission-preset-save');
    if (missionPresetSave) missionPresetSave.addEventListener('click', function () { p0SaveMissionPreset(missionPresetSave); });
    var missionPresetNameInput = $('mission-preset-name-input');
    if (missionPresetNameInput) {
      missionPresetNameInput.addEventListener('keydown', function (event) {
        if (event.key !== 'Enter') return;
        event.preventDefault();
        p0SaveMissionPreset(missionPresetSave);
      });
      missionPresetNameInput.addEventListener('input', function () {
        p0MissionPresetNameError('');
      });
    }

    document.addEventListener('keydown', function (event) {
      if (event.key !== 'Escape') return;
      var missionsModEl = $('p0MissionsModModal');
      if (missionsModEl && p0ModalIsOpen(missionsModEl)) {
        p0CloseMissionsModModal();
        return;
      }
      var promptEl = $('p0PromptModal');
      if (promptEl && p0ModalIsOpen(promptEl)) {
        p0ClosePrompt(false);
        return;
      }
      var confirmEl = $('p0ConfirmModal');
      if (confirmEl && p0ModalIsOpen(confirmEl)) {
        p0CloseConfirm(false);
        return;
      }
      var profileEl = $('p0ProfileModal');
      if (profileEl && p0ModalIsOpen(profileEl)) {
        p0CloseProfile();
      }
    });

    // Delegated actions so table rows can stay as plain HTML strings.
    document.addEventListener('click', function (event) {
      var target = event.target;
      if (!target || !target.closest) return;
      var el = target.closest('[data-p0-action]');
      if (!el) return;
      var action = el.getAttribute('data-p0-action');
      if (action === 'open-profile') {
        p0OpenProfile(el.getAttribute('data-pid'));
      } else if (action === 'player-card') {
        var liveIndex = el.getAttribute('data-live-index');
        if (liveIndex !== null && live.players && live.players[Number(liveIndex)]) {
          var livePlayer = live.players[Number(liveIndex)];
          p0OpenPlayerCard({ name: livePlayer.name, beammp: livePlayer.beammp, ip: livePlayer.ip, id: livePlayer.id }, playerCard.open);
        } else {
          p0OpenPlayerCard({
            uid: el.getAttribute('data-uid') || '',
            pid: el.getAttribute('data-pid') || '',
            name: el.getAttribute('data-name') || '',
            beammp: el.getAttribute('data-beammp') || '',
            ip: el.getAttribute('data-ip') || ''
          }, playerCard.open);
        }
      } else if (action === 'race-participants') {
        p0OpenRaceParticipants(el.getAttribute('data-race'));
      } else if (action === 'race-incidents') {
        state.incidentRaceId = el.getAttribute('data-race') || '';
        state.timelineRaceId = state.incidentRaceId;
        p0IncidentMode(true);
        var raceSelect = $('p0-incident-race');
        if (raceSelect) raceSelect.value = state.incidentRaceId;
        p0LoadIncidents();
        p0LoadTimeline();
        var incidentsCard = $('p0-incidents-card');
        if (incidentsCard) {
          var incidentsReduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
          incidentsCard.scrollIntoView({ behavior: incidentsReduce ? 'auto' : 'smooth', block: 'start' });
        }
      } else if (action === 'calendar-run') {
        p0CalendarAction('run', el.getAttribute('data-id'), el);
      } else if (action === 'calendar-cancel') {
        p0CalendarAction('cancel', el.getAttribute('data-id'), el);
      } else if (action === 'calendar-finish') {
        p0CalendarAction('finish', el.getAttribute('data-id'), el);
      } else if (action === 'calendar-auto-start') {
        p0CalendarToggleAutoStart(el.getAttribute('data-id'), el);
      } else if (action === 'calendar-delete') {
        p0CalendarAction('delete', el.getAttribute('data-id'), el);
      } else if (action === 'preset-apply') {
        p0ApplyRacePresetById(el.getAttribute('data-id'), false, el);
      } else if (action === 'preset-apply-start') {
        p0ApplyRacePresetById(el.getAttribute('data-id'), true, el);
      } else if (action === 'preset-copy') {
        p0CopyRacePresetById(el.getAttribute('data-id'), el);
      } else if (action === 'preset-overwrite') {
        p0OverwriteRacePresetById(el.getAttribute('data-id'), el);
      } else if (action === 'preset-delete') {
        p0DeleteRacePresetById(el.getAttribute('data-id'), el);
      } else if (action === 'restore-backup') {
        p0RestoreBackup(el.getAttribute('data-name'), el);
      } else if (action === 'delete-backup') {
        p0DeleteBackup(el.getAttribute('data-name'), el);
      } else if (action === 'delete-schedule') {
        p0DeleteSchedule(el.getAttribute('data-id'), el);
      } else if (action === 'mods-retry') {
        p0LoadMods();
      } else if (action === 'modules-retry') {
        p0LoadModules();
      } else if (action === 'missions-retry') {
        p0LoadMissions();
      } else if (action === 'missions-config-save') {
        p0SaveMissionsConfig(el);
      } else if (action === 'missions-config-retry') {
        p0LoadMissionsConfig();
      } else if (action === 'bus-routes-retry') {
        p0LoadBusRoutes();
      } else if (action === 'bus-route-group-toggle') {
        p0ToggleBusRouteGroup(el.getAttribute('data-group-key'));
      } else if (action === 'bus-route-delete') {
        p0DeleteBusRoute(el.getAttribute('data-id'), el);
      } else if (action === 'presets-retry') {
        p0LoadRacePresets();
      } else if (action === 'mission-presets-retry') {
        p0LoadMissionPresets();
      } else if (action === 'mission-preset-apply') {
        p0ApplyMissionPreset(el.getAttribute('data-id'), el);
      } else if (action === 'mission-preset-delete') {
        p0DeleteMissionPreset(el.getAttribute('data-id'), el);
      } else if (action === 'calendar-retry') {
        p0LoadCalendar();
      } else if (action === 'save-role') {
        p0SaveRole(el.getAttribute('data-user'), el);
      } else if (action === 'module-toggle') {
        p0ModuleChange([el.getAttribute('data-id')], el.getAttribute('data-action'), el);
      } else if (action === 'bundle-rollback') {
        p0BundleAction('rollback', el.getAttribute('data-id'), el);
      } else if (action === 'bundle-delete') {
        p0BundleAction('delete', el.getAttribute('data-id'), el);
      }
    });
  }

  /* ------------------------------------------------------------- lifecycle */

  function p0OnShowHistory() {
    if (!state.historyModuleEnabled) {
      p0ApplyHistoryModuleState();
      return;
    }
    p0LoadSeasons();
    p0LoadHistory();
    p0LoadPlayers();
    p0LoadIncidents();
    p0LoadTimeline();
    p0LoadAnalytics();
  }

  function p0OnShowMissions() {
    return p0LoadMissions();
  }

  function p0OnShowMissionSettings() {
    p0SetNote('mission-presets-note', '', '');
    p0LoadMissionPresets();
    return p0LoadMissionsConfig();
  }

  function p0OnShowSystem() {
    p0LoadMods();
    p0LoadIntegrity();
    p0LoadCrashDiagnostics();
    // Bundle, backups, schedules, notifications and the audit trail are admin
    // surfaces: operator gets them skipped instead of a wall of 403s.
    p0LoadRbac().then(function () {
      if (!p0Can('admin')) return;
      p0LoadBundle();
      p0LoadBackups();
      p0LoadSchedules();
      p0LoadAudit();
      p0NotifyLoad();
    });
  }

  var notifyStatus = null;
  var notifyLoaded = false;
  var NOTIFY_CLEAR_FIELDS = [
    ['p0-notify-clear-proxy', 'p0-notify-proxy'],
    ['p0-notify-clear-url', 'p0-notify-url'],
    ['p0-notify-clear-secret', 'p0-notify-secret'],
    ['p0-notify-clear-discord-url', 'p0-notify-discord-url'],
    ['p0-notify-clear-token', 'p0-notify-token']
  ];
  function p0NotifySecretValue(inputId, clearId) {
    var clear = $(clearId);
    if (clear && clear.checked) return null;
    var input = $(inputId);
    return input ? input.value : '';
  }
  function p0NotifyCheck(data) {
    if (!data || data.success !== true) {
      var err = new Error(data && data.error || p0T('Нет данных'));
      err.data = data;
      throw err;
    }
    return data;
  }
  function p0NotifyStatus(status) {
    notifyStatus = status || {};
    var root = $('p0-stat-list');
    if (!root) return;
    function chip(kind, label, value, tone) {
      return '<span class="p0-stat-chip' + (tone ? ' is-' + tone : '') + '">'
        + '<span class="p0-stat-chip-label">' + p0Esc(label) + '</span>'
        + '<strong class="p0-stat-chip-value">' + p0Esc(value) + '</strong></span>';
    }
    var html = '';
    html += chip('queue', p0T('Очередь'), String(notifyStatus.queue_size || 0));
    html += chip('sent', p0T('Отправлено'), String(notifyStatus.sent || 0), 'ok');
    var failed = notifyStatus.failed || 0;
    html += chip('failed', p0T('Ошибок'), String(failed), failed > 0 ? 'danger' : '');
    html += chip('last', p0T('Последняя отправка'), p0Date(notifyStatus.last_success));
    var targetNames = Object.keys(notifyStatus.targets || {});
    if (targetNames.length) {
      html += '<span class="p0-stat-targets">';
      targetNames.forEach(function (name) {
        var t = notifyStatus.targets[name] || {};
        var value = p0Date(t.last_success) + (t.last_error ? ' / ' + t.last_error : '');
        html += '<span class="p0-stat-chip p0-stat-chip--target' + (t.last_error ? ' is-danger' : '') + '" data-notify-target="' + p0Esc(name) + '">'
          + '<span class="p0-stat-chip-label">' + p0Esc(name) + '</span>'
          + '<span class="p0-stat-chip-value">' + p0Esc(value) + '</span></span>';
      });
      html += '</span>';
    }
    root.innerHTML = html;
    $('p0-notify-error').textContent = p0T('Последняя ошибка') + ': ' + (notifyStatus.last_error || '—');
  }
  function p0NotifyUpdateEventsMeta() {
    var inputs = Array.prototype.slice.call(document.querySelectorAll('[data-notify-event]'));
    var enabled = inputs.filter(function (el) { return el.checked; }).length;
    var counter = $('p0-notify-events-count');
    if (counter) counter.textContent = p0T('Включено {value} из 15').replace('{value}', String(enabled));
    document.querySelectorAll('[data-notify-group-toggle]').forEach(function (toggle) {
      var group = toggle.closest('[data-notify-group]');
      var members = group ? Array.prototype.slice.call(group.querySelectorAll('[data-notify-event]')) : [];
      var checked = members.filter(function (el) { return el.checked; }).length;
      toggle.checked = members.length > 0 && checked === members.length;
      toggle.indeterminate = checked > 0 && checked < members.length;
    });
  }
  function p0NotifyBindEvents() {
    document.querySelectorAll('[data-notify-event]').forEach(function (el) {
      el.addEventListener('change', p0NotifyUpdateEventsMeta);
    });
    document.querySelectorAll('[data-notify-group-toggle]').forEach(function (toggle) {
      toggle.addEventListener('change', function () {
        var group = toggle.closest('[data-notify-group]');
        if (!group) return;
        group.querySelectorAll('[data-notify-event]').forEach(function (el) { el.checked = toggle.checked; });
        p0NotifyUpdateEventsMeta();
      });
    });
  }
  function p0NotifyRender(data) {
    var s = data.settings, g = s.targets.generic, d = s.targets.discord, t = s.targets.telegram;
    $('p0-notify-enabled').checked = !!s.enabled;
    ['generic', 'discord', 'telegram'].forEach(function (name) { $('p0-notify-' + name + '-enabled').checked = !!s.targets[name].enabled; });
    if (s.language != null) $('p0-notify-language').value = s.language;
    if (s.player_digest_seconds != null) $('p0-notify-digest').value = s.player_digest_seconds;
    if (s.crash_dedup_seconds != null) $('p0-notify-crash-dedup').value = s.crash_dedup_seconds;
    $('p0-notify-proxy').value = s.proxy || '';
    $('p0-notify-proxy').placeholder = s.proxy_set ? p0T('Прокси сохранён; оставьте пустым, чтобы не менять') : 'http://, https://, socks5://, socks5h://';
    ['url', 'discord-url', 'secret', 'token'].forEach(function (key) { $('p0-notify-' + key).value = ''; });
    NOTIFY_CLEAR_FIELDS.forEach(function (pair) { var el = $(pair[0]); if (el) el.checked = false; });
    // Do not trust the server hint to be masked: never render a stored URL.
    $('p0-notify-url-hint').textContent = g.url ? '••••••••' : '';
    $('p0-notify-discord-url-hint').textContent = d.url ? '••••••••' : '';
    $('p0-notify-secret-hint').textContent = g.secret ? '••••••••' : '';
    $('p0-notify-token-hint').textContent = t.bot_token ? '••••••••' : '';
    $('p0-notify-username').value = d.username || '';
    $('p0-notify-avatar').value = d.avatar_url || '';
    $('p0-notify-thread').value = d.thread_id || '';
    $('p0-notify-chat').value = t.chat_id || '';
    if (t.parse_mode != null) $('p0-notify-parse').value = t.parse_mode;
    $('p0-notify-silent').checked = !!t.disable_notification;
    $('p0-notify-preview').checked = !!t.disable_web_page_preview;
    $('p0-notify-timeout').value = s.timeout == null ? '' : s.timeout;
    $('p0-notify-interval').value = s.min_interval == null ? '' : s.min_interval;
    document.querySelectorAll('[data-notify-event]').forEach(function (el) { el.checked = !!(s.events || {})[el.dataset.notifyEvent]; });
    p0NotifyUpdateEventsMeta();
    p0NotifyStatus(data.status);
  }
  function p0NotifyLoad() {
    if (!state.roleKnown || state.role !== 'admin') return;
    return p0Api('/api/notify/settings').then(p0NotifyCheck).then(function (data) {
      if (!data.settings) throw new Error(p0T('Нет данных'));
      if (!state.roleKnown || state.role !== 'admin') return;
      notifyLoaded = true; p0NotifyRender(data); p0SetNote('p0-notify-note', '', '');
    }).catch(function (err) { notifyLoaded = false; p0SetNote('p0-notify-note', p0T('Ошибка уведомлений') + ': ' + p0Error(err), 'error'); });
  }
  function p0NotifyBody() {
    var events = {};
    document.querySelectorAll('[data-notify-event]').forEach(function (el) { events[el.dataset.notifyEvent] = el.checked; });
    return { enabled: $('p0-notify-enabled').checked, language: $('p0-notify-language').value, player_digest_seconds: Number($('p0-notify-digest').value), crash_dedup_seconds: Number($('p0-notify-crash-dedup').value), proxy: p0NotifySecretValue('p0-notify-proxy', 'p0-notify-clear-proxy'), timeout: Number($('p0-notify-timeout').value), min_interval: Number($('p0-notify-interval').value), targets: { generic: { enabled: $('p0-notify-generic-enabled').checked, url: p0NotifySecretValue('p0-notify-url', 'p0-notify-clear-url'), secret: p0NotifySecretValue('p0-notify-secret', 'p0-notify-clear-secret') }, discord: { enabled: $('p0-notify-discord-enabled').checked, url: p0NotifySecretValue('p0-notify-discord-url', 'p0-notify-clear-discord-url'), username: $('p0-notify-username').value, avatar_url: $('p0-notify-avatar').value, thread_id: $('p0-notify-thread').value }, telegram: { enabled: $('p0-notify-telegram-enabled').checked, bot_token: p0NotifySecretValue('p0-notify-token', 'p0-notify-clear-token'), chat_id: $('p0-notify-chat').value, parse_mode: $('p0-notify-parse').value, disable_notification: $('p0-notify-silent').checked, disable_web_page_preview: $('p0-notify-preview').checked } }, events: events };
  }
  function p0NotifyAction(path, body, button) {
    if (!state.roleKnown || state.role !== 'admin' || !notifyLoaded) return;
    return p0Busy(button, function () {
      return p0Api(path, p0JsonBody(body)).then(function (data) {
        if (data && data.results) {
          p0NotifyStatus(data.status);
          var result = Object.keys(data.results).map(function (name) { var r = data.results[name]; return name + ': ' + (r.success ? 'ok' : (r.status || 'ошибка') + ' ' + (r.error || '')); }).join(' · ') || 'Нет включённых получателей';
          p0SetNote('p0-notify-note', result, data.success ? 'ok' : 'error');
          return;
        }
        p0NotifyCheck(data);
        if (path.indexOf('/settings') >= 0) {
          if (!data.settings) throw new Error(p0T('Нет данных'));
          p0NotifyRender(data);
        } else p0NotifyStatus(data.status);
        p0SetNote('p0-notify-note', p0T(path.indexOf('/settings') >= 0 ? 'Настройки сохранены.' : 'Тестовое уведомление отправлено.'), 'ok');
      }).catch(function (err) {
        if (err && err.data && err.data.status) p0NotifyStatus(err.data.status);
        p0SetNote('p0-notify-note', p0T('Ошибка уведомлений') + ': ' + p0Error(err), 'error');
      });
    });
  }
  function p0NotifyInit() {
    NOTIFY_CLEAR_FIELDS.forEach(function (pair) {
      var clearEl = $(pair[0]);
      var inputEl = $(pair[1]);
      if (!clearEl || !inputEl) return;
      clearEl.addEventListener('change', function () {
        if (clearEl.checked) inputEl.value = '';
      });
      inputEl.addEventListener('input', function () {
        if (inputEl.value) clearEl.checked = false;
      });
    });
    $('p0-notify-form').addEventListener('submit', function (event) { event.preventDefault(); if (this.reportValidity()) p0NotifyAction('/api/notify/settings', p0NotifyBody(), $('p0-notify-save')); });
    $('p0-notify-test').addEventListener('click', function () { p0NotifyAction('/api/notify/test', {}, this); });
    p0NotifyBindEvents();
    p0NotifyUpdateEventsMeta();
    p0NotifyStatus(notifyStatus || {});
  }

  function p0OnShowModules() {
    p0LoadModules();
  }

  function p0OnShowEvents() {
    p0LoadRacePresets();
  }

  function p0OnShowCalendar() {
    p0CalendarKindChanged();
    p0CalendarApplyResponsive();
    return p0LoadRacePresets().then(p0LoadCalendar);
  }

  /* ---------------------------------------------------------- system tabs */

  function p0SystemTablist() {
    return document.querySelector('.p0-system-tabs[role="tablist"]');
  }

  function p0SystemTabs() {
    var list = p0SystemTablist();
    if (!list) return [];
    return Array.prototype.slice.call(list.querySelectorAll('[role="tab"][data-system-tab]'));
  }

  function p0SystemTabAvailable(tab) {
    if (!tab || tab.hidden || tab.disabled || tab.getAttribute('aria-hidden') === 'true') return false;
    var minRole = tab.getAttribute('data-p0-tab-min-role');
    return !minRole || p0Can(minRole);
  }

  function p0SystemVisibleTabs() {
    return p0SystemTabs().filter(p0SystemTabAvailable);
  }

  function p0SystemSwitchTab(key, focusTab) {
    var tabs = p0SystemTabs();
    if (!tabs.length) return '';
    var visible = tabs.filter(p0SystemTabAvailable);
    var target = null;
    for (var i = 0; i < visible.length; i++) {
      if (visible[i].getAttribute('data-system-tab') === key) { target = visible[i]; break; }
    }
    if (!target) target = visible[0] || null;
    if (!target) return '';
    var activeKey = target.getAttribute('data-system-tab') || '';
    tabs.forEach(function (tab) {
      var active = tab === target;
      tab.setAttribute('aria-selected', active ? 'true' : 'false');
      tab.tabIndex = active ? 0 : -1;
      var panel = document.getElementById(tab.getAttribute('aria-controls'));
      if (panel) panel.hidden = !active;
    });
    state.systemTab = activeKey;
    if (focusTab && typeof target.focus === 'function') target.focus();
    return activeKey;
  }

  function p0SyncSystemTabs() {
    var tabs = p0SystemTabs();
    if (!tabs.length) return;
    tabs.forEach(function (tab) {
      var minRole = tab.getAttribute('data-p0-tab-min-role');
      if (!minRole) return;
      var allowed = p0Can(minRole);
      tab.hidden = !allowed;
      tab.disabled = !allowed;
      tab.setAttribute('aria-hidden', allowed ? 'false' : 'true');
    });
    var available = p0SystemVisibleTabs();
    if (!available.length) return;
    var active = state.systemTab || '';
    var exists = available.some(function (tab) { return tab.getAttribute('data-system-tab') === active; });
    p0SystemSwitchTab(exists ? active : available[0].getAttribute('data-system-tab'), false);
  }

  function p0InitSystemTabs() {
    var list = p0SystemTablist();
    if (!list) return;
    list.addEventListener('click', function (event) {
      var target = event.target && event.target.closest
        ? event.target.closest('[role="tab"][data-system-tab]') : null;
      if (!target || !list.contains(target)) return;
      p0SystemSwitchTab(target.getAttribute('data-system-tab'), false);
    });
    list.addEventListener('keydown', function (event) {
      var keys = ['ArrowLeft', 'ArrowRight', 'Home', 'End'];
      if (keys.indexOf(event.key) < 0) return;
      var tabs = p0SystemVisibleTabs();
      var current = tabs.indexOf(document.activeElement);
      if (current === -1) return;
      event.preventDefault();
      var next = current;
      if (event.key === 'ArrowRight') {
        next = current + 1;
        if (next >= tabs.length) return;
      } else if (event.key === 'ArrowLeft') {
        next = current - 1;
        if (next < 0) return;
      } else if (event.key === 'Home') {
        next = 0;
      } else if (event.key === 'End') {
        next = tabs.length - 1;
      }
      var target = tabs[next];
      if (!target || target === document.activeElement) return;
      tabs.forEach(function (tab) { tab.tabIndex = -1; });
      target.tabIndex = 0;
      target.focus();
    });
    p0SyncSystemTabs();
  }

  function p0JumpTo(targetId) {
    if (!targetId) return;
    var target = document.getElementById(targetId);
    if (!target) return;
    // Jump targets inside a hidden System sub-tab panel reveal that panel first.
    var systemPanel = target.closest ? target.closest('.p0-system-panel') : null;
    if (systemPanel && systemPanel.hidden && systemPanel.id) {
      var ownerTab = document.querySelector('.p0-system-tab[aria-controls="' + systemPanel.id + '"]');
      if (ownerTab) p0SystemSwitchTab(ownerTab.getAttribute('data-system-tab'), false);
    }
    var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    target.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' });
    // Move focus to sections/cards too (tabindex=-1 gives them a focus target
    // without adding them to the Tab order).
    if (!target.hasAttribute('tabindex') && !/^(BUTTON|A|INPUT|SELECT|TEXTAREA)$/.test(target.tagName || '')) {
      target.setAttribute('tabindex', '-1');
    }
    if (typeof target.focus === 'function') target.focus({ preventScroll: true });
  }

  function p0Init() {
    var userEl = $('p0-current-user');
    state.user = userEl ? (userEl.textContent || '').trim() : '';
    document.querySelectorAll('.modal-overlay').forEach(function (modal) {
      if (!p0ModalIsOpen(modal)) {
        modal.setAttribute('aria-hidden', 'true');
        modal.setAttribute('inert', '');
      }
    });
    p0MobileLabels();
    p0InitSystemTabs();
    p0BindEvents();
    p0SyncPresetRegionLabels();
    p0CalendarKindChanged();
    document.querySelectorAll('[data-p0-jump]').forEach(function (btn) {
      if (btn.hasAttribute('data-system-tab')) return;
      btn.addEventListener('click', function () { p0JumpTo(btn.getAttribute('data-p0-jump')); });
    });
    window.addEventListener('resize', p0CalendarApplyResponsive);
    $('mods-update-check').addEventListener('click', p0CheckModUpdates);
    p0UpdateBadgeState(modsUpdate.state);
    p0ApplyReadOnlySurfaces();
    p0CalendarApplyResponsive();
    p0NotifyInit();
    p0LiveInit();
    p0InitMissionsTab();
    p0ApplyRoleGating();
    p0LoadRbac();
    p0LoadModuleFlags();
  }

  window.P0 = {
    onShowHistory: p0OnShowHistory,
    onShowMissions: p0OnShowMissions,
    onShowMissionSettings: p0OnShowMissionSettings,
    onShowSystem: p0OnShowSystem,
    onShowModules: p0OnShowModules,
    onShowEvents: p0OnShowEvents,
    onShowCalendar: p0OnShowCalendar,
    openProfile: p0OpenProfile,
    refreshRole: p0LoadRbac,
    checkModUpdates: p0CheckModUpdates,
    applyRoleGating: p0ApplyRoleGating,
    jumpTo: p0JumpTo,
    t: p0T,
    esc: p0Esc,
    size: p0Size,
    date: p0Date,
    setNote: p0SetNote,
    busy: p0Busy,
    jsonBody: p0JsonBody,
    confirm: p0Confirm,
    prompt: p0Prompt,
    _state: state
  };

  document.addEventListener('ki18n:change', function () {
    p0MobileLabels();
    p0SyncBrandLogoFilename();
    p0RenderSeasonSelect();
    p0RenderHistory();
    p0RenderPlayers();
    p0RenderIncidents();
    p0RenderTimeline();
    p0RenderRacePresets();
    p0RenderMissionPresets();
    p0RefreshMissionsForLanguage();
    p0CalendarKindChanged();
    p0RenderCalendar(state.calendar);
    if (state.leaderboard) p0RenderLeaderboard(state.leaderboard);
    if (state.audit) p0RenderAudit(state.audit);
    p0RenderModules(state.modules);
    p0UpdateBadgeState(modsUpdate.state);
    p0MetricsRender();
    if (notifyStatus) p0NotifyStatus(notifyStatus);
    p0NotifyUpdateEventsMeta();
    p0LiveRender();
    p0RenderUsers();
    p0RenderRoleBadge();
    p0RenderBundle();
    if (state.crashHealth) p0RenderCrashDiagnostics(state.crashHealth, state.crashEvents, state.crashSnapshots);
    if (state.manifest) p0RenderMods(state.manifest);
    if (state.analyticsSummary) p0RenderAnalytics(state.analyticsSummary, state.analyticsPlayers);
    if (state.missionsLoaded || state.missionsError) p0RenderMissions();
    if (state.busRoutesLoaded || state.busRoutesError) p0RenderBusRoutes();
    if (state.integritySummary) p0RenderIntegrity(state.integritySummary);
  });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', p0Init);
  } else {
    p0Init();
  }
})();
