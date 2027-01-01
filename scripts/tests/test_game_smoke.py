"""Tests for scripts/game_smoke.py (no Windows game or SSH needed)."""
import json
import os
import subprocess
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

    def test_fixture_settings_follow_format(self):
        for fmt in ("sprint", "rally", "ring", "heat_final"):
            with self.subTest(fmt=fmt):
                text = game_smoke.render_fixture_settings(fmt)
                self.assertIn(f"race_format={fmt}\n", text)
                self.assertIn("checkpoints_enabled=1\n", text)
        for fmt in ("drag", "derby"):
            with self.subTest(fmt=fmt):
                text = game_smoke.render_fixture_settings(fmt)
                self.assertIn(f"race_format={fmt}\n", text)
                self.assertIn("checkpoints_enabled=0\n", text)
        ring = game_smoke.render_fixture_settings("ring", ring_laps=5)
        self.assertIn("ring_laps=5\n", ring)
        self.assertIn("repair_mode=allow\n", ring)
        self.assertIn("cut_mode=off\n", ring)
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.render_fixture_settings("nascar")
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.render_fixture_settings("ring", ring_laps=6)
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.render_fixture_settings("ring", ring_laps=1)

    def test_ssh_fixture_writer_uses_selected_format(self):
        import subprocess

        class RecordingServer(game_smoke.SshServer):
            def __init__(self):
                super().__init__("user@example")
                self.writes = {}

            def run(self, body, check=True):
                return subprocess.CompletedProcess(["ssh"], 0, b"", b"")

            def write_text(self, relative, text):
                self.writes[relative] = text

        server = RecordingServer()
        server.write_fixture_files("drag", ring_laps=4)
        settings = server.writes["Resources/Server/KunetskaEvents/settings.txt"]
        self.assertIn("race_format=drag\n", settings)
        self.assertIn("checkpoints_enabled=0\n", settings)
        self.assertIn("ring_laps=4\n", settings)
        self.assertEqual(
            game_smoke.FIXTURE_ACTIVE_POOL,
            server.writes["Resources/Server/KunetskaEvents/active_pool.txt"],
        )
        self.assertEqual(
            game_smoke.FIXTURE_MODULES_RUNTIME,
            server.writes["Resources/Server/KunetskaEvents/modules.runtime"],
        )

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
        import zipfile
        modules_path = Path(game_smoke.ROOT) / "plugins/server/KunetskaEvents/modules.json"
        bundle_version = json.loads(modules_path.read_text(encoding="utf-8"))["bundle_version"]
        with tempfile.TemporaryDirectory() as directory:
            archive = game_smoke.build_client_zip(Path(directory) / "KunetskaEvents.zip")
            with zipfile.ZipFile(archive) as zf:
                names = set(zf.namelist())
                metadata = json.loads(zf.read("info.json").decode("utf-8"))
        self.assertEqual(metadata, {"name": "KunetskaEvents", "version": bundle_version})
        self.assertIn("info.json", names)
        self.assertIn("lua/ge/extensions/kunetskaEvents.lua", names)
        self.assertIn("ui/modules/apps/KunetskaLeaderboard/app.vue", names)
        self.assertIn("settings/inputmaps/keyboard_kunetska.diff", names)
        self.assertFalse(any(name.endswith(".wav") and "music" in name for name in names))
        self.assertFalse(
            (Path(game_smoke.ROOT) / "plugins/client/KunetskaEvents/info.json").exists())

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
        self.assertIn("rp.route.finishPos", finish)
        self.assertIn("E._preparedFinish", finish)
        self.assertIn("finishNormal", finish)
        self.assertIn("spawn.safeTeleport", finish)
        self.assertIn("_preparedFinish", finish)
        self.assertIn("_preparedFinish", game_smoke.LUA_ROUTE_READY)
        self.assertIn("return 'ready'", game_smoke.LUA_ROUTE_READY)
        self.assertIn("_ringCooldown", game_smoke.LUA_RING_COOLDOWN)

    def test_source_has_no_private_host_or_key(self):
        source = (game_smoke.ROOT / "scripts" / "game_smoke.py").read_text(encoding="utf-8")
        self.assertNotIn("192.168.", source)
        self.assertNotIn("8bd7c173", source)
        self.assertNotIn("ladmin@", source)
        self.assertEqual(game_smoke.AUTH_KEY_ENV, "KUNETSKA_SMOKE_AUTH_KEY")


class SshServerTests(unittest.TestCase):
    @staticmethod
    def _server_with_result(returncode, stdout=b"", stderr=b""):
        server = game_smoke.SshServer("user@example")
        calls = {}

        def fake_run(body, check=True, timeout=None):
            calls["body"] = body
            calls["check"] = check
            calls["timeout"] = timeout
            return subprocess.CompletedProcess(["ssh"], returncode, stdout, stderr)

        server.run = fake_run
        return server, calls

    def test_events_missing_journal_is_empty(self):
        server, calls = self._server_with_result(44)
        self.assertEqual([], server.events())
        self.assertIn("events.ndjson", calls["body"])
        self.assertIn("exit 44", calls["body"])
        self.assertFalse(calls["check"])

    def test_events_read_error_raises_instead_of_empty(self):
        server, _ = self._server_with_result(255, stderr=b"ssh: connection refused")
        with self.assertRaises(game_smoke.SmokeError) as ctx:
            server.events()
        self.assertIn("events.ndjson", str(ctx.exception))
        self.assertIn("connection refused", str(ctx.exception))

    def test_events_parses_lines_and_skips_garbage(self):
        blob = (b'{"ts":1,"type":"a","data":{}}\n'
                b'not-json\n'
                b'\n'
                b'{"ts":2,"type":"b","data":{}}\n')
        server, _ = self._server_with_result(0, stdout=blob)
        self.assertEqual(["a", "b"], [e["type"] for e in server.events()])

    def test_run_passes_timeout_and_converts_timeout_to_smoke_error(self):
        server = game_smoke.SshServer("user@example", ssh_timeout=7)
        with mock.patch.object(
            game_smoke.subprocess, "run",
            side_effect=subprocess.TimeoutExpired(["ssh"], 7),
        ) as run_mock:
            with self.assertRaises(game_smoke.SmokeError) as ctx:
                server.run("echo ok")
        self.assertEqual(7, run_mock.call_args.kwargs["timeout"])
        self.assertIn("timed out", str(ctx.exception))
        self.assertIn("7", str(ctx.exception))

    def test_write_uses_longer_write_timeout(self):
        server = game_smoke.SshServer("user@example", ssh_timeout=5, write_timeout=90)
        with mock.patch.object(
            game_smoke.subprocess, "run",
            return_value=subprocess.CompletedProcess(["ssh"], 0, b"", b""),
        ) as run_mock:
            server.write_text("Resources/client.zip", "data")
        self.assertEqual(90, run_mock.call_args.kwargs["timeout"])

    def test_secret_write_command_is_atomic_and_private(self):
        command = game_smoke._secret_write_command(
            "/srv/server/ServerConfig.toml",
            b'[General]\nAuthKey = "plain-secret-key"\n',
        )
        self.assertNotIn("plain-secret-key", command)
        self.assertIn("umask 077", command)
        self.assertIn("chmod 600", command)
        self.assertIn("mv -f", command)
        self.assertIn(".tmp.$$", command)
        self.assertIn("trap", command)

    def _recording_setup_server(self):
        server = game_smoke.SshServer("user@example")
        recorded = []

        def fake_run(body, check=True, timeout=None):
            recorded.append(("run", body))
            return subprocess.CompletedProcess(["ssh"], 0, b"", b"")

        server.run = fake_run
        server.write_bytes = lambda rel, payload: recorded.append(
            ("bytes", rel, len(payload)))
        server.write_private_text = lambda rel, text: recorded.append(
            ("private", rel, text))
        server.exists = lambda rel: True
        server.stop = lambda: None
        server.start = lambda: None
        server.wait_plugin_ready = lambda: None
        return server, recorded

    def test_setup_writes_server_config_with_private_atomic_write(self):
        server, recorded = self._recording_setup_server()
        server.setup("plain-secret-key")
        private = [entry for entry in recorded
                   if entry[0] == "private" and entry[1] == "ServerConfig.toml"]
        self.assertEqual(1, len(private))
        self.assertIn('AuthKey = "plain-secret-key"', private[0][2])
        self.assertFalse(any(entry[0] == "bytes" and entry[1] == "ServerConfig.toml"
                             for entry in recorded))
        for entry in recorded:
            if entry[0] == "run":
                self.assertNotIn("plain-secret-key", entry[1])

    def test_setup_without_auth_key_restricts_existing_config(self):
        server, recorded = self._recording_setup_server()
        server.setup(None)
        self.assertTrue(any(
            entry[0] == "run" and "chmod 600" in entry[1]
            and "ServerConfig.toml" in entry[1]
            for entry in recorded
        ))
        self.assertFalse(any(entry[0] == "private" for entry in recorded))


def make_events(race_id="smoke-1", race_format="sprint", stage=None, **overrides):
    finish = {
        "race_id": race_id, "pid": 0, "name": "tester", "place": 1,
        "time": 12.5, "penalty_sec": 0, "score": 11, "cp_progress": 2,
        "cp_total": 2, "dnf": False, "disq": False,
    }
    finish.update(overrides.pop("finish", {}))
    start = {
        "race_id": race_id, "mode": "race", "format": race_format,
        "track": "random road (~972m)", "participants": [{"pid": 0, "name": "tester"}],
    }
    if stage:
        start["stage"] = stage
    events = [
        {"ts": 1, "type": "race_start", "data": start},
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

    def test_valid_ring_and_format_checks(self):
        events = make_events(race_format="ring")
        report = game_smoke.validate_smoke_result(
            "smoke-1", events, 2, [1, 2, 1, 2, 1, 2],
            race_format="ring", laps=3, ring_laps=3)
        self.assertEqual(3, report["laps_total"])
        self.assertNotIn("laps_done", report)
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result(
                "smoke-1", events, 2, [1, 2], race_format="ring", laps=3)
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result(
                "smoke-1", events, 2, [1, 2, 1, 2, 1, 2],
                race_format="ring", laps=3, ring_laps=2)
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result(
                "smoke-1", make_events(), 2, [1, 2], race_format="rally")

    def test_valid_no_checkpoint_formats(self):
        for fmt in ("drag", "derby"):
            with self.subTest(fmt=fmt):
                report = game_smoke.validate_smoke_result(
                    "smoke-1",
                    make_events(race_format=fmt, finish={"cp_progress": 0, "cp_total": 0}),
                    0, [], race_format=fmt)
                self.assertEqual(fmt, report["format"])
                self.assertEqual([], report["observed_progress"])
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result(
                "smoke-1",
                make_events(race_format="drag", finish={"cp_progress": 0, "cp_total": 0}),
                1, [1], race_format="drag")

    def test_heat_final_requires_single_stage(self):
        ok = game_smoke.validate_smoke_result(
            "smoke-1", make_events(race_format="heat_final", stage="single"),
            2, [1, 2], race_format="heat_final")
        self.assertEqual("single", ok["stage"])
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.validate_smoke_result(
                "smoke-1", make_events(race_format="heat_final"),
                2, [1, 2], race_format="heat_final")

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
    def __init__(self, race_format="sprint", cp_total=2, ring_laps=3,
                 retry_first=False):
        self.phase = "finished"
        self.race_id = None
        self.race_format = race_format
        self.cp_total = cp_total
        self.cp_progress = 0
        self.ring_laps = ring_laps
        self.ring_laps_done = 0
        self.retry_first = retry_first
        self.starts = 0
        self.disq = False
        self.event_log = [{"ts": 0, "type": "race_start", "data": {"race_id": "old-race"}}]
        self.commands = []

    def append_cmd(self, line):
        self.commands.append(line)
        if line == "START_RACE|1|15|1":
            self.phase = "racing"
            if self.retry_first:
                self.starts += 1
                canceled = f"smoke-{self.starts}"
                self.event_log.append({"ts": self.starts, "type": "race_start", "data": {
                    "race_id": canceled, "format": self.race_format,
                    "track": "test track"}})
                self.event_log.append({"ts": self.starts, "type": "race_end", "data": {
                    "race_id": canceled, "reason": "stopped", "results": []}})
            self.starts += 1
            self.race_id = f"smoke-{self.starts}"
            self.cp_progress = 0
            self.ring_laps_done = 0
            self.disq = False
            data = {
                "race_id": self.race_id, "format": self.race_format,
                "track": "test track",
            }
            if self.race_format == "heat_final":
                data["stage"] = "single"
            self.event_log.append({"ts": self.starts, "type": "race_start", "data": data})

    def state(self):
        return {
            "phase": self.phase,
            "race_id": self.race_id or "",
            "race_format": self.race_format,
            "ring_laps": self.ring_laps,
            "participants": [{
                "pid": 0, "cp_progress": self.cp_progress,
                "cp_total": self.cp_total, "disq": self.disq,
                "ring_laps_done": self.ring_laps_done,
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
        if code == game_smoke.LUA_ROUTE_READY:
            return "ready"
        if code == game_smoke.LUA_RING_COOLDOWN:
            return "0"
        if code == game_smoke.LUA_RING_APPROACH:
            return "true"
        if code in (game_smoke.LUA_FINISH_TELEPORT,
                    game_smoke.LUA_RING_FINISH_TELEPORT):
            if self.server.race_format == "ring":
                self.server.ring_laps_done += 1
                if self.server.ring_laps_done < self.server.ring_laps:
                    self.server.cp_progress = 0
                    return "true"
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
        self.assertEqual("sprint", report["format"])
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

    def test_run_smoke_rally_and_heat_final(self):
        for fmt in ("rally", "heat_final"):
            with self.subTest(fmt=fmt):
                clk = FakeClock()
                server = FakeServer(race_format=fmt)
                game = FakeGame(server)
                report = game_smoke.run_smoke(
                    server, game, race_format=fmt, timeout=5, cp_delay=0.05,
                    cp_timeout=1, finish_timeout=1, clock=clk.clock,
                    sleep=clk.sleep, poll=0.1)
                self.assertEqual(fmt, report["format"])
                self.assertEqual([1, 2], report["observed_progress"])
                if fmt == "heat_final":
                    self.assertEqual("single", report["stage"])

    def test_run_smoke_ring_laps(self):
        clk = FakeClock()
        server = FakeServer(race_format="ring", cp_total=2, ring_laps=3)
        game = FakeGame(server)
        report = game_smoke.run_smoke(
            server, game, race_format="ring", ring_laps=3, timeout=5,
            cp_delay=0.05, cp_timeout=1, finish_timeout=1,
            clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertEqual("ring", report["format"])
        self.assertEqual([1, 2, 1, 2, 1, 2], report["observed_progress"])
        self.assertEqual(3, report["laps_total"])
        self.assertEqual(3, report["laps_done"])
        self.assertEqual(3, server.ring_laps_done)

    def test_run_smoke_drag_and_derby_have_no_checkpoints(self):
        for fmt in ("drag", "derby"):
            with self.subTest(fmt=fmt):
                clk = FakeClock()
                server = FakeServer(race_format=fmt, cp_total=0)
                game = FakeGame(server)
                report = game_smoke.run_smoke(
                    server, game, race_format=fmt, timeout=5, cp_delay=0.05,
                    cp_timeout=1, finish_timeout=1, clock=clk.clock,
                    sleep=clk.sleep, poll=0.1)
                self.assertEqual(fmt, report["format"])
                self.assertEqual(0, report["cp_total"])
                self.assertEqual([], report["observed_progress"])
                self.assertEqual(1, report["place"])

    def test_run_smoke_rejects_checkpoints_in_drag_or_derby(self):
        clk = FakeClock()
        server = FakeServer(race_format="drag", cp_total=2)
        game = FakeGame(server)
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.run_smoke(
                server, game, race_format="drag", timeout=5,
                cp_delay=0.05, cp_timeout=1, finish_timeout=1,
                clock=clk.clock, sleep=clk.sleep, poll=0.1)

    def test_run_smoke_ring_laps_mismatch_fails(self):
        clk = FakeClock()
        server = FakeServer(race_format="ring", cp_total=2, ring_laps=3)

        class BadRingGame(FakeGame):
            def lua(self, code, timeout=2.0):
                result = super().lua(code, timeout)
                if code in (game_smoke.LUA_FINISH_TELEPORT,
                            game_smoke.LUA_RING_FINISH_TELEPORT) and self.server.phase == "finished":
                    self.server.ring_laps_done = self.server.ring_laps - 1
                return result

        game = BadRingGame(server)
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.run_smoke(
                server, game, race_format="ring", ring_laps=3, timeout=5,
                cp_delay=0.05, cp_timeout=1, finish_timeout=1,
                clock=clk.clock, sleep=clk.sleep, poll=0.1)

    def test_run_smoke_repeat_creates_new_race(self):
        clk = FakeClock()
        server = FakeServer()
        game = FakeGame(server)
        reports = [
            game_smoke.run_smoke(
                server, game, race_format="sprint", timeout=5, cp_delay=0.05,
                cp_timeout=1, finish_timeout=1, clock=clk.clock,
                sleep=clk.sleep, poll=0.1)
            for _ in range(2)
        ]
        self.assertEqual(["smoke-1", "smoke-2"], [r["race_id"] for r in reports])
        self.assertEqual(["START_RACE|1|15|1"] * 2, server.commands)

    def test_run_smoke_uses_active_race_after_route_retry(self):
        clk = FakeClock()
        server = FakeServer(retry_first=True)
        game = FakeGame(server)
        report = game_smoke.run_smoke(
            server, game, race_format="sprint", timeout=5, cp_delay=0.05,
            cp_timeout=1, finish_timeout=1, clock=clk.clock,
            sleep=clk.sleep, poll=0.1)
        self.assertEqual("smoke-2", report["race_id"])

    def test_run_smoke_unknown_format_fails(self):
        server = FakeServer()
        with self.assertRaises(game_smoke.SmokeError):
            game_smoke.run_smoke(server, FakeGame(server), race_format="nascar")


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

    def test_report_format_repeat_and_ring(self):
        report = {
            "race_id": "smoke-2", "format": "ring", "track": "loop",
            "cp_total": 2, "observed_progress": [1, 2, 1, 2],
            "place": 1, "time": 20.0, "penalty_sec": 0, "score": 11,
            "reason": "all_finished", "laps_done": 2, "laps_total": 2,
        }
        text = game_smoke.format_report(report, index=2, total=3)
        self.assertTrue(text.startswith("GAME SMOKE PASS\nrun: 2/3\n"))
        self.assertIn("race_id: smoke-2  format: ring", text)
        self.assertIn("laps: 2/2", text)

    def test_defaults_never_target_live_port(self):
        args = game_smoke.parse_args(["--ssh", "user@example"])
        self.assertEqual(game_smoke.PORT_DEFAULT, args.port)
        self.assertEqual(30815, args.port)
        self.assertEqual(game_smoke.REMOTE_DIR_DEFAULT, args.remote_dir)
        self.assertFalse(args.setup_server)
        self.assertEqual("sprint", args.format)
        self.assertEqual(1, args.repeat)
        self.assertEqual(game_smoke.RING_LAPS_DEFAULT, args.ring_laps)

    def test_cli_format_repeat_and_ring_laps(self):
        args = game_smoke.parse_args([
            "--ssh", "user@example", "--format", "ring",
            "--ring-laps", "4", "--repeat", "3",
        ])
        self.assertEqual("ring", args.format)
        self.assertEqual(4, args.ring_laps)
        self.assertEqual(3, args.repeat)
        alias = game_smoke.parse_args([
            "--ssh", "user@example", "--scenario", "derby",
        ])
        self.assertEqual("derby", alias.format)
        with self.assertRaises(SystemExit):
            game_smoke.parse_args(["--ssh", "user@example", "--format", "nascar"])
        with self.assertRaises(SystemExit):
            game_smoke.parse_args(["--ssh", "user@example", "--repeat", "0"])
        with self.assertRaises(SystemExit):
            game_smoke.parse_args(["--ssh", "user@example", "--ring-laps", "6"])

    def test_ssh_requires_target(self):
        with self.assertRaises(SystemExit):
            game_smoke.parse_args([])


if __name__ == "__main__":
    unittest.main()
