    // ================= LIVE LOG RENDERING =================
    // Incremental renderer: appends only new lines, keeps existing nodes intact so
    // text selection survives polling, and caps the node count by trimming the top.
    function logsTr(text) {
      return window.ki18n && typeof window.ki18n.t === 'function' ? window.ki18n.t(text) : text;
    }
    function chatTr(text) {
      return logsTr(text);
    }
    const logRenderState = new WeakMap();
    const chatRenderState = new WeakMap();
    let logQuery = '';
    let lastLogSearchInfo = { query: '', matches: 0, scanned: 0 };
    const logLiveStates = {};
    const LOG_ICON_PAUSE = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" stroke="none" aria-hidden="true" focusable="false"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>';
    const LOG_ICON_PLAY = '<svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor" stroke="none" aria-hidden="true" focusable="false"><polygon points="6 4 20 12 6 20"/></svg>';
    const LOG_ICON_EYE = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg>';
    const LOG_ICON_EYE_OFF = '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';

    function logLineClass(line) {
      let cls = 'log-line';
      if (line.includes('[INFO]')) cls += ' log-info';
      else if (line.includes('[LUA]')) cls += ' log-lua';
      else if (line.includes('[CHAT]')) cls += ' log-chat';
      else if (line.includes('[WARN]')) cls += ' log-warn';
      else if (line.includes('[ERROR]')) cls += ' log-err';
      return cls;
    }

    function appendLogLines(term, lines, maxNodes) {
      if (!term) return;
      const nextLines = Array.isArray(lines) ? lines.map(v => String(v)) : [];
      const state = logRenderState.get(term) || { lines: [] };
      const prevLines = state.lines;
      const beforeTop = term.scrollTop;
      const autoEl = document.getElementById('autoScroll');
      const shouldStick = term.id === 'statusLogPreview' || !!(autoEl && autoEl.checked);

      if (nextLines.length === 0) {
        if (term.childElementCount > 0) term.textContent = '';
        logRenderState.set(term, { lines: [] });
        return;
      }

      // Find how much of the previous rolling window is still the start of the
      // new window. Everything after that overlap is genuinely new.
      let overlap = -1;
      if (prevLines.length === 0 || term.childElementCount === 0) {
        overlap = 0;
      } else {
        const maxK = Math.min(prevLines.length, nextLines.length);
        for (let k = maxK; k >= 1 && overlap < 0; k--) {
          let matches = true;
          for (let i = 0; i < k; i++) {
            if (prevLines[prevLines.length - k + i] !== nextLines[i]) {
              matches = false;
              break;
            }
          }
          if (matches) overlap = k;
        }
      }

      const needsRebuild = overlap <= 0
        || (nextLines.length < prevLines.length && overlap === nextLines.length);
      if (needsRebuild) {
        term.textContent = '';
        overlap = 0;
      }

      if (overlap < nextLines.length) {
        const frag = document.createDocumentFragment();
        for (let i = overlap; i < nextLines.length; i++) {
          const row = document.createElement('div');
          row.className = logLineClass(nextLines[i]);
          row.textContent = nextLines[i];
          frag.appendChild(row);
        }
        term.appendChild(frag);
      }

      let removedHeight = 0;
      const cap = Math.max(1, Number(maxNodes) || 320);
      while (term.childElementCount > cap && term.firstElementChild) {
        removedHeight += term.firstElementChild.offsetHeight;
        term.removeChild(term.firstElementChild);
      }

      if (shouldStick) {
        term.scrollTop = term.scrollHeight;
      } else if (needsRebuild) {
        // Content was replaced wholesale; keep approximately the same pixel offset.
        term.scrollTop = Math.min(beforeTop, term.scrollHeight);
      } else if (removedHeight > 0) {
        term.scrollTop = Math.max(0, beforeTop - removedHeight);
      }

      logRenderState.set(term, { lines: nextLines });

      if (term.id === 'terminalLog' && logQuery) applyLogFilter(term);
    }

    function applyLogFilter(term) {
      if (!term) return;
      const q = logQuery.trim().toLowerCase();
      const rows = Array.from(term.querySelectorAll('.log-line'));
      const windowRows = rows.slice(-LOG_SEARCH_LINES);
      const windowSet = new Set(windowRows);
      let matches = 0;
      rows.forEach(row => {
        if (!windowSet.has(row)) {
          row.hidden = !!q;
          return;
        }
        const hit = !q || row.textContent.toLowerCase().includes(q);
        row.hidden = !hit;
        if (q && hit) matches += 1;
      });
      updateLogSearchStatus(q, matches, windowRows.length);
    }

    function updateLogSearchStatus(query, matches, scanned) {
      const status = document.getElementById('logSearchStatus');
      const reset = document.getElementById('logSearchReset');
      lastLogSearchInfo = { query: query || '', matches: Number(matches) || 0, scanned: Number(scanned) || 0 };
      if (!status) return;
      status.classList.toggle('is-match', !!query && matches > 0);
      status.classList.toggle('is-empty', !!query && matches === 0);
      if (!query) {
        status.textContent = logsTr('сканируются последние {value} строк').replace('{value}', String(LOG_SEARCH_LINES));
      } else if (matches > 0) {
        status.textContent = logsTr('Найдено: {value} из {size} строк')
          .replace('{value}', String(matches)).replace('{size}', String(scanned));
      } else {
        status.textContent = logsTr('Ничего не найдено среди последних {value} строк').replace('{value}', String(scanned));
      }
      if (reset) reset.hidden = !query;
    }

    function onLogSearchInput(value) {
      logQuery = value || '';
      applyLogFilter(document.getElementById('terminalLog'));
    }

    function resetLogSearch() {
      logQuery = '';
      const input = document.getElementById('logSearch');
      if (input) input.value = '';
      applyLogFilter(document.getElementById('terminalLog'));
      if (input) input.focus();
    }

    function setLogState(term, kind, text) {
      if (!term) return;
      let state = term.querySelector('.log-state');
      if (!text) {
        if (state) state.remove();
        return;
      }
      if (!state) {
        term.textContent = '';
        state = document.createElement('div');
        state.className = 'log-state';
        term.appendChild(state);
      }
      state.dataset.kind = kind || 'info';
      state.textContent = text;
    }

    function setLogLive(badgeId, textId, state) {
      const badge = document.getElementById(badgeId);
      const text = document.getElementById(textId);
      const isError = state === 'error';
      const isPaused = state === 'paused';
      logLiveStates[textId] = { badgeId, state };
      if (badge) {
        badge.classList.toggle('is-paused', isPaused);
        badge.classList.toggle('is-error', isError);
      }
      if (text) text.textContent = isError ? logsTr('НЕТ СВЯЗИ') : isPaused ? logsTr('ПАУЗА') : 'LIVE';
    }

    // Re-apply translated labels without refetching after a language switch.
    function refreshLogsLanguage() {
      updateLogSearchStatus(lastLogSearchInfo.query, lastLogSearchInfo.matches, lastLogSearchInfo.scanned);
      Object.keys(logLiveStates).forEach(function (textId) {
        const info = logLiveStates[textId];
        setLogLive(info.badgeId, textId, info.state);
      });
      updateLogModeUi();
      updateChatWidgetUi();
    }

    function setLogUpdated(elId) {
      const el = document.getElementById(elId);
      if (el) {
        const stamp = new Date().toLocaleTimeString(document.documentElement.lang || undefined, {
          hour: '2-digit', minute: '2-digit', second: '2-digit'
        });
        const template = window.ki18n ? window.ki18n.t('обновлено в {value}') : 'обновлено в {value}';
        el.textContent = template.replace('{value}', stamp);
      }
    }

    // ================= STATUS LOGS & CHAT =================
    async function fetchStatusLogs() {
      try {
        const d = await api('/api/logs?lines=20');
        appendLogLines(document.getElementById('statusLogPreview'), (d.lines || []).slice(-14), 30);
        setLogLive('statusLogState', 'statusLogStateText', 'live');
        setLogUpdated('statusLogUpdated');
      } catch (e) {
        setLogLive('statusLogState', 'statusLogStateText', 'error');
        console.error(e);
      }
    }

    function chatClock() {
      const lang = document.documentElement.lang || 'ru';
      const locale = lang === 'ru' ? 'ru-RU' : lang;
      try {
        return new Date().toLocaleTimeString(locale, {
          hour: '2-digit', minute: '2-digit', second: '2-digit'
        });
      } catch (e) {
        return new Date().toLocaleTimeString(undefined, {
          hour: '2-digit', minute: '2-digit', second: '2-digit'
        });
      }
    }

    function updateChatWidgetUi() {
      const panel = document.getElementById('chatWidgetPanel');
      const fab = document.getElementById('chatFab');
      const mobileBtn = document.getElementById('mobileQuicknavChat');
      if (panel) {
        panel.hidden = !chatWidgetOpen;
        panel.setAttribute('aria-hidden', chatWidgetOpen ? 'false' : 'true');
      }
      document.body.classList.toggle('chat-open', chatWidgetOpen);
      if (fab) {
        fab.classList.toggle('is-open', chatWidgetOpen);
        fab.setAttribute('aria-expanded', chatWidgetOpen ? 'true' : 'false');
        const label = chatWidgetOpen ? chatTr('Свернуть игровой чат') : chatTr('Открыть игровой чат');
        fab.setAttribute('aria-label', label);
        fab.title = chatWidgetOpen ? chatTr('Свернуть чат') : chatTr('Игровой чат');
      }
      if (mobileBtn) {
        mobileBtn.classList.toggle('active', chatWidgetOpen);
        mobileBtn.setAttribute('aria-expanded', chatWidgetOpen ? 'true' : 'false');
      }
    }

    function openChatWidget() {
      chatWidgetOpen = true;
      updateChatWidgetUi();
      fetchChatFeed();
      if (!window.matchMedia || !window.matchMedia('(pointer: coarse)').matches) {
        const inp = document.getElementById('chatInput');
        if (inp) inp.focus();
      }
    }

    function closeChatWidget() {
      if (!chatWidgetOpen) return;
      const panel = document.getElementById('chatWidgetPanel');
      const focusInside = !!(panel && panel.contains(document.activeElement));
      chatWidgetOpen = false;
      updateChatWidgetUi();
      if (focusInside) {
        const mobileBtn = document.getElementById('mobileQuicknavChat');
        const fab = document.getElementById('chatFab');
        const isMobile = window.matchMedia && window.matchMedia('(max-width: 900px)').matches;
        const target = isMobile && mobileBtn ? mobileBtn : (fab || mobileBtn);
        if (target) target.focus();
      }
    }

    function toggleChatWidget() {
      if (chatWidgetOpen) closeChatWidget();
      else openChatWidget();
    }

    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && chatWidgetOpen && !event.defaultPrevented) closeChatWidget();
    });

    // Server.log chat line looks like:
    //   [10/12/2026 12:34:56] (1) "Nick" [CHAT] (1) <Nick> hello
    //   [10/12/2026 12:34:56] [CHAT] <Server> (to everyone) hello
    // Keep the parser tolerant: older servers and skins write slightly different
    // context prefixes, but the payload is always after [CHAT].
    function parseChatLine(line) {
      const raw = String(line || '');
      const mark = raw.indexOf('[CHAT]');
      if (mark === -1) return null;
      const prefix = raw.slice(0, mark);
      const rest = raw.slice(mark + 6).trim();
      if (!rest) return null;

      const timeMatch = prefix.match(/\b(\d{2}:\d{2}:\d{2})\b/);
      const time = timeMatch ? timeMatch[1] : '';
      let author = '';
      let text = rest;
      let system = false;
      let pid = '';
      let match;

      if ((match = rest.match(/^\((\d+)\)\s*<([^>]*)>\s*([\s\S]*)$/))) {
        pid = match[1];
        author = match[2].trim();
        text = match[3].trim();
      } else if ((match = rest.match(/^\((\d+)\)\s*"([^"]*)"\s*([\s\S]*)$/))) {
        pid = match[1];
        author = match[2].trim();
        text = match[3].trim();
      } else if ((match = rest.match(/^<([^>]*)>\s*(?:\(([^)]*)\))?\s*([\s\S]*)$/))) {
        author = match[1].trim();
        text = (match[3] || '').trim();
        system = true;
      } else if ((match = rest.match(/^\[([^\]]+)\]\s*:?\s*([\s\S]*)$/))) {
        author = match[1].trim();
        text = match[2].trim();
      } else if ((match = rest.match(/^([^:<>]{1,48}):\s*([\s\S]*)$/))) {
        author = match[1].trim();
        text = match[2].trim();
      }

      if (!text) return null;
      if (!author) {
        author = 'Сервер';
        system = true;
      }
      if (/^(server|сервер|system|система|кунецка)$/i.test(author)) {
        author = 'Сервер';
        system = true;
      }
      return { author, text, time, system, own: false, pid };
    }

    function matchPendingChat(entry) {
      if (!entry || !entry.system) return;
      const now = Date.now();
      for (let i = chatSent.length - 1; i >= 0; i--) {
        const pending = chatSent[i];
        if (pending.text === entry.text && now - pending.at < 120000) {
          entry.own = true;
          chatSent.splice(i, 1);
          return;
        }
      }
    }

    function chatItemNode(entry, pending) {
      const item = document.createElement('div');
      item.className = 'chat-item'
        + (entry.system ? ' is-system' : '')
        + (entry.own ? ' is-own' : '')
        + (pending ? ' is-pending' : '');

      const meta = document.createElement('div');
      meta.className = 'chat-item-meta';

      const author = document.createElement('span');
      author.className = 'chat-author';
      author.textContent = entry.own ? chatTr('Вы') : (entry.system ? chatTr(entry.author) : entry.author);
      meta.appendChild(author);

      if (entry.system || entry.own) {
        const badge = document.createElement('span');
        badge.className = 'chat-badge';
        badge.textContent = entry.own ? chatTr('с панели') : chatTr('система');
        meta.appendChild(badge);
      }

      if (entry.time) {
        const time = document.createElement('span');
        time.className = 'chat-time';
        time.textContent = entry.time;
        meta.appendChild(time);
      }
      item.appendChild(meta);

      const text = document.createElement('div');
      text.className = 'chat-text';
      text.textContent = entry.text;
      item.appendChild(text);
      return item;
    }

    function chatEntryKey(entry, pending) {
      return (pending ? 's' : 'i') + '|' + [
        entry.time || '',
        pending ? '' : (entry.author || ''),
        entry.text || '',
        pending ? String(entry.at || '') : (entry.system ? '1' : '0')
      ].join('\u0001');
    }

    // Longest suffix of prevKeys that equals the prefix of nextKeys, or -1
    // when the feed changed in a way that needs a rebuild.
    function chatOverlap(prevKeys, nextKeys) {
      if (!prevKeys.length) return 0;
      if (!nextKeys.length) return 0;
      const maxK = Math.min(prevKeys.length, nextKeys.length);
      for (let k = maxK; k >= 1; k--) {
        let match = true;
        for (let i = 0; i < k; i++) {
          if (prevKeys[prevKeys.length - k + i] !== nextKeys[i]) {
            match = false;
            break;
          }
        }
        if (match) return k;
      }
      return -1;
    }

    function updateChatItemOwn(node, entry) {
      if (!node) return;
      const isOwn = !!entry.own;
      if (node.classList.contains('is-own') === isOwn) return;
      node.classList.toggle('is-own', isOwn);
      const meta = node.querySelector('.chat-item-meta');
      const author = node.querySelector('.chat-author');
      if (author) author.textContent = isOwn ? chatTr('Вы') : (entry.system ? chatTr(entry.author) : entry.author);
      if (!meta) return;
      let badge = meta.querySelector('.chat-badge');
      if (entry.system || isOwn) {
        if (!badge) {
          badge = document.createElement('span');
          badge.className = 'chat-badge';
          meta.appendChild(badge);
        }
        badge.textContent = isOwn ? chatTr('с панели') : chatTr('система');
      } else if (badge) {
        badge.remove();
      }
    }

    function updateChatNewButton() {
      const feed = document.getElementById('chatFeed');
      const btn = document.getElementById('chatNewBtn');
      if (!feed || !btn) return;
      const away = feed.dataset.empty !== '1'
        && feed.scrollHeight - feed.scrollTop - feed.clientHeight > 48;
      btn.hidden = !away;
    }

    function scrollChatToBottom() {
      const feed = document.getElementById('chatFeed');
      if (!feed) return;
      feed.scrollTop = feed.scrollHeight;
      const btn = document.getElementById('chatNewBtn');
      if (btn) btn.hidden = true;
    }

    function renderChatFeed() {
      const feed = document.getElementById('chatFeed');
      if (!feed) return;

      const incomingKeys = chatIncoming.map(e => chatEntryKey(e, false));
      const sentEntries = chatSent.map(e => ({
        author: 'Сервер', text: e.text, time: e.time, system: true, own: true
      }));
      const sentKeys = chatSent.map(e => chatEntryKey(e, true));
      const errorKey = chatFeedError ? (chatFeedErrorAt || '1') : '';
      const sig = JSON.stringify({ incoming: incomingKeys, sent: sentKeys, error: errorKey });
      // A missing renderSig means the language changed and labels must refresh.
      const forceRebuild = feed.dataset.renderSig === undefined;
      if (feed.dataset.renderSig === sig) return;
      feed.dataset.renderSig = sig;

      const entriesCount = chatIncoming.length + chatSent.length;
      const isFirst = feed.dataset.rendered !== '1';
      const beforeScroll = feed.scrollTop;
      const nearBottom = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 48;

      let state = chatRenderState.get(feed);
      let rebuild = forceRebuild || !state || isFirst;
      if (!state) state = { incomingKeys: [], incomingNodes: [], sentKeys: [], sentNodes: [], divider: null };
      if (rebuild) {
        feed.textContent = '';
        state = { incomingKeys: [], incomingNodes: [], sentKeys: [], sentNodes: [], divider: null };
        chatRenderState.set(feed, state);
      }

      // Incoming messages: append only new nodes, trim dropped ones from the
      // top. A real discontinuity (log rotation, language switch) rebuilds.
      let overlap = rebuild ? 0 : chatOverlap(state.incomingKeys, incomingKeys);
      if (overlap < 0) {
        feed.textContent = '';
        state = { incomingKeys: [], incomingNodes: [], sentKeys: [], sentNodes: [], divider: null };
        chatRenderState.set(feed, state);
        overlap = 0;
      }
      const dropIncoming = state.incomingKeys.length - overlap;
      for (let i = 0; i < dropIncoming; i++) {
        const node = state.incomingNodes.shift();
        if (node && node.parentNode) node.remove();
      }
      for (let i = 0; i < overlap; i++) {
        updateChatItemOwn(state.incomingNodes[i], chatIncoming[i]);
      }
      for (let i = overlap; i < chatIncoming.length; i++) {
        const node = chatItemNode(chatIncoming[i], false);
        if (state.divider && feed.contains(state.divider)) feed.insertBefore(node, state.divider);
        else feed.appendChild(node);
        state.incomingNodes.push(node);
      }
      state.incomingKeys = incomingKeys;

      // Pending panel messages live after the divider; diff them separately so
      // an incoming chat line never re-creates (and re-announces) pending nodes.
      let sentOverlap = chatOverlap(state.sentKeys, sentKeys);
      if (sentOverlap < 0) {
        state.sentNodes.forEach(node => node.remove());
        state.sentNodes = [];
        if (state.divider) { state.divider.remove(); state.divider = null; }
        sentOverlap = 0;
      } else {
        const dropSent = state.sentKeys.length - sentOverlap;
        for (let i = 0; i < dropSent; i++) {
          const node = state.sentNodes.shift();
          if (node && node.parentNode) node.remove();
        }
        if (!sentKeys.length && state.divider) {
          state.divider.remove();
          state.divider = null;
        }
      }
      if (sentKeys.length) {
        if (!state.divider || !feed.contains(state.divider)) {
          state.divider = document.createElement('div');
          state.divider.className = 'chat-divider';
          state.divider.textContent = chatTr('Отправлено с панели');
          feed.appendChild(state.divider);
        }
        for (let i = sentOverlap; i < sentEntries.length; i++) {
          const node = chatItemNode(sentEntries[i], true);
          feed.appendChild(node);
          state.sentNodes.push(node);
        }
      }
      state.sentKeys = sentKeys;
      chatRenderState.set(feed, state);

      if (entriesCount) {
        feed.dataset.empty = '0';
      } else {
        feed.dataset.empty = '1';
        feed.dataset.emptyText = chatFeedError
          ? chatTr('Нет связи с server.log. Панель повторит попытку автоматически.')
          : chatTr('В server.log пока нет сообщений чата. Напишите первое сообщение ниже.');
      }

      if (isFirst || chatForceScroll || nearBottom) {
        feed.scrollTop = feed.scrollHeight;
      } else {
        feed.scrollTop = Math.min(beforeScroll, Math.max(0, feed.scrollHeight - feed.clientHeight));
      }
      chatForceScroll = false;
      feed.dataset.rendered = '1';
      updateChatNewButton();

      const meta = document.getElementById('chatFeedMeta');
      const retry = document.getElementById('chatRetryBtn');
      if (retry) retry.hidden = !chatFeedError;
      if (meta) {
        if (chatFeedError) {
          meta.textContent = chatTr('нет связи с server.log')
            + (chatFeedErrorAt ? ' · ' + chatTr('попытка в') + ' ' + chatFeedErrorAt : '');
        } else if (entriesCount) {
          meta.textContent = chatTr('сообщений: {value} · последние из server.log')
            .replace('{value}', String(entriesCount));
        } else {
          meta.textContent = chatTr('server.log · сообщений чата нет');
        }
      }
    }

    async function fetchChatFeed() {
      if (chatFeedInFlight) return;
      chatFeedInFlight = true;
      try {
        const d = await api('/api/logs?lines=200');
        const parsed = (d.lines || [])
          .map(parseChatLine)
          .filter(Boolean);
        parsed.forEach(matchPendingChat);
        chatIncoming = parsed.slice(-60);
        chatFeedError = false;
        chatFeedErrorAt = '';
        renderChatFeed();
      } catch (e) {
        chatFeedError = true;
        chatFeedErrorAt = chatClock();
        renderChatFeed();
        // Keep the last good feed on screen while the server is unreachable.
      } finally {
        chatFeedInFlight = false;
      }
    }

    async function sendChatMessage() {
      const inp = document.getElementById('chatInput');
      // Newlines/control chars would allow a second server command; keep the
      // payload on one line and within the backend limit.
      const msg = String(inp.value || '')
        .replace(/[\u0000-\u001f\u007f]+/g, ' ')
        .replace(/\s{2,}/g, ' ')
        .trim();
      if (!msg) return;
      if (msg.length > 500) {
        toast('Сообщение длиннее 500 символов — сократите его', 'warning');
        return;
      }
      try {
        await api('/api/chat', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({message: msg})
        });
        chatSent.push({text: msg, time: chatClock(), at: Date.now()});
        if (chatSent.length > 50) chatSent.shift();
        chatForceScroll = true;
        renderChatFeed();
        toast('Сообщение отправлено в чат', 'success');
        inp.value = '';
      } catch (e) {
        toast(`Ошибка отправки: ${e.message}`, 'error');
      }
    }

    const chatFeedScrollEl = document.getElementById('chatFeed');
    if (chatFeedScrollEl) chatFeedScrollEl.addEventListener('scroll', updateChatNewButton, {passive: true});

    // The status preview is a decorative mirror of the Console tab; it must
    // not be a live region (the real live log is #terminalLog).
    (function initStatusLogPreview() {
      const preview = document.getElementById('statusLogPreview');
      if (!preview) return;
      if (preview.getAttribute('role') === 'log') preview.removeAttribute('role');
      preview.setAttribute('aria-live', 'off');
    })();
    updateChatWidgetUi();

    function sendQuickChat(msg) {
      document.getElementById('chatInput').value = msg;
      sendChatMessage();
    }

    // Full console and log stream.
    let logsInFlight = false;
    let logsPaused = false;
    const consoleHistory = [];
    let consoleHistoryIndex = 0;
    let consoleHistoryDraft = '';

    function updateLogModeUi() {
      const auto = document.getElementById('autoScroll');
      const label = document.getElementById('autoScrollLabel');
      const hint = document.getElementById('logModeHint');
      if (auto) auto.disabled = logsPaused;
      if (label) label.classList.toggle('is-disabled', logsPaused);
      if (hint) hint.textContent = logsPaused ? logsTr('пауза: обновление остановлено') : logsTr('только в LIVE');
    }

    function toggleLogPause(btn) {
      logsPaused = !logsPaused;
      if (btn) {
        const label = logsPaused ? 'Продолжить' : 'Пауза';
        btn.innerHTML = logsPaused ? LOG_ICON_PLAY : LOG_ICON_PAUSE;
        btn.setAttribute('aria-label', label);
        btn.setAttribute('title', label);
        if (window.applyTranslations) window.applyTranslations(btn);
      }
      setLogLive('logStateBadge', 'logStateText', logsPaused ? 'paused' : 'live');
      updateLogModeUi();
      if (!logsPaused) fetchLogs();
    }

    async function fetchLogs() {
      if (logsPaused || logsInFlight) return;
      logsInFlight = true;
      const term = document.getElementById('terminalLog');
      try {
        const d = await api('/api/logs?lines=150');
        const lines = d.lines || [];
        setLogState(term, '', '');
        appendLogLines(term, lines, 320);
        if (lines.length === 0) {
          setLogState(term, 'empty', logsTr('В server.log пока нет строк. Лог появится, когда сервер начнёт писать вывод.'));
        }
        if (logQuery) applyLogFilter(term);
        setLogLive('logStateBadge', 'logStateText', 'live');
        setLogUpdated('logUpdatedAt');
      } catch (e) {
        setLogLive('logStateBadge', 'logStateText', 'error');
        if (term && !term.querySelector('.log-line')) {
          setLogState(term, 'error', logsTr('Нет связи с server.log. Проверьте, что сервер запущен и файл лога доступен.'));
        }
        console.error(e);
      } finally {
        logsInFlight = false;
      }
    }

    setInterval(() => {
      if (!pageVisible()) return;
      if (document.getElementById('pane-logs').classList.contains('active')) fetchLogs();
      if (document.getElementById('pane-status').classList.contains('active')) fetchStatusLogs();
      if (chatWidgetOpen) fetchChatFeed();
    }, 2500);

    function echoConsoleCommand(cmd) {
      const term = document.getElementById('terminalLog');
      if (!term) return;
      setLogState(term, '', '');
      const row = document.createElement('div');
      row.className = 'log-line log-cmd';
      row.textContent = '› ' + cmd;
      term.appendChild(row);
      while (term.childElementCount > 320 && term.firstElementChild) {
        term.removeChild(term.firstElementChild);
      }
      term.scrollTop = term.scrollHeight;
      if (logQuery) applyLogFilter(term);
    }

    function recallConsoleHistory(direction) {
      const inp = document.getElementById('consoleCmdInput');
      if (!inp || !consoleHistory.length) return;
      if (consoleHistoryIndex === consoleHistory.length) {
        consoleHistoryDraft = inp.value;
      }
      consoleHistoryIndex = Math.min(
        consoleHistory.length,
        Math.max(0, consoleHistoryIndex + direction)
      );
      inp.value = consoleHistoryIndex === consoleHistory.length
        ? consoleHistoryDraft
        : consoleHistory[consoleHistoryIndex];
      const end = inp.value.length;
      inp.setSelectionRange(end, end);
    }

    function onConsoleKeydown(event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        sendConsoleCmd();
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        recallConsoleHistory(-1);
      } else if (event.key === 'ArrowDown') {
        event.preventDefault();
        recallConsoleHistory(1);
      }
    }

    async function sendConsoleCmd() {
      const inp = document.getElementById('consoleCmdInput');
      const cmd = inp.value.trim();
      if (!cmd) return;
      try {
        await api('/api/console', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({command: cmd})
        });
        if (!consoleHistory.length || consoleHistory[consoleHistory.length - 1] !== cmd) {
          consoleHistory.push(cmd);
          if (consoleHistory.length > 50) consoleHistory.shift();
        }
        consoleHistoryIndex = consoleHistory.length;
        consoleHistoryDraft = '';
        echoConsoleCommand(cmd);
        toast(`Команда "${cmd}" отправлена`, 'info');
        inp.value = '';
        setTimeout(fetchLogs, 500);
      } catch (e) {
        toast(`Ошибка отправки команды: ${e.message}`, 'error');
      }
    }

    async function confirmRestart(message) {
      let count = 'неизвестно';
      try {
        const status = await api('/api/status');
        if (Number.isFinite(Number(status.players))) count = String(status.players);
      } catch (_) {}
      return uiConfirm(`${message}\n\nСервер перезапустится после 30-секундного отсчёта, игроки отключатся. Отменить можно в панели. Сейчас игроков: ${count}.`, {
        title: 'Перезапуск сервера',
        okLabel: 'Перезапустить',
        tone: 'primary'
      });
    }

    // Destructive confirmations use a real dialog so Cancel can hold focus.
    let destructiveConfirmResolve = null;
    let destructiveConfirmReturnFocus = null;

    function confirmDestructive(title, text, okLabel) {
      const modal = document.getElementById('destructiveConfirmModal');
      if (!modal) return Promise.resolve(false);
      if (destructiveConfirmResolve) {
        const previous = destructiveConfirmResolve;
        destructiveConfirmResolve = null;
        previous(false);
      }
      const titleEl = document.getElementById('destructive-confirm-title');
      const textEl = document.getElementById('destructive-confirm-text');
      const ok = document.getElementById('destructive-confirm-ok');
      const cancel = document.getElementById('destructive-confirm-cancel');
      if (titleEl) titleEl.textContent = title || 'Подтверждение';
      if (textEl) textEl.textContent = text || '';
      if (ok) ok.textContent = okLabel || 'Удалить';
      destructiveConfirmReturnFocus = document.activeElement;
      p0SetModalOpen(modal, true);
      // Safe default: Cancel keeps focus; delete needs a deliberate move.
      if (cancel) cancel.focus();
      else if (ok) ok.focus();
      return new Promise(resolve => { destructiveConfirmResolve = resolve; });
    }

    function closeDestructiveConfirm(result) {
      const modal = document.getElementById('destructiveConfirmModal');
      if (modal) p0SetModalOpen(modal, false);
      const returnTo = destructiveConfirmReturnFocus;
      destructiveConfirmReturnFocus = null;
      if (returnTo && document.contains(returnTo) && typeof returnTo.focus === 'function') {
        returnTo.focus();
      }
      const resolve = destructiveConfirmResolve;
      destructiveConfirmResolve = null;
      if (resolve) resolve(!!result);
    }

    async function confirmDeletion(options) {
      let text = options.text || '';
      if (options.restart) {
        let count = 'неизвестно';
        try {
          const status = await api('/api/status');
          if (Number.isFinite(Number(status.players))) count = String(status.players);
        } catch (_) {}
        text += `\n\nСервер перезапустится после 30-секундного отсчёта — отменить можно в панели. Игроки отключатся. Сейчас игроков: ${count}.`;
      }
      return confirmDestructive(options.title, text, options.okLabel);
    }

    function trapDestructiveConfirmFocus(event) {
      const modal = document.getElementById('destructiveConfirmModal');
      if (!modal) return;
      const focusable = Array.from(modal.querySelectorAll(
        'button:not(:disabled), [href], [tabindex]:not([tabindex="-1"])'
      )).filter(el => el.getClientRects().length > 0);
      if (!focusable.length) {
        if (!modal.contains(document.activeElement) && typeof modal.focus === 'function') {
          event.preventDefault();
          modal.focus();
        }
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const active = document.activeElement;
      if (!active || !modal.contains(active) || active === modal) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
        return;
      }
      if (event.shiftKey && active === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && active === last) {
        event.preventDefault();
        first.focus();
      }
    }

    // Config
    let configLoaded = null;
    let configLoadError = '';
    let configSecretShown = false;
    let configSecretSource = '';
    const configMask = '********';
    function maskConfig(content) {
      return content.replace(/^(\s*AuthKey\s*=\s*)(["'])([^\r\n]*?)\2/gm, (line, prefix, quote) => prefix + quote + configMask + quote);
    }
    function configActual() {
      const value = document.getElementById('configTextarea').value;
      if (configSecretShown || configLoaded === null) return value;
      const original = configSecretSource.match(/^\s*AuthKey\s*=\s*(["'])([^\r\n]*?)\1/gm) || [];
      let i = 0;
      return value.replace(/^(\s*AuthKey\s*=\s*)(["'])\*{8}\2/gm, match => original[i++] || match);
    }
    function updateConfigDirty() {
      const dirtyEl = document.getElementById('configDirty');
      const saveBtn = document.getElementById('configSaveBtn');
      const cancelBtn = document.getElementById('configCancelBtn');
      const loaded = configLoaded !== null;
      const dirty = loaded && configActual() !== configLoaded;
      if (dirtyEl) {
        dirtyEl.textContent = !loaded
          ? (configLoadError ? 'Конфигурация не загружена. Нажмите «Повторить».' : 'Загрузка конфигурации…')
          : (dirty ? 'Есть несохранённые изменения' : 'Нет изменений');
      }
      if (saveBtn) {
        saveBtn.disabled = !loaded || !dirty;
        saveBtn.title = !loaded
          ? 'Конфигурация ещё не загружена'
          : (dirty ? 'Сохранить файл и перезагрузить сервер' : 'Нет изменений для сохранения');
      }
      if (cancelBtn) cancelBtn.disabled = !loaded || !dirty;
    }
    function configErrorAnchor() {
      return inlineErrorAnchor('#configDirty', 'configTextarea');
    }
    function cancelConfigEdits() {
      if (configLoaded === null) return;
      configSecretSource = configLoaded;
      document.getElementById('configTextarea').value = configSecretShown ? configLoaded : maskConfig(configLoaded);
      updateConfigDirty();
      clearInlineError('config');
    }
    function toggleConfigSecret() {
      if (configLoaded === null) return;
      const value = configActual();
      configSecretSource = value;
      configSecretShown = !configSecretShown;
      document.getElementById('configTextarea').value = configSecretShown ? value : maskConfig(value);
      const toggle = document.getElementById('configSecretToggle');
      if (toggle) {
        const label = configSecretShown ? 'Скрыть AuthKey' : 'Показать AuthKey';
        toggle.innerHTML = configSecretShown ? LOG_ICON_EYE_OFF : LOG_ICON_EYE;
        toggle.setAttribute('aria-label', label);
        toggle.setAttribute('title', label);
        if (window.applyTranslations) window.applyTranslations(toggle);
      }
      updateConfigDirty();
    }
    async function fetchConfig(force) {
      if (!force && configLoaded !== null) return;
      const area = document.getElementById('configTextarea');
      if (!area) return;
      const errBox = document.getElementById('configLoadError');
      const errText = document.getElementById('configLoadErrorText');
      const retryBtn = document.getElementById('configRetryBtn');
      const secretBtn = document.getElementById('configSecretToggle');
      const cancelBtn = document.getElementById('configCancelBtn');
      const saveBtn = document.getElementById('configSaveBtn');
      const dirtyEl = document.getElementById('configDirty');
      configLoadError = '';
      clearInlineError('config');
      if (errBox) errBox.hidden = true;
      area.disabled = true;
      area.setAttribute('aria-busy', 'true');
      if (secretBtn) secretBtn.disabled = true;
      if (cancelBtn) cancelBtn.disabled = true;
      if (saveBtn) saveBtn.disabled = true;
      if (retryBtn) retryBtn.disabled = true;
      if (dirtyEl) dirtyEl.textContent = 'Загрузка конфигурации…';
      try {
        const d = await api('/api/config');
        configLoaded = d.content;
        area.disabled = false;
        area.removeAttribute('aria-busy');
        if (secretBtn) secretBtn.disabled = false;
        cancelConfigEdits();
      } catch (e) {
        configLoadError = e.message || 'неизвестная ошибка';
        area.removeAttribute('aria-busy');
        if (errBox) errBox.hidden = false;
        if (errText) errText.textContent = `Не удалось загрузить конфигурацию: ${configLoadError}`;
        updateConfigDirty();
      } finally {
        if (retryBtn) retryBtn.disabled = false;
      }
    }

    async function saveConfig(btn) {
      if (configLoaded === null) {
        const msg = 'Конфигурация ещё не загружена — сохранение недоступно';
        toast(msg, 'error');
        panelInlineError('config', configErrorAnchor(), logsTr(msg));
        return;
      }
      const content = configActual();
      if (content === configLoaded) {
        toast('Нет изменений для сохранения', 'info');
        return;
      }
      if (restartCountdownActive()) {
        toast('Идёт отсчёт перезапуска. Дождитесь его или отмените в баннере.', 'warning');
        return;
      }
      if (!await confirmRestart('Сохранить конфигурацию и перезагрузить сервер?')) return;
      await withBusy(btn, async () => {
        toast('Сохранение конфигурации...', 'info');
        try {
          const d = await api('/api/config', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({content, restart: true}),
            timeout: 30000
          });
          clearInlineError('config');
          configLoaded = content;
          configSecretSource = content;
          if (d && d.restart) restartCountdownApply(d.restart);
          toast('Конфигурация сохранена. Отсчёт перезапуска: 30 секунд.', 'success');
        } catch (e) {
          if (e && e.data && e.data.code === 'restart_scheduled') {
            restartCountdownSync();
            toast('Перезапуск уже запланирован — конфигурация не сохранена.', 'warning');
            return;
          }
          const msg = `Ошибка сохранения: ${e.message}`;
          toast(msg, 'error');
          panelInlineError('config', configErrorAnchor(), logsTr(msg));
        }
      });
      // withBusy restores the pre-save disabled state; re-apply the real one.
      updateConfigDirty();
    }

    function escapeHtml(text) {
      return String(text ?? '').replace(/[&<>"']/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
      }[c]));
    }
    function escapeJs(text) {
      // Safe inside an HTML attribute that contains a JS string literal.
      return JSON.stringify(String(text ?? ''))
        .slice(1, -1)
        .replace(/</g, '\\u003c')
        .replace(/>/g, '\\u003e')
        .replace(/&/g, '\\u0026')
        .replace(/\u2028/g, '\\u2028')
        .replace(/\u2029/g, '\\u2029');
    }

