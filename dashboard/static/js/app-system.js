    // ================= TELEMETRY =================
    function telemetryTr(text) {
      return window.ki18n ? window.ki18n.t(text) : text;
    }

    function renderTelemetryAvailability() {
      const available = !currentServerStale && currentServerOnline && !telemetryStale;
      const note = document.getElementById('tel-updated');
      if (note) {
        const stateText = telemetryTr(currentServerStale ? 'Нет связи · данные устарели'
          : !currentServerOnline ? 'Сервер не в сети'
            : telemetryStale ? 'Данные устарели' : 'Данные актуальны');
        const updatedText = telemetryUpdated
          ? ' · ' + telemetryTr('обновлено в {value}').replace('{value}', telemetryUpdated)
          : '';
        note.textContent = stateText + updatedText;
      }
      const resetBtn = document.getElementById('tel-reset');
      if (resetBtn && resetBtn.dataset.busy !== '1') resetBtn.disabled = !available;
    }

    async function fetchTelemetryStats() {
      try {
        const res = await fetch('/api/telemetry/stats');
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const d = await res.json();
        telemetryUpdated = new Date().toLocaleTimeString(document.documentElement.lang || undefined, {
          hour: '2-digit', minute: '2-digit'
        });
        telemetryStale = false;
        renderTelemetryAvailability();
        const stats = d.stats || [];
        const feed = d.feed || [];

        const nomEl = document.getElementById('tel-nominations');
        const tblEl = document.getElementById('tel-stats-table');
        if (stats.length === 0) {
          nomEl.innerHTML = '';
          tblEl.innerHTML = `
            <div class="telemetry-empty" role="status">
              <strong>${escapeHtml(telemetryTr('Сессия ещё не началась'))}</strong>
              <span>${escapeHtml(telemetryTr('Заезды, скорость и аварии появятся здесь после первых кругов.'))}</span>
            </div>`;
        } else {
          const topSpd = [...stats].sort((a,b) => b.max_speed - a.max_speed)[0];
          const topCrash = [...stats].sort((a,b) => b.crashes - a.crashes)[0];
          const topDist = [...stats].sort((a,b) => b.dist_km - a.dist_km)[0];
          nomEl.innerHTML = `
            <div class="telemetry-nom" data-kind="speed">
              <div class="telemetry-nom-label">${escapeHtml(telemetryTr('Самый быстрый'))}</div>
              <div class="telemetry-nom-value">${escapeHtml(topSpd.name)} — ${topSpd.max_speed} ${escapeHtml(telemetryTr('км/ч'))}</div>
            </div>
            <div class="telemetry-nom" data-kind="crash">
              <div class="telemetry-nom-label">${escapeHtml(telemetryTr('Главный крашер'))}</div>
              <div class="telemetry-nom-value">${escapeHtml(topCrash.name)} — ${topCrash.crashes} ${escapeHtml(telemetryTr('аварий'))}</div>
            </div>
            <div class="telemetry-nom" data-kind="distance">
              <div class="telemetry-nom-label">${escapeHtml(telemetryTr('Дальнобойщик'))}</div>
              <div class="telemetry-nom-value">${escapeHtml(topDist.name)} — ${topDist.dist_km.toFixed(2)} ${escapeHtml(telemetryTr('км'))}</div>
            </div>
          `;
          tblEl.innerHTML = [...stats].sort((a,b) => b.dist_km - a.dist_km).map(s => `
            <div class="telemetry-stat-row">
              <strong>${escapeHtml(s.name)}</strong>
              <span>${escapeHtml(telemetryTr('Дистанция:'))} ${s.dist_km.toFixed(2)} ${escapeHtml(telemetryTr('км'))}</span>
              <span>${escapeHtml(telemetryTr('Макс. скорость:'))} ${s.max_speed} ${escapeHtml(telemetryTr('км/ч'))}</span>
              <span>${escapeHtml(telemetryTr('Аварии:'))} ${s.crashes}</span>
            </div>
          `).join('');
        }

        const fEl = document.getElementById('tel-feed-list');
        if (feed.length === 0) {
          fEl.innerHTML = `
            <div class="telemetry-empty" role="status">
              <strong>${escapeHtml(telemetryTr('События пока не записаны'))}</strong>
              <span>${escapeHtml(telemetryTr('Килл-фид появится после первых аварий.'))}</span>
            </div>`;
        } else {
          fEl.innerHTML = feed.map(ev => `
            <div class="telemetry-feed-item" data-kind="${ev.type === 'crash' ? 'crash' : 'warn'}">
              <span class="telemetry-feed-time">[${escapeHtml(ev.ts)}]</span> ${escapeHtml(ev.text)}
            </div>
          `).join('');
        }
      } catch (e) {
        telemetryStale = true;
        renderTelemetryAvailability();
      }
    }

    async function resetTelemetryStats(btn) {
      if (!(await uiConfirm(telemetryTr('Сбросить статистику и номинации за текущую сессию?'), { title: telemetryTr('Сброс статистики'), okLabel: telemetryTr('Сбросить'), tone: 'danger' }))) return;
      return withBusy(btn, async () => {
        try {
          await api('/api/telemetry/action', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({ action: 'reset_stats' })
          });
          toast(telemetryTr('Статистика сброшена'), 'success');
          setTimeout(fetchTelemetryStats, 400);
        } catch (e) {
          toast(`${telemetryTr('Ошибка сброса статистики')}: ${e.message}`, 'error');
        }
      });
    }

    setInterval(() => {
      if (!pageVisible()) return;
      const pane = document.getElementById('pane-telemetry');
      if (pane && pane.classList.contains('active')) {
        fetchTelemetryStats();
      }
    }, 2500);

    // Dynamic server address
    (function() { const el = document.getElementById('sidebar-server-addr'); if (el && window.location.hostname) el.textContent = window.location.hostname + ':30814'; })();

    document.addEventListener('ki18n:change', () => {
      const feed = document.getElementById('chatFeed');
      if (feed) delete feed.dataset.renderSig;
      renderChatFeed();
      renderCurrentModsView();
      renderServerPluginsTable();
      renderPoolClassChips();
      renderPoolTransmissionChips();
      renderEventsPool();
      renderPoolTransmissionNote();
      updateStatus();
      if (activeTab === 'maps') fetchMaps();
      fetchTelemetryStats();
      fetchEventsStatus();
      if (lastSyncDiff) renderSyncDiff(lastSyncDiff);
      if (window.applyTranslations) window.applyTranslations(document.body);
      updateMobileTopbarTitle(activeTab);
      refreshMobileChrome();
      if (typeof refreshLogsLanguage === 'function') refreshLogsLanguage();
      if (typeof updateChatWidgetUi === 'function') updateChatWidgetUi();
    });

    // Panel logo: admin can replace the stock SVG with a custom image.
    const BRAND_LOGO_DEFAULT_SVG = '<svg class="icon icon-lg" viewBox="0 0 24 24"><rect x="2" y="2" width="20" height="8"></rect><rect x="2" y="14" width="20" height="8"></rect><line x1="6" y1="6" x2="6.01" y2="6"></line><line x1="6" y1="18" x2="6.01" y2="18"></line></svg>';
    let currentBrandLogoUrl = '';
    function brandLogoT(key) {
      return window.ki18n ? window.ki18n.t(key) : key;
    }
    function setBrandIconContent(el, url) {
      if (!el) return;
      el.textContent = '';
      if (url) {
        const img = document.createElement('img');
        img.className = 'brand-logo-img';
        img.alt = '';
        img.src = url;
        el.appendChild(img);
      } else {
        el.innerHTML = BRAND_LOGO_DEFAULT_SVG;
      }
    }
    function setBrandLogoStatus(message, kind) {
      const el = document.getElementById('p0-brand-logo-status');
      if (!el) return;
      el.textContent = message || '';
      el.classList.remove('is-error', 'is-ok');
      if (kind === 'error') el.classList.add('is-error');
      if (kind === 'ok') el.classList.add('is-ok');
      el.hidden = !message;
    }
    function setBrandFavicon(url) {
      let link = document.getElementById('brand-favicon');
      if (url) {
        if (!link) {
          link = document.createElement('link');
          link.rel = 'icon';
          link.id = 'brand-favicon';
          document.head.appendChild(link);
        }
        link.href = url;
      } else if (link) {
        link.remove();
      }
    }
    function applyBrandLogo(url) {
      currentBrandLogoUrl = url || '';
      setBrandIconContent(document.querySelector('.sidebar-brand .brand-icon'), currentBrandLogoUrl);
      setBrandIconContent(document.getElementById('p0-brand-logo-preview'), currentBrandLogoUrl);
      setBrandFavicon(currentBrandLogoUrl);
      const resetBtn = document.getElementById('p0-brand-logo-reset');
      if (resetBtn) resetBtn.disabled = !currentBrandLogoUrl;
      const block = document.getElementById('p0-brand-logo-block');
      if (block) block.dataset.customLogo = currentBrandLogoUrl ? '1' : '0';
    }
    async function uploadBrandLogo() {
      const input = document.getElementById('p0-brand-logo-file');
      const btn = document.getElementById('p0-brand-logo-upload');
      const resetBtn = document.getElementById('p0-brand-logo-reset');
      if (!input || !btn) return;
      const file = input.files && input.files[0];
      if (!file) {
        setBrandLogoStatus(brandLogoT('Выберите файл изображения.'), 'error');
        return;
      }
      if (file.size > 2 * 1024 * 1024) {
        setBrandLogoStatus(brandLogoT('Файл больше 2 МБ.'), 'error');
        return;
      }
      const form = new FormData();
      form.append('file', file, file.name);
      btn.disabled = true;
      input.disabled = true;
      if (resetBtn) resetBtn.disabled = true;
      setBrandLogoStatus(brandLogoT('Загрузка...'), '');
      try {
        const res = await fetch('/api/branding/logo', {
          method: 'POST', body: form, credentials: 'same-origin'
        });
        let data = {};
        try { data = await res.json(); } catch (e) {}
        if (!res.ok || !data.success || !data.logo_url) {
          const code = data && data.code;
          let message;
          if (res.status === 413 || code === 'too_large') message = brandLogoT('Файл больше 2 МБ.');
          else if (res.status === 415 || code === 'unsupported_type' || code === 'extension_mismatch') message = brandLogoT('Нужен PNG, JPEG или WebP.');
          else if (res.status === 400 || code === 'invalid_image') message = brandLogoT('Файл не похож на изображение.');
          else if (res.status === 403 || res.status === 401) message = brandLogoT('Нужны права администратора.');
          else message = brandLogoT('Не удалось сохранить логотип.');
          throw new Error(message);
        }
        applyBrandLogo(data.logo_url);
        input.value = '';
        setBrandLogoStatus(brandLogoT('Логотип обновлён.'), 'ok');
        if (typeof toast === 'function') toast(brandLogoT('Логотип обновлён.'), 'success');
      } catch (err) {
        const message = err && err.message ? err.message : brandLogoT('Не удалось сохранить логотип.');
        setBrandLogoStatus(message, 'error');
        if (typeof toast === 'function') toast(message, 'error');
      } finally {
        btn.disabled = false;
        input.disabled = false;
        if (resetBtn) resetBtn.disabled = !currentBrandLogoUrl;
      }
    }
    async function resetBrandLogo() {
      const resetBtn = document.getElementById('p0-brand-logo-reset');
      const input = document.getElementById('p0-brand-logo-file');
      const btn = document.getElementById('p0-brand-logo-upload');
      if (resetBtn) resetBtn.disabled = true;
      if (input) input.disabled = true;
      if (btn) btn.disabled = true;
      setBrandLogoStatus(brandLogoT('Загрузка...'), '');
      try {
        const res = await fetch('/api/branding/logo/reset', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}',
          credentials: 'same-origin'
        });
        let data = {};
        try { data = await res.json(); } catch (e) {}
        if (!res.ok || !data.success) {
          if (res.status === 403 || res.status === 401) throw new Error(brandLogoT('Нужны права администратора.'));
          throw new Error(brandLogoT('Не удалось сбросить логотип.'));
        }
        applyBrandLogo('');
        if (input) input.value = '';
        setBrandLogoStatus(brandLogoT('Логотип сброшен.'), 'ok');
        if (typeof toast === 'function') toast(brandLogoT('Логотип сброшен.'), 'success');
      } catch (err) {
        const message = err && err.message ? err.message : brandLogoT('Не удалось сбросить логотип.');
        setBrandLogoStatus(message, 'error');
        if (typeof toast === 'function') toast(message, 'error');
      } finally {
        if (input) input.disabled = false;
        if (btn) btn.disabled = false;
        if (resetBtn) resetBtn.disabled = !currentBrandLogoUrl;
      }
    }
    (function initBrandLogoControls() {
      const previewImg = document.querySelector('#p0-brand-logo-preview img');
      const sidebarImg = document.querySelector('.sidebar-brand .brand-icon img');
      currentBrandLogoUrl = (previewImg && previewImg.getAttribute('src')) || (sidebarImg && sidebarImg.getAttribute('src')) || '';
      const uploadBtn = document.getElementById('p0-brand-logo-upload');
      const resetBtn = document.getElementById('p0-brand-logo-reset');
      const fileInput = document.getElementById('p0-brand-logo-file');
      if (uploadBtn) uploadBtn.addEventListener('click', uploadBrandLogo);
      if (resetBtn) resetBtn.addEventListener('click', resetBrandLogo);
      if (fileInput) fileInput.addEventListener('change', function () { setBrandLogoStatus('', ''); });
    })();

    // Initial load
    setEventsActionsEnabled(false);
    updateEventStartLabel();
    updateMobileTopbarTitle(activeTab);
    updateMapApplyLabel();
    setPowerControlsState(false);
    const restartCancelBtn = document.getElementById('restartCountdownCancel');
    if (restartCancelBtn) restartCancelBtn.addEventListener('click', function () { cancelRestartCountdown(this); });
    setInterval(restartCountdownTick, 1000);
    restartCountdownSync();
    restartCountdownSyncTimer = setInterval(() => { if (pageVisible()) restartCountdownSync(); }, 5000);
    fetchStatusLogs();
    fetchMods();

    // Theme selector: persisted in localStorage and applied before first paint
    // by the inline boot script in <head>.
    const THEME_STORAGE_KEY = 'kunetska_theme';
    const THEME_IDS = ['graphite', 'ocean', 'emerald', 'motorsport', 'violet', 'liquid-glass', 'material', 'beamng-classic', 'beamng-modern', 'beamng-legacy'];
    function normalizeTheme(value) {
      const theme = String(value || '').toLowerCase();
      return THEME_IDS.indexOf(theme) >= 0 ? theme : 'beamng-classic';
    }
    function applyTheme(value, persist) {
      const theme = normalizeTheme(value);
      document.documentElement.dataset.theme = theme;
      const select = document.getElementById('dashboard-theme');
      if (select && select.value !== theme) select.value = theme;
      if (persist) {
        try { localStorage.setItem(THEME_STORAGE_KEY, theme); } catch (e) {}
      }
      return theme;
    }
    (function initThemeSelector() {
      const current = normalizeTheme(document.documentElement.dataset.theme || 'beamng-classic');
      document.documentElement.dataset.theme = current;
      const select = document.getElementById('dashboard-theme');
      if (select) {
        select.value = current;
        select.addEventListener('change', function () { applyTheme(select.value, true); });
      }
      window.addEventListener('storage', function (event) {
        if (event.key === THEME_STORAGE_KEY) applyTheme(event.newValue, false);
      });
    })();
