**English** | [Русский](../installation.md)

# Installation

You need a Linux server with BeamMP Server. The installers target Debian and Ubuntu: they use `apt-get`, `systemd` and `screen`.

## If BeamMP Server is already installed

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

The first argument is the BeamMP directory, the second is the dashboard directory. If you omit them, the installer uses `~/beammp` and `~/beammp-dashboard`.

## Install from scratch

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
BEAMMP_AUTH_KEY="your_key_from_keymaster" WITH_DASHBOARD=1 \
  bash deploy/install_beammp_server.sh ~/beammp
  # The script selects the Linux binary for this OS/architecture: Ubuntu
  # 22.04/24.04 or Debian 12/13, x86_64/arm64 (BeamMP-Server.<os>.<version>.<arch>).
  # The Windows binary (.exe) is unsupported and planned only.
```

The script downloads the latest BeamMP Server release, creates `ServerConfig.toml`, a systemd unit, and opens the port in ufw if it is active. With `WITH_DASHBOARD=1` it then calls `deploy/install.sh`, installs the dashboard with mods (opening the dashboard port in ufw too when ufw is active) and restarts the server so `KunetskaEvents` is loaded.

Without `WITH_DASHBOARD=1` only the server is installed. You can add the dashboard and mods later with plain `install.sh`.

## What install.sh does

1. Installs the packages `python3`, `python3-venv`, `python3-pip`, `python3-pam`, `zip`, `screen`.
2. Copies the dashboard to `DASHBOARD_DIR`: `app.py`, `p0_backend.py`, domain `p0_*.py` (`p0_core.py`, `p0_history.py`, `p0_analytics.py`, `p0_manifest.py`, `p0_backups.py`, `p0_modules.py`, `p0_calendar.py`, `p0_presets.py`, `p0_crash.py`, `p0_mods.py`, `p0_admin.py`, `p0_scheduler.py`, `p0_runtime.py`), `panel_api.py`, `server_control.py`, `mods_api.py`, `events_api.py`, `events_journal.py`, `events_state.py`, `track_api.py`, `map_vote.py`, `race_configs.py`, `race_proposal.py`, `audio_module.py`, `audio_store.py`, `background.py`, `db.py`, `fsutil.py`, `game_admins.py`, `moderation.py`, `notify.py`, `proxy.py`, `metrics.py`, `mod_versions.py`, `prometheus.py`, `track_library.py`, templates, static files (`tokens.css`, `p0.css`, `app.css`, `app-*.js`, `p0.js`, `audio.js`, `i18n.js`, `i18n/*.json` and previews), `vendor/tomli` for Python 3.10, `requirements.txt`, `vanilla_power_ps.json`, `vanilla_transmission.json`, `vanilla_stats.json` and `scripts/verify_ui.py`.
3. Creates a virtual environment with `--system-site-packages` so the system `python3-pam` is visible, then installs the dependencies.
4. Copies the server mod to `Resources/Server/KunetskaEvents/`: `main.lua` and `modules.json`. The installer does not create `modules.runtime`: the dashboard writes it.
5. Builds the client zip from `scripts`, `lua`, `art`, `ui` and `settings` into `Resources/Client/KunetskaEvents.zip`. No audio is bundled. A separate `KunetskaMusic.zip` is built by the dashboard when tracks are uploaded. If prebuilt `KunetskaWinter*.zip` files are present in `plugins/client/winter/`, the installer copies them to `Resources/Client/` and removes the old `KunetskaWinterMods.zip` and stale `KunetskaWinterMod_*.zip`; these packs are not stored in git and are built locally with `scripts/build_winter_packs.py` (see `plugins/client/winter/README.md`).
6. Adds a sudoers rule for `systemctl start`, `stop` and `restart` on the BeamMP service.
7. Creates and starts `beammp-dashboard.service` and opens `DASHBOARD_PORT/tcp` in ufw if ufw is active.

`app.py` serves the panel through Waitress when the package is installed. It is listed in `requirements.txt`, so `install.sh` and Docker install it with Flask. Without Waitress the built-in Flask server is used. `DASHBOARD_THREADS` sets the number of Waitress threads and defaults to 8.

`audio_module.py`, `audio_store.py` and `static/js/audio.js` are an optional music module. If `audio_module.py` is not copied (or `KUNETSKA_AUDIO=0` is set in `beammp-dashboard.service`), the panel and the rest of the API keep working, `/api/audio/*` returns 404, and the “Race music” card stays hidden.

If `dashboard/vanilla_transmission.json` was not copied, the installer warns: the transmission filter then accepts every config.

## Moving old bundled music

Releases before `v1.1.22` shipped the race, night, dynasty and mystery tracks inside `KunetskaEvents.zip`. The current release does not. To keep that music:

1. Take the old `KunetskaEvents.zip` from a backup or an old tag.
2. Extract `art/sound/race/*.ogg`, `art/sound/ke_night.ogg`, `art/sound/ke_dynasty.ogg` and `art/sound/ke_mystery.ogg`.
3. Open Mods → Race music in the dashboard. Upload the race tracks in order, then one track for night, dynasty and the `???` sphere.
4. The panel builds `Resources/Client/KunetskaMusic.zip`. Restart `beammp` and ask players to reconnect.
5. Do not commit the audio to git. Keep it in `dashboard/data/audio/` or a local backup.

The same card accepts new tracks at any time. A second upload to the night, dynasty or `???` slot replaces the previous track; race tracks are appended to the playlist.

## Data and state

The installer copies code over the old directory and does not delete accumulated data. What lives next to it:

| Path | What is there |
|---|---|
| `DASHBOARD_DIR/data/kunetska.db` | SQLite: race history, solo mission results (`mission_results`), profiles, seasons, race and Work presets (`mission_presets`), calendar, roles and audit |
| `DASHBOARD_DIR/backups/` | archives of `ServerConfig.toml` and `Resources/Server`; automatic copies taken before a restart carry an `auto` marker in the name, the five newest are kept |
| `DASHBOARD_DIR/data/bundle_snapshots/` | manual snapshots of `main.lua`, `modules.json`, `settings.txt` and the client zip |
| `DASHBOARD_DIR/data/audio/` | uploaded music files and `manifest.json` |
| `DASHBOARD_DIR/data/notify.json` | notification URL, token, proxy and event switches |
| `DASHBOARD_DIR/data/metrics.db` | CPU, RAM and player samples for the last 24 hours |
| `DASHBOARD_DIR/.dashboard_secret` | session secret |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/modules.runtime` | module runtime flags, written by the dashboard |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/time_state.json` | time base, freeze and day length |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/mission_stats.json` | Work driver stats (taxi, delivery, bus) keyed by durable UID (`b:`/`n:`; legacy name-keyed records are read as a fallback and claimed for a confirmed `b:`), survives a restart; reloaded without a restart by the `MISSION_STATS_RELOAD` command (`KE.mission.loadStats()`), and a player's record is removed by `RESET_PLAYER_STATS|<req>|<uid>|<name_hex>` from the "Reset statistics" button in the UID card (only `state.mission_stats[uid]`; legacy by name only when no other durable record has the same normalized name; in the DB after the ack only rows with the exact `driver_uid`/`driver_key` are deleted) |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/player_reset_ack.txt` | server acks for player stats reset: `<req>|<status>|<removed>` lines (`status` ∈ `ok|partial|error`, `req` — `[A-Za-z0-9_-]{1,32}`), last ~20 lines, atomic write (up to 3 attempts; on failure the queue is kept in `state.player_reset_pending_acks` and published by `flushPlayerResetAcks` in `KE.mission.tick`); `ok` only when `persistStats()` and, when needed, `saveLeaderboard()` succeed, `partial` when the rollback fails; the panel confirms the reset by the ack for its `req` |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/leaderboard.txt` | legacy race leaderboard by exact player name (`name|wins|podiums|finishes|best_time`), rewritten atomically by the server (temp + write/close checks + rename; the original stays on failure); `RESET_PLAYER_STATS` matches entries by the normalized key (`|`, `\r`, `\n` → space) and removes one only when it matches exactly once and no other durable record has the same name; the file is untouched when there is no match |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/mission_uid.salt` | stable player UID hash salt (32 hex from `/dev/urandom`, fallback only when unavailable): created on first server start atomically (temp+rename, `write`/`close` checks), not committed to git, never logged or exposed in the API/events; a corrupt/unreadable existing salt is not overwritten or rotated — an error is logged and durable `b:`/`n:` UIDs are disabled (`p:` is used); back it up with the DB and stats — losing it changes future `b:` UIDs |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/mission_config.txt` | Work settings: classes, timeouts, mod vehicle overrides (written by the panel); optional bus `bus_*` keys are read by the server from the same file; the panel does not show them in the UI/API/presets yet and ignores `bus_*` passed in POST/presets, but preserves existing valid manual `bus_*` lines when saving settings or applying presets (int keys are clamped to the key's range, e.g. `bus_route_max_km` 1..100: `120` → `100`, `0` → `1`; non-numeric/`NaN`/`Inf` values are ignored and do not overwrite a valid one) |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/vehicle_classes.txt` | model classes for taxi/delivery/bus checks (`model|class`) |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/mission_routes.txt` | shared solo mission route library (map binding, `uses`; distance is clamped by `clampRouteDistance`: 50..15000 m and at most `min(15000, max(straight×12, straight+1500))`, while ETA is recanonicalized from distance on load via `routeEtaFor(dist) = clamp(round(dist / 12), 10, 1800)` with `MISSION_TRIP_SPEED=12`; `clampRouteEta(eta, dist)` ignores saved/client eta — old rows with `eta=900`/`dist=5000` get 417), survives a restart |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/bus_routes.txt` | bus route library (`m` lines — line counters per map, `s` — high-water id, `r` lines — routes with line number, signature, `uses` and directions), written atomically only by the server; `loadRoutes` is transactional and keeps the max of current and file `bus_line_next` per map (including maps with no lines in the file) and `bus_route_seq = max(current, s|, max id)`; when counters change or `s|` is missing it atomically persists the raised `m|`/`s|` via `persistRoutes()` before returning success (on write failure it rolls state back and returns `false` without `prune`); `persistRoutes` keeps `m`/`s`/`r`, so ids and line numbers are never reused after delete/clear/restart; up to 300 routes per map; the panel lists routes on the Work tab (`GET /api/p0/missions/bus-routes`) and deletes one/all through the server commands `BUS_ROUTE_DELETE|<id>|<req>`/`BUS_ROUTES_CLEAR|<req>|<snapshot_max_id>` via the `DELETE` API (without editing the file directly; clear accepts the `snapshot_max_id` query and removes only `id <= snapshot_max_id`, newer routes remain; final audit before re-reading the file, with a re-read failure returning 200 and `refresh_failed:true`); the server also accepts `BUS_ROUTES_RELOAD`; `loadRoutes` checks only absolute format bounds without the current `bus_route_max_km`/`bus_stops_max`: `parseDirection` (`maxDist=100000`, up to 6 stops, ETA 10..14400, flags `s`/`m`/`f`, stop order/count, ring closure, `leg_m`/geometry/`dup_stops`/`approx_mismatch`, leg sum in tenths with tolerance ≤10, `distance` 100..100000) and the direction pair via `directionsMatch` (linear — reverse order ±2 m; ring — shared start/closure and reverse order of unique stops); broken/mismatched rows are ignored; a cold load (`prev == nil`) accepts legacy lines with ETA 10..29, unchanged existing lines keep their version and legacy ETA minimum 10, changed ones require `max(30, ceil(dist/40))`; current limits act in `directionAllowed` for offer issue/accept/continuation; versions grow globally via `state.bus_route_version_seq`/`nextRouteVersion()`, deletion does not decrease the sequence); after delete/clear/reload `pruneMissions` removes offers/continuation of deleted lines and, when a browsing player has no offers left (including after a line update via `refreshRouteMissions`), sends an empty `bus_offers|`, deletes the session and sends `bus_idle|<shift_trips>|<shift_total>` |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/bus_routes_ack.txt` | server acks for bus route delete/clear: `<req>|<status>|<removed>` lines (`status` ∈ `ok|missing|error`, `req` — `[A-Za-z0-9_-]{1,32}`), last ~20 lines, atomic write via `KE.bus.writeAck` (up to 3 attempts; on failure the entry goes to `state.bus_pending_acks` and `KE.bus.flushAcks` at the start of `KE.bus.tick` publishes the batch; an empty queue writes no file); the panel confirms `DELETE` operations by the ack for its `req` |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/moderation.json` | bans and whitelist, managed by the panel |
| `BEAMMP_DIR/Resources/Client/KunetskaMusic.zip` | generated music client mod, rebuilt from the audio manifest |
| `BEAMMP_DIR/Resources/Client/KunetskaWinter*.zip` | winter config packs, built locally and not committed to git |

`modules.runtime` is a simple projection of `modules.json` for Lua. If the file is missing, the server treats every module as enabled. You do not need to edit it by hand: a toggle in the dashboard rewrites the file together with the manifest.

`kunetska.db` is created on the first dashboard start. The path can be overridden with `KUNETSKA_DB_PATH`, the backup directory with `KUNETSKA_BACKUPS_DIR`. Both variables go into `beammp-dashboard.service` if you need another path.

## Authorization

The dashboard checks system Linux accounts through PAM. The module comes from the `python3-pam` package:

```bash
sudo apt install python3-pam
```

By default `deploy/install.sh` allows the user who runs the installation (`SUDO_USER` or the current user) and writes that login to `beammp-dashboard.service` as `DASHBOARD_ALLOWED_USERS`. If the variable is not set, the dashboard allows only the user running its process. The list can be overridden in `beammp-dashboard.service` or through the installer environment:

```ini
Environment=DASHBOARD_ALLOWED_USERS=youruser,otheruser
```

Additional parameters:

```ini
Environment=DASHBOARD_PAM_SERVICE=login
Environment=DASHBOARD_SECRET=<long_random_key>
Environment=DASHBOARD_SECRET_FILE=/home/youruser/beammp-dashboard/.dashboard_secret
```

The session secret is created automatically in `.dashboard_secret` in the dashboard directory and is not committed to git.

### Local panel users

An admin can create panel-only accounts at System → Access → Users. They are not Linux accounts: the password is stored as a hash in `kunetska.db`. Three roles are available: `admin`, `operator` and `viewer`. A local account does not need to be in `DASHBOARD_ALLOWED_USERS`, because an admin created it explicitly. If a local account has the same name as a PAM account, the local password wins and PAM is not tried. Disabling or deleting a local account ends its session on the next request. The last enabled admin cannot be removed or demoted, and nobody can delete their own account.

Panel-only accounts are a second door, not a replacement for PAM. Keep the Linux account for server access and use local accounts for people who only need the dashboard.

## Environment variables

| Variable | Default | What it does |
|---|---|---|
| `BEAMMP_DIR` | `~/beammp` | Path to BeamMP Server |
| `BEAMMP_SERVICE` | `beammp` | systemd service name |
| `BEAMMP_SCREEN` | `beammp` | screen session name |
| `DASHBOARD_HOST` | `0.0.0.0` | Dashboard host |
| `DASHBOARD_PORT` | `8080` | Dashboard port |
| `DASHBOARD_THREADS` | `8` | Waitress worker threads |
| `DASHBOARD_ALLOWED_USERS` | installer/panel process user | List of PAM users |
| `DASHBOARD_PAM_SERVICE` | `login` | PAM service |
| `DASHBOARD_SECRET` | none | Session secret, better kept in a file |
| `DASHBOARD_SECRET_FILE` | `.dashboard_secret` in the dashboard directory | Path to the secret file |
| `DASHBOARD_TRUSTED_PROXIES` | empty | Proxies trusted in `X-Forwarded-For` |
| `DASHBOARD_TLS` | unset | `1` sets the `Secure` flag on the session cookie for use behind an HTTPS proxy |
| `KUNETSKA_DB_PATH` | `DASHBOARD_DIR/data/kunetska.db` | SQLite file with history and dashboard settings |
| `KUNETSKA_BACKUPS_DIR` | `DASHBOARD_DIR/backups` | Server backup directory |
| `KUNETSKA_AUDIO` | `1` | Optional music module; `0` disables `/api/audio/*` and the music card |

The from-scratch installer reads a few more variables:

| Variable | Default | What it does |
|---|---|---|
| `BEAMMP_AUTH_KEY` | empty | Key from keymaster.beammp.com |
| `BEAMMP_NAME` | `BeamMP Server` | Server name |
| `BEAMMP_PORT` | `30814` | Game port |
| `BEAMMP_MAX_PLAYERS` | `10` | Maximum players |
| `BEAMMP_MAP` | `/levels/west_coast_usa/info.json` | Starting map |
| `BEAMMP_PRIVATE` | `true` | Server privacy in the list |
| `BEAMMP_SERVICE` | `beammp` | systemd service name |
| `WITH_DASHBOARD` | `0` | Install the dashboard and mods together with the server |

## Update

```bash
cd beammp-suite
git fetch --tags
git checkout v1.8.6
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Before updating, make a backup and a bundle snapshot on the "System and access" tab. A backup covers `ServerConfig.toml` and `Resources/Server`, and with the full archive checkbox it also covers client zips. The dashboard SQLite database is not included: if history and roles matter, copy `dashboard/data/kunetska.db` separately.

The installer restarts the dashboard itself and leaves `data/`, `backups/` and `.dashboard_secret` alone. `beammp` must be restarted so the server picks up the new mod and the new `modules.runtime`. After a client zip update, players must reconnect or they keep the old HUD.

`install.sh` keeps the module enablement from the previous `modules.json` and rebuilds `modules.runtime`. If there was no manifest yet, it is created with default flags. After an update, check the "Modules & plugins" tab: if the set needs to change, flip the flags and restart `beammp`.

## Backup and rollback

Full server backup:

1. Open "System and access".
2. Make a backup with the full archive if you also need the client zips.
3. Make a bundle snapshot: it holds `main.lua`, `modules.json`, `settings.txt` and the client zip.
4. Copy `dashboard/data/kunetska.db` separately if you need history.

The panel takes an automatic backup on its own: before every restart it initiates — power control, schedule, config save, mod and plugin upload or removal, bundle rollback. Those copies live in `backups/` as `kunetska-auto-<stamp>-<id>.tar.gz`, the five newest are kept and they never remove manual backups or bundle snapshots. Client zips are not part of the automatic archive, use a manual backup with the full archive for them.

Code rollback:

```bash
cd beammp-suite
git checkout v1.0.0
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Restore the backup or the bundle snapshot before rolling back the code: `v1.0.0` no longer has the "System and access" tab. Restore overwrites files from the archive: `ServerConfig.toml`, `settings.txt`, `modules.json`, `modules.runtime`, `time_state.json` and the rest of the mod files. Files that were not in the archive stay on disk.

If you only roll back the mod, a snapshot and a `beammp` restart are enough. Note that `install.sh` from `v1.0.0` copies the old `main.lua` but leaves `modules.json` alone: that tag does not have it, so the file from `v1.1.22` stays. The old server simply does not read it.

In `v1.0.0` the dashboard has no `p0_backend.py` and no SQLite yet. After a code rollback the `kunetska.db` database stays on disk and does not bother the old dashboard; it is needed again when you return to `v1.1.22`. If the database does not open in the new version, restore a copy taken before the update.

## CPU

`ps %cpu` on Linux counts per core: 100% is one full core, and three cores cap at 300%. The panel and `/metrics` show the raw value next to the share of all cores.

BeamMP writes a lot to stdout. Left in the `screen` pty, the wrapper spends a noticeable share of a core relaying it. Our units send the server's stdout and stderr to `/dev/null`; BeamMP writes its own `Server.log`. The unit should look like this:

```ini
ExecStart=/usr/bin/screen -DmS beammp /bin/sh -c 'exec /path/to/BeamMP-Server >/dev/null 2>&1'
```

Use your own binary path. Then `sudo systemctl daemon-reload && sudo systemctl restart beammp`. A fresh `install_beammp_server.sh` creates the unit with this redirect.

## Check

```bash
systemctl status beammp
systemctl status beammp-dashboard
journalctl -u beammp-dashboard -n 50 --no-pager
grep -a KunetskaEvents ~/beammp/Server.log | tail -3
ls -l ~/beammp/Resources/Server/KunetskaEvents/modules.runtime
ls -l ~/beammp-dashboard/data/kunetska.db
```

The server log should contain the line `[KunetskaEvents] Server plugin initialized!`. The dashboard opens at `http://<server-ip>:8080`.

If `modules.runtime` is missing, the server treats every module as enabled, and dashboard health shows a warning. The file appears after the first toggle. If `kunetska.db` is missing, the dashboard creates it on start.

If the dashboard does not start, check `journalctl -u beammp-dashboard`. If the power buttons do not work, check `/etc/sudoers.d/beammp-dashboard`.

## See also

- [Web dashboard](dashboard.md)
- [Client mod and HUD](client-mod.md)
- [Races, derby and spheres](events.md)
