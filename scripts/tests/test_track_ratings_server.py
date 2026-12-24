"""Server track ratings: post-race vote lifecycle and weighted library selection."""

import importlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'track_ratings_server_harness.lua'
PLUGIN = ROOT / 'plugins' / 'server' / 'KunetskaEvents'


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class TrackRatingsServerHarnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime = _runtime()
        if runtime is None:
            raise unittest.SkipTest('lupa with Lua 5.3 or 5.4 is required')
        temp = tempfile.mkdtemp(prefix='ke-track-ratings-server-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        runtime_dir = plugin / 'runtime'
        (runtime_dir / 'tracks').mkdir(parents=True)
        (runtime_dir / 'track_pending').mkdir(parents=True)
        shutil.copy(PLUGIN / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text(
            '0.00|0.00|0.00|15.0|Test Finish\n', encoding='utf-8')
        (plugin / 'active_pool.txt').write_text(
            'covet|Ibishu Covet|base_a\n', encoding='utf-8')
        (plugin / 'settings.txt').write_text(
            'language=ru\nallow_repair=0\nrepair_mode=disq\nrace_format=sprint\n'
            'ring_laps=3\nrandom_start=0\nready_check_enabled=0\n'
            'countdown_sec=3\nfinish_timeout=30\ncheckpoints_enabled=0\n'
            'dnf_broken=0\npowerup_mode=off\nbalance_enabled=0\nfinish_radius=15\n',
            encoding='utf-8')
        previous = os.getcwd()
        try:
            os.chdir(temp)
            if os.name == 'nt':
                runtime.execute('os.execute = function() return true end')
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            globals_ = runtime.globals()
            cls.text = str(globals_.results_text)
            cls.failures = int(globals_.results_fail)
            cls.prints = str(globals_.prints_text)
            cls.votes1 = str(globals_.votes_scenario1)
            cls.votes_timeout = str(globals_.votes_scenario_timeout)
            cls.votes_heat_library = str(globals_.votes_heat_library)
            cls.votes_heat_submit = str(globals_.votes_heat_submit)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)

    def _passes(self, *names):
        for name in names:
            self.assertIn('PASS ' + name, self.text)
        self.assertEqual(0, self.failures, self.text + '\n--- prints ---\n' + self.prints)
        self.assertNotIn('FAIL', self.text)

    def test_vote_lifecycle(self):
        self._passes(
            'vote_event_registered',
            'vote_library_forced_show_after_stop',
            'vote_invalid_foreign_wrong_race_ignored',
            'vote_accept_writes_json_and_hide',
            'vote_duplicate_ignored',
            'vote_skip_zero_accepted',
            'vote_expiry_hides_and_late_ignored',
            'vote_new_start_hides_previous',
            'vote_manual_stop_no_show',
            'vote_timeout_end_shows_including_dq',
        )

    def test_vote_excluded_modes(self):
        self._passes(
            'vote_generate_no_forced_no_show',
            'vote_generate_forced_shows',
            'vote_derby_no_show',
            'vote_duel_no_show',
            'vote_roll_hides_active_and_no_show',
        )

    def test_heat_final_voting(self):
        self._passes(
            'heat_stage_no_vote_show',
            'heat_final_library_show_finalists_only',
            'heat_final_library_vote_json',
            'heat_final_single_shows',
            'heat_final_submit_launch_and_pending',
            'heat_final_submit_ref_preserved',
        )

    def test_rating_selection(self):
        self._passes(
            'rating_missing_sidecar_old_order',
            'rating_old_favorite_recent_priority',
            'rating_header_mismatch_old_order',
            'rating_empty_sidecar_old_order',
            'rating_parse_valid_rows',
            'rating_window_only_oldest',
            'rating_weight_bias',
            'rating_favorite_priority',
            'rating_needlen_skips_invalid',
        )

    def test_vote_json_lines(self):
        lines = [json.loads(line) for line in self.votes1.splitlines() if line.strip()]
        self.assertEqual(2, len(lines))
        first = lines[0]
        self.assertEqual(
            {'race_id', 'vote_ref_race_id', 'track_id', 'pid', 'name',
             'vote', 'map_path', 'created'},
            set(first.keys()))
        self.assertEqual('Pla"yer0\\q', first['name'])
        self.assertEqual(10, first['track_id'])
        self.assertEqual(0, first['pid'])
        self.assertEqual(-1, first['vote'])
        self.assertEqual('/levels/utah/info.json', first['map_path'])
        self.assertEqual(first['race_id'], first['vote_ref_race_id'])
        self.assertIsInstance(first['created'], int)
        second = lines[1]
        self.assertEqual(2, second['pid'])
        self.assertEqual('Player2', second['name'])
        self.assertEqual(0, second['vote'])
        self.assertEqual(first['race_id'], second['race_id'])

        timeout = [json.loads(line) for line in self.votes_timeout.splitlines() if line.strip()]
        self.assertEqual(1, len(timeout))
        self.assertEqual(1, timeout[0]['pid'])
        self.assertEqual(-1, timeout[0]['vote'])
        self.assertEqual(10, timeout[0]['track_id'])

    def test_heat_final_vote_json_lines(self):
        library = [json.loads(line) for line in self.votes_heat_library.splitlines() if line.strip()]
        self.assertEqual(1, len(library))
        self.assertEqual(30, library[0]['track_id'])
        self.assertEqual(library[0]['race_id'], library[0]['vote_ref_race_id'])
        self.assertEqual(1, library[0]['vote'])

        submitted = [json.loads(line) for line in self.votes_heat_submit.splitlines() if line.strip()]
        self.assertEqual(1, len(submitted))
        self.assertEqual(0, submitted[0]['track_id'])
        self.assertEqual(0, submitted[0]['pid'])
        self.assertEqual(1, submitted[0]['vote'])
        self.assertNotEqual(submitted[0]['race_id'], submitted[0]['vote_ref_race_id'])
        self.assertTrue(submitted[0]['race_id'])
        self.assertTrue(submitted[0]['vote_ref_race_id'])


if __name__ == '__main__':
    unittest.main()
