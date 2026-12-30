"""Work (mission) config presets: built-ins, CRUD, apply, permissions and migration."""
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from scripts.tests.dashboard_fixture import app as dashboard
from dashboard import events_api
from dashboard import p0_core


class MissionPresetsApiTests(unittest.TestCase):
    def setUp(self):
        self.db = os.environ['KUNETSKA_DB_PATH']
        self.config_path = os.path.join(dashboard.EVENTS_DIR, 'mission_config.txt')
        try:
            os.remove(self.config_path)
        except OSError:
            pass
        self.addCleanup(self._cleanup_config)
        self.mods = [
            {'model': 'ModVan', 'name': 'Mod Cargo Van', 'zip': 'vanmod.zip',
             'vehicle_class': 'other', 'id': 'vanmod.zip::ModVan'},
        ]
        self.scan = mock.patch.object(events_api, 'scan_modded_vehicles',
                                      return_value=self.mods)
        self.scan.start()
        self.addCleanup(self.scan.stop)
        with p0_core._connect(self.db) as conn:
            conn.execute('DELETE FROM mission_presets')
            conn.execute("DELETE FROM audit WHERE action LIKE 'mission.preset.%'")
            for username, role in (
                    ('mp_admin', 'admin'), ('mp_operator', 'operator'),
                    ('mp_other', 'operator'), ('mp_second', 'operator'),
                    ('mp_viewer', 'viewer')):
                conn.execute(
                    "INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                    ('role:' + username, role))
        self.addCleanup(self._drop_roles)
        self._patchers = [
            mock.patch.object(dashboard, 'local_user_enabled', return_value=True),
            mock.patch.object(dashboard, 'local_user_exists', return_value=False),
        ]
        for patcher in self._patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def _cleanup_config(self):
        try:
            os.remove(self.config_path)
        except OSError:
            pass

    def _drop_roles(self):
        with p0_core._connect(self.db) as conn:
            conn.execute('DELETE FROM mission_presets')
            conn.execute(
                "DELETE FROM settings WHERE key IN (?,?,?,?,?)",
                ('role:mp_admin', 'role:mp_operator', 'role:mp_other',
                 'role:mp_second', 'role:mp_viewer'))

    def _client(self, username=None):
        client = dashboard.app.test_client()
        if username is not None:
            with client.session_transaction() as session:
                session['user'] = username
                session['auth_type'] = 'local'
        return client

    def _save(self, client, name, config, **extra):
        payload = {'name': name, 'config': config}
        payload.update(extra)
        return client.post('/api/p0/missions/presets', json=payload)

    def _apply(self, client, preset_id):
        return client.post('/api/p0/missions/presets/%s/apply' % preset_id)

    def _delete(self, client, preset_id):
        return client.delete('/api/p0/missions/presets/%s' % preset_id)

    def _presets(self, client=None):
        client = client or self._client('mp_admin')
        response = client.get('/api/p0/missions/presets')
        self.assertEqual(200, response.status_code, response.get_json())
        return response.get_json()['presets']

    def _audit(self, action):
        with p0_core._connect(self.db) as conn:
            rows = [dict(row) for row in conn.execute(
                'SELECT * FROM audit WHERE action=? ORDER BY id', (action,))]
        for row in rows:
            try:
                row['detail'] = json.loads(row['detail'])
            except (TypeError, ValueError):
                pass
        return rows

    def test_builtins_exact_list_configs_and_read_only(self):
        presets = self._presets()
        self.assertEqual(5, len(presets))
        expected_ids = [
            'builtin:standard', 'builtin:quick', 'builtin:relaxed',
            'builtin:events', 'builtin:hardcore',
        ]
        self.assertEqual(expected_ids, [item['id'] for item in presets])
        names = {
            'builtin:standard': ('Стандарт', 'Standard'),
            'builtin:quick': ('Быстрая смена', 'Quick shift'),
            'builtin:relaxed': ('Спокойная работа', 'Relaxed work'),
            'builtin:events': ('События и цепочки', 'Events & chaining'),
            'builtin:hardcore': ('Хардкор', 'Hardcore'),
        }
        base = {
            'taxi_classes': ['passenger'], 'delivery_classes': ['pickup_van'],
            'offer_timeout': 90, 'active_timeout': 1200, 'tariff_scale': 1.0,
            'taxi_damage_limit': 50, 'harsh_cooldown': 2, 'loading_timeout': 45,
            'trip_extra_time': 0, 'rating_window': 100, 'pickup_grace': 30,
            'pickup_late_fee': 15, 'waiting_free_seconds': 10,
            'waiting_pay_per_sec': 2, 'rating_bonus_max': 10,
            'cargo_weight_bonus_max': 10, 'events_enabled': 0,
            'no_show_chance': 10, 'address_change_chance': 15,
            'multi_stop_enabled': 0, 'multi_stop_chance': 25,
            'chaining_enabled': 0,
        }
        expected = {
            'builtin:standard': {},
            'builtin:quick': {
                'offer_timeout': 45, 'active_timeout': 600,
                'loading_timeout': 30, 'pickup_grace': 15,
                'pickup_late_fee': 25, 'waiting_free_seconds': 5,
                'rating_window': 50,
            },
            'builtin:relaxed': {
                'offer_timeout': 150, 'active_timeout': 2400,
                'loading_timeout': 90, 'trip_extra_time': 120,
                'pickup_grace': 60, 'pickup_late_fee': 5,
                'waiting_free_seconds': 20, 'waiting_pay_per_sec': 1,
                'rating_window': 200, 'rating_bonus_max': 15,
                'cargo_weight_bonus_max': 15, 'harsh_cooldown': 3,
                'taxi_damage_limit': 60,
            },
            'builtin:events': {
                'loading_timeout': 60, 'events_enabled': 1,
                'no_show_chance': 10, 'address_change_chance': 20,
                'multi_stop_enabled': 1, 'multi_stop_chance': 25,
                'chaining_enabled': 1,
            },
            'builtin:hardcore': {
                'tariff_scale': 0.8, 'taxi_damage_limit': 35,
                'harsh_cooldown': 1, 'offer_timeout': 30,
                'active_timeout': 600, 'loading_timeout': 25,
                'pickup_grace': 10, 'pickup_late_fee': 30,
                'waiting_free_seconds': 0, 'waiting_pay_per_sec': 1,
                'rating_window': 50, 'events_enabled': 1,
                'no_show_chance': 15, 'address_change_chance': 25,
                'multi_stop_enabled': 1, 'multi_stop_chance': 30,
                'chaining_enabled': 0,
            },
        }
        for item in presets:
            self.assertTrue(item['builtin'])
            self.assertEqual(names[item['id']][0], item['name'])
            self.assertEqual(names[item['id']][1], item['name_en'])
            self.assertEqual('system', item['created_by'])
            self.assertEqual('system', item['updated_by'])
            self.assertEqual(0, item['updated_at'])
            self.assertFalse(item['can_edit'])
            self.assertFalse(item['can_delete'])
            self.assertIsInstance(item['summary'], str)
            self.assertIsInstance(item['summary_en'], str)
            self.assertTrue(item['summary'])
            self.assertTrue(item['summary_en'])
            cfg = dict(base)
            cfg.update(expected[item['id']])
            self.assertEqual(cfg, item['config'])
            self.assertNotIn('class_overrides', item['config'])

    def test_auth_and_permissions(self):
        anonymous = self._client()
        self.assertEqual(401, anonymous.get('/api/p0/missions/presets').status_code)
        self.assertEqual(401, anonymous.post(
            '/api/p0/missions/presets',
            json={'name': 'X', 'config': {}}).status_code)
        self.assertEqual(401, anonymous.post(
            '/api/p0/missions/presets/builtin:standard/apply').status_code)
        self.assertEqual(401, anonymous.delete(
            '/api/p0/missions/presets/1').status_code)
        viewer = self._client('mp_viewer')
        self.assertEqual(200, viewer.get('/api/p0/missions/presets').status_code)
        self.assertEqual(403, self._save(
            viewer, 'Viewer config', {}).status_code)
        self.assertEqual(403, self._apply(
            viewer, 'builtin:standard').status_code)
        self.assertEqual(403, self._delete(viewer, 1).status_code)
        operator = self._client('mp_operator')
        response = self._save(operator, 'Operator config', {})
        self.assertEqual(201, response.status_code, response.get_json())
        preset_id = response.get_json()['preset']['id']
        self.assertEqual(403, self._delete(viewer, preset_id).status_code)
        self.assertEqual(200, self._delete(operator, preset_id).status_code)

    def test_save_roundtrip_update_conflict_and_read_only(self):
        operator = self._client('mp_operator')
        response = self._save(
            operator, 'Моя работа',
            {'offer_timeout': 45, 'taxi_classes': ['passenger', 'offroad', 'passenger'],
             'class_overrides': {'ModVan': 'pickup_van'}, 'unknown_key': 1})
        self.assertEqual(201, response.status_code, response.get_json())
        preset = response.get_json()['preset']
        self.assertEqual('Моя работа', preset['name'])
        self.assertEqual('Моя работа', preset['name_en'])
        self.assertFalse(preset['builtin'])
        self.assertEqual('mp_operator', preset['created_by'])
        self.assertEqual('mp_operator', preset['updated_by'])
        self.assertTrue(preset['can_edit'])
        self.assertTrue(preset['can_delete'])
        self.assertTrue(preset['summary'])
        self.assertTrue(preset['summary_en'])
        cfg = preset['config']
        self.assertEqual(45, cfg['offer_timeout'])
        self.assertEqual(1200, cfg['active_timeout'])
        self.assertEqual(['passenger', 'offroad'], cfg['taxi_classes'])
        self.assertEqual(['pickup_van'], cfg['delivery_classes'])
        self.assertEqual({'modvan': 'pickup_van'}, cfg['class_overrides'])
        self.assertNotIn('unknown_key', cfg)
        self.assertIs(0, cfg['events_enabled'])
        preset_id = preset['id']
        # Stored as full normalized JSON.
        with p0_core._connect(self.db) as conn:
            stored = json.loads(conn.execute(
                'SELECT config FROM mission_presets WHERE id=?', (preset_id,)
            ).fetchone()['config'])
        self.assertEqual(cfg, stored)
        # Listing includes user preset after built-ins with matching shape.
        all_items = self._presets(operator)
        self.assertEqual(6, len(all_items))
        user_item = all_items[-1]
        self.assertEqual(preset, user_item)
        self.assertEqual(set(all_items[0].keys()), set(user_item.keys()))
        # Only owner or admin can edit; another operator sees read-only flags.
        other = self._client('mp_other')
        other_view = self._presets(other)[-1]
        self.assertFalse(other_view['can_edit'])
        self.assertFalse(other_view['can_delete'])

        # Same owner saving same name updates in place.
        response = self._save(operator, 'Моя работа', {'offer_timeout': 120})
        self.assertEqual(200, response.status_code, response.get_json())
        updated = response.get_json()['preset']
        self.assertEqual(preset_id, updated['id'])
        self.assertEqual(120, updated['config']['offer_timeout'])
        self.assertEqual(2, len(self._audit('mission.preset.save')))

        # Explicit id update by owner.
        response = self._save(
            operator, 'Моя работа 2', {'active_timeout': 300}, id=preset_id)
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(300, response.get_json()['preset']['config']['active_timeout'])

        # Explicit id update by admin on someone else's preset.
        admin = self._client('mp_admin')
        response = self._save(
            admin, 'Моя работа 2', {'active_timeout': 360}, id=preset_id)
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual('mp_admin',
                         response.get_json()['preset']['updated_by'])
        # Foreign explicit id by non-admin -> 403.
        self.assertEqual(403, self._save(
            other, 'Hijack', {}, id=preset_id).status_code)
        # Foreign existing name without id -> 409.
        self.assertEqual(409, self._save(
            other, 'Моя работа 2', {}).status_code)
        # Non-existing explicit id -> 404.
        self.assertEqual(404, self._save(
            operator, 'Ghost', {}, id=99999).status_code)
        # Invalid ids -> 400.
        for bad_id in (True, 0, -1, 'abc', 'builtin:nope'):
            response = self._save(operator, 'Bad id', {}, id=bad_id)
            expected = 403 if bad_id == 'builtin:nope' else 400
            self.assertEqual(expected, response.status_code, response.get_json())
        # Built-in names cannot be reused (RU or EN, case-insensitive) -> 409.
        for reserved in ('Стандарт', 'standard', 'HARDCORE', 'быстрая смена'):
            self.assertEqual(409, self._save(
                operator, reserved, {}).status_code)
        self.assertEqual(409, self._save(
            operator, '  Standard  ', {}).status_code)
        # Built-in id is read-only -> 403.
        self.assertEqual(403, self._save(
            operator, 'Override builtin', {}, id='builtin:standard').status_code)
        self.assertEqual(1, len([item for item in self._presets()
                                 if not item['builtin']]))

    def test_user_presets_sorted_by_name(self):
        operator = self._client('mp_operator')
        for name in ('Zeta', 'alpha', 'Beta'):
            response = self._save(operator, name, {'offer_timeout': 60})
            self.assertEqual(201, response.status_code, response.get_json())
        user_names = [item['name'] for item in self._presets()
                      if not item['builtin']]
        self.assertEqual(['alpha', 'Beta', 'Zeta'], user_names)

    def test_invalid_config_and_name_return_400(self):
        operator = self._client('mp_operator')
        bad_configs = [
            {'taxi_classes': []},
            {'taxi_classes': ['bogus']},
            {'taxi_classes': 'passenger'},
            {'delivery_classes': ['nope']},
            {'offer_timeout': None},
            {'offer_timeout': True},
            {'offer_timeout': 'abc'},
            {'offer_timeout': 45.5},
            {'active_timeout': 'NaN'},
            {'active_timeout': 'inf'},
            {'tariff_scale': False},
            {'tariff_scale': ''},
            {'taxi_damage_limit': 12.5},
            {'pickup_grace': '45.9'},
            {'harsh_cooldown': None},
            {'events_enabled': 2},
            {'multi_stop_enabled': '1'},
            {'chaining_enabled': 1.0},
            {'class_overrides': ['passenger']},
        ]
        for config in bad_configs:
            with self.subTest(config=config):
                response = self._save(operator, 'Valid name', config)
                self.assertEqual(400, response.status_code, response.get_json())
                self.assertIs(False, response.get_json()['success'])
        for name in ('', '   ', 'x' * 81, 'bad\nname', 'bad\tname', None, 123):
            with self.subTest(name=name):
                response = self._save(operator, name, {'offer_timeout': 60})
                self.assertEqual(400, response.status_code, response.get_json())
        # Missing config object is invalid too.
        response = operator.post('/api/p0/missions/presets',
                                 json={'name': 'No config'})
        self.assertEqual(400, response.status_code, response.get_json())
        self.assertEqual([], [item for item in self._presets()
                              if not item['builtin']])
        self.assertFalse(os.path.exists(self.config_path))

    def test_apply_builtin_writes_file_and_preserves_overrides(self):
        admin = self._client('mp_admin')
        response = admin.post('/api/p0/missions/config', json={
            'class_overrides': {'ModVan': 'pickup_van', 'BusMod': 'bus'},
        })
        self.assertEqual(200, response.status_code, response.get_json())
        response = self._apply(admin, 'builtin:quick')
        self.assertEqual(200, response.status_code, response.get_json())
        data = response.get_json()
        self.assertIs(True, data['success'])
        self.assertEqual('builtin:quick', data['preset']['id'])
        self.assertTrue(data['preset']['builtin'])
        self.assertEqual('Быстрая смена', data['preset']['name'])
        for key in ('config', 'classes', 'mod_vehicles', 'mod_scan_error', 'limits'):
            self.assertIn(key, data)
        cfg = data['config']
        self.assertEqual(45, cfg['offer_timeout'])
        self.assertEqual(600, cfg['active_timeout'])
        self.assertEqual(30, cfg['loading_timeout'])
        self.assertEqual(15, cfg['pickup_grace'])
        self.assertEqual(25, cfg['pickup_late_fee'])
        self.assertEqual(5, cfg['waiting_free_seconds'])
        self.assertEqual(50, cfg['rating_window'])
        self.assertEqual({'modvan': 'pickup_van', 'busmod': 'bus'},
                         cfg['class_overrides'])
        self.assertIs(False, data['mod_scan_error'])
        self.assertEqual('ModVan', data['mod_vehicles'][0]['model'])
        self.assertTrue(os.path.isfile(self.config_path))
        fetched = admin.get('/api/p0/missions/config').get_json()['config']
        self.assertEqual(cfg, fetched)
        with open(self.config_path, encoding='utf-8') as handle:
            text = handle.read()
        self.assertIn('offer_timeout=45\n', text)
        self.assertIn('class_override=busmod|bus\n', text)
        self.assertIn('class_override=modvan|pickup_van\n', text)
        audit = self._audit('mission.preset.apply')
        self.assertEqual(2, len(audit))
        self.assertEqual('mp_admin', audit[0]['user'])
        self.assertEqual('builtin:quick', audit[0]['detail']['id'])
        self.assertEqual('requested', audit[0]['detail']['result'])
        self.assertEqual('applied', audit[1]['detail']['result'])
        # Unknown builtin preset -> 404.
        self.assertEqual(404, self._apply(admin, 'builtin:missing').status_code)

    def test_apply_user_preset_overwrites_overrides(self):
        operator = self._client('mp_operator')
        admin = self._client('mp_admin')
        admin.post('/api/p0/missions/config', json={
            'class_overrides': {'ModVan': 'pickup_van'},
        })
        response = self._save(operator, 'Bus work', {
            'offer_timeout': 75,
            'class_overrides': {'BusMod': 'bus'},
        })
        self.assertEqual(201, response.status_code, response.get_json())
        preset_id = response.get_json()['preset']['id']
        response = self._apply(operator, preset_id)
        self.assertEqual(200, response.status_code, response.get_json())
        data = response.get_json()
        self.assertEqual(preset_id, data['preset']['id'])
        self.assertFalse(data['preset']['builtin'])
        self.assertEqual({'busmod': 'bus'}, data['config']['class_overrides'])
        self.assertEqual(75, data['config']['offer_timeout'])
        fetched = admin.get('/api/p0/missions/config').get_json()['config']
        self.assertEqual({'busmod': 'bus'}, fetched['class_overrides'])
        # Applying a built-in afterwards keeps the current file overrides.
        response = self._apply(admin, 'builtin:standard')
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(90, response.get_json()['config']['offer_timeout'])
        self.assertEqual({'busmod': 'bus'},
                         response.get_json()['config']['class_overrides'])
        # Non-numeric / missing preset ids -> 404.
        self.assertEqual(404, self._apply(admin, 'not-a-preset').status_code)
        self.assertEqual(404, self._apply(admin, 99999).status_code)

    def test_delete_own_admin_other_and_builtin(self):
        operator = self._client('mp_operator')
        other = self._client('mp_other')
        admin = self._client('mp_admin')
        response = self._save(operator, 'Delete me', {})
        self.assertEqual(201, response.status_code, response.get_json())
        preset_id = response.get_json()['preset']['id']
        self.assertEqual(403, self._delete(other, preset_id).status_code)
        self.assertEqual(200, self._delete(operator, preset_id).status_code)
        self.assertEqual([], [item for item in self._presets()
                              if not item['builtin']])
        # Admin can delete another user's preset.
        response = self._save(operator, 'Admin deletes', {})
        preset_id = response.get_json()['preset']['id']
        self.assertEqual(200, self._delete(admin, preset_id).status_code)
        # Built-ins are read-only; missing ids -> 404.
        self.assertEqual(403, self._delete(
            admin, 'builtin:standard').status_code)
        self.assertEqual(404, self._delete(admin, 99999).status_code)
        self.assertEqual(404, self._delete(admin, 'abc').status_code)
        audit = self._audit('mission.preset.delete')
        self.assertEqual(2, len(audit))
        self.assertEqual('mp_operator', audit[0]['user'])
        self.assertEqual('mp_admin', audit[1]['user'])
        self.assertEqual(2, len(self._audit('mission.preset.save')))

    def test_normalize_mission_config_matches_save(self):
        payload = {
            'offer_timeout': '45',
            'active_timeout': 300.0,
            'tariff_scale': 1.239,
            'taxi_classes': ['offroad', 'passenger', 'offroad'],
            'class_overrides': {'ModVan': 'pickup_van', 'Bad Model': 'bogus'},
            'events_enabled': True,
            'pickup_grace': 999,
            'unknown': 'ignored',
        }
        base = events_api.default_mission_config()
        normalized = events_api.normalize_mission_config(payload, base=base)
        self.assertFalse(os.path.exists(self.config_path))
        self.assertEqual(45, normalized['offer_timeout'])
        self.assertEqual(300, normalized['active_timeout'])
        self.assertEqual(1.24, normalized['tariff_scale'])
        self.assertEqual(['offroad', 'passenger'], normalized['taxi_classes'])
        self.assertEqual(['pickup_van'], normalized['delivery_classes'])
        self.assertEqual({'modvan': 'pickup_van'},
                         normalized['class_overrides'])
        self.assertIs(1, normalized['events_enabled'])
        self.assertEqual(120, normalized['pickup_grace'])
        self.assertEqual(25, normalized['multi_stop_chance'])
        self.assertNotIn('unknown', normalized)
        # Base input is not mutated.
        self.assertEqual(events_api.default_mission_config(), base)

        # Invalid payloads raise ValueError before any file is written.
        for bad in (
                {'offer_timeout': None}, {'offer_timeout': True},
                {'offer_timeout': 1.5}, {'taxi_classes': []},
                {'delivery_classes': 'pickup_van'},
                {'tariff_scale': float('nan')}, {'tariff_scale': float('inf')},
                {'class_overrides': []}, {'events_enabled': '1'},
                {'pickup_grace': 12.5}, None):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    events_api.normalize_mission_config(bad, base=base)
                with self.assertRaises(ValueError):
                    events_api.save_mission_config(bad)
        self.assertFalse(os.path.exists(self.config_path))

        saved = events_api.save_mission_config(payload)
        self.assertTrue(os.path.exists(self.config_path))
        self.assertEqual(normalized, saved)
        self.assertEqual(normalized, events_api.load_mission_config())
        # normalize uses loaded file config when base is omitted.
        partial = events_api.normalize_mission_config({'offer_timeout': 120})
        self.assertEqual(120, partial['offer_timeout'])
        self.assertEqual(300, partial['active_timeout'])
        self.assertEqual(['offroad', 'passenger'], partial['taxi_classes'])

    def test_old_database_migration_creates_mission_presets(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'old.db')
            conn = sqlite3.connect(db)
            try:
                conn.execute(
                    'CREATE TABLE race_presets ('
                    'id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, '
                    'config TEXT NOT NULL, created_at INTEGER NOT NULL, '
                    'updated_at INTEGER NOT NULL, created_by TEXT NOT NULL, '
                    'updated_by TEXT NOT NULL)')
                conn.commit()
            finally:
                conn.close()
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                columns = [row['name'] for row in conn.execute(
                    'PRAGMA table_info(mission_presets)')]
                columns_after_reinit = None
                conn.execute(
                    'INSERT INTO mission_presets(name,config,created_at,'
                    'updated_at,created_by,updated_by) VALUES(?,?,?,?,?,?)',
                    ('Migrated', '{}', 10, 10, 'admin', 'admin'))
            self.assertEqual([
                'id', 'name', 'name_key', 'config', 'created_at', 'updated_at',
                'created_by', 'updated_by',
            ], columns)
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                columns_after_reinit = [row['name'] for row in conn.execute(
                    'PRAGMA table_info(mission_presets)')]
                count = conn.execute(
                    'SELECT COUNT(*) AS n FROM mission_presets').fetchone()['n']
                table_sql = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' "
                    "AND name='mission_presets'").fetchone()['sql']
            self.assertEqual(columns, columns_after_reinit)
            self.assertEqual(1, count)
            self.assertIn('AUTOINCREMENT', table_sql.upper())

    def _insert_raw_preset(self, name, config_text, created_by='mp_operator',
                           key=None, preset_id=None):
        key = name.strip().casefold() if key is None else key
        with p0_core._connect(self.db) as conn:
            if preset_id is None:
                cursor = conn.execute(
                    'INSERT INTO mission_presets(name,name_key,config,created_at,'
                    'updated_at,created_by,updated_by) VALUES(?,?,?,?,?,?,?)',
                    (name, key, config_text, 100, 100, created_by, created_by))
                return cursor.lastrowid
            conn.execute(
                'INSERT INTO mission_presets(id,name,name_key,config,created_at,'
                'updated_at,created_by,updated_by) VALUES(?,?,?,?,?,?,?,?)',
                (preset_id, name, key, config_text, 100, 100,
                 created_by, created_by))
            return preset_id

    def test_autoincrement_ids_not_reused_and_reinit_idempotent(self):
        operator = self._client('mp_operator')
        first = self._save(operator, 'First work', {})
        self.assertEqual(201, first.status_code, first.get_json())
        first_id = first.get_json()['preset']['id']
        self.assertEqual(200, self._delete(operator, first_id).status_code)
        second = self._save(operator, 'Second work', {})
        self.assertEqual(201, second.status_code, second.get_json())
        second_id = second.get_json()['preset']['id']
        self.assertGreater(second_id, first_id)
        p0_core._init_db(self.db)
        p0_core._init_db(self.db)
        third = self._save(operator, 'Third work', {})
        self.assertEqual(201, third.status_code, third.get_json())
        self.assertGreater(third.get_json()['preset']['id'], second_id)
        with p0_core._connect(self.db) as conn:
            table_sql = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' "
                "AND name='mission_presets'").fetchone()['sql']
        self.assertIn('AUTOINCREMENT', table_sql.upper())

    def test_old_mission_presets_migration_adds_autoincrement_and_name_key(self):
        with tempfile.TemporaryDirectory() as temp:
            db = os.path.join(temp, 'legacy.db')
            conn = sqlite3.connect(db)
            try:
                conn.execute(
                    'CREATE TABLE mission_presets ('
                    'id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, '
                    'config TEXT NOT NULL, created_at INTEGER NOT NULL, '
                    'updated_at INTEGER NOT NULL, created_by TEXT NOT NULL, '
                    'updated_by TEXT NOT NULL)')
                rows = [
                    (5, 'Смена', '{"offer_timeout":45}', 10, 11, 'a', 'b'),
                    (6, 'смена', '{"offer_timeout":50}', 12, 13, 'c', 'd'),
                    (9, 'Straße', '{"offer_timeout":60}', 14, 15, 'e', 'f'),
                ]
                conn.executemany(
                    'INSERT INTO mission_presets VALUES (?,?,?,?,?,?,?)', rows)
                conn.commit()
            finally:
                conn.close()
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                table_sql = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='table' "
                    "AND name='mission_presets'").fetchone()['sql']
                columns = [row['name'] for row in conn.execute(
                    'PRAGMA table_info(mission_presets)')]
                rows_after = [dict(row) for row in conn.execute(
                    'SELECT * FROM mission_presets ORDER BY id')]
                index_sql = conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' "
                    "AND name='mission_presets_name_key_idx'").fetchone()
                conn.execute(
                    'INSERT INTO mission_presets(name,name_key,config,created_at,'
                    'updated_at,created_by,updated_by) VALUES(?,?,?,?,?,?,?)',
                    ('New', 'new', '{}', 20, 20, 'a', 'a'))
                new_id = conn.execute(
                    'SELECT id FROM mission_presets WHERE name_key=?',
                    ('new',)).fetchone()['id']
                conn.execute('DELETE FROM mission_presets WHERE id=?', (new_id,))
                conn.execute(
                    'INSERT INTO mission_presets(name,name_key,config,created_at,'
                    'updated_at,created_by,updated_by) VALUES(?,?,?,?,?,?,?)',
                    ('Newer', 'newer', '{}', 21, 21, 'a', 'a'))
                newer_id = conn.execute(
                    'SELECT id FROM mission_presets WHERE name_key=?',
                    ('newer',)).fetchone()['id']
            self.assertIn('AUTOINCREMENT', table_sql.upper())
            self.assertIn('name_key', columns)
            self.assertEqual([5, 6, 9], [row['id'] for row in rows_after])
            self.assertEqual(
                ['{"offer_timeout":45}', '{"offer_timeout":50}',
                 '{"offer_timeout":60}'],
                [row['config'] for row in rows_after])
            self.assertEqual(
                ['смена', 'смена#6', 'strasse'],
                [row['name_key'] for row in rows_after])
            self.assertIsNotNone(index_sql)
            self.assertEqual(10, new_id)
            self.assertEqual(11, newer_id)
            p0_core._init_db(db)
            with p0_core._connect(db) as conn:
                count = conn.execute(
                    'SELECT COUNT(*) AS n FROM mission_presets').fetchone()['n']
            self.assertEqual(4, count)

    def test_unicode_names_unique_casefold(self):
        operator = self._client('mp_operator')
        other = self._client('mp_other')
        response = self._save(operator, 'Смена', {'offer_timeout': 70})
        self.assertEqual(201, response.status_code, response.get_json())
        preset_id = response.get_json()['preset']['id']
        # Another user cannot take the same Unicode name in another case.
        self.assertEqual(409, self._save(other, 'смена', {}).status_code)
        # The owner saving the same name in another case updates in place.
        response = self._save(operator, 'смена', {'offer_timeout': 80})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(preset_id, response.get_json()['preset']['id'])
        self.assertEqual('смена', response.get_json()['preset']['name'])
        self.assertEqual(
            1, len([item for item in self._presets()
                    if not item['builtin']]))
        with p0_core._connect(self.db) as conn:
            stored = conn.execute(
                'SELECT name_key FROM mission_presets WHERE id=?',
                (preset_id,)).fetchone()['name_key']
        self.assertEqual('смена', stored)
        response = self._save(operator, 'Straße', {})
        self.assertEqual(201, response.status_code, response.get_json())
        second_id = response.get_json()['preset']['id']
        self.assertEqual(409, self._save(other, 'STRASSE', {}).status_code)
        response = self._save(operator, 'STRASSE', {'offer_timeout': 90})
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(second_id, response.get_json()['preset']['id'])
        # Explicit id rename must respect folded uniqueness.
        self.assertEqual(409, self._save(
            operator, 'СМЕНА', {}, id=second_id).status_code)
        # Built-in Cyrillic names are reserved case-insensitively.
        self.assertEqual(409, self._save(
            operator, 'БЫСТРАЯ СМЕНА', {}).status_code)

    def test_invalid_user_configs_are_flagged_and_apply_returns_422(self):
        operator = self._client('mp_operator')
        admin = self._client('mp_admin')
        broken_id = self._insert_raw_preset(
            'Broken JSON', '{not valid json', created_by='mp_operator')
        bad_tariff_id = self._insert_raw_preset(
            'Bad tariff', json.dumps({'tariff_scale': 'not-a-number'}),
            created_by='mp_operator')
        valid = self._save(operator, 'Valid work', {'offer_timeout': 65})
        self.assertEqual(201, valid.status_code, valid.get_json())
        presets = {item['name']: item for item in self._presets(admin)
                   if not item['builtin']}
        broken = presets['Broken JSON']
        self.assertIs(True, broken['invalid'])
        self.assertEqual({}, broken['config'])
        self.assertEqual('', broken['summary'])
        self.assertEqual('', broken['summary_en'])
        self.assertTrue(broken['can_edit'])
        self.assertTrue(broken['can_delete'])
        bad_tariff = presets['Bad tariff']
        self.assertIs(True, bad_tariff['invalid'])
        self.assertEqual({}, bad_tariff['config'])
        valid_item = presets['Valid work']
        self.assertIs(False, valid_item['invalid'])
        self.assertEqual(65, valid_item['config']['offer_timeout'])
        self.assertTrue(valid_item['summary'])
        # Applying an invalid preset returns 422 and leaves the file untouched.
        events_api.save_mission_config({'offer_timeout': 77})
        with open(self.config_path, 'rb') as handle:
            before = handle.read()
        for preset_id in (broken_id, bad_tariff_id):
            response = self._apply(operator, preset_id)
            self.assertEqual(422, response.status_code, response.get_json())
            self.assertEqual('Preset config is invalid',
                             response.get_json()['error'])
            with open(self.config_path, 'rb') as handle:
                self.assertEqual(before, handle.read())
        self.assertEqual([], self._audit('mission.preset.apply'))

    def test_apply_audit_failure_before_write_keeps_file(self):
        admin = self._client('mp_admin')
        events_api.save_mission_config({'offer_timeout': 77})
        with open(self.config_path, 'rb') as handle:
            before = handle.read()
        with mock.patch.object(
                p0_core, '_audit', side_effect=RuntimeError('db down')), \
                mock.patch.object(
                    events_api, 'save_mission_config',
                    wraps=events_api.save_mission_config) as save_mock:
            response = self._apply(admin, 'builtin:quick')
        self.assertEqual(500, response.status_code, response.get_json())
        self.assertFalse(save_mock.called)
        with open(self.config_path, 'rb') as handle:
            self.assertEqual(before, handle.read())

    def test_apply_post_write_audit_failure_still_returns_200(self):
        admin = self._client('mp_admin')
        with mock.patch.object(
                p0_core, '_audit',
                side_effect=[None, RuntimeError('post audit failed')]) as audit:
            response = self._apply(admin, 'builtin:quick')
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(2, audit.call_count)
        self.assertTrue(os.path.isfile(self.config_path))
        self.assertEqual(
            45, events_api.load_mission_config()['offer_timeout'])

    def test_apply_preset_preserves_manual_bus_lines(self):
        admin = self._client('mp_admin')
        with open(self.config_path, 'w', encoding='utf-8') as handle:
            handle.write('offer_timeout=90\n'
                         'bus_base=333\n'
                         'bus_classes=bus,pickup_van\n'
                         'bus_occupancy_bonus=25\n')
        response = self._apply(admin, 'builtin:quick')
        self.assertEqual(200, response.status_code, response.get_json())
        self.assertEqual(45, response.get_json()['config']['offer_timeout'])
        with open(self.config_path, encoding='utf-8') as handle:
            text = handle.read()
        lines = text.splitlines()
        self.assertIn('offer_timeout=45', lines)
        self.assertEqual(1, lines.count('bus_base=333'))
        self.assertEqual(1, lines.count('bus_classes=bus,pickup_van'))
        self.assertEqual(1, lines.count('bus_occupancy_bonus=25'))
        self.assertNotIn('bus_', json.dumps(response.get_json()['config']))

        response = self._apply(admin, 'builtin:quick')
        self.assertEqual(200, response.status_code, response.get_json())
        with open(self.config_path, encoding='utf-8') as handle:
            lines = handle.read().splitlines()
        self.assertEqual(1, lines.count('bus_base=333'))
        self.assertEqual(1, lines.count('bus_classes=bus,pickup_van'))
        self.assertEqual(1, lines.count('bus_occupancy_bonus=25'))

    def test_preset_id_bounds_return_404_or_400_without_500(self):
        admin = self._client('mp_admin')
        operator = self._client('mp_operator')
        max_id = 9223372036854775807
        for bad in (str(max_id + 1), '-1', '0',
                    '9' * 30, 'not-a-number'):
            self.assertEqual(404, self._apply(admin, bad).status_code, bad)
            self.assertEqual(404, self._delete(admin, bad).status_code, bad)
        self.assertEqual(404, self._apply(admin, str(max_id)).status_code)
        self.assertEqual(404, self._delete(admin, str(max_id)).status_code)
        for bad_id in (max_id + 1, str(max_id + 1),
                       -max_id - 1, '-' + str(max_id + 1)):
            response = self._save(operator, 'Bad bound', {}, id=bad_id)
            self.assertEqual(400, response.status_code, response.get_json())
        self.assertEqual(404, self._save(
            operator, 'Unused max', {}, id=max_id).status_code)

    def test_viewer_owner_flags_false_operator_admin_rules(self):
        operator = self._client('mp_operator')
        admin = self._client('mp_admin')
        response = self._save(operator, 'Owned work', {})
        self.assertEqual(201, response.status_code, response.get_json())
        preset_id = response.get_json()['preset']['id']
        with p0_core._connect(self.db) as conn:
            conn.execute(
                "UPDATE settings SET value='viewer' WHERE key='role:mp_operator'")
        try:
            demoted = self._client('mp_operator')
            item = [entry for entry in self._presets(demoted)
                    if entry.get('id') == preset_id][0]
            self.assertIs(False, item['can_edit'])
            self.assertIs(False, item['can_delete'])
            admin_item = [entry for entry in self._presets(admin)
                          if entry.get('id') == preset_id][0]
            self.assertIs(True, admin_item['can_edit'])
            self.assertIs(True, admin_item['can_delete'])
        finally:
            with p0_core._connect(self.db) as conn:
                conn.execute(
                    "UPDATE settings SET value='operator' "
                    "WHERE key='role:mp_operator'")


if __name__ == '__main__':
    unittest.main()
