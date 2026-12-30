**English** | [Русский](../roadmap.md)

# Roadmap

Updated: 2026-12-30.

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

Done: the Profile button in the HUD top row, square Taxi/Delivery tiles with icons, the driver profile opens inside the HUD panel; an abnormal-completion reason is shown; delivery damage no longer aborts the order (payment drops proportionally to damage); Work settings in the panel — vehicle classes for taxi/delivery, offer and active mission timeouts, manual mod vehicle class overrides (plus a `Van`/`Фургон` → `pickup_van` heuristic); shared server customer base and order market; route library `runtime/mission_routes.txt` with reuse and deduplication; gradual offers (one by one, up to three); an offer already contains pickup + dropoff, POI labels, route distance, ETA, fixed fare and urgency; urgent orders (purple label and lightning, ×1.1–2.0 coefficient, shorter wait and trip limit); client wait timer and trip timer (early finish gives up to +15% score, lateness penalises score down to −50% and takes 1–2★); fixed fare over the full route and tariff; client satisfaction indicator (stars = satisfaction = fare multiplier); penalties for damage and harsh driving (stars/cargo condition); local driver radio over the race music (‹ / ▶⏸ / ›, no sync with other players; single player owner shared with the race soundtrack); targeted door/trunk opening via `advancedCouplerControl` with close retries near the target; accepting orders by `order_id` with refreshed stale offers, `browse_timeout` without a failure, routes with `map_key`/`dropoff.z` and clamped distance/ETA, missions of race participants cancelled without failure during race phases, players on an active mission are excluded from races without ready-check (chat notice) and can start missions outside the race roster, `state` damage event, strict class list when `vehicle_classes.txt` exists; panel: strict timeout validation, hidden overrides preserved, read-only for viewer and a warning when the mod scan fails; the summary counts `completed` by reason (zero-score delivery is not a failure); step 2.1 settings: `tariff_scale` (0.5–2.0 tariff multiplier), `taxi_damage_limit` (20–90), `harsh_cooldown` (1–10 s), `loading_timeout` (10–120 s) with a loading/unloading timer, the HUD label "Loading" / «Погрузка/выгрузка» and `load_timeout` failure, `trip_extra_time` (0–300 s) and `rating_window` (20–500, used for the rolling rating window); labelled fields with i18n translations, GET/POST `/api/p0/missions/config` with validation (fractional `tariff_scale` with 0.01 step, integer fields otherwise) and `limits`; step 2.2: rolling rating window in `mission_stats.json` (`recent`), average over the window with `stars_sum/total` fallback and legacy seeding, `profile` event with `window` and `recent`, HUD profile shows the window and the last 5 ratings with reasons; active mission penalties up to 6 tokens (`damage:<amount>`, `harsh`), `state` 6th field (`stars|score|damage_pct|penalties|fare_base`) and `end` 7th field, `penalties` in `mission_complete` and `mission_results`, HUD penalty list with localization; panel: "Penalties" column in latest missions (all 7 locales, mobile labels, XSS escaping) and `mission_results.penalties` column with migration; step 2.3: soft pickup deadline (`pickup_grace`) with a `pickup_late_fee`% hold and `late_pickup:<fee>%` token, paid waiting after arrival (`waiting_free_seconds`/`waiting_pay_per_sec`, score bonus not affecting stars), fare bonuses for rating (`rating_bonus_max`) and delivery cargo weight 20–250 kg (`cargo_weight_bonus_max`); `offers_shown`/`offers_accepted`/`cancel_driver`/`cancel_client` counters, `acceptance_rate`/`cancellation_rate`/`priority` in the 12-field `profile`, priority affects the offer interval, HUD profile shows rates and priority; rare events (`events_enabled`) — no-show `abandoned|no_show`, address change `retarget` (+10% fare) and multi-stops (`multi_stop_enabled`/`multi_stop_chance`, `leg` event) with priority no_show > address_change > multi_stop; order chaining (`chaining_enabled`, `reserved_by` reservation, confirmation of the next order as one offer in a browsing mission without auto-start, reservation released on failure/cancel/`no_show`/disconnect/race cancellation); the client parses `retarget`/`leg`, shows the `no_show` reason ("Passenger no-show" / «Пассажир не явился»), localizes the `late_pickup` token and remembers routes in `_missionPickRoutes` (400 m pair grid, pair symmetry, 150 m points, up to 20 pairs/48 points, reset on a map change, POI preference, up to 3 attempts, fallback); new `mission_config.txt` keys (booleans `0/1`), `GET`/`POST /api/p0/missions/config` with `limits`, fields/checkboxes and all 7 i18n locales; audit follow-ups: `state` always has 7 fields (`...|fare_base|wait_bonus`), `retarget` has 7 fields with `trip_sec` (distance/ETA/`trip_limit` recalculation and multi-stop cancellation, the client updates `tripLimit` and the active `tripDeadline`), `pickup_late_fee=0` adds no token and sends no `state`, `wait_bonus` is applied before the star/cargo multipliers (100% damage gives 0), and on an intermediate multi-stop leg `trip_limit`/`trip_deadline` are intentionally not recalculated or restarted; a chain reservation is visible/acceptable only to its owner (`refreshOffers`/`accept`) and is released on failure/zero outcome/timeout/`load_timeout`/abandon/`no_show`/disconnect/race cancellation; panel: penalty sanitizer accepts `%` (`late_pickup:15%`) on write and DB read, localized `late_pickup` label, `tariff_scale` step 0.01 (`1.23` valid), form locked during the save POST and full `missions.config.save` audit; HUD: localized `load_timeout` ("Loading time expired" / «Время на погрузку/выгрузку истекло») and `legacy`/`other` in the profile ("Older data" / «Старые данные», "Other" / «Другое»), harsh client throttle 1 s; client: `_missionPickRoutes` caches the map key per map object, the first two attempts avoid recent cells (the second skips the already tried candidate) and the third is unconstrained; the Work tab is split into two menu items: "Work" (`nav-tab-missions` / `#pane-missions`) for statistics only (summary, latest missions, top drivers, stats refresh, disabled-module banner) and "Work settings" (`nav-tab-mission-settings` / `#pane-mission-settings`, i18n key `nav.mission-settings` in all 7 locales, same icon as race settings) with the `#p0-missions-settings` card (fields, viewer read-only, retry, save, note and a separate config refresh button); loading is separate (`onShowMissions` loads statistics, `onShowMissionSettings` loads config) and saving happens on the settings tab.

Research into real taxi app algorithms and the TaxiDriver Reloaded UX reference (without using its code/assets): [taxi-algorithms.md](taxi-algorithms.md).

## New ideas backlog

- [x] **Chain confirmation.** Done: after a successful completion the reserved order arrives as a single offer in a browsing mission; the driver accepts it with the Accept button or declines, and cancel, timeout and disconnect return the order to the market.
- [x] **Cargo weight and bonuses in the card.** Done: delivery cargo weight is shown in the offer card and the active mission, and the "Waiting: +N ₽" / «Ожидание: +N ₽» line appears when a waiting bonus has accrued.
- [x] **Fairer multi-stop.** Done: the via point is picked from other routes of the same map within 300..4000 m by minimum detour (path ≤ `max(straight × 2.2, straight + 1500)` and ≤ 15000 m), `distance`/`eta`/`trip_limit` are recalculated, and `loaded` carries `trip_sec`.
- [x] **Paid waiting UX.** Done: after `wait_bonus` accrues the server sends `state` with `wait_bonus` as the 7th field, and the HUD shows "Waiting: +N ₽" / «Ожидание: +N ₽».
- [ ] **Visual audit of the dashboard and HUD.** Partially done: the dashboard visual UI audit is complete (Playwright: 3 viewport sizes, 15 tabs, 0 errors and warnings).
  - [x] Dashboard visual audit: Playwright, 3 viewport sizes, 15 tabs, 0 errors and warnings.
  - [ ] HUD componentization: split `app.vue` into components to get away from the 1500-line limit.
- [x] **Automated game smoke for solo missions.** Done: `scripts/game_smoke_missions.py` runs a taxi mission in real BeamNG from offers to `mission_complete` and prints `GAME MISSION SMOKE PASS` (see [game-smoke](game-smoke.md)).
- [ ] **Multiplayer load test.** Exercise the shared market, chains and priority on a live test server with several players.
- [ ] **Stats reliability.** Flush dirty `mission_stats` on completion or error without losing the latest counters, and add backup/restore.
- [x] **Standardize the live server.** Done: the live server now runs the standard `deploy/install.sh` — `.venv`, systemd unit and sudoers; updates go through the standard installer without manual edits, verified.
- [x] **Pickup grace period in the HUD.** Done: the soft deadline is shown as `timer_kind=wait`, then until the hard deadline as `timer_kind=grace` ("Grace period" / «Льготное время»).
- [ ] **Stable player UID for solo mission stats.** Derive it from `MP.GetPlayerIdentifiers(pid).beammp` (stable BeamMP/Steam identifier) and hash it before writing to events and the panel, with fallback to the normalized nick, then `pid`; store `driver_key`/`uid` in `mission_stats` and `mission_results` with a migration; aggregate top drivers and season points by UID; show the latest name, with old records aggregated through the name fallback; do not use IP.
- [x] **OpenAI review fixes for solo missions, HUD and panel.** Done: expired deadlines are checked before any stage change or accrual in `accept`/`arrive`/`door` (`browse_timeout` without start, `load_timeout` without `loaded`/`wait_bonus`, `timeout`); an active duel forbids mission starts and cancels participants' missions without a failure; the reserved chain offer counts in `offers_shown`; a multi-stop intermediate label gets the "Intermediate stop: " / «Промежуточная остановка: » prefix; `mission_stats.json` and `mission_routes.txt` are written atomically and keep the old version on failure. HUD: the loading/unloading timer takes priority over the trip timer, "Searching for an order…" with a cancel button, trip result (`score ₽ · stars★` and penalties), mutual accept/decline/cancel locking and a 4-second timeout message, offer card keyed by `orderId`, profile history stars for screen readers, wrapped long route, 44×44 radio buttons and radio stopping after a failed cycle without looping. Panel: entered values kept on a failed POST with a dirty draft, `beforeunload` and reopen warnings, editing only with a known `operator`/`admin` role, `aria-invalid`/`aria-describedby` cleared on input, renamed `pickup_grace` label in all 7 locales, localized `load_timeout`, probability fields locked with tooltips and preserved values, top drivers and season points aggregated by name with a `season_points` migration, `season_id` validation 1..2^63−1 and a compact empty summary on mobile.

## What we do not do

- We do not pull BeamJoy, BeamComp, CobaltEssentials, Nickel, ChronosMP, spencerpedia, Pelican into the core.
- We do not copy third-party GPL code. The project stays MIT.
- We do not build anti-cheat. We assume players are honest: the BeamMP server binaries are not ours, and movement and events come from clients. Rules, event detection and a violation log stay for race-director review, with no attempt to catch cheaters.
- We do not build another universal dashboard with a console and files.
- We do not start with AI and pit stops. Persistence, race director and fairness come first.
- We do not build Docker/Prometheus/Telegram before the core.
