import importlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HARNESS = ROOT / 'scripts' / 'tests' / 'lua' / 'ability_server_harness.lua'

REQUIRED_PASSES = (
    'ability_events_registered',
    'state_req_off_idle',
    'use_idle_ignored',
    'race_enters_countdown',
    'state_req_off_countdown',
    'use_unavailable_countdown',
    'race_reaches_racing',
    'go_sends_roster_to_participants',
    'state_req_off_non_participant',
    'use_foreign_pid_silent',
    'invalid_slots_ignored',
    'nitro_success_effect_and_cooldown',
    'nitro_immediate_repeat_denied_cooldown',
    'roster_shows_nitro_remaining',
    'nitro_usable_after_cooldown',
    'shield_success_effect_and_cooldown',
    'shield_blocks_freeze_target',
    'shield_block_keeps_cooldown_free',
    'shield_blocks_misfire_debuff',
    'shield_blocks_keep_misfire_cooldown_free',
    'leader_targets_second_place_freeze',
    'nonleader_targets_leader_misfire',
    'passenger_trampoline_self_effect',
    'pickup_fuel_leak_targets_leader',
    'ability_cooldowns_independent',
    'target_cooldown_denied',
    'target_cooldown_remaining_after_denial',
    'class_roster_passenger',
    'class_roster_pickup_van',
    'class_roster_truck',
    'truck_out_of_roster_slot_ignored',
    'class_roster_bus',
    'class_roster_offroad',
    'class_roster_other',
    'vehicle_classes_missing_fallback_other',
    'vehicle_classes_unknown_fallback_other',
    'offroad_flat_tire_payload',
    'no_target_denied_without_cooldown',
    'no_target_roster_unchanged',
    'finished_player_finishes',
    'finished_player_cannot_use',
    'finished_player_not_targetable',
    'finished_target_no_cooldown',
    'disqualified_player_cannot_use',
    'disqualified_player_not_targetable',
    'random_target_first_candidate',
    'random_target_can_pick_other_active',
    'derby_mid_race_mode_switch_deferred',
    'derby_ability_allowed_after_deferred_switch',
    'deferred_mode_applies_after_race',
    'drag_disables_abilities',
    'lobby_powerup_mode_off',
    'powerup_mode_off_disables_abilities',
    'lobby_powerup_mode_arcade',
    'powerup_mode_spheres_disables_abilities',
    'lobby_powerup_mode_abilities',
    'powerup_mode_abilities_enables',
    'new_powerup_mode_enabled',
    'settings_powerup_off_disables',
    'stop_sends_off_to_participants',
    'new_race_resets_cooldowns',
    'finish_sends_off_to_participants',
    'english_ability_broadcast',
)


def _runtime():
    for name in ('lua53', 'lua54'):
        try:
            module = importlib.import_module('lupa.' + name)
            return module.LuaRuntime(unpack_returned_tuples=True)
        except Exception:
            continue
    return None


class AbilityServerLuaTests(unittest.TestCase):
    def test_ability_protocol(self):
        runtime = _runtime()
        if runtime is None:
            self.skipTest('lupa with Lua 5.3 or 5.4 is required')

        temp = tempfile.mkdtemp(prefix='ke-ability-')
        plugin = Path(temp) / 'Resources' / 'Server' / 'KunetskaEvents'
        (plugin / 'runtime').mkdir(parents=True)
        shutil.copy(ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua', plugin / 'main.lua')
        (plugin / 'admins.txt').write_text('111111\n', encoding='utf-8')
        (plugin / 'radars.txt').write_text('1|Test camera|0|0|0|15|0|\n', encoding='utf-8')
        (plugin / 'finish_point.txt').write_text('0.00|0.00|0.00|15.0|test\n', encoding='utf-8')
        # random_start is consulted by startRace before launchRaceWithStart
        # calls loadSettings(), so the initial file must pin it to 0 as well.
        (plugin / 'settings.txt').write_text(
            'language=ru\nrandom_start=0\nready_check_enabled=0\n'
            'countdown_sec=3\nfinish_radius=15\npowerup_mode=arcade\n',
            encoding='utf-8',
        )

        previous = os.getcwd()
        try:
            os.chdir(temp)
            if os.name == 'nt':
                runtime.execute('os.execute = function() return true end')
            runtime.execute(HARNESS.read_text(encoding='utf-8'))
            text = str(runtime.globals().results_text)
            failures = int(runtime.globals().results_fail)
            for name in REQUIRED_PASSES:
                self.assertIn('PASS ' + name, text)
            self.assertGreaterEqual(text.count('PASS '), len(REQUIRED_PASSES), text)
            self.assertEqual(0, failures, text)
            self.assertNotIn('FAIL', text)
        finally:
            os.chdir(previous)
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
