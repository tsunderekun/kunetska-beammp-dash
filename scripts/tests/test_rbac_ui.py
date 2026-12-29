"""The dashboard must not offer admin surfaces to lower roles.

`admin` sees every management tab. `operator` and `viewer` get the admin-only
sections removed from the page so nobody fires a request that is bound to
answer 403.
"""
import re
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from scripts.dashboard_assets import bootstrap_script, inline_style

ROLES = {'admin1': 'admin', 'operator1': 'operator', 'viewer1': 'viewer'}


class RoleUiTests(unittest.TestCase):
    def setUp(self):
        patchers = [
            mock.patch.object(dashboard, 'user_role', side_effect=lambda user: ROLES.get(user)),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = dashboard.app.test_client()

    def _render(self, role):
        username = next(name for name, value in ROLES.items() if value == role)
        with self.client.session_transaction() as session:
            session['user'] = username
            session['auth_type'] = 'local'
        html = self.client.get('/').get_data(as_text=True)
        body_role = re.search(r'<body [^>]*data-dashboard-role="([^"]*)"', html).group(1)
        self.assertEqual(role, body_role)
        script_role = re.search(r"const DASHBOARD_ROLE = '([^']*)'", html).group(1)
        self.assertEqual(role, script_role)
        return html

    def test_admin_sees_every_management_tab(self):
        html = self._render('admin')
        for tab in ('nav-tab-config', 'nav-tab-modules', 'nav-tab-mods'):
            with self.subTest(tab=tab):
                self.assertIn('id="%s"' % tab, html)
        self.assertIn('id="server-plugins-card"', html)
        self.assertIn('id="p0-notify-card"', html)
        self.assertIn('id="p0-bundle-card"', html)

    def test_modules_tab_stays_available_and_plugins_are_admin_only(self):
        html = self._render('admin')
        self.assertIn('id="nav-tab-modules"', html)
        self.assertNotIn('id="nav-tab-server-mods"', html)
        self.assertNotIn('id="pane-server-mods"', html)
        for role in ('operator', 'viewer'):
            with self.subTest(role=role):
                html = self._render(role)
                self.assertIn('id="nav-tab-modules"', html)
                self.assertIn('id="pane-modules"', html)
                # The plugins card is rendered inside the modules pane and
                # hidden for non-admins by the [data-admin-only] CSS rule.
                pane = html[html.index('id="pane-modules"'):html.index('id="pane-time"')]
                self.assertIn('id="server-plugins-card" data-admin-only', pane)
                self.assertIn('id="p0-modules-body"', pane)

    def test_operator_and_viewer_get_the_admin_role_marker(self):
        for role in ('operator', 'viewer'):
            with self.subTest(role=role):
                html = self._render(role)
                self.assertIn('data-dashboard-role="%s"' % role, html)
                # The CSS rule that hides [data-admin-only] for non-admins.
                self.assertIn('body:not([data-dashboard-role="admin"]) [data-admin-only]',
                              inline_style(html))
                # Only the config tab is removed from the nav for lower roles;
                # modules and presets stay available in the merged tab.
                gate = bootstrap_script(html).split('function applyRoleGating()', 1)[1].split('\n    }', 1)[0]
                self.assertIn("'nav-tab-config'", gate)
                self.assertNotIn('nav-tab-server-mods', gate)
                self.assertNotIn('nav-tab-modules', gate)

    def test_admin_only_sections_are_marked(self):
        html = self._render('admin')
        for marker in ('id="p0-notify-card"', 'id="p0-bundle-card"'):
            self.assertIn(marker, html)
        # Notifications, bundle, backups, schedules, audit, power and the console
        # composer all carry the marker.
        self.assertGreaterEqual(html.count('data-admin-only'), 15)


if __name__ == '__main__':
    unittest.main()
