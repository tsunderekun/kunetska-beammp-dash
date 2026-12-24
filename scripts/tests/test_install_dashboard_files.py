"""Check that deploy/install.sh copies every dashboard Python module."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = ROOT / 'deploy' / 'install.sh'
DASHBOARD_DIR = ROOT / 'dashboard'


def copied_dashboard_files(text):
    """Return dashboard file names copied by install.sh."""
    copied = set()
    for match in re.finditer(r'cp\s+"\$REPO_DIR/dashboard/([^"]+)"', text):
        copied.add(match.group(1))
    loop = re.search(r'for\s+module\s+in\s+([^;]+);\s*do', text)
    if loop:
        copied.update(loop.group(1).split())
    return copied


class InstallDashboardFilesTests(unittest.TestCase):
    def test_every_dashboard_module_is_copied(self):
        text = INSTALL_SH.read_text(encoding='utf-8')
        copied = copied_dashboard_files(text)
        modules = sorted(path.name for path in DASHBOARD_DIR.glob('*.py'))
        self.assertIn('app.py', modules)
        self.assertIn('game_admins.py', modules)
        missing = [name for name in modules if name not in copied]
        self.assertEqual(
            [], missing,
            'deploy/install.sh does not copy dashboard modules: ' + ', '.join(missing))

    def test_parser_sees_explicit_and_loop_files(self):
        text = INSTALL_SH.read_text(encoding='utf-8')
        copied = copied_dashboard_files(text)
        self.assertIn('app.py', copied)
        self.assertIn('p0_backend.py', copied)
        self.assertIn('game_admins.py', copied)

    def test_vanilla_stats_json_is_copied(self):
        text = INSTALL_SH.read_text(encoding='utf-8')
        self.assertIn('dashboard/vanilla_stats.json', text)
        self.assertTrue((DASHBOARD_DIR / 'vanilla_stats.json').is_file())


if __name__ == '__main__':
    unittest.main()
