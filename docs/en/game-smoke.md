**English** | [Русский](../game-smoke.md)

# In-game smoke test

`scripts/game_smoke.py` runs races in real BeamNG.drive and checks the whole chain: joining the test BeamMP server, `race_start`, countdown/GO, `ke_cp` checkpoints, finish (`ke_arrived`, or `ke_lap` for ring) and `race_finish` / `race_end` events. The format is selected with `--format` (`--scenario`); `--repeat` runs several races in one session.

The live server is never used: the script needs a separate disposable BeamMP server directory and a free port (default `30815`). The run is fully automatic — the script starts and closes the game and launcher itself, so it is suitable for nightly runs.

## Requirements

- Windows machine with BeamNG.drive and BeamMP Launcher installed.
- Node.js/npm once: `npm install -g agent-desktop` (window management and launcher start via [agent-desktop](https://github.com/vercel-labs/agent-desktop)).
- BeamNG.drive.ini with `userFolder`/`installPath` (usually `%LOCALAPPDATA%\BeamNG\BeamNG.drive.ini`) or the `--user-path`, `--game-exe`, `--launcher-exe` flags.
- SSH access to the POSIX host (Proxmox/CT) with the test server: `bash`, `base64`, `setsid`, `nohup`, `kill`; `BeamMP-Server` in the test server directory.
- For the first setup of a new directory — a separate BeamMP AuthKey from keymaster in an environment variable. The key is not stored in the repository and is not printed.

## Running

First-time setup of the test directory (uploads the current `main.lua`, `modules.json` and the built client zip, writes `ServerConfig.toml` and restarts the test server):

```powershell
$env:KUNETSKA_SMOKE_AUTH_KEY = "<disposable test server key>"
python scripts/game_smoke.py --ssh <user>@<host> --setup-server
```

Repeated `sprint` without overwriting the server code and client mod:

```powershell
python scripts/game_smoke.py --ssh <user>@<host>
```

Other formats and repeats:

```powershell
python scripts/game_smoke.py --ssh <user>@<host> --format ring --ring-laps 3 --repeat 2
python scripts/game_smoke.py --ssh <user>@<host> --format rally --repeat 3
python scripts/game_smoke.py --ssh <user>@<host> --format drag --repeat 2
python scripts/game_smoke.py --ssh <user>@<host> --format derby
python scripts/game_smoke.py --ssh <user>@<host> --format heat_final
```

Nightly set across all formats (stops on the first failed run, exit code `1`):

```powershell
foreach ($fmt in "sprint", "ring", "rally", "drag", "derby", "heat_final") {
    python scripts/game_smoke.py --ssh <user>@<host> --format $fmt --repeat 2
    if ($LASTEXITCODE -ne 0) { throw "game smoke failed: $fmt" }
}
```

Useful flags:

- `--format` (`--scenario`) — `sprint` (default), `rally`, `ring`, `drag`, `derby`, `heat_final`.
- `--repeat N` — number of separate races in one game session (default `1`); every repeat sends a new `START_RACE` and gets a new `race_id`. On any failure the script prints diagnostics and exits with code `1`; remaining repeats are skipped.
- `--ring-laps N` — lap count for `ring`, `2..5` (default `3`); written to the `ring_laps` fixture and checked against `ring_laps_done` on the server.
- `--remote-dir` (default `~/ke_smoke_server`), `--port` (`30815`), `--map` (`/levels/west_coast_usa/info.json`), `--game-host` (default: host part of `--ssh`), `--user-path`, `--game-exe`, `--launcher-exe`, `--timeout`, `--connect-timeout`, `--cp-delay`, `--no-desktop-cleanup`.

Every successful race prints `GAME SMOKE PASS`, with `run: i/N` for `--repeat`, then `race_id`, format, track, passed CP count, place, time, penalty, score and end reason; `ring` adds `laps: done/total`, `heat_final` adds `stage`. On failure — `SMOKE FAILED (format=..., repeat=i/N)`, server state and the `Server.log` tail, exit code `1`.

## Vote smoke (car vote)

`scripts/game_smoke_vote.py` is a separate single-client run for `car_pick_mode=vote`. It imports the transport and helpers from `scripts/game_smoke.py` but writes its own fixture: `settings.txt` with `car_pick_mode=vote` (the same `sprint` rules) and `active_pool.txt` with three vanilla models (`covet|race`, `etk800|844_250_A`, `pickup|d15_4wd_A`) and 12 fields from `dashboard/vanilla_stats.json`.

Run it after the initial directory setup with `game_smoke.py --setup-server`, or pass `--setup-server`:

```powershell
python scripts/game_smoke_vote.py --ssh <user>@<host> --remote-dir ~/ke_smoke_server --port 30815
```

Flags match the base smoke (except `--format`/`--repeat`/`--ring-laps`): `--ssh`, `--remote-dir`, `--port`, `--map`, `--game-host`, `--setup-server`, `--auth-key-env`, `--user-path`, `--game-exe`, `--launcher-exe`, `--timeout`, `--connect-timeout`, `--cp-delay`, `--no-desktop-cleanup`.

What it checks:

- the server starts `sprint` with `car_pick_mode=vote` and sends `ke_car_vote`; client Lua opens the overlay (`M._carVote.show == true`, at least 3 cards);
- the server is in phase `ready`, and `state.json` confirms `car_pick_mode=vote` and participants;
- the vote is cast through the global `ke_vote_car(model)` bridge for a model other than `covet` (preferring `etk800`); with a single participant the server closes the round immediately;
- the winner matches the chosen card: `state.car_model` and `state.car_config` equal the model and fixed config of the card, `race_start.car` equals the chosen car name; the overlay closes after `ke_prepare`;
- then the usual `sprint` chain: `racing`, `cp_total > 0`, checkpoints teleports, finish, `race_start`/`race_finish`/`race_end` with `reason=all_finished` and no DQ.

Success prints `GAME VOTE SMOKE PASS` and a summary (race_id, card count, chosen model and config, CP, place, time, end); failure prints `VOTE SMOKE FAILED`, server state, client vote state and the `Server.log` tail, exit code `1`.

Limitations: one client checks the overlay, one vote, early finish and the winner; ties, the 15-second run-off, vote changes and disconnects with several players are covered by the server harness (`scripts/tests/test_car_vote_server.py`, `scripts/tests/lua/car_vote_server_harness.lua`). Visual HUD rendering of the overlay is not checked by this run.

## Solo missions

For an automated solo mission check there is `scripts/game_smoke_missions.py` (see "Solo mission smoke" below); the manual scenario below covers what the smoke does not. First check the disabled module: with `modules.runtime missions=0` (or the `missions` module off in the Modules & plugins tab), after a server restart and client reconnect the Work screen shows "Solo missions are disabled", the Taxi, Delivery and Bus tiles do not start missions and send no `ke_mission_*`, and the server ignores mission events. Then enable the `missions` module (`modules.runtime missions=1`), restart the server and reconnect the client — missions work again.

1. On the Work screen start Taxi in a passenger car and Delivery in a pickup/van: offers arrive gradually (the first right away, the next every ~6 s, up to three); each card shows passenger/cargo, pickup → dropoff route, distance, ETA, fare, cargo weight for delivery and an "⚡ Urgent" label for urgent orders; the active card shows distance, fixed fare, a timer ("Grace period" after the soft deadline), cargo weight for delivery, a "Waiting: +N ₽" line when a waiting bonus has accrued, satisfaction and Cancel order. Check cancelling before acceptance: `abandoned` with no `mission_results` row and no failure in the profile, and that `runtime/mission_routes.txt` gains routes and survives a restart. On the panel's separate Work settings tab (not the Work tab) check the class lists, timeouts and the manual mod van class override (`mission_config.txt`); after saving, new classes/timeouts apply on the next mission start.
2. Accept an offer, drive to the pickup point and stop within 10 m before the client wait timer expires (otherwise `wait_timeout` and a failure). The doors/trunk open automatically for about 1.8 s; in taxi a dummy passenger appears (BeamNG 0.40+, no animation/no dummy fallback when the API is unavailable). Check the GPS route and ring marker (debug beam fallback); after the loading doors close the transport timer starts immediately and `loaded` carries the already known dropoff point and the current 6th field `trip_sec` (no dropoff point selection after loading).
3. Drive to the dropoff point (POI name up to 150 m or "Map point") and stop; after unloading check `end|score|stars|…|completed`, the early bonus / late penalty, the `{"ts","type":"mission_complete","data":{…}}` envelope in `runtime/events.ndjson`, the `mission_results` row (`kunetska.db`) and the score in `/api/p0/leaderboard` (overall and active season).
4. Check failure and timeout: taxi damage above `taxi_damage_limit` (default 50%, range 20..90; 90% in the smoke fixture) gives `score=0` with reason `passenger_left`; delivery damage does not abort the order — at 80–100% damage the cargo can still be delivered (`completed`) with reduced pay down to 0; cancelling an active mission gives `abandoned`, the client wait timer gives `wait_timeout`, the 1200 s safety timeout gives `timeout`. After an abnormal completion the HUD on the Work screen shows the reason. Verify `runtime/mission_stats.json` keeps driver stats after a restart and the active mission tariff takes priority over the stored one.

## Solo mission smoke

`scripts/game_smoke_missions.py` is an automated solo-mission game smoke in real BeamNG.drive. It reuses the transport and helpers of `scripts/game_smoke.py`, but works with a separate disposable BeamMP server directory (default `~/ke_smoke_missions_server`) and a free port (default `30816`), enables the `missions` module (`modules.runtime missions=1`) and writes a safe `mission_config.txt` (`events_enabled=0`, `no_show_chance=0`, `address_change_chance=0`, `multi_stop_enabled=0`, `multi_stop_chance=0`, `chaining_enabled=0`, `loading_timeout=45`, `pickup_grace=30`, `taxi_damage_limit=90`, `taxi_classes=passenger`, `delivery_classes=pickup_van`, `class_override=covet|passenger`). The live server is never used.

First-time directory setup and run:

```powershell
$env:KUNETSKA_SMOKE_AUTH_KEY = "<disposable test server key>"
python scripts/game_smoke_missions.py --ssh <user>@<host> --setup-server
```

Repeated run without overwriting the server code and client mod:

```powershell
python scripts/game_smoke_missions.py --ssh <user>@<host>
```

Flags: `--ssh` (required), `--remote-dir` (default `~/ke_smoke_missions_server`), `--port` (`30816`), `--map` (`/levels/west_coast_usa/info.json`), `--game-host` (default: host part of `--ssh`), `--setup-server`, `--auth-key-env` (default `KUNETSKA_SMOKE_AUTH_KEY`), `--user-path`, `--game-exe`, `--launcher-exe`, `--timeout` (mission phase timeout, 60 s by default), `--connect-timeout` (90 s), `--no-desktop-cleanup`.

What it checks:

- the client joins the test server and the `kunetskaEvents` extension loads with the `missions` module; the fixture has no car in free roam, so the script starts a short `sprint` until the car spawns, stops the race and falls back to a direct `covet|race` spawn if needed;
- `ke_mission_start('taxi')` starts the search and the client receives offers and routes; the script takes the first offer, validates its format and `order_id` and accepts it via `ke_mission_accept(order_id)`;
- the active mission reaches `to_pickup` with a non-empty tariff and passenger, a positive fare, positive `wait_limit`/`trip_limit`/`load_limit`, valid pickup/dropoff points and a tariff/passenger/points match with the offer (0.1 m tolerance; the same checks run in `to_dropoff`);
- teleports to the pickup point (stage `loading`) and to the dropoff point (stage `to_dropoff` after `loaded`, then `unloading`) until the mission completes; `LUA_MISSION_TELEPORT` places the car at `t.z+0.8` via `spawn.safeTeleport` and, if that fails/returns nothing or the position deviates on X/Y/Z (horizontally >3 m or `|Δz| > 3` m from `t.z+0.8`), repeats `setPositionRotation` to the same point, failing with `teleport failed` if the position still does not match; the teleport nudge only runs from the preceding stage (`to_pickup` → `loading`, `to_dropoff` → `unloading`);
- stage waits accept the target stage or any later one, or an already reset/inactive mission, so short `loading`/`unloading` stages missed between polls do not fail the run or trigger a wrong teleport;
- a new `mission_complete` event in `runtime/events.ndjson` with `reason=completed`, matching `format`/`tariff`, `score > 0`, `stars >= 1`, `distance > 0` and string `penalties`; the baseline of previous `mission_complete` events uses event signatures (survives journal rotation/truncation), journal reads retry transient SSH/read errors and a persistent read error fails the smoke; after completion the client resets the active mission.

Success prints `GAME MISSION SMOKE PASS` and a summary (offer, format, passenger, tariff, fare, pickup/dropoff points, distance, score, stars, reason, penalties). Failure prints `MISSION SMOKE FAILED: <reason>`, server state, client mission/offers/vehicle state and `beamng.log`/`Server.log` tails, exit code `1`.

Limitations: one client, one taxi mission and the `west_coast_usa` map; the smoke only covers taxi — bus (`bus`) and delivery (`delivery`) are not covered by this run, just like failures and timeouts, penalties, rare events, multi-stops, chaining, the profile and visual HUD (covered by the server/client harness and `scripts/tests/test_mission_*.py`). Windows, BeamNG, BeamMP Launcher, `agent-desktop` and SSH requirements match the main smoke.

## Scenarios and checks

The `settings.txt` fixture is built for the selected format: `race_format`, `checkpoints_enabled` (`1` for `sprint`/`rally`/`ring`/`heat_final`, `0` for `drag`/`derby`) and `ring_laps`; `active_pool.txt` and `modules.runtime` are shared (one car, `Ibishu Covet`, config `race`). `repair_mode=allow`, `cut_mode=off`, `cut_limit=0` stay for all formats because the run teleports the car between points.

- **`sprint`** — start `START_RACE|1|15|1`, wait for `racing` and `cp_total > 0`, teleport through every CP (8 m before the plane and 3 m after, then wait for server `cp_progress` growth), finish by teleporting past the finish plane. Checks `race_start` format `sprint`, `race_finish` (`disq=false`, `dnf=false`, `place>=1`, `cp_progress==cp_total`), `race_end` with `reason=all_finished` and no `dq` incident.
- **`rally`** — same CP/finish chain; the server picks the surface and stage itself (possibly with picker/library retries), `race_start` is logged on `GO`. Checks format `rally` in `race_start`.
- **`ring`** — `ring_laps` laps; each lap passes all CP (`1..cp_total`), then waits for the client ring cooldown (`_ringCooldown`), teleports to the start/finish plane and for intermediate laps waits for server `ring_laps_done` growth and `cp_progress` reset. The last lap waits for the minimum race time before finishing. Checks `race_start` format `ring`, `race_finish`/`race_end` events, `cp_progress==cp_total`, CP order across laps and `ring_laps_done` matching `--ring-laps`.
- **`drag`** — no CP (`cp_total` must be `0`); the client finds a 1/4 or 1/8 mile straight, the run waits for route readiness, waits for the minimum race time (the server rejects too early finish) and teleports past the finish plane. Checks `race_start` format `drag`, `race_finish` with `cp_progress==cp_total==0`, `race_end` `all_finished`, no DQ.
- **`derby`** — race format `derby` (`mode=derby`), no CP; finish by plane after the minimum race time, checks `race_start` format `derby`, `race_finish`/`race_end` and no DQ. Score/time are computed by the server; contacts, damage and shields are not checked.
- **`heat_final`** — with one client the server turns the event into stage `single` (fewer than three participants — one race without a final): checks `race_start` format `heat_final` with `stage=single`, CP/finish and the `race_finish`/`race_end` pair. The full "qualifying → 10 s pause → final" scenario needs at least three participants and is not covered by this single-client smoke.

## How it works

- **Desktop.** The script checks `agent-desktop status`, closes leftover BeamNG windows via `agent-desktop list-windows`/`close-app`, starts `BeamMP-Launcher.exe --no-launch --no-update --user-path <path>` via `agent-desktop launch` and waits for launcher port `4444`. If the launcher is already running, it is reused.
- **Game.** `BeamNG.drive.x64.exe` is started directly with `-userpath <path> -gfx d3d12 -gfxfallback -luastdin -flushLogErrors -nosfx -batch -noninteractive`. Lua commands go to the process stdin, the reply to `ke_smoke_ack.txt` in the BeamNG user `current` folder. Window focus, clicks, clipboard and the `~` console are not needed. One game session is reused for all `--repeat` runs.
- **Connect.** The script waits in `beamng.log` for `MPCoreNetwork.loginReceived`/`Login successful`, calls `extensions.MPCoreNetwork.connectToServer(host, port, "Kunetska Smoke Test", true)` from Lua, then waits in the test server log for `is now synced!` and for the map load in the client (`getMissionFilename()`).
- **Server.** Over SSH the script writes the fixture into the test directory (`settings.txt`, `active_pool.txt`, `modules.runtime`), starts `BeamMP-Server`, puts commands into `runtime/cmd.txt`, reads `runtime/state.json`, `runtime/players.json` and `runtime/events.ndjson`. `--setup-server` also uploads `main.lua`, `modules.json`, builds `Resources/Client/KunetskaEvents.zip` from `plugins/client/KunetskaEvents` and restarts the server. SSH commands are bounded by a timeout (`ssh_timeout` 20 s, file writes use `write_timeout` 120 s; a timeout or missing `ssh` raises `SmokeError`), `ServerConfig.toml` is written atomically with `0600` permissions (an existing file also gets `chmod 600`), a missing `events.ndjson` reads as `[]`, transient journal read errors are retried (`read_events_retry`), and a persistent read error fails the smoke.
- **Race detection.** After `START_RACE|1|15|1` the script waits for phase `racing` (for `drag`/`derby` without requiring `cp_total > 0`) and takes `race_id` from the active `state.json`, so a countdown cancelled by a route retry with its own `race_start`/`race_end` pair does not break the check. Before finishing it waits at least `5.2` s from `racing` so the server does not reject the finish as too early (`MIN_FINISH_SECONDS=5`, `3` for 1/8 mile).
- **Teleports.** CP — `spawn.safeTeleport` 8 m before the checkpoint plane and 3 m after with `_resetAfterTeleport(3)`. Finish — `spawn.safeTeleport` 2 m past the finish plane (by `finishNormal`) with the same reset; without a route/normal it uses `_preparedFinish`. For `ring` intermediate laps use the same finish teleport after all CP of the lap.
- **Shutdown.** The game is closed by the script process; if the script started the launcher, it closes it too. A launcher that was already running stays.

## Why not MCP BeamNG

The built-in BeamNG MCP server (`enableMcp`, port `29292`) opens the port and answers `GET /` in the tested build 0.41.0.0, but `GET/POST /mcp` requests hang (the HTTP handler is not picked up by the `mcp_server` extension). The transport is therefore `-luastdin`; when MCP is fixed it can be added as a separate transport without changing checks and fixture. Do not use `Ctrl+L` in the game: reloading Lua breaks the BeamMP session and kicks you from the server.

## Checks with multiple participants

Run these local tests from the repository root to simulate BeamMP events:

```bash
python -m unittest scripts.tests.test_client_pick scripts.tests.test_car_vote_server scripts.tests.test_ghost_client scripts.tests.test_ghost_server scripts.tests.test_heat_final -v
```

Use a disposable server to verify rendering and physics. Run these scenarios separately from the single-client script:

1. Connect two players with `hud=0` and ready-check enabled. Start with an empty layout on one client and an existing HUD on the other. Check that the lobby has no leaderboard and `/ke` leaves settings closed. Confirm readiness on both clients on the first race. Try `car_pick_mode=player`, then reconnect and try `vote`. Check that the prompts close on cancellation or start. In roulette mode the car should spawn without waiting for the animation. Repeat with `hud=1` and check the leaderboard.
2. From both clients, check that cars pass through each other for 12 seconds after the start and after recovery. Collisions should resume once the window expires. Stop a race during ghosting and check that the effect clears.
3. Run `heat_final` with three players. After qualifying and the break, the two best finishers should enter the final. Check that both stages have separate results in history.

## Limitations

The script checks the protocol and client logic of formats/checkpoints/finish, not driving physics. Teleports between CP create `route jump`, so the test `settings.txt` always has `cut_mode=off`, `repair_mode=allow`, `cut_limit=0`; the live server keeps its normal rules.

- one client, one car (`Ibishu Covet`, config `race`), one player, stock map `west_coast_usa`;
- spheres are off, `tracks_mode=generate`;
- `heat_final` checks only stage `single`; qualifying + pause + final (needs ≥3 participants) and two `race_start`/`race_end` pairs are not covered by this run;
- `derby` checks only start and finish without CP; ramming, damage/time/repair scoring and shields are not automated;
- `ring` uses CP teleports and the finish plane, not real laps; lap count and CP are checked, lap time and HUD are not;
- duels, ready-check, cut penalties, breakdown DNF, race/map proposals and race voting are not checked; car vote selection has its own `scripts/game_smoke_vote.py`;
- the existing BeamNG profile (`userFolder`) is used; for full isolation pass a separate `--user-path` with the BeamMP mod installed;
- when the format changes between runs on one test server, the last `finish_point.txt` is kept; the server rebuilds/reselects finish and start as needed (with retries);
- during a run the game occupies the screen/GPU of this machine; run it at night or when the computer is free;
- `agent-desktop` must work in the interactive user session (not from an SSH session/Session 0 service), otherwise `status` fails with UI Automation access denied.
