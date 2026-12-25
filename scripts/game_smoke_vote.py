#!/usr/bin/env python3
"""End-to-end game smoke test for car_pick_mode=vote (Windows BeamNG + test server).

Reuses the transport/fixture helpers from scripts/game_smoke.py: launches
BeamMP Launcher and BeamNG.drive with -luastdin, joins a disposable BeamMP
test server over SSH, starts a sprint race with `car_pick_mode=vote` and a
3-model pool, waits for the client to receive and parse `ke_car_vote`, casts
one vote through the global `ke_vote_car(model)` bridge and checks that the
server awards exactly that card (model + fixed config), then runs the usual
sprint checkpoint/finish chain.  It never touches the live server.

One client covers the overlay, a single vote and the winner path.  Tie and
run-off rounds need several voters and are covered by the server Lua harness.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import time
from pathlib import Path

try:
    from scripts import game_smoke as base
except ImportError:  # executed directly: python scripts/game_smoke_vote.py
    import game_smoke as base

CAR_PICK_MODE = "vote"
BASELINE_MODEL = "covet"
PREFERRED_MODEL = "etk800"
VOTE_MIN_CARDS = 3
# (model, display_name, config) taken from dashboard/vanilla_stats.json so the
# 12-field active_pool.txt lines carry real stats and previews.
VOTE_FIXTURE_MODELS = (
    ("covet", "Ibishu Covet", "race"),
    ("etk800", "ETK 800-Series", "844_250_A"),
    ("pickup", "Gavril D-Series", "d15_4wd_A"),
)
VANILLA_STATS_FILE = base.ROOT / "dashboard" / "vanilla_stats.json"
FIXTURE_POOL_HEADER = (
    "# model|display_name|configs|hp|weight|drive|trans|top|accel|torque|induction|preview"
)

LUA_VOTE_STATE = (
    "local E=extensions.kunetskaEvents; "
    "local st=E and E._carVote; "
    "if not st or not st.show then return 'hidden' end; "
    "local items={}; "
    "for _,m in ipairs(st.models or {}) do "
    "items[#items+1]=tostring(m.model or '')..'='..tostring(m.config or '') end; "
    "return table.concat({tostring(st.seq or ''), tostring(st.round or 0), "
    "tostring(st.maxRounds or 0), tostring(st.seconds or 0), tostring(st.voted or 0), "
    "tostring(st.total or 0), tostring(st.myVote or ''), table.concat(items, ';')}, '|')"
)


def render_vote_settings() -> str:
    """Sprint smoke fixture plus car_pick_mode=vote."""
    return base.render_fixture_settings("sprint") + "car_pick_mode=%s\n" % CAR_PICK_MODE


def load_vanilla_stats() -> dict:
    try:
        with open(VANILLA_STATS_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise base.SmokeError(
            "cannot read %s: %s" % (VANILLA_STATS_FILE, exc)
        ) from exc
    if not isinstance(data, dict):
        raise base.SmokeError("%s must contain a JSON object" % VANILLA_STATS_FILE)
    return data


def _pool_number(value) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _pool_text(value) -> str:
    return str(value or "").replace("|", " ").replace(",", " ").strip()


def render_vote_pool(stats: dict | None = None) -> str:
    """Build 12-field active_pool.txt lines for the three vote fixture models."""
    data = load_vanilla_stats() if stats is None else stats
    lines = [FIXTURE_POOL_HEADER]
    for model, name, config in VOTE_FIXTURE_MODELS:
        configs = data.get(model)
        info = configs.get(config) if isinstance(configs, dict) else None
        if not isinstance(info, dict):
            raise base.SmokeError(
                "vanilla_stats.json has no stats for %s/%s" % (model, config)
            )
        fields = [
            model,
            name,
            config,
            _pool_number(info.get("hp")),
            _pool_number(info.get("weight")),
            _pool_text(info.get("drive")),
            _pool_text(info.get("trans")),
            _pool_number(info.get("top")),
            _pool_number(info.get("accel")),
            _pool_number(info.get("torque")),
            _pool_text(info.get("induction")),
            _pool_text(info.get("preview")),
        ]
        if len(fields) != 12:
            raise base.SmokeError("pool line for %s must have 12 fields" % model)
        lines.append("|".join(fields))
    return "\n".join(lines) + "\n"


class VoteSshServer(base.SshServer):
    """Test server whose fixture always enables the vote car pick mode."""

    def write_fixture_files(self, race_format: str = "sprint",
                            ring_laps: int = base.RING_LAPS_DEFAULT) -> None:
        server_rel = "Resources/Server/KunetskaEvents"
        self.run(f'mkdir -p "$D"/{shlex.quote(server_rel)} "$D"/Resources/Client\n')
        self.write_text(f"{server_rel}/settings.txt", render_vote_settings())
        self.write_text(f"{server_rel}/active_pool.txt", render_vote_pool())
        self.write_text(f"{server_rel}/modules.runtime", base.FIXTURE_MODULES_RUNTIME)


def parse_vote_state(raw: str) -> dict | None:
    """Parse the compact Lua reply from LUA_VOTE_STATE; None when hidden."""
    text = str(raw or "").strip()
    if not text or text == "hidden":
        return None
    parts = text.split("|", 7)
    if len(parts) != 8:
        return None
    try:
        seq = parts[0]
        round_no = int(parts[1])
        max_rounds = int(parts[2])
        seconds = int(parts[3])
        voted = int(parts[4])
        total = int(parts[5])
    except ValueError:
        return None
    cards = []
    for chunk in parts[7].split(";"):
        if not chunk:
            continue
        model, sep, config = chunk.partition("=")
        if sep and model:
            cards.append({"model": model, "config": config})
    return {
        "seq": seq,
        "round": round_no,
        "max_rounds": max_rounds,
        "seconds": seconds,
        "voted": voted,
        "total": total,
        "my_vote": parts[6],
        "cards": cards,
    }


def pick_vote_choice(offered: dict | list) -> str:
    models = list(offered)
    if PREFERRED_MODEL in models:
        return PREFERRED_MODEL
    for model in models:
        if model != BASELINE_MODEL:
            return model
    if models:
        return models[0]
    raise base.SmokeError("car vote offered no models")


def lua_vote_car_snippet(model: str) -> str:
    return (
        "local f=ke_vote_car; "
        "assert(type(f)=='function', 'global ke_vote_car bridge is missing'); "
        "local E=extensions.kunetskaEvents; "
        "local st=E and E._carVote; "
        "assert(st and st.show, 'car vote is not open'); "
        "local offered=false; "
        "for _,m in ipairs(st.models or {}) do "
        f"if m.model=={json.dumps(model)} then offered=true end end; "
        f"assert(offered, 'model {model} is not offered'); "
        f"local ok=f({json.dumps(model)}); "
        "assert(ok==true, 'ke_vote_car returned '..tostring(ok)); "
        f"assert(st.myVote=={json.dumps(model)}, 'client myVote='..tostring(st.myVote)); "
        "return 'voted'"
    )


def _server_vote_state(server) -> dict | None:
    current = server.state()
    if str(current.get("phase") or "") != "ready":
        return None
    if str(current.get("car_pick_mode") or "") != CAR_PICK_MODE:
        return None
    participants = current.get("participants") or []
    if isinstance(participants, dict):
        participants = list(participants.values())
    if not participants:
        return None
    return current


def run_vote_smoke(server, game, *, timeout: float = 60.0, cp_delay: float = 0.7,
                   cp_timeout: float = 5.0, finish_timeout: float = 12.0,
                   clock=time.monotonic, sleep=time.sleep, poll: float = 0.25) -> dict:
    """Run one sprint race with car_pick_mode=vote against server/game adapters."""
    state = server.state()
    if str(state.get("phase") or "") in base.ACTIVE_RACE_PHASES:
        server.append_cmd("STOP_RACE")
        base.wait_for("idle/finished phase before start", lambda: (
            str(server.state().get("phase") or "") not in base.ACTIVE_RACE_PHASES
        ), timeout=10.0, clock=clock, sleep=sleep, poll=poll)

    game.ensure_ready()

    old_ids = {
        str((e.get("data") or {}).get("race_id"))
        for e in base.race_start_events(server.events())
    }
    server.append_cmd("START_RACE|1|15|1")

    def vote_overlay():
        parsed = parse_vote_state(game.lua(LUA_VOTE_STATE))
        if not parsed or len(parsed["cards"]) < VOTE_MIN_CARDS:
            return None
        return parsed

    vote = base.wait_for(
        "client car vote overlay (ke_car_vote show with >= %d cards)" % VOTE_MIN_CARDS,
        vote_overlay, timeout=timeout, clock=clock, sleep=sleep, poll=poll,
    )
    server_vote = base.wait_for(
        "server vote phase ready (car_pick_mode=vote)",
        lambda: _server_vote_state(server), timeout=min(10.0, timeout),
        clock=clock, sleep=sleep, poll=poll,
    )

    offered = {card["model"]: card["config"] for card in vote["cards"]}
    chosen_model = pick_vote_choice(offered)
    chosen_config = offered[chosen_model]
    chosen_name = next(
        (name for model, name, _config in VOTE_FIXTURE_MODELS if model == chosen_model),
        chosen_model,
    )
    initial_car = str(server_vote.get("car_model") or "")

    vote_result = str(game.lua(lua_vote_car_snippet(chosen_model))).strip()
    if vote_result != "voted":
        raise base.SmokeError(
            "ke_vote_car did not acknowledge the vote: %r" % vote_result
        )

    def post_vote_state():
        current = server.state()
        if str(current.get("phase") or "") not in ("countdown", "racing"):
            return None
        current_id = str(current.get("race_id") or "")
        if current_id and current_id in old_ids:
            return None
        return current

    after_vote = base.wait_for(
        "countdown/racing after car vote", post_vote_state, timeout=timeout,
        clock=clock, sleep=sleep, poll=poll,
    )
    if str(after_vote.get("car_model") or "") != chosen_model:
        raise base.SmokeError(
            "car vote winner mismatch: server car_model=%r, expected %r "
            "(cards=%s, initial=%r)" % (
                after_vote.get("car_model"), chosen_model,
                ",".join(card["model"] for card in vote["cards"]), initial_car,
            )
        )
    if str(after_vote.get("car_config") or "") != chosen_config:
        raise base.SmokeError(
            "car vote config mismatch: server car_config=%r, expected %r for %s"
            % (after_vote.get("car_config"), chosen_config, chosen_model)
        )

    def racing_state():
        current = server.state()
        if str(current.get("phase")) != "racing":
            return None
        current_id = str(current.get("race_id") or "")
        if current_id and current_id in old_ids:
            return None
        current_id = current_id or ""
        if not current_id:
            found = None
            for event in reversed(base.race_start_events(server.events())):
                data = event.get("data") or {}
                candidate = str(data.get("race_id") or "")
                if candidate and candidate not in old_ids:
                    found = candidate
                    break
            if not found:
                return None
        participant = base.participant_for(current, 0)
        if int(participant.get("cp_total") or 0) <= 0:
            return None
        return current

    racing = base.wait_for("racing phase", racing_state, timeout=timeout,
                           clock=clock, sleep=sleep, poll=poll)
    # Give the client frame loop a moment to process ke_go before teleporting.
    sleep(min(0.3, max(0.05, poll)))
    racing_at = clock()
    race_id = str(racing.get("race_id") or "")
    if not race_id:
        start_event = None
        for event in reversed(base.race_start_events(server.events())):
            data = event.get("data") or {}
            candidate = str(data.get("race_id") or "")
            if candidate and candidate not in old_ids:
                start_event = event
                break
        if start_event is None:
            raise base.SmokeError("race_start event missing for the active race")
        race_id = str((start_event.get("data") or {}).get("race_id") or "")
    if not race_id:
        raise base.SmokeError("active race has no race_id")
    participant = base.participant_for(racing, 0)
    cp_total = int(participant.get("cp_total") or 0)
    if participant.get("disq"):
        raise base.SmokeError("participant is already disqualified at race start")
    if cp_total <= 0:
        raise base.SmokeError("sprint race reported no checkpoints (cp_total=%d)" % cp_total)

    remaining_vote = parse_vote_state(game.lua(LUA_VOTE_STATE))
    if remaining_vote is not None:
        raise base.SmokeError(
            "client car vote overlay did not close after ke_prepare: "
            "round=%s voted=%s/%s" % (
                remaining_vote["round"], remaining_vote["voted"], remaining_vote["total"],
            )
        )

    observed = []
    base.wait_for("client checkpoint metadata", lambda: (
        int(str(game.lua(base.LUA_COUNT_META)).strip() or 0) >= cp_total
    ), timeout=10.0, clock=clock, sleep=sleep, poll=0.3)
    for index in range(1, cp_total + 1):
        observed.append(base._wait_checkpoint(
            server, game, index, cp_delay=cp_delay, cp_timeout=cp_timeout,
            clock=clock, sleep=sleep, poll=poll,
        ))
    base._wait_finish_elapsed(racing_at, base.MIN_FINISH_WAIT, clock, sleep, poll)
    game.lua(base.LUA_FINISH_TELEPORT)

    base.wait_for(
        "race_finish event",
        lambda: (base.race_events(server.events(), "race_finish", race_id) or [None])[-1],
        timeout=finish_timeout, clock=clock, sleep=sleep, poll=poll,
    )
    base.wait_for(
        "race_end event",
        lambda: bool(base.race_events(server.events(), "race_end", race_id)),
        timeout=finish_timeout, clock=clock, sleep=sleep, poll=poll,
    )
    report = base.validate_smoke_result(
        race_id, server.events(), cp_total, observed, race_format="sprint",
    )
    starts = base.race_events(server.events(), "race_start", race_id)
    start_data = (starts[-1].get("data") or {}) if starts else {}
    car_label = str(start_data.get("car") or "")
    if car_label not in (chosen_name, chosen_model):
        raise base.SmokeError(
            "race_start car mismatch: got %r, expected %r" % (car_label, chosen_name)
        )
    report.update({
        "car_pick_mode": CAR_PICK_MODE,
        "vote_cards": len(vote["cards"]),
        "vote_models": [card["model"] for card in vote["cards"]],
        "vote_seq": vote["seq"],
        "vote_round": vote["round"],
        "vote_max_rounds": vote["max_rounds"],
        "chosen_model": chosen_model,
        "chosen_name": chosen_name,
        "chosen_config": chosen_config,
        "initial_car_model": initial_car,
        "race_start_car": car_label,
    })
    return report


def format_vote_report(report: dict) -> str:
    lines = ["GAME VOTE SMOKE PASS"]
    lines.append(
        "race_id: {race_id}  format: {format}  track: {track}".format(
            race_id=report.get("race_id", ""),
            format=report.get("format", ""),
            track=report.get("track", ""),
        )
    )
    lines.append(
        "car vote: mode={mode} cards={cards} chosen={model} ({name}) "
        "config={config}  round={round}/{max_rounds} seq={seq} "
        "initial={initial}".format(
            mode=report.get("car_pick_mode", CAR_PICK_MODE),
            cards=report.get("vote_cards", 0),
            model=report.get("chosen_model", ""),
            name=report.get("chosen_name", ""),
            config=report.get("chosen_config", ""),
            round=report.get("vote_round", 1),
            max_rounds=report.get("vote_max_rounds", 2),
            seq=report.get("vote_seq", ""),
            initial=report.get("initial_car_model", ""),
        )
    )
    observed_count = len(report.get("observed_progress") or [])
    lines.append(
        "checkpoints: {passed}/{total} passed  place: {place}  time: {time}s  "
        "penalty: {penalty_sec}s  score: {score}  end: {reason}".format(
            passed=observed_count,
            total=int(report.get("cp_total") or 0),
            place=report.get("place"),
            time=report.get("time"),
            penalty_sec=report.get("penalty_sec", 0),
            score=report.get("score", 0),
            reason=report.get("reason", ""),
        )
    )
    return "\n".join(lines)


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the car vote (car_pick_mode=vote) game smoke on a "
                    "disposable BeamMP test server.",
    )
    parser.add_argument("--ssh", required=True,
                        help="SSH target of the test server host, e.g. user@host")
    parser.add_argument("--remote-dir", default=base.REMOTE_DIR_DEFAULT,
                        help="test server directory on the remote host "
                             f"(default: ~/{base.REMOTE_DIR_DEFAULT})")
    parser.add_argument("--port", type=int, default=base.PORT_DEFAULT,
                        help=f"test server port (default: {base.PORT_DEFAULT}; "
                             "never point this at the live server)")
    parser.add_argument("--map", default=base.MAP_PATH_DEFAULT,
                        help="stock BeamNG map for the test server")
    parser.add_argument("--game-host", default=None,
                        help="host/IP the BeamMP client connects to "
                             "(default: host part of --ssh)")
    parser.add_argument("--setup-server", action="store_true",
                        help="upload current server/client mods, write ServerConfig "
                             "and restart the test server")
    parser.add_argument("--auth-key-env", default=base.AUTH_KEY_ENV,
                        help="environment variable holding the disposable server AuthKey")
    parser.add_argument("--user-path", default=None,
                        help="BeamNG user folder (default: userFolder from BeamNG.drive.ini)")
    parser.add_argument("--game-exe", default=None,
                        help="BeamNG.drive.x64.exe (default: from BeamNG.drive.ini installPath)")
    parser.add_argument("--launcher-exe", default=None,
                        help="BeamMP-Launcher.exe (default: BEAMMP_LAUNCHER or common paths)")
    parser.add_argument("--timeout", type=float, default=60.0,
                        help="vote/race start timeout in seconds")
    parser.add_argument("--connect-timeout", type=float, default=90.0,
                        help="seconds to wait for BeamMP map load/spawn after connect")
    parser.add_argument("--cp-delay", type=float, default=0.7,
                        help="wait after teleporting before a checkpoint plane")
    parser.add_argument("--no-desktop-cleanup", action="store_true",
                        help="do not close leftover BeamNG windows via agent-desktop")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    auth_key = os.environ.get(args.auth_key_env, "").strip() or None
    server = VoteSshServer(args.ssh, args.remote_dir, args.port, args.map)
    game = None
    launcher = None
    desktop = None
    try:
        desktop = base.AgentDesktop()
        desktop.status()
        if not args.no_desktop_cleanup:
            desktop.close_beamng_windows()

        if args.setup_server:
            server.setup(auth_key)
        server.write_fixture_files()
        server.ensure_running()

        user_path = Path(args.user_path) if args.user_path else base.read_beamng_user_folder()
        if not user_path:
            raise base.SmokeError("BeamNG user folder not found; pass --user-path")
        game_exe = Path(args.game_exe) if args.game_exe else base.find_game_exe()
        if not game_exe or not game_exe.is_file():
            raise base.SmokeError("BeamNG executable not found; pass --game-exe")
        launcher_exe = (Path(args.launcher_exe) if args.launcher_exe
                        else base.find_launcher_exe())

        if launcher_exe:
            launcher = base.LauncherProcess(desktop, launcher_exe, user_path)
            launcher.ensure()
        else:
            if not base._tcp_open("127.0.0.1", base.LAUNCHER_PORT):
                raise base.SmokeError(
                    "BeamMP-Launcher.exe not found; pass --launcher-exe or set "
                    "BEAMMP_LAUNCHER"
                )

        game_host = args.game_host or args.ssh.split("@")[-1]
        sync_before = server.read_log().count("is now synced!")

        game = base.GameProcess(game_exe, user_path, launcher=launcher)
        game.launch()
        game.wait_lua_ready()
        game.connect(game_host, args.port, base.SERVER_NAME)

        base.wait_for(
            "server player sync",
            lambda: server.read_log().count("is now synced!") > sync_before,
            timeout=args.connect_timeout, poll=0.5,
        )
        game.wait_map_loaded(timeout=args.connect_timeout)
        report = run_vote_smoke(
            server, game, timeout=args.timeout, cp_delay=args.cp_delay,
        )
        print(format_vote_report(report))
        sys.stdout.flush()
        return 0
    except base.SmokeError as exc:
        print("VOTE SMOKE FAILED: {}".format(exc), file=sys.stderr)
        try:
            state = server.state()
            if state:
                pt = base.participant_for(state, 0)
                print(
                    "state phase={phase} mode={car_pick_mode} car={car_model}/{car_config} "
                    "cp={cp}/{total} disq={disq} dq={dq}".format(
                        phase=state.get("phase"),
                        car_pick_mode=state.get("car_pick_mode"),
                        car_model=state.get("car_model"),
                        car_config=state.get("car_config"),
                        cp=pt.get("cp_progress"),
                        total=pt.get("cp_total"),
                        disq=pt.get("disq"),
                        dq=pt.get("dq_reason"),
                    ),
                    file=sys.stderr,
                )
            if game is not None:
                try:
                    print("client vote: " + str(game.lua(LUA_VOTE_STATE)), file=sys.stderr)
                except Exception:
                    pass
            log = server.read_log()
            if log:
                print("--- Server.log tail ---", file=sys.stderr)
                print("\n".join(log.splitlines()[-12:]), file=sys.stderr)
        except Exception:
            pass
        return 1
    finally:
        if game is not None:
            game.close()
        if launcher is not None:
            launcher.close()


if __name__ == "__main__":
    sys.exit(main())
