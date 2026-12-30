**English** | [Русский](../roadmap.md)

# Roadmap

Updated: 2026-12-29.

Release `v1.8.6`: P0, P1 and P2 are closed. P3 is closed. What went into the release (mod power estimation and `ke_car_stats`, Liquid Glass/Material themes, panel accessibility and motion, P2 panel, Linux installer, documentation cleanup) is in [releases/v1.8.6.md](releases/v1.8.6.md) (previous — [releases/v1.8.5.md](releases/v1.8.5.md)).

The principle: own stack only. BeamMP Server + our Lua + Flask + Python stdlib. Other BeamMP mods are not the foundation. Everything external is optional and comes last.

## P0 — done

- [x] **Own time sync instead of ChronosMP.** Server clock with `base_todo/base_epoch/day_length/frozen`, freeze/unfreeze, day length 900/1800/7200/86400, sync on join and map change, persistence. The client sets the time, `play` and `dayLength`. ChronosMP is removed from the core.
- [x] **SQLite + profiles + seasons + history.** Race history, PB, player profiles, season tables and incidents in the dashboard. There is no separate public site yet.
- [x] **Race formats.** `sprint`, `rally`, `ring`, `drag`, `derby` and `heat_final` (heat + final) work.
- [x] **Incident log.** Contact, reset, DQ and cut are written to NDJSON and SQLite. The server detects cuts from missed checkpoints and route checks; penalties, limits and DQ are configured in the dashboard.
- [x] **Mod manifest.** SHA-256, size, version, status and total volume. No third-party mod manager.
- [x] **Backups, restore, cron, RBAC, audit.** Backups are verified, restore copies through a temporary directory, restart/backup schedules, roles `admin`/`operator`/`viewer`.
- [x] **JSON bridge.** `state.json`, `events.ndjson`, command file. No log parsing and no external HTTP API.
- [x] **Race configs.** Built-in and custom configs for rules and pool: save, apply, apply and start.
- [x] **`events.ndjson` rotation.** 8 MB, generations named `events.ndjson.<epoch>-<seq>`; old generations are kept until the history and notification cursors have read them.

## P0 — remaining

P0 is closed. For `drag` a client finds a straight 1/4 mile road from the map road graph; for `rally` the stage surface (gravel or asphalt) is chosen together with the finish, route and matching car config.

## Modules

- [x] `modules.json` registry, dashboard API/UI, dependencies, bulk, presets, audit, `pending_restart`.
- [x] `powerups` runtime flag: events and tick are disabled, races run with `powerup_mode=off`.
- [x] `history` runtime flag — dashboard-only, no restart; data, offset, seasons and snapshots are kept.
- [x] `time` runtime flag: sync, persistence and time commands are disabled; the natural game clock stays.
- [x] `hud` runtime flag: hide the leaderboard while keeping ready-check, car selection and car voting available.
- [x] `admin` is not gated: RBAC/audit are mandatory.
- [ ] Physical split into separate BeamMP resources — not planned for the foreseeable future: we stay on model B (one resource + flags). Returning to model A only after a loader smoke test on the target BeamMP and a real need.

## P1 — after the core

- [x] **Reset limit.** 0–5, default 2; DQ after exceeding it. Only server resets during a race count, without the start grace and powerup windows.
- [x] **Temporary ghosting.** 12 seconds after `GO`, car recovery and a checkpoint/start return: cars pass through each other, the server ignores contacts with ghosts and sends `ke_ghost`.
- [x] **Ready-check before the start.** 30 seconds, those not ready are dropped, otherwise cancelled. Off by default, enabled in the dashboard.
- [x] **Extended incident log.** Contact, reset, cut and DQ with a reason; fields for appeals.
- [x] **Server-side checkpoint evidence.** The client sends `ke_cp`, the server checks the order, writes `cut` on a gap, applies penalties and DQ by `cut_mode`/limit, and rejects a finish until all checkpoints are closed; `ke_offroute`, sector and forward-route-jump checks work.
- [x] **Crash-loop detection and pre-crash snapshot.** The dashboard sees repeated crashes, writes events and saves the config, mod list and log tail.
- [x] **Mod integrity check.** Baseline by SHA-256 and size, statuses ok/changed/missing/unknown.
- [x] **Own mod update/rollback.** Manual snapshot/rollback for `main.lua`, `modules.json`, `settings.txt` and the client zip. No automatic downloads from GitHub: releases have no ready assets.
- [x] **Player moderation.** Kick with a reason, temporary or permanent ban by BeamMP ID or IP, whitelist, audit. `operator` and `admin` can kick/ban/mute, whitelist is `admin`-only. The server plugin enforces bans and the whitelist in `onPlayerAuth`.

Postponed until a confirmed prototype: blue flags and auto-DQ for contact. Temporary 12-second ghosting already works. BeamMP does not provide server physics, and client messages are evidence, not proof.

## P2 — later

- [x] **Single scenario start.** A scenario's Start button applies its settings and queues the race with a phase check; calendar runs and auto-start use the same path.
- [x] **Event calendar.** SQLite table, scheduler, chat announcement, missed/error events. Opt-in race auto-start per event with 2+ players online.
- [x] **Analytics v1.** Sessions, 7/30 retention, incidents per race, win rate, formats, leaders, clean races. Without new tables and instrumentation.
- [x] **Incident timeline.** Time, `race_id`, player, kind, details. Without video.
- [x] **Interface languages.** English is the default; RU, DE, ES, PT-BR, FR and PL are selectable on the login page and in the panel. The choice is saved. User data, chat, logs and server text are not translated.
- [x] **Resource history.** CPU, RAM and player samples every 10 s for 24 h; 30-minute sparklines in Status. No external chart library.
- [x] **Mod versions and update check.** Client version from the archive’s `info.json`; manual GitHub Releases check against the server’s `bundle_version` with a 6-hour cache. No auto-download.

## Not building

- **AI grid.** The BeamMP server does not simulate physics, AI lives on the client. At most a pace car along a trajectory, and that is a toy.
- **Video clips.** `.rpl` is a simulation recording, not video; server recording and rendering are unrealistic. We build the incident timeline instead.
- **Auto `.rpl`.** The `core_replay` API in MP is not verified; postponed.
- **Gating `admin`.** Turning off RBAC/audit gives lockout and lost traces. Only subfeatures as separate capabilities.

## UI dashboard

- [x] "Events": status → start → rules → configs/calendar.
- [x] "History": merged incidents, analytics under "Details", empty season.
- [x] "Modules": bundle version, human-readable statuses, fewer columns, bulk.
- [x] "System": groups "State / Releases and files / Access", merged mods and integrity.
- [x] "Status / Time / Maps / Telemetry": P0 time, power, error/retry, stale/offline.
- [x] "Mods / Plugins / Config": select-all, core protection, TOML validation, backup, restart confirmation.
- [x] "Chat / Logs / Login": floating chat widget on every tab, message parsing, search and history, PAM/allowlist, mobile sizes.

## P3 — at the very end

- [x] **`heat_final`.** Heat, 10-second break, final for the best `min(8, max(2, ceil(participants / 2)))`. Two history records, eliminated players stay in free roam, the final reuses the car and the start point. Fewer than three starters means a single race.
- [x] **Telegram/Discord notifications.** Generic JSON webhook with HMAC, Discord incoming webhook, Telegram `sendMessage`, per-event switches, retries, and an HTTP/HTTPS/SOCKS5 proxy. No direct SDK.
- [x] **Prometheus/Grafana.** `GET /metrics` in Prometheus text format. No bundled stack or alerts: point an external Prometheus at it if needed.
- [x] **Docker.** One container: BeamMP, the panel and the client mod, Supervisor instead of systemd, two data volumes. Build and PAM login are verified on Ubuntu 24.04. A Pterodactyl template is out of scope: it wraps someone else's hosting API.

## Ideas

- **Speed Trap / Speed Zone.** Later, Phase 1 only: a speed reading on a marked point or an average-speed zone, with the result stored in history and ratings. It is not a separate camera subsystem; revisit after the race formats and track library settle.
- **Car vote follow-ups.** The third `vote` mode shipped in v1.8.4. 1.1 (config re-roll on a run-off) — Later, off by default; 3 (blind counters) — Later flag (the protocol already has `blind`); 4 (anti-vote) — DROP. The tie policy is a server constant; no separate dashboard setting is planned.

## Work HUD

Done: the Profile button in the HUD top row, square Taxi/Delivery tiles with icons, the driver profile opens inside the HUD panel; an abnormal-completion reason is shown; delivery damage no longer aborts the order (payment drops proportionally to damage); Work settings in the panel — vehicle classes for taxi/delivery, offer and active mission timeouts, manual mod vehicle class overrides (plus a `Van`/`Фургон` → `pickup_van` heuristic); shared server customer base and order market; route library `runtime/mission_routes.txt` with reuse and deduplication; gradual offers (one by one, up to three); an offer already contains pickup + dropoff, POI labels, route distance, ETA, fixed fare and urgency; urgent orders (purple label and lightning, ×1.1–2.0 coefficient, shorter wait and trip limit); client wait timer and trip timer (early finish gives up to +15% score, lateness penalises score down to −50% and takes 1–2★); fixed fare over the full route and tariff; client satisfaction indicator (stars = satisfaction = fare multiplier); penalties for damage and harsh driving (stars/cargo condition); local driver radio over the race music (‹ / ▶⏸ / ›, no sync with other players; single player owner shared with the race soundtrack); targeted door/trunk opening via `advancedCouplerControl` with close retries near the target; accepting orders by `order_id` with refreshed stale offers, `browse_timeout` without a failure, routes with `map_key`/`dropoff.z` and clamped distance/ETA, missions of race participants cancelled without failure during race phases, players on an active mission are excluded from races without ready-check (chat notice) and can start missions outside the race roster, `state` damage event, strict class list when `vehicle_classes.txt` exists; panel: strict timeout validation, hidden overrides preserved, read-only for viewer and a warning when the mod scan fails; the summary counts `completed` by reason (zero-score delivery is not a failure).

Research into real taxi app algorithms and the TaxiDriver Reloaded UX reference (without using its code/assets): [taxi-algorithms.md](taxi-algorithms.md).

Planned:
- Extend Work settings in the panel: tariffs, penalties and the new timers (driver wait, order completion).
- Rolling rating window (last 100–300 orders), review history with reasons and penalty breakdown in the HUD/panel.
- Paid waiting after arrival, client no-show, acceptance/cancellation rate and dispatch priority.
- Optional multi-stop rides, order chaining and rare events (no-show, address change) as toggleable settings.

## What we do not do

- We do not pull BeamJoy, BeamComp, CobaltEssentials, Nickel, ChronosMP, spencerpedia, Pelican into the core.
- We do not copy third-party GPL code. The project stays MIT.
- We do not build anti-cheat. We assume players are honest: the BeamMP server binaries are not ours, and movement and events come from clients. Rules, event detection and a violation log stay for race-director review, with no attempt to catch cheaters.
- We do not build another universal dashboard with a console and files.
- We do not start with AI and pit stops. Persistence, race director and fairness come first.
- We do not build Docker/Prometheus/Telegram before the core.
