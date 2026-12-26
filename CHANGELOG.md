# Changelog

All notable changes to Kunetska BeamMP Dashboard & KunetskaEvents are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the repository tags. Detailed notes for recent releases are in `docs/releases/` and `docs/en/releases/`.

## [v1.8.5] - 2026-12-25

Detailed notes: [English](docs/en/releases/v1.8.5.md) · [Russian](docs/releases/v1.8.5.md).

### Added

- Car vote mode (`car_pick_mode=vote`) stabilization: monotonic vote deadline, acknowledged "Your vote", reused cards for the same `seq`, clear picker/vote overlay separation.
- Power class and two-row stats on picker and vote cards; readable cards outside the active turn.
- Optional `ke_car_stats` event for HUD race-intro power and class, including mods with estimated `jbeam_config` stats.
- Diagram set `docs/diagrams/` (runtime files, race lifecycle, car vote) and RU/EN documentation sync tests.

### Changed

- Frozen `car_pick_mode` per race; late join and retry behavior aligned across `random`, `player` and `vote`.
- Hardened built-in BeamMP event guards, `cmd.txt.append` queue, `events.ndjson.<epoch>-<seq>` rotation, `events_state` freshness checks, shared event journal reader.
- Dashboard security: phase 1 CSP, CSRF checks on `Origin`/`Sec-Fetch-Site`, right-most `X-Forwarded-For` hop, bounded login-failure table, SSRF validation for notification URLs, private runtime fallback.
- UI refresh: sentence case headings, primary only on the applied config, single `<h1>` per tab, compact action buttons, refreshed screenshots, default dashboard theme BeamNG Classic.

### Fixed

- Idle/finished clock refresh in `state.json`; checkpoint matching and `ke_cp_realign` on self-overlapping tracks; `self_overlap` rejection for out-and-back routes; `ring_overlap` validation for narrow ring loops; per-lap sphere refresh in ring races; fresh rally library fallback selecting a new car; mod power estimation (`power_source=jbeam_config`); HUD race-intro power for mods without `Power`.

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
