"""Custom panel logo (brand image): API, storage, templates, UI and themes.

Covers the admin-only upload/reset endpoints, magic-byte and header validation
(no Pillow dependency), public versioned delivery, template rendering, i18n
keys and role gating. The Playwright class is skipped when Chromium is not
installed; it checks the real upload/reset flow and rounded brand tiles in the
Liquid Glass and Material You 3 themes.
"""
import base64
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from scripts.dashboard_assets import (
    app_script_files,
    bootstrap_script,
    bundle_index,
    inline_script,
    read_asset,
)

ROOT = Path(__file__).resolve().parents[2]
INDEX_HTML = ROOT / 'dashboard' / 'templates' / 'index.html'
LOGIN_HTML = ROOT / 'dashboard' / 'templates' / 'login.html'
TOKENS_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'tokens.css'
P0_CSS = ROOT / 'dashboard' / 'static' / 'css' / 'p0.css'
I18N_DIR = ROOT / 'dashboard' / 'static' / 'i18n'
LOCALES = ('en', 'ru', 'de', 'es', 'fr', 'pl', 'pt-br')

PNG_BYTES = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAAf0lEQVR4nNXOMREAIBDAsFJB'
    'DPjDOyJ+4BoFWfseyiRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO'
    '4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4iRO4vwd'
    'mHro3QFdN6XOmwAAAABJRU5ErkJggg==')
JPEG_BYTES = base64.b64decode(
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRof'
    'Hh0aHBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwh'
    'MjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjL/wAAR'
    'CABAAEADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAA'
    'AgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkK'
    'FhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWG'
    'h4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl'
    '5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREA'
    'AgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYk'
    'NOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6goOE'
    'hYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk'
    '5ebn6Onq8vP09fb3+Pn6/9oADAMBAAIRAxEAPwDnKKKK8o8IKKKKACiiigAooooAKKKKACii'
    'igAooooAKKKKACiiigAooooAKKKKACiiigAooooAKKKKACiiigAooooA/9k=')
WEBP_BYTES = base64.b64decode(
    'UklGRkoAAABXRUJQVlA4ID4AAADQAwCdASpAAEAAPm02mEkkIyKhIggAgA2JaQB2AAAgbqag'
    'CvELcgAA/u4KZ/9CjZRNeP//Ys5bAsQAAAAAAA==')
MAX_BYTES = 2 * 1024 * 1024

NEW_I18N_KEYS = (
    'Логотип панели', 'Файл логотипа', 'Выберите файл изображения.',
    'Файл больше 2 МБ.', 'Нужен PNG, JPEG или WebP.',
    'Файл не похож на изображение.', 'Не удалось сохранить логотип.',
    'Не удалось сбросить логотип.', 'Нужны права администратора.',
    'Логотип обновлён.', 'Логотип сброшен.',
    'PNG, JPEG или WebP, до 2 МБ. Используется в сайдбаре и на странице входа.',
)


def read(path):
    return Path(path).read_text(encoding='utf-8')


class BrandLogoApiTests(unittest.TestCase):
    ROLES = {'admin1': 'admin', 'operator1': 'operator', 'viewer1': 'viewer'}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logo_dir = os.path.join(self.tmp.name, 'data')
        os.makedirs(self.logo_dir, exist_ok=True)
        self.env_patch = mock.patch.dict(
            os.environ, {'KUNETSKA_BRAND_LOGO_DIR': self.logo_dir,
                         'KUNETSKA_DB_PATH': os.path.join(self.tmp.name, 'kunetska.db')})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        self.audit = mock.Mock()
        patchers = [
            mock.patch.object(dashboard, 'user_role',
                              side_effect=lambda user: self.ROLES.get(user)),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'audit_action', self.audit),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.app = dashboard.app
        self.client = self.app.test_client()

    def login(self, username, client=None):
        client = client or self.client
        with client.session_transaction() as session:
            session['user'] = username
            session['auth_type'] = 'local'
        return client

    def upload(self, data, filename='logo.png', client=None, content_type='multipart/form-data'):
        client = client or self.client
        return client.post('/api/branding/logo',
                           data={'file': (io.BytesIO(data), filename)},
                           content_type=content_type)

    def logo_files(self):
        return sorted(name for name in os.listdir(self.logo_dir)
                      if not name.startswith('.tmp-'))

    def test_upload_valid_png_stores_fixed_name_and_serves_public_version(self):
        self.login('admin1')
        res = self.upload(PNG_BYTES, 'My Logo (1).png')
        self.assertEqual(200, res.status_code, res.get_data(as_text=True))
        body = res.get_json()
        self.assertTrue(body['success'])
        self.assertTrue(body['custom'])
        self.assertEqual('png', body['format'])
        self.assertEqual(len(PNG_BYTES), body['size'])
        self.assertTrue(body['logo_url'].startswith('/branding/logo?v='))
        self.assertEqual(['brand_logo.png'], self.logo_files())
        self.assertEqual(PNG_BYTES, Path(self.logo_dir, 'brand_logo.png').read_bytes())
        self.audit.assert_any_call('admin1', 'branding.logo_upload',
                                   {'format': 'png', 'size': len(PNG_BYTES)})

        anon = self.app.test_client()
        image = anon.get(body['logo_url'])
        self.assertEqual(200, image.status_code)
        self.assertEqual('image/png', image.headers.get('Content-Type'))
        self.assertEqual(PNG_BYTES, image.data)
        self.assertIn('immutable', image.headers.get('Cache-Control', ''))
        self.assertIn('inline', image.headers.get('Content-Disposition', ''))
        # Without the version parameter the response must revalidate.
        plain = anon.get('/branding/logo')
        self.assertEqual(200, plain.status_code)
        self.assertEqual('no-cache', plain.headers.get('Cache-Control'))
        stale = anon.get('/branding/logo?v=stale')
        self.assertEqual('no-cache', stale.headers.get('Cache-Control'))

    def test_replace_deletes_old_file_and_changes_version(self):
        self.login('admin1')
        first = self.upload(PNG_BYTES, 'logo.png').get_json()
        second = self.upload(JPEG_BYTES, 'photo.JPG').get_json()
        self.assertTrue(second['success'])
        self.assertEqual('jpg', second['format'])
        self.assertNotEqual(first['version'], second['version'])
        self.assertEqual(['brand_logo.jpg'], self.logo_files())
        anon = self.app.test_client()
        image = anon.get(second['logo_url'])
        self.assertEqual(200, image.status_code)
        self.assertEqual('image/jpeg', image.headers.get('Content-Type'))
        self.assertEqual(JPEG_BYTES, image.data)
        # The old version URL now serves the new image without long caching.
        old = anon.get(first['logo_url'])
        self.assertEqual(200, old.status_code)
        self.assertEqual('image/jpeg', old.headers.get('Content-Type'))
        self.assertEqual('no-cache', old.headers.get('Cache-Control'))

    def test_accepts_webp_and_jpeg_extension_variants(self):
        self.login('admin1')
        webp = self.upload(WEBP_BYTES, 'mark.webp').get_json()
        self.assertTrue(webp['success'])
        self.assertEqual('webp', webp['format'])
        self.assertEqual(['brand_logo.webp'], self.logo_files())
        jpeg = self.upload(JPEG_BYTES, 'mark.jpeg').get_json()
        self.assertTrue(jpeg['success'])
        self.assertEqual('jpg', jpeg['format'])
        self.assertEqual(['brand_logo.jpg'], self.logo_files())

    def test_reset_and_delete_remove_logo_file(self):
        self.login('admin1')
        self.upload(PNG_BYTES, 'logo.png')
        res = self.client.post('/api/branding/logo/reset', json={})
        self.assertEqual(200, res.status_code)
        body = res.get_json()
        self.assertTrue(body['success'])
        self.assertFalse(body['custom'])
        self.assertEqual(1, body['removed'])
        self.assertEqual([], self.logo_files())
        self.assertEqual(404, self.app.test_client().get('/branding/logo').status_code)
        again = self.client.post('/api/branding/logo/reset')
        self.assertTrue(again.get_json()['success'])
        self.assertEqual(0, again.get_json()['removed'])
        self.audit.assert_any_call('admin1', 'branding.logo_reset', {'removed': 1})

        self.upload(PNG_BYTES, 'logo.png')
        deleted = self.client.delete('/api/branding/logo')
        self.assertEqual(200, deleted.status_code)
        self.assertFalse(deleted.get_json()['custom'])
        self.assertEqual([], self.logo_files())

    def test_missing_logo_public_get_is_404(self):
        self.assertEqual(404, self.app.test_client().get('/branding/logo').status_code)

    def test_non_admins_cannot_upload_or_reset(self):
        anon = self.app.test_client()
        self.assertEqual(401, self.upload(PNG_BYTES, client=anon).status_code)
        self.assertEqual(401, anon.post('/api/branding/logo/reset').status_code)
        self.assertEqual(401, anon.delete('/api/branding/logo').status_code)
        for username in ('operator1', 'viewer1'):
            with self.subTest(user=username):
                client = self.app.test_client()
                self.login(username, client=client)
                self.assertEqual(403, self.upload(PNG_BYTES, client=client).status_code)
                self.assertEqual(403, client.post('/api/branding/logo/reset').status_code)
                self.assertEqual(403, client.delete('/api/branding/logo').status_code)
        self.assertEqual([], self.logo_files())
        self.assertFalse(self.audit.called)

    def test_rejects_invalid_types_spoofed_extensions_and_svg(self):
        self.login('admin1')
        cases = (
            ('logo.svg', b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'),
            ('logo.png', b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
            ('logo.png', b'not an image at all'),
            ('logo.jpg', PNG_BYTES),
            ('logo.png', JPEG_BYTES),
            ('logo.webp', b'RIFF\x10\x00\x00\x00WEBPVP8 '),
        )
        for filename, data in cases:
            with self.subTest(filename=filename, size=len(data)):
                res = self.upload(data, filename)
                self.assertIn(res.status_code, (400, 415))
                body = res.get_json()
                self.assertFalse(body.get('success'))
                self.assertTrue(body.get('error'))
        self.assertEqual([], self.logo_files())

    def test_rejects_truncated_or_structurally_invalid_images(self):
        self.login('admin1')
        fake_png = PNG_BYTES[:24] + b'\x00' * 40  # signature + IHDR but no IDAT/IEND
        fake_jpeg = JPEG_BYTES[:len(JPEG_BYTES) // 2]
        fake_webp = WEBP_BYTES[:24]
        for filename, data in (('logo.png', fake_png), ('logo.jpg', fake_jpeg),
                               ('logo.webp', fake_webp)):
            with self.subTest(filename=filename):
                res = self.upload(data, filename)
                self.assertIn(res.status_code, (400, 415))
                self.assertFalse(res.get_json().get('success'))
        self.assertEqual([], self.logo_files())

    def test_rejects_oversized_file(self):
        self.login('admin1')
        oversized = PNG_BYTES + b'\x00' * (MAX_BYTES + 1 - len(PNG_BYTES))
        res = self.upload(oversized, 'big.png')
        self.assertEqual(413, res.status_code, res.get_data(as_text=True))
        self.assertEqual('too_large', res.get_json().get('code'))
        self.assertEqual([], self.logo_files())

    def test_upload_missing_file_part_is_400(self):
        self.login('admin1')
        res = self.client.post('/api/branding/logo', data={}, content_type='multipart/form-data')
        self.assertEqual(400, res.status_code)
        res = self.upload(b'', 'empty.png')
        self.assertEqual(400, res.status_code)

    def test_path_traversal_filename_is_ignored(self):
        self.login('admin1')
        res = self.upload(PNG_BYTES, '../../evil\\sub\\logo.png')
        self.assertEqual(200, res.status_code, res.get_data(as_text=True))
        self.assertEqual(['brand_logo.png'], self.logo_files())
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.logo_dir), 'evil')))
        self.assertTrue(res.get_json()['logo_url'].startswith('/branding/logo?v='))

    def test_disk_full_returns_507_without_creating_file(self):
        self.login('admin1')
        usage = mock.Mock(free=0)
        with mock.patch.object(dashboard.shutil, 'disk_usage', return_value=usage):
            res = self.upload(PNG_BYTES, 'logo.png')
        self.assertEqual(507, res.status_code)
        self.assertEqual('storage_error', res.get_json().get('code'))
        self.assertEqual([], self.logo_files())

    def test_templates_render_image_when_custom_logo_exists(self):
        # No custom logo: both pages render the stock SVG, never the upload img.
        admin = self.login('admin1', self.app.test_client())
        anon = self.app.test_client()
        before_index = admin.get('/')
        self.assertEqual(200, before_index.status_code)
        html = before_index.get_data(as_text=True)
        sidebar = html[html.index('<div class="sidebar-brand">'):
                       html.index('<div class="sidebar-actions')]
        self.assertIn('<div class="brand-icon" id="sidebar-brand-logo" aria-hidden="true" hidden>', sidebar)
        self.assertNotIn('brand-logo-img', sidebar)
        self.assertNotIn('sidebar-server-addr', sidebar)
        self.assertIn('id="p0-brand-logo-preview"', html)
        self.assertNotIn('<img class="brand-logo-img"', html)
        self.assertNotIn('id="brand-favicon"', html)
        before_login = anon.get('/login')
        self.assertEqual(200, before_login.status_code)
        login_html = before_login.get_data(as_text=True)
        self.assertIn('<div class="brand-icon" aria-hidden="true">', login_html)
        self.assertNotIn('<img class="brand-logo-img"', login_html)
        self.assertNotIn('id="brand-favicon"', login_html)

        body = self.upload(PNG_BYTES, 'logo.png', client=admin).get_json()
        url = body['logo_url']
        after_index = admin.get('/').get_data(as_text=True)
        sidebar = after_index[after_index.index('<div class="sidebar-brand">'):
                               after_index.index('<div class="sidebar-actions')]
        self.assertIn('<div class="brand-icon" id="sidebar-brand-logo" aria-hidden="true">', sidebar)
        self.assertNotIn('hidden>', sidebar)
        self.assertIn('<img class="brand-logo-img" src="%s" alt="">' % url, sidebar)
        preview_start = after_index.index('id="p0-brand-logo-preview"')
        preview = after_index[preview_start:after_index.index('class="p0-logo-body"', preview_start)]
        self.assertIn('class="brand-logo-img"', preview)
        self.assertIn('<link rel="icon" id="brand-favicon" href="%s">' % url, after_index)
        after_login = anon.get('/login').get_data(as_text=True)
        self.assertIn('<img class="brand-logo-img" src="%s" alt="">' % url, after_login)
        self.assertNotIn('<svg viewBox="0 0 24 24">', after_login)
        self.assertIn('<link rel="icon" id="brand-favicon" href="%s">' % url, after_login)


class BrandLogoUiAndCssTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = bundle_index()
        cls.login = read(LOGIN_HTML)
        cls.tokens = read(TOKENS_CSS)
        cls.p0 = read(P0_CSS)

    def test_interface_card_contains_admin_logo_controls(self):
        start = self.index.index('id="p0-interface-card"')
        end = self.index.index('id="p0-group-state"', start)
        card = self.index[start:end]
        for marker in ('id="p0-brand-logo-block"', 'data-admin-only', 'id="p0-brand-logo-preview"',
                       'id="p0-brand-logo-file"', 'accept="image/png,image/jpeg,image/webp"',
                       'id="p0-brand-logo-upload"', 'id="p0-brand-logo-reset"',
                       'id="p0-brand-logo-status"', 'role="status"', 'aria-live="polite"',
                       'data-i18n="Логотип панели"', 'data-i18n="Загрузить"',
                       'data-i18n="Сбросить"'):
            self.assertIn(marker, card, marker)
        self.assertIn('id="dashboard-language"', card)
        self.assertIn('id="dashboard-theme"', card)

    def test_custom_logo_is_synced_to_the_favicon(self):
        self.assertIn('{% if brand_logo_url %}<link rel="icon" id="brand-favicon" href="{{ brand_logo_url }}">{% endif %}', self.index)
        self.assertIn('{% if brand_logo_url %}<link rel="icon" id="brand-favicon" href="{{ brand_logo_url }}">{% endif %}', self.login)
        self.assertIn('function setBrandFavicon(url)', self.index)
        self.assertIn("setBrandFavicon(currentBrandLogoUrl);", self.index)
        self.assertIn("link.rel = 'icon';", self.index)
        self.assertIn("link.remove();", self.index)

    def test_brand_image_uses_shared_radius_tokens(self):
        layer = self.tokens[self.tokens.index('Radius layer'):]
        for selector in ('.brand-icon', '.p0-modules-presets', '.p0-bulk',
                         '.ev-mods-language', '.telemetry-stat-row', '.ev-preset-dot'):
            self.assertIn(selector, layer, selector)
        self.assertIn('border-radius: var(--radius-small);', layer)
        self.assertIn('object-fit: contain;', self.tokens)
        self.assertIn('.p0-interface-logo', self.p0)

    def test_logo_i18n_keys_exist_in_every_locale(self):
        dictionaries = {}
        for code in LOCALES:
            data = json.loads(read(I18N_DIR / ('%s.json' % code)))
            dictionaries[code] = data
            for key in NEW_I18N_KEYS:
                with self.subTest(locale=code, key=key):
                    self.assertIn(key, data)
                    self.assertIsInstance(data[key], str)
                    self.assertTrue(data[key].strip())
        en = dictionaries['en']
        ru = dictionaries['ru']
        self.assertEqual('Panel logo', en['Логотип панели'])
        self.assertEqual('Логотип панели', ru['Логотип панели'])
        self.assertEqual('Logo updated.', en['Логотип обновлён.'])
        self.assertEqual('Логотип обновлён.', ru['Логотип обновлён.'])

    def test_inline_scripts_pass_node_check(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node is required')
        raw_index = read(INDEX_HTML)
        sources = {
            'index-bootstrap.js': bootstrap_script(raw_index),
            'login.js': inline_script(self.login),
        }
        for name in app_script_files(raw_index):
            sources[Path(name).name] = read_asset(name)
        with tempfile.TemporaryDirectory() as tmp:
            for name, source in sources.items():
                path = os.path.join(tmp, name)
                Path(path).write_text(source, encoding='utf-8')
                result = subprocess.run([node, '--check', path], capture_output=True, text=True)
                self.assertEqual(0, result.returncode, result.stderr + result.stdout)


try:
    from playwright.sync_api import sync_playwright
except Exception:
    sync_playwright = None


@unittest.skipIf(sync_playwright is None, 'playwright is not installed')
class BrandLogoPlaywrightTests(unittest.TestCase):
    ROLES = {'admin1': 'admin', 'operator1': 'operator', 'viewer1': 'viewer'}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logo_dir = os.path.join(self.tmp.name, 'data')
        os.makedirs(self.logo_dir, exist_ok=True)
        self.env_patch = mock.patch.dict(
            os.environ, {'KUNETSKA_BRAND_LOGO_DIR': self.logo_dir,
                         'KUNETSKA_DB_PATH': os.path.join(self.tmp.name, 'kunetska.db')})
        self.env_patch.start()
        self.addCleanup(self.env_patch.stop)
        self.audit = mock.Mock()
        patchers = [
            mock.patch.object(dashboard, 'user_role',
                              side_effect=lambda user: self.ROLES.get(user)),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'audit_action', self.audit),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _start_server(self):
        from werkzeug.serving import make_server

        class QuietHandler(__import__('werkzeug.serving', fromlist=['WSGIRequestHandler']).WSGIRequestHandler):
            def log_request(self, *args, **kwargs):
                pass

        server = make_server('127.0.0.1', 0, dashboard.app, threaded=True,
                             request_handler=QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.addCleanup(stop)
        return 'http://127.0.0.1:%d' % server.server_port

    def _session_cookie(self):
        serializer = dashboard.app.session_interface.get_signing_serializer(dashboard.app)
        return serializer.dumps({'user': 'admin1', 'auth_type': 'local'})

    def _new_context(self, browser, base, theme='graphite', width=1440, height=900, admin=True):
        context = browser.new_context(viewport={'width': width, 'height': height})
        if admin:
            context.add_cookies([{
                'name': dashboard.app.config.get('SESSION_COOKIE_NAME', 'beammp_dashboard_session'),
                'value': self._session_cookie(), 'domain': '127.0.0.1', 'path': '/',
            }])

        def route_handler(route):
            url = route.request.url
            if '/api/branding/' in url:
                route.continue_()
            elif '/api/' in url:
                route.fulfill(status=200, content_type='application/json', body='{}')
            else:
                route.continue_()

        context.route('**/*', route_handler)
        page = context.new_page()
        page.add_init_script(
            "try { localStorage.setItem('kunetska_theme', %s);"
            " localStorage.setItem('dashboard_lang', 'en'); } catch (e) {}" % json.dumps(theme))
        return context, page

    def test_upload_reset_across_sidebar_login_collapsed_mobile_and_themes(self):
        base = self._start_server()
        png_path = os.path.join(self.tmp.name, 'logo.png')
        Path(png_path).write_bytes(PNG_BYTES)
        try:
            with sync_playwright() as pw:
                try:
                    browser = pw.chromium.launch()
                except Exception as exc:  # browser binaries missing
                    self.skipTest('chromium unavailable: %s' % exc)
                try:
                    admin_ctx, page = self._new_context(browser, base, theme='graphite')
                    page.goto(base + '/', wait_until='domcontentloaded')
                    page.wait_for_selector('#p0-interface-card', state='attached')
                    page.evaluate("switchNavTab('system')")
                    page.wait_for_selector('#p0-brand-logo-file')
                    # Without a custom logo the sidebar header shows only the server name; the stock SVG lives in the admin preview.
                    self.assertFalse(page.locator('.sidebar-brand .brand-icon').is_visible())
                    self.assertEqual(1, page.locator('#p0-brand-logo-preview svg').count())
                    radius = page.evaluate(
                        "getComputedStyle(document.querySelector('#p0-brand-logo-preview')).borderTopLeftRadius")
                    self.assertEqual('0px', radius)
                    self.assertTrue(page.locator('#p0-brand-logo-reset').is_disabled())

                    # Rejected upload shows a clear error and stores nothing.
                    bad_path = os.path.join(self.tmp.name, 'bad.svg')
                    Path(bad_path).write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding='utf-8')
                    page.set_input_files('#p0-brand-logo-file', bad_path)
                    page.click('#p0-brand-logo-upload')
                    page.wait_for_selector('#p0-brand-logo-status.is-error')
                    self.assertEqual('PNG, JPEG or WebP is required.',
                                     page.locator('#p0-brand-logo-status').inner_text().strip())
                    self.assertEqual([], [n for n in os.listdir(self.logo_dir) if not n.startswith('.tmp-')])
                    self.assertEqual(1, page.locator('#p0-brand-logo-preview svg').count())
                    self.assertFalse(page.locator('.sidebar-brand .brand-icon').is_visible())

                    page.set_input_files('#p0-brand-logo-file', png_path)
                    page.click('#p0-brand-logo-upload')
                    page.wait_for_selector('.sidebar-brand .brand-icon img.brand-logo-img')
                    page.wait_for_selector('#p0-brand-logo-preview img.brand-logo-img')
                    page.wait_for_function(
                        "() => { const i = document.querySelector('.sidebar-brand .brand-icon img');"
                        " return i && i.complete && i.naturalWidth > 0; }")
                    src = page.locator('.sidebar-brand .brand-icon img').get_attribute('src')
                    self.assertIn('/branding/logo?v=', src)
                    self.assertTrue(page.locator('.sidebar-brand .brand-icon').is_visible())
                    self.assertFalse(page.locator('#p0-brand-logo-reset').is_disabled())
                    self.assertIn('1', page.locator('#p0-brand-logo-block').get_attribute('data-custom-logo'))
                    self.assertEqual(['brand_logo.png'], [
                        n for n in os.listdir(self.logo_dir) if not n.startswith('.tmp-')])

                    # Login page (no session) shows the uploaded logo.
                    login_ctx, login_page = self._new_context(browser, base, theme='liquid-glass', admin=False)
                    login_page.goto(base + '/login', wait_until='domcontentloaded')
                    login_page.wait_for_selector('.brand-icon img.brand-logo-img')
                    login_page.wait_for_function(
                        "() => { const i = document.querySelector('.brand-icon img');"
                        " return i && i.complete && i.naturalWidth > 0; }")
                    self.assertIn('/branding/logo?v=', login_page.locator('.brand-icon img').get_attribute('src'))
                    radius = login_page.evaluate(
                        "getComputedStyle(document.querySelector('.brand-icon')).borderTopLeftRadius")
                    self.assertNotEqual('0px', radius)
                    login_ctx.close()

                    # Rounded themes keep the uploaded logo tile round on desktop, collapsed and mobile.
                    for theme in ('liquid-glass', 'material'):
                        ctx, pg = self._new_context(browser, base, theme=theme)
                        pg.goto(base + '/', wait_until='domcontentloaded')
                        pg.wait_for_selector('.sidebar-brand .brand-icon img')
                        pg.evaluate("switchNavTab('system')")
                        radius = pg.evaluate(
                            "getComputedStyle(document.querySelector('.sidebar-brand .brand-icon')).borderTopLeftRadius")
                        self.assertNotEqual('0px', radius, theme)
                        preview = pg.evaluate(
                            "getComputedStyle(document.querySelector('#p0-brand-logo-preview')).borderTopLeftRadius")
                        self.assertNotEqual('0px', preview, theme)
                        # Collapsed sidebar: 36px logo tile, still rounded, no overflow.
                        pg.evaluate("document.getElementById('mainSidebar').classList.add('collapsed')")
                        pg.wait_for_timeout(150)
                        box = pg.evaluate(
                            "() => { const e = document.querySelector('.sidebar-brand .brand-icon');"
                            " const r = e.getBoundingClientRect();"
                            " return {w: r.width, h: r.height,"
                            " radius: getComputedStyle(e).borderTopLeftRadius,"
                            " overflow: document.documentElement.scrollWidth - window.innerWidth}; }")
                        self.assertEqual(36, round(box['w']), theme)
                        self.assertEqual(36, round(box['h']), theme)
                        self.assertNotEqual('0px', box['radius'], theme)
                        self.assertLessEqual(box['overflow'], 2, theme)
                        ctx.close()

                    # Mobile drawer at 390x844: uploaded logo is visible next to the server name and rounded.
                    actx, apg = self._new_context(browser, base, theme='liquid-glass', width=390, height=844)
                    apg.goto(base + '/', wait_until='domcontentloaded')
                    apg.wait_for_selector('.sidebar-brand .brand-icon img')
                    apg.click('#mobileMenuBtn')
                    apg.wait_for_timeout(250)
                    info = apg.evaluate(
                        "() => { const e = document.querySelector('.sidebar-brand .brand-icon');"
                        " const r = e.getBoundingClientRect();"
                        " return {w: r.width, h: r.height,"
                        " radius: getComputedStyle(e).borderTopLeftRadius,"
                        " overflow: document.documentElement.scrollWidth - window.innerWidth}; }")
                    self.assertGreater(info['w'], 0)
                    self.assertGreater(info['h'], 0)
                    self.assertNotEqual('0px', info['radius'])
                    self.assertLessEqual(info['overflow'], 2)
                    actx.close()

                    # Reset returns the stock SVG in the preview and login page; the sidebar logo disappears again.
                    page.evaluate("switchNavTab('system')")
                    page.wait_for_selector('#p0-brand-logo-reset:not([disabled])')
                    page.click('#p0-brand-logo-reset')
                    page.wait_for_selector('#p0-brand-logo-preview svg')
                    self.assertEqual(0, page.locator('#p0-brand-logo-preview img').count())
                    self.assertFalse(page.locator('.sidebar-brand .brand-icon').is_visible())
                    self.assertEqual(0, page.locator('.sidebar-brand .brand-icon img').count())
                    self.assertTrue(page.locator('#p0-brand-logo-reset').is_disabled())
                    self.assertIn('0', page.locator('#p0-brand-logo-block').get_attribute('data-custom-logo'))
                    self.assertEqual([], [n for n in os.listdir(self.logo_dir) if not n.startswith('.tmp-')])
                    admin_ctx.close()

                    after_ctx, after_login = self._new_context(browser, base, admin=False)
                    after_login.goto(base + '/login', wait_until='domcontentloaded')
                    after_login.wait_for_selector('.brand-icon svg')
                    self.assertEqual(0, after_login.locator('.brand-icon img').count())
                    after_ctx.close()
                finally:
                    browser.close()
        finally:
            shutil.rmtree(self.logo_dir, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
