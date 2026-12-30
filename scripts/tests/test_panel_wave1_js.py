"""Wave 1 panel JS/i18n contracts (keyboard nav, live regions, modals, errors).

Static checks over the external dashboard scripts plus dictionary parity. The
matching markup/CSS contract lives in test_panel_wave1_ui.py.
"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / 'dashboard' / 'static' / 'js'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')
CYRILLIC_RE = re.compile(r'[\u0400-\u04ff]')


def read(path):
    return Path(path).read_text(encoding='utf-8')


class NavKeyboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.core = read(JS_DIR / 'app-core.js')
        cls.mobile = read(JS_DIR / 'app-mobile.js')

    def test_roving_tabindex_skips_hidden_and_disabled_tabs(self):
        self.assertIn('function isVisibleNavTab(el)', self.core)
        self.assertIn("!el.hidden && !el.disabled && el.getAttribute('aria-hidden') !== 'true'", self.core)
        self.assertIn('function getVisibleNavTabs(tablist)', self.core)
        start = self.core.index('function initNavTabKeyboard()')
        end = self.core.index('function formatMapName', start)
        body = self.core[start:end]
        self.assertIn('getVisibleNavTabs(tablist)', body)
        self.assertNotIn('% tabs.length', body)
        self.assertNotIn('(current - 1 + tabs.length) %', body)
        self.assertIn('if (next >= tabs.length) return;', body)
        self.assertIn('if (next < 0) return;', body)
        self.assertIn("el.tabIndex = isActive ? 0 : -1;", self.core)
        self.assertIn('!isVisibleNavTab(targetNav)', self.core)

    def test_active_sidebar_item_is_scrolled_instantly(self):
        self.assertIn('function scrollActiveNavIntoView(tabId)', self.core)
        self.assertIn('scrollActiveNavIntoView(tabId);', self.core)
        start = self.core.index('function scrollActiveNavIntoView(tabId)')
        end = self.core.index('// Navigation Switcher', start)
        block = self.core[start:end]
        self.assertIn("behavior: 'auto'", block)
        self.assertNotIn("behavior: 'smooth'", block)
        self.assertIn('scrollActiveNavIntoView(activeTab);', self.mobile)


class LiveRegionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.core = read(JS_DIR / 'app-core.js')
        cls.status = read(JS_DIR / 'app-status.js')
        cls.logs = read(JS_DIR / 'app-logs.js')
        cls.locales = {
            code: json.loads(read(I18N_DIR / (code + '.json')))
            for code in LOCALES
        }

    def test_restart_banner_is_timer_and_milestones_use_status_region(self):
        self.assertIn("banner.setAttribute('role', 'timer')", self.status)
        self.assertIn("banner.setAttribute('aria-live', 'off')", self.status)
        self.assertIn("el.id = 'restartCountdownStatus'", self.status)
        self.assertIn("el.setAttribute('aria-live', 'polite')", self.status)
        self.assertIn("restartAnnounce(restartTr('Отсчёт перезапуска: {value} с')", self.status)
        self.assertIn("restartAnnounce(restartTr('До перезапуска осталось 10 секунд'))", self.status)
        self.assertIn("restartAnnounce(restartTr('До перезапуска осталось 5 секунд'))", self.status)
        self.assertIn("restartAnnounce(restartTr('Выполняется перезапуск сервера'))", self.status)
        self.assertIn("restartAnnounce(restartTr('Отсчёт перезапуска отменён'))", self.status)
        self.assertIn("restartAnnounce(restartTr('Отсчёт перезапуска завершён'))", self.status)
        tick = self.status[self.status.index('function restartCountdownTick()'):]
        tick = tick[:tick.index('async function restartCountdownSync()')]
        self.assertIn('if (!restartAnnounced.zero)', tick)
        for key in ('Отсчёт перезапуска: {value} с', 'До перезапуска осталось 10 секунд',
                    'До перезапуска осталось 5 секунд', 'Выполняется перезапуск сервера',
                    'Отсчёт перезапуска завершён', 'Отсчёт перезапуска отменён',
                    'Перезапуск не выполнен: {value}'):
            for code in LOCALES:
                self.assertIn(key, self.locales[code], (code, key))

    def test_status_log_preview_is_not_live_and_chat_is_incremental(self):
        self.assertIn("preview.setAttribute('aria-live', 'off')", self.logs)
        self.assertNotIn("role', 'log'", self.logs)
        self.assertIn('const chatRenderState = new WeakMap();', self.logs)
        self.assertIn('function chatEntryKey(entry, pending)', self.logs)
        self.assertIn('function chatOverlap(prevKeys, nextKeys)', self.logs)
        self.assertIn('function updateChatItemOwn(node, entry)', self.logs)
        self.assertIn('feed.insertBefore(node, state.divider)', self.logs)
        self.assertIn('state.sentNodes.forEach(node => node.remove())', self.logs)
        # A normal append must not wipe the whole live log region.
        start = self.logs.index('function renderChatFeed()')
        end = self.logs.index('async function fetchChatFeed()', start)
        body = self.logs[start:end]
        rebuild = body[body.index('if (rebuild) {'):]
        self.assertIn("feed.textContent = ''", rebuild)
        self.assertIn('if (overlap < 0)', body)

    def test_toast_container_has_no_second_live_mechanism(self):
        self.assertIn("container.removeAttribute('aria-live')", self.core)
        self.assertIn("container.removeAttribute('aria-atomic')", self.core)
        self.assertIn("t.setAttribute('role', isError ? 'alert' : 'status')", self.core)
        toast = self.core[self.core.index('function toast(msg, type = \'info\')'):]
        toast = toast[:toast.index('function uiConfirm(')]
        self.assertNotIn("t.setAttribute('aria-live'", toast)
        self.assertIn("t.classList.add('is-leaving')", toast)
        self.assertIn("t.addEventListener('mouseenter', pause)", toast)
        self.assertIn("t.addEventListener('focusin', pause)", toast)

    def test_inline_errors_are_persistent_alerts(self):
        self.assertIn('function panelInlineError(key, anchor, message)', self.core)
        self.assertIn('function clearInlineError(key)', self.core)
        self.assertIn("el.setAttribute('role', 'alert')", self.core)
        self.assertIn("el.setAttribute('aria-live', 'assertive')", self.core)
        self.assertIn("panelInlineError('power'", self.core)
        self.assertIn("clearInlineError('power')", self.core)
        self.assertIn("panelInlineError('time'", self.status)
        self.assertIn("clearInlineError('time')", self.status)
        self.assertIn("panelInlineError('config'", self.logs)
        self.assertIn("clearInlineError('config')", self.logs)
        p0 = read(JS_DIR / 'p0.js')
        self.assertIn("if (text && kind === 'error' && !keepRole)", p0)
        self.assertIn("el.setAttribute('aria-live', 'assertive')", p0)


class ModalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.core = read(JS_DIR / 'app-core.js')
        cls.logs = read(JS_DIR / 'app-logs.js')
        cls.mods = read(JS_DIR / 'app-mods.js')
        cls.mobile = read(JS_DIR / 'app-mobile.js')
        cls.p0 = read(JS_DIR / 'p0.js')
        cls.all = cls.core + cls.logs + cls.mods + cls.mobile + cls.p0

    def test_modal_helper_toggles_class_aria_and_inert(self):
        self.assertIn('function p0SetModalOpen(overlay, open)', self.core)
        self.assertIn('function p0ModalIsOpen(overlay)', self.core)
        self.assertIn("overlay.classList.add('is-open')", self.core)
        self.assertIn("overlay.classList.remove('is-open')", self.core)
        self.assertIn("overlay.setAttribute('aria-hidden', 'true')", self.core)
        self.assertIn("overlay.setAttribute('inert', '')", self.core)
        self.assertIn('window.p0SetModalOpen = p0SetModalOpen;', self.core)

    def test_no_inline_modal_display_or_computed_style_checks(self):
        for bad in ("pluginEditorModal').style.display", 'pluginEditorModal\').style.display'):
            self.assertNotIn(bad, self.mods)
        self.assertNotIn("modal.style.display", self.all)
        self.assertNotIn('getComputedStyle(', self.all)
        self.assertNotRegex(self.all, r'style\.display\s*=\s*[\'"]flex[\'"]')
        for marker in (
            'p0SetModalOpen(modal, true)',
            'p0SetModalOpen(modal, false)',
            'p0SetModalOpen(document.getElementById(\'pluginEditorModal\'), true)',
            'p0SetModalOpen(modal, false);',
        ):
            self.assertIn(marker, self.all)
        self.assertIn('p0ModalIsOpen(profile)', self.p0)
        self.assertIn('p0ModalIsOpen(promptEl)', self.p0)
        self.assertIn('p0ModalIsOpen(confirmEl)', self.p0)
        self.assertIn('p0ModalIsOpen(destructive)', self.mobile)
        self.assertIn('p0ModalIsOpen(modal)', self.mobile)

    def test_chat_widget_syncs_aria_and_focus(self):
        self.assertIn('panel.hidden = !chatWidgetOpen;', self.logs)
        self.assertIn("panel.setAttribute('aria-hidden', chatWidgetOpen ? 'false' : 'true')", self.logs)
        self.assertIn("const label = chatWidgetOpen ? chatTr('Свернуть игровой чат') : chatTr('Открыть игровой чат');", self.logs)
        self.assertIn("fab.setAttribute('aria-expanded', chatWidgetOpen ? 'true' : 'false')", self.logs)
        self.assertIn('if (inp) inp.focus();', self.logs)


class MotionAndFocusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p0 = read(JS_DIR / 'p0.js')
        cls.all_js = '\n'.join(read(p) for p in sorted(JS_DIR.glob('*.js')))

    def test_scroll_into_view_respects_reduced_motion(self):
        self.assertNotRegex(self.all_js, r"behavior:\s*'smooth'\s*[},]")
        self.assertIn("behavior: reduce ? 'auto' : 'smooth'", self.p0)
        self.assertIn("behavior: incidentsReduce ? 'auto' : 'smooth'", self.p0)
        self.assertIn("prefers-reduced-motion: reduce", self.p0)

    def test_jump_links_focus_non_interactive_targets(self):
        start = self.p0.index('function p0JumpTo(targetId)')
        end = self.p0.index('function p0Init()', start)
        body = self.p0[start:end]
        self.assertIn("target.setAttribute('tabindex', '-1')", body)
        self.assertIn('target.focus({ preventScroll: true })', body)
        self.assertIn("prefers-reduced-motion: reduce", body)

    def test_form_errors_are_linked_to_fields(self):
        self.assertIn('function p0LinkFieldError(input, error, active)', self.p0)
        self.assertIn("input.setAttribute('aria-describedby', ids.join(' '))", self.p0)
        self.assertIn("input.setAttribute('aria-errormessage', errorId)", self.p0)
        self.assertIn("err.id = (input.id ? input.id : 'p0-calendar-field') + '-error'", self.p0)
        self.assertIn('p0LinkFieldError(input, err, true)', self.p0)
        self.assertIn('p0LinkFieldError(input, err, false)', self.p0)
        self.assertIn('p0PresetNameError(\'\')', self.p0)
        self.assertIn('if (input && error) p0LinkFieldError(input, error, true)', self.p0)
        self.assertIn('if (input && error) p0LinkFieldError(input, error, false)', self.p0)


class MobileDrawerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mobile = read(JS_DIR / 'app-mobile.js')

    def test_drawer_inerts_siblings_and_restores_only_own_changes(self):
        self.assertIn('let drawerInertNodes = [];', self.mobile)
        self.assertIn('function releaseDrawerInert()', self.mobile)
        self.assertIn('function applyDrawerInert(sb)', self.mobile)
        self.assertIn('drawerInertNodes.forEach(el => { el.inert = false; });', self.mobile)
        self.assertIn("el.id === 'sidebarScrim'", self.mobile)
        self.assertIn('if (el.inert) return;', self.mobile)
        self.assertIn("el.inert = true;\n        drawerInertNodes.push(el);", self.mobile)
        self.assertIn('applyDrawerInert(sb);', self.mobile)
        self.assertIn('releaseDrawerInert();', self.mobile)

    def test_drawer_tab_loop_and_escape_focus_return(self):
        self.assertIn('function trapMobileDrawerFocus(event)', self.mobile)
        self.assertIn('trapMobileDrawerFocus(event);', self.mobile)
        self.assertIn("if (event.key === 'Escape') closeMobileSidebar();", self.mobile)
        self.assertIn('const target = drawerLastFocus && document.contains(drawerLastFocus) ? drawerLastFocus : btn;', self.mobile)


class I18nAndTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p0 = read(JS_DIR / 'p0.js')
        cls.mods = read(JS_DIR / 'app-mods.js')
        cls.logs = read(JS_DIR / 'app-logs.js')
        cls.dicts = {
            code: json.loads(read(I18N_DIR / (code + '.json')))
            for code in LOCALES
        }

    def test_new_dynamic_keys_exist_in_every_locale(self):
        keys = (
            'Перейти к содержимому',
            'Редактор плагина: {name}',
            'Карточка игрока',
            'Свернуть игровой чат',
            'Найдено: {value} из {size} строк',
            'Ничего не найдено среди последних {value} строк',
            'сканируются последние {value} строк',
            'НЕТ СВЯЗИ',
            'ПАУЗА',
        )
        en = self.dicts['en']
        for key in keys:
            for code in LOCALES:
                value = self.dicts[code].get(key)
                self.assertIsInstance(value, str, (code, key))
                self.assertTrue(value.strip(), (code, key))
                if code != 'ru':
                    self.assertIsNone(CYRILLIC_RE.search(value), (code, key))
                if code not in ('en', 'ru'):
                    self.assertNotEqual(value, en[key], (code, key))
            self.assertNotEqual(key, en[key])

    def test_chat_button_labels_are_translated_in_secondary_locales(self):
        en = self.dicts['en']
        for key in ('Открыть игровой чат', 'Свернуть чат', 'Свернуть игровой чат'):
            for code in ('de', 'es', 'fr', 'pl', 'pt-br'):
                self.assertNotEqual(self.dicts[code][key], en[key], (code, key))
                self.assertIsNone(CYRILLIC_RE.search(self.dicts[code][key]), (code, key))

    def test_dynamic_strings_use_translation_helpers(self):
        self.assertIn("window.ki18n.t('Редактор плагина: {name}').replace('{name}', pluginName)", self.mods)
        self.assertIn("title.textContent = p0T('Карточка игрока')", self.p0)
        self.assertIn("logsTr('Найдено: {value} из {size} строк')", self.logs)
        self.assertIn("logsTr('НЕТ СВЯЗИ')", self.logs)
        self.assertIn("logsTr('ПАУЗА')", self.logs)
        self.assertIn("chatTr('Свернуть игровой чат')", self.logs)

    def test_dynamic_table_rows_get_sr_only_labels_and_regions(self):
        self.assertIn('function p0ApplyCellLabels(body, labels)', self.p0)
        self.assertIn("span.className = 'sr-only p0-mobile-label'", self.p0)
        self.assertIn('new MutationObserver(function (mutations)', self.p0)
        self.assertIn("body.dataset.p0MobileObserved = '1'", self.p0)
        self.assertIn("wrap.setAttribute('role', 'region')", self.p0)
        self.assertIn("wrap.setAttribute('tabindex', '0')", self.p0)
        self.assertIn('scope="col"', self.p0)
        self.assertIn('role="region" tabindex="0"', self.p0)


if __name__ == '__main__':
    unittest.main()
