    // ================= CLIENT MODS & BULK ACTIONS =================
    const MOD_PREVIEW_PLACEHOLDER = '/static/img/placeholder-mod.svg';

    async function fetchMods() {
      const note = document.getElementById('mods-load-note');
      const noteText = document.getElementById('mods-load-note-text');
      const retry = document.getElementById('mods-retry');
      const badge = document.getElementById('mods-stale-badge');
      if (retry) retry.disabled = true;
      if (note) note.hidden = true;
      modsLoadError = '';
      if (!modsLoaded) renderCurrentModsView();
      try {
        const res = await fetch('/api/mods');
        if (!res.ok) {
          let detail = `HTTP ${res.status}`;
          try {
            const body = await res.json();
            if (body && body.error) detail = body.error;
          } catch (_) {}
          throw new Error(detail);
        }
        let d;
        try {
          d = await res.json();
        } catch (_) {
          throw new Error('сервер вернул не JSON');
        }
        rawActiveMods = Array.isArray(d.active_mods) ? d.active_mods : [];
        rawDisabledMods = Array.isArray(d.disabled_mods) ? d.disabled_mods : [];
        rawBackupMods = Array.isArray(d.backups) ? d.backups : [];
        modsLoaded = true;
        modsStale = false;
        modsLoadError = '';
        modsUpdatedAt = new Date().toLocaleTimeString(document.documentElement.lang === 'ru' ? 'ru-RU' : (document.documentElement.lang || 'en'), {hour: '2-digit', minute: '2-digit'});
        if (badge) badge.hidden = true;

        document.getElementById('fc-all').innerText = rawActiveMods.length + rawDisabledMods.length;
        document.getElementById('fc-active').innerText = rawActiveMods.length;
        document.getElementById('fc-disabled').innerText = rawDisabledMods.length;
        document.getElementById('fc-backup').innerText = rawBackupMods.length;
        const totalBytes = [...rawActiveMods, ...rawDisabledMods].reduce ( (sum, m) => sum + (Number(m.size) || 0), 0);
        const sizeRu = document.documentElement.lang === 'ru';
        const sizeUnit = totalBytes >= 1024 ** 3
          ? (totalBytes / 1024 ** 3).toFixed(2) + (sizeRu ? ' ГБ' : ' GB')
          : (totalBytes / 1024 ** 2).toFixed(1) + (sizeRu ? ' МБ' : ' MB');
        const tr = text => (window.ki18n ? window.ki18n.t(text) : text);
        const modCount = rawActiveMods.length + rawDisabledMods.length;
        const modUnit = pluralForm(modCount, {
          one: tr('мод'),
          few: tr('мода'),
          many: tr('модов'),
          other: tr('модов')
        });
        document.getElementById('mods-count-total-header').innerText = tr('{count} {unit} · {size}')
          .replace('{count}', modCount).replace('{unit}', modUnit).replace('{size}', sizeUnit);
        const warning = document.getElementById('mods-size-warning');
        warning.hidden = totalBytes <= 500 * 1024 ** 2;
        warning.textContent = 'Модпак больше 500 МБ: подключение игроков может занять больше времени.';

        renderCurrentModsView();
      } catch (e) {
        modsLoadError = e.message || 'неизвестная ошибка';
        modsStale = modsLoaded;
        if (badge) badge.hidden = !modsStale;
        if (note && noteText) {
          note.hidden = false;
          note.classList.toggle('is-error', !modsStale);
          note.classList.toggle('is-stale', modsStale);
          noteText.textContent = modsStale
            ? `Не удалось обновить список модов (${modsLoadError}). Показаны данные, загруженные в ${modsUpdatedAt}.`
            : `Не удалось загрузить список модов: ${modsLoadError}`;
        }
        renderCurrentModsView();
      } finally {
        if (retry) retry.disabled = false;
      }
    }

    function setModsFilter(f) {
      if (currentFilter !== f) selectedMods.clear();
      currentFilter = f;
      document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
      document.getElementById(`filter-btn-${f}`).classList.add('active');
      renderCurrentModsView();
    }

    function onModSearchInput() {
      selectedMods.clear();
      renderCurrentModsView();
    }

    function getFilteredModsList() {
      let list = [];
      if (currentFilter === 'all') {
        list = [...rawActiveMods, ...rawDisabledMods];
      } else if (currentFilter === 'active') {
        list = [...rawActiveMods];
      } else if (currentFilter === 'disabled') {
        list = [...rawDisabledMods];
      } else if (currentFilter === 'backup') {
        list = [...rawBackupMods];
      }

      const q = (document.getElementById('modSearch').value || '').trim().toLowerCase();
      if (q) {
        list = list.filter(m => m.name.toLowerCase().includes(q));
      }

      // Sort
      list.sort((a, b) => {
        let valA, valB;
        if (sortCol === 'name') {
          return sortDir === 'asc'
            ? a.name.localeCompare(b.name, undefined, {numeric: true})
            : b.name.localeCompare(a.name, undefined, {numeric: true});
        } else if (sortCol === 'size') {
          valA = a.size || 0; valB = b.size || 0;
          return sortDir === 'asc' ? valA - valB : valB - valA;
        } else if (sortCol === 'mtime') {
          valA = a.mtime_ts || 0; valB = b.mtime_ts || 0;
          return sortDir === 'asc' ? valA - valB : valB - valA;
        }
        return 0;
      });

      return list;
    }

    function setSortCol(col) {
      if (sortCol === col) {
        sortDir = sortDir === 'asc' ? 'desc' : 'asc';
      } else {
        sortCol = col;
        sortDir = (col === 'mtime' || col === 'size') ? 'desc' : 'asc';
      }
      updateSortHeaderUI();
      renderCurrentModsView();
    }

    function updateSortHeaderUI() {
      ['name', 'size', 'mtime'].forEach(c => {
        const th = document.getElementById(`th-mod-${c}`);
        const ind = document.getElementById(`sort-ind-${c}`);
        if (!th || !ind) return;
        if (sortCol === c) {
          th.classList.add('active-sort');
          th.setAttribute('aria-sort', sortDir === 'asc' ? 'ascending' : 'descending');
          ind.innerText = sortDir === 'asc' ? '▲' : '▼';
        } else {
          th.classList.remove('active-sort');
          th.setAttribute('aria-sort', 'none');
          ind.innerText = '↕';
        }
      });
    }

    function buildModPreviewUrl(item, variant) {
      if (!item) return MOD_PREVIEW_PLACEHOLDER;
      if (item.preview_url) return item.preview_url;
      // Missing preview is an expected state for zips without a vehicle thumbnail.
      if (item.has_preview === false) return MOD_PREVIEW_PLACEHOLDER;
      const file = item.zip || item.name || (item.id ? String(item.id).split('::')[0] : '');
      if (!file) return MOD_PREVIEW_PLACEHOLDER;
      const stamp = item.mtime_ts || item.mtime;
      const v = stamp ? `&v=${encodeURIComponent(stamp)}` : '';
      return `/api/mods/preview?file=${encodeURIComponent(file)}&variant=${encodeURIComponent(variant || 'icon')}${v}`;
    }

    function renderCurrentModsView() {
      const list = getFilteredModsList();
      const tbody = document.getElementById('modsTableBody');
      const tr = text => (window.ki18n ? window.ki18n.t(text) : text);

      if (list.length === 0) {
        let emptyText = tr('Моды не найдены');
        if (!modsLoaded) {
          emptyText = modsLoadError
            ? tr('Не удалось загрузить моды. Нажмите «Повторить».')
            : tr('Загрузка списка модов…');
        }
        tbody.innerHTML = `<tr><td colspan="8" style="text-align: center; color: var(--text-muted); padding: 18px;">${emptyText}</td></tr>`;
        updateSelectionUI();
        return;
      }

      tbody.innerHTML = list.map(m => {
        const isChecked = selectedMods.has(m.name);
        const isBackup = currentFilter === 'backup';
        const isAct = m.enabled === true;
        const isProtected = m.protected === true;
        const protectedTitle = 'Служебный архив сервера — переключение и удаление через панель запрещены';

        const statusTitle = isBackup ? 'Бэкап' : (isAct ? 'Активен' : 'Отключён');
        const statusDot = isBackup ? 'is-backup' : (isAct ? 'is-on' : 'is-off');
        const statusText = (currentFilter === 'all')
          ? `<span>${isBackup ? 'бэкап' : (isAct ? 'активен' : 'отключён')}</span>`
          : '';
        const statusCell = `<span class="mod-state" title="${statusTitle}" aria-label="${statusTitle}"><span class="mod-state-dot ${statusDot}"></span>${statusText}</span>`;

        const toggleLabel = isAct ? 'Отключить' : 'Включить';
        // Mod management (toggle, restore, delete) is admin-only.
        const toggleBtn = !hasRole('admin')
          ? ''
          : (isProtected
            ? `<button class="btn btn-sm row-action row-action--wide" disabled title="${protectedTitle}">Системный</button>`
            : (isBackup
              ? `<button class="btn btn-sm row-action btn-icon" onclick="restoreBackup('${escapeJs(m.name)}', this)" title="Восстановить мод из бэкапа" aria-label="Восстановить ${escapeHtml(m.name)} из бэкапа"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><polyline points="1 4 1 10 7 10"/><path d="M3.51 15a9 9 0 1 0 2.13-9.36L1 10"/></svg></button>`
              : `<button class="btn btn-sm row-action row-action--wide" onclick="toggleSingleMod('${escapeJs(m.name)}', ${!isAct}, this)" title="${toggleLabel} мод" aria-label="${toggleLabel} ${escapeHtml(m.name)}">${toggleLabel}</button>`));
        const nameBadge = isProtected
          ? `<span class="ev-subtle" style="margin-left:6px; font-size:11px; color:var(--text-muted);" title="${protectedTitle}">системный</span>`
          : '';
        const versionWarning = m.version_mismatch
          ? `<div class="p0-note is-warn">${escapeHtml(tr('Несовпадение версий'))} · ${escapeHtml(tr('Сервер'))}: ${escapeHtml(m.bundle_version)}</div>`
          : '';
        const deleteBtn = hasRole('admin')
          ? `<button class="btn btn-sm row-action row-action--danger btn-icon" onclick="deleteSingleMod('${escapeJs(m.name)}', this)" ${isProtected ? 'disabled' : ''} title="Удалить мод" aria-label="Удалить ${escapeHtml(m.name)}"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg></button>`
          : '';

        return `
          <tr title="${escapeHtml([m.title, m.author].filter(Boolean).join(' · '))}">
            <td style="text-align: center;">
              <input type="checkbox" class="custom-check row-mod-check" data-name="${escapeHtml(m.name)}" ${isChecked ? 'checked' : ''} ${isProtected ? 'disabled' : ''} aria-label="Выбрать ${escapeHtml(m.name)}" onchange="onRowCheckChange('${escapeJs(m.name)}', this.checked)">
            </td>
            <td style="width: 56px; padding: 6px 4px;">
              <img class="mod-thumb" src="${escapeHtml(buildModPreviewUrl(m, 'icon'))}" alt="" width="48" height="48" loading="lazy" decoding="async"
                   style="width: 48px; height: 48px; object-fit: cover; display: block; border-radius: var(--radius-small); background: var(--thumb-bg); border: 1px solid var(--card-border);"
                   onerror="this.onerror=null; this.src='/static/img/placeholder-mod.svg';">
            </td>
            <td class="mod-name-cell"><strong data-i18n-skip style="color: var(--text-strong);">${escapeHtml(m.name)}</strong>${nameBadge}${versionWarning}</td>
            <td>${escapeHtml(m.version || '—')}</td>
            <td style="color: var(--terminal-text);">${escapeHtml(m.size_str)} ${m.size >= 200 * 1024 ** 2 ? '<span class="p0-kind">крупный</span>' : ''}</td>
            <td style="color: var(--text-dim);">${escapeHtml(m.mtime)}</td>
            <td class="mods-status-cell">${statusCell}</td>
            <td class="mods-actions-cell">
              <div class="row-actions">
                ${toggleBtn}
                <a href="/api/mods/download/${encodeURIComponent(m.name)}" class="btn btn-sm row-action" title="Скачать мод" aria-label="Скачать ${escapeHtml(m.name)}">Скачать</a>
                ${deleteBtn}
              </div>
            </td>
          </tr>
        `;
      }).join('');

      updateSelectionUI();
    }

    // Selection Logic
    function onRowCheckChange(name, checked) {
      if (checked) selectedMods.add(name);
      else selectedMods.delete(name);
      updateSelectionUI();
    }

    function toggleSelectAllMods(checked) {
      const list = getFilteredModsList();
      if (checked) {
        list.forEach(m => { if (!m.protected) selectedMods.add(m.name); });
      } else {
        list.forEach(m => selectedMods.delete(m.name));
      }
      renderCurrentModsView();
    }

    function updateSelectionUI() {
      const cnt = selectedMods.size;
      document.getElementById('selectedModsCount').innerText = cnt;
      document.getElementById('selectedModsLocation').textContent = currentFilter === 'backup' ? 'бэкапы' : 'клиентские моды';

      const bar = document.getElementById('bulkActionsBar');
      if (bar) bar.dataset.count = String(cnt);
      document.querySelectorAll('.bulk-count').forEach(el => { el.textContent = `(${cnt})`; });
      document.querySelectorAll('.bulk-action-btn').forEach(btn => { btn.disabled = cnt === 0; });

      const list = getFilteredModsList().filter(m => !m.protected);
      const allCheck = document.getElementById('selectAllCheckbox');
      if (list.length > 0 && list.every(m => selectedMods.has(m.name))) {
        allCheck.checked = true;
      } else {
        allCheck.checked = false;
      }
      const visibleSelected = list.filter(m => selectedMods.has(m.name)).length;
      allCheck.indeterminate = visibleSelected > 0 && visibleSelected < list.length;
      allCheck.disabled = !list.length;
    }

    // Single Toggle
    async function toggleSingleMod(filename, enable, btn) {
      if (!await confirmRestart(`${enable ? 'Включить' : 'Отключить'} мод ${filename}?`)) return;
      return withBusy(btn, async () => {
        try {
          const d = await api('/api/mods/toggle', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({filename, enable, restart: true}),
            timeout: 30000
          });
          const scheduled = applyScheduledRestart(d);
          toast(`Мод ${filename}: ${enable ? 'включен' : 'отключен'}${scheduled ? '. Отсчёт перезапуска запущен.' : ''}`, 'success');
          fetchMods();
        } catch (e) {
          if (handleRestartConflict(e)) return;
          toast(`Ошибка переключения мода: ${e.message}`, 'error');
        }
      });
    }

    // Batch Action
    async function batchAction(action) {
      if (selectedMods.size === 0) {
        toast('Выберите хотя бы один мод чекбоксом', 'warning');
        return;
      }

      const allMods = [...rawActiveMods, ...rawDisabledMods, ...rawBackupMods];
      const names = Array.from(selectedMods).filter(name => {
        const item = allMods.find(m => m.name === name);
        return !(item && item.protected);
      });
      if (names.length === 0) {
        toast('Выбраны только системные архивы — действие отменено', 'warning');
        return;
      }
      const isBackup = currentFilter === 'backup';
      const actionLabels = {
        'enable': 'включить',
        'disable': 'отключить',
        'delete': isBackup ? 'удалить из бэкапов (активные моды затронуты не будут)' : 'безвозвратно удалить',
        'backup': 'переместить в бэкап'
      };
      const nameList = names.slice(0, 8).map(n => `«${n}»`).join(', ')
        + (names.length > 8 ? ` и ещё ${names.length - 8}` : '');
      let ok;
      if (action === 'delete') {
        ok = isBackup
          ? await confirmDestructive(
            'Удалить бэкапы?',
            `Будут удалены безвозвратно ${names.length} бэкап(ов): ${nameList}.\nАктивные моды на сервере не изменятся.`,
            'Удалить бэкапы'
          )
          : await confirmDeletion({
            title: 'Удалить моды?',
            text: `Будут удалены безвозвратно ${names.length} мод(ов): ${nameList}.\nВосстановить их можно только повторной загрузкой файлов.`,
            okLabel: 'Удалить моды',
            restart: true
          });
      } else {
        ok = isBackup
          ? await uiConfirm(`Вы действительно хотите ${actionLabels[action] || action} выбранные моды (${names.length} шт.)?`, { title: 'Действие с модами', okLabel: 'Подтвердить', tone: action === 'delete' ? 'danger' : 'primary' })
          : await confirmRestart(`${actionLabels[action] || action} выбранные моды (${names.length} шт.)?`);
      }
      if (!ok) return;

      toast(`Обработка ${names.length} модов...`, 'info');
      try {
        const res = await fetch('/api/mods/batch-action', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            action,
            filenames: names,
            location: isBackup ? 'backup' : 'client',
            restart: !isBackup
          })
        });
        const d = await res.json();
        if (d.success) {
          const scheduled = applyScheduledRestart(d);
          toast(`Успешно обработано: ${d.processed} модов${scheduled ? '. Отсчёт перезапуска запущен.' : '!'}`, 'success');
          selectedMods.clear();
          fetchMods();
        } else {
          applyScheduledRestart(d);
          toast(d.error || 'Ошибка групповой операции', 'error');
        }
      } catch (e) {
        toast('Ошибка групповой операции', 'error');
      }
    }

    async function deleteSingleMod(filename, btn) {
      const isBackup = currentFilter === 'backup';
      const target = [...rawActiveMods, ...rawDisabledMods, ...rawBackupMods].find(m => m.name === filename);
      if (target && target.protected) {
        toast('Системный архив удалить нельзя', 'warning');
        return;
      }
      const ok = isBackup
        ? await confirmDestructive(
          'Удалить бэкап?',
          `Бэкап «${filename}» будет удалён безвозвратно.\nАктивный мод на сервере не изменится, но восстановить этот бэкап больше не получится.`,
          'Удалить бэкап'
        )
        : await confirmDeletion({
          title: 'Удалить мод?',
          text: `Архив «${filename}» будет удалён с сервера безвозвратно.\nИгрокам он перестанет выдаваться; восстановить можно только повторной загрузкой файла.`,
          okLabel: 'Удалить мод',
          restart: true
        });
      if (!ok) return;
      return withBusy(btn, async () => {
        try {
          const d = await api('/api/mods/delete-permanent', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              filename,
              location: isBackup ? 'backup' : 'client',
              restart: !isBackup
            }),
            timeout: 30000
          });
          const scheduled = applyScheduledRestart(d);
          selectedMods.delete(filename);
          toast(`${isBackup ? 'Бэкап' : 'Мод'} ${filename} удален${scheduled ? '. Отсчёт перезапуска запущен.' : ''}`, 'success');
          fetchMods();
        } catch (e) {
          if (handleRestartConflict(e)) return;
          toast(`Ошибка удаления: ${e.message}`, 'error');
        }
      });
    }

    async function restoreBackup(filename, btn) {
      if (!await confirmRestart(`Восстановить ${filename}?`)) return;
      return withBusy(btn, async () => {
        try {
          const d = await api('/api/mods/restore', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({filename, restart: true}),
            timeout: 30000
          });
          const scheduled = applyScheduledRestart(d);
          toast(`${filename} восстановлен${scheduled ? '. Отсчёт перезапуска запущен.' : '!'}`, 'success');
          fetchMods();
        } catch (e) {
          if (handleRestartConflict(e)) return;
          toast(`Ошибка восстановления: ${e.message}`, 'error');
        }
      });
    }

    async function uploadSingleMod(file) {
      if (!file) return;
      if (!await confirmRestart(`Загрузить ${file.name}?`)) return;
      const formData = new FormData();
      formData.append('file', file);
      formData.append('restart', 'true');
      try {
        const d = await uploadModWithProgress(formData);
        const scheduled = applyScheduledRestart(d);
        toast(`Мод ${d.filename} загружен${scheduled ? '. Отсчёт перезапуска запущен.' : '!'}`, 'success');
        fetchMods();
      } catch (e) {
        if (handleRestartConflict(e)) return;
        toast(`Ошибка загрузки: ${e.message}`, 'error');
      } finally {
        document.getElementById('modUploadProgress').hidden = true;
        document.getElementById('modSingleFileInput').value = '';
      }
    }

    let modUploadRequest = null;
    function cancelModUpload() { if (modUploadRequest) modUploadRequest.abort(); }
    function uploadModWithProgress(formData) {
      return new Promise((resolve, reject) => {
        const xhr = modUploadRequest = new XMLHttpRequest();
        document.getElementById('modUploadProgress').hidden = false;
        xhr.open('POST', '/api/mods/upload');
        xhr.upload.onprogress = e => {
          const unit = document.documentElement.lang === 'ru' ? ' МБ' : ' MB';
          document.getElementById('modUploadText').textContent = `${window.ki18n ? window.ki18n.t('Передано') : 'Передано'} ${(e.loaded / 1024 ** 2).toFixed(1)} / ${(e.total / 1024 ** 2).toFixed(1)}${unit}`;
        };
        xhr.onload = () => {
          modUploadRequest = null;
          let data = {}; try { data = JSON.parse(xhr.responseText); } catch (_) {}
          if (xhr.status >= 200 && xhr.status < 300 && data.success) resolve(data);
          else {
            const error = new Error(xhr.status === 413 ? 'Файл превышает допустимый размер (2 ГБ).' : (data.error || `HTTP ${xhr.status}`));
            error.status = xhr.status;
            error.data = data;
            reject(error);
          }
        };
        xhr.onerror = () => { modUploadRequest = null; reject(new Error('Ошибка сети')); };
        xhr.onabort = () => { modUploadRequest = null; reject(new Error('Загрузка отменена; сервер мог уже получить файл')); };
        xhr.send(formData);
      });
    }

    // Folder Sync
    async function onSyncFolderSelected(fileList) {
      if (!fileList || fileList.length === 0) return;
      const filesInfo = [];
      syncSelectedFiles = [];
      for (let i = 0; i < fileList.length; i++) {
        const file = fileList[i];
        if (file.name.endsWith('.zip')) {
          syncSelectedFiles.push(file);
          filesInfo.push({name: file.name, size: file.size, mtime: Math.floor(file.lastModified / 1000)});
        }
      }

      if (filesInfo.length === 0) return toast('В папке нет .zip модов', 'warning');
      toast(`Сравнение ${filesInfo.length} модов...`, 'info');

      try {
        const res = await fetch('/api/mods/sync-diff', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({files: filesInfo})
        });
        const diff = await res.json();
        renderSyncDiff(diff);
      } catch (e) {
        toast('Ошибка сравнения', 'error');
      }
    }

    let lastSyncDiff = null;
    function renderSyncDiff(diff) {
      lastSyncDiff = diff;
      const panel = document.getElementById('syncDiffPanel');
      panel.style.display = 'block';
      const syncTools = document.getElementById('modsSyncTools');
      if (syncTools) syncTools.open = true;
      syncFilesToUpload = diff.to_upload;

      const summary = document.getElementById('syncDiffSummary');
      summary.innerHTML = diff.to_upload.length > 0
        ? `${escapeHtml(window.ki18n.t('К передаче:'))} <span style="color: var(--accent-bright);">${diff.to_upload.length} ${escapeHtml(window.ki18n.t('модов'))}</span> (${escapeHtml(diff.to_upload_size_str)}) · ${escapeHtml(window.ki18n.t('Актуально:'))} ${diff.already_synced.length}`
        : escapeHtml(window.ki18n.t('Все {count} модов уже синхронизированы.').replace('{count}', diff.already_synced.length));

      document.getElementById('syncDiskInfo').innerHTML = `${escapeHtml(window.ki18n.t('Свободно на сервере:'))} <strong>${escapeHtml(diff.disk_free_str)}</strong>`;
      document.getElementById('btnStartSync').style.display = diff.to_upload.length > 0 ? 'inline-flex' : 'none';

      const tbody = document.getElementById('syncDiffTableBody');
      if (diff.to_upload.length === 0) {
        tbody.innerHTML = '<tr><td colspan="3" style="text-align: center; color: var(--text-muted); padding: 12px;">' + escapeHtml(window.ki18n ? window.ki18n.t('Все файлы актуальны') : 'Все файлы актуальны') + '</td></tr>';
        return;
      }
      tbody.innerHTML = diff.to_upload.map(item => {
        const statusLabel = item.status === 'new' ? 'Новый мод' : (item.status === 'update' ? 'Обновление' : item.status_label);
        const shownStatus = window.ki18n ? window.ki18n.t(statusLabel) : statusLabel;
        return `
        <tr>
          <td><strong style="color: var(--text-strong);">${escapeHtml(item.name)}</strong></td>
          <td style="color: var(--terminal-text);">${escapeHtml(item.size_str)}</td>
          <td><span class="badge-mod-act">${escapeHtml(shownStatus)}</span></td>
        </tr>
      `;
      }).join('');
    }

    let syncRunning = false;
    function cancelSyncDiff() {
      if (syncRunning) return;
      document.getElementById('syncDiffPanel').style.display = 'none';
      lastSyncDiff = null;
      document.getElementById('folderSyncInput').value = '';
      syncFilesToUpload = [];
      syncSelectedFiles = [];
    }

    async function startSyncProcess() {
      if (syncRunning || syncFilesToUpload.length === 0) return;
      syncRunning = true;
      if (!await confirmRestart('Загрузить выбранные файлы?')) { syncRunning = false; return; }
      const fileMap = {};
      for (const f of syncSelectedFiles) fileMap[f.name] = f;

      document.getElementById('syncProgressContainer').style.display = 'block';
      document.getElementById('btnStartSync').disabled = true;

      const total = syncFilesToUpload.length;
      let uploaded = 0;
      const uploadedNames = [];
      const errors = [];
      for (let i = 0; i < total; i++) {
        const item = syncFilesToUpload[i];
        const fileObj = fileMap[item.name];
        if (!fileObj) { errors.push(`${item.name}: файл не найден`); continue; }

        document.getElementById('syncCurrentFile').innerText = `[${i + 1}/${total}] ${item.name} (${item.size_str})`;
        const pct = Math.round((i / total) * 100);
        document.getElementById('syncProgressFill').style.transform = `scaleX(${pct / 100})`;
        document.getElementById('syncProgressStats').innerText = `${pct}%`;

        const formData = new FormData();
        formData.append('file', fileObj);
        formData.append('restart', 'false');
        try {
          const res = await fetch('/api/mods/upload', {method: 'POST', body: formData});
          let data = {}; try { data = await res.json(); } catch (_) {}
          if (!res.ok || !data.success) throw new Error(res.status === 413 ? 'превышен лимит размера' : (data.error || `HTTP ${res.status}`));
          uploaded++;
          uploadedNames.push(item.name);
        } catch (e) {
          errors.push(`${item.name}: ${e.message}`);
        }
      }

      document.getElementById('syncProgressFill').style.transform = 'scaleX(1)';
      document.getElementById('syncProgressStats').innerText = '100%';
      let restartError = '';
      if (uploaded) {
        try {
          const syncRestart = await api('/api/server/action', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({action: 'restart'}), timeout: 30000});
          if (syncRestart && syncRestart.restart) restartCountdownApply(syncRestart.restart);
        } catch (e) {
          if (handleRestartConflict(e)) {
            restartError = ' Перезапуск уже был запланирован.';
          } else {
            restartError = ` Перезапуск не подтверждён: ${e.message}. Проверьте состояние сервера.`;
          }
        }
      }
      document.getElementById('syncDiffSummary').textContent = `Загружено ${uploaded} из ${total}. Ошибок: ${errors.length}.${restartError}`;
      document.getElementById('syncDiskInfo').textContent = (uploadedNames.length ? 'Загружены: ' + uploadedNames.join(', ') + '. ' : '') + (errors.length ? 'Ошибки: ' + errors.join(' · ') : '');
      document.getElementById('btnStartSync').disabled = false;
      syncRunning = false;
      toast(`Загружено ${uploaded} из ${total}; ошибок: ${errors.length}.${restartError}`, errors.length || restartError ? 'error' : 'success');
      fetchMods();
    }

    // ================= SERVER PLUGINS =================
    async function fetchServerPlugins() {
      const note = document.getElementById('server-plugins-note');
      const noteText = document.getElementById('server-plugins-note-text');
      const retry = document.getElementById('server-plugins-retry');
      const badge = document.getElementById('server-plugins-stale-badge');
      if (retry) retry.disabled = true;
      if (note) note.hidden = true;
      serverPluginsLoadError = '';
      if (!serverPluginsLoaded) renderServerPluginsTable();
      try {
        const res = await fetch('/api/server-plugins');
        if (!res.ok) {
          let detail = `HTTP ${res.status}`;
          try {
            const body = await res.json();
            if (body && body.error) detail = body.error;
          } catch (_) {}
          throw new Error(detail);
        }
        let d;
        try {
          d = await res.json();
        } catch (_) {
          throw new Error('сервер вернул не JSON');
        }
        serverPlugins = Array.isArray(d.plugins) ? d.plugins : [];
        serverPluginsLoaded = true;
        serverPluginsStale = false;
        serverPluginsLoadError = '';
        serverPluginsUpdatedAt = new Date().toLocaleTimeString(document.documentElement.lang || undefined, {hour: '2-digit', minute: '2-digit'});
        if (badge) badge.hidden = true;
        renderServerPluginsTable();
      } catch (e) {
        serverPluginsLoadError = e.message || 'неизвестная ошибка';
        serverPluginsStale = serverPluginsLoaded;
        if (badge) badge.hidden = !serverPluginsStale;
        if (note && noteText) {
          note.hidden = false;
          note.classList.toggle('is-error', !serverPluginsStale);
          note.classList.toggle('is-stale', serverPluginsStale);
          noteText.textContent = serverPluginsStale
            ? `Не удалось обновить список плагинов (${serverPluginsLoadError}). Показаны данные, загруженные в ${serverPluginsUpdatedAt}.`
            : `Не удалось загрузить серверные плагины: ${serverPluginsLoadError}`;
        }
        renderServerPluginsTable();
      } finally {
        if (retry) retry.disabled = false;
      }
    }

    function renderServerPluginsTable() {
      const tbody = document.getElementById('serverPluginsTableBody');
      if (!serverPluginsLoaded) {
        const tr = text => (window.ki18n ? window.ki18n.t(text) : text);
        const message = serverPluginsLoadError
          ? tr('Не удалось загрузить серверные плагины. Нажмите «Повторить».')
          : tr('Загрузка серверных плагинов...');
        tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 18px;">${message}</td></tr>`;
        return;
      }
      if (serverPlugins.length === 0) {
        const emptyLabel = window.ki18n ? window.ki18n.t('Серверные плагины не найдены') : 'Серверные плагины не найдены';
        tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: var(--text-muted); padding: 18px;">${emptyLabel}</td></tr>`;
        return;
      }

      tbody.innerHTML = serverPlugins.map(p => {
        const isAct = p.enabled === true;
        const protectedPlugin = p.name.toLowerCase() === 'kunetskaevents';
        const purposes = {kunetskaevents: 'Заезды, игровые события и синхронизация времени. Основной плагин; отключение нарушит работу панели и событий.', bap: 'Серверное администрирование; отключение уберёт его команды и функции.', graphiteaudioplayer_server: 'Воспроизведение аудио на сервере.'};
        const statusCell = `<span class="mod-state" title="${isAct ? 'Включён' : 'Отключён'}" aria-label="${isAct ? 'Включён' : 'Отключён'}"><span class="mod-state-dot ${isAct ? 'is-on' : 'is-off'}"></span><span>${isAct ? 'включён' : 'отключён'}</span></span>`;

        return `
          <tr>
            <td><strong data-i18n-skip style="color: var(--text-strong); font-size: 13px;">${escapeHtml(p.name)}</strong></td>
            <td ${purposes[p.name.toLowerCase()] ? '' : 'data-i18n-skip'} style="color: var(--text-muted); font-size: 11.5px; font-family: var(--font);">${escapeHtml(purposes[p.name.toLowerCase()] || p.desc || 'Описание отсутствует')}</td>
            <td style="color: var(--terminal-text);">${escapeHtml(p.size_str)}</td>
            <td>${statusCell}</td>
            <td class="plugin-actions-cell">
              <div class="row-actions">
                <button class="btn btn-sm row-action row-action--wide" ${protectedPlugin && isAct ? 'disabled' : ''} onclick="toggleServerPlugin('${escapeJs(p.name)}', ${!isAct})" title="${isAct ? 'Отключить' : 'Включить'} плагин" aria-label="${isAct ? 'Отключить' : 'Включить'} ${escapeHtml(p.name)}">
                  ${isAct ? 'Отключить' : 'Включить'}
                </button>
                <button class="btn btn-sm row-action" onclick="openPluginEditorModal('${escapeJs(p.name)}', this)" title="Открыть файлы плагина" aria-label="Открыть файлы ${escapeHtml(p.name)}">Файлы</button>
                <button class="btn btn-sm row-action row-action--danger btn-icon" ${protectedPlugin ? 'disabled' : ''} onclick="deleteServerPlugin('${escapeJs(p.name)}')" title="Удалить плагин" aria-label="Удалить ${escapeHtml(p.name)}"><svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><line x1="10" y1="11" x2="10" y2="17"/><line x1="14" y1="11" x2="14" y2="17"/></svg></button>
              </div>
            </td>
          </tr>
        `;
      }).join('');
    }

    async function toggleServerPlugin(name, enable) {
      if (!await confirmRestart(`${enable ? 'Включить' : 'Отключить'} плагин ${name}?`)) return;
      try {
        const res = await fetch('/api/server-plugins/toggle', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({name, enable, restart: true})
        });
        const d = await res.json().catch(() => ({}));
        if (res.ok && d.success) {
          const scheduled = applyScheduledRestart(d);
          toast(`Плагин ${name}: ${enable ? 'включен' : 'отключен'}${scheduled ? '. Отсчёт перезапуска запущен.' : ''}`, 'success');
          fetchServerPlugins();
          updateStatus();
        } else if (d && d.code === 'restart_scheduled') {
          applyScheduledRestart(d);
          toast(d.error || 'Перезапуск уже запланирован.', 'warning');
        } else {
          toast(d && d.error ? d.error : 'Ошибка изменения статуса плагина', 'error');
        }
      } catch (e) {
        toast('Ошибка изменения статуса плагина', 'error');
      }
    }

    async function deleteServerPlugin(name) {
      const target = serverPlugins.find(p => p.name === name);
      if (target && target.name.toLowerCase() === 'kunetskaevents') {
        toast('Системный плагин KunetskaEvents удалить нельзя', 'warning');
        return;
      }
      const ok = await confirmDeletion({
        title: 'Удалить серверный плагин?',
        text: `Папка плагина «${name}» и все его файлы будут удалены с сервера безвозвратно.\nЕсли плагин включён, после перезапуска он перестанет работать.`,
        okLabel: 'Удалить плагин',
        restart: true
      });
      if (!ok) return;
      try {
        const d = await api('/api/server-plugins/batch', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({action: 'delete', names: [name], restart: true})
        });
        const scheduled = applyScheduledRestart(d);
        toast(`Плагин ${name} удален${scheduled ? '. Отсчёт перезапуска запущен.' : ''}`, 'success');
        fetchServerPlugins();
      } catch (e) {
        if (handleRestartConflict(e)) return;
        toast('Ошибка удаления плагина', 'error');
      }
    }

    async function uploadServerPlugin(file) {
      if (!file) return;
      if (!await confirmRestart(`Загрузить плагин ${file.name}?`)) return;
      toast(`Загрузка плагина ${file.name}...`, 'info');
      const formData = new FormData();
      formData.append('file', file);
      formData.append('restart', 'true');
      try {
        const res = await fetch('/api/server-plugins/upload', {method: 'POST', body: formData});
        const d = await res.json().catch(() => ({}));
        if (res.ok && d.success) {
          const scheduled = applyScheduledRestart(d);
          toast(`Плагин ${d.name} установлен${scheduled ? '. Отсчёт перезапуска запущен.' : '!'}`, 'success');
          fetchServerPlugins();
        } else if (d && d.code === 'restart_scheduled') {
          applyScheduledRestart(d);
          toast(d.error || 'Перезапуск уже запланирован.', 'warning');
        } else {
          throw new Error(d.error || `HTTP ${res.status}`);
        }
      } catch (e) {
        toast(`Ошибка загрузки плагина: ${e.message}`, 'error');
      }
    }

    // Server Plugin Editor Modal
    function openPluginEditorModal(pluginName, invoker) {
      currentEditingPlugin = pluginName;
      const p = serverPlugins.find(x => x.name === pluginName);
      if (!p) return;

      const editorTitle = window.ki18n
        ? window.ki18n.t('Редактор плагина: {name}').replace('{name}', pluginName)
        : `Редактор плагина: ${pluginName}`;
      document.getElementById('modalEditorTitle').innerText = editorTitle;
      const sel = document.getElementById('modalFileSelect');
      sel.innerHTML = p.files.map(f => `<option value="${escapeHtml(f)}">${escapeHtml(f)}</option>`).join('');

      const defaultFile = p.files.includes('config.lua') ? 'config.lua' : (p.files[0] || 'main.lua');
      sel.value = defaultFile;
      loadPluginFile(defaultFile);

      pluginModalReturnFocus = invoker || document.activeElement;
      p0SetModalOpen(document.getElementById('pluginEditorModal'), true);
      const content = document.getElementById('modalEditorContent');
      if (content) content.focus();
    }

    function closePluginEditorModal() {
      const modal = document.getElementById('pluginEditorModal');
      const wasOpen = p0ModalIsOpen(modal);
      if (modal) p0SetModalOpen(modal, false);
      currentEditingPlugin = null;
      if (wasOpen && pluginModalReturnFocus && document.contains(pluginModalReturnFocus)) {
        pluginModalReturnFocus.focus();
      }
      pluginModalReturnFocus = null;
    }

    function getPluginModalFocusable() {
      const modal = document.getElementById('pluginEditorModal');
      if (!modal) return [];
      return Array.from(modal.querySelectorAll(
        'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'
      )).filter(el => el.getClientRects().length > 0);
    }

    function trapPluginModalFocus(event) {
      const modal = document.getElementById('pluginEditorModal');
      if (!modal) return;
      const nodes = getPluginModalFocusable();
      if (!nodes.length) {
        event.preventDefault();
        return;
      }
      const first = nodes[0];
      const last = nodes[nodes.length - 1];
      const active = document.activeElement;
      if (event.shiftKey && (active === first || !modal.contains(active))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (active === last || !modal.contains(active))) {
        event.preventDefault();
        first.focus();
      }
    }

    const pluginEditorModalEl = document.getElementById('pluginEditorModal');
    if (pluginEditorModalEl) {
      pluginEditorModalEl.addEventListener('click', (event) => {
        if (event.target === event.currentTarget) closePluginEditorModal();
      });
    }

    async function loadPluginFile(filename) {
      if (!currentEditingPlugin) return;
      const pathEl = document.getElementById('modalEditorPath');
      const contentEl = document.getElementById('modalEditorContent');
      if (pathEl) pathEl.innerText = `${currentEditingPlugin}/${filename}`;
      try {
        const res = await fetch(`/api/server-plugins/file?plugin=${encodeURIComponent(currentEditingPlugin)}&file=${encodeURIComponent(filename)}`);
        const d = await res.json().catch(() => ({}));
        if (!res.ok || (d && d.error)) {
          const msg = (d && d.error) || `HTTP ${res.status}`;
          if (contentEl) contentEl.value = '';
          if (pathEl) pathEl.innerText = `${currentEditingPlugin}/${filename} — ошибка загрузки: ${msg}`;
          toast(`Ошибка загрузки файла плагина: ${msg}`, 'error');
          return;
        }
        if (contentEl) contentEl.value = d.content || '';
      } catch (e) {
        console.error(e);
        const msg = (e && e.message) || String(e);
        if (contentEl) contentEl.value = '';
        if (pathEl) pathEl.innerText = `${currentEditingPlugin}/${filename} — ошибка загрузки: ${msg}`;
        toast(`Ошибка загрузки файла плагина: ${msg}`, 'error');
      }
    }

    async function saveCurrentPluginFile() {
      if (!currentEditingPlugin) return;
      if (!await confirmRestart('Сохранить файл плагина?')) return;
      const filename = document.getElementById('modalFileSelect').value;
      const content = document.getElementById('modalEditorContent').value;
      toast('Сохранение файла плагина...', 'info');
      try {
        const res = await fetch('/api/server-plugins/file', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({plugin: currentEditingPlugin, file: filename, content, restart: true})
        });
        const d = await res.json().catch(() => ({}));
        if (res.ok && d.success) {
          const scheduled = applyScheduledRestart(d);
          toast(`Файл ${filename} сохранен${scheduled ? '. Отсчёт перезапуска запущен.' : ' и применен!'}`, 'success');
          closePluginEditorModal();
        } else if (d && d.code === 'restart_scheduled') {
          applyScheduledRestart(d);
          toast(d.error || 'Перезапуск уже запланирован.', 'warning');
        } else {
          toast(d && d.error ? d.error : 'Ошибка сохранения файла', 'error');
        }
      } catch (e) {
        toast('Ошибка сохранения файла', 'error');
      }
    }

