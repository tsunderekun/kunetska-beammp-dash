"""Unified race configs: built-ins, CRUD, runtime publication, calendar snapshots,
proposal watcher and all-vehicle pool application."""
import copy
import json
import os
import sqlite3
import tempfile
import time
import unittest
from unittest import mock

from flask import Flask

from dashboard import p0_backend as backend
from dashboard import race_configs
from dashboard import race_proposal

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ALL_TRANSMISSIONS = ['automatic', 'manual', 'cvt', 'dct', 'sequential', 'other']


def expected_builtin_config(name):
    common = {
        'random_start': True,
        'sabotage_target': 'top_self',
        'transmissions': list(ALL_TRANSMISSIONS),
        'cut_mode': 'penalty', 'cut_penalty_sec': 10, 'cut_limit': 3,
        'drag_mode': 'penalty', 'drag_penalty_sec': 20, 'drag_limit': 3,
        'ring_laps': 3,
    }
    values = {
        'sprint': {
            'race_format': 'sprint', 'checkpoints_enabled': False,
            'repair_mode': 'disq', 'collision_mode': 'off',
            'collision_both': True, 'dnf_broken': True,
            'free_mech_repair': True, 'auto_dnf_delay': '10',
            'balance_enabled': True, 'powerup_mode': 'arcade',
            'reset_limit': 2,
            'finish_timeout_sec': 45,
            'finish_radius': 15, 'bomzh_filter': False,
            'vehicle_classes': ['passenger', 'pickup_van'],
            'min_power_hp': 200, 'max_power_hp': 500,
        },
        'rally': {
            'race_format': 'rally', 'checkpoints_enabled': True,
            'repair_mode': 'checkpoint',
            'reset_limit': 2, 'collision_mode': 'off', 'collision_both': True,
            'powerup_mode': 'arcade', 'finish_timeout_sec': 60,
            'finish_radius': 15,
            'balance_enabled': True, 'dnf_broken': True,
            'free_mech_repair': True, 'auto_dnf_delay': '10',
            'bomzh_filter': False,
            'vehicle_classes': ['passenger', 'pickup_van', 'offroad'],
            'min_power_hp': 100, 'max_power_hp': 300,
        },
        'ring': {
            'race_format': 'ring', 'checkpoints_enabled': True,
            'repair_mode': 'checkpoint',
            'reset_limit': 2, 'collision_mode': 'off', 'collision_both': True,
            'powerup_mode': 'arcade', 'finish_timeout_sec': 60,
            'finish_radius': 15,
            'balance_enabled': True, 'dnf_broken': True,
            'free_mech_repair': True, 'auto_dnf_delay': '10',
            'bomzh_filter': False,
            'vehicle_classes': ['passenger', 'pickup_van'],
            'min_power_hp': 200, 'max_power_hp': 500,
        },
        'drag': {
            'race_format': 'drag', 'checkpoints_enabled': False,
            'repair_mode': 'disq',
            'reset_limit': 1, 'collision_mode': 'off', 'collision_both': True,
            'powerup_mode': 'off', 'finish_timeout_sec': 60,
            'finish_radius': 15,
            'balance_enabled': False, 'dnf_broken': True,
            'free_mech_repair': True, 'auto_dnf_delay': '10',
            'bomzh_filter': False,
            'vehicle_classes': ['passenger', 'pickup_van'],
            'min_power_hp': 500, 'max_power_hp': 900,
        },
        'derby': {
            'race_format': 'derby', 'checkpoints_enabled': False,
            'repair_mode': 'allow',
            'reset_limit': 2, 'collision_mode': 'off', 'collision_both': True,
            'powerup_mode': 'arcade', 'finish_timeout_sec': 120,
            'finish_radius': 15,
            'balance_enabled': True, 'dnf_broken': True,
            'free_mech_repair': True, 'auto_dnf_delay': '10',
            'bomzh_filter': True,
            'vehicle_classes': ['passenger', 'pickup_van', 'truck', 'offroad', 'other'],
            'min_power_hp': 100, 'max_power_hp': 500,
        },
        'heat_final': {
            'race_format': 'heat_final', 'checkpoints_enabled': True,
            'repair_mode': 'penalty',
            'reset_limit': 2, 'collision_mode': 'off', 'collision_both': True,
            'powerup_mode': 'arcade', 'finish_timeout_sec': 60,
            'finish_radius': 15,
            'balance_enabled': True, 'dnf_broken': True,
            'free_mech_repair': True, 'auto_dnf_delay': '10',
            'bomzh_filter': False,
            'vehicle_classes': ['passenger', 'pickup_van'],
            'min_power_hp': 200, 'max_power_hp': 500,
        },
        'abilities': {
            'race_format': 'sprint', 'powerup_mode': 'abilities',
            'checkpoints_enabled': False, 'repair_mode': 'disq',
            'reset_limit': 2,
            'collision_mode': 'off', 'collision_both': True,
            'finish_timeout_sec': 45,
            'finish_radius': 15, 'balance_enabled': True, 'dnf_broken': True,
            'free_mech_repair': True, 'auto_dnf_delay': '10',
            'bomzh_filter': False,
            'vehicle_classes': ['passenger', 'pickup_van'],
            'min_power_hp': 200, 'max_power_hp': 500,
        },
    }
    merged = dict(common)
    merged.update(values[name])
    return merged


class DummyRuntime:
    def __init__(self, testcase):
        self.db_path = testcase.db_path
        self.runtime_dir = testcase.temp.name
        self.events_state_path = testcase.state_path
        self.apply_race_preset_config = testcase.fake_apply
        self.start_event_action = testcase.fake_start
        self.app = testcase.app

    def runtime_path(self, name):
        return os.path.join(self.runtime_dir, name)


class RaceConfigsApiTests(unittest.TestCase):
    def setUp(self):
        self._reset_pending()
        self.addCleanup(self._reset_pending)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = os.path.join(self.temp.name, 'kunetska.db')
        self.beammp_dir = os.path.join(self.temp.name, 'beammp')
        os.makedirs(self.beammp_dir, exist_ok=True)
        self.state_path = os.path.join(self.temp.name, 'state.json')
        self.settings_path = os.path.join(self.temp.name, 'settings.txt')
        self.applied = []
        self.started_actions = []
        self.apply_status = 200
        self.start_status = 200
        self.patch = mock.patch.dict(os.environ, {'KUNETSKA_DB_PATH': self.db_path})
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.app = Flask(__name__)
        self.app.secret_key = 'test-secret'
        backend.register_p0_routes(
            self.app, self.beammp_dir, self.settings_path,
            lambda *args, **kwargs: False, ['admin'],
            apply_race_preset_config=self.fake_apply,
            start_background=False,
            start_event_action=self.fake_start,
            events_state_path=self.state_path,
            events_path=os.path.join(self.temp.name, 'events.ndjson'),
            online_count=lambda: 2,
        )
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session['user'] = 'admin'

    def _reset_pending(self):
        backend._CALENDAR_START_PENDING_UNTIL = 0
        backend._CALENDAR_START_PENDING_SIGNATURE = None

    def fake_apply(self, config):
        self.applied.append(copy.deepcopy(config))
        if self.apply_status >= 400:
            return {'success': False, 'error': 'apply failed'}, self.apply_status
        return {'success': True, 'config': dict(config)}, self.apply_status

    def fake_start(self, action):
        self.started_actions.append(action)
        if self.start_status >= 400:
            return {'success': False, 'error': 'start failed'}, self.start_status
        return {'success': True, 'action': action}, 200

    def _set_phase(self, phase):
        with open(self.state_path, 'w', encoding='utf-8') as handle:
            json.dump({'phase': phase}, handle)

    def _set_role(self, username, role):
        with backend._connect(self.db_path) as conn:
            conn.execute(
                'INSERT INTO settings(key,value) VALUES(?,?) '
                'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                ('role:' + username, role))

    def _as(self, username):
        with self.client.session_transaction() as session:
            session['user'] = username

    def _save(self, name, config, **extra):
        payload = {'name': name, 'config': config}
        payload.update(extra)
        return self.client.post('/api/p0/presets', json=payload)

    def _audit(self, action):
        with backend._connect(self.db_path) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT * FROM audit WHERE action=? ORDER BY id', (action,))]
        for row in rows:
            try:
                row['detail'] = json.loads(row['detail'])
            except (TypeError, ValueError):
                pass
        return rows

    def _presets(self):
        response = self.client.get('/api/p0/presets')
        self.assertEqual(200, response.status_code, response.json)
        return response.json['presets']

    def test_builtins_exact_list_and_configs(self):
        presets = self._presets()
        self.assertEqual(7, len(presets))
        expected_ids = [
            'builtin:sprint', 'builtin:rally', 'builtin:ring', 'builtin:drag',
            'builtin:derby', 'builtin:heat_final', 'builtin:abilities',
        ]
        self.assertEqual(expected_ids, [item['id'] for item in presets])
        names = {
            'builtin:sprint': ('Спринт', 'Sprint'),
            'builtin:rally': ('Ралли', 'Rally'),
            'builtin:ring': ('Кольцо', 'Ring'),
            'builtin:drag': ('Драг', 'Drag'),
            'builtin:derby': ('Дерби', 'Derby'),
            'builtin:heat_final': ('Хит + финал', 'Heat + final'),
            'builtin:abilities': ('Способности', 'Abilities'),
        }
        for item in presets:
            key = item['id'].split(':', 1)[1]
            self.assertTrue(item['builtin'])
            self.assertEqual(names[item['id']][0], item['name'])
            self.assertEqual(names[item['id']][1], item['name_en'])
            self.assertEqual('system', item['created_by'])
            self.assertEqual(0, item['updated_at'])
            self.assertFalse(item['can_edit'])
            self.assertFalse(item['can_delete'])
            self.assertTrue(item['summary'])
            self.assertTrue(item['summary_en'])
            self.assertEqual(expected_builtin_config(key), item['config'])
            self.assertEqual(set(race_configs.RACE_PRESET_FIELDS), set(item['config']))
            self.assertNotIn('enabled_mods', item['config'])
            self.assertNotIn('enabled_vanilla', item['config'])
            self.assertNotIn('ready_check_enabled', item['config'])
            self.assertNotIn('countdown_sec', item['config'])
        self.assertIs(True, presets[4]['config']['bomzh_filter'])
        self.assertEqual(7, len([p for p in presets if p['builtin']]))

    def test_crud_permissions_and_validation(self):
        created = self._save('Мой спринт', {
            'race_format': 'sprint',
            'vehicle_classes': ['passenger', 'bogus', 'passenger'],
            'transmissions': ['manual', 'bogus', 'manual'],
            'min_power_hp': 100, 'max_power_hp': 400,
            'bomzh_filter': False,
        })
        self.assertEqual(201, created.status_code, created.json)
        preset = created.json['preset']
        self.assertIsInstance(preset['id'], int)
        self.assertFalse(preset['builtin'])
        self.assertEqual('Мой спринт', preset['name'])
        self.assertEqual('Мой спринт', preset['name_en'])
        self.assertEqual(['passenger'], preset['config']['vehicle_classes'])
        self.assertEqual(['manual'], preset['config']['transmissions'])
        self.assertTrue(preset['can_edit'])
        self.assertTrue(preset['can_delete'])
        self.assertTrue(preset['summary'])
        self.assertTrue(preset['summary_en'])
        self.assertEqual('admin', preset['created_by'])
        self.assertEqual(1, len(self._audit('race.preset.save')))
        # GET: built-ins first, then user presets by name.
        listing = self._presets()
        self.assertEqual(8, len(listing))
        self.assertEqual('builtin:sprint', listing[0]['id'])
        self.assertEqual(preset['id'], listing[-1]['id'])

        # Same owner + same name without id updates the existing preset.
        same_name = self._save('Мой спринт', {'race_format': 'rally'})
        self.assertEqual(200, same_name.status_code, same_name.json)
        self.assertEqual(preset['id'], same_name.json['preset']['id'])
        self.assertEqual('rally', same_name.json['preset']['config']['race_format'])
        # Explicit id update keeps id and returns 200.
        updated = self._save('Мой спринт 2', {'race_format': 'drag'}, id=preset['id'])
        self.assertEqual(200, updated.status_code, updated.json)
        self.assertEqual(preset['id'], updated.json['preset']['id'])
        self.assertEqual('drag', updated.json['preset']['config']['race_format'])

        # Built-in name collisions (ru/en, case-insensitive) and read-only ids.
        for name in ('Спринт', 'sprint', 'HEAT + FINAL', 'способности'):
            clash = self._save(name, {'race_format': 'sprint'})
            self.assertEqual(409, clash.status_code, (name, clash.json))
        edit_builtin = self._save('Any', {'race_format': 'sprint'}, id='builtin:sprint')
        self.assertEqual(403, edit_builtin.status_code)
        delete_builtin = self.client.delete('/api/p0/presets/builtin:sprint')
        self.assertEqual(403, delete_builtin.status_code)

        # Invalid configs and names.
        bad_configs = [
            {}, {'countdown_sec': 30}, {'ready_check_enabled': True},
            {'enabled_mods': ['x']}, {'enabled_vanilla': ['pickup']},
            {'language': 'ru'}, {'winter_tires_mode': 'on'},
            {'tracks_mode': 'generate'},
            {'vehicle_classes': []}, {'vehicle_classes': ['bogus']},
            {'transmissions': []}, {'transmissions': ['bogus']},
            {'min_power_hp': -1}, {'max_power_hp': -1},
            {'min_power_hp': 400, 'max_power_hp': 300},
            {'race_format': 'warp'}, {'cut_mode': 'bogus'},
            {'cut_penalty_sec': 4}, {'cut_limit': 11}, {'drag_limit': 2.5},
            {'ring_laps': 1}, {'free_mech_repair': 'yes'},
            {'auto_dnf_delay': '12'}, {'repair_mode': 'bogus'},
            {'collision_mode': 'bogus'}, {'powerup_mode': 'bogus'},
            {'sabotage_target': 'bogus'}, {'bomzh_filter': 1},
        ]
        for extra in bad_configs:
            with self.subTest(extra=extra):
                response = self._save('Bad ' + str(len(self._audit('race.preset.save'))),
                                      extra)
                self.assertEqual(400, response.status_code, response.json)
        for name in ('', '   ', 'x' * 81, 'bad\nname'):
            with self.subTest(name=name):
                self.assertEqual(400, self._save(name, {'race_format': 'sprint'}).status_code)

        # Operator owns their presets; another operator cannot edit/delete them.
        self._set_role('op1', 'operator')
        self._set_role('op2', 'operator')
        self._set_role('viewer1', 'viewer')
        self._as('viewer1')
        denied = self._save('Viewer', {'race_format': 'sprint'})
        self.assertEqual(403, denied.status_code)
        self._as('op1')
        op_created = self._save('Операторский', {'race_format': 'ring'})
        self.assertEqual(201, op_created.status_code, op_created.json)
        op_id = op_created.json['preset']['id']
        self._as('op2')
        self.assertEqual(403, self._save('Чужой', {'race_format': 'drag'}, id=op_id).status_code)
        self.assertEqual(403, self.client.delete('/api/p0/presets/%d' % op_id).status_code)
        self.assertEqual(409, self._save('Операторский', {'race_format': 'sprint'}).status_code)
        self.assertEqual(403, self.client.delete('/api/p0/presets/%d' % preset['id']).status_code)
        self._as('admin')
        self.assertEqual(200, self._save('Операторский', {'race_format': 'rally'}, id=op_id).status_code)
        self.assertEqual(200, self.client.delete('/api/p0/presets/%d' % op_id).status_code)
        self._as('op1')
        own = self._save('Свой', {'race_format': 'sprint'})
        self.assertEqual(201, own.status_code, own.json)
        self.assertEqual(200, self.client.delete(
            '/api/p0/presets/%d' % own.json['preset']['id']).status_code)
        self.assertEqual(404, self.client.delete('/api/p0/presets/99999').status_code)
        self.assertEqual(404, self.client.post('/api/p0/presets/99999/apply', json={}).status_code)
        self.assertEqual(404, self.client.post('/api/p0/presets/builtin:nope/apply',
                                               json={}).status_code)

    def test_legacy_config_drops_model_lists_and_migration_cleans_db(self):
        now = int(time.time())
        legacy = {
            'race_format': 'sprint', 'reset_limit': 3,
            'enabled_mods': ['Mod.zip::car'], 'enabled_vanilla': ['pickup'],
            'countdown_sec': 30, 'ready_check_enabled': True,
            'vehicle_classes': ['passenger'], 'transmissions': ['manual'],
            'min_power_hp': 100, 'max_power_hp': 400,
        }
        with backend._DB_LOCK, backend._connect(self.db_path) as conn:
            conn.execute(
                'INSERT INTO race_presets(name,config,created_at,updated_at,created_by,updated_by) '
                'VALUES(?,?,?,?,?,?)',
                ('Старый сценарий', json.dumps(legacy), now, now, 'admin', 'admin'))
        # Even before re-init, reading strips the removed keys.
        listing = self._presets()
        old = next(item for item in listing if item['name'] == 'Старый сценарий')
        self.assertNotIn('enabled_mods', old['config'])
        self.assertNotIn('enabled_vanilla', old['config'])
        self.assertNotIn('countdown_sec', old['config'])
        self.assertNotIn('ready_check_enabled', old['config'])
        self.assertEqual(3, old['config']['reset_limit'])
        # _init_db rewrites stored JSON without those keys.
        backend._init_db(self.db_path)
        with backend._connect(self.db_path) as conn:
            stored = json.loads(conn.execute(
                'SELECT config FROM race_presets WHERE name=?',
                ('Старый сценарий',)).fetchone()['config'])
        self.assertNotIn('enabled_mods', stored)
        self.assertNotIn('enabled_vanilla', stored)
        self.assertNotIn('countdown_sec', stored)
        self.assertNotIn('ready_check_enabled', stored)
        self.assertEqual(['passenger'], stored['vehicle_classes'])

    def test_old_database_migration_adds_calendar_snapshot_and_backfills(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'old.db')
            conn = sqlite3.connect(db)
            try:
                conn.executescript('''
                    CREATE TABLE race_presets (
                      id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
                      config TEXT NOT NULL, created_at INTEGER NOT NULL,
                      updated_at INTEGER NOT NULL, created_by TEXT NOT NULL,
                      updated_by TEXT NOT NULL
                    );
                    CREATE TABLE race_events (
                      id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
                      starts_at INTEGER NOT NULL, preset_id INTEGER,
                      format TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                      announce_min INTEGER NOT NULL DEFAULT 0,
                      created_at INTEGER NOT NULL, created_by TEXT NOT NULL,
                      started_at INTEGER, error TEXT
                    );
                ''')
                old_cfg = {
                    'race_format': 'rally', 'reset_limit': 3,
                    'countdown_sec': 30, 'ready_check_enabled': True,
                    'enabled_mods': ['x'], 'enabled_vanilla': ['pickup'],
                }
                conn.execute(
                    'INSERT INTO race_presets(id,name,config,created_at,updated_at,created_by,updated_by) '
                    'VALUES(1,?,?,10,10,?,?)',
                    ('Old rally', json.dumps(old_cfg), 'admin', 'admin'))
                conn.execute(
                    "INSERT INTO race_events(title,starts_at,preset_id,format,status,announce_min,created_at,created_by) "
                    "VALUES('Legacy race',1000,1,'rally','pending',0,999,'admin')")
                conn.commit()
            finally:
                conn.close()
            backend._init_db(db)
            with backend._connect(db) as conn:
                columns = {row['name'] for row in conn.execute('PRAGMA table_info(race_events)')}
                event = dict(conn.execute('SELECT * FROM race_events WHERE id=1').fetchone())
                preset = json.loads(conn.execute(
                    'SELECT config FROM race_presets WHERE id=1').fetchone()['config'])
            self.assertTrue({'kind', 'description', 'ends_at', 'auto_start',
                             'config_id', 'config_name', 'config_json'}.issubset(columns))
            self.assertEqual('1', event['config_id'])
            self.assertEqual('Old rally', event['config_name'])
            snapshot = json.loads(event['config_json'])
            self.assertEqual('rally', snapshot['race_format'])
            self.assertNotIn('enabled_mods', snapshot)
            self.assertNotIn('countdown_sec', snapshot)
            self.assertNotIn('ready_check_enabled', snapshot)
            self.assertNotIn('enabled_vanilla', preset)
            self.assertNotIn('countdown_sec', preset)
            self.assertNotIn('ready_check_enabled', preset)

    def test_runtime_file_published_on_start_save_and_delete(self):
        path = os.path.join(self.temp.name, 'race_configs.json')
        self.assertTrue(os.path.isfile(path))
        with open(path, encoding='utf-8') as handle:
            payload = json.load(handle)
        self.assertEqual(7, len(payload['configs']))
        for entry in payload['configs']:
            self.assertTrue(entry['builtin'])
            self.assertNotIn('config', entry)
            self.assertIn('summary', entry)
            self.assertIn('summary_en', entry)
            self.assertIn('format', entry)
        first = payload['configs'][0]
        self.assertEqual('builtin:sprint', first['id'])
        self.assertEqual('Спринт', first['name'])
        self.assertEqual('Sprint', first['name_en'])
        self.assertEqual('sprint', first['format'])

        self._save('Якорь', {'race_format': 'rally'})
        self._save('Альфа', {'race_format': 'drag'})
        with open(path, encoding='utf-8') as handle:
            payload = json.load(handle)
        users = [item for item in payload['configs'] if not item['builtin']]
        self.assertEqual(len(payload['configs']), 9)
        self.assertEqual(['Альфа', 'Якорь'], [item['name'] for item in users])
        self.assertIsInstance(users[0]['id'], int)
        self.assertEqual('drag', users[0]['format'])
        for entry in payload['configs']:
            self.assertNotIn('config', entry)
            self.assertNotIn('vehicle_classes', entry)
        alpha_id = users[0]['id']
        self.assertEqual(200, self.client.delete('/api/p0/presets/%d' % alpha_id).status_code)
        with open(path, encoding='utf-8') as handle:
            payload = json.load(handle)
        self.assertEqual(['Якорь'], [item['name'] for item in payload['configs']
                                     if not item['builtin']])

    def test_calendar_requires_config_and_uses_snapshot(self):
        self._set_phase('idle')
        preset = self._save('Календарный ралли', {
            'race_format': 'rally', 'checkpoints_enabled': True,
            'reset_limit': 3, 'vehicle_classes': ['passenger'],
        }).json['preset']
        missing_config = self.client.post('/api/p0/calendar', json={
            'title': 'Format only', 'format': 'sprint',
            'starts_at': int(time.time()) + 3600,
        })
        self.assertEqual(400, missing_config.status_code)
        bad_config = self.client.post('/api/p0/calendar', json={
            'title': 'Missing config', 'config_id': 99999,
            'starts_at': int(time.time()) + 3600,
        })
        self.assertEqual(400, bad_config.status_code)

        event = self.client.post('/api/p0/calendar', json={
            'title': 'User config race', 'config_id': preset['id'],
            'starts_at': int(time.time()) + 3600,
        }).json['event']
        self.assertEqual(str(preset['id']), event['config_id'])
        self.assertEqual('Календарный ралли', event['config_name'])
        self.assertEqual(preset['id'], event['preset_id'])
        self.assertEqual('rally', event['format'])
        self.assertEqual(3, json.loads(event['config_json'])['reset_limit'])

        builtin_event = self.client.post('/api/p0/calendar', json={
            'title': 'Builtin race', 'config_id': 'builtin:drag',
            'starts_at': int(time.time()) + 3600,
        }).json['event']
        self.assertEqual('builtin:drag', builtin_event['config_id'])
        self.assertEqual('Драг', builtin_event['config_name'])
        self.assertIsNone(builtin_event['preset_id'])
        self.assertEqual('drag', builtin_event['format'])

        # Edit and delete the config: the already scheduled event keeps its snapshot.
        self.assertEqual(200, self._save('Календарный ралли', {
            'race_format': 'rally', 'reset_limit': 5,
        }, id=preset['id']).status_code)
        self.assertEqual(200, self.client.delete(
            '/api/p0/presets/%d' % preset['id']).status_code)
        run = self.client.post('/api/p0/calendar/%d/run' % event['id'])
        self.assertEqual(200, run.status_code, run.json)
        self.assertEqual(3, self.applied[0]['reset_limit'])
        self.assertEqual('rally', self.applied[0]['race_format'])
        self._reset_pending()
        self._set_phase('idle')
        run_builtin = self.client.post('/api/p0/calendar/%d/run' % builtin_event['id'])
        self.assertEqual(200, run_builtin.status_code, run_builtin.json)
        self.assertEqual('drag', self.applied[1]['race_format'])
        self.assertEqual(1, self.applied[1]['reset_limit'])

    # --- proposal watcher -------------------------------------------------
    def _ready_runtime(self):
        runtime = DummyRuntime(self)
        return runtime

    def _write_request(self, data=None, raw=None):
        path = os.path.join(self.temp.name, 'race_request.json')
        with open(path, 'w', encoding='utf-8') as handle:
            if raw is not None:
                handle.write(raw)
            else:
                json.dump(data, handle, ensure_ascii=False)
        return path

    def _result(self):
        with open(os.path.join(self.temp.name, 'race_request_result.json'),
                  encoding='utf-8') as handle:
            return json.load(handle)

    def test_watcher_starts_builtin_and_user_configs(self):
        runtime = self._ready_runtime()
        self._set_phase('idle')
        now = int(time.time())
        self._write_request({
            'id': 'req-1', 'config_id': 'builtin:sprint', 'config_name': 'Спринт',
            'format': 'sprint', 'proposer': 'Player1', 'yes': 2, 'total': 2,
            'created': now,
        })
        result = race_proposal.process_race_proposal_request(runtime)
        self.assertEqual({
            'id': 'req-1', 'status': 'started', 'reason': 'ok', 'created': now,
        }, result)
        self.assertEqual(result, self._result())
        self.assertFalse(os.path.exists(os.path.join(self.temp.name, 'race_request.json')))
        self.assertFalse(os.path.exists(os.path.join(self.temp.name,
                                                     'race_request.json.processing')))
        self.assertEqual(1, len(self.applied))
        self.assertEqual('sprint', self.applied[0]['race_format'])
        self.assertEqual(2, self.applied[0]['reset_limit'])
        self.assertEqual(['start_race'], self.started_actions)
        audits = self._audit('race.proposal.start')
        self.assertEqual('started', audits[-1]['detail']['result'])
        self.assertEqual('builtin:sprint', audits[-1]['detail']['config_id'])

        self._reset_pending()
        self._set_phase('idle')
        preset = self._save('Предложение', {
            'race_format': 'ring', 'ring_laps': 4,
        }).json['preset']
        self._write_request({
            'id': 'req-2', 'config_id': str(preset['id']),
            'config_name': 'Предложение', 'format': 'ring',
            'proposer': 'Player2', 'yes': 2, 'total': 2, 'created': int(time.time()),
        })
        result2 = race_proposal.process_race_proposal_request(runtime)
        self.assertEqual('started', result2['status'])
        self.assertEqual('ring', self.applied[-1]['race_format'])
        self.assertEqual(4, self.applied[-1]['ring_laps'])
        self.assertEqual(['start_race', 'start_race'], self.started_actions)

    def test_watcher_rejections(self):
        runtime = self._ready_runtime()
        now = int(time.time())
        self._set_phase('idle')

        def run_request(data=None, raw=None, expected_reason=None):
            self._write_request(data, raw)
            result = race_proposal.process_race_proposal_request(runtime)
            self.assertIsNotNone(result)
            self.assertEqual(result, self._result())
            self.assertFalse(os.path.exists(os.path.join(self.temp.name, 'race_request.json')))
            if expected_reason:
                self.assertEqual('rejected', result['status'])
                self.assertEqual(expected_reason, result['reason'], result)
            return result

        bad_json = run_request(raw='{oops', expected_reason='invalid_json')
        self.assertEqual('', bad_json['id'])
        bad_request = run_request({
            'id': '', 'config_id': 'builtin:sprint', 'created': now,
        }, expected_reason='invalid_request')
        self.assertEqual({
            'id': '', 'status': 'rejected', 'reason': 'invalid_request', 'created': 0,
        }, bad_request)
        run_request({'id': 'r2', 'config_id': 'builtin:sprint'}, expected_reason='invalid_request')
        stale = run_request({
            'id': 'r3', 'config_id': 'builtin:sprint', 'created': now - 120,
        }, expected_reason='stale_request')
        self.assertEqual(now - 120, stale['created'])
        run_request({
            'id': 'r4', 'config_id': 'builtin:sprint', 'created': now + 120,
        }, expected_reason='stale_request')
        run_request({
            'id': 'r5', 'config_id': 'builtin:nope', 'created': now,
        }, expected_reason='config_missing')
        run_request({
            'id': 'r6', 'config_id': '99999', 'created': now,
        }, expected_reason='config_missing')
        with backend._DB_LOCK, backend._connect(self.db_path) as conn:
            cursor = conn.execute(
                'INSERT INTO race_presets(name,config,created_at,updated_at,created_by,updated_by) '
                'VALUES(?,?,?,?,?,?)',
                ('Broken', json.dumps({'race_format': 'bogus'}), now, now, 'admin', 'admin'))
            broken_id = cursor.lastrowid
        run_request({
            'id': 'r7', 'config_id': str(broken_id), 'created': now,
        }, expected_reason='invalid_config')

        self._set_phase('racing')
        run_request({
            'id': 'r8', 'config_id': 'builtin:sprint', 'created': now,
        }, expected_reason='busy')
        self._set_phase('idle')
        backend._CALENDAR_START_PENDING_UNTIL = now + 120
        backend._CALENDAR_START_PENDING_SIGNATURE = None
        run_request({
            'id': 'r9', 'config_id': 'builtin:sprint', 'created': now,
        }, expected_reason='busy')
        self._reset_pending()
        self.assertTrue(backend._CALENDAR_RUN_LOCK.acquire(blocking=False))
        try:
            run_request({
                'id': 'r10', 'config_id': 'builtin:sprint', 'created': now,
            }, expected_reason='busy')
        finally:
            backend._CALENDAR_RUN_LOCK.release()

        self.apply_status = 500
        run_request({
            'id': 'r11', 'config_id': 'builtin:sprint', 'created': now,
        }, expected_reason='apply_failed')
        self.apply_status = 200
        self.start_status = 500
        run_request({
            'id': 'r12', 'config_id': 'builtin:sprint', 'created': now,
        }, expected_reason='start_failed')
        self.start_status = 200
        self._reset_pending()
        self._set_phase('idle')
        # start_failed still reaches the start action (which returned 500).
        self.assertEqual(['start_race'], self.started_actions)
        audits = self._audit('race.proposal.start')
        self.assertTrue(audits)
        reasons = [row['detail']['detail'] for row in audits]
        for reason in ('invalid_json', 'invalid_request', 'stale_request',
                       'config_missing', 'invalid_config', 'busy',
                       'apply_failed', 'start_failed'):
            self.assertIn(reason, reasons)

    def test_watcher_background_guard(self):
        runtime = self._ready_runtime()
        created = []

        class FakeThread:
            def __init__(self, **kwargs):
                created.append(kwargs)

            def start(self):
                return None

        old_started = race_proposal._WATCHER_STARTED
        race_proposal._WATCHER_STARTED = False
        try:
            with mock.patch.object(race_proposal._background, 'find_thread',
                                   return_value=None), \
                    mock.patch.object(race_proposal.threading, 'Thread', FakeThread):
                self.assertTrue(race_proposal.start_proposal_watcher(runtime))
                self.assertFalse(race_proposal.start_proposal_watcher(runtime))
        finally:
            race_proposal._WATCHER_STARTED = old_started
        self.assertEqual(1, len(created))
        self.assertEqual('race-proposal-watcher', created[0]['name'])
        self.assertTrue(created[0]['daemon'])

    def test_watcher_recovers_stale_processing_file(self):
        runtime = self._ready_runtime()
        now = int(time.time())
        self._set_phase('idle')
        processing = os.path.join(self.temp.name, 'race_request.json.processing')
        with open(processing, 'w', encoding='utf-8') as handle:
            json.dump({'id': 'stale-req', 'config_id': 'builtin:sprint',
                       'created': now}, handle)
        result = race_proposal.process_race_proposal_request(runtime)
        self.assertEqual({
            'id': 'stale-req', 'status': 'rejected',
            'reason': 'watcher_recovered', 'created': now,
        }, result)
        self.assertEqual(result, self._result())
        self.assertFalse(os.path.exists(processing))
        self.assertEqual([], self.applied)
        audits = self._audit('race.proposal.start')
        self.assertEqual('watcher_recovered', audits[-1]['detail']['detail'])

        # A stale .processing file must not be overwritten by a new request:
        # the old one is recovered first, then the new request is processed.
        with open(processing, 'w', encoding='utf-8') as handle:
            json.dump({'id': 'stale-2', 'config_id': 'builtin:sprint',
                       'created': now}, handle)
        self._write_request({
            'id': 'req-new', 'config_id': 'builtin:sprint',
            'config_name': 'Спринт', 'format': 'sprint',
            'proposer': 'Player1', 'yes': 2, 'total': 2, 'created': now,
        })
        result2 = race_proposal.process_race_proposal_request(runtime)
        self.assertEqual('req-new', result2['id'])
        self.assertEqual('started', result2['status'])
        reasons = [row['detail']['detail'] for row in
                   self._audit('race.proposal.start')]
        self.assertIn('watcher_recovered', reasons)
        self.assertIn('ok', reasons)

    def test_watcher_start_recovers_processing_before_thread(self):
        runtime = self._ready_runtime()
        now = int(time.time())
        self._set_phase('idle')
        processing = os.path.join(self.temp.name, 'race_request.json.processing')
        with open(processing, 'w', encoding='utf-8') as handle:
            json.dump({'id': 'restart-req', 'config_id': 'builtin:sprint',
                       'created': now}, handle)
        old_started = race_proposal._WATCHER_STARTED
        race_proposal._WATCHER_STARTED = False
        try:
            with mock.patch.object(race_proposal._background, 'start_thread',
                                   return_value=True):
                self.assertTrue(race_proposal.start_proposal_watcher(runtime))
        finally:
            race_proposal._WATCHER_STARTED = old_started
        self.assertFalse(os.path.exists(processing))
        self.assertEqual({
            'id': 'restart-req', 'status': 'rejected',
            'reason': 'watcher_recovered', 'created': now,
        }, self._result())
        self.assertEqual([], self.applied)


class ApplyPreservesPoolSelectionTests(unittest.TestCase):
    def setUp(self):
        from scripts.tests.dashboard_fixture import app as dashboard
        self.dashboard = dashboard
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = os.path.join(self.temp.name, 'settings.txt')
        self.pool = os.path.join(self.temp.name, 'pool_config.json')
        self.active = os.path.join(self.temp.name, 'active_pool.txt')
        self.commands = []
        self.captured = []
        self.mod_vehicles = [{
            'id': 'ModPack.zip::modcar', 'model': 'modcar', 'name': 'Mod Car',
            'vehicle_class': 'passenger', 'configs': ['base'],
            'is_heavy': False,
        }]

        def fake_build(cfg, vehicles):
            self.captured.append(copy.deepcopy(cfg))
            return ['# model|display_name|comma_separated_configs', 'pickup|Gavril D-Series|base'], {
                'active_count': 1}
        for patcher in (
                mock.patch.object(dashboard, 'EVENTS_SETTINGS_PATH', self.settings),
                mock.patch.object(dashboard, 'EVENTS_POOL_CFG_PATH', self.pool),
                mock.patch.object(dashboard, 'EVENTS_ACTIVE_POOL_PATH', self.active),
                mock.patch.object(dashboard, 'get_server_config',
                                  side_effect=lambda: {'Map': '/levels/italy/info.json'}),
                mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
                mock.patch.object(dashboard, 'user_role', return_value='admin'),
                mock.patch.object(dashboard, 'audit_action', return_value=None),
                mock.patch.object(dashboard, 'send_events_cmd',
                                  side_effect=lambda line: self.commands.append(line)),
                mock.patch.object(dashboard, 'invalidate_events_pool_cache',
                                  return_value=None),
                mock.patch.object(dashboard, 'write_vehicle_classes', return_value=True),
                mock.patch.object(dashboard, '_track_publish_context', return_value=None),
                mock.patch.object(dashboard, '_load_vanilla_power_ps', return_value={}),
                mock.patch.object(dashboard, '_load_vanilla_transmission', return_value={}),
                mock.patch.object(dashboard, '_vanilla_config_overlay', return_value={}),
                mock.patch.object(dashboard, 'load_events_pool_config',
                                  side_effect=lambda: (
                                      dashboard._build_events_pool_config(self.mod_vehicles)[0],
                                      self.mod_vehicles)),
                mock.patch.object(dashboard, 'build_active_pool_entries',
                                  side_effect=fake_build)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_apply_keeps_selected_vehicles_and_applies_characteristics(self):
        selected_vanilla = ['pickup', 'autobello']
        selected_mods = ['ModPack.zip::modcar']
        base = self.dashboard._build_events_pool_config(self.mod_vehicles)[0]
        base['enabled_vanilla'] = selected_vanilla
        base['enabled_mods'] = selected_mods
        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump(base, handle)
        config = {
            'race_format': 'rally', 'vehicle_classes': ['passenger', 'offroad'],
            'transmissions': ['manual', 'automatic'],
            'min_power_hp': 100, 'max_power_hp': 300,
            'bomzh_filter': False, 'reset_limit': 2,
        }
        result, status = self.dashboard.apply_race_preset_config(config)
        self.assertEqual(200, status, result)
        captured = self.captured[-1]
        self.assertEqual(selected_vanilla, captured['enabled_vanilla'])
        self.assertEqual(selected_mods, captured['enabled_mods'])
        self.assertEqual(selected_vanilla, result['config']['enabled_vanilla'])
        self.assertEqual(selected_mods, result['config']['enabled_mods'])
        self.assertEqual(['passenger', 'offroad'], captured['vehicle_classes'])
        self.assertEqual(['manual', 'automatic'], captured['transmissions'])
        self.assertEqual(100, captured['min_power_hp'])
        self.assertEqual(300, captured['max_power_hp'])
        self.assertIs(False, captured['bomzh_filter'])
        self.assertEqual('rally', captured['race_format'])
        self.assertEqual('rally', result['config']['race_format'])

        derby = race_configs.BUILTIN_BY_ID['builtin:derby']['config']
        result, status = self.dashboard.apply_race_preset_config(derby)
        self.assertEqual(200, status, result)
        captured = self.captured[-1]
        self.assertEqual(selected_vanilla, captured['enabled_vanilla'])
        self.assertEqual(selected_mods, captured['enabled_mods'])
        self.assertEqual(selected_vanilla, result['config']['enabled_vanilla'])
        self.assertEqual(selected_mods, result['config']['enabled_mods'])
        self.assertIs(True, captured['bomzh_filter'])
        self.assertEqual(['passenger', 'pickup_van', 'truck', 'offroad', 'other'],
                         captured['vehicle_classes'])
        self.assertEqual(120, captured['finish_timeout_sec'])
        self.assertIn('SET_BOMZH_FILTER|1', self.commands)

    def test_apply_preset_preserves_global_settings(self):
        with open(self.settings, 'w', encoding='utf-8') as handle:
            handle.write('language=ru\n')
        with open(self.pool, 'w', encoding='utf-8') as handle:
            json.dump({
                'ready_check_enabled': True,
                'countdown_sec': 25,
                'winter_tires_mode': 'on',
                'winter_maps': ['/levels/snowy_mountain/info.json'],
                'tracks_mode': 'generate',
                'tracks_max': 50,
                'tracks_dedupe': True,
                'car_pick_mode': 'player',
            }, handle)
        derby = race_configs.BUILTIN_BY_ID['builtin:derby']['config']
        self.assertNotIn('ready_check_enabled', derby)
        self.assertNotIn('countdown_sec', derby)
        self.assertNotIn('language', derby)
        self.assertNotIn('winter_tires_mode', derby)
        self.assertNotIn('tracks_mode', derby)
        self.assertNotIn('car_pick_mode', derby)
        with_globals = copy.deepcopy(derby)
        with_globals.update({
            'ready_check_enabled': False, 'countdown_sec': 5,
            'language': 'en', 'winter_tires_mode': 'off',
            'winter_maps': [], 'tracks_mode': 'library',
            'tracks_max': 10, 'tracks_dedupe': True,
            'car_pick_mode': 'random',
        })
        result, status = self.dashboard.apply_race_preset_config(with_globals)
        self.assertEqual(200, status, result)
        with open(self.pool, encoding='utf-8') as handle:
            saved = json.load(handle)
        self.assertIs(True, saved['ready_check_enabled'])
        self.assertEqual(25, saved['countdown_sec'])
        self.assertEqual('on', saved['winter_tires_mode'])
        self.assertEqual(['/levels/snowy_mountain/info.json'], saved['winter_maps'])
        self.assertEqual('generate', saved['tracks_mode'])
        self.assertEqual(50, saved['tracks_max'])
        self.assertIs(True, saved['tracks_dedupe'])
        self.assertEqual('player', saved['car_pick_mode'])
        self.assertNotIn('language', saved)
        with open(self.settings, encoding='utf-8') as handle:
            settings_text = handle.read()
        self.assertIn('language=ru\n', settings_text)
        self.assertIn('ready_check_enabled=1\n', settings_text)
        self.assertIn('countdown_sec=25\n', settings_text)
        self.assertIn('car_pick_mode=player\n', settings_text)
        self.assertEqual('ru', result['config']['language'])
        self.assertIs(True, result['config']['ready_check_enabled'])
        self.assertEqual(25, result['config']['countdown_sec'])
        self.assertEqual('player', result['config']['car_pick_mode'])
        self.assertIn('SET_READY_CHECK|1', self.commands)
        self.assertIn('SET_COUNTDOWN|25', self.commands)
        self.assertIn('SET_CAR_PICK_MODE|player', self.commands)
        self.assertNotIn('SET_CAR_PICK_MODE|random', self.commands)
        self.assertNotIn('SET_LANGUAGE|en', self.commands)


if __name__ == '__main__':
    unittest.main()
