"""Structure checks for the split dashboard index template and its assets."""
import unittest

from scripts.dashboard_assets import (
    INDEX_HTML,
    STATIC,
    app_script_files,
    app_style_files,
    bootstrap_scripts,
    bundle_index,
    inline_script,
    inline_style,
    linked_style_files,
    read,
    read_asset,
    script_files,
)

EXPECTED_SCRIPTS = [
    'js/app-core.js',
    'js/app-status.js',
    'js/app-mods.js',
    'js/app-logs.js',
    'js/app-events.js',
    'js/app-mobile.js',
    'js/app-system.js',
]


class DashboardAssetSplitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read(INDEX_HTML)

    def test_index_links_app_css_and_keeps_tokens_and_p0(self):
        self.assertEqual(0, self.html.count('<style>'))
        styles = linked_style_files(self.html)
        self.assertEqual(['css/tokens.css', 'css/p0.css', 'css/app.css'], styles)
        self.assertEqual(['css/app.css'], app_style_files(self.html))
        for name in styles:
            self.assertTrue((STATIC / name).is_file(), name)
        css = inline_style(self.html)
        self.assertIn(':root {', css)
        self.assertIn('.mobile-quicknav', css)
        self.assertIn('@media (max-width: 900px)', css)

    def test_index_keeps_only_role_bootstrap_inline(self):
        inline = bootstrap_scripts(self.html)
        self.assertEqual(1, len(inline))
        boot = inline[0]
        self.assertIn("const DASHBOARD_ROLE = '{{ current_role }}';", boot)
        self.assertIn('const DASHBOARD_ROLE_RANK', boot)
        self.assertIn('function hasRole(min)', boot)
        self.assertIn('applyRoleGating();', boot)
        self.assertNotIn('function switchNavTab', boot)
        self.assertLess(len(boot), 2500)
        self.assertNotIn('<script type="module"', self.html)
        self.assertNotIn('async src=', self.html)
        self.assertNotIn(' defer', self.html)

    def test_app_scripts_are_external_in_order_and_exist(self):
        scripts = script_files(self.html)
        self.assertEqual(EXPECTED_SCRIPTS, app_script_files(self.html))
        for name in EXPECTED_SCRIPTS:
            path = STATIC / name
            self.assertTrue(path.is_file(), name)
            self.assertGreater(path.stat().st_size, 1000, name)
        self.assertEqual(
            ['js/i18n.js', 'js/p0.js', 'js/audio.js'],
            [name for name in scripts if name not in EXPECTED_SCRIPTS])

    def test_bundle_preserves_markup_and_combined_script(self):
        bundled = bundle_index(self.html)
        self.assertIn('id="mainSidebar"', bundled)
        self.assertIn('<style>', bundled)
        self.assertNotIn("filename='css/app.css'", bundled)
        script = inline_script(self.html)
        for marker in ('function switchNavTab', 'function applyEventsPoolControls',
                       'function applyRacePresetFormConfig',
                       'function closeMobileSidebar', 'function applyTheme'):
            self.assertIn(marker, script, marker)
        for name in EXPECTED_SCRIPTS:
            self.assertEqual(1, self.html.count("filename='%s'" % name), name)

    def test_all_app_assets_exist_and_are_nonempty(self):
        for name in app_style_files(self.html) + app_script_files(self.html):
            self.assertTrue(read_asset(name).strip(), name)


if __name__ == '__main__':
    unittest.main()
