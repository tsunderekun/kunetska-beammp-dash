"""Tests for scripts/game_smoke_vote.py (no Windows game or SSH needed)."""
import re
import subprocess
import unittest

from scripts import game_smoke
from scripts import game_smoke_vote as vote


class FixtureTests(unittest.TestCase):
    def test_vote_settings_keep_sprint_rules_and_enable_vote(self):
        text = vote.render_vote_settings()
        self.assertIn("race_format=sprint\n", text)
        self.assertIn("checkpoints_enabled=1\n", text)
        self.assertIn("repair_mode=allow\n", text)
        self.assertIn("cut_mode=off\n", text)
        self.assertIn("cut_limit=0\n", text)
        self.assertIn("countdown_sec=5\n", text)
        self.assertIn("finish_radius=15\n", text)
        self.assertIn("car_pick_mode=vote\n", text)

    def test_vote_pool_has_three_twelve_field_models_from_vanilla_stats(self):
        stats = vote.load_vanilla_stats()
        text = vote.render_vote_pool(stats)
        lines = [line for line in text.splitlines() if line and not line.startswith("#")]
        self.assertEqual(3, len(lines))
        models = []
        for line in lines:
            fields = line.split("|")
            self.assertEqual(12, len(fields))
            model, name, config = fields[0], fields[1], fields[2]
            models.append(model)
            info = stats[model][config]
            self.assertEqual(vote._pool_number(info["hp"]), fields[3])
            self.assertEqual(vote._pool_number(info["weight"]), fields[4])
            self.assertEqual(info["preview"], fields[11])
            self.assertTrue(info["preview"].startswith("/vehicles/"))
        self.assertEqual(["covet", "etk800", "pickup"], models)

    def test_vote_pool_missing_stats_fails(self):
        with self.assertRaises(game_smoke.SmokeError):
            vote.render_vote_pool({})

    def test_ssh_fixture_writer_writes_vote_files(self):
        class RecordingServer(vote.VoteSshServer):
            def __init__(self):
                super().__init__("user@example")
                self.writes = {}

            def run(self, body, check=True):
                return subprocess.CompletedProcess(["ssh"], 0, b"", b"")

            def write_text(self, relative, text):
                self.writes[relative] = text

        server = RecordingServer()
        server.write_fixture_files()
        settings = server.writes["Resources/Server/KunetskaEvents/settings.txt"]
        pool = server.writes["Resources/Server/KunetskaEvents/active_pool.txt"]
        self.assertIn("car_pick_mode=vote\n", settings)
        self.assertEqual(3, len([
            line for line in pool.splitlines()
            if line and not line.startswith("#")
        ]))
        self.assertEqual(
            game_smoke.FIXTURE_MODULES_RUNTIME,
            server.writes["Resources/Server/KunetskaEvents/modules.runtime"],
        )


class HelperTests(unittest.TestCase):
    def test_parse_vote_state_show_and_hidden(self):
        raw = (
            "33|1|2|19|0|1|-|"
            "covet=race;etk800=844_250_A;pickup=d15_4wd_A"
        )
        parsed = vote.parse_vote_state(raw)
        self.assertEqual("33", parsed["seq"])
        self.assertEqual(1, parsed["round"])
        self.assertEqual(2, parsed["max_rounds"])
        self.assertEqual(19, parsed["seconds"])
        self.assertEqual(0, parsed["voted"])
        self.assertEqual(1, parsed["total"])
        self.assertEqual("-", parsed["my_vote"])
        self.assertEqual(
            [
                {"model": "covet", "config": "race"},
                {"model": "etk800", "config": "844_250_A"},
                {"model": "pickup", "config": "d15_4wd_A"},
            ],
            parsed["cards"],
        )
        self.assertIsNone(vote.parse_vote_state("hidden"))
        self.assertIsNone(vote.parse_vote_state(""))
        self.assertIsNone(vote.parse_vote_state("broken"))

    def test_pick_vote_choice_prefers_non_baseline(self):
        self.assertEqual(
            "etk800",
            vote.pick_vote_choice(["covet", "etk800", "pickup"]),
        )
        self.assertEqual(
            "pickup",
            vote.pick_vote_choice(["covet", "pickup"]),
        )
        self.assertEqual("covet", vote.pick_vote_choice(["covet"]))
        with self.assertRaises(game_smoke.SmokeError):
            vote.pick_vote_choice([])

    def test_lua_vote_snippet_uses_global_bridge(self):
        code = vote.lua_vote_car_snippet("etk800")
        self.assertIn("ke_vote_car", code)
        self.assertIn('f("etk800")', code)
        self.assertIn("assert(st.myVote", code)
        self.assertNotIn("\n", code)

    def test_vote_state_lua_reads_overlay_fields(self):
        code = vote.LUA_VOTE_STATE
        self.assertIn("E._carVote", code)
        self.assertIn("st.show", code)
        self.assertIn("st.models", code)
        self.assertNotIn("\n", code)


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += max(0.0, float(seconds))


class FakeVoteServer:
    def __init__(self, awarded_model=None):
        self.phase = "finished"
        self.race_id = None
        self.race_format = "sprint"
        self.car_pick_mode = "vote"
        self.car_model = "covet"
        self.car_name = "Ibishu Covet"
        self.car_config = "race"
        self.cp_total = 2
        self.cp_progress = 0
        self.disq = False
        self.voted = False
        self.awarded_model = awarded_model
        self.countdown_reads = 0
        self.starts = 0
        self.event_log = [{"ts": 0, "type": "race_start", "data": {"race_id": "old-race"}}]
        self.commands = []
        self.cards = [
            {"model": "covet", "name": "Ibishu Covet", "config": "race"},
            {"model": "etk800", "name": "ETK 800-Series", "config": "844_250_A"},
            {"model": "pickup", "name": "Gavril D-Series", "config": "d15_4wd_A"},
        ]

    def append_cmd(self, line):
        self.commands.append(line)
        if line == "START_RACE|1|15|1":
            self.phase = "ready"
            self.starts += 1
            self.race_id = "smoke-%d" % self.starts
            self.voted = False
            self.cp_progress = 0
            self.car_model = "covet"
            self.car_name = "Ibishu Covet"
            self.car_config = "race"

    def award(self, model):
        card = next(card for card in self.cards if card["model"] == model)
        self.voted = True
        self.phase = "countdown"
        self.countdown_reads = 0
        winner = self.awarded_model or model
        winner_card = next(card for card in self.cards if card["model"] == winner)
        self.car_model = winner_card["model"]
        self.car_name = winner_card["name"]
        self.car_config = winner_card["config"]
        self.event_log.append({"ts": 1, "type": "race_start", "data": {
            "race_id": self.race_id,
            "format": self.race_format,
            "car": self.car_name,
            "track": "test track",
        }})

    def state(self):
        if self.phase == "countdown":
            self.countdown_reads += 1
            if self.countdown_reads >= 2:
                self.phase = "racing"
        return {
            "phase": self.phase,
            "race_id": self.race_id or "",
            "race_format": self.race_format,
            "car_pick_mode": self.car_pick_mode,
            "car_model": self.car_model,
            "car_name": self.car_name,
            "car_config": self.car_config,
            "participants": [{
                "pid": 0,
                "cp_progress": self.cp_progress,
                "cp_total": self.cp_total,
                "disq": self.disq,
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
            "race_id": self.race_id, "reason": "all_finished", "results": [data],
        }})


class FakeVoteGame:
    def __init__(self, server, show_vote=True):
        self.server = server
        self.show_vote = show_vote
        self.ready = False

    def ensure_ready(self):
        self.ready = True

    def lua(self, code, timeout=2.0):
        if code == vote.LUA_VOTE_STATE:
            if not self.show_vote or self.server.voted:
                return "hidden"
            cards = ";".join(
                "%s=%s" % (card["model"], card["config"])
                for card in self.server.cards
            )
            return "33|1|2|19|0|1|-|" + cards
        if "ke_vote_car" in code:
            match = re.search(r'local ok=f\("([^"]+)"\)', code)
            if not match:
                raise AssertionError("vote snippet has no model call: " + code)
            self.server.award(match.group(1))
            return "voted"
        if code == game_smoke.LUA_COUNT_META:
            return str(self.server.cp_total)
        if code == game_smoke.LUA_FINISH_TELEPORT:
            self.server.finish()
            return "true"
        match = re.search(r"E\._cpMeta\[(\d+)\]", code)
        if match and "m.pos + m.dir*3" in code:
            self.server.cp_progress = max(
                self.server.cp_progress, int(match.group(1)))
        return "true"


class RunVoteSmokeTests(unittest.TestCase):
    def test_run_vote_smoke_success(self):
        clk = FakeClock()
        server = FakeVoteServer()
        game = FakeVoteGame(server)
        report = vote.run_vote_smoke(
            server, game, timeout=5, cp_delay=0.05, cp_timeout=1,
            finish_timeout=1, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertTrue(game.ready)
        self.assertEqual("smoke-1", report["race_id"])
        self.assertEqual("sprint", report["format"])
        self.assertEqual("etk800", report["chosen_model"])
        self.assertEqual("844_250_A", report["chosen_config"])
        self.assertEqual(3, report["vote_cards"])
        self.assertEqual("covet", report["initial_car_model"])
        self.assertEqual("ETK 800-Series", report["race_start_car"])
        self.assertEqual([1, 2], report["observed_progress"])
        self.assertEqual(["START_RACE|1|15|1"], server.commands)
        self.assertEqual("etk800", server.car_model)
        self.assertEqual("844_250_A", server.car_config)
        text = vote.format_vote_report(report)
        self.assertTrue(text.startswith("GAME VOTE SMOKE PASS\n"))
        self.assertIn("chosen=etk800", text)
        self.assertIn("cards=3", text)
        self.assertIn("checkpoints: 2/2 passed", text)
        self.assertIn("end: all_finished", text)

    def test_run_vote_smoke_rejects_wrong_winner(self):
        clk = FakeClock()
        server = FakeVoteServer(awarded_model="covet")
        game = FakeVoteGame(server)
        with self.assertRaises(game_smoke.SmokeError) as ctx:
            vote.run_vote_smoke(
                server, game, timeout=5, cp_delay=0.05, cp_timeout=1,
                finish_timeout=1, clock=clk.clock, sleep=clk.sleep, poll=0.1)
        self.assertIn("winner mismatch", str(ctx.exception))

    def test_run_vote_smoke_times_out_without_overlay(self):
        clk = FakeClock()
        server = FakeVoteServer()
        game = FakeVoteGame(server, show_vote=False)
        with self.assertRaises(game_smoke.SmokeError):
            vote.run_vote_smoke(
                server, game, timeout=2, cp_delay=0.05, cp_timeout=1,
                finish_timeout=1, clock=clk.clock, sleep=clk.sleep, poll=0.1)

    def test_run_vote_smoke_requires_vote_mode_state(self):
        clk = FakeClock()
        server = FakeVoteServer()
        server.car_pick_mode = "random"
        game = FakeVoteGame(server)
        with self.assertRaises(game_smoke.SmokeError):
            vote.run_vote_smoke(
                server, game, timeout=2, cp_delay=0.05, cp_timeout=1,
                finish_timeout=1, clock=clk.clock, sleep=clk.sleep, poll=0.1)


class CliTests(unittest.TestCase):
    def test_defaults_never_target_live_port(self):
        args = vote.parse_args(["--ssh", "user@example"])
        self.assertEqual(30815, args.port)
        self.assertEqual(game_smoke.REMOTE_DIR_DEFAULT, args.remote_dir)
        self.assertFalse(args.setup_server)
        self.assertEqual(60.0, args.timeout)

    def test_ssh_requires_target(self):
        with self.assertRaises(SystemExit):
            vote.parse_args([])


if __name__ == "__main__":
    unittest.main()
