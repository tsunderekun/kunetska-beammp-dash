# Changelog

All notable changes to Kunetska BeamMP Dashboard & KunetskaEvents are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the repository tags. Detailed notes for recent releases are in `docs/releases/` and `docs/en/releases/`.

## [Unreleased]

### Added

- Work configs: 5 built-in partial presets (`builtin:standard` Standard, `builtin:quick` Quick shift, `builtin:relaxed` Relaxed work, `builtin:events` Events & chaining, `builtin:hardcore` Hardcore) and user presets in the new `mission_presets` SQLite table (`id`, `name UNIQUE`, `config` JSON, timestamps, `created_by`/`updated_by`). API: `GET /api/p0/missions/presets` returns built-ins plus user presets with `id`/`name`/`name_en`/`config`/`builtin`/`created_by`/`updated_by`/`updated_at`/`can_edit`/`can_delete`/`summary`/`summary_en`; `POST /api/p0/missions/presets` `{name, config, id?}` (operator/admin; name 1..80, case-insensitively unique, built-in names reserved, owner/admin edit, 400 validation, 403 foreign, 409 conflict, stores the full normalized config including `class_overrides`, audit `mission.preset.save`); `POST /api/p0/missions/presets/<id>/apply` applies through `save_mission_config` under `_EVENTS_POOL_LOCK`, returns the settings payload and writes `mission.preset.apply` — built-in partial presets keep manual mod overrides, user presets overwrite them; `DELETE /api/p0/missions/presets/<id>` (built-in 403, owner/admin, audit `mission.preset.delete`). The Work settings tab gained the `#mission-preset-panel` "Work configs" card above the settings form: subtitle, `#mission-preset-name-input`, `#mission-preset-save` "Save current config" (operator+, disabled for viewer/unknown/busy/no config), `#mission-preset-cards` in `race-preset-card` style with Built-in/Mine/owner/Applied badges, parameter chips, Apply and Delete buttons (confirm), `#mission-presets-note` and `#mission-preset-name-error`; saving collects current form values (draft/hidden `class_overrides`, disabled chance fields) via `p0MissionsCollectPayload`, applying updates the form/config and sets `dirty=false`, 21 i18n keys in all 7 locales. Added `normalize_mission_config(data, base=None)` as pure validation without file writes.
- Solo missions: Beam.Taxi and Beam.Delivery. The server generates orders for all players from a shared route library (`runtime/mission_routes.txt`, contributed by clients as pickup→dropoff road routes, deduplicated and reused across restarts) and a shared open order market (first accept wins). Offers arrive gradually (first immediately, then every 6 s, up to three) and each carries pickup and dropoff points, POI labels, route distance, ETA, a fixed fare for the driver's tariff and an urgency flag. Urgent orders have a purple lightning label, a ×1.1–2.0 coefficient and shorter wait/trip limits. Taxi is limited to passenger cars (`passenger`), delivery to pickups and vans (`pickup_van`); the class lists, offer/active timeouts and manual mod-class overrides are configured on the panel's Work settings tab (`mission_config.txt`, `GET`/`POST /api/p0/missions/config`); an empty model is always rejected, a missing `vehicle_classes.txt` fails open and an existing file requires the model to be listed. The server validates routes (pickup 0–3500 m, dropoff ≤4000 m from pickup and ≤12000 m from player, distance 50–15000 m, ETA 10–1800 s) and 2D arrival within 10 m.
- Mission flow: the mod opens and closes only the needed door/trunk through `advancedCouplerControl` (`queueLuaCommand`: `detachGroup`/`tryAttachGroupImpulse`, ~1.8 s; taxi front passenger door, delivery trunk/tailgate/barndoor/reardoor/sidedoor; no global `latchesOpen`, no match means no animation) and seats a dummy passenger via `gameplay_seatOccupants.setDummyOccupant` on BeamNG 0.40+ (fallback without dummy). The dropoff point is already known when the order is accepted, so `loaded` follows the loading doors directly. The target uses a native `ringMarker` like the race finish (debug beam fallback), GPS shows the route, and the HUD offers show route/ETA/fare/urgent badge while the active card shows distance, fixed fare, a wait/trip countdown, a star client satisfaction indicator and Cancel order. A local driver radio on the Work screen plays the race playlist with local prev/play-pause/next controls and no server or cross-player sync.
- Solo mission scoring: tariffs by engine power in PS (Economy ≤100, Comfort ≤200, Comfort+ ≤300, Business >300; delivery always Cargo). The fare is fixed on acceptance over the full route and tariff (with the urgency multiplier) and no longer shrinks as the target gets closer. Client satisfaction is the order's stars (start 5★): −1★ per damage event >3%, −1★ for harsh driving above 18 m/s² at most once every 2 s (+0.5% damage), −1–2★ for lateness; stars also multiply the fare. The trip timer starts after loading: early completion gives up to +15% score, lateness reduces score by 10% per started 25% overtime (max −50%); the client wait timer gives `wait_timeout` and a failure, the safety active timeout gives `timeout`. A taxi passenger leaves above 50% taxi damage (`passenger_left`); delivery damage never aborts the order and scales the payout by cargo condition `(100−damage)%` (0 at 100% damage, still `completed`). Final score is `floor((base × time factor + wait bonus) × star multiplier × cargo factor)` (the wait bonus is applied before the star/cargo multipliers, so 100% delivery damage gives 0 even with a wait bonus), capped at 5000, and abnormal completion reasons are shown on the Work screen.
- Mission results write a wrapped `{"ts","type":"mission_complete","data":{…}}` event to the journal, land in `mission_results` and count in the overall and active-season leaderboard. Driver stats persist in `runtime/mission_stats.json` by durable UID (`b:`/`n:`; legacy name-keyed records remain readable and are claimed only for a confirmed `b:`) for the HUD driver profile (total missions, earnings, average stars, best streak and failures). Solo missions are a separate optional `missions` module on the Modules & plugins tab (applies after a server restart and client reconnect); with `missions=0` the server ignores all mission handlers and does not tick active missions, the client receives `missions=0` in `ke_modules`, shows "Solo missions are disabled" on the HUD Work screen and sends no `ke_mission_*`. The dashboard has a separate Work tab with the mission summary, latest missions and top drivers from `mission_results` via `GET /api/p0/missions`, and shows a banner when the module is off while keeping saved statistics.
- Work HUD and panel: the Profile button moved to the Work header (opens an inline profile panel inside the HUD, no overlay/focus trap), Taxi/Delivery are square icon tiles, and the Work tab in the dashboard gained Work settings (taxi/delivery class chips, offer/active mission timeouts, mod vehicle class overrides). Mission config is stored in `mission_config.txt`; `classify_mod_vehicle` now classifies vans/pickups (including Cargo Van/Фургон/Газель) as `pickup_van` before trucks. Delivery damage never fails the order. Added `GET`/`POST /api/p0/missions/config`.
- Work settings extended (`mission_config.txt`): `tariff_scale` (0.5–2.0, default 1.0, multiplier for all tariffs in `fareBaseFor`), `taxi_damage_limit` (20–90, default 50, taxi damage threshold for `passenger_left`), `harsh_cooldown` (1–10 s, default 2), `loading_timeout` (10–120 s, default 45, loading/unloading wait timer after arrival), `trip_extra_time` (0–300 s, default 0, added to `trip_limit`) and `rating_window` (20–500, default 100, rolling rating window). The new keys follow `active_timeout` before `class_override`; `GET`/`POST /api/p0/missions/config` return, validate and expose them with `limits` (fractional `tariff_scale` with 0.01 step, server rounds to 2 decimals so `1.23` is valid; integer fields otherwise, garbage or fractional integers return 400, out-of-range values clamp), the Work settings form locks during the save POST, the `missions.config.save` audit includes all setting keys, and the Work tab shows labelled fields with 7-locale i18n. `ke_mission` `start` gained an 18th field `<loading_timeout>`: the client runs a `timer_kind=load` timer on the `loading`/`unloading` stages from `prompt|wait_loading`, clears it on `loaded`/`end`, the HUD shows the label «Погрузка/выгрузка» / "Loading", and an expired loading timer fails the mission with `abandoned|load_timeout` and `end|0|0|...|load_timeout`.
- Rating window and penalty breakdown: `mission_stats.json` keeps `recent` (`reason,stars,score,ts;...`, oldest to newest) capped to `rating_window`; the profile `avg_stars` is computed over that window with a fallback to `stars_sum/total` for stats without history, and legacy stats are seeded on first finish with `min(total, rating_window)` records at the rounded historical average (`legacy`, score 0, ts 0). The `profile` event gained an 8th `window` field and a 9th `recent` field with up to 10 entries (newest first); the HUD profile shows the rating window and the last 5 ratings with reasons. Mission penalties are recorded as up to 6 tokens (`damage:<amount>`, `harsh`, `late_pickup:<fee>%`): `state` gained `penalties`, `fare_base` and `wait_bonus` fields (always 7 fields total), `end` a 7th `penalties` field, and `mission_complete` JSON a `penalties` string; the HUD lists penalties on the active card (`damage`/`harsh`/`late`/`late_pickup`/`wait` localized, unknown tokens shown as is). The `mission_results` table gained `penalties TEXT DEFAULT ''` (with an `ALTER TABLE` migration for existing databases); the dashboard sanitizes tokens on write and on DB read (max 200 chars, only `[a-z][a-z_]*(?::\d+(?:\.\d+)?%?)?` joined by `;`, so `%` such as `late_pickup:15%` is accepted while malformed numbers are dropped), `GET /api/p0/missions` returns `penalties`, and the Work tab latest missions table has a "Penalties" column with a localized `late_pickup` label, labels in all 7 locales, mobile `nth-child(10)` labels and XSS escaping.
- The HUD is split into two switchable screens: "Races" (leaderboard, proposals, duels) and "Work" (solo missions). `‹` and `›` buttons in the header toggle between them. The screen auto-switches to Races when the player joins a race and to Work when a mission starts.
- Solo missions step 2.3: new `mission_config.txt` keys after `rating_window` and before `class_override` (`pickup_grace` 0..120, default 30; `pickup_late_fee` 0..50, default 15; `waiting_free_seconds` 0..60, default 10; `waiting_pay_per_sec` 0..10, default 2; `events_enabled` 0/1, default 0; `no_show_chance` 0..50, default 10; `address_change_chance` 0..50, default 15; `multi_stop_enabled` 0/1, default 0; `multi_stop_chance` 0..50, default 25; `chaining_enabled` 0/1, default 0; `rating_bonus_max` 0..25, default 10; `cargo_weight_bonus_max` 0..25, default 10) with booleans stored as `0`/`1`, validated by `GET`/`POST /api/p0/missions/config` with `limits`, and shown as labelled fields/checkboxes in all 7 i18n locales. Soft pickup deadline: `wait_limit = baseWait`, `wait_deadline = baseWait + pickup_grace` and `start` sends `wait_sec = baseWait + pickup_grace`; arrival after the soft deadline within grace holds `max(1, floor(base × (100 − fee) / 100 + 0.5))`, adds the `late_pickup:<fee>%` penalty token and sends `state`; after the hard deadline — `wait_timeout`. Paid waiting after arrival (`arrived_at` on loading/unloading): on the door close beyond `waiting_free_seconds`, `wait_bonus += min(loading_timeout, extra) × waiting_pay_per_sec` is added to the final score (cap 5000) without affecting stars. `fareBaseFor(tariffKey, order, pid)` adds a rating bonus (`avg_stars` over the `recent`/fallback window, 0 without history, up to `rating_bonus_max`% at 5★) and for delivery a cargo weight bonus (`weight_kg` 20..250, up to `cargo_weight_bonus_max`% at 250 kg), rounded with `floor(... + 0.5)`. Acceptance/cancellation stats (`offers_shown`, `offers_accepted`, `cancel_driver`, `cancel_client`) give `acceptance_rate`, `cancellation_rate` and `priority` (0..100, 50 for a new driver); the `profile` event now has 12 fields (`profile|total|score|avg_stars|best_streak|failures|tariff|window|recent|acceptance_rate|cancellation_rate|priority`), the HUD profile shows rates and priority, and priority scales the next offer interval `baseSpacing × (1.25 − priority/200)`. Optional rare events on the loading door close (`events_enabled`, priority `no_show` > `address_change` > `multi_stop`): `abandoned|no_show` without finish/`mission_complete`/failure; `retarget|dx|dy|dz|destination|fare|trip_sec` with a new dropoff from another route, recalculated distance/ETA/`trip_limit`, +10% `fare_base` and cancelled multi-stop; multi-stop (`multi_stop_enabled`/`multi_stop_chance`) picks a via point from other routes of the same map within 300..4000 m of pickup and path ≤ `max(straight × 2.2, straight + 1500)` (and ≤ 15000 m) by minimum detour (no candidate means no multi-stop), recalculates `distance`/`eta`/`trip_limit` over the summed path like `retarget` (fare unchanged), sends `loaded` for the first leg with the 6th field `trip_sec` and `leg|dx|dy|dz|destination` at the intermediate stop without resetting the trip timer on intermediate legs. Order chaining (`chaining_enabled`): on arrival at the final point the next order is reserved (`reserved_by=pid`; the order is visible and acceptable only to its owner); after a `completed` non-zero finish the server opens a browsing mission with that single reserved offer and sends `offers` — there is no auto-start, the driver accepts via the regular `ke_mission_accept <order_id>` (`offers_accepted` increments) or declines; cancelling browsing, `browse_timeout` and disconnect release the reservation and return the order to the market, and it is also released on failure/zero outcome/timeout/`load_timeout`/abandon/`no_show`/disconnect/race cancellation. Client: parses `retarget`/`leg` (updating `tripLimit` and active `tripDeadline` on retarget), shows the `no_show` reason («Пассажир не явился» / "Passenger no-show") and localized `load_timeout` ("Время на погрузку/выгрузку истекло" / "Loading time expired"), localizes profile `legacy`/`other` history reasons, localizes the `late_pickup` penalty token, throttles harsh reports to 1 s, and remembers offered routes in `_missionPickRoutes` (map key cached per map object, 400 m pair grid with symmetry, 150 m points, up to 20 pairs/48 points, reset on map change, POI preference, first two attempts avoid recent cells — the second skips the tried pickup candidate — and the third is unconstrained).

### Changed

- `save_mission_config` now delegates validation to the new pure `normalize_mission_config(data, base)` (deep-copies the base, ignores unknown keys, clamps valid values, raises `ValueError` on invalid input without touching `mission_config.txt`); mission preset save uses it with default values as the base, while normal settings save uses the current file. Mission config presets are described in `docs/contracts/missions.md`, `docs/contracts/p0.md`, `docs/events.md`, `docs/dashboard.md`, `docs/installation.md` and `docs/roadmap.md` (with English pairs).
- Stable player UID: mission stats, results and leaderboard are now keyed by a hashed UID instead of the player name or BeamMP PID. The server derives a durable `b:<16hex>` from `MP.GetPlayerIdentifiers(pid).beammp` (string or non-negative integer; internal control characters and strings over 128 bytes are rejected, not cleaned or truncated), a durable `n:<16hex>` from the normalized nick (trim, collapsed spaces, ASCII lowercase, UTF-8 up to 64 bytes — hashed, never the raw nick) or a session-only, non-durable `p:<pid>` fallback (empty `mission_complete.uid`, never in `mission_stats.json` or DB UID fields; the panel treats it as `legacy:pid:<pid>`). The hash is standard double 32-bit FNV-1a with correct 16-bit half carry and domain separation `ke-uid-v1|<salt>|b|...`/`...|n|...`; no UIDs had shipped before this fix (`8046076` had none). The 32-hex salt in `plugins/server/KunetskaEvents/mission_uid.salt` is generated atomically (temp+rename, `write`/`close` checks) from `/dev/urandom` (fallback only when unavailable); a corrupt/unreadable existing salt is never overwritten or rotated — an error is logged and durable `b:`/`n:` UIDs are disabled (`p:` is used); back up with the DB and stats, as losing it changes future `b:` UIDs. Only confirmed `b:` bindings are cached `pid -> uid` (cleared on disconnect/init); `n:`/`p:` are recomputed on each call, so a later-appearing `beammp` yields `b:`. A nick change with a BeamMP ID keeps the UID, PID reuse does not merge players, and guests with the same nick share one UID. `mission_stats.json` stores durable UID-keyed records (`{"uid","name",...}`); old name-keyed records load as legacy: profile/rating/offers read them by name as a fallback without deleting, while claiming/merging into a UID happens only for a confirmed `b:` in `accept`/`finish` (not on a profile request; `n:`/`p:` never claim): counter sums, `best_streak` max, a newer record's `streak=0` preserved, missing `recent` of each source seeded from its `total`/`stars_sum` before merge/sort/trim by `rating_window`; unclaimed legacy records and `pid:5` are preserved. `profile` stays 12 fields without UID, so the HUD protocol is unchanged. `mission_complete`, `race_start` participants, `race_finish`, `race_end`/`race_results` and `race_amend` carry durable `uid` (`b:`/`n:` only); participant UID is saved at start/results and not recalculated after disconnect, the heat-end classification/finalist snapshot with UIDs drives `race_amend` and finalist checks (a new player with the same PID cannot join the final), and ingest substitutes UID from the `(race_id, pid)` snapshot without carrying it to a new race. The raw BeamMP ID is never written to events, DB, logs or API of the UID task (existing `moderation.json`/`players.json` are out of scope).
- Mission season points now use the `driver_key` schema (`season_id`, `driver_key`, `driver_uid`, `pid`, `name`, `points`, `legacy_carry`, PK `(season_id, driver_key)`) with an automatic migration of both the old PID- and name-keyed schemas preserving points and names. Keys are `legacy:name:<ascii_lower(trim(name))>` and `legacy:pid:<pid>` (no collision for a name `pid:42`); the old PID-schema migration matches only its own season's results by PID (single name → `legacy:name`, reused PID uncovered remainder → `legacy:pid`, no double counting on rebuild), the name schema sums `old_points` with `carry=max(0, old − sources)`, and reclassifying already migrated `legacy:pid:N` with a name and old `legacy:<name>` into `legacy:name:<norm>` is idempotent. The season rebuild and leaderboard aggregate by `driver_key` (UID, old records without a UID — `legacy:name:` by lowercase trimmed name, `legacy:pid:` without a name). `mission_results.driver_uid`, `race_results.driver_uid` and `race_participants.driver_uid` (`TEXT NOT NULL DEFAULT ''`) are added with `ALTER TABLE` migrations and indexes; only durable UID `b:[0-9a-f]{16}|n:[0-9a-f]{16}` is accepted (`p:` and others are rejected as `''`). `race_start` saves participant UIDs in `race_participants`, and `race_finish`/`race_amend`/`race_end` substitute UID from the `(race_id, pid)` snapshot, never to a new race. `GET /api/p0/missions` groups by `driver_key` and returns `uid` (may be `''`) in `summary.drivers`, `top_drivers` and `missions`; `GET /api/p0/leaderboard` returns `uid`/`pid`/`name`/`points`; new `GET /api/p0/players/uid/<uid>` (history auth, 400 invalid including `p:`, 404 missing) searches `mission_results` and `race_results`/`race_participants`, returns 200 with `missions=[]` and `races`/`race_score` for race-only drivers, computes KPIs with a separate SQL over all UID rows and limits mission history to the latest 50, without moderation or raw BeamMP fields (`GET /api/p0/players/<pid>` is unchanged). The Work tab links drivers by `data-uid` with a `pid`/name fallback (links are not clickable and the card reports unavailability while the history module is off); the UID card caches "not found" only on 404, shows an error with retry on 403/5xx/network, and renders "Миссий пока нет" with "Заездов"/"Очки гонок" for race-only drivers, localized in all 7 dictionaries ("UID водителя", "Карточка водителя по UID", "История миссий", "Водитель не найден", "Последний вход").
- `pickup_grace` is now labelled "Pickup grace period, sec" / «Grace-период подачи, сек» in the panel.
- Dashboard Work tab split into two menu items: "Work" (`nav-tab-missions` / `#pane-missions`) shows only statistics (summary, recent missions, top drivers, stats refresh, disabled-module banner), while "Work settings" (`nav-tab-mission-settings` / `#pane-mission-settings`, i18n key `nav.mission-settings` in all 7 locales, same icon as race settings) holds the `#p0-missions-settings` card with all settings fields, viewer read-only, retry/save/note and a separate config refresh button. Statistics and config load separately (`onShowMissions` / `onShowMissionSettings`), and saving stays on the settings tab.
- Solo missions are controlled only by the `missions` module in Modules & plugins: the missions checkbox in Race settings and `missions_enabled` in `/api/events/pool` are removed (an extra key in old files is ignored).
- Mission protocol moved to a shared order market: clients send `ke_mission_route` (three pickup→dropoff routes) instead of pickup points, server offers are 15-field records with order id/route/ETA/fare/urgent/weight, `start` carries both points plus wait/trip limits, grace base and weight, and the old post-pickup dropoff selection is gone. The dashboard Work tab shows the `wait_timeout` and `browse_timeout` reasons.
- Solo missions: `profile` event extended from 9 to 12 fields (`acceptance_rate`, `cancellation_rate`, `priority`), the offer interval now depends on `priority` (`baseSpacing × (1.25 − priority/200)`), `cancel_driver` grows on cancelling an active mission and `cancel_client` on a no-show; `mission_config.txt` writes the twelve new keys between `rating_window` and `class_override`; the Work HUD penalty/result lists cover `late_pickup` and `no_show`.
- Solo mission UX and protocol: `offers` records are 15 fields with `weight_kg` (0 for taxi, 20..250 for delivery; the client still parses the previous 14-field format with weight 0 and the legacy 18-field three-offer format); `start` gained 19th `wait_soft_sec` (base wait before grace) and 20th `weight_kg`; `loaded` gained 6th `trip_sec` (current `trip_limit`, the client updates `tripLimit` before starting the trip timer); `state` has 7 fields ending with `wait_bonus` and is sent again when `wait_bonus` accrues on door close. The HUD shows delivery cargo weight in the offer and active cards, the «Ожидание: +N ₽» / "Waiting: +N ₽" line when `wait_bonus > 0`, and the grace timer (`timer_kind=grace`, «Льготное время» / "Grace period") between the soft and hard pickup deadlines.
- Chained orders now require confirmation: after a successful completed mission the reserved order is offered in a browsing mission and must be accepted with `ke_mission_accept <order_id>` or declined; auto-start is removed, and cancelling browsing, `browse_timeout` or disconnect returns the order to the shared market. Multi-stop via points are picked from pickup/dropoff of other routes on the same map within 300..4000 m of pickup by minimum detour (path ≤ `max(straight × 2.2, straight + 1500)` and ≤ 15000 m), and distance/ETA/`trip_limit` are recalculated over the summed path.
- Added automated solo mission game smoke `scripts/game_smoke_missions.py` (disposable server directory `~/ke_smoke_missions_server`, port `30816`, taxi mission from offers/accept to `mission_complete` with `reason=completed`, `score > 0`, `stars >= 1`, prints `GAME MISSION SMOKE PASS`) and documented it in `docs/game-smoke.md` / `docs/en/game-smoke.md`.
- Work settings mod vehicle classes are now shown as a card grid in the style of the race vehicle pool: a `/api/mods/preview?file=<zip>&variant=thumb` thumbnail with placeholder fallback, name, zip, config count, class, power badge (when available), current override badge ("Auto: …" / "Manual: …") and a Settings gear button (`data-p0-mission-mod-open`, `aria-label`) that opens the accessible `#p0MissionsModModal` dialog (`role=dialog`, `aria-modal`, focus trap, `Escape`/backdrop close, focus return) with Auto (detected class: X) plus 6 classes and Apply/Reset/Cancel buttons. Changes go to the draft and are saved by the common Save button, hidden/missing overrides are preserved, and the controls are read-only/disabled for `viewer`, an unknown role or while `busy`; the new dialog/badge/button keys are in all 7 i18n dictionaries.
- `GET /api/p0/missions/config` `mod_vehicles` items gained `id`, `config_count`, `class_label`, `is_heavy`, `power_hp`, `power_min_hp`, `power_max_hp` and `power_source` with safe defaults for missing/invalid values; all previous fields are kept.
- The `pickup_grace` field label is shortened to "Pickup grace period, sec" / «Grace-период подачи, сек» in all 7 dictionaries.

### Fixed

- The `.p0-missions-fields` grid is bottom-aligned (`align-items: end`, fields `justify-content: flex-end`), so a wrapped label no longer shifts its input.
- Driver UIDs are sanitized on DB ingest and DB read (`b:[0-9a-f]{16}|n:[0-9a-f]{16}` only; `p:` and any other value are rejected and grouped as `legacy:pid:<pid>`, not as a UID): an invalid or missing UID keeps the record with `driver_uid=''` instead of dropping it, and a missing UID on a race upsert does not erase a stored one. Raw BeamMP IDs are hashed before storage and never reach events, logs or the API of the UID task; existing `moderation.json`/`players.json` may still contain identifiers (outside this task). Guest UID collisions on the same nick and salt loss consequences are documented as known limitations; `mission_uid.salt` is ignored by git and listed in installation docs as a runtime file to back up with the DB and stats.
- Stable UID review fixes: standard double 32-bit FNV-1a with correct 16-bit half carry (no UIDs shipped before the fix); only confirmed `b:` bindings are cached, so a later-appearing `beammp` is picked up as `b:`; the salt is written atomically (temp+rename, `write`/`close` checks) from `/dev/urandom` with a fallback only when unavailable, and a corrupt/unreadable existing salt is preserved with an error while durable UIDs are disabled (`p:` used); `p:` is non-durable (empty `mission_complete.uid`, not in `mission_stats.json`/DB, panel `legacy:pid:<pid>`); legacy `mission_stats` are read as a fallback for profile/rating/offers without deletion and claimed/merged only for a confirmed `b:` in `accept`/`finish` (`n:`/`p:` never claim), preserving a newer `streak=0` and seeding missing `recent` of each source before merge; the `heat_final` heat-end snapshot with UIDs drives `race_amend` and finalist membership; panel durable-UID validation, `legacy:name:`/`legacy:pid:` keys, season-scoped PID migration with remainder carry and idempotent reclassification, `race_participants.driver_uid` and snapshot-based UID substitution; the UID endpoint supports race-only drivers, separate KPI SQL and a 50-row mission history; the UID card caches "not found" only on 404, shows retryable errors, and handles the disabled-module and race-only states.
- Solo mission OpenAI review: expired deadlines are checked before any stage change or accrual in accept/arrive/door (accept after a browse timeout ends `abandoned|browse_timeout` without starting and releases a chain reservation; door after the load deadline ends `abandoned|load_timeout` with zero score and no `loaded`/waiting bonus; an expired active timeout ends `timeout`); an active duel blocks mission starts and cancels duel participants' missions without a failure; a reserved chain offer counts in `offers_shown`; a multi-stop intermediate `loaded` label is prefixed with "Intermediate stop: " / «Промежуточная остановка: » (an empty label gets no colon); `mission_stats.json` and `mission_routes.txt` writes are atomic with write/close checks and keep the old file when rename fails.
- HUD OpenAI review: the loading/unloading `load` timer takes priority over the trip timer, the search state shows "Searching for an order…" with a cancel button, a finished trip shows its result (`score ₽ · stars★`, penalties as a list), accept/decline/cancel lock each other and a 4-second request timeout shows a message, offer cards are keyed by `orderId`, profile history stars are announced to screen readers as "N of 5 stars", a long route wraps to two lines, radio buttons are 44×44 px, and an undecodable playlist stops the radio after one failed cycle instead of looping requests.
- Dashboard OpenAI review: the Work settings form keeps entered values on a failed POST and preserves a dirty draft with a `beforeunload` warning and a warning on reopen; editing requires a known operator/admin role (otherwise read-only); field errors use `aria-invalid`/`aria-describedby` and clear on input; the `pickup_grace` label is "Pickup grace period, sec" / «Grace-период подачи, сек» in all 7 locales; `load_timeout` is localized in the panel; probability fields are locked while their event/multi-stop toggles are off, keep values and have tooltips; top drivers and season points aggregate by `driver_key` (UID; legacy `legacy:name:`/`legacy:pid:`; a reused PID no longer merges players; `season_points` migrated to the `driver_key` schema; PID is only used for linking); `season_id` is validated to 1..2^63−1 (otherwise 400); an empty summary is more compact on mobile (`is-empty`).
- Mission UX fixes: the HUD clears cargo weight and waiting bonus on new offers and mission end, the pickup timer switches from `timer_kind=wait` to `timer_kind=grace` at the soft deadline, a chained reservation returns to the market on browsing cancel/timeout/disconnect, and multi-stop picks a minimum-detour via point or skips the event instead of attaching a random far-away point.
- Solo missions and races: during `ready`/`countdown`/`racing` only missions of race participants (`state.participants`) are cancelled without a failure; other players keep their mission. Without ready-check (or a race started with `skipReady`), players on an active mission or order search are excluded from the race, get a chat notice and keep the mission; with ready-check enabled all online players join the race and their missions are cancelled in the `ready` phase. Starting a mission mid-race is blocked only for race participants, while excluded or late-joined players can still start missions.
- Solo missions audit: accepting an order now uses its `order_id` (a stale click resends fresh offers instead of starting the wrong order) and the HUD keeps cards visible until the server answers; routes and orders are bound to the current map (`map_key`), route dedupe includes `dropoff.z` and persists `uses`, uploaded distance/ETA and offer/active timeouts are fixed per mission and clamped, at most three route uploads are accepted per search session and at most two market orders per route. Browsing timeout sends `browse_timeout` without a failure; missions of race participants cancel without a failure during `ready`/`countdown`/`racing` and race participants cannot start them mid-race; arrival after the wait deadline fails the order; unknown models are rejected when `vehicle_classes.txt` exists; damage sends `state|stars|score|damage_pct|penalties|fare_base|wait_bonus`; `completed` with score 0 (100% delivery damage) is no longer counted as a failure in driver stats or the Work tab summary.
- Solo missions audit follow-ups: `state` always carries 7 fields (`state|stars|score|damage_pct|penalties|fare_base|wait_bonus`) and `retarget` carries 7 (`retarget|dx|dy|dz|destination|fare|trip_sec`); an address change recalculates distance, `eta = floor(dist/12 + 0.5)`, `trip_limit = max(20, ceil(eta × (urgent ? 0.7 : 1))) + trip_extra_time` and cancels multi-stop, while the client updates `tripLimit` and the active `tripDeadline`. With `pickup_late_fee=0` no `late_pickup` token is added and no `state` is sent. The wait bonus is applied before the star and cargo multipliers, so 100% delivery damage gives 0 even with a wait bonus. On an intermediate multi-stop leg `trip_limit`/`trip_deadline` are intentionally not recalculated or restarted.
- Chain reservation: an order reserved with `reserved_by` is visible and acceptable only to its owner (`refreshOffers` filters and `accept` rejects other drivers with refreshed offers), and the reservation is released on failure, zero outcome, timeout, `load_timeout`, abandon, `no_show`, race cancellation or disconnect.
- Work panel: the penalty sanitizer accepts `%` (`late_pickup:15%`), rejects malformed numbers and sanitizes penalties on DB read; the `late_pickup` token has a UI/i18n label; `tariff_scale` now uses a 0.01 step (server rounds to 2 decimals, `1.23` is valid); the Work settings form is locked during the save POST and the `missions.config.save` audit includes all setting keys (including the new ones).
- Work HUD: `load_timeout` is localized ("Время на погрузку/выгрузку истекло" / "Loading time expired"), profile history `legacy`/`other` reasons are localized ("Старые данные" / "Older data", "Другое" / "Other"), and client harsh reports are throttled to 1 s so `harsh_cooldown=1` works (the server still enforces its own cooldown).
- Client route picker: `_missionPickRoutes` caches the map key per map object; the first two attempts avoid recent cells/pairs (the second also skips the already tried pickup candidate) and the third accepts any valid candidate.
- Work settings panel: strict numeric timeout validation (non-numbers return 400), file saves serialized with the events pool lock, the mod scan error is reported (`mod_scan_error`) with a warning in the panel while manual `class_overrides` survive, hidden overrides for missing models are preserved on save, `viewer` sees a read-only banner, and the config form has retry/disabled/loading states, focus styles, 44px touch targets and list scrolling.
- HUD Work radio and music share one player owner: the radio does not hijack the race soundtrack, a server `stop` does not silence local radio, the radio is hidden when music is disabled in `/ke`, and offer cards no longer clip on narrow layouts. Work HUD offers load by `order_id` and the result notice is a persistent live region.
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
