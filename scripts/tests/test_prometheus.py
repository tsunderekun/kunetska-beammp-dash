import json
import os
import tempfile
import unittest
from pathlib import Path

from dashboard import prometheus


ROOT = Path(__file__).resolve().parents[2]


class RenderTests(unittest.TestCase):
    def snapshot(self, **overrides):
        data = {
            'up': True,
            'build': {'version': '1.1.11', 'python': '3.10.12'},
            'server': {'running': True, 'cpu': 3.5, 'cpu_normalized': 1.2, 'cores': 3,
                       'memory_mb': 210.4, 'uptime_seconds': 3661, 'players': 2, 'max_players': 10},
            'time': {'module': True, 'available': True, 'frozen': False, 'day_length_seconds': 1800},
            'race': {'active': False, 'elapsed_seconds': 0},
            'modules': {'time': True, 'hud': False},
            'notifications': {'enabled': False, 'queue': 0, 'spooled': 0,
                              'sent': 0, 'failed': 0, 'last_success_epoch': None},
            'disk': {'used_percent': 42.5, 'free_bytes': 1000, 'total_bytes': 2000},
        }
        data.update(overrides)
        return data

    def test_metrics_and_types(self):
        text = prometheus.render(self.snapshot())
        for name in ('ke_up', 'ke_build_info', 'ke_server_running', 'ke_cpu_cores',
                     'ke_server_cpu_percent', 'ke_server_cpu_normalized_percent',
                     'ke_server_memory_mb', 'ke_server_uptime_seconds', 'ke_players_online',
                     'ke_players_max', 'ke_time_module_enabled', 'ke_time_available',
                     'ke_time_frozen', 'ke_time_day_length_seconds', 'ke_race_active',
                     'ke_race_elapsed_seconds', 'ke_module_enabled', 'ke_notifications_enabled',
                     'ke_notify_queue', 'ke_notify_spooled', 'ke_notify_sent_total',
                     'ke_notify_failed_total', 'ke_disk_used_percent', 'ke_disk_free_bytes',
                     'ke_disk_total_bytes'):
            self.assertIn('# HELP ' + name + ' ', text, name)
            self.assertIn('# TYPE ' + name + ' ', text, name)
        self.assertIn('# TYPE ke_notify_sent_total counter', text)
        self.assertIn('# TYPE ke_notify_failed_total counter', text)
        self.assertIn('# TYPE ke_up gauge', text)

    def test_values_and_booleans(self):
        text = prometheus.render(self.snapshot())
        self.assertIn('ke_up 1', text)
        self.assertIn('ke_server_running 1', text)
        self.assertIn('ke_time_frozen 0', text)
        self.assertIn('ke_time_module_enabled 1', text)
        self.assertIn('ke_server_cpu_percent 3.5', text)
        self.assertIn('ke_cpu_cores 3', text)
        self.assertIn('ke_server_cpu_normalized_percent 1.2', text)
        self.assertIn('ke_players_online 2', text)
        self.assertIn('ke_build_info{version="1.1.11",python="3.10.12"} 1', text)
        self.assertIn('ke_module_enabled{module="hud"} 0', text)
        self.assertIn('ke_module_enabled{module="time"} 1', text)

    def test_missing_values_are_omitted(self):
        text = prometheus.render(self.snapshot(server={'running': False, 'cpu': None,
                                                       'memory_mb': None, 'uptime_seconds': None,
                                                       'players': None, 'max_players': None}))
        self.assertNotIn('ke_server_cpu_percent', text)
        self.assertNotIn('ke_notify_last_success_timestamp_seconds', text)
        self.assertIn('ke_server_running 0', text)

    def test_label_escaping(self):
        text = prometheus.render(self.snapshot(modules={'we"ird\\name\n': True}))
        self.assertIn('module="we\\"ird\\\\name\\n"', text)

    def test_empty_snapshot_is_valid_text(self):
        text = prometheus.render({})
        self.assertTrue(text.endswith('\n'))
        self.assertIn('ke_up 1', text)


class ModuleFlagTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.runtime = os.path.join(self.directory, 'modules.runtime')
        self.manifest = os.path.join(self.directory, 'modules.json')

    def write(self, path, text):
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(text)

    def test_runtime_flags(self):
        self.write(self.runtime, 'core=1\nrace=1\ntime=0\nhud=1\n')
        flags = prometheus.module_flags(self.runtime, self.manifest)
        self.assertEqual(flags, {'core': True, 'race': True, 'time': False, 'hud': True})

    def test_malformed_value_means_enabled(self):
        self.write(self.runtime, 'time=0\ntime=oops\n')
        flags = prometheus.module_flags(self.runtime, self.manifest)
        self.assertTrue(flags['time'])

    def test_manifest_fallback(self):
        self.write(self.manifest, json.dumps({'modules': [
            {'id': 'core', 'enabled': True},
            {'id': 'time', 'enabled': False},
            {'id': 'hud'},
        ]}))
        flags = prometheus.module_flags(self.runtime, self.manifest)
        self.assertEqual(flags, {'core': True, 'time': False, 'hud': True})

    def test_missing_files(self):
        self.assertEqual(prometheus.module_flags(self.runtime, self.manifest), {})


class WiringTests(unittest.TestCase):
    def test_app_route_and_public_guard(self):
        source = ((ROOT / 'dashboard' / 'app.py').read_text(encoding='utf-8')
                  + (ROOT / 'dashboard' / 'panel_api.py').read_text(encoding='utf-8'))
        self.assertIn("@app.route('/metrics')", source)
        self.assertIn("if request.path == '/metrics':", source)
        self.assertIn('prometheus.render(', source)

    def test_installer_copies_module(self):
        installer = (ROOT / 'deploy' / 'install.sh').read_text(encoding='utf-8')
        self.assertIn('prometheus.py', installer)


if __name__ == '__main__':
    unittest.main()
