/* ==========================================================================
   audio.js — optional race music library module
   --------------------------------------------------------------------------
   Backend: dashboard/audio_module.py (/api/audio/*). Without that module the
   card stays hidden and no request error is shown.
   ========================================================================== */

(function () {
  'use strict';

  var bound = false;
  var MUSIC_TRASH_ICON = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg>';

  function $(id) {
    return document.getElementById(id);
  }

  function p0() {
    return window.P0 || {};
  }

  function t(text) {
    if (p0().t) return p0().t(text);
    return window.ki18n ? window.ki18n.t(text) : text;
  }

  function esc(value) {
    if (p0().esc) return p0().esc(value);
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function size(bytes) {
    if (p0().size) return p0().size(bytes);
    var n = Number(bytes);
    if (!isFinite(n) || n < 0) return '—';
    var ru = (document.documentElement.lang || 'en') === 'ru';
    if (n < 1024) return n + (ru ? ' Б' : ' B');
    if (n < 1024 * 1024) return (n / 1024).toFixed(1) + (ru ? ' КБ' : ' KB');
    if (n < 1024 * 1024 * 1024) return (n / (1024 * 1024)).toFixed(1) + (ru ? ' МБ' : ' MB');
    return (n / (1024 * 1024 * 1024)).toFixed(2) + (ru ? ' ГБ' : ' GB');
  }

  function date(value) {
    if (p0().date) return p0().date(value);
    if (value === null || value === undefined || value === '') return '—';
    var parsed = new Date(value);
    if (isNaN(parsed.getTime())) return String(value);
    function pad(n) { return (n < 10 ? '0' : '') + n; }
    return pad(parsed.getDate()) + '.' + pad(parsed.getMonth() + 1) + '.' + parsed.getFullYear() +
      ', ' + pad(parsed.getHours()) + ':' + pad(parsed.getMinutes());
  }

  function setNote(text, error) {
    if (p0().setNote) {
      p0().setNote('music-note', text, error ? 'error' : '');
    } else {
      var el = $('music-note');
      if (el) {
        el.textContent = text || '';
        el.className = 'p0-note' + (error ? ' is-error' : '');
        el.hidden = !text;
      }
    }
    if (window.applyTranslations) window.applyTranslations($('music-note'));
  }

  function busy(button, fn) {
    if (p0().busy) return p0().busy(button, fn);
    if (!button) return Promise.resolve().then(fn);
    if (button.dataset.busy === '1') return Promise.resolve(null);
    var wasDisabled = button.disabled;
    button.dataset.busy = '1';
    button.disabled = true;
    return Promise.resolve().then(fn).then(function (result) {
      delete button.dataset.busy;
      button.disabled = wasDisabled;
      return result;
    }, function (err) {
      delete button.dataset.busy;
      button.disabled = wasDisabled;
      throw err;
    });
  }

  function jsonBody(payload) {
    if (p0().jsonBody) return p0().jsonBody(payload);
    return {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload || {})
    };
  }

  // Own fetch so structured conflict codes (409/target_exists) are retained.
  function request(path, options) {
    return fetch(path, Object.assign({ credentials: 'same-origin' }, options || {})).then(function (response) {
      return response.text().then(function (text) {
        var data = {};
        if (text) {
          try { data = JSON.parse(text); } catch (e) { data = {}; }
        }
        if (!response.ok || !data.success) {
          var error = new Error(data.error || ('HTTP ' + response.status));
          error.status = response.status;
          error.code = data.code;
          throw error;
        }
        return data;
      });
    });
  }

  function render(data) {
    var count = $('music-count');
    var totalSize = $('music-size');
    var zip = $('music-zip');
    if (count) count.textContent = data.totals.count;
    if (totalSize) totalSize.textContent = data.totals.size_str;
    if (zip) zip.textContent = data.zip.exists ? 'собран' : 'нет';
    var labels = { race: 'Заезды', night: 'Ночь', dynasty: 'Династия', mystery: 'Сфера ???' };
    var tracks = data.tracks.slice().sort(function (a, b) {
      return String(a.added_at).localeCompare(String(b.added_at)) || String(a.id).localeCompare(String(b.id));
    });
    var raceOrder = 0;
    var body = $('music-tracks');
    if (body) {
      body.innerHTML = tracks.map(function (track) {
        var order = track.target === 'race' ? ' #' + (++raceOrder) : '';
        return '<tr><td><span class="p0-truncate" data-i18n-skip title="' + esc(track.title) + '">' + esc(track.title) + '</span></td>' +
          '<td><span>' + esc(labels[track.target] || track.target) + '</span>' + order + '</td><td>' + esc(size(track.size)) + '</td><td>' + esc(date(track.added_at)) + '</td>' +
          '<td><button type="button" class="btn btn-sm btn-danger-ghost btn-icon" data-p0-min-role="admin" data-music-delete="' + esc(track.id) + '" aria-label="Удалить" title="Удалить">' + MUSIC_TRASH_ICON + '</button></td></tr>';
      }).join('') || '<tr class="p0-empty"><td colspan="5">Пока нет треков</td></tr>';
    }
    if (p0().applyRoleGating) p0().applyRoleGating();
    var root = $('modsMusicTools');
    if (root && window.applyTranslations) window.applyTranslations(root);
  }

  function load() {
    return request('/api/audio/tracks').then(function (data) {
      render(data);
      return data;
    }).catch(function (err) {
      setNote(err.message, true);
      throw err;
    });
  }

  function mutate(path, payload, button, noteOnSuccess) {
    setNote('');
    return busy(button, function () {
      return request(path, jsonBody(payload)).then(function () {
        return load().then(function () {
          if (noteOnSuccess) setNote('Игрокам нужен reconnect, чтобы получить новый музыкальный zip.');
        });
      }).catch(function (err) { setNote(err.message, true); });
    });
  }

  function uploadHandler(event) {
    event.preventDefault();
    var fileInput = $('music-file');
    var targetInput = $('music-target');
    var titleInput = $('music-title');
    var form = $('music-upload');
    var button = $('music-submit');
    var file = fileInput && fileInput.files[0];
    var target = targetInput ? targetInput.value : '';
    var title = titleInput ? titleInput.value : '';
    if (!file) { setNote('Выберите файл.', true); return; }
    if (!/\.(ogg|mp3)$/i.test(file.name)) { setNote('Допустимы только файлы .ogg и .mp3.', true); return; }
    if (file.size > 60 * 1024 * 1024) { setNote('Файл больше 60 МБ.', true); return; }
    function upload(replace) {
      var data = new FormData();
      data.append('file', file);
      data.append('target', target);
      data.append('title', title);
      if (replace) data.append('replace', '1');
      return request('/api/audio/tracks', { method: 'POST', body: data }).catch(function (err) {
        if (err.status === 409 && err.code === 'target_exists' && !replace) {
          return window.uiConfirm(t('Трек для этого слота уже есть. Заменить?'), { title: t('Заменить трек?'), okLabel: t('Заменить'), tone: 'primary' }).then(function (ok) {
            return ok ? upload(true) : null;
          });
        }
        throw err;
      });
    }
    setNote('');
    busy(button, function () {
      if (button) {
        button.textContent = 'Загрузка…';
        if (window.applyTranslations) window.applyTranslations(button);
      }
      return upload(false).then(function (result) {
        if (!result) return;
        if (form) form.reset();
        return load().then(function () { setNote('Игрокам нужен reconnect, чтобы получить новый музыкальный zip.'); });
      }).catch(function (err) { setNote(err.message, true); }).then(function () {
        if (button) {
          button.textContent = 'Загрузить';
          if (window.applyTranslations) window.applyTranslations(button);
        }
      });
    });
  }

  function bind() {
    if (bound) return;
    bound = true;
    var details = $('modsMusicTools');
    if (details) details.addEventListener('toggle', function () { if (details.open) load().catch(function () {}); });
    var form = $('music-upload');
    if (form) form.addEventListener('submit', uploadHandler);
    var rebuild = $('music-rebuild');
    if (rebuild) rebuild.addEventListener('click', function () { mutate('/api/audio/library/rebuild', {}, this, true); });
    var clear = $('music-clear');
    if (clear) clear.addEventListener('click', function () {
      var button = this;
      window.uiConfirm(t('Удалить все треки и музыкальный архив? Это действие нельзя отменить.'), { title: t('Очистить библиотеку?'), okLabel: t('Удалить'), tone: 'danger' }).then(function (ok) {
        if (ok) mutate('/api/audio/library/clear', { confirm: 'clear' }, button, false);
      });
    });
    var tracks = $('music-tracks');
    if (tracks) tracks.addEventListener('click', function (event) {
      if (!event.target || !event.target.closest) return;
      var button = event.target.closest('[data-music-delete]');
      if (button) {
        window.uiConfirm(t('Удалить этот трек?'), { title: t('Удалить этот трек?'), okLabel: t('Удалить'), tone: 'danger' }).then(function (ok) {
          if (ok) mutate('/api/audio/tracks/delete', { id: button.getAttribute('data-music-delete') }, button, false);
        });
      }
    });
  }

  function init() {
    var card = $('audio-module-card');
    if (!card) return;
    // Probe once: a 404 means the optional backend module is disabled/missing.
    request('/api/audio/tracks').then(function (data) {
      card.hidden = false;
      bind();
      render(data);
    }).catch(function (err) {
      if (err && err.status === 404) return;
      // Keep the card hidden and avoid unhandled errors on the page.
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
