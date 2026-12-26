"""Theme system checks: tokens, radii, boot script, selector, i18n, contrast.

Offline file checks only. Browser behaviour (no flash, glass blur, M3 state
layers, screenshots) was verified with Playwright during development.
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.dashboard_assets import (
    app_script_files,
    bootstrap_script,
    bundle_index,
    inline_script,
    inline_style as _asset_inline_style,
    read_asset,
)

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
LOGIN_HTML = ROOT / 'dashboard' / 'templates' / 'login.html'
TOKENS_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'tokens.css'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
P0_JS = ROOT / 'dashboard' / 'static' / 'js' / 'p0.js'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'

THEMES = ('graphite', 'ocean', 'emerald', 'motorsport', 'violet', 'liquid-glass', 'material',
          'beamng-classic', 'beamng-modern', 'beamng-legacy')
SCHEMES = ('ocean', 'emerald', 'motorsport', 'violet')
FULL_THEMES = ('liquid-glass', 'material', 'beamng-classic', 'beamng-modern', 'beamng-legacy')
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')
THEME_I18N_KEYS = ('Тема оформления', 'Графит', 'Океан', 'Изумруд', 'Мотоспорт',
                   'Фиолетовая', 'Liquid Glass', 'Material You 3',
                   'BeamNG Classic', 'BeamNG Modern', 'BeamNG Legacy',
                   'BeamNG', 'Полные темы', 'Цветовые схемы', 'Предпросмотр темы')
GRAPHITE_LEGACY = {
    '--bg': '#0b0c0f', '--sidebar-bg': '#111317', '--card-bg': '#15171d',
    '--card-inner': '#101116', '--card-border': '#242731', '--card-border-light': '#2f3340',
    '--surface-hover': '#1c1e26', '--surface-active': '#242732',
    '--accent': '#3b82f6', '--accent-hover': '#2563eb',
    '--text': '#f4f4f6', '--text-muted': '#9a9eac', '--text-dim': '#8a919e',
    '--success': '#22c55e', '--danger': '#ef4444', '--warning': '#f59e0b',
}
GRAPHITE_RC = {
    '--rc-bg': '#090a0c', '--rc-surface-1': '#101216', '--rc-surface-2': '#15181d',
    '--rc-accent': '#ffb020', '--rc-text': '#f3f4f6', '--rc-radius': '0px',
}


def read(path):
    return Path(path).read_text(encoding='utf-8')


def inline_style(html):
    return _asset_inline_style(html)


def head_html(html):
    return html.split('</head>', 1)[0]


def first_block(css, selector):
    idx = css.find(selector)
    if idx < 0:
        return ''
    brace = css.find('{', idx)
    if brace < 0:
        return ''
    depth = 0
    for pos in range(brace, len(css)):
        if css[pos] == '{':
            depth += 1
        elif css[pos] == '}':
            depth -= 1
            if depth == 0:
                return css[brace + 1:pos]
    return ''


def all_blocks(css, selector):
    blocks = []
    start = 0
    while True:
        idx = css.find(selector, start)
        if idx < 0:
            break
        brace = css.find('{', idx)
        if brace < 0:
            break
        depth = 0
        for pos in range(brace, len(css)):
            if css[pos] == '{':
                depth += 1
            elif css[pos] == '}':
                depth -= 1
                if depth == 0:
                    blocks.append(css[brace + 1:pos])
                    start = pos + 1
                    break
        else:
            break
    return blocks


def block_after(css, marker):
    idx = css.find(marker)
    if idx < 0:
        return ''
    brace = css.find('{', idx)
    if brace < 0:
        return ''
    depth = 0
    for pos in range(brace, len(css)):
        if css[pos] == '{':
            depth += 1
        elif css[pos] == '}':
            depth -= 1
            if depth == 0:
                return css[brace + 1:pos]
    return ''


def declarations(block):
    out = {}
    for name, value in re.findall(r'(--[a-z0-9-]+)\s*:\s*([^;]+);', block):
        out[name] = value.strip()
    return out


def parse_theme_tokens():
    tokens_css = read(TOKENS_CSS)
    index_html = read(INDEX_HTML)
    root = {}
    for block in all_blocks(tokens_css, ':root'):
        root.update(declarations(block))
    root.update(declarations(first_block(inline_style(index_html), ':root')))
    themes = {}
    for theme in THEMES:
        data = dict(root)
        if theme != 'graphite':
            block = first_block(tokens_css, 'html[data-theme="%s"] {' % theme)
            data.update(declarations(block))
        themes[theme] = data
    return themes


def _resolve(tokens, name, depth=0):
    if depth > 8:
        return None
    value = tokens.get(name)
    if value is None:
        return None
    match = re.fullmatch(r'var\((--[a-z0-9-]+)\)', value.strip())
    if match:
        return _resolve(tokens, match.group(1), depth + 1)
    return value


def parse_color(tokens, name):
    value = _resolve(tokens, name)
    if value is None:
        return None
    value = value.strip()
    match = re.match(r'rgba\(var\((--[a-z0-9-]+)\),\s*([\d.]+)\)', value)
    if match:
        rgb = _resolve(tokens, match.group(1))
        if not rgb:
            return None
        parts = [int(part) for part in rgb.split(',')]
        return (parts[0], parts[1], parts[2], float(match.group(2)))
    if value.startswith('#'):
        raw = value[1:]
        if len(raw) == 3:
            raw = ''.join(ch * 2 for ch in raw)
        return (int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16), 1.0)
    match = re.match(r'rgba?\(([^)]+)\)', value)
    if match:
        parts = [float(x) for x in re.split(r'[,\s/]+', match.group(1).strip()) if x]
        return (parts[0], parts[1], parts[2], parts[3] if len(parts) > 3 else 1.0)
    return None


def composite(fg, bg):
    alpha = fg[3] + bg[3] * (1 - fg[3])
    if alpha <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    return tuple(
        (fg[i] * fg[3] + bg[i] * bg[3] * (1 - fg[3])) / alpha for i in range(3)
    ) + (alpha,)


def luminance(color):
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
    return 0.2126 * channel(color[0]) + 0.7152 * channel(color[1]) + 0.0722 * channel(color[2])


def contrast(first, second):
    a, b = luminance(first), luminance(second)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def hover_rules_outside_fine_pointer(css):
    """Return selector preludes with :hover outside a fine-pointer media query."""
    text = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    stack = []
    prelude = ''
    bad = []
    for ch in text:
        if ch == '{':
            rule = ' '.join(prelude.split())
            in_hover = any(is_hover for is_hover, _ in stack)
            is_hover_media = rule.startswith('@media') and '(hover: hover) and (pointer: fine)' in rule
            if ':hover' in rule and not rule.startswith('@') and not (in_hover or is_hover_media):
                bad.append(rule)
            stack.append((is_hover_media, rule.startswith('@media')))
            prelude = ''
        elif ch == '}':
            prelude = ''
            if stack:
                stack.pop()
        elif ch == ';':
            prelude = ''
        else:
            prelude += ch
    return bad


def effective_surface(tokens, theme, surface_name):
    surface = parse_color(tokens, surface_name)
    if theme != 'liquid-glass' or surface[3] >= 1:
        return composite(surface, (0, 0, 0, 1))
    # Worst case: the brightest aurora stop over the base background, then glass.
    base = parse_color(tokens, '--bg')
    blob = composite((56, 189, 248, 0.32), base)
    return composite(surface, blob)


class ThemeStructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = bundle_index()
        cls.login = read(LOGIN_HTML)
        cls.tokens = read(TOKENS_CSS)
        cls.p0 = read(P0_CSS)
        cls.style = inline_style(cls.index)

    def test_default_theme_is_beamng_classic_and_keeps_original_tokens(self):
        self.assertIn('<html lang="ru" data-theme="beamng-classic">', self.index)
        self.assertIn('<html lang="ru" data-theme="beamng-classic">', self.login)
        tokens_root = {}
        for block in all_blocks(self.tokens, ':root'):
            tokens_root.update(declarations(block))
        # The legacy Graphite aliases now live in tokens.css, not app.css.
        for name, value in GRAPHITE_LEGACY.items():
            self.assertEqual(value, tokens_root.get(name), name)
        for name in ('--font', '--mono'):
            self.assertIn(name, tokens_root, name)
        app_root = declarations(first_block(self.style, ':root'))
        for name in ('--bg', '--sidebar-bg', '--card-bg', '--card-inner',
                     '--card-border', '--accent', '--text', '--text-muted',
                     '--font', '--mono'):
            self.assertNotIn(name, app_root, 'palette duplicate in app.css: %s' % name)
        self.assertIn('--mobile-quicknav-height: 56px;', first_block(self.style, ':root'))
        # login.html keeps an explicit sync'd fallback for when tokens.css fails.
        login_root = declarations(first_block(inline_style(self.login), ':root'))
        for name in ('--bg', '--sidebar-bg', '--card-bg', '--card-inner',
                     '--card-border', '--card-border-light', '--text',
                     '--text-muted', '--text-dim', '--danger'):
            self.assertEqual(tokens_root[name], login_root.get(name), name)
        for name, value in GRAPHITE_RC.items():
            self.assertEqual(value, tokens_root.get(name), name)
        for name in ('--rc-bg', '--rc-surface-1', '--rc-surface-2', '--rc-accent', '--rc-text'):
            self.assertEqual(GRAPHITE_RC[name], tokens_root.get(name), name)
        # No theme block may override graphite.
        self.assertNotIn('html[data-theme="graphite"] {', self.tokens)
        # The unused theme-transition helper is gone instead of sitting dead.
        self.assertNotIn('--theme-transition', self.tokens)

    def test_every_theme_has_a_token_block(self):
        required = ('--bg', '--sidebar-bg', '--card-bg', '--card-inner', '--card-border',
                    '--accent', '--action-bg', '--action-text', '--text', '--text-muted',
                    '--text-dim', '--success-text', '--danger-text', '--warning-text',
                    '--focus-outline', '--rc-bg', '--rc-surface-2', '--rc-accent', '--rc-text')
        for theme in SCHEMES + FULL_THEMES:
            with self.subTest(theme=theme):
                block = first_block(self.tokens, 'html[data-theme="%s"] {' % theme)
                self.assertTrue(block, theme)
                data = declarations(block)
                for name in required:
                    self.assertIn(name, data, '%s missing %s' % (theme, name))
                expected_scheme = 'light' if theme == 'beamng-legacy' else 'dark'
                self.assertIn('color-scheme: %s;' % expected_scheme, block)

    def test_no_global_radius_important_reset(self):
        for name, text in (('index', self.index), ('login', self.login),
                           ('tokens', self.tokens), ('p0', self.p0)):
            with self.subTest(file=name):
                self.assertNotRegex(text, r'border-radius\s*:\s*0\s*!important')
        reset = first_block(self.style, '* {')
        self.assertNotIn('border-radius', reset)
        self.assertIn('box-sizing: border-box;', reset)
        login_reset = first_block(inline_style(self.login), '* {')
        self.assertNotIn('border-radius', login_reset)

    def test_radius_tokens_and_radius_layer(self):
        tokens_root = {}
        for block in all_blocks(self.tokens, ':root'):
            tokens_root.update(declarations(block))
        for name in ('--radius-sm', '--radius-md', '--radius-lg', '--radius-xl', '--radius-pill',
                     '--radius-button', '--radius-chip', '--radius-card', '--radius-panel',
                     '--radius-modal', '--radius-input', '--radius-nav', '--radius-toast'):
            self.assertEqual('0px', tokens_root.get(name), name)
        for theme in SCHEMES:
            block = first_block(self.tokens, 'html[data-theme="%s"] {' % theme)
            data = declarations(block)
            for name, value in data.items():
                if name.startswith('--radius-'):
                    self.assertEqual('0px', value, '%s %s' % (theme, name))
        glass = declarations(first_block(self.tokens, 'html[data-theme="liquid-glass"] {'))
        material = declarations(first_block(self.tokens, 'html[data-theme="material"] {'))
        classic = declarations(first_block(self.tokens, 'html[data-theme="beamng-classic"] {'))
        modern = declarations(first_block(self.tokens, 'html[data-theme="beamng-modern"] {'))
        legacy = declarations(first_block(self.tokens, 'html[data-theme="beamng-legacy"] {'))
        classic_expected = {
            '--radius-xs': '2px', '--radius-sm': '3px', '--radius-md': '4px',
            '--radius-lg': '5px', '--radius-xl': '6px', '--radius-pill': '2px',
            '--radius-button': 'var(--radius-xs)', '--radius-chip': 'var(--radius-xs)',
            '--radius-card': 'var(--radius-md)', '--radius-panel': 'var(--radius-md)',
            '--radius-modal': 'var(--radius-xl)', '--radius-input': 'var(--radius-xs)',
            '--radius-nav': 'var(--radius-xs)', '--radius-toast': 'var(--radius-md)',
            '--radius-small': 'var(--radius-sm)', '--radius-tiny': 'var(--radius-xs)',
            '--radius-meter': 'var(--radius-xs)', '--rc-radius': 'var(--radius-xs)',
            '--rc-radius-sm': 'var(--radius-sm)',
        }
        modern_expected = {
            '--radius-xs': '4px', '--radius-sm': '6px', '--radius-md': '8px',
            '--radius-lg': '10px', '--radius-xl': '12px', '--radius-pill': '999px',
            '--radius-button': 'var(--radius-md)', '--radius-chip': 'var(--radius-sm)',
            '--radius-card': 'var(--radius-lg)', '--radius-panel': 'var(--radius-lg)',
            '--radius-modal': 'var(--radius-xl)', '--radius-input': 'var(--radius-md)',
            '--radius-nav': 'var(--radius-md)', '--radius-toast': 'var(--radius-lg)',
            '--radius-small': 'var(--radius-sm)', '--radius-tiny': 'var(--radius-xs)',
            '--radius-meter': 'var(--radius-xs)', '--rc-radius': 'var(--radius-md)',
            '--rc-radius-sm': 'var(--radius-sm)',
        }
        legacy_expected = {
            '--radius-xs': '1px', '--radius-sm': '2px', '--radius-md': '2px',
            '--radius-lg': '2px', '--radius-xl': '2px', '--radius-pill': '2px',
            '--radius-button': 'var(--radius-sm)', '--radius-chip': 'var(--radius-xs)',
            '--radius-card': 'var(--radius-md)', '--radius-panel': 'var(--radius-md)',
            '--radius-modal': 'var(--radius-xl)', '--radius-input': 'var(--radius-xs)',
            '--radius-nav': 'var(--radius-xs)', '--radius-toast': 'var(--radius-md)',
            '--radius-small': 'var(--radius-sm)', '--radius-tiny': 'var(--radius-xs)',
            '--radius-meter': 'var(--radius-xs)', '--rc-radius': 'var(--radius-xs)',
            '--rc-radius-sm': 'var(--radius-xs)',
        }
        for data, expected in ((glass, {'--radius-sm': '10px', '--radius-md': '14px', '--radius-lg': '20px',
                                        '--radius-xl': '28px', '--radius-pill': '999px'}),
                               (material, {'--radius-xs': '4px', '--radius-sm': '8px', '--radius-md': '12px',
                                           '--radius-lg': '16px', '--radius-xl': '28px', '--radius-pill': '999px'}),
                               (classic, classic_expected),
                               (modern, modern_expected),
                               (legacy, legacy_expected)):
            for name, value in expected.items():
                self.assertEqual(value, data.get(name), name)
        # Radius layer covers the component families used across the panel.
        layer = self.tokens[self.tokens.index('Radius layer'):]
        for selector in ('.btn', '.filter-btn', '.chat-new-btn', '.badge-status', '.status-badge',
                         '.input-field', '.card', '.stat-card', '.table-container', '.terminal',
                         '.modal-card', '.login-card', '.nav-item', '.toast', '.p0-notify-group',
                         '.p0-notify-events', '.p0-calendar-card', '.race-preset-card'):
            self.assertIn(selector, layer, selector)
        for token in ('var(--radius-button)', 'var(--radius-chip)', 'var(--radius-input)',
                      'var(--radius-panel)', 'var(--radius-card)', 'var(--radius-modal)',
                      'var(--radius-nav)', 'var(--radius-toast)'):
            self.assertIn(token, layer, token)
        self.assertIn('border-radius: var(--radius-pill);', self.p0)
        self.assertIn('border-radius: var(--radius-modal);', self.login)
        self.assertIn('border-radius: var(--radius-input);', self.login)
        self.assertIn('border-radius: var(--radius-button);', self.login)

    def test_inline_radius_hardcodes_are_gone(self):
        for marker in ('border-radius: 6px;', 'border-radius: 4px;', 'border-radius: 8px;',
                       'border-radius: 3px;', 'border-radius:6px;'):
            self.assertNotIn(marker, self.style)
            self.assertNotIn(marker, self.index)
            self.assertNotIn(marker, self.login)
        self.assertNotIn('border-radius: 50%;', self.p0)

    def test_liquid_glass_uses_backdrop_filter_with_fallback(self):
        block = first_block(self.tokens, 'html[data-theme="liquid-glass"] {')
        data = declarations(block)
        self.assertIn('--glass-filter: blur(var(--glass-blur)) saturate(var(--glass-saturate)) brightness(var(--glass-brightness));', self.tokens)
        self.assertIn('--glass-filter-panel: blur(var(--glass-blur-panel)) saturate(var(--glass-saturate)) brightness(var(--glass-brightness));', self.tokens)
        self.assertIn('--glass-filter-overlay: blur(10px) saturate(130%);', self.tokens)
        self.assertIn('backdrop-filter: var(--glass-filter);', self.tokens)
        self.assertIn('-webkit-backdrop-filter: var(--glass-filter);', self.tokens)
        self.assertEqual('24px', data.get('--glass-blur'))
        self.assertEqual('14px', data.get('--glass-blur-panel'))
        self.assertEqual('180%', data.get('--glass-saturate'))
        self.assertEqual('1.08', data.get('--glass-brightness'))
        self.assertTrue(data['--card-bg'].startswith('rgba('))
        self.assertTrue(data['--sidebar-bg'].startswith('rgba('))
        self.assertIn('@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px)))', self.tokens)
        fallback = block_after(self.tokens, '@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px)))')
        self.assertIn('html[data-theme="liquid-glass"] {', fallback)
        self.assertIn('--card-bg: #121a29;', fallback)
        self.assertIn('--sidebar-bg: #0d131f;', fallback)
        self.assertIn('background-image: none;', fallback)
        self.assertIn('--glass-filter: none;', fallback)
        self.assertIn('--glass-filter-panel: none;', fallback)
        self.assertIn('--glass-fill-inset: #0c121e;', fallback)
        # Reduced motion disables transitions, never the backdrop blur itself.
        reduced_marker = '@media (prefers-reduced-motion: reduce)'
        reduced_parts = []
        pos = self.tokens.find(reduced_marker)
        while pos >= 0:
            brace = self.tokens.find('{', pos)
            depth = 0
            for idx in range(brace, len(self.tokens)):
                if self.tokens[idx] == '{':
                    depth += 1
                elif self.tokens[idx] == '}':
                    depth -= 1
                    if depth == 0:
                        reduced_parts.append(self.tokens[brace + 1:idx])
                        break
            pos = self.tokens.find(reduced_marker, pos + 1)
        glass_reduced = [part for part in reduced_parts if 'html[data-theme="liquid-glass"]' in part]
        self.assertTrue(glass_reduced)
        self.assertIn('transition: none;', glass_reduced[0])
        self.assertNotIn('backdrop-filter', glass_reduced[0])
        self.assertNotIn('filter: none', glass_reduced[0])

    def test_liquid_glass_blur_budget_stays_on_chrome_and_overlays(self):
        match = re.search(
            r'([^{}]+)\{\s*backdrop-filter: var\(--glass-filter\);\s*'
            r'-webkit-backdrop-filter: var\(--glass-filter\);\s*\}',
            self.tokens,
        )
        self.assertIsNotNone(match)
        blur_selectors = match.group(1)
        for selector in ('.sidebar', '.chat-widget-panel', '.modal-card', '.toast',
                         '.mobile-topbar', '.mobile-quicknav'):
            self.assertIn('html[data-theme="liquid-glass"] %s' % selector, blur_selectors, selector)
        for selector in ('.card', '.stat-card', '.status-rail', '.table-container', '.terminal',
                         '.time-hero', '.time-slider-wrap', '.ev-phase', '.filter-tabs',
                         '.bulk-actions-bar', '.tools-strip', '.sync-tools', '.restart-countdown',
                         '.login-card', '.modal-overlay'):
            self.assertNotIn('html[data-theme="liquid-glass"] %s' % selector, blur_selectors, selector)
        # Content surfaces keep a dense fill and no backdrop blur on any width.
        self.assertNotIn('backdrop-filter: var(--glass-filter-panel);', self.tokens)
        overlay = first_block(self.tokens, 'html[data-theme="liquid-glass"] .modal-overlay {')
        self.assertIn('background: rgba(2, 4, 10, 0.72);', overlay)
        self.assertNotIn('backdrop-filter', overlay)

    def test_liquid_glass_edge_light_and_nested_separation(self):
        block = first_block(self.tokens, 'html[data-theme="liquid-glass"] {')
        data = declarations(block)
        for name in ('--glass-highlight', '--glass-highlight-strong', '--glass-highlight-soft',
                     '--glass-line', '--glass-line-strong', '--glass-shade',
                     '--glass-inner-glow', '--glass-accent', '--glass-accent-soft',
                     '--glass-fill-inset', '--glass-fill-raise', '--glass-fill-control',
                     '--glass-sheen', '--glass-sheen-control', '--glass-sheen-control-hover'):
            self.assertIn(name, data, name)
        # Top-level panes carry a bright top rim and a soft inner glow.
        self.assertIn('border-top-color: var(--glass-highlight);', self.tokens)
        self.assertIn('inset 0 1px 0 var(--glass-highlight),', self.tokens)
        self.assertIn('inset 0 1px 18px var(--glass-inner-glow),', self.tokens)
        self.assertIn('background-image: var(--glass-sheen);', self.tokens)
        # Buttons and fields get a specular edge; focus adds an accent glint.
        self.assertIn('html[data-theme="liquid-glass"] .btn {', self.tokens)
        self.assertIn('background-image: var(--glass-sheen-control);', self.tokens)
        self.assertIn('html[data-theme="liquid-glass"] .btn.btn-primary {', self.tokens)
        self.assertIn('html[data-theme="liquid-glass"] .input-field:focus,', self.tokens)
        self.assertIn('inset 0 -1px 0 rgba(var(--accent-rgb), 0.55),', self.tokens)
        # Nested glass drops the second blur and switches tint.
        self.assertIn('/* Glass on glass:', self.tokens)
        nested = self.tokens[self.tokens.index('/* Glass on glass:'):self.tokens.index('/* Buttons and fields:')]
        self.assertIn('background-color: var(--glass-fill-inset);', nested)
        self.assertIn('background-color: var(--glass-fill-raise);', nested)
        self.assertIn('backdrop-filter: none;', nested)
        self.assertIn('-webkit-backdrop-filter: none;', nested)
        for nested_sel in ('.ev-fieldset', '.ev-preset-card', '.race-preset-card',
                           '.p0-calendar-card', '.p0-notify-group', '.table-container',
                           '.terminal', '.time-preset-card'):
            self.assertIn(nested_sel, nested, nested_sel)
        outer = self.tokens[self.tokens.index('/* Top-level glass:'):self.tokens.index('/* Rim light on panels')]
        for nested_sel in ('.ev-preset-card', '.race-preset-card', '.p0-notify-group',
                           '.p0-calendar-card', '.time-preset-card', '.ev-fieldset'):
            self.assertNotIn(nested_sel, outer, nested_sel)
        self.assertIn('html[data-theme="liquid-glass"] .sidebar,', outer)
        self.assertIn('html[data-theme="liquid-glass"] .modal-card,', outer)
        self.assertNotIn('html[data-theme="liquid-glass"] .card,', outer)
        # No blur is attached to table rows or cells.
        for row_selector in ('liquid-glass"] tr', 'liquid-glass"] td', 'liquid-glass"] th'):
            self.assertNotIn(row_selector, self.tokens, row_selector)

    def test_liquid_glass_corner_shape_progressive_enhancement(self):
        marker = '@supports (corner-shape: squircle)'
        self.assertIn(marker, self.tokens)
        block = block_after(self.tokens, marker)
        self.assertIn('corner-shape: squircle;', block)
        for selector in ('.sidebar', '.card', '.modal-card', '.login-card', '.input-field',
                         '.table-container', '.toast'):
            self.assertIn(selector, block, selector)
        # Plain border-radius tokens remain the fallback outside @supports.
        layer = self.tokens[self.tokens.index('Radius layer'):]
        self.assertIn('border-radius: var(--radius-panel);', layer)
        self.assertIn('border-radius: var(--radius-input);', layer)

    def test_liquid_glass_accessibility_fallbacks(self):
        self.assertIn('@media (prefers-reduced-transparency: reduce)', self.tokens)
        self.assertIn('@media (prefers-contrast: more)', self.tokens)
        reduced = block_after(self.tokens, '@media (prefers-reduced-transparency: reduce)')
        self.assertIn('html[data-theme="liquid-glass"] {', reduced)
        self.assertIn('--card-bg: #121a29;', reduced)
        self.assertIn('--sidebar-bg: #0d131f;', reduced)
        self.assertIn('--glass-fill-inset: #0c121e;', reduced)
        self.assertIn('--glass-fill-control: #070b13;', reduced)
        self.assertIn('--glass-inner-glow: transparent;', reduced)
        for token in ('--glass-filter: none;', '--glass-filter-panel: none;',
                      '--glass-filter-overlay: none;'):
            self.assertIn(token, reduced, token)
        contrast = block_after(self.tokens, '@media (prefers-contrast: more)')
        self.assertIn('--card-border: rgba(255, 255, 255, 0.58);', contrast)
        self.assertIn('--glass-fill-control: #070b13;', contrast)
        self.assertIn('--glass-filter: none;', contrast)
        self.assertIn('background-image: none;', contrast)
        self.assertIn('--focus-outline: #ffffff;', contrast)
        self.assertIn('--border-field: #c9d6e8;', contrast)
        self.assertIn('outline: 3px solid var(--focus-outline);', contrast)
        self.assertIn('html[data-theme="liquid-glass"] .modal-overlay {', contrast)

    def test_liquid_glass_mobile_and_scroll_performance(self):
        self.assertIn('*/\n@media (max-width: 900px) {\n  html[data-theme="liquid-glass"] {', self.tokens)
        mobile = block_after(self.tokens, '/* Phones: lighter blur')
        self.assertIn('--glass-blur: 14px;', mobile)
        self.assertIn('--glass-filter-panel: none;', mobile)
        self.assertIn('--card-bg: rgba(18, 26, 41, 0.68);', mobile)
        self.assertIn('.sidebar:not(.mobile-open)', mobile)
        self.assertIn('backdrop-filter: none;', mobile)
        # Phone media comes before the opaque no-backdrop / preference fallbacks
        # so the accessible fallbacks still win on older or constrained setups.
        phones = self.tokens.index('/* Phones: lighter blur')
        supports = self.tokens.index('@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px)))')
        reduced = self.tokens.index('@media (prefers-reduced-transparency: reduce)')
        contrast = self.tokens.index('@media (prefers-contrast: more)')
        self.assertLess(phones, supports)
        self.assertLess(phones, reduced)
        self.assertLess(phones, contrast)

    def test_theme_backgrounds_are_not_fixed_on_phones(self):
        for theme in ('liquid-glass', 'beamng-classic'):
            with self.subTest(theme=theme):
                self.assertIn(
                    'html[data-theme="%s"] body {\n    background-attachment: scroll;' % theme,
                    self.tokens,
                )
                self.assertIn('html[data-theme="%s"] body {\n  background-color:' % theme, self.tokens)

    def test_liquid_glass_and_material_compact_sidebar_navigation(self):
        for theme in ('liquid-glass', 'material'):
            with self.subTest(theme=theme):
                nav = first_block(self.tokens, 'html[data-theme="%s"] .nav-item {' % theme)
                self.assertIn('padding: 6px 14px;', nav)
                self.assertIn('margin: 1px 10px;', nav)
                self.assertNotIn('margin: 0;', nav)
                title = first_block(self.tokens, 'html[data-theme="%s"] .nav-section-title {' % theme)
                self.assertIn('padding: 6px 16px 1px;', title)
                sidebar_nav = first_block(self.tokens, 'html[data-theme="%s"] .sidebar-nav {' % theme)
                self.assertIn('padding: 4px 0;', sidebar_nav)

    def test_hover_rules_only_apply_to_fine_pointers(self):
        self.assertEqual([], hover_rules_outside_fine_pointer(self.tokens))
        self.assertIn('@media (hover: hover) and (pointer: fine) {\n  html[data-theme="material"] .nav-item:hover', self.tokens)
        self.assertIn('@media (hover: hover) and (pointer: fine) {\n  html[data-theme="beamng-modern"] .nav-item:hover', self.tokens)
        self.assertIn('@media (hover: hover) and (pointer: fine) {\n  html[data-theme="beamng-legacy"] .nav-item:hover', self.tokens)

    def test_beamng_themes_use_sampled_palettes_and_components(self):
        classic = declarations(first_block(self.tokens, 'html[data-theme="beamng-classic"] {'))
        modern = declarations(first_block(self.tokens, 'html[data-theme="beamng-modern"] {'))
        self.assertEqual('#202020', classic['--bg'])
        self.assertEqual('#333333', classic['--card-bg'])
        self.assertEqual('#ff8533', classic['--accent'])
        self.assertEqual('#b83c00', classic['--action-bg'])
        self.assertEqual('#ffffff', classic['--action-text'])
        self.assertEqual('#140a02', classic['--rc-text-on-accent'])
        self.assertEqual('#ff8533', classic['--rc-accent'])
        self.assertEqual('#18191c', modern['--bg'])
        self.assertEqual('#24262a', modern['--card-bg'])
        self.assertEqual('#ff6a00', modern['--accent'])
        self.assertEqual('#ff6a00', modern['--action-bg'])
        self.assertEqual('#140a02', modern['--action-text'])
        self.assertEqual('#ff6a00', modern['--rc-accent'])
        self.assertEqual('47, 127, 213', modern['--info-rgb'])
        rules = self.tokens[self.tokens.index('html[data-theme="beamng-classic"] body {'):]
        for marker in ('html[data-theme="beamng-classic"] .card-title {',
                       'text-transform: uppercase;',
                       'html[data-theme="beamng-classic"] :where(button, a, input, select, textarea, summary',
                       'html[data-theme="beamng-modern"] .nav-item {',
                       'border-left-width: 0;',
                       'box-shadow: inset 3px 0 0 var(--accent);',
                       'html[data-theme="beamng-modern"] .input-field:focus {',
                       'box-shadow: 0 0 0 3px rgba(255, 106, 0, 0.22);',
                       'html[data-theme="beamng-modern"] .nav-badge {',
                       'html[data-theme="beamng-modern"] .status-badge',
                       'html[data-theme="beamng-classic"] .btn:active:not(:disabled)',
                       'html[data-theme="beamng-modern"] .btn:active:not(:disabled)',
                       'transform: scale(0.98);',
                       'html[data-theme="beamng-modern"] .btn,\nhtml[data-theme="beamng-modern"] .filter-btn'):
            self.assertIn(marker, rules, marker)
        self.assertIn('html[data-theme="beamng-classic"] .btn,\nhtml[data-theme="beamng-classic"] .filter-btn,',
                      rules)

    def test_beamng_legacy_light_palette_and_components(self):
        legacy = declarations(first_block(self.tokens, 'html[data-theme="beamng-legacy"] {'))
        self.assertEqual('#edf0f2', legacy['--bg'])
        self.assertEqual('#ffffff', legacy['--card-bg'])
        self.assertEqual('#1f2328', legacy['--text'])
        self.assertEqual('#9a4100', legacy['--accent'])
        self.assertEqual('#4f7088', legacy['--nav-active-bg'])
        self.assertEqual('#e86a00', legacy['--action-bg'])
        self.assertEqual('#1a0f04', legacy['--action-text'])
        self.assertEqual('#b3261e', legacy['--danger-text'])
        self.assertEqual('#8a4b00', legacy['--warning-text'])
        self.assertEqual('#166534', legacy['--success-text'])
        self.assertEqual('#ffffff', legacy['--toast-bg'])
        self.assertEqual('#1f2328', legacy['--toast-text'])
        self.assertEqual('#fbfcfd', legacy['--terminal-bg'])
        self.assertEqual('0, 0, 0', legacy['--tint-rgb'])
        block = first_block(self.tokens, 'html[data-theme="beamng-legacy"] {')
        self.assertIn('color-scheme: light;', block)
        rules = self.tokens[self.tokens.index('html[data-theme="beamng-legacy"] body {'):]
        for marker in ('html[data-theme="beamng-legacy"] .sidebar-brand {',
                       'background: #4f7088;',
                       'html[data-theme="beamng-legacy"] .nav-item.active {',
                       'border-left-color: #f47b20;',
                       'html[data-theme="beamng-legacy"] .card-title {',
                       'text-transform: uppercase;',
                       'html[data-theme="beamng-legacy"] .input-field {',
                       'background: #ffffff;',
                       'html[data-theme="beamng-legacy"] .terminal {',
                       'html[data-theme="beamng-legacy"] .login-card .brand {',
                       'html[data-theme="beamng-legacy"] .mobile-quicknav {',
                       'background: #22262a;',
                       'html[data-theme="beamng-legacy"] .btn:active:not(:disabled)',
                       'html[data-theme="beamng-legacy"] .btn,\nhtml[data-theme="beamng-legacy"] .filter-btn,'):
            self.assertIn(marker, rules, marker)

    def material_section(self):
        start = self.tokens.index('Material You 3 — dark M3 tonal scheme')
        end = self.tokens.index('BeamNG Classic — the old BeamNG.drive interface', start)
        return self.tokens[start:end]

    def test_material_you_3_roles_state_layers_and_elevation(self):
        block = first_block(self.tokens, 'html[data-theme="material"] {')
        data = declarations(block)
        for name in ('--md-primary', '--md-on-primary', '--md-primary-container',
                     '--md-on-primary-container', '--md-secondary', '--md-on-secondary',
                     '--md-secondary-container', '--md-on-secondary-container',
                     '--md-tertiary', '--md-on-tertiary', '--md-tertiary-container',
                     '--md-on-tertiary-container', '--md-error', '--md-on-error',
                     '--md-error-container', '--md-on-error-container',
                     '--md-surface', '--md-on-surface', '--md-on-surface-variant',
                     '--md-surface-container-lowest', '--md-surface-container-low',
                     '--md-surface-container', '--md-surface-container-high',
                     '--md-surface-container-highest', '--md-inverse-surface',
                     '--md-inverse-on-surface', '--md-outline', '--md-outline-variant',
                     '--md-state-hover', '--md-state-focus', '--md-state-pressed',
                     '--md-state-selected-hover', '--md-primary-hover', '--md-primary-pressed',
                     '--md-disabled-container', '--md-disabled-content',
                     '--md-elevation-1', '--md-elevation-2', '--md-elevation-3', '--md-elevation-4'):
            self.assertIn(name, data, name)
        self.assertEqual('#d0bcff', data['--md-primary'])
        self.assertEqual('#381e72', data['--md-on-primary'])
        self.assertEqual('#4f378b', data['--md-primary-container'])
        self.assertEqual('#eaddff', data['--md-on-primary-container'])
        self.assertEqual('#211f26', data['--md-surface-container'])
        self.assertEqual('#313033', data.get('--toast-text'))
        self.assertEqual('#e6e0e9', data.get('--toast-bg'))
        self.assertEqual('rgba(230, 224, 233, 0.08)', data['--md-state-hover'])
        self.assertEqual('rgba(230, 224, 233, 0.1)', data['--md-state-pressed'])
        # Mobile chrome is opaque Material surface, never translucent.
        self.assertEqual('#1d1b20', data.get('--mobile-chrome-bg'))
        self.assertEqual('#1d1b20', data.get('--mobile-quicknav-bg'))
        self.assertEqual('#211f26', data.get('--card-bg'))
        self.assertEqual('#1d1b20', data.get('--sidebar-bg'))

        material_rules = self.material_section()
        for marker in ('var(--md-surface-container)', 'var(--md-elevation-3)',
                       'var(--md-secondary-container)', 'var(--md-state-hover)',
                       'var(--md-state-pressed)', 'var(--md-primary-container)',
                       'var(--md-primary-hover)', 'var(--md-primary-pressed)',
                       'var(--md-error)', 'var(--md-tertiary-container)',
                       'outline: 3px solid var(--md-primary);'):
            self.assertIn(marker, material_rules, marker)

    def test_material_shape_families_are_distinct(self):
        data = declarations(first_block(self.tokens, 'html[data-theme="material"] {'))
        # M3 shape families: full for buttons/nav, small chips, medium cards,
        # large panels, extra-large dialogs, extra-small fields.
        self.assertEqual('var(--radius-pill)', data['--radius-button'])
        self.assertEqual('var(--radius-pill)', data['--radius-nav'])
        self.assertEqual('var(--radius-sm)', data['--radius-chip'])
        self.assertEqual('var(--radius-md)', data['--radius-card'])
        self.assertEqual('var(--radius-lg)', data['--radius-panel'])
        self.assertEqual('var(--radius-xl)', data['--radius-modal'])
        self.assertEqual('var(--radius-xs)', data['--radius-input'])
        material_rules = self.material_section()
        self.assertIn('html[data-theme="material"] .filter-btn {\n  border-radius: var(--radius-chip);', material_rules)
        self.assertNotIn('html[data-theme="material"] .filter-btn {\n  border-radius: var(--radius-pill);', material_rules)

    def test_material_surfaces_use_tonal_roles_without_glass_or_decoration(self):
        material_rules = self.material_section()
        block = first_block(self.tokens, 'html[data-theme="material"] {')
        # No glass, blur, sheen or gradient in the Material block.
        for forbidden in ('backdrop-filter: blur', 'linear-gradient', 'radial-gradient',
                          '--glass-', '#564e64'):
            self.assertNotIn(forbidden, block, forbidden)
        for forbidden in ('backdrop-filter: blur', 'linear-gradient', 'radial-gradient',
                          '--glass-', '#564e64', 'var(--md-elevation-1)'):
            self.assertNotIn(forbidden, material_rules, forbidden)
        # Opaque surfaces are declared with plain hex roles.
        for name in ('--bg', '--sidebar-bg', '--card-bg', '--card-inner', '--toast-bg'):
            self.assertRegex(declarations(block)[name], r'^#[0-9a-f]{6}$', name)
        # Stationary cards are tonal: no outline, no shadow.
        for selector in ('.card', '.stat-card', '.status-rail'):
            rule = first_block(material_rules, 'html[data-theme="material"] %s {' % selector)
            self.assertIn('box-shadow: none;', rule, selector)
            self.assertIn('border-color: transparent;', rule, selector)
        self.assertIn('background: var(--md-surface-container);', first_block(material_rules, 'html[data-theme="material"] .card {'))
        self.assertIn('background: var(--md-surface-container-high);', first_block(material_rules, 'html[data-theme="material"] .stat-card {'))
        self.assertIn('background: var(--md-surface-container-lowest);', first_block(material_rules, 'html[data-theme="material"] .terminal {'))
        # Shadow elevation only on overlays that cover content.
        for selector in ('.modal-card', '.chat-widget-panel', '.toast'):
            rule = first_block(material_rules, 'html[data-theme="material"] %s {' % selector)
            self.assertIn('box-shadow: var(--md-elevation-3);', rule, selector)
        self.assertIn('background: var(--md-inverse-surface);', first_block(material_rules, 'html[data-theme="material"] .toast {'))
        # Nested list rows are flat dividers, not cards in cards.
        self.assertIn('html[data-theme="material"] .p0-users-list { gap: 0; }', material_rules)
        rows = first_block(material_rules, 'html[data-theme="material"] .p0-users-list > .p0-user-row {')
        self.assertIn('background: transparent;', rows)
        self.assertIn('border-top: 1px solid var(--md-outline-variant);', rows)
        # Mobile chrome drops the shared backdrop blur.
        topbar = first_block(material_rules, 'html[data-theme="material"] .mobile-topbar {')
        self.assertIn('backdrop-filter: none;', topbar)
        self.assertIn('-webkit-backdrop-filter: none;', topbar)
        self.assertIn('background: var(--md-surface-container);', topbar)
        self.assertIn('box-shadow: none;', first_block(material_rules, 'html[data-theme="material"] .mobile-quicknav {'))

    def test_material_states_and_controls(self):
        material_rules = self.material_section()
        # Filled primary keeps on-primary and darkens by the state layer.
        hover = first_block(material_rules, 'html[data-theme="material"] .btn-primary:hover:not(:disabled) {')
        self.assertIn('background: var(--md-primary-hover);', hover)
        self.assertIn('color: var(--md-on-primary);', hover)
        self.assertNotIn('var(--md-primary-container)', hover)
        # Outlined default button uses primary state layer on hover.
        self.assertIn('background: var(--md-state-primary-hover);',
                      first_block(material_rules, 'html[data-theme="material"] .btn:hover:not(:disabled) {'))
        # Status buttons keep their semantic fills (higher-specificity .btn no longer wipes them).
        self.assertIn('html[data-theme="material"] .btn-success { background: var(--btn-success-bg); border-color: var(--btn-success-border); }', material_rules)
        self.assertIn('html[data-theme="material"] .btn-warning { background: var(--btn-warning-bg); border-color: var(--btn-warning-border); }', material_rules)
        self.assertIn('html[data-theme="material"] .btn-danger { background: var(--btn-danger-bg); border-color: var(--btn-danger-border); }', material_rules)
        for tone in ('success', 'warning', 'danger'):
            self.assertIn('html[data-theme="material"] .btn-%s:hover:not(:disabled)' % tone, material_rules, tone)
        # Disabled buttons are explicit tonal states, not dimmed brand fills.
        disabled = first_block(material_rules, 'html[data-theme="material"] .btn:disabled,\nhtml[data-theme="material"] .btn[disabled] {')
        self.assertIn('opacity: 1;', disabled)
        self.assertIn('color: var(--md-disabled-content);', disabled)
        primary_disabled = first_block(material_rules, 'html[data-theme="material"] .btn-primary:disabled,')
        self.assertIn('background: var(--md-disabled-container);', primary_disabled)
        # Fields focus visibly without layout shift and flag invalid state with error role.
        focus = first_block(material_rules, 'html[data-theme="material"] .input-field:focus {')
        self.assertIn('border-color: var(--md-primary);', focus)
        self.assertIn('box-shadow: inset 0 0 0 1px var(--md-primary);', focus)
        self.assertIn('html[data-theme="material"] .input-field:focus-visible {', material_rules)
        self.assertIn('border-color: var(--md-error);',
                      first_block(material_rules, 'html[data-theme="material"] .input-field[aria-invalid="true"],\nhtml[data-theme="material"] .input-field.is-invalid {'))
        self.assertIn('caret-color: var(--md-primary);', material_rules)
        self.assertIn('accent-color: var(--md-primary);', material_rules)
        # Selected navigation/chips use secondary-container and a layered hover token.
        self.assertIn('background: var(--md-state-selected-hover);',
                      first_block(material_rules, 'html[data-theme="material"] .nav-item.active:hover {'))
        self.assertIn('background: var(--md-state-selected-hover);',
                      first_block(material_rules, 'html[data-theme="material"] .filter-btn.active:hover {'))
        # Active preset uses primary-container, not a border accent.
        active = first_block(material_rules, 'html[data-theme="material"] .ev-preset-card.is-active,')
        self.assertIn('background: var(--md-primary-container);', active)
        self.assertIn('border-color: transparent;', active)
        # Preset actions carry distinct M3 emphasis.
        self.assertIn('html[data-theme="material"] .race-preset-actions .btn[data-p0-action="preset-apply"]:not(:disabled) {', material_rules)
        self.assertIn('background: var(--md-secondary-container);',
                      first_block(material_rules, 'html[data-theme="material"] .race-preset-actions .btn[data-p0-action="preset-apply"]:not(:disabled) {'))
        # 48px touch targets on compact widths and reduced-motion handling.
        mobile = material_rules[material_rules.index('@media (max-width: 900px) {'):]
        self.assertIn('html[data-theme="material"] .btn,', mobile)
        self.assertIn('min-height: 48px;', mobile)
        self.assertIn('#pane-events .btn', mobile)
        self.assertIn('width: 48px;', mobile)
        reduced = material_rules[material_rules.index('@media (prefers-reduced-motion: reduce) {'):]
        for selector in ('.btn', '.nav-item', '.filter-btn', '.input-field', '.ev-preset-card',
                         '.race-preset-card', '.p0-calendar-card', '.time-preset-card'):
            self.assertIn('html[data-theme="material"] %s' % selector, reduced, selector)
        self.assertIn('transition: none;', reduced)
        self.assertIn('html[data-theme="material"] .btn:active:not(:disabled) { transform: none; }', reduced)

    def test_material_role_pairs_meet_contrast(self):
        tokens = parse_theme_tokens()['material']
        pairs = (
            ('--md-on-primary', '--md-primary', 4.5),
            ('--md-on-primary', '--md-primary-hover', 4.5),
            ('--md-on-primary', '--md-primary-pressed', 4.5),
            ('--md-on-primary-container', '--md-primary-container', 4.5),
            ('--md-on-secondary', '--md-secondary', 4.5),
            ('--md-on-secondary-container', '--md-secondary-container', 4.5),
            ('--md-on-secondary-container', '--md-state-selected-hover', 4.5),
            ('--md-on-tertiary', '--md-tertiary', 4.5),
            ('--md-on-tertiary-container', '--md-tertiary-container', 4.5),
            ('--md-on-error', '--md-error', 4.5),
            ('--md-on-error-container', '--md-error-container', 4.5),
            ('--md-inverse-on-surface', '--md-inverse-surface', 4.5),
        )
        for fg_name, bg_name, threshold in pairs:
            fg = parse_color(tokens, fg_name)
            bg = parse_color(tokens, bg_name)
            self.assertIsNotNone(fg, fg_name)
            self.assertIsNotNone(bg, bg_name)
            ratio = contrast(composite(fg, bg), bg)
            self.assertGreaterEqual(ratio, threshold, '%s on %s is %.2f' % (fg_name, bg_name, ratio))
        for fg_name in ('--md-on-surface', '--md-on-surface-variant'):
            fg = parse_color(tokens, fg_name)
            for surface_name in ('--md-surface', '--md-surface-container-lowest',
                                 '--md-surface-container-low', '--md-surface-container',
                                 '--md-surface-container-high', '--md-surface-container-highest'):
                surface = parse_color(tokens, surface_name)
                ratio = contrast(composite(fg, surface), surface)
                self.assertGreaterEqual(ratio, 4.5, '%s on %s is %.2f' % (fg_name, surface_name, ratio))
        # Non-text roles: focus primary and outline boundaries reach 3:1.
        for role, surface_name in (('--md-primary', '--md-surface'), ('--md-primary', '--md-surface-container'),
                                   ('--md-outline', '--md-surface-container-low'),
                                   ('--md-outline', '--md-surface-container')):
            fg = parse_color(tokens, role)
            surface = parse_color(tokens, surface_name)
            ratio = contrast(composite(fg, surface), surface)
            self.assertGreaterEqual(ratio, 3.0, '%s on %s is %.2f' % (role, surface_name, ratio))


class ThemeBootAndSelectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = bundle_index()
        cls.login = read(LOGIN_HTML)
        cls.index_head = head_html(cls.index)
        cls.login_head = head_html(cls.login)

    def test_head_boot_script_precedes_styles_and_validates_storage(self):
        for name, head, html in (('index', self.index_head, self.index),
                                 ('login', self.login_head, self.login)):
            with self.subTest(file=name):
                self.assertIn('<script data-theme-boot>', head)
                boot_pos = head.index('<script data-theme-boot>')
                self.assertLess(boot_pos, head.index('<link rel="stylesheet"'))
                boot = head[boot_pos:head.index('</script>', boot_pos)]
                self.assertIn("localStorage.getItem('kunetska_theme')", boot)
                self.assertIn("var theme = 'beamng-classic';", boot)
                self.assertIn("document.documentElement.setAttribute('data-theme', theme)", boot)
                for theme in THEMES:
                    self.assertIn("'%s'" % theme, boot)
                self.assertIn('allowed.indexOf(saved) >= 0', boot)
                self.assertIn('try {', boot)
                self.assertIn('} catch (e) {}', boot)
                # The attributed boot script must not steal the main inline script
                # that existing tests extract with split('<script>', 1).
                main = html.split('<script>', 1)[1].split('</script>', 1)[0]
                self.assertNotIn('data-theme-boot', main)
                if name == 'index':
                    self.assertIn('function switchNavTab', main)
                else:
                    self.assertIn('function updateCaps', main)

    def test_theme_selector_lives_in_system_interface_card(self):
        self.assertEqual(1, self.index.count('id="dashboard-theme"'))
        self.assertEqual(1, self.index.count('id="dashboard-language"'))
        pane_start = self.index.index('id="p0-interface-card"')
        pane = self.index[pane_start:self.index.index('id="p0-group-state"', pane_start)]
        self.assertIn('id="dashboard-theme"', pane)
        self.assertIn('for="dashboard-theme"', pane)
        self.assertIn('data-i18n="Тема оформления"', pane)
        self.assertIn('aria-label="Тема оформления"', pane)
        for theme in THEMES:
            self.assertIn('<option value="%s"' % theme, pane)
        self.assertIn('<option value="graphite" data-i18n="Графит">Графит</option>', pane)
        self.assertIn('<option value="liquid-glass" data-i18n="Liquid Glass">Liquid Glass</option>', pane)
        self.assertIn('<option value="material" data-i18n="Material You 3">Material You 3</option>', pane)
        self.assertIn('<option value="beamng-classic" data-i18n="BeamNG Classic">BeamNG Classic</option>', pane)
        self.assertIn('<option value="beamng-modern" data-i18n="BeamNG Modern">BeamNG Modern</option>', pane)
        self.assertIn('<option value="beamng-legacy" data-i18n="BeamNG Legacy">BeamNG Legacy</option>', pane)
        # Option groups: BeamNG first (Classic default first), full themes, colour schemes.
        groups = (
            ('BeamNG', ('beamng-classic', 'beamng-modern', 'beamng-legacy')),
            ('Полные темы', ('liquid-glass', 'material')),
            ('Цветовые схемы', ('graphite', 'ocean', 'emerald', 'motorsport', 'violet')),
        )
        positions = [pane.index('<optgroup label="%s"' % label) for label, _ in groups]
        self.assertEqual(sorted(positions), positions)
        for label, values in groups:
            start = pane.index('<optgroup label="%s"' % label)
            end = pane.index('</optgroup>', start)
            block = pane[start:end]
            self.assertIn('data-i18n-label="%s"' % label, block)
            option_positions = [block.index('<option value="%s"' % value) for value in values]
            self.assertEqual(sorted(option_positions), option_positions)
        self.assertLess(pane.index('beamng-classic'), pane.index('beamng-modern'))
        # Static swatch uses live CSS variables (no hardcoded colours here).
        self.assertIn('id="p0-theme-swatch"', pane)
        self.assertIn('p0-theme-swatch-chip--bg', pane)
        p0_css = read(P0_CSS)
        swatch_css = p0_css[p0_css.index('.p0-theme-swatch {'):]
        swatch_css = swatch_css[:swatch_css.index('.p0-interface-logo {')] if '.p0-interface-logo {' in swatch_css else swatch_css
        for token in ('var(--bg)', 'var(--card-bg)', 'var(--accent)', 'var(--radius-input)', 'var(--text)'):
            self.assertIn(token, swatch_css, token)
        self.assertNotRegex(swatch_css, r'#[0-9a-fA-F]{3,8}\b|\brgba?\(')
        # i18n translates optgroup labels through i18n.js.
        self.assertIn("node.tagName === 'OPTGROUP'", read(ROOT / 'dashboard' / 'static' / 'js' / 'i18n.js'))

    def test_main_script_persists_and_syncs_theme(self):
        main = self.index.split('<script>', 1)[1].split('</script>', 1)[0]
        for marker in ("const THEME_STORAGE_KEY = 'kunetska_theme';",
                       "const THEME_IDS = ['graphite', 'ocean', 'emerald', 'motorsport', 'violet', 'liquid-glass', 'material', 'beamng-classic', 'beamng-modern', 'beamng-legacy'];",
                       'function normalizeTheme(value)',
                       "return THEME_IDS.indexOf(theme) >= 0 ? theme : 'beamng-classic';",
                       'function applyTheme(value, persist)',
                       'document.documentElement.dataset.theme = theme;',
                       'localStorage.setItem(THEME_STORAGE_KEY, theme)',
                       "document.getElementById('dashboard-theme')",
                       "addEventListener('change', function () { applyTheme(select.value, true); })",
                       "window.addEventListener('storage', function (event) {",
                       'if (event.key === THEME_STORAGE_KEY) applyTheme(event.newValue, false);'):
            self.assertIn(marker, main, marker)

    def test_theme_keys_exist_in_all_locales(self):
        dictionaries = {}
        for code in LOCALES:
            data = json.loads(read(I18N_DIR / ('%s.json' % code)))
            dictionaries[code] = data
            for key in THEME_I18N_KEYS:
                with self.subTest(locale=code, key=key):
                    self.assertIn(key, data)
                    self.assertIsInstance(data[key], str)
                    self.assertTrue(data[key].strip())
        en = dictionaries['en']
        ru = dictionaries['ru']
        self.assertEqual('Theme', en['Тема оформления'])
        self.assertEqual('Тема оформления', ru['Тема оформления'])
        self.assertEqual('Graphite', en['Графит'])
        self.assertEqual('Графит', ru['Графит'])
        self.assertEqual('Liquid Glass', en['Liquid Glass'])
        self.assertEqual('Material You 3', en['Material You 3'])
        self.assertEqual('BeamNG Classic', en['BeamNG Classic'])
        self.assertEqual('BeamNG Modern', en['BeamNG Modern'])
        self.assertEqual('BeamNG Legacy', en['BeamNG Legacy'])
        self.assertEqual('BeamNG', en['BeamNG'])
        self.assertEqual('Full themes', en['Полные темы'])
        self.assertEqual('Полные темы', ru['Полные темы'])
        self.assertEqual('Colour schemes', en['Цветовые схемы'])
        self.assertEqual('Цветовые схемы', ru['Цветовые схемы'])
        self.assertEqual('Theme preview', en['Предпросмотр темы'])
        self.assertEqual('BeamNG: классика', ru['BeamNG Classic'])
        self.assertEqual('BeamNG: современный', ru['BeamNG Modern'])
        self.assertEqual('BeamNG: старый интерфейс', ru['BeamNG Legacy'])
        self.assertEqual('Ocean', en['Океан'])
        self.assertEqual('Emerald', en['Изумруд'])
        self.assertEqual('Motorsport', en['Мотоспорт'])
        self.assertEqual('Violet', en['Фиолетовая'])
        en_keys = set(en)
        for code in LOCALES:
            self.assertEqual(en_keys, set(dictionaries[code]), code)


class ThemeContrastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.themes = parse_theme_tokens()

    def test_theme_palettes_meet_wcag_aa(self):
        for theme in THEMES:
            tokens = self.themes[theme]
            with self.subTest(theme=theme):
                bg = effective_surface(tokens, theme, '--bg')
                card = effective_surface(tokens, theme, '--card-bg')
                for surface_name, surface in (('bg', bg), ('card', card)):
                    for text_name, threshold in (('--text', 4.5), ('--text-muted', 4.5),
                                                 ('--text-dim', 4.5), ('--accent', 4.5),
                                                 ('--success-text', 4.5), ('--danger-text', 4.5),
                                                 ('--warning-text', 4.5)):
                        fg = parse_color(tokens, text_name)
                        self.assertIsNotNone(fg, '%s %s' % (theme, text_name))
                        ratio = contrast(composite(fg, surface), surface)
                        self.assertGreaterEqual(
                            ratio, threshold,
                            '%s: %s on %s is %.2f' % (theme, text_name, surface_name, ratio))
                field = parse_color(tokens, '--rc-border-field')
                ratio = contrast(composite(field, card), card)
                self.assertGreaterEqual(ratio, 3.0, '%s field border %.2f' % (theme, ratio))

    def test_action_buttons_keep_text_contrast(self):
        for theme in THEMES:
            tokens = self.themes[theme]
            text = parse_color(tokens, '--action-text')
            for state in ('--action-bg', '--action-bg-hover', '--action-bg-active'):
                with self.subTest(theme=theme, state=state):
                    bg = parse_color(tokens, state)
                    ratio = contrast(composite(text, bg), composite(bg, (0, 0, 0, 1)))
                    self.assertGreaterEqual(ratio, 4.5, '%s %s %.2f' % (theme, state, ratio))


class ThemeScriptSyntaxTests(unittest.TestCase):
    def test_theme_scripts_and_p0_js_pass_node_check(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        index = read(INDEX_HTML)
        login = read(LOGIN_HTML)
        head = head_html(index)
        boot = head[head.index('<script data-theme-boot>') + len('<script data-theme-boot>'):]
        boot = boot[:boot.index('</script>')]
        login_head = head_html(login)
        login_boot = login_head[login_head.index('<script data-theme-boot>') + len('<script data-theme-boot>'):]
        login_boot = login_boot[:login_boot.index('</script>')]
        sources = {
            'index-boot.js': boot,
            'index-bootstrap.js': bootstrap_script(index),
            'login-boot.js': login_boot,
            'login-inline.js': inline_script(login),
            'p0.js': read(P0_JS),
        }
        for name in app_script_files(index):
            sources[Path(name).name] = read_asset(name)
        with tempfile.TemporaryDirectory(prefix='ke-themes-') as tmp:
            for name, source in sources.items():
                with self.subTest(file=name):
                    path = Path(tmp) / name
                    path.write_text(source, encoding='utf-8')
                    result = subprocess.run([node, '--check', str(path)],
                                            capture_output=True, text=True)
                    self.assertEqual(0, result.returncode, result.stderr + result.stdout)


if __name__ == '__main__':
    unittest.main()
