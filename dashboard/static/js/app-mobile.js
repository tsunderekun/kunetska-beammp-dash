    // ================= MOBILE SHELL =================
    function isMobileViewport() {
      return window.matchMedia('(max-width: 900px)').matches;
    }

    let drawerLastFocus = null;
    let drawerInertNodes = [];

    // Inert every sibling outside the open drawer (content, chat, toasts,
    // overlays). Only nodes we actually mark are restored on close.
    function releaseDrawerInert() {
      drawerInertNodes.forEach(el => { el.inert = false; });
      drawerInertNodes = [];
    }

    function applyDrawerInert(sb) {
      releaseDrawerInert();
      if (!sb) return;
      const nodes = [];
      const add = (el) => {
        if (!el || el.nodeType !== 1) return;
        if (el === sb || (el.contains && el.contains(sb))) return;
        if (el.id === 'sidebarScrim' || (el.classList && el.classList.contains('sidebar-scrim'))) return;
        if (el.tagName === 'SCRIPT' || el.tagName === 'STYLE' || el.tagName === 'LINK') return;
        if (el.inert) return;
        if (nodes.indexOf(el) !== -1) return;
        nodes.push(el);
      };
      let node = sb;
      while (node && node !== document.body && node.parentElement) {
        Array.from(node.parentElement.children).forEach(add);
        node = node.parentElement;
      }
      if (document.body) Array.from(document.body.children).forEach(add);
      nodes.forEach(el => {
        el.inert = true;
        drawerInertNodes.push(el);
      });
    }

    // Translate JS-written labels without waiting for the DOM observer, which
    // does not watch attribute changes.
    function mobileLabel(text) {
      return (window.ki18n && typeof window.ki18n.t === 'function') ? window.ki18n.t(text) : text;
    }

    function refreshMobileChrome() {
      updateMobileQuickNav(activeTab);
      updateMobileTopbarTitle(activeTab);
      const sb = document.getElementById('mainSidebar');
      const open = !!(sb && sb.classList.contains('mobile-open'));
      const closeLabel = mobileLabel(open ? 'Закрыть меню' : 'Открыть меню');
      const menuBtn = document.getElementById('mobileMenuBtn');
      if (menuBtn) menuBtn.setAttribute('aria-label', closeLabel);
      const moreBtn = document.getElementById('mobileQuicknavMore');
      if (moreBtn) {
        moreBtn.setAttribute('aria-label', open ? mobileLabel('Закрыть меню') : mobileLabel('Ещё — все разделы'));
        moreBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
      }
      const quickNav = document.getElementById('mobileQuickNav');
      if (quickNav) quickNav.setAttribute('aria-label', mobileLabel('Быстрая навигация'));
    }

    function setMobileSidebar(open) {
      const sb = document.getElementById('mainSidebar');
      const scrim = document.getElementById('sidebarScrim');
      const btn = document.getElementById('mobileMenuBtn');
      const moreBtn = document.getElementById('mobileQuicknavMore');
      const content = document.querySelector('.content-area');
      if (!sb) return;
      const shouldOpen = !!open && isMobileViewport();
      const wasOpen = sb.classList.contains('mobile-open');
      if (shouldOpen && !wasOpen) drawerLastFocus = document.activeElement;
      sb.classList.toggle('mobile-open', shouldOpen);
      if (scrim) scrim.classList.toggle('visible', shouldOpen);
      document.body.classList.toggle('drawer-open', shouldOpen);
      if (btn) {
        btn.setAttribute('aria-expanded', shouldOpen ? 'true' : 'false');
        btn.setAttribute('aria-label', mobileLabel(shouldOpen ? 'Закрыть меню' : 'Открыть меню'));
      }
      if (moreBtn) {
        moreBtn.setAttribute('aria-expanded', shouldOpen ? 'true' : 'false');
        moreBtn.setAttribute('aria-label', mobileLabel(shouldOpen ? 'Закрыть меню' : 'Ещё — все разделы'));
      }
      if (isMobileViewport()) {
        // A closed drawer must leave the tab order; an open one owns focus
        // and makes every sibling outside it inert.
        if (shouldOpen) {
          sb.removeAttribute('inert');
          applyDrawerInert(sb);
        } else {
          releaseDrawerInert();
          sb.setAttribute('inert', '');
        }
      } else {
        releaseDrawerInert();
        sb.removeAttribute('inert');
      }
      if (shouldOpen && !wasOpen) {
        const active = sb.querySelector('.nav-item.active') || sb.querySelector('.nav-item');
        if (active) {
          active.focus({ preventScroll: true });
          scrollActiveNavIntoView(activeTab);
        }
      } else if (!shouldOpen && wasOpen) {
        const target = drawerLastFocus && document.contains(drawerLastFocus) ? drawerLastFocus : btn;
        if (target) target.focus({ preventScroll: true });
        drawerLastFocus = null;
      }
    }

    function trapMobileDrawerFocus(event) {
      const sb = document.getElementById('mainSidebar');
      if (!sb || !sb.classList.contains('mobile-open')) return;
      const focusable = Array.from(sb.querySelectorAll(
        'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])'
      )).filter(el => !el.hidden && el.getAttribute('aria-hidden') !== 'true' && el.getClientRects().length > 0);
      if (!focusable.length) {
        event.preventDefault();
        return;
      }
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const active = document.activeElement;
      if (!active || !sb.contains(active)) {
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

    function toggleMobileSidebar() {
      const sb = document.getElementById('mainSidebar');
      if (!sb) return;
      setMobileSidebar(!sb.classList.contains('mobile-open'));
    }

    function closeMobileSidebar() {
      setMobileSidebar(false);
    }

    function toggleSidebar() {
      if (isMobileViewport()) {
        toggleMobileSidebar();
        return;
      }
      const sb = document.getElementById('mainSidebar');
      if (!sb) return;
      const collapsed = sb.classList.toggle('collapsed');
      localStorage.setItem('sidebar_collapsed', collapsed ? '1' : '0');
    }

    (function initSidebarState() {
      document.querySelectorAll('.nav-item').forEach(el => {
        const sp = el.querySelector('span');
        if (sp && !el.getAttribute('title')) {
          el.setAttribute('title', sp.textContent.trim());
        }
      });
      initNavTabKeyboard();
      const sb = document.getElementById('mainSidebar');
      if (sb && !isMobileViewport() && localStorage.getItem('sidebar_collapsed') === '1') {
        sb.classList.add('collapsed');
      }
      // Apply the closed-drawer inert state before the first Tab press.
      setMobileSidebar(false);
      updateMobileQuickNav(activeTab);
      scrollActiveNavIntoView(activeTab);
    })();

    let mobileLayoutActive = isMobileViewport();
    window.addEventListener('resize', () => {
      const now = isMobileViewport();
      if (now === mobileLayoutActive) return;
      mobileLayoutActive = now;
      const sb = document.getElementById('mainSidebar');
      if (!sb) return;
      setMobileSidebar(false);
      if (now) {
        sb.classList.remove('collapsed');
      } else if (localStorage.getItem('sidebar_collapsed') === '1') {
        sb.classList.add('collapsed');
      } else {
        sb.classList.remove('collapsed');
      }
    });

    document.addEventListener('keydown', (event) => {
      const destructive = document.getElementById('destructiveConfirmModal');
      const destructiveOpen = p0ModalIsOpen(destructive);
      if (destructiveOpen) {
        if (event.key === 'Escape') {
          event.preventDefault();
          closeDestructiveConfirm(false);
          return;
        }
        if (event.key === 'Tab') {
          trapDestructiveConfirmFocus(event);
          return;
        }
      }
      const modal = document.getElementById('pluginEditorModal');
      const modalOpen = p0ModalIsOpen(modal);
      if (modalOpen) {
        if (event.key === 'Escape') {
          event.preventDefault();
          closePluginEditorModal();
          return;
        }
        if (event.key === 'Tab') {
          trapPluginModalFocus(event);
          return;
        }
      }
      if (event.key === 'Escape') closeMobileSidebar();
      if (event.key === 'Tab') {
        const sb = document.getElementById('mainSidebar');
        if (sb && sb.classList.contains('mobile-open') && isMobileViewport()) {
          trapMobileDrawerFocus(event);
        }
      }
    });


