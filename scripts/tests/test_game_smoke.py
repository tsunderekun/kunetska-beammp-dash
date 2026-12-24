"""Tests for scripts/game_smoke.py (no Windows game or SSH needed)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import game_smoke


class FixtureTests(unittest.TestCase):
    def test_fixture_settings_are_global_and_smoke_safe(self):
        text = game_smoke.FIXTURE_SETTINGS
        self.assertIn("race_format=sprint\n", text)
        self.assertIn("checkpoints_enabled=1\n", text)
        self.assertIn("repair_mode=allow\n", text)
        self.assertIn("cut_mode=off\n", text)
        self.assertIn("cut_limit=0\n", text)
        self.assertIn("countdown_sec=5\n", text)
        self.assertIn("powerup_mode=off\n", text)
        self.assertIn("tracks_mode=generate\n", text)
        self.assertIn("covet|Ibishu Covet|race", game_smoke.FIXTURE_ACTIVE_POOL)
        self.assertEqual(7, len(game_smoke.FIXTURE_MODULES_RUNTIME.splitlines()))

    def test_server_config_requires_key_and_formats_toml(self):
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.render_server_config("  ")
        text = game_smoke.render_server_config('key-"quoted"', port=30999,
                                               map_path="/levels/west_coast_usa/info.json")
        self.assertIn('Name = "Kunetska Smoke Test"', text)
        self.assertIn("Port = 30999", text)
        self.assertIn('Map = "/levels/west_coast_usa/info.json"', text)
        self.assertIn('AuthKey = "key-\\"quoted\\""', text)
        self.assertIn("Private = true", text)

    def test_build_client_zip_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            archive = game_smoke.build_client_zip(Path(directory) / "KunetskaEvents.zip")
            import zipfile
            with zipfile.ZipFile(archive) as zf:
                names = set(zf.namelist())
        self.assertIn("lua/ge/extensions/kunetskaEvents.lua", names)
        self.assertIn("ui/modules/apps/KunetskaLeaderboard/app.vue", names)
        self.assertIn("settings/inputmaps/keyboard_kunetska.diff", names)
        self.assertFalse(any(name.endswith(".wav") and "music" in name for name in names))

    def test_read_user_folder_from_ini(self):
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory)
            beamng = local / "BeamNG"
            beamng.mkdir()
            (beamng / "BeamNG.drive.ini").write_text(
                "version = 0.41.0.0\nuserFolder = " + str(local / "USER") + "\n",
                encoding="utf-8")
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local)}):
                self.assertEqual(local / "USER", game_smoke.read_beamng_user_folder())
            (local / "USER" / "current").mkdir(parents=True)
            self.assertEqual(local / "USER" / "current",
                             game_smoke.resolve_user_current(local / "USER"))

    def test_lua_teleport_snippets_use_safe_teleport(self):
        before = game_smoke.lua_cp_teleport(3, True)
        after = game_smoke.lua_cp_teleport(3, False)
        self.assertIn("E._cpMeta[3]", before)
        self.assertIn("spawn.safeTeleport", before)
        self.assertIn("quatFromDir", before)
        self.assertIn("m.pos - m.dir*8", before)
        self.assertIn("_resetAfterTeleport(3)", before)
        self.assertIn("m.pos + m.dir*3", after)
        self.assertNotIn("_resetAfterTeleport", after)
        finish = game_smoke.LUA_FINISH_TELEPORT
        self.assertIn("rp.route[#rp.route].pos", finish)
        self.assertIn("finishNormal", finish)
        self.assertIn("spawn.safeTeleport", finish)

    def test_source_has_no_private_host_or_key(self):
        source = (game_smoke.ROOT / "scripts" / "game_smoke.py").read_text(encoding="utf-8")
        self.assertNotIn("192.168.", source)
        self.assertNotIn("8bd7c173", source)
        self.assertNotIn("ladmin@", source)
        self.assertEqual(game_smoke.AUTH_KEY_ENV, "KUNETSKA_SMOKE_AUTH_KEY")


def make_events(race_id="smoke-1", **overrides):
    finish = {
        "race_id": race_id, "pid": 0, "name": "tester", "place": 1,
        "time": 12.5, "penalty_sec": 0, "score": 11, "cp_progress": 2,
        "cp_total": 2, "dnf": False, "disq": False,
    }
    finish.update(overrides.pop("finish", {}))
    events = [
        {"ts": 1, "type": "race_start", "data": {
            "race_id": race_id, "mode": "race", "format": "sprint",
            "track": "random road (~972m)", "participants": [{"pid": 0, "name": "tester"}],
        }},
        {"ts": 2, "type": "race_finish", "data": finish},
        {"ts": 2, "type": "race_end", "data": {
            "race_id": race_id, "reason": "all_finished", "track": "random road (~972m)",
            "results": [finish],
        }},
    ]
    events.extend(overrides.pop("extra", []))
    return events


class ValidationTests(unittest.TestCase):
    def test_valid_result(self):
        report = game_smoke.validate_smoke_result(
            "smoke-1", make_events(), 2, [1, 2])
        self.assertEqual("smoke-1", report["race_id"])
        self.assertEqual(2, report["cp_total"])
        self.assertEqual(1, report["place"])
        self.assertEqual("all_finished", report["reason"])
        self.assertEqual([1, 2], report["observed_progress"])

    def test_rejects_missing_finish_and_end(self):
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result("other", make_events(), 2, [1, 2])
        events = [e for e in make_events() if e["type"] != "race_end"]
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result("smoke-1", events, 2, [1, 2])

    def test_rejects_bad_progress_and_dq(self):
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result("smoke-1", make_events(), 2, [1])
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result(
                "smoke-1", make_events(finish={"cp_progress": 1}), 2, [1, 2])
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result(
                "smoke-1", make_events(finish={"disq": True}), 2, [1, 2])
        dq = {"ts": 3, "type": "incident", "data": {
            "race_id": "smoke-1", "kind": "dq", "detail": "cut limit exceeded"}}
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result(
                "smoke-1", make_events(extra=[dq]), 2, [1, 2])
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result(
                "smoke-1", make_events(finish={"place": None}), 2, [1, 2])


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(0.0, float(seconds))


class FakeServer:
    def __init__(self):
        self.phase = "finished"
        self.race_id = "smoke-1"
        self.cp_total = 2
        self.cp_progress = 0
        self.disq = False
        self.event_log = [{"ts": 0, "type": "race_start", "data": {"race_id": "old-race"}}]
        self.commands = []

    def append_cmd(self, line):
        self.commands.append(line)
        if line == "START_RACE|1|15|1":
            self.phase = "racing"
            self.event_log.append({"ts": 1, "type": "race_start", "data": {
                "race_id": self.race_id, "format": "sprint", "track": "test track"}})

    def state(self):
        return {
            "phase": self.phase,
            "participants": [{
                "pid": 0, "cp_progress": self.cp_progress,
                "cp_total": self.cp_total, "disq": self.disq,
            }],
        }

    def events(self):
        return list(self.event_log)

    def finish(self):
        self.phase = "finished"
        data = {
            "race_id": self.race_id, "pid": 0, "name": "tester", "place": 1,
            "time": 10.0, "penalty_sec": 0, "score": 11,
            "cp_progress": self.cp_progress, "cp_total": self.cp_total,
            "dnf": False, "disq": False,
        }
        self.event_log.append({"ts": 2, "type": "race_finish", "data": data})
        self.event_log.append({"ts": 2, "type": "race_end", "data": {
            "race_id": self.race_id, "reason": "all_finished", "results": [data]}})


class FakeGame:
    def __init__(self, server):
        self.server = server
        self.ready = False
        self.closed = False

    def ensure_ready(self):
        self.ready = True

    def lua(self, code, timeout=2.0):
        import re
        if code == game_smoke.LUA_COUNT_META:
            return str(self.server.cp_total)
        if code == game_smoke.LUA_FINISH_TELEPORT:
            self.server.finish()
            return "true"
        match = re.search(r"E\._cpMeta\[(\d+)\]", code)
        if match and "m.pos + m.dir*3" in code:
            self.server.cp_progress = max(self.server.cp_progress, int(match.group(1)))
        return "true"

    def close(self):
        self.closed = True


class RunSmokeTests(unittest.TestCase):
    def test_run_smoke_success(self):
        clk = FakeClock()
        server = FakeServer()
        game = FakeGame(server)
        report = game_smoke.run_smoke(
            server, game, timeout=5, cp_delay=0.05, cp_timeout=1,
            finish_timeout=1, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertTrue(game.ready)
        self.assertEqual("smoke-1", report["race_id"])
        self.assertEqual([1, 2], report["observed_progress"])
        self.assertEqual(["START_RACE|1|15|1"], server.commands)
        self.assertEqual(2, server.cp_progress)

    def test_run_smoke_fails_on_timeout(self):
        clk = FakeClock()
        server = FakeServer()
        game = FakeGame(server)
        game.lua = lambda code, timeout=2.0: (
            str(server.cp_total) if code == game_smoke.LUA_COUNT_META else "true")
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.run_smoke(
                server, game, timeout=2, cp_delay=0.05, cp_timeout=0.5,
                finish_timeout=0.5, clock=clk.clock, sleep=clk.sleep, poll=0.1)


class CliTests(unittest.TestCase):
    def test_report_format(self):
        report = {
            "race_id": "smoke-1", "format": "sprint", "track": "track name",
            "cp_total": 2, "observed_progress": [1, 2], "place": 1,
            "time": 12.5, "penalty_sec": 0, "score": 11,
            "reason": "all_finished",
        }
        text = game_smoke.format_report(report)
        self.assertTrue(text.startswith("GAME SMOKE PASS\n"))
        self.assertIn("race_id: smoke-1  format: sprint  track: track name", text)
        self.assertIn("checkpoints: 2/2 passed  place: 1  time: 12.5s", text)
        self.assertIn("end: all_finished", text)

    def test_defaults_never_target_live_port(self):
        args = game_smoke.parse_args(["--ssh", "user@example"])
        self.assertEqual(game_smoke.PORT_DEFAULT, args.port)
        self.assertEqual(30815, args.port)
        self.assertEqual(game_smoke.REMOTE_DIR_DEFAULT, args.remote_dir)
        self.assertFalse(args.setup_server)

    def test_ssh_requires_target(self):
        with self.assertRaises(SystemExit):
            game_smoke.parse_args([])


if __name__ == "__main__":
    unittest.main()
