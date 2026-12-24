**English** | [Русский](../roadmap.md)

# Roadmap

Updated: 2026-12-24.

Release `v1.6.2`: P0, P1 and P2 are closed. P3 is closed. What went into the release is in [releases/v1.6.2.md](releases/v1.6.2.md) (previous — [releases/v1.6.1.md](releases/v1.6.1.md)).

The principle: own stack only. BeamMP Server + our Lua + Flask + Python stdlib. Other BeamMP mods are not the foundation. Everything external is optional and comes last.

## P0 — done

- [x] **Own time sync instead of ChronosMP.** Server clock with `base_todo/base_epoch/day_length/frozen`, freeze/unfreeze, day length 900/1800/7200/86400, sync on join and map change, persistence. The client sets the time, `play` and `dayLength`. ChronosMP is removed from the core.
- [x] **SQLite + profiles + seasons + history.** Race history, PB, player profiles, season tables and incidents in the dashboard. There is no separate public site yet.
- [x] **Race formats.** `sprint`, `rally`, `ring`, `drag`, `derby` and `heat_final` (heat + final) work.
- [x] **Incident log.** Contact, reset, DQ and cut are written to NDJSON and SQLite. Cut is based on a client signal on a finish attempt without checkpoints, once per race.
- [x] **Mod manifest.** SHA-256, size, version, status and total volume. No third-party mod manager.
- [x] **Backups, restore, cron, RBAC, audit.** Backups are verified, restore copies through a temporary directory, restart/backup schedules, roles `admin`/`operator`/`viewer`.
- [x] **JSON bridge.** `state.json`, `events.ndjson`, command file. No log parsing and no external HTTP API.
- [x] **Race director presets.** Save a rule set, apply it, apply and start.
- [x] **`events.ndjson` rotation.** 8 MB, `.1`, only between races.

## P0 — remaining

P0 is closed. For `drag` a client finds a straight 1/4 mile road from the map road graph; for `rally` the stage surface (gravel or asphalt) is chosen together with the finish, route and matching car config.

## Modules

- [x] `modules.json` registry, dashboard API/UI, dependencies, bulk, presets, audit, `pending_restart`.
- [x] `powerups` runtime flag: events and tick are disabled, races run with `powerup_mode=off`.
- [x] `history` runtime flag — dashboard-only, no restart; data, offset, seasons and snapshots are kept.
- [x] `time` runtime flag: sync, persistence and time commands are disabled; the natural game clock stays.
- [x] `hud` runtime flag: leaderboard auto-add and standings delivery are disabled; an already mounted app is not removed.
- [x] `admin` is not gated: RBAC/audit are mandatory.
- [ ] Physical split into separate BeamMP resources — not planned for the foreseeable future: we stay on model B (one resource + flags). Returning to model A only after a loader smoke test on the target BeamMP and a real need.

## P1 — after the core

- [x] **Reset limit.** 0–5, default 2; DQ after exceeding it. Only server resets during a race count, without the start grace and powerup windows.
- [x] **Temporary ghosting.** 12 seconds after `GO`, car recovery and a checkpoint/start return: cars pass through each other, the server ignores contacts with ghosts and sends `ke_ghost`.
- [x] **Ready-check before the start.** 30 seconds, those not ready are dropped, otherwise cancelled. Off by default, enabled in the dashboard.
- [x] **Extended incident log.** Contact, reset, cut and DQ with a reason; fields for appeals.
- [x] **Server-side checkpoint evidence.** The client sends `ke_cp`, the server checks the order and writes `cut` on a gap. The finish is not blocked yet, auto-DQ for cutting is the next step.
- [x] **Crash-loop detection and pre-crash snapshot.** The dashboard sees repeated crashes, writes events and saves the config, mod list and log tail.
- [x] **Mod integrity check.** Baseline by SHA-256 and size, statuses ok/changed/missing/unknown.
- [x] **Own mod update/rollback.** Manual snapshot/rollback for `main.lua`, `modules.json`, `settings.txt` and the client zip. No automatic downloads from GitHub: releases have no ready assets.
- [x] **Player moderation.** Kick with a reason, temporary or permanent ban by BeamMP ID or IP, whitelist, admin-only controls and audit. The server plugin enforces bans and the whitelist in `onPlayerAuth`.

Postponed until a confirmed prototype: blue flags and auto-DQ for contact. Temporary 12-second ghosting already works. BeamMP does not provide server physics, and client messages are evidence, not proof.

## P2 — later

- [x] **Single scenario start.** A scenario's Start button applies its settings and queues the race with a phase check; calendar runs and auto-start use the same path.
- [x] **Event calendar.** SQLite table, scheduler, chat announcement, missed/error events. Opt-in race auto-start per event with 2+ players online.
- [x] **Analytics v1.** Sessions, 7/30 retention, incidents per race, win rate, formats, leaders, clean races. Without new tables and instrumentation.
- [x] **Incident timeline.** Time, `race_id`, player, kind, details. Without video.
- [x] **Interface languages.** English is the default; RU, DE, ES, PT-BR, FR and PL are selectable on the login page and in the panel. The choice is saved. User data, chat, logs and server text are not translated.
- [x] **Resource history.** CPU, RAM and player samples every 10 s for 24 h; 30-minute sparklines in Status. No external chart library.
- [x] **Mod versions and update check.** Version from `info.json` with a `bundle_version` fallback; a manual GitHub Releases check with a 6-hour cache. No auto-download.

## Not building

- **AI grid.** The BeamMP server does not simulate physics, AI lives on the client. At most a pace car along a trajectory, and that is a toy.
- **Video clips.** `.rpl` is a simulation recording, not video; server recording and rendering are unrealistic. We build the incident timeline instead.
- **Auto `.rpl`.** The `core_replay` API in MP is not verified; postponed.
- **Gating `admin`.** Turning off RBAC/audit gives lockout and lost traces. Only subfeatures as separate capabilities.
- **Gating `hud` before capability split.** Right now it is leaderboard + music + result + proposal + boost in one app; turning it off removes everything.

## UI dashboard

- [x] "Events": status → start → rules → presets/calendar.
- [x] "History": merged incidents, analytics under "Details", empty season.
- [x] "Modules": bundle version, human-readable statuses, fewer columns, bulk.
- [x] "System": groups "State / Releases and files / Access", merged mods and integrity.
- [x] "Status / Time / Maps / Telemetry / Jokes": P0 time, power, error/retry, stale/offline.
- [x] "Mods / Plugins / Config": select-all, core protection, TOML validation, backup, restart confirmation.
- [x] "Chat / Logs / Login": floating chat widget on every tab, message parsing, search and history, PAM/allowlist, mobile sizes.

## P3 — at the very end

- [x] **`heat_final`.** Heat, 10-second break, final for the best `min(8, max(2, ceil(participants / 2)))`. Two history records, eliminated players stay in free roam, the final reuses the car and the start point. Fewer than three starters means a single race.
- [x] **Telegram/Discord notifications.** Generic JSON webhook with HMAC, Discord incoming webhook, Telegram `sendMessage`, per-event switches, retries, and an HTTP/HTTPS/SOCKS5 proxy. No direct SDK.
- [x] **Prometheus/Grafana.** `GET /metrics` in Prometheus text format. No bundled stack or alerts: point an external Prometheus at it if needed.
- [x] **Docker.** One container: BeamMP, the panel and the client mod, Supervisor instead of systemd, two data volumes. Build and PAM login are verified on Ubuntu 24.04. A Pterodactyl template is out of scope: it wraps someone else's hosting API.

## Ideas

- **Player track ratings.** After a race players rate the track with like, dislike or skip. This is separate from the operator "Pin" flag: the rating is a soft weight in rotation (smoothed, with exploration for new tracks) and does not cancel no-repeat rotation; only race participants vote, skip is an abstention, votes live in SQLite and show in the dashboard. For freshly generated tracks the vote is linked after ingest by `race_id`, or only library tracks are rated.
- **Speed Trap / Speed Zone.** A future challenge within tracks: a speed reading on a marked point or an average-speed zone, with the result stored in history and ratings. It is not a separate camera subsystem; revisit after the race formats and track library settle.
- **Player car choice.** The dashboard selects the car delivery mode: random from the pool (as now) or player choice. Active filters (classes, power, transmissions, `bomzh_filter` and other config/pool limits) remain mandatory and narrow the list of cars available for selection: the player picks only from the allowed pool.

## What we do not do

- We do not pull BeamJoy, BeamComp, CobaltEssentials, Nickel, ChronosMP, spencerpedia, Pelican into the core.
- We do not copy third-party GPL code. The project stays MIT.
- We do not build anti-cheat. We assume players are honest: the BeamMP server binaries are not ours, and movement and events come from clients. Rules, event detection and a violation log stay for race-director review, with no attempt to catch cheaters.
- We do not build another universal dashboard with a console and files.
- We do not start with AI and pit stops. Persistence, race director and fairness come first.
- We do not build Docker/Prometheus/Telegram before the core.
