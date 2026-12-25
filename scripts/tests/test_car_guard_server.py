"""Static guards for the server car selection lifecycle and built-in events."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAIN_LUA = ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'main.lua'


def _dispatcher_body(lines):
    """Return (start, end) 1-based line range of KE.clearCarSelection."""
    start = None
    for index, line in enumerate(lines, 1):
        if line.startswith('KE.clearCarSelection = function'):
            start = index
            break
    if start is None:
        return None
    for index in range(start + 1, len(lines) + 1):
        if lines[index - 1].strip() == 'end':
            return start, index
    return None


class CarSelectionCleanupStaticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = MAIN_LUA.read_text(encoding='utf-8')
        cls.lines = cls.source.splitlines()

    def test_no_direct_car_pick_clear_outside_dispatcher(self):
        dispatcher = _dispatcher_body(self.lines)
        self.assertIsNotNone(dispatcher, 'KE.clearCarSelection is missing')
        start, end = dispatcher
        offenders = []
        for index, line in enumerate(self.lines, 1):
            if 'KE.carPick.clear(' not in line:
                continue
            if 'KE.carPick.clear = function' in line:
                continue
            if start <= index <= end:
                continue
            window = '\n'.join(self.lines[max(0, index - 4):index])
            if 'KE.clearCarSelection' not in window:
                offenders.append((index, line.strip()))
        self.assertEqual([], offenders,
                         'cleanup point calls only KE.carPick.clear without KE.clearCarSelection')

    def test_clear_car_selection_clears_both_overlays(self):
        dispatcher = _dispatcher_body(self.lines)
        start, end = dispatcher
        body = '\n'.join(self.lines[start - 1:end])
        self.assertIn('KE.carVote.clear(hide)', body)
        self.assertIn('KE.carPick.clear(hide, keepCars)', body)

        vote_clear = re.search(
            r'KE\.carVote\.clear = function\(hide\)(.*?)\nend', self.source, re.S)
        self.assertIsNotNone(vote_clear, 'KE.carVote.clear is missing')
        self.assertIn('KE.carVote.hideAll()', vote_clear.group(1))
        self.assertIn('state.car_vote = nil', vote_clear.group(1))

        pick_clear = re.search(
            r'KE\.carPick\.clear = function\(hide, keepCars\)(.*?)\nend', self.source, re.S)
        self.assertIsNotNone(pick_clear, 'KE.carPick.clear is missing')
        self.assertIn('MP.TriggerClientEvent(pid, "ke_car_pick", "hide")',
                      pick_clear.group(1))
        self.assertIn('state.car_pick = nil', pick_clear.group(1))

    def test_builtin_event_guards_reject_forged_argument_shape(self):
        join = re.search(r'function ke_onPlayerJoin\(playerID, \.\.\.\)(.*?)\n    local joinName',
                         self.source, re.S)
        self.assertIsNotNone(join, 'ke_onPlayerJoin guard is missing')
        self.assertIn('select("#", ...) > 0', join.group(1))
        self.assertIn('MP.GetPlayers()', join.group(1))

        disconnect = re.search(
            r'function ke_onPlayerDisconnect\(playerID, \.\.\.\)(.*?)\n    KE\.moderation',
            self.source, re.S)
        self.assertIsNotNone(disconnect, 'ke_onPlayerDisconnect guard is missing')
        self.assertIn('select("#", ...) > 0', disconnect.group(1))

        console = re.search(
            r'function ke_onConsoleInput\(cmd, \.\.\.\)(.*?)\n    local low',
            self.source, re.S)
        self.assertIsNotNone(console, 'ke_onConsoleInput guard is missing')
        self.assertIn('select("#", ...) > 0', console.group(1))
        self.assertIn('type(cmd) ~= "string"', console.group(1))

        for name in ('ke_onVehicleEdited', 'ke_onVehicleReset'):
            match = re.search(
                rf'function {name}\(playerID, vehID, data\)(.*?)\n    if not isRaceCarEvent',
                self.source, re.S)
            self.assertIsNotNone(match, f'{name} guard is missing')
            self.assertIn('type(data) ~= "string"', match.group(1))


if __name__ == '__main__':
    unittest.main()
