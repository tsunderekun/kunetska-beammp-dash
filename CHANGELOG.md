# Changelog

All notable changes to Kunetska BeamMP Dashboard & KunetskaEvents are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the repository tags. Detailed notes for recent releases are in `docs/releases/` and `docs/en/releases/`.

## [Unreleased]

### Added

- Solo missions: Beam.Taxi and Beam.Delivery. Players start a mission from the HUD Work screen; the client picks three pickup points on the road network (near 200–500 m, mid 500–1200 m, far 1200–3000 m) and the server sends three offers with different passengers or cargo. The driver chooses a card, and an order can be cancelled before acceptance without a failure. Taxi is limited to passenger cars (`passenger`), delivery to pickups and vans (`pickup_van`); unknown models and a missing `vehicle_classes.txt` fail open. The server validates pickup (0–3500 m) and dropoff (≤4000 m from pickup, ≤12000 m from player) points, 2D arrival within 10 m, and offer/active timeouts.
- Mission flow: the mod opens and closes the doors and trunk itself through `latchesOpen`/`latchesClose` (~1.8 s; fallback without animation), seats a dummy passenger via `gameplay_seatOccupants.setDummyOccupant` on BeamNG 0.40+ (fallback without dummy), then the client picks the dropoff point 500–3000 m away. The destination shows the nearest POI name (up to 150 m) or "Map point"/«Точка на карте». The target uses a native `ringMarker` like the race finish (debug beam fallback), the GPS shows the route, and the HUD card panel shows distance, fare, stars and Cancel order.
- Solo mission scoring: tariffs by engine power in PS (Economy ≤100, Comfort ≤200, Comfort+ ≤300, Business >300; delivery always Cargo), 5 stars, −1★ for a damage event >3% and −1★ for harsh driving above 18 m/s² reported at most once every 2 s (minimum 1★, +0.5% damage). A taxi passenger leaves above 50% damage and the mission pays zero; delivery cargo scales the fee by condition (100−damage)% and is destroyed above 80% damage.
- Mission results write a wrapped `{"ts","type":"mission_complete","data":{…}}` event to the journal, land in `mission_results` and count in the overall and active-season leaderboard. Driver stats persist in `runtime/mission_stats.json` by player name for the HUD driver profile (total missions, earnings, average stars, best streak and failures). Solo missions are a separate optional `missions` module on the Modules & plugins tab (applies after a server restart and client reconnect); with `missions=0` the server ignores all mission handlers and does not tick active missions, the client receives `missions=0` in `ke_modules`, shows "Solo missions are disabled" on the HUD Work screen and sends no `ke_mission_*`. The dashboard has a separate Work tab with the mission summary, latest missions and top drivers from `mission_results` via `GET /api/p0/missions`, and shows a banner when the module is off while keeping saved statistics.
- The HUD is split into two switchable screens: "Races" (leaderboard, proposals, duels) and "Work" (solo missions). `‹` and `›` buttons in the header toggle between them. The screen auto-switches to Races when the player joins a race and to Work when a mission starts.

### Changed

- Solo missions are controlled only by the `missions` module in Modules & plugins: the missions checkbox in Race settings and `missions_enabled` in `/api/events/pool` are removed (an extra key in old files is ignored).

### Fixed

- With the HUD disabled, players can still confirm readiness, choose a car and vote on their first race. Cars spawn without waiting for the hidden roulette animation.
- Calendar races with auto-start off now wait for the organizer to click Start. Check existing events after upgrading: enable auto-start for races that should run unattended with two or more players. Chat reminders state the start mode.
- New `KunetskaEvents.zip` builds record their version in `info.json`. The mod list warns when client and server versions differ and shows a dash for older archives without metadata.
- Dashboard tests use temporary storage and skip background workers to keep test writes out of server files.
- A drag race's finish label no longer leaks into the next derby or heat-final race record, and the saved finish point file never stores the ephemeral drag label.

## [v1.8.6] - 2026-12-26

Detailed notes: [English](docs/en/releases/v1.8.6.md) · [Russian](docs/releases/v1.8.6.md).

### Added

- Estimated mod vehicle stats from `.pc` and jbeam torque curves (`power_source='jbeam_config'`), Gazelle classified as `pickup_van`; power filters work for M0 Platform and Gazelle Next NN.
- Optional `ke_car_stats` event for HUD race-intro power/class for mods without `Power` in `info_*.json`.
- Default dashboard theme BeamNG Classic; polished Liquid Glass and Material You 3 themes; theme picker with `optgroup` and swatch.
- Panel accessibility/motion wave 1 and P2: skip-link, unified `page-title`/H1, DOM visual order without CSS `order`, compact sidebar with scroll fade, calm live regions/inline errors, animated modals/chat with immediate focus return, sr-only table labels, System sub-tabs, compact Races with collapsible rules/pool, notification groups/chips, chat announcement labels, palette moved to `tokens.css`.
- Linux-only BeamMP Server asset selection by `/etc/os-release` and architecture in `install_beammp_server.sh` and Dockerfile; Windows is planned only.
- Open-source docs cleanup: README rewrite, `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, issue/PR templates, release notes v1.4+ kept, private data removed.
- PAM allowlist defaults: installer adds the installing user; without `DASHBOARD_ALLOWED_USERS` the panel allows its process user instead of hardcoded `ladmin`; `sudo` installs restore directory ownership to the service user.
- New Kunetska logo (`docs/logo.svg`, 512×512 `docs/logo.png`) at the top of every README; custom panel logo appears next to the server name in the sidebar only after upload, keeps theme-based rounding and hides again on reset.
- Open-source positioning for all BeamMP servers (private, community or public) in README translations and project docs; refreshed docs screenshots and repository social preview; `marketing/` ignored by git.

### Fixed

- Idle/finished time refresh in `state.json`; checkpoint matching and `ke_cp_realign` on self-overlapping tracks; `self_overlap` and `ring_overlap` route rejection; ring overlap helper compatible with BeamNG `vec3` userdata.
- Unified calm race-config chips (neutral source badge, accent only for applied config) and single desktop scroll container in the content pane (second page scrollbar removed).
- Status page cleared of visual duplicates: sr-only H1, no default sidebar logo or server address, redundant Players/Map/Race tower removed, compact single-row status rail; port removed from the rail, uptime label shown instead of “running”, green status dots on Online, LIVE and the mobile ONLINE badge removed, and the status header plus Load graphs merged into one block while keeping the top strip colour.
- HUD app is auto-added before the first race (extension load, modules handshake, mission start, ready-check, car pick/vote, track rating, `/ke`) with retries and late-mount state replay, so ready-check and pre-race overlays show on the first race of a session.

## [v1.8.5] - 2026-12-25

Detailed notes: [English](docs/en/releases/v1.8.5.md) · [Russian](docs/releases/v1.8.5.md).

### Added

- Car vote mode (`car_pick_mode=vote`) stabilization: monotonic vote deadline, acknowledged "Your vote", reused cards for the same `seq`, clear picker/vote overlay separation.
- Power class and two-row stats on picker and vote cards; readable cards outside the active turn.
- Diagram set `docs/diagrams/` (runtime files, race lifecycle, car vote) and RU/EN documentation sync tests.

### Changed

- Frozen `car_pick_mode` per race; late join and retry behavior aligned across `random`, `player` and `vote`.
- Hardened built-in BeamMP event guards, `cmd.txt.append` queue, `events.ndjson.<epoch>-<seq>` rotation, `events_state` freshness checks, shared event journal reader.
- Dashboard security: phase 1 CSP, CSRF checks on `Origin`/`Sec-Fetch-Site`, right-most `X-Forwarded-For` hop, bounded login-failure table, SSRF validation for notification URLs, private runtime fallback.
- UI refresh: sentence case headings, primary only on the applied config, compact action buttons, refreshed screenshots.

### Fixed

- Vote/picker UI reliability and server event guards; post-release hotfixes are listed in v1.8.6.

## [v1.8.4] - 2026-12-25

Detailed notes: [English](docs/en/releases/v1.8.4.md) · [Russian](docs/releases/v1.8.4.md).

- Added the third car-pick mode `vote`: shared random list of up to 9 cars, fixed config per card, 20-second round, live anonymous counts, voice changes, tie rerun for 15 seconds with 3+ votes, winner through the regular `random` path.
- Added `ke_car_vote` / `ke_vote_car` events and `KunetskaCarVote` HUD overlay.
- Fixed TCP teleport route-matcher anchor after recovery/repair.

## [v1.8.3] - 2026-12-24

Detailed notes: [English](docs/en/releases/v1.8.3.md) · [Russian](docs/releases/v1.8.3.md).

- Fixed first-checkpoint matching on self-intersecting routes: without an anchor, the matcher prefers the earlier outgoing leg.

## [v1.8.2] - 2026-12-24

Detailed notes: [English](docs/en/releases/v1.8.2.md) · [Russian](docs/releases/v1.8.2.md).

- Added the sphere sounds volume slider (0–100%, step 5) to `/ke`, stored in `kunetskaEvents_sounds.json`.
- New race playlist assembled into `KunetskaMusic.zip` through the optional audio module.

## [v1.8.1] - 2026-12-24

Detailed notes: [English](docs/en/releases/v1.8.1.md) · [Russian](docs/releases/v1.8.1.md).

- HUD car picker 3x3 grid: up to 3 columns and 3 visible rows, vertical scroll for more cars, narrow panels shrink to 2 or 1 column.

## [v1.8.0] - 2026-12-24

Detailed notes: [English](docs/en/releases/v1.8.0.md) · [Russian](docs/releases/v1.8.0.md).

- Car picker v2: fixed config and seed per card, specs and previews from `vanilla_stats.json`, mod `info_<config>.json` and zip previews, 12-field `active_pool.txt`, turn order with 30-second turns and ±15% power window.
- Added `scripts/generate_vanilla_stats.py` and `dashboard/vanilla_stats.json`.

## [v1.7.0] - 2026-12-24

Detailed notes: [English](docs/en/releases/v1.7.0.md) · [Russian](docs/releases/v1.7.0.md).

- Track ratings after races (HUD vote, SQLite `track_votes`, smoothed rating and exploration bonus, rating in the track library).
- Player car choice (`car_pick_mode=player`), per-player `ke_prepare` and abilities by chosen car.
- Fixed duplicate client toasts.

## [v1.6.2] - 2026-12-24

Detailed notes: [English](docs/en/releases/v1.6.2.md) · [Russian](docs/releases/v1.6.2.md).

- Car picker reliability, finish handling and LuaJIT headroom.

## [v1.6.1] - 2026-12-24

Detailed notes: [English](docs/en/releases/v1.6.1.md) · [Russian](docs/releases/v1.6.1.md).

- Race settings tab, format reliability and nightly game smoke script.

## [v1.6.0] - 2026-12-23

Detailed notes: [English](docs/en/releases/v1.6.0.md) · [Russian](docs/releases/v1.6.0.md).

- Unified race configs (rules and pool characteristics) and config-based race proposals.

## [v1.5.8] - 2026-12-23

Detailed notes: [English](docs/en/releases/v1.5.8.md) · [Russian](docs/releases/v1.5.8.md).

- Dynasty sphere FPS fix and event track loudness alignment.

## [v1.5.7] - 2026-12-23

Detailed notes: [English](docs/en/releases/v1.5.7.md) · [Russian](docs/releases/v1.5.7.md).

- Shared ring route and reliable checkpoints.

## [v1.5.6] - 2026-12-23

Detailed notes: [English](docs/en/releases/v1.5.6.md) · [Russian](docs/releases/v1.5.6.md).

- Ring checkpoints from the grid start.

## [v1.5.5] - 2026-12-23

Detailed notes: [English](docs/en/releases/v1.5.5.md) · [Russian](docs/releases/v1.5.5.md).

- Drag finish direction, rally runoff and ring picker fixes for real maps.

## [v1.5.4] - 2026-12-22

Detailed notes: [English](docs/en/releases/v1.5.4.md) · [Russian](docs/releases/v1.5.4.md).

- Duel finish direction and stuck-duel fix.

## [v1.5.3] - 2026-12-22

Detailed notes: [English](docs/en/releases/v1.5.3.md) · [Russian](docs/releases/v1.5.3.md).

- Single-sided map graph normalization for ring and rally on real map graphs.

## [v1.5.2] - 2026-12-22

Detailed notes: [English](docs/en/releases/v1.5.2.md) · [Russian](docs/releases/v1.5.2.md).

- Ring and rally pickers on race-park maps; track library fill.

## [v1.5.1] - 2026-12-22

Detailed notes: [English](docs/en/releases/v1.5.1.md) · [Russian](docs/releases/v1.5.1.md).

- Split `p0_backend.py` into domain `p0_*.py` modules behind a compatibility facade; installer and Docker fixes; graph cleanup.

## [v1.5.0] - 2026-12-22

Detailed notes: [English](docs/en/releases/v1.5.0.md) · [Russian](docs/releases/v1.5.0.md).

- Floating chat, named tracks, HUD palette, core cleanup and fresh screenshots.

## [v1.4.0] - 2026-12-22

Detailed notes: [English](docs/en/releases/v1.4.0.md) · [Russian](docs/releases/v1.4.0.md).

- HUD duels; removed Hot Potato and the free-roam Fun tab.

## Earlier history

- v1.3.0: single-sided map graph and ring/rally groundwork.
- v1.2.0–v1.2.1: track library cache and rotation improvements.
- v1.1.0–v1.1.99: time sync, module registry, fairness rules, notifications, panel pages, car picker groundwork, ring format, ghosting, calendar auto-start, mobile layout and HUD polish. The detailed v1.1–v1.3 release files were retired from the repository; they remain available in the git history and tags.
- v1.0.0: initial P0 dashboard and KunetskaEvents release.
